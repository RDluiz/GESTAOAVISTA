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


# 07/12/2026 (Fase 3, item 8): pelo Cloudflare Tunnel toda conexão chega de
# 127.0.0.1 e o limite de login valeria para todos juntos.
# CORRIGIDO em 07/12/2026 (Fase 3B, item c): a Fase 3 adivinhava o proxy (vinda
# de 127.0.0.1 = túnel) e lia o CF-Connecting-IP e o último X-Forwarded-For.
# Mas de 127.0.0.1 também vem o navegador do próprio servidor, e nada nosso
# sobrescreve o X-Forwarded-For. Agora quem diz se há proxy é o .env
# (PROXY_CONFIAVEL, app/config.py):
#   nenhum (padrão): o IP é o da conexão; cabeçalho nenhum é lido.
#   cloudflare: o IP é o CF-Connecting-IP — a borda da Cloudflare sobrescreve o
#     que o cliente mandar —, aceito só da conexão local (o cloudflared); de
#     outro IP o cabeçalho é ignorado. Sem ele, ou inválido, vale a conexão.
# X-Forwarded-For nunca é lido. Pelo mesmo motivo a API sobe com
# --no-proxy-headers (web/*.bat): o padrão do uvicorn 0.40 é trocar o IP da
# conexão pelo X-Forwarded-For de quem conecta de 127.0.0.1, antes de o app
# ver a requisição — e aqui o modo "nenhum" leria o cabeçalho sem saber.
CONEXAO_DO_TUNEL = "127.0.0.1"


def ip_do_cliente(request) -> str:
    import ipaddress
    from app import config
    ip = get_remote_address(request)
    if config.PROXY_CONFIAVEL == "cloudflare" and ip == CONEXAO_DO_TUNEL:
        try:
            return str(ipaddress.ip_address(request.headers.get("cf-connecting-ip", "").strip()))
        except ValueError:
            pass
    return ip


limiter = Limiter(key_func=ip_do_cliente, storage_uri=_storage_uri())
