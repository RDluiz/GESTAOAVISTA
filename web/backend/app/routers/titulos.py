"""Endpoints de Títulos em Aberto e Inadimplência."""
import os
import io
import re
import tempfile
import logging
import threading
import queue as q_module
import json
from datetime import datetime
import pandas as pd
from fastapi import APIRouter, Depends, Query, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import List, Optional

from app.deps import (get_current_user, get_backend, get_user_ufs, get_user_setor,
                      aplicar_filtro_setor, aplicar_filtro_consultor,
                      require_admin_ou_supervisor, escopo_usuario)
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.mapa import get_mapa_consultores, get_consultor_clientes
from app.filtros import aplicar_filtro_consultor as aplicar_filtro_consultor_uf
from app.routers.meta import set_import_date
from app.utils.normalize import norm

router = APIRouter(prefix="/api/titulos", tags=["titulos"])
logger = logging.getLogger("oncoprod.titulos")


# ---------------------------------------------------------------------------
# Helpers de isolamento por setor (mudança de 10/08/2026 — pilar "tenancy")
# ---------------------------------------------------------------------------
def _df_titulos_do_setor(backend, current_user):
    """Títulos visíveis ao usuário (filtro por setor aplicado)."""
    df = backend.carregar_titulos(status=None, nome=None, local=None)
    if df is None or df.empty:
        return df
    return aplicar_filtro_consultor(df, "consultor", get_user_setor(current_user))


def _ndocs_do_setor(df):
    """Conjunto de ndocs de um DataFrame de títulos (case-insensitive)."""
    if df is None or df.empty:
        return set()
    col = next((c for c in df.columns if "ndoc" in c.lower()), None)
    if not col:
        return set()
    return {str(x).strip() for x in df[col].dropna()}


def _exigir_titulo_no_setor(ndoc, backend, current_user):
    """404 se o título não pertencer ao setor do usuário.

    Admin/supervisor (setor None) passam direto. O consultor só toca títulos
    cujo nome de consultor (prefixo) casa com o setor dele. 404 em vez de
    403 para não revelar a existência do título.
    """
    setor = get_user_setor(current_user)
    if not setor:
        return
    if str(ndoc).strip() not in _ndocs_do_setor(_df_titulos_do_setor(backend, current_user)):
        raise HTTPException(status_code=404, detail="Título não encontrado no seu setor")


def _escopo_inad(current_user, consultor_param=None):
    """Escopo da inadimplência: lista, totais, risco, clientes-risco e as
    checagens de notificação e de baixa que dependem dela.

    Devolve (permitidas, proprios, consultor_filtro):
      admin/supervisor → (None, [], consultor da tela): o filtro de consultor
        escolhido na tela continua valendo, como antes;
      consultor COM UF → (UFs do setor, [], None): TODOS os títulos das UFs
        dele, inclusive de cliente alocado a outro consultor da mesma UF;
      consultor SEM UF ([]) → ([], clientes dele, None): só os clientes dele
        (antes `if permitidas:` mostrava o país inteiro).
    Para quem não é admin/supervisor, o `?consultor=` da URL é IGNORADO: o
    recorte vem só do TOKEN e vai para o SQL (lista, totais e "pagos" batem).

    DECISÃO do Luiz em 04/12/2026: a inadimplência do consultor com UF é a UF
    inteira. A primeira versão desta regra (mesmo dia) aplicava a
    exclusividade de app/filtros.py e tirava da lista o cliente alocado a
    outro consultor da mesma UF, como fazia antes o filtro de consultor que a
    tela manda com o nome do próprio usuário. Nas outras telas a
    exclusividade continua valendo.
    """
    setor = get_user_setor(current_user)
    if not setor:
        return None, [], (consultor_param or None)
    permitidas = get_user_ufs(current_user)
    if permitidas:
        return permitidas, [], None
    chave = str(setor).strip().upper()
    return permitidas, list(get_consultor_clientes().get(chave, [])), None


def _exigir_cliente_no_setor(current_user, cliente, uf):
    """404 se o cliente da notificação estiver fora do escopo do usuário.

    Mesma regra da lista (`_escopo_inad`): o consultor com UF passa com
    qualquer cliente das UFs dele; o consultor sem UF ([]) só com cliente
    dele. A checagem original, só por UF, bloqueava a ROBERTA nos próprios
    clientes e deixava o resolvedor sem recorte nenhum para ela."""
    permitidas, proprios, _ = _escopo_inad(current_user)
    if permitidas is None:
        return permitidas, proprios
    if norm(cliente) in {norm(c) for c in proprios}:
        return permitidas, proprios
    if not permitidas or (uf and uf.upper() not in {p.upper() for p in permitidas}):
        raise HTTPException(status_code=404, detail="Cliente fora do seu setor.")
    return permitidas, proprios


