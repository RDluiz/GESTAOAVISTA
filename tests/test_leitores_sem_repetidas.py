"""Todos os leitores de dp_licitacao_itens contam a mesma compra uma vez (15/12/2026).
Antes: só a ficha de molécula deduplicava; Mercado, Vencedores e Preços e o PNCP somavam a compra em dobro
quando ela vinha do Compras.gov (PNCP) E da pesquisa de preço (CE 72 itens, RN 19, MA 3, PB 0)."""
import pytest

from services.dados_publicos import contratos_mercado as CM
from services.dados_publicos import licitacoes as L

ID1 = "92530205000792026"
ID2 = "92530205000802026"


@pytest.fixture
def db(db_vazio):
    L.garantir_tabela(db_vazio)
    return db_vazio


def _item(db, chave, fonte, raiz="33333333", uf="PB", mol="ACALABRUTINIBE", data="2026-06-10"):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, data, descricao, fornecedor_raiz, "
                     "fornecedor_nome, moleculas, molecula_chave, quantidade, valor_unit_homologado, "
                     "valor_total_homologado) VALUES (?,?,?,'ORG',?,'X',?,'FORN',?,?,10,5.0,50.0)",
                     (uf, chave, fonte, data, raiz, mol, mol))
    conn.close()


def _par_repetido(db, **kw):
    _item(db, f"cg{ID1}00001", "compras_gov", **kw)
    _item(db, f"pp{ID1}00001-33333333", "comprasgov_preco", **kw)


def test_mercado_conta_a_compra_uma_vez(db):
    _par_repetido(db)
    conn = db.get_connection()
    try:
        r = CM._linhas(conn, None)
    finally:
        conn.close()
    assert len(r[("PB", "ACALABRUTINIBE")]) == 1


def test_listar_conta_uma_vez_e_o_total_bate(db):
    _par_repetido(db)
    r = L.listar(db, {})
    assert r["total"] == 1 and len(r["linhas"]) == 1 and r["resumo"]["itens"] == 1
    assert r["resumo"]["valor"] == 50.0


def test_vencedores_por_chave_uma_vez(db):
    _par_repetido(db)
    assert L.vencedores_por_chave(db, {("PB", "ACALABRUTINIBE")})[("PB", "ACALABRUTINIBE")]["vezes"] == 1


def test_escopo_de_uf_continua(db):
    _par_repetido(db)
    conn = db.get_connection()
    try:
        assert CM._linhas(conn, ["SP"]) == {}
    finally:
        conn.close()
    assert L.listar(db, {"uf": "SP"})["total"] == 0
    assert L.vencedores_por_chave(db, {("SP", "ACALABRUTINIBE")}) == {}


def test_acalabrutinibe_pb_continua_com_as_duas_compras(db):
    # pregão 79/2026 (Compras.gov) e a compra 103/2026 do portal da PB: compras diferentes, SEM par provado
    _item(db, f"cg{ID1}00001", "compras_gov")
    _item(db, "pbcompras-103-2026-item1", "pb_compras")
    conn = db.get_connection()
    try:
        assert len(CM._linhas(conn, None)[("PB", "ACALABRUTINIBE")]) == 2
    finally:
        conn.close()
    assert L.listar(db, {})["total"] == 2
    assert L.vencedores_por_chave(db, {("PB", "ACALABRUTINIBE")})[("PB", "ACALABRUTINIBE")]["vezes"] == 2


def test_so_o_par_prova_repeticao_outra_compra_fica(db):
    _par_repetido(db)
    _item(db, f"pp{ID2}00001-33333333", "comprasgov_preco")          # outra compra: só existe na pesquisa de preço
    assert L.listar(db, {})["total"] == 2
