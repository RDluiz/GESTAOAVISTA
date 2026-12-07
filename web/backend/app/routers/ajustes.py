"""Endpoints de Ajuste de Estoque (G9) e Nº Pacientes (G10)."""
import logging
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional
from app.deps import get_current_user, require_admin, get_backend, get_user_ufs
from app.erro_seguro import mensagem_erro_segura
from app.filtros import aplicar_filtro_consultor
from services.fuso import converter_colunas

logger = logging.getLogger("oncoprod.ajustes")

router = APIRouter(prefix="/api/ajustes", tags=["ajustes"])


# ─── Ajuste de Estoque (G9) ──────────────────────────────────────────────────

class AjusteEstoqueIn(BaseModel):
    produto: str
    laboratorio: str
    cliente: str
    quantidade: float


@router.get("/estoque")
def listar_ajustes(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Lista o último ajuste de estoque por produto/lab/cliente.

    Isolamento (10/08/2026): antes era global. Agora o consultor só vê os
    ajustes dos CLIENTES do próprio setor (a tabela não tem UF; o vínculo é
    por cliente). Admin/supervisor veem tudo.
    """
    try:
        df = backend.carregar_ajustes_estoque()
        if df is None or df.empty:
            return {"total": 0, "dados": []}
        ufs = get_user_ufs(current_user)
        if ufs is not None:
            from app.deps import get_user_setor
            setor = get_user_setor(current_user)
            if setor:
                df = aplicar_filtro_consultor(
                    df, setor, col_uf="uf", col_cliente="cliente")
            else:
                df = df.iloc[:0]
        # 07/12/2026: `data_ajuste` nasce do DEFAULT CURRENT_TIMESTAMP (UTC); a
        # tela mostra o horário de Brasília. A conta do estoque não muda.
        df = converter_colunas(df, "data_ajuste")
        df = df.fillna("").astype(str)
        return {"total": len(df), "dados": df.to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro ao listar ajustes de estoque")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.post("/estoque")
def salvar_ajuste(
    body: AjusteEstoqueIn,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Salva um novo ajuste de estoque (admin only)."""
    ok, msg = backend.salvar_ajuste_estoque(
        body.produto, body.laboratorio, body.cliente, body.quantidade
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "mensagem": msg}


# ─── Nº Pacientes (G10) ──────────────────────────────────────────────────────

class PacientesIn(BaseModel):
    produto: str
    laboratorio: str
    cliente: Optional[str] = ""
    uf: Optional[str] = ""
    qtd_pacientes: int


@router.get("/pacientes")
def listar_pacientes(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Lista Nº Pacientes por produto/lab/cliente/uf.

    Isolamento (10/08/2026): o consultor só vê os registros das suas UFs
    (quando a linha tem UF) ou dos seus clientes (coluna cliente).
    """
    try:
        df = backend.carregar_pacientes_vendas()
        if df is None or df.empty:
            return {"total": 0, "dados": []}
        ufs = get_user_ufs(current_user)
        if ufs is not None:
            from app.deps import get_user_setor
            setor = get_user_setor(current_user)
            if setor:
                df = aplicar_filtro_consultor(
                    df, setor, col_uf="uf", col_cliente="cliente")
            else:
                df = df.iloc[:0]
        df = df.fillna("").astype(str)
        return {"total": len(df), "dados": df.to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro ao listar pacientes")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.post("/pacientes")
def salvar_pacientes(
    body: PacientesIn,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Salva Nº Pacientes (upsert) (admin only)."""
    ok, msg = backend.salvar_pacientes_vendas(
        body.produto, body.laboratorio, body.cliente or "",
        body.uf or "", body.qtd_pacientes
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "mensagem": msg}
