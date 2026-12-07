"""Endpoints do cruzamento PNCP × Contratos.

A varredura é assíncrona por natureza: consultar o PNCP para 200 alvos leva
minutos. Por isso ela roda numa thread de fundo e o frontend acompanha por
polling em /api/pncp/varredura/status. Tudo que a aba Contratos precisa
(os selos) vem do cache no banco, instantâneo.
"""
import logging
import threading
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from app.deps import (get_backend, get_current_user, get_user_setor, get_user_ufs,
                      require_admin, require_admin_ou_supervisor)
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.mapa import get_consultor_clientes
from services.fuso import converter_campos, converter_colunas
from services.esfera_orgao import ler_parametro as _ler_esferas

logger = logging.getLogger("oncoprod.pncp")

router = APIRouter(prefix="/api/pncp", tags=["pncp"])


# ── Estado da varredura em andamento (uma por processo) ──────────────────────
_estado = {
    "rodando": False,
    #: Quem disparou. O estado é global do PROCESSO, não por usuário — sem este
    #: campo, o usuário B via a barra de progresso do A e achava que era dele.
    "iniciado_por": "",
    "mensagem": "",
    "atual": 0,
    "total": 0,
    "iniciado_em": "",
    "resultado": None,
    "erro": "",
    "automatica": False,
    #: A varredura atingiu o teto de resultados e descartou o resto (T1.4).
    "truncado": False,
    #: Pedido de parada. Lido pelo serviço entre um alvo e outro.
    "cancelar": False,
}
_lock = threading.Lock()


def _svc():
    from services import pncp_service
    return pncp_service


def _clientes(current_user) -> list[str]:
    """Clientes exclusivos do consultor do TOKEN — o que o consultor sem UF
    (ex.: ROBERTA) enxerga (regra única de escopo, 04/12/2026). Vazio para
    admin/supervisor, cujo escopo (None) já é irrestrito."""
    return get_consultor_clientes().get((get_user_setor(current_user) or "").upper(), [])


def _pode_cancelar(current_user, estado: dict) -> bool:
    """ADICIONADO em 04/12/2026: qualquer usuário parava a varredura de outro
    (inclusive a automática). Agora só quem iniciou, ou admin/supervisor."""
    if (current_user or {}).get("role") in ("admin", "supervisor"):
        return True
    quem = str((current_user or {}).get("username") or (current_user or {}).get("nome") or "")
    return bool(quem) and quem == str(estado.get("iniciado_por") or "")


class ParAlvo(BaseModel):
    cnpj: str
    principio_ativo: str


class VarrerRequest(BaseModel):
    uf: str | None = None
    principio_ativo: str | None = None
    cliente: str | None = None
    #: Lista explícita de alvos. Quando vem preenchida, tem prioridade sobre os
    #: filtros — é o botão "Buscar no PNCP" da aba Contratos mandando as linhas
    #: que estão na tela.
    pares: list[ParAlvo] | None = None
    #: Acrescenta as moléculas da REME nos órgãos sob vigilância, mesmo sem
    #: contrato nosso. É a "lista que quero buscar sempre".
    incluir_vigilancia: bool = False
    #: Busca o princípio ativo no cliente informado mesmo SEM contrato nosso —
    #: é como se procura produto novo em cliente existente.
    fora_da_carteira: bool = False
    #: vigentes | recentes | todos — ver services.pncp_service.ESCOPOS
    escopo: str = "recentes"
    dias: int = 365
    limite: int = 100
    incluir_vencedor: bool = True
    #: amplo | itens — ver services.pncp_service.varrer
    precisao: str = "amplo"
    categorias: list[str] = ["Edital", "Ata", "Contrato", "Empenho"]
    #: true quando a varredura veio do iniciador automático — usa o
    #: orçamento híbrido de listar_alvos_hibrido (A1).
    automatica: bool = False
    #: Quantos dos `limite` alvos da varredura automática saem por ordem de
    #: VALOR (diários); o resto sai por rodízio. Default 100 de 300.
    fatia_valor: int = 100


