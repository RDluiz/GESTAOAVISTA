#!/usr/bin/env python3
"""backup_auto.py — backup automático do banco de dados (pilar 9/10).

Copia os bancos vivos (dados.db + web_users.db) e o config.json para a
pasta Backups/ com carimbo de data/hora, valida a integridade de cada cópia
(PRAGMA integrity_check) e mantém rotação: os MANTER_PADRAO (7) backups mais recentes.
Com BACKUP_DESTINO_EXTERNO no .env, o zip vai também para essa pasta (outro disco).
O que acontece fica em logs/backup.log — pela tarefa do Windows não há console.

Uso:
    python backup_auto.py                # roda agora
    python backup_auto.py --manter 30    # rotação customizada

Agendamento (Windows — tarefa ONCOPROD_BACKUP, diária às 02:37):
    ação: "<python.exe com caminho completo>" "<pasta do sistema>\\backup_auto.py"
    e "executar assim que possível se o horário foi perdido" (StartWhenAvailable).
CORRIGIDO em 04/12/2026: a tarefa chamava um backup_auto.py numa pasta que não
existe (PROJETO APP\\backup\\RESERVA_WEB) e falhava calada — o backup só saía
quando a API subia. O python vai com caminho completo (o "python" solto também
acha o atalho da Microsoft Store) e StartWhenAvailable fica ligado porque às
02:37 o PC costuma estar hibernado: sem ela, o dia era simplesmente pulado.

Cuidado: o SQLite usa WAL — copiar dados.db enquanto o sistema escreve pode
gerar cópia inconsistente. O backup usa o modo de backup do sqlite3
(conexão de leitura + .backup) que garante consistência mesmo com o sistema
aberto.
"""
import argparse
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PASTA_BACKUP = RAIZ / "Backups"

ARQUIVOS = ["dados.db", "web_users.db", "config.json"]

# Arquivo de status — ADICIONADO em 11/08/2026 (auditoria independente,
# achado B6/P2): antes, se a tarefa agendada do Windows parasse de rodar
# (ou o script falhasse) ninguém saberia até precisar restaurar um backup
# e descobrir que o mais recente tem vários dias. Este arquivo registra a
# última execução (sucesso ou falha) e é lido por GET /api/health, que já
# é a rota que a equipe olha para saber se o sistema está saudável — sem
# precisar de e-mail/serviço externo novo.
ARQUIVO_STATUS = PASTA_BACKUP / "status.json"


def origem_de(nome: str) -> Path:
    """De onde vem cada arquivo do backup — a MESMA regra que o sistema usa.

    Corrigido em 29/10/2026: antes o backup lia sempre RAIZ/dados.db, mesmo
    quando ONCOPROD_DB mandava o sistema abrir outro arquivo. Os dois só
    concordavam por coincidência; se divergissem, o backup diário copiaria
    um banco que ninguém usa, e o "ok" do status seria mentira.
    """
    import os
    if nome == "dados.db":
        from database import caminho_banco_principal
        return caminho_banco_principal()
    if nome == "web_users.db":
        from caminhos import na_raiz
        env = os.environ.get("WEB_DB_PATH", "").strip()
        return na_raiz(env) if env else RAIZ / nome
    return RAIZ / nome


def _gravar_status(ok: bool, detalhe: str = ""):
    PASTA_BACKUP.mkdir(exist_ok=True)
    agora = datetime.now().isoformat(timespec="seconds")
    status = {}
    if ARQUIVO_STATUS.exists():
        try:
            status = json.loads(ARQUIVO_STATUS.read_text(encoding="utf-8"))
        except Exception:
            status = {}
    if ok:
        status["ultimo_sucesso"] = agora
        status["ultima_falha"] = status.get("ultima_falha")  # preserva histórico
    else:
        status["ultima_falha"] = {"quando": agora, "detalhe": detalhe}
    status["ultima_execucao"] = agora
    status["ultima_execucao_ok"] = ok
    try:
        ARQUIVO_STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[AVISO] não consegui gravar {ARQUIVO_STATUS}: {e}")


