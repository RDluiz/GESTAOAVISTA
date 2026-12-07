"""Janela "últimos N dias" das Novidades em dias de Brasília (07/12/2026).

Regra: a janela começa às 00:00 de Brasília do dia (hoje − N), em que hoje é o
dia de Brasília, e vai até agora. "Último 1 dia" = ontem inteiro + hoje; os 30
dias da tela = os 30 dias anteriores inteiros + hoje. Antes era
DATE('now','-N days'), que conta em dias UTC: das 21h à meia-noite a janela já
começava às 21h de Brasília e deixava de fora quase um dia inteiro.
`primeira_vez_em` continua gravada em UTC (CURRENT_TIMESTAMP, decisão 11): só a
borda da janela é convertida.
"""
from datetime import datetime

import pytest

from services import pncp_service as ps
from services.fuso import FUSO_BRASILIA, inicio_dos_ultimos_dias_utc


def _brt(texto):
    return datetime.strptime(texto, "%Y-%m-%d %H:%M").replace(tzinfo=FUSO_BRASILIA)


@pytest.mark.parametrize("agora, dias, inicio", [
    ("2026-12-08 10:00", 1, "2026-12-07 03:00:00"),
    ("2026-12-08 00:30", 1, "2026-12-07 03:00:00"),   # logo depois da meia-noite
    ("2026-12-07 22:30", 1, "2026-12-06 03:00:00"),   # já é dia 8 em UTC; aqui ainda é dia 7
    ("2026-12-07 22:30", 30, "2026-11-07 03:00:00"),
])
def test_inicio_da_janela_e_a_meia_noite_de_brasilia(agora, dias, inicio):
    assert inicio_dos_ultimos_dias_utc(dias, _brt(agora)) == inicio


@pytest.fixture
def novidades(db_vazio):
    # (numero_controle, primeira_vez_em em UTC, como o banco grava)
    linhas = [
        ("D7_22H00", "2026-12-08 01:00:00"),   # 22:00 de Brasília do dia 7
        ("D7_00H00", "2026-12-07 03:00:30"),   # 00:00:30 do dia 7
        ("D6_23H59", "2026-12-07 02:59:00"),   # 23:59 do dia 6
        ("D6_10H00", "2026-12-06 13:00:00"),   # 10:00 do dia 6
    ]
    conn = db_vazio.get_connection()
    conn.executemany(
        "INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, numero_controle, "
        "primeira_vez_em, visto) VALUES ('00000000000191', 'RITUXIMABE', ?, ?, 0)", linhas)
    conn.commit()
    conn.close()
    return db_vazio


def _janela(db, agora, dias=1):
    df = ps.listar_novidades(db, apenas_nao_lidas=False, dias=dias, agora=_brt(agora))
    return sorted(df["numero_controle"])


def test_novidade_das_22h_de_ontem_entra_no_ultimo_dia(novidades):
    # dia 8, 10:00: "último 1 dia" vem desde 00:00 do dia 7
    assert _janela(novidades, "2026-12-08 10:00") == ["D7_00H00", "D7_22H00"]


def test_os_dois_lados_da_meia_noite(novidades):
    # 00:30 do dia 8: o dia 7 inteiro conta; 23:59 do dia 6 fica fora
    assert _janela(novidades, "2026-12-08 00:30") == ["D7_00H00", "D7_22H00"]
    # 23:59 do dia 7 (02:59 UTC do dia 8): ainda é dia 7; a janela vem desde 00:00 do dia 6
    assert _janela(novidades, "2026-12-07 23:59") == ["D6_10H00", "D6_23H59", "D7_00H00", "D7_22H00"]


def test_as_22h30_a_janela_nao_comeca_as_21h(novidades):
    """O bug: às 22:30 de Brasília o DATE('now') já é o dia seguinte em UTC, e a
    janela de 1 dia começava às 21:00 do dia 6, deixando de fora as 10:00 dele."""
    assert "D6_10H00" in _janela(novidades, "2026-12-07 22:30")
