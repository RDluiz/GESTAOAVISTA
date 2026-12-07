"""Endpoints da Prospecção — quem compra a molécula nas UFs escolhidas.

Router próprio, como o de oportunidades: nada aqui toca `pncp_cruzamentos`,
então o olho da aba Contratos não muda de cor por causa desta tela.
"""
import logging
import threading
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.deps import (get_backend, get_current_user, get_user_setor, get_user_ufs,
                      require_admin_ou_supervisor)
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.mapa import get_consultor_clientes
from services.esfera_orgao import ler_parametro as _ler_esferas

logger = logging.getLogger("oncoprod.prospeccao")

router = APIRouter(prefix="/api/prospeccao", tags=["prospeccao"])

_estado = {"rodando": False, "iniciado_por": "", "mensagem": "", "atual": 0, "total": 0,
           "lista_truncada": False, "moleculas_cortadas": 0, "moleculas_pedidas": 0,
           "resultado": None, "erro": "", "cancelar": False,
           "truncado": False, "abortado": False, "motivo_aborto": ""}
_lock = threading.Lock()


def _svc():
    from services import prospeccao_service
    return prospeccao_service


def _ufs_do_pedido(pedidas, permitidas):
    """UFs efetivas: o consultor nunca varre fora do próprio setor.

    ATENÇÃO (04/12/2026): com `permitidas == []` (consultor sem UF) devolve
    [] — e lista de UFs vazia, na varredura, é a busca NACIONAL. Quem chama
    tem de recusar esse caso antes (ver `_sem_uf_para_varrer`)."""
    pedidas = [str(u).strip().upper() for u in (pedidas or []) if str(u).strip()]
    if permitidas is None:
        return pedidas
    return [u for u in pedidas if u in permitidas] or list(permitidas)


def _sem_uf_para_varrer(permitidas) -> bool:
    """Consultor sem UF (só clientes, ex.: ROBERTA). A busca no PNCP é por UF;
    sem UF ela seria nacional — a regra única de escopo (04/12/2026) não deixa.
    Os achados dos clientes dele chegam pela coleta nacional do agendador."""
    return permitidas is not None and not permitidas


def _clientes(current_user) -> list[str]:
    """Clientes exclusivos do consultor do TOKEN (vazio para admin/supervisor)."""
    return get_consultor_clientes().get((get_user_setor(current_user) or "").upper(), [])


def _pode_cancelar(current_user, estado: dict) -> bool:
    """ADICIONADO em 04/12/2026: qualquer usuário parava a varredura de outro.
    Agora só quem iniciou, ou admin/supervisor."""
    if (current_user or {}).get("role") in ("admin", "supervisor"):
        return True
    quem = str((current_user or {}).get("username") or (current_user or {}).get("nome") or "")
    return bool(quem) and quem == str(estado.get("iniciado_por") or "")


