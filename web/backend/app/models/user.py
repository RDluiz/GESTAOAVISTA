"""Modelo de usuário — armazenado em web_users.db (SQLite separado do dados.db).

Campos da tabela users:
  id, username, email, hashed_password, role, setor, ativo, created_at,
  deve_trocar_senha

Roles:
  admin       → acesso total (apenas admin)
  supervisor  → acesso total a todos os setores (Edir)
  consultor   → acesso restrito ao próprio setor

SEGURANÇA (revisão de 10/08/2026 — pilar "secrets"):
- Nenhuma senha padrão é embutida no código.
- Usuários seed existentes que ainda estão com UMA DAS SENHAS PADRÃO ANTIGAS
  são marcados com deve_trocar_senha=1 no boot (troca obrigatória no 1º login).
  A senha em si NUNCA é redefinida pelo sistema — apenas sinalizada.
- Usuários seed que ainda não existem NÃO são mais criados automaticamente;
  o admin cria pela tela de usuários (create_user já nasce com
  deve_trocar_senha=1, senha inicial é temporária).
- Se não existir NENHUM admin ativo, um é criado com senha ALEATÓRIA impressa
  uma única vez no log do boot (recuperação de acesso sem senha conhecida).
"""
import secrets
import sqlite3
import os
from app.config import WEB_DB_PATH


