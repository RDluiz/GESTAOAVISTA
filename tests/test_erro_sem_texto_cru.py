"""Erro inesperado não devolve o texto da exceção (Fase 3, 07/12/2026).

Pedido do Luiz antes de abrir o acesso pela internet: 39 rotas devolviam
`{"erro": str(e)}` — caminho de arquivo, SQL, nome de tabela e de biblioteca
iam parar na tela. Agora o cliente recebe "Erro interno (id xxxxxxxx). O
detalhe ficou no log do servidor." e o log guarda o texto com o MESMO id
(`app/erro_seguro.py::erro_interno`).

Dois testes: um varre o código (nenhum `str(e)`/`f"{e}"`/`repr(e)` em
`except Exception` fora de log), outro força a falha nas rotas que montam
`{"erro": ...}` e confere a resposta e o log.
"""
import ast
import logging
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[1]
APP = RAIZ / "web" / "backend" / "app"
if str(APP.parent) not in sys.path:
    sys.path.insert(0, str(APP.parent))

_APP_OK = True
try:
    from app.main import app
    from app.deps import get_backend, get_current_user
except Exception:  # pragma: no cover
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app não importa (SECRET_KEY/.env ausente)")

SEGREDO = r"no such table: tabela_secreta (C:\Users\fulano\pasta_secreta\dados.db)"
RE_GENERICA = re.compile(r"Erro interno \(id ([0-9a-f]{8})\)\. O detalhe ficou no log do servidor\.")
# Parâmetro obrigatório: sem ele a rota responde 422 antes do try.
PARAMS_OBRIGATORIOS = {"/api/vendas/busca": {"termo": "x"}, "/api/pncp/flags/detalhe": {"chave": "xyz"}}
LOG = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "print"}


# ── 1) varredura do código ──────────────────────────────────────────────────

def _amplo(h: ast.ExceptHandler) -> bool:
    if h.type is None:
        return True
    tipos = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
    return any(getattr(t, "id", getattr(t, "attr", "")) in ("Exception", "BaseException") for t in tipos)


def _texto_da_excecao_fora_de_log(arq: Path):
    """(linha, trecho) de str(e)/repr(e)/f"{e}"/e.args dentro de `except
    Exception as e`, fora de chamada de log/print e de teste de conteúdo
    (`"locked" in str(e)`)."""
    arvore = ast.parse(arq.read_text(encoding="utf-8"))
    pais = {f: no for no in ast.walk(arvore) for f in ast.iter_child_nodes(no)}
    for h in ast.walk(arvore):
        if not isinstance(h, ast.ExceptHandler) or not h.name or not _amplo(h):
            continue
        for no in ast.walk(ast.Module(body=h.body, type_ignores=[])):
            usa = (
                (isinstance(no, ast.Call) and getattr(no.func, "id", "") in ("str", "repr", "format")
                 and no.args and getattr(no.args[0], "id", "") == h.name)
                or (isinstance(no, ast.FormattedValue) and getattr(no.value, "id", "") == h.name)
                or (isinstance(no, ast.Attribute) and no.attr == "args" and getattr(no.value, "id", "") == h.name)
            )
            if not usa:
                continue
            p, livre = no, False
            while p in pais and p is not h:
                p = pais[p]
                if isinstance(p, ast.Compare):
                    livre = True
                    break
                if isinstance(p, ast.Call):
                    f = p.func
                    nome = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                    if nome in LOG or nome.startswith("_log"):
                        livre = True
                        break
            if not livre:
                yield no.lineno, ast.unparse(no)


def test_nenhum_except_exception_devolve_o_texto_da_excecao():
    # Exceções de domínio (ValueError de validação, ErroCarga do KPI) seguem
    # com a mensagem: são 4xx escritos por nós, não `except Exception`.
    achados = [f"{arq.relative_to(RAIZ)}:{linha} {trecho}"
               for arq in sorted(APP.rglob("*.py"))
               for linha, trecho in _texto_da_excecao_fora_de_log(arq)]
    assert achados == []


def test_nenhum_erro_str_e_sobrou():
    """Nenhum {"erro": str(x)} no código, nem fora de `except Exception`."""
    sobras = []
    for arq in sorted(APP.rglob("*.py")):
        for d in ast.walk(ast.parse(arq.read_text(encoding="utf-8"))):
            if isinstance(d, ast.Dict) and any(
                    isinstance(k, ast.Constant) and k.value == "erro"
                    and isinstance(v, ast.Call) and getattr(v.func, "id", "") == "str"
                    for k, v in zip(d.keys, d.values)):
                sobras.append(f"{arq.relative_to(RAIZ)}:{d.lineno}")
    assert sobras == []


