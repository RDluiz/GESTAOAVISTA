"""Processos KPI — andamento das dispensas (DL) no PNCP (26/10/2026).

Pedido do Luiz: "das DL um status de como está o andamento" — a dispensa muitas
vezes só é publicada no PNCP DEPOIS da homologação, então o checklist sabe que
cotamos, mas não sabe o que aconteceu do lado do órgão.

Para cada checklist de DISPENSA, procura no RADAR do PNCP do sistema
(Prospecção, Cruzamentos e Oportunidades, modalidade Dispensa) a contratação
correspondente — mesma regra de órgão e molécula dos não captados
(`kpi_nao_captados._orgao_casa`), com a janela de datas da dispensa: a
publicação vem de 30 dias antes a 365 dias depois da abertura do checklist
(publicação tardia é a regra, não a exceção). Contrato e empenho são ligados à
contratação pela `contratacao_origem` do próprio PNCP.

Etapas (a mais avançada encontrada):
  contrato        · contrato ou empenho publicado
  resultado       · contratação com fornecedor declarado (homologada)
  aviso           · só o aviso de dispensa
  revogada        · situação Revogada / Suspensa no PNCP
  sem_publicacao  · nada no radar — NÃO quer dizer "não publicada": o radar só
                    olha as moléculas e órgãos que o sistema varre (regra do
                    silêncio da fonte). Até 60 dias da abertura é o esperado.

Vencedor: `status` do radar (NOSSO / CONCORRENTE), que o sistema já calcula
pelo CNPJ do fornecedor.

Tabela `kpi_dl_andamento` (DERIVADA, refeita junto com os não captados).
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
from services.um_por_vez import nova_trava, serializar
import logging
import re
import time
from datetime import date, datetime

import numpy as np
import pandas as pd

from services import kpi_nao_captados as NC

logger = logging.getLogger("oncoprod.kpi")

#: Versão da REGRA de cálculo. Mudou a regra → mude aqui: o próximo acesso
#: recalcula na hora, sem esperar o dia virar (em 26/10/2026 o de-para de
#: produtos entrou às 11:48 e os não captados do dia, feitos às 11:22, só
#: seriam refeitos no dia seguinte).
VERSAO_REGRA = "2026-10-26b"
_META_VERSAO = "kpi_versao_dl_andamento"


#: Um recálculo por vez (17/11/2026) — ver services/um_por_vez.py.
_TRAVA_RECALCULO = nova_trava()


def _versao_gravada(db):
    try:
        return db.get_meta(_META_VERSAO)
    except Exception:  # noqa: BLE001 — banco sem app_meta (testes)
        return VERSAO_REGRA


def _gravar_versao(db):
    try:
        db.set_meta(_META_VERSAO, VERSAO_REGRA)
    except Exception:  # noqa: BLE001
        pass

TABELA = "kpi_dl_andamento"
#: Janela publicação − abertura (dias). Medido em 26/10/2026 nos casamentos:
#: mediana 4 dias, 90% até 130. Acima de 240 o casamento era quase sempre outra
#: DL do mesmo órgão e molécula (demandas judiciais repetidas).
ANTES, DEPOIS = 30, 240
ESPERA_NORMAL = 60                 # até aqui, "sem publicação" é o esperado
ORDEM = {"contrato": 4, "resultado": 3, "aviso": 2, "revogada": 1}

COLUNAS = ["codigo", "uf", "cliente", "cnpj", "regional", "cod_edital", "cod_processo", "data_abertura",
           "itens", "moleculas", "status_checklist", "resultado_nosso", "etapa", "numero_controle",
           "orgao_pncp", "data_publicacao", "fornecedores", "vencedor", "nosso_venceu", "preco",
           "link", "casou_por", "num_edital_confere", "conferencia", "dias_desde_abertura", "calculado_em"]


def _num(txt):
    m = re.search(r"(\d+)\s*/\s*(\d{4})", str(txt or ""))
    return (str(int(m.group(1))), m.group(2)) if m else (None, None)


# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabela(db) -> None:
    conn = db.get_connection()
    try:
        tem = {r[1] for r in conn.execute(f"PRAGMA main.table_info({TABELA})")}
        if tem and not set(COLUNAS) <= tem:
            conn.execute(f"DROP TABLE main.{TABELA}")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABELA} (
            codigo TEXT PRIMARY KEY, uf TEXT, cliente TEXT, cnpj TEXT, regional TEXT,
            cod_edital TEXT, cod_processo TEXT, data_abertura TEXT, itens INTEGER, moleculas TEXT,
            status_checklist TEXT, resultado_nosso TEXT,
            etapa TEXT, numero_controle TEXT, orgao_pncp TEXT, data_publicacao TEXT,
            fornecedores TEXT, vencedor TEXT, nosso_venceu INTEGER, preco REAL, link TEXT,
            casou_por TEXT, num_edital_confere INTEGER,
            conferencia TEXT,          -- confere | (vazio): conferência pelo nº do processo no PNCP
            dias_desde_abertura INTEGER, calculado_em TEXT)""")
        # Conferências pelo nº do processo (decisão com prova, NÃO derivada):
        # 'nao_confere' tira aquela publicação daquela DL para sempre.
        conn.execute("""CREATE TABLE IF NOT EXISTS kpi_dl_conferencias (
            codigo TEXT, numero_controle TEXT, resultado TEXT,   -- confere | nao_confere
            processo_pncp TEXT, numero_compra TEXT, situacao TEXT, usuario TEXT, em TEXT,
            PRIMARY KEY (codigo, numero_controle))""")
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABELA}_etapa ON {TABELA}(etapa, uf)")
        conn.commit()
    finally:
        conn.close()


