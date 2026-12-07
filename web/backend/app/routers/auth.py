"""Rotas de autenticação: login, me, usuários (admin)."""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from app.limiter import limiter  # instância ÚNICA (ver app/limiter.py)
import time

from app.config import SESSAO_MAX_HORAS
from app.security import verify_password, token_da_sessao
from app.models.user import (
    get_user_by_username, list_users, create_user, change_password,
    validar_papel_setor, get_user_by_id, contar_admins_ativos, update_user,
    redefinir_senha, encerrar_sessoes,
)
from app.schemas.auth import Token, UserCreate, UserOut, UserUpdate, ChangePassword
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
    token = token_da_sessao(user)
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
    # 07/12/2026 (Fase 3): token de teste (scripts/token_teste.py) vale até
    # 15 min; renovado, viraria um token comum de 60 min.
    if current_user["_sessao"].get("teste"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Token de teste não se renova: gere outro (até 15 min).")
    # 07/12/2026 (Fase 3, item 8): teto absoluto. A renovação mantinha a
    # sessão viva para sempre enquanto houvesse atividade; agora, depois de
    # SESSAO_MAX_HORAS desde o login, ela é recusada e a tela pede login.
    login_em = current_user["_sessao"]["login_em"]
    if time.time() - login_em > SESSAO_MAX_HORAS * 3600:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sessão expirada: faça login de novo.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = token_da_sessao(current_user, login_em=login_em)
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


@router.post("/logout")
def logout(current_user: dict = Depends(get_current_user)):
    """Sair (Fase 3B, item d, 07/12/2026). Antes o Sair só apagava o token do
    navegador, e uma cópia do token seguia valendo até vencer. Agora o
    servidor incrementa `sessao_versao`: TODOS os tokens deste usuário morrem,
    em todos os aparelhos (celular, outro computador), não só o deste
    navegador. Vale também com a troca de senha pendente
    (deps.ROTAS_COM_TROCA_PENDENTE)."""
    encerrar_sessoes(current_user["username"])
    return {"ok": True, "mensagem": "Sessão encerrada em todos os aparelhos."}


def _setores_validos() -> list[str]:
    """Consultores ATIVOS de Configurações — os únicos setores que dão escopo."""
    from app.mapa import get_mapa_consultores
    return list(get_mapa_consultores().keys())


@router.get("/users", response_model=list[UserOut])
def get_users(_admin=Depends(require_admin)):
    from services.fuso import utc_para_brasilia
    validos = {s.upper() for s in _setores_validos()}
    out = []
    for u in list_users():
        u = dict(u)
        # 07/12/2026: `created_at` nasce do DEFAULT datetime('now') (UTC) do
        # web_users.db; a tela mostra o dia, no horário de Brasília.
        if u.get("created_at"):
            u["created_at"] = utc_para_brasilia(u["created_at"])
        u["setor_valido"] = (
            u.get("role") != "consultor"
            or (bool(u.get("setor")) and str(u["setor"]).strip().upper() in validos)
        )
        out.append(u)
    return out


@router.post("/users", response_model=dict)
def add_user(body: UserCreate, _admin=Depends(require_admin)):
    setor, erro = validar_papel_setor(body.role, body.setor, _setores_validos())
    if erro:
        raise HTTPException(status_code=400, detail=erro)
    if len(body.password or "") < 8:
        raise HTTPException(status_code=400, detail="A senha inicial deve ter pelo menos 8 caracteres.")
    result = create_user(body.username, body.email, body.password, body.role, setor)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.put("/users/{user_id}", response_model=dict)
def edit_user(user_id: int, body: UserUpdate, admin_atual: dict = Depends(require_admin)):
    """Edita e-mail, perfil, setor e situação (ativo/inativo) de uma conta.

    Travas (mesma regra da exclusão): ninguém se rebaixa nem se desativa, e o
    último administrador ativo não pode deixar de sê-lo. Desativar tem efeito
    na próxima requisição da pessoa — `get_current_user` só aceita conta ativa.
    """
    alvo = get_user_by_id(user_id)
    if not alvo:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    setor, erro = validar_papel_setor(body.role, body.setor, _setores_validos())
    if erro:
        raise HTTPException(status_code=400, detail=erro)
    if user_id == admin_atual.get("id") and (body.role != "admin" or not body.ativo):
        raise HTTPException(status_code=400,
                            detail="Você não pode rebaixar nem desativar a própria conta.")
    deixa_de_ser_admin = alvo["role"] == "admin" and alvo["ativo"] and (
        body.role != "admin" or not body.ativo)
    if deixa_de_ser_admin and contar_admins_ativos(excluir_id=user_id) < 1:
        raise HTTPException(status_code=400,
                            detail="Não é possível tirar o último administrador ativo do sistema.")
    r = update_user(user_id, email=body.email.strip(), role=body.role, setor=setor, ativo=body.ativo)
    if not r["ok"]:
        raise HTTPException(status_code=400, detail=r["error"])
    return {"ok": True, "mensagem": f"Usuário '{alvo['username']}' atualizado"}


@router.post("/users/{user_id}/redefinir-senha", response_model=dict)
def reset_user_password(user_id: int, _admin=Depends(require_admin)):
    """Gera senha temporária (mostrada UMA vez ao admin) e obriga a troca."""
    r = redefinir_senha(user_id)
    if not r["ok"]:
        raise HTTPException(status_code=404, detail=r["error"])
    return r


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
    # 07/12/2026 (Fase 3, item 8): a troca incrementa senha_versao e derruba o
    # token atual; o novo vai na resposta (o front guarda em api/auth.js).
    result["access_token"] = token_da_sessao(get_user_by_username(current_user["username"]))
    return result
