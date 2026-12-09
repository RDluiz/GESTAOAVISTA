"""
Endpoints de Reservas — leitura, importação e exclusão do cache_reservas.
"""
import os
import logging
import threading
import queue as queue_module
import json
from datetime import datetime
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Query
from fastapi.responses import StreamingResponse
import pandas as pd

from app.deps import get_current_user, require_admin, get_backend, get_user_ufs, clientes_proprios
from app.filtros import filtrar_so_clientes
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.upload_seguro import salvar_upload
from app.mapa import get_mapa_consultores
from app.filtros import aplicar_filtro_consultor
from app.chips import calcular_chips_consultores
from app.routers.meta import set_import_date
from app.utils.normalize import cols_norm, col_by_name

try:
    from config import NOME_ABA_ORIGEM, TEXTO_ANEXO
except ImportError:
    NOME_ABA_ORIGEM = "RELATORIO RESERVAS"
    TEXTO_ANEXO = "RESERVA"

router = APIRouter(prefix="/api/reservas", tags=["reservas"])
logger = logging.getLogger("oncoprod.reservas")

# ── Cache em memória de cache_reservas ──────────────────────────────
# A tabela cache_reservas (milhares de linhas × dezenas de colunas) era
# relida com SELECT * a cada requisição (chips, listagem, export, PDF).
# Aqui cacheamos o DataFrame e só recarregamos quando a assinatura
# (nº de linhas + maior rowid) muda — invalidação automática ao importar.
_reservas_cache = {"sig": None, "df": None}
_reservas_lock = threading.Lock()


def _col_uf_reservas(df):
    """A coluna de UF que as rotas de reservas usam, na mesma ordem de busca."""
    cols_lower = {c.lower(): c for c in df.columns}
    return (cols_lower.get("uf") or cols_lower.get("uf_cliente")
            or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
            or cols_lower.get("estado"))


def _col_cliente_reservas(df):
    """A coluna de cliente que as rotas de reservas usam, na mesma ordem de busca."""
    cols_lower = {c.lower(): c for c in df.columns}
    return (cols_lower.get("cliente contrato") or cols_lower.get("cliente faturamento")
            or cols_lower.get("orgão") or cols_lower.get("orgao") or cols_lower.get("cliente"))


def _fatia_escopo_reservas(df, user_ufs, clientes=None):
    """Recorta pelo escopo do usuário ANTES da cópia (PLANO_ESCALA_100, etapa 4).

    As rotas continuam aplicando o filtro de setor (com interseção de UF
    manual/consultor) depois; este recorte é o mesmo `isin(user_ufs)` sobre a
    mesma coluna, então o resultado final não muda — só deixa de copiar as
    13 mil reservas do país a cada requisição de consultor. Sem coluna de UF,
    devolve a base inteira: as rotas têm um caminho próprio por cliente.
    """
    if clientes is not None:
        # Fase 5 (09/12/2026): consultor SEM UF — só os clientes dele. Fail-closed:
        # sem coluna de cliente (ou sem cliente alocado), nada.
        c_cli = _col_cliente_reservas(df)
        if not c_cli or not clientes:
            return df.iloc[:0].copy()
        return filtrar_so_clientes(df, clientes, c_cli).copy()
    if user_ufs is None:
        return df.copy()
    c_uf = _col_uf_reservas(df)
    if not c_uf:
        return df.copy()
    return df[df[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]


def _base_reservas_vazia() -> bool:
    """A base INTEIRA (cache em memória) está vazia? Usado para não confundir
    "nada no escopo do consultor" com "banco de reservas vazio"."""
    with _reservas_lock:
        base = _reservas_cache.get("df")
    return base is None or base.empty


#: Quantas linhas a LISTA devolve. A tela pagina no navegador e não aguenta o
#: acervo inteiro (13.698 linhas × 53 colunas em 10/11/2026). O corte é só da
#: lista — e é DITO na resposta (`truncado`, `total`); os totais nunca cortam.
LIMITE_LISTAGEM = 5000


def _carregar_reservas(backend, user_ufs=None, clientes=None):
    """Retorna o DataFrame de cache_reservas, usando cache com assinatura.

    Com `user_ufs`, só a fatia do escopo do usuário (`_fatia_escopo_reservas`)."""
    db = backend.contratos.db
    sig = None
    try:
        with db._conn_scope() as conn:
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='cache_reservas'"
            )
            if cur.fetchone():
                row = conn.execute(
                    "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM cache_reservas"
                ).fetchone()
                # 07/12/2026 (item 6): + a versão da tabela, que muda a cada
                # recriação (`salvar_dataframe`). Só contagem e rowid não viam
                # a reimportação com o mesmo nº de linhas (STATUS/QTD novos).
                versao = conn.execute(
                    "SELECT valor FROM app_meta WHERE chave = 'versao_tabela:cache_reservas'"
                ).fetchone()
                sig = (row[0], row[1], versao[0] if versao else None)
    except Exception as e:
        logger.warning(f"Assinatura de cache_reservas indisponível: {e}")

    if sig is not None:
        with _reservas_lock:
            if _reservas_cache["sig"] == sig and _reservas_cache["df"] is not None:
                return _fatia_escopo_reservas(_reservas_cache["df"], user_ufs, clientes)

    df = db.carregar_dataframe("cache_reservas")
    # 32,8 → 5,9 MB. Quem serializa precisa chamar `descompactar_texto`.
    from services.utils import compactar_texto
    compactar_texto(df)
    with _reservas_lock:
        _reservas_cache["sig"] = sig
        _reservas_cache["df"] = df
    return _fatia_escopo_reservas(df, user_ufs, clientes)


