"""CMM por "consumo entre compras" e base por contrato x por cliente (11/11/2026).

POR QUE EXISTE
--------------
Medido no dado real em 11/11/2026 (pedido do Luiz: "os números não batem"):
  * o CMM antigo de contrato parado dividia o total pelos MESES COM ENTREGA —
    em 2.025 linhas havia um mês só, então o CMM era a compra inteira
    (ENTRESTO/SES-PB: 5.000/mês num contrato de uma entrega);
  * devolução era descartada e a venda original ficava (1.009 linhas,
    135.661 unidades contadas como consumo);
  * o consumo é do CLIENTE, mas a tela só tinha a conta por contrato.

A régua nova: cada compra cobre o período até a compra seguinte. Então
    CMM = (tudo que foi comprado ANTES da última compra) ÷ (meses entre a
          primeira e a última compra)
líquido de devolução. Com uma compra só (ou tudo em menos de 3 meses) não há
intervalo: divide pelos meses desde a primeira compra até hoje (mínimo 1) —
regra aprovada pelo Luiz em 11/11/2026 — e a tela mostra o método, para o
usuário trocar pelo valor manual se souber mais.

Os valores esperados saíram de EXECUTAR a função (regra da casa).
"""
import pandas as pd
import pytest

from services.cmm_consumo import (
    consumo_entre_compras,
    calcular_bases_cmm,
    chave_nome_dosagem,
)

HOJE = pd.Timestamp("2026-11-11")


def test_cada_compra_cobre_ate_a_seguinte():
    # 600 em jan, 600 em jul, 600 em jan do ano seguinte: consumiu 1200 em 12 meses.
    r = consumo_entre_compras(
        [("2025-01-10", 600), ("2025-07-10", 600), ("2026-01-10", 600)], HOJE)
    assert r["metodo"] == "ENTRE COMPRAS"
    assert r["cmm"] == pytest.approx(1200 / (365 / 30.44), rel=1e-6)
    assert r["n_compras"] == 3
    assert r["ult_qtd"] == 600
    assert r["ultima"] == "2026-01-10"


def test_compra_unica_divide_pelos_meses_ate_hoje_e_nao_vira_a_compra_inteira():
    # O defeito antigo: 5000 numa entrega só virava 5000/mês.
    # (contrato 8569-02-2025 do ENTRESTO/SES-PB: ~290/mês pela regra nova)
    r = consumo_entre_compras([("2025-06-05", 5000)], HOJE)
    assert r["metodo"] == "DESDE A 1ª COMPRA"
    meses = (HOJE - pd.Timestamp("2025-06-05")).days / 30.44
    assert r["cmm"] == pytest.approx(5000 / meses, rel=1e-6)
    assert 280 < r["cmm"] < 300


def test_compra_de_poucos_dias_atras_divide_por_no_minimo_um_mes():
    r = consumo_entre_compras([("2026-11-01", 150)], HOJE)
    assert r["cmm"] == pytest.approx(150)


def test_notas_do_mesmo_dia_sao_uma_compra_so():
    r = consumo_entre_compras(
        [("2025-06-05", 1900), ("2025-06-05", 1500), ("2025-06-05", 1600)], HOJE)
    assert r["n_compras"] == 1
    assert r["compras"] == [["2025-06-05", 5000.0]]


def test_devolucao_e_descontada_do_consumo():
    # 1000 em jan, devolveu 400 em fev, comprou de novo em jul: consumiu 600.
    r = consumo_entre_compras(
        [("2025-01-01", 1000), ("2025-02-01", -400), ("2025-07-01", 500)], HOJE)
    meses = (pd.Timestamp("2025-07-01") - pd.Timestamp("2025-01-01")).days / 30.44
    assert r["cmm"] == pytest.approx(600 / meses, rel=1e-6)
    # a devolução fica no histórico (o estoque corrido da tela precisa dela)
    assert ["2025-02-01", -400.0] in r["compras"]


def test_entregas_em_menos_de_3_meses_nao_formam_intervalo():
    # duas notas a 3 dias uma da outra são o mesmo lote; dividir por 3 dias
    # daria um consumo absurdo.
    r = consumo_entre_compras([("2025-09-16", 1685), ("2025-09-18", 285)], HOJE)
    assert r["metodo"] == "DESDE A 1ª COMPRA"
    meses = (HOJE - pd.Timestamp("2025-09-16")).days / 30.44
    assert r["cmm"] == pytest.approx(1970 / meses, rel=1e-6)
    # 89 dias ainda é o mesmo lote; 90 já é intervalo
    assert consumo_entre_compras([("2025-01-01", 10), ("2025-03-31", 10)], HOJE)["metodo"] == "DESDE A 1ª COMPRA"
    assert consumo_entre_compras([("2025-01-01", 10), ("2025-04-01", 10)], HOJE)["metodo"] == "ENTRE COMPRAS"