def _pasta_logs() -> Path:
    """Mesma regra do logger_service: ONCOPROD_LOG_DIR (a suíte desvia os logs
    para uma pasta temporária) ou <pasta do sistema>/logs."""
    import os
    env = os.environ.get("ONCOPROD_LOG_DIR", "").strip()
    return Path(env) if env else RAIZ / "logs"


def _log(nivel: str, msg: str) -> None:
    """Console E logs/backup.log. ADICIONADO em 04/12/2026: pela tarefa do
    Windows o script roda sem console — um [ERRO] só no print sumia."""
    print(f"[{nivel}] {msg}")
    try:
        pasta = _pasta_logs()
        pasta.mkdir(parents=True, exist_ok=True)
        with open(pasta / "backup.log", "a", encoding="utf-8", newline="\n") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} [{nivel}] {msg}\n")
    except OSError:
        pass  # o log não pode derrubar o backup


def backup_sqlite_consistente(origem: Path, destino: Path) -> bool:
    """Copia um SQLite de forma consistente via API de backup (WAL-safe)."""
    src = sqlite3.connect(str(origem))
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
        integridade = dst.execute("PRAGMA integrity_check").fetchone()[0]
        return integridade == "ok"
    finally:
        dst.close()
        src.close()



# Cópia de um banco antes de mudar o esquema dele — saiu do database.py em
# 07/12/2026 (Fase 3) para o web_users.db usar a mesma (senha_versao).
def backup_antes_de_migrar(origem: Path, rotulo: str) -> Path:
    """Zip do banco em Backups/, ao lado dele: backup_antes_<rotulo>_<data>.zip.

    Mesma cópia do backup diário (API de backup do SQLite + integrity_check),
    com nome provisório até o fim. Levanta exceção se não der — quem chama
    não migra sem ele. Para o dados.db de ~1 GB leva perto de 1 minuto.
    """
    import zipfile
    from datetime import datetime

    origem = Path(origem)
    pasta = origem.parent / "Backups"
    pasta.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final = pasta / f"backup_antes_{rotulo}_{stamp}.zip"
    sufixo = f"{stamp}_{os.getpid()}"
    parcial = pasta / f"backup_antes_{rotulo}_{sufixo}.zip.parcial"
    tmp = pasta / f"tmp_antes_{rotulo}_{sufixo}_{origem.name}"
    log = logging.getLogger(__name__)
    log.info(f"Backup antes da migração ({rotulo}): copiando {origem}...")
    try:
        if not backup_sqlite_consistente(origem, tmp):
            raise RuntimeError("a cópia do banco não passou no integrity_check")
        with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp, arcname=origem.name)
        parcial.replace(final)
    finally:
        for resto in (tmp, Path(f"{tmp}-wal"), Path(f"{tmp}-shm"), parcial):
            try:
                resto.unlink(missing_ok=True)
            except OSError:
                pass
    log.info(f"Backup antes da migração ({rotulo}): {final}")
    return final


# Código-fonte no backup — ADICIONADO em 01/10/2026. O repositório não tem
# remote e o zip levava só os bancos: em 01/10 havia 3 semanas de trabalho
# (~1.500 linhas) que existiam APENAS no working tree deste disco. Agora cada
# backup leva também o código (inclusive o que ainda não foi commitado) e,
# se o git estiver no PATH, um `git bundle` com o histórico inteiro.
# Falha aqui NÃO derruba o backup dos bancos — só avisa.
PASTAS_CODIGO = ["services", "web/backend", "web/frontend/src", "tests",
                 "scripts", "docs", "config"]
EXT_CODIGO = {".py", ".js", ".jsx", ".ts", ".tsx", ".css", ".html", ".json",
              ".md", ".ini", ".cfg", ".toml", ".txt", ".sql", ".bat", ".ps1"}
ARQS_RAIZ_CODIGO = [".gitignore", ".gitattributes", ".env.example", "config.example.json", "pytest.ini",
                    "requirements-dev.txt", "requirements-lock.txt",
                    "web/frontend/package.json", "web/frontend/package-lock.json",
                    "web/frontend/vite.config.js", "web/frontend/index.html",
                    "web/frontend/tailwind.config.js", "web/frontend/postcss.config.js"]