# ── Lookup Contrato → Processo, cacheado por assinatura da tabela contratos ──
#
# O cruzamento reserva↔contrato usa a mesma cascata já validada para ligar
# Vendas a Contratos (número+UF+cliente, com fallback número+UF — só aceita
# o nível quando a chave aponta para um único órgão; ver `chave_contrato_cascata`
# em services/utils.py). Rodar essa cascata inteira a cada requisição custa
# ~0,5s com a base de contratos atual (31 mil linhas) — caro demais para
# repetir a cada busca. Por isso o lado "contratos" (que não muda a cada
# requisição) é resolvido e cacheado aqui; só o lado "reservas" — bem mais
# leve — é recalculado por requisição.
_processo_lookup_cache = {"sig": None, "g1": None, "g2": None}
_processo_lookup_lock = threading.Lock()


def _lookup_processo_contratos():
    """Mapas (num,uf,cli)→processo e (num,uf)→processo, a partir de Contratos.

    Recalcula só quando a assinatura da tabela `contratos` muda (mesmo padrão
    de cache por assinatura usado em `_carregar_reservas` e no router de
    contratos).
    """
    from app.routers.contratos import _carregar_contratos, _assinatura_contratos
    from app.deps import get_backend as _gb

    sig = None
    try:
        sig = _assinatura_contratos(_gb().contratos.db)
    except Exception as e:
        logger.warning(f"Assinatura de contratos indisponível p/ PROCESSO: {e}")

    if sig is not None:
        with _processo_lookup_lock:
            if _processo_lookup_cache["sig"] == sig and _processo_lookup_cache["g1"] is not None:
                return _processo_lookup_cache["g1"], _processo_lookup_cache["g2"]

    g1 = g2 = pd.Series(dtype=object)
    df_contratos = _carregar_contratos()
    if df_contratos is not None and not df_contratos.empty:
        cl = cols_norm(df_contratos)
        c_num = col_by_name(cl, "contrato")
        c_uf = col_by_name(cl, "uf_cliente", "uf cliente")
        c_cli = col_by_name(cl, "orgao", "orgão")
        c_id = col_by_name(cl, "cnpj")
        c_proc = col_by_name(cl, "processo")
        if c_num and c_uf and c_cli and c_proc:
            from services.utils import normalizar_num_contrato_vectorized, normalizar_uf_vectorized, _chave_cliente
            ref = pd.DataFrame({
                "num": normalizar_num_contrato_vectorized(df_contratos[c_num].astype(object)),
                "uf": normalizar_uf_vectorized(df_contratos[c_uf].astype(object)),
                "cli": _chave_cliente(df_contratos[c_cli].astype(object)),
                "_id": (df_contratos[c_id].astype(object).fillna("").astype(str)
                        if c_id else ""),
                "_proc": df_contratos[c_proc].astype(object).fillna("").astype(str),
            })
            ref = ref[(ref["num"] != "") & (ref["_proc"] != "")]
            g1f = ref.groupby(["num", "uf", "cli"]).agg(orgaos=("_id", "nunique"), proc=("_proc", "first"))
            g1 = g1f[g1f["orgaos"] == 1]["proc"]
            g2f = ref.groupby(["num", "uf"]).agg(orgaos=("_id", "nunique"), proc=("_proc", "first"))
            g2 = g2f[g2f["orgaos"] == 1]["proc"]

    with _processo_lookup_lock:
        _processo_lookup_cache["sig"] = sig
        _processo_lookup_cache["g1"] = g1
        _processo_lookup_cache["g2"] = g2
    return g1, g2


