"""Endpoints das oportunidades — disputas abertas em âmbito nacional.

Separado do router do PNCP de propósito: são fluxos independentes, e nada aqui
altera o cruzamento nem o olho da aba Contratos.
"""
import logging
import os
import shutil
import tempfile
import threading
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel

from app.deps import (get_backend, get_current_user, get_user_setor, get_user_ufs,
                      require_admin_ou_supervisor)
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.mapa import get_consultor_clientes
from services.esfera_orgao import ler_parametro as _ler_esferas

logger = logging.getLogger("oncoprod.oportunidades")

router = APIRouter(prefix="/api/oportunidades", tags=["oportunidades"])

_estado = {"rodando": False, "iniciado_por": "", "mensagem": "", "atual": 0, "total": 0,
           "resultado": None, "erro": "", "cancelar": False,
           "lista_truncada": False, "moleculas_cortadas": 0,
           "moleculas_pedidas": 0, "completou": True}
_lock = threading.Lock()


def _svc():
    from services import oportunidades_service
    return oportunidades_service


def _clientes(current_user) -> list[str]:
    """Clientes exclusivos do consultor do TOKEN (vazio para admin/supervisor)."""
    return get_consultor_clientes().get((get_user_setor(current_user) or "").upper(), [])


def _sem_uf_para_varrer(permitidas) -> bool:
    """Consultor sem UF (só clientes, ex.: ROBERTA): a varredura sem UF seria
    NACIONAL — a regra única de escopo (04/12/2026) não deixa."""
    return permitidas is not None and not permitidas


def _pode_cancelar(current_user, estado: dict) -> bool:
    """ADICIONADO em 04/12/2026: qualquer usuário parava a varredura de outro
    (inclusive a automática). Agora só quem iniciou, ou admin/supervisor."""
    if (current_user or {}).get("role") in ("admin", "supervisor"):
        return True
    quem = str((current_user or {}).get("username") or (current_user or {}).get("nome") or "")
    return bool(quem) and quem == str(estado.get("iniciado_por") or "")


