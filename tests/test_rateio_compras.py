"""Rateio do valor das compras entre moléculas (ajuste C de 28/10/2026).

A NE real de 20/01/2025 tem TOCILIZUMABE 400MG/20ML e OCRELIZUMABE 300MG/10ML,
um vial de cada, e valor de R$ 2.764.656,24. O rateio por quantidade sozinho
daria 50/50; o teste usa os preços de referência dos nossos contratos e exige
as frações ~9,50% / ~90,50%.
"""
import json

import pytest

from services.dados_publicos import comum, consultas, pb, repositorio

NE_REAL = (
    "- AQUISICAO DE ACTEMRA 400 MG/ 20 ML 1 VIAL IV BR. PRINCIPIO ATIVO: "
    "TOCILIZUMABE 400 MG/20 ML. MARCA: ROCHE. PROCEDENCIA: JAPAO. - OCREVUS 300 MH / 10 ML. "
    "1 VIAL IV BR. PRINCIPIO ATIVO: OCRELIZUMABE 300 MG/10 ML. MARCA: ROCHE. PROCEDENCIA: ALEMANHA. "
    "PARA ATENDER AOS USUARIOS, DEMANDA JUDICIAL. CONFORME ESPECIFICACOES NOS ITENS 3 E 5."
)


@pytest.fixture
def dbr(db_vazio):
    repositorio.garantir_tabelas(db_vazio)
    conn = db_vazio.get_connection()
    with conn:
        for mol, lab in (("TOCILIZUMABE", "ROCHE"), ("OCRELIZUMABE", "ROCHE"),
                         ("PRODUTOA", "LABA"), ("PRODUTOB", "LABB")):
            conn.execute("INSERT INTO produtos_prioritarios (nome, molecula, principio_ativo, laboratorio) "
                         "VALUES (?,?,?,?)", (mol, mol, mol, lab))
        # referências reais da NE (a escolhida pelo rateio é a mais próxima
        # para trás, na mesma UF quando existe)
        conn.executemany(
            """INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, modalidade, data_contrato,
                vigencia, item, descricao, principio_ativo, laboratorio, qtd_contratada,
                valor_unt, vl_total, faturado, saldo)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                ("14469-05-2026", "00.000.000/0001-00", "ESTADO DO RS", "RS", "PREGÃO ELETRÔNICO",
                 "2026-05-11", "2026-08-11 00:00:00", "1", "ACTEMRA 400MG 20ML SL DIL INF IV",
                 "TOCILIZUMABE", "ROCHE", 10, 3607.47, 36074.7, 0, 10),
                ("6854-09-2024", "00.000.000/0002-00", "SECR MUNIC DE SAUDE DE JO", "PB", "PREGÃO ELETRÔNICO",
                 "2024-09-16", "2025-03-16 00:00:00", "110093", "OCREVUS 300MG 10ML SL INFUS IV",
                 "OCRELIZUMABE", "ROCHE", 10, 34380.01, 343800.1, 0, 10),
            ])
    conn.close()
    repositorio.reconstruir_precos(db_vazio)
    return db_vazio


def _ne(num, data, desc, valor, processo="SES-PRC-2025/1"):
    return {"codigoOrgao": 250001, "codigoUnidade": "25101", "numeroEmpenho": num,
            "dataEmpenho": data, "cpfCnpj": "33009945000100", "nomeCredor": "ROCHE",
            "valorEmpenhado": valor, "valorPago": 0, "descricaoEmpenho": desc,
            "processo": processo, "nomeSituacaoNE": "INTERNO"}


def _gravar(dbr, *linhas):
    cat = repositorio.carregar_catalogo(dbr)
    compras = [pb.compra_de_empenho(x, 91, "SES-PB") for x in linhas]
    return repositorio.gravar(dbr, compras, [], [comum.RelatorioMes("PB", "2025-01", "pb_empenhos")], cat)


def test_rateio_da_ne_real_usa_preco_de_referencia(dbr):
    _gravar(dbr, _ne("1", "2025-01-20", NE_REAL, 2764656.24))
    conn = dbr.get_connection()
    row = conn.execute(
        """SELECT rateio_json, rateio_base, rateio_estimado, moleculas FROM dp_compras
           WHERE tipo='empenho' AND descricao LIKE '%OCRELIZUMABE%'""").fetchone()
    conn.close()
    j = json.loads(row[0])
    assert row[1] == "preco_referencia" and row[2] == 1
    assert j["fracoes"]["TOCILIZUMABE"] == pytest.approx(0.094965, abs=1e-4)
    assert j["fracoes"]["OCRELIZUMABE"] == pytest.approx(0.905035, abs=1e-4)
    rt = j["referencias"]["TOCILIZUMABE"]
    ro = j["referencias"]["OCRELIZUMABE"]
    assert (rt["preco"], rt["data"], rt["uf"]) == (3607.47, "2026-05-11", "RS")
    assert (ro["preco"], ro["data"], ro["uf"]) == (34380.01, "2024-09-16", "PB")

    p = consultas.painel(dbr, {"uf": "PB", "molecula": "TOCILIZUMABE"})
    assert p["rateio"]["nes"] == 1
    assert p["rateio"]["valor"] == pytest.approx(2764656.24)
    assert p["rateio"]["bases"].get("preco_referencia") == 1


def _mais_contrato(dbr, num, preco, dose="400MG 20ML", data="2025-01-10"):
    conn = dbr.get_connection()
    with conn:
        conn.execute("""INSERT INTO contratos
            (contrato, cnpj, orgao, uf_cliente, modalidade, data_contrato, vigencia,
             item, descricao, principio_ativo, laboratorio, qtd_contratada, valor_unt,
             vl_total, faturado, saldo)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (num, "00.000.000/0003-00", "ESTADO DO RS", "RS", "PREGÃO ELETRÔNICO",
                      data, "2027-12-31 00:00:00", num, f"ACTEMRA {dose}",
                      "TOCILIZUMABE", "ROCHE", 100, preco, 100 * preco, 0, 100))
    conn.close()


