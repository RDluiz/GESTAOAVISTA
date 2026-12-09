"""Endpoints de CMM, crescimento de vendas e prioridade/oportunidade (G15)."""
import logging
import re as _re
import threading
from fastapi import APIRouter, Depends, Query, HTTPException
from pydantic import BaseModel
from typing import Optional
import pandas as pd
from app.deps import (get_current_user, require_admin, get_backend, get_user_ufs, clientes_proprios,
                      require_admin_ou_supervisor)
from app.mapa import get_mapa_consultores
from app.filtros import aplicar_filtro_consultor
from app.filtros import filtrar_so_clientes
from services.cmm_consumo import calcular_bases_cmm, resumos_por_cliente, norm_cliente
from services.fuso import converter_colunas
from database import chave_cnpj
from app.erro_seguro import erro_interno

router = APIRouter(prefix="/api/cmm", tags=["cmm"])
logger = logging.getLogger("oncoprod.cmm")

# Cache thread-safe de vendas (evita recarregar do SQL a cada chamada)
_vendas_cache = {"df": None}
_vendas_cache_lock = threading.Lock()

# Cache da base CMM "por contrato" JA COMPUTADA (contratos + CMM historico + ultima compra).
# Os valores por linha NAO dependem dos filtros de exibicao, entao a base inteira e computada
# uma unica vez e cada requisicao apenas filtra em memoria (filtros ficam instantaneos).
_cmm_base_cache = {"df": None}
_cmm_base_lock = threading.Lock()

# Memoizacao das respostas do modo Consolidado (por_produto), por assinatura de filtros.
_pp_cache = {}
_pp_cache_lock = threading.Lock()

def invalidar_cache_vendas():
    """Invalida TODOS os caches do CMM (vendas, base por-contrato e consolidado).

    Chamado ao recarregar/importar dados e a cada edicao (info_contrato), garantindo
    que a proxima requisicao reflita os dados atualizados.
    """
    with _vendas_cache_lock:
        _vendas_cache["df"] = None
    with _cmm_base_lock:
        _cmm_base_cache["df"] = None
    with _pp_cache_lock:
        _pp_cache.clear()
    # Avisa os outros processos da API (PLANO_ESCALA_100, etapa 3).
    from app.versao_dados import avisar
    avisar("cmm")

def _col_uf_cmm(df, nomes=("uf_cliente", "ufcliente", "uf", "estado")):
    """A coluna de UF exatamente como as rotas do CMM a escolhem (primeira
    coluna do DataFrame, na ordem dele, cujo nome está em `nomes`)."""
    return next((c for c in df.columns if c.lower() in nomes), None)