IGNORAR_PARTES = {"node_modules", "dist", "__pycache__", ".pytest_cache", ".git"}
LIMITE_ARQ_CODIGO = 2 * 1024 * 1024  # arquivo de código > 2 MB é dado, não código


def arquivos_de_codigo(raiz: Path = None):
    raiz = raiz or RAIZ
    vistos = set()
    for p in sorted(raiz.glob("*.py")):
        vistos.add(p)
    for rel in ARQS_RAIZ_CODIGO:
        p = raiz / rel
        if p.is_file():
            vistos.add(p)
    for pasta in PASTAS_CODIGO:
        base = raiz / pasta
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in EXT_CODIGO:
                continue
            if IGNORAR_PARTES.intersection(p.relative_to(raiz).parts):
                continue
            try:
                if p.stat().st_size > LIMITE_ARQ_CODIGO:
                    continue
            except OSError:
                continue
            vistos.add(p)
    return sorted(vistos)


def embalar_codigo(zf, raiz: Path = None) -> int:
    raiz = raiz or RAIZ
    n = 0
    for p in arquivos_de_codigo(raiz):
        try:
            zf.write(p, arcname="codigo/" + p.relative_to(raiz).as_posix())
            n += 1
        except Exception as e:
            print(f"[AVISO] código: não embalei {p.name}: {e}")
    # Histórico do git (opcional): só se o git existir e o repo estiver lá.
    if (raiz / ".git").exists():
        import subprocess
        import tempfile
        tmpdir = Path(tempfile.mkdtemp(prefix="bkp_git_"))
        bundle = tmpdir / "repo.bundle"
        try:
            r = subprocess.run(["git", "-C", str(raiz), "bundle", "create",
                                str(bundle), "--all"],
                               capture_output=True, timeout=120)
            if r.returncode == 0 and bundle.exists():
                zf.write(bundle, arcname="codigo/repo.bundle")
            else:
                print("[AVISO] git bundle não gerado (git ausente ou erro) — "
                      "o código atual foi embalado mesmo assim")
        except Exception as e:
            print(f"[AVISO] git bundle não gerado: {e}")
        finally:
            try:
                bundle.unlink(missing_ok=True)
                tmpdir.rmdir()
            except Exception:
                pass
    return n


# Quantos backups manter na pasta Backups/. Era 14; reduzido para 7 em
# 27/10/2026 a pedido do Luiz (cada zip tem ~70 MB). Volta a 14 em 07/12/2026
# (decisão 4 do Luiz): com até 2 backups por dia, 7 cobriam só uns 3,5 dias.
# Mude só aqui.
MANTER_PADRAO = 14

# Só os backups datados (backup_AAAAMMDD_HHMMSS*.zip) entram na rotação. Os
# `backup_antes_*.zip` (cópia antes de uma mudança grande) ficam fora: antes
# ocupavam vaga das 7 e, por ordenarem por último no nome, nunca saíam
# (07/12/2026, decisão 4).
_DATADO = re.compile(r"^backup_\d{8}_\d{6}.*\.zip$")


def rotacionar(manter: int):
    backups = sorted(p for p in PASTA_BACKUP.glob("backup_*.zip")
                     if _DATADO.match(p.name)) if PASTA_BACKUP.exists() else []
    while len(backups) > manter:
        backups[0].unlink()
        backups = backups[1:]


def destino_externo() -> str:
    """Pasta FORA deste disco para a segunda cópia do zip (BACKUP_DESTINO_EXTERNO).

    ADICIONADO em 04/12/2026: Backups/ fica ao lado do dados.db — disco que
    queima, ransomware ou pasta apagada levavam banco e backups juntos. O
    destino é escolha de quem opera; vazio = sem cópia externa (AVISO no log).
    O .env vem do pacote config, a mesma leitura do resto do sistema: pela
    tarefa do Windows este script roda solto, sem o app ter carregado nada.
    """
    import os
    try:
        import config  # noqa: F401  (o import carrega o .env da pasta do sistema)
    except Exception:
        pass
    return os.environ.get("BACKUP_DESTINO_EXTERNO", "").strip().strip('"').strip("'")