def test_outlier_marcado_nao_apagado_e_mediana_por_dose(dbr):
    _mais_contrato(dbr, "X1", 3000.0)
    _mais_contrato(dbr, "X2", 3600.0)
    _mais_contrato(dbr, "X3", 3700.0)
    _mais_contrato(dbr, "X4", 500000.0)          # outlier da dose 400
    _mais_contrato(dbr, "X5", 7000.0, dose="800MG 40ML")
    p = repositorio.reconstruir_precos(dbr)
    conn = dbr.get_connection()
    total = conn.execute("SELECT COUNT(*) FROM dp_preco_referencia").fetchone()[0]
    outliers = conn.execute("SELECT COUNT(*) FROM dp_preco_referencia WHERE outlier=1").fetchone()[0]
    preco_out = conn.execute(
        "SELECT price, motivo_outlier FROM dp_preco_referencia WHERE price=?", (500000.0,)).fetchone()
    conn.close()
    assert total == p["referencias"] and total == 7
    assert outliers == p["outliers"] == 1
    assert preco_out == (500000.0, "preco_10x_mediana")

    from services import apresentacao as A
    from services.dados_publicos import rateio
    precos = repositorio._carregar_precos(dbr.get_connection())
    ref = rateio.melhor_referencia(
        precos[rateio.chave("TOCILIZUMABE")], "PB",
        A.analisar("TOCILIZUMABE 800MG 40ML 1 VIAL"), __import__("datetime").date(2025, 1, 20))
    assert ref["dose_mg"] == 800.0 and ref["price"] == 7000.0