def test_sem_compra_positiva_nao_inventa_consumo():
    r = consumo_entre_compras([("2025-02-01", -400)], HOJE)
    assert r["cmm"] is None
    assert r["metodo"] == "SEM COMPRA"
    assert consumo_entre_compras([], HOJE)["cmm"] is None


def test_chave_nome_dosagem_ignora_pontuacao():
    assert (chave_nome_dosagem("REVOLADE 50 MG C/ 14 COMPR. REV.")
            == chave_nome_dosagem("REVOLADE 50 MG C  14 COMPR. REV."))


def _contratos():
    return pd.DataFrame([
        # mesmo cliente e produto, dois contratos (ex.: um JUDICIAL, outro da
        # Assistência Farmacêutica) — o motivo de existir a base "por contrato".
        dict(contrato="10/2025", orgao="SECR SAUDE X", uf_cliente="PB",
             laboratorio="NOVARTIS", descricao="ENTRESTO 100MG C/ 60 COMP"),
        dict(contrato="20/2025", orgao="SECR SAUDE X", uf_cliente="PB",
             laboratorio="NOVARTIS", descricao="ENTRESTO 100MG C  60 COMP"),
        # contrato de outro cliente com o MESMO número, na mesma UF
        dict(contrato="30/2025", orgao="MUNICIPIO Y", uf_cliente="PB",
             laboratorio="NOVARTIS", descricao="ENTRESTO 100MG C  60 COMP"),
    ])


def _vendas():
    L = []
    def v(data, qtd, contrato, cliente="SECR SAUDE X", nf="1"):
        L.append(dict(data_emissao=data, quantidade=qtd, contrato=contrato,
                      cliente=cliente, uf="PB", laboratorio="NOVARTIS",
                      produto="ENTRESTO 100MG C  60 COMP", numero_nf=nf))
    v("2025-01-10", 600, "10/2025", nf="101")
    v("2025-07-10", 600, "10/2025", nf="102")
    v("2026-01-10", 600, "10/2025", nf="103")
    v("2025-04-10", 100, "20/2025", nf="201")
    v("2025-10-10", 100, "20/2025", nf="202")
    # devolução SEM número de contrato, referenciando a NF 202 (é assim que a
    # planilha traz: NOVOLIN R/SESA-CE, NF 267511)
    v("2025-11-10", -40, "", nf="202")
    return pd.DataFrame(L)


def test_base_por_contrato_separa_e_por_cliente_soma():
    df = calcular_bases_cmm(_contratos(), _vendas(), {}, HOJE)
    c10, c20, c30 = df.iloc[0], df.iloc[1], df.iloc[2]

    # por contrato: cada um com as SUAS compras
    assert c10["_cmm_contrato"] == pytest.approx(1200 / (365 / 30.44), rel=1e-6)
    meses20 = (pd.Timestamp("2025-10-10") - pd.Timestamp("2025-04-10")).days / 30.44
    assert c20["_cmm_contrato"] == pytest.approx(100 / meses20, rel=1e-6)

    # por cliente: os dois contratos mostram o MESMO consumo, o do cliente
    assert c10["_cmm_cliente"] == pytest.approx(c20["_cmm_cliente"])
    meses_cli = (pd.Timestamp("2026-01-10") - pd.Timestamp("2025-01-10")).days / 30.44
    # tudo antes da última compra (600+100+600+100-40) ÷ meses
    assert c10["_cmm_cliente"] == pytest.approx(1360 / meses_cli, rel=1e-6)

    # contrato de outro cliente não herda nada
    assert pd.isna(c30["_cmm_contrato"]) and pd.isna(c30["_cmm_cliente"])


def test_devolucao_sem_contrato_volta_para_o_contrato_da_nota():
    df = calcular_bases_cmm(_contratos(), _vendas(), {}, HOJE)
    assert ["2025-11-10", -40.0] in df.iloc[1]["_compras_contrato"]
    assert ["2025-11-10", -40.0] not in df.iloc[0]["_compras_contrato"]


