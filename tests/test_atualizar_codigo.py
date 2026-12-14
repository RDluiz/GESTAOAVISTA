"""Atualização automática do código pelo GitHub (scripts/atualizar_codigo.py).

Usa repositórios git temporários: um "GitHub" (bare), a máquina que publica e
a máquina que só recebe. Nada aqui toca o repositório real nem a rede.
Pula se o git não estiver instalado.

Fase 4, Parte A (07/12/2026): arquivo alterado vira AVISO com o nome, no log e
em logs/atualizacao_codigo.json (o /api/health mostra ao admin); o config.json
sai do git sem se perder na máquina que só recebe; bibliotecas só pelo
requirements-lock.txt.
"""
import importlib.util
import json
import shutil
import subprocess
import sys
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
    # Fase 4: o erro também vai para o status do health (sem o monkeypatch, o
    # teste gravaria "boom" no logs/ de verdade da pasta do sistema).
    registros = []
    monkeypatch.setattr(ac, "_registrar", lambda raiz, resultado, *a, **k: registros.append(resultado))
    monkeypatch.setattr("sys.argv", ["atualizar_codigo.py"])
    assert ac.main() == 0
    assert registros == ["erro"]


# ── Fase 4, Parte A (07/12/2026) ────────────────────────────────────────────

def _status(rec):
    return json.loads((rec / "logs" / "atualizacao_codigo.json").read_text(encoding="utf-8"))


def test_arquivo_alterado_vira_aviso_com_o_nome_e_some_quando_desfeito(maquinas):
    # Antes: "alterado" era uma linha genérica no log e mais nada — a máquina
    # parava de receber código em silêncio, sem dizer qual arquivo travou.
    pub, rec = maquinas
    commitar(pub, "relatório.py", "v1\n")  # nome com acento sai legível, não em octal
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    (rec / "relatório.py").write_text("mexido\n", encoding="utf-8")
    commitar(pub, "outro.py", "x\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "alterado"
    log = (rec / "logs" / "atualizacao_codigo.log").read_text(encoding="utf-8")
    assert "AVISO" in log and "relatório.py" in log
    st = _status(rec)
    assert st["resultado"] == "alterado" and st["arquivos"] == ["relatório.py"]
    assert "relatório.py" in st["aviso"] and st["quando"]
    # desfeita a alteração, a próxima abertura atualiza e o aviso some
    git(rec, "checkout", "--", "relatório.py")
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    st = _status(rec)
    assert st["resultado"] == "atualizado" and "aviso" not in st


def test_config_json_sai_do_git_sem_se_perder_e_nao_trava_mais(maquinas):
    # A tela de Configurações regrava o config.json (CRLF, outra ordem): com
    # ele rastreado, a máquina que só recebe ficava "alterado" para sempre.
    # O commit que tira o arquivo do git chega pelo atualizador ANTIGO, e o
    # git APAGA o config.json que estava limpo; o boot do código novo
    # (config/settings.py) recria a última versão que esteve no git.
    from config.settings import garantir_config_json
    pub, rec = maquinas
    original = '{\n    "email": {"alvo": "a@b"}\n}\n'
    commitar(pub, "config.json", original)
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    git(pub, "rm", "-q", "--cached", "config.json")
    (pub / ".gitignore").write_text("/config.json\n", encoding="utf-8")
    # como no commit real: o modelo parecido entra junto e o git mostra
    # "R config.json -> config.example.json" — a busca do commit tem de achar
    # a saída do config.json mesmo assim
    (pub / "config.example.json").write_text(original.replace("a@b", "x@exemplo.com.br"),
                                             encoding="utf-8")
    git(pub, "add", ".gitignore", "config.example.json")
    git(pub, "commit", "-q", "-m", "config fora do git")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    assert not (rec / "config.json").exists()  # o git apagou (limpo)
    assert garantir_config_json(rec)
    assert (rec / "config.json").read_text(encoding="utf-8") == original
    # daqui em diante o app regrava à vontade e a atualização segue
    (rec / "config.json").write_bytes(b'{\r\n    "email": {"alvo": "outro@b"}\r\n}\r\n')
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    assert (rec / "app.py").read_text(encoding="utf-8") == "v2\n"
    assert garantir_config_json(rec) is None  # presente: nunca é tocado
    assert b"outro@b" in (rec / "config.json").read_bytes()


def _commitar_em(pasta, rel, conteudo):
    (pasta / rel).parent.mkdir(parents=True, exist_ok=True)
    commitar(pasta, rel, conteudo)


def _venv_falso(pasta):
    """Só o arquivo do Python do .venv: basta para o atualizador achá-lo."""
    py = pasta / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"")
    return py


# ── Fase 4A-3 (08/12/2026): bibliotecas só no Python do .venv da raiz ───────
# Antes iam para o sys.executable — o Python compartilhado da máquina, onde
# selenium, streamlit e ttkbootstrap exigem outras versões das mesmas
# bibliotecas (urllib3, pillow).

