"""A tela conhece o status SEM_VENCEDOR (09/11/2026).

Lê os .js/.jsx como os outros test_frontend_*: não há test runner JavaScript.
O que se trava aqui é o CONTRATO entre backend e tela — o status novo que o
backend devolve tem cor, chip, legenda e card; e o rótulo do INDEFINIDO deixa
de dizer "Sem vencedor", que era falso (ver test_status_sem_vencedor.py).
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"
PNCP_JS = (SRC / "utils" / "pncp.js").read_text(encoding="utf-8")
DATATABLE = (SRC / "components" / "DataTable.jsx").read_text(encoding="utf-8")
PNCP_TAB = (SRC / "components" / "PncpTab.jsx").read_text(encoding="utf-8")


def _bloco(texto, inicio):
    """Do `inicio` até o fechamento da estrutura (próximo '\n}' ou '\n]')."""
    i = texto.index(inicio)
    fim = min(x for x in (texto.find("\n}", i), texto.find("\n]", i)) if x > 0)
    return texto[i:fim]


def test_pncp_status_tem_sem_vencedor_laranja():
    bloco = _bloco(PNCP_JS, "export const PNCP_STATUS = {")
    assert re.search(r"SEM_VENCEDOR:\s*\{[^}]*olho:\s*'laranja'", bloco)


def test_indefinido_nao_se_chama_mais_sem_vencedor():
    bloco = _bloco(PNCP_JS, "export const PNCP_STATUS = {")
    linha = next(l for l in bloco.splitlines() if l.strip().startswith("INDEFINIDO:"))
    assert "Sem vencedor" not in linha
    assert "Resultado não divulgado" in linha


def test_chips_e_legenda_tem_laranja():
    assert re.search(r"key:\s*'laranja'", _bloco(PNCP_JS, "export const PNCP_CHIPS = ["))
    assert "bg-orange-500" in _bloco(PNCP_JS, "export const PNCP_LEGENDA = [")


def test_olho_tem_tooltip_para_sem_vencedor():
    i = PNCP_JS.index("case 'SEM_VENCEDOR':")
    caso = PNCP_JS[i:PNCP_JS.index("break", i)]
    assert "situacao_item" in caso and "divergente" in caso


def test_icone_do_card_sem_vencedor_esta_importado():
    bloco = _bloco(PNCP_TAB, "const cards = [")
    linha = next(l for l in bloco.splitlines() if "key: 'sem_vencedor'" in l)
    icone = re.search(r"icon:\s*(\w+)", linha).group(1)
    importacao = PNCP_TAB[:PNCP_TAB.index("from 'lucide-react'")]
    assert re.search(rf"\b{icone}\b", importacao), f"{icone} não está importado"


def test_datatable_pinta_o_olho_laranja():
    assert re.search(r"laranja:\s*'text-orange", _bloco(DATATABLE, "const EYE_CORES = {"))


def test_pncp_tab_tem_card_sem_vencedor():
    bloco = _bloco(PNCP_TAB, "const cards = [")
    assert "key: 'sem_vencedor'" in bloco and "resumo?.sem_vencedor" in bloco
    linha = next(l for l in bloco.splitlines() if "key: 'indefinido'" in l)
    assert "Resultado não divulgado" in linha
