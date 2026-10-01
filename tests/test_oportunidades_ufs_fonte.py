"""Várias UFs de uma vez e origem escolhida — pedido do Luiz, 11/09/2026.

    "aqui em oportunidades, eu quero fazer algo parecido com esse q tem em
     prospecção! Para poder selecionar UFs, somente aquilo que temos contrato
     ou alguma especificidade q eu queria"

Duas coisas mudaram:

1. O filtro de UF era UMA UF num campo de texto (`uf = ?`). O setor dele é um
   bloco de estados: uma por vez não responde "o que está aberto no MEU setor".
   Agora aceita 'CE;BA;PE' e vira `uf IN (...)`.

2. A varredura sempre usava a lista de prioritários (ou carteira + REME, quando
   não havia lista) e não dava para escolher. Agora tem origem — e "nossos
   contratos" RESPEITA as UFs marcadas, que é o "somente aquilo que temos
   contrato" que ele pediu.

Sutileza que estava errada antes: qualquer fonte diferente de 'prioritarios'
caía no MESMO conjunto (contratos + REME juntos). Escolher "nossos contratos"
traria a REME junto e o número na tela não bateria com o que seria varrido.
"""
import pytest

from services.oportunidades_service import (
    _ufs_do_filtro, contagens_por_fonte, contar, moleculas_alvo)


@pytest.mark.parametrize("entrada,esperado", [
    ("CE", ["CE"]),
    ("CE;BA;PE", ["CE", "BA", "PE"]),
    ("ce, ba", ["CE", "BA"]),
    ("CE BA", ["CE", "BA"]),
    (["ce", "CE", "ba"], ["CE", "BA"]),   # sem duplicata, ordem preservada
    ("", []), (None, []), ("  ;; ", []),
])
def test_separadores_aceitos_no_filtro_de_uf(entrada, esperado):
    assert _ufs_do_filtro(entrada) == esperado


@pytest.fixture
def base(db_vazio):
    conn = db_vazio.get_connection()
    for uf, pa in (("CE", "PEMBROLIZUMABE"), ("BA", "RITUXIMABE"),
                   ("SP", "TRASTUZUMABE"), ("PE", "NIVOLUMABE")):
        conn.execute("""INSERT INTO pncp_oportunidades
                        (numero_controle, principio_ativo, orgao, uf,
                         encerramento_proposta, ja_cliente)
                        VALUES (?,?,?,?,?,?)""",
                     (f"C-{uf}", pa, f"ORGAO {uf}", uf, "2099-12-31", 0))
        conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                        principio_ativo, descricao, vigencia, data_contrato, vl_total)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                     (f"K-{uf}", f"0000000000{uf}", f"ORGAO {uf}", uf, pa,
                      f"{pa} 100MG", "2026-12-31", "2026-01-01", 1000.0))
    conn.commit(); conn.close()
    return db_vazio


def test_uma_uf_continua_funcionando(base):
    assert contar(base, uf="CE") == 1


def test_varias_ufs_de_uma_vez(base):
    assert contar(base, uf="CE;BA") == 2
    assert contar(base, uf="CE;BA;PE") == 3
    assert contar(base, uf="") == 4, "vazio = todas"


def test_uf_inexistente_nao_traz_nada(base):
    assert contar(base, uf="ZZ") == 0


def test_nossos_contratos_respeita_as_ufs(base):
    """O 'somente aquilo que temos contrato' do pedido."""
    todas = moleculas_alvo(base, fonte="carteira", limite=1000)
    nordeste = moleculas_alvo(base, fonte="carteira", ufs=["CE", "BA"], limite=1000)
    assert "TRASTUZUMABE" in todas, "SP está na carteira nacional"
    assert "TRASTUZUMABE" not in nordeste, "mas não em CE/BA"
    assert set(nordeste) == {"PEMBROLIZUMABE", "RITUXIMABE"}


