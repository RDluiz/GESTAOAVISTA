"""Atualiza a copia limpa do RESERVA_WEB (a pasta para levar a outro computador).

Uso:  python scripts/atualizar_copia_limpa.py "C:\\caminho\\RESERVA_WEB_LIMPO" [--simular]

O que faz:
  1. Espelha o codigo e os dados de trabalho: copia o que e novo ou mudou e
     apaga do destino o que foi apagado na origem.
  2. Copia o banco (dados.db) e o web_users.db pela API de backup do SQLite,
     que tira uma foto consistente MESMO com o sistema rodando. Copiar o
     arquivo direto com o backend gravando pode gerar um banco corrompido.
  3. Confere a integridade do banco copiado.

O que NUNCA mexe no destino: .env (la ONCOPROD_DB/ONCOPROD_BASE estao
desligados de proposito), Backups/, Temp/, logs/, node_modules/, dist/,
.venv/ (o Python do sistema: cada pasta cria o seu com o install.bat da
pasta web; 08/12/2026, Fase 4A-3) e o LEIA-ME da copia.

Regras de exclusao: as mesmas da copia limpa feita em 20/10/2026.
"""
import os, sys, stat, shutil, sqlite3, fnmatch, time
from pathlib import Path

ORIGEM = Path(__file__).resolve().parents[1]

# Pastas ignoradas em QUALQUER nivel
DIRS_QUALQUER = {"node_modules", "__pycache__", ".pytest_cache"}
# Pastas ignoradas pelo caminho relativo (a partir da raiz)
DIRS_RAIZ = {"Backups", "_to_delete", "Temp", "logs", "RESERVA_WEB_LIMPO",
             "web/frontend/dist", ".venv"}
# Arquivos ignorados em QUALQUER nivel
ARQ_QUALQUER = [".fuse_hidden*", "*.timestamp-*.mjs", "*.lock", "~$*"]
# Arquivos ignorados so na RAIZ (planilhas e documentos soltos)
ARQ_RAIZ = ["dados.db*", "web_users.db*", "C:*", "*.xlsx", "*.csv", "*.docx",
            "APRESENTACAO_BP_TI.md", "RELATORIO_MELHORIAS_REVISADO.md",
            "LEIA-ME_BANCO_ORFAO.txt", "lista.txt", "debug_*.py", ".env",
            "ATUALIZAR_COPIA_LIMPA.bat"]
# Itens do DESTINO que nunca sao apagados nem sobrescritos
PROTEGIDOS = {".env", "dados.db", "dados.db-wal", "dados.db-shm",
              "dados.db-journal", "web_users.db", "LEIA-ME_COPIA_LIMPA.txt",
              "Backups", "Temp", "logs", "web/frontend/node_modules",
              "web/frontend/dist", ".venv"}


def ignorado(rel: str, eh_dir: bool) -> bool:
    nome = rel.rsplit("/", 1)[-1]
    if eh_dir:
        return nome in DIRS_QUALQUER or rel in DIRS_RAIZ
    if any(fnmatch.fnmatch(nome, p) for p in ARQ_QUALQUER):
        return True
    if "/" not in rel and any(fnmatch.fnmatch(nome, p) for p in ARQ_RAIZ):
        return True
    return False


def protegido(rel: str) -> bool:
    return any(rel == p or rel.startswith(p + "/") for p in PROTEGIDOS)


def liberar(p: Path) -> None:
    """Tira o 'somente leitura' do Windows antes de apagar/sobrescrever.

    O git grava .git/objects como somente leitura; sem isto o unlink da
    copia dava PermissionError [WinError 5] (27/10/2026, depois do git gc).
    """
    try:
        os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def listar_origem():
    arquivos = set()
    for raiz, dirs, files in os.walk(ORIGEM):
        rr = Path(raiz).relative_to(ORIGEM).as_posix()
        rr = "" if rr == "." else rr + "/"
        dirs[:] = [d for d in dirs if not ignorado(rr + d, True)]
        for f in files:
            if not ignorado(rr + f, False):
                arquivos.add(rr + f)
    return arquivos


