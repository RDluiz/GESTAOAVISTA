"""CMM por "consumo entre compras" — régua única das duas bases da aba CMM.

CRIADO em 11/11/2026, a pedido do Luiz ("o CMM e os estoques não batem").
Medição no dado real que motivou (ver tests/test_cmm_consumo.py):
  * contrato parado dividia o total pelos MESES COM ENTREGA: em 2.025 linhas
    havia um mês só e o CMM virava a compra inteira (5.000/mês);
  * devolução era descartada (`quantidade > 0`) e a venda original ficava:
    1.009 linhas, 135.661 unidades contadas como consumo;
  * a janela de 12 meses terminava na última compra, não em hoje;
  * a tela só tinha o consumo POR CONTRATO, mas quem consome é o cliente.

A RÉGUA
-------
Compra pública é em lote: cada compra cobre o período até a compra seguinte.
    CMM = (líquido de tudo que foi comprado ANTES da última compra)
          ÷ (meses entre a primeira e a última compra)
Com uma compra só (ou todas as entregas em menos de 3 meses, que são o mesmo
lote) não existe intervalo para medir: divide o líquido comprado pelos meses
desde a PRIMEIRA compra até hoje (mínimo 1 mês) e devolve o método, para a
tela mostrar e o usuário trocar pelo valor manual (cmm_override).
(Regra aprovada pelo Luiz em 11/11/2026. Ex.: contrato 8569-02-2025 do
ENTRESTO/SES-PB, 5.000 un. em jun/2025 — de 5.000/mês para ~290/mês.)

DUAS BASES, a mesma conta (decisão do Luiz, 11/11/2026 — ele escolhe na tela):
  * por CONTRATO — só as vendas daquele contrato. Serve quando o mesmo cliente
    tem contratos de demandas diferentes (um JUDICIAL, outro da Assistência
    Farmacêutica).
  * por CLIENTE — todas as vendas do cliente para aquele produto, em qualquer
    contrato.

O histórico de compras (`compras`) vai junto porque o ESTOQUE é calculado na
tela por saldo corrido (web/frontend/src/utils/cmm.js) — antes só a última
compra entrava e a sobra das anteriores sumia (1.286 grupos, 1,16 milhão de
unidades).

Este módulo não toca no banco: recebe DataFrames e devolve DataFrames.
"""
import re

import pandas as pd

DIAS_MES = 30.44
#: Primeira e última compra a menos disto uma da outra são o mesmo lote, não
#: um intervalo (3 meses — regra aprovada pelo Luiz em 11/11/2026).
INTERVALO_MINIMO_DIAS = 90
METODO_ENTRE = "ENTRE COMPRAS"
METODO_UNICA = "DESDE A 1ª COMPRA"

_UNIDADES = re.compile(r"^(MG|ML|MCG|G|UI|IU|MEQ|MMOL)$")
_SUFIXO_UNIDADE = re.compile(r"(MG|ML|MCG|G|UI|IU)$", re.I)


def chave_nome_dosagem(s, max_tokens=3):
    """Nome + dosagem do produto, tolerante a pontuação.

    Mesma técnica (e mesmo resultado) do `_drug_key` de routers/cmm.py e do
    `_chave_nome_dosagem` de vendas_service.py — copiada aqui para o módulo
    não depender de um router.
    """
    if s is None or (isinstance(s, float) and pd.isna(s)) or not str(s).strip():
        return ""
    t = re.sub(r"[^\w\s]", " ", str(s).upper())
    tokens = re.sub(r"\s+", " ", t).strip().split()
    merged = []
    i = 0
    while i < len(tokens) and len(merged) < max_tokens:
        tok = tokens[i]
        if re.match(r"^\d+$", tok):
            nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
            if _UNIDADES.match(nxt):
                merged.append(tok + nxt); i += 2
            elif re.match(r"^\d", nxt) and _SUFIXO_UNIDADE.search(nxt):
                merged.append(tok + nxt); i += 2
            else:
                break
        elif re.match(r"^\d", tok):
            if _SUFIXO_UNIDADE.search(tok):
                merged.append(tok); i += 1
            else:
                break
        else:
            merged.append(tok); i += 1
    return " ".join(merged)


def norm_contrato(s):
    """Igual ao `norm_ct` de vendas_service / `_norm_ct` de routers/cmm.py."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    return str(s).upper().strip().replace("CONTRATO", "").replace("CT", "").strip()


def norm_cliente(s):
    """Igual ao `_norm_cli` do Consolidado (routers/cmm.py)."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    return re.sub(r"[^\w\s]", "", str(s).upper().strip())[:40]


_VAZIO = {"cmm": None, "metodo": "SEM COMPRA", "n_compras": 0, "total": 0.0,
          "primeira": None, "ultima": None, "ult_qtd": None, "meses": None}