def _ler(db, desde: str):
    conn = db.get_connection()
    try:
        def q(sql, p=()):
            try:
                return pd.read_sql_query(sql, conn, params=p)
            except Exception:  # noqa: BLE001
                return pd.DataFrame()
        pncp = pd.concat([
            q("""SELECT numero_controle nc, tipo, contratacao_origem origem, principio_ativo pa, titulo,
                        cnpj_orgao, orgao, unidade, uasg, uf, situacao, fornecedor, status,
                        preco_unitario preco, data_publicacao pub, link
                 FROM pncp_prospeccao WHERE modalidade LIKE 'Dispensa%' AND data_publicacao >= ?""", (desde,)),
            q("""SELECT numero_controle nc, tipo, contratacao_origem origem, principio_ativo pa, '' titulo,
                        cnpj_orgao, orgao_pncp orgao, unidade, uasg, uf_pncp uf, situacao, fornecedor, status,
                        COALESCE(preco_homologado, preco_unitario) preco, data_publicacao pub, link
                 FROM pncp_cruzamentos WHERE modalidade LIKE 'Dispensa%' AND data_publicacao >= ?""", (desde,)),
            q("""SELECT numero_controle nc, 'Edital' tipo, '' origem, principio_ativo pa, titulo,
                        cnpj_orgao, orgao, unidade, uasg, uf, situacao, '' fornecedor, '' status,
                        NULL preco, data_publicacao pub, link
                 FROM pncp_oportunidades WHERE modalidade LIKE 'Dispensa%' AND data_publicacao >= ?""", (desde,)),
        ], ignore_index=True)
        cl = q("""SELECT codigo, uf, cnpj_dig, cliente, regional, modalidade, cod_edital, cod_processo,
                         data_abertura, observacoes_internas, id_item_norm, produto, status_checklist
                  FROM kpi_checklist WHERE ativo = 1 AND modalidade LIKE '%DISPENSA%' AND data_abertura >= ?""",
               (desde,))
        res = q("""SELECT checklist_origem codigo, status_item FROM kpi_proposta WHERE ativo = 1""")
        vin = q("SELECT cnpj_alvo, valor, ancora_cnpj FROM orgao_vinculos WHERE status='aprovado' AND ativo=1")
        conf = q("SELECT codigo, numero_controle, resultado FROM kpi_dl_conferencias")
    finally:
        conn.close()
    # moléculas dos itens: a mesma fonte dos não captados (proposta > contratos > de-para)
    _, _, mapa, _ = NC._ler(db, "2999-01-01")   # só o mapa item→molécula (PNCP vazio de propósito)
    return pncp, cl, res, vin, mapa, conf