def copiar_para_externo(zip_path: Path) -> bool | None:
    """None = destino não configurado; True = copiado; False = falhou.

    A pasta de destino precisa EXISTIR — aqui ela não é criada. Com o disco
    externo desligado, a mesma letra pode ser de outro dispositivo, e criar a
    pasta mandaria o backup para o lugar errado sem ninguém saber. A cópia
    entra com nome provisório e só ganha o nome final com o tamanho conferido.
    Falhar aqui é ERRO no log, mas não desfaz o backup local, que está bom.
    """
    destino = destino_externo()
    if not destino:
        _log("AVISO", "BACKUP_DESTINO_EXTERNO não configurado no .env — "
                      "a única cópia do backup está neste disco")
        return None
    pasta = Path(destino)
    final = pasta / zip_path.name
    parcial = final.with_name(final.name + ".parcial")
    try:
        if not pasta.is_dir():
            raise FileNotFoundError(f"a pasta {pasta} não existe ou não está acessível")
        shutil.copyfile(zip_path, parcial)
        if parcial.stat().st_size != zip_path.stat().st_size:
            raise OSError("a cópia ficou com tamanho diferente do original")
        parcial.replace(final)
    except Exception as e:
        try:
            parcial.unlink(missing_ok=True)
        except OSError:
            pass
        _log("ERRO", f"cópia externa para {pasta} falhou: {e}")
        return False
    _log("OK", f"cópia externa: {final}")
    return True


# Restos de backup morto no meio — ADICIONADO em 07/12/2026 (Fase 2B). O
# `finally` de rodar() apaga o .parcial e o tmp_ quando há exceção, mas não roda
# quando o processo morre de uma vez: queda de energia, taskkill, ou a API
# encerrada com o backup do boot no meio (a thread é daemon). Em 07/12 às 08:37
# sobraram assim um .parcial vazio e uma cópia de 966 MB do dados.db, com -wal e
# -shm. O backup seguinte apaga esses restos: só os de processo que já morreu (a
# tarefa do Windows e o boot da API podem rodar juntos) ou com mais de um dia
# (o Windows reaproveita o número do processo). O tmp_dados.db antigo, sem
# número de processo no nome, não é reconhecido e fica.
_RESTO = re.compile(r"^(?:backup_(?P<s1>\d{8}_\d{6})_(?P<p1>\d+)\.zip\.parcial"
                    r"|tmp_(?P<s2>\d{8}_\d{6})_(?P<p2>\d+)_.+)$")


def _processo_vivo(pid: int) -> bool:
    """Pergunta ao sistema sem tocar no processo (no Windows, os.kill(pid, 0)
    ENCERRA o processo). Na dúvida, responde vivo: o resto fica para depois."""
    import os
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # acesso negado: o processo existe
        try:
            codigo = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(codigo)):
                return True
            return codigo.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def limpar_restos_interrompidos(agora: datetime = None) -> list:
    """Apaga o .parcial e os tmp_ (com -wal/-shm) de backup que morreu no meio."""
    agora = agora or datetime.now()
    apagados = []
    for p in sorted(PASTA_BACKUP.iterdir()) if PASTA_BACKUP.exists() else []:
        m = _RESTO.match(p.name)
        if not m or not p.is_file():
            continue
        try:
            inicio = datetime.strptime(m.group("s1") or m.group("s2"), "%Y%m%d_%H%M%S")
        except ValueError:
            inicio = agora
        if agora - inicio <= timedelta(days=1) and _processo_vivo(int(m.group("p1") or m.group("p2"))):
            continue
        try:
            tamanho = p.stat().st_size
            p.unlink()
        except OSError as e:
            _log("AVISO", f"resto de backup interrompido não apagado: {p.name}: {e}")
            continue
        apagados.append(p.name)
        _log("AVISO", f"resto de backup interrompido apagado: {p.name} ({tamanho:,} bytes)")
    return apagados


