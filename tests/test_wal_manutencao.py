"""A manutenção diária não pode deixar o WAL do tamanho do banco (14/12/2026).

Medido em produção: dados.db 985 MB e dados.db-wal 996 MB. O VACUUM diário
regravava o banco inteiro no WAL, quase sempre para economizar 0%, e nada
esvaziava o arquivo depois.
"""
import os
import sqlite3


def _encher(db, linhas=2000):
    with sqlite3.connect(db.db_path) as c:
        c.execute("CREATE TABLE IF NOT EXISTS lastro (x BLOB)")
        c.executemany("INSERT INTO lastro VALUES (?)", [(os.urandom(4000),) for _ in range(linhas)])


def _wal(db):
    caminho = db.db_path + "-wal"
    return os.path.getsize(caminho) if os.path.exists(caminho) else 0


def test_otimizar_deixa_o_wal_vazio_com_o_banco_aberto(db_vazio):
    _encher(db_vazio)
    aberta = sqlite3.connect(db_vazio.db_path)  # a API no ar: o WAL não some sozinho
    aberta.execute("SELECT COUNT(*) FROM lastro").fetchone()
    try:
        assert db_vazio.otimizar_banco()["ok"]
        assert _wal(db_vazio) == 0
    finally:
        aberta.close()


def test_rotina_nao_regrava_o_banco_sem_espaco_a_recuperar(db_vazio):
    assert db_vazio.otimizar_banco()["ok"]  # liga o auto_vacuum (precisa de um VACUUM)
    _encher(db_vazio)
    r = db_vazio.otimizar_banco(forcar=False)
    assert r["ok"] and r["compactou"] is False


def test_rotina_compacta_quando_ha_mais_de_10_por_cento_livre(db_vazio):
    assert db_vazio.otimizar_banco()["ok"]
    _encher(db_vazio)
    with sqlite3.connect(db_vazio.db_path) as c:
        c.execute("DELETE FROM lastro")
    antes = db_vazio._get_db_size()
    r = db_vazio.otimizar_banco(forcar=False)
    assert r["compactou"] is True
    assert db_vazio._get_db_size() < antes


def test_botao_da_tela_compacta_sempre(db_vazio):
    assert db_vazio.otimizar_banco()["ok"]
    assert db_vazio.otimizar_banco()["compactou"] is True


def test_a_rotina_diaria_pede_para_nao_forcar():
    from pathlib import Path
    fonte = (Path(__file__).resolve().parents[1] / "web/backend/app/rotinas.py").read_text(encoding="utf-8")
    assert "otimizar_banco(forcar=False)" in fonte
