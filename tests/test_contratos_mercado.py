"""Vencedores e preços no olho da aba Contratos (decisão do Luiz, 08/11/2026).

O PNCP deixava amarelo mais da metade dos pares do Nordeste (PB 203 de 285,
RN 143 de 175). As compras de dp_licitacao_itens do MESMO cliente agora entram
como achados — e a regra de cor continua uma só, a de `carregar_flags`.
Raiz genérica (EBSERH, Marinha, Exército...) só vale com nome parecido.
"""
import pytest

from services.dados_publicos import contratos_mercado as CM
from services.dados_publicos import licitacoes as L
from services.pncp_service import carregar_flags, carregar_flags_cache

SESAP = "08241754000145"
NAVAL = "00394502006428"           # HOSP NAVAL DE NATAL — raiz genérica (Marinha)
MARINHA = "00394502000144"
ONCO = "04307650000110"


def _contrato(conn, cnpj, orgao, pa, desc, vig="2027-12-31", ini="2025-03-01", uf="RN"):
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, principio_ativo, descricao,
                    vigencia, data_contrato, vl_total) VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("C" + cnpj[-4:] + pa[:3], cnpj, orgao, uf, pa, desc, vig, ini, 1000.0))


def _compra(conn, chave, *, orgao_cnpj, orgao, forn_cnpj, forn, preco, data, pa="TRASTUZUMABE",
            desc="TRASTUZUMABE DERUXTECANA 100 MG PO LIOFILIZADO FRASCO-AMPOLA", marca="", uf="RN",
            fonte="comprasgov_preco", esfera="E", qtd=10):
    conn.execute(
        """INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, orgao_cnpj, processo, modalidade, data,
           ano_mes, descricao, unidade_medida, quantidade, valor_unit_homologado, valor_total_homologado,
           fornecedor_cnpj, fornecedor_raiz, fornecedor_nome, moleculas, molecula_chave, marca, esfera,
           coletado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (uf, chave, fonte, orgao, orgao_cnpj, "92555006003872026", "Pregão", data, data[:7], desc, "FRASCO",
         qtd, preco, preco * qtd, forn_cnpj, forn_cnpj[:8], forn, pa, CM.chave_do_principio(pa), marca, esfera,
         "2026-11-08T10:00:00"))


@pytest.fixture
def db(db_vazio):
    L.garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    _contrato(conn, SESAP, "SECRETARIA DE ESTADO DA SAUDE PUBLICA", "TRASTUZUMABE",
              "ENHERTU TRASTUZUMABE DERUXTECANA 100 MG PO LIOF FA")
    _contrato(conn, NAVAL, "HOSP NAVAL DE NATAL", "TRASTUZUMABE", "ENHERTU TRASTUZUMABE DERUXTECANA 100 MG PO LIOF FA")
    conn.commit()
    conn.close()
    return db_vazio


def _flag(db, cnpj, pa="TRASTUZUMABE"):
    return carregar_flags(db).get(f"{cnpj}|{pa}")


def test_amarelo_vira_vermelho_com_compra_do_mesmo_cliente(db):
    conn = db.get_connection()
    _compra(conn, "pp1", orgao_cnpj=SESAP, orgao="ERN - SECRETARIA DE ESTADO DA SAÚDE PÚBLICA · UASG 925550",
            forn_cnpj="49460023000178", forn="DUBEM DISTRIBUICAO HOSPITALAR LTDA", preco=14000,
            data="2026-10-01", marca="DAIICHI SANKYO")
    conn.commit(); conn.close()
    f = _flag(db, SESAP)
    assert f["status"] == "CONCORRENTE" and f["fornecedor"].startswith("DUBEM")
    assert f["marca"] == "DAIICHI SANKYO" and f["fonte"].startswith("Compras.gov.br")
    assert f["preco_homologado"] == 14000 and f["posterior"] == 1
    assert f["itens"][0]["fonte"].startswith("Compras.gov.br") and f["itens"][0]["marca"] == "DAIICHI SANKYO"
    # e a chave por apresentação (a que a linha da tabela usa) também acende
    por_desc = [v for k, v in carregar_flags(db).items() if k.startswith(f"{SESAP}|TRASTUZUMABE|")]
    assert por_desc and por_desc[0]["status"] == "CONCORRENTE"


def test_vencedor_oncoprod_fica_verde(db):
    conn = db.get_connection()
    _compra(conn, "pp2", orgao_cnpj=SESAP, orgao="SESAP RN", forn_cnpj=ONCO, forn="ONCOPROD", preco=13200,
            data="2026-09-05")
    conn.commit(); conn.close()
    assert _flag(db, SESAP)["status"] == "NOSSO"


def test_compra_antes_do_marco_vai_para_o_historico(db):
    conn = db.get_connection()
    _compra(conn, "pp3", orgao_cnpj=SESAP, orgao="SESAP RN", forn_cnpj="49460023000178", forn="DUBEM",
            preco=15000, data="2025-02-10")
    conn.commit(); conn.close()
    f = _flag(db, SESAP)
    assert f["status"] != "CONCORRENTE"
    assert f["historico_total"] == 1 and f["historico"][0]["fonte"].startswith("Compras.gov.br")


def test_outro_orgao_nao_e_o_cliente(db):
    conn = db.get_connection()
    _compra(conn, "pp4", orgao_cnpj="24365710000183", orgao="UNIVERSIDADE FEDERAL DO RN", forn_cnpj="49460023000178",
            forn="DUBEM", preco=14000, data="2026-10-01")
    conn.commit(); conn.close()
    assert _flag(db, SESAP) is None


def test_raiz_generica_so_com_nome_parecido(db):
    conn = db.get_connection()
    _compra(conn, "pp5", orgao_cnpj=MARINHA, orgao="HOSPITAL NAVAL DE NATAL · UASG 787300",
            forn_cnpj="49460023000178", forn="DUBEM", preco=14000, data="2026-10-01")
    _compra(conn, "pp6", orgao_cnpj=MARINHA, orgao="COMANDO DO 3 DISTRITO NAVAL · UASG 787000",
            forn_cnpj="11222333000144", forn="OUTRA DISTRIBUIDORA", preco=9000, data="2026-10-20")
    conn.commit(); conn.close()
    f = _flag(db, NAVAL)
    assert f["fornecedor"] == "DUBEM", "a compra do Distrito Naval (mais nova) não é do hospital"
    assert {i["fornecedor"] for i in f["itens"]} == {"DUBEM"}


def test_outra_uf_nunca_entra(db):
    conn = db.get_connection()
    _compra(conn, "pp7", orgao_cnpj=SESAP, orgao="SESAP", forn_cnpj="49460023000178", forn="DUBEM",
            preco=14000, data="2026-10-01", uf="PB")
    conn.commit(); conn.close()
    assert _flag(db, SESAP) is None


def test_mesma_compra_do_pncp_nao_duplica(db):
    conn = db.get_connection()
    conn.execute("""INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente,
                    numero_controle, data_publicacao, posterior, status, fornecedor, cnpj_fornecedor,
                    preco_homologado, qtd_homologada, descricao_item, data_referencia)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (SESAP, "TRASTUZUMABE", "SESAP", "RN", "08241754000145-1-000387/2026", "2026-09-28", 1,
                  "CONCORRENTE", "DUBEM", "49460023000178", 14000, 10,
                  "TRASTUZUMABE DERUXTECANA 100 MG", "2025-03-01"))
    _compra(conn, "pp8", orgao_cnpj=SESAP, orgao="SESAP", forn_cnpj="49460023000178", forn="DUBEM",
            preco=14000, data="2026-10-01", marca="DAIICHI SANKYO")
    conn.commit(); conn.close()
    f = _flag(db, SESAP)
    assert f["achados"] == 1 and f["fonte"] == "PNCP"


