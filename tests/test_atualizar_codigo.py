"""Atualização automática do código pelo GitHub (scripts/atualizar_codigo.py).

Usa repositórios git temporários: um "GitHub" (bare), a máquina que publica e
a máquina que só recebe. Nada aqui toca o repositório real nem a rede.
Pula se o git não estiver instalado.
"""
import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git ausente")

_spec = importlib.util.spec_from_file_location(
    "atualizar_codigo",
    Path(__file__).resolve().parent.parent / "scripts" / "atualizar_codigo.py")
ac = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ac)


def git(pasta, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                        "-c", "init.defaultBranch=main", *args],
                       cwd=pasta, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commitar(pasta, nome, conteudo):
    (pasta / nome).write_text(conteudo, encoding="utf-8")
    git(pasta, "add", nome)
    git(pasta, "commit", "-q", "-m", f"muda {nome}")


@pytest.fixture
def maquinas(tmp_path):
    github = tmp_path / "github.git"
    git(tmp_path, "init", "-q", "--bare", str(github))
    pub = tmp_path / "publica"
    pub.mkdir()
    git(pub, "init", "-q")
    git(pub, "checkout", "-q", "-B", "main")
    commitar(pub, "app.py", "v1\n")
    git(pub, "remote", "add", "origin", str(github))
    git(pub, "push", "-q", "origin", "main")
    rec = tmp_path / "recebe"
    git(tmp_path, "clone", "-q", "-b", "main", str(github), str(rec))
    return pub, rec


def test_sem_novidade_fica_em_dia(maquinas):
    _, rec = maquinas
    assert ac.atualizar(rec, rodar_pip=False) == "em_dia"


def test_versao_nova_e_aplicada(maquinas):
    pub, rec = maquinas
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    assert (rec / "app.py").read_text(encoding="utf-8") == "v2\n"
    assert "codigo atualizado" in (rec / "logs" / "atualizacao_codigo.log").read_text(encoding="utf-8")


def test_maquina_em_outra_branch_nao_e_tocada(maquinas):
    pub, rec = maquinas
    git(rec, "checkout", "-q", "-b", "trabalho")
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "outra_branch"
    assert (rec / "app.py").read_text(encoding="utf-8") == "v1\n"


def test_codigo_editado_localmente_bloqueia(maquinas):
    pub, rec = maquinas
    (rec / "app.py").write_text("mexido\n", encoding="utf-8")
    commitar(pub, "outro.py", "x\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "alterado"
    assert (rec / "app.py").read_text(encoding="utf-8") == "mexido\n"


def test_arquivo_nao_rastreado_nao_bloqueia(maquinas):
    # dados.db, .env e logs/ são não rastreados na máquina real
    pub, rec = maquinas
    (rec / "dados.db").write_bytes(b"banco")
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    assert (rec / "dados.db").read_bytes() == b"banco"


def test_commit_local_divergente_nao_mistura(maquinas):
    pub, rec = maquinas
    commitar(rec, "local.py", "l\n")
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "divergente"
    assert (rec / "app.py").read_text(encoding="utf-8") == "v1\n"


def test_github_inalcancavel_segue_com_versao_atual(maquinas):
    _, rec = maquinas
    git(rec, "remote", "set-url", "origin", str(rec.parent / "nao_existe.git"))
    assert ac.atualizar(rec, rodar_pip=False) == "sem_rede"
    assert (rec / "app.py").read_text(encoding="utf-8") == "v1\n"


def test_pasta_sem_git(tmp_path):
    assert ac.atualizar(tmp_path, rodar_pip=False) == "sem_git"


def test_main_sempre_retorna_zero(monkeypatch):
    def explode(**kw):
        raise RuntimeError("boom")
    monkeypatch.setattr(ac, "atualizar", explode)
    monkeypatch.setattr(ac, "_log", lambda *a: None)
    monkeypatch.setattr("sys.argv", ["atualizar_codigo.py"])
    assert ac.main() == 0
