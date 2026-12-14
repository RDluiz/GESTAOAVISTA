"""Aviso de atualização pronta na tela (10/12/2026) — o front é coberto lendo o .jsx.

Travas: só o admin consulta; o prefixo da API não dobra (axios já tem baseURL '/api',
ver frontend_prefixo_api); o texto manda fechar e abrir o sistema.
"""
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "web" / "frontend" / "src"
LAYOUT = (SRC / "components" / "Layout.jsx").read_text(encoding="utf-8")
API = (SRC / "api" / "atualizacao.js").read_text(encoding="utf-8")


def test_api_nao_dobra_o_prefixo():
    assert "'/meta/atualizacao'" in API
    assert "'/api/" not in API


def test_so_o_admin_consulta():
    assert "const ehAdmin = user?.role === 'admin'" in LAYOUT
    assert "if (!ehAdmin) return undefined" in LAYOUT


def test_banner_mostra_so_com_atualizacao_pronta_e_manda_reabrir():
    assert "{atualizacaoPronta && (" in LAYOUT
    assert "feche esta janela do sistema e abra de novo" in LAYOUT
    assert "r?.disponivel ? r : null" in LAYOUT


def test_consulta_a_cada_30_min_e_limpa_o_intervalo():
    assert "30 * 60 * 1000" in LAYOUT
    assert "clearInterval(t)" in LAYOUT
