"""Endpoints de Unificação de Clientes — G8."""
import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.deps import get_current_user, require_admin, get_backend, get_user_ufs
from app.erro_seguro import mensagem_erro_segura
from services.fuso import converter_colunas

logger = logging.getLogger("oncoprod.clientes_unificados")

router = APIRouter(prefix="/api/clientes_unificados", tags=["clientes_unificados"])


class UnificacaoIn(BaseModel):
    uf: str
    cliente_a: str
    cliente_b: str


@router.get("/")
def listar(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Lista todas as unificações de clientes.

    Isolamento (10/08/2026): o consultor só vê as unificações das suas UFs
    (coluna `uf` da tabela). Admin/supervisor veem tudo.
    """
    try:
        df = backend.contratos.db.listar_clientes_unificados()
        if df is None or df.empty:
            return {"total": 0, "dados": []}
        ufs = get_user_ufs(current_user)
        if ufs is not None:
            c_uf = next((c for c in df.columns if c.lower() == "uf"), None)
            if c_uf:
                df = df[df[c_uf].astype(str).str.upper().str.strip().isin(ufs)]
            else:
                df = df.iloc[:0]
        # 07/12/2026: `data_criacao` nasce do DEFAULT CURRENT_TIMESTAMP (UTC);
        # a tela mostra o horário de Brasília.
        df = converter_colunas(df, "data_criacao")
        df = df.fillna("").astype(str)
        return {"total": len(df), "dados": df.to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro ao listar unificações")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.post("/")
def adicionar(
    body: UnificacaoIn,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Adiciona uma unificação (admin only)."""
    ok, msg = backend.contratos.db.adicionar_cliente_unificado(
        body.uf, body.cliente_a, body.cliente_b
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "mensagem": msg}


@router.delete("/{id_unif}")
def remover(
    id_unif: int,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Remove uma unificação pelo ID (admin only)."""
    ok, msg = backend.contratos.db.remover_cliente_unificado(id_unif)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "mensagem": msg}
