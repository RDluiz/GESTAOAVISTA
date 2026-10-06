"""Etapa 3 do PLANO_ESCALA_100 (06/10/2026) — caches entre processos.

Uma importação ou edição de consultor num processo da API tem de limpar o
cache dos OUTROS processos. Aqui, "dois processos" = dois estados locais
apontando para o mesmo banco temporário.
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
    from app import versao_dados as V
except Exception:  # pragma: no cover
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app indisponível (SECRET_KEY/.env)")


@pytest.fixture
def ligado(db_vazio, monkeypatch):
    monkeypatch.delenv("ONCOPROD_VERSAO_DADOS_OFF", raising=False)
    monkeypatch.setattr(V, "_db", lambda: db_vazio)
    monkeypatch.setattr(V, "_estado", {"vista": None, "conferido_em": 0.0})
    limpou = []
    monkeypatch.setattr(V, "_aplicar_invalidacoes", lambda: limpou.append(1))
    return db_vazio, limpou


def test_aviso_de_outro_processo_limpa_o_cache_local(ligado):
    db, limpou = ligado
    assert V.conferir(forcar=True) is False          # primeira leitura = referência
    # outro processo invalida e avisa (simulado: incrementa direto no banco)
    db.set_meta(V.CHAVE, str(int(db.get_meta(V.CHAVE, "0") or 0) + 1))
    assert V.conferir(forcar=True) is True
    assert limpou == [1]
    assert V.conferir(forcar=True) is False          # já aplicado


def test_quem_avisa_nao_limpa_de_novo(ligado):
    db, limpou = ligado
    V.conferir(forcar=True)
    V.avisar("teste")                                 # este processo mudou
    assert db.get_meta(V.CHAVE) == "1"
    assert V.conferir(forcar=True) is False          # já tinha limpado
    assert limpou == []


def test_conferencia_e_espacada(ligado):
    db, limpou = ligado
    V.conferir(forcar=True)
    db.set_meta(V.CHAVE, "99")
    assert V.conferir() is False                      # dentro dos 5 s: nem lê o banco
    assert V.conferir(forcar=True) is True


def test_desligado_na_suite_por_padrao(monkeypatch):
    monkeypatch.setenv("ONCOPROD_VERSAO_DADOS_OFF", "1")
    assert V._db() is None


def test_invalidadores_existem_e_nao_reavisam(db_vazio, monkeypatch):
    """As três invalidações locais existem com esses nomes, e rodá-las pela
    conferência não gera um novo aviso (senão os processos se avisariam em loop)."""
    monkeypatch.delenv("ONCOPROD_VERSAO_DADOS_OFF", raising=False)
    monkeypatch.setattr(V, "_db", lambda: db_vazio)
    V._aplicar_invalidacoes()
    assert db_vazio.get_meta(V.CHAVE, None) is None


def test_invalidacoes_avisam(db_vazio, monkeypatch):
    monkeypatch.delenv("ONCOPROD_VERSAO_DADOS_OFF", raising=False)
    monkeypatch.setattr(V, "_db", lambda: db_vazio)
    from app.cache import cache
    from app.routers.cmm import invalidar_cache_vendas
    from app.mapa import invalidar_cache_consultores
    cache.invalidate_all()
    invalidar_cache_vendas()
    invalidar_cache_consultores()
    assert db_vazio.get_meta(V.CHAVE) == "3"


def test_limite_de_login_sem_redis_fica_em_memoria(monkeypatch):
    from app import limiter as L
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert L._storage_uri() == "memory://"
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    try:
        import redis  # noqa: F401
        assert L._storage_uri() == "redis://localhost:6379/0"
    except ImportError:
        assert L._storage_uri() == "memory://"   # sem o pacote, não derruba a API
