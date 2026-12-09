"""
Endpoints de vendas — G1 (filtros completos), G3 (agrupado), G4 (previsão),
G14 (chips de consultores/UFs) e Dashboard Comparativo.
"""
import logging
import pandas as pd
from fastapi import APIRouter, Depends, Query, HTTPException
from app.deps import (get_current_user, require_admin, get_backend, get_user_ufs, get_user_setor,
                      clientes_proprios)
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.mapa import get_mapa_consultores
from app.filtros import aplicar_filtro_consultor, filtrar_so_clientes
from app.chips import calcular_chips_consultores
from app.routers.meta import set_import_date

router = APIRouter(prefix="/api/vendas", tags=["vendas"])
logger = logging.getLogger("oncoprod.vendas")


# ---------------------------------------------------------------------------
# GET /api/vendas/dashboard — dados para Dashboard Comparativo
# ---------------------------------------------------------------------------
@router.get("/dashboard")
def dashboard_vendas(
    ano_base: int = Query(None),
    ano_comp: int = Query(None),
    mes_ref: int = Query(None),
    modo_mes: bool = Query(False),
    modo_comp: str = Query("ano"),
    mes_base: int = Query(None),
    mes_comp: int = Query(None),
    uf: str = Query(None),
    consultor: str = Query(None),
    lab: str = Query(None),
    produto: str = Query(None),
    cliente: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Dashboard comparativo de vendas — usando agg_vendas_mensal (100x mais rápido)."""
    # Escopo PRIMEIRO, cache depois (CORRIGIDO em 04/12/2026). A chave era
    # `hash(frozenset(user_ufs or []))`: admin (None) e consultor sem UF ([])
    # caíam na MESMA chave, e a leitura vinha antes do filtro de setor — quem
    # abria depois do admin recebia o dashboard nacional. Agora a chave separa
    # None de [] e leva o setor do TOKEN (o recorte por cliente depende dele).
    user_ufs = get_user_ufs(current_user)
    setor_tok = get_user_setor(current_user)  # None para admin/supervisor
    escopo = ("TODOS",) if user_ufs is None else (str(setor_tok).upper(), tuple(sorted(user_ufs)))
    from app.cache import cache as ttl_cache
    params_tuple = (ano_base, ano_comp, mes_ref, modo_mes, modo_comp, mes_base, mes_comp,
                    uf, consultor, lab, produto, cliente)
    cache_key = f"dashboard:{hash(params_tuple)}:{escopo!r}"
    cached = ttl_cache.get(cache_key)
    if cached:
        return cached

    try:
        # Tenta usar materialized view primeiro
        df = backend.db.carregar_agg_vendas()
        usando_agg = not df.empty
        if not usando_agg:
            # Fallback: constrói o agregado na hora e tenta de novo
            backend.db.reagregar_vendas()
            df = backend.db.carregar_agg_vendas()
            usando_agg = not df.empty

        if df.empty:
            # Fallback extremo: carrega dados brutos
            df = backend.carregar_vendas()
            if df is None or df.empty:
                return {"dados": None, "erro": "Sem dados de vendas"}
            hoje = pd.Timestamp.now()
            ano1 = ano_base or hoje.year
            ano2 = ano_comp or (hoje.year - 1)
            mes_lim = max(1, min(12, int(mes_ref))) if mes_ref is not None else (hoje.month if ano1 >= hoje.year else 12)
            df["data"] = pd.to_datetime(df.get("data_emissao"), errors="coerce")
            df = df.dropna(subset=["data"])
            df["ano"] = df["data"].dt.year
            df["mes"] = df["data"].dt.month
            df["valor_total"] = pd.to_numeric(df.get("valor_total"), errors="coerce").fillna(0)
        else:
            # Já tem ano, mes, uf, laboratorio, produto, cliente, total_valor
            hoje = pd.Timestamp.now()
            ano1 = ano_base or hoje.year
            ano2 = ano_comp or (hoje.year - 1)
            mes_lim = max(1, min(12, int(mes_ref))) if mes_ref is not None else (hoje.month if ano1 >= hoje.year else 12)
            df["ano"] = pd.to_numeric(df["ano"], errors="coerce")
            df["mes"] = pd.to_numeric(df["mes"], errors="coerce")
            df["valor_total"] = pd.to_numeric(df.get("total_valor"), errors="coerce").fillna(0)

        # ─── Modo de comparação: ano x ano (padrão) ou mês x mês ───
        # Em mês x mês cada lado é um par (ano, mês) independente, o que
        # permite Ago/2026 vs Jul/2026 e também Jan/2026 vs Dez/2025.
        _MESES_ABREV = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
                        "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
        modo_mm = str(modo_comp or "ano").strip().lower() in ("mes", "mês", "mes_mes")
        m1 = max(1, min(12, int(mes_base))) if mes_base is not None else mes_lim
        m2 = max(1, min(12, int(mes_comp))) if mes_comp is not None else (m1 - 1 if m1 > 1 else 12)

        # ORDEM CRONOLÓGICA OBRIGATÓRIA nos dois modos: o período mais recente
        # é sempre a BASE (o que está sendo avaliado) e o mais antigo é a
        # comparação. Sem isso, escolher Julho na base e Agosto na comparação
        # calcula Jul ÷ Ago = -69% — aritmeticamente certo, mas lido como
        # "Julho caiu", quando o fato é que Agosto cresceu sobre Julho. O mesmo
        # vale para 2025 na base contra 2026. Invertemos aqui, no único lugar
        # por onde todo cliente passa, em vez de confiar na ordem em que os
        # campos foram preenchidos na tela.
        if modo_mm:
            if (ano2, m2) > (ano1, m1):
                ano1, ano2 = ano2, ano1
                m1, m2 = m2, m1
        elif ano2 > ano1:
            ano1, ano2 = ano2, ano1
            # mes_lim sem mes_ref explícito significa "até o mês corrente", e
            # isso só vale para o ano em curso — depende de qual ano ficou como
            # base, então tem que ser recalculado depois da troca.
            if mes_ref is None:
                mes_lim = hoje.month if ano1 >= hoje.year else 12

        if modo_mm:
            lbl1 = f"{_MESES_ABREV[m1 - 1]}/{ano1}"
            lbl2 = f"{_MESES_ABREV[m2 - 1]}/{ano2}"
        else:
            lbl1, lbl2 = str(ano1), str(ano2)

        # Os dois lados viram nomes de coluna ("Valor <rótulo>"); rótulos iguais
        # colapsariam as duas colunas numa só e o comparativo viria zerado.
        if lbl1 == lbl2:
            return {"dados": None,
                    "erro": "Escolha dois períodos diferentes para comparar."}

        mapa = get_mapa_consultores()
        from app.utils.normalize import norm, norm_series

        # ─── Filtro automático de setor (restrição de sessão do consultor logado) ───
        # Regra única de escopo (04/12/2026): a do resto do sistema
        # (app/filtros.py) com o setor do TOKEN — UFs do setor menos os
        # clientes de outro consultor, mais os clientes dele. Antes era só
        # `isin(UFs)`: o consultor sem UF ([]) ficava sem os próprios clientes.
        if user_ufs is not None:
            df = aplicar_filtro_consultor(df, setor_tok, col_uf='uf', col_cliente='cliente')
            if df is None or df.empty:
                return {"dados": None, "erro": "Sem dados no setor do usuário"}

        # ─── Consultor selecionado no filtro ───
        # Usa a mesma regra de UF + clientes específicos do resto do sistema.
        # Antes isso só olhava mapa.get(consultor) (lista de UFs); para um
        # consultor só-com-clientes-específicos (ex.: ROBERTA, sem UF) essa
        # lista vem vazia e o filtro era pulado por inteiro — o dashboard
        # mostrava TODOS os estados em vez de só o(s) cliente(s) dela.
        if consultor:
            df = aplicar_filtro_consultor(df, consultor, col_uf='uf', col_cliente='cliente')
            if df.empty:
                return {"dados": None, "erro": "Sem dados para este consultor"}

        # ─── UF digitada manualmente (aceita nome de consultor como atalho) ───
        if uf:
            uf_n = norm(uf)
            mapa_norm = {norm(k): v for k, v in mapa.items()}
            if uf_n in mapa_norm:
                df = df[norm_series(df["uf"]).isin({norm(u) for u in mapa_norm[uf_n]})]
            else:
                df = df[norm_series(df["uf"]) == uf_n]
        if lab:
            df = df[norm_series(df.get("laboratorio", pd.Series(dtype=str))).str.contains(norm(lab), na=False, regex=False)]
        if produto:
            df = df[norm_series(df.get("produto", pd.Series(dtype=str))).str.contains(norm(produto), na=False, regex=False)]
        if cliente:
            df = df[norm_series(df.get("cliente", pd.Series(dtype=str))).str.contains(norm(cliente), na=False, regex=False)]

        # Filtra anos do período
        df_rel = df[df["ano"].isin([ano1, ano2])].copy()
        if df_rel.empty:
            return {"dados": None, "erro": "Sem vendas no período selecionado"}

        # Separa ano base e ano comparação
        if modo_mm:
            d1 = df_rel[(df_rel["ano"] == ano1) & (df_rel["mes"] == m1)]
            d2 = df_rel[(df_rel["ano"] == ano2) & (df_rel["mes"] == m2)]
        elif modo_mes:
            d1 = df_rel[(df_rel["ano"] == ano1) & (df_rel["mes"] == mes_lim)]
            d2 = df_rel[(df_rel["ano"] == ano2) & (df_rel["mes"] == mes_lim)]
        else:
            d1 = df_rel[(df_rel["ano"] == ano1) & (df_rel["mes"] <= mes_lim)]
            d2 = df_rel[(df_rel["ano"] == ano2) & (df_rel["mes"] <= mes_lim)]

        if d1.empty and d2.empty:
            return {"dados": None, "erro": "Sem vendas no período selecionado"}

        min_fat_comp = 1000.0

        def calc_cresc(a, ant):
            try: a, ant = float(a), float(ant)
            except (TypeError, ValueError): return None
            if ant <= 0:
                if ant == 0: return 100.0 if a > 0 else 0.0
                return None  # ant < 0 → exclui
            return round(((a - ant) / ant) * 100.0, 1)

        def montar_tabela(cols_group, col_nome):
            """Monta tabela comparativa igual ao desktop: Valor ano1, Valor ano2, Var. R$, Cresc%."""
            v1 = d1.groupby(cols_group)["valor_total"].sum()
            v2 = d2.groupby(cols_group)["valor_total"].sum()
            juntos = pd.concat([v1.rename(f"Valor {lbl1}"), v2.rename(f"Valor {lbl2}")], axis=1).fillna(0)
            juntos["Var. R$"] = juntos[f"Valor {lbl1}"] - juntos[f"Valor {lbl2}"]
            juntos["Cresc%"] = juntos.apply(lambda r: calc_cresc(r[f"Valor {lbl1}"], r[f"Valor {lbl2}"]), axis=1)
            juntos = juntos.reset_index().rename(columns={cols_group[0] if len(cols_group) == 1 else cols_group[0]: col_nome})
            # Filtra linhas com pelo menos um valor > 0
            juntos = juntos[(juntos[f"Valor {lbl1}"] > 0) | (juntos[f"Valor {lbl2}"] > 0)]
            return juntos

        def top_cresc_queda(df_tabela, top_n=10):
            """Top N por Cresc% (prioriza faturamento >= min_fat_comp no ano2)."""
            df = df_tabela.copy()
            df = df[df["Cresc%"].notna()]
            base_ok = df[df[f"Valor {lbl2}"] >= min_fat_comp]
            rank_df = base_ok if not base_ok.empty else df
            cresc = rank_df.nlargest(top_n, "Cresc%")
            queda = rank_df.nsmallest(top_n, "Cresc%")
            return cresc, queda

        def top_delta_rs(df_tabela, top_n=10):
            """Top N por Var. R$."""
            df = df_tabela.copy()
            ganho = df.nlargest(top_n, "Var. R$")
            perda = df.nsmallest(top_n, "Var. R$")
            return ganho, perda

        # ─── Tabelas ───
        lab_full = montar_tabela(["laboratorio"], "Laboratório")
        prod_full = montar_tabela(["produto", "laboratorio"], "Produto")
        # Produto = "Produto (laboratorio)" como no desktop
        # montar_tabela renomeia "produto" → "Produto", "laboratorio" permanece
        if "Produto" in prod_full.columns and "laboratorio" in prod_full.columns:
            prod_full["Produto"] = prod_full["Produto"].astype(str) + " (" + prod_full["laboratorio"].astype(str) + ")"
            prod_full = prod_full.drop(columns=["laboratorio"], errors="ignore")

        cli_full = montar_tabela(["cliente"], "Cliente")
        uf_full = montar_tabela(["uf"], "UF")

        # ─── Top 10 ───
        lab_cresc, lab_queda = top_cresc_queda(lab_full)
        prod_cresc, prod_queda = top_cresc_queda(prod_full)
        cli_cresc, cli_queda = top_cresc_queda(cli_full)

        # ─── Top 10 por R$ ───
        lab_ganho_rs, lab_perda_rs = top_delta_rs(lab_full)
        prod_ganho_rs, prod_perda_rs = top_delta_rs(prod_full)
        cli_ganho_rs, cli_perda_rs = top_delta_rs(cli_full)

        # ─── Pareto ───
        cols_pareto = ["Laboratório", f"Valor {lbl1}", "Part.%", "Acum.%"]

        def pareto_lab():
            if d1.empty: return []
            g = d1.groupby("laboratorio")["valor_total"].sum().sort_values(ascending=False)
            t = float(g.sum())
            if t <= 0: return []
            out = g.reset_index()
            out.columns = ["Laboratório", f"Valor {lbl1}"]
            out["Part.%"] = round(out[f"Valor {lbl1}"] / t * 100.0, 1)
            out["Acum.%"] = round(out[f"Valor {lbl1}"].cumsum() / t * 100.0, 1)
            return out.fillna("").astype(str).to_dict(orient="records")

        def pareto_prod():
            if d1.empty: return []
            g = d1.groupby(["produto", "laboratorio"])["valor_total"].sum().sort_values(ascending=False).reset_index()
            t = float(g["valor_total"].sum())
            if t <= 0: return []
            g["Produto"] = g["produto"].astype(str) + " (" + g["laboratorio"].astype(str) + ")"
            g = g.rename(columns={"valor_total": f"Valor {lbl1}"})
            g["Part.%"] = round(g[f"Valor {lbl1}"] / t * 100.0, 1)
            g["Acum.%"] = round(g[f"Valor {lbl1}"].cumsum() / t * 100.0, 1)
            return g[["Produto", f"Valor {lbl1}", "Part.%", "Acum.%"]].fillna("").astype(str).to_dict(orient="records")

        def df_to_list(df):
            if df is None or df.empty: return []
            return df.fillna("").astype(str).to_dict(orient="records")

        # Stats totais
        total_base = round(float(d1["valor_total"].sum()), 2)
        total_comp = round(float(d2["valor_total"].sum()), 2)
        pct_geral = round(((total_base - total_comp) / total_comp * 100), 1) if total_comp else 0

        cols_tabela = ["Laboratório", f"Valor {lbl1}", f"Valor {lbl2}", "Var. R$", "Cresc%"]

        # ─── Conjuntos completos (frontend faz ranking %/R$, ordenação e "ver todos") ───
        full_lab  = df_to_list(lab_full[cols_tabela])
        full_prod = df_to_list(prod_full)
        full_cli  = df_to_list(cli_full)

        # ─── Gráfico UF: todas as UFs, com % e R$ ───
        uf_chart = uf_full[uf_full["Cresc%"].notna()].copy()
        grafico_uf = [
            {"nome": str(r["UF"]), "pct": float(r["Cresc%"]), "rs": float(r["Var. R$"])}
            for _, r in uf_chart.iterrows()
        ]

        resultado = {
            "cards": {
                "ano_base": ano1, "ano_comp": ano2, "mes_ref": mes_lim,
                "modo_comp": "mes" if modo_mm else "ano",
                "mes_base": m1 if modo_mm else None,
                "mes_comp": m2 if modo_mm else None,
                "label_base": lbl1, "label_comp": lbl2,
                "total_base": total_base, "total_comp": total_comp,
                "diferenca": round(total_base - total_comp, 2),
                "pct_geral": pct_geral,
                "itens_analisados": len(prod_full),
                "crescendo": len(prod_full[prod_full["Cresc%"] > 0]) if "Cresc%" in prod_full.columns else 0,
                "caindo": len(prod_full[prod_full["Cresc%"] < 0]) if "Cresc%" in prod_full.columns else 0,
            },
            "laboratorios": df_to_list(lab_full[cols_tabela].head(30)),
            "produtos": df_to_list(prod_full.head(30)),
            "clientes": df_to_list(cli_full.head(30)),
            "por_uf": df_to_list(uf_full),
            "full_lab": full_lab,
            "full_prod": full_prod,
            "full_cli": full_cli,
            "top10_lab_cresc": df_to_list(lab_cresc[cols_tabela]),
            "top10_lab_queda": df_to_list(lab_queda[cols_tabela]),
            "top10_prod_cresc": df_to_list(prod_cresc),
            "top10_prod_queda": df_to_list(prod_queda),
            "top10_cli_cresc": df_to_list(cli_cresc),
            "top10_cli_queda": df_to_list(cli_queda),
            "top10_lab_ganho_rs": df_to_list(lab_ganho_rs[cols_tabela]),
            "top10_lab_perda_rs": df_to_list(lab_perda_rs[cols_tabela]),
            "top10_prod_ganho_rs": df_to_list(prod_ganho_rs),
            "top10_prod_perda_rs": df_to_list(prod_perda_rs),
            "top10_cli_ganho_rs": df_to_list(cli_ganho_rs),
            "top10_cli_perda_rs": df_to_list(cli_perda_rs),
            "pareto_laboratorios": pareto_lab(),
            "pareto_produtos": pareto_prod(),
            "grafico_uf": grafico_uf,
        }
        # Cacheia o resultado por 5 minutos
        from app.cache import cache as ttl_cache
        ttl_cache.set(cache_key, resultado, 300)
        return resultado
    except Exception as e:
        logger.exception("Erro no dashboard")
        return {"erro": erro_interno(e), "dados": None}


def _montar_filtros(uf=None, lab=None, produto=None, principio=None,
                    cliente=None, doc=None, ano=None, mes=None, dia=None):
    f = {}
    if uf:        f["uf"]          = uf
    if lab:       f["laboratorio"] = lab
    if produto:   f["produto"]     = produto
    if principio: f["principio"]   = principio
    if cliente:   f["cliente"]     = cliente
    if doc:       f["doc"]         = doc
    if ano:       f["ano"]         = ano
    if mes:       f["mes"]         = mes
    if dia:       f["dia"]         = dia
    return f or None


def _expandir_uf(uf, consultor, mapa, user_ufs=None, so_clientes=False):
    """Expande UF/consultor e aplica filtro de setor do usuário.

    FAIL-CLOSED (mudança de 10/08/2026): usuário com setor restrito que
    pede UF/consultor fora do próprio escopo recebe um filtro IMPOSSÍVEL
    (zero linhas). Antes isso devolvia None = "sem filtro de UF" e o SQL
    carregava o país inteiro — um consultor LUIZ podia ler os dados da ANA
    com `?consultor=ANA` ou `?uf=SP`.
    """
    ufs_set = set()
    # Fase 5 (09/12/2026): o consultor SÓ DE CLIENTES (so_clientes, UFs `[]`) não
    # tem recorte por UF — o recorte dele é o dos clientes, aplicado por quem
    # chama (filtrar_so_clientes). O `?consultor=` é ignorado (vale o token) e o
    # `?uf=` só estreita. Antes, `[]` caía em "conjunto vazio = sem restrição" e
    # o `?consultor=LUIZ` / `?uf=PB` DEVOLVIA os dados do LUIZ para a ROBERTA.
    if so_clientes:
        consultor = None
    restrito = user_ufs is not None and not so_clientes

    # Se tem setor restrito, começa com as UFs do setor
    if restrito:
        ufs_set = set(user_ufs)

    # Se passou consultor explicitamente, intersecta
    if consultor:
        ufs_cons = {u.upper() for u in mapa.get(consultor.upper(), [])}
        if restrito or ufs_set:
            ufs_set &= ufs_cons
        else:
            ufs_set = ufs_cons

    # Se passou UF explicitamente, intersecta
    if uf:
        uf_upper = uf.strip().upper()
        if uf_upper in mapa:
            ufs_manual = {u.upper() for u in mapa[uf_upper]}
        else:
            ufs_manual = {u for u in uf_upper.split(";") if u.strip()}
        if restrito or ufs_set:
            ufs_set &= ufs_manual
        else:
            ufs_set = ufs_manual

    if not ufs_set:
        if restrito:
            # Escopo pedido não intersecta o setor → zero linhas, nunca "tudo"
            return ";;SEM_ACESSO_UF;;"
        return None

    return ";".join(sorted(ufs_set))


def _expandir_uf_old(uf, consultor, mapa):
    """Versão original sem filtro de setor (mantida para compatibilidade)."""
    if consultor:
        ufs = mapa.get(consultor.upper(), [])
        if ufs:
            return ";".join(ufs)
    if uf:
        uf_upper = uf.strip().upper()
        if uf_upper in mapa:
            return ";".join(mapa[uf_upper])
        return uf
    return None


# ---------------------------------------------------------------------------
# GET /api/vendas/  — notas fiscais com filtros completos
# ---------------------------------------------------------------------------

@router.get("/")
def listar_vendas(
    uf:        str = Query(None),
    lab:       str = Query(None),
    produto:   str = Query(None),
    principio: str = Query(None),
    cliente:   str = Query(None),
    doc:       str = Query(None),
    ano:       str = Query(None),
    mes:       str = Query(None),
    consultor: str = Query(None),
    page:      int = Query(1, ge=1, description="Número da página"),
    page_size: int = Query(500, ge=1, le=5000, description="Registros por página"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    proprios = clientes_proprios(current_user)  # None = não é consultor só de clientes
    uf_efetivo = _expandir_uf(uf, consultor, get_mapa_consultores(), user_ufs=get_user_ufs(current_user),
                              so_clientes=proprios is not None)
    filtros = _montar_filtros(uf_efetivo, lab, produto, principio, cliente, doc, ano, mes)
    if proprios is not None:
        if not proprios:  # sem cliente alocado: nada (lista vazia NÃO é "sem filtro")
            return {"total": 0, "vendas": []}
        filtros = {**(filtros or {}), "clientes_equivalentes": proprios}
    # Usa contar_vendas (SQL COUNT) + carregar_vendas com LIMIT/OFFSET — evita carregar tudo
    # Nota: usa backend.db (DatabaseManager) diretamente para suportar limite/offset
    total = backend.db.contar_vendas(filtros)
    if total == 0:
        return {"total": 0, "vendas": []}
    offset = (page - 1) * page_size
    df = backend.db.carregar_vendas(filtros, limite=page_size, offset=offset)
    if df is None or df.empty:
        return {"total": total, "vendas": []}
    df = df.fillna("").astype(str)
    from app.reme_col import anexar_por_produto
    anexar_por_produto(backend, df)
    return {"total": total, "pagina": page, "pagina_tamanho": page_size,
            "vendas": df.to_dict(orient="records")}


# ---------------------------------------------------------------------------
# GET /api/vendas/agrupado
# ---------------------------------------------------------------------------
@router.get("/agrupado")
def agrupado(
    uf:        str = Query(None),
    lab:       str = Query(None),
    produto:   str = Query(None),
    principio: str = Query(None),
    cliente:   str = Query(None),
    doc:       str = Query(None),
    ano:       str = Query(None),
    mes:       str = Query(None),
    consultor: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    mapa = get_mapa_consultores()
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes
    if proprios is not None:
        consultor = None  # vale o token, nunca o ?consultor=
    uf_efetivo = _expandir_uf(uf, consultor, mapa, user_ufs=get_user_ufs(current_user),
                              so_clientes=proprios is not None)
    filtros = _montar_filtros(uf_efetivo, lab, produto, principio, cliente, doc, ano, mes)
    # Carrega completa UMA vez (cacheada) e deriva filtrada em vez de carregar duas vezes
    df_full = backend.carregar_vendas()
    df_filt = backend.carregar_vendas(filtros) if filtros else df_full

    # Aplica filtro de consultor com suporte a clientes exclusivos
    if proprios is not None:
        df_filt = filtrar_so_clientes(df_filt, proprios, "cliente")
    if consultor:
        df_filt = aplicar_filtro_consultor(df_filt, consultor, col_uf='uf', col_cliente='cliente')

    if df_filt is None or df_filt.empty:
        return {"total_geral": 0, "registros_analisados": 0, "consultores": [], "ufs": [],
                "produtos": [], "laboratorios": [], "orgaos": []}

    try:
        prod_df, lab_df, uf_tot, org_df, consultor_tot = backend.filtrar_agrupar_vendas(df_filt, df_full, mapa)
    except Exception:
        logger.exception("Erro em filtrar_agrupar_vendas")
        raise

    # Totais por consultor — cientes de clientes específicos (ex.: ROBERTA).
    # Substitui o consultor_tot (só por UF) do serviço de vendas.
    consultores = calcular_chips_consultores(
        df_filt, col_uf="uf", col_cliente="cliente", col_valor="valor_total"
    )
    if not consultores:
        consultores = sorted(
            [{"nome": k, "total": float(v)} for k, v in consultor_tot.items()],
            key=lambda x: x["total"], reverse=True,
        )
    ufs = sorted([{"uf": k, "total": float(v)} for k, v in uf_tot.items() if float(v) > 0], key=lambda x: x["total"], reverse=True)
    total_geral = float(sum(uf_tot.values()))

    def df_to_records(df):
        if df is None or df.empty:
            return []
        return df.fillna("").astype(str).to_dict(orient="records")

    return {
        "total_geral": total_geral,
        "registros_analisados": len(df_filt),
        "consultores": consultores,
        "ufs": ufs,
        "produtos":     df_to_records(prod_df),
        "laboratorios": df_to_records(lab_df),
        "orgaos":       df_to_records(org_df),
    }


# ---------------------------------------------------------------------------
# GET /api/vendas/por_mes — faturamento por mês (aba "Mensal" da tela de vendas)
# Obedece os mesmos filtros do /agrupado: painel de filtros, chips de
# consultor/UF, setor do usuário e consultor global.
# ---------------------------------------------------------------------------
@router.get("/por_mes")
def vendas_por_mes(
    uf:        str = Query(None),
    lab:       str = Query(None),
    produto:   str = Query(None),
    principio: str = Query(None),
    cliente:   str = Query(None),
    doc:       str = Query(None),
    ano:       str = Query(None),
    mes:       str = Query(None),
    consultor: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    mapa = get_mapa_consultores()
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes
    if proprios is not None:
        consultor = None  # vale o token, nunca o ?consultor=
    uf_efetivo = _expandir_uf(uf, consultor, mapa, user_ufs=get_user_ufs(current_user),
                              so_clientes=proprios is not None)
    filtros = _montar_filtros(uf_efetivo, lab, produto, principio, cliente, doc, ano, mes)
    # Carrega completa UMA vez (cacheada) e deriva filtrada — mesmo padrão do /agrupado
    df_full = backend.carregar_vendas()
    df_filt = backend.carregar_vendas(filtros) if filtros else df_full

    if proprios is not None:
        df_filt = filtrar_so_clientes(df_filt, proprios, "cliente")
    if consultor:
        df_filt = aplicar_filtro_consultor(df_filt, consultor, col_uf='uf', col_cliente='cliente')

    if df_filt is None or df_filt.empty:
        return {"meses": [], "total_geral": 0.0, "registros_analisados": 0}

    try:
        # copy() é obrigatório: sem filtros, df_filt É df_full (mesmo objeto) —
        # evita poluir o cache de carregar_vendas() com as colunas novas.
        # Coerção idêntica à de filtrar_agrupar_vendas para o total dos meses
        # bater com o total_geral exibido na página (vindo do /agrupado).
        df = df_filt.copy()
        df["valor_total"] = pd.to_numeric(df.get("valor_total"), errors="coerce").fillna(0.0)
        df["quantidade"] = pd.to_numeric(df.get("quantidade"), errors="coerce").fillna(0.0)
        df["data"] = pd.to_datetime(df.get("data_emissao"), errors="coerce")
        df = df.dropna(subset=["data"])
        df["ano"] = df["data"].dt.year
        df["mes"] = df["data"].dt.month
        g = df.groupby(["ano", "mes"], as_index=False)[["valor_total", "quantidade"]].sum()
        g = g.sort_values(["ano", "mes"])
        meses = [
            {"ano": int(r["ano"]), "mes": int(r["mes"]),
             "total_valor": round(float(r["valor_total"]), 2),
             "total_qtd": round(float(r["quantidade"]), 2)}
            for _, r in g.iterrows()
        ]
        return {"meses": meses,
                "total_geral": round(sum(m["total_valor"] for m in meses), 2),
                "registros_analisados": len(df_filt)}
    except Exception:
        logger.exception("Erro em vendas_por_mes")
        raise


# ---------------------------------------------------------------------------
# GET /api/vendas/anos
# ---------------------------------------------------------------------------
@router.get("/anos")
def anos_disponiveis(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna anos disponíveis via SQL direto — 1000x mais rápido que carregar DataFrame."""
    try:
        conn = backend.db.get_connection()
        rows = conn.execute(
            "SELECT DISTINCT strftime('%Y', data_emissao) AS ano FROM vendas "
            "WHERE data_emissao IS NOT NULL ORDER BY ano DESC"
        ).fetchall()
        conn.close()
        anos = [r[0] for r in rows if r[0]]
        return {"anos": anos}
    except Exception:
        return {"anos": []}


# ---------------------------------------------------------------------------
# GET /api/vendas/previsao
# ---------------------------------------------------------------------------
@router.get("/previsao")
def previsao_compras(
    mes_ano:  str = Query(..., description="MM/YYYY"),
    uf:       str = Query(None),
    consultor: str = Query(None),
    cliente:  str = Query(None),
    lab:      str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes
    uf_efetivo = _expandir_uf(uf, consultor, get_mapa_consultores(), user_ufs=get_user_ufs(current_user),
                              so_clientes=proprios is not None)
    filtros = _montar_filtros(uf=uf_efetivo, lab=lab, cliente=cliente)
    mapa = get_mapa_consultores()
    # Carrega completa UMA vez (cacheada) em vez de duas chamadas separadas
    df_full = backend.carregar_vendas()
    df_filt = backend.carregar_vendas(filtros) if filtros else df_full
    if proprios is not None:
        # o histórico (df_full) do consultor também fica só nos clientes dele
        df_filt = filtrar_so_clientes(df_filt, proprios, "cliente")
        df_full = filtrar_so_clientes(df_full, proprios, "cliente")
    if df_filt is None or df_filt.empty:
        return {"dados": [], "total_valor": 0.0, "total_qtd": 0.0, "mes_ano": mes_ano}
    try:
        prod_df, _, _, _, _ = backend.filtrar_agrupar_vendas(df_filt, df_full, mapa)
        df_prev, total_valor, total_qtd = backend.gerar_relatorio_previsao_compras(
            prod_df, mes_ano,
            filtro_uf=uf or "", filtro_cliente=cliente or "", filtro_lab=lab or "",
            df_vendas_raw=df_full,
        )
        dados = []
        if df_prev is not None and not df_prev.empty:
            dados = df_prev.fillna("").astype(str).to_dict(orient="records")
        return {"dados": dados, "total_valor": float(total_valor), "total_qtd": float(total_qtd), "mes_ano": mes_ano}
    except Exception as e:
        logger.exception("Erro em previsao_compras")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# GET /api/vendas/busca — busca por empenho/NF/contrato + cliente unificado
# ---------------------------------------------------------------------------
@router.get("/busca")
def buscar_vendas_empenho(
    termo:   str = Query(..., description="Empenho, NF ou contrato a buscar"),
    cliente: str = Query(None, description="Nome do cliente/órgão (para filtrar)"),
    uf:      str = Query(None, description="UF do cliente"),
    consultor: str = Query(None, description="Nome do consultor (expande para UFs dele)"),
    page:      int = Query(1, ge=1, description="Número da página"),
    page_size: int = Query(200, ge=1, le=2000, description="Registros por página"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """
    Busca vendas por empenho, número de NF ou contrato — via SQL direto,
    usando FTS5 quando disponível (100x mais rápido) com fallback para LIKE.
    """
    try:
        termo_clean = str(termo).strip()
        conn = backend.db.get_connection()

        # Tenta usar FTS5 (muito mais rápido para busca textual)
        try:
            fts_test = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='vendas_fts'"
            ).fetchone()
        except Exception:
            fts_test = None

        base_query = """
            SELECT v.* FROM vendas v
            INNER JOIN vendas_fts fts ON v.id = fts.rowid
            WHERE vendas_fts MATCH ?
        """
        params = [termo_clean]
        use_fts = False

        if fts_test:
            try:
                conn.execute("SELECT 1 FROM vendas_fts LIMIT 1")
                use_fts = True
            except Exception:
                pass

        if not use_fts:
            # Fallback: LIKE (mais lento, mas funciona sempre)
            termo_busca = f"%{termo_clean}%"
            base_query = """
                SELECT v.* FROM vendas v
                WHERE (v.empenho LIKE ? OR v.numero_nf LIKE ? OR v.contrato LIKE ? OR v.observacoes LIKE ?)
            """
            params = [termo_busca, termo_busca, termo_busca, termo_busca]

        # Filtros adicionais.
        # Isolamento (mudança de 10/08/2026): a busca antes era GLOBAL para
        # consultor — qualquer um achava venda de qualquer UF com um termo.
        # Agora as UFs do SETOR DO TOKEN são sempre aplicadas no SQL; o
        # ?consultor=/?uf= do front só estreitam (interseção fail-closed).
        from app.mapa import get_mapa_consultores as _get_mapa
        user_ufs = get_user_ufs(current_user)
        proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes
        if proprios is not None:
            if not proprios:
                return {"total": 0, "vendas": []}
            # recorte pelos clientes do TOKEN; o ?consultor= é ignorado e o ?uf= só estreita
            marcas = ",".join("?" for _ in proprios)
            base_query += f" AND UPPER(TRIM(v.cliente)) IN ({marcas})"
            params.extend(sorted({str(c).strip().upper() for c in proprios}))
            if uf:
                ufs_pedidas = sorted({u.strip().upper() for u in uf.split(";") if u.strip()})
                if ufs_pedidas:
                    base_query += f" AND v.uf IN ({','.join('?' for _ in ufs_pedidas)})"
                    params.extend(ufs_pedidas)
        elif user_ufs is not None:
            ufs_efetivas = {u.upper() for u in user_ufs}
            if consultor:
                ufs_cons = {u.upper() for u in _get_mapa().get(consultor.upper(), [])}
                ufs_efetivas &= ufs_cons
            if uf:
                ufs_efetivas &= {u.strip().upper() for u in uf.split(";") if u.strip()}
            if not ufs_efetivas:
                # Escopo pedido fora do setor → zero resultados, nunca "tudo"
                return {"total": 0, "vendas": []}
            placeholders = ",".join("?" for _ in ufs_efetivas)
            base_query += f" AND v.uf IN ({placeholders})"
            params.extend(sorted(ufs_efetivas))
        else:
            if consultor:
                mapa = _get_mapa()
                ufs_cons = mapa.get(consultor.upper(), [])
                if ufs_cons:
                    placeholders = ",".join("?" for _ in ufs_cons)
                    base_query += f" AND v.uf IN ({placeholders})"
                    params.extend(ufs_cons)

            if uf:
                base_query += " AND v.uf = ?"
                params.append(uf.strip().upper())

        if cliente:
            base_query += " AND LOWER(TRIM(v.cliente)) LIKE ?"
            params.append(f"%{str(cliente).strip().lower()}%")

        # Contagem
        count_query = "SELECT COUNT(*) FROM (" + base_query + ")"
        cursor = conn.cursor()
        cursor.execute(count_query, params)
        total = cursor.fetchone()[0]

        # Paginação
        offset = (page - 1) * page_size
        query = base_query + " ORDER BY v.data_emissao DESC LIMIT ? OFFSET ?"
        params.extend([page_size, offset])

        df = pd.read_sql_query(query, conn, params=params)
        conn.close()

        if df.empty:
            return {"total": 0, "vendas": []}

        df = df.fillna("").astype(str)
        return {"total": total, "pagina": page, "pagina_tamanho": page_size,
                "vendas": df.to_dict(orient="records")}

    except Exception as e:
        logger.exception("Erro em buscar_vendas_empenho")
        return {"total": 0, "vendas": [], "erro": erro_interno(e)}


# ---------------------------------------------------------------------------
# POST /api/vendas/reprocessar_empenhos — re-extrai empenho/contrato das obs
# ---------------------------------------------------------------------------
@router.post("/reprocessar_empenhos")
def reprocessar_empenhos(
    apenas_pendentes: bool = Query(False, description="Se true, só reprocessa onde empenho está vazio (comportamento antigo)"),
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Re-extrai EMPENHO, MODALIDADE e CONTRATO do campo observacoes ("OBS DA
    NOTA") usando a extração compartilhada e mais robusta em
    services.utils.extrair_dados_obs (VendasService.reprocessar_empenhos_observacoes).

    Por padrão roda em TODAS as vendas com observações preenchidas — não só
    nas que nunca tiveram empenho extraído — para também corrigir registros
    antigos onde o CONTRATO "vazou" para dentro do endereço de entrega
    (quando a OBS não tinha o separador " - " antes do próximo rótulo) ou
    onde a OBS usava "EMP:"/"MOD:" em vez de "EMPENHO:"/"MODALIDADE:".
    Só grava no banco os registros cujo valor extraído realmente mudou.
    """
    try:
        resultado = backend.vendas.reprocessar_empenhos_observacoes(apenas_pendentes=apenas_pendentes)
        try:
            from app.routers.cmm import invalidar_cache_vendas
            invalidar_cache_vendas()
        except Exception:
            pass
        # Reconstroi agregado e limpa cache TTL
        invalidar_todo_cache(backend)
        return resultado
    except Exception as e:
        logger.exception("Erro em reprocessar_empenhos")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# POST /api/vendas/reindexar_fts — reconstrói o índice de busca textual
# ---------------------------------------------------------------------------
@router.post("/reindexar_fts")
def reindexar_fts(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Reconstrói o índice FTS5 de busca textual (após importações em massa)."""
    try:
        conn = backend.db.get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("DELETE FROM vendas_fts")
            cursor.execute("""
                INSERT INTO vendas_fts(rowid, empenho, numero_nf, contrato, observacoes)
                SELECT id, empenho, numero_nf, contrato, observacoes FROM vendas
                WHERE empenho IS NOT NULL OR numero_nf IS NOT NULL OR contrato IS NOT NULL OR observacoes IS NOT NULL
            """)
            conn.commit()
            total = cursor.rowcount
            return {"ok": True, "mensagem": f"Índice FTS reconstruído: {total} registros."}
        except Exception as fts_e:
            # 07/12/2026 (Fase 3): sem o texto da exceção na resposta.
            return {"ok": False, "mensagem": "FTS não disponível. " + erro_interno(fts_e)}
        finally:
            conn.close()
    except Exception as e:
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# Utilitário: invalida todo o cache (TTL + materialized view)
# Chamado automaticamente após importações e deleções.
# ---------------------------------------------------------------------------
def invalidar_todo_cache(backend) -> dict:
    """Invalida cache TTL e reconstrói materialized view agg_vendas_mensal."""
    from app.cache import cache as ttl_cache
    ttl_cache.invalidate_all()
    try:
        from app.routers.cmm import invalidar_cache_vendas as inv_cmm
        inv_cmm()
    except Exception as e:
        logger.warning("Cache não invalidado (%s) — a tela pode mostrar dado velho.", e)
    # Reconstrói o agregado
    return backend.db.reagregar_vendas()


def pos_importacao_vendas(backend, callback_status=None) -> dict:
    """Passo ÚNICO depois de toda importação de vendas que GRAVOU.

    Criado em 07/12/2026 (item 6 dos riscos): cada caminho fazia o seu pedaço.
    As importações do MobileLink e da pasta Onco+ marcavam a data, limpavam os
    caches e reagregavam; o upload manual (`importar.py`) só limpava o cache do
    CMM — o Dashboard Comparativo seguia com os totais velhos até alguém
    reagregar. Agora todos chamam esta função, e só DEPOIS de a gravação dar
    certo (quem falhou não marca a data).
    """
    data = set_import_date(backend, "vendas_ultima_importacao")
    if callback_status:
        callback_status("Reconstruindo agregado de vendas...")
    agregado = invalidar_todo_cache(backend)  # limpa o TTL e o CMM e reagrega
    if callback_status:
        callback_status(f"Agregado: {(agregado or {}).get('total', 0)} linhas")
    return {"data_importacao": data, "agregado": agregado}


# ---------------------------------------------------------------------------
# POST /api/vendas/reagregar — reconstrói materialized view manualmente
# ---------------------------------------------------------------------------
@router.post("/reagregar")
def reagregar_vendas(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Reconstrói a materialized view agg_vendas_mensal (após importações manuais)."""
    resultado = invalidar_todo_cache(backend)
    return resultado


# ---------------------------------------------------------------------------
# DELETE /api/vendas/
# ---------------------------------------------------------------------------
@router.delete("/")
def apagar_vendas(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    try:
        backend.db.limpar_tabela("vendas")
        # Zera tambem o historico de importacao, para reimportar do zero.
        try:
            backend.db.limpar_arquivos_importados()
        except Exception:
            logger.warning("Falha ao limpar historico de importacao", exc_info=True)
        # Limpa cache e agregação
        invalidar_todo_cache(backend)
        return {"ok": True, "mensagem": "Base de vendas e histórico de importação apagados com sucesso."}
    except Exception as e:
        logger.exception("Erro ao apagar vendas")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# POST /api/vendas/importar_onco
# ---------------------------------------------------------------------------
import threading
import queue as q_module
import json
from pydantic import BaseModel
from typing import Optional


class MobileLinkCredentials(BaseModel):
    usuario: Optional[str] = None
    senha: Optional[str] = None


@router.get("/mobilelink_disponivel")
def mobilelink_disponivel(current_user: dict = Depends(get_current_user)):
    try:
        import playwright  # noqa: F401
        return {"disponivel": True}
    except ImportError:
        return {"disponivel": False, "mensagem": "playwright não instalado"}


@router.post("/importar_mobilelink")
def importar_mobilelink(
    body: MobileLinkCredentials = None,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Fluxo completo igual ao desktop:
    1. MobileLink (Playwright + Chrome) baixa Onco+
    2. Importa arquivos da pasta (ADM VENDAS prioritário)
    """
    msg_queue = q_module.Queue()

    def callback_status(msg: str):
        msg_queue.put(("status", msg))

    def rodar():
        try:
            import sys as _sys, os as _os
            _sys.path.insert(0, _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", "..", "..", "..")))
            from script_mobilelink import executar_extracao_mobilelink
            from config import CAMINHOS

            pasta_onco = str(CAMINHOS["BASE"] / "Onco+")
            usuario = body.usuario if body and body.usuario else None
            senha = body.senha if body and body.senha else None

            callback_status("Abrindo Chrome (MobileLink)...")
            ok_onco, msg_onco = executar_extracao_mobilelink(pasta_onco, usuario=usuario, senha=senha)
            if ok_onco:
                callback_status(f"OK {msg_onco}")
            else:
                callback_status(f"Aviso: {msg_onco}. Continuando com arquivos existentes...")

            callback_status("Importando arquivos da pasta Onco+...")
            sucesso, resultado = backend.importar_arquivos_vendas(callback_status)
            if sucesso:
                pos_importacao_vendas(backend, callback_status)
                msg_queue.put(("ok", resultado))
            else:
                msg_queue.put(("erro", resultado))
        except Exception as e:
            logger.exception("Erro mobilelink")
            msg_queue.put(("erro", erro_interno(e)))
        finally:
            msg_queue.put(("fim", ""))

    t = threading.Thread(target=rodar, daemon=True)
    t.start()

    from fastapi.responses import StreamingResponse

    def gerar_eventos():
        while True:
            try:
                tipo, texto = msg_queue.get(timeout=600)
            except q_module.Empty:
                yield f"data: {json.dumps({'tipo': 'erro', 'texto': 'Timeout (10 min)'})}\n\n"
                break
            yield f"data: {json.dumps({'tipo': tipo, 'texto': texto})}\n\n"
            if tipo in ("ok", "erro", "fim"):
                break

    return StreamingResponse(gerar_eventos(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/importar_onco")
def importar_onco(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    msg_queue = q_module.Queue()

    def callback_status(msg: str):
        msg_queue.put(("status", msg))

    def rodar():
        try:
            sucesso, resultado = backend.importar_arquivos_vendas(callback_status)
            if sucesso:
                pos_importacao_vendas(backend, callback_status)
                msg_queue.put(("ok", resultado))
            else:
                msg_queue.put(("erro", resultado))
        except Exception as e:
            msg_queue.put(("erro", erro_interno(e)))
        finally:
            msg_queue.put(("fim", ""))

    t = threading.Thread(target=rodar, daemon=True)
    t.start()

    from fastapi.responses import StreamingResponse

    def gerar_eventos():
        while True:
            try:
                tipo, texto = msg_queue.get(timeout=300)
            except q_module.Empty:
                yield f"data: {json.dumps({'tipo': 'erro', 'texto': 'Timeout'})}\n\n"
                break
            yield f"data: {json.dumps({'tipo': tipo, 'texto': texto})}\n\n"
            if tipo in ("ok", "erro", "fim"):
                break

    return StreamingResponse(gerar_eventos(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