def calcular(pncp, cl, res, vin, mapa, conf=None, hoje: str | None = None) -> pd.DataFrame:
    hoje = hoje or date.today().isoformat()
    if cl.empty:
        return pd.DataFrame(columns=COLUNAS)
    vinculos = set()
    if not vin.empty:
        vinculos = ({(NC._dig(a), NC._dig(b)) for a, b in zip(vin.cnpj_alvo, vin.valor)} |
                    {(NC._dig(a), NC._dig(b)) for a, b in zip(vin.cnpj_alvo, vin.ancora_cnpj)})
    mapa = mapa.dropna().copy()
    mapa["i"] = mapa.i.astype(str).str.strip().map(lambda s: s if s.startswith("N:") else s.lstrip("0"))
    pa_item = mapa.drop_duplicates("i", keep="last").set_index("i").pa.to_dict()

    from services import kpi_produtos as KP
    cl = cl.copy()
    cl["pa"] = [pa_item.get(KP.chave_item(i, p)) or pa_item.get(str(i or "").strip().lstrip("0"))
                for i, p in zip(cl.id_item_norm, cl.produto)]
    res = res.copy()
    res["codigo"] = res.codigo.astype(str).str.replace(r"\.0$", "", regex=True)
    nosso = res.groupby("codigo").status_item.agg(lambda s: ", ".join(f"{k} {v}" for k, v in s.value_counts().items()))
    K = cl.groupby("codigo").agg(
        uf=("uf", "first"), cnpj=("cnpj_dig", "first"), cliente=("cliente", "first"), regional=("regional", "first"),
        cod_edital=("cod_edital", "first"), cod_processo=("cod_processo", "first"), ab=("data_abertura", "first"),
        obs=("observacoes_internas", "first"), itens=("codigo", "size"),
        st=("status_checklist", lambda s: ", ".join(sorted(set(str(x) for x in s if x)))),
        pas=("pa", lambda s: "|".join(sorted({x for x in s if isinstance(x, str)})))).reset_index()
    K["ab_d"] = pd.to_datetime(K.ab, errors="coerce")
    K = K[K.ab_d.notna()].reset_index(drop=True)
    K["mk"] = K.pas.map(NC._moleculas)
    K["tk"] = K.cliente.map(NC._tokens)
    K["uasg_obs"] = K.obs.astype(str).str.extract(r"UASG[:\s]*([0-9]{5,6})", flags=re.I)[0]
    K["ed"] = K.cod_edital.map(_num)

    # ── PNCP: uma linha por CONTRATAÇÃO (contrato/empenho sobem para a origem) ──
    E = pd.DataFrame()
    linhas_por_cid: dict[str, list] = {}
    if not pncp.empty:
        p = pncp.copy()
        p["cid"] = np.where(p.tipo.isin(["Contrato", "Empenho", "Ata"]) & p.origem.fillna("").ne(""), p.origem, p.nc)
        p["pub_d"] = pd.to_datetime(p.pub.replace("", None), errors="coerce")
        p["forn"] = p.fornecedor.fillna("").astype(str).str.strip()
        p["mol"] = p.pa.map(NC._moleculas)

        def etapa(g):
            sit = " ".join(g.situacao.fillna("").astype(str)).upper()
            if g.tipo.isin(["Contrato", "Empenho", "Ata"]).any():
                return "contrato"
            if (g.forn != "").any():
                return "resultado"
            if "REVOGAD" in sit or "SUSPENS" in sit or "ANULAD" in sit:
                return "revogada"
            return "aviso"
        rows = []
        for cid, g in p.groupby("cid"):
            ed = g[g.nc == cid]
            base = ed.iloc[0] if not ed.empty else g.iloc[0]
            # linhas com fornecedor, por molécula — o vencedor é decidido por
            # molécula na hora do casamento (numa DL de vários itens podemos
            # ganhar um e perder outro).
            linhas_por_cid[cid] = [(m, f, (st or ""), pr, pb) for m, f, st, pr, pb in
                                   zip(g.mol, g.forn, g.status.fillna(""), g.preco, g.pub_d) if f]
            rows.append({
                "cid": cid, "uf": base.uf, "cnpj": base.cnpj_orgao, "uasg": base.uasg,
                "orgao": base.orgao, "unidade": base.unidade, "titulo": next((t for t in g.titulo if t), ""),
                "pub_d": g.pub_d.min(), "me": frozenset().union(*g.mol), "etapa": etapa(g),
                "link": next((l for l in g.link if l), "")})
        E = pd.DataFrame(rows)
        E["te"] = [NC._tokens(a) | NC._tokens(b) for a, b in zip(E.orgao, E.unidade)]
        E["ed"] = E.titulo.map(_num)

    # ── candidatos e atribuição ÚNICA: cada publicação vai para UM checklist ──
    # (antes de 26/10 duas DLs de Andradina, de ago/25, casavam com a mesma
    # publicação de abr/26). Ordem: nº do edital confere > menor distância.
    cands = []
    if not E.empty:
        e_cnpj, e_uasg, e_te, e_me, e_ed = list(E.cnpj), list(E.uasg), list(E.te), list(E.me), list(E.ed)
        for uf, ku in K.groupby("uf"):
            eidx = np.nonzero((E.uf == uf).values)[0]
            if not len(eidx):
                continue
            ab = ku.ab_d.values.astype("datetime64[D]")
            pub = E.pub_d.values[eidx].astype("datetime64[D]")
            lag = (pub[None, :] - ab[:, None]).astype("timedelta64[D]").astype(float)
            ok = (lag >= -ANTES) & (lag <= DEPOIS)
            kidx = list(ku.index)
            for a, b in zip(*np.nonzero(ok)):
                ki, ei = kidx[a], eidx[b]
                k = K.loc[ki]
                if not (k.mk & e_me[ei]):
                    continue
                via = NC._orgao_casa(k.cnpj, e_cnpj[ei], e_uasg[ei], k.uasg_obs, k.tk, e_te[ei], vinculos)
                if not via:
                    continue
                num_ok = bool(k.ed[0] and k.ed == e_ed[ei])
                cands.append((-int(num_ok), abs(lag[a, b]), ki, ei, via, num_ok))
    # Conferências pelo processo: 'nao_confere' veta o par; 'confere' passa na frente.
    veto, certo = set(), set()
    if conf is not None and not conf.empty:
        for c_, n_, r_ in conf.itertuples(index=False):
            (veto if r_ == "nao_confere" else certo).add((str(c_), str(n_)))
    cid_de = list(E.cid) if not E.empty else []
    cod_de = {i: str(c) for i, c in zip(K.index, K.codigo)}
    cands = [c for c in cands if (cod_de[c[2]], cid_de[c[3]]) not in veto]
    cands = [(-2 if (cod_de[c[2]], cid_de[c[3]]) in certo else c[0],) + c[1:] for c in cands]
    cands.sort(key=lambda c: (c[0], c[1]))
    melhor, usados = {}, set()
    for _, _, ki, ei, via, num_ok in cands:
        if ki in melhor or ei in usados:
            continue
        melhor[ki] = (ei, via, num_ok)
        usados.add(ei)

    agora = datetime.now().isoformat(timespec="seconds")
    hoje_d = pd.Timestamp(hoje)
    out = []
    for i, k in K.iterrows():
        m = melhor.get(i)
        e = E.loc[m[0]] if m else None
        venc = forn = None
        nosso_v = preco = None
        if e is not None:
            rel = [(mm, f, st, pr, pb) for mm, f, st, pr, pb in linhas_por_cid.get(e.cid, []) if mm & k.mk]
            if rel:
                forn = "; ".join(sorted({f"{f} ({st or '?'})" for _, f, st, _, _ in rel})[:6])
                nossos = [r for r in rel if r[2] == "NOSSO"]
                escolhido = nossos[0] if nossos else sorted(rel, key=lambda r: (r[4] is pd.NaT, r[4]))[-1]
                venc, nosso_v = escolhido[1], int(bool(nossos))
                preco = float(escolhido[3]) if escolhido[3] is not None and pd.notna(escolhido[3]) else None
        out.append({
            "codigo": str(k.codigo), "uf": k.uf, "cliente": k.cliente, "cnpj": k.cnpj, "regional": k.regional,
            "cod_edital": k.cod_edital, "cod_processo": k.cod_processo, "data_abertura": str(k.ab)[:10],
            "itens": int(k["itens"]), "moleculas": ", ".join(sorted(k.mk)), "status_checklist": k.st,
            "resultado_nosso": nosso.get(str(k.codigo)),
            "etapa": e.etapa if e is not None else "sem_publicacao",
            "numero_controle": e.cid if e is not None else None,
            "orgao_pncp": e.orgao if e is not None else None,
            "data_publicacao": e.pub_d.strftime("%Y-%m-%d") if e is not None and pd.notna(e.pub_d) else None,
            "fornecedores": forn, "vencedor": venc, "nosso_venceu": nosso_v, "preco": preco,
            "link": e.link if e is not None else None,
            "casou_por": m[1] if m else None, "num_edital_confere": int(m[2]) if m else None,
            "conferencia": ("confere" if m and (str(k.codigo), e.cid) in certo else None),
            "dias_desde_abertura": int((hoje_d - k.ab_d).days), "calculado_em": agora})
    df = pd.DataFrame(out, columns=COLUNAS)
    return df.astype(object).where(pd.notna(df), None)