@router.get("/resumo")
def resumo(
    principio_ativo: str = Query(None),
    uf: str = Query(None),
    ufs: str = Query(None, description="Várias UFs separadas por vírgula — sobrepõe `uf`"),
    tipo: str = Query(None, description="Edital | Ata | Contrato | Empenho"),
    apenas_novos: bool = Query(False),
    excluir_carteira: bool = Query(False, description="Esconde onde já fornecemos"),
    estagio: str = Query(None, description="Filtra pelo estágio (régua do servidor): Proposta aberta | Prazo encerrado | Homologado | Ata vigente | Ata vencida | Contrato vigente | Contrato encerrado | Empenhado"),
    esferas: str = Query(None, description="Esfera do órgão publicador: M,E,F,X (município, estado, União, não identificado) — vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Cartões — sobre o MESMO recorte da listagem (filtros aplicados).

    O `por_estagio` é calculado SEM o filtro de estágio ativo (para os chips
    continuarem mostrando todos os estágios do recorte quando um está ativo).
    """
    ufs_permitidas = get_user_ufs(current_user)
    ufs_lista = [u.strip().upper() for u in (ufs or "").split(",") if u.strip()] or None
    return _svc().resumo(backend.db, principio_ativo=principio_ativo, uf=uf,
                         ufs=ufs_lista, tipo=tipo, apenas_novos=apenas_novos,
                         excluir_carteira=excluir_carteira,
                         ufs_permitidas=ufs_permitidas,
                         estagio=estagio, esferas=_ler_esferas(esferas),
                         clientes_permitidos=_clientes(current_user))


@router.get("/")
def listar(
    principio_ativo: str = Query(None),
    uf: str = Query(None),
    ufs: str = Query(None, description="Várias UFs separadas por vírgula — sobrepõe `uf`"),
    tipo: str = Query(None, description="Edital | Ata | Contrato | Empenho"),
    apenas_novos: bool = Query(False),
    excluir_carteira: bool = Query(False, description="Esconde onde já fornecemos"),
    estagio: str = Query(None, description="Filtra pelo estágio (régua do servidor)"),
    limite: int = Query(5000, ge=1, le=20000),
    esferas: str = Query(None, description="Esfera do órgão publicador: M,E,F,X (município, estado, União, não identificado) — vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Achados de prospecção, do mais recente para o mais antigo."""
    try:
        ufs_lista = [u.strip().upper() for u in (ufs or "").split(",") if u.strip()] or None
        df, total_real = _svc().carregar(
            backend.db, principio_ativo=principio_ativo, uf=uf, ufs=ufs_lista, tipo=tipo,
            apenas_novos=apenas_novos, excluir_carteira=excluir_carteira,
            ufs_permitidas=get_user_ufs(current_user), limite=limite,
            anexar_capag=True, estagio=estagio, esferas=_ler_esferas(esferas),
            clientes_permitidos=_clientes(current_user))
        cont = _svc().contar_esferas(
            backend.db, principio_ativo=principio_ativo, uf=uf, ufs=ufs_lista, tipo=tipo,
            apenas_novos=apenas_novos, excluir_carteira=excluir_carteira,
            ufs_permitidas=get_user_ufs(current_user), estagio=estagio,
            clientes_permitidos=_clientes(current_user))
        registros = df.fillna("").to_dict(orient="records")
        if df.empty:
            return {"total": 0, "exibidos": 0, "truncado": False,
                    "limite": limite, "achados": [], "contagem_esfera": cont}
        return {"total": total_real, "exibidos": len(df),
                "truncado": total_real > len(df), "limite": limite,
                "achados": registros, "contagem_esfera": cont}
    except Exception as e:
        logger.exception("Erro ao listar prospecção")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/origem")
def origem(
    numero_controle: str = Query(..., description="Nº de controle PNCP da compra de origem"),
    principio_ativo: str = Query(..., min_length=3),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Busca ao vivo no PNCP o item de uma compra que não está entre os
    achados já varridos — o caso do edital com objeto genérico ("Registro de
    Preço de MEDICAMENTOS") que nunca aparece sozinho numa busca por palavra-
    chave, mas é a origem de um Empenho que sim apareceu. Alimenta o
    relatório "por contrato" da Prospecção quando o CONTRATO não está na
    tabela local.

    `null` no lugar de `item` significa que a busca ao vivo não achou nada —
    não é erro, é resposta válida (compra não existe, item não bate com a
    molécula, ou o PNCP não respondeu).
    """
    try:
        item = _svc().buscar_item_origem(principio_ativo, numero_controle,
                                         db=backend.db)
        return {"item": item}
    except Exception as e:
        logger.exception("Erro ao buscar item de origem")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/por_orgao")
def por_orgao(
    principio_ativo: str = Query(..., min_length=3),
    ufs: str = Query(None, description="Várias UFs separadas por vírgula"),
    estagio: str = Query(None, description="Filtra pelos órgãos cujo documento representativo está no estágio"),
    limite: int = Query(500, ge=1, le=5000),
    esferas: str = Query(None, description="M,E,F,X — vazio = todas"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Um resumo por órgão — a leitura que responde 'quem compra isto aqui'."""
    try:
        # `hoje` calculado UMA vez aqui e passado adiante — o SQL e o Python
        # (estagio) usam o MESMO dia; nunca cada um com a própria data.
        hoje = date.today().isoformat()
        ufs_lista = [u.strip().upper() for u in (ufs or "").split(",") if u.strip()] or None
        df, total_real = _svc().por_orgao(backend.db, principio_ativo,
                                          ufs_permitidas=get_user_ufs(current_user),
                                          ufs=ufs_lista, limite=limite,
                                          estagio=estagio, hoje=hoje,
                                          esferas=_ler_esferas(esferas),
                                          clientes_permitidos=_clientes(current_user))
        registros = df.fillna("").to_dict(orient="records")
        if df.empty:
            # Zero linhas é resposta VÁLIDA (não existe órgão nesse estágio),
            # nunca listagem cortada — `truncado` é False (F1-BUG).
            return {"total": total_real, "exibidos": 0, "truncado": False,
                    "limite": limite, "orgaos": []}
        return {"total": total_real, "exibidos": len(df),
                "truncado": total_real > len(df), "limite": limite,
                "orgaos": registros}
    except Exception as e:
        logger.exception("Erro em por_orgao")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/orgao/sugestoes")
def orgao_sugestoes(
    q: str = Query("", description="Nome ou CNPJ; pode ser vazio quando há UF"),
    ufs: str = Query(None, description="Só órgãos destas UFs (vírgula)"),
    limite: int = Query(15, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Autocomplete do campo Órgão: clientes nossos (nome ou CNPJ) e quantos
    vínculos de publicador aprovados cada um tem."""
    try:
        from services import busca_por_orgao
        ufs_lista = [u.strip().upper() for u in (ufs or "").split(",") if u.strip()] or None
        perm = get_user_ufs(current_user)
        return {"orgaos": busca_por_orgao.sugerir_orgaos(
                    backend.db, q, ufs_permitidas=perm, limite=limite, ufs=ufs_lista),
                # Unidades já vistas publicando no PNCP (16/10/2026) — quem
                # PUBLICA, que nem sempre é quem assina o contrato.
                "unidades": busca_por_orgao.sugerir_unidades(
                    backend.db, q, ufs=ufs_lista, ufs_permitidas=perm,
                    limite=min(limite, 30))}
    except Exception as e:
        logger.exception("Erro em orgao_sugestoes")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/orgao/abertos")
def orgao_abertos(
    orgao: str = Query(..., min_length=3, description="CNPJ, UASG ou nome do órgão"),
    ufs: str = Query(None, description="Várias UFs separadas por vírgula"),
    texto: str = Query(None, description="O que o usuário DIGITOU antes de escolher na lista "
                                         "— o sistema aprende texto → publicador"),
    rotulo: str = Query(None, description="Nome do que foi escolhido, para o aviso"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Editais com proposta ABERTA publicados pelo órgão, item a item, cada
    item classificado (do portfólio / medicamento fora das listas / outro).

    Consulta sob demanda — nada é gravado. Falha do PNCP vira HTTP 502 com a
    mensagem, nunca "0 editais" (silêncio da fonte)."""
    from services import busca_por_orgao
    ufs_lista = [u.strip().upper() for u in (ufs or "").split(",") if u.strip()] or None
    try:
        resultado = busca_por_orgao.buscar(backend.db, orgao, ufs=ufs_lista,
                                           ufs_permitidas=get_user_ufs(current_user))
        # Contador "N editais na última busca" ao lado do nome (Luiz, 15/10).
        # Só grava busca que COMPLETOU — erro do PNCP cai no except abaixo.
        busca_por_orgao.gravar_ultima_busca(backend.db, orgao, resultado)
        # Aprendizado (Luiz, 16/10/2026): o texto digitado passa a levar
        # direto ao publicador que ele escolheu na lista.
        if texto:
            busca_por_orgao.aprender(backend.db, texto, resultado["escopo"]["ufs"],
                                     orgao, rotulo or "")
        return resultado
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except busca_por_orgao.BuscaPorOrgaoErro as e:
        raise HTTPException(status_code=502, detail=erro_interno(e))
    except Exception as e:
        logger.exception("Erro em orgao_abertos")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


class VarrerRequest(BaseModel):
    #: Moléculas digitadas. Vazio = usar a origem escolhida em `fonte`.
    moleculas: list[str] | None = None
    #: digitada | contratos | prioritarios | reme
    fonte: str = "digitada"
    #: Vazio = todas as UFs que o usuário pode ver.
    ufs: list[str] | None = None
    categorias: list[str] = ["Edital", "Ata", "Contrato", "Empenho"]
    dias: int = 730
    incluir_vencedor: bool = True
    #: Confere a molécula item a item. Mais lento, bem menos ruído.
    estrito: bool = False
    #: Só o que ainda recebe proposta — o portal filtra, então é rápido mesmo
    #  com centenas de moléculas.
    apenas_abertos: bool = False
    #: Teto para listas vindas da ORIGEM (contratos/prioritários/REME).
    #  None/0 = SEM TETO, varre a origem inteira — decisão do Luiz em
    #  01/10/2026 (o teto de 400 deixava ~204 moléculas, R$ 12,3 bi, sempre
    #  de fora, entre elas Nusinersena e Pembrolizumabe). Moléculas DIGITADAS
    #  nunca são cortadas.
    limite_moleculas: int | None = None


@router.get("/status")
def status(current_user: dict = Depends(get_current_user)):
    with _lock:
        return dict(_estado)




def _pediu_cancelar() -> bool:
    """Lida pelo serviço entre um alvo e outro."""
    with _lock:
        return bool(_estado.get("cancelar"))



def _executar(req: VarrerRequest, ufs_permitidas):
    svc = _svc()
    from app.deps import get_backend as _gb
    backend = _gb()
    try:
        def progresso(msg, atual, total):
            with _lock:
                _estado.update({"mensagem": msg, "atual": atual, "total": total})

        r = svc.varrer(backend.db, moleculas=req.moleculas,
                       ufs=_ufs_do_pedido(req.ufs, ufs_permitidas),
                       categorias=tuple(req.categorias), dias=req.dias,
                       incluir_vencedor=req.incluir_vencedor,
                       estrito=req.estrito, fonte=req.fonte,
                       apenas_abertos=req.apenas_abertos,
                       limite_moleculas=req.limite_moleculas,
                       progresso=progresso,
                       cancelado=_pediu_cancelar)
        with _lock:
            _estado["resultado"] = r
            _estado["erro"] = r.get("erro", "") if not r.get("ok") else ""
            # CORRIGIDO em 13/11/2026: o serviço devolvia `abortado` e o motivo,
            # mas aqui ninguém lia — o `finally` escrevia "Concluída." e a tela
            # pintava de verde uma varredura que parou na 1ª de 189 moléculas.
            _estado["abortado"] = bool(r.get("abortado"))
            _estado["motivo_aborto"] = str(r.get("motivo_aborto") or "")
            if r.get("ok"):
                _estado["truncado"] = bool(r.get("truncado"))
                _estado["lista_truncada"] = bool(r.get("lista_truncada"))
                _estado["moleculas_cortadas"] = int(r.get("moleculas_cortadas") or 0)
                _estado["moleculas_pedidas"] = int(r.get("moleculas_pedidas") or 0)
    except Exception as e:
        logger.exception("Varredura de prospecção falhou")
        with _lock:
            _estado["erro"] = erro_interno(e)
    finally:
        with _lock:
            _estado["rodando"] = False
            # "Concluída" sem ressalva era a parte pior do defeito: o usuário
            # lia que terminou e concluía que não havia mais nada lá fora,
            # quando 204 moléculas sequer tinham sido consultadas.
            cortadas = int(_estado.get("moleculas_cortadas") or 0)
            res = _estado.get("resultado") or {}
            if _estado.get("abortado"):
                _estado["mensagem"] = (
                    f"ABORTADA — varreu {int(res.get('moleculas_varridas') or 0)} de "
                    f"{int(res.get('moleculas') or 0)} moléculas"
                    + (f" (parou em {res.get('parou_em')})" if res.get("parou_em") else "")
                    + f". {_estado.get('motivo_aborto') or ''}")
            elif _estado.get("erro"):
                _estado["mensagem"] = f"Falhou: {_estado['erro']}"
            elif cortadas:
                pedidas = int(_estado.get("moleculas_pedidas") or 0)
                _estado["mensagem"] = (
                    f"Concluída PARCIALMENTE — varreu {pedidas - cortadas} de {pedidas} "
                    f"moléculas. {cortadas} não foram consultadas (limite da varredura).")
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
    digitadas = [m for m in (req.moleculas or []) if str(m).strip()]
    if not digitadas and req.fonte == svc.FONTE_DIGITADA:
        raise HTTPException(
            status_code=400,
            detail="Informe um princípio ativo ou escolha uma origem (contratos, prioritários, REME).")
    ufs_permitidas = get_user_ufs(current_user)
    if _sem_uf_para_varrer(ufs_permitidas):
        # CORRIGIDO em 04/12/2026: a lista vazia virava varredura NACIONAL.
        raise HTTPException(
            status_code=403,
            detail="A busca no PNCP é por UF e o seu setor não tem UF. Os achados dos "
                   "seus clientes chegam pela coleta nacional automática.")
    with _lock:
        if _estado["rodando"]:
            raise HTTPException(status_code=409, detail="Já existe uma varredura em andamento.")
        _estado.update({"rodando": True, "iniciado_por": str((current_user or {}).get("username") or (current_user or {}).get("nome") or ""), "mensagem": "Montando busca…", "atual": 0,
                        "total": 0, "resultado": None, "erro": "", "cancelar": False,
                        "truncado": False, "abortado": False, "motivo_aborto": "",
                        # Zerados a cada rodada (13/11/2026): antes só eram
                        # gravados quando ok — uma rodada que falhava herdava o
                        # "Concluída PARCIALMENTE" da anterior.
                        "lista_truncada": False, "moleculas_cortadas": 0,
                        "moleculas_pedidas": 0})
    threading.Thread(target=_executar, args=(req, ufs_permitidas),
                     daemon=True).start()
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



@router.delete("/")
def limpar(
    principio_ativo: str = Query(None, description="Limpa só esta molécula"),
    uf: str = Query(None, description="Limpa só esta UF"),
    current_user: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """Apaga os achados de prospecção — tudo, ou só o recorte informado.

    CORRIGIDO em 04/12/2026: era aberto a qualquer usuário ("a tabela se
    reconstrói"), confiando no recorte de UF do consultor — e o consultor sem
    UF ([]) caía em `WHERE 1=1` e apagava a prospecção do país inteiro (com o
    `visto` e o `primeira_vez_em` de todos). Agora só admin/supervisor.
    """
    with _lock:
        if _estado["rodando"]:
            raise HTTPException(
                status_code=409,
                detail="Há uma varredura em andamento — cancele ou aguarde antes de limpar.")
    try:
        return _svc().limpar(backend.db, principio_ativo=principio_ativo, uf=uf,
                             ufs_permitidas=get_user_ufs(current_user))
    except Exception as e:
        logger.exception("Erro ao limpar prospecção")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


class LidosRequest(BaseModel):
    ids: list[int] | None = None


@router.post("/marcar_lidos")
def marcar_lidos(
    req: LidosRequest,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    # Isolamento (10/08/2026): consultor só marca os achados das suas UFs —
    # id de outra UF é ignorado silenciosamente.
    return {"ok": True, "marcados": _svc().marcar_lidos(
        backend.db, req.ids, ufs_permitidas=get_user_ufs(current_user),
        clientes_permitidos=_clientes(current_user))}


@router.get("/fontes")
def fontes(
    ufs: str = Query(None, description="UFs separadas por vírgula"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Quantas moléculas cada origem ofereceria — a tela mostra antes de varrer."""
    try:
        pedidas = [u.strip().upper() for u in (ufs or "").split(",") if u.strip()]
        permitidas = get_user_ufs(current_user)
        if _sem_uf_para_varrer(permitidas):
            # Sem UF não há varredura (ver `varrer`); contar o país inteiro
            # mostraria o volume dos outros setores.
            return {"contagens": {}, "ufs": []}
        efetivas = _ufs_do_pedido(pedidas, permitidas)
        return {"contagens": _svc().contar_moleculas(backend.db, efetivas),
                "ufs": efetivas}
    except Exception as e:
        logger.exception("Erro em fontes")
        return {"contagens": {}, "erro": erro_interno(e)}


@router.get("/ufs")
def ufs_disponiveis(current_user: dict = Depends(get_current_user),
                    backend=Depends(get_backend)):
    """UFs que o usuário pode varrer — alimenta o seletor múltiplo da tela."""
    permitidas = get_user_ufs(current_user)
    # CORRIGIDO em 04/12/2026: era `if permitidas:` — o consultor sem UF ([])
    # recebia todas as UFs com `restrito: False`.
    if permitidas is not None:
        return {"ufs": sorted(permitidas), "restrito": True}
    conn = backend.db.get_connection()
    try:
        ufs = [r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(uf_cliente)) u FROM contratos "
            "WHERE TRIM(COALESCE(uf_cliente,'')) <> '' ORDER BY u")]
    except Exception:
        ufs = []
    finally:
        conn.close()
    return {"ufs": ufs, "restrito": False}