def _get_conn():
    conn = sqlite3.connect(WEB_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# Senhas padrão que JÁ ESTIVERAM no código-fonte. Não são usadas para criar
# nada novo — apenas para DETECTAR no banco quem ainda está com a senha antiga
# e forçar a troca. (Valores verificados apenas contra hash bcrypt; nunca
# logados nem armazenados.)
_SENHAS_PADRAO_ANTIGAS = ("Gestao@2026", "onco123")

# Usuários que historicamente eram criados automaticamente no boot. Hoje só
# servem de referência: existentes → sincroniza role/setor/email e marca troca
# de senha se ainda estiverem com senha padrão; inexistentes → não cria mais.
_SEED_ANTIGO = [
    ("admin",   "admin@oncoprod.com.br",   "admin",      None),
    ("Edir",    "edir@oncoprod.com.br",    "supervisor", None),
    ("ALYNE",   "alyne@oncoprod.com.br",   "consultor",  "ALYNE"),
    ("ANA",     "ana@oncoprod.com.br",     "consultor",  "ANA"),
    ("CLOVES",  "cloves@oncoprod.com.br",  "consultor",  "CLOVES"),
    ("DEBORAH", "deborah@oncoprod.com.br", "consultor",  "DEBORAH"),
    ("DIANE",   "diane@oncoprod.com.br",   "consultor",  "DIANE"),
    ("JAMILLE", "jamille@oncoprod.com.br", "consultor",  "JAMILLE"),
    ("LUIZ",    "luiz@oncoprod.com.br",    "consultor",  "LUIZ"),
]


def init_user_db():
    """Cria a tabela de usuários se não existir e aplica migrações.

    NUNCA redefine a senha de um usuário existente (comportamento antigo
    revertia a senha no boot quando role/setor/email divergiam).
    """
    conn = _get_conn()
    try:
        # Cria a tabela com suporte a setor e flag de troca de senha
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT    NOT NULL UNIQUE,
                email    TEXT    NOT NULL UNIQUE,
                hashed_password TEXT NOT NULL,
                role     TEXT    NOT NULL DEFAULT 'consultor',
                setor    TEXT    DEFAULT NULL,
                ativo    INTEGER NOT NULL DEFAULT 1,
                created_at TEXT DEFAULT (datetime('now')),
                deve_trocar_senha INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.commit()

        # Migrações: adiciona colunas que não existem
        for coluna in ("setor TEXT DEFAULT NULL",
                       "deve_trocar_senha INTEGER NOT NULL DEFAULT 0"):
            try:
                conn.execute(f"ALTER TABLE users ADD COLUMN {coluna}")
                conn.commit()
            except sqlite3.OperationalError:
                pass  # coluna já existe

        from passlib.context import CryptContext
        pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")

        # 1) Usuários existentes do seed antigo: sincroniza papel/setor/email
        #    e marca troca obrigatória se ainda usam senha padrão conhecida.
        for username, email, role, setor in _SEED_ANTIGO:
            _marcar_se_senha_antiga(conn, pwd_ctx, username, email, role, setor)

        # 2) Garantir pelo menos um admin (senha aleatória impressa no log).
        _garantir_admin(conn, pwd_ctx)

        # 3) Remove usuários antigos criados com dados errados
        for velho in ("Deborah",):
            conn.execute(
                "DELETE FROM users WHERE username = ? AND username != 'DEBORAH'",
                (velho,))
        conn.commit()

    finally:
        conn.close()


def _marcar_se_senha_antiga(conn, pwd_ctx, username, email, role, setor):
    """Sincroniza role/setor/email e marca deve_trocar_senha=1 quando a senha
    atual do usuário ainda é uma das padrão antigas conhecidas.

    hashed_password NUNCA é alterada aqui.
    """
    existing = conn.execute(
        "SELECT id, role, setor, email, hashed_password, deve_trocar_senha "
        "FROM users WHERE username = ?", (username,)).fetchone()
    if not existing:
        return  # usuário não existe — não criar automaticamente
    if (existing["role"] != role or existing["setor"] != setor
            or existing["email"] != email):
        conn.execute(
            "UPDATE users SET role=?, setor=?, email=? WHERE id=?",
            (role, setor, email, existing["id"]))
    if existing["hashed_password"] and not existing["deve_trocar_senha"]:
        for senha in _SENHAS_PADRAO_ANTIGAS:
            try:
                if pwd_ctx.verify(senha, existing["hashed_password"]):
                    conn.execute(
                        "UPDATE users SET deve_trocar_senha=1 WHERE id=?",
                        (existing["id"],))
                    break
            except Exception:
                pass  # hash malformado — não bloquear o boot
    conn.commit()


def _garantir_admin(conn, pwd_ctx):
    """Cria um admin com senha aleatória se não existir nenhum ativo.

    A senha é impressa UMA vez no log do boot — é a única forma de
    recuperação de acesso sem senha embutida no código.
    """
    tem_admin = conn.execute(
        "SELECT 1 FROM users WHERE role='admin' AND ativo=1").fetchone()
    if tem_admin:
        return
    senha = secrets.token_urlsafe(18)
    hashed = pwd_ctx.hash(senha)
    conn.execute(
        "INSERT INTO users (username, email, hashed_password, role, setor, "
        "deve_trocar_senha) VALUES (?,?,?,?,?,1)",
        ("admin", "admin@oncoprod.com.br", hashed, "admin", None))
    conn.commit()
    print("=" * 62)
    print("  ADMIN CRIADO COM SENHA ALEATÓRIA (troque no 1º login):")
    print(f"    usuário: admin")
    print(f"    senha : {senha}")
    print("  Este aviso aparece uma única vez no log do boot.")
    print("=" * 62)


def get_user_by_username(username: str) -> dict | None:
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ? AND ativo = 1", (username,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_users() -> list[dict]:
    conn = _get_conn()
    try:
        rows = conn.execute(
            "SELECT id, username, email, role, setor, ativo, created_at, "
            "deve_trocar_senha FROM users ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_user(username: str, email: str, password: str, role: str = "consultor", setor: str = None) -> dict:
    """Cria usuário. A senha informada é temporária: nasce com
    deve_trocar_senha=1 (troca obrigatória no 1º login)."""
    from passlib.context import CryptContext
    pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
    hashed = pwd_ctx.hash(password)
    conn = _get_conn()
    try:
        conn.execute(
            "INSERT INTO users (username, email, hashed_password, role, setor, "
            "deve_trocar_senha) VALUES (?,?,?,?,?,1)",
            (username, email, hashed, role, setor)
        )
        conn.commit()
        return {"ok": True, "username": username}
    except sqlite3.IntegrityError as e:
        return {"ok": False, "error": str(e)}
    finally:
        conn.close()


def change_password(username: str, current_password: str, new_password: str) -> dict:
    """Altera a senha do usuário. Valida a senha atual antes.

    Ao trocar, limpa a flag deve_trocar_senha (troca obrigatória cumprida).
    """
    from passlib.context import CryptContext
    pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")

    user = get_user_by_username(username)
    if not user:
        return {"ok": False, "error": "Usuário não encontrado"}

    if not pwd_ctx.verify(current_password, user["hashed_password"]):
        return {"ok": False, "error": "Senha atual incorreta"}

    if len(new_password) < 8:
        return {"ok": False, "error": "A nova senha deve ter pelo menos 8 caracteres"}

    nova_hashed = pwd_ctx.hash(new_password)
    conn = _get_conn()
    try:
        conn.execute(
            "UPDATE users SET hashed_password = ?, deve_trocar_senha = 0 "
            "WHERE username = ?",
            (nova_hashed, username)
        )
        conn.commit()
        return {"ok": True, "mensagem": "Senha alterada com sucesso"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        conn.close()
