#!/usr/bin/env python3
"""backup_auto.py — backup automático do banco de dados (pilar 9/10).

Copia os bancos vivos (dados.db + web_users.db) e o config.json para a
pasta Backups/ com carimbo de data/hora, valida a integridade de cada cópia
(PRAGMA integrity_check) e mantém rotação: os MANTER_PADRAO (7) backups mais recentes.

Uso:
    python backup_auto.py                # roda agora
    python backup_auto.py --manter 30    # rotação customizada

Agendamento (Windows — roda diariamente às 02:37):
    schtasks /Create /TN "ONCOPROD_BACKUP" /TR "python \\<caminho>\\backup_auto.py" /SC DAILY /ST 02:37 /F

Cuidado: o SQLite usa WAL — copiar dados.db enquanto o sistema escreve pode
gerar cópia inconsistente. O backup usa o modo de backup do sqlite3
(conexão de leitura + .backup) que garante consistência mesmo com o sistema
aberto.
"""
import argparse
import json
import shutil
import sqlite3
import sys
from datetime import datetime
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
ARQS_RAIZ_CODIGO = [".gitignore", ".gitattributes", ".env.example", "pytest.ini",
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
# 27/10/2026 a pedido do Luiz (cada zip tem ~70 MB). Mude só aqui.
MANTER_PADRAO = 7


def rotacionar(manter: int):
    backups = sorted(PASTA_BACKUP.glob("backup_*.zip")) if PASTA_BACKUP.exists() else []
    while len(backups) > manter:
        backups[0].unlink()
        backups = backups[1:]


def rodar(manter: int = MANTER_PADRAO):
    PASTA_BACKUP.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = PASTA_BACKUP / f"backup_{stamp}.zip"

    import zipfile

    ok_total = True
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for nome in ARQUIVOS:
            origem = origem_de(nome)
            if not origem.exists():
                print(f"[AVISO] {nome} não existe — pulando")
                continue
            if origem.suffix == ".db":
                # Copia temporária consistente e embala
                tmp = PASTA_BACKUP / f"tmp_{nome}"
                try:
                    integro = backup_sqlite_consistente(origem, tmp)
                    if not integro:
                        print(f"[ERRO] {nome}: integrity_check falhou — NÃO embalado")
                        ok_total = False
                        tmp.unlink(missing_ok=True)
                        continue
                    zf.write(tmp, arcname=nome)
                    tmp.unlink(missing_ok=True)
                except Exception as e:
                    print(f"[ERRO] {nome}: {e}")
                    ok_total = False
                    tmp.unlink(missing_ok=True)
                    continue
            else:
                zf.write(origem, arcname=nome)
            print(f"[OK] {nome}")

        try:
            n_cod = embalar_codigo(zf)
            print(f"[OK] código: {n_cod} arquivos")
        except Exception as e:
            print(f"[AVISO] código não embalado: {e}")

    if not ok_total:
        zip_path.unlink(missing_ok=True)
        print("[FALHA] backup NÃO concluído — o zip foi descartado")
        _gravar_status(False, "integrity_check falhou ou erro ao empacotar — ver saída do console")
        return 1

    rotacionar(manter)
    print(f"[OK] backup criado: {zip_path.name}")
    print(f"[OK] rotação: mantendo os {manter} mais recentes em {PASTA_BACKUP}")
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
        print(f"[FALHA] backup_auto.py quebrou de forma inesperada: {e}")
        _gravar_status(False, f"exceção não tratada: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
