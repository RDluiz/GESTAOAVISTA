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
    agora = datetime.now(timezone.utc)
    expire = agora + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode["exp"] = expire
    # 07/12/2026 (Fase 3, item 8): início da sessão. O login põe agora; a
    # renovação repassa o do token anterior, e o teto SESSAO_MAX_HORAS conta daí.
    to_encode.setdefault("login_em", int(agora.timestamp()))
    return _jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def token_da_sessao(user: dict, login_em: int | None = None,
                    expires_delta: timedelta | None = None) -> str:
    """Token de acesso com a versão da senha (`sv`) e o início da sessão.

    07/12/2026 (Fase 3, item 8): trocar ou redefinir a senha incrementa
    `senha_versao` no web_users.db, e token com `sv` antigo deixa de valer
    (`deps.usuario_do_token`). 07/12/2026 (Fase 3B, item d): o Sair incrementa
    `sessao_versao`, e token com `ss` antigo deixa de valer do mesmo jeito."""
    dados = {"sub": user["username"], "sv": int(user.get("senha_versao") or 0),
             "ss": int(user.get("sessao_versao") or 0)}
    if login_em is not None:
        dados["login_em"] = int(login_em)
    return create_access_token(dados, expires_delta)


TOKEN_TESTE_MAX_MINUTOS = 15


def token_de_teste(user: dict, minutos: int = TOKEN_TESTE_MAX_MINUTOS) -> str:
    """Token para testar a API (scripts/token_teste.py): até 15 min, sem renovação.

    07/12/2026 (Fase 3): leva `teste` e a rota de renovação o recusa — senão
    ele viraria um token comum de 60 min, renovável até o teto da sessão."""
    minutos = int(minutos)
    if not 1 <= minutos <= TOKEN_TESTE_MAX_MINUTOS:
        raise ValueError(f"token de teste vale de 1 a {TOKEN_TESTE_MAX_MINUTOS} minutos")
    dados = {"sub": user["username"], "sv": int(user.get("senha_versao") or 0),
             "ss": int(user.get("sessao_versao") or 0), "teste": 1}
    return create_access_token(dados, timedelta(minutes=minutos))


def decode_token(token: str) -> dict | None:
    try:
        return _jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except _ErroToken:
        return None
    except Exception:
        return None  # token malformado de qualquer jeito = não autenticado
