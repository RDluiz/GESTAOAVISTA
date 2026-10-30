"""Hash de senha com bcrypt direto (sem passlib).

Varredura de 30/10/2026 (pacote 3): o passlib está sem manutenção e quebra
com bcrypt >= 4.1. O formato do hash é o MESMO ($2b$12$...), então as senhas
já gravadas continuam valendo — ninguém precisa trocar.

`pwd_ctx` imita a parte do CryptContext que o sistema usava (.hash e
.verify), para os chamadores não mudarem.
"""
import bcrypt

ROUNDS = 12
_MAX_BYTES = 72  # limite do bcrypt; o passlib cortava aqui em silêncio


def _bytes(senha: str) -> bytes:
    # Mesmo corte que o passlib fazia: quem tem senha > 72 bytes continua
    # entrando (o bcrypt 5 recusaria com ValueError).
    return (senha or "").encode("utf-8")[:_MAX_BYTES]


def hash_senha(senha: str) -> str:
    return bcrypt.hashpw(_bytes(senha), bcrypt.gensalt(ROUNDS)).decode("ascii")


def confere_senha(senha: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_bytes(senha), (hashed or "").encode("ascii"))
    except (ValueError, TypeError):
        return False  # hash vazio/corrompido = senha não confere, nunca exceção


class _ContextoSenha:
    @staticmethod
    def hash(senha: str) -> str:
        return hash_senha(senha)

    @staticmethod
    def verify(senha: str, hashed: str) -> bool:
        return confere_senha(senha, hashed)


pwd_ctx = _ContextoSenha()
