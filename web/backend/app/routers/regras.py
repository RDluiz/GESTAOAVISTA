"""Painel de Regras por órgão e por laboratório (11/11/2026).

Leitura: qualquer usuário logado — o consultor vê só as regras das suas UFs
(mais as regras sem UF). Escrita: admin e supervisor (decisão do Luiz).
Não há DELETE: "excluir" desativa e guarda quem/quando (services/regras.py).
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.deps import get_current_user, require_admin_ou_supervisor, get_backend, get_user_ufs
from services import regras as svc

logger = logging.getLogger("oncoprod.regras")
router = APIRouter(prefix="/api/regras", tags=["regras"])


class RegraOrgaoIn(BaseModel):
    id: Optional[int] = None
    orgao: str
    uf: Optional[str] = ""
    regional: Optional[str] = ""
    tipo: str
    texto: Optional[str] = ""
    cnpjs: Optional[str] = ""
    termos: Optional[str] = ""


class RegraLabIn(BaseModel):
    id: Optional[int] = None
    laboratorio: str
    status: Optional[str] = ""
    credenciamento: Optional[str] = ""
    quem_solicita: Optional[str] = ""
    regionalizacao: Optional[str] = ""
    contas_diretas: Optional[str] = ""
    obs: Optional[str] = ""


def _db(backend):
    return backend.contratos.db


def _quem(user: dict) -> str:
    return str(user.get("username") or user.get("sub") or "")


def _pode_editar(user: dict) -> bool:
    return user.get("role") in ("admin", "supervisor")


@router.get("/orgaos")
def listar_orgaos(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    dados = svc.listar_orgaos(_db(backend), ufs=get_user_ufs(current_user))
    return {"total": len(dados), "dados": dados, "tipos": list(svc.TIPOS),
            "pode_editar": _pode_editar(current_user)}


@router.post("/orgaos")
def salvar_orgao(body: RegraOrgaoIn, user: dict = Depends(require_admin_ou_supervisor),
                 backend=Depends(get_backend)):
    ok, msg, rid = svc.salvar_orgao(_db(backend), body.model_dump(), _quem(user))
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "mensagem": msg, "id": rid}


@router.post("/orgaos/{rid}/desativar")
def desativar_orgao(rid: int, user: dict = Depends(require_admin_ou_supervisor),
                    backend=Depends(get_backend)):
    if not svc.desativar(_db(backend), "regras_orgao", rid, _quem(user)):
        raise HTTPException(status_code=404, detail="Regra não encontrada.")
    return {"ok": True}


@router.get("/laboratorios")
def listar_laboratorios(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    dados = svc.listar_laboratorios(_db(backend))
    return {"total": len(dados), "dados": dados, "pode_editar": _pode_editar(current_user)}


@router.post("/laboratorios")
def salvar_laboratorio(body: RegraLabIn, user: dict = Depends(require_admin_ou_supervisor),
                       backend=Depends(get_backend)):
    ok, msg, rid = svc.salvar_laboratorio(_db(backend), body.model_dump(), _quem(user))
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "mensagem": msg, "id": rid}


@router.post("/laboratorios/{rid}/desativar")
def desativar_laboratorio(rid: int, user: dict = Depends(require_admin_ou_supervisor),
                          backend=Depends(get_backend)):
    if not svc.desativar(_db(backend), "regras_laboratorio", rid, _quem(user)):
        raise HTTPException(status_code=404, detail="Regra não encontrada.")
    return {"ok": True}