def _adicionar_processo(df):
    """Cruza cada reserva com a base de Contratos e adiciona a coluna PROCESSO.

    Reserva sem contrato correspondente na base fica com PROCESSO vazio, em
    vez de arriscar um cruzamento errado.
    """
    if df is None or df.empty:
        return df

    cl = cols_norm(df)
    c_num = col_by_name(cl, "contrato", "no contrato", "nº contrato", "numero contrato")
    c_uf = col_by_name(cl, "uf contrato", "uf faturamento", "uf", "uf_cliente", "estado")
    c_cli = col_by_name(cl, "cliente contrato", "cliente faturamento", "orgao", "orgão", "cliente")
    if not (c_num and c_uf and c_cli):
        df["PROCESSO"] = ""
        return df

    g1, g2 = _lookup_processo_contratos()
    if g1.empty and g2.empty:
        df["PROCESSO"] = ""
        return df

    from services.utils import normalizar_num_contrato_vectorized, normalizar_uf_vectorized, _chave_cliente
    alvo = pd.DataFrame({
        "num": normalizar_num_contrato_vectorized(df[c_num].astype(object)),
        "uf": normalizar_uf_vectorized(df[c_uf].astype(object)),
        "cli": _chave_cliente(df[c_cli].astype(object)),
    }, index=df.index)

    proc1 = pd.Series(pd.MultiIndex.from_frame(alvo[["num", "uf", "cli"]]).map(g1), index=df.index)
    proc2 = pd.Series(pd.MultiIndex.from_frame(alvo[["num", "uf"]]).map(g2), index=df.index)
    df["PROCESSO"] = proc1.fillna(proc2).fillna("")
    return df



