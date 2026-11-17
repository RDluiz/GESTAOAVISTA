"""Versão dos dados — avisa os OUTROS processos que um cache ficou velho.

PLANO_ESCALA_100, etapa 3 (06/10/2026).

Boa parte dos caches do sistema já se corrige sozinha por assinatura lida do
banco (contratos, reservas, olhos do PNCP, classificação REME, vendas na
camada do banco). Três não tinham assinatura e dependiam de alguém chamar a
invalidação NO MESMO PROCESSO:

- o cache TTL de `app/cache.py` (dashboard/agrupados — até 5 min velho);
- os caches do CMM (`invalidar_cache_vendas`), que somam contratos, vendas e
  as edições de info_contrato;
- o mapa de consultores (`invalidar_cache_consultores`) — o ESCOPO de acesso.

Com a API em vários processos, uma importação ou uma edição em Configurações
limpava o cache só do processo que atendeu aquela requisição; os outros
continuavam servindo o dado velho (no caso do mapa, o escopo velho).

Como funciona: quem invalida também chama `avisar()`, que incrementa
`versao_dados` no `app_meta`. Cada processo, a cada requisição, chama
`conferir()` (no máximo uma leitura a cada 5 s); se a versão mudou, limpa os
três caches locais. Funciona com SQLite numa máquina e continua valendo com
PostgreSQL. Não precisa de Redis.
"""
from __future__ import annotations

import importlib
import logging
import os
import threading
import time

logger = logging.getLogger("oncoprod.versao_dados")

CHAVE = "versao_dados"
INTERVALO_S = 5.0

#: Invalidações LOCAIS aplicadas quando outro processo avisa. (módulo, atributo)
INVALIDADORES = [
    ("app.cache", "cache.invalidate_all"),
    ("app.routers.cmm", "invalidar_cache_vendas"),
    ("app.mapa", "invalidar_cache_consultores"),
    ("app.routers.relatorio", "invalidar_cache_resposta"),
]

_estado = {"vista": None, "conferido_em": 0.0}
_lock = threading.Lock()
_aplicando = threading.local()


def _desligado() -> bool:
    # A suíte de testes liga isto (tests/conftest.py) para nunca gravar no
    # dados.db de produção.
    return os.environ.get("ONCOPROD_VERSAO_DADOS_OFF", "").strip() == "1"


def _db():
    """O banco do backend JÁ montado neste processo. Não monta um backend só
    para dar um aviso (num script solto, montar seria abrir o banco real)."""
    if _desligado():
        return None
    try:
        from app import deps
        b = deps._backend
        return b.db if b is not None else None
    except Exception:
        return None


def avisar(motivo: str = "") -> None:
    """Incrementa a versão. Chamado pelas funções de invalidação."""
    if getattr(_aplicando, "ativo", False):
        return  # é a própria conferência limpando — não gera novo aviso
    db = _db()
    if db is None:
        return
    try:
        conn = db.get_connection()
        try:
            conn.execute(
                "INSERT INTO app_meta(chave, valor) VALUES(?, '1') "
                "ON CONFLICT(chave) DO UPDATE SET "
                "valor = CAST(COALESCE(NULLIF(valor, ''), '0') AS INTEGER) + 1",
                (CHAVE,))
            conn.commit()
            v = conn.execute("SELECT valor FROM app_meta WHERE chave=?", (CHAVE,)).fetchone()
        finally:
            conn.close()
        with _lock:
            _estado["vista"] = str(v[0]) if v else None  # este processo já limpou
        if motivo:
            logger.debug("versao_dados -> %s (%s)", v and v[0], motivo)
    except Exception as e:
        logger.warning("Não consegui avisar a mudança de dados (%s) — outros "
                       "processos podem mostrar cache velho por alguns minutos.", e)


def _aplicar_invalidacoes() -> None:
    _aplicando.ativo = True
    try:
        for modulo, attr in INVALIDADORES:
            try:
                alvo = importlib.import_module(modulo)
                for parte in attr.split("."):
                    alvo = getattr(alvo, parte)
                alvo()
            except Exception as e:
                logger.warning("Invalidação %s.%s falhou (%s)", modulo, attr, e)
    finally:
        _aplicando.ativo = False


def conferir(forcar: bool = False) -> bool:
    """Se outro processo mudou os dados, limpa os caches locais. True = limpou."""
    agora = time.monotonic()
    with _lock:
        if not forcar and agora - _estado["conferido_em"] < INTERVALO_S:
            return False
        _estado["conferido_em"] = agora
    db = _db()
    if db is None:
        return False
    try:
        v = str(db.get_meta(CHAVE, "0") or "0")
    except Exception:
        return False
    with _lock:
        vista = _estado["vista"]
        _estado["vista"] = v
    if vista is None or vista == v:
        return False  # primeira leitura vira referência; ou nada mudou
    _aplicar_invalidacoes()
    logger.info("Dados mudaram em outro processo (versão %s -> %s): caches locais limpos.", vista, v)
    return True
