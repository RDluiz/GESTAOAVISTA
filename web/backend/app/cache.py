"""
Cache TTL simples em memória — sem dependências externas (sem Redis).

Armazena resultados de funções caras (dashboard, agrupado) com expiração
por tempo. O cache é invalidado automaticamente quando dados são
reimportados ou manualmente via endpoint.

Uso:
    from app.cache import cache

    @cache.ttl(seconds=300)
    def minha_funcao_cara(param1, param2):
        ...
"""
import time
import threading
import logging
from functools import wraps

logger = logging.getLogger("oncoprod.cache")


class _TTLCache:
    """Cache thread-safe com expiração por TTL.

    Estrutura interna:
        _store[key] = (timestamp_criacao, resultado)
        _ttl_seconds: tempo de vida padrão em segundos

    A limpeza de entradas expiradas é lazy (feita na leitura).
    """

    def __init__(self):
        self._store: dict = {}
        self._lock = threading.Lock()

    def _make_key(self, func_name: str, args: tuple, kwargs: dict) -> str:
        """Gera chave única para a combinação de função + argumentos.

        Usa repr() em vez de hash() para não quebrar quando algum argumento
        não for hasheável (dict, list, DataFrame). repr é estável para os
        tipos simples usados como parâmetros de cache aqui.
        """
        kw_sorted = tuple(sorted(kwargs.items()))
        return f"{func_name}:{repr(args)}:{repr(kw_sorted)}"

    def get(self, key: str):
        """Retorna valor cacheado ou None se expirado/ausente."""
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            created_at, value = entry
            # Não verificamos expiração aqui — quem chama decide
            return value

    def set(self, key: str, value, ttl: int):
        """Armazena valor com timestamp de criação."""
        with self._lock:
            self._store[key] = (time.time(), value)

    def invalidate_all(self):
        """Limpa todo o cache (forçado por importação de dados)."""
        with self._lock:
            count = len(self._store)
            self._store.clear()
            if count > 0:
                logger.info(f"Cache limpo: {count} entradas removidas.")
        # Avisa os outros processos da API (PLANO_ESCALA_100, etapa 3).
        from app.versao_dados import avisar
        avisar("cache TTL")
        return count

    def ttl(self, seconds: int = 300):
        """Decorator: cacheia o resultado da função por `seconds` segundos.

        O cache é invalidado automaticamente se:
        - O TTL expirou
        - `invalidate_all()` for chamado (após importações)
        """
        def decorator(func):
            @wraps(func)
            def wrapper(*args, **kwargs):
                # Pula cache se veio com _no_cache=True (útil para debug)
                if kwargs.pop("_no_cache", False):
                    return func(*args, **kwargs)

                key = self._make_key(func.__name__, args[1:], kwargs)  # pula 'self'
                now = time.time()

                with self._lock:
                    entry = self._store.get(key)
                    if entry is not None:
                        created_at, value = entry
                        if (now - created_at) < seconds:
                            return value
                        # Expirado — remove lazy
                        del self._store[key]

                # Cache miss — executa e armazena
                result = func(*args, **kwargs)
                with self._lock:
                    self._store[key] = (now, result)
                return result
            return wrapper
        return decorator


# Singleton global — importe e use diretamente
cache = _TTLCache()
