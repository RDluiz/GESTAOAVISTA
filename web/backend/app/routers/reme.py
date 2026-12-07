"""Endpoints da REME — responsabilidade de aquisição e vigilância de moléculas."""
import logging
import os
import shutil
import tempfile

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel

from app.deps import (get_backend, get_current_user, get_user_setor, get_user_ufs,
                      require_admin, require_admin_ou_supervisor)
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.mapa import get_consultor_clientes


def _clientes(current_user) -> list[str]:
    """Clientes exclusivos do consultor do TOKEN (vazio para admin/supervisor)
    — regra única de escopo (04/12/2026): o consultor sem UF vê os dele."""
    return get_consultor_clientes().get((get_user_setor(current_user) or "").upper(), [])

logger = logging.getLogger("oncoprod.reme")

router = APIRouter(prefix="/api/reme", tags=["reme"])


def _svc():
    from services import reme
    return reme


@router.get("/mapa")
def mapa_responsabilidade(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """{molécula: faixa} para o frontend colorir sem recalcular nada.

    Devolve também as apresentações das moléculas ambíguas, para o caso de o
    usuário querer entender por que uma linha ficou sem faixa.
    """
    try:
        mapa = _svc().mapa_classificacao(backend.db)
        return {"total": len(mapa), "mapa": mapa}
    except Exception as e:
        logger.exception("Erro em mapa_responsabilidade")
        return {"total": 0, "mapa": {}, "erro": erro_interno(e)}


@router.get("/itens")
def listar_itens(
    faixa: str = Query(None, description="1A | 1B | 2 | SES"),
    termo: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """A tabela da REME como foi importada."""
    try:
        df = _svc().carregar_tabela(backend.db)
        if df.empty:
            return {"total": 0, "itens": []}
        if faixa:
            df = df[df["aquisicao"].astype(str).str.upper() == faixa.upper()]
        if termo:
            # Mesma convenção do resto do sistema: "," separa termos
            # diferentes (OU); ";"/"+" junta como uma combinação (E) — todas
            # as palavras precisam aparecer na mesma DCB.
            from services.pncp_service import grupos_de_termos, bate_algum_grupo
            grupos = grupos_de_termos(termo)
            if grupos:
                df = df[df["dcb"].map(_svc()._norm).map(lambda d: bate_algum_grupo(d, grupos))]
        return {"total": len(df), "itens": df.fillna("").to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro em listar_itens")
        return {"total": 0, "itens": [], "erro": erro_interno(e)}


@router.get("/resumo")
def resumo_reme(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Quantas moléculas por faixa, e quantas já são nossas."""
    svc = _svc()
    try:
        df = svc.carregar_tabela(backend.db)
        if df.empty:
            return {"itens": 0, "moleculas": 0, "por_faixa": {}, "fonte": "",
                    "com_contrato": 0, "sem_contrato": 0}

        import pandas as pd
        conn = backend.db.get_connection()
        try:
            nossos = pd.read_sql_query(
                "SELECT DISTINCT principio_ativo FROM contratos", conn)
        finally:
            conn.close()
        temos = {svc.molecula_base(p) for p in nossos["principio_ativo"]} if not nossos.empty else set()
        moleculas = set(df["dcb_base"])

        com_faixa = df[df["aquisicao"].astype(str).str.strip() != ""]
        return {
            "itens": len(df),
            "moleculas": len(moleculas),
            "por_faixa": com_faixa.groupby("aquisicao").size().to_dict() if len(com_faixa) else {},
            "por_componente": (df[df["componente"].astype(str).str.strip() != ""]
                               .groupby("componente").size().sort_values(ascending=False)
                               .head(10).to_dict()) if "componente" in df.columns else {},
            "por_comprador": (df[df["comprador"].astype(str).str.strip() != ""]
                              .groupby("comprador").size().to_dict()) if "comprador" in df.columns else {},
            "fonte": df.iloc[0]["fonte"] if len(df) else "",
            "fontes": sorted({f for f in df["fonte"] if f}),
            "com_contrato": len(moleculas & temos),
            "sem_contrato": len(moleculas - temos),
        }
    except Exception as e:
        logger.exception("Erro em resumo_reme")
        return {"erro": erro_interno(e), "itens": 0, "moleculas": 0, "por_faixa": {}}


@router.post("/importar")
async def importar_reme(
    file: UploadFile = File(...),
    # Vazio de propósito: o nome sai do layout detectado no próprio PDF
    # (RENAME (MS) / REMEME (ES) / REME (PB)). Fixar um padrão aqui rotulava
    # qualquer lista importada como se fosse a da Paraíba.
    fonte: str = Query(None, description="Só para sobrescrever o nome detectado"),
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Importa (ou substitui) a REME a partir de um PDF."""
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Envie o PDF da REME.")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as fh:
            shutil.copyfileobj(file.file, fh)
            tmp = fh.name
        resultado = _svc().importar(backend.db, tmp, fonte=fonte)
        if not resultado.get("ok"):
            raise HTTPException(status_code=422, detail=resultado.get("erro", "Falha ao ler o PDF."))
        return resultado
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao importar REME")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except Exception:
                pass


# ── Vigilância ───────────────────────────────────────────────────────────────

class VigilanciaRequest(BaseModel):
    cnpj: str
    orgao: str = ""
    uf: str = ""
    ativo: bool = True
    observacao: str = ""


@router.get("/vigilancia")
def listar_vigilancia(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Órgãos onde as moléculas da REME são buscadas mesmo sem contrato."""
    try:
        svc = _svc()
        df = svc.listar_vigilancia(backend.db)
        ufs = get_user_ufs(current_user)
        if ufs is not None and not df.empty:
            df = df[df["uf"].astype(str).str.upper().isin(ufs)]
        orgaos = [] if df.empty else df.fillna("").to_dict(orient="records")

        # Quanto custaria a varredura desta lista.
        pares = svc.alvos_de_vigilancia(backend.db)
        return {"orgaos": orgaos, "consultas_estimadas": len(pares)}
    except Exception as e:
        logger.exception("Erro em listar_vigilancia")
        return {"orgaos": [], "consultas_estimadas": 0, "erro": erro_interno(e)}


@router.post("/vigilancia")
def salvar_vigilancia(
    req: VigilanciaRequest,
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    svc = _svc()
    if not svc.salvar_vigilancia(backend.db, req.cnpj, req.orgao, req.uf,
                                 req.ativo, req.observacao):
        raise HTTPException(status_code=400, detail="CNPJ inválido — informe os 14 dígitos.")
    return {"ok": True}


@router.delete("/vigilancia/{cnpj}")
def remover_vigilancia(
    cnpj: str,
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    _svc().remover_vigilancia(backend.db, cnpj)
    return {"ok": True}


# ═════════════════════════════════════════════════════════════════════════════
# Plano de Contratações Anual
# ═════════════════════════════════════════════════════════════════════════════

pca_router = APIRouter(prefix="/api/pca", tags=["pca"])


def _pca():
    from services import pca_service
    return pca_service


@pca_router.get("/resumo")
def resumo_pca(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    return _pca().resumo(backend.db, get_user_ufs(current_user), _clientes(current_user))


@pca_router.get("/")
def listar_pca(
    cnpj: str = Query(None),
    principio_ativo: str = Query(None),
    ano: int = Query(None),
    limite: int = Query(5000, ge=1, le=50000),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Itens planejados pelos órgãos — o que pretendem comprar."""
    try:
        df = _pca().carregar(backend.db, cnpj=cnpj, principio_ativo=principio_ativo,
                             ano=ano, ufs_permitidas=get_user_ufs(current_user),
                             limite=limite, clientes_permitidos=_clientes(current_user))
        if df.empty:
            return {"total": 0, "itens": []}
        return {"total": len(df), "itens": df.fillna("").to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro em listar_pca")
        return {"total": 0, "itens": [], "erro": erro_interno(e)}


class ImportarPcaRequest(BaseModel):
    cnpj: str | None = None
    ano: int | None = None
    #: Vazio = importa de todos os órgãos sob vigilância.
    todos_vigiados: bool = False
    apenas_de_interesse: bool = True


@pca_router.post("/importar")
def importar_pca(
    req: ImportarPcaRequest,
    current_user: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    """Baixa o PCA de um órgão (ou de todos os vigiados).

    Síncrono: são poucas requisições por órgão, e o usuário escolhe o alvo.
    CORRIGIDO em 04/12/2026: era aberto a qualquer usuário, com CNPJ livre —
    um consultor disparava consultas ao PNCP e gravava no banco o PCA de
    órgão de qualquer UF. Agora só admin/supervisor.
    """
    svc, pca = _svc(), _pca()
    if not pca.PNCP_DISPONIVEL:
        raise HTTPException(status_code=503, detail="Cliente PNCP indisponível.")

    alvos: list[dict] = []
    if req.todos_vigiados:
        df = svc.listar_vigilancia(backend.db)
        if not df.empty:
            df = df[df["ativo"] == 1]
            ufs = get_user_ufs(current_user)
            if ufs is not None:
                df = df[df["uf"].astype(str).str.upper().isin(ufs)]
            alvos = df.to_dict(orient="records")
    elif req.cnpj:
        alvos = [{"cnpj": req.cnpj, "orgao": "", "uf": ""}]

    if not alvos:
        raise HTTPException(
            status_code=400,
            detail="Informe um CNPJ ou cadastre órgãos na vigilância (aba REME).")

    total, erros = 0, []
    for a in alvos:
        try:
            r = pca.importar_orgao(
                backend.db, a["cnpj"], ano=req.ano,
                orgao=a.get("orgao", ""), uf=a.get("uf", ""),
                apenas_de_interesse=req.apenas_de_interesse)
            total += r.get("itens", 0)
        except Exception as e:
            erros.append(f"{a['cnpj']}: {erro_interno(e)}")

    return {"ok": True, "orgaos": len(alvos), "itens": total, "erros": erros[:10]}


@router.get("/vigilancia/alvos")
def alvos_vigilancia(
    apenas_sem_contrato: bool = Query(True),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Pares (CNPJ, molécula) que a vigilância produz — o que será varrido."""
    try:
        pares = _svc().alvos_de_vigilancia(
            backend.db, apenas_sem_contrato=apenas_sem_contrato)
        return {"total": len(pares), "pares": pares[:5000]}
    except Exception as e:
        logger.exception("Erro em alvos_vigilancia")
        return {"total": 0, "pares": [], "erro": erro_interno(e)}