@serializar(_TRAVA_RECALCULO)
def recalcular(db, desde: str = "2025-01-01") -> dict:
    t0 = time.time()
    garantir_tabela(db)
    out = calcular(*_ler(db, desde))
    conn = db.get_connection()
    try:
        conn.execute(f"DELETE FROM {TABELA}")
        if not out.empty:
            conn.executemany(f"INSERT INTO {TABELA} ({','.join(COLUNAS)}) VALUES ({','.join('?' * len(COLUNAS))})",
                             list(out[COLUNAS].itertuples(index=False, name=None)))
        conn.commit()
    finally:
        conn.close()
    r = {"dispensas": int(len(out)), "etapas": out.etapa.value_counts().to_dict() if not out.empty else {},
         "segundos": round(time.time() - t0, 1)}
    logger.info("KPI andamento DL: %s", r)
    _gravar_versao(db)
    return r


def calculado_em(db) -> str | None:
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        return conn.execute(f"SELECT MAX(calculado_em) FROM {TABELA}").fetchone()[0]
    finally:
        conn.close()


@serializar(_TRAVA_RECALCULO)
def recalcular_se_velho(db) -> dict | None:
    q = calculado_em(db)
    if q and q[:10] == date.today().isoformat() and _versao_gravada(db) == VERSAO_REGRA:
        return None
    return recalcular(db)