def _chaves_inad_do_setor(backend, current_user):
    """Conjunto (cod_sap, titulo) da inadimplência visível ao usuário."""
    permitidas, proprios, _ = _escopo_inad(current_user)
    df, _, _ = backend.titulos.carregar_inadimplencia(
        permitidas=permitidas, clientes_permitidos=proprios)
    if df is None or df.empty:
        return set()
    c_cod = next((c for c in df.columns if "cod" in c.lower() and "sap" in c.lower()), None)
    c_tit = next((c for c in df.columns if c.lower().strip() in ("titulo", "título")), None)
    if not c_cod or not c_tit:
        return set()
    return {(str(a).strip(), str(b).strip())
            for a, b in zip(df[c_cod].dropna(), df[c_tit].dropna())}


def _exigir_inad_no_setor(cod_sap, titulo, backend, current_user):
    """404 se (cod_sap, titulo) não pertencer ao setor do usuário."""
    setor = get_user_setor(current_user)
    if not setor:
        return
    alvo = (str(cod_sap).strip(), str(titulo).strip())
    if alvo not in _chaves_inad_do_setor(backend, current_user):
        raise HTTPException(status_code=404, detail="Registro não encontrado no seu setor")


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
class PagoRequest(BaseModel):
    ndoc: str

class PagoBatchRequest(BaseModel):
    ndocs: List[str]

class ObsRequest(BaseModel):
    ndoc: str
    observacao: str

class EmailRequest(BaseModel):
    ndocs: List[str]


