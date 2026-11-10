"""Tarefa A1 (10/11/2026): teste de tela do aviso de corte na aba PNCP."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PNCP_TAB = RAIZ / "web" / "frontend" / "src" / "components" / "PncpTab.jsx"


def test_pncp_tab_mostra_banner_quando_lista_cortada():
    codigo = PNCP_TAB.read_text(encoding="utf-8")
    assert "cruz.truncado" in codigo
    assert "total_sem_limite" in codigo
    assert "a lista e a exportação estão cortadas; filtre por UF, molécula ou cliente para ver o resto." in codigo