def _fatia_uf(df, user_ufs, nomes=("uf_cliente", "ufcliente", "uf", "estado"), exige=None):
    """Recorta pelo escopo ANTES da cópia (PLANO_ESCALA_100, etapa 4).

    Mesma expressão do filtro de setor das rotas, que continua aplicado depois:
    o resultado final não muda, só a memória e o tempo. `exige` = nome de
    coluna obrigatório para recortar (senão devolve a cópia inteira e deixa a
    rota decidir, como antes).
    """
    if df is None:
        return None
    if user_ufs is None:
        return df.copy()
    c_uf = _col_uf_cmm(df, nomes)
    if not c_uf or (exige and c_uf.lower() != exige):
        return df.copy()
    return df[df[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]


def _carregar_vendas_cmm(backend, user_ufs=None):
    """Carrega vendas com cache thread-safe.

    Só cacheia resultado NÃO-vazio. Antes, um "sem vendas" travava o cache
    como vazio (`_vendas_cache["vazio"] = True`) pra sempre — se a primeira
    leitura logo após reiniciar o servidor pegasse o banco ainda ocupado
    (mesmo problema já corrigido em app/mapa.py para os consultores), a aba
    CMM ficava sem dado nenhum até uma reimportação ou reinício do processo.
    Sem esse trinco, a próxima chamada tenta de novo sozinha.
    """
    with _vendas_cache_lock:
        if _vendas_cache["df"] is not None:
            return _fatia_uf(_vendas_cache["df"], user_ufs, ("uf", "uf_cliente", "ufcliente", "estado"))
    try:
        df = backend.carregar_vendas()
        with _vendas_cache_lock:
            if df is not None and not df.empty:
                _vendas_cache["df"] = df.copy()
            else:
                logger.warning("carregar_vendas() veio vazio para o CMM — não cacheando, tenta de novo na próxima chamada.")
        return df
    except Exception as e:
        logger.warning(f"Erro ao carregar vendas para CMM: {e}")
        return None


from app.utils.normalize import norm, norm_series, cols_norm, col_by_name as _col_by_name_util

def _cols_lower(df):
    return cols_norm(df)

def _col_by_name(cl, *nomes):
    return _col_by_name_util(cl, *nomes)


def _calcular_ultima_compra(df_contratos: pd.DataFrame, df_vendas: pd.DataFrame, backend=None) -> pd.DataFrame:
    """Adiciona _ult_compra_qtd e _ult_compra_data ao df de contratos.

    Match por numero do CONTRATO + produto (via drug_key, tolerante a
    diferenca de grafia/pontuacao na descricao -- ex.: "200 MG ... COMP REC"
    vs "200MG ... CPR REV" contam como o mesmo produto).

    (01/07/2026) O fallback amplo por UF+cliente+drug_key (ignorando o
    numero do contrato) foi REMOVIDO a pedido do usuario: "a ultima compra
    so deve ser em cima do contrato correspondente a compra". Antes, esse
    fallback fazia a compra mais recente de UM contrato aparecer repetida
    em TODOS os contratos do mesmo cliente/produto -- inclusive contratos
    que nunca tiveram nenhuma venda propria. Agora, um contrato sem venda
    propria vinculada (por numero de contrato) fica em branco.
    """
    def _drug_key(s, max_tokens=3):
        if pd.isna(s) or not str(s).strip():
            return ""
        t = _re.sub(r"[^\w\s]", " ", str(s).upper())
        t = _re.sub(r"\s+", " ", t).strip()
        tokens = t.split()
        merged = []
        i = 0
        UNITS = _re.compile(r"^(MG|ML|MCG|G|UI|IU|MEQ|MMOL)$")
        UNIT_SUFFIX = _re.compile(r"(MG|ML|MCG|G|UI|IU)$", _re.I)
        while i < len(tokens) and len(merged) < max_tokens:
            tok = tokens[i]
            if _re.match(r"^\d+$", tok):
                nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                if UNITS.match(nxt):
                    merged.append(tok + nxt); i += 2
                elif _re.match(r"^\d", nxt) and UNIT_SUFFIX.search(nxt):
                    merged.append(tok + nxt); i += 2
                else:
                    break
            elif _re.match(r"^\d", tok):
                if UNIT_SUFFIX.search(tok):
                    merged.append(tok); i += 1
                else:
                    break
            else:
                merged.append(tok); i += 1
        return " ".join(merged)

    def _norm_cli(s):
        if pd.isna(s): return ""
        return _re.sub(r"[^\w\s]", "", str(s).upper().strip())[:40]

    def _norm_ct(s):
        if pd.isna(s): return ""
        return str(s).upper().strip().replace("CONTRATO", "").replace("CT", "").strip()

    def _ult_agg_from(dv_sub, key_cols):
        if dv_sub.empty:
            return pd.DataFrame(columns=key_cols + ["_ult_qtd", "_ult_dt"])
        idx = dv_sub.groupby(key_cols)["data_emissao"].idxmax()
        ult = dv_sub.loc[idx, key_cols + ["data_emissao"]].copy()
        merged = dv_sub.merge(
            ult.rename(columns={"data_emissao": "_max_dt"}), on=key_cols, how="inner"
        )
        merged = merged[merged["data_emissao"] == merged["_max_dt"]]
        return merged.groupby(key_cols).agg(
            _ult_qtd=("quantidade", "sum"),
            _ult_dt=("data_emissao", "first"),
        ).reset_index()

    df = df_contratos.copy()
    df["_ult_compra_qtd"]  = None
    df["_ult_compra_data"] = None

    if df_vendas is None or df_vendas.empty:
        return df

    dv = df_vendas.copy()
    dv["quantidade"]   = pd.to_numeric(dv.get("quantidade"), errors="coerce").fillna(0)
    dv["data_emissao"] = pd.to_datetime(dv.get("data_emissao"), errors="coerce")
    dv = dv.dropna(subset=["data_emissao"])
    dv = dv[dv["quantidade"] > 0]

    dv1 = dv[dv["contrato"].notna() & (dv["contrato"].astype(str).str.strip() != "")].copy()
    dv1["_key"]  = dv1["contrato"].apply(_norm_ct)
    dv1["_prod"] = dv1["produto"].apply(_drug_key)

    df["_key"]  = df["contrato"].apply(_norm_ct)
    df["_prod"] = df["descricao"].apply(_drug_key)

    ult_agg1 = _ult_agg_from(dv1, ["_key", "_prod"])
    df = df.merge(ult_agg1, on=["_key", "_prod"], how="left")
    df["_ult_compra_qtd"]  = pd.to_numeric(df.get("_ult_qtd"), errors="coerce")
    df["_ult_compra_data"] = df.get("_ult_dt", pd.NaT)
    df.drop(columns=["_key", "_prod", "_ult_qtd", "_ult_dt"], errors="ignore", inplace=True)

    if "_ult_compra_data" in df.columns:
        df["_ult_compra_data"] = pd.to_datetime(df["_ult_compra_data"], errors="coerce").dt.strftime("%Y-%m-%d")
        df["_ult_compra_data"] = df["_ult_compra_data"].where(df["_ult_compra_data"].notna(), None)

    return df


def _get_cmm_base(backend, user_ufs=None):
    """Base CMM 'por contrato' inteira, ja computada e cacheada.

    Carrega TODOS os contratos e calcula o CMM historico + ultima compra UMA vez.
    Como esses valores sao por-linha (independem de quais outras linhas estao no
    resultado), as requisicoes seguintes apenas filtram este DataFrame em memoria.
    Invalidada por invalidar_cache_vendas() (import de dados, edicoes, recarregar).

    Só cacheia quando `carregar_contratos_gerencial()` devolve dado de verdade.
    Antes, um resultado vazio (ex.: banco ainda ocupado logo após reiniciar o
    servidor) era cacheado do mesmo jeito, e a aba CMM inteira ficava vazia
    pra sempre — sem retry nenhum, nem F5 resolvia.
    """
    with _cmm_base_lock:
        if _cmm_base_cache["df"] is not None:
            # Só recorta quando a coluna de escopo é `uf_cliente`: a regra
            # "vigentes / último vencido" agrupa por uf_cliente, então recortar
            # por ela mantém cada grupo inteiro e o resultado idêntico.
            return _fatia_uf(_cmm_base_cache["df"], user_ufs, exige="uf_cliente")
    df = backend.contratos.db.carregar_contratos_gerencial()
    if df is None or df.empty:
        logger.warning("carregar_contratos_gerencial() veio vazio para o CMM — não cacheando, tenta de novo na próxima chamada.")
        return pd.DataFrame()
    else:
        # 07/12/2026: salvo sem data, o estoque da secretaria leva
        # CURRENT_TIMESTAMP (UTC), e a conta da tela usa o DIA: das 21h à
        # meia-noite de Brasília já seria o seguinte. Data digitada fica igual.
        df = converter_colunas(df, "estoque_secretaria_data")
        df_vendas = _carregar_vendas_cmm(backend)
        if df_vendas is not None and not df_vendas.empty:
            try:
                # calcular_cmm_mat_contratos é a base "Por Contrato": casa venda
                # com contrato específico (número do contrato + produto, com
                # fallback e redistribuição de vendas sem contrato preenchido).
                # ANTES (01/07/2026) usava-se calcular_cmm_historico_web, que por
                # design agrupa por UF+cliente+produto SEM o número do contrato —
                # ou seja, atribui o MESMO CMM pra TODOS os contratos do mesmo
                # cliente/produto, mesmo que as vendas reais tenham sido para um
                # contrato específico. Isso foi reportado pelo usuário: "ele
                # considerou a venda para todos os contratos iguais, e não foi
                # isso que aconteceu". calcular_cmm_mat_contratos é usado como
                # função principal agora; historico_web fica só como fallback de
                # último caso (se a principal falhar).
                df = backend.calcular_cmm_mat_contratos(df, df_vendas=df_vendas)
            except Exception as e:
                logger.warning(f"Erro no CMM por contrato, usando historico: {e}")
                df = backend.vendas.calcular_cmm_historico_web(df, df_vendas=df_vendas)
            try:
                df = _calcular_ultima_compra(df, df_vendas, backend=backend)
            except Exception as e:
                logger.warning(f"Erro ao calcular ultima compra: {e}")
            # (11/11/2026) As DUAS bases do consumo, a pedido do Luiz — "por
            # contrato" e "por cliente" — pela régua do consumo entre compras
            # (services/cmm_consumo.py), líquido de devolução, com o histórico
            # de compras para a tela calcular o estoque por saldo corrido.
            # ANTES só existia o `_cons_mes_mat` acima, que (medido no dado
            # real) dava a compra inteira como consumo mensal em 2.025 linhas,
            # ignorava 135.661 unidades devolvidas e deixava 174 contratos
            # vigentes sem última compra (logo sem estoque e sem dias). As
            # colunas antigas continuam na base só para a tela reconhecer uma
            # resposta velha; quem manda agora são `_cmm_contrato`/`_cmm_cliente`.
            try:
                equiv = backend.contratos.db.carregar_mapa_equiv_clientes(norm_fn=norm_cliente)
            except Exception as e:
                logger.warning(f"Erro ao carregar equivalências de clientes: {e}")
                equiv = {}
            df = calcular_bases_cmm(df, df_vendas, equiv)
            # Continua valendo a regra de 01/07/2026 ("só devem aparecer
            # contratos que fazem parte do cálculo"): entra quem tem venda
            # PRÓPRIA. Ter compra só na base do cliente não põe o contrato na
            # tela — senão todo contrato antigo do cliente voltaria a aparecer.
            df["_tem_venda_item"] = (
                df["_tem_venda_item"].fillna(False).astype(bool)
                | df["_cmm_contrato_n"].notna()
            )
        else:
            df["_cons_mes_mat"]    = 0.0
            df["_tem_venda_item"]  = False
            df["_ult_compra_qtd"]  = None
            df["_ult_compra_data"] = None
        base = df
    with _cmm_base_lock:
        _cmm_base_cache["df"] = base.copy()
    return _fatia_uf(base, user_ufs, exige="uf_cliente")


@router.get("/")
def calcular_cmm(
    uf: str = Query(None),
    consultor: str = Query(None),
    vigente: bool = Query(False),
    saldo_positivo: bool = Query(False),
    lab: str = Query(None),
    prod: str = Query(None),
    cli: str = Query(None),
    doc: str = Query(None),
    prioridade: str = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=50000),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    try:
        # Base inteira ja computada (CMM + ultima compra) e cacheada; aqui so
        # recortamos o escopo do usuário antes da cópia (etapa 4) e filtramos.
        # Consultor SEM UF: base inteira (as regras "vigente/último vencido" são
        # por UF do contrato, iguais às que o admin vê) e o recorte por cliente
        # vem logo abaixo, no mesmo ponto do filtro de setor.
        df = _get_cmm_base(backend, None if proprios is not None else user_ufs)
    except Exception as e:
        logger.exception("Falha em carregar contratos do CMM")
        return {"erro": "Erro ao carregar contratos. " + erro_interno(e), "total": 0, "dados": []}
    if df is None or df.empty:
        with _cmm_base_lock:
            base = _cmm_base_cache["df"]
        if user_ufs is not None and base is not None and not base.empty:
            # Recorte vazio ≠ base vazia: mesma resposta de antes do recorte.
            return {"total": 0, "dados": [], "offset": offset, "limit": limit}
        return {"total": 0, "dados": []}

    hoje = pd.Timestamp.now().normalize()

    # (01/07/2026) Só mostra contratos que participam do cálculo do CMM (têm
    # ao menos uma venda própria vinculada) -- a pedido do usuário: "só devem
    # aparecer contratos que fazem parte do cálculo". Um contrato de anos
    # atrás que nunca teve venda associada (_tem_venda_item False) não
    # contribui pro consumo médio mês e não precisa mais aparecer na tela.
    if "_tem_venda_item" in df.columns:
        df = df[df["_tem_venda_item"] == True]  # noqa: E712

    if vigente and "vigencia" in df.columns:
        # (01/07/2026) Regra "vigentes / últimos vigentes", a pedido do
        # usuário: por item (mesmo UF+cliente+laboratório+produto, agrupando
        # variações de grafia via drug_key), se HOUVER contrato ainda vigente,
        # mostra só os vigentes (comportamento de sempre). Se NENHUM contrato
        # daquele item estiver vigente (ex.: KISQALI/PB, todos vencidos), em
        # vez de sumir da tela mostra o ÚLTIMO que venceu (maior vigência) --
        # e, como o filtro de "_tem_venda_item" já rodou acima, esse último só
        # pode ser um contrato que realmente teve venda.
        vig_dt = pd.to_datetime(df["vigencia"], errors="coerce")
        df = df.assign(_vig_dt=vig_dt)

        def _drug_key_vig(s, max_tokens=3):
            if pd.isna(s) or not str(s).strip():
                return ""
            t = _re.sub(r"[^\w\s]", " ", str(s).upper())
            t = _re.sub(r"\s+", " ", t).strip()
            tokens = t.split()
            merged = []
            i = 0
            UNITS = _re.compile(r"^(MG|ML|MCG|G|UI|IU|MEQ|MMOL)$")
            UNIT_SUFFIX = _re.compile(r"(MG|ML|MCG|G|UI|IU)$", _re.I)
            while i < len(tokens) and len(merged) < max_tokens:
                tok = tokens[i]
                if _re.match(r"^\d+$", tok):
                    nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                    if UNITS.match(nxt):
                        merged.append(tok + nxt); i += 2
                    elif _re.match(r"^\d", nxt) and UNIT_SUFFIX.search(nxt):
                        merged.append(tok + nxt); i += 2
                    else:
                        break
                elif _re.match(r"^\d", tok):
                    if UNIT_SUFFIX.search(tok):
                        merged.append(tok); i += 1
                    else:
                        break
                else:
                    merged.append(tok); i += 1
            return " ".join(merged)

        grp_cols = []
        if "uf_cliente" in df.columns:
            df["_grp_uf"] = df["uf_cliente"].astype(str).str.strip().str.upper()
            grp_cols.append("_grp_uf")
        if "orgao" in df.columns:
            df["_grp_cli"] = df["orgao"].astype(str).str.strip().str.upper()
            grp_cols.append("_grp_cli")
        if "laboratorio" in df.columns:
            df["_grp_lab"] = df["laboratorio"].astype(str).str.strip().str.upper()
            grp_cols.append("_grp_lab")
        if "descricao" in df.columns:
            df["_grp_dk"] = df["descricao"].apply(_drug_key_vig)
            grp_cols.append("_grp_dk")

        if grp_cols:
            tem_vig_grupo = df.groupby(grp_cols)["_vig_dt"].transform(lambda s: (s >= hoje).any())
            max_vig_grupo = df.groupby(grp_cols)["_vig_dt"].transform("max")
            is_vig = df["_vig_dt"] >= hoje
            is_ultimo_vencido = (~tem_vig_grupo) & df["_vig_dt"].notna() & (df["_vig_dt"] == max_vig_grupo)
            df = df[(tem_vig_grupo & is_vig) | is_ultimo_vencido]
            df = df.drop(columns=grp_cols, errors="ignore")
        else:
            df = df[vig_dt >= hoje]
        df = df.drop(columns=["_vig_dt"], errors="ignore")

    if saldo_positivo and "saldo" in df.columns:
        df = df[pd.to_numeric(df["saldo"], errors="coerce").fillna(0) > 0]

    # Filtro automático de setor (sempre aplicado antes dos filtros manuais)
    c_uf = next((c for c in df.columns if c.lower() in ("uf_cliente", "ufcliente", "uf", "estado")), None)
    if proprios is not None:
        # Fase 5 (09/12/2026): consultor SEM UF — só os clientes dele (fail-closed:
        # sem coluna de cliente, ou sem cliente alocado, nada). O ?uf= só estreita.
        df = filtrar_so_clientes(df, proprios, "orgao")
        if uf and c_uf and not df.empty:
            uf_upper = uf.strip().upper()
            ufs_manual = set(get_mapa_consultores().get(uf_upper, [uf_upper]))
            df = df[df[c_uf].astype(str).str.upper().str.strip().isin(ufs_manual)]
    elif user_ufs is not None and c_uf:
        ufs_permitidas = set(user_ufs)
        if consultor:
            ufs_cons = set(get_mapa_consultores().get(consultor.upper(), []))
            if ufs_cons:
                ufs_permitidas = ufs_permitidas & ufs_cons
        if uf:
            uf_upper = uf.strip().upper()
            mapa = get_mapa_consultores()
            ufs_manual = set(mapa.get(uf_upper, [uf_upper]))
            ufs_permitidas = ufs_permitidas & ufs_manual
        df = df[df[c_uf].astype(str).str.upper().str.strip().isin(ufs_permitidas)]
    elif user_ufs is None and (uf or consultor):
        # Sem setor restrito (admin/supervisor): UF/consultor do front valem
        ufs_alvo = []
        if consultor:
            ufs_alvo = get_mapa_consultores().get(consultor.upper(), [])
        if uf:
            uf_upper = uf.strip().upper()
            mapa = get_mapa_consultores()
            ufs_alvo = mapa.get(uf_upper, [uf_upper])
        if ufs_alvo and c_uf:
            df = df[df[c_uf].astype(str).str.upper().isin(ufs_alvo)]
    elif user_ufs is not None:
        # FAIL-CLOSED (10/08/2026): usuário com setor restrito e SEM coluna
        # de UF na base — sem como isolar, devolve vazio.
        df = df.iloc[:0]

    # Aplica filtro de consultor com suporte a clientes exclusivos
    if consultor:
        df = aplicar_filtro_consultor(df, consultor, col_uf='uf_cliente', col_cliente='orgao')

    if lab and "laboratorio" in df.columns:
        df = df[df["laboratorio"].astype(str).str.contains(lab.strip(), na=False, case=False)]
    if prod and "descricao" in df.columns:
        df = df[df["descricao"].astype(str).str.contains(prod.strip(), na=False, case=False)]
    if cli and "orgao" in df.columns:
        df = df[df["orgao"].astype(str).str.contains(cli.strip(), na=False, case=False)]
    if doc and "contrato" in df.columns:
        df = df[df["contrato"].astype(str).str.contains(doc.strip(), na=False, case=False)]
    if prioridade and "prioridade" in df.columns:
        if prioridade.upper() == "SEM":
            df = df[df["prioridade"].isna() | (df["prioridade"].astype(str).str.strip() == "")]
        else:
            df = df[df["prioridade"].astype(str).str.upper() == prioridade.upper()]

    # (CMM historico + ultima compra ja vem prontos da base cacheada — nao recalcular aqui)

    # "cnpj" (07/12/2026): a tela manda o CNPJ da linha ao editar — é parte da
    # chave dos dados extras, e o mesmo contrato existe em mais de um órgão.
    COLS_STR = ["laboratorio", "contrato", "cnpj", "orgao", "uf_cliente", "descricao",
                "modalidade", "vigencia", "estoque_secretaria_data", "prioridade", "oportunidade",
                "_ult_compra_data", "_cmm_data_max", "_cmm_metodo",
                "_cmm_contrato_metodo", "_cmm_cliente_metodo",
                "_cmm_contrato_ult_data", "_cmm_cliente_ult_data"]
    COLS_NUM = ["saldo", "_cons_mes_mat", "estoque_secretaria", "estoque_calculado",
                "estoque_manual", "qtd_pacientes", "cmm_override",
                "_ult_compra_qtd", "_cmm_meses", "_cmm_total",
                "_cmm_contrato", "_cmm_cliente", "_cmm_contrato_n", "_cmm_cliente_n",
                "_cmm_contrato_total", "_cmm_cliente_total",
                "_cmm_contrato_ult_qtd", "_cmm_cliente_ult_qtd"]
    # Histórico de compras ([[data, qtd líquida], ...]) de cada base: a tela
    # calcula o estoque por saldo corrido com o consumo que estiver valendo
    # (o calculado da base escolhida ou o manual).
    COLS_LISTA = ["_compras_contrato", "_compras_cliente"]

    cols_str = [c for c in COLS_STR if c in df.columns]
    cols_num = [c for c in COLS_NUM if c in df.columns]
    cols_lista = [c for c in COLS_LISTA if c in df.columns]
    cols_existentes = cols_str + cols_num + cols_lista
    df_out = df[[c for c in cols_existentes if c in df.columns]].copy()
    df_out.columns = [c.upper() for c in df_out.columns]

    total_filtrado = len(df_out)
    df_out = df_out.iloc[offset:offset + limit]

    for c in [c.upper() for c in cols_str]:
        if c in df_out.columns:
            df_out[c] = df_out[c].fillna("").astype(str)

    for c in [c.upper() for c in cols_num]:
        if c in df_out.columns:
            df_out[c] = pd.to_numeric(df_out[c], errors="coerce")

    records = []
    for _, row in df_out.iterrows():
        rec = {}
        for col in df_out.columns:
            v = row[col]
            if isinstance(v, (list, tuple)):
                rec[col] = list(v)          # histórico de compras (pd.isna quebraria em lista)
            elif pd.isna(v) if not isinstance(v, str) else False:
                rec[col] = None
            else:
                rec[col] = v
        records.append(rec)

    return {"total": total_filtrado, "dados": records, "offset": offset, "limit": limit}


@router.get("/crescimento")
def crescimento_vendas(
    agrupamento: str = Query("UF", enum=["UF", "LABORATORIO", "PRODUTO"]),
    ano_base: int = Query(None),
    ano_comparacao: int = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5
    try:
        df_vendas = backend.carregar_vendas()
        if df_vendas is None or df_vendas.empty:
            return {"total": 0, "dados": [], "agrupamento": agrupamento}

        # Filtro automático de setor por UF
        if proprios is not None:
            df_vendas = filtrar_so_clientes(df_vendas, proprios, "cliente")  # Fase 5: consultor sem UF
        elif user_ufs is not None:
            col_uf = next((c for c in df_vendas.columns if c.lower() in ("uf", "uf_cliente", "ufcliente", "estado")), None)
            if col_uf:
                df_vendas = df_vendas[df_vendas[col_uf].astype(str).str.upper().str.strip().isin(user_ufs)]

        df = backend.gerar_relatorio_crescimento(df_vendas, agrupamento=agrupamento, ano_base=ano_base, ano_comparacao=ano_comparacao)
        if df is None or (hasattr(df, "empty") and df.empty):
            return {"total": 0, "dados": [], "agrupamento": agrupamento}
        if isinstance(df, dict):
            return {"total": 0, "dados": [], "agrupamento": agrupamento, "info": str(df)}
        df = df.head(200).fillna(0)
        df = df.astype({c: str for c in df.select_dtypes(include="object").columns})
        return {"total": len(df), "dados": df.to_dict(orient="records"), "agrupamento": agrupamento}
    except Exception as e:
        logger.exception("Erro em crescimento_vendas")
        return {"erro": erro_interno(e), "total": 0, "dados": []}


@router.get("/por_mes")
def vendas_por_mes(
    consultor: str = Query(None),
    ano: int = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5
    try:
        df = backend.carregar_vendas()
        if df is None or df.empty:
            return {"dados": [], "ufs": [], "ano_base": ano or pd.Timestamp.now().year}

        df["quantidade"]   = pd.to_numeric(df.get("quantidade"),   errors="coerce").fillna(0)
        df["valor_total"]  = pd.to_numeric(df.get("valor_total"),  errors="coerce").fillna(0)
        df["data_emissao"] = pd.to_datetime(df.get("data_emissao"), errors="coerce")
        df = df.dropna(subset=["data_emissao"])
        df["ano_num"] = df["data_emissao"].dt.year
        df["mes_num"] = df["data_emissao"].dt.month

        col_uf = next((c for c in df.columns if c.lower() in ("uf", "uf_cliente", "ufcliente")), None)

        # Filtro automático de setor
        if proprios is not None:
            df = filtrar_so_clientes(df, proprios, "cliente")  # Fase 5: consultor sem UF
        elif user_ufs is not None and col_uf:
            ufs_permitidas = set(user_ufs)
            if consultor and consultor.upper() not in ("TODOS", ""):
                ufs_cons = set(get_mapa_consultores().get(consultor.upper(), []))
                if ufs_cons:
                    ufs_permitidas = ufs_permitidas & ufs_cons
            df = df[df[col_uf].astype(str).str.upper().str.strip().isin(ufs_permitidas)]
        elif user_ufs is None and consultor and consultor.upper() not in ("TODOS", ""):
            mapa = get_mapa_consultores()
            ufs_cons = mapa.get(consultor.upper(), [])
            if ufs_cons and col_uf:
                df = df[df[col_uf].astype(str).str.upper().isin(ufs_cons)]
        elif user_ufs is not None:
            # FAIL-CLOSED: restrito sem coluna de UF → nada
            df = df.iloc[:0]

        # Aplica filtro de consultor com suporte a clientes exclusivos
        if consultor and consultor.upper() not in ("TODOS", ""):
            df = aplicar_filtro_consultor(
                df, consultor,
                col_uf=(col_uf or 'uf'),
                col_cliente='cliente',
            )

        hoje     = pd.Timestamp.now()
        ano_base = int(ano) if ano else hoje.year
        ano_ant  = ano_base - 1

        df_anos = df[df["ano_num"].isin([ano_base, ano_ant])].copy()
        df_anos["mes_ano"] = df_anos["data_emissao"].dt.to_period("M").astype(str)

        agg = (
            df_anos
            .groupby(["mes_ano", "ano_num", "mes_num"])
            .agg(total_valor=("valor_total", "sum"), total_qtd=("quantidade", "sum"))
            .reset_index()
            .sort_values("mes_ano")
        )

        ufs_data = []
        if col_uf:
            df_base = df[df["ano_num"] == ano_base]
            if not df_base.empty:
                uf_agg = (
                    df_base.groupby(col_uf)["valor_total"]
                    .sum()
                    .reset_index()
                    .rename(columns={col_uf: "uf", "valor_total": "total"})
                    .sort_values("total", ascending=False)
                    .head(12)
                )
                ufs_data = uf_agg.to_dict(orient="records")

        return {
            "dados":        agg.to_dict(orient="records"),
            "ufs":          ufs_data,
            "ano_base":     ano_base,
            "ano_anterior": ano_ant,
        }
    except Exception as e:
        logger.exception("Erro em vendas_por_mes")
        return {"erro": erro_interno(e), "dados": [], "ufs": []}



# ---------------------------------------------------------------------------
# CMM por Produto — visão vendas-based com unificação de clientes
# ---------------------------------------------------------------------------

def _calcular_por_produto(df_contratos, df_vendas, backend, filtros):
    """Consolidado por produto: uma linha por (UF + laboratório + cliente canônico + produto).

    BASE: vendas (notas fiscais) — é o consumo REAL.
    Cada venda é normalizada:
      - cliente → cliente canônico (FUNDO ESTADUAL = SECR SAUDE)
      - produto → drug_key de 2 tokens (ex: "METALYSE 40MG")

    O CMM é calculado POR GRUPO:
      - Soma das quantidades nos últimos 12 meses ÷ 12 (MAT/12)
      - Se não há vendas nos últimos 12 meses, usa todo o histórico ÷ meses com venda

    Contratos entram como LEFT JOIN pelo mesmo grupo canônico — trazem
    estoque_secretaria, saldo, prioridade, etc. como contexto.
    """
    logger.info("[CMM Consolidado] Iniciando...")

    import numpy as np

    # ── Helpers ──────────────────────────────────────────────────────────────
    def _drug_key(s, max_tokens=3):
        """Extrai nome + dosagem. Ex: 'METALYSE 40MG AMP+SER 8ML' → 'METALYSE 40MG'"""
        if pd.isna(s) or not str(s).strip():
            return ""
        t = _re.sub(r"[^\w\s]", " ", str(s).upper())
        t = _re.sub(r"\s+", " ", t).strip()
        tokens = t.split()
        merged = []
        i = 0
        UNITS = _re.compile(r"^(MG|ML|MCG|G|UI|IU|MEQ|MMOL)$")
        USX   = _re.compile(r"(MG|ML|MCG|G|UI|IU)$", _re.I)
        while i < len(tokens) and len(merged) < max_tokens:
            tok = tokens[i]
            if _re.match(r"^\d+$", tok):
                nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                if UNITS.match(nxt):
                    merged.append(tok + nxt); i += 2
                elif _re.match(r"^\d", nxt) and USX.search(nxt):
                    merged.append(tok + nxt); i += 2
                else:
                    break
            elif _re.match(r"^\d", tok):
                if USX.search(tok):
                    merged.append(tok); i += 1
                else:
                    break
            else:
                merged.append(tok); i += 1
        return " ".join(merged)

    def _norm_cli(s):
        """Normaliza cliente: upper, sem pontuação, 40 chars."""
        if pd.isna(s):
            return ""
        return _re.sub(r"[^\w\s]", "", str(s).upper().strip())[:40]

    # ── Equivalências (clientes_unificados) ─────────────────────────────────
    logger.info("[CMM Consolidado] Carregando equivalências de clientes...")
    equiv_map = {}
    try:
        _db = getattr(backend, "db", None) or getattr(getattr(backend, "contratos", None), "db", None)
        if _db:
            equiv_map = _db.carregar_mapa_equiv_clientes(norm_fn=_norm_cli)
            logger.info(f"[CMM Consolidado] {len(equiv_map)} equivalências carregadas")
    except Exception as e:
        logger.warning(f"[CMM Consolidado] Erro ao carregar equivalências: {e}")

    def _canonical(uf, norm):
        """Cliente canônico = menor nome alfabeticamente."""
        return min({norm} | equiv_map.get((uf, norm), set()))

    # Cache para normalizações (evita recomputar)
    _cache_nc = {}
    _cache_dk = {}
    _cache_can = {}

    def _cached_nc(s):
        if s not in _cache_nc:
            _cache_nc[s] = _norm_cli(s)
        return _cache_nc[s]

    def _cached_dk(s):
        if s not in _cache_dk:
            _cache_dk[s] = _drug_key(s)
        return _cache_dk[s]

    def _cached_can(uf, cli):
        k = (uf, cli)
        if k not in _cache_can:
            _cache_can[k] = _canonical(uf, cli)
        return _cache_can[k]

    # ═══════════════════════════════════════════════════════════════════════
    # ETAPA 1 — PREPARAR VENDAS
    # ═══════════════════════════════════════════════════════════════════════
    logger.info(f"[CMM Consolidado] Preparando vendas... {len(df_vendas)} linhas")

    dv = df_vendas.copy()
    dv["quantidade"] = pd.to_numeric(dv.get("quantidade"), errors="coerce").fillna(0)
    dv["data_emissao"] = pd.to_datetime(dv.get("data_emissao"), errors="coerce")
    dv = dv.dropna(subset=["data_emissao"])
    dv = dv[dv["quantidade"] > 0]  # remove devoluções
    logger.info(f"[CMM Consolidado] Vendas válidas: {len(dv)} linhas")

    if dv.empty:
        logger.warning("[CMM Consolidado] Sem vendas para processar")
        return []

    # Normaliza colunas de agrupamento
    dv["_uf"] = dv["uf"].astype(str).str.strip().str.upper()
    dv["_lab"] = dv["laboratorio"].astype(str).str.upper().str.strip()
    dv["_cli_norm"] = [_cached_nc(x) for x in dv["cliente"]]
    dv["_dk"] = [_cached_dk(x) for x in dv["produto"]]
    dv["_mes"] = dv["data_emissao"].dt.to_period("M")
    dv["_can"] = [_cached_can(u, c) for u, c in zip(dv["_uf"], dv["_cli_norm"])]

    GRP = ["_uf", "_lab", "_can", "_dk"]

    # ═══════════════════════════════════════════════════════════════════════
    # ETAPA 2 — CALCULAR CMM POR GRUPO
    # ═══════════════════════════════════════════════════════════════════════
    logger.info("[CMM Consolidado] Calculando CMM por grupo...")
    agora = pd.Timestamp.now().normalize()

    # Data da última venda de cada grupo
    dt_max_group = dv.groupby(GRP, as_index=False)["data_emissao"].max()
    dt_max_group.rename(columns={"data_emissao": "_dt_max"}, inplace=True)

    # Gap (dias desde última venda até hoje)
    dt_max_group["_gap_dias"] = (agora - dt_max_group["_dt_max"]).dt.days

    # (11/11/2026) CMM do grupo pela régua do consumo entre compras, líquido
    # de devolução (services/cmm_consumo.py) — a mesma da visão Por Contrato.
    # ANTES: janela de 12 meses terminando na ÚLTIMA compra ÷ 12 (cliente novo
    # ficava subestimado; grupo parado dividia pelos meses COM entrega e o CMM
    # virava a compra inteira) e a devolução era descartada com a venda
    # original contando. `_compras` é o histórico para o estoque corrido.
    resumos = resumos_por_cliente(df_vendas, equiv_map)
    linhas_cmm = [
        dict(zip(GRP, k), _cmm=r["cmm"], _cmm_metodo=r["metodo"], _meses=r["n_compras"],
             _total=r["total"], _compras=r["compras"])
        for k, r in resumos.items() if r["cmm"] is not None
    ]
    cmm = pd.DataFrame(linhas_cmm, columns=GRP + ["_cmm", "_cmm_metodo", "_meses", "_total", "_compras"])

    # Garante que todos os grupos tenham _dt_max
    cmm = dt_max_group[GRP + ["_dt_max"]].merge(cmm, on=GRP, how="left")

    # Última compra (quantidade na data mais recente)
    dv_last = dv.merge(cmm[GRP + ["_dt_max"]], on=GRP, how="inner")
    dv_last = dv_last[dv_last["data_emissao"] == dv_last["_dt_max"]]
    ult_compra = dv_last.groupby(GRP, as_index=False)["quantidade"].sum()
    ult_compra.rename(columns={"quantidade": "_ult_qtd"}, inplace=True)
    cmm = cmm.merge(ult_compra, on=GRP, how="left")

    # Descrição e cliente real (moda do grupo)
    def _moda(x):
        m = x.mode()
        return m.iloc[0] if not m.empty else ""
    moda_desc = dv.groupby(GRP, as_index=False)["produto"].agg(_moda)
    moda_desc.rename(columns={"produto": "_desc"}, inplace=True)
    cmm = cmm.merge(moda_desc, on=GRP, how="left")

    moda_cli = dv.groupby(GRP, as_index=False)["cliente"].agg(_moda)
    moda_cli.rename(columns={"cliente": "_cli_real"}, inplace=True)
    cmm = cmm.merge(moda_cli, on=GRP, how="left")

    # Total all-time por grupo (soma de TODAS as vendas disponíveis, independente de período)
    total_hist = dv.groupby(GRP, as_index=False)["quantidade"].sum()
    total_hist.rename(columns={"quantidade": "_total_hist"}, inplace=True)
    cmm = cmm.merge(total_hist, on=GRP, how="left")

    logger.info(f"[CMM Consolidado] {len(cmm)} grupos de produtos calculados")

    # ═══════════════════════════════════════════════════════════════════════
    # ETAPA 3 — PREPARAR CONTRATOS (mesma normalização)
    # ═══════════════════════════════════════════════════════════════════════
    logger.info(f"[CMM Consolidado] Preparando contratos... {len(df_contratos)} linhas")

    dc = df_contratos.copy()
    CT_COLS = ["_contratos", "_n_contratos", "_orgao", "_saldo",
               "_vigencia", "_prioridade", "_oportunidade",
               "_est_sec", "_est_sec_data", "_qtd_pac", "_cmm_ov"]

    if not dc.empty:
        dc["_uf"] = dc["uf_cliente"].astype(str).str.strip().str.upper()
        dc["_lab"] = dc["laboratorio"].astype(str).str.upper().str.strip()
        dc["_cli_norm"] = [_cached_nc(x) for x in dc["orgao"]]
        dc["_dk"] = [_cached_dk(x) for x in dc["descricao"]]
        dc["_can"] = [_cached_can(u, c) for u, c in zip(dc["_uf"], dc["_cli_norm"])]

        # ── Agregação vetorizada (sem .apply para evitar problemas com pandas 2.3+) ──

        # contratos: lista sorted de números únicos por grupo
        ct_str = (
            dc.groupby(GRP)["contrato"]
            .apply(lambda x: "; ".join(sorted(x.dropna().astype(str).unique())))
            .reset_index(name="_contratos")
        )
        # contagem de linhas por grupo
        ct_cnt = dc.groupby(GRP).size().reset_index(name="_n_contratos")

        # orgao: moda (primeiro valor mais frequente)
        ct_orgao = (
            dc.groupby(GRP)["orgao"]
            .agg(lambda x: x.mode().iloc[0] if not x.dropna().empty else "")
            .reset_index(name="_orgao")
        )

        # vigencia: máxima data
        dc["_vig_dt"] = pd.to_datetime(dc["vigencia"], errors="coerce")
        ct_vig = (
            dc.groupby(GRP)["_vig_dt"]
            .max()
            .reset_index()
            .rename(columns={"_vig_dt": "_vig_max"})
        )
        ct_vig["_vigencia"] = ct_vig["_vig_max"].apply(
            lambda v: v.strftime("%Y-%m-%d") if pd.notna(v) else None
        )
        ct_vig.drop(columns=["_vig_max"], inplace=True)

        # campos numéricos: máximo
        def _grp_max_num(col):
            if col not in dc.columns:
                return pd.DataFrame(columns=GRP + [col])
            dc[f"_{col}_n"] = pd.to_numeric(dc[col], errors="coerce")
            r = dc.groupby(GRP)[f"_{col}_n"].max().reset_index().rename(columns={f"_{col}_n": col})
            dc.drop(columns=[f"_{col}_n"], inplace=True, errors="ignore")
            return r

        ct_saldo   = _grp_max_num("saldo")
        ct_est_sec = _grp_max_num("estoque_secretaria") if "estoque_secretaria" in dc.columns \
                     else pd.DataFrame(columns=GRP + ["estoque_secretaria"])
        ct_qtd_pac = _grp_max_num("qtd_pacientes") if "qtd_pacientes" in dc.columns \
                     else pd.DataFrame(columns=GRP + ["qtd_pacientes"])
        ct_cmm_ov  = _grp_max_num("cmm_override") if "cmm_override" in dc.columns \
                     else pd.DataFrame(columns=GRP + ["cmm_override"])

        # campos string: primeiro não-nulo
        def _grp_first_str(col):
            if col not in dc.columns:
                return pd.DataFrame(columns=GRP + [col])
            return (
                dc[dc[col].notna()]
                .groupby(GRP)[col]
                .first()
                .reset_index()
            )

        ct_pri      = _grp_first_str("prioridade")
        ct_oport    = _grp_first_str("oportunidade")
        ct_sec_data = _grp_first_str("estoque_secretaria_data") if "estoque_secretaria_data" in dc.columns \
                      else pd.DataFrame(columns=GRP + ["estoque_secretaria_data"])

        # Junta tudo
        dc_agg = ct_str
        for df_part, col_map in [
            (ct_cnt,      {"_n_contratos": "_n_contratos"}),
            (ct_orgao,    {"_orgao": "_orgao"}),
            (ct_vig,      {"_vigencia": "_vigencia"}),
            (ct_saldo,    {"saldo": "_saldo"}),
            (ct_est_sec,  {"estoque_secretaria": "_est_sec"}),
            (ct_sec_data, {"estoque_secretaria_data": "_est_sec_data"}),
            (ct_qtd_pac,  {"qtd_pacientes": "_qtd_pac"}),
            (ct_cmm_ov,   {"cmm_override": "_cmm_ov"}),
            (ct_pri,      {"prioridade": "_prioridade"}),
            (ct_oport,    {"oportunidade": "_oportunidade"}),
        ]:
            if df_part.empty:
                continue
            src_col = list(col_map.keys())[0]
            dst_col = list(col_map.values())[0]
            tmp = df_part[GRP + [src_col]].rename(columns={src_col: dst_col})
            dc_agg = dc_agg.merge(tmp, on=GRP, how="left")

        logger.info(f"[CMM Consolidado] dc_agg: {len(dc_agg)} grupos, cols: {dc_agg.columns.tolist()}")
    else:
        dc_agg = pd.DataFrame(columns=GRP + CT_COLS)

    # ═══════════════════════════════════════════════════════════════════════
    # ETAPA 4 — MERGE: CMM (vendas) + CONTRATOS
    # ═══════════════════════════════════════════════════════════════════════
    logger.info("[CMM Consolidado] Fazendo merge com contratos...")
    result = cmm.merge(dc_agg, on=GRP, how="left")

    # Fallback de descrição: se _desc veio nulo (grupo sem venda), usa
    # descrição do contrato
    if not dc.empty:
        desc_null = result["_desc"].isna()
        if desc_null.any():
            dc_desc = (
                dc.groupby(GRP, as_index=False)["descricao"]
                .agg(lambda x: x.iloc[0] if not x.empty else "")
                .rename(columns={"descricao": "_desc_fb"})
            )
            result = result.merge(dc_desc, on=GRP, how="left")
            result.loc[desc_null, "_desc"] = result.loc[desc_null, "_desc_fb"]
            result.drop(columns=["_desc_fb"], errors="ignore", inplace=True)

    logger.info(f"[CMM Consolidado] Resultado do merge: {len(result)} linhas")

    # ═══════════════════════════════════════════════════════════════════════
    # ETAPA 5 — FILTROS
    # ═══════════════════════════════════════════════════════════════════════
    logger.info("[CMM Consolidado] Aplicando filtros...")

    cli_f = (filtros.get("cli") or "").strip()
    if cli_f:
        mask_cli = (
            result["_can"].astype(str).str.contains(cli_f, na=False, regex=False, case=False)
            | result.get("_cli_real", pd.Series(dtype=str)).astype(str).str.contains(cli_f, na=False, regex=False, case=False)
            | result.get("_orgao", pd.Series(dtype=str)).astype(str).str.contains(cli_f, na=False, regex=False, case=False)
        )
        result = result[mask_cli]

    lab_f = (filtros.get("lab") or "").strip()
    if lab_f:
        result = result[result["_lab"].astype(str).str.contains(lab_f, na=False, regex=False, case=False)]

    prod_f = (filtros.get("prod") or "").strip()
    if prod_f:
        result = result[result["_desc"].astype(str).str.contains(prod_f, na=False, regex=False, case=False)]

    uf_f = filtros.get("uf") or ""
    if uf_f:
        if isinstance(uf_f, list):
            result = result[result["_uf"].isin([u.upper() for u in uf_f])]
        elif str(uf_f).strip():
            result = result[result["_uf"].str.contains(str(uf_f).strip(), na=False, regex=False, case=False)]

    pri_f = (filtros.get("prioridade") or "").strip().upper()
    if pri_f:
        col_pri = result.get("_prioridade", pd.Series(dtype=str))
        if pri_f == "SEM":
            result = result[col_pri.isna() | (col_pri.astype(str).str.strip() == "")]
        else:
            result = result[col_pri.astype(str).str.upper() == pri_f]

    # ═══════════════════════════════════════════════════════════════════════
    # ETAPA 6 — MAPA DE EXPANSÃO (contratos individuais)
    # ═══════════════════════════════════════════════════════════════════════
    logger.info("[CMM Consolidado] Montando mapa de expansão...")

    # Pré-calcula lookup de compras (vendas) por número de contrato + drug_key
    # Isso permite mostrar ULT.COMPRA e TOTAL por contrato no expand
    ct_vendas_lookup = {}
    if "contrato" in dv.columns:
        dv_ct = dv[["contrato", "_dk", "quantidade", "data_emissao"]].copy()
        dv_ct["_ct_num"] = dv_ct["contrato"].fillna("").astype(str).str.strip()
        dv_ct = dv_ct[dv_ct["_ct_num"] != ""]
        if not dv_ct.empty:
            ct_agg = dv_ct.groupby(["_ct_num", "_dk"]).agg(
                _ct_total=("quantidade", "sum"),
                _ct_ult_data=("data_emissao", "max"),
            ).reset_index()
            # Quantidade da última entrega por contrato+dk
            dv_ct2 = dv_ct.merge(ct_agg[["_ct_num", "_dk", "_ct_ult_data"]], on=["_ct_num", "_dk"])
            dv_ct2 = dv_ct2[dv_ct2["data_emissao"] == dv_ct2["_ct_ult_data"]]
            ct_ult_qty = dv_ct2.groupby(["_ct_num", "_dk"])["quantidade"].sum().reset_index(name="_ct_ult_qty")
            ct_agg = ct_agg.merge(ct_ult_qty, on=["_ct_num", "_dk"], how="left")
            for _, r in ct_agg.iterrows():
                ct_vendas_lookup[(str(r["_ct_num"]), str(r["_dk"]))] = {
                    "total":    int(r["_ct_total"]) if pd.notna(r["_ct_total"]) else None,
                    "ult_data": r["_ct_ult_data"].strftime("%Y-%m-%d") if pd.notna(r["_ct_ult_data"]) else None,
                    "ult_qty":  int(r["_ct_ult_qty"]) if pd.notna(r.get("_ct_ult_qty")) else None,
                }

    vigente_f = bool(filtros.get("vigente"))
    hoje_vig = pd.Timestamp.now().normalize()

    ct_rows_map = {}
    if not dc.empty:
        dc_vigs = pd.to_datetime(dc.get("vigencia", pd.Series(dtype=str)), errors="coerce").reset_index(drop=True)
        dc_r = dc.reset_index(drop=True)
        saldos_all = pd.to_numeric(dc_r.get("saldo", pd.Series(dtype=float)), errors="coerce")
        for grp_key, idx_linhas in dc_r.groupby(GRP).groups.items():
            g = dc_r.loc[idx_linhas]
            dk_grp = str(grp_key[3])  # _dk é o 4º elemento do GRP
            rows_ct = []
            for ct, orgao, saldo, vg in zip(
                g["contrato"].fillna(""),
                g["orgao"].fillna(""),
                saldos_all.loc[idx_linhas],
                dc_vigs.loc[idx_linhas],
            ):
                cv = ct_vendas_lookup.get((str(ct).strip(), dk_grp), {})
                # (01/07/2026) Só mostra o contrato no expand do Consolidado se
                # ele tiver ao menos uma venda própria vinculada (participa do
                # cálculo) -- a pedido do usuário: "só devem aparecer contratos
                # que fazem parte do cálculo". Contrato sem nenhuma venda
                # vinculada (ex.: contrato antigo já fora de vigência que nunca
                # entregou nada) não aparece mais na lista.
                if not cv:
                    continue
                vig_str = vg.strftime("%d/%m/%Y") if pd.notna(vg) else ""
                rows_ct.append({
                    "CONTRATO":          str(ct),
                    "ORGAO":             str(orgao),
                    "VIGENCIA":          vig_str,
                    "SALDO":             float(saldo) if pd.notna(saldo) else None,
                    # Compras vinculadas a este contrato
                    "_ULT_COMPRA_QTD":  float(cv["ult_qty"])  if cv.get("ult_qty")  is not None else None,
                    "_ULT_COMPRA_DATA": cv.get("ult_data"),
                    "_TOTAL_HISTORICO": float(cv["total"])    if cv.get("total")     is not None else None,
                    "_IS_CT_ROW":       True,
                    "_vig_dt":          vg,
                })

            # (01/07/2026) Regra "vigentes / últimos vigentes" no expand do
            # Consolidado, a pedido do usuário -- mesmo critério da view "Por
            # Contrato": se algum contrato do grupo (produto+cliente+UF+lab)
            # está vigente, mostra só os vigentes; se nenhum está, mostra só
            # o último que venceu (o de vigência mais recente).
            if vigente_f and rows_ct:
                vigs_validas = [r["_vig_dt"] for r in rows_ct if pd.notna(r["_vig_dt"])]
                tem_vig = any(v >= hoje_vig for v in vigs_validas)
                if tem_vig:
                    rows_ct = [r for r in rows_ct if pd.notna(r["_vig_dt"]) and r["_vig_dt"] >= hoje_vig]
                elif vigs_validas:
                    max_vig = max(vigs_validas)
                    rows_ct = [r for r in rows_ct if pd.notna(r["_vig_dt"]) and r["_vig_dt"] == max_vig]

            for r in rows_ct:
                r.pop("_vig_dt", None)

            ct_rows_map[grp_key] = rows_ct

    # ═══════════════════════════════════════════════════════════════════════
    # ETAPA 7 — SERIALIZAR
    # ═══════════════════════════════════════════════════════════════════════
    logger.info("[CMM Consolidado] Serializando resultados...")
    records = []
    for _, row in result.iterrows():
        n_ct_raw = row.get("_n_contratos")
        n_ct = int(n_ct_raw) if n_ct_raw is not None and pd.notna(n_ct_raw) else 0
        cts = str(row.get("_contratos") or "")
        ct_lbl = cts if n_ct <= 1 else f"{n_ct} contratos"

        dt_max = row.get("_dt_max")
        dt_str = dt_max.strftime("%Y-%m-%d") if pd.notna(dt_max) else None

        def _fv(k):
            v = row.get(k)
            return float(v) if v is not None and pd.notna(v) else None

        def _sv(k):
            v = row.get(k)
            s = str(v) if v is not None and pd.notna(v) else None
            return s if s and s not in ("nan", "None", "") else None

        grp_key = (
            str(row.get("_uf", "")),
            str(row.get("_lab", "")),
            str(row.get("_can", "")),
            str(row.get("_dk", "")),
        )
        group_rows = ct_rows_map.get(grp_key, [])

        records.append({
            "LABORATORIO":             str(row.get("_lab") or ""),
            "CONTRATO":                ct_lbl,
            "_CONTRATOS_LIST":         cts,
            "ORGAO":                   str(row.get("_orgao") or row.get("_cli_real") or ""),
            "UF_CLIENTE":              str(row.get("_uf") or ""),
            "DESCRICAO":               str(row.get("_desc") or ""),
            "_CONS_MES_MAT":           _fv("_cmm"),
            "_CMM_MESES":              int(row["_meses"]) if pd.notna(row.get("_meses")) else None,
            "_CMM_TOTAL":              _fv("_total"),
            "_TOTAL_HISTORICO":        _fv("_total_hist"),
            "_CMM_DATA_MAX":           dt_str,
            "_CMM_METODO":             _sv("_cmm_metodo") or "",
            "_ULT_COMPRA_QTD":         _fv("_ult_qtd"),
            "_ULT_COMPRA_DATA":        dt_str,
            "ESTOQUE_SECRETARIA":      _fv("_est_sec"),
            "ESTOQUE_SECRETARIA_DATA": _sv("_est_sec_data"),
            "QTD_PACIENTES":           _fv("_qtd_pac"),
            "CMM_OVERRIDE":            _fv("_cmm_ov"),
            "PRIORIDADE":              _sv("_prioridade"),
            "OPORTUNIDADE":            _sv("_oportunidade"),
            "_SALDO":                  _fv("_saldo"),
            "_VIGENCIA":               _sv("_vigencia"),
            "_COMPRAS":                (list(row.get("_compras")) if isinstance(row.get("_compras"), (list, tuple)) else []),
            "_IS_POR_PRODUTO":         True,
            "_groupRows":              group_rows,
            "_groupKey":               "|".join(grp_key),
        })

    logger.info(f"[CMM Consolidado] CONCLUÍDO: {len(records)} registros")
    return records


@router.post("/recarregar_cache")
def recarregar_cache_vendas(
    _admin: dict = Depends(require_admin_ou_supervisor),
):
    """Invalida o cache de vendas para forcar recarga na proxima requisicao.

    (10/08/2026: restrito a admin/supervisor — qualquer usuário podia forçar
    recarga de cache em loop, uma negação de serviço trivial.)
    """
    invalidar_cache_vendas()
    return {"ok": True, "mensagem": "Cache invalidado. Proxima requisicao recarrega os dados."}


@router.get("/por_produto")
def cmm_por_produto(
    uf: str = Query(None),
    consultor: str = Query(None),
    lab: str = Query(None),
    prod: str = Query(None),
    cli: str = Query(None),
    prioridade: str = Query(None),
    vigente: bool = Query(False),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Visao vendas-based: uma linha por produto/cliente unificado.

    Filtro por cliente pesquisa em vendas.cliente E contrato.orgao via clientes_unificados.
    """
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    if proprios is not None:
        consultor = None  # vale o token, nunca o ?consultor=
    # Memoizacao por assinatura: mesma combinacao de filtros -> resposta instantanea.
    # Fase 5: a chave leva os CLIENTES do consultor sem UF — antes `[]` era a mesma
    # chave para todo consultor sem UF, e um serviria o resultado do outro.
    _pp_sig = (tuple(sorted(user_ufs)) if user_ufs is not None else None,
               tuple(sorted(str(c).upper() for c in proprios)) if proprios is not None else None,
               uf or "", consultor or "", lab or "", prod or "", cli or "", prioridade or "", vigente)
    with _pp_cache_lock:
        _cached = _pp_cache.get(_pp_sig)
    if _cached is not None:
        return _cached
    df_vendas = _carregar_vendas_cmm(backend, None if proprios is not None else user_ufs)
    if df_vendas is None or df_vendas.empty:
        return {"total": 0, "dados": [], "modo": "por_produto"}

    # Filtro automático de setor nas vendas
    if proprios is not None:
        df_vendas = filtrar_so_clientes(df_vendas, proprios, "cliente")  # Fase 5: consultor sem UF
    elif user_ufs is not None:
        c_uf = next((c for c in df_vendas.columns if c.lower() in ("uf", "uf_cliente", "ufcliente", "estado")), None)
        if c_uf:
            df_vendas = df_vendas[df_vendas[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]

    try:
        # Escopo no WHERE (etapa 4): antes lia os 32 mil contratos do banco a
        # cada chamada e filtrava a UF no pandas logo abaixo.
        df_contratos = backend.contratos.db.carregar_contratos_gerencial(ufs=None if proprios is not None else user_ufs)
    except Exception:
        df_contratos = pd.DataFrame()

    # Filtro automático de setor nos contratos
    if proprios is not None:
        df_contratos = filtrar_so_clientes(df_contratos, proprios, "orgao")  # Fase 5: consultor sem UF
    elif user_ufs is not None and not df_contratos.empty:
        c_uf = next((c for c in df_contratos.columns if c.lower() in ("uf_cliente", "ufcliente", "uf", "estado")), None)
        if c_uf:
            df_contratos = df_contratos[df_contratos[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]

    ufs_alvo = list(user_ufs) if (user_ufs is not None and proprios is None) else []
    if consultor and user_ufs is None:
        ufs_alvo = get_mapa_consultores().get(consultor.upper(), [])
    if uf and (user_ufs is None or proprios is not None):
        uf_upper = uf.strip().upper()
        mapa = get_mapa_consultores()
        ufs_alvo = mapa.get(uf_upper, [uf_upper])
    elif uf and user_ufs is not None:
        # Interseção
        uf_upper = uf.strip().upper()
        mapa = get_mapa_consultores()
        ufs_manual = set(mapa.get(uf_upper, [uf_upper]))
        ufs_alvo = list(set(user_ufs) & ufs_manual)

    filtros = {
        "lab":        lab       or "",
        "prod":       prod      or "",
        "cli":        cli       or "",
        "uf":         ufs_alvo  if ufs_alvo else (uf or ""),
        "prioridade": prioridade or "",
        "vigente":    vigente,
    }

    try:
        records = _calcular_por_produto(df_contratos, df_vendas, backend, filtros)
    except Exception as e:
        logger.exception("Erro em cmm_por_produto")
        return {"erro": erro_interno(e), "total": 0, "dados": []}

    resultado = {"total": len(records), "dados": records, "modo": "por_produto"}
    with _pp_cache_lock:
        if len(_pp_cache) > 32:
            _pp_cache.clear()
        _pp_cache[_pp_sig] = resultado
    return resultado


# ---------------------------------------------------------------------------
# Info Contrato
# ---------------------------------------------------------------------------
class InfoContratoIn(BaseModel):
    # CNPJ do órgão da linha (07/12/2026). None = tela aberta antes da
    # atualização, que não manda o campo; "" = contrato importado sem CNPJ.
    cnpj: Optional[str] = None
    contrato: str
    descricao: str
    campo: str
    valor: str
    data_referencia: Optional[str] = None  # YYYY-MM-DD, usado apenas para estoque_secretaria

CAMPOS_PERMITIDOS_CMM = {"prioridade", "oportunidade", "cmm_override", "qtd_pacientes", "estoque_secretaria", "estoque_manual", "estoque_calculado"}


@router.post("/info_contrato")
def salvar_info_contrato(
    body: InfoContratoIn,
    _admin: dict = Depends(require_admin_ou_supervisor),
    backend=Depends(get_backend),
):
    if body.campo not in CAMPOS_PERMITIDOS_CMM:
        raise HTTPException(status_code=400, detail=f"Campo '{body.campo}' nao permitido. Use: {sorted(CAMPOS_PERMITIDOS_CMM)}")
    # A chave dos dados extras inclui o órgão desde 07/12/2026 (o mesmo
    # contrato e item existe em mais de um). Sem o CNPJ não há como saber de
    # quem é o valor: recusa em vez de gravar no órgão errado.
    if body.cnpj is None:
        raise HTTPException(status_code=409, detail=(
            "A tela está desatualizada e não informou o órgão do contrato. "
            "Recarregue a página (F5) e salve de novo."))
    if not chave_cnpj(body.cnpj):
        raise HTTPException(status_code=400, detail=(
            "Este contrato veio sem CNPJ do órgão na planilha importada; sem ele "
            "o dado extra não tem a quem pertencer."))
    ok, msg = backend.contratos.db.salvar_info_contrato(
        body.contrato.strip(), body.descricao.strip(), body.campo, body.valor.strip() or None,
        data_referencia=body.data_referencia, cnpj_orgao=body.cnpj,
    )
    if not ok:
        raise HTTPException(status_code=500, detail=msg)
    # A edicao altera campos exibidos na base CMM (prioridade, override, estoque, etc.)
    # -> invalida os caches para a proxima carga refletir o novo valor.
    invalidar_cache_vendas()
    return {"ok": True, "mensagem": msg}