@router.get("/chips")
def chips_reservas(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna totais por UF e consultor (contagem de registros) para os chips."""
    # `consultores_ok` diz ao front se a lista de consultores foi lida de
    # verdade. Sem isso, "nenhum consultor" (banco ocupado/lockado, cache de
    # consultores recém-invalidado por outro processo) e "lista realmente
    # vazia" chegavam iguais — um 200 com `consultores: []` — e a página não
    # tinha como saber que devia tentar de novo: a faixa sumia até o F5.
    from app.mapa import get_consultores_full
    consultores_ok = bool(get_consultores_full())

    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    df = _carregar_reservas(backend, user_ufs, proprios)
    if df is None or df.empty:
        return {"consultores": [], "ufs": [], "consultores_ok": consultores_ok}

    cols_lower = {c.lower(): c for c in df.columns}
    col_uf = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
              or cols_lower.get("uf contrato") or cols_lower.get("estado"))
    if not col_uf:
        return {"consultores": [], "ufs": [], "consultores_ok": consultores_ok}

    # Coluna de cliente (para atribuir clientes específicos ao consultor certo)
    col_cliente = (cols_lower.get("cliente contrato") or cols_lower.get("cliente faturamento")
                   or cols_lower.get("orgão") or cols_lower.get("orgao") or cols_lower.get("cliente"))
    # Coluna de valor (chips exibem R$)
    col_valor = cols_lower.get("valor total") or cols_lower.get("valor_total")

    # Filtro automático de setor
    if proprios is None and user_ufs is not None:  # (com `proprios` a fatia já é só dos clientes)
        df = df[df[col_uf].astype(str).str.upper().str.strip().isin(user_ufs)]

    # Totais por UF (soma de valor) para os chips de UF
    uf_series = df[col_uf].astype(str).str.upper().str.strip()
    if col_valor:
        vals = pd.to_numeric(df[col_valor], errors="coerce").fillna(0.0)
    else:
        vals = pd.Series(1.0, index=df.index)
    tmp = pd.DataFrame({"uf": uf_series, "val": vals})
    tmp = tmp[tmp["uf"].notna() & (tmp["uf"] != "") & (tmp["uf"] != "NAN")]
    uf_tot = tmp.groupby("uf")["val"].sum()
    ufs = [{"uf": str(uf), "total": float(v)} for uf, v in uf_tot.sort_values(ascending=False).items()]

    # Totais por consultor — ciente de clientes específicos (ex.: ROBERTA)
    consultores = calcular_chips_consultores(
        df, col_uf=col_uf, col_cliente=col_cliente, col_valor=col_valor
    )

    if not consultores_ok:
        logger.warning("chips de reservas: lista de consultores indisponível "
                       "nesta chamada — devolvendo consultores_ok=False para o front tentar de novo.")
    return {"consultores": consultores, "ufs": ufs, "consultores_ok": consultores_ok}


@router.get("/")
def listar_reservas(
    termo: str = Query(None),
    uf: str = Query(None),
    consultor: str = Query(None),
    atual: bool = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna as reservas do cache_reservas com filtros opcionais."""
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    df = _carregar_reservas(backend, user_ufs, proprios)

    if df is None or df.empty:
        # Com o recorte por escopo (etapa 4), "vazio" pode ser só "nada nas
        # UFs deste consultor". O aviso de banco vazio só vale se a base
        # inteira estiver vazia — senão a resposta é a mesma de antes do recorte.
        if (user_ufs is not None or proprios is not None) and not _base_reservas_vazia():
            return {"total": 0, "reservas": []}
        return {"total": 0, "reservas": [], "aviso": "Banco de reservas vazio. Importe um arquivo."}

    cols_lower = {c.lower(): c for c in df.columns}

    # Filtro automático de setor (antes dos filtros manuais)
    if proprios is None and user_ufs is not None:
        c_uf = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
                or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
                or cols_lower.get("estado"))
        if c_uf:
            # Se o usuário também passou UF manual, faz interseção
            ufs_permitidas = set(user_ufs)
            if uf:
                ufs_manual = set(u.strip().upper() for u in uf.split(";") if u.strip())
                ufs_permitidas = ufs_permitidas & ufs_manual
            # Se passou consultor, intersec com UFs do consultor
            if not uf and consultor:
                mapa = get_mapa_consultores()
                ufs_consultor = set(u.upper() for u in mapa.get(consultor.upper(), []))
                ufs_permitidas = ufs_permitidas & ufs_consultor
            df = df[df[c_uf].astype(str).str.upper().str.strip().isin(ufs_permitidas)]
        else:
            # FAIL-CLOSED (10/08/2026): usuário com setor restrito mas SEM
            # coluna de UF no cache de reservas — cai para o filtro por
            # cliente do PRÓPRIO setor; se não houver como filtrar, nada.
            from app.deps import get_user_setor
            setor = get_user_setor(current_user)
            c_cliente = (cols_lower.get("cliente contrato") or cols_lower.get("cliente faturamento")
                         or cols_lower.get("orgão") or cols_lower.get("orgao") or cols_lower.get("cliente"))
            if setor and c_cliente:
                df = aplicar_filtro_consultor(
                    df, setor, col_uf='UF', col_cliente=c_cliente)
            else:
                df = df.iloc[:0]
    else:
        # Expansão de consultor → UFs (apenas se não tem user_ufs)
        uf_efetivo = uf
        if not uf_efetivo and consultor:
            mapa = get_mapa_consultores()
            ufs_consultor = mapa.get(consultor.upper(), [])
            if ufs_consultor:
                uf_efetivo = ";".join(ufs_consultor)

        # Filtro por UF (suporta múltiplos separados por ";")
        if uf_efetivo:
            c = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
                 or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
                 or cols_lower.get("estado"))
            if c:
                lista_ufs = [u.strip().upper() for u in uf_efetivo.split(";") if u.strip()]
                if lista_ufs:
                    df = df[df[c].astype(str).str.upper().isin(lista_ufs)]

    # Aplica filtro de consultor com suporte a clientes exclusivos
    if consultor:
        c_uf = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
                or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
                or cols_lower.get("estado"))
        c_cliente = (cols_lower.get("cliente contrato") or cols_lower.get("cliente faturamento")
                     or cols_lower.get("orgão") or cols_lower.get("orgao") or cols_lower.get("cliente"))
        df = aplicar_filtro_consultor(
            df, consultor,
            col_uf=c_uf or 'UF',
            col_cliente=c_cliente or 'ORGAO',
        )

    # Filtro por RESERVA ATUAL
    if atual is not None:
        c = cols_lower.get("reserva atual") or cols_lower.get("reserva_atual")
        if c:
            val = "SIM" if atual else "NÃO"
            df = df[df[c].astype(str).str.upper() == val]

    # Nº do PROCESSO — cruzado com a base de Contratos (antes da busca livre,
    # para que o termo também possa buscar pelo processo).
    try:
        df = _adicionar_processo(df)
    except Exception as e:
        logger.warning(f"Falha ao cruzar reservas com PROCESSO: {e}")
        df["PROCESSO"] = ""

    # Busca livre
    if termo:
        mask = df.apply(
            lambda col_: col_.astype(str).str.upper().str.contains(termo.upper(), na=False)
        ).any(axis=1)
        df = df[mask]

    if df.empty:
        return {"total": 0, "reservas": []}

    # `descompactar_texto`: `fillna("")` recusa coluna `category` sem ""
    # entre as categorias, e o cache guarda várias assim.
    from services.utils import descompactar_texto
    # CORRIGIDO em 10/11/2026: `total` era contado DEPOIS do corte — sem filtro
    # a tela dizia "5.000 registros" para um acervo de 13.698, sem aviso.
    total_real = len(df)
    df = descompactar_texto(df.head(LIMITE_LISTAGEM)).fillna("").astype(str)
    return {"total": total_real, "total_filtrado": total_real,
            "truncado": total_real > LIMITE_LISTAGEM, "limite": LIMITE_LISTAGEM,
            "reservas": df.to_dict(orient="records")}


