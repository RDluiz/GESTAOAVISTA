"""Consultas da aba Mercado. Lê só o banco local (tabelas dp_*); nunca a rede.

Valores:
- PB: valor EMPENHADO. A anulação (outro documento) entra com sinal negativo.
  Pago = maior entre o pago informado no empenho e a soma das autorizações de
  pagamento ligadas a ele (mesmo fornecedor e número, data >= empenho).
- CE: valor CONTRATADO; pago = acumulado do contrato. Compras RESCINDIDAS
  ficam fora do mercado e são contadas à parte.
- MA e ES: valor EMPENHADO; pago = soma das ordens bancárias do empenho.
Os estados não se somam: as bases são diferentes. O resumo vem por estado.
"""
from __future__ import annotations

import json
import time

import pandas as pd

from . import repositorio
from .comum import CNPJ_ONCOPROD_RAIZ, norm

#: Catálogo da carteira em memória por processo. `carregar_catalogo` compila
#: ~35 mil termos a cada chamada; a tela do plano chama isso a cada requisição.
#: TTL curto: importação de produto/contrato aparece em até 60 s.
_CAT_CACHE: dict = {}
_CAT_TTL_S = 60.0


def _catalogo(db):
    chave = getattr(db, "db_path", None) or str(id(db))
    agora = time.monotonic()
    item = _CAT_CACHE.get(chave)
    if item and agora - item[0] < _CAT_TTL_S:
        return item[1]
    cat = repositorio.carregar_catalogo(db)
    _CAT_CACHE[chave] = (agora, cat)
    return cat


def esquecer_catalogo() -> None:
    """Invalida o catálogo em memória (após importar produtos/contratos)."""
    _CAT_CACHE.clear()


BASE = {"PB": "empenhado", "CE": "contratado"}
ORGAO = {"PB": "Secretaria de Estado da Saúde", "CE": "Secretaria da Saúde e hospitais estaduais",
         "MA": "Fundo Estadual de Saúde e SES", "ES": "Saúde (SESA, Fundo e hospitais)",
         "SC": "Secretaria de Estado da Saúde", "PE": "Saúde (Fundo e hospitais) — sem mês, ano em janeiro",
         "MG": "FES, FHEMIG, FUNED e Hemominas — sem descrição do produto",
         "RJ": "Função Saúde (TCE-RJ) — sem nome nem descrição", "PI": "Secretaria/Fundo de Saúde — sem descrição",
         "GO": "Fundo Estadual de Saúde", "BA": "Saúde (SESAB, Fundo e hospitais)"}


def _lista(v) -> list:
    if v is None or v == "":
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v).split(",") if x.strip()]


def normalizar_filtros(f: dict | None) -> dict:
    f = dict(f or {})
    return {
        "uf": [u.upper() for u in _lista(f.get("uf"))] or ["PB"],
        "data_ini": (f.get("data_ini") or "")[:10],
        "data_fim": (f.get("data_fim") or "")[:10],
        "molecula": [norm(m) for m in _lista(f.get("molecula"))],
        "laboratorio": norm(f.get("laboratorio") or ""),
        "marca": norm(f.get("marca") or ""),
        "fornecedor": norm(f.get("fornecedor") or ""),
        "so_carteira": str(f.get("so_carteira", "")).lower() in ("1", "true", "sim", "on"),
    }


def _carregar(db, f: dict) -> pd.DataFrame:
    repositorio.garantir_tabelas(db)
    sql = ["SELECT uf, tipo, data, ano_mes, fornecedor_raiz, fornecedor_nome, fornecedor_cnpj, descricao,",
           "num_empenho, situacao, valor, valor_pago, moleculas, marca, chave,",
           "rateio_json, rateio_base, rateio_estimado",
           "FROM dp_compras WHERE medicamento=1"]
    params = []
    sql.append("AND uf IN (%s)" % ",".join("?" * len(f["uf"])))
    params += f["uf"]
    if f["data_ini"]:
        sql.append("AND data >= ?")
        params.append(f["data_ini"])
    if f["data_fim"]:
        sql.append("AND data <= ?")
        params.append(f["data_fim"])
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(" ".join(sql), conn, params=params)
        pags = pd.read_sql_query(
            "SELECT uf, fornecedor_raiz, num_empenho, data, valor FROM dp_pagamentos WHERE uf IN (%s)"
            % ",".join("?" * len(f["uf"])), conn, params=f["uf"])
    finally:
        conn.close()
    if df.empty:
        return df
    df["rescindido"] = df["situacao"].fillna("").str.upper().eq("RESCINDIDO")
    df["valor_liq"] = df["valor"].where(df["tipo"] != "anulacao", -df["valor"])
    df["pago_calc"] = df["valor_pago"].fillna(0.0)
    df.loc[df["tipo"] == "anulacao", "pago_calc"] = 0.0
    if not pags.empty:
        emp = df[df["tipo"] == "empenho"][["uf", "fornecedor_raiz", "num_empenho", "data", "chave"]].copy()
        if not emp.empty:
            emp["data"] = pd.to_datetime(emp["data"], errors="coerce")
            p = pags.copy()
            p["data"] = pd.to_datetime(p["data"], errors="coerce")
            emp = emp.dropna(subset=["data"]).sort_values("data")
            p = p.dropna(subset=["data"]).sort_values("data")
            lig = pd.merge_asof(p, emp, on="data", by=["uf", "fornecedor_raiz", "num_empenho"], direction="backward")
            soma = lig.dropna(subset=["chave"]).groupby("chave")["valor"].sum()
            df["pago_calc"] = df[["pago_calc"]].join(df["chave"].map(soma).rename("ap")).max(axis=1)
    # filtros de texto
    if f["fornecedor"]:
        alvo = f["fornecedor"]
        df = df[df["fornecedor_raiz"].eq(alvo) | df["fornecedor_nome"].fillna("").map(norm).str.contains(alvo, regex=False)]
    if f["marca"]:
        df = df[df["marca"].fillna("").str.contains(f["marca"], regex=False)]
    return df