def test_preco_praticado_vence_pca_estimado(dbr):
    conn = dbr.get_connection()
    with conn:
        conn.execute("""INSERT INTO dp_pca_itens
            (cnpj, ano, sequencial, numero_item, uf, orgao, unidade, descricao,
             classificacao_cod, classificacao_nome, categoria, unidade_fornecimento,
             quantidade, valor_unitario, valor_total, data_desejada, atualizado_fonte,
             moleculas, lido_em)
            VALUES ('08778268000160',2026,1,1,'PB','SES-PB','UN',
                    'TOCILIZUMABE 400MG 20ML','6505','DROGAS E MEDICAMENTOS','Material',
                    'UN',1,3600,3600,'2025-01-19','','TOCILIZUMABE','2026-10-01')""")
    conn.close()
    repositorio.reconstruir_precos(dbr)
    precos = repositorio._carregar_precos(dbr.get_connection())
    from services import apresentacao as A
    from services.dados_publicos import rateio
    ref = rateio.melhor_referencia(
        precos[rateio.chave("TOCILIZUMABE")], "PB",
        A.analisar("TOCILIZUMABE 400MG 20ML 1 VIAL"), __import__("datetime").date(2025, 1, 20))
    # o PCA de 19/01/2025 está mais perto, mas o contrato é preço praticado
    assert ref["source"] == "contrato"


def test_resumo_sql_do_todos_usa_a_fracao_do_rateio(dbr):
    """O caminho SQL do 'Todos' com filtro de molécula precisa ler
    rateio_json.fracoes; a primeira versão lia a chave na raiz e caía no 50/50."""
    _gravar(dbr,
            _ne("1", "2025-01-20", NE_REAL, 2764656.24, "SES-PRC-2025/1"),
            _ne("2", "2025-04-02", "- ANULACAO PARCIAL CONFORME DESPACHO", 14255.44, "SES-PRC-2025?1"))
    f = {"uf": "PB", "molecula": "TOCILIZUMABE"}
    sql = consultas.painel(dbr, f, resumo_apenas=True)
    detalhe = consultas.painel(dbr, f)
    assert sql["resumo"][0]["mercado"] == pytest.approx(261191.81, abs=0.05)
    assert detalhe["resumo"][0]["mercado"] == pytest.approx(sql["resumo"][0]["mercado"], abs=0.05)
    assert sql["rateio"]["bases"].get("preco_referencia") == 1


def test_anulacao_herda_o_rateio_do_empenho(dbr):
    _gravar(dbr,
            _ne("1", "2025-01-20", NE_REAL, 2764656.24, "SES-PRC-2025/1"),
            _ne("2", "2025-04-02", "- ANULACAO PARCIAL CONFORME DESPACHO", 14255.44, "SES-PRC-2025?1"))
    conn = dbr.get_connection()
    rows = conn.execute(
        """SELECT tipo, rateio_json FROM dp_compras WHERE descricao LIKE '%OCRELIZUMABE%'
           OR tipo='anulacao' ORDER BY data, tipo""").fetchall()
    conn.close()
    assert len(rows) == 2
    fracoes = [json.loads(r[1] or "{}").get("fracoes") for r in rows]
    assert fracoes[0] == fracoes[1]
    assert fracoes[1]["TOCILIZUMABE"] == pytest.approx(0.094965, abs=1e-4)


def test_rateio_por_valor_item_nao_e_estimado(dbr):
    _gravar(dbr, _ne("3", "2025-01-20",
                     "- PRODUTOA 10MG COMPRIMIDO R$ 100,00 - PRODUTOB 10MG COMPRIMIDO R$ 300,00",
                     400.0))
    conn = dbr.get_connection()
    row = conn.execute(
        "SELECT rateio_json, rateio_base, rateio_estimado FROM dp_compras WHERE tipo='empenho'").fetchone()
    conn.close()
    j = json.loads(row[0])
    assert row[1] == "valor_item" and row[2] == 0
    assert j["fracoes"]["PRODUTOA"] == pytest.approx(0.25)
    assert j["fracoes"]["PRODUTOB"] == pytest.approx(0.75)


def test_sem_particao_cai_para_igual_estimado(dbr):
    _gravar(dbr, _ne("4", "2025-01-20", "PRODUTOA + PRODUTOB 10MG COMPRIMIDO", 400.0))
    conn = dbr.get_connection()
    row = conn.execute(
        "SELECT rateio_json, rateio_base, rateio_estimado FROM dp_compras WHERE tipo='empenho'").fetchone()
    conn.close()
    j = json.loads(row[0])
    assert row[1] == "igual" and row[2] == 1
    assert j["fracoes"]["PRODUTOA"] == pytest.approx(0.5)
    assert j["fracoes"]["PRODUTOB"] == pytest.approx(0.5)
