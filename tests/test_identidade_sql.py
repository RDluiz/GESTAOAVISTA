"""Filtro SQL de repetidas entre fontes (15/12/2026): a mesma regra de `identidade_compra.deduplicar`,
mas para os leitores que somam/listam direto no SQL (Mercado, Vencedores e Preços, PNCP).
Medido no banco real (somente leitura): o filtro tira 1.016 linhas de 145.429 (0,46 s)."""
import pytest

from services import identidade_compra as I

ID1 = "92530205000792026"          # 17 dígitos: UASG 6 + modalidade 2 + nº 5 + ano 4
ID2 = "92530205000802026"


@pytest.fixture
def conn(db_vazio):
    from services.dados_publicos import licitacoes
    licitacoes.garantir_tabela(db_vazio)
    return db_vazio.get_connection()


def _item(conn, chave, fonte, raiz="33333333"):
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, data, descricao, fornecedor_raiz, "
                     "moleculas, molecula_chave, quantidade, valor_unit_homologado) "
                     "VALUES ('PB',?,?,'ORG','2026-06-10','X',?,'ACALABRUTINIBE','ACALABRUTINIBE',10,5.0)",
                     (chave, fonte, raiz))


def _sobra(conn, alias=""):
    q = f"SELECT chave FROM dp_licitacao_itens {alias} WHERE {I.sem_repetidas(alias)} ORDER BY chave"
    return [r[0] for r in conn.execute(q)]


def test_filtro_tira_so_a_repetida_do_comprasgov_preco(conn):
    _item(conn, f"cg{ID1}00001", "compras_gov")
    _item(conn, f"pp{ID1}00001-33333333", "comprasgov_preco")
    assert _sobra(conn) == [f"cg{ID1}00001"]


def test_mesmo_idcompra_item_com_fornecedor_diferente_fica(conn):
    _item(conn, f"cg{ID1}00001", "compras_gov", raiz="33333333")
    _item(conn, f"pp{ID1}00001-44444444", "comprasgov_preco", raiz="44444444")
    assert len(_sobra(conn)) == 2


def test_linha_sem_fornecedor_nunca_sai(conn):
    _item(conn, f"cg{ID1}00001", "compras_gov", raiz="")
    _item(conn, f"pp{ID1}00001-", "comprasgov_preco", raiz="")
    assert len(_sobra(conn)) == 2


def test_alias_prefixa_as_colunas(conn):
    _item(conn, f"cg{ID1}00001", "compras_gov")
    _item(conn, f"pp{ID1}00001-33333333", "comprasgov_preco")
    assert _sobra(conn, "i") == [f"cg{ID1}00001"]
    assert "i.fonte" in I.sem_repetidas("i") and "i.chave" in I.sem_repetidas("i")


def test_paridade_com_deduplicar(conn):
    casos = [
        (f"cg{ID1}00001", "compras_gov", "33333333"), (f"pp{ID1}00001-33333333", "comprasgov_preco", "33333333"),
        (f"cg{ID1}00002", "compras_gov", "33333333"), (f"pp{ID1}00002-44444444", "comprasgov_preco", "44444444"),
        (f"pp{ID2}00001-33333333", "comprasgov_preco", "33333333"), (f"cg{ID2}00009", "compras_gov", "33333333"),
    ]
    for chave, fonte, raiz in casos:
        _item(conn, chave, fonte, raiz)
    linhas = [{"fonte_bruta": f, "id_item": I.id_do_item(f, c, r)} for c, f, r in casos]
    mantidas, removidas = I.deduplicar(linhas)
    assert len(removidas) == 1                      # só o par (ID1, item 1, raiz 3333...)
    assert len(_sobra(conn)) == len(mantidas) == len(casos) - 1


def test_tabela_sem_linhas_nao_quebra(conn):
    assert _sobra(conn) == []