def test_pip_roda_o_python_pedido_nunca_o_que_rodou_o_script(monkeypatch):
    rodou = []
    monkeypatch.setattr(ac.subprocess, "run",
                        lambda cmd, *a, **k: rodou.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    py = Path("C:/sistema/.venv/Scripts/python.exe")
    assert ac._pip(py, "install", "-q", "-r", "lock.txt") == 0
    assert rodou == [[str(py), "-m", "pip", "install", "-q", "-r", "lock.txt"]]


def test_python_do_sistema_e_o_do_venv_da_raiz(tmp_path):
    assert ac.python_do_sistema(tmp_path) is None
    assert ac.python_do_sistema(tmp_path) != Path(sys.executable)
    assert ac.python_do_sistema(tmp_path / "x") is None
    py = _venv_falso(tmp_path)
    assert ac.python_do_sistema(tmp_path) == py


def test_sem_venv_nada_vai_para_o_python_compartilhado(maquinas, monkeypatch):
    pub, rec = maquinas
    chamadas = []
    monkeypatch.setattr(ac, "_pip", lambda *args: chamadas.append(args) or 0)
    _commitar_em(pub, "requirements-lock.txt", "fastapi==1.0\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec) == "atualizado"   # o código novo entra mesmo assim
    assert chamadas == []
    aviso = _status(rec)["aviso"]
    assert ".venv" in aviso and "install.bat" in aviso


def test_bibliotecas_novas_vem_so_do_lock(maquinas, monkeypatch):
    # Antes: `pip install -r web/backend/requirements.txt`, que tem só faixas
    # de versão — cada máquina podia instalar uma versão que nunca rodou aqui.
    pub, rec = maquinas
    py = _venv_falso(rec)
    chamadas, retorno = [], [0]
    monkeypatch.setattr(ac, "_pip", lambda *args: chamadas.append(args) or retorno[0])
    lock = str(rec / "requirements-lock.txt")
    _commitar_em(pub, "requirements-lock.txt", "fastapi==1.0\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec) == "atualizado"
    assert chamadas == [(py, "install", "-q", "-r", lock)]
    # mudou só o requirements.txt: instala o lock do mesmo jeito
    _commitar_em(pub, "web/backend/requirements.txt", "fastapi>=1.0\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec) == "atualizado"
    assert chamadas[-1] == (py, "install", "-q", "-r", lock) and len(chamadas) == 2
    assert "aviso" not in _status(rec)
    # pip falhou: o código novo fica, e o aviso vai para o log e o health
    retorno[0] = 1
    _commitar_em(pub, "requirements-lock.txt", "fastapi==1.1\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec) == "atualizado"
    assert "pip" in _status(rec)["aviso"]


def test_sem_lock_nao_instala_versao_sem_teste(maquinas, monkeypatch):
    pub, rec = maquinas
    chamadas = []
    monkeypatch.setattr(ac, "_pip", lambda *args: chamadas.append(args) or 0)
    _commitar_em(pub, "web/backend/requirements.txt", "fastapi>=1.0\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.atualizar(rec) == "atualizado"
    assert chamadas == []
    assert "requirements-lock.txt" in _status(rec)["aviso"]


# ── Verificação com o sistema aberto (10/12/2026): só olha, nunca aplica ─────

def _disponivel(rec):
    return json.loads((rec / "logs" / ac.DISPONIVEL).read_text(encoding="utf-8"))


def test_verificar_avisa_versao_nova_sem_tocar_nos_arquivos(maquinas):
    pub, rec = maquinas
    commitar(pub, "app.py", "v2\n")
    commitar(pub, "outro.py", "x\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.verificar(rec) == "disponivel"
    d = _disponivel(rec)
    assert d["disponivel"] is True and d["commits"] == 2
    assert (rec / "app.py").read_text(encoding="utf-8") == "v1\n"   # nada foi aplicado
    assert not (rec / "outro.py").exists()


def test_verificar_em_dia_zera_o_aviso(maquinas):
    pub, rec = maquinas
    assert ac.verificar(rec) == "em_dia"
    assert _disponivel(rec)["disponivel"] is False


def test_verificar_nao_incomoda_a_maquina_de_programacao(maquinas):
    pub, rec = maquinas
    git(rec, "checkout", "-q", "-b", "trabalho")
    assert ac.verificar(rec) == "outra_branch"
    d = _disponivel(rec)
    assert d["disponivel"] is False and d["motivo"] == "outra_branch"


def test_verificar_sem_rede_nao_vira_em_dia_nem_apaga_o_ultimo_aviso(maquinas):
    pub, rec = maquinas
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.verificar(rec) == "disponivel"
    git(rec, "remote", "set-url", "origin", str(rec.parent / "nao_existe.git"))
    assert ac.verificar(rec) == "sem_rede"
    assert _disponivel(rec)["disponivel"] is True      # falha de rede ≠ "está em dia"


def test_atualizar_zera_o_aviso_depois_de_aplicar(maquinas):
    pub, rec = maquinas
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.verificar(rec) == "disponivel"
    assert ac.atualizar(rec, rodar_pip=False) == "atualizado"
    assert _disponivel(rec)["disponivel"] is False
    assert (rec / "app.py").read_text(encoding="utf-8") == "v2\n"


def test_verificar_historia_divergente_nao_e_pronta_para_aplicar(maquinas):
    pub, rec = maquinas
    commitar(rec, "local.py", "so aqui\n")
    commitar(pub, "app.py", "v2\n")
    git(pub, "push", "-q", "origin", "main")
    assert ac.verificar(rec) == "em_dia"
    assert _disponivel(rec)["disponivel"] is False
    assert _disponivel(rec)["motivo"] == "divergente"