def _proc(s) -> str:
    return re.sub(r"\D", "", str(s or "")).lstrip("0")


def conferir(db, codigo: str, usuario: str, cliente_pncp=None) -> dict:
    """Confere a publicação casada com a DL pelo nº do PROCESSO (e do edital)
    no cabeçalho da compra do PNCP. Grava o resultado e refaz o andamento.

    `cliente_pncp` (testes) precisa de `detalhar_compra(cnpj, ano, seq) -> dict`.
    """
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        r = conn.execute(f"SELECT numero_controle, cod_processo, cod_edital FROM {TABELA} WHERE codigo=?",
                         (str(codigo),)).fetchone()
    finally:
        conn.close()
    if not r or not r[0]:
        raise ValueError("Esta DL não tem publicação casada para conferir.")
    nc, cod_proc, cod_ed = r
    m = re.match(r"^(\d{14})-\d+-0*(\d+)/(\d{4})$", str(nc))
    if not m:
        raise ValueError(f"Número de controle fora do padrão: {nc}")
    cnpj, seq, ano = m.groups()
    if cliente_pncp is None:
        from services.prospeccao_service import _cliente_rapido
        cliente_pncp = _cliente_rapido()
    compra = cliente_pncp.detalhar_compra(cnpj, ano, seq) or {}
    if not compra:
        return {"codigo": codigo, "numero_controle": nc, "resultado": "erro",
                "mensagem": "O PNCP não respondeu agora. Tente de novo em alguns minutos."}
    proc_pncp = str(compra.get("processo") or "")
    num_compra = str(compra.get("numeroCompra") or "")
    situacao = str(compra.get("situacaoCompraNome") or "")
    ed_n = _num(cod_ed)[0]
    confere = bool(
        (_proc(proc_pncp) and _proc(cod_proc) and _proc(proc_pncp) == _proc(cod_proc))
        or (ed_n and _proc(num_compra) and (_proc(num_compra) == ed_n or _proc(num_compra).endswith(ed_n.zfill(4)))))
    res = "confere" if confere else "nao_confere"
    conn = db.get_connection()
    try:
        conn.execute("""INSERT OR REPLACE INTO kpi_dl_conferencias
                        (codigo, numero_controle, resultado, processo_pncp, numero_compra, situacao, usuario, em)
                        VALUES (?,?,?,?,?,?,?,?)""",
                     (str(codigo), nc, res, proc_pncp, num_compra, situacao, usuario,
                      datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        conn.close()
    recalcular(db)
    return {"codigo": codigo, "numero_controle": nc, "resultado": res, "processo_pncp": proc_pncp,
            "processo_checklist": cod_proc, "numero_compra": num_compra, "edital_checklist": cod_ed,
            "situacao": situacao}


def listar(db, filtrar=None, etapa: str | None = None, limite: int = 2000) -> dict:
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(f"SELECT * FROM {TABELA}", conn)
    finally:
        conn.close()
    if df.empty:
        return {"itens": [], "total": 0, "contagem": {}, "resumo": {}, "calculado_em": None}
    if filtrar is not None:
        df = filtrar(df, "uf", "cliente", "regional", col_cnpj="cnpj", col_mol="moleculas")
    df = df.copy()
    df["aguardando"] = (df.etapa == "sem_publicacao") & (df.dias_desde_abertura <= ESPERA_NORMAL)
    contagem = df.etapa.value_counts().to_dict()
    pub = df[df.etapa != "sem_publicacao"]
    com_venc = pub[pub.nosso_venceu.notna()]
    resumo = {
        "dispensas": int(len(df)),
        "publicadas": int(len(pub)),
        "pct_publicadas": round(len(pub) * 100 / len(df), 1) if len(df) else None,
        "sem_publicacao_ate_60d": int(df.aguardando.sum()),
        "sem_publicacao_mais_60d": int(((df.etapa == "sem_publicacao") & ~df.aguardando).sum()),
        "com_vencedor": int(len(com_venc)),
        "nos_vencemos": int((com_venc.nosso_venceu == 1).sum()),
        "concorrente_venceu": int((com_venc.nosso_venceu == 0).sum()),
        # Divergência: nosso resultado diz "Ganho" e o PNCP diz que outro levou
        "divergencia_ganho_x_concorrente": int(((com_venc.nosso_venceu == 0)
                                                 & com_venc.resultado_nosso.fillna("").str.contains("Ganho")).sum()),
        "conferidas": int((df.conferencia == "confere").sum()),
    }
    df["divergencia"] = ((df.nosso_venceu == 0) & df.resultado_nosso.fillna("").str.contains("Ganho"))
    sel = df if not etapa else (df[df.aguardando] if etapa == "aguardando" else
                                df[df.divergencia] if etapa == "divergencia" else
                                df[(df.etapa == "sem_publicacao") & ~df.aguardando] if etapa == "sem_publicacao"
                                else df[df.etapa == etapa])
    sel = sel.sort_values(["data_abertura"], ascending=False)
    itens = sel.head(limite).astype(object).where(pd.notna(sel.head(limite)), None).to_dict(orient="records")
    return {"itens": itens, "total": int(len(sel)), "contagem": contagem, "resumo": resumo,
            "calculado_em": df.calculado_em.max()}