def test_fontes_nao_se_misturam(db_vazio):
    """Antes, 'carteira' trazia a REME junto e o número da tela mentia."""
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("K1", "1", "ORGAO", "CE", "PEMBROLIZUMABE", "X", "2026-12-31",
                  "2026-01-01", 1.0))
    conn.execute("INSERT INTO reme_itens (dcb_base) VALUES (?)", ("AMOXICILINA",))
    conn.commit(); conn.close()

    carteira = moleculas_alvo(db_vazio, fonte="carteira", limite=1000)
    reme = moleculas_alvo(db_vazio, fonte="reme", limite=1000)
    assert carteira == ["PEMBROLIZUMABE"]
    assert reme == ["AMOXICILINA"]
    assert moleculas_alvo(db_vazio, fonte="auto", limite=1000) == [
        "AMOXICILINA", "PEMBROLIZUMABE"], "auto continua somando as duas"


def test_contagens_por_fonte_traz_as_tres(base):
    """A tela mostra o tamanho ANTES de disparar — cada molécula é uma consulta."""
    c = contagens_por_fonte(base)
    assert set(c) == {"carteira", "prioritarios", "reme"}
    assert c["carteira"] == 4
    assert contagens_por_fonte(base, ufs=["CE", "BA"])["carteira"] == 2


# ── A LISTAGEM também segue a origem (11/09/2026) ───────────────────────────
# "A varredura deve seguir esses filtros, mas acho que tbm o filtro para ver os
#  lançamentos pode seguir tbm!"
#
# Recorta as disputas às moléculas daquela origem: "o que está aberto, das
# moléculas que eu já vendo no meu setor". 'auto'/vazio NÃO recorta — senão o
# usuário perderia a visão geral sem perceber.

def test_listagem_sem_fonte_mostra_tudo(base):
    assert contar(base, fonte=None) == 4
    assert contar(base, fonte="auto") == 4, "'auto' não recorta"
    assert contar(base, fonte="") == 4


def test_listagem_recortada_pela_carteira_da_uf(base):
    """A disputa de SP existe, mas não está na carteira de CE/BA."""
    from services.oportunidades_service import contar as _contar
    assert _contar(base, uf="CE;BA", fonte="carteira") == 2
    assert _contar(base, uf="SP", fonte="carteira") == 1, "em SP, TRASTUZUMABE é da carteira"


def test_origem_sem_molecula_nenhuma_nao_mostra_a_base_inteira(db_vazio):
    """Lista vazia ≠ sem filtro. O contrário exibiria tudo como se fosse o recorte."""
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO pncp_oportunidades
                    (numero_controle, principio_ativo, orgao, uf,
                     encerramento_proposta, ja_cliente)
                    VALUES (?,?,?,?,?,?)""",
                 ("C1", "PEMBROLIZUMABE", "ORGAO", "CE", "2099-12-31", 0))
    conn.commit(); conn.close()
    assert contar(db_vazio, fonte=None) == 1
    assert contar(db_vazio, fonte="reme") == 0, "REME vazia: nada casa, e não é 'tudo'"


def test_resumo_e_listagem_usam_o_mesmo_recorte(base):
    """Defeito 3 (08/09): o cartão nunca pode anunciar total diferente da tabela."""
    from services.oportunidades_service import carregar, resumo
    _df, total = carregar(base, uf="CE;BA", fonte="carteira")
    r = resumo(base, uf="CE;BA", fonte="carteira")
    assert total == contar(base, uf="CE;BA", fonte="carteira") == 2
    assert r["total"] == 2, "o cartão conta o mesmo que a tabela"


def test_in_em_blocos_aguenta_lista_grande(db_vazio):
    """A REME tem 620 moléculas; o SQLite limita variáveis por consulta."""
    from services.oportunidades_service import _clausula_em_blocos
    valores = [f"MOL{i:04d}" for i in range(1500)]
    sql, params = _clausula_em_blocos("UPPER(principio_ativo)", valores)
    assert len(params) == 1500
    assert sql.count(" OR ") == 3, "1500 / 400 = 4 blocos"
    conn = db_vazio.get_connection()
    conn.execute(f"SELECT COUNT(*) FROM pncp_oportunidades WHERE {sql}", params).fetchone()
    conn.close()