def test_cache_das_flags_enxerga_compra_nova(db):
    antes = carregar_flags_cache(db)
    assert f"{SESAP}|TRASTUZUMABE" not in antes
    conn = db.get_connection()
    _compra(conn, "pp9", orgao_cnpj=SESAP, orgao="SESAP", forn_cnpj="49460023000178", forn="DUBEM",
            preco=14000, data="2026-10-01")
    conn.commit(); conn.close()
    assert carregar_flags_cache(db)[f"{SESAP}|TRASTUZUMABE"]["status"] == "CONCORRENTE"


def test_card_separa_cliente_de_outros_compradores(db):
    conn = db.get_connection()
    _compra(conn, "pa", orgao_cnpj=SESAP, orgao="SESAP", forn_cnpj="49460023000178", forn="DUBEM",
            preco=14000, data="2026-10-01", marca="DAIICHI SANKYO")
    _compra(conn, "pb", orgao_cnpj="24365710000183", orgao="HOSPITAL UNIVERSITARIO ONOFRE LOPES",
            forn_cnpj="07724173000444", forn="ROCHE", preco=12100, data="2026-08-01", esfera="F")
    conn.commit(); conn.close()
    m = CM.mercado_do_estado(db, "RN", "TRASTUZUMABE", SESAP, "SECRETARIA DE ESTADO DA SAUDE PUBLICA")
    assert [x["fornecedor"] for x in m["cliente"]] == ["DUBEM"] and m["cliente"][0]["marca"] == "DAIICHI SANKYO"
    assert [(x["fornecedor"], x["esfera"]) for x in m["outros"]] == [("ROCHE", "F")]
    assert m["total_estado"] == 2


def test_sem_tabela_de_vencedores_o_olho_segue_so_com_pncp(db_vazio):
    conn = db_vazio.get_connection()
    _contrato(conn, SESAP, "SESAP", "TRASTUZUMABE", "TRASTUZUMABE 100 MG")
    conn.commit(); conn.close()
    assert carregar_flags(db_vazio) == {}


