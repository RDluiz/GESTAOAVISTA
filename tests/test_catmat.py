"""
Tarefa B1 (10/11/2026) — remoção das tabelas mortas `catmat_itens` e `catmat_pdm`
(substituídas por `dp_catalogo_item` e `dp_catalogo_pdm` em `services/dados_publicos/catalogo.py`).

O que esta suíte prova:
  1. Em `db_vazio`, `catmat_itens` e `catmat_pdm` NÃO existem em `sqlite_master`;
  2. Um banco legado que ainda tenha `catmat_itens` e `catmat_pdm`, ao passar pelo
     `DatabaseManager`, fica sem elas (`DROP TABLE IF EXISTS`);
  3. A normalização compartilhada (`molecula_norm`) para nomes do catálogo continua íntegra.
"""
import sqlite3

from database import DatabaseManager
from services import molecula_norm as mn


# ADICIONADO em 10/11/2026 (Tarefa B1): garante ausência de catmat_itens e catmat_pdm
def test_catmat_tabelas_mortas_nao_existem_em_db_vazio(db_vazio):
    conn = db_vazio.get_connection()
    try:
        tabelas = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('catmat_itens', 'catmat_pdm')"
            ).fetchall()
        }
        assert tabelas == set()
    finally:
        conn.close()


def test_database_manager_remove_catmat_itens_e_catmat_pdm_existentes(tmp_path):
    caminho = tmp_path / "legado_catmat.db"
    conn = sqlite3.connect(str(caminho))
    try:
        conn.execute("CREATE TABLE catmat_itens (codigo_item INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE catmat_pdm (codigo_pdm INTEGER PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()

    db = DatabaseManager(str(caminho))
    conn2 = db.get_connection()
    try:
        tabelas = {
            r[0]
            for r in conn2.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('catmat_itens', 'catmat_pdm')"
            ).fetchall()
        }
        assert tabelas == set()
    finally:
        conn2.close()


# ── A normalização compartilhada (R4) ────────────────────────────────────

def test_sal_depois_do_nome_casa_com_sal_antes(db_vazio):
    """O caso que motivou a R4: o catálogo escreve o sal DEPOIS."""
    for nosso, deles in (("MESILATO DE DOXAZOSINA", "DOXAZOSINA MESILATO"),
                         ("CLORIDRATO DE METFORMINA", "METFORMINA CLORIDRATO"),
                         ("SULFATO DE ATROPINA", "ATROPINA SULFATO"),
                         ("SUCCINATO DE METOPROLOL", "METOPROLOL SUCCINATO")):
        assert mn.base_lista(mn.norm(nosso)) == mn.base_lista(mn.norm(deles))
