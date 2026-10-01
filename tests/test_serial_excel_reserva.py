"""Número que o Excel guardou como data — e que sumia do sistema sem avisar.

Achado em 11/09/2026: 25 reservas tinham QTD = '1900-01-05 00:00:00'. Não é
corrupção aleatória: é uma célula NUMÉRICA formatada como Data na planilha de
origem. O Excel guarda número e formato separados — a quantidade 5 continua
sendo 5, só é exibida (e lida pelo pandas com dtype=str) como o 5º dia da era
do Excel. O valor então não soma, não filtra e não aparece. Uma das linhas
valia R$ 794.604,80 (128 unidades para o Depart. de Logística).

A volta é exata e CONFERÍVEL contra VALOR TOTAL / VALOR UNIT: bateu em 25 de 25.
Este teste trava a conversão, inclusive o bug histórico do 1900-02-29 — data que
nunca existiu, mas que o Excel conta, e que desloca a base em um dia a partir de
março de 1900.
"""
import pandas as pd
import pytest

from services.utils import destravar_serial_excel, destravar_seriais_do_lote


@pytest.mark.parametrize("texto,esperado", [
    ("1900-01-01 00:00:00", "1"),     # primeiro dia da era do Excel
    ("1900-01-05 00:00:00", "5"),
    ("1900-01-17 00:00:00", "17"),
    ("1900-02-01 00:00:00", "32"),    # ainda antes do 29/02 fantasma
    ("1900-02-28 00:00:00", "59"),    # último dia antes do fantasma
    ("1900-03-01 00:00:00", "61"),    # o 60 é o 29/02 que não existe
    ("1900-04-27 00:00:00", "118"),
    ("1900-05-07 00:00:00", "128"),   # a linha de R$ 794.604,80
    ("1900-05-21 00:00:00", "142"),
    ("1900-01-05", "5"),              # sem a parte de hora
])
def test_converte_o_serial_de_volta_para_numero(texto, esperado):
    assert destravar_serial_excel(texto) == esperado


@pytest.mark.parametrize("valor", [
    "5", "128", "0", "", "nan", "abc",
    "2026-09-11 00:00:00",   # data REAL não é serial disfarçado
    "1899-12-31 00:00:00",   # fora da janela tratada
    "1901-01-01 00:00:00",
    "1900-13-01 00:00:00",   # mês inválido: devolve intacto, não explode
])
def test_nao_mexe_no_que_nao_e_serial(valor):
    assert destravar_serial_excel(valor) == valor


def test_lote_so_toca_nas_colunas_numericas():
    df = pd.DataFrame({
        "QTD": ["1900-01-05 00:00:00", "3"],
        "VALOR TOTAL": ["1933.50", "1160.10"],
        # coluna de DATA com data real de 1900 continua intocada
        "DATA RESERVA": ["1900-01-05 00:00:00", "2026-09-11"],
        "PRODUTO": ["ELIQUIS", "XARELTO"],
    })
    df, n = destravar_seriais_do_lote(df)
    assert n == 1
    assert list(df["QTD"]) == ["5", "3"]
    assert df.loc[0, "DATA RESERVA"] == "1900-01-05 00:00:00"
    assert list(df["PRODUTO"]) == ["ELIQUIS", "XARELTO"]


def test_lote_vazio_nao_quebra():
    df, n = destravar_seriais_do_lote(pd.DataFrame())
    assert n == 0
    assert destravar_seriais_do_lote(None) == (None, 0)


def test_a_conferencia_que_validou_o_conserto():
    """VALOR TOTAL / VALOR UNIT tem de devolver a quantidade recuperada.

    Foi essa conta — independente da conversão — que provou que as 25 linhas
    estavam certas. Sem ela, a conversão seria chute.
    """
    casos = [("1900-01-01 00:00:00", 196.20, 196.20),
             ("1900-01-05 00:00:00", 386.70, 1933.50),
             ("1900-05-07 00:00:00", 6207.85, 794604.80)]
    for serial, unit, total in casos:
        qtd = float(destravar_serial_excel(serial))
        assert abs(total / unit - qtd) < 0.01, (serial, qtd, total / unit)
