"""Verificação declarativa de RBAC nas rotas (pilar 3 — deny by default).

Inspeciona a árvore de dependências do FastAPI e garante que as rotas
críticas exijam o papel correto. Uma rota que mude de proteção sem este
teste acompanhar quebra o CI local (audit_gate/pytest).

Como rodar (da raiz):
    python -m pytest tests/test_rbac_rotas.py -v
"""
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

_APP_OK = True
try:
    from app.main import app
    from app.deps import get_current_user, require_admin, require_admin_ou_supervisor
except Exception:  # pragma: no cover
    _APP_OK = False


pytestmark = pytest.mark.skipif(
    not _APP_OK, reason="módulos do app indisponíveis (SECRET_KEY/.env ausente)")


def _rotas_reais():
    """Achata app.routes em rotas com .path/.methods de verdade.

    CORRIGIDO em 11/08/2026 (auditoria independente, achado A2.3): FastAPI
    recente envolve cada router incluído via `include_router()` num objeto
    `_IncludedRouter` sem `.path`/`.methods` diretos — as rotas de verdade
    ficam em `route.original_router.routes`. Sem recursar nisso, TODA rota
    "não era encontrada" e 21 dos 23 testes deste arquivo falhavam por um
    problema de introspecção, não de autorização real (confirmado batendo
    direto com curl: as rotas exigem auth normalmente).
    """
    out = []

    def rec(routes):
        for r in routes:
            sub = getattr(r, "original_router", None)
            if sub is not None:
                rec(sub.routes)
            elif getattr(r, "methods", None):
                out.append(r)

    rec(app.routes)
    return out


def _rota(method, path):
    for r in _rotas_reais():
        if method in r.methods and r.path == path:
            return r
    return None


def _dependencias_da_rota(route):
    """Nomes das funções usadas como dependências (Direto ou Depends())."""
    nomes = set()
    if not route:
        return nomes

    def _andar(dep):
        call = getattr(dep, "call", None)
        if call is not None:
            nome = getattr(call, "__name__", "") or str(call)
            nomes.add(nome)
        for sub in getattr(dep, "dependencies", []) or []:
            _andar(sub)

    _andar(route.dependant)
    return nomes


# Rotas que devem exigir admin (ou admin/supervisor) — operações destrutivas
# ou gerenciais. Nome da dependência exigida: "require_admin" ou
# "require_admin_ou_supervisor".
ROTAS_ADMIN = [
    ("POST", "/api/titulos/limpar_outlook", "apaga TODOS os títulos"),
    ("POST", "/api/titulos/importar", "importa CSV de títulos"),
    ("POST", "/api/titulos/importar_inadimplencia", "importa planilha de inadimplência"),
    ("POST", "/api/titulos/importar_outlook", "importa títulos do Outlook"),
    ("POST", "/api/cmm/info_contrato", "edita campos gerenciais de contrato"),
    ("POST", "/api/cmm/recarregar_cache", "força recarga de cache (DoS)"),
    ("POST", "/api/pncp/item", "dispara busca cara no PNCP"),
    ("POST", "/api/auditoria/", "executa auditoria global de e-mails"),
    ("POST", "/api/reme/vigilancia", "cadastra órgão em vigilância"),
    ("DELETE", "/api/reme/vigilancia/{cnpj}", "remove órgão de vigilância"),
    ("POST", "/api/produtos/importar", "importa produtos prioritários"),
    ("POST", "/api/produtos/monitorar", "liga/desliga monitoramento"),
    ("POST", "/api/importar/contratos", "substitui tabela de contratos"),
    ("POST", "/api/importar/vendas", "insere vendas em massa"),
    ("DELETE", "/api/vendas/", "apaga todas as vendas"),
    ("PUT", "/api/auth/users/{user_id}", "muda papel/setor/situação de conta"),
    ("POST", "/api/auth/users/{user_id}/redefinir-senha", "gera senha temporária"),
    # Fase 3B (item e, 07/12/2026): o Outlook é o desta máquina (COM)
    ("POST", "/api/reservas/importar_outlook", "importa/substitui reservas lendo o Outlook do servidor"),
    ("GET", "/api/reservas/outlook_disponivel", "abre o Outlook do servidor via COM"),
]


@pytest.mark.parametrize("method,path,justificativa", ROTAS_ADMIN)
def test_rota_destrutiva_exige_admin(method, path, justificativa):
    route = _rota(method, path)
    assert route is not None, f"rota {method} {path} não encontrada"
    nomes = _dependencias_da_rota(route)
    assert ("require_admin" in nomes or "require_admin_ou_supervisor" in nomes), \
        f"{method} {path} ({justificativa}) NÃO exige admin — autorização ausente"


# Rotas que devem exigir apenas autenticação (não podem ser públicas).
ROTAS_AUTENTICADAS = [
    ("GET", "/api/vendas/mobilelink_disponivel"),
    ("GET", "/api/titulos/outlook_disponivel"),
    ("GET", "/api/auditoria/outlook_disponivel"),
    ("GET", "/api/titulos/resumo"),
    ("GET", "/api/relatorio/"),
    ("GET", "/api/vendas/busca"),
    ("GET", "/api/badges"),
    ("POST", "/api/badges/visto"),
]


@pytest.mark.parametrize("method,path", ROTAS_AUTENTICADAS)
def test_rota_exige_autenticacao(method, path):
    route = _rota(method, path)
    assert route is not None, f"rota {method} {path} não encontrada"
    nomes = _dependencias_da_rota(route)
    assert "get_current_user" in nomes, \
        f"{method} {path} não exige get_current_user — rota pública"


def test_health_continua_publico():
    """Única rota deliberadamente pública: /api/health."""
    route = _rota("GET", "/api/health")
    assert route is not None
    nomes = _dependencias_da_rota(route)
    assert "get_current_user" not in nomes


def test_docs_desligados_por_padrao():
    """Swagger/Redoc não podem estar publicamente expostos."""
    assert app.docs_url is None, "docs_url deve ser None sem ENABLE_DOCS=1"
    assert app.redoc_url is None, "redoc_url deve ser None sem ENABLE_DOCS=1"
    assert app.openapi_url is None, "openapi_url deve ser None sem ENABLE_DOCS=1"
