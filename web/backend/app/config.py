"""Configurações da aplicação web GESTÃO A VISTA."""
import os
import pathlib
import sys

# Garante que o raiz do projeto está no sys.path para importar services/config
BASE_DIR = pathlib.Path(__file__).resolve().parents[3]  # .../RESERVA/
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# ── Carrega .env do raiz do projeto (antes de qualquer os.environ.get) ──
_env_path = BASE_DIR / ".env"
if _env_path.exists():
    try:
        with open(_env_path, encoding="utf-8") as _f:
            for _line in _f:
                _line = _line.strip()
                if not _line or _line.startswith("#") or "=" not in _line:
                    continue
                _key, _, _value = _line.partition("=")
                _key = _key.strip()
                _value = _value.strip().strip('"').strip("'")
                if _key and _key not in os.environ:
                    os.environ[_key] = _value
    except Exception:
        pass  # Se falhar ler .env, as variáveis de ambiente do sistema ainda valem

SECRET_KEY: str = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError(
        "SECRET_KEY não definida! Defina SECRET_KEY no arquivo .env.\n"
        "Para gerar uma chave: python -c \"import secrets; print(secrets.token_hex(32))\""
    )
ALGORITHM: str = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))  # 1 hora (antes era 8h)
# 07/12/2026 (Fase 3, item 8): teto absoluto da sessão. A renovação do token
# (/api/auth/refresh) é recusada depois de SESSAO_MAX_HORAS desde o login.
SESSAO_MAX_HORAS: float = float(os.environ.get("SESSAO_MAX_HORAS", "12"))

# 07/12/2026 (Fase 3B, item c): proxy na frente da API, para o limite de login
# contar pelo IP real (app/limiter.py). "nenhum" (padrão): o IP é o da conexão
# e cabeçalho nenhum é lido. "cloudflare": ligar SÓ com o acesso pelo
# Cloudflare Tunnel; o IP vem do CF-Connecting-IP. X-Forwarded-For nunca é lido.
_PROXIES_ACEITOS = ("nenhum", "cloudflare")


def proxy_confiavel(valor: str | None) -> str:
    """PROXY_CONFIAVEL normalizado. Erro de digitação não sobe a API: viraria
    "nenhum" calado e, pelo túnel, todos os consultores dividiriam a mesma
    conta do limite de login."""
    v = (valor or "").strip().lower() or "nenhum"
    if v not in _PROXIES_ACEITOS:
        raise RuntimeError(f"PROXY_CONFIAVEL inválido no .env: {valor!r}. Use 'nenhum' ou 'cloudflare'.")
    return v


PROXY_CONFIAVEL: str = proxy_confiavel(os.environ.get("PROXY_CONFIAVEL"))

# Banco de dados dos usuários web (separado do dados.db do desktop)
# Relativo vale a partir da pasta do sistema (29/10/2026), nunca do cwd.
_web_db_env = os.environ.get("WEB_DB_PATH", "").strip()
WEB_DB_PATH: str = str(
    (pathlib.Path(_web_db_env) if pathlib.Path(_web_db_env).is_absolute() else BASE_DIR / _web_db_env)
    if _web_db_env else BASE_DIR / "web_users.db"
)

# CORS — origens permitidas (separar por vírgula no .env)
CORS_ORIGINS: list[str] = os.environ.get(
    "CORS_ORIGINS", "http://localhost:5174,http://localhost:5173,http://localhost:3000"
).split(",")

APP_TITLE = "GESTÃO A VISTA Web API"
APP_VERSION = "1.0.0"
