"""Rotas de autenticação: login, me, usuários (admin)."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from app.limiter import limiter  # instância ÚNICA (ver app/limiter.py)
from app.security import verify_password, create_access_token
from app.models.user import (
    get_user_by_username, list_users, create_user, change_password
)
from app.schemas.auth import Token, UserCreate, UserOut, ChangePassword
from app.deps import get_current_user, require_admin

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=Token)
@limiter.limit("5/minute")
def login(request: Request, form: OAuth2PasswordRequestForm = Depends()):
    user = get_user_by_username(form.username)
    if not user or not verify_password(form.password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuário ou senha inválidos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = create_access_token({"sub": user["username"]})
    return Token(
        access_token=token,
        username=user["username"],
        role=user["role"],
        setor=user.get("setor"),
        trocar_senha=bool(user.get("deve_trocar_senha", 0)),
    )


@router.post("/refresh", response_model=Token)
def refresh_token(current_user: dict = Depends(get_current_user)):
    """Renova o token de acesso, mantendo a sessão viva enquanto o usuário
    está ativo no sistema.

    Exige um token ainda válido (`get_current_user` já rejeita token
    expirado/incorreto com 401) — não é uma renovação "sem fim": o front só
    chama isto enquanto detecta atividade recente do usuário. Quem ficar
    realmente parado além da validade do token continua sendo deslogado
    normalmente.
    """
    token = create_access_token({"sub": current_user["username"]})
    return Token(
        access_token=token,
        username=current_user["username"],
        role=current_user["role"],
        setor=current_user.get("setor"),
        trocar_senha=bool(current_user.get("deve_trocar_senha", 0)),
    )


@router.get("/me")
def me(current_user: dict = Depends(get_current_user)):
    return {
        "username": current_user["username"],
        "email":    current_user["email"],
        "role":     current_user["role"],
        "setor":    current_user.get("setor"),
        "trocar_senha": bool(current_user.get("deve_trocar_senha", 0)),
    }


@router.get("/users", response_model=list[UserOut])
def get_users(_admin=Depends(require_admin)):
    return list_users()


@router.post("/users", response_model=dict)
def add_user(body: UserCreate, _admin=Depends(require_admin)):
    result = create_user(body.username, body.email, body.password, body.role, body.setor)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin_atual: dict = Depends(require_admin)):
    """Exclui permanentemente um usuário.

    CORRIGIDO em 11/08/2026 (auditoria independente, achado B5/P1): a
    checagem antiga só bloqueava excluir o usuário literalmente chamado
    "admin" (comparação de string, não de papel). Isso não impedia um
    admin com outro nome de usuário de se autoexcluir, nem de excluir
    todos os OUTROS admins/supervisores um a um — reproduzi isso na
    auditoria: uma conta admin chamada "AUDIT_ADMIN" conseguiu se
    autoexcluir com sucesso (200 OK). Agora bloqueia por REGRA, não por
    nome: (1) ninguém pode excluir a própria conta por esta rota, sempre;
    (2) não é possível excluir o último administrador ATIVO, seja ele
    chamado "admin" ou qualquer outro nome.
    """
    from app.config import WEB_DB_PATH
    import sqlite3
    conn = sqlite3.connect(WEB_DB_PATH)
    try:
        row = conn.execute(
            "SELECT username, role, ativo FROM users WHERE id=?", (user_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Usuário não encontrado")
        username, role, ativo = row

        if user_id == admin_atual.get("id"):
            raise HTTPException(
                status_code=400,
                detail="Você não pode excluir a própria conta. Peça a outro administrador.",
            )

        if role == "admin" and ativo:
            total_admins_ativos = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND ativo=1"
            ).fetchone()[0]
            if total_admins_ativos <= 1:
                raise HTTPException(
                    status_code=400,
                    detail="Não é possível excluir o último administrador ativo do sistema.",
                )

        conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        conn.commit()
        return {"ok": True, "mensagem": f"Usuário '{username}' excluído permanentemente"}
    finally:
        conn.close()


@router.post("/change-password")
@limiter.limit("10/minute")
def change_password_endpoint(
    request: Request,
    body: ChangePassword,
    current_user: dict = Depends(get_current_user),
):
    """Permite que o próprio usuário altere sua senha."""
    result = change_password(
        current_user["username"],
        body.current_password,
        body.new_password,
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result