def _explodir(df: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por molécula, com a fração gravada no rateio.

    A fração vem de `dp_compras.rateio_json` (valor por item, preço de
    referência ou divisão igual). Sem JSON válido, cai na divisão igual.
    """
    d = df[df["moleculas"].fillna("") != ""].copy()
    if d.empty:
        return d.assign(molecula=pd.Series(dtype=str), fracao=pd.Series(dtype=float))
    d["molecula"] = d["moleculas"].str.split("|")
    d["n_mol"] = d["molecula"].str.len()
    d = d.explode("molecula")

    def _frac(row):
        try:
            f = json.loads(row.get("rateio_json") or "{}").get("fracoes") or {}
            f = {str(k): float(v) for k, v in f.items()}
        except (TypeError, ValueError, AttributeError):
            f = {}
        n = int(row.get("n_mol") or 1)
        return float(f.get(str(row["molecula"]), 1 / n)) if n else 1.0

    d["fracao"] = d.apply(_frac, axis=1)
    for c in ("valor_liq", "pago_calc"):
        d[c] = d[c] * d["fracao"]
    return d


def _filtrar_moleculas(df: pd.DataFrame, f: dict, cat) -> pd.DataFrame:
    """Aplica molécula / laboratório / só carteira. Devolve (linhas, por molécula)."""
    alvo = set(f["molecula"])
    if f["laboratorio"]:
        do_lab = {m for m, labs in cat.laboratorio.items() if any(f["laboratorio"] in l for l in labs)}
        alvo = (alvo & do_lab) if alvo else do_lab
        if not alvo:
            alvo = {"__nenhuma__"}
    exp = _explodir(df)
    if alvo:
        exp = exp[exp["molecula"].isin(alvo)]
        df = df[df["chave"].isin(set(exp["chave"]))]
    elif f["so_carteira"]:
        df = df[df["moleculas"].fillna("") != ""]
    return df, exp


def _nomes_globais(db) -> dict:
    """Nome por raiz de CNPJ em qualquer estado: o RJ (TCE) não traz o nome."""
    conn = db.get_connection()
    try:
        return {r: (n or "").strip() for r, n in conn.execute(
            "SELECT fornecedor_raiz, MAX(fornecedor_nome) FROM dp_compras "
            "WHERE fornecedor_raiz<>'' AND COALESCE(fornecedor_nome,'')<>'' GROUP BY fornecedor_raiz")}
    except Exception:  # noqa: BLE001
        return {}
    finally:
        conn.close()


def _nomes(df: pd.DataFrame) -> dict:
    if df.empty:
        return {}
    df = df[df["fornecedor_nome"].fillna("").str.strip() != ""]
    return (df.groupby(["fornecedor_raiz", "fornecedor_nome"]).size().reset_index(name="n")
              .sort_values("n").drop_duplicates("fornecedor_raiz", keep="last")
              .set_index("fornecedor_raiz")["fornecedor_nome"].str.strip().to_dict())


def _pode_resumo_sql(f: dict) -> bool:
    """O caminho SQL cobre UF/período/molécula/laboratório/'só carteira'.
    Marca e fornecedor continuam no caminho detalhado."""
    return not (f["marca"] or f["fornecedor"])


def _resumo_sql(db, f: dict, alvo: list[str] | None = None) -> dict:
    """Resumo por UF em SQL puro, sem carregar a base no pandas.

    Medido em 28/10/2026 com 186 mil compras (11 UFs simuladas): p95 ~178 ms
    sem filtro de molécula. Com `alvo`, a fração de cada compra vem do
    `rateio_json` (ou da divisão igual, se a compra ainda não tiver rateio).
    """
    repositorio.garantir_tabelas(db)
    args = []
    if alvo:
        sql = ["WITH alvo(m) AS (VALUES " + ",".join("(?)" for _ in alvo) + "), base AS ("]
        args += list(alvo)
        sql += [
            "SELECT uf, fornecedor_raiz, valor_full*frac v, pago_full*frac pago, compra,",
            "resc_full*frac resc,",
            "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
            "AND instr(moleculas,'|')>0 THEN 1 ELSE 0 END rateada,",
            "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
            "AND instr(moleculas,'|')>0 THEN valor_full ELSE 0 END rateada_valor,",
            "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
            "AND instr(moleculas,'|')>0 AND rateio_base='preco_referencia' THEN 1 ELSE 0 END rateada_preco,",
            "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
            "AND instr(moleculas,'|')>0 AND rateio_base='igual' THEN 1 ELSE 0 END rateada_igual",
            "FROM (SELECT c.uf uf, c.fornecedor_raiz fornecedor_raiz,",
            "(CASE WHEN c.tipo='anulacao' THEN -c.valor ELSE c.valor END) valor_full,",
            "(CASE WHEN c.tipo='anulacao' THEN 0 ELSE COALESCE(c.pago_calc,c.valor_pago,0) END) pago_full,",
            "(CASE WHEN c.tipo!='anulacao' THEN 1 ELSE 0 END) compra,",
            "(CASE WHEN c.situacao='RESCINDIDO' THEN c.valor ELSE 0 END) resc_full,",
            "c.tipo tipo, c.moleculas moleculas, c.rateio_estimado rateio_estimado,",
            "c.rateio_base rateio_base,",
            "(SELECT SUM(COALESCE(json_extract(c.rateio_json, '$.fracoes.\"'||a.m||'\"'),",
            "1.0/(length(c.moleculas)-length(replace(c.moleculas,'|',''))+1)))",
            "FROM alvo a WHERE instr('|'||c.moleculas||'|','|'||a.m||'|')>0) frac",
            "FROM dp_compras c WHERE c.medicamento=1",
            "AND EXISTS (SELECT 1 FROM alvo a WHERE instr('|'||c.moleculas||'|','|'||a.m||'|')>0)"]
    else:
        sql = ["WITH base AS (",
               "SELECT uf, fornecedor_raiz,",
               "CASE WHEN tipo='anulacao' THEN -valor ELSE valor END v,",
               "CASE WHEN tipo='anulacao' THEN 0 ELSE COALESCE(pago_calc, valor_pago, 0) END pago,",
               "CASE WHEN tipo!='anulacao' THEN 1 ELSE 0 END compra,",
               "CASE WHEN situacao='RESCINDIDO' THEN valor ELSE 0 END resc,",
               "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
               "AND instr(moleculas,'|')>0 THEN 1 ELSE 0 END rateada,",
               "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
               "AND instr(moleculas,'|')>0 THEN valor ELSE 0 END rateada_valor,",
               "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
               "AND instr(moleculas,'|')>0 AND rateio_base='preco_referencia' THEN 1 ELSE 0 END rateada_preco,",
               "CASE WHEN tipo!='anulacao' AND COALESCE(rateio_estimado,1)=1 "
               "AND instr(moleculas,'|')>0 AND rateio_base='igual' THEN 1 ELSE 0 END rateada_igual",
               "FROM dp_compras WHERE medicamento=1"]
    prefixo = "c." if alvo else ""
    if f["uf"]:
        sql.append("AND %suf IN (%s)" % (prefixo, ",".join("?" * len(f["uf"]))))
        args += f["uf"]
    if f["data_ini"]:
        sql.append("AND %sano_mes>=? AND %sdata>=?" % (prefixo, prefixo))
        args += [f["data_ini"][:7], f["data_ini"]]
    if f["data_fim"]:
        sql.append("AND %sano_mes<=? AND %sdata<=?" % (prefixo, prefixo))
        args += [f["data_fim"][:7], f["data_fim"]]
    if f["so_carteira"]:
        sql.append("AND %smoleculas<>''" % prefixo)
    if alvo:
        sql.append(") AS x")
    sql += [
        "), por_forn AS (",
        "SELECT uf, fornecedor_raiz, SUM(v) v, SUM(pago) pago, SUM(compra) compras,",
        "SUM(resc) resc, SUM(rateada) rateada, SUM(rateada_valor) rateada_valor,",
        "SUM(rateada_preco) rateada_preco, SUM(rateada_igual) rateada_igual",
        "FROM base GROUP BY uf, fornecedor_raiz",
        "), ranking AS (",
        "SELECT uf, fornecedor_raiz, v, pago, compras, resc, rateada, rateada_valor,",
        "rateada_preco, rateada_igual,",
        "ROW_NUMBER() OVER (PARTITION BY uf ORDER BY v DESC) pos",
        "FROM por_forn WHERE v>0",
        ")",
        "SELECT uf, ROUND(SUM(v),2) mercado,",
        "ROUND(SUM(CASE WHEN fornecedor_raiz='04307650' THEN v ELSE 0 END),2) oncoprod,",
        "ROUND(SUM(CASE WHEN fornecedor_raiz='04307650' THEN pago ELSE 0 END),2) oncoprod_pago,",
        "MAX(CASE WHEN fornecedor_raiz='04307650' THEN pos END) posicao,",
        "COUNT(*) fornecedores, SUM(compras) compras, ROUND(SUM(pago),2) pago,",
        "ROUND(SUM(resc),2) rescindido, SUM(rateada) rateio_nes,",
        "ROUND(SUM(rateada_valor),2) rateio_valor,",
        "SUM(rateada_preco) rateio_preco, SUM(rateada_igual) rateio_igual",
        "FROM ranking GROUP BY uf ORDER BY uf",
    ]
    conn = db.get_connection()
    try:
        rows = conn.execute(" ".join(sql), args).fetchall()
    finally:
        conn.close()
    resumo, rateio = [], {"nes": 0, "valor": 0.0, "bases": {}}
    dados = {r[0]: r for r in rows}
    for uf in f["uf"]:
        r = dados.get(uf)
        if r is None:
            resumo.append({
                "uf": uf, "base": BASE.get(uf, "empenhado"), "orgao": ORGAO.get(uf, ""),
                "mercado": 0.0, "pago": 0.0, "oncoprod": 0.0, "oncoprod_pago": 0.0,
                "participacao": None, "posicao": None, "fornecedores": 0, "compras": 0,
                "rescindido": 0.0})
            continue
        (_, mercado, oncoprod, oncoprod_pago, posicao, fornecedores, compras,
         pago, rescindido, r_nes, r_valor, r_preco, r_igual) = r
        mercado, oncoprod, pago = float(mercado or 0), float(oncoprod or 0), float(pago or 0)
        resumo.append({
            "uf": uf, "base": BASE.get(uf, "empenhado"), "orgao": ORGAO.get(uf, ""),
            "mercado": round(mercado, 2), "pago": round(pago, 2),
            "oncoprod": round(oncoprod, 2), "oncoprod_pago": round(float(oncoprod_pago or 0), 2),
            "participacao": round(oncoprod / mercado, 4) if mercado else None,
            "posicao": int(posicao) if posicao else None,
            "fornecedores": int(fornecedores or 0), "compras": int(compras or 0),
            "rescindido": round(float(rescindido or 0), 2)})
        rateio["nes"] += int(r_nes or 0)
        rateio["valor"] = round(rateio["valor"] + float(r_valor or 0), 2)
        if r_preco:
            rateio["bases"]["preco_referencia"] = rateio["bases"].get("preco_referencia", 0) + int(r_preco)
        if r_igual:
            rateio["bases"]["igual"] = rateio["bases"].get("igual", 0) + int(r_igual)
    return {"filtros": f, "resumo": resumo, "serie": [], "fornecedores": [], "moleculas": [],
            "avisos": _avisos(db, f), "rescindidos": [], "rateio": rateio}


def painel(db, filtros: dict | None = None, limite: int = 30, resumo_apenas: bool = False) -> dict:
    f = normalizar_filtros(filtros)
    vazio = {"filtros": f, "resumo": [], "serie": [], "fornecedores": [], "moleculas": [],
             "avisos": _avisos(db, f), "rescindidos": [],
             "rateio": {"nes": 0, "valor": 0.0, "bases": {}}}
    if resumo_apenas and _pode_resumo_sql(f):
        alvo = None
        if f["molecula"] or f["laboratorio"]:
            cat = _catalogo(db)
            if f["laboratorio"]:
                do_lab = {m for m, labs in cat.laboratorio.items()
                          if any(f["laboratorio"] in l for l in labs)}
                alvo = sorted(set(f["molecula"]) & do_lab) if f["molecula"] else sorted(do_lab)
            else:
                alvo = sorted(set(f["molecula"]))
            if not alvo:
                return vazio
        try:
            return _resumo_sql(db, f, alvo)
        except Exception:  # noqa: BLE001 — cai no caminho detalhado
            pass
    cat = _catalogo(db)
    base = _carregar(db, f)
    if base.empty:
        return vazio
    df, exp = _filtrar_moleculas(base, f, cat)
    resc = df[df["rescindido"]]
    exp_resc = exp[exp["rescindido"]] if not exp.empty else exp
    df = df[~df["rescindido"]]
    exp = exp[~exp["rescindido"]] if not exp.empty else exp

    # Filtro de molécula/laboratório: o valor é o da MOLÉCULA, não o da compra
    # inteira. `_explodir` divide o valor entre as moléculas da descrição; usar
    # `df` aqui faria o cartão "Mercado" mostrar também as outras moléculas da
    # mesma compra e o filtro parecer que não funcionou (medido em 28/10/2026:
    # TOCILIZUMABE + OCRELIZUMABE na mesma NE de R$ 2,76 mi na PB).
    valor = exp if (f["molecula"] or f["laboratorio"]) else df

    # NEs com mais de uma molécula cujo rateio é estimado (preço de referência
    # ou divisão igual). O cartão mostra quantas e o valor delas.
    rateio = {"nes": 0, "valor": 0.0, "bases": {}}
    if not df.empty:
        multi = df["moleculas"].fillna("").str.contains("|", regex=False)
        est = df["rateio_estimado"].fillna(1).astype(int).eq(1) if "rateio_estimado" in df else multi
        # A anulação é outro documento da mesma NE; conta a NE uma vez.
        afetadas = df[multi & est & (df["tipo"] != "anulacao")]
        if not afetadas.empty:
            rateio = {
                "nes": int(len(afetadas)),
                "valor": round(float(afetadas["valor_liq"].sum()), 2),
                "bases": {str(k): int(v) for k, v in
                          afetadas["rateio_base"].fillna("").value_counts().items()},
            }

    resumo = []
    for uf in f["uf"]:
        d = df[df["uf"] == uf]
        v = valor[valor["uf"] == uf]
        por = v.groupby("fornecedor_raiz")["valor_liq"].sum().sort_values(ascending=False)
        on = float(por.get(CNPJ_ONCOPROD_RAIZ, 0.0))
        tot = float(v["valor_liq"].sum())
        posicao = int(list(por.index).index(CNPJ_ONCOPROD_RAIZ)) + 1 if CNPJ_ONCOPROD_RAIZ in por.index else None
        # O rescindido não entra no mercado; com filtro de molécula, vale a
        # parte da molécula (exp_resc), não a nota inteira.
        if f["molecula"] or f["laboratorio"]:
            resc_val = float(exp_resc.loc[exp_resc["uf"] == uf, "valor_liq"].sum())
        else:
            resc_val = float(resc.loc[resc["uf"] == uf, "valor_liq"].sum())
        resumo.append({
            "uf": uf, "base": BASE.get(uf, "empenhado"), "orgao": ORGAO.get(uf, ""),
            "mercado": round(tot, 2), "pago": round(float(v["pago_calc"].sum()), 2),
            "oncoprod": round(on, 2),
            "oncoprod_pago": round(float(v.loc[v["fornecedor_raiz"] == CNPJ_ONCOPROD_RAIZ, "pago_calc"].sum()), 2),
            "participacao": round(on / tot, 4) if tot else None, "posicao": posicao,
            "fornecedores": int((por > 0).sum()), "compras": int((d["tipo"] != "anulacao").sum()),
            "rescindido": round(resc_val, 2)})

    avisos = _avisos(db, f)
    if resumo_apenas:
        # "Todos os estados" só precisa do comparativo; não monta ranking nem
        # série, que somariam bases diferentes (empenhado x contratado).
        return {"filtros": f, "resumo": resumo, "serie": [], "fornecedores": [], "moleculas": [],
                "avisos": avisos, "rescindidos": [], "rateio": rateio}

    nomes = {**_nomes_globais(db), **_nomes(base)}

    if not valor.empty:
        serie = (valor.assign(nos=valor["fornecedor_raiz"].eq(CNPJ_ONCOPROD_RAIZ))
                   .groupby("ano_mes").apply(lambda g: pd.Series({
                       "mercado": round(float(g["valor_liq"].sum()), 2),
                       "oncoprod": round(float(g.loc[g["nos"], "valor_liq"].sum()), 2)}))
                   .reset_index().sort_values("ano_mes"))
    else:
        serie = pd.DataFrame(columns=["ano_mes", "mercado", "oncoprod"])

    if not valor.empty:
        g = valor.groupby("fornecedor_raiz").agg(valor=("valor_liq", "sum"), pago=("pago_calc", "sum"))
        # Contagem de compras é por compra única (df), não por molécula.
        compras_raiz = df.groupby("fornecedor_raiz")["tipo"].apply(lambda s: int((s != "anulacao").sum()))
        g["compras"] = compras_raiz.reindex(g.index).fillna(0).astype(int)
        g = g[g["valor"] > 0.005].sort_values("valor", ascending=False)
    else:
        g = pd.DataFrame(columns=["valor", "pago", "compras"])
    top_mol = {}
    if not exp.empty:
        tm = exp.groupby(["fornecedor_raiz", "molecula"])["valor_liq"].sum().reset_index()
        tm = tm[tm["valor_liq"] > 0].sort_values("valor_liq", ascending=False)
        top_mol = tm.groupby("fornecedor_raiz")["molecula"].apply(lambda s: ", ".join(s.head(3))).to_dict()
    fornecedores = []
    for pos, (r, row) in enumerate(g.iterrows(), start=1):
        if pos > limite and r != CNPJ_ONCOPROD_RAIZ:
            continue
        fornecedores.append({"posicao": pos, "raiz": r, "nome": nomes.get(r, r),
                             "nos": r == CNPJ_ONCOPROD_RAIZ, "valor": round(float(row["valor"]), 2),
                             "pago": round(float(row["pago"]), 2), "compras": int(row["compras"]),
                             "principais": top_mol.get(r, "")})

    moleculas = []
    if not exp.empty:
        for mol, d in exp.groupby("molecula"):
            por = d.groupby("fornecedor_raiz")["valor_liq"].sum()
            por = por[por > 0.005]
            if por.empty:
                continue
            on = float(por.get(CNPJ_ONCOPROD_RAIZ, 0.0))
            outros = por.drop(CNPJ_ONCOPROD_RAIZ, errors="ignore").sort_values(ascending=False)
            moleculas.append({
                "molecula": mol, "total": round(float(por.sum()), 2), "oncoprod": round(on, 2),
                "concorrentes": round(float(outros.sum()), 2),
                "participacao": round(on / float(por.sum()), 4),
                "lider": nomes.get(outros.index[0], outros.index[0]) if len(outros) else "",
                "lider_raiz": outros.index[0] if len(outros) else "",
                "valor_lider": round(float(outros.iloc[0]), 2) if len(outros) else 0.0,
                "fornecedores": int(len(por)),
                "laboratorios": ", ".join(sorted(cat.laboratorio.get(mol, set())))})
        moleculas.sort(key=lambda m: m["concorrentes"], reverse=True)
        moleculas = moleculas[:max(limite, 50)]

    rescindidos = [{"uf": r["uf"], "data": r["data"], "fornecedor": r["fornecedor_nome"], "valor": round(float(r["valor"]), 2),
                    "descricao": r["descricao"][:160]} for _, r in resc.sort_values("valor", ascending=False).head(20).iterrows()]
    return {"filtros": f, "resumo": resumo, "serie": serie.to_dict("records"), "fornecedores": fornecedores,
            "moleculas": moleculas, "avisos": avisos, "rescindidos": rescindidos, "rateio": rateio}


def _filtrar_busca(df: pd.DataFrame, busca: str) -> pd.DataFrame:
    """Busca livre da lista de compras (23/11/2026, pedido do Luiz).

    Procura em empresa (nome e raiz do CNPJ), moléculas, marca e DESCRIÇÃO,
    sem acento e sem caixa. Cada palavra digitada precisa aparecer em algum
    desses campos ("dipirona sodica" acha "DIPIRONA, FRASCO ... SODICA"). A
    descrição entra de propósito: várias compras chegam com a coluna de
    molécula vazia (ex.: DEFERIPRONA, fora da carteira) e só a descrição diz
    o que foi comprado. Vale só para a lista; o painel não usa.
    """
    palavras = norm(busca).split()
    if not palavras or df.empty:
        return df
    texto = (df["fornecedor_nome"].fillna("") + " " + df["fornecedor_raiz"].fillna("") + " "
             + df["fornecedor_cnpj"].fillna("").astype(str) + " " + df["moleculas"].fillna("") + " "
             + df["marca"].fillna("") + " " + df["descricao"].fillna("")).map(norm)
    manter = pd.Series(True, index=df.index)
    for p in palavras:
        manter &= texto.str.contains(p, regex=False)
    return df[manter]


def compras(db, filtros: dict | None = None, pagina: int = 1, por_pagina: int = 50, busca: str = "") -> dict:
    f = normalizar_filtros(filtros)
    cat = _catalogo(db)
    base = _carregar(db, f)
    if base.empty:
        return {"total": 0, "pagina": 1, "linhas": []}
    df, _ = _filtrar_moleculas(base, f, cat)
    df = _filtrar_busca(df, busca)
    df = df.sort_values(["data", "valor"], ascending=[False, False])
    total = len(df)
    pagina = max(1, int(pagina))
    fatia = df.iloc[(pagina - 1) * por_pagina: pagina * por_pagina]
    linhas = [{"uf": r["uf"], "data": r["data"], "tipo": r["tipo"], "fornecedor": (r["fornecedor_nome"] or "").strip(),
               "raiz": r["fornecedor_raiz"], "nos": r["fornecedor_raiz"] == CNPJ_ONCOPROD_RAIZ,
               "descricao": r["descricao"], "moleculas": (r["moleculas"] or "").replace("|", ", "),
               "marca": r["marca"] or "", "valor": round(float(r["valor_liq"]), 2),
               "pago": round(float(r["pago_calc"]), 2), "situacao": r["situacao"] or "",
               "empenho": r["num_empenho"] or "", "rateio_base": r.get("rateio_base") or "",
               "rateio_estimado": int(r.get("rateio_estimado") or 1)} for _, r in fatia.iterrows()]
    return {"total": total, "pagina": pagina, "por_pagina": por_pagina, "linhas": linhas}


def opcoes(db) -> dict:
    repositorio.garantir_tabelas(db)
    cat = _catalogo(db)
    conn = db.get_connection()
    try:
        ufs = [r[0] for r in conn.execute("SELECT DISTINCT uf FROM dp_compras ORDER BY uf")]
        lim = conn.execute("SELECT MIN(data), MAX(data) FROM dp_compras WHERE medicamento=1").fetchone()
        presentes = set()
        for (m,) in conn.execute("SELECT DISTINCT moleculas FROM dp_compras WHERE moleculas<>''"):
            presentes.update(m.split("|"))
        marcas = [r[0] for r in conn.execute(
            "SELECT marca FROM dp_compras WHERE marca<>'' GROUP BY marca ORDER BY SUM(valor) DESC LIMIT 300")]
        forn = [{"raiz": r[0], "nome": (r[1] or "").strip()} for r in conn.execute(
            """SELECT fornecedor_raiz, MAX(fornecedor_nome) FROM dp_compras
               WHERE medicamento=1 AND fornecedor_raiz<>'' GROUP BY fornecedor_raiz
               ORDER BY SUM(valor) DESC LIMIT 400""")]
    finally:
        conn.close()
    labs = sorted({l for ls in cat.laboratorio.values() for l in ls})
    from .coleta import ufs_ativas
    ufs = sorted(set(ufs) | set(ufs_ativas()))     # estado ainda não buscado também aparece
    return {"ufs": ufs, "data_min": lim[0], "data_max": lim[1],
            "moleculas": sorted(presentes), "laboratorios": labs, "marcas": marcas, "fornecedores": forn}


def _avisos(db, f: dict) -> list:
    """Meses incompletos no período pedido: ali o dado pode estar faltando."""
    out = []
    for c in repositorio.coletas(db):
        if c["uf"] not in f["uf"] or c["completo"]:
            continue
        if f["data_ini"] and c["ano_mes"] < f["data_ini"][:7]:
            continue
        if f["data_fim"] and c["ano_mes"] > f["data_fim"][:7]:
            continue
        out.append(f"{c['uf']} {c['ano_mes']} ({c['fonte']}): coleta incompleta")
    return out


# ── Plano de compras (PCA) ──────────────────────────────────────────────

#: Plano com menos itens de medicamento que isso publica remédio em linha
#: agregada (a SES-PB: 1 linha "MATERIAL FARMACOLOGICO" de R$ 757 mi).
MIN_ITENS_DETALHADO = 20


def normalizar_filtros_plano(f: dict | None, hoje=None) -> dict:
    from datetime import date
    f = dict(f or {})
    hoje = hoje or date.today()
    ano = str(f.get("ano") or "").strip()
    return {
        "uf": [u.upper() for u in _lista(f.get("uf"))],
        "ano": int(ano) if ano.isdigit() else hoje.year,
        "data_ini": (f.get("data_ini") or "")[:10],
        "data_fim": (f.get("data_fim") or "")[:10],
        "molecula": [norm(m) for m in _lista(f.get("molecula"))],
        "laboratorio": norm(f.get("laboratorio") or ""),
        "busca": norm(f.get("busca") or ""),
        # Desde o Ponto 7 o padrão é mostrar todo medicamento (inclusive sem
        # molécula); "só carteira" virou filtro opcional.
        "so_carteira": str(f.get("so_carteira", "0")).lower() in ("1", "true", "sim", "on"),
        "mostrar_excluidos": str(f.get("mostrar_excluidos", "0")).lower() in ("1", "true", "sim", "on"),
        "acao_judicial": str(f.get("acao_judicial", "0")).lower() in ("1", "true", "sim", "on"),
        "grupo": (f.get("grupo") or "").strip().lower(),
        "hoje": hoje.isoformat(),
    }


def _planos(conn, ano: int) -> pd.DataFrame:
    return pd.read_sql_query(
        """SELECT p.cnpj, p.ano, p.uf, p.orgao, p.existe, p.completo, p.valor_fonte, p.quantidade_fonte,
                  p.itens_lidos, p.itens_medicamento, p.valor_medicamento, p.atualizado_fonte,
                  p.detalhe, p.coletado_em
           FROM dp_pca_planos p WHERE p.ano=?""", conn, params=[ano])


def _itens_vigentes(conn, ano: int, f: dict | None = None) -> pd.DataFrame:
    """Itens vigentes do ano. O grupo, a UF e a ação judicial são filtrados no
    SQL (índice idx_dp_pca_grupo): a tabela guarda todo o plano, inclusive
    material."""
    where = ["i.ano=?", "i.lido_em >= COALESCE(u.ultima_completa, '')"]
    params: list = [ano]
    if f:
        if f.get("uf"):
            where.append("i.uf IN (" + ",".join("?" * len(f["uf"])) + ")")
            params.extend(f["uf"])
        if f.get("data_ini"):
            where.append("i.data_desejada >= ?")
            params.append(f["data_ini"])
        if f.get("data_fim"):
            where.append("i.data_desejada <= ?")
            params.append(f["data_fim"])
        if f.get("acao_judicial"):
            where.append("i.acao_judicial = 1")
        grupos = "('', 'medicamento', 'medicamento_sem_molecula', 'a_revisar', 'outros')"
        if f.get("mostrar_excluidos") or f.get("grupo") == "nao_medicamento":
            where.append(f"(i.grupo IN {grupos} OR i.grupo = 'nao_medicamento')")
        else:
            where.append(f"i.grupo IN {grupos}")
    sql = f"""SELECT i.cnpj, i.ano, i.uf, i.orgao, i.unidade, i.sequencial, i.numero_item,
                     i.descricao, i.categoria, i.unidade_fornecimento, i.quantidade,
                     i.valor_unitario, i.valor_total, i.data_desejada, i.moleculas,
                     i.moleculas_extras,
                     i.grupo, i.regra, i.motivo, i.acao_judicial,
                     i.codigo_item, i.pdm_codigo, i.pdm_nome, i.identificado,
                     i.classificacao_cod, i.classificacao_nome
              FROM dp_pca_itens i
              JOIN dp_pca_unidades u USING (cnpj, ano, sequencial)
              WHERE {' AND '.join(where)}"""
    return pd.read_sql_query(sql, conn, params=params)


def _resumo_excluidos(conn, ano: int, f: dict) -> tuple[int, float]:
    """Quantos itens não-medicamento e quanto valem (para o aviso da tela),
    com os mesmos filtros de UF/período. Não carrega as linhas."""
    where = ["i.ano=?", "i.lido_em >= COALESCE(u.ultima_completa, '')",
             "i.grupo = 'nao_medicamento'"]
    params: list = [ano]
    if f.get("uf"):
        where.append("i.uf IN (" + ",".join("?" * len(f["uf"])) + ")")
        params.extend(f["uf"])
    if f.get("data_ini"):
        where.append("i.data_desejada >= ?")
        params.append(f["data_ini"])
    if f.get("data_fim"):
        where.append("i.data_desejada <= ?")
        params.append(f["data_fim"])
    r = conn.execute(
        f"""SELECT COUNT(*), COALESCE(SUM(i.valor_total), 0)
            FROM dp_pca_itens i
            JOIN dp_pca_unidades u USING (cnpj, ano, sequencial)
            WHERE {' AND '.join(where)}""", params).fetchone()
    return int(r[0] or 0), float(r[1] or 0)


def _br(v, casas: int = 0) -> str:
    """1234567.5 -> '1.234.568' (ou '1.234.567,50' com 2 casas)."""
    t = f"{float(v or 0):,.{casas}f}"
    return t.replace(",", "§").replace(".", ",").replace("§", ".")


def item_suspeito(itens: pd.DataFrame) -> pd.Series:
    """Valor que só pode ser erro de digitação: um item de R$ 1 bi ou mais, ou
    quantidade igual ao preço unitário em número grande (MA 2026: 78.400 ×
    R$ 78.400 de sacarato de ferro)."""
    q, vu = itens["quantidade"].fillna(0), itens["valor_unitario"].fillna(0)
    return (itens["valor_total"].fillna(0) >= 1e9) | ((q == vu) & (q >= 1000))


def _sigla(cnpj: str) -> str:
    from .pca import ORGAOS
    return next((o["sigla"] for o in ORGAOS if o["cnpj"] == cnpj), "")


def _orgaos_sem_plano(planos_todos: pd.DataFrame, ufs: list) -> list:
    """Órgãos consultados que NÃO entram em "Planos coletados" (23/11/2026, pedido
    do Luiz: "se o órgão não aparece, como vou saber que foi olhado?").

    - sem_plano: a leitura terminou e o órgão não tem plano publicado no ano;
    - nunca_lido: está na lista de órgãos (`coleta.orgaos_pca`) e ainda não
      tem linha em dp_pca_planos para o ano.
    Silêncio da fonte: um órgão que falhou na leitura (existe=0, completo=0)
    NÃO vira "sem plano" — sai como leitura_incompleta.
    """
    from .coleta import orgaos_pca
    lidos = {}
    if not planos_todos.empty:
        for _, p in planos_todos.iterrows():
            lidos[p["cnpj"]] = p
    out = []
    for o in orgaos_pca():
        if ufs and o["uf"] not in ufs:
            continue
        p = lidos.get(o["cnpj"])
        if p is not None and int(p["existe"] or 0) == 1:
            continue  # já aparece em "planos"
        if p is None:
            situacao, lido_em = "nunca_lido", ""
        else:
            situacao = "sem_plano" if int(p["completo"] or 0) == 1 else "leitura_incompleta"
            lido_em = p["coletado_em"] or ""
        out.append({"cnpj": o["cnpj"], "uf": o["uf"], "sigla": o["sigla"],
                    "orgao": (p["orgao"] if p is not None else "") or "",
                    "situacao": situacao, "coletado_em": lido_em})
    return sorted(out, key=lambda x: (x["uf"], x["sigla"]))


def plano(db, filtros: dict | None = None, limite_itens: int = 500) -> dict:
    """O que os órgãos planejam comprar no ano, das moléculas pedidas.

    Cruzamento: para estados que também têm base de compras (dp_compras), o
    quanto já foi empenhado/contratado da molécula no mesmo ano."""
    from datetime import date, timedelta
    f = normalizar_filtros_plano(filtros)
    repositorio.garantir_tabelas(db)
    cat = _catalogo(db)
    conn = db.get_connection()
    try:
        planos = _planos(conn, f["ano"])
        itens = _itens_vigentes(conn, f["ano"], f)
        excl_count, excl_valor = _resumo_excluidos(conn, f["ano"], f)
        ufs_compras = {r[0] for r in conn.execute("SELECT DISTINCT uf FROM dp_compras")}
        comp = pd.read_sql_query(
            """SELECT uf, moleculas, tipo, valor, fornecedor_raiz FROM dp_compras
               WHERE medicamento=1 AND moleculas<>'' AND data >= ? AND data <= ?""",
            conn, params=[f"{f['ano']}-01-01", f"{f['ano']}-12-31"])
    finally:
        conn.close()

    sem_plano = _orgaos_sem_plano(planos, f["uf"])
    vazio = {"filtros": f, "planos": [], "resumo": {}, "moleculas": [], "serie": [], "itens": [],
             "total_itens": 0, "avisos": [], "ufs": [], "orgaos_sem_plano": sem_plano}
    if planos.empty:
        return vazio
    planos = planos[planos["existe"] == 1]
    ufs_disp = sorted(planos["uf"].dropna().unique().tolist())
    if f["uf"]:
        planos = planos[planos["uf"].isin(f["uf"])]
        itens = itens[itens["uf"].isin(f["uf"])]
    itens = itens[itens["cnpj"].isin(set(planos["cnpj"]))]
    if not itens.empty:
        grupo = itens["grupo"].fillna("")
        # Legado (coletado antes do Ponto 7): grupo vazio = linha gravada pela
        # regra antiga (só medicamento). Ainda assim pode haver exame gravado
        # sob a regra velha. A molécula gravada é usada como está: o catálogo
        # é reaplicado por `repositorio.reclassificar_pca`, não a cada leitura.
        legado = grupo == ""
        if legado.any():
            from .classificacao import exame_ou_servico
            ok = [not exame_ou_servico(d, c) for d, c in zip(
                itens.loc[legado, "descricao"], itens.loc[legado, "categoria"].fillna(""))]
            itens = itens.drop(index=itens.index[legado][[not x for x in ok]])
        grupo = itens["grupo"].fillna("")
        # medidas e totais: só medicamento (com ou sem molécula)
        itens_med = itens[grupo.isin(("", "medicamento", "medicamento_sem_molecula"))].copy()
        itens_outros = itens[grupo == "outros"].copy()
        alvo_grupo = f.get("grupo") or ""
        if alvo_grupo == "medicamento":
            mask_vis = grupo.isin(("", "medicamento", "medicamento_sem_molecula"))
        elif alvo_grupo == "outros":
            mask_vis = grupo == "outros"
        elif alvo_grupo == "a_revisar":
            mask_vis = grupo == "a_revisar"
        elif alvo_grupo == "nao_medicamento":
            mask_vis = grupo == "nao_medicamento"
        else:
            mask_vis = grupo.isin(("", "medicamento", "medicamento_sem_molecula",
                                   "a_revisar", "outros"))
            if f["mostrar_excluidos"]:
                mask_vis = mask_vis | (grupo == "nao_medicamento")
        itens_vis = itens[mask_vis].copy()
    else:
        itens_med = itens.copy()
        itens_outros = itens.copy()
        itens_vis = itens.copy()

    # granularidade por plano (antes dos filtros de molécula) — só medicina.
    # Agregado (não prova ausência) = maior item ≥ 50% do valor de remédio OU
    # ≥ 50% em itens genéricos (sem código/PDM de medicamento e sem molécula
    # identificada). Remédio identificado fora da carteira NÃO é genérico.
    com_mol = itens_med[itens_med["moleculas"] != ""].groupby("cnpj").size() if not itens_med.empty else pd.Series(dtype=int)
    maior = itens_med.groupby("cnpj")["valor_total"].max() if not itens_med.empty else pd.Series(dtype=float)
    soma = itens_med.groupby("cnpj")["valor_total"].sum() if not itens_med.empty else pd.Series(dtype=float)
    n_med = itens_med.groupby("cnpj").size() if not itens_med.empty else pd.Series(dtype=int)
    # Fonte que manda valor 0: o critério por valor não enxerga a molécula;
    # usa a contagem de itens COM molécula (CE 2026: 1.062 de 1.068 zerados).
    zero_share = ((itens_med["valor_total"].fillna(0) == 0)
                  .groupby(itens_med["cnpj"]).mean()
                  if not itens_med.empty else pd.Series(dtype=float))
    ident = (itens_med["identificado"].fillna(0).astype(int) if "identificado" in itens_med.columns
             else pd.Series(0, index=itens_med.index))
    generico = itens_med[(ident == 0) & (itens_med["moleculas"] == "")]
    gen_val = (generico.groupby("cnpj")["valor_total"].sum()
               if not generico.empty else pd.Series(dtype=float))
    lista_planos = []
    # 23/11/2026: ordem por UF (e, dentro dela, pelo valor de medicamento) —
    # o Luiz procura o órgão pelo estado.
    for _, p in planos.sort_values(["uf", "valor_medicamento"], ascending=[True, False]).iterrows():
        s = float(soma.get(p["cnpj"], 0))
        m = float(maior.get(p["cnpj"], 0))
        g = float(gen_val.get(p["cnpj"], 0))
        n = int(n_med.get(p["cnpj"], 0))
        cm = int(com_mol.get(p["cnpj"], 0))
        zshare = float(zero_share.get(p["cnpj"], 0))
        detalhado_valor = not (s > 0 and (m >= 0.5 * s or g >= 0.5 * s))
        detalhado_itens = bool(n > 0 and cm >= 0.5 * n)
        detalhado = detalhado_itens if zshare >= 0.5 else detalhado_valor
        lista_planos.append({
            "cnpj": p["cnpj"], "uf": p["uf"], "orgao": p["orgao"] or "", "sigla": _sigla(p["cnpj"]),
            "valor_plano": round(float(p["valor_fonte"] or 0), 2),
            "valor_medicamento": round(float(p["valor_medicamento"] or 0), 2),
            "itens_medicamento": int(p["itens_medicamento"] or 0),
            "itens_carteira": int(com_mol.get(p["cnpj"], 0)),
            "generico_valor": round(g, 2),
            "generico_pct": round(g / s, 4) if s else 0.0,
            "itens_com_molecula": cm,
            "itens_sem_valor": int((itens_med[itens_med["cnpj"] == p["cnpj"]]["valor_total"].fillna(0) == 0).sum()),
            "valor_medicamento_nao_informado": bool(zshare >= 0.5),
            "detalhado": detalhado,
            "completo": bool(p["completo"]),
            "possivel_corte": "possível corte" in (p["detalhe"] or ""),
            "atualizado_fonte": p["atualizado_fonte"] or "",
            "coletado_em": p["coletado_em"] or ""})
    avisos = []
    for _, p in planos.iterrows():
        if p["completo"]:
            continue
        detalhe = (p["detalhe"] or "")[:120]
        if "possível corte" in (p["detalhe"] or ""):
            avisos.append(f"{p['uf']} {p['orgao'] or p['cnpj']}: possível corte na publicação "
                          f"(unidade com 1.000 itens); o plano não é completo ({detalhe})")
        else:
            avisos.append(f"{p['uf']} {p['orgao'] or p['cnpj']}: leitura incompleta ({detalhe})")
    for lp in lista_planos:
        if not lp["detalhado"] and lp["valor_medicamento"] > 0:
            avisos.append(f"{lp['uf']} {lp['sigla'] or lp['orgao']}: publica medicamento em linha agregada "
                          f"(R$ {_br(lp['valor_medicamento'])}); não dá para ver a molécula.")

    if itens_med.empty and itens_vis.empty:
        return {**vazio, "planos": lista_planos, "avisos": avisos, "ufs": ufs_disp}

    # erro de digitação grosseiro fica fora das somas, com aviso
    susp = itens_med[item_suspeito(itens_med)]
    if not susp.empty:
        itens_med = itens_med.drop(index=itens_med.index.intersection(susp.index))
        itens_vis = itens_vis.drop(index=itens_vis.index.intersection(susp.index))
        itens = itens.drop(index=itens.index.intersection(susp.index))
        tira = susp.groupby("cnpj")["valor_total"].sum()
        for lp in lista_planos:
            lp["valor_medicamento"] = round(lp["valor_medicamento"] - float(tira.get(lp["cnpj"], 0.0)), 2)
            lp["itens_suspeitos"] = int((susp["cnpj"] == lp["cnpj"]).sum())
        for _, x in susp.sort_values("valor_total", ascending=False).head(5).iterrows():
            avisos.append(f"{x['uf']} item {x['numero_item']} ({x['descricao'][:50]}): quantidade "
                          f"{_br(x['quantidade'])} × R$ {_br(x['valor_unitario'], 2)} = R$ {_br(x['valor_total'])} "
                          "parece erro de digitação do órgão; fora das somas.")

    # filtros de item (valem para totais e para a lista)
    def _filtra(df):
        out = df
        if out.empty:
            return out
        if f["data_ini"]:
            out = out[out["data_desejada"] >= f["data_ini"]]
        if f["data_fim"]:
            out = out[out["data_desejada"] <= f["data_fim"]]
        if f["busca"]:
            out = out[out["descricao"].map(norm).str.contains(f["busca"], regex=False)]
        if f["acao_judicial"]:
            out = out[out["acao_judicial"].fillna(0).astype(int) == 1]
        return out

    itens_med = _filtra(itens_med)
    itens_vis = _filtra(itens_vis)
    itens_outros = _filtra(itens_outros)
    itens_rev = (_filtra(itens[itens["grupo"].fillna("") == "a_revisar"])
                 if not itens.empty else itens.copy())
    alvo = set(f["molecula"])
    if f["laboratorio"]:
        do_lab = {m for m, labs in cat.laboratorio.items() if any(f["laboratorio"] in l for l in labs)}
        alvo = (alvo & do_lab) if alvo else (do_lab or {"__nenhuma__"})
    exp = itens_med[itens_med["moleculas"] != ""].copy()
    exp["molecula"] = exp["moleculas"].str.split("|")
    exp["n_mol"] = exp["molecula"].str.len()
    exp = exp.explode("molecula")
    exp["valor_mol"] = exp["valor_total"] / exp["n_mol"]
    if alvo:
        exp = exp[exp["molecula"].isin(alvo)]
        keys = set(zip(exp["cnpj"], exp["sequencial"], exp["numero_item"]))
        itens_med = itens_med[[k in keys for k in zip(itens_med["cnpj"], itens_med["sequencial"], itens_med["numero_item"])]]
        itens_vis = itens_vis[[k in keys for k in zip(itens_vis["cnpj"], itens_vis["sequencial"], itens_vis["numero_item"])]]
    elif f["so_carteira"]:
        itens_med = itens_med[itens_med["moleculas"] != ""]
        itens_vis = itens_vis[itens_vis["moleculas"] != ""]

    hoje = date.fromisoformat(f["hoje"])
    lim90 = (hoje + timedelta(days=90)).isoformat()
    prox = itens_med[(itens_med["data_desejada"] >= f["hoje"]) &
                     (itens_med["data_desejada"] <= lim90)]
    sem_mol = itens_med[(itens_med["identificado"].fillna(0).astype(int) == 0) &
                        (itens_med["moleculas"] == "")]
    resumo = {"valor": round(float(itens_med["valor_total"].sum()), 2), "itens": int(len(itens_med)),
              "orgaos": int(itens_med["cnpj"].nunique()), "moleculas": int(exp["molecula"].nunique()),
              "proximos_90": round(float(prox["valor_total"].sum()), 2),
              "itens_proximos_90": int(len(prox)),
              "vencido": round(float(itens_med.loc[itens_med["data_desejada"] < f["hoje"], "valor_total"].sum()), 2),
              "itens_sem_molecula": int(len(sem_mol)),
              "valor_sem_molecula": round(float(sem_mol["valor_total"].sum()), 2),
              "itens_excluidos": int(excl_count),
              "valor_excluido": round(float(excl_valor), 2),
              "itens_a_revisar": int(len(itens_rev)),
              "valor_a_revisar": round(float(itens_rev["valor_total"].sum()), 2),
              "itens_outros": int(len(itens_outros)),
              "valor_outros": round(float(itens_outros["valor_total"].sum()), 2)}

    # comprado no ano (só estados com base de compras)
    comprado = {}
    if not comp.empty:
        c = comp.copy()
        c["valor_liq"] = c["valor"].where(c["tipo"] != "anulacao", -c["valor"])
        c["molecula"] = c["moleculas"].str.split("|")
        c["n"] = c["molecula"].str.len()
        c = c.explode("molecula")
        c["v"] = c["valor_liq"] / c["n"]
        c["nos"] = c["fornecedor_raiz"].eq(CNPJ_ONCOPROD_RAIZ)
        for (uf, mol), g in c.groupby(["uf", "molecula"]):
            comprado[(uf, mol)] = (float(g["v"].sum()), float(g.loc[g["nos"], "v"].sum()))

    # a tela mostra no máximo 200 moléculas: calcular só as 200 maiores por
    # valor planejado evita ~5 mil recortes de DataFrame por consulta
    top_mols = (set(exp.groupby("molecula")["valor_mol"].sum()
                    .nlargest(200).index) if not exp.empty else set())
    moleculas = []
    for mol, d in exp.groupby("molecula"):
        if mol not in top_mols:
            continue
        ufs = sorted(d["uf"].unique())
        com_base = [u for u in ufs if u in ufs_compras]
        ja = sum(comprado.get((u, mol), (0, 0))[0] for u in com_base)
        nos = sum(comprado.get((u, mol), (0, 0))[1] for u in com_base)
        futuras = d[d["data_desejada"] >= f["hoje"]]["data_desejada"]
        moleculas.append({
            "molecula": mol, "planejado": round(float(d["valor_mol"].sum()), 2),
            "itens": int(len(d)), "estados": ufs, "orgaos": int(d["cnpj"].nunique()),
            "proxima_data": futuras.min() if not futuras.empty else "",
            "proximos_90": round(float(d.loc[(d["data_desejada"] >= f["hoje"]) & (d["data_desejada"] <= lim90), "valor_mol"].sum()), 2),
            "comprado": round(ja, 2) if com_base else None,
            "comprado_oncoprod": round(nos, 2) if com_base else None,
            "estados_com_compras": com_base,
            "laboratorios": ", ".join(sorted(cat.laboratorio.get(mol, set())))})
    moleculas.sort(key=lambda m: m["planejado"], reverse=True)

    serie = []
    if not itens_med.empty:
        s = itens_med.assign(mes=itens_med["data_desejada"].str[:7]).groupby("mes")["valor_total"].sum()
        serie = [{"mes": m, "valor": round(float(v), 2)} for m, v in s.items() if m]

    ordem = itens_vis.assign(_futuro=itens_vis["data_desejada"] < f["hoje"]).sort_values(
        ["_futuro", "data_desejada", "valor_total"], ascending=[True, True, False])
    linhas = [{"cnpj": r["cnpj"], "sequencial": int(r["sequencial"]),
               "numero_item": int(r["numero_item"]),
               "uf": r["uf"], "orgao": r["orgao"], "sigla": _sigla(r["cnpj"]), "unidade": r["unidade"],
               "descricao": r["descricao"], "moleculas": (r["moleculas"] or "").replace("|", ", "),
               "moleculas_extras": (r["moleculas_extras"] or "").replace("|", ", "),
               "grupo": r["grupo"] or "", "regra": r["regra"] or "", "motivo": r["motivo"] or "",
               "acao_judicial": int(r["acao_judicial"] or 0),
               "codigo_item": r["codigo_item"] or "", "pdm_codigo": r["pdm_codigo"] or "",
               "pdm_nome": r["pdm_nome"] or "", "identificado": int(r["identificado"] or 0),
               "classificacao_cod": r["classificacao_cod"] or "",
               "quantidade": r["quantidade"], "unidade_fornecimento": r["unidade_fornecimento"],
               "valor_unitario": round(float(r["valor_unitario"] or 0), 4),
               "valor_total": round(float(r["valor_total"] or 0), 2),
               "data_desejada": r["data_desejada"]} for _, r in ordem.head(limite_itens).iterrows()]
    return {"filtros": f, "planos": lista_planos, "resumo": resumo, "moleculas": moleculas[:200],
            "serie": serie, "itens": linhas, "total_itens": int(len(itens_vis)),
            "avisos": avisos, "ufs": ufs_disp, "orgaos_sem_plano": sem_plano}
