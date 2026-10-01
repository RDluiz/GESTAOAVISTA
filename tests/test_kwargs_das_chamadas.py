"""Chamada com keyword que a função não aceita — o erro que só aparece em uso.

Bug real de 11/09/2026, relatado pelo Luiz com o traceback na tela:

    TypeError: _confirmar_nos_itens() got an unexpected keyword argument 'descartes'

O `descartes` (rastro do critério 6) foi acrescentado em
`confirmar_moleculas_nos_itens` e no chamador `varrer`, mas NÃO no atalho do
meio, `_confirmar_nos_itens`. A varredura de Oportunidades quebrava — só quando
"conferir itens" estava ligado, que é justamente o caminho que os testes não
exercitavam. Python só descobre isso na hora da chamada.

Este teste faz a conferência estaticamente, com `ast`: para cada chamada a uma
função definida no MESMO arquivo, exige que toda keyword exista na assinatura.
É barato e pega a família inteira — wrapper que esquece de repassar parâmetro.

Limites conscientes (para não gerar falso positivo):
  · função com **kwargs aceita qualquer coisa — ignorada;
  · `obj.metodo(...)` de outro objeto não dá para resolver aqui — só `self.`.
"""
import ast
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
PASTAS = ("services", "web/backend/app", "scripts")


def _arquivos():
    return sorted(p for pasta in PASTAS for p in (RAIZ / pasta).rglob("*.py"))


def _assinaturas(arvore):
    """nome -> conjunto de parâmetros nomeáveis; None = tem **kwargs."""
    defs = {}
    for no in ast.walk(arvore):
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = no.args
            if a.kwarg:
                defs[no.name] = None
                continue
            nomes = ({x.arg for x in a.args} | {x.arg for x in a.posonlyargs}
                     | {x.arg for x in a.kwonlyargs})
            defs.setdefault(no.name, nomes)
    return defs


@pytest.mark.parametrize("arquivo", _arquivos(), ids=lambda p: p.name)
def test_toda_keyword_existe_na_assinatura(arquivo):
    try:
        arvore = ast.parse(arquivo.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        pytest.skip("arquivo não compila")
    defs = _assinaturas(arvore)

    erros = []
    for no in ast.walk(arvore):
        if not isinstance(no, ast.Call) or not no.keywords:
            continue
        f = no.func
        if isinstance(f, ast.Name):
            nome = f.id
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "self":
            nome = f.attr
        else:
            continue
        aceita = defs.get(nome, "ausente")
        if aceita in ("ausente", None):
            continue
        for kw in no.keywords:
            if kw.arg is not None and kw.arg not in aceita:
                erros.append(f"linha {no.lineno}: {nome}(..., {kw.arg}=...) — "
                             f"aceita apenas: {', '.join(sorted(aceita))}")

    assert not erros, (
        f"{arquivo.name}: chamada passa keyword que a função não recebe "
        f"(TypeError só na execução).\n  " + "\n  ".join(erros))


def test_o_proprio_guarda_pega_o_erro():
    """Sem isto, um bug no analisador passaria despercebido para sempre."""
    codigo = (
        "def _confirmar_nos_itens(client, candidatos, progresso=None, db=None):\n"
        "    return 1\n"
        "def varrer():\n"
        "    return _confirmar_nos_itens(c, l, p, descartes=[], db=d)\n"
    )
    arvore = ast.parse(codigo)
    defs = _assinaturas(arvore)
    assert "descartes" not in defs["_confirmar_nos_itens"]
    assert "db" in defs["_confirmar_nos_itens"]

    ok = ast.parse("def f(a, descartes=None): pass\ndef g(): f(1, descartes=[])\n")
    assert "descartes" in _assinaturas(ok)["f"]

    livre = ast.parse("def f(a, **kw): pass\ndef g(): f(1, qualquer=2)\n")
    assert _assinaturas(livre)["f"] is None