@router.get("/totais")
def totais_reservas(
    termo: str = Query(None),
    uf: str = Query(None),
    consultor: str = Query(None),
    atual: bool = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna agregações: total registros, soma valor, média dias em reserva."""
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    df = _carregar_reservas(backend, user_ufs, proprios)

    if df is None or df.empty:
        return {"total": 0, "soma_valor": 0.0, "media_dias": 0}

    cols_lower = {c.lower(): c for c in df.columns}

    # Mesmos filtros da listagem
    if proprios is None and user_ufs is not None:
        c_uf = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
                or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
                or cols_lower.get("estado"))
        if c_uf:
            ufs_permitidas = set(user_ufs)
            if uf:
                ufs_manual = set(u.strip().upper() for u in uf.split(";") if u.strip())
                ufs_permitidas = ufs_permitidas & ufs_manual
            if not uf and consultor:
                mapa = get_mapa_consultores()
                ufs_consultor = set(u.upper() for u in mapa.get(consultor.upper(), []))
                ufs_permitidas = ufs_permitidas & ufs_consultor
            df = df[df[c_uf].astype(str).str.upper().str.strip().isin(ufs_permitidas)]
    else:
        uf_efetivo = uf
        if not uf_efetivo and consultor:
            mapa = get_mapa_consultores()
            ufs_consultor = mapa.get(consultor.upper(), [])
            if ufs_consultor:
                uf_efetivo = ";".join(ufs_consultor)
        if uf_efetivo:
            c = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
                 or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
                 or cols_lower.get("estado"))
            if c:
                lista_ufs = [u.strip().upper() for u in uf_efetivo.split(";") if u.strip()]
                if lista_ufs:
                    df = df[df[c].astype(str).str.upper().isin(lista_ufs)]

    if consultor:
        c_uf = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
                or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
                or cols_lower.get("estado"))
        c_cliente = (cols_lower.get("cliente contrato") or cols_lower.get("cliente faturamento")
                     or cols_lower.get("orgão") or cols_lower.get("orgao") or cols_lower.get("cliente"))
        df = aplicar_filtro_consultor(
            df, consultor,
            col_uf=c_uf or 'UF',
            col_cliente=c_cliente or 'ORGAO',
        )

    if atual is not None:
        c = cols_lower.get("reserva atual") or cols_lower.get("reserva_atual")
        if c:
            val = "SIM" if atual else "NÃO"
            df = df[df[c].astype(str).str.upper() == val]

    if termo:
        mask = df.apply(
            lambda col_: col_.astype(str).str.upper().str.contains(termo.upper(), na=False)
        ).any(axis=1)
        df = df[mask]

    # CORRIGIDO em 10/11/2026: havia aqui um `head(5000)` "para consistência
    # com a listagem" — a soma de valor e a média saíam só das 5.000 primeiras
    # linhas e eram mostradas como total. Totais são do conjunto filtrado
    # INTEIRO; quem é limitada é a lista, e ela avisa.
    total = len(df)

    # Soma de VALOR
    soma_valor = 0.0
    c_valor = cols_lower.get("valor") or cols_lower.get("valor total") or cols_lower.get("vl_total") or cols_lower.get("valortotal") or cols_lower.get("total")
    if c_valor and not df.empty:
        try:
            s = df[c_valor].astype(str).str.replace("R$", "", regex=False).str.strip()
            s = s.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
            soma_valor = float(pd.to_numeric(s, errors="coerce").fillna(0).sum())
        except Exception:
            pass

    # Média de dias em reserva (diferença entre DATA_REF_OUTLOOK e hoje)
    media_dias = 0
    for nome_col in ["data_ref_outlook", "data_ref", "data"]:
        c = cols_lower.get(nome_col)
        if c:
            break
    if c and not df.empty:
        try:
            dt = pd.to_datetime(df[c], errors="coerce", dayfirst=True)
            hoje = pd.Timestamp.now().normalize()
            dias = (hoje - dt).dt.days
            dias_validos = dias.dropna()
            if not dias_validos.empty:
                media_dias = round(float(dias_validos.mean()), 1)
        except Exception:
            pass

    return {
        "total": total,
        "soma_valor": round(soma_valor, 2),
        "media_dias": media_dias,
    }


@router.post("/importar")
async def importar_reservas(
    file: UploadFile = File(...),
    substituir: bool = Query(False, description="Se true, apaga reservas existentes antes de importar"),
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Importa arquivo Excel/CSV de reservas para o cache_reservas.
    Use para importar planilhas exportadas do Outlook ou relatórios externos.
    Apenas administradores podem importar.
    """
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in (".xlsx", ".xls", ".csv"):
        raise HTTPException(status_code=400, detail="Apenas .xlsx, .xls ou .csv são aceitos.")

    tmp_path = salvar_upload(file, ext)

    try:
        if ext == ".csv":
            from services import utils as svc_utils
            sep, enc = svc_utils.detectar_separador(tmp_path)
            df = pd.read_csv(tmp_path, sep=sep, encoding=enc, dtype=str)
        else:
            # Tenta a aba configurada primeiro; se falhar, procura aba com "EMPENHO"
            df = None
            try:
                df = pd.read_excel(tmp_path, sheet_name=NOME_ABA_ORIGEM, dtype=str)
            except Exception:
                # Varre todas as abas procurando "EMPENHO"
                try:
                    xl = pd.ExcelFile(tmp_path)
                    for aba in xl.sheet_names:
                        try:
                            # Tenta com header na primeira linha
                            df_teste = pd.read_excel(tmp_path, sheet_name=aba, dtype=str, nrows=30)
                            if any("EMPENHO" in str(v).upper().strip() for v in df_teste.columns):
                                df = pd.read_excel(tmp_path, sheet_name=aba, dtype=str)
                                break
                            # Tenta com header=None (cabecalho em linha posterior)
                            df_teste2 = pd.read_excel(tmp_path, sheet_name=aba, header=None, dtype=str, nrows=30)
                            for i, row in df_teste2.head(30).iterrows():
                                if "EMPENHO" in [str(v).upper().strip() for v in row.values]:
                                    # Le a planilha completa sem cabecalho
                                    df_raw = pd.read_excel(tmp_path, sheet_name=aba, header=None, dtype=str)
                                    # Define a linha com EMPENHO como cabecalho
                                    df_raw.columns = df_raw.iloc[i]
                                    # Pega as linhas apos o cabecalho
                                    df = df_raw.iloc[i + 1:].copy()
                                    break
                        except Exception:
                            continue
                        if df is not None:
                            break
                except Exception:
                    pass
            if df is None:
                # Ultimo fallback: primeira aba
                try:
                    df = pd.read_excel(tmp_path, dtype=str)
                except Exception:
                    df = pd.read_excel(tmp_path, dtype=str, engine="openpyxl")

        if df is not None and not df.empty:
            df.columns = df.columns.astype(str).str.strip()
            df = df.dropna(how="all")
            # Remove colunas sem nome
            df = df.loc[:, df.columns != "nan"]

        if df.empty:
            raise HTTPException(status_code=400, detail="Arquivo vazio ou sem dados reconhecíveis.")

        # Desfaz numero-virou-data nas colunas numericas. O Excel guarda numero e
        # formato separados: uma QTD formatada como Data chega aqui como
        # '1900-01-05 00:00:00' e o valor some do sistema — nao soma, nao filtra,
        # nao aparece. Ver services/utils.destravar_seriais_do_lote.
        from services import utils as _svc_utils_serial
        df, _seriais = _svc_utils_serial.destravar_seriais_do_lote(df)
        if _seriais:
            logger.warning(
                "IMPORTACAO DE RESERVAS: %d valor(es) numerico(s) vinham formatados "
                "como data na planilha e foram destravados. Confira a formatacao da "
                "coluna de quantidade na origem.", _seriais,
            )

        # Carimba data de referencia e reserva atual
        hoje_str = datetime.now().strftime("%Y-%m-%d")
        df["DATA_REF_OUTLOOK"] = hoje_str
        df["RESERVA ATUAL"] = "SIM"

        # Normaliza empenho (remove ponto final, espaco duplo, espaco apos barra)
        for col in df.columns:
            if "EMPENHO" in str(col).upper().strip():
                df[col] = df[col].astype(str).str.strip()
                df[col] = df[col].str.replace(r"\.$", "", regex=True)
                df[col] = df[col].str.replace(r"/\s+", "/", regex=True)
                df[col] = df[col].str.replace(r"\s+", " ", regex=True)
                break

        from services import utils as svc_utils
        if substituir:
            # Zera o historico e usa apenas esta foto.
            df = svc_utils.recalcular_reservas(df)
        else:
            # Mescla com o historico. Um reenvio do MESMO dia substitui a foto
            # anterior daquele dia (nao soma); dentro da foto, duplicata = linha
            # 100% igual em todas as colunas. Mesmo empenho com item/qtd/status
            # diferentes = linhas distintas, preservadas.
            df_existente = backend.contratos.db.carregar_dataframe("cache_reservas")
            df = svc_utils.integrar_lote_reservas(df_existente, df)

        sucesso, msg = backend.contratos.db.salvar_dataframe(df, "cache_reservas")
        if not sucesso:
            raise HTTPException(status_code=500, detail=msg)

        set_import_date(backend, "reservas_ultima_importacao")
        return {
            "ok": True,
            "mensagem": msg,
            "registros": len(df),
            "arquivo": file.filename,
            "modo": "substituído" if substituir else "mesclado",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao importar reservas")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass


@router.delete("/")
def apagar_reservas(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Apaga o banco de reservas (cache_reservas). Apenas administradores."""
    sucesso, msg = backend.apagar_banco_reserva()
    if not sucesso:
        raise HTTPException(status_code=500, detail=msg)
    return {"ok": True, "mensagem": msg}


@router.post("/recalcular")
def recalcular_reservas_endpoint(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Reaplica a deduplicação/colapso de identidade (services.utils.recalcular_reservas)
    em cima do cache_reservas JÁ SALVO, sem precisar de uma nova importação.

    Use isto quando o total de "Registros" da tela de Reservas estiver muito
    maior do que o esperado — normalmente sinal de que uma reimportação em
    bloco (ex.: histórico completo do Outlook de uma vez) não colapsou
    corretamente fotos antigas e idênticas do mesmo item. Este endpoint não
    apaga nenhum dado que não seria removido pela regra normal de duplicata —
    apenas recalcula com as regras (colunas mutáveis + colapso por identidade)
    mais atuais.
    """
    try:
        df = _carregar_reservas(backend)
        if df is None or df.empty:
            return {"ok": True, "mensagem": "Nenhuma reserva para recalcular.", "antes": 0, "depois": 0}

        antes = len(df)
        from services import utils as svc_utils
        df_novo = svc_utils.recalcular_reservas(df)
        depois = len(df_novo)

        sucesso, msg = backend.contratos.db.salvar_dataframe(df_novo, "cache_reservas")
        if not sucesso:
            raise HTTPException(status_code=500, detail=msg)

        return {
            "ok": True,
            "mensagem": f"Reservas recalculadas: {antes} → {depois} registros "
                        f"({antes - depois} duplicadas removidas).",
            "antes": antes,
            "depois": depois,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao recalcular reservas")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/meta")
def meta_reservas(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna metadados: total de registros, UFs disponíveis, data mais recente.
    Aplica os mesmos filtros de setor da listagem para consistência."""
    user_ufs = get_user_ufs(current_user)
    proprios = clientes_proprios(current_user)  # Fase 5: consultor só de clientes (None = não é)
    df = _carregar_reservas(backend, user_ufs, proprios)

    if df is None or df.empty:
        # "tem_dados" fala da BASE, não do escopo (ver listar_reservas).
        tem = (user_ufs is not None or proprios is not None) and not _base_reservas_vazia()
        return {"total": 0, "ufs": [], "data_mais_recente": None, "tem_dados": tem}

    cols_lower = {c.lower(): c for c in df.columns}

    # Aplica filtro de setor do usuário (igual à listagem)
    if proprios is None and user_ufs is not None:
        c_uf = (cols_lower.get("uf") or cols_lower.get("uf_cliente")
                or cols_lower.get("uf contrato") or cols_lower.get("uf faturamento")
                or cols_lower.get("estado"))
        if c_uf:
            df = df[df[c_uf].astype(str).str.upper().str.strip().isin(user_ufs)]

    ufs = []
    c_uf = cols_lower.get("uf") or cols_lower.get("uf_cliente") or cols_lower.get("estado")
    if c_uf:
        ufs = sorted(df[c_uf].astype(str).str.upper().unique().tolist())
        ufs = [u for u in ufs if u not in ("", "NAN", "NONE", "ND")]

    data_ref = None
    c_data = cols_lower.get("data_ref_outlook") or cols_lower.get("data") or cols_lower.get("data_ref")
    if c_data:
        try:
            data_ref = pd.to_datetime(df[c_data], errors="coerce").max()
            data_ref = data_ref.strftime("%d/%m/%Y") if pd.notna(data_ref) else None
        except Exception:
            pass

    return {
        "total": len(df),
        "ufs": ufs,
        "data_mais_recente": data_ref,
        "tem_dados": True,
    }

# ---------------------------------------------------------------------------
# Importação via Outlook local (win32com) — G18
# ---------------------------------------------------------------------------

# Armazena job de importação em memória (processo único por vez)
_outlook_job = {"status": "idle", "mensagens": [], "lock": threading.Lock()}


@router.post("/importar_outlook")
def importar_outlook(
    data_limite: str = Query(..., description="Data limite no formato DD/MM/AAAA"),
    substituir: bool = Query(False),
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Dispara a importação de reservas a partir do Outlook local (win32com).
    Idêntico ao botão "Reservas" da versão desktop.
    O backend FastAPI roda na mesma máquina Windows onde o Outlook está aberto.
    Retorna Server-Sent Events com progresso em tempo real.
    """
    # Valida data
    try:
        datetime.strptime(data_limite, "%d/%m/%Y")
    except ValueError:
        raise HTTPException(status_code=400, detail="Data inválida. Use DD/MM/AAAA.")

    msg_queue = queue_module.Queue()

    def callback_status(msg: str):
        msg_queue.put(("status", msg))

    def rodar_import():
        try:
            resultado = backend.processar_outlook(callback_status, data_limite, substituir)
            if isinstance(resultado, str) and resultado.startswith("Erro"):
                msg_queue.put(("erro", resultado))
            elif resultado is None or (hasattr(resultado, "empty") and resultado.empty):
                set_import_date(backend, "reservas_ultima_importacao")
                msg_queue.put(("ok", "Importação concluída — nenhuma reserva nova encontrada."))
            else:
                total = len(resultado) if hasattr(resultado, "__len__") else "?"
                set_import_date(backend, "reservas_ultima_importacao")
                msg_queue.put(("ok", f"Importação concluída: {total} reservas no banco."))
        except Exception as e:
            msg_queue.put(("erro", erro_interno(e)))
        finally:
            msg_queue.put(("fim", ""))

    t = threading.Thread(target=rodar_import, daemon=True)
    t.start()

    def gerar_eventos():
        while True:
            try:
                tipo, texto = msg_queue.get(timeout=120)  # 2 min de timeout total
            except queue_module.Empty:
                yield f"data: {json.dumps({'tipo': 'erro', 'texto': 'Timeout: importacao demorou mais de 2 minutos.'})}\n\n"
                break
            yield f"data: {json.dumps({'tipo': tipo, 'texto': texto})}\n\n"
            if tipo in ("ok", "erro", "fim"):
                break

    return StreamingResponse(
        gerar_eventos(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/outlook_disponivel")
def outlook_disponivel(
    current_user: dict = Depends(require_admin),
):
    """
    Testa se win32com/Outlook está disponível nesta máquina.
    O frontend usa isso para mostrar ou esconder o botão de importação do Outlook.
    07/12/2026 (Fase 3B, item e): só admin, como a importação (antes qualquer
    usuário logado consultava).
    """
    try:
        import win32com.client  # noqa: F401
        return {"disponivel": True, "mensagem": "Outlook (win32com) detectado."}
    except ImportError:
        return {"disponivel": False, "mensagem": "win32com não instalado (Linux/Mac ou sem Outlook)."}
    except Exception as e:
        return {"disponivel": False, "mensagem": erro_interno(e)}
