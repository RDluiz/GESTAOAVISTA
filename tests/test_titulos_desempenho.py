"""Inadimplência lenta/travando (01/10/2026).

Backend: `_fmt_date` era 97% do tempo de `carregar_inadimplencia` (8.444
`pd.to_datetime` escalares por abertura). Agora memoriza por texto — a saída
tem de ser exatamente a mesma.
Frontend: a tabela renderizava as ~4.250 linhas de uma vez e testava a
seleção com includes() no array. Guarda: render em lotes + Set.
"""
from pathlib import Path

from services.titulos_service import _fmt_date, _fmt_date_txt

CASOS = {
    "2026-09-01": "01/09/2026",
    "2026-09-01 00:00:00": "01/09/2026",
    "01/09/2026": "01/09/2026",
    " 2026-12-31 ": "31/12/2026",
    "": "", "nan": "", "None": "", "NaT": "",
    None: "",
    "lixo": "lixo",
    "32/13/2026": "32/13/2026",
}


def test_fmt_date_saida_igual_e_estavel():
    for _ in range(2):  # 2ª passada sai do cache
        for entrada, esperado in CASOS.items():
            assert _fmt_date(entrada) == esperado, entrada


def test_fmt_date_usa_cache():
    _fmt_date_txt.cache_clear()
    for _ in range(100):
        _fmt_date("2026-09-01")
    info = _fmt_date_txt.cache_info()
    assert info.misses == 1 and info.hits == 99


def test_tabelas_grandes_de_titulos_renderizam_em_lotes():
    src = (Path(__file__).resolve().parents[1] / "web/frontend/src/pages/TitulosPage.jsx").read_text(encoding="utf-8")
    assert src.count("lote.visiveis.map(") == 2  # Inadimplência e Risco
    assert "checked={selecionados.includes(key)}" not in src
