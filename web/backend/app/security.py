"""JWT — criação e verificação de tokens.

30/10/2026 (pacote 3 da varredura): PyJWT no lugar do python-jose (sem
manutenção, CVE-2024-33663/33664). Mesmo algoritmo (HS256) e mesma chave:
tokens emitidos antes continuam válidos. Se o PyJWT ainda não estiver
instalado no computador, cai no python-jose (fallback) para o login não
parar — rode `pip install -r web/backend/requirements.txt` para trocar.
"""
from datetime import datetime, timedelta, timezone

from app.config import SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES
from app.senhas import pwd_ctx  # noqa: F401  (reexportado: quem importava daqui continua funcionando)

try:
    import jwt as _jwt
    from jwt import PyJWTError as _ErroToken
    _BIBLIOTECA = "pyjwt"
except ImportError:  # fallback: PyJWT ainda não instalado
    from jose import jwt as _jwt, JWTError as _ErroToken
    _BIBLIOTECA = "python-jose"


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_ctx.verify(plain, hashed)


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode["exp"] = expire
    return _jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict | None:
    try:
        return _jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except _ErroToken:
        return None
    except Exception:
        return None  # token malformado de qualquer jeito = não autenticado
