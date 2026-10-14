"""Guarda: a faixa de consultores de Reservas precisa se autocorrigir sem F5.

Bug recorrente (relatado de novo em 14/10/2026): ReservasPage buscava
/reservas/chips UMA vez no mount com `.catch(() => {})`. Um 200 com
`consultores: []` (lista de consultores ainda não lida no backend) ou uma
falha definitiva deixava a faixa sem consultores até o F5 — o retry do axios
só cobre rede/5xx, não um 200 incompleto.

Teste estático (o front não tem suíte JS): falha se alguém voltar ao
padrão de chamada única.
"""
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
PAGINA = RAIZ / "web" / "frontend" / "src" / "pages" / "ReservasPage.jsx"
ROUTER = RAIZ / "web" / "backend" / "app" / "routers" / "reservas.py"


def test_front_nao_volta_a_buscar_chips_uma_vez_so():
    src = PAGINA.read_text(encoding="utf-8")
    # Toda chamada a /reservas/chips passa pelo carregarChips (que re-tenta).
    assert src.count("'/reservas/chips'") == 1, "chame carregarChips(), não api.get direto"
    assert not re.search(r"api\.get\('/reservas/chips'\)\s*\.then\(r => setChips\(r\.data\)\)", src)
    assert "consultores_ok === false" in src
    # Re-busca quando o mapa do contexto fica pronto.
    assert re.search(r"\[carregarChips, mapaCarregado, qtdConsultoresMapa\]", src)


def test_backend_sinaliza_lista_de_consultores_indisponivel():
    src = ROUTER.read_text(encoding="utf-8")
    bloco = src.split("def chips_reservas", 1)[1].split("@router.", 1)[0]
    # Todo return do endpoint carrega a flag.
    returns = re.findall(r"return \{[^}]*\}", bloco)
    assert returns, "endpoint de chips sem return?"
    for r in returns:
        assert "consultores_ok" in r, r
