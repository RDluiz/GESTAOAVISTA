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
from app.erro_seguro import erro_interno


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
                deve_trocar_senha INTEGER NOT NULL DEFAULT 0,
                senha_versao INTEGER NOT NULL DEFAULT 0,
                sessao_versao INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.commit()

        # 07/12/2026 (Fase 3, item 8): versão da senha, que vai no token (`sv`).
        # 07/12/2026 (Fase 3B, item d): versão da sessão (`ss`); o Sair a
        # incrementa e derruba os tokens do usuário em todos os aparelhos.
        # Banco com usuários ganha UM zip antes de mudar o esquema, com o nome
        # das colunas que faltam (Backups/backup_antes_sessao_versao_*.zip na
        # produção, que já tem senha_versao); sem o zip, não migra.
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        faltam = [c for c in ("senha_versao", "sessao_versao") if c not in colunas]
        if faltam:
            if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                from pathlib import Path
                from backup_auto import backup_antes_de_migrar
                backup_antes_de_migrar(Path(WEB_DB_PATH), "_".join(faltam))
            for coluna in faltam:
                conn.execute(f"ALTER TABLE users ADD COLUMN {coluna} INTEGER NOT NULL DEFAULT 0")
            conn.commit()

        # Migrações: adiciona colunas que não existem
        for coluna in ("setor TEXT DEFAULT NULL",
                       "deve_trocar_senha INTEGER NOT NULL DEFAULT 0"):
            try:
                conn.execute(f"ALTER TABLE users ADD COLUMN {coluna}")
                conn.commit()
            except sqlite3.OperationalError:
                pass  # coluna já existe

        from app.senhas import pwd_ctx

        # 1) Usuários existentes do seed antigo: marca troca obrigatória se
        #    ainda usam senha padrão conhecida (não mexe em papel/setor).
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
    """Marca deve_trocar_senha=1 quando a senha atual do usuário ainda é uma
    das padrão antigas conhecidas. Não altera papel, setor nem e-mail.

    hashed_password NUNCA é alterada aqui.
    """
    existing = conn.execute(
        "SELECT id, hashed_password, deve_trocar_senha "
        "FROM users WHERE username = ?", (username,)).fetchone()
    if not existing:
        return  # usuário não existe — não criar automaticamente
    # REMOVIDO em 06/10/2026 (PLANO_ESCALA_100, 5.2): aqui havia um UPDATE
    # que, a cada boot, recolocava papel/setor/e-mail do seed de 2025 nas 9
    # contas antigas. Toda edição feita pelo admin era desfeita no reinício
    # seguinte — e foi assim que DEBORAH voltou para o setor "DEBORAH",
    # que não existe mais na tabela `consultores`. O cadastro agora é do
    # admin, pela tela de usuários; o seed só sinaliza senha padrão antiga.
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
    from app.senhas import pwd_ctx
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
        return {"ok": False, "error": erro_interno(e)}
    finally:
        conn.close()


def change_password(username: str, current_password: str, new_password: str) -> dict:
    """Altera a senha do usuário. Valida a senha atual antes.

    Ao trocar, limpa a flag deve_trocar_senha (troca obrigatória cumprida).
    """
    from app.senhas import pwd_ctx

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
            "UPDATE users SET hashed_password = ?, deve_trocar_senha = 0, "
            "senha_versao = senha_versao + 1 WHERE username = ?",
            (nova_hashed, username)
        )
        conn.commit()
        return {"ok": True, "mensagem": "Senha alterada com sucesso"}
    except Exception as e:
        return {"ok": False, "error": erro_interno(e)}
    finally:
        conn.close()


# ──────────────────────────────────────────────────────────────────────────
# Administração de contas (PLANO_ESCALA_100, 5.4 — 06/10/2026)
# ──────────────────────────────────────────────────────────────────────────

PAPEIS_VALIDOS = ("admin", "supervisor", "consultor")


def validar_papel_setor(role: str, setor: str | None, setores_validos) -> tuple[str | None, str | None]:
    """Normaliza e valida o par papel/setor de uma conta.

    Devolve (setor_normalizado, erro). Regras:
    - papel precisa ser admin, supervisor ou consultor;
    - consultor PRECISA de setor, e o setor precisa ser um consultor ATIVO
      cadastrado em Configurações (`setores_validos`) — consultor sem setor
      enxergava o país inteiro até 06/10/2026;
    - admin/supervisor não têm setor (veem tudo); o que vier é descartado.
    """
    if role not in PAPEIS_VALIDOS:
        return None, f"Perfil inválido: '{role}'. Use admin, supervisor ou consultor."
    if role != "consultor":
        return None, None
    setor_n = (setor or "").strip().upper()
    if not setor_n:
        return None, "Consultor precisa de um setor (o consultor cadastrado em Configurações)."
    validos = {str(v).strip().upper() for v in (setores_validos or [])}
    if setor_n not in validos:
        return None, (f"Setor '{setor_n}' não está cadastrado (ou está inativo) em "
                      f"Configurações → Consultores. Cadastre-o lá primeiro.")
    return setor_n, None


def get_user_by_id(user_id: int) -> dict | None:
    conn = _get_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def contar_admins_ativos(excluir_id: int | None = None) -> int:
    conn = _get_conn()
    try:
        if excluir_id is None:
            return conn.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND ativo=1").fetchone()[0]
        return conn.execute(
            "SELECT COUNT(*) FROM users WHERE role='admin' AND ativo=1 AND id<>?",
            (excluir_id,)).fetchone()[0]
    finally:
        conn.close()


def update_user(user_id: int, *, email: str, role: str, setor: str | None, ativo: bool) -> dict:
    """Atualiza e-mail, papel, setor e situação. A validação de regra de
    negócio (setor cadastrado, último admin, autoedição) fica no router."""
    conn = _get_conn()
    try:
        conn.execute(
            "UPDATE users SET email=?, role=?, setor=?, ativo=? WHERE id=?",
            (email, role, setor, 1 if ativo else 0, user_id))
        conn.commit()
        return {"ok": True}
    except sqlite3.IntegrityError as e:
        return {"ok": False, "error": f"E-mail já usado por outra conta."}
    finally:
        conn.close()


def redefinir_senha(user_id: int) -> dict:
    """Gera uma senha temporária, grava o hash e obriga a troca no próximo
    login. A senha em texto só existe na resposta desta chamada — não é
    gravada nem logada."""
    from app.senhas import pwd_ctx
    senha = secrets.token_urlsafe(9)
    conn = _get_conn()
    try:
        cur = conn.execute(
            "UPDATE users SET hashed_password=?, deve_trocar_senha=1, "
            "senha_versao = senha_versao + 1 WHERE id=?",
            (pwd_ctx.hash(senha), user_id))
        conn.commit()
        if cur.rowcount == 0:
            return {"ok": False, "error": "Usuário não encontrado"}
        return {"ok": True, "senha_temporaria": senha}
    finally:
        conn.close()


def encerrar_sessoes(username: str) -> None:
    """Sair (Fase 3B, item d, 07/12/2026): incrementa `sessao_versao`, e todo
    token emitido antes para este usuário — em qualquer aparelho — deixa de
    valer (`deps.usuario_do_token`). A senha não muda."""
    conn = _get_conn()
    try:
        conn.execute("UPDATE users SET sessao_versao = sessao_versao + 1 WHERE username = ?", (username,))
        conn.commit()
    finally:
        conn.close()
