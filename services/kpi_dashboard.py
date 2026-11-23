"""
kpi_dashboard.py — capa da página Processos KPI (09/11/2026, pedido do Luiz).

A capa repete a linguagem da tabela dinâmica "ACOMPANHAMENTO CHECKLIST" que a
equipe já conhece (status, autorização, modalidade, indústria, analista, ano
de abertura) e acrescenta o funil captado → proposta → ganho → vendeu.

Regras conferidas contra a dinâmica (NE - LUIZ, PB, 2025–2026): 611 itens,
320 editais (= checklists distintos), R$ 753,09 mi; status idênticos.
- "Editais" = códigos de checklist distintos (é o que a dinâmica conta).
- Valor = soma de Valor Total.
- LD TIME = MÉDIA (a dinâmica usa média), em dias, arredondada na tela.
- Analista = Responsável Captação (os nomes da dinâmica).
- Autorização: s / n / ag (coluna "Autoriz.").
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from services import kpi_processos as K

COLS = ["chave", "codigo", "cnpj_dig", "uf", "cliente", "regional", "modalidade", "equipe",
        "status_checklist", "autoriz", "industria", "responsavel_captacao", "valor_total",
        "data_abertura", "data_solicitacao", "ano", "produto", "ld_time_lanc", "ld_time_lab",
        "ld_time_abertura_x_ret_lab", "cod_edital", "cod_processo", "id_erp"]
DISPUTADOS = {"Ganho", "Perdido", "Fracassado", "Desclassificado"}
ROTULO_AUTORIZ = {"s": "Sim", "n": "Não", "ag": "Aguardando"}
#: Filtros próprios da capa (além dos gerais da barra): coluna da tabela.
FILTROS = {"equipe": "equipe", "analista": "responsavel_captacao", "industria": "industria",
           "modalidade": "modalidade", "status": "status_checklist", "autoriz": "autoriz"}


def carregar(db) -> pd.DataFrame:
    K.garantir_tabelas(db)
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(f"SELECT {', '.join(COLS)} FROM kpi_checklist WHERE ativo = 1", conn)
        try:
            v = pd.read_sql_query("SELECT chave, resultado, vendeu, moleculas FROM kpi_vinculos", conn)
        except Exception:  # noqa: BLE001 — ligação ainda não calculada
            v = pd.DataFrame(columns=["chave", "resultado", "vendeu", "moleculas"])
    finally:
        conn.close()
    df = df.rename(columns={"cnpj_dig": "cnpj"}).merge(v, on="chave", how="left")
    df["valor_total"] = pd.to_numeric(df.valor_total, errors="coerce").fillna(0.0)
    df["ano"] = pd.to_numeric(df.ano, errors="coerce").astype("Int64")
    for c in ("equipe", "industria", "responsavel_captacao", "modalidade", "status_checklist"):
        df[c] = df[c].fillna("(vazio)").astype(str).str.strip()
    df["autoriz"] = df.autoriz.fillna("").astype(str).str.strip().str.lower()
    return df


def aplicar(df: pd.DataFrame, filtrar=None, de=None, ate=None, anos=None, **sel) -> pd.DataFrame:
    """Filtro geral (setor, regional, UF, cliente, produto), período de abertura,
    anos e os filtros da capa (valores separados por vírgula)."""
    if filtrar is not None:
        df = filtrar(df, "uf", "cliente", "regional", col_cnpj="cnpj", col_produto="produto", col_mol="moleculas")
    if de:
        df = df[df.data_abertura.fillna("") >= de]
    if ate:
        df = df[df.data_abertura.fillna("") <= ate + " 99"]
    if anos:
        df = df[df.ano.isin([int(a) for a in anos])]
    for nome, col in FILTROS.items():
        vals = sel.get(nome)
        if vals:
            df = df[df[col].isin(vals)]
    return df


def _sem_acento(s: pd.Series) -> pd.Series:
    import unicodedata
    return s.fillna("").astype(str).map(
        lambda t: unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper())


def _casa_busca(df: pd.DataFrame, busca: str, cols_texto: list[str], cols_digitos: list[str]) -> pd.Series:
    """Busca por palavras, em qualquer ordem e sem acento (23/11/2026: o Luiz
    procurou o checklist 35236 e não achou — a busca era um trecho exato e só
    olhava cliente, produto, código e molécula; edital, processo, CNPJ e ID ERP
    não entravam). Cada palavra tem de aparecer em algum campo; palavra com 5+
    dígitos também casa com CNPJ / processo / ID ERP só em dígitos
    ("10.246.060/0002-23" acha 10246060000223)."""
    import re
    texto = pd.Series("", index=df.index)
    for c in cols_texto:
        if c in df.columns:
            texto = texto + " " + _sem_acento(df[c])
    digitos = pd.Series("", index=df.index)
    for c in cols_digitos:
        if c in df.columns:
            digitos = digitos + " " + df[c].fillna("").astype(str).str.replace(r"\D", "", regex=True)
    ok = pd.Series(True, index=df.index)
    termos = _sem_acento(pd.Series([busca])).iloc[0].split()
    palavras = " " + texto.str.replace(r"[^A-Z0-9]+", " ", regex=True)
    for t in termos:
        m = texto.str.contains(t, regex=False)
        # abreviação da planilha: "HOSPITAL" acha "HOSP", "SECRETARIA" acha "SECRDE"
        # (palavra que começa com as 4 primeiras letras)
        if len(t) > 4 and t.isalpha():
            m |= palavras.str.contains(f" {t[:4]}", regex=False)
        d = re.sub(r"\D", "", t)
        if len(d) >= 5:
            m |= digitos.str.contains(d.lstrip("0") or d, regex=False)
        ok &= m
    return ok


def _media(s) -> float | None:
    s = pd.to_numeric(s, errors="coerce").dropna()
    return round(float(s.mean()), 1) if len(s) else None


def _grupo(df: pd.DataFrame, col: str, extra=None) -> list[dict]:
    if df.empty:
        return []
    g = df.groupby(col)
    out = pd.DataFrame({"itens": g.size(), "editais": g.codigo.nunique(), "valor": g.valor_total.sum()})
    if extra:
        grupos = {k: x for k, x in g}
        for nome, fn in extra.items():
            out[nome] = pd.Series({k: fn(x) for k, x in grupos.items()}, dtype=object)
    out = out.sort_values(["itens", "valor"], ascending=False).reset_index()
    out = out.rename(columns={col: "nome"})
    return [{k: (None if (isinstance(v, float) and v != v) else v) for k, v in r.items()}
            for r in out.to_dict(orient="records")]


def _pct(a, b) -> float | None:
    return round(100.0 * a / b, 1) if b else None


def painel(db, filtrar=None, de=None, ate=None, anos=None, hoje: date | None = None, **sel) -> dict:
    base = carregar(db)
    geral = aplicar(base, filtrar, de, ate, anos)          # para as opções dos filtros da capa
    df = aplicar(geral, None, None, None, None, **sel)
    hoje = hoje or date.today()
    n = len(df)
    proposta = int((df.status_checklist == "Proposta").sum())
    disputados = int(df.resultado.isin(DISPUTADOS).sum())
    ganhos = int((df.resultado == "Ganho").sum())
    vendeu = int((pd.to_numeric(df.vendeu, errors="coerce") == 1).sum())
    aut = df.autoriz.value_counts()
    s, nn, ag = int(aut.get("s", 0)), int(aut.get("n", 0)), int(aut.get("ag", 0))
    lim = (hoje - timedelta(days=7)).isoformat()
    parados = df[(df.status_checklist == "Solicitado") & (df.data_solicitacao.fillna("9999") <= lim)]

    ind = _grupo(df, "industria", {"sim": lambda x: _pct(int((x.autoriz == "s").sum()), len(x)),
                                   "nao": lambda x: _pct(int((x.autoriz == "n").sum()), len(x)),
                                   "aguardando": lambda x: _pct(int((x.autoriz == "ag").sum()), len(x)),
                                   "ld_lab": lambda x: _media(x.ld_time_lab),
                                   "ld_abertura_ret_lab": lambda x: _media(x.ld_time_abertura_x_ret_lab)})
    return {
        "kpis": {"itens": n, "editais": int(df.codigo.nunique()), "valor": float(df.valor_total.sum()),
                 "proposta": proposta, "pct_proposta": _pct(proposta, n),
                 "disputados": disputados, "ganhos": ganhos, "pct_ganho": _pct(ganhos, disputados),
                 "vendeu": vendeu, "pct_venda": _pct(vendeu, ganhos)},
        "funil": [{"etapa": "Captado", "itens": n}, {"etapa": "Proposta", "itens": proposta},
                  {"etapa": "Ganho", "itens": ganhos}, {"etapa": "Vendeu", "itens": vendeu}],
        "status": _grupo(df, "status_checklist"),
        "autorizacao": {"sim": s, "nao": nn, "aguardando": ag, "pct_sim": _pct(s, n), "pct_nao": _pct(nn, n),
                        "pct_aguardando": _pct(ag, n), "ld_lab": _media(df.ld_time_lab),
                        "ld_abertura_ret_lab": _media(df.ld_time_abertura_x_ret_lab)},
        "modalidade": _grupo(df, "modalidade"),
        "equipe": _grupo(df, "equipe"),
        "industria": ind,
        "analista": _grupo(df, "responsavel_captacao", {"ld_lanc": lambda x: _media(x.ld_time_lanc)}),
        "por_ano": [{"ano": int(a), "itens": int(g.shape[0]), "editais": int(g.codigo.nunique()),
                     "valor": float(g.valor_total.sum())} for a, g in df.dropna(subset=["ano"]).groupby("ano")],
        "atencao": {"solicitados_parados": int(len(parados))},
        "opcoes": {
            "anos": sorted(int(a) for a in base.ano.dropna().unique()),
            "equipe": sorted(geral.equipe.unique().tolist()),
            "analista": sorted(geral.responsavel_captacao.unique().tolist()),
            "industria": sorted(geral.industria.unique().tolist()),
            "modalidade": sorted(geral.modalidade.unique().tolist()),
            "status": sorted(geral.status_checklist.unique().tolist()),
        },
    }


def itens(db, filtrar=None, de=None, ate=None, anos=None, limite=500, offset=0, busca=None, **sel) -> dict:
    """Lista da aba Checklist — as mesmas linhas da planilha, com os mesmos filtros da capa."""
    df = aplicar(carregar(db), filtrar, de, ate, anos, **sel)
    if busca:
        df = df[_casa_busca(df, busca, ["cliente", "produto", "codigo", "moleculas", "cod_edital",
                                        "cod_processo", "industria", "id_erp"], ["cnpj", "cod_processo", "id_erp"])]
    df = df.sort_values("data_abertura", ascending=False, na_position="last")
    if busca:   # o checklist/edital digitado exatamente vem primeiro
        alvo = busca.strip()
        exato = (df.codigo.astype(str) == alvo) | (df.cod_edital.fillna("").astype(str) == alvo)
        df = pd.concat([df[exato], df[~exato]])
    cols = ["chave", "codigo", "cliente", "uf", "regional", "modalidade", "equipe", "status_checklist",
            "autoriz", "industria", "produto", "responsavel_captacao", "valor_total", "data_abertura",
            "data_solicitacao", "resultado", "vendeu"]
    page = df[cols].iloc[offset:offset + limite]
    page = page.astype(object).where(pd.notna(page), None)
    return {"total": int(len(df)), "valor_total": float(df.valor_total.sum()),
            "itens": page.to_dict(orient="records")}


# ── Agenda proposta ─────────────────────────────────────────────────────────

COLS_PR = ["chave", "cod_proposta", "checklist_origem", "cliente", "uf", "regional", "modalidade",
           "equipe_responsavel", "responsavel_captacao", "status", "status_item", "nome_item", "fabricante",
           "edital", "data_sessao", "ano", "subtotal", "valor_final", "concorrente", "colocacao_conc",
           "valor_final_conc", "marca_conc"]
FILTROS_PR = {"equipe": "equipe_responsavel", "analista": "responsavel_captacao", "industria": "fabricante",
              "modalidade": "modalidade", "status": "status", "resultado": "status_item"}


def carregar_pr(db) -> pd.DataFrame:
    K.garantir_tabelas(db)
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(f"SELECT {', '.join(COLS_PR)} FROM kpi_proposta WHERE ativo = 1", conn)
        cl = pd.read_sql_query("SELECT DISTINCT codigo, cnpj_dig AS cnpj FROM kpi_checklist", conn)
    finally:
        conn.close()
    df["codigo"] = df.checklist_origem.astype(str).str.replace(r"\.0$", "", regex=True)
    cl["codigo"] = cl.codigo.astype(str)
    df = df.merge(cl.drop_duplicates("codigo"), on="codigo", how="left")
    df["subtotal"] = pd.to_numeric(df.subtotal, errors="coerce").fillna(0.0)
    df["ano"] = pd.to_numeric(df.ano, errors="coerce").astype("Int64")
    for c in ("equipe_responsavel", "responsavel_captacao", "modalidade", "status", "status_item", "fabricante"):
        df[c] = df[c].fillna("(vazio)").astype(str).str.strip()
    df["produto"] = df.nome_item
    df["moleculas"] = None
    return df


def proposta(db, filtrar=None, de=None, ate=None, anos=None, limite=500, busca=None, **sel) -> dict:
    df = carregar_pr(db)
    if filtrar is not None:
        df = filtrar(df, "uf", "cliente", "regional", col_cnpj="cnpj", col_produto="produto")
    if de:
        df = df[df.data_sessao.fillna("") >= de]
    if ate:
        df = df[df.data_sessao.fillna("") <= ate + " 99"]
    if anos:
        df = df[df.ano.isin([int(a) for a in anos])]
    geral = df
    for nome, col in FILTROS_PR.items():
        if sel.get(nome):
            df = df[df[col].isin(sel[nome])]
    if busca:
        df = df[_casa_busca(df.assign(cod_proposta=df.cod_proposta.astype(str), checklist_origem=df.codigo),
                            busca, ["cliente", "nome_item", "edital", "cod_proposta", "checklist_origem",
                                    "concorrente", "fabricante"], ["cnpj"])]
    disputados = df[df.status_item.isin(DISPUTADOS)]
    ganhos = df[df.status_item == "Ganho"]
    perdidos = df[df.status_item == "Perdido"]
    st = df.drop_duplicates("cod_proposta").status.value_counts()
    conc = perdidos[perdidos.concorrente.fillna("").str.strip() != ""]
    top = (conc.groupby(conc.concorrente.str.strip().str.upper())
               .agg(itens=("chave", "size"), propostas=("cod_proposta", "nunique"))
               .sort_values("itens", ascending=False).head(15).reset_index()
               .rename(columns={"concorrente": "nome"}))
    fab = _grupo_pr(df)
    lista = df.sort_values("data_sessao", ascending=False, na_position="last")
    cols = ["chave", "cod_proposta", "checklist_origem", "cliente", "uf", "modalidade", "status", "status_item",
            "nome_item", "fabricante", "edital", "data_sessao", "subtotal", "valor_final", "concorrente",
            "valor_final_conc"]
    page = lista[cols].head(limite)
    page = page.astype(object).where(pd.notna(page), None)
    return {
        "kpis": {"propostas": int(df.cod_proposta.nunique()), "itens": int(len(df)),
                 "disputados": int(len(disputados)), "ganhos": int(len(ganhos)),
                 "perdidos": int(len(perdidos)), "fracassados": int((df.status_item == "Fracassado").sum()),
                 "pct_ganho": _pct(len(ganhos), len(disputados)),
                 "valor_ganho": float(ganhos.subtotal.sum()), "valor_disputado": float(disputados.subtotal.sum())},
        "status": [{"nome": k, "propostas": int(v)} for k, v in st.items()],
        "resultado": [{"nome": k, "itens": int(v), "valor": float(df[df.status_item == k].subtotal.sum())}
                      for k, v in df.status_item.value_counts().items()],
        "concorrentes": top.to_dict(orient="records"),
        "fabricante": fab,
        "opcoes": {"equipe": sorted(geral.equipe_responsavel.unique().tolist()),
                   "analista": sorted(geral.responsavel_captacao.unique().tolist()),
                   "industria": sorted(geral.fabricante.unique().tolist()),
                   "modalidade": sorted(geral.modalidade.unique().tolist()),
                   "status": sorted(geral.status.unique().tolist()),
                   "resultado": sorted(geral.status_item.unique().tolist())},
        "total": int(len(df)), "itens": page.to_dict(orient="records"),
    }


def _grupo_pr(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    out = []
    for nome, g in df.groupby("fabricante"):
        d = int(g.status_item.isin(DISPUTADOS).sum())
        gan = int((g.status_item == "Ganho").sum())
        out.append({"nome": nome, "itens": int(len(g)), "disputados": d, "ganhos": gan,
                    "pct_ganho": _pct(gan, d), "valor_ganho": float(g[g.status_item == "Ganho"].subtotal.sum())})
    return sorted(out, key=lambda x: -x["itens"])


# ── Procurar processo nas duas agendas (23/11/2026) ─────────────────────────

def _limpo(df: pd.DataFrame) -> list[dict]:
    return df.astype(object).where(pd.notna(df), None).to_dict(orient="records")


def procurar(db, busca: str, filtrar=None, incluir_fora=False, limite=100) -> dict:
    """Uma busca só para a agenda checklist E a agenda proposta (pedido do
    Luiz: "preciso achar todos os processos que estão na planilha").

    Devolve um grupo por checklist (= processo captado), com os itens do
    checklist e as propostas que saíram dele. A palavra pode casar em qualquer
    lado (cliente, produto, edital, processo, CNPJ, nº do checklist, nº da
    proposta, concorrente...): o grupo vem inteiro. Proposta cujo checklist não
    está na planilha vira grupo próprio. `incluir_fora`: também itens que
    saíram da planilha."""
    if not busca or not busca.strip():
        return {"total": 0, "grupos": []}
    K.garantir_tabelas(db)
    where = "" if incluir_fora else "WHERE ativo = 1"
    conn = db.get_connection()
    try:
        cl = pd.read_sql_query(f"""SELECT chave, codigo, cnpj_dig AS cnpj, uf, regional, cliente, id_erp, modalidade,
                   equipe, cod_edital, cod_processo, data_abertura, data_lancamento, status_checklist, autoriz,
                   seq, id_item, produto, industria, valor_total, responsavel_captacao, ativo
                   FROM kpi_checklist {where}""", conn)
        pr = pd.read_sql_query(f"""SELECT chave, cod_proposta, checklist_origem, cliente, uf, regional, modalidade,
                   status, status_item, nome_item, fabricante, edital, processo, data_sessao, sequenc_edital,
                   id_item, subtotal, concorrente, ativo FROM kpi_proposta {where}""", conn)
    finally:
        conn.close()
    cl["codigo"] = cl.codigo.astype(str)
    pr["codigo"] = pr.checklist_origem.astype(str).str.replace(r"\.0$", "", regex=True)
    pr = pr.merge(cl.drop_duplicates("codigo")[["codigo", "cnpj"]], on="codigo", how="left")
    cl["moleculas"] = None
    if filtrar is not None:
        cl = filtrar(cl, "uf", "cliente", "regional", col_cnpj="cnpj", col_produto="produto")
        pr = filtrar(pr.assign(produto=pr.nome_item), "uf", "cliente", "regional", col_cnpj="cnpj",
                     col_produto="produto")
    m_cl = _casa_busca(cl, busca, ["cliente", "produto", "codigo", "cod_edital", "cod_processo", "industria",
                                   "id_erp", "modalidade"], ["cnpj", "cod_processo", "id_erp"])
    m_pr = _casa_busca(pr.assign(cod_proposta=pr.cod_proposta.astype(str)), busca,
                       ["cliente", "nome_item", "codigo", "cod_proposta", "edital", "processo", "concorrente",
                        "fabricante", "modalidade"], ["cnpj", "processo"])
    codigos = set(cl[m_cl].codigo) | set(pr[m_pr].codigo)
    # 23/11/2026: marca o item que casou — num pregão de 40 itens a tela mostra
    # primeiro os que bateram ("invega" no meio do pregão do HGF) e recolhe o resto
    cl, pr = cl.assign(casou=m_cl.values), pr.assign(casou=m_pr.values)
    cl, pr = cl[cl.codigo.isin(codigos)], pr[pr.codigo.isin(codigos)]
    alvo = busca.strip()
    grupos = []
    for cod in codigos:
        c = cl[cl.codigo == cod].sort_values("seq")
        p = pr[pr.codigo == cod].sort_values(["cod_proposta", "sequenc_edital"])
        base = c.iloc[0] if len(c) else p.iloc[0]
        props = []
        for cp, g in p.groupby("cod_proposta", sort=False):
            props.append({"cod_proposta": str(cp), "status": g.status.iloc[0], "data_sessao": g.data_sessao.iloc[0],
                          "edital": g.edital.iloc[0],
                          "itens": _limpo(g[["chave", "sequenc_edital", "id_item", "nome_item", "status_item",
                                             "subtotal", "concorrente", "ativo", "casou"]])})
        exato = cod == alvo or any(pp["cod_proposta"] == alvo for pp in props) or \
            (len(c) and str(c.cod_edital.iloc[0]) == alvo)
        grupos.append({
            "codigo": cod, "exato": bool(exato),
            "fase": "proposta" if props else "checklist",
            "cliente": base.cliente, "uf": base.uf, "modalidade": base.modalidade,
            "cod_edital": (c.cod_edital.iloc[0] if len(c) else base.edital),
            "cod_processo": (c.cod_processo.iloc[0] if len(c) else base.processo),
            "data_abertura": c.data_abertura.iloc[0] if len(c) else None,
            "equipe": c.equipe.iloc[0] if len(c) else None,
            "valor_total": float(pd.to_numeric(c.valor_total, errors="coerce").fillna(0).sum()),
            "sem_checklist": not len(c),
            "checklist": _limpo(c[["chave", "seq", "id_item", "produto", "status_checklist", "autoriz",
                                   "industria", "valor_total", "ativo", "casou"]]),
            "propostas": props,
        })
    grupos.sort(key=lambda g: (not g["exato"], -(int(str(g["data_abertura"] or "0000-00-00")[:10].replace("-", "")))))
    return {"total": len(grupos), "grupos": grupos[:limite],
            "por_fase": {"checklist": sum(g["fase"] == "checklist" for g in grupos),
                         "proposta": sum(g["fase"] == "proposta" for g in grupos)}}
