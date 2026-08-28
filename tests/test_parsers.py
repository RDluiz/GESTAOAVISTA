"""
Parsers de data, valor e observação de NF.

Estes rodam sobre 66 mil linhas a cada importação. Dois deles foram reescritos
em 30/07/2026 por performance (322x e 5x), preservando o resultado — estes
testes existem para que essa preservação continue verdadeira, e para que a
próxima otimização não troque velocidade por correção sem ninguém notar.
"""
import numpy as np
import pandas as pd
import pytest


# --------------------------------------------------------------------------
# Datas
# --------------------------------------------------------------------------

@pytest.mark.parametrize("entrada, iso_esperado", [
    ("30/07/2026",          "2026-07-30"),   # brasileiro, o formato da casa
    ("2026-07-30",          "2026-07-30"),   # ISO
    ("30-07-2026",          "2026-07-30"),
    ("2026/07/30",          "2026-07-30"),
    ("2026-07-30 14:22:00", "2026-07-30"),   # com hora → só a data
    ("  30/07/2026  ",      "2026-07-30"),   # espaços
])
def test_parse_datetime_robust_formatos_aceitos(utils, entrada, iso_esperado):
    assert utils.parse_datetime_robust(entrada).strftime("%Y-%m-%d") == iso_esperado


def test_data_brasileira_tem_prioridade(utils):
    """01/07 é 1º de julho, não 7 de janeiro.

    A base é brasileira. Se este teste quebrar, todo relatório mensal passa a
    contar no mês errado — e é o tipo de erro que ninguém percebe até fechar
    o trimestre.
    """
    d = utils.parse_datetime_robust("01/07/2026")
    assert (d.day, d.month) == (1, 7)


@pytest.mark.parametrize("entrada", ["", "nan", "NaT", None, "xyz", "00/00/0000"])
def test_parse_datetime_robust_lixo_vira_NaT(utils, entrada):
    assert pd.isna(utils.parse_datetime_robust(entrada))


def test_serial_do_excel_e_convertido(utils):
    """Planilha exportada às vezes traz a data como número (dias desde 1899-12-30)."""
    assert utils.parse_datetime_robust("45000").strftime("%Y-%m-%d") == "2023-03-15"


def test_versao_vetorizada_bate_com_a_escalar(utils):
    """A reescrita de 30/07 trocou `.apply()` por conversão vetorizada com
    fallback. As duas TÊM que concordar linha a linha — foi essa igualdade que
    justificou a troca, e é ela que este teste protege.
    """
    casos = ["30/07/2026", "2026-07-30", "", "nan", None, "45000",
             "2026-07-30 14:22:00", "01/07/2026", "xyz", "31/12/1999"]
    s = pd.Series(casos, dtype=object)

    vetorizado = pd.to_datetime(utils.parse_series_datetime_robust(s), errors="coerce")
    escalar = pd.to_datetime(s.apply(utils.parse_datetime_robust), errors="coerce")

    for i, caso in enumerate(casos):
        a, b = vetorizado.iloc[i], escalar.iloc[i]
        if pd.isna(a) and pd.isna(b):
            continue
        assert a == b, f"divergência em {caso!r}: vetorizado={a} escalar={b}"


def test_parse_series_datetime_serie_vazia(utils):
    assert len(utils.parse_series_datetime_robust(pd.Series([], dtype=object))) == 0


# --------------------------------------------------------------------------
# Valores monetários
# --------------------------------------------------------------------------

@pytest.mark.parametrize("entrada, esperado", [
    ("R$ 1.821,67", 1821.67),   # formato brasileiro completo
    ("1821.67",     1821.67),   # ponto decimal
    ("1,5",         1.5),       # vírgula decimal
    ("",            0.0),       # vazio nunca vira None — vira zero
    (None,          0.0),
    ("abc",         0.0),
])
def test_to_float(utils, entrada, esperado):
    assert utils.to_float(entrada) == pytest.approx(esperado)


def test_ponto_com_tres_casas_e_lido_como_decimal(utils):
    """ARMADILHA CONHECIDA, registrada de propósito.

    "1.234" é lido como 1.234 (mil duzentos e trinta e quatro milésimos), não
    como 1234. Em português, "1.234" quase sempre significa mil duzentos e
    trinta e quatro — o ponto é separador de milhar.

    Não mudei porque a mudança afeta importação que hoje funciona, e o caso
    real depende de como cada planilha exporta. O teste existe para que a
    ambiguidade fique visível: se um dia aparecer valor 1000x menor num
    relatório, comece a investigar por aqui.
    """
    assert utils.to_float("1.234") == pytest.approx(1.234)


def test_parse_brl_concorda_com_to_float(utils):
    for v in ["R$ 1.821,67", "1821.67", "1,5", "", None, "abc"]:
        assert utils.to_float(v) == pytest.approx(utils.parse_brl(v))


# --------------------------------------------------------------------------
# Observação da NF → empenho / modalidade / contrato
# --------------------------------------------------------------------------

@pytest.mark.parametrize("obs, esperado", [
    ("EMPENHO: 2026NE000123 MODALIDADE: PREGAO CONTRATO: 55/2026",
     ("2026NE000123", "PREGAO", "55/2026")),
    ("2026NE009876", ("2026NE009876", "", "")),   # empenho solto no texto
    ("", ("", "", "")),
    (None, ("", "", "")),
])
def test_extrair_dados_obs(utils, obs, esperado):
    assert utils.extrair_dados_obs(obs) == esperado


def test_extrair_obs_vetorizado_bate_com_o_escalar(utils):
    """A versão vetorizada roda regex só nos valores DISTINTOS e reusa o
    resultado (texto de NF é muito repetido). O ganho foi de 322x — mas só
    vale se a saída for idêntica à do laço linha a linha.
    """
    obs = ["EMPENHO: 2026NE000123 MODALIDADE: PREGAO CONTRATO: 55/2026",
           "2026NE009876", "MOD: DISPENSA", "", "nan", None,
           "CONTRATO: 12-A;EMP: 999", "texto solto"] * 5
    s = pd.Series(obs, dtype=object)

    resultado = utils.extrair_dados_obs_vectorized(s)
    esperado = pd.DataFrame(
        [utils.extrair_dados_obs("" if o is None else str(o)) for o in s],
        columns=["EMPENHO", "MODALIDADE", "CONTRATO"], index=s.index)

    pd.testing.assert_frame_equal(resultado, esperado)


def test_extrair_obs_vetorizado_serie_vazia(utils):
    r = utils.extrair_dados_obs_vectorized(pd.Series([], dtype=object))
    assert list(r.columns) == ["EMPENHO", "MODALIDADE", "CONTRATO"] and len(r) == 0
