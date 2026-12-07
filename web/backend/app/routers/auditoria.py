"""Endpoints de Auditoria Outlook — identifica empenhos faltantes."""
import logging
import threading
import queue as q_module
import json
from datetime import datetime
from fastapi import APIRouter, Depends, Query, HTTPException
from pydantic import BaseModel
from typing import Optional
from fastapi.responses import StreamingResponse

from app.deps import get_current_user, get_backend, require_admin_ou_supervisor, escopo_usuario
from app.erro_seguro import erro_interno

router = APIRouter(prefix="/api/auditoria", tags=["auditoria"])
logger = logging.getLogger("oncoprod.auditoria")


# ---------------------------------------------------------------------------
# GET /api/auditoria/outlook_disponivel
# ---------------------------------------------------------------------------
@router.get("/outlook_disponivel")
def outlook_disponivel(current_user: dict = Depends(get_current_user)):
    try:
        import win32com.client  # noqa: F401
        return {"disponivel": True, "mensagem": "Outlook (win32com) detectado."}
    except ImportError:
        return {"disponivel": False, "mensagem": "win32com não instalado."}
    except Exception as e:
        return {"disponivel": False, "mensagem": erro_interno(e)}


# ---------------------------------------------------------------------------
# POST /api/auditoria/ — executa auditoria com SSE progress
# ---------------------------------------------------------------------------
@router.post("/")
def executar_auditoria(
    data_limite: Optional[str] = Query(None, description="DD/MM/AAAA (opcional, default = AUDITORIA_DIAS)"),
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """
    Executa a auditoria de e-mails do Outlook.
    Varre as pastas configuradas (Caixa de Entrada, Recebimentos, etc.)
    em busca de números de empenho que não estão na base de reservas.
    Retorna SSE com progresso e resultado.
    """
    msg_queue = q_module.Queue()

    def callback_status(msg: str):
        msg_queue.put(("status", msg))

    def rodar():
        try:
            # Carrega df_reservas_raw da base
            import sys, os
            sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))
            from config import get_config_auditoria
            from datetime import datetime, timedelta

            if not data_limite:
                dias = int(get_config_auditoria()["dias"])
                data_limite_input = (datetime.now() - timedelta(days=dias)).strftime("%d/%m/%Y")
            else:
                data_limite_input = data_limite.strip()

            data_hora_auditoria = datetime.now().strftime("%d/%m/%Y %H:%M")
            callback_status(f"Auditoria a partir de {data_limite_input}...")

            # Carrega reservas
            df_reservas = backend.contratos.carregar_base("reserva")

            resultado = backend.realizar_auditoria(
                callback_status,
                str(data_limite_input),
                df_reservas
            )

            if isinstance(resultado, str):
                # String de erro
                msg_queue.put(("erro", resultado))
            elif resultado is None or (hasattr(resultado, "empty") and resultado.empty):
                msg_queue.put(("ok", "✅ Nenhum empenho faltante encontrado. Tudo certo!"))
                # Salva resultado vazio no banco
                backend.salvar_resultado_auditoria(None, data_auditoria=data_hora_auditoria)
            else:
                # Converte DataFrame em JSON para o frontend
                total = len(resultado)
                # Salva no banco para persistência
                backend.salvar_resultado_auditoria(resultado, data_auditoria=data_hora_auditoria)
                msg_queue.put(("ok", {"total": total, "dados": resultado.to_dict(orient="records")}))
        except Exception as e:
            logger.exception("Erro na auditoria")
            msg_queue.put(("erro", erro_interno(e)))
        finally:
            msg_queue.put(("fim", ""))

    t = threading.Thread(target=rodar, daemon=True)
    t.start()

    def gerar_eventos():
        while True:
            try:
                tipo, texto = msg_queue.get(timeout=600)
            except q_module.Empty:
                yield f"data: {json.dumps({'tipo': 'erro', 'texto': 'Timeout: auditoria demorou mais de 10 minutos.'})}\n\n"
                break
            yield f"data: {json.dumps({'tipo': tipo, 'texto': texto if isinstance(texto, str) else json.dumps(texto)})}\n\n"
            if tipo in ("ok", "erro", "fim"):
                break

    return StreamingResponse(
        gerar_eventos(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# GET /api/auditoria/ultimo_resultado — carrega último resultado salvo
# ---------------------------------------------------------------------------
@router.get("/ultimo_resultado")
def ultimo_resultado_auditoria(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna o último resultado de auditoria salvo no banco.

    CORRIGIDO em 04/12/2026: devolvia as linhas de TODAS as UFs a qualquer
    usuário — remetente, empenho, assunto e o EntryID do e-mail —, enquanto o
    contador do menu já era filtrado. Agora a lista passa pelo MESMO filtro do
    contador (`badges.auditoria_no_escopo`); admin/supervisor seguem vendo tudo.
    """
    payload = backend.carregar_resultado_auditoria()
    setor, ufs = escopo_usuario(current_user)
    dados = payload.get("dados") or []
    if dados and (setor or ufs is not None):
        import pandas as pd
        from app.routers.badges import auditoria_no_escopo
        visiveis, _ = auditoria_no_escopo(backend, pd.DataFrame(dados), setor, ufs)
        # As linhas originais, pelo índice — sem a coluna UF calculada.
        payload["dados"] = [dados[i] for i in visiveis.index]
        payload["total"] = len(payload["dados"])
    payload["salvo"] = True
    return payload


# ---------------------------------------------------------------------------
# POST /api/auditoria/abrir_email — abre e-mail no Outlook
# ---------------------------------------------------------------------------
class AbrirEmailRequest(BaseModel):
    entry_id: str
    store_id: Optional[str] = ""


@router.post("/abrir_email")
def abrir_email_outlook(
    body: AbrirEmailRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Abre um e-mail específico no Outlook usando EntryID e StoreID."""
    ok, msg = backend.abrir_email_outlook(body.entry_id, body.store_id)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)
    return {"ok": True, "mensagem": msg}


# ---------------------------------------------------------------------------
# GET /api/auditoria/exportar — exporta resultado como JSON (para download)
# ---------------------------------------------------------------------------
@router.get("/exportar")
def exportar_auditoria(
    current_user: dict = Depends(get_current_user),
):
    """Placeholder — export será feito client-side a partir dos dados já carregados."""
    raise HTTPException(status_code=400, detail="Use o botão 'Baixar Excel' no frontend.")
