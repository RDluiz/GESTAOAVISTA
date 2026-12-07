"""Backup leva o código e não marca o dia quando falha (01/10/2026).

1. Em 01/10 havia 3 semanas de código só no working tree, sem remote, e o
   zip do backup levava apenas os bancos. `embalar_codigo` põe o código no zip.
2. `rodar()` devolve 0/1 (código de saída). A rotina testava `ok is False`;
   1 não é False, então backup que FALHAVA marcava o dia como feito.
3. (04/12/2026) Os testes da rotina trocam `rodar` por uma função falsa; nada
   rodava o backup de verdade, e um zip sem o dados.db passava como sucesso.
   Os testes do fim do arquivo rodam o `rodar()` real com bancos temporários.
"""
import json
import os
import sqlite3
import subprocess
import sys
import threading
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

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


# ── rodar() de verdade, com bancos temporários (04/12/2026) ─────────────────
# Nada aqui substitui `rodar`: roda o backup inteiro (API de backup do SQLite,
# integrity_check, zip, código, rotação, status) numa pasta temporária.
# ONCOPROD_DB e WEB_DB_PATH apontam para lá e o `origem_de` real os segue — o
# dados.db de produção nunca é lido. BACKUP_DESTINO_EXTERNO é sempre fixado
# pelo teste, para o .env real nunca mandar cópia para lugar nenhum.

@pytest.fixture
def sistema(tmp_path, monkeypatch):
    raiz = tmp_path / "sistema"
    raiz.mkdir()
    con = sqlite3.connect(raiz / "dados.db")
    con.execute("CREATE TABLE vendas (id INTEGER PRIMARY KEY, produto TEXT)")
    con.executemany("INSERT INTO vendas (produto) VALUES (?)",
                    [("RITUXIMABE",), ("PEMBROLIZUMABE",)])
    con.commit()
    con.close()
    con = sqlite3.connect(raiz / "web_users.db")
    con.execute("CREATE TABLE users (username TEXT)")
    con.commit()
    con.close()
    (raiz / "config.json").write_text('{"consultores": {}}', encoding="utf-8")
    (raiz / "services").mkdir()
    (raiz / "services" / "x.py").write_text("x = 1", encoding="utf-8")

    pasta = raiz / "Backups"
    monkeypatch.setattr(backup_auto, "RAIZ", raiz)
    monkeypatch.setattr(backup_auto, "PASTA_BACKUP", pasta)
    monkeypatch.setattr(backup_auto, "ARQUIVO_STATUS", pasta / "status.json")
    monkeypatch.setenv("ONCOPROD_DB", str(raiz / "dados.db"))
    monkeypatch.setenv("WEB_DB_PATH", str(raiz / "web_users.db"))
    monkeypatch.setenv("ONCOPROD_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BACKUP_DESTINO_EXTERNO", "")
    return raiz


def _zips(pasta):
    return sorted(p.name for p in pasta.glob("backup_*.zip"))


def _log_backup(sistema):
    return (sistema.parent / "logs" / "backup.log").read_text(encoding="utf-8")


def _status(sistema):
    return json.loads((sistema / "Backups" / "status.json").read_text(encoding="utf-8"))


def test_rodar_de_verdade_gera_zip_com_os_bancos(sistema):
    assert backup_auto.rodar(manter=7) == 0

    pasta = sistema / "Backups"
    zips = _zips(pasta)
    assert len(zips) == 1
    with zipfile.ZipFile(pasta / zips[0]) as zf:
        nomes = set(zf.namelist())
        zf.extract("dados.db", sistema / "restaurado")
    assert {"dados.db", "web_users.db", "config.json", "codigo/services/x.py"} <= nomes
    con = sqlite3.connect(sistema / "restaurado" / "dados.db")
    try:
        produtos = [r[0] for r in con.execute("SELECT produto FROM vendas ORDER BY id")]
    finally:
        con.close()
    assert produtos == ["RITUXIMABE", "PEMBROLIZUMABE"]
    assert not list(pasta.glob("*.parcial")) and not list(pasta.glob("tmp_*"))
    assert _status(sistema)["ultima_execucao_ok"] is True


def test_origem_ausente_e_falha_e_o_zip_nao_entra_na_rotacao(sistema):
    pasta = sistema / "Backups"
    pasta.mkdir()
    antigos = [f"backup_2026010{i}_000000.zip" for i in range(1, 8)]
    for nome in antigos:
        (pasta / nome).write_bytes(b"zip antigo")
    (sistema / "dados.db").unlink()

    assert backup_auto.rodar(manter=7) != 0

    assert _zips(pasta) == antigos  # nada novo na rotação e nenhum antigo apagado
    assert not list(pasta.glob("*.parcial"))
    status = _status(sistema)
    assert status["ultima_execucao_ok"] is False
    assert "dados.db não existe" in status["ultima_falha"]["detalhe"]
    assert "[ERRO] dados.db não existe" in _log_backup(sistema)


def test_main_sai_com_codigo_de_erro_quando_falta_origem(sistema, monkeypatch):
    (sistema / "web_users.db").unlink()
    monkeypatch.setattr(sys, "argv", ["backup_auto.py"])
    assert backup_auto.main() != 0


def test_zip_em_andamento_nao_tem_nome_de_backup_bom(sistema, monkeypatch):
    """Queda de energia no meio não executa `finally`: o que sobrar no disco
    tem de ser reconhecível como incompleto e ficar fora do glob da rotação."""
    pasta = sistema / "Backups"
    durante = []
    embalar_real = backup_auto.embalar_codigo

    def espia(zf, raiz=None):
        durante.append((_zips(pasta), [p.name for p in pasta.glob("*.parcial")]))
        return embalar_real(zf, raiz)
    monkeypatch.setattr(backup_auto, "embalar_codigo", espia)

    assert backup_auto.rodar(manter=7) == 0

    ((zips, parciais),) = durante
    assert zips == []
    assert len(parciais) == 1