# ---------------------------------------------------------------------------
# GET /api/titulos/ — lista com filtros
# ---------------------------------------------------------------------------
@router.get("/")
def listar_titulos(
    status: Optional[str] = Query(None, description="ABERTO | PAGO"),
    nome: Optional[str] = Query(None, description="Busca por nome do cliente OU pelo N° Doc."),
    local: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    df = backend.carregar_titulos(status=status, nome=nome, local=local)
    if df is None or df.empty:
        return {"total": 0, "dados": []}
    # Títulos não tem coluna de UF — o vínculo com o setor é o nome do
    # consultor. Admin e supervisor passam direto (setor = None).
    df = aplicar_filtro_consultor(df, "consultor", get_user_setor(current_user))
    if df is None or df.empty:
        return {"total": 0, "dados": []}
    df = df.fillna("").astype(str)
    return {"total": len(df), "dados": df.to_dict(orient="records")}


# ---------------------------------------------------------------------------
# GET /api/titulos/resumo
# ---------------------------------------------------------------------------
@router.get("/resumo")
def resumo_titulos(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    setor = get_user_setor(current_user)
    if not setor:
        # Admin/supervisor: resumo global (SQL direto, como antes)
        return backend.resumo_titulos()

    # Consultor: resumo calculado apenas sobre o próprio setor
    df = _df_titulos_do_setor(backend, current_user)
    if df is None or df.empty:
        return {"qtd_abertos": 0, "valor_aberto": 0.0,
                "qtd_pagos": 0, "valor_pago": 0.0, "clientes_abertos": 0}
    c_status = next((c for c in df.columns if c.lower() == "status"), None)
    c_mont = next((c for c in df.columns if c.lower() in ("montante", "valor")), None)
    c_cliente = next((c for c in df.columns if c.lower() == "cliente"), None)
    if not c_status:
        return {"qtd_abertos": 0, "valor_aberto": 0.0,
                "qtd_pagos": 0, "valor_pago": 0.0, "clientes_abertos": 0}
    mont = pd.to_numeric(df[c_mont], errors="coerce").fillna(0) if c_mont else pd.Series(0.0, index=df.index)
    abertos = df[c_status].astype(str).str.upper() == "ABERTO"
    pagos = df[c_status].astype(str).str.upper() == "PAGO"
    clientes_abertos = df.loc[abertos, c_cliente].nunique() if c_cliente else 0
    return {
        "qtd_abertos": int(abertos.sum()),
        "valor_aberto": round(float(mont[abertos].sum()), 2),
        "qtd_pagos": int(pagos.sum()),
        "valor_pago": round(float(mont[pagos].sum()), 2),
        "clientes_abertos": int(clientes_abertos),
    }


# ---------------------------------------------------------------------------
# POST /api/titulos/importar — upload de CSV
# ---------------------------------------------------------------------------
@router.post("/importar")
async def importar_titulos(
    file: UploadFile = File(...),
    forcar: bool = Query(False, description=(
        "Confirma a baixa quando mais da metade dos títulos abertos não está no "
        "arquivo (a trava segura e a resposta volta com forcavel=true).")),
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Apenas arquivos .csv são aceitos.")

    conteudo = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
        tmp.write(conteudo)
        tmp_path = tmp.name

    try:
        res = backend.importar_titulos_csv(tmp_path, forcar=forcar)
        if "erro" in res:
            raise HTTPException(status_code=422, detail=res["erro"])
        set_import_date(backend, "titulos_ultima_importacao_csv")
        return {"ok": True, **res}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao importar títulos")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# POST /api/titulos/pago — marcar pago manualmente
# ---------------------------------------------------------------------------
@router.post("/pago")
def marcar_pago(
    body: PagoRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    _exigir_titulo_no_setor(body.ndoc, backend, current_user)
    ok, msg = backend.marcar_titulo_pago(body.ndoc)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)
    return {"ok": True, "mensagem": msg}


@router.post("/pago-batch")
def marcar_pago_batch(
    body: PagoBatchRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Marca múltiplos títulos como PAGO em lote (evita N+1 requests)."""
    if not body.ndocs:
        raise HTTPException(status_code=400, detail="Nenhum título informado.")
    # Isolamento: se qualquer ndoc do lote estiver fora do setor, o lote
    # inteiro é recusado (404) — nada é marcado.
    for ndoc in body.ndocs:
        _exigir_titulo_no_setor(ndoc, backend, current_user)
    erros = []
    ok_count = 0
    for ndoc in body.ndocs:
        ok, msg = backend.marcar_titulo_pago(ndoc)
        if ok:
            ok_count += 1
        else:
            erros.append({"ndoc": ndoc, "erro": msg})
    return {
        "ok": ok_count > 0,
        "mensagem": f"{ok_count} título(s) marcado(s) como pago.",
        "total": len(body.ndocs),
        "sucesso": ok_count,
        "erros": erros,
    }


# ---------------------------------------------------------------------------
# POST /api/titulos/observacao
# ---------------------------------------------------------------------------
@router.post("/observacao")
def salvar_obs(
    body: ObsRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    _exigir_titulo_no_setor(body.ndoc, backend, current_user)
    # 30/10/2026: havia DUAS definições de salvar_observacao_titulo em
    # services/backend.py e a segunda (que devolve dict) apagava a primeira
    # (que devolvia tupla). `ok, msg = {...}` desempacotava as CHAVES do dict
    # ("ok", "observacao"), então uma falha de gravação era reportada como
    # sucesso. Agora lê o dict de verdade.
    res = backend.salvar_observacao_titulo(body.ndoc, body.observacao)
    if not res.get("ok"):
        raise HTTPException(status_code=500, detail=res.get("erro", "Erro ao salvar observação"))
    return {"ok": True, "mensagem": "Observação salva.", "observacao": res.get("observacao", "")}


# ---------------------------------------------------------------------------
# POST /api/titulos/email-template — retorna assunto + corpo do email
# ---------------------------------------------------------------------------
@router.post("/email-template")
def email_template(
    body: EmailRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    for ndoc in body.ndocs:
        _exigir_titulo_no_setor(ndoc, backend, current_user)
    dados = backend.preparar_email_cobranca(body.ndocs)
    if "erro" in dados:
        raise HTTPException(status_code=422, detail=dados["erro"])
    return dados


# ---------------------------------------------------------------------------
# POST /api/titulos/email-send — abre outlook com rascunho
# ---------------------------------------------------------------------------
class EmailSendRequest(BaseModel):
    ndocs: List[str]
    email_destino: Optional[str] = ""


@router.post("/email-send")
def email_send(
    body: EmailSendRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Abre o Outlook com um rascunho de cobrança preenchido."""
    for ndoc in body.ndocs:
        _exigir_titulo_no_setor(ndoc, backend, current_user)
    ok, msg = backend.enviar_email_cobranca_outlook(body.ndocs, body.email_destino)
    if not ok:
        raise HTTPException(status_code=500, detail=msg)
    return {"ok": True, "mensagem": msg}


# ---------------------------------------------------------------------------
# POST /api/titulos/importar_outlook — importa CSV da pasta Job Diário
# Igual ao botão "Importar do Outlook" da versão desktop
# ---------------------------------------------------------------------------
@router.post("/importar_outlook")
def importar_outlook(
    data_base: str = Query("", description="Data base DD/MM/AAAA (opcional)"),
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """
    Busca titulos_vencidos.csv na pasta 'Job Diário' do Outlook
    e importa de forma incremental (detecta pagamentos automaticamente).
    Retorna SSE com progresso.
    """
    msg_queue = q_module.Queue()

    def callback_status(msg: str):
        msg_queue.put(("status", msg))

    def rodar():
        try:
            resultado = backend.importar_titulos_outlook(callback_status=callback_status, data_base_str=data_base)
            if "erro" in resultado:
                msg_queue.put(("erro", resultado["erro"]))
            else:
                set_import_date(backend, "titulos_ultima_importacao_outlook")
                msg_queue.put(("ok", resultado))
        except Exception as e:
            msg_queue.put(("erro", erro_interno(e)))
        finally:
            msg_queue.put(("fim", ""))

    t = threading.Thread(target=rodar, daemon=True)
    t.start()

    def gerar_eventos():
        while True:
            try:
                tipo, texto = msg_queue.get(timeout=300)
            except q_module.Empty:
                yield f"data: {json.dumps({'tipo': 'erro', 'texto': 'Timeout: importação demorou mais de 5 minutos.'})}\n\n"
                break
            yield f"data: {json.dumps({'tipo': tipo, 'texto': texto if isinstance(texto, str) else str(texto)})}\n\n"
            if tipo in ("ok", "erro", "fim"):
                break

    return StreamingResponse(
        gerar_eventos(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# POST /api/titulos/limpar_outlook — limpa controle e títulos
# ---------------------------------------------------------------------------
@router.post("/limpar_outlook")
def limpar_controle_outlook(
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """Apaga todos os títulos e o controle de data incremental."""
    ok, msg = backend.limpar_controle_titulos_outlook()
    return {"ok": ok, "mensagem": msg}


# ---------------------------------------------------------------------------
# POST /api/titulos/importar_inadimplencia — importa planilha de inadimplência
# ---------------------------------------------------------------------------
@router.post("/importar_inadimplencia")
async def importar_inadimplencia(
    file: UploadFile = File(...),
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    if not file.filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Apenas arquivos .xlsx ou .xls são aceitos.")

    conteudo = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(conteudo)
        tmp_path = tmp.name

    try:
        res = backend.importar_inadimplencia(tmp_path)
        if "erro" in res:
            raise HTTPException(status_code=422, detail=res["erro"])
        return {"ok": True, **res}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao importar inadimplência")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia — lista inadimplência com filtros
# ---------------------------------------------------------------------------
@router.get("/inadimplencia")
def listar_inadimplencia(
    busca: Optional[str] = Query(None),
    consultor: Optional[str] = Query(None),
    cliente: Optional[str] = Query(None),
    uf: Optional[str] = Query(None),
    mes_filtro: Optional[str] = Query(None, description="Valor exato da coluna MES"),
    vencimento_filtro: Optional[str] = Query(None, description="Valor exato da coluna VENCIMENTO"),
    tipo_filtro: Optional[str] = Query(None, description="'perda' ou 'demais'"),
    tipo_exibicao: Optional[str] = Query(None, description="'perda' | 'recuperacao' | 'perda_proximo_mes' | 'perda_2_mes'"),
    empenho_doc: Optional[str] = Query(None, description="LIKE na coluna EMPENHO ou no TÍTULO"),
    data_dia: Optional[str] = Query(None, description="Dia do vencimento (sidebar)"),
    data_mes: Optional[str] = Query(None, description="Mês do vencimento (sidebar)"),
    data_ano: Optional[str] = Query(None, description="Ano do vencimento (sidebar)"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    try:
        ufs_list = [u.strip().upper() for u in uf.split(";")] if uf else None
        # CORRIGIDO em 04/12/2026: o teto do usuário (UFs do setor, clientes
        # do consultor do TOKEN) vai para o SQL do serviço; a UF pedida na
        # tela é só filtro por cima. Antes a interseção com `permitidas` e o
        # `?consultor=` da URL faziam o consultor sem UF ([]) ver o país todo.
        permitidas, proprios, consultor = _escopo_inad(current_user, consultor)
        df, totais, meses_perda = backend.titulos.carregar_inadimplencia(
            busca=busca,
            cliente=cliente,
            ufs=ufs_list,
            mes_filtro=mes_filtro,
            vencimento_filtro=vencimento_filtro,
            tipo_filtro=tipo_filtro,
            tipo_exibicao=tipo_exibicao,
            empenho_doc=empenho_doc,
            data_dia=data_dia,
            data_mes=data_mes,
            data_ano=data_ano,
            permitidas=permitidas,
            clientes_permitidos=proprios,
        )
        if df is None or df.empty:
            return {"total": 0, "dados": [], "totais": totais, "meses_perda": meses_perda}
        # Filtro de consultor: usa a mesma tabela-mestre (UFs + clientes
        # específicos) da tela de Configurações, não o texto cru que veio
        # da planilha importada (que varia de fonte pra fonte e às vezes
        # nem existe — ver formato "Export").
        if consultor:
            df = aplicar_filtro_consultor_uf(df, consultor, col_uf="uf", col_cliente="cliente")
        if df is None or df.empty:
            return {"total": 0, "dados": [], "totais": totais, "meses_perda": meses_perda}
        # O corte por setor já é aplicado no serviço (permitidas no WHERE),
        # refletindo também nos totais dos KPIs.
        # O filtro de consultor usa a tabela-mestre (UFs + clientes) e é
        # aplicado aqui só na lista; para os KPIs refletirem o consultor,
        # recalcula os totais a partir da lista já filtrada.
        if consultor:
            col_perda = [c for c in df.columns if c.startswith("perda_")]
            totais = {
                "total": len(df),
                "perda": float(pd.to_numeric(df.get("perda", pd.Series([0])), errors="coerce").fillna(0).sum()),
                "recuperacao": float(pd.to_numeric(df.get("recuperacao", pd.Series([0])), errors="coerce").fillna(0).sum()),
                "perda_recuperacao": float(pd.to_numeric(df.get("perda_recuperacao", pd.Series([0])), errors="coerce").fillna(0).sum()),
            }
            for c in col_perda:
                totais[c] = float(pd.to_numeric(df.get(c, pd.Series([0])), errors="coerce").fillna(0).sum())
        df = df.fillna("").astype(str)
        return {
            "total": len(df),
            "dados": df.to_dict(orient="records"),
            "totais": totais,
            "meses_perda": meses_perda,
        }
    except Exception as e:
        logger.exception("Erro em listar_inadimplencia")
        return {"erro": erro_interno(e), "total": 0, "dados": [], "totais": {}, "meses_perda": {}}


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/risco — painel de risco 90 dias
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/risco")
def painel_risco(
    busca: Optional[str] = Query(None),
    consultor: Optional[str] = Query(None),
    cliente: Optional[str] = Query(None),
    uf: Optional[str] = Query(None),
    zona: Optional[str] = Query(None, description="critico | atencao | recente | a_vencer | perda | recuperacao"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Contagem regressiva até o título virar perda (90 dias de atraso).

    Os dias são recalculados a partir do vencimento a cada chamada — a coluna
    dias_atraso da planilha congela na data da importação mensal.
    """
    try:
        ufs_list = [u.strip().upper() for u in uf.split(";")] if uf else None
        # Regra única de escopo (04/12/2026) — ver `_escopo_inad`.
        permitidas, proprios, consultor = _escopo_inad(current_user, consultor)

        df, resumo = backend.titulos.carregar_painel_risco(
            busca=busca, ufs=ufs_list, cliente=cliente,
            zona=zona, permitidas=permitidas,
            clientes_permitidos=proprios,
        )
        if df is None or df.empty:
            return {"total": 0, "dados": [], "resumo": resumo}

        # Mesmo critério de consultor das outras telas (tabela-mestre de
        # UFs + clientes), aplicado sobre a lista já classificada.
        if consultor:
            df = aplicar_filtro_consultor_uf(df, consultor, col_uf="uf", col_cliente="cliente")
            if df is None or df.empty:
                return {"total": 0, "dados": [], "resumo": resumo}
            # Recalcula o resumo para refletir o recorte do consultor
            valor = pd.to_numeric(df.get("valor"), errors="coerce").fillna(0)
            for z in resumo["zonas"]:
                mask = df["zona"] == z
                resumo["zonas"][z]["qtd"] = int(mask.sum())
                resumo["zonas"][z]["valor"] = float(valor[mask].sum())
            em_risco = df["zona"].isin(["critico", "atencao", "recente", "a_vencer"])
            resumo["valor_em_risco"] = float(valor[em_risco].sum())
            resumo["qtd_em_risco"] = int(em_risco.sum())
            crit = df["zona"] == "critico"
            resumo["valor_critico"] = float(valor[crit].sum())
            resumo["qtd_critico"] = int(crit.sum())
            resumo["total"] = int(len(df))

        df = df.fillna("").astype(str)
        return {"total": len(df), "dados": df.to_dict(orient="records"), "resumo": resumo}
    except Exception as e:
        logger.exception("Erro no painel de risco")
        return {"erro": erro_interno(e), "total": 0, "dados": [], "resumo": {}}


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/clientes-risco — clientes em PERDA/RECUPERAÇÃO
# (>90 dias de atraso). Usado pela tela de Reservas para sinalizar, na hora
# de enviar um empenho, que o cliente já tem título vencido há mais de 90
# dias — mesma régua do painel de risco (DIAS_LIMITE_PERDA).
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/clientes-risco")
def clientes_risco(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Lista, por cliente, o pior caso de título em PERDA ou RECUPERAÇÃO.

    O nome do cliente é normalizado (sem acento/caixa/espaços) para permitir
    o cruzamento com os campos de cliente da tela de Reservas (ORGAO,
    CLIENTE CONTRATO, CLIENTE FATURAMENTO), que nem sempre usam a mesma
    grafia da planilha de inadimplência.
    """
    try:
        permitidas, proprios, _ = _escopo_inad(current_user)
        df, _ = backend.titulos.carregar_painel_risco(
            permitidas=permitidas, clientes_permitidos=proprios)
        if df is None or df.empty:
            return {"clientes": [], "total": 0}

        df = df[df["zona"].isin(["perda", "recuperacao"])]
        if df.empty:
            return {"clientes": [], "total": 0}

        df = df.assign(
            _chave=df["cliente"].astype(str).str.strip().map(norm),
            _valor=pd.to_numeric(df.get("valor"), errors="coerce").fillna(0),
            _dias=pd.to_numeric(df.get("dias_atraso_calc"), errors="coerce").fillna(0),
        )
        df = df[df["_chave"] != ""]
        if df.empty:
            return {"clientes": [], "total": 0}

        agrupado = df.groupby("_chave").agg(
            cliente=("cliente", "first"),
            zona=("zona", lambda s: "perda" if "perda" in set(s) else "recuperacao"),
            dias_atraso=("_dias", "max"),
            valor=("_valor", "sum"),
            qtd_titulos=("_valor", "count"),
        ).reset_index(drop=True)

        clientes = [
            {
                "cliente": r["cliente"],
                "zona": r["zona"],
                "dias_atraso": int(r["dias_atraso"]),
                "valor": round(float(r["valor"]), 2),
                "qtd_titulos": int(r["qtd_titulos"]),
            }
            for _, r in agrupado.iterrows()
        ]
        return {"clientes": clientes, "total": len(clientes)}
    except Exception as e:
        logger.exception("Erro em clientes_risco")
        return {"erro": erro_interno(e), "clientes": [], "total": 0}


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/meses — valores distintos de MES
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/meses")
def listar_meses_inad(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    try:
        return {"valores": backend.listar_meses_inadimplencia()}
    except Exception as e:
        logger.exception("Falha em meses de inadimplencia")
        return {"erro": erro_interno(e), "valores": []}


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/vencimentos — valores distintos de VENCIMENTO
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/vencimentos")
def listar_vencimentos_inad(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    try:
        return {"valores": backend.listar_vencimentos_inadimplencia()}
    except Exception as e:
        logger.exception("Falha em vencimentos de inadimplencia")
        return {"erro": erro_interno(e), "valores": []}


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/consultores — valores distintos de CONSULTOR
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/consultores")
def listar_consultores_inad(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    try:
        # Mesma fonte da tela de Configurações (tabela consultores) — não
        # os nomes crus da planilha importada, que variam de fonte pra
        # fonte (nome completo, abreviado, ou nem existe no formato Export).
        valores = sorted(get_mapa_consultores().keys())
        # O consultor só se enxerga na lista — senão o filtro da tela vira um
        # índice de quem mais existe na empresa.
        setor = get_user_setor(current_user)
        if setor:
            alvo = str(setor).strip().upper()
            valores = [v for v in valores if v == alvo]
        return {"valores": valores}
    except Exception as e:
        logger.exception("Falha em consultores de inadimplencia")
        return {"erro": erro_interno(e), "valores": []}


# ---------------------------------------------------------------------------
# POST /api/titulos/email-template-inad — template para inadimplência
# ---------------------------------------------------------------------------
class EmailInadRequest(BaseModel):
    rows: List  # cada item é dict com cliente, dias_atraso, etc.


@router.post("/email-template-inad")
def email_template_inad(
    body: EmailInadRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    dados = backend.preparar_email_cobranca_inad(body.rows)
    if "erro" in dados:
        raise HTTPException(status_code=422, detail=dados["erro"])
    return dados


# ---------------------------------------------------------------------------
# NOTIFICAÇÃO EXTRAJUDICIAL — preview (resolve processo/CNPJ) + geração do .docx
# ---------------------------------------------------------------------------
def _to_float_notif(v) -> float:
    if v is None or v == "":
        return 0.0
    s = str(v).strip()
    try:
        return float(s)
    except Exception:
        pass
    try:
        return float(s.replace(".", "").replace(",", "."))
    except Exception:
        return 0.0


class NotificacaoPreviewRequest(BaseModel):
    rows: List[dict]


class NotificacaoTituloItem(BaseModel):
    titulo: str = ""
    emissao: str = ""
    vencimento: str = ""
    valor: float = 0
    empenho: str = ""
    dias_atraso: str = ""
    processo: str = ""
    contrato: str = ""


class NotificacaoAnteriorItem(BaseModel):
    data: str
    valor: float = 0


class ProdutoRetidoItem(BaseModel):
    empenho: str = ""
    contrato: str = ""
    produto: str = ""
    qtd: str = ""
    valor_unit: float = 0
    valor_total: float = 0


class NotificacaoGerarRequest(BaseModel):
    # "inadimplemento" (modelo com fundamentação/jurisprudência, prazo em
    # dias úteis) ou "suspensao" (ofício mais direto, prazo em horas, lista
    # de empenhos retidos) — ver services/notificacao_service.py.
    tipo: str = "inadimplemento"
    cliente: str
    uf: str = ""
    titulos: List[NotificacaoTituloItem]
    notificacao_anterior: Optional[NotificacaoAnteriorItem] = None
    prazo_dias_uteis: int = 5
    incluir_mapa_risco: bool = False
    anexo_contrato_social: bool = True
    produtos_retidos: List[ProdutoRetidoItem] = []


@router.post("/notificacao-extrajudicial/preview")
def notificacao_extrajudicial_preview(
    body: NotificacaoPreviewRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Resolve, para cada título selecionado (Inadimplência ou Painel de
    Risco), o nº de processo/CNPJ/órgão via vendas→contratos, e devolve os
    dados prontos para revisão na tela antes de gerar o .docx.

    Todas as linhas enviadas precisam ser do mesmo cliente — a notificação é
    sempre endereçada a um único notificado.
    """
    from services.notificacao_service import resolver_processo, fmt_brl, valor_extenso

    rows = body.rows
    if not rows:
        raise HTTPException(status_code=400, detail="Nenhum título selecionado.")

    cliente = str(rows[0].get("cliente", "")).strip()
    uf = str(rows[0].get("uf", "")).strip()
    if not cliente:
        raise HTTPException(status_code=400, detail="Título sem cliente identificado.")
    for r in rows:
        if str(r.get("cliente", "")).strip() != cliente:
            raise HTTPException(status_code=400, detail="Selecione títulos de um único cliente por notificação.")

    permitidas, proprios = _exigir_cliente_no_setor(current_user, cliente, uf)

    titulos = []
    valor_total = 0.0
    for r in rows:
        empenho = str(r.get("empenho", "")).strip()
        valor_f = _to_float_notif(r.get("valor"))
        valor_total += valor_f
        resolvido = resolver_processo(backend.contratos.db, cliente, empenho, ufs_permitidas=permitidas,
                                      clientes_permitidos=proprios)
        titulos.append({
            "titulo": str(r.get("titulo", "")).strip(),
            "emissao": str(r.get("emissao", "")).strip(),
            "vencimento": str(r.get("vencimento", "")).strip(),
            "valor": valor_f,
            "empenho": empenho,
            "dias_atraso": str(r.get("dias_atraso_calc", r.get("dias_atraso", ""))).strip(),
            "processo": resolvido["processo"],
            "cnpj": resolvido["cnpj"],
            "orgao_resolvido": resolvido["orgao"],
            "contrato": resolvido["contrato"],
            "processo_confiavel": resolvido["confiavel"],
        })

    return {
        "cliente": cliente,
        "uf": uf,
        "titulos": titulos,
        "valor_total": round(valor_total, 2),
        "valor_total_fmt": fmt_brl(valor_total),
        "valor_total_extenso": valor_extenso(valor_total),
    }


# RG e CPF de quem assina o Ofício de Suspensão: só o admin vê (Fase 4A-2,
# item c, 07/12/2026). Esta rota serve qualquer usuário logado, e o ofício
# saía com "RG … / CPF …" na assinatura também para consultor e supervisor.
# Agora o deles sai com nome e cargo (o modelo omite a linha sem os dois).
_DOCUMENTOS_DO_SIGNATARIO = ("signatario_rg", "signatario_cpf")


def _sem_documentos_do_signatario(notificante: dict, current_user: dict) -> dict:
    if current_user.get("role") == "admin":
        return notificante
    suspensao = {k: v for k, v in (notificante.get("suspensao") or {}).items()
                 if k not in _DOCUMENTOS_DO_SIGNATARIO}
    return {**notificante, "suspensao": suspensao}


@router.post("/notificacao-extrajudicial/gerar")
def notificacao_extrajudicial_gerar(
    body: NotificacaoGerarRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Gera e devolve o .docx da notificação a partir dos dados já revisados
    pelo usuário na tela (inclui eventuais correções manuais de
    processo/valores). `body.tipo` escolhe o modelo:
      - "inadimplemento": fundamentação + jurisprudência, prazo em dias úteis.
      - "suspensao": ofício direto, prazo em horas, lista de empenhos retidos.
    """
    _exigir_cliente_no_setor(current_user, body.cliente, body.uf)
    if not body.titulos:
        raise HTTPException(status_code=400, detail="Nenhum título informado.")
    tipo = (body.tipo or "inadimplemento").strip().lower()
    if tipo not in ("inadimplemento", "suspensao"):
        raise HTTPException(status_code=400, detail="tipo deve ser 'inadimplemento' ou 'suspensao'.")

    try:
        from services.notificacao_service import gerar_docx, gerar_docx_suspensao
        from config import get_config_notificante
    except ImportError as e:
        raise HTTPException(
            status_code=500,
            detail="Dependência ausente para gerar o .docx (python-docx/num2words). " + erro_interno(e),
        )

    valor_total = sum(float(t.valor or 0) for t in body.titulos)
    notificante_cfg = _sem_documentos_do_signatario(get_config_notificante(), current_user)
    dados = {
        "cliente": body.cliente,
        "uf": body.uf,
        "titulos": [t.dict() for t in body.titulos],
        "produtos_retidos": [p.dict() for p in body.produtos_retidos],
        "valor_total": valor_total,
        "notificante": notificante_cfg,
        "textos": notificante_cfg.get("textos", {}),
        "suspensao": notificante_cfg.get("suspensao", {}),
        "notificacao_anterior": body.notificacao_anterior.dict() if body.notificacao_anterior else None,
        "prazo_dias_uteis": body.prazo_dias_uteis,
        "incluir_mapa_risco": body.incluir_mapa_risco,
        "anexo_contrato_social": body.anexo_contrato_social,
    }
    try:
        conteudo = gerar_docx_suspensao(dados) if tipo == "suspensao" else gerar_docx(dados)
    except Exception as e:
        logger.exception("Erro ao gerar notificação extrajudicial")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))

    prefixo = "Oficio_Suspensao" if tipo == "suspensao" else "Notificacao_Extrajudicial"
    nome_arquivo = re.sub(r"[^A-Za-z0-9]+", "_", body.cliente).strip("_")[:60] or "cliente"
    filename = f"{prefixo}_{nome_arquivo}_{datetime.today().strftime('%Y%m%d')}.docx"

    return StreamingResponse(
        io.BytesIO(conteudo),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# POST /api/titulos/inadimplencia/observacao — salva/complementa observação
# ---------------------------------------------------------------------------
class ObsInadRequest(BaseModel):
    cod_sap: str
    titulo: str
    texto: str

@router.post("/inadimplencia/observacao")
def salvar_observacao_inad(
    body: ObsInadRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Salva ou complementa observação de um título da inadimplência."""
    _exigir_inad_no_setor(body.cod_sap, body.titulo, backend, current_user)
    res = backend.salvar_observacao_inad(body.cod_sap, body.titulo, body.texto)
    if not res.get("ok"):
        raise HTTPException(status_code=500, detail=res.get("erro", "Erro ao salvar observação"))
    return res


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/observacao — carrega observação de um título
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/observacao")
def carregar_observacao_inad(
    cod_sap: str = Query(...),
    titulo: str = Query(...),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    _exigir_inad_no_setor(cod_sap, titulo, backend, current_user)
    obs = backend.carregar_observacao_inad(cod_sap, titulo)
    return {"observacao": obs}


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/observacoes-relatorio — relatório completo
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/observacoes-relatorio")
def relatorio_observacoes_inad(
    consultor: Optional[str] = Query(None),
    cliente: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    # Escopo efetivo: consultor com setor fixo só vê o próprio setor,
    # ignorando o ?consultor= do front.
    setor_efetivo, _ = escopo_usuario(current_user, consultor)
    dados = backend.listar_todas_observacoes_inad(consultor=setor_efetivo, cliente=cliente)
    return {"dados": dados, "total": len(dados)}


# ---------------------------------------------------------------------------
# POST /api/titulos/observacao-titulo — salva/complementa observação de título
# ---------------------------------------------------------------------------
class ObsTituloRequest(BaseModel):
    ndoc: str
    texto: str

@router.post("/observacao-titulo")
def salvar_observacao_titulo(
    body: ObsTituloRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    _exigir_titulo_no_setor(body.ndoc, backend, current_user)
    res = backend.salvar_observacao_titulo(body.ndoc, body.texto)
    if not res.get("ok"):
        raise HTTPException(status_code=500, detail=res.get("erro", "Erro ao salvar observação"))
    return res


@router.get("/observacao-titulo")
def carregar_observacao_titulo(
    ndoc: str = Query(...),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    _exigir_titulo_no_setor(ndoc, backend, current_user)
    obs = backend.carregar_observacao_titulo(ndoc)
    return {"observacao": obs}


@router.get("/observacoes-titulos-relatorio")
def relatorio_observacoes_titulos(
    nome: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    dados = backend.listar_todas_observacoes_titulos(nome=nome)
    # Isolamento: consultor só vê observações dos títulos do próprio setor
    if get_user_setor(current_user):
        permitidos = _ndocs_do_setor(_df_titulos_do_setor(backend, current_user))
        dados = [d for d in dados
                 if str(d.get("ndoc", d.get("NDOC", ""))).strip() in permitidos]
    return {"dados": dados, "total": len(dados)}


# ---------------------------------------------------------------------------
# GET /api/titulos/observacoes-titulos/chaves — só os ndocs com observação
# (leve, sem JOIN) — alimenta o ícone OBS da lista sem abrir cada título.
# As observações em si sobrevivem ao "Limpar" (tabela separada de `titulos`),
# mas o ícone precisa desta consulta para refletir isso já na listagem.
# ---------------------------------------------------------------------------
@router.get("/observacoes-titulos/chaves")
def chaves_observacoes_titulos(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    ndocs = backend.listar_ndocs_com_observacao()
    if get_user_setor(current_user):
        permitidos = _ndocs_do_setor(_df_titulos_do_setor(backend, current_user))
        ndocs = [n for n in ndocs if str(n).strip() in permitidos]
    return {"ndocs": ndocs}


# ---------------------------------------------------------------------------
# GET /api/titulos/inadimplencia/observacoes/chaves — só (cod_sap, titulo)
# com observação, mesma ideia acima aplicada à Inadimplência/Risco.
# ---------------------------------------------------------------------------
@router.get("/inadimplencia/observacoes/chaves")
def chaves_observacoes_inad(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    chaves = backend.listar_chaves_com_observacao_inad()
    if get_user_setor(current_user):
        permitidas = _chaves_inad_do_setor(backend, current_user)
        chaves = [c for c in chaves
                  if (str(c.get("cod_sap", c.get("COD_SAP", ""))).strip(),
                      str(c.get("titulo", c.get("TITULO", ""))).strip()) in permitidas]
    return {"chaves": chaves}


# ---------------------------------------------------------------------------
# GET /api/titulos/outlook_disponivel — verifica se win32com está disponível
# ---------------------------------------------------------------------------
@router.get("/outlook_disponivel")
def outlook_disponivel(current_user: dict = Depends(get_current_user)):
    try:
        import win32com.client  # noqa: F401
        return {"disponivel": True, "mensagem": "Outlook detectado."}
    except ImportError:
        return {"disponivel": False, "mensagem": "win32com não instalado."}
    except Exception as e:
        return {"disponivel": False, "mensagem": erro_interno(e)}