def consumo_entre_compras(eventos, hoje=None):
    """CMM de uma série de (data, quantidade). Quantidade negativa = devolução.

    Devolve dict com: cmm, metodo, n_compras, total (líquido), primeira,
    ultima (ISO), ult_qtd, meses (entre a 1ª e a última compra) e
    compras = [[ISO, qtd líquida do dia], ...] em ordem de data.
    """
    por_dia = {}
    # `now()` é horário LOCAL (o DATE('now') do SQLite é UTC — não usar).
    limite = (pd.Timestamp(hoje) if hoje is not None else pd.Timestamp.now()).normalize()
    for data, qtd in eventos or []:
        d = pd.Timestamp(data).normalize()
        if pd.isna(d) or (limite is not None and d > limite):
            continue
        q = float(qtd or 0)
        if q:
            por_dia[d] = por_dia.get(d, 0.0) + q
    dias = sorted(d for d, q in por_dia.items() if q)
    compras = [[d.strftime("%Y-%m-%d"), por_dia[d]] for d in dias]
    positivos = [d for d in dias if por_dia[d] > 0]
    if not positivos:
        return dict(_VAZIO, compras=compras)

    primeira, ultima = positivos[0], positivos[-1]
    total = sum(por_dia[d] for d in dias)
    intervalo = (ultima - primeira).days
    base = {
        "n_compras": len(positivos), "total": total,
        "primeira": primeira.strftime("%Y-%m-%d"),
        "ultima": ultima.strftime("%Y-%m-%d"),
        "ult_qtd": por_dia[ultima], "compras": compras,
    }
    if intervalo >= INTERVALO_MINIMO_DIAS:
        meses = intervalo / DIAS_MES
        consumido = max(0.0, sum(por_dia[d] for d in dias if d < ultima))
        return dict(base, cmm=consumido / meses, metodo=METODO_ENTRE, meses=meses)
    meses = max(1.0, (limite - primeira).days / DIAS_MES)
    return dict(base, cmm=max(0.0, total) / meses, metodo=METODO_UNICA, meses=meses)


def preparar_vendas(df_vendas, hoje=None):
    """Vendas com as chaves usadas nas duas bases. Mantém as devoluções.

    Devolução costuma vir SEM número de contrato, repetindo o número da nota
    original (NOVOLIN R/SESA-CE, NF 267511): ela herda o contrato da nota.
    """
    dv = df_vendas.copy()
    dv["_q"] = pd.to_numeric(dv.get("quantidade"), errors="coerce").fillna(0.0)
    dv["_d"] = pd.to_datetime(dv.get("data_emissao"), errors="coerce").dt.normalize()
    dv = dv[dv["_d"].notna() & (dv["_q"] != 0)]
    if hoje is not None:
        dv = dv[dv["_d"] <= pd.Timestamp(hoje).normalize()]
    dv = dv.copy()
    dv["_uf"] = dv["uf"].astype(str).str.strip().str.upper()
    dv["_lab"] = dv["laboratorio"].astype(str).str.strip().str.upper()
    dv["_cli"] = dv["cliente"].map(norm_cliente)
    dv["_dk"] = dv["produto"].map(chave_nome_dosagem)
    dv["_ct"] = dv["contrato"].map(norm_contrato) if "contrato" in dv.columns else ""
    if "numero_nf" in dv.columns:
        nf = dv["numero_nf"].astype(str).str.strip()
        orig = dv[(dv["_q"] > 0) & (dv["_ct"] != "") & (nf != "") & (nf.str.lower() != "nan")]
        mapa = {}
        for chave, ct in zip(zip(orig["numero_nf"].astype(str).str.strip(),
                                 orig["_uf"], orig["_dk"]), orig["_ct"]):
            mapa.setdefault(chave, ct)
        sem = (dv["_q"] < 0) & (dv["_ct"] == "")
        if sem.any() and mapa:
            chaves = list(zip(nf[sem], dv.loc[sem, "_uf"], dv.loc[sem, "_dk"]))
            dv.loc[sem, "_ct"] = [mapa.get(k, "") for k in chaves]
    return dv


def _resumos(dv, chaves, hoje):
    """{chave: consumo_entre_compras(...)} para cada grupo de `chaves`."""
    if dv.empty:
        return {}
    dia = dv.groupby(chaves + ["_d"], sort=True)["_q"].sum().reset_index()
    out = {}
    for chave, g in dia.groupby(chaves, sort=False):
        out[chave] = consumo_entre_compras(zip(g["_d"], g["_q"]), hoje)
    return out


def canonico(uf, cli, equiv_map):
    """Cliente canônico = menor nome entre os equivalentes (como o Consolidado)."""
    return min({cli} | set(equiv_map.get((uf, cli), ())))


def resumos_por_cliente(df_vendas, equiv_map=None, hoje=None, dv=None):
    """{(uf, lab, cliente canônico, produto): resumo} — base do Consolidado."""
    equiv_map = equiv_map or {}
    dv = preparar_vendas(df_vendas, hoje) if dv is None else dv
    if dv.empty:
        return {}
    dv = dv.assign(_can=[canonico(u, c, equiv_map) for u, c in zip(dv["_uf"], dv["_cli"])])
    return _resumos(dv, ["_uf", "_lab", "_can", "_dk"], hoje)


