"""/api/mercado — aba Mercado: quem vende medicamentos à Saúde de cada estado.

A tela nunca chama as APIs dos estados: lê as tabelas dp_*. A busca é POR
DEMANDA (botões "Atualizar"); a rotina `dados_publicos` (app/rotinas.py) só
atualiza sozinha o que já está em uso e ficou mais de N dias parado.

- GET  /api/mercado/opcoes      listas para os filtros
- GET  /api/mercado/painel      resumo, série, fornecedores e moléculas
- GET  /api/mercado/compras     compras detalhadas, paginadas
- GET  /api/mercado/plano       plano de compras (PCA): o que os órgãos ainda vão comprar
- GET  /api/mercado/plano-cobertura  PCA × nossos contratos (tabela pré-agregada)
- GET  /api/mercado/plano-risco      contrato nosso que o plano COMPLETO não cita
- GET  /api/mercado/status      situação de cada estado e do plano; coleta em andamento
- POST /api/mercado/coletar     atualiza os estados pedidos (admin); sem período,
                                busca só o que falta; plano=true relê o plano também
- POST /api/mercado/coletar-plano  só o plano de compras (admin)
- GET  /api/mercado/licitacoes  vencedores e preços dos itens licitados pelo estado
- GET  /api/mercado/licitacoes/contrato  compras da molécula no estado, para o card do contrato
- POST /api/mercado/coletar-licitacoes  atualiza vencedores e preços (admin; PB e SE pelo portal do estado, demais UFs pelo Compras.gov.br)
- POST /api/mercado/reconstruir-cobertura  recalcula o cruzamento (admin)
- POST/DELETE /api/mercado/plano-item-correcao  correção manual do item planejado
                                (admin); reflete na cobertura/risco do plano afetado

Filtros comuns (query): uf=PB,CE · data_ini, data_fim (AAAA-MM-DD) ·
molecula=A,B · laboratorio · marca · fornecedor (nome ou raiz do CNPJ) ·
so_carteira=1 · mostrar_excluidos=1 · acao_judicial=1.
"""
import logging
import re
import threading
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.deps import get_backend, get_current_user, get_user_ufs, require_admin
from app.erro_seguro import erro_interno, mensagem_erro_segura

logger = logging.getLogger("oncoprod.mercado")

router = APIRouter(prefix="/api/mercado", tags=["mercado"])


#: UF que não existe: consultor sem nenhuma UF da região pedida não vê nada.
UF_NENHUMA = "ZZ"


def restringir_ufs(uf: str, permitidas, extras: tuple = ()) -> str:
    """UFs pedidas ∩ região de quem está logado (decisão do Luiz, 18/11/2026:
    a COLETA é nacional; a TELA mostra a região do consultor).

    permitidas=None (admin/supervisor) → devolve o pedido como veio. Pedido vazio
    (= "todas") vira a região inteira do consultor. `extras` entram sempre
    (ex.: "BR", o plano nacional do Ministério da Saúde)."""
    if permitidas is None:
        return uf
    regiao = {u.strip().upper() for u in permitidas if u and u.strip()} | set(extras)
    pedidas = [u.strip().upper() for u in str(uf or "").split(",") if u.strip()]
    lista = [u for u in pedidas if u in regiao] if pedidas else sorted(regiao)
    return ",".join(lista) or UF_NENHUMA


def _uf(uf, current_user, extras: tuple = ()) -> str:
    return restringir_ufs(uf, get_user_ufs(current_user), extras)


def _filtros(uf, data_ini, data_fim, molecula, laboratorio, marca, fornecedor, so_carteira) -> dict:
    return {"uf": uf, "data_ini": data_ini, "data_fim": data_fim, "molecula": molecula,
            "laboratorio": laboratorio, "marca": marca, "fornecedor": fornecedor, "so_carteira": so_carteira}


