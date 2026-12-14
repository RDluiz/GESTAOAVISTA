"""Busca no GitHub a versão nova do CÓDIGO e aplica antes de abrir o sistema.

Criado em 30/11/2026. Chamado no começo do web/iniciar_rapido.bat (e, por
tabela, do iniciar_rapido_consulta.bat). Serve à máquina que só RECEBE código:
o Luiz programa numa máquina, manda para o GitHub com o PUBLICAR.bat, e as
outras pegam a versão nova sozinhas ao abrir o sistema.

Só código. Banco (dados.db), web_users.db, .env, config.json, Backups/ e logs/
ficam fora do git e nunca são tocados aqui: cada máquina continua com os
próprios dados. O config.json saiu do git em 07/12/2026 (Fase 4): a tela de
Configurações regrava o arquivo, e rastreado ele travava esta atualização.

Regras (todas a favor de "abrir o sistema de qualquer jeito"):
- Só atualiza se a pasta está na branch `main` e sem arquivo rastreado
  alterado. A máquina de programação (outra branch, ou com trabalho em
  andamento) é deixada em paz.
- Só aplica avanço limpo (`--ff-only`). Se alguém editou código na máquina
  que só recebe, a atualização é recusada e avisada, nunca misturada.
- Sem internet, sem git, GitHub fora ou login vencido: avisa e segue com a
  versão que já está na pasta. Nunca pede senha no terminal (travaria a
  abertura) e o processo SEMPRE termina com código 0.
- Se o requirements-lock.txt ou o requirements.txt do backend mudou, instala
  as versões EXATAS do lock (nunca as faixas do requirements.txt). As telas
  não precisam de nada aqui: o precisa_build.py, logo depois, recompila sozinho.
- Fase 4 (07/12/2026): o que impede a atualização vira AVISO no log, com o
  nome do arquivo alterado, e cada abertura grava logs/atualizacao_codigo.json,
  que o /api/health mostra ao admin. Antes, "alterado" desligava a
  atualização em silêncio — a máquina parava no tempo sem ninguém saber.
- Fase 4A-3 (08/12/2026): as bibliotecas vão para o Python do .venv da raiz
  (o mesmo que os .bat usam), qualquer que seja o Python que rodou este
  script. Antes iam para o `sys.executable`: o Python compartilhado da
  máquina, onde selenium, streamlit e ttkbootstrap exigem outras versões.
  Sem .venv, nada é instalado e o aviso manda rodar o install.bat da pasta web.

Uso: python scripts/atualizar_codigo.py [--branch main] [--sem-pip]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
REQUIREMENTS = "web/backend/requirements.txt"
LOCK = "requirements-lock.txt"
STATUS = "atualizacao_codigo.json"  # em logs/; lido pelo /api/health (só admin)
DISPONIVEL = "atualizacao_disponivel.json"  # em logs/; escrito por verificar(), lido pelo aviso do admin
MAX_ARQUIVOS = 20
TIMEOUT_REDE = 60


def _git(raiz: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"  # nunca parar pedindo senha
    return subprocess.run(
        ["git", *args], cwd=raiz, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout, env=env,
    )


def python_do_sistema(raiz: Path) -> Path | None:
    """O Python do .venv da raiz, ou None se ele não existe (Fase 4A-3)."""
    py = raiz / ".venv" / "Scripts" / "python.exe"
    return py if py.is_file() else None


def _pip(python: Path, *args: str) -> int:
    return subprocess.run([str(python), "-m", "pip", *args]).returncode


def _log(raiz: Path, msg: str) -> None:
    print(f"[atualizacao] {msg}")
    try:
        pasta = raiz / "logs"
        pasta.mkdir(exist_ok=True)
        with open(pasta / "atualizacao_codigo.log", "a", encoding="utf-8", newline="\n") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except OSError:
        pass  # log é conveniência; não pode impedir a abertura


def _registrar(raiz: Path, resultado: str, aviso: str | None = None, **extra) -> None:
    """Resultado desta abertura em logs/atualizacao_codigo.json (o /api/health
    mostra ao admin). Cada abertura sobrescreve: o aviso some sozinho quando
    o bloqueio é desfeito. Com aviso, ele também vai para o log."""
    if aviso:
        _log(raiz, "AVISO: " + aviso)
    dados = {"quando": datetime.now().isoformat(timespec="seconds"), "resultado": resultado}
    if aviso:
        dados["aviso"] = aviso
    dados.update(extra)
    try:
        pasta = raiz / "logs"
        pasta.mkdir(exist_ok=True)
        tmp = pasta / (STATUS + ".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, pasta / STATUS)
    except OSError:
        pass  # idem: o status é conveniência


def _gravar_disponivel(raiz: Path, disponivel: bool, **extra) -> None:
    """logs/atualizacao_disponivel.json: há versão nova no GitHub esperando para
    ser aplicada na próxima abertura? (10/12/2026) Sobrescreve a cada verificação;
    `atualizar()` o zera quando aplica a versão nova ou confirma que está em dia."""
    dados = {"verificado_em": datetime.now().isoformat(timespec="seconds"),
             "disponivel": bool(disponivel)}
    dados.update(extra)
    try:
        pasta = raiz / "logs"
        pasta.mkdir(exist_ok=True)
        tmp = pasta / (DISPONIVEL + ".tmp")
        tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, pasta / DISPONIVEL)
    except OSError:
        pass  # conveniência: não pode derrubar quem chamou


def verificar(raiz: Path = RAIZ, branch: str = "main") -> str:
    """Só OLHA o GitHub (git fetch) e registra se há versão nova. NÃO altera nenhum
    arquivo da pasta — quem aplica é `atualizar()`, na próxima abertura do sistema.
    Chamada de tempos em tempos pelo backend com o sistema aberto (10/12/2026).

    Devolve: "sem_git", "outra_branch" (máquina de programação: nunca avisa),
    "sem_rede", "em_dia", "disponivel". Mesma regra do silêncio da fonte: falha de
    rede NÃO vira "em dia" — mantém o que a última verificação boa disse."""
    if not (raiz / ".git").exists():
        return "sem_git"
    try:
        atual = _git(raiz, "rev-parse", "--abbrev-ref", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return "sem_git"
    if atual.stdout.strip() != branch:
        _gravar_disponivel(raiz, False, motivo="outra_branch")
        return "outra_branch"
    if _git(raiz, "remote", "get-url", "origin").returncode != 0:
        return "sem_git"
    try:
        busca = _git(raiz, "fetch", "--quiet", "origin", branch, timeout=TIMEOUT_REDE)
    except subprocess.TimeoutExpired:
        return "sem_rede"
    if busca.returncode != 0:
        return "sem_rede"
    antes = _git(raiz, "rev-parse", "HEAD").stdout.strip()
    remoto = _git(raiz, "rev-parse", f"origin/{branch}").stdout.strip()
    if antes == remoto or _git(raiz, "merge-base", "--is-ancestor", remoto, antes).returncode == 0:
        _gravar_disponivel(raiz, False, versao=antes[:7])
        return "em_dia"
    if _git(raiz, "merge-base", "--is-ancestor", antes, remoto).returncode != 0:
        # Divergente: a abertura vai recusar (ver atualizar). Não é "pronta para aplicar".
        _gravar_disponivel(raiz, False, motivo="divergente", versao=antes[:7])
        return "em_dia"
    n = _git(raiz, "rev-list", "--count", f"{antes}..{remoto}").stdout.strip()
    _gravar_disponivel(raiz, True, commits=int(n or 0), de=antes[:7], para=remoto[:7])
    return "disponivel"


def _arquivos_alterados(raiz: Path) -> list[str]:
    """Arquivos RASTREADOS alterados — os que travam o avanço. Não rastreado
    (dados.db, .env, config.json, logs/) não conta. quotepath=off: nome com
    acento aparece legível, não em octal."""
    saida = _git(raiz, "-c", "core.quotepath=off", "status", "--porcelain",
                 "--untracked-files=no").stdout
    return [linha[3:].strip() for linha in saida.splitlines() if linha.strip()]


def atualizar(raiz: Path = RAIZ, branch: str = "main", rodar_pip: bool = True) -> str:
    """Devolve um código curto do que aconteceu (usado nos testes)."""
    if not (raiz / ".git").exists():
        _registrar(raiz, "sem_git")
        return "sem_git"
    try:
        atual = _git(raiz, "rev-parse", "--abbrev-ref", "HEAD")
    except (OSError, subprocess.SubprocessError):
        _registrar(raiz, "sem_git", "git nao encontrado neste computador; abrindo a versao atual.")
        return "sem_git"
    if atual.stdout.strip() != branch:
        _registrar(raiz, "outra_branch", branch=atual.stdout.strip())
        return "outra_branch"  # máquina de programação: não mexe
    if _git(raiz, "remote", "get-url", "origin").returncode != 0:
        _registrar(raiz, "sem_remote")
        return "sem_remote"
    alterados = _arquivos_alterados(raiz)
    if alterados:
        lista = ", ".join(alterados[:MAX_ARQUIVOS])
        if len(alterados) > MAX_ARQUIVOS:
            lista += f" (+{len(alterados) - MAX_ARQUIVOS})"
        _registrar(raiz, "alterado",
                   f"atualizacao automatica PULADA: arquivo do codigo alterado nesta pasta: "
                   f"{lista}. Desfaca a alteracao (ou leve-a para a maquina de programacao) "
                   "para voltar a receber as versoes novas.",
                   arquivos=alterados[:MAX_ARQUIVOS])
        return "alterado"

    try:
        busca = _git(raiz, "fetch", "--quiet", "origin", branch, timeout=TIMEOUT_REDE)
    except subprocess.TimeoutExpired:
        _registrar(raiz, "sem_rede", "GitHub nao respondeu a tempo; abrindo a versao atual.")
        return "sem_rede"
    if busca.returncode != 0:
        _registrar(raiz, "sem_rede", "nao consegui falar com o GitHub (internet ou login); "
                   "abrindo a versao atual. " + busca.stderr.strip()[:200])
        return "sem_rede"

    antes = _git(raiz, "rev-parse", "HEAD").stdout.strip()
    remoto = _git(raiz, "rev-parse", f"origin/{branch}").stdout.strip()
    if antes == remoto:
        print("[atualizacao] codigo ja esta na versao mais nova.")
        _registrar(raiz, "em_dia", versao=antes[:7])
        _gravar_disponivel(raiz, False, versao=antes[:7])
        return "em_dia"
    if _git(raiz, "merge-base", "--is-ancestor", antes, remoto).returncode != 0:
        _registrar(raiz, "divergente", "esta pasta tem commits que o GitHub nao tem; "
                   "atualizacao automatica PULADA. Rode o PUBLICAR.bat na maquina de "
                   "programacao ou peca ajuda.")
        return "divergente"

    mudados = _git(raiz, "diff", "--name-only", antes, remoto).stdout.split()
    junta = _git(raiz, "merge", "--ff-only", "--quiet", remoto)
    if junta.returncode != 0:
        _registrar(raiz, "falhou", "falha ao aplicar a versao nova; abrindo a anterior. "
                   + junta.stderr.strip()[:200])
        return "falhou"
    _log(raiz, f"codigo atualizado {antes[:7]} -> {remoto[:7]} ({len(mudados)} arquivos).")

    aviso = None
    if rodar_pip and {LOCK, REQUIREMENTS} & set(mudados):
        # Fase 4: só versão testada. O lock é o fecho das dependências da
        # máquina onde a suíte passou (scripts/gerar_lock.py); a faixa do
        # requirements.txt deixaria cada máquina com uma versão diferente.
        python = python_do_sistema(raiz)
        if not (raiz / LOCK).exists():
            aviso = (f"as bibliotecas mudaram, mas a versao nova veio sem o {LOCK}; nada "
                     "instalado (so se instala versao testada). Avise a maquina de programacao.")
        elif python is None:
            aviso = ("as bibliotecas mudaram, mas falta o Python do sistema (.venv); nada "
                     "instalado no Python compartilhado. Rode web\\install.bat.")
        else:
            _log(raiz, f"bibliotecas do backend mudaram; instalando as versoes do {LOCK}...")
            if _pip(python, "install", "-q", "-r", str(raiz / LOCK)) != 0:
                aviso = "pip install falhou; o sistema pode nao abrir. Rode web\\install.bat."
    _registrar(raiz, "atualizado", aviso, de=antes[:7], para=remoto[:7])
    _gravar_disponivel(raiz, False, versao=remoto[:7])
    return "atualizado"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--branch", default="main")
    p.add_argument("--sem-pip", action="store_true")
    p.add_argument("--so-verificar", action="store_true",
                   help="só olha o GitHub e registra se há versão nova; não altera arquivos")
    a = p.parse_args()
    try:
        if a.so_verificar:
            print("[atualizacao] " + verificar(branch=a.branch))
            return 0
        atualizar(branch=a.branch, rodar_pip=not a.sem_pip)
    except Exception as e:  # nada aqui pode impedir o sistema de abrir
        _registrar(RAIZ, "erro", f"erro inesperado na atualizacao ({e}); abrindo a versao atual.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