# ═════════════════════════════════════════════════════════════════════════════
# Leitura
# ═════════════════════════════════════════════════════════════════════════════

@router.get("/resumo")
def resumo_pncp(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """Contadores de alvos por status + data da última varredura."""
    try:
        # 07/12/2026: `ultima_varredura` é CURRENT_TIMESTAMP (UTC); a tela mostra
        # o horário de Brasília (services/fuso.py).
        return converter_campos(
            _svc().resumo(backend.db, get_user_ufs(current_user), _clientes(current_user)),
            "ultima_varredura")
    except Exception as e:
        logger.exception("Erro em resumo_pncp")
        return {"erro": erro_interno(e), "concorrente": 0, "nosso": 0, "indefinido": 0,
                "sem_registro": 0, "sem_itens": 0, "alvos_monitorados": 0,
                "ultima_varredura": "", "disponivel": False}


@router.get("/flags")
def flags_pncp(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """Mapa {"<cnpj>|<PRINCIPIO ATIVO>": {...}} para os selos da aba Contratos.

    ALTERADO em 10/11/2026 e 12/11/2026: devolve a flag LEVE enxuta (sem `itens`/`historico`,
    sem campos longos de objeto/link que só o cartão detalhado usa). Redução de 19 MB
    para 4.1 MB raw / ~500 KB comprimido via GZipMiddleware.
    O detalhe completo de uma flag vem sob demanda de `/flags/detalhe`."""
    try:
        corpo = _svc().flags_leves_json(backend.db, get_user_ufs(current_user),
                                        _clientes(current_user))
        return Response(content=corpo, media_type="application/json")
    except Exception as e:
        logger.exception("Erro em flags_pncp")
        return {"flags": {}, "erro": erro_interno(e)}


@router.get("/flags/detalhe")
def flag_detalhe_pncp(chave: str = Query(..., min_length=3, max_length=600),
                      current_user: dict = Depends(get_current_user),
                      backend=Depends(get_backend)):
    """Itens e histórico de UMA flag (o cartão do contrato pede ao abrir).
    O escopo de UF é o do usuário: chave de fora devolve listas vazias."""
    try:
        return _svc().detalhe_da_flag(backend.db, get_user_ufs(current_user), chave,
                                      clientes_permitidos=_clientes(current_user))
    except Exception as e:
        logger.exception("Erro em flag_detalhe_pncp")
        return {"itens": [], "historico": [], "historico_total": 0, "erro": erro_interno(e)}


@router.get("/alvos")
def listar_alvos(
    uf: str = Query(None),
    principio_ativo: str = Query(None),
    cliente: str = Query(None),
    escopo: str = Query("recentes", description="vigentes | recentes | todos"),
    fora_da_carteira: bool = Query(False),
    limite: int = Query(500, ge=1, le=5000),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Duplas (CNPJ do órgão × princípio ativo) candidatas ao monitoramento."""
    try:
        svc = _svc()
        df = svc.listar_alvos(backend.db, uf=uf, principio_ativo=principio_ativo,
                              cliente=cliente, escopo=escopo, limite=limite)
        # A prévia precisa refletir o que a varredura fará de fato.
        if fora_da_carteira and principio_ativo and cliente:
            import pandas as _pd
            av = svc.alvos_avulsos(backend.db, cliente, principio_ativo)
            if not av.empty:
                ja = set(zip(df.get("cnpj_orgao", []), df.get("principio_ativo", []))) \
                    if not df.empty else set()
                av = av[[(c, p) not in ja for c, p in
                         zip(av["cnpj_orgao"], av["principio_ativo"])]]
                df = _pd.concat([df, av], ignore_index=True) if not df.empty else av
        # Regra única de escopo (04/12/2026): o consultor sem UF vê os alvos
        # dos clientes dele — antes `isin([])` zerava a lista.
        df = svc.escopo_df(df, get_user_ufs(current_user), _clientes(current_user),
                           col_uf="uf_cliente", col_cliente="orgao")
        if df.empty:
            return {"total": 0, "alvos": []}
        return {"total": len(df), "alvos": df.fillna("").to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro em listar_alvos")
        return {"erro": erro_interno(e), "total": 0, "alvos": []}


@router.get("/cruzamentos")
def listar_cruzamentos(
    uf: str = Query(None),
    status: str = Query(None, description="ABERTO | CONCORRENTE | NOSSO | SEM_VENCEDOR | INDEFINIDO | SEM_REGISTRO | SEM_ITENS"),
    principio_ativo: str = Query(None),
    cliente: str = Query(None),
    tipo: str = Query(None, description="Edital | Ata | Contrato | Empenho"),
    empresa: str = Query(None, min_length=2,
                         description="Nome ou CNPJ do fornecedor vencedor — filtra a listagem já gravada (não a varredura)"),
    faixa: str = Query(None, description="Faixa do matcher da §2.5: atual | nova | relacionada | vazia"),
    limite: int = Query(5000, ge=1, le=50000),
    esferas: str = Query(None, description="Esfera do órgão publicador: M,E,F,X (município, estado, União, não identificado) — vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Achados do PNCP já cruzados com os nossos contratos."""
    try:
        df = _svc().carregar_cruzamentos(
            backend.db, uf=uf, status=status, principio_ativo=principio_ativo,
            cliente=cliente, tipo=tipo, empresa=empresa, faixa=faixa,
            ufs_permitidas=get_user_ufs(current_user), limite=limite,
            esferas=_ler_esferas(esferas), clientes_permitidos=_clientes(current_user),
        )
        cont = df.attrs.get("contagem_esfera", {})
        # ADICIONADO em 10/11/2026: avisa a tela quando a lista foi cortada pelo
        # limite (Foco 1: exatamente 5.000 sem sobra NÃO é truncado).
        total = len(df)
        total_sem_limite = int(df.attrs.get("total_sem_limite", total))
        truncado = total_sem_limite > total
        if df.empty:
            return {"total": 0, "total_sem_limite": total_sem_limite,
                    "truncado": truncado, "cruzamentos": [],
                    "contagem_esfera": cont}
        return {"total": total, "total_sem_limite": total_sem_limite,
                "truncado": truncado,
                "cruzamentos": df.fillna("").to_dict(orient="records"),
                "contagem_esfera": cont}
    except Exception as e:
        logger.exception("Erro em listar_cruzamentos")
        return {"erro": erro_interno(e), "total": 0, "cruzamentos": []}


# ═════════════════════════════════════════════════════════════════════════════
# Varredura
# ═════════════════════════════════════════════════════════════════════════════

#: Chave em app_meta com a data da última varredura automática.
META_AUTO = "pncp_ultima_auto"


def iniciar_varredura_automatica(backend, limite: int = 300, dias: int = 365) -> bool:
    """Roda a varredura uma vez por dia, na inicialização do sistema.

    Chamada pelo lifespan do FastAPI. Faz nada e volta rápido se já rodou hoje
    ou se há varredura em andamento — a inicialização nunca fica esperando.

    Usa `ordem="rodizio"` (T1.1): em vez de varrer sempre os mesmos 300 alvos
    mais valiosos, cada rodada prioriza o que está há mais tempo sem ser
    varrido — a carteira inteira (4.793 pares no escopo 'recentes') passa a
    ser coberta em ~16 dias, sem uma requisição a mais. A busca manual da
    tela continua com `ordem="valor"` (padrão da função).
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
        _estado.update({
            "rodando": True, "mensagem": "Verificação diária…", "atual": 0, "total": 0,
            "iniciado_por": "(automática)",
            "iniciado_em": datetime.now().isoformat(timespec="seconds"),
            "resultado": None, "erro": "", "automatica": True, "cancelar": False,
        })

    # Marca antes de rodar: se a varredura falhar no meio, não insiste a cada
    # reinício do sistema no mesmo dia.
    try:
        backend.db.set_meta(META_AUTO, hoje)
    except Exception as e:
        logger.warning("Cache não invalidado (%s) — a tela pode mostrar dado velho.", e)

    # `automatica=True` é o que faz `_executar_varredura` usar ordem="rodizio"
    # em listar_alvos — sem ele a rodada diária continuaria priorizando valor
    # e o rodízio (T1.1) nunca entraria em ação.
    req = VarrerRequest(escopo="recentes", limite=limite, dias=dias,
                        incluir_vencedor=True, precisao="amplo",
                        automatica=True)
    threading.Thread(target=_executar_varredura, args=(req, None), daemon=True).start()
    logger.info("Varredura automática do PNCP iniciada (limite=%s).", limite)
    return True


@router.get("/varredura/status")
def status_varredura(current_user: dict = Depends(get_current_user),
                     backend=Depends(get_backend)):
    with _lock:
        resp = dict(_estado)
    # Varredura rodando em OUTRO processo (agendador ou outra cópia da API):
    # o `_estado` deste processo não sabe dela (etapa 2, 06/10/2026).
    try:
        from app import trava_rotina
        outra = trava_rotina.ocupada_por_outro(backend.db, "pncp")
        resp["em_outro_processo"] = bool(outra)
        if outra and not resp.get("rodando"):
            resp["mensagem"] = f"Varredura em andamento no {outra.get('origem') or 'outro processo'}."
    except Exception:
        resp["em_outro_processo"] = False
    # Estado do canário de contrato (T1.2): a tela mostra o badge de alerta
    # quando a /api/search/ deixou de responder como o cliente espera. Este
    # endpoint é LEITURA — usa o estado gravado em app_meta pela última
    # varredura, nunca dispara verificação nova (o polling não pode custar
    # requisição ao PNCP).
    try:
        resp["canario"] = _svc().canario_estado(backend.db)
    except Exception:
        resp["canario"] = {}
    # Canário de completude (T2.5.3): a tela mostra o badge quando mais de
    # 5% das listas de itens de uma rodada vieram no teto do tamanho pedido
    # (truncamento). Leitura pura do estado gravado pela última varredura.
    try:
        resp["completude"] = _svc().completude_estado(backend.db)
    except Exception:
        resp["completude"] = {}
    return resp


def _pediu_cancelar() -> bool:
    """Lida pelo serviço entre um alvo e outro."""
    with _lock:
        return bool(_estado.get("cancelar"))


def _executar_varredura(req: VarrerRequest, ufs_permitidas, clientes_permitidos=None):
    svc = _svc()
    from app.deps import get_backend as _gb
    backend = _gb()

    try:
        if req.pares:
            # Sem .model_dump()/.dict(): funciona igual em pydantic v1 e v2.
            alvos = svc.alvos_por_pares(
                backend.db,
                [{"cnpj": p.cnpj, "principio_ativo": p.principio_ativo} for p in req.pares],
                limite=req.limite,
            )
        else:
            if req.automatica:
                # Orçamento híbrido (A1): `fatia_valor` de alvos por VALOR
                # (diários) + o resto por RODÍZIO (cobertura da cauda). A
                # divisão é configurável; 100/300 é o default explícito.
                alvos = svc.listar_alvos_hibrido(
                    backend.db, uf=req.uf, principio_ativo=req.principio_ativo,
                    cliente=req.cliente, escopo=req.escopo, limite=req.limite,
                    fatia_valor=getattr(req, "fatia_valor", 100),
                )
            else:
                # A manual (e o botão da tela) segue priorizando valor.
                alvos = svc.listar_alvos(
                    backend.db, uf=req.uf, principio_ativo=req.principio_ativo,
                    cliente=req.cliente, escopo=req.escopo, limite=req.limite,
                    ordem="valor",
                )
        # Produto novo em cliente existente: monta o alvo a partir do que foi
        # digitado, sem exigir contrato. Só faz sentido com os dois campos
        # preenchidos — sem eles não há o que procurar nem onde.
        if req.fora_da_carteira and req.principio_ativo and req.cliente:
            import pandas as _pd
            avulsos = svc.alvos_avulsos(backend.db, req.cliente, req.principio_ativo)
            if not avulsos.empty:
                ja = set(zip(alvos.get("cnpj_orgao", []), alvos.get("principio_ativo", []))) \
                    if not alvos.empty else set()
                novos = avulsos[[(c, p) not in ja for c, p in
                                 zip(avulsos["cnpj_orgao"], avulsos["principio_ativo"])]]
                alvos = _pd.concat([alvos, novos], ignore_index=True) \
                    if not alvos.empty else novos
                logger.info("Fora da carteira: +%s alvo(s).", len(novos))

        # Vigilância permanente: moléculas da REME nos órgãos escolhidos, mesmo
        # sem contrato nosso. Entram como alvos extras, sem marco de sucessão.
        if req.incluir_vigilancia:
            try:
                from services import reme as _reme
                extras = _reme.alvos_de_vigilancia(backend.db, apenas_sem_contrato=True)
                if extras:
                    import pandas as _pd
                    df_extra = _pd.DataFrame([{
                        "cnpj_orgao": p["cnpj"], "principio_ativo": p["principio_ativo"],
                        "orgao": "", "uf_cliente": "", "contratos": "",
                        "vigencia_max": "", "data_contrato_max": "",
                        "vigente": 0, "data_referencia": "",
                        "qtd_itens": 0, "vl_total": 0.0,
                    } for p in extras])
                    alvos = _pd.concat([alvos, df_extra], ignore_index=True) \
                        if not alvos.empty else df_extra
                    logger.info("Vigilância acrescentou %s alvos.", len(df_extra))
            except Exception as e:
                logger.warning("Vigilância não aplicada: %s", e)

        if ufs_permitidas is not None and not alvos.empty:
            # Alvos de vigilância não têm UF (não vêm de contrato nosso), então
            # ficam de fora do recorte de setor — o que é correto: quem não tem
            # UF definida não pertence ao setor de ninguém. Regra única de
            # escopo (04/12/2026): os clientes do consultor entram mesmo fora
            # das UFs dele (o consultor sem UF varre só os clientes dele).
            alvos = svc.escopo_df(alvos, ufs_permitidas, clientes_permitidos,
                                  col_uf="uf_cliente", col_cliente="orgao")

        with _lock:
            _estado["total"] = len(alvos)

        def progresso(msg, atual, total):
            with _lock:
                _estado["mensagem"] = msg
                _estado["atual"] = atual
                _estado["total"] = total

        resultado = svc.varrer(
            backend.db, alvos, dias=req.dias,
            categorias=tuple(req.categorias),
            incluir_vencedor=req.incluir_vencedor,
            precisao=req.precisao,
            progresso=progresso,
            cancelado=_pediu_cancelar,
        )
        with _lock:
            _estado["resultado"] = resultado
            _estado["erro"] = resultado.get("erro", "") if not resultado.get("ok") else ""
            if resultado.get("ok"):
                _estado["truncado"] = bool(resultado.get("truncado"))
    except Exception as e:
        logger.exception("Varredura PNCP falhou")
        with _lock:
            _estado["erro"] = erro_interno(e)
    finally:
        with _lock:
            _estado["rodando"] = False
            # 13/11/2026: era "Concluída." até quando a rodada falhou (canário,
            # cliente indisponível) ou alvos deram erro de busca.
            _estado["mensagem"] = _mensagem_final(_estado)


def _mensagem_final(estado: dict) -> str:
    """Texto do fim da varredura.

    05/12/2026 (pedido do Luiz): o par lido só em parte (`incompletos` — o
    PNCP não respondeu para algumas compras ou vencedores e o que já estava
    gravado foi mantido) ganhou texto próprio; antes caía em "esses não
    foram consultados de verdade", que só vale para erro de busca.
    """
    res = estado.get("resultado") or {}
    if estado.get("erro"):
        return f"Falhou: {estado['erro']}"
    if res.get("cancelado"):
        return "Cancelada — o que já foi achado foi gravado."
    partes = []
    n_erros = len(res.get("erros") or [])
    if n_erros:
        partes.append(f"{n_erros} alvo(s) com erro de busca "
                      f"— esses não foram consultados de verdade")
    n_incompletos = len(res.get("incompletos") or [])
    if n_incompletos:
        partes.append(f"{n_incompletos} alvo(s) lido(s) só em parte — o PNCP não "
                      f"respondeu para algumas compras ou vencedores, e o que já "
                      f"estava gravado nesses foi mantido")
    return "Concluída com " + "; ".join(partes) + "." if partes else "Concluída."


@router.post("/varrer")
def varrer_pncp(
    req: VarrerRequest,
    background: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Dispara a varredura em segundo plano. Acompanhe em /varredura/status."""
    svc = _svc()
    if not svc.PNCP_DISPONIVEL:
        raise HTTPException(
            status_code=503,
            detail="Cliente PNCP indisponível. Verifique a pasta COMPRAS/monitor_pncp.",
        )

    # Trava entre processos (PLANO_ESCALA_100, etapa 2): o `_estado` abaixo é
    # só deste processo; a varredura automática pode estar rodando no
    # agendador ou em outra cópia da API.
    from app import trava_rotina
    if not trava_rotina.reivindicar(backend.db, "pncp", 6 * 3600, origem="manual"):
        raise HTTPException(status_code=409,
                            detail="Já existe uma varredura do PNCP em andamento (automática, em outro processo).")
    with _lock:
        if _estado["rodando"]:
            raise HTTPException(status_code=409, detail="Já existe uma varredura em andamento.")
        _estado.update({
            "rodando": True, "mensagem": "Montando lista de alvos…", "atual": 0,
            "total": 0, "iniciado_por": str((current_user or {}).get("username")
                                            or (current_user or {}).get("nome") or ""),
            "iniciado_em": datetime.now().isoformat(timespec="seconds"),
            "resultado": None, "erro": "", "automatica": False, "cancelar": False,
        })

    ufs = get_user_ufs(current_user)
    clientes = _clientes(current_user)

    def _rodar_e_soltar():
        try:
            _executar_varredura(req, ufs, clientes)
        finally:
            trava_rotina.liberar(backend.db, "pncp")

    background.add_task(_rodar_e_soltar)
    return {"ok": True, "mensagem": "Varredura iniciada."}


class ItemRequest(BaseModel):
    cnpj: str
    principio_ativo: str
    dias: int = 730
    incluir_vencedor: bool = True
    precisao: str = "amplo"


@router.post("/item")
def varrer_item(
    req: ItemRequest,
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """Busca no PNCP um único item (órgão × princípio ativo) e grava o achado.

    É o botão dentro do contrato. Um alvo só, então roda de forma síncrona e
    devolve o status já pronto para pintar o olho — sem polling.
    (10/08/2026: restrito a admin/supervisor — qualquer usuário podia disparar
    buscas caras no PNCP em pares arbitrários.)
    """
    svc = _svc()
    if not svc.PNCP_DISPONIVEL:
        raise HTTPException(status_code=503, detail="Cliente PNCP indisponível.")
    try:
        return svc.varrer_item(
            backend.db, req.cnpj, req.principio_ativo,
            dias=req.dias, incluir_vencedor=req.incluir_vencedor,
            precisao=req.precisao,
        )
    except Exception as e:
        logger.exception("Erro em varrer_item")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ═════════════════════════════════════════════════════════════════════════════
# Monitor de novidades
# ═════════════════════════════════════════════════════════════════════════════

@router.get("/novidades/contagem")
def contar_novidades(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Número do sino: achados novos ainda não lidos."""
    try:
        return {"total": _svc().contar_novidades(backend.db, get_user_ufs(current_user),
                                                 _clientes(current_user))}
    except Exception as e:
        logger.exception("Erro em contar_novidades")
        return {"total": 0, "erro": erro_interno(e)}


@router.get("/novidades")
def listar_novidades(
    cliente: str = Query(None, description="CNPJ, UASG ou nome do órgão"),
    apenas_nao_lidas: bool = Query(True),
    dias: int = Query(30, ge=1, le=365),
    limite: int = Query(500, ge=1, le=5000),
    esferas: str = Query(None, description="Esfera do órgão publicador: M,E,F,X (município, estado, União, não identificado) — vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Achados que apareceram depois de o alvo já ter sido varrido antes."""
    try:
        df = _svc().listar_novidades(
            backend.db, ufs_permitidas=get_user_ufs(current_user),
            cliente=cliente, apenas_nao_lidas=apenas_nao_lidas,
            dias=dias, limite=limite, esferas=_ler_esferas(esferas),
            clientes_permitidos=_clientes(current_user))
        cont = df.attrs.get("contagem_esfera", {})
        if df.empty:
            return {"total": 0, "novidades": [], "contagem_esfera": cont}
        # 07/12/2026: "Detectado em" (`primeira_vez_em`) e a varredura são
        # CURRENT_TIMESTAMP (UTC); a tela mostra o horário de Brasília.
        df = converter_colunas(df, "primeira_vez_em", "data_varredura")
        return {"total": len(df), "novidades": df.fillna("").to_dict(orient="records"),
                "contagem_esfera": cont}
    except Exception as e:
        logger.exception("Erro em listar_novidades")
        return {"erro": erro_interno(e), "total": 0, "novidades": []}


class MarcarLidasRequest(BaseModel):
    ids: list[int] | None = None


@router.post("/novidades/marcar_lidas")
def marcar_lidas(
    req: MarcarLidasRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Marca novidades como lidas. Sem ids, marca todas as visíveis ao usuário."""
    try:
        n = _svc().marcar_novidades_lidas(
            backend.db, ids=req.ids, ufs_permitidas=get_user_ufs(current_user),
            clientes_permitidos=_clientes(current_user))
        return {"ok": True, "marcadas": n}
    except Exception as e:
        logger.exception("Erro em marcar_lidas")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/monitor")
def monitor_orgaos(
    cliente: str = Query(None, description="CNPJ, UASG ou nome do órgão"),
    limite: int = Query(300, ge=1, le=2000),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """O que está sendo monitorado, agrupado por órgão."""
    try:
        # 07/12/2026: `ultima_varredura` de cada órgão: UTC -> Brasília.
        return {"orgaos": converter_campos(_svc().monitor_por_orgao(
            backend.db, ufs_permitidas=get_user_ufs(current_user),
            cliente=cliente, limite=limite, clientes_permitidos=_clientes(current_user)),
            "ultima_varredura")}
    except Exception as e:
        logger.exception("Erro em monitor_orgaos")
        return {"orgaos": [], "erro": erro_interno(e)}


@router.get("/dados")
def contar_dados(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Quanto há gravado do PNCP. Alimenta a tela de manutenção."""
    try:
        # 07/12/2026: UTC -> Brasília, como em /resumo.
        return converter_campos(_svc().contar_dados(backend.db), "ultima_varredura")
    except Exception as e:
        logger.exception("Erro em contar_dados")
        return {"erro": erro_interno(e), "cruzamentos": 0, "alvos": 0, "uasg": 0, "ultima_varredura": ""}


@router.delete("/cruzamentos")
def limpar_cruzamentos(
    uf: str = Query(None, description="Limpa só uma UF; vazio limpa tudo"),
    incluir_uasg: bool = Query(False, description="Também apaga o cache de UASG"),
    alvos: str = Query(None, description="Tabelas separadas por vírgula: "
                                         "cruzamentos, oportunidades, pca, uasg, "
                                         "vigilancia, produtos, reme"),
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Zera dados do PNCP, por tabela (admin).

    A base de contratos, vendas e reservas nunca é tocada. `alvos` escolhe o
    que apagar; sem ele, mantém o comportamento antigo (só os cruzamentos).
    """
    try:
        if _estado.get("rodando"):
            raise HTTPException(
                status_code=409,
                detail="Há uma varredura em andamento — aguarde o fim antes de limpar.",
            )
        lista = [a.strip() for a in (alvos or "").split(",") if a.strip()] or None
        return _svc().limpar_dados(backend.db, uf=uf, incluir_uasg=incluir_uasg,
                                   alvos=lista)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao limpar dados do PNCP")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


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


# ── Vínculos órgão-comprador → órgão-publicador ──────────────────────────────
# Quem compra de nós não é quem publica no PNCP. A SESA-CE fatura como
# 07954571000104 e publica como unidade 240001 do ESTADO DO CEARÁ
# (07954480000179); o pós-filtro comparava os dois CNPJs e descartava tudo —
# 66% dos órgãos ficaram com zero achado. Ver services/orgao_vinculos.py e
# docs/MEDICAO_VINCULO_ORGAO.md.
#
# A descoberta SUGERE; quem aprova é o humano. Nada entra na varredura sem
# decisão gravada.

def _vinculos():
    from services import orgao_vinculos
    return orgao_vinculos


class DecisaoVinculo(BaseModel):
    aprovado: bool


@router.get("/vinculos/sugestoes")
def vinculos_sugestoes(limite: int = Query(200, ge=1, le=1000),
                       backend=Depends(get_backend),
                       current_user: dict = Depends(get_current_user)):
    """Fila de aprovação: publicadores que podem ser o mesmo comprador."""
    try:
        return {"ok": True, "sugestoes": _vinculos().sugestoes_pendentes(backend.db, limite)}
    except Exception as e:
        logger.exception("Erro ao listar sugestões de vínculo")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/vinculos/expansoes")
def vinculos_expansoes(limite: int = Query(100, ge=1, le=500),
                       backend=Depends(get_backend),
                       current_user: dict = Depends(get_current_user)):
    """Vínculos que a regra da UASG canônica criou sozinha.

    Entrar sozinho é a regra combinada; entrar em silêncio, não. Esta lista
    existe para que uma aprovação errada no passado não se espalhe sem que
    ninguém veja.
    """
    try:
        return {"ok": True, "expansoes": _vinculos().expansoes_automaticas(backend.db, limite)}
    except Exception as e:
        logger.exception("Erro ao listar expansões automáticas")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.post("/vinculos/{vinculo_id}/decidir")
def vinculo_decidir(vinculo_id: int, corpo: DecisaoVinculo,
                    backend=Depends(get_backend),
                    current_user: dict = Depends(require_admin_ou_supervisor)):
    """Aprova ou rejeita uma sugestão. A rejeição é gravada, nunca apagada —
    é o que impede a descoberta semanal de ressuscitar o que já foi recusado."""
    try:
        r = _vinculos().decidir(backend.db, vinculo_id, bool(corpo.aprovado))
        if not r.get("ok"):
            raise HTTPException(status_code=404, detail="Vínculo não encontrado.")
        return r
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao decidir vínculo %s", vinculo_id)
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.post("/vinculos/descobrir")
def vinculos_descobrir(background: BackgroundTasks,
                       limite_orgaos: int = Query(20, ge=1, le=100),
                       moleculas: int = Query(3, ge=1, le=10),
                       backend=Depends(get_backend),
                       current_user: dict = Depends(require_admin_ou_supervisor)):
    """Segunda passada nos órgãos cegos: busca sem o CNPJ, só molécula + UF.

    Custo medido: 60 requisições para 10 órgãos × 3 moléculas. Roda em segundo
    plano e só grava sugestões — não altera `pncp_cruzamentos` nem a varredura.
    """
    def _rodar():
        try:
            r = _vinculos().descobrir(backend.db, limite_orgaos=limite_orgaos,
                                      moleculas_por_orgao=moleculas)
            logger.info("Descoberta de vínculos: %s", r)
        except Exception:
            logger.exception("Descoberta de vínculos falhou")

    background.add_task(_rodar)
    return {"ok": True, "mensagem": f"Descoberta iniciada em {limite_orgaos} órgãos cegos."}
