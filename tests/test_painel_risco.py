"""
Testes do Painel de Risco 90 dias.

Regra de negócio: o título vence, o consultor tem 90 dias para receber e ao
cruzar esse prazo o título vira PERDA; depois disso vira RECUPERAÇÃO.
O painel mostra a contagem regressiva até esse limite.

Ponto central: os dias de atraso são recalculados a partir do VENCIMENTO a
cada consulta — a coluna dias_atraso da planilha congela na data da
importação mensal e ficaria defasada já no segundo dia do mês.
"""
from datetime import datetime, timedelta

import pandas as pd
import pytest

from services.titulos_service import TitulosService
from tests.test_inadimplencia_substituicao import (
    montar_xlsx_titulos, _linha_titulos,
)


@pytest.fixture
def svc(db_vazio):
    return TitulosService(db_vazio)


def _venc(dias_atras):
    """Vencimento que resulta em `dias_atras` dias de atraso hoje."""
    return (datetime.today().date() - timedelta(days=dias_atras)).strftime("%Y-%m-%d")


def _importar(svc, tmp_path, linhas, nome="risco.xlsx"):
    return svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, nome, linhas))


def test_zonas_por_dias_de_atraso(svc, db_vazio, tmp_path):
    """Cada título cai na zona certa conforme os dias de atraso."""
    _importar(svc, tmp_path, [
        # a vencer (ainda não venceu)
        _linha_titulos(1, 1001, "A VENCER", **{
            "VENCIMENTO": _venc(-10), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 100.0}),
        # recente (1-30)
        _linha_titulos(1, 1002, "RECENTE", **{
            "VENCIMENTO": _venc(15), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 200.0}),
        # atenção (31-60)
        _linha_titulos(1, 1003, "ATENCAO", **{
            "VENCIMENTO": _venc(45), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 300.0}),
        # crítico (61-89)
        _linha_titulos(1, 1004, "CRITICO", **{
            "VENCIMENTO": _venc(75), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 400.0}),
        # já passou dos 90 → perda
        _linha_titulos(1, 1005, "ESTOUROU", **{
            "VENCIMENTO": _venc(120), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 500.0}),
    ])

    df, resumo = svc.carregar_painel_risco()
    zonas = dict(zip(df["titulo"], df["zona"]))

    assert zonas["1001"] == "a_vencer"
    assert zonas["1002"] == "recente"
    assert zonas["1003"] == "atencao"
    assert zonas["1004"] == "critico"
    assert zonas["1005"] == "perda"

    assert resumo["zonas"]["critico"]["qtd"] == 1
    assert resumo["zonas"]["critico"]["valor"] == 400.0
    # Em risco = tudo que ainda dá para agir (não inclui os 90+)
    assert resumo["qtd_em_risco"] == 4
    assert resumo["valor_em_risco"] == 1000.0
    assert resumo["valor_critico"] == 400.0


def test_classificacao_da_planilha_tem_prioridade(svc, db_vazio, tmp_path):
    """Se a planilha já classificou como perda/recuperação, isso prevalece
    sobre a faixa de dias."""
    _importar(svc, tmp_path, [
        _linha_titulos(1, 2001, "JA EM PERDA", **{
            "VENCIMENTO": _venc(70), "PERDA": 900.0, "RECUPERAÇÃO": 0.0, "VALOR": 900.0}),
        _linha_titulos(1, 2002, "JA RECUPERANDO", **{
            "VENCIMENTO": _venc(200), "PERDA": 0.0, "RECUPERAÇÃO": 50.0, "VALOR": 50.0}),
    ])

    df, resumo = svc.carregar_painel_risco()
    zonas = dict(zip(df["titulo"], df["zona"]))

    # 70 dias cairia em "crítico", mas a planilha já marcou perda
    assert zonas["2001"] == "perda"
    assert zonas["2002"] == "recuperacao"
    assert resumo["zonas"]["critico"]["qtd"] == 0


def test_dias_recalculados_e_nao_lidos_da_planilha(svc, db_vazio, tmp_path):
    """A planilha traz DIAS EM ATRASO desatualizado (0); o painel recalcula
    pelo vencimento e enxerga o título como crítico."""
    _importar(svc, tmp_path, [
        _linha_titulos(1, 3001, "DESATUALIZADO", **{
            "VENCIMENTO": _venc(80), "DIAS EM ATRASO": 0,
            "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 1000.0}),
    ])

    df, _ = svc.carregar_painel_risco()
    linha = df.iloc[0]
    assert linha["dias_atraso_calc"] == 80
    assert linha["dias_para_perda"] == 10   # 90 - 80
    assert linha["zona"] == "critico"


def test_ordenacao_mais_urgente_primeiro(svc, db_vazio, tmp_path):
    """A lista sai ordenada pelo menor prazo restante."""
    _importar(svc, tmp_path, [
        _linha_titulos(1, 4001, "FOLGA", **{
            "VENCIMENTO": _venc(10), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 100.0}),
        _linha_titulos(1, 4002, "APERTADO", **{
            "VENCIMENTO": _venc(85), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 100.0}),
        _linha_titulos(1, 4003, "MEIO", **{
            "VENCIMENTO": _venc(50), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 100.0}),
    ])

    df, _ = svc.carregar_painel_risco()
    assert df["titulo"].tolist() == ["4002", "4003", "4001"]


def test_filtro_por_zona_nao_altera_resumo(svc, db_vazio, tmp_path):
    """Clicar num card filtra a lista, mas os totais continuam sendo da base
    inteira (mesmo comportamento dos KPIs da tela de inadimplência)."""
    _importar(svc, tmp_path, [
        _linha_titulos(1, 5001, "CRITICO", **{
            "VENCIMENTO": _venc(70), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 700.0}),
        _linha_titulos(1, 5002, "RECENTE", **{
            "VENCIMENTO": _venc(5), "PERDA": 0.0, "RECUPERAÇÃO": 0.0, "VALOR": 300.0}),
    ])

    df, resumo = svc.carregar_painel_risco(zona="critico")
    assert len(df) == 1
    assert df.iloc[0]["titulo"] == "5001"
    # Resumo continua enxergando as duas linhas
    assert resumo["total"] == 2
    assert resumo["zonas"]["recente"]["qtd"] == 1


def test_filtro_uf_recorta_lista_e_resumo(svc, db_vazio, tmp_path):
    _importar(svc, tmp_path, [
        _linha_titulos(1, 6001, "CLIENTE PB", **{
            "UF": "PB", "VENCIMENTO": _venc(70), "PERDA": 0.0,
            "RECUPERAÇÃO": 0.0, "VALOR": 700.0}),
        _linha_titulos(1, 6002, "CLIENTE SP", **{
            "UF": "SP", "VENCIMENTO": _venc(70), "PERDA": 0.0,
            "RECUPERAÇÃO": 0.0, "VALOR": 300.0}),
    ])

    df, resumo = svc.carregar_painel_risco(permitidas=["PB"])
    assert len(df) == 1
    assert df.iloc[0]["titulo"] == "6001"
    assert resumo["valor_critico"] == 700.0


def test_base_vazia_retorna_resumo_zerado(svc, db_vazio):
    df, resumo = svc.carregar_painel_risco()
    assert df.empty
    assert resumo["total"] == 0
    assert resumo["valor_em_risco"] == 0.0
    assert resumo["dias_limite"] == 90