def test_cliente_faturado_com_outro_nome_e_achado_pelas_vendas_do_contrato():
    # Contrato assinado pela SECRETARIA, nota emitida para o FUNDO: o nome não
    # casa, mas as vendas DESTE contrato apontam um cliente só — é ele.
    ct = pd.DataFrame([dict(contrato="50/2025", orgao="SECR DE ESTADO DA SAUDE",
                            uf_cliente="GO", laboratorio="AZ",
                            descricao="FORXIGA 10MG C 30COMP")])
    vd = pd.DataFrame([
        dict(data_emissao="2025-01-10", quantidade=300, contrato="50/2025",
             cliente="FUNDO ESTADUAL DE SAUDE", uf="GO", laboratorio="AZ",
             produto="FORXIGA 10MG C 30COMP", numero_nf="1"),
        dict(data_emissao="2025-07-10", quantidade=300, contrato="",
             cliente="FUNDO ESTADUAL DE SAUDE", uf="GO", laboratorio="AZ",
             produto="FORXIGA 10MG C 30COMP", numero_nf="2"),
    ])
    r = calcular_bases_cmm(ct, vd, {}, HOJE).iloc[0]
    assert r["_cmm_cliente_metodo"] == "ENTRE COMPRAS"
    assert len(r["_compras_cliente"]) == 2


def test_mesmo_numero_de_contrato_em_dois_clientes_nao_mistura():
    # Número de contrato não é único: dois órgãos da mesma UF com o mesmo
    # número (714 pares assim nas vendas reais). Cada um fica com as suas.
    ct = pd.DataFrame([
        dict(contrato="30/2023", orgao="HOSPITAL A", uf_cliente="RS",
             laboratorio="MSD", descricao="KEYTRUDA 100MG 4ML"),
        dict(contrato="30/2023", orgao="HOSPITAL B", uf_cliente="RS",
             laboratorio="MSD", descricao="KEYTRUDA 100MG 4ML"),
    ])
    def v(data, qtd, cli):
        return dict(data_emissao=data, quantidade=qtd, contrato="30/2023", cliente=cli,
                    uf="RS", laboratorio="MSD", produto="KEYTRUDA 100MG 4ML", numero_nf="9")
    vd = pd.DataFrame([v("2025-01-10", 30, "HOSPITAL A"), v("2025-07-10", 30, "HOSPITAL A"),
                       v("2025-02-10", 500, "HOSPITAL B"), v("2025-08-10", 500, "HOSPITAL B")])
    df = calcular_bases_cmm(ct, vd, {}, HOJE)
    assert df.iloc[0]["_compras_contrato"] == [["2025-01-10", 30.0], ["2025-07-10", 30.0]]
    assert df.iloc[1]["_compras_contrato"] == [["2025-02-10", 500.0], ["2025-08-10", 500.0]]


def test_contrato_de_um_orgao_so_junta_as_grafias_do_cliente():
    # 138/2024/SESA-CE (NOVOLIN R): as notas do MESMO contrato saem com o nome
    # da secretaria e dos hospitais dela; nenhum é igual ao órgão do contrato.
    ct = pd.DataFrame([dict(contrato="138/2024", orgao="SECR DE SAUDE DO ESTADO DO CEARA",
                            uf_cliente="CE", laboratorio="NOVO", descricao="INSULINA NOVOLIN R 100UI 10ML")])
    def v(data, qtd, cli, ctr="138/2024", nf="1"):
        return dict(data_emissao=data, quantidade=qtd, contrato=ctr, cliente=cli, uf="CE",
                    laboratorio="NOVO", produto="INSULINA NOVOLIN R 100UI 10ML", numero_nf=nf)
    vd = pd.DataFrame([v("2025-01-10", 500, "SECR DA SAUDE DO EST DO CEARA", nf="7"),
                       v("2025-06-10", 400, "SECR DA SAUDE CE HOSP DE MESSEJ"),
                       v("2025-12-18", -500, "SECR DA SAUDE DO EST DO CEARA", ctr="", nf="7")])
    r = calcular_bases_cmm(ct, vd, {}, HOJE).iloc[0]
    assert r["_compras_contrato"] == [["2025-01-10", 500.0], ["2025-06-10", 400.0], ["2025-12-18", -500.0]]
    assert r["_cmm_contrato_metodo"] == "ENTRE COMPRAS"
