"""Endpoints da CAPAG — Capacidade de Pagamento (Tesouro Nacional).

A tela nunca chama o Tesouro diretamente: lê o que já está no banco (anexado
em `/api/prospeccao/por_orgao`). Este router só serve para (a) mostrar o
status do que está carregado e (b) deixar um admin forçar a checagem — a
verificação automática já roda uma vez por dia sozinha (ver `main.py`).
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_backend, get_current_user, require_admin_ou_supervisor
from app.erro_seguro import mensagem_erro_segura

logger = logging.getLogger("oncoprod.capag")

router = APIRouter(prefix="/api/capag", tags=["capag"])


def _svc():
    from services import capag_service
    return capag_service


@router.get("/status")
def status(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """O que está carregado agora: quantos municípios/estados, de quando."""
    try:
        return _svc().status(backend.db)
    except Exception as e:
        logger.exception("Erro em status CAPAG")
        return {"erro": mensagem_erro_segura(e)}


@router.post("/atualizar")
def atualizar(
    forcar: bool = Query(False, description="Reimporta mesmo sem recurso novo no CKAN"),
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """Verifica o CKAN e só baixa a planilha se houver recurso novo.

    Devolve as colunas que o parser identificou e uma amostra de linhas —
    é o jeito de conferir se o layout da planilha mudou, sem vasculhar log.
    Síncrono de propósito: o metadado é rápido, e o download só acontece
    quando de fato há novidade (ou quando `forcar=True` é pedido).
    """
    try:
        resultado = _svc().verificar_atualizacao(backend.db, forcar=forcar)
        return resultado
    except Exception as e:
        logger.exception("Erro ao atualizar CAPAG")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
