"""Mapa de consultores — módulo compartilhado entre todos os routers.

Fonte da verdade: tabela `consultores` no banco (dados.db), que é onde a tela
de Configurações grava/edita UFs e clientes. O config.json é usado apenas como
fallback caso o banco esteja indisponível.

Isso garante que consultores criados/editados pela interface (inclusive os que
só têm clientes específicos, como ROBERTA) sejam refletidos em todos os
filtros e KPIs sem precisar mexer no config.json.
"""
import json
import os
import logging

logger = logging.getLogger("oncoprod.mapa")

# Caches globais (thread-safe pelo GIL para leitura, o que é suficiente aqui)
_mapacache = None
_consultor_clientes_cache = None
_consultores_full_cache = None

# Caminho do config.json — sobe 4 níveis a partir deste arquivo
_CONFIG_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "config.json")
)

# Reserva fixa REMOVIDA em 06/10/2026 (PLANO_ESCALA_100, 5.6). Ela trazia
# nomes de 2025 (DEBORAH, JAMILLE) que não batem mais com a tabela
# `consultores`: se o banco e o config.json falhassem juntos, o escopo de
# acesso viria de uma lista velha escrita no código. Sem fonte confiável, o
# mapa fica vazio e todo consultor cai no fail-closed de `get_user_ufs`.
_FALLBACK: dict = {}


def get_consultores_full() -> list[dict] | None:
    """Retorna a lista completa de consultores do banco:
    [{"nome": str, "ufs": [..], "clientes": [..], "ativo": bool}, ...]

    Cacheada em memória. Retorna None se o banco não estiver disponível
    (para que os callers possam recorrer ao fallback do config.json).

    IMPORTANTE: só cacheia resultado não-vazio. Logo após reiniciar o
    servidor, a primeira leitura pode pegar o banco ainda "lockado"
    (WAL/checkpoint) ou a instância de BackendLogica ainda sendo montada —
    `listar_consultores()` engole a exceção e devolve `[]`. Se cachearmos
    esse `[]`, a faixa de consultores fica vazia pelo resto da vida do
    processo, e nem um F5 resolve (o front pede de novo, mas o cache do
    backend continua vazio). Sem cachear o vazio, a próxima requisição tenta
    de novo e se autocorrige assim que o banco estiver pronto.
    """
    global _consultores_full_cache
    if _consultores_full_cache:
        return _consultores_full_cache
    try:
        from app.deps import get_backend_unsafe
        backend = get_backend_unsafe()
        if backend is None:
            return None
        lst = backend.db.listar_consultores()
        if lst:
            _consultores_full_cache = lst
        else:
            logger.warning("listar_consultores() devolveu vazio — não cacheando, tenta de novo na próxima chamada.")
        return lst
    except Exception as e:
        logger.warning(f"Erro ao carregar consultores do banco: {e}")
        return None


def _mapa_do_config() -> dict:
    """Lê o mapa {nome: [UFs]} do config.json (fallback)."""
    try:
        if not os.path.isfile(_CONFIG_PATH):
            logger.warning(f"config.json não encontrado em {_CONFIG_PATH}")
            return _FALLBACK
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            config = json.load(f)
        mapa = config.get("consultores")
        if mapa is None:
            logger.warning("Seção 'consultores' não encontrada em config.json")
            return _FALLBACK
        return mapa
    except Exception as e:
        logger.warning(f"Erro ao ler config.json: {e}")
        return _FALLBACK


def get_mapa_consultores() -> dict:
    """Retorna o MAPA_CONSULTORES no formato {NOME: [UFs]}.

    Prioriza a tabela `consultores` do banco (fonte da verdade). Cai para o
    config.json apenas se o banco não estiver acessível.

    Só cacheia o resultado vindo do banco. O fallback do config.json (que é
    incompleto — não tem quem só tem clientes específicos, ex.: ROBERTA) não
    é cacheado, para que a próxima chamada tente de novo o banco assim que
    ele estiver pronto, em vez de ficar presa no fallback pelo resto da vida
    do processo.
    """
    global _mapacache
    if _mapacache:
        return _mapacache

    lst = get_consultores_full()
    if lst:
        # Só consultor ATIVO dá escopo (5.5, 06/10/2026). Antes, desativar o
        # consultor em Configurações não tirava as UFs de quem tinha aquele
        # setor — `listar_consultores` traz ativos e inativos.
        mapa = {
            c["nome"].upper(): [u.upper() for u in (c.get("ufs") or [])]
            for c in lst if c.get("ativo", True)
        }
        _mapacache = mapa
        return mapa

    # Fallback: config.json / _FALLBACK — não cacheado (ver docstring)
    return _mapa_do_config()


def get_consultor_clientes() -> dict[str, list[str]]:
    """Retorna dict {NOME_CONSULTOR: [cliente1, cliente2, ...]} para os
    consultores que têm clientes específicos atribuídos.

    Lê da tabela consultores no banco de dados. Cacheia em memória.
    """
    global _consultor_clientes_cache
    if _consultor_clientes_cache is not None:
        return _consultor_clientes_cache
    try:
        lst = get_consultores_full()
        if not lst:
            # Banco ainda não disponível/vazio nesta tentativa — não cacheia,
            # para tentar de novo na próxima chamada (mesmo raciocínio de
            # get_consultores_full/get_mapa_consultores acima).
            return {}
        resultado = {}
        for c in lst:
            if c.get("clientes") and c.get("ativo", True):
                resultado[c["nome"].upper()] = [cli.upper() for cli in c["clientes"]]
        _consultor_clientes_cache = resultado
        return resultado
    except Exception as e:
        logger.warning(f"Erro ao carregar clientes dos consultores: {e}")
        return {}


def get_todos_clientes_alocados() -> set[str]:
    """Retorna set de TODOS os clientes que estão atribuídos a ALGUM consultor."""
    cc = get_consultor_clientes()
    todos = set()
    for clientes in cc.values():
        todos.update(clientes)
    return todos


def invalidar_cache_consultores():
    """Invalida todos os caches (lista completa, mapa UFs e clientes)."""
    global _mapacache, _consultor_clientes_cache, _consultores_full_cache
    _mapacache = None
    _consultor_clientes_cache = None
    _consultores_full_cache = None
    # O mapa é o ESCOPO de acesso: os outros processos da API precisam saber
    # na hora (PLANO_ESCALA_100, etapa 3).
    from app.versao_dados import avisar
    avisar("consultores")