def test_zip_interrompido_nao_fica_com_nome_de_backup_bom(sistema, monkeypatch):
    origem_real = backup_auto.origem_de

    def quebra_no_meio(nome):
        if nome == "config.json":
            raise OSError("disco sumiu no meio do backup")
        return origem_real(nome)
    monkeypatch.setattr(backup_auto, "origem_de", quebra_no_meio)

    with pytest.raises(OSError):
        backup_auto.rodar(manter=7)

    pasta = sistema / "Backups"
    assert _zips(pasta) == []
    assert not list(pasta.glob("*.parcial"))


def test_nao_pisa_no_temporario_de_outra_execucao(sistema):
    """A tarefa do Windows e o backup do boot da API podem rodar ao mesmo
    tempo; o temporário de nome fixo era sobrescrito e apagado pelo outro."""
    pasta = sistema / "Backups"
    pasta.mkdir()
    alheio = pasta / "tmp_dados.db"
    alheio.write_bytes(b"de outra execucao")
    assert backup_auto.rodar(manter=7) == 0
    assert alheio.read_bytes() == b"de outra execucao"


def test_sem_destino_externo_registra_aviso(sistema):
    assert backup_auto.rodar(manter=7) == 0
    assert "[AVISO] BACKUP_DESTINO_EXTERNO não configurado" in _log_backup(sistema)


def test_com_destino_externo_copia_o_zip(sistema, monkeypatch, tmp_path):
    externo = tmp_path / "externo"
    externo.mkdir()
    monkeypatch.setenv("BACKUP_DESTINO_EXTERNO", str(externo))

    assert backup_auto.rodar(manter=7) == 0

    (local,) = (sistema / "Backups").glob("backup_*.zip")
    assert (externo / local.name).read_bytes() == local.read_bytes()
    assert not list(externo.glob("*.parcial"))


def test_destino_externo_inexistente_e_erro_sem_derrubar_o_backup_local(
        sistema, monkeypatch, tmp_path):
    desligado = tmp_path / "disco_desligado"
    monkeypatch.setenv("BACKUP_DESTINO_EXTERNO", str(desligado))

    assert backup_auto.rodar(manter=7) == 0

    assert len(_zips(sistema / "Backups")) == 1
    assert not desligado.exists()  # a pasta não é criada no lugar errado
    assert "[ERRO] cópia externa" in _log_backup(sistema)


# Interrupção à força — ADICIONADO em 07/12/2026 (Fase 2B). Em 07/12 às 08:37
# o backup morreu de uma vez (sem exceção, sem `finally`) e deixou em Backups/
# um .parcial vazio e a cópia de 966 MB do dados.db, com -wal e -shm. O teste
# mata de verdade um processo no meio do backup (os._exit), confere que os
# restos ficaram e que o backup seguinte os apaga.

_FILHO = """
import os, sqlite3, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import backup_auto
raiz = Path(sys.argv[1])
backup_auto.RAIZ = raiz
backup_auto.PASTA_BACKUP = raiz / "Backups"
backup_auto.ARQUIVO_STATUS = raiz / "Backups" / "status.json"

def morre_no_meio(origem, destino):
    src = sqlite3.connect(str(origem))
    dst = sqlite3.connect(str(destino))
    src.backup(dst)
    dst.execute("PRAGMA integrity_check").fetchone()
    os._exit(9)  # morte sem `finally`, como a de 07/12 às 08:37

backup_auto.backup_sqlite_consistente = morre_no_meio
backup_auto.rodar(manter=7)
"""


def test_backup_morto_no_meio_deixa_resto_e_o_seguinte_apaga(sistema):
    con = sqlite3.connect(sistema / "dados.db")
    con.execute("PRAGMA journal_mode=WAL")  # como o dados.db de produção
    con.close()
    r = subprocess.run([sys.executable, "-c", _FILHO, str(sistema), str(RAIZ)],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 9, r.stderr
    pasta = sistema / "Backups"
    restos = sorted(p.name for p in pasta.iterdir())
    assert any(n.endswith(".zip.parcial") for n in restos), restos
    assert any(n.startswith("tmp_") and n.endswith("_dados.db") for n in restos), restos

    assert backup_auto.rodar(manter=7) == 0

    assert sorted(p.name for p in pasta.iterdir() if p.name != "status.json") == _zips(pasta)
    (zip_bom,) = _zips(pasta)
    with zipfile.ZipFile(pasta / zip_bom) as zf:
        assert zf.testzip() is None
    assert "resto de backup interrompido apagado" in _log_backup(sistema)


def test_resto_de_backup_ainda_rodando_fica(sistema):
    """A tarefa do Windows e o boot da API podem rodar juntos: o temporário de
    um processo vivo é dele. Com mais de um dia é resto (o Windows reaproveita
    o número do processo)."""
    pasta = sistema / "Backups"
    pasta.mkdir()
    vivo = os.getppid()
    agora = datetime.now().strftime("%Y%m%d_%H%M%S")
    do_outro = [pasta / f"tmp_{agora}_{vivo}_dados.db",
                pasta / f"backup_{agora}_{vivo}.zip.parcial"]
    antigo = pasta / f"tmp_20261101_023700_{vivo}_dados.db"
    for p in do_outro + [antigo]:
        p.write_bytes(b"x")

    assert backup_auto.rodar(manter=7) == 0

    assert all(p.exists() for p in do_outro)
    assert not antigo.exists()