def test_vinculo_aprovado_reconhece_o_publicador_de_outra_raiz(db_vazio):
    """O caso do Ceará: a SESA-CE assina como 07954571 e compra como ESTADO DO
    CEARÁ (07954480). Só o vínculo aprovado pelo Luiz faz a ponte."""
    from services import orgao_vinculos as V
    L.garantir_tabela(db_vazio)
    V.garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    _contrato(conn, "07954571000104", "SECR SAUDE ESTADO CEARA", "TRASTUZUMABE",
              "TRASTUZUMABE DERUXTECANA 100 MG PO LIOF FA", uf="CE")
    _compra(conn, "ce1", orgao_cnpj="07954480000179", orgao="ESTADO DO CEARA · UASG 240001",
            forn_cnpj="49460023000178", forn="DUBEM", preco=14000, data="2026-10-01", uf="CE")
    conn.commit(); conn.close()
    assert carregar_flags(db_vazio).get("07954571000104|TRASTUZUMABE") is None
    assert V.registrar(db_vazio, "07954571000104", "cnpj", "07954480000179", status="aprovado",
                       origem="humano", uf="CE", uf_candidato="CE", ufs_do_publicador=["CE"],
                       unidades_do_publicador=1)
    assert carregar_flags(db_vazio)["07954571000104|TRASTUZUMABE"]["fornecedor"] == "DUBEM"


def test_banco_sem_colunas_novas_ainda_funciona(db_vazio):
    """A aba Contratos pode abrir antes de Vencedores e preços criar marca/esfera."""
    conn = db_vazio.get_connection()
    conn.execute("""CREATE TABLE dp_licitacao_itens (uf TEXT, chave TEXT, fonte TEXT, orgao TEXT, orgao_cnpj TEXT,
                    processo TEXT, numero_licitacao TEXT, modalidade TEXT, numero_controle_pncp TEXT, data TEXT,
                    descricao TEXT, unidade_medida TEXT, quantidade REAL, valor_unit_homologado REAL,
                    valor_total_homologado REAL, fornecedor_cnpj TEXT, fornecedor_raiz TEXT, fornecedor_nome TEXT,
                    molecula_chave TEXT, coletado_em TEXT)""")
    _contrato(conn, SESAP, "SESAP", "TRASTUZUMABE", "TRASTUZUMABE DERUXTECANA 100 MG PO LIOF FA")
    conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, orgao_cnpj, data, descricao, quantidade, "
                 "valor_unit_homologado, fornecedor_cnpj, fornecedor_raiz, fornecedor_nome, molecula_chave) "
                 "VALUES ('RN','x','pb_compras','SESAP',?, '2026-10-01','TRASTUZUMABE 100 MG',1,14000,"
                 "'49460023000178','49460023','DUBEM',?)", (SESAP, CM.chave_do_principio("TRASTUZUMABE")))
    conn.commit(); conn.close()
    assert carregar_flags(db_vazio)[f"{SESAP}|TRASTUZUMABE"]["fornecedor"] == "DUBEM"


def test_vinculo_de_unidade_vale_so_para_aquela_unidade(db_vazio):
    """Vínculo aprovado por UASG não abre o CNPJ âncora inteiro (Estado do Ceará: 252 unidades)."""
    from services import orgao_vinculos as V
    L.garantir_tabela(db_vazio)
    V.garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    _contrato(conn, "07954571000104", "SECR SAUDE ESTADO CEARA", "TRASTUZUMABE",
              "TRASTUZUMABE DERUXTECANA 100 MG PO LIOF FA", uf="CE")
    conn.execute("""INSERT INTO orgao_vinculos (cnpj_alvo, tipo, valor, ancora_cnpj, status, ativo, origem)
                    VALUES ('07954571000104','uasg','943001','07954480000179','aprovado',1,'humano')""")
    # compra da unidade vinculada (processo começa pela UASG) e de outra unidade do mesmo CNPJ
    _compra(conn, "ce1", orgao_cnpj="07954480000179", orgao="GOVERNO DO ESTADO DO CEARA · UASG 943001",
            forn_cnpj="49460023000178", forn="DUBEM", preco=14000, data="2026-09-01", uf="CE")
    conn.execute("UPDATE dp_licitacao_itens SET processo='94300106000012026' WHERE chave='ce1'")
    _compra(conn, "ce2", orgao_cnpj="07954480000179", orgao="POLICIA MILITAR DO CEARA · UASG 943010",
            forn_cnpj="11222333000144", forn="OUTRA", preco=9000, data="2026-10-01", uf="CE")
    conn.execute("UPDATE dp_licitacao_itens SET processo='94301006000012026' WHERE chave='ce2'")
    conn.commit(); conn.close()
    f = carregar_flags(db_vazio)["07954571000104|TRASTUZUMABE"]
    assert f["fornecedor"] == "DUBEM" and {i["fornecedor"] for i in f["itens"]} == {"DUBEM"}