# ── 2) falha forçada nas rotas ──────────────────────────────────────────────

class _BackendQueQuebra:
    """Qualquer acesso ao backend estoura com um texto que não pode vazar."""

    def __getattr__(self, nome):
        raise RuntimeError(SEGREDO)


def _rotas_com_chave_erro():
    """Rotas GET cuja função monta {"erro": erro_interno(e)} — as 38 das 39
    trocadas na Fase 3 (a 39ª, mercado._recalcular_plano, não é rota)."""
    alvo = set()
    for arq in sorted((APP / "routers").glob("*.py")):
        arvore = ast.parse(arq.read_text(encoding="utf-8"))
        for f in ast.walk(arvore):
            if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for d in ast.walk(f):
                if isinstance(d, ast.Dict) and any(
                        isinstance(k, ast.Constant) and k.value == "erro"
                        and isinstance(v, ast.Call) and getattr(v.func, "id", "") == "erro_interno"
                        for k, v in zip(d.keys, d.values)):
                    alvo.add((f"app.routers.{arq.stem}", f.name))
    rotas = []

    def rec(lista):
        for r in lista:
            sub = getattr(r, "original_router", None)
            if sub is not None:
                rec(sub.routes)
            elif getattr(r, "methods", None) and getattr(r, "endpoint", None):
                if (r.endpoint.__module__, r.endpoint.__name__) in alvo and "GET" in r.methods:
                    rotas.append(r)

    rec(app.routes)
    return rotas


@pytest.fixture
def cliente_que_quebra(mapa_isolado, monkeypatch):
    from fastapi.testclient import TestClient
    from app import deps, versao_dados
    quebra = _BackendQueQuebra()
    monkeypatch.setattr(deps, "_backend", quebra)

    def _estoura(*a, **k):
        raise RuntimeError(SEGREDO)

    # Estas rotas não chegam ao backend pelo caminho de cima: contratos tem
    # cache e try próprios no carregamento, o CMM por produto para antes do
    # cálculo quando não há vendas, e a lista de consultores cai no config.json.
    import pandas as pd
    monkeypatch.setattr("app.routers.contratos._carregar_contratos", _estoura)
    monkeypatch.setattr("app.routers.cmm._pp_cache", {})
    monkeypatch.setattr("app.routers.cmm._carregar_vendas_cmm", lambda *a, **k: pd.DataFrame({"x": [1]}))
    monkeypatch.setattr("app.routers.cmm._calcular_por_produto", _estoura)
    monkeypatch.setattr("app.routers.titulos.get_mapa_consultores", _estoura)
    versao_dados._aplicar_invalidacoes()
    app.dependency_overrides[get_backend] = lambda: quebra
    app.dependency_overrides[get_current_user] = lambda: {
        "username": "CHEFE", "role": "admin", "setor": None, "id": 1, "_sessao": {"login_em": 0}}
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(get_backend, None)
        app.dependency_overrides.pop(get_current_user, None)
        versao_dados._aplicar_invalidacoes()


def test_rotas_com_erro_devolvem_mensagem_generica_e_o_log_tem_o_mesmo_id(cliente_que_quebra, caplog):
    rotas = _rotas_com_chave_erro()
    assert len(rotas) >= 30, [r.path for r in rotas]
    genericas, outras = [], []
    with caplog.at_level(logging.ERROR, logger="oncoprod.erros_api"):
        for r in rotas:
            url = re.sub(r"\{[^}]+\}", "1", r.path)
            resp = cliente_que_quebra.get(url, params=PARAMS_OBRIGATORIOS.get(url))
            corpo = resp.text
            assert "tabela_secreta" not in corpo and "pasta_secreta" not in corpo, (url, corpo[:300])
            m = RE_GENERICA.search(corpo)
            if m:
                assert any(f"[erro {m.group(1)}]" in rec.getMessage() and "tabela_secreta" in rec.getMessage()
                           for rec in caplog.records), url
                genericas.append(url)
            else:
                outras.append((url, resp.status_code, corpo[:120]))
    print("genericas:", len(genericas), "outras:", outras)
    assert outras == []