@router.get("/opcoes")
async def opcoes(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    from services.dados_publicos import consultas
    try:
        return await run_in_threadpool(consultas.opcoes, backend.db)
    except Exception as e:
        logger.exception("Erro em /mercado/opcoes")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/painel")
async def painel(
    uf: str = Query("PB"), data_ini: str = Query(""), data_fim: str = Query(""),
    molecula: str = Query(""), laboratorio: str = Query(""), marca: str = Query(""),
    fornecedor: str = Query(""), so_carteira: bool = Query(False),
    limite: int = Query(30, ge=5, le=200),
    resumo_apenas: bool = Query(False),
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    from services.dados_publicos import consultas
    f = _filtros(_uf(uf, current_user), data_ini, data_fim, molecula, laboratorio, marca, fornecedor, so_carteira)
    try:
        return await run_in_threadpool(consultas.painel, backend.db, f, limite, resumo_apenas)
    except Exception as e:
        logger.exception("Erro em /mercado/painel")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/compras")
async def compras(
    uf: str = Query("PB"), data_ini: str = Query(""), data_fim: str = Query(""),
    molecula: str = Query(""), laboratorio: str = Query(""), marca: str = Query(""),
    fornecedor: str = Query(""), so_carteira: bool = Query(False),
    pagina: int = Query(1, ge=1), por_pagina: int = Query(50, ge=10, le=500),
    busca: str = Query("", max_length=200),  # 23/11/2026: busca livre só da lista (molécula, empresa, marca, descrição)
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    from services.dados_publicos import consultas
    f = _filtros(_uf(uf, current_user), data_ini, data_fim, molecula, laboratorio, marca, fornecedor, so_carteira)
    try:
        return await run_in_threadpool(consultas.compras, backend.db, f, pagina, por_pagina, busca)
    except Exception as e:
        logger.exception("Erro em /mercado/compras")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/plano")
async def plano(
    uf: str = Query(""), ano: str = Query(""), data_ini: str = Query(""), data_fim: str = Query(""),
    molecula: str = Query(""), laboratorio: str = Query(""), busca: str = Query(""),
    so_carteira: bool = Query(False), mostrar_excluidos: bool = Query(False),
    acao_judicial: bool = Query(False), grupo: str = Query(""),
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    from services.dados_publicos import consultas
    f = {"uf": _uf(uf, current_user, ("BR",)), "ano": ano, "data_ini": data_ini, "data_fim": data_fim,
         "molecula": molecula, "laboratorio": laboratorio, "busca": busca, "so_carteira": so_carteira,
         "mostrar_excluidos": mostrar_excluidos, "acao_judicial": acao_judicial,
         "grupo": grupo}
    try:
        return await run_in_threadpool(consultas.plano, backend.db, f)
    except Exception as e:
        logger.exception("Erro em /mercado/plano")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/plano-cobertura")
async def plano_cobertura(
    uf: str = Query(""), ano: str = Query(""), molecula: str = Query(""),
    laboratorio: str = Query(""), modalidade: str = Query(""), status: str = Query(""),
    motivo: str = Query(""), so_com_contrato: bool = Query(False), busca: str = Query(""),
    data_ini: str = Query(""), data_fim: str = Query(""),
    pagina: int = Query(1, ge=1), por_pagina: int = Query(50, ge=10, le=500),
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    from services.dados_publicos import cruzamento
    f = {"uf": _uf(uf, current_user, ("BR",)), "ano": ano, "molecula": molecula, "laboratorio": laboratorio,
         "modalidade": modalidade, "status": status, "motivo": motivo,
         "so_com_contrato": so_com_contrato, "busca": busca,
         "data_ini": data_ini, "data_fim": data_fim, "pagina": pagina, "por_pagina": por_pagina}
    try:
        res = await run_in_threadpool(cruzamento.consultar_cobertura, backend.db, f)
    except Exception as e:
        logger.exception("Erro em /mercado/plano-cobertura")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    # Último vencedor e preço da licitação do estado para a mesma molécula.
    # Opcional: se falhar, as linhas voltam como vieram.
    from services.dados_publicos import licitacoes
    res["linhas"] = await run_in_threadpool(licitacoes.anexar_vencedores, backend.db, res.get("linhas") or [])
    return res


@router.get("/plano-risco")
async def plano_risco(
    uf: str = Query(""), ano: str = Query(""), molecula: str = Query(""),
    laboratorio: str = Query(""), modalidade: str = Query(""), status_risco: str = Query(""),
    pagina: int = Query(1, ge=1), por_pagina: int = Query(50, ge=10, le=500),
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    from services.dados_publicos import cruzamento
    f = {"uf": _uf(uf, current_user, ("BR",)), "ano": ano, "molecula": molecula, "laboratorio": laboratorio,
         "modalidade": modalidade, "status_risco": status_risco,
         "pagina": pagina, "por_pagina": por_pagina}
    try:
        return await run_in_threadpool(cruzamento.consultar_risco, backend.db, f)
    except Exception as e:
        logger.exception("Erro em /mercado/plano-risco")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.post("/reconstruir-cobertura")
def reconstruir_cobertura(_admin: dict = Depends(require_admin), backend=Depends(get_backend)):
    """Recalcula o cruzamento PCA × contratos (operação de escrita)."""
    from services.dados_publicos import cruzamento
    try:
        return cruzamento.reconstruir(backend.db)
    except Exception as e:
        logger.exception("Erro em /mercado/reconstruir-cobertura")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ── correção manual do item planejado (Ponto 7) ─────────────────────────
#
# A correção grava em `dp_pca_correcao` e dispara, em segundo plano, a
# reclassificação e a reconstrução SÓ desse plano (cnpj+ano), com a trava de
# escrita. A tela acompanha por /status (plano_recalculo).

_RECALC: dict = {}
_RECALC_LOCK = threading.Lock()


def _estado_recalculo() -> dict:
    with _RECALC_LOCK:
        return {f"{k[0]}|{k[1]}": dict(v) for k, v in _RECALC.items()}


def _agendar_recalculo(backend, cnpj: str, ano: int) -> bool:
    chave = (cnpj, ano)
    with _RECALC_LOCK:
        st = _RECALC.get(chave) or {}
        if st.get("rodando"):
            st["pendente"] = True      # a próxima rodada pega a correção nova
            return True
        _RECALC[chave] = {"rodando": True, "pendente": False, "erro": "",
                          "inicio": datetime.now().isoformat(timespec="seconds")}
    threading.Thread(target=_recalcular_plano, args=(backend, cnpj, ano), daemon=True).start()
    return True


def _recalcular_plano(backend, cnpj: str, ano: int) -> None:
    from app import trava_rotina
    from services.dados_publicos import cruzamento, repositorio
    chave = (cnpj, ano)
    if not trava_rotina.reivindicar(backend.db, "reconstruir_cobertura_plano", 900,
                                    origem=f"correcao:{cnpj}:{ano}"):
        with _RECALC_LOCK:
            _RECALC[chave] = {"rodando": False, "pendente": False,
                              "erro": "outra reconstrução em andamento",
                              "fim": datetime.now().isoformat(timespec="seconds")}
        return
    try:
        while True:
            with backend.db._write_lock:
                cat = repositorio.carregar_catalogo(backend.db)
                repositorio.reclassificar_pca(backend.db, cat, cnpj=cnpj, ano=ano)
                cruzamento.reconstruir(backend.db, anos=[ano], somente_cnpj=cnpj)
            with _RECALC_LOCK:
                st = _RECALC.get(chave) or {}
                if st.get("pendente"):
                    st["pendente"] = False
                    continue
                _RECALC[chave] = {"rodando": False, "pendente": False, "erro": "",
                                  "fim": datetime.now().isoformat(timespec="seconds")}
                break
    except Exception as e:  # noqa: BLE001
        logger.exception("Recálculo do plano %s/%s falhou", cnpj, ano)
        with _RECALC_LOCK:
            _RECALC[chave] = {"rodando": False, "pendente": False, "erro": erro_interno(e)[:300],
                              "fim": datetime.now().isoformat(timespec="seconds")}
    finally:
        trava_rotina.liberar(backend.db, "reconstruir_cobertura_plano")


class CorrecaoItem(BaseModel):
    cnpj: str
    ano: int
    sequencial: int
    numero_item: int
    grupo: str = ""          # medicamento | nao_medicamento
    molecula: str = ""
    motivo: str = ""


@router.post("/plano-item-correcao")
def corrigir_plano_item(pedido: CorrecaoItem, _admin: dict = Depends(require_admin),
                        backend=Depends(get_backend)):
    from services.dados_publicos import repositorio
    if pedido.grupo not in ("medicamento", "nao_medicamento"):
        raise HTTPException(status_code=422,
                            detail="grupo deve ser 'medicamento' ou 'nao_medicamento'.")
    if not re.fullmatch(r"\d{14}", pedido.cnpj or ""):
        raise HTTPException(status_code=422, detail="CNPJ inválido.")
    try:
        repositorio.gravar_correcao(
            backend.db, pedido.cnpj, pedido.ano, pedido.sequencial, pedido.numero_item,
            pedido.grupo, molecula=pedido.molecula, motivo=pedido.motivo,
            usuario=str(_admin.get("username") or ""))
    except Exception as e:
        logger.exception("Erro ao gravar correção do item")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    return {"ok": True, "recalculando": _agendar_recalculo(backend, pedido.cnpj, pedido.ano)}


@router.delete("/plano-item-correcao")
def apagar_plano_item_correcao(cnpj: str = Query(...), ano: int = Query(...),
                               sequencial: int = Query(...), numero_item: int = Query(...),
                               _admin: dict = Depends(require_admin),
                               backend=Depends(get_backend)):
    from services.dados_publicos import repositorio
    try:
        repositorio.apagar_correcao(backend.db, cnpj, ano, sequencial, numero_item)
    except Exception as e:
        logger.exception("Erro ao apagar correção do item")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    return {"ok": True, "recalculando": _agendar_recalculo(backend, cnpj, ano)}


@router.get("/status")
def status(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    from services.dados_publicos import coleta, cruzamento, licitacoes, repositorio
    try:
        return {"coleta": coleta.estado(), "busca_molecula": coleta.estado_busca(),
                "meses": repositorio.coletas(backend.db),
                "ufs": coleta.ufs_ativas(), "cobertura": cruzamento.meta(backend.db),
                "plano_recalculo": _estado_recalculo(),
                "licitacoes": licitacoes.situacao(backend.db),
                **coleta.situacao(backend.db)}
    except Exception as e:
        logger.exception("Erro em /mercado/status")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


class PedidoColeta(BaseModel):
    ufs: list[str] = []
    desde: str = ""     # AAAA-MM
    ate: str = ""       # AAAA-MM
    plano: bool = False  # também relê o plano de compras


_MES = re.compile(r"^20\d\d-(0[1-9]|1[0-2])$")


@router.post("/coletar")
def coletar(pedido: PedidoColeta, _admin: dict = Depends(require_admin), backend=Depends(get_backend)):
    from services.dados_publicos import coleta
    desde, ate = pedido.desde or None, pedido.ate or None
    if desde or ate:
        hoje = date.today()
        desde = desde or coleta.INICIO_PADRAO
        ate = ate or f"{hoje.year:04d}-{hoje.month:02d}"
        if not _MES.match(desde) or not _MES.match(ate) or desde > ate:
            raise HTTPException(status_code=422, detail="Período inválido: use AAAA-MM, com 'desde' antes de 'até'.")
    ufs = [u.upper() for u in pedido.ufs if u.upper() in coleta.ufs_ativas()]
    if not ufs and not pedido.plano:
        raise HTTPException(status_code=422, detail="Escolha ao menos um estado ou o plano de compras.")
    if not coleta.coletar_em_segundo_plano(backend.db, ufs, desde, ate, plano=pedido.plano):
        return {"iniciada": False, "mensagem": "Já há uma coleta em andamento."}
    return {"iniciada": True, "ufs": ufs, "desde": desde, "ate": ate, "plano": pedido.plano}


@router.post("/coletar-plano")
def coletar_plano(_admin: dict = Depends(require_admin), backend=Depends(get_backend)):
    from services.dados_publicos import coleta
    if not coleta.coletar_em_segundo_plano(backend.db, [], plano=True):
        return {"iniciada": False, "mensagem": "Já há uma coleta em andamento."}
    return {"iniciada": True, "orgaos": [o["sigla"] for o in coleta.orgaos_pca()]}


# ── vencedores e preços (itens licitados pelos estados) ─────────────────

@router.get("/licitacoes/contrato")
async def licitacoes_do_contrato(
    uf: str = Query(...), principio_ativo: str = Query(...), cnpj: str = Query(""), orgao: str = Query(""),
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    """Para o card do contrato (aba Contratos): compras da molécula no estado
    desde 2025 — do mesmo cliente e de outros compradores — com vencedor,
    marca e preço. Dado público; a mesma regra de "mesmo cliente" do olho."""
    from services.dados_publicos import contratos_mercado
    try:
        uf_ok = _uf(uf, current_user)
        if uf_ok == UF_NENHUMA or "," in uf_ok:
            return {"cliente": [], "outros": [], "molecula_chave": "", "total_estado": 0}
        return await run_in_threadpool(contratos_mercado.mercado_do_estado, backend.db, uf_ok, principio_ativo,
                                       cnpj, orgao)
    except Exception as e:
        logger.exception("Erro em /mercado/licitacoes/contrato")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/estoque-rs")
async def estoque_rs(
    principio_ativo: str = Query(...),
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    """Situação do estoque da SES-RS nos municípios para a molécula (18/11/2026).
    Só para quem vê o RS (regra: coleta nacional, tela pela região)."""
    from services.dados_publicos import contratos_mercado, rs_saude
    if _uf("RS", current_user) == UF_NENHUMA:
        return {"oculto": True, "situacoes": []}
    chave = contratos_mercado.chave_do_principio(principio_ativo)
    if not chave:
        return {"molecula_chave": "", "situacoes": []}
    try:
        return await run_in_threadpool(rs_saude.resumo_estoque, backend.db, chave)
    except Exception as e:
        logger.exception("Erro em /mercado/estoque-rs")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/licitacoes")
async def licitacoes_itens(
    uf: str = Query(""), data_ini: str = Query(""), data_fim: str = Query(""),
    molecula: str = Query(""), fornecedor: str = Query(""), orgao: str = Query(""),
    busca: str = Query(""), relacao: str = Query(""), so_carteira: bool = Query(True), esfera: str = Query(""),
    pagina: int = Query(1, ge=1), por_pagina: int = Query(50, ge=10, le=500),
    current_user: dict = Depends(get_current_user), backend=Depends(get_backend),
):
    """Quem venceu cada item de medicamento licitado pelo estado, a que preço,
    e a relação com os nossos contratos (nosso / concorrente onde temos
    contrato / oportunidade sem contrato nosso / fora da carteira)."""
    from services.dados_publicos import licitacoes
    f = {"uf": _uf(uf, current_user), "data_ini": data_ini, "data_fim": data_fim, "molecula": molecula,
         "fornecedor": fornecedor, "orgao": orgao, "busca": busca, "relacao": relacao,
         "so_carteira": so_carteira, "esfera": esfera}
    try:
        return await run_in_threadpool(licitacoes.listar, backend.db, f, pagina, por_pagina)
    except Exception as e:
        logger.exception("Erro em /mercado/licitacoes")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


class PedidoLicitacoes(BaseModel):
    ufs: list[str] = []


@router.post("/coletar-licitacoes")
def coletar_licitacoes(pedido: PedidoLicitacoes, _admin: dict = Depends(require_admin),
                       backend=Depends(get_backend)):
    """Só por clique. Lê da fonte do estado todos os itens licitados de 2025
    em diante e grava os de medicamento."""
    from services.dados_publicos import coleta, licitacoes
    ufs = [u.upper() for u in pedido.ufs if u.upper() in licitacoes.FONTES]
    if not ufs:
        raise HTTPException(status_code=422, detail="Estado sem leitor de vencedores e preços (UF desconhecida).")
    if not coleta.coletar_licitacoes_em_segundo_plano(backend.db, ufs):
        return {"iniciada": False, "mensagem": "Já há uma coleta em andamento."}
    return {"iniciada": True, "ufs": ufs}