def espelhar(destino: Path, simular: bool):
    origem = listar_origem()
    copiados = apagados = 0
    falhas = []
    for rel in sorted(origem):
        s, d = ORIGEM / rel, destino / rel
        try:
            st = s.stat()
        except OSError:
            continue
        if d.exists():
            dt = d.stat()
            if dt.st_size == st.st_size and int(dt.st_mtime) == int(st.st_mtime):
                continue
        copiados += 1
        if not simular:
            try:
                d.parent.mkdir(parents=True, exist_ok=True)
                if d.exists():
                    liberar(d)
                shutil.copy2(s, d)
            except OSError as e:
                falhas.append(f"copiar {rel}: {e}")
    # Apaga do destino o que nao existe mais na origem
    for raiz, dirs, files in os.walk(destino, topdown=True):
        rr = Path(raiz).relative_to(destino).as_posix()
        rr = "" if rr == "." else rr + "/"
        dirs[:] = [x for x in dirs if not protegido(rr + x)]
        for f in files:
            rel = rr + f
            if rel not in origem and not protegido(rel):
                apagados += 1
                if not simular:
                    alvo = destino / rel
                    try:
                        liberar(alvo)
                        alvo.unlink()
                    except OSError as e:
                        falhas.append(f"apagar {rel}: {e}")
    for p in ("Backups", "Temp", "logs"):
        if not simular:
            (destino / p).mkdir(exist_ok=True)
    # Remove pastas que ficaram vazias (ex.: .git/objects/01 depois do gc)
    if not simular:
        for raiz, dirs, files in os.walk(destino, topdown=False):
            rr = Path(raiz).relative_to(destino).as_posix()
            if rr == "." or protegido(rr) or (ORIGEM / rr).is_dir():
                continue
            try:
                if not os.listdir(raiz):
                    os.rmdir(raiz)
            except OSError:
                pass
    return copiados, apagados, falhas


def copiar_banco(nome: str, destino: Path, simular: bool):
    src = ORIGEM / nome
    if not src.exists():
        print(f"  {nome}: nao existe na origem, pulado")
        return True
    if simular:
        print(f"  {nome}: seria copiado ({src.stat().st_size/1e6:.0f} MB)")
        return True
    novo = destino / (nome + ".novo")
    if novo.exists():
        novo.unlink()
    t = time.time()
    print(f"  {nome}: copiando ({src.stat().st_size/1e6:.0f} MB) - aguarde, NAO copie a pasta ainda...", flush=True)
    a = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=60)
    b = sqlite3.connect(str(novo))
    # pages=-1: copia tudo num passo so. Em pedacos (pages=N), cada gravacao
    # do backend rodando faz o SQLite RECOMECAR a copia do zero - em
    # 27/10/2026 isso fez o banco de 1,1 GB levar 23 minutos. Em modo WAL a
    # leitura num passo so nao trava o sistema, que continua gravando.
    a.backup(b, pages=-1)
    ok = b.execute("pragma quick_check").fetchone()[0]
    b.close(); a.close()
    if ok != "ok":
        print(f"  {nome}: FALHOU na checagem ({ok}). Destino NAO foi alterado.")
        novo.unlink()
        return False
    # Banco novo e autossuficiente: remove o -wal/-shm antigos antes de trocar
    for suf in ("-wal", "-shm", "-journal"):
        (destino / (nome + suf)).unlink(missing_ok=True)
    os.replace(novo, destino / nome)
    print(f"  {nome}: ok ({time.time()-t:.0f}s, integridade ok)")
    return True


def avisar_env(destino: Path):
    def chaves(p):
        if not p.exists():
            return set()
        out = set()
        for linha in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            l = linha.strip().lstrip("#").strip()
            if "=" in l and l.split("=", 1)[0].isupper():
                out.add(l.split("=", 1)[0].strip())
        return out
    faltam = chaves(ORIGEM / ".env") - chaves(destino / ".env")
    if faltam:
        print("  ATENCAO: o .env da origem tem chaves que a copia nao tem: "
              + ", ".join(sorted(faltam)) + "  -> acrescente a mao no .env da copia.")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    simular = "--simular" in sys.argv
    if not args:
        print(__doc__); sys.exit(1)
    destino = Path(args[0]).resolve()
    if destino == ORIGEM or ORIGEM in destino.parents and destino.name != "RESERVA_WEB_LIMPO":
        print("Destino invalido."); sys.exit(1)
    if not destino.exists():
        print(f"Pasta {destino} nao existe. Crie-a (ou copie a primeira versao) antes."); sys.exit(1)
    print(f"Origem : {ORIGEM}\nDestino: {destino}" + ("   [SIMULACAO]" if simular else ""))
    print("1) Arquivos...")
    c, a, falhas = espelhar(destino, simular)
    print(f"  {c} copiados/atualizados, {a} apagados")
    if falhas:
        print(f"  ATENCAO: {len(falhas)} arquivo(s) nao puderam ser copiados/apagados:")
        for f in falhas[:15]:
            print("    - " + f)
    print("2) Bancos...")
    ok = all(copiar_banco(n, destino, simular) for n in ("dados.db", "web_users.db"))
    avisar_env(destino)
    ok = ok and not falhas
    print("PRONTO. Agora pode copiar a pasta." if ok else "TERMINOU COM ERRO - veja acima. NAO use a copia ainda.")
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