_COLS = [("_cmm_{b}", "cmm"), ("_cmm_{b}_metodo", "metodo"), ("_cmm_{b}_n", "n_compras"),
         ("_cmm_{b}_total", "total"), ("_cmm_{b}_ult_data", "ultima"),
         ("_cmm_{b}_ult_qtd", "ult_qtd"), ("_compras_{b}", "compras")]


def calcular_bases_cmm(df_contratos, df_vendas, equiv_map=None, hoje=None):
    """Acrescenta a cada linha de contrato as duas bases do CMM.

    Colunas novas (b = contrato | cliente):
      _cmm_b, _cmm_b_metodo, _cmm_b_n, _cmm_b_total, _cmm_b_ult_data,
      _cmm_b_ult_qtd, _compras_b ([[ISO, qtd], ...] — vazio se não há compra)

    `equiv_map` = DatabaseManager.carregar_mapa_equiv_clientes(norm_fn=norm_cliente).
    """
    equiv_map = equiv_map or {}
    df = df_contratos.copy()
    for modelo, _ in _COLS:
        for b in ("contrato", "cliente"):
            col = modelo.format(b=b)
            df[col] = [[] for _ in range(len(df))] if col.startswith("_compras") else None
    if df.empty or df_vendas is None or df_vendas.empty:
        return df

    dv = preparar_vendas(df_vendas, hoje)
    if dv.empty:
        return df
    dv["_can"] = [canonico(u, c, equiv_map) for u, c in zip(dv["_uf"], dv["_cli"])]

    # Número de contrato NÃO é único: órgãos diferentes da mesma UF usam o
    # mesmo número (714 pares contrato+UF com 2+ clientes nas vendas, medido em
    # 11/11/2026). Por isso o cliente entra na chave da base por contrato.
    por_contrato = _resumos(dv[dv["_ct"] != ""], ["_ct", "_uf", "_dk", "_can"], hoje)
    # ...mas quando só UM órgão tem aquele número+UF+produto nos contratos, o
    # contrato é um só e todas as vendas dele entram, com qualquer grafia do
    # cliente. (138/2024/SESA-CE, NOVOLIN R: as notas saem em 6 nomes — a
    # secretaria e seus hospitais — e nenhum é igual ao órgão do contrato.)
    por_contrato_unico = _resumos(dv[dv["_ct"] != ""], ["_ct", "_uf", "_dk"], hoje)
    por_cliente = _resumos(dv, ["_uf", "_lab", "_can", "_dk"], hoje)

    # Clientes que aparecem nas vendas de cada contrato: contrato assinado pela
    # SECRETARIA e nota emitida para o FUNDO não casam pelo nome. Só vale
    # quando as vendas do contrato apontam UM cliente — ata usada por vários
    # municípios não pode jogar o consumo de todos no órgão gerenciador.
    cli_do_contrato = {}
    com_ct = dv[(dv["_ct"] != "") & (dv["_q"] > 0)]
    for chave, g in com_ct.groupby(["_ct", "_uf", "_dk"], sort=False):
        cli_do_contrato[chave] = set(zip(g["_lab"], g["_can"]))

    uf = df["uf_cliente"].astype(str).str.strip().str.upper()
    lab = df["laboratorio"].astype(str).str.strip().str.upper()
    dk = df["descricao"].map(chave_nome_dosagem)
    ct = df["contrato"].map(norm_contrato)
    can = [canonico(u, norm_cliente(o), equiv_map) for u, o in zip(uf, df["orgao"])]
    orgaos_do_numero = {}
    for c, u, k, cn in zip(ct, uf, dk, can):
        orgaos_do_numero.setdefault((c, u, k), set()).add(cn)

    valores = {col.format(b=b): [] for col, _ in _COLS for b in ("contrato", "cliente")}
    for u, l, k, c, cn in zip(uf, lab, dk, ct, can):
        vistos = cli_do_contrato.get((c, u, k), ())
        if not c:
            r_ct = None
        elif len(orgaos_do_numero[(c, u, k)]) == 1:
            r_ct = por_contrato_unico.get((c, u, k))
        else:
            r_ct = por_contrato.get((c, u, k, cn))
        r_cli = por_cliente.get((u, l, cn, k))
        if len(vistos) == 1:
            l2, cn2 = next(iter(vistos))
            if r_ct is None and c:
                r_ct = por_contrato.get((c, u, k, cn2))
            if r_cli is None:
                r_cli = por_cliente.get((u, l2, cn2, k))
        for b, r in (("contrato", r_ct), ("cliente", r_cli)):
            for modelo, campo in _COLS:
                col = modelo.format(b=b)
                if r is None:
                    valores[col].append([] if campo == "compras" else None)
                else:
                    valores[col].append(r[campo])
    for col, vals in valores.items():
        df[col] = pd.Series(vals, index=df.index, dtype=object)
    return df
