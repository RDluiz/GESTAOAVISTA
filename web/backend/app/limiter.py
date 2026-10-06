"""Rate limiter central (slowapi) — UMA instância para a app inteira.

Bug corrigido em 10/08/2026: o router auth.py criava a própria instância de
Limiter e o main.py deixava `app.state.limiter = None`. O handler padrão do
slowapi chama `request.app.state.limiter._inject_headers(...)` — com None,
exceder o limite devolvia 500 em vez de 429, e sem `Retry-After` o cliente
não sabia quando tentar de novo.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

# key_func = IP de origem. Na LAN todos compartilham o IP do escritório —
# por isso os limites de login são conservadores e rotas sensíveis usam
# limites maiores. Quando houver autenticação, os limites por usuário
# entram no app (ver docs/SEGURANCA.md).
import logging
import os

_log = logging.getLogger("oncoprod.limiter")


def _storage_uri() -> str:
    """REDIS_URL no .env → o limite passa a ser COMPARTILHADO entre os
    processos da API (PLANO_ESCALA_100, etapa 3). Em memória, cada processo
    conta sozinho: com 4 processos, "5 tentativas de login por minuto" vira
    até 20. Sem a variável (ou sem o pacote `redis`), segue em memória.
    """
    url = os.environ.get("REDIS_URL", "").strip()
    if not url:
        return "memory://"
    try:
        import redis  # noqa: F401
    except ImportError:
        _log.warning("REDIS_URL definida, mas o pacote 'redis' não está instalado "
                     "(pip install redis). Limite de login segue em memória.")
        return "memory://"
    return url


# ATENÇÃO atrás de proxy (Nginx/IIS no servidor): o IP de origem de toda
# requisição vira o do proxy, e o limite de login passa a valer para TODOS os
# usuários juntos. Suba o uvicorn com
#   --proxy-headers --forwarded-allow-ips=127.0.0.1
# para o IP real chegar aqui (ver docs/PLANO_ESCALA_100.md).
limiter = Limiter(key_func=get_remote_address, storage_uri=_storage_uri())
