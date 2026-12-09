"""Endpoints de contratos — delegam para ContratosService."""
import logging
from fastapi import APIRouter, Depends, Query
import pandas as pd
from app.deps import get_current_user, get_backend, get_user_ufs, clientes_proprios
from app.filtros import filtrar_so_clientes
from app.mapa import get_mapa_consultores, get_todos_clientes_alocados
from app.filtros import aplicar_filtro_consultor
from app.chips import calcular_chips_consultores
from app.utils.normalize import norm, norm_series, cols_norm, col_by_name as _col_by_name_util
from services.utils import parse_series_datetime_robust
from app.erro_seguro import erro_interno

logger = logging.getLogger("oncoprod.contratos")

router = APIRouter(prefix="/api/contratos", tags=["contratos"])


def _cols_lower(df):
    """Retorna dict nome_normalizado → nome_real (sem acentos, minúsculo, sem espaços)."""
    return cols_norm(df)


def _col_by_name(cols_lower, *nomes):
    """Retorna o nome real da coluna — insensível a acentos, case e espaços."""
    return _col_by_name_util(cols_lower, *nomes)


# ── Cache da carga de contratos ─────────────────────────────────────────────
#
# Guardado por ASSINATURA, e não por invalidação manual: antes de servir do
# cache, conta as linhas e olha o maior rowid da tabela. Se mudou, recarrega.
#
# A versão anterior dependia de alguém lembrar de chamar `invalidar_cache_...`
# depois de cada escrita — e já falhou: `zerar_banco_completo` limpava o cache
# de vendas e esquecia o de contratos, então a tela continuava mostrando 31 mil
# linhas de um banco vazio até reiniciar o servidor. Assinatura não esquece.
#
# Mesmo padrão que reservas.py já usava.
import threading
_contratos_cache = {"sig": None, "df": None}
_cache_lock = threading.Lock()


def _assinatura_contratos(db) -> tuple | None:
    """(nº de linhas, maior rowid) — muda a qualquer escrita na tabela."""
    try:
        with db._conn_scope() as conn:
            return conn.execute(
                "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM contratos").fetchone()
    except Exception as e:
        logger.warning(f"Assinatura de contratos indisponível: {e}")
        return None


def invalidar_cache_contratos():
    """Força recarga na próxima requisição.

    Com a assinatura, isto virou rede de segurança em vez de obrigação — a
    importação continua chamando por clareza, mas o cache já se corrigiria
    sozinho na requisição seguinte.
    """
    with _cache_lock:
        _contratos_cache["sig"] = None
        _contratos_cache["df"] = None

#: Coluna interna com a linha inteira em maiúsculas, para a busca livre.
#  Nunca sai na resposta — ver `_sem_internas`.
COL_BUSCA = "_busca"


def _montar_blob(df):
    """Concatena todas as colunas numa só, em maiúsculas, para busca livre."""
    import pandas as _pd
    colunas = [c for c in df.columns if c != COL_BUSCA]
    if not colunas:
        return _pd.Series([""] * len(df), index=df.index)
    blob = df[colunas[0]].astype(str)
    for c in colunas[1:]:
        blob = blob + "\x1f" + df[c].astype(str)
    return blob.str.upper()


def _sem_internas(df):
    """Prepara o DataFrame para virar JSON.

    Tira a coluna interna de busca e desfaz a compactação em `category` — sem
    isso o `fillna("")` do chamador levanta TypeError, porque "" não é uma das
    categorias.
    """
    from services.utils import descompactar_texto
    return descompactar_texto(df.drop(columns=[COL_BUSCA], errors="ignore"))


#: nomes que a coluna do cliente/órgão tem nas tabelas de contratos
_COLS_CLIENTE = ("orgao", "órgão", "cliente", "nome_cliente", "orgao_contrato")


def _col_cliente(df):
    return _col_by_name(_cols_lower(df), *_COLS_CLIENTE)


