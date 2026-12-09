"""scripts/limpar_itens_nao_medicamento.py (09/12/2026) — em banco temporário."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import limpar_itens_nao_medicamento as L  # noqa: E402

CONTROLE = "15126437000305-1-004814/2026"
CHAVE = "15126437000305-2026-4814"


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / "t.db")
    for t in ("pncp_oportunidades", "pncp_prospeccao"):
        c.execute(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, numero_controle TEXT, "
                  "principio_ativo TEXT, titulo TEXT, objeto TEXT, descricao_item TEXT)")
    c.execute("CREATE TABLE pncp_cruzamentos (id INTEGER PRIMARY KEY, principio_ativo TEXT, "
              "descricao_item TEXT)")
    c.execute("CREATE TABLE pncp_itens_cache (chave TEXT PRIMARY KEY, itens TEXT)")
    return c


def _linha(c, id_, desc, objeto="materiais de laboratório", pa="CIPROFLOXACINO",
           controle=CONTROLE, tabela="pncp_oportunidades"):
    c.execute(f"INSERT INTO {tabela} VALUES (?,?,?,?,?,?)",
              (id_, controle, pa, "", objeto, desc))


def _cache(c, *descs):
    c.execute("INSERT INTO pncp_itens_cache VALUES (?,?)", (CHAVE, json.dumps(
        [{"numeroItem": n, "descricao": d, "materialOuServico": "M"}
         for n, d in enumerate(descs, 1)])))


LAB = "Antibiograma princípio ativo: ciprofloxacino, dosagem: 5"
REMEDIO = "CIPROFLOXACINO 500 MG COMPRIMIDO"


def _acoes(plano, tabela="pncp_oportunidades"):
    return {i: a for i, a, _ in plano[tabela]}


def test_remove_quando_so_ha_antibiograma(conn):
    _linha(conn, 1, LAB)
    _cache(conn, LAB)
    assert _acoes(L.planejar(conn)) == {1: "remover"}


def test_mantem_quando_outro_item_do_edital_e_medicamento(conn):
    _linha(conn, 1, LAB)
    _cache(conn, LAB, REMEDIO)
    assert _acoes(L.planejar(conn)) == {1: "manter"}


def test_mantem_quando_o_objeto_cita_a_molecula(conn):
    _linha(conn, 1, LAB, objeto="aquisição de ciprofloxacino")
    _cache(conn, LAB)
    assert _acoes(L.planejar(conn)) == {1: "manter"}


def test_mantem_sem_cache_de_itens(conn):
    _linha(conn, 1, LAB)
    assert _acoes(L.planejar(conn)) == {1: "manter"}


def test_nao_mexe_em_medicamento(conn):
    _linha(conn, 1, REMEDIO)
    _cache(conn, REMEDIO)
    assert L.planejar(conn)["pncp_oportunidades"] == []


def test_cruzamentos_remove_o_item_que_nao_e_medicamento(conn):
    conn.execute("INSERT INTO pncp_cruzamentos VALUES (1,'CICLOSPORINA','DOSAGEM DE CICLOSPORINA')")
    conn.execute("INSERT INTO pncp_cruzamentos VALUES (2,'CICLOSPORINA','CICLOSPORINA 100 MG CAPSULA')")
    assert _acoes(L.planejar(conn), "pncp_cruzamentos") == {1: "remover"}


def test_aplicar_apaga_so_o_planejado_e_guarda_backup(conn, tmp_path):
    _linha(conn, 1, LAB)
    _linha(conn, 2, REMEDIO)
    _cache(conn, LAB, REMEDIO)
    conn.execute("INSERT INTO pncp_cruzamentos VALUES (1,'X','DOSAGEM DE FIBRINOGENIO')")
    destino = tmp_path / "bk" / "removidas.db"
    plano = L.planejar(conn)
    # a linha 1 tem outro item bom no cache (REMEDIO) → fica; só o cruzamento sai
    assert _acoes(plano) == {1: "manter"}
    apagadas = L.aplicar(conn, plano, destino)
    assert apagadas["pncp_oportunidades"] == 0 and apagadas["pncp_cruzamentos"] == 1
    assert conn.execute("SELECT COUNT(*) FROM pncp_oportunidades").fetchone()[0] == 2
    bk = sqlite3.connect(destino)
    assert bk.execute("SELECT descricao_item FROM pncp_cruzamentos").fetchall() == [
        ("DOSAGEM DE FIBRINOGENIO",)]
    assert [r[1] for r in bk.execute("PRAGMA table_info(pncp_cruzamentos)")] == [
        "id", "principio_ativo", "descricao_item"]


def test_aplicar_remove_linha_sem_item_bom(conn, tmp_path):
    _linha(conn, 1, LAB)
    _cache(conn, LAB)
    apagadas = L.aplicar(conn, L.planejar(conn), tmp_path / "r.db")
    assert apagadas["pncp_oportunidades"] == 1
    assert conn.execute("SELECT COUNT(*) FROM pncp_oportunidades").fetchone()[0] == 0
    assert sqlite3.connect(tmp_path / "r.db").execute(
        "SELECT COUNT(*) FROM pncp_oportunidades").fetchone()[0] == 1
