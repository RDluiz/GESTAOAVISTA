"""Busca no GitHub a versão nova do CÓDIGO e aplica antes de abrir o sistema.

Criado em 30/11/2026. Chamado no começo do web/iniciar_rapido.bat (e, por
tabela, do iniciar_rapido_consulta.bat). Serve à máquina que só RECEBE código:
o Luiz programa numa máquina, manda para o GitHub com o PUBLICAR.bat, e as
outras pegam a versão nova sozinhas ao abrir o sistema.

Só código. Banco (dados.db), web_users.db, .env, Backups/ e logs/ ficam fora
do git e nunca são tocados aqui: cada máquina continua com os próprios dados.

Regras (todas a favor de "abrir o sistema de qualquer jeito"):
- Só atualiza se a pasta está na branch `main` e sem arquivo rastreado
  alterado. A máquina de programação (outra branch, ou com trabalho em
  andamento) é deixada em paz.
- Só aplica avanço limpo (`--ff-only`). Se alguém editou código na máquina
  que só recebe, a atualização é recusada e avisada, nunca misturada.
- Sem internet, sem git, GitHub fora ou login vencido: avisa e segue com a
  versão que já está na pasta. Nunca pede senha no terminal (travaria a
  abertura) e o processo SEMPRE termina com código 0.
- Se requirements.txt do backend mudou, roda o pip install. As telas não
  precisam de nada aqui: o precisa_build.py, logo depois, recompila sozinho.

Uso: python scripts/atualizar_codigo.py [--branch main] [--sem-pip]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
REQUIREMENTS = "web/backend/requirements.txt"
TIMEOUT_REDE = 60


def _git(raiz: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"  # nunca parar pedindo senha
    return subprocess.run(
        ["git", *args], cwd=raiz, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout, env=env,
    )


def _log(raiz: Path, msg: str) -> None:
    print(f"[atualizacao] {msg}")
    try:
        pasta = raiz / "logs"
        pasta.mkdir(exist_ok=True)
        with open(pasta / "atualizacao_codigo.log", "a", encoding="utf-8", newline="\n") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass  # log é conveniência; não pode impedir a abertura


def atualizar(raiz: Path = RAIZ, branch: str = "main", rodar_pip: bool = True) -> str:
    """Devolve um código curto do que aconteceu (usado nos testes)."""
    if not (raiz / ".git").exists():
        return "sem_git"
    try:
        atual = _git(raiz, "rev-parse", "--abbrev-ref", "HEAD")
    except (OSError, subprocess.SubprocessError):
        _log(raiz, "git nao encontrado neste computador; abrindo a versao atual.")
        return "sem_git"
    if atual.stdout.strip() != branch:
        return "outra_branch"  # máquina de programação: não mexe
    if _git(raiz, "remote", "get-url", "origin").returncode != 0:
        return "sem_remote"
    if _git(raiz, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        _log(raiz, "ha codigo alterado nesta pasta; atualizacao automatica PULADA "
                   "para nao misturar versoes.")
        return "alterado"

    try:
        busca = _git(raiz, "fetch", "--quiet", "origin", branch, timeout=TIMEOUT_REDE)
    except subprocess.TimeoutExpired:
        _log(raiz, "GitHub nao respondeu a tempo; abrindo a versao atual.")
        return "sem_rede"
    if busca.returncode != 0:
        _log(raiz, "nao consegui falar com o GitHub (internet ou login); abrindo a "
                   "versao atual. " + busca.stderr.strip()[:200])
        return "sem_rede"

    antes = _git(raiz, "rev-parse", "HEAD").stdout.strip()
    remoto = _git(raiz, "rev-parse", f"origin/{branch}").stdout.strip()
    if antes == remoto:
        print("[atualizacao] codigo ja esta na versao mais nova.")
        return "em_dia"
    if _git(raiz, "merge-base", "--is-ancestor", antes, remoto).returncode != 0:
        _log(raiz, "esta pasta tem commits que o GitHub nao tem; atualizacao "
                   "automatica PULADA. Rode o PUBLICAR.bat na maquina de programacao "
                   "ou peca ajuda.")
        return "divergente"

    mudados = _git(raiz, "diff", "--name-only", antes, remoto).stdout.split()
    junta = _git(raiz, "merge", "--ff-only", "--quiet", remoto)
    if junta.returncode != 0:
        _log(raiz, "falha ao aplicar a versao nova; abrindo a anterior. "
                   + junta.stderr.strip()[:200])
        return "falhou"
    _log(raiz, f"codigo atualizado {antes[:7]} -> {remoto[:7]} ({len(mudados)} arquivos).")

    if rodar_pip and REQUIREMENTS in mudados:
        _log(raiz, "bibliotecas do backend mudaram; instalando...")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r",
                            str(raiz / REQUIREMENTS)])
        if r.returncode != 0:
            _log(raiz, "pip install falhou; o sistema pode nao abrir. Rode web\\install.bat.")
    return "atualizado"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--branch", default="main")
    p.add_argument("--sem-pip", action="store_true")
    a = p.parse_args()
    try:
        atualizar(branch=a.branch, rodar_pip=not a.sem_pip)
    except Exception as e:  # nada aqui pode impedir o sistema de abrir
        _log(RAIZ, f"erro inesperado na atualizacao ({e}); abrindo a versao atual.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
