"""O cliente axios já tem baseURL '/api' — chamar '/api/...' na página duplica.

Erro real, 09/09/2026: `api.get('/api/pncp/vinculos/sugestoes')` virou
`GET /api/api/pncp/vinculos/sugestoes` e devolveu 404 em tudo. O sintoma na tela
("Not Found", zero sugestões) parecia banco vazio ou rota não registrada, e o
custo foi um ciclo inteiro de ida e volta com o Luiz. Só o log do uvicorn mostrou
o caminho dobrado. Um grep resolve para sempre.
"""
import re
from pathlib import Path

import pytest

PAGES = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"
CHAMADA = re.compile(r"""api\.(?:get|post|put|delete|patch)\(\s*[`'"]/api/""")


@pytest.mark.parametrize("arquivo", sorted(PAGES.rglob("*.jsx")),
                         ids=lambda p: p.name)
def test_chamada_nao_repete_o_prefixo_api(arquivo):
    texto = arquivo.read_text(encoding="utf-8", errors="ignore")
    erradas = [linha for linha in texto.splitlines() if CHAMADA.search(linha)]
    assert not erradas, (
        f"{arquivo.name}: o baseURL do axios já é '/api'. Use api.get('/pncp/...'), "
        f"não '/api/pncp/...'. Linhas:\n  " + "\n  ".join(l.strip() for l in erradas))


def test_o_proprio_guarda_pega_o_erro():
    """Sem isto, um regex quebrado passaria despercebido para sempre."""
    assert CHAMADA.search("""api.get('/api/pncp/vinculos/sugestoes')""")
    assert CHAMADA.search("""const r = await api.post(`/api/pncp/vinculos/${id}/decidir`)""")
    assert not CHAMADA.search("""api.get('/pncp/vinculos/sugestoes')""")
    assert not CHAMADA.search("""api.get('/contratos/')""")
