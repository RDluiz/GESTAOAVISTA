"""
/api/kpi — planilha diária "KPI DE PROCESSOS DIÁRIO" (fase 1: importação).

- GET  /api/kpi/status            última carga, totais e checklist por status
- GET  /api/kpi/cargas            histórico das cargas
- POST /api/kpi/importar          upload manual do .xlsx (admin)
- POST /api/kpi/importar_outlook  busca o e-mail do dia no Outlook (admin, SSE)
- GET  /api/kpi/ligacao           resumo da ligação checklist ↔ contrato ↔ venda (fase 2)
- GET  /api/kpi/funil             funil checklist → cotado → ganho → vendeu
- POST /api/kpi/religar           refaz a ligação agora (admin)
- GET  /api/kpi/painel            aba Visão geral (cards, funil, modalidades, avisos)
- GET  /api/kpi/dispensas         aba Dispensas (funil por UF + DL ganha sem venda)
- POST /api/kpi/motivo            registra o motivo de uma DL ganha sem venda
- DELETE /api/kpi/motivo/{chave}  apaga o motivo
- GET  /api/kpi/nao_captados      aba Não captados (PNCP × checklist)
- POST /api/kpi/nao_captados/decisao   "já captado" / "não é nosso" / desfazer
- GET  /api/kpi/saldo_a_vencer    aba Saldo a vencer
- GET  /api/kpi/opcoes            valores dos seletores (consultores, regionais, UFs, clientes)
- GET  /api/kpi/produtos_molecula de-para produto comercial → molécula (pendentes, automáticos, manuais)
- POST /api/kpi/produto_molecula  grava/desfaz o de-para manual e refaz os não captados
- GET  /api/kpi/dl_andamento      andamento das dispensas no PNCP (aviso, resultado, contrato)
- POST /api/kpi/dl_andamento/conferir  confere a publicação pelo nº do processo no PNCP
- GET  /api/kpi/mudancas          o que mudou numa carga (entrou, saiu, voltou, de → para)
- GET  /api/kpi/mudancas/cargas   cargas com histórico
- GET  /api/kpi/mudancas/item     linha do tempo de um item (só mudanças; mantida por compatibilidade)
- GET  /api/kpi/linha_do_tempo    linha do tempo completa: checklist + proposta + contrato, de qualquer aba
- GET  /api/kpi/qualidade         relatório de qualidade dos dados da planilha

Setor: toda leitura passa pelas UFs do usuário (`get_user_ufs`). O filtro de
REGIONAL (rótulo da planilha, ex. "NE - LUIZ") vale direto para o que vem do
checklist; para contratos e PNCP, que não têm a regional da planilha, vira as
UFs em que aquela regional tem a maioria dos itens do checklist.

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

from app.deps import (get_backend, get_current_user, get_user_ufs, clientes_proprios, require_admin,
                      require_admin_ou_supervisor)
from app.erro_seguro import erro_interno
from app.upload_seguro import salvar_upload
from pydantic import BaseModel

from services import kpi_ligacao as L
from services import kpi_nao_captados as NC
from services import kpi_produtos as KP
from services import kpi_dl_andamento as DLA
from services import kpi_mudancas as MUD
from services import kpi_linha_tempo as LT
from services import kpi_dashboard as DASH
from services import kpi_qualidade as QL
from services import kpi_painel as P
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
    caminho = salvar_upload(file, ".xlsx")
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
            fila.put(("erro", erro_interno(e)))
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
def kpi_funil(de: str = Query("2025-01-01"), ate: str | None = Query(None),
              grupo: str | None = Query(None, description="Dispensa, Pregão, Bloqueio judicial, Adesão de ata, Outras"),
              por: str | None = Query("regional", pattern="^(regional|uf|grupo|modalidade|status_checklist)$"),
              current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    ate = _ate(ate)
    v = _vinculos(backend.db)
    if v.empty:
        return {"de": de, "ate": ate, "grupo": grupo, "total": None, "linhas": []}
    v, _ufs = _escopo_funil(current_user, v)
    return L.funil(v, de=de, ate=ate, grupo=grupo, por=por, ufs=_ufs)


@router.post("/religar")
async def kpi_religar(current_user: dict = Depends(require_admin), backend=Depends(get_backend)):
    return await run_in_threadpool(L.recalcular, backend.db)


# ── Fase 3/4: abas do painel ────────────────────────────────────────────────
#
# FILTROS (26/10/2026, pedido do Luiz: "consultores, UFs, clientes — preciso
# para ter controle"). Toda aba aceita os mesmos parâmetros:
#
#   consultor  nome do cadastro de consultores. Mesma regra do resto do sistema
#              (`app.filtros.aplicar_filtro_consultor`): UFs do consultor,
#              menos clientes exclusivos de outro consultor, mais os clientes
#              exclusivos dele. Cliente = nome do cliente no checklist, órgão
#              no contrato e no PNCP.
#   regional   rótulo da planilha ("NE - LUIZ"). Direto no que vem do checklist;
#              em contratos e PNCP vira as UFs em que a regional tem a maioria
#              dos itens.
#   ufs        lista separada por vírgula ("PB,CE").
#   clientes   CNPJs ("00394544000851,07954571000104") — o filtro de cliente
#              que funciona nas três fontes: CNPJ no checklist e nos contratos;
#              no PNCP, CNPJ ou vínculo aprovado (orgao_vinculos), porque quem
#              publica nem sempre é quem compra.
#   cliente    parte do nome, sem acento/caixa ("paraiba", "ebserh").
#   produto    marca e/ou molécula ("keytruda", "pembrolizumabe"). Casa pelo
#              nome comercial (checklist, proposta, contrato) OU pela molécula;
#              a marca digitada vira a(s) molécula(s) dos itens que a têm, e é
#              assim que chega ao PNCP, que só tem molécula. O aviso de títulos
#              (por cliente) não usa este filtro.
#   de / ate   período de ABERTURA do checklist (funil e DL sem venda).
#
# O setor do usuário (`get_user_ufs`) é aplicado SEMPRE e antes de tudo:
# filtro de tela só estreita, nunca alarga.

from app.filtros import aplicar_filtro_consultor  # noqa: E402
from app.mapa import get_consultor_clientes, get_mapa_consultores  # noqa: E402
from app.utils.normalize import norm, norm_series  # noqa: E402
import pandas as pd  # noqa: E402

#: Folga para o item virar nota: o funil só olha aberturas até hoje − 90 dias
#: (o estudo de 23/10/2026 usou jul/26 pelo mesmo motivo).
FOLGA_FATURAR_DIAS = 90


def _ate(ate):
    from datetime import timedelta
    return ate or (date.today() - timedelta(days=FOLGA_FATURAR_DIAS)).isoformat()


def _ufs_da_regional(v, regional):
    """UFs em que `regional` tem a maioria dos itens do checklist."""
    if not regional or v.empty:
        return None
    dom = (v.groupby(["uf", "regional"]).size().reset_index(name="n")
             .sort_values("n", ascending=False).drop_duplicates("uf"))
    return sorted(dom.loc[dom.regional.astype(str).str.upper() == regional.upper(), "uf"].astype(str))


def _lista(txt):
    return [x.strip().upper() for x in str(txt or "").split(",") if x.strip()] or None


def _dig(x) -> str:
    return "".join(ch for ch in str(x or "") if ch.isdigit())


def _vinculos_orgao(db):
    """Vínculos APROVADOS cliente → publicador (ver memória "cegueira do CNPJ
    publicador"): {cnpj_cliente: {"cnpjs": {...}, "uasgs": {(ancora, uasg), ...}}}."""
    out: dict[str, dict] = {}
    conn = db.get_connection()
    try:
        try:
            linhas = conn.execute("""SELECT cnpj_alvo, tipo, valor, ancora_cnpj FROM orgao_vinculos
                                     WHERE status='aprovado' AND ativo=1""").fetchall()
        except Exception:  # noqa: BLE001 — banco sem a tabela
            linhas = []
    finally:
        conn.close()
    for alvo, tipo, valor, ancora in linhas:
        d = out.setdefault(_dig(alvo), {"cnpjs": set(), "uasgs": set()})
        if tipo == "cnpj":
            d["cnpjs"].add(_dig(valor))
        elif tipo == "uasg":
            d["uasgs"].add((_dig(ancora), _dig(valor).lstrip("0")))
    return out


def _cnpjs_por_nome(db, v) -> dict:
    """nome normalizado → CNPJs, do checklist e dos contratos. Serve para levar
    os clientes exclusivos de um consultor (cadastrados por NOME) ao CNPJ — e daí
    ao PNCP, onde o órgão publica com outro nome."""
    mapa: dict[str, set] = {}
    if not v.empty and "cnpj" in v.columns:
        for nome, cn in v[["cliente", "cnpj"]].drop_duplicates().itertuples(index=False):
            if _dig(cn):
                mapa.setdefault(norm(nome), set()).add(_dig(cn))
    conn = db.get_connection()
    try:
        try:
            for nome, cn in conn.execute("SELECT DISTINCT orgao, cnpj FROM contratos"):
                if _dig(cn):
                    mapa.setdefault(norm(nome), set()).add(_dig(cn))
        except Exception:  # noqa: BLE001
            pass
    finally:
        conn.close()
    return mapa


def _casa_clientes(df, col_cnpj, col_uasg, cnpjs: set, vinculos: dict):
    """Máscara: a linha é de um dos `cnpjs` — pelo próprio CNPJ ou por um
    vínculo aprovado (CNPJ publicador, ou UASG + CNPJ âncora)."""
    if not cnpjs or col_cnpj is None or col_cnpj not in df.columns:
        return pd.Series(False, index=df.index)
    cn = df[col_cnpj].map(_dig)
    pub_cnpjs, pares, uasgs_soltas = set(cnpjs), set(), set()
    for c in cnpjs:
        vv = vinculos.get(c)
        if vv:
            pub_cnpjs |= vv["cnpjs"]
            for anc, u in vv["uasgs"]:
                (pares.add((anc, u)) if anc else uasgs_soltas.add(u))
    m = cn.isin(pub_cnpjs)
    if (pares or uasgs_soltas) and col_uasg and col_uasg in df.columns:
        ua = df[col_uasg].map(lambda x: _dig(x).lstrip("0"))
        m = m | ua.isin(uasgs_soltas) | pd.Series([(a, b) in pares for a, b in zip(cn, ua)], index=df.index)
    return m


def _mols(txt) -> set:
    return {m.strip() for m in str(txt or "").split(",") if m.strip()}


def _moleculas_do_termo(v, termo: str) -> set:
    """Moléculas (base) que o termo indica: as dos itens cujo nome comercial OU
    molécula contém o termo. "keytruda" → {PEMBROLIZUMABE}."""
    if v.empty or "moleculas" not in v.columns:
        return set()
    q = norm(termo)
    hit = v[norm_series(v.produto.fillna("")).str.contains(q, regex=False) |
            norm_series(v.moleculas.fillna("")).str.contains(q, regex=False)]
    out = set()
    for m in hit.moleculas.dropna().unique():
        out |= _mols(m)
    return out


def _escopo_funil(current_user, v):
    """Fase 5 (09/12/2026): (v, ufs) para L.funil. Consultor SEM UF: v só com os
    clientes dele e ufs=None (o recorte por UF zeraria tudo). Os demais: como antes."""
    proprios = clientes_proprios(current_user)
    if proprios is not None:
        from app.filtros import filtrar_so_clientes
        return filtrar_so_clientes(v, proprios, "cliente"), None
    return v, get_user_ufs(current_user)


def _filtro(current_user, v, regional=None, consultor=None, ufs=None, cliente=None, clientes=None, db=None,
            produto=None):
    """Monta `filtrar(df, col_uf, col_cliente, col_reg, col_cnpj, col_uasg)`.

    `clientes` = CNPJs (lista "a,b") — o filtro de cliente que funciona nas três
    fontes: checklist e contratos pelo CNPJ; PNCP pelo CNPJ ou pelo vínculo
    aprovado (caso da ROBERTA: o DLOG compra, o Ministério publica pela UASG
    250005). `cliente` (texto) continua valendo como "nome contém".
    """
    ufs_user = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor sem UF → só os clientes dele
    if proprios is not None:
        ufs_user = None
    ufs_sel = _lista(ufs)
    ufs_reg = _ufs_da_regional(v, regional)
    consultor = (consultor or "").strip().upper()
    if consultor == "TODOS":
        consultor = ""
    alvo_cli = norm(cliente) if cliente and str(cliente).strip() else ""
    cnpjs_sel = {_dig(c) for c in str(clientes or "").split(",") if _dig(c)}
    precisa_cnpj = bool(cnpjs_sel) or bool(consultor)
    vinculos = _vinculos_orgao(db) if (db is not None and precisa_cnpj) else {}
    # Clientes exclusivos (por nome no cadastro) → CNPJ
    cnpjs_cons, cnpjs_outros = set(), set()
    if consultor and db is not None:
        excl = get_consultor_clientes()
        if any(excl.values()):
            por_nome = _cnpjs_por_nome(db, v)
            for nome_cons, lst in excl.items():
                alvo = set().union(*[por_nome.get(norm(x), set()) for x in lst]) if lst else set()
                (cnpjs_cons.update(alvo) if nome_cons.upper() == consultor else cnpjs_outros.update(alvo))
            cnpjs_outros -= cnpjs_cons

    termo_prod = norm(produto) if produto and str(produto).strip() else ""
    mols_prod = _moleculas_do_termo(v, produto) if termo_prod else set()

    def filtrar(df, col_uf, col_cliente, col_reg=None, col_cnpj=None, col_uasg=None,
                col_produto=None, col_mol=None):
        if df is None or df.empty:
            return df
        if termo_prod:
            tem_p = bool(col_produto and col_produto in df.columns)
            tem_m = bool(col_mol and col_mol in df.columns)
            if tem_p or tem_m:
                m = pd.Series(False, index=df.index)
                if tem_p:
                    m |= norm_series(df[col_produto].fillna("")).str.contains(termo_prod, regex=False)
                if tem_m:
                    m |= df[col_mol].map(lambda x: bool(_mols(x) & mols_prod) or termo_prod in norm(x))
                df = df[m]
                if df.empty:
                    return df
        if proprios is not None:
            from app.filtros import filtrar_so_clientes
            df = filtrar_so_clientes(df, proprios, col_cliente)
            if df.empty:
                return df
        uf = df[col_uf].astype(str).str.upper().str.strip()
        if ufs_user is not None:
            df, uf = df[uf.isin(set(ufs_user))], uf[uf.isin(set(ufs_user))]
        if consultor:
            pelo_nome = aplicar_filtro_consultor(df, consultor, col_uf=col_uf, col_cliente=col_cliente)
            if col_cnpj and (cnpjs_cons or cnpjs_outros):
                # Mesma regra, também pelo CNPJ: o cliente exclusivo entra em
                # qualquer UF; o de outro consultor sai, mesmo com outro nome.
                m_cons = _casa_clientes(df, col_cnpj, col_uasg, cnpjs_cons, vinculos)
                m_out = _casa_clientes(df, col_cnpj, col_uasg, cnpjs_outros, vinculos)
                keep = (df.index.isin(pelo_nome.index) & ~(m_out & ~m_cons)) | m_cons
                df = df[keep]
            else:
                df = pelo_nome
            uf = df[col_uf].astype(str).str.upper().str.strip()
        if regional:
            if col_reg and col_reg in df.columns:
                m = df[col_reg].astype(str).str.upper() == regional.upper()
            else:
                m = uf.isin(set(ufs_reg or []))
            df, uf = df[m], uf[m]
        if ufs_sel:
            df = df[uf.isin(set(ufs_sel))]
        if cnpjs_sel:
            if not col_cnpj or col_cnpj not in df.columns:
                return df.iloc[:0]   # sem como identificar o cliente: fail-closed
            df = df[_casa_clientes(df, col_cnpj, col_uasg, cnpjs_sel, vinculos)]
        if alvo_cli and not df.empty:
            df = df[norm_series(df[col_cliente]).str.contains(alvo_cli, regex=False)]
        return df

    filtrar.descricao = {"consultor": consultor or None, "regional": regional or None,
                         "ufs": ufs_sel, "cliente": cliente or None, "clientes": sorted(cnpjs_sel) or None,
                         "produto": produto or None, "moleculas_do_produto": sorted(mols_prod) or None,
                         "ufs_da_regional": ufs_reg, "setor_do_usuario": ufs_user}
    return filtrar


def _nc(db):
    NC.recalcular_se_velho(db)
    return db


@router.get("/opcoes")
def kpi_opcoes(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """Valores para os seletores da barra de filtros (já no setor do usuário)."""
    v = _vinculos(backend.db)
    if v.empty:
        return {"consultores": [], "regionais": [], "ufs": [], "clientes": [], "produtos": []}
    f = _filtro(current_user, v, db=backend.db)
    vv = f(v, "uf", "cliente", "regional", col_cnpj="cnpj")
    mapa = get_mapa_consultores()
    clientes_exclusivos = get_consultor_clientes()
    ufs_vis = set(vv.uf.dropna().astype(str).str.upper())
    consultores = [{"nome": n, "ufs": sorted(u), "clientes_exclusivos": len(clientes_exclusivos.get(n, []))}
                   for n, u in sorted(mapa.items())
                   if (set(u) & ufs_vis) or clientes_exclusivos.get(n)]
    # Clientes identificados pelo CNPJ (o nome varia entre fontes): o nome mais
    # usado no checklist, as UFs e quantos itens.
    vv = vv.assign(cnpj=vv.cnpj.map(_dig))
    vv = vv[vv.cnpj != ""]
    g = vv.groupby("cnpj")
    clientes = (pd.DataFrame({
        "nome": g.cliente.agg(lambda s: s.value_counts().index[0]),
        "nomes": g.cliente.agg(lambda s: sorted(set(s))[:4]),
        "uf": g.uf.agg(lambda s: ", ".join(sorted(set(s)))),
        "itens": g.size()}).reset_index().sort_values("itens", ascending=False))
    # Sugestões do filtro produto/molécula: moléculas e marcas (1ª palavra do
    # nome comercial) do checklist, com quantos itens.
    from services import kpi_produtos as KP
    sug = {}
    if "moleculas" in vv.columns:
        for ms, n in vv.moleculas.dropna().value_counts().items():
            for m in _mols(ms):
                k = ("molécula", m)
                sug[k] = sug.get(k, 0) + int(n)
    for prod, n in (vv.produto.dropna().value_counts().items() if "produto" in vv.columns else []):
        mc = KP.marca(prod)
        if mc:
            k = ("marca", mc)
            sug[k] = sug.get(k, 0) + int(n)
    produtos = [{"termo": t, "tipo": tp, "itens": n}
                for (tp, t), n in sorted(sug.items(), key=lambda x: -x[1])[:3000]]
    return {
        "produtos": produtos,
        "consultores": consultores,
        "regionais": sorted(r for r in vv.regional.dropna().astype(str).unique() if r),
        "ufs": sorted(ufs_vis),
        "clientes": [{"cnpj": r.cnpj, "nome": r.nome, "nomes": r.nomes, "uf": r.uf, "itens": int(r.itens)}
                     for r in clientes.itertuples(index=False)],
    }


def _base(backend, current_user, regional, consultor, ufs, cliente, clientes=None, produto=None):
    db = backend.db
    v = _vinculos(db)
    return db, v, _filtro(current_user, v, regional, consultor, ufs, cliente, clientes, db=db, produto=produto)


def _valores(s: str | None) -> list[str] | None:
    """'a|b' → ['a', 'b'] (valores podem ter vírgula; o separador é '|')."""
    return [x for x in s.split("|") if x] if s else None


def _sel(equipe, analista, industria, modalidade, status, autoriz=None, resultado=None) -> dict:
    return {"equipe": _valores(equipe), "analista": _valores(analista), "industria": _valores(industria),
            "modalidade": _valores(modalidade), "status": _valores(status), "autoriz": _valores(autoriz),
            "resultado": _valores(resultado)}


@router.get("/dashboard")
def kpi_dashboard(regional: str | None = Query(None), consultor: str | None = Query(None),
                  ufs: str | None = Query(None), cliente: str | None = Query(None),
                  clientes: str | None = Query(None), produto: str | None = Query(None),
                  de: str | None = Query(None), ate: str | None = Query(None), anos: str | None = Query(None),
                  equipe: str | None = Query(None), analista: str | None = Query(None),
                  industria: str | None = Query(None), modalidade: str | None = Query(None),
                  status: str | None = Query(None), autoriz: str | None = Query(None),
                  current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """Capa (09/11/2026): a dinâmica 'Acompanhamento checklist' + funil até a venda."""
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    sel = _sel(equipe, analista, industria, modalidade, status, autoriz)
    sel.pop("resultado")
    return DASH.painel(db, filtrar=f, de=de, ate=ate, anos=_valores(anos), **sel)


@router.get("/checklist_itens")
def kpi_checklist_itens(regional: str | None = Query(None), consultor: str | None = Query(None),
                        ufs: str | None = Query(None), cliente: str | None = Query(None),
                        clientes: str | None = Query(None), produto: str | None = Query(None),
                        de: str | None = Query(None), ate: str | None = Query(None), anos: str | None = Query(None),
                        equipe: str | None = Query(None), analista: str | None = Query(None),
                        industria: str | None = Query(None), modalidade: str | None = Query(None),
                        status: str | None = Query(None), autoriz: str | None = Query(None),
                        busca: str | None = Query(None), limite: int = Query(500, ge=1, le=30000),
                        offset: int = Query(0, ge=0),
                        current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    sel = _sel(equipe, analista, industria, modalidade, status, autoriz)
    sel.pop("resultado")
    return DASH.itens(db, filtrar=f, de=de, ate=ate, anos=_valores(anos), limite=limite, offset=offset,
                      busca=busca, **sel)


@router.get("/procurar")
def kpi_procurar(q: str = Query(..., min_length=1), incluir_fora: bool = Query(False),
                 limite: int = Query(100, ge=1, le=1000),
                 regional: str | None = Query(None), consultor: str | None = Query(None),
                 ufs: str | None = Query(None), cliente: str | None = Query(None),
                 clientes: str | None = Query(None), produto: str | None = Query(None),
                 current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """Procura nas duas agendas (checklist e proposta) de uma vez — 23/11/2026."""
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    return DASH.procurar(db, q, filtrar=f, incluir_fora=incluir_fora, limite=limite)


@router.get("/proposta_resumo")
def kpi_proposta_resumo(regional: str | None = Query(None), consultor: str | None = Query(None),
                        ufs: str | None = Query(None), cliente: str | None = Query(None),
                        clientes: str | None = Query(None), produto: str | None = Query(None),
                        de: str | None = Query(None), ate: str | None = Query(None), anos: str | None = Query(None),
                        equipe: str | None = Query(None), analista: str | None = Query(None),
                        industria: str | None = Query(None), modalidade: str | None = Query(None),
                        status: str | None = Query(None), resultado: str | None = Query(None),
                        busca: str | None = Query(None), limite: int = Query(500, ge=1, le=30000),
                        current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    sel = _sel(equipe, analista, industria, modalidade, status, None, resultado)
    sel.pop("autoriz")
    return DASH.proposta(db, filtrar=f, de=de, ate=ate, anos=_valores(anos), limite=limite, busca=busca, **sel)


@router.get("/painel")
def kpi_painel(regional: str | None = Query(None), consultor: str | None = Query(None),
               ufs: str | None = Query(None), cliente: str | None = Query(None),
               clientes: str | None = Query(None, description="CNPJs separados por vírgula"),
               produto: str | None = Query(None, description="marca e/ou molécula"),
               de: str = Query("2025-01-01"), ate: str | None = Query(None),
               current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    ate = _ate(ate)
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    if v.empty:
        return {"vazio": True}
    vf = f(v, "uf", "cliente", "regional", col_cnpj="cnpj", col_produto="produto", col_mol="moleculas")
    dl = L.funil(vf, de=de, ate=ate, grupo="Dispensa", por=None)
    # Ganho→venda por modalidade: referência de TODAS as regionais (só o setor do usuário).
    _v_esc, _ufs_esc = _escopo_funil(current_user, v)
    modal = L.funil(_v_esc, de=de, ate=ate, por="grupo", ufs=_ufs_esc)
    sem_venda = P.dl_sem_venda(db, v, de=de, filtrar=f)
    nc = NC.listar(_nc(db), limite=3, somente_abertos=True, filtrar=f)
    nc_todos = NC.listar(db, limite=0, filtrar=f)
    saldo = P.saldo_a_vencer(db, dias=90, filtrar=f)
    tit = P.titulos_vencidos(db, filtrar=f)
    return {
        "filtros": f.descricao, "regional": regional, "ufs": f.descricao["ufs_da_regional"], "de": de, "ate": ate,
        "dl": dl["total"],
        "dl_sem_venda": {"total": sem_venda["total"], "valor_total": sem_venda["valor_total"],
                         "com_motivo": sem_venda["com_motivo"]},
        "nao_captados": {"total": nc_todos["total"], "abertos": nc_todos["abertos"], "top_abertos": nc["itens"],
                         "edital_sem_o_item": int((nc_todos.get("contagem") or {}).get("edital_sem_o_item", 0)),
                         "calculado_em": nc_todos.get("calculado_em")},
        "saldo": {"total": saldo["total"], "saldo_total": saldo["saldo_total"],
                  "saldo_sem_nota": saldo["saldo_sem_nota"]},
        "titulos": tit,
        "modalidades": [l for l in modal.get("linhas", []) if l["chave"] != "Outras"],
        "ligacao": {**L.resumo(v), "calculado_em": L.calculado_em(db)},
        "regionais": sorted(r for r in v.regional.dropna().astype(str).unique() if r),
    }


@router.get("/dispensas")
def kpi_dispensas(regional: str | None = Query(None), consultor: str | None = Query(None),
                  ufs: str | None = Query(None), cliente: str | None = Query(None),
               clientes: str | None = Query(None, description="CNPJs separados por vírgula"),
               produto: str | None = Query(None, description="marca e/ou molécula"),
                  de: str = Query("2025-01-01"), ate: str | None = Query(None),
                  por: str = Query("uf", pattern="^(uf|regional|cliente|modalidade|status_checklist)$"),
                  current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    ate = _ate(ate)
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    if v.empty:
        return {"vazio": True}
    vf = f(v, "uf", "cliente", "regional", col_cnpj="cnpj", col_produto="produto", col_mol="moleculas")
    return {"por_uf": L.funil(vf, de=de, ate=ate, grupo="Dispensa", por=por, por_limite=300),
            "sem_venda": P.dl_sem_venda(db, v, de=de, filtrar=f), "filtros": f.descricao}


class MotivoIn(BaseModel):
    chave: str
    motivo: str
    texto: str | None = None


# CORRIGIDO em 04/12/2026: gravar/apagar motivo e trocar o de-para
# produto→molécula aceitavam qualquer usuário — um consultor mexia no motivo
# da DL de outra UF pela chave, e o de-para (global) recalcula as bases.
# Agora só admin/supervisor.
@router.post("/motivo")
def kpi_motivo(body: MotivoIn, current_user: dict = Depends(require_admin_ou_supervisor),
               backend=Depends(get_backend)):
    try:
        return P.registrar_motivo(backend.db, body.chave, body.motivo, body.texto,
                                  current_user.get("username") or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/motivo/{chave:path}")
def kpi_motivo_apagar(chave: str, current_user: dict = Depends(require_admin_ou_supervisor),
                      backend=Depends(get_backend)):
    P.apagar_motivo(backend.db, chave)
    return {"ok": True}


@router.get("/nao_captados")
def kpi_nao_captados(regional: str | None = Query(None), consultor: str | None = Query(None),
                     ufs: str | None = Query(None), cliente: str | None = Query(None),
               clientes: str | None = Query(None, description="CNPJs separados por vírgula"),
               produto: str | None = Query(None, description="marca e/ou molécula"),
                     somente_abertos: bool = Query(False),
                     classe: str = Query("nao_captado", pattern="^(nao_captado|edital_sem_o_item|data_remarcada|captado)$"),
                     incluir_decididos: bool = Query(False), limite: int = Query(500, ge=1, le=5000),
                     current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    return NC.listar(_nc(db), somente_abertos=somente_abertos, classe=classe,
                     incluir_decididos=incluir_decididos, limite=limite, filtrar=f)


class DecisaoIn(BaseModel):
    numero_controle: str
    decisao: str | None = None   # ja_captado | nao_e_nosso | None (desfaz)
    obs: str | None = None


@router.post("/nao_captados/decisao")
def kpi_nc_decisao(body: DecisaoIn, current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    try:
        return NC.decidir(backend.db, body.numero_controle, body.decisao,
                          current_user.get("username") or "", body.obs)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/saldo_a_vencer")
def kpi_saldo(regional: str | None = Query(None), consultor: str | None = Query(None),
              ufs: str | None = Query(None), cliente: str | None = Query(None),
               clientes: str | None = Query(None, description="CNPJs separados por vírgula"),
               produto: str | None = Query(None, description="marca e/ou molécula"),
              dias: int = Query(90, ge=1, le=365),
              current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    return P.saldo_a_vencer(db, dias=dias, filtrar=f)


# ── De-para produto comercial → molécula ────────────────────────────────────

@router.get("/produtos_molecula")
def kpi_produtos_molecula(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    return KP.listar(backend.db)


class ProdutoMoleculaIn(BaseModel):
    chave: str
    produto: str | None = None
    principio_ativo: str | None = None   # vazio = desfaz o manual


@router.post("/produto_molecula")
async def kpi_produto_molecula(body: ProdutoMoleculaIn,
                               current_user: dict = Depends(require_admin_ou_supervisor),
                               backend=Depends(get_backend)):
    r = KP.salvar(backend.db, body.chave, body.produto or "", body.principio_ativo,
                  current_user.get("username") or "")
    # A molécula muda o universo dos não captados: refaz já (~3 s).
    r["nao_captados"] = await run_in_threadpool(NC.recalcular, backend.db)
    r["dl_andamento"] = await run_in_threadpool(DLA.recalcular, backend.db)   # molécula muda o casamento da DL
    return r


# ── Andamento das DL no PNCP ────────────────────────────────────────────────

@router.get("/dl_andamento")
def kpi_dl_andamento(regional: str | None = Query(None), consultor: str | None = Query(None),
                     ufs: str | None = Query(None), cliente: str | None = Query(None),
                     clientes: str | None = Query(None), produto: str | None = Query(None),
                     etapa: str | None = Query(None, pattern="^(contrato|resultado|aviso|revogada|aguardando|sem_publicacao|divergencia)$"),
                     de: str | None = Query(None), ate: str | None = Query(None),
                     limite: int = Query(2000, ge=1, le=10000),
                     current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    DLA.recalcular_se_velho(db)

    def filtrar(df, *a, **kw):
        df = f(df, *a, **kw)
        if de:
            df = df[df.data_abertura >= de]
        if ate:
            df = df[df.data_abertura <= ate]
        return df
    return DLA.listar(db, filtrar=filtrar, etapa=etapa, limite=limite)


class ConferirIn(BaseModel):
    codigo: str


@router.post("/dl_andamento/conferir")
async def kpi_dl_conferir(body: ConferirIn, current_user: dict = Depends(get_current_user),
                          backend=Depends(get_backend)):
    try:
        return await run_in_threadpool(DLA.conferir, backend.db, body.codigo, current_user.get("username") or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ── Histórico de mudanças ───────────────────────────────────────────────────

@router.get("/mudancas/cargas")
def kpi_mudancas_cargas(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    return MUD.cargas(backend.db)


@router.get("/mudancas")
def kpi_mudancas(carga_id: int | None = Query(None), aba: str | None = Query(None, pattern="^(cl|pr)$"),
                 tipo: str | None = Query(None, pattern="^(novo|saiu|voltou|alterado)$"),
                 campo: str | None = Query(None), de_valor: str | None = Query(None), para_valor: str | None = Query(None),
                 regional: str | None = Query(None), consultor: str | None = Query(None),
                 ufs: str | None = Query(None), cliente: str | None = Query(None), clientes: str | None = Query(None), produto: str | None = Query(None),
                 limite: int = Query(2000, ge=1, le=20000),
                 fato_de: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                 fato_ate: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                 current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    db, v, f = _base(backend, current_user, regional, consultor, ufs, cliente, clientes, produto)
    return MUD.resumo(db, carga_id=carga_id, filtrar=f, aba=aba, tipo=tipo, campo=campo,
                      de=de_valor, para=para_valor, limite=limite, fato_de=fato_de, fato_ate=fato_ate)


@router.get("/mudancas/item")
def kpi_mudancas_item(aba: str = Query(..., pattern="^(cl|pr)$"), chave: str = Query(...),
                      current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    # CORRIGIDO em 12/11/2026: antes devolvia o histórico de QUALQUER chave,
    # sem olhar o setor — um consultor via item de outra UF se soubesse a chave.
    db, v, f = _base(backend, current_user, None, None, None, None)
    if LT.linha_do_tempo(db, aba=aba, chave=chave, filtrar=f)["motivo"] == "fora_do_setor":
        return []
    return MUD.linha_do_tempo(db, aba, chave)


@router.get("/linha_do_tempo")
def kpi_linha_do_tempo(aba: str | None = Query(None, pattern="^(cl|pr)$"), chave: str | None = Query(None),
                       codigo: str | None = Query(None, max_length=30),
                       contrato_id: int | None = Query(None, ge=1),
                       current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """Linha do tempo de um item — aberta de qualquer aba do Processos KPI (12/11/2026).

    Alvo: aba + chave (item de checklist ou proposta), codigo (checklist
    inteiro) ou contrato_id (item de contrato do Saldo a vencer). Só o setor do
    usuário: os filtros da tela NÃO entram, para o item clicado não sumir.
    """
    if not ((aba and chave) or codigo or contrato_id):
        raise HTTPException(status_code=422, detail="Informe aba + chave, codigo ou contrato_id.")
    db, v, f = _base(backend, current_user, None, None, None, None)
    return LT.linha_do_tempo(db, aba=aba, chave=chave, codigo=codigo, contrato_id=contrato_id, filtrar=f)



@router.get("/qualidade")
def kpi_qualidade(current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    """CORRIGIDO em 04/12/2026: devolvia exemplos (cliente, UF, produto, valor,
    concorrente) da planilha inteira a qualquer usuário. Agora passa pelo mesmo
    filtro de setor das outras telas do KPI (`_filtro`)."""
    db, _v, f = _base(backend, current_user, None, None, None, None)
    return QL.relatorio(db, filtrar=f)
