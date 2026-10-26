"""
/api/kpi — planilha diária "KPI DE PROCESSOS DIÁRIO" (fase 1: importação).

- GET  /api/kpi/status            última carga, totais e checklist por status
- GET  /api/kpi/cargas            histórico das cargas
- POST /api/kpi/importar          upload manual do .xlsx (admin)
- POST /api/kpi/importar_outlook  busca o e-mail do dia no Outlook (admin, SSE)
- GET  /api/kpi/ligacao           resumo da ligação checklist ↔ contrato ↔ venda (fase 2)
- GET  /api/kpi/funil             funil checklist → cotado → ganho → vendeu
- POST /api/kpi/religar           refaz a ligação agora (admin)

A carga em si mora em services/kpi_processos.py; aqui só há transporte.
"""
import json
import logging
import os
import queue as q_module
import tempfile
import threading
from datetime import datetime, date, time as dtime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.deps import get_backend, get_current_user, get_user_ufs, require_admin
from services import kpi_ligacao as L
from services import kpi_processos as K

router = APIRouter(prefix="/api/kpi", tags=["kpi"])
logger = logging.getLogger("oncoprod.kpi")

#: Quantos anexos baixados do Outlook ficam guardados (cada um tem ~24 MB).
MANTER_ANEXOS = 7


def pasta_anexos() -> str:
    try:
        from config import CAMINHOS
        base = str(CAMINHOS["TEMP"])
    except Exception:
        base = tempfile.gettempdir()
    return os.path.join(base, "KPI")


def limpar_anexos_antigos(pasta: str, manter: int = MANTER_ANEXOS) -> None:
    try:
        arqs = sorted((os.path.join(pasta, f) for f in os.listdir(pasta) if f.lower().endswith(".xlsx")),
                      key=os.path.getmtime, reverse=True)
        for f in arqs[manter:]:
            try:
                os.remove(f)
            except OSError:
                pass
    except FileNotFoundError:
        pass


@router.get("/status")
def kpi_status(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    st = K.status(backend.db)
    st["outlook_disponivel"] = K.outlook_disponivel()
    return st


@router.get("/cargas")
def kpi_cargas(limite: int = Query(30, ge=1, le=200),
               current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    return K.listar_cargas(backend.db, limite)


@router.post("/importar")
async def kpi_importar(file: UploadFile = File(...), forcar: bool = Query(False),
                       current_user: dict = Depends(require_admin), backend=Depends(get_backend)):
    nome = os.path.basename(file.filename or "")
    if not nome.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Envie o arquivo .xlsx da planilha KPI.")
    conteudo = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(conteudo)
        caminho = tmp.name
    try:
        r = await run_in_threadpool(K.importar_arquivo, backend.db, caminho, "upload", nome, None, forcar)
    finally:
        try:
            os.remove(caminho)
        except OSError:
            pass
    if r["status"] == "erro":
        raise HTTPException(status_code=422, detail=r["mensagem"])
    return r


@router.post("/importar_outlook")
def kpi_importar_outlook(somente_hoje: bool = Query(False),
                         current_user: dict = Depends(require_admin), backend=Depends(get_backend)):
    """Pega o e-mail mais recente com o anexo KPI e importa. SSE com o andamento."""
    fila = q_module.Queue()

    def rodar():
        try:
            desde = datetime.combine(date.today(), dtime.min) if somente_hoje else None
            pasta = pasta_anexos()
            r = K.importar_do_outlook(backend.db, pasta, desde=desde,
                                      callback=lambda m: fila.put(("status", m)))
            limpar_anexos_antigos(pasta)
            if r["status"] == "erro":
                fila.put(("erro", r["mensagem"]))
            else:
                fila.put(("ok", json.dumps(r, ensure_ascii=False, default=str)))
        except K.ErroCarga as e:
            fila.put(("erro", str(e)))
        except Exception as e:
            logger.exception("KPI: importação pelo Outlook falhou")
            fila.put(("erro", f"Erro inesperado: {e}"))
        finally:
            fila.put(("fim", ""))

    threading.Thread(target=rodar, daemon=True, name="kpi-outlook").start()

    def eventos():
        while True:
            try:
                tipo, texto = fila.get(timeout=600)
            except q_module.Empty:
                yield f"data: {json.dumps({'tipo': 'erro', 'texto': 'Tempo esgotado (10 min).'})}\n\n"
                break
            yield f"data: {json.dumps({'tipo': tipo, 'texto': texto}, ensure_ascii=False)}\n\n"
            if tipo in ("ok", "erro", "fim"):
                break

    return StreamingResponse(eventos(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── Fase 2: ligação interna ─────────────────────────────────────────────────

def _vinculos(db):
    L.recalcular_se_velho(db)
    return L.ler_vinculos(db)


@router.get("/ligacao")
def kpi_ligacao(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    v = _vinculos(backend.db)
    if v.empty:
        return {"itens": 0, "calculado_em": None}
    return {**L.resumo(v), "calculado_em": L.calculado_em(backend.db)}


@router.get("/funil")
def kpi_funil(de: str = Query("2025-01-01"), ate: str = Query("2026-07-31"),
              grupo: str | None = Query(None, description="Dispensa, Pregão, Bloqueio judicial, Adesão de ata, Outras"),
              por: str | None = Query("regional", pattern="^(regional|uf|grupo|modalidade|status_checklist)$"),
              current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    v = _vinculos(backend.db)
    if v.empty:
        return {"de": de, "ate": ate, "grupo": grupo, "total": None, "linhas": []}
    return L.funil(v, de=de, ate=ate, grupo=grupo, por=por, ufs=get_user_ufs(current_user))


@router.post("/religar")
async def kpi_religar(current_user: dict = Depends(require_admin), backend=Depends(get_backend)):
    return await run_in_threadpool(L.recalcular, backend.db)
