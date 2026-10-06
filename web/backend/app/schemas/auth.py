"""Schemas Pydantic para autenticação."""
from pydantic import BaseModel
from typing import Optional


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str
    setor: Optional[str] = None
    # true = o usuário precisa trocar a senha antes de seguir usando (o
    # front abre o modal de troca obrigatório).
    trocar_senha: bool = False


class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    role: str = "consultor"
    setor: Optional[str] = None


class UserOut(BaseModel):
    id: int
    username: str
    email: str
    role: str
    setor: Optional[str] = None
    ativo: int
    created_at: str
    deve_trocar_senha: bool = False
    # False quando o setor do consultor não bate com um consultor ATIVO de
    # Configurações — a conta está bloqueada por fail-closed (06/10/2026).
    setor_valido: bool = True


class UserUpdate(BaseModel):
    email: str
    role: str
    setor: Optional[str] = None
    ativo: bool = True


class ChangePassword(BaseModel):
    current_password: str
    new_password: str