def rodar(manter: int = MANTER_PADRAO):
    import os
    import zipfile

    PASTA_BACKUP.mkdir(exist_ok=True)
    try:
        limpar_restos_interrompidos()
    except Exception as e:  # a limpeza nunca derruba o backup
        _log("AVISO", f"limpeza de restos de backup falhou: {e}")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = PASTA_BACKUP / f"backup_{stamp}.zip"
    # CORRIGIDO em 04/12/2026: o zip nasce com nome provisório (".parcial",
    # fora do glob backup_*.zip da rotação) e só ganha o nome final se tudo deu
    # certo. Antes, um zip com falha ou interrompido no meio já tinha nome de
    # backup bom: ocupava vaga na rotação e passava por "o mais recente".
    # Os temporários levam o pid: a tarefa do Windows (que agora recupera o
    # horário perdido quando o PC volta) pode rodar junto com o backup do boot
    # da API, e os dois escreviam no mesmo tmp_dados.db.
    sufixo = f"{stamp}_{os.getpid()}"
    parcial = PASTA_BACKUP / f"backup_{sufixo}.zip.parcial"

    # O motivo de cada falha vai para o status.json, que o GET /api/health
    # mostra (desde 07/12/2026 só ao admin; antes, a qualquer um): só nome de
    # arquivo, sem caminho nem texto de exceção — o detalhe completo fica em
    # logs/backup.log.
    falhas = []
    try:
        with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED) as zf:
            for nome in ARQUIVOS:
                origem = origem_de(nome)
                if not origem.exists():
                    # CORRIGIDO em 04/12/2026: era "[AVISO] pulando" — o zip
                    # saía sem o banco, contava como sucesso e entrava na
                    # rotação no lugar de um backup bom.
                    falhas.append(f"{nome} não existe")
                    _log("ERRO", f"{nome} não existe em {origem} — sem ele o backup não vale")
                    continue
                if origem.suffix == ".db":
                    # Copia temporária consistente e embala
                    tmp = PASTA_BACKUP / f"tmp_{sufixo}_{nome}"
                    try:
                        integro = backup_sqlite_consistente(origem, tmp)
                        if not integro:
                            falhas.append(f"{nome}: integrity_check falhou")
                            _log("ERRO", f"{nome}: integrity_check falhou — NÃO embalado")
                            continue
                        zf.write(tmp, arcname=nome)
                    except Exception as e:
                        falhas.append(f"{nome}: erro ao copiar (ver logs/backup.log)")
                        _log("ERRO", f"{nome}: {e}")
                        continue
                    finally:
                        tmp.unlink(missing_ok=True)
                else:
                    zf.write(origem, arcname=nome)
                _log("OK", nome)

            try:
                n_cod = embalar_codigo(zf)
                _log("OK", f"código: {n_cod} arquivos")
            except Exception as e:
                _log("AVISO", f"código não embalado: {e}")

        if falhas:
            _log("FALHA", "backup NÃO concluído — o zip foi descartado e não entra na rotação")
            _gravar_status(False, "; ".join(falhas))
            return 1
        parcial.replace(zip_path)
    finally:
        parcial.unlink(missing_ok=True)

    _log("OK", f"backup criado: {zip_path.name}")
    copiar_para_externo(zip_path)
    rotacionar(manter)
    _log("OK", f"rotação: mantendo os {manter} mais recentes em {PASTA_BACKUP}")
    _gravar_status(True)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Backup automático dos bancos")
    parser.add_argument("--manter", type=int, default=MANTER_PADRAO, help="quantos backups manter")
    args = parser.parse_args()
    try:
        return rodar(manter=args.manter)
    except Exception as e:
        # Falha inesperada (disco cheio, permissão, etc.) — ainda assim
        # precisa ficar registrada, senão o /api/health nunca vê a falha.
        _log("FALHA", f"backup_auto.py quebrou de forma inesperada: {e}")
        _gravar_status(False, "exceção não tratada (ver logs/backup.log)")
        return 1


if __name__ == "__main__":
    sys.exit(main())