def _so_dos_clientes(df, clientes):
    """Fase 5 (09/12/2026): recorte do consultor SEM UF — só os clientes dele.
    Fail-closed: sem coluna de cliente (ou sem cliente alocado), vazio."""
    if df is None:
        return None
    col = _col_cliente(df)
    if not col or not clientes:
        return df.iloc[:0].copy()
    return filtrar_so_clientes(df, clientes, col).copy()


def _fatia_escopo(df, user_ufs, clientes=None):
    """Recorta a base pelo escopo do usuário ANTES de qualquer cópia.

    PLANO_ESCALA_100, etapa 4 (06/10/2026). Antes, toda requisição fazia
    `.copy()` da tabela inteira (32 mil contratos, ~61 MB descompactados) e só
    no fim filtrava a UF. Para o consultor, a fatia é de 3 a 14 vezes menor.

    Usa EXATAMENTE a mesma expressão do filtro de setor de `_aplicar_filtros`
    (UF da coluna uf_cliente, maiúscula, sem espaço, `isin`), que continua
    aplicado depois — o resultado final é idêntico, só a memória muda.
    Admin/supervisor (None) recebem a cópia inteira, como antes.
    """
    if df is None:
        return None
    if clientes is not None:
        return _so_dos_clientes(df, clientes)
    if user_ufs is None:
        return df.copy()
    c_uf = _col_by_name(_cols_lower(df), "uf_cliente", "ufcliente", "uf cliente", "uf", "estado")
    if not c_uf:
        return df.iloc[:0].copy()  # fail-closed, igual a _aplicar_filtros
    return df[df[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]


def _carregar_contratos(user_ufs=None, clientes=None):
    """Carrega a base de contratos (do cache em memória ou da tabela SQL).

    Com `user_ufs`, devolve só a fatia do escopo do usuário (ver
    `_fatia_escopo`). Sem ele, a base inteira — uso interno e admin.
    """
    try:
        from app.deps import get_backend as _gb
        b = _gb()
        sig = _assinatura_contratos(b.contratos.db)

        if sig is not None:
            with _cache_lock:
                if _contratos_cache["sig"] == sig and _contratos_cache["df"] is not None:
                    return _fatia_escopo(_contratos_cache["df"], user_ufs, clientes)

        df = b.contratos.db.carregar_dataframe("contratos")
        if df is not None and not df.empty:
            for c in ["id", "data_importacao"]:
                if c in df.columns:
                    df.drop(columns=[c], inplace=True)
            # Montado uma vez, junto com o cache: paga ~450 ms aqui para que
            # cada busca livre depois custe milissegundos.
            df[COL_BUSCA] = _montar_blob(df)
            # Texto repetitivo vira `category`: 61,5 → 12,1 MB nesta tabela.
            # A saída passa por `_sem_internas`, que desfaz antes de serializar.
            from services.utils import compactar_texto
            compactar_texto(df)
            with _cache_lock:
                _contratos_cache["sig"] = sig
                _contratos_cache["df"] = df.copy()
            return df if (user_ufs is None and clientes is None) else _fatia_escopo(df, user_ufs, clientes)
    except Exception as e:
        logger.warning(f"Erro ao carregar contratos: {e}")
    try:
        from app.deps import get_backend as _gb
        df = _gb().carregar_painel_contratos()
        return df if (user_ufs is None and clientes is None) else _fatia_escopo(df, user_ufs, clientes)
    except Exception as e:
        logger.warning(f"Fallback de carregar_painel_contratos falhou: {e}")
        return None


def _aplicar_filtros(df, uf=None, consultor=None, ano=None, mes=None, lab=None,
                     produto=None, principio_ativo=None, cliente=None, doc=None,
                     vigencia=None, termo=None, user_ufs=None, clientes=None):
    """Aplica filtros opcionais em um DataFrame de contratos.

    user_ufs: lista de UFs permitidas para o usuário logado (filtro automático de setor).
    """
    if df is None or df.empty:
        return df

    cl = _cols_lower(df)

    # UF — suporta nome de consultor (expande para UFs do mapa)
    if uf:
        c_uf = _col_by_name(cl, "uf_cliente", "ufcliente", "uf cliente", "uf", "estado")
        if c_uf:
            uf_norm = norm(uf)
            mapa = get_mapa_consultores()
            # testa se é nome de consultor (mapa usa UPPER)
            mapa_norm = {norm(k): v for k, v in mapa.items()}
            if uf_norm in mapa_norm:
                ufs_lista = {norm(u) for u in mapa_norm[uf_norm]}
                df = df[norm_series(df[c_uf]).isin(ufs_lista)]
            else:
                df = df[norm_series(df[c_uf]) == uf_norm]

    if consultor:
        # Expande nome do consultor para as UFs dele (igual vendas/_expandir_uf)
        c_uf = _col_by_name(cl, "uf_cliente", "ufcliente", "uf cliente", "uf", "estado")
        if c_uf:
            mapa = get_mapa_consultores()
            ufs_cons = {norm(u) for u in mapa.get(consultor.upper(), [])}
            if ufs_cons:
                df = df[norm_series(df[c_uf]).isin(ufs_cons)]
        # Aplica filtro de clientes exclusivos (remove clientes de outros consultores)
        c_cliente = _col_by_name(cl, "orgao", "orgão", "órgão", "cliente", "cliente orgao", "cliente_orgao")
        if c_cliente:
            df = aplicar_filtro_consultor(
                df, consultor,
                col_uf=c_uf or 'UF',
                col_cliente=c_cliente,
            )

    if lab:
        c = _col_by_name(cl, "laboratorio", "laboratório", "loja", "lab", "fornecedor", "empresa")
        if c:
            df = df[norm_series(df[c]).str.contains(norm(lab), na=False, regex=False)]

    if produto:
        c = _col_by_name(cl, "produto", "descricao", "descrição", "principio ativo", "principio_ativo")
        if c:
            df = df[norm_series(df[c]).str.contains(norm(produto), na=False, regex=False)]

    if principio_ativo:
        # Campo dedicado — "Produto" busca no nome comercial/descrição; aqui é
        # só a coluna do princípio ativo (a molécula), que pode ser bem
        # diferente da marca (ex.: KEYTRUDA vs PEMBROLIZUMABE).
        c = _col_by_name(cl, "principio_ativo", "principio ativo", "principioativo")
        if c:
            df = df[norm_series(df[c]).str.contains(norm(principio_ativo), na=False, regex=False)]

    if cliente:
        c = _col_by_name(cl, "orgao", "orgão", "órgão", "cliente", "cliente orgao", "cliente_orgao")
        if c:
            df = df[norm_series(df[c]).str.contains(norm(cliente), na=False, regex=False)]

    if doc:
        c_emp = _col_by_name(cl, "empenho")
        c_con = _col_by_name(cl, "contrato", "no contrato", "nº contrato", "numero contrato", "numero_contrato")
        c_proc = _col_by_name(cl, "processo", "nº processo", "numero processo", "numero_processo")
        if c_emp or c_con or c_proc:
            doc_norm = norm(doc)
            mask = pd.Series(False, index=df.index)
            if c_emp:
                mask |= norm_series(df[c_emp]).str.contains(doc_norm, na=False, regex=False)
            if c_con:
                mask |= norm_series(df[c_con]).str.contains(doc_norm, na=False, regex=False)
            if c_proc:
                mask |= norm_series(df[c_proc]).str.contains(doc_norm, na=False, regex=False)
            df = df[mask]

    if ano:
        # Tenta várias colunas que podem conter ano
        for nome_tentativa in ("data_vencimento", "data_assinatura", "ano", "vigencia", "vigência",
                               "data_vigencia", "data"):
            c = cl.get(nome_tentativa.lower())
            if c:
                try:
                    dt = parse_series_datetime_robust(df[c])
                    mask = dt.dt.year == int(ano)
                    if mask.any():
                        df = df[mask]
                        break
                except Exception:
                    # Fallback: busca textual
                    mask = df[c].astype(str).str.contains(str(ano), na=False)
                    if mask.any():
                        df = df[mask]
                        break

    if mes:
        c = _col_by_name(cl, "data_vencimento", "vigencia", "vigência", "data_vigencia", "data")
        if c:
            try:
                dt = parse_series_datetime_robust(df[c])
                df = df[dt.dt.month == int(mes)]
            except Exception:
                pass

    if vigencia:
        c_vig = _col_by_name(cl, "vigencia", "vigência", "data_vencimento", "vigencia_do_contrato", "data fim", "validade")
        if c_vig:
            try:
                dt_vig = parse_series_datetime_robust(df[c_vig])
                hoje = pd.Timestamp.now()
                if vigencia.upper() == "SIM":
                    df = df[dt_vig >= hoje]
                elif vigencia.upper() in ("NÃO", "NAO"):
                    df = df[dt_vig < hoje]
            except Exception:
                pass

    if termo:
        # Busca livre sobre a linha inteira. O caminho antigo era um
        # `df.apply` que convertia as 32 colunas para texto a CADA busca —
        # 447 ms em 31 mil contratos. O blob é montado uma vez só, junto com o
        # cache, e aqui sobra um único `str.contains`.
        blob = df[COL_BUSCA] if COL_BUSCA in df.columns else _montar_blob(df)
        df = df[blob.str.contains(termo.upper(), na=False, regex=False)]

    # Filtro automático de setor do usuário.
    # `is not None` (não `if user_ufs:`): lista vazia (consultor sem UFs no
    # mapa) também deve zerar o resultado — consultor sem escopo não vê nada.
    if clientes is not None:
        df = _so_dos_clientes(df, clientes)  # Fase 5: consultor sem UF
    elif user_ufs is not None:
        c_uf = _col_by_name(cl, "uf_cliente", "ufcliente", "uf cliente", "uf", "estado")
        if c_uf:
            df = df[df[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]
        else:
            # Sem coluna de UF não há como isolar — devolve vazio (fail-closed)
            df = df.iloc[:0]

    return df


@router.get("/")
def listar_contratos(
    uf:       str = Query(None),
    consultor:str = Query(None),
    ano:      str = Query(None),
    mes:      str = Query(None),
    lab:      str = Query(None),
    produto:  str = Query(None),
    principio_ativo: str = Query(None, description="Contém — busca só na coluna do princípio ativo"),
    cliente:  str = Query(None),
    doc:      str = Query(None),
    vigencia: str = Query(None, description="SIM | NÃO"),
    termo:    str = Query(None),
    page:     int = Query(1, ge=1, description="Número da página"),
    page_size: int = Query(50, ge=1, le=200000, description="Registros por página"),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna o painel de contratos com filtros completos e paginação."""
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    try:
        df = _carregar_contratos(user_ufs, proprios)
    except Exception as e:
        logger.exception("Falha em listar contratos")
        return {"erro": erro_interno(e), "total": 0, "contratos": []}

    if df is None or df.empty:
        return {"total": 0, "contratos": []}

    df = _aplicar_filtros(df, uf=uf, consultor=consultor, ano=ano, mes=mes,
                          lab=lab, produto=produto, principio_ativo=principio_ativo,
                          cliente=cliente, doc=doc,
                          vigencia=vigencia, termo=termo, user_ufs=user_ufs, clientes=proprios)

    if df.empty:
        return {"total": 0, "contratos": []}

    total = len(df)
    offset = (page - 1) * page_size
    df = _sem_internas(df.iloc[offset:offset + page_size]).fillna("").astype(str)

    # Responsabilidade de aquisição (REME). Calculada só na página devolvida,
    # para não classificar 31 mil linhas a cada requisição.
    cl = _cols_lower(df)
    from app.reme_col import anexar_por_principio
    anexar_por_principio(
        backend, df,
        col_principio=_col_by_name(cl, "principio_ativo", "principio ativo", "principioativo"),
        col_descricao=_col_by_name(cl, "descricao", "descrição"),
    )

    return {"total": total, "total_filtrado": total, "pagina": page, "pagina_tamanho": page_size,
            "contratos": df.to_dict(orient="records")}


@router.get("/chips")
def chips_contratos(
    uf:       str = Query(None),
    consultor:str = Query(None),
    ano:      str = Query(None),
    mes:      str = Query(None),
    lab:      str = Query(None),
    produto:  str = Query(None),
    principio_ativo: str = Query(None),
    cliente:  str = Query(None),
    doc:      str = Query(None),
    vigencia: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna totais VL_TOTAL por UF e por consultor.
    Usa agg_contratos (materialized view) quando não há filtros complexos."""
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    try:
        # Tenta agg_contratos para consultas sem filtros complexos.
        # Se há clientes específicos alocados (ex.: ROBERTA), o agg (só por UF)
        # não consegue reatribuí-los; nesse caso usa o caminho row-level.
        usar_agg = (not any([consultor, lab, produto, principio_ativo, cliente, doc, vigencia, mes])
                    and not get_todos_clientes_alocados()
                    and proprios is None)  # Fase 5: o agg é só por UF, não recorta por cliente
        if usar_agg:
            ano_int = int(ano) if ano else None
            # Escopo no WHERE (etapa 4). Antes: `if user_ufs:` depois da leitura
            # — lista vazia (consultor só com clientes específicos) é falsa em
            # Python e pulava o filtro, mostrando os totais do país inteiro.
            df_agg = backend.db.carregar_agg_contratos(uf=uf, vigencia_ano=ano_int,
                                                       ufs_permitidas=user_ufs)
            if not df_agg.empty:

                uf_totals = df_agg.groupby("uf")["vl_total"].sum()
                ufs = [{"uf": str(u), "total": float(v)} for u, v in uf_totals.sort_values(ascending=False).items()]

                mapa = get_mapa_consultores()
                uf_map = dict(uf_totals)
                consultores = []
                for nome, ufs_c in mapa.items():
                    total = sum(uf_map.get(u.upper(), 0.0) for u in ufs_c)
                    if total > 0:
                        consultores.append({"nome": nome, "total": float(total)})
                consultores.sort(key=lambda x: x["total"], reverse=True)
                return {"consultores": consultores, "ufs": ufs}

        # Fallback: carrega a fatia do escopo do usuário
        df = _carregar_contratos(user_ufs, proprios)
        if df is None or df.empty:
            return {"consultores": [], "ufs": []}

        df = _aplicar_filtros(df, uf=uf, consultor=consultor, ano=ano, mes=mes,
                              lab=lab, produto=produto, principio_ativo=principio_ativo,
                              cliente=cliente, doc=doc,
                              vigencia=vigencia, user_ufs=user_ufs, clientes=proprios)

        cl = _cols_lower(df)
        col_uf = _col_by_name(cl, "ufcliente", "uf_cliente", "uf", "estado")
        col_vl = _col_by_name(cl, "vl_total", "valor_total")
        if not col_uf:
            return {"consultores": [], "ufs": []}

        uf_series = df[col_uf].astype(str).str.upper().str.strip()
        df["_vl"] = pd.to_numeric(df.get(col_vl) if col_vl else pd.Series(1.0, index=df.index), errors="coerce").fillna(0) if col_vl else 1.0

        uf_totals = df.groupby(uf_series)["_vl"].sum()
        uf_totals = uf_totals[uf_totals.index.notna() & (uf_totals.index != "") & (uf_totals.index != "NAN")]
        ufs = [{"uf": str(u), "total": float(v)} for u, v in uf_totals.sort_values(ascending=False).items()]

        # Totais por consultor — cientes de clientes específicos (ex.: ROBERTA)
        col_cliente = _col_by_name(cl, "orgao", "orgão", "cliente", "orgaocliente")
        consultores = calcular_chips_consultores(
            df, col_uf=col_uf, col_cliente=col_cliente, col_valor=col_vl
        )

        return {"consultores": consultores, "ufs": ufs}
    except Exception:
        logger.exception("Erro em chips_contratos")
        return {"consultores": [], "ufs": []}


@router.get("/resumo")
def resumo_financeiro(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna totais financeiros agregados por UF."""
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    try:
        df = _carregar_contratos(user_ufs, proprios)
    except Exception as e:
        logger.exception("Falha em resumo financeiro")
        return {"erro": erro_interno(e)}

    if df is None or df.empty:
        return {}

    # Aplica filtro de setor
    if proprios is not None:
        df = _so_dos_clientes(df, proprios)  # Fase 5: consultor sem UF
    elif user_ufs is not None:
        cl = _cols_lower(df)
        c_uf = _col_by_name(cl, "uf_cliente", "ufcliente", "uf cliente", "uf", "estado")
        if c_uf:
            df = df[df[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]

    try:
        return backend.calcular_resumo_financeiro(df)
    except Exception as e:
        logger.exception("Falha em resumo financeiro")
        return {"erro": erro_interno(e)}


# ---------------------------------------------------------------------------
# Stats de cabeçalho: VL Total e Conversão Média (respeita filtros)
# ---------------------------------------------------------------------------
@router.get("/stats")
def stats_contratos(
    uf:       str = Query(None),
    consultor:str = Query(None),
    ano:      str = Query(None),
    mes:      str = Query(None),
    lab:      str = Query(None),
    produto:  str = Query(None),
    principio_ativo: str = Query(None),
    cliente:  str = Query(None),
    doc:      str = Query(None),
    vigencia: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """
    Retorna totais agregados para o header da ContratosPage.
    Respeita os filtros para que os cards reflitam os dados visíveis.
    """
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    try:
        df = _carregar_contratos(user_ufs, proprios)
        if df is None or df.empty:
            return {"total_contratos": 0, "vl_total": 0.0, "faturado_total": 0.0, "conversao_media": 0.0}

        df = _aplicar_filtros(df, uf=uf, consultor=consultor, ano=ano, mes=mes,
                              lab=lab, produto=produto, principio_ativo=principio_ativo,
                              cliente=cliente, doc=doc,
                              vigencia=vigencia, user_ufs=user_ufs, clientes=proprios)

        cl = _cols_lower(df)

        col_vl   = _col_by_name(cl, "vl_total", "valor_total")
        col_fat  = _col_by_name(cl, "faturado", "faturado_total")
        col_conv = _col_by_name(cl, "taxa_conversao", "taxa_de_conversao", "conversao")

        vl_total    = float(pd.to_numeric(df[col_vl],  errors="coerce").sum()) if col_vl  else 0.0
        fat_total   = float(pd.to_numeric(df[col_fat], errors="coerce").sum()) if col_fat else 0.0

        conv_media = 0.0
        if col_conv:
            conv_vals = df[col_conv].astype(str).str.replace("%", "").str.replace(",", ".")
            conv_num  = pd.to_numeric(conv_vals, errors="coerce").dropna()
            if not conv_num.empty:
                conv_media = float(conv_num.mean())

        return {
            "total_contratos": len(df),
            "vl_total": vl_total,
            "faturado_total": fat_total,
            "conversao_media": conv_media,
        }
    except Exception:
        logger.exception("Erro em stats_contratos")
        return {"total_contratos": 0, "vl_total": 0.0, "faturado_total": 0.0, "conversao_media": 0.0}


# ---------------------------------------------------------------------------
# Vendas de um contrato específico
# ---------------------------------------------------------------------------
@router.get("/{contrato_nro}/vendas")
def vendas_do_contrato(
    contrato_nro: str,
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna as vendas associadas a um contrato específico."""
    try:
        import pandas as pd
        from urllib.parse import unquote
        contrato_nro = unquote(contrato_nro)
        # CORRIGIDO em 06/10/2026 (PLANO_ESCALA_100, etapa 4): esta rota não
        # olhava o escopo. Qualquer consultor logado via as vendas de qualquer
        # contrato do país sabendo o número. Agora o contrato precisa estar na
        # fatia do usuário, e as vendas devolvidas são recortadas pelas UFs dele.
        user_ufs = get_user_ufs(current_user)
        proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
        df = _carregar_contratos(user_ufs, proprios)
        if df is None or df.empty:
            return {"total": 0, "vendas": []}

        cl = _cols_lower(df)
        col_con = _col_by_name(cl, "contrato", "nº contrato", "numero_contrato", "num_contrato")
        if not col_con:
            return {"total": 0, "vendas": []}

        # Filtra o contrato
        df_contrato = df[df[col_con].astype(str).str.strip() == contrato_nro.strip()]
        if df_contrato.empty:
            return {"total": 0, "vendas": []}

        # Busca vendas associadas
        # Tenta via backend
        try:
            vendas = backend.buscar_vendas_por_termo(contrato_nro)
            if isinstance(vendas, pd.DataFrame) and not vendas.empty and proprios is not None:
                vendas = filtrar_so_clientes(vendas, proprios, "cliente")  # Fase 5: consultor sem UF
            elif isinstance(vendas, pd.DataFrame) and not vendas.empty and user_ufs is not None:
                from app.deps import aplicar_filtro_setor
                c_uf_v = _col_by_name(_cols_lower(vendas), "uf", "uf_cliente", "estado")
                vendas = aplicar_filtro_setor(vendas, c_uf_v or "uf", user_ufs)
            if isinstance(vendas, pd.DataFrame) and not vendas.empty:
                vendas = vendas.fillna("").astype(str)
                return {"total": len(vendas), "vendas": vendas.to_dict(orient="records")}
        except Exception:
            pass

        return {"total": 0, "vendas": []}
    except Exception as e:
        logger.exception("Falha em vendas do contrato")
        return {"erro": erro_interno(e), "total": 0, "vendas": []}


# ---------------------------------------------------------------------------
# Saldo por Produto
# ---------------------------------------------------------------------------
@router.get("/saldo_produto")
def saldo_por_produto(
    uf:  str = Query(None),
    consultor: str = Query(None),
    lab: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Relatório de saldo de contrato agrupado por produto."""
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    try:
        df = backend.gerar_relatorio_saldo_contrato_por_produto()
        if df is None or df.empty:
            return {"dados": []}

        cl = _cols_lower(df)

        # Filtro automático de setor (aplicado antes dos filtros manuais)
        if proprios is not None:
            df = _so_dos_clientes(df, proprios)  # Fase 5: consultor sem UF
        elif user_ufs is not None:
            c_uf = _col_by_name(cl, "uf_cliente", "ufcliente", "uf", "estado")
            if c_uf:
                df = df[df[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]
            else:
                df = df.iloc[:0]  # fail-closed (06/10/2026): sem coluna de UF, nada

        if uf:
            c_uf = _col_by_name(cl, "uf_cliente", "ufcliente", "uf", "estado")
            if c_uf:
                uf_n = norm(uf)
                mapa = get_mapa_consultores()
                mapa_norm = {norm(k): v for k, v in mapa.items()}
                if uf_n in mapa_norm:
                    df = df[norm_series(df[c_uf]).isin({norm(u) for u in mapa_norm[uf_n]})]
                else:
                    df = df[norm_series(df[c_uf]) == uf_n]

        if consultor:
            c = _col_by_name(cl, "consultor")
            if c:
                df = df[norm_series(df[c]).str.contains(norm(consultor), na=False, regex=False)]

        if lab:
            c_lab = _col_by_name(cl, "laboratorio", "laboratório", "loja", "lab")
            if c_lab:
                df = df[norm_series(df[c_lab]).str.contains(norm(lab), na=False, regex=False)]

        if df.empty:
            return {"dados": []}

        df = _sem_internas(df.head(5000)).fillna("").astype(str)
        return {"dados": df.to_dict(orient="records")}
    except Exception as e:
        logger.exception("Erro em saldo_produto")
        return {"erro": erro_interno(e), "dados": []}