@router.get("/resumo")
def resumo(
    uf: str = Query(None),
    principio_ativo: str = Query(None),
    apenas_clientes: bool = Query(False),
    dias_max: int = Query(None, ge=1, le=365),
    #: Recorta a listagem às moléculas de uma origem ('carteira',
    #: 'prioritarios', 'reme'). Vazio/'auto' = sem recorte.
    fonte: str = Query(None),
    esferas: str = Query(None, description="Esfera do órgão publicador: M,E,F,X (município, estado, União, não identificado) — vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Cartões — sobre o MESMO recorte da listagem (filtros aplicados)."""
    ufs = get_user_ufs(current_user)
    return _svc().resumo(backend.db, uf=uf, principio_ativo=principio_ativo, fonte=fonte,
                         apenas_clientes=apenas_clientes, dias_max=dias_max,
                         ufs_permitidas=ufs, esferas=_ler_esferas(esferas),
                         clientes_permitidos=_clientes(current_user))


@router.get("/")
def listar(
    uf: str = Query(None),
    principio_ativo: str = Query(None),
    apenas_clientes: bool = Query(False),
    dias_max: int = Query(None, ge=1, le=365),
    #: Mesma origem do seletor da varredura — a listagem segue o mesmo recorte.
    fonte: str = Query(None),
    limite: int = Query(2000, ge=1, le=20000),
    esferas: str = Query(None, description="Esfera do órgão publicador: M,E,F,X (município, estado, União, não identificado) — vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Disputas abertas, das mais urgentes para as mais distantes."""
    try:
        df, total_real = _svc().carregar(
            backend.db, uf=uf, principio_ativo=principio_ativo, fonte=fonte,
            apenas_clientes=apenas_clientes, dias_max=dias_max,
            ufs_permitidas=get_user_ufs(current_user), limite=limite,
            esferas=_ler_esferas(esferas), clientes_permitidos=_clientes(current_user))
        cont = _svc().contar_esferas(
            backend.db, uf=uf, principio_ativo=principio_ativo, fonte=fonte,
            apenas_clientes=apenas_clientes, dias_max=dias_max,
            ufs_permitidas=get_user_ufs(current_user),
            clientes_permitidos=_clientes(current_user))
        registros = df.fillna("").to_dict(orient="records")
        if df.empty:
            return {"total": 0, "exibidos": 0, "truncado": False,
                    "limite": limite, "oportunidades": [], "contagem_esfera": cont}
        return {"total": total_real, "exibidos": len(df),
                "truncado": total_real > len(df), "limite": limite,
                "oportunidades": registros, "contagem_esfera": cont}
    except Exception as e:
        logger.exception("Erro em listar oportunidades")
        return {"total": 0, "exibidos": 0, "truncado": False,
                "limite": limite, "oportunidades": [], "erro": erro_interno(e)}


class VarrerRequest(BaseModel):
    #: Vazio = todas as moléculas que fornecemos + as da REME.
    moleculas: list[str] | None = None
    ufs: list[str] | None = None
    apenas_vigentes: bool = False
    limite_moleculas: int = 400
    #: Confere a molécula nos itens do edital. Desligar deixa a lista suja.
    confirmar_itens: bool = True
    #: De onde saem as moléculas quando nenhuma é digitada:
    #: 'auto' (prioritários, caindo para carteira+REME), 'carteira',
    #: 'prioritarios' ou 'reme'. Respeita as UFs escolhidas.
    fonte: str = "auto"


@router.get("/status")
def status(current_user: dict = Depends(get_current_user),
           backend=Depends(get_backend)):
    with _lock:
        resp = dict(_estado)
    # Varredura rodando em OUTRO processo (agendador): ver pncp.status_varredura.
    try:
        from app import trava_rotina
        outra = trava_rotina.ocupada_por_outro(backend.db, "oportunidades")
        resp["em_outro_processo"] = bool(outra)
        if outra and not resp.get("rodando"):
            resp["mensagem"] = f"Varredura em andamento no {outra.get('origem') or 'outro processo'}."
    except Exception:
        resp["em_outro_processo"] = False
    return resp




def _pediu_cancelar() -> bool:
    """Lida pelo serviço entre um alvo e outro."""
    with _lock:
        return bool(_estado.get("cancelar"))



def _executar(req: VarrerRequest, ufs_permitidas, marcar_dia: str = "", backend=None):
    """`marcar_dia` só é gravado quando a rodada COMPLETA — ver o comentário em
    `iniciar_varredura_automatica`."""
    svc = _svc()
    if backend is None:
        from app.deps import get_backend as _gb
        backend = _gb()
    try:
        ufs = req.ufs
        # Consultor só varre o próprio setor.
        if ufs_permitidas is not None:
            ufs = [u for u in (ufs or ufs_permitidas) if u in ufs_permitidas] or ufs_permitidas

        def progresso(msg, atual, total):
            with _lock:
                _estado.update({"mensagem": msg, "atual": atual, "total": total})

        r = svc.varrer(backend.db, moleculas=req.moleculas, ufs=ufs,
                       apenas_vigentes=req.apenas_vigentes,
                       limite_moleculas=req.limite_moleculas,
                       confirmar_itens=req.confirmar_itens, progresso=progresso,
                       cancelado=_pediu_cancelar, fonte=req.fonte)
        # 13/11/2026: molécula que o PNCP não deixou consultar também torna a
        # rodada incompleta — a rotina diária não marca o dia e tenta de novo.
        completou = (bool(r.get("ok")) and not r.get("cancelado")
                     and not int(r.get("falhas_busca") or 0))
        with _lock:
            _estado["resultado"] = r
            _estado["erro"] = r.get("erro", "") if not r.get("ok") else ""
            _estado["lista_truncada"] = bool(r.get("lista_truncada"))
            _estado["moleculas_cortadas"] = int(r.get("moleculas_cortadas") or 0)
            _estado["moleculas_pedidas"] = int(r.get("moleculas_pedidas") or 0)
            _estado["completou"] = completou
        if marcar_dia and completou:
            try:
                backend.db.set_meta(META_AUTO, marcar_dia)
            except Exception as e:
                logger.warning("Marca do dia não gravada: %s", e)
        elif marcar_dia:
            logger.warning("Varredura automática de oportunidades NÃO completou — "
                           "o dia não foi marcado, o próximo boot tenta de novo.")
    except Exception as e:
        logger.exception("Varredura de oportunidades falhou")
        with _lock:
            _estado["erro"] = erro_interno(e)
            _estado["completou"] = False
    finally:
        with _lock:
            _estado["rodando"] = False
            cortadas = int(_estado.get("moleculas_cortadas") or 0)
            if _estado.get("erro"):
                _estado["mensagem"] = "NÃO concluída — a varredura falhou."
            elif int((_estado.get("resultado") or {}).get("falhas_busca") or 0):
                n = int(_estado["resultado"]["falhas_busca"])
                _estado["mensagem"] = (f"Concluída PARCIALMENTE — {n} molécula(s) não "
                                       f"puderam ser consultadas (o PNCP falhou).")
            elif not _estado.get("completou", True):
                _estado["mensagem"] = ("Concluída PARCIALMENTE — a rodada foi "
                                       "interrompida. O acervo anterior foi preservado.")
            elif cortadas:
                pedidas = int(_estado.get("moleculas_pedidas") or 0)
                _estado["mensagem"] = (
                    f"Concluída PARCIALMENTE — consultou {pedidas - cortadas} de {pedidas} "
                    f"substâncias. {cortadas} ficaram de fora (limite da varredura).")
            else:
                _estado["mensagem"] = "Concluída."


@router.post("/varrer")
def varrer(
    req: VarrerRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    svc = _svc()
    if not svc.PNCP_DISPONIVEL:
        raise HTTPException(status_code=503, detail="Cliente PNCP indisponível.")
    ufs = get_user_ufs(current_user)
    if _sem_uf_para_varrer(ufs):
        # CORRIGIDO em 04/12/2026: a lista vazia virava varredura NACIONAL.
        # Antes da trava: recusar depois a deixaria presa.
        raise HTTPException(
            status_code=403,
            detail="A busca no PNCP é por UF e o seu setor não tem UF. As oportunidades "
                   "dos seus clientes chegam pela coleta nacional automática.")
    # Trava entre processos (PLANO_ESCALA_100, etapa 2) — ver pncp.varrer_pncp.
    from app import trava_rotina
    if not trava_rotina.reivindicar(backend.db, "oportunidades", 6 * 3600, origem="manual"):
        raise HTTPException(status_code=409,
                            detail="Já existe uma varredura de oportunidades em andamento (automática, em outro processo).")
    with _lock:
        if _estado["rodando"]:
            raise HTTPException(status_code=409, detail="Já existe uma varredura em andamento.")
        _estado.update({"rodando": True, "iniciado_por": str((current_user or {}).get("username") or (current_user or {}).get("nome") or ""), "mensagem": "Montando lista…", "atual": 0,
                        "total": 0, "resultado": None, "erro": "", "cancelar": False})

    def _rodar_e_soltar():
        try:
            _executar(req, ufs)
        finally:
            trava_rotina.liberar(backend.db, "oportunidades")

    threading.Thread(target=_rodar_e_soltar, daemon=True).start()
    return {"ok": True, "mensagem": "Varredura iniciada."}




@router.post("/cancelar")
def cancelar(current_user: dict = Depends(get_current_user)):
    """Pede para a varredura parar na próxima molécula/alvo.

    Cooperativo de propósito: interromper uma requisição HTTP no meio deixaria
    resposta pela metade. Aqui a thread termina o item corrente, grava o que já
    achou e encerra — normalmente em poucos segundos.
    """
    with _lock:
        if not _estado["rodando"]:
            return {"ok": False, "mensagem": "Nenhuma varredura em andamento."}
        if not _pode_cancelar(current_user, _estado):
            raise HTTPException(status_code=403,
                                detail="Só quem iniciou a varredura (ou admin/supervisor) pode cancelá-la.")
        _estado["cancelar"] = True
        _estado["mensagem"] = "Cancelando… aguardando o item atual terminar."
    return {"ok": True, "mensagem": "Cancelamento solicitado."}



#: Chave em app_meta com a data da última varredura automática.
META_AUTO = "oportunidades_ultima_auto"


def iniciar_varredura_automatica(backend, limite_moleculas: int = 500) -> bool:
    """Varredura diária de oportunidades, disparada no boot do sistema.

    Mesma disciplina da varredura do PNCP: roda uma vez por dia, em thread
    separada, e marca a data antes de começar para não insistir se falhar.
    """
    svc = _svc()
    if not svc.PNCP_DISPONIVEL:
        return False
    hoje = datetime.now().strftime("%Y-%m-%d")
    try:
        if backend.db.get_meta(META_AUTO, "") == hoje:
            return False
    except Exception:
        return False

    with _lock:
        if _estado["rodando"]:
            return False
        _estado.update({"rodando": True, "mensagem": "Verificação diária…",
                        "atual": 0, "total": 0, "resultado": None, "erro": "", "cancelar": False})
    # A data era marcada ANTES de rodar, para não insistir se falhasse. O efeito
    # colateral, visto em 10/09/2026: uma rodada que aborta marca o dia como
    # feito, a aba amanhece zerada e NÃO há nova tentativa até o dia seguinte.
    # Agora quem marca é `_executar`, e só quando a rodada completa. Uma trava
    # de "em andamento" já impede rodada dupla no mesmo boot.

    # O teto nunca pode ficar abaixo do catálogo real — senão a varredura
    # automática corta sempre as mesmas moléculas (lista alfabética, sem
    # rotação) e parte do catálogo nunca é verificada.
    try:
        total_alvos = len(svc.moleculas_alvo(backend.db))
    except Exception:
        total_alvos = 0
    limite_moleculas = max(limite_moleculas, total_alvos)

    req = VarrerRequest(limite_moleculas=limite_moleculas)
    threading.Thread(target=_executar, args=(req, None),
                     kwargs={"marcar_dia": hoje, "backend": backend},
                     daemon=True).start()
    logger.info("Varredura automática de oportunidades iniciada.")
    return True


@router.get("/fonte")
def fonte(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """De onde saem os alvos: lista de prioritários ou carteira de contratos."""
    try:
        return _svc().fonte_dos_alvos(backend.db)
    except Exception as e:
        logger.exception("Falha em fonte dos alvos")
        return {"fonte": "", "moleculas": 0, "erro": erro_interno(e)}


@router.get("/moleculas")
def moleculas(
    apenas_vigentes: bool = Query(False),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Quantas moléculas a varredura cobriria — cada uma é uma consulta."""
    try:
        lista = _svc().moleculas_alvo(backend.db, apenas_vigentes)
        return {"total": len(lista), "moleculas": lista[:500]}
    except Exception as e:
        logger.exception("Falha em moleculas alvo")
        return {"total": 0, "moleculas": [], "erro": erro_interno(e)}


@router.get("/fontes")
def fontes(
    ufs: str = Query("", description="UFs separadas por ';' ou ','; vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Quantas moléculas cada origem ofereceria — a tela mostra ANTES de varrer.

    Cada molécula é uma consulta ao PNCP, então o usuário precisa ver o tamanho
    da varredura antes de disparar. Espelha /prospeccao/fontes.
    """
    try:
        from services.oportunidades_service import _ufs_do_filtro
        lista = _ufs_do_filtro(ufs)
        permitidas = get_user_ufs(current_user)
        if _sem_uf_para_varrer(permitidas):
            # Sem UF não há varredura (ver `varrer`); contar o país inteiro
            # mostraria o volume dos outros setores (04/12/2026).
            return {"contagens": {}, "ufs": []}
        if permitidas is not None:
            lista = [u for u in (lista or permitidas) if u in permitidas] or permitidas
        return {"contagens": _svc().contagens_por_fonte(backend.db, ufs=lista or None),
                "ufs": lista or []}
    except Exception as e:
        logger.exception("Erro em fontes de oportunidades")
        return {"contagens": {}, "ufs": [], "erro": erro_interno(e)}


class LidasRequest(BaseModel):
    ids: list[int] | None = None


@router.post("/marcar_lidas")
def marcar_lidas(
    req: LidasRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    # Isolamento (10/08/2026): consultor só marca as oportunidades das suas
    # UFs — id de outra UF é ignorado silenciosamente.
    return {"ok": True, "marcadas": _svc().marcar_lidas(
        backend.db, req.ids, ufs_permitidas=get_user_ufs(current_user),
        clientes_permitidos=_clientes(current_user))}


# ═════════════════════════════════════════════════════════════════════════════
# Produtos prioritários — a lista que dirige a varredura
# ═════════════════════════════════════════════════════════════════════════════

produtos_router = APIRouter(prefix="/api/produtos", tags=["produtos"])


def _prod():
    from services import produtos_serv
    return produtos_serv


@produtos_router.get("/resumo")
def resumo_produtos(current_user: dict = Depends(get_current_user),
                    backend=Depends(get_backend)):
    return _prod().resumo(backend.db)


@produtos_router.get("/")
def listar_produtos(
    status: str = Query(None, description="Ativo | Inativo"),
    termo: str = Query(None),
    apenas_monitorados: bool = Query(False),
    limite: int = Query(5000, ge=1, le=20000),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    try:
        df = _prod().carregar(backend.db, status=status, termo=termo,
                              apenas_monitorados=apenas_monitorados, limite=limite)
        if df.empty:
            return {"total": 0, "produtos": []}
        return {"total": len(df), "produtos": df.fillna("").to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro em listar_produtos")
        return {"total": 0, "produtos": [], "erro": erro_interno(e)}


@produtos_router.post("/importar")
async def importar_produtos(
    file: UploadFile = File(...),
    apenas_ativos: bool = Query(False),
    monitorar_inativos: bool = Query(False),
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """Importa a planilha de produtos prioritários (.xlsx)."""
    if not (file.filename or "").lower().endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Envie a planilha em .xlsx.")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as fh:
            shutil.copyfileobj(file.file, fh)
            tmp = fh.name
        r = _prod().importar(backend.db, tmp, apenas_ativos=apenas_ativos,
                             monitorar_inativos=monitorar_inativos)
        if not r.get("ok"):
            raise HTTPException(status_code=422, detail=r.get("erro", "Falha ao importar."))
        return r
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao importar produtos")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except Exception:
                pass


class MonitorarRequest(BaseModel):
    molecula: str
    monitorar: bool


@produtos_router.post("/monitorar")
def alternar_monitoramento(
    req: MonitorarRequest,
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    n = _prod().alternar_monitoramento(backend.db, req.molecula, req.monitorar)
    return {"ok": True, "atualizados": n}
