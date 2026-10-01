"""Backup leva o código e não marca o dia quando falha (01/10/2026).

1. Em 01/10 havia 3 semanas de código só no working tree, sem remote, e o
   zip do backup levava apenas os bancos. `embalar_codigo` põe o código no zip.
2. `rodar()` devolve 0/1 (código de saída). A rotina testava `ok is False`;
   1 não é False, então backup que FALHAVA marcava o dia como feito.
"""
import sys
import threading
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "web" / "backend"))

import backup_auto  # noqa: E402


def test_embalar_codigo_inclui_fonte_e_ignora_lixo(tmp_path):
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "a.py").write_text("x=1")
    (tmp_path / "web/frontend/src").mkdir(parents=True)
    (tmp_path / "web/frontend/src/App.jsx").write_text("x")
    (tmp_path / "web/frontend/node_modules/pkg").mkdir(parents=True)
    (tmp_path / "web/frontend/node_modules/pkg/i.js").write_text("x")
    (tmp_path / "services/__pycache__").mkdir()
    (tmp_path / "services/__pycache__/a.pyc").write_text("x")
    (tmp_path / "dados.db").write_text("banco")
    (tmp_path / "raiz.py").write_text("y")

    z = tmp_path / "out.zip"
    with zipfile.ZipFile(z, "w") as zf:
        n = backup_auto.embalar_codigo(zf, raiz=tmp_path)
    nomes = set(zipfile.ZipFile(z).namelist())
    assert "codigo/services/a.py" in nomes
    assert "codigo/web/frontend/src/App.jsx" in nomes
    assert "codigo/raiz.py" in nomes
    assert not any("node_modules" in x or "__pycache__" in x for x in nomes)
    assert "codigo/dados.db" not in nomes
    assert n == 3


class _DB:
    def __init__(self):
        self.meta = {}

    def get_meta(self, k, d=""):
        return self.meta.get(k, d)

    def set_meta(self, k, v):
        self.meta[k] = v


class _Backend:
    def __init__(self):
        self.db = _DB()


def _rodar_rotina(monkeypatch, retorno):
    from app import rotina_backup
    monkeypatch.setattr(backup_auto, "rodar", lambda manter=14: retorno)
    threads = []
    orig = threading.Thread

    def fake_thread(*a, **kw):
        t = orig(*a, **kw)
        threads.append(t)
        return t
    monkeypatch.setattr(rotina_backup.threading, "Thread", fake_thread)
    b = _Backend()
    assert rotina_backup.iniciar_backup_diario(b) is True
    for t in threads:
        t.join(5)
    return b.db.get_meta(rotina_backup.META_BACKUP, "")


def test_backup_que_falha_nao_marca_o_dia(monkeypatch):
    assert _rodar_rotina(monkeypatch, 1) == ""


def test_backup_ok_marca_o_dia(monkeypatch):
    assert _rodar_rotina(monkeypatch, 0) != ""
