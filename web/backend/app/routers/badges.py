"""Etiquetas (contadores) do menu lateral.

Ideia: o menu já mostrava um número em "Contratos" (novidades do PNCP). Este
router estende a mesma ideia para as outras telas que têm "coisa nova desde a
última importação":

- Reservas   → quantas reservas NOVAS entraram na última importação;
- Auditoria  → quantos empenhos foram achados na última auditoria;
- Vendas     → quanto (R$) entrou de venda nova na última importação.

Três regras que valem para os três contadores:

1. TODOS respeitam o filtro de consultor. O escopo sai de `escopo_usuario`
   (o parâmetro `?consultor=` só é aceito de admin/supervisor — consultor
   sempre enxerga o próprio setor, igual ao resto do sistema).
2. Cada contador tem uma "referência" (`ref`) — a marca da importação/auditoria
   que o gerou. Quando o usuário abre a tela, a referência vista é gravada em
   app_meta (`badge_visto:<usuario>:<modulo>`) e o número zera até chegar uma
   importação nova. É o mesmo comportamento do sino do PNCP.
3. Falha de cálculo nunca derruba o menu: qualquer erro devolve zero para
   aquele módulo e o resto continua.
"""
import json
import logging
import threading
from datetime import datetime

import pandas as pd
from fastapi import APIRouter, Depends, Query

from app.deps import get_current_user, get_backend, escopo_usuario
from app.filtros import aplicar_filtro_consultor

router = APIRouter(prefix="/api/badges", tags=["badges"])
logger = logging.getLogger("oncoprod.badges")

MODULOS = ("reservas", "auditoria", "vendas")

# Marca gravada na primeira sincronização do snapshot de reservas. A base já
# existe há meses sem histórico de "quando cada reserva apareceu"; sem esta
# marca, a primeira execução acusaria as ~700 reservas atuais como "novas".
BASELINE = "__BASELINE__"

_snapshot_lock = threading.Lock()
_mapa_empenho_cache = {"ref": None, "mapa": None}
_mapa_empenho_lock = threading.Lock()


# ───────────────────────── helpers ─────────────────────────
def _chave_visto(username: str, modulo: str) -> str:
    return f"badge_visto:{username}:{modulo}"


def _vazio(ref=None) -> dict:
    return {"valor": 0, "texto": "", "titulo": "", "ref": ref}


def _fmt_moeda_curta(v: float) -> str:
    """R$ resumido para caber na etiqueta: 6034971 → '+6,0 mi'."""
    sinal = "+" if v >= 0 else "-"
    a = abs(float(v))
    if a >= 1_000_000:
        txt = f"{a / 1_000_000:.1f} mi".replace(".", ",")
    elif a >= 1_000:
        txt = f"{a / 1_000:.0f} mil"
    else:
        txt = f"{a:.0f}"
    return f"{sinal}{txt}"


def _fmt_moeda_cheia(v: float) -> str:
    return "R$ " + f"{float(v):,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")


def _fmt_ref(ref: str | None) -> str:
    """'2026-08-28T10:17' → '28/08 10:17' (para o texto do tooltip)."""
    if not ref:
        return ""
    try:
        return datetime.fromisoformat(str(ref)).strftime("%d/%m %H:%M")
    except Exception:
        return str(ref)


def _col(df: pd.DataFrame, *nomes) -> str | None:
    """Acha uma coluna pelo nome, ignorando caixa e espaços."""
    mapa = {str(c).strip().lower(): c for c in df.columns}
    for n in nomes:
        c = mapa.get(str(n).strip().lower())
        if c:
            return c
    return None


def _filtrar_escopo(df: pd.DataFrame, col_uf: str, col_cliente: str | None,
                    setor: str | None, ufs: list[str] | None) -> pd.DataFrame:
    """Aplica setor do token (UFs) + filtro de consultor, na mesma ordem das
    outras telas. Sem coluna de UF o resultado é VAZIO (fail-closed) sempre
    que houver algum escopo a aplicar."""
    if df is None or df.empty:
        return df
    if ufs is not None and len(ufs) == 0 and setor:
        # Fase 5 (09/12/2026): consultor SEM UF (ex.: ROBERTA) — só os clientes
        # dele. Fail-closed: sem coluna de cliente, ou sem cliente alocado, nada.
        from app.mapa import get_consultor_clientes
        from app.filtros import filtrar_so_clientes
        meus = list(get_consultor_clientes().get(str(setor).strip().upper(), []))
        if not col_cliente or col_cliente not in df.columns or not meus:
            return df.iloc[:0]
        return filtrar_so_clientes(df, meus, col_cliente)
    if ufs is not None:
        if not col_uf:
            return df.iloc[:0]
        df = df[df[col_uf].astype(str).str.upper().str.strip().isin(ufs)]
    if setor:
        df = aplicar_filtro_consultor(
            df, setor,
            col_uf=col_uf or "UF",
            col_cliente=col_cliente or "ORGAO",
        )
    return df


# ───────────────────── reservas: snapshot ─────────────────────
def _sincronizar_snapshot_reservas(backend, ref: str) -> None:
    """Mantém `reservas_snapshot`: uma linha por reserva já vista, com a
    referência da importação em que ela apareceu pela primeira vez.

    A tabela cache_reservas guarda a foto atual (uma linha por reserva, com a
    data da última vez que ela apareceu) — dela não dá para saber se uma
    reserva de hoje entrou hoje ou já vinha de semanas atrás. Por isso o
    histórico de "primeira aparição" é mantido aqui, à parte, e só é
    recalculado quando a marca de importação muda.

    Chave da reserva: PEDIDO DE VENDA + COD (produto). São os dois campos que
    não mudam ao longo da vida de uma reserva — empenho, status, datas e
    valores são preenchidos/corrigidos depois e criariam reservas "novas"
    fantasmas se entrassem na chave.
    """
    db = backend.contratos.db
    with _snapshot_lock:
        if str(db.get_meta("reservas_snapshot_ref") or "") == str(ref):
            return

        df = db.carregar_dataframe("cache_reservas")
        if df is None or df.empty:
            return

        c_pv = _col(df, "PEDIDO DE VENDA", "PEDIDO_DE_VENDA")
        c_cod = _col(df, "COD", "CODIGO")
        c_atual = _col(df, "RESERVA ATUAL", "RESERVA_ATUAL")
        c_uf = _col(df, "UF CONTRATO", "UF", "UF FATURAMENTO")
        c_cli = _col(df, "CLIENTE CONTRATO", "CLIENTE FATURAMENTO", "ORGAO", "ORGÃO")
        c_val = _col(df, "VALOR TOTAL", "VALOR_TOTAL", "VALOR")
        if not c_pv or not c_cod:
            logger.warning("snapshot de reservas: colunas de chave ausentes")
            return

        if c_atual:
            df = df[df[c_atual].astype(str).str.strip().str.upper() == "SIM"]
        if df.empty:
            return

        chaves = (df[c_pv].astype(str).str.strip().str.upper() + "|"
                  + df[c_cod].astype(str).str.strip().str.upper())
        atual = pd.DataFrame({
            "chave": chaves,
            "uf": (df[c_uf].astype(str).str.strip().str.upper() if c_uf else ""),
            "cliente": (df[c_cli].astype(str).str.strip() if c_cli else ""),
            "valor": (pd.to_numeric(df[c_val], errors="coerce").fillna(0.0) if c_val else 0.0),
        }).drop_duplicates(subset=["chave"])

        with db._conn_scope() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS reservas_snapshot (
                    chave        TEXT PRIMARY KEY,
                    primeira_ref TEXT,
                    ultima_ref   TEXT,
                    uf           TEXT,
                    cliente      TEXT,
                    valor        REAL
                )
            """)
            ja_tem = conn.execute("SELECT COUNT(*) FROM reservas_snapshot").fetchone()[0]
            # Primeira execução: grava tudo como linha de base (nada é "novo").
            ref_gravada = BASELINE if not ja_tem else str(ref)
            existentes = {r[0] for r in conn.execute("SELECT chave FROM reservas_snapshot")}

            novas = atual[~atual["chave"].isin(existentes)]
            if not novas.empty:
                conn.executemany(
                    "INSERT OR IGNORE INTO reservas_snapshot "
                    "(chave, primeira_ref, ultima_ref, uf, cliente, valor) "
                    "VALUES (?,?,?,?,?,?)",
                    [(r.chave, ref_gravada, str(ref), r.uf, r.cliente, float(r.valor))
                     for r in novas.itertuples()],
                )
            conn.executemany(
                "UPDATE reservas_snapshot SET ultima_ref=? WHERE chave=?",
                [(str(ref), c) for c in atual["chave"].tolist()],
            )
        db.set_meta("reservas_snapshot_ref", str(ref))


def _badge_reservas(backend, setor, ufs) -> dict:
    db = backend.contratos.db
    ref = db.get_meta("reservas_ultima_importacao")
    if not ref:
        return _vazio()
    _sincronizar_snapshot_reservas(backend, ref)

    try:
        with db._conn_scope() as conn:
            linhas = conn.execute(
                "SELECT uf, cliente, valor FROM reservas_snapshot WHERE primeira_ref=?",
                (str(ref),),
            ).fetchall()
    except Exception:
        return _vazio(ref)

    if not linhas:
        return _vazio(ref)

    df = pd.DataFrame(linhas, columns=["UF", "ORGAO", "VALOR"])
    df = _filtrar_escopo(df, "UF", "ORGAO", setor, ufs)
    total = len(df)
    if not total:
        return _vazio(ref)

    valor = float(pd.to_numeric(df["VALOR"], errors="coerce").fillna(0).sum())
    plural = "reservas novas" if total > 1 else "reserva nova"
    return {
        "valor": total,
        "texto": str(total) if total <= 99 else "99+",
        "titulo": f"{total} {plural} na importação de {_fmt_ref(ref)}"
                  + (f" — {_fmt_moeda_cheia(valor)}" if valor else ""),
        "ref": str(ref),
    }


# ───────────────────────── vendas ─────────────────────────
def _badge_vendas(backend, setor, ufs) -> dict:
    db = backend.contratos.db
    try:
        with db._conn_scope() as conn:
            row = conn.execute(
                "SELECT MAX(date(data_importacao)) FROM vendas"
            ).fetchone()
            dia = row[0] if row else None
            if not dia:
                return _vazio()
            df = pd.read_sql(
                "SELECT uf, cliente, valor_total FROM vendas "
                "WHERE date(data_importacao) = ?",
                conn, params=(dia,),
            )
    except Exception:
        logger.exception("badge de vendas")
        return _vazio()

    ref = str(db.get_meta("vendas_ultima_importacao") or dia)
    if df is None or df.empty:
        return _vazio(ref)

    df.columns = ["UF", "ORGAO", "VALOR"]
    df = _filtrar_escopo(df, "UF", "ORGAO", setor, ufs)
    if df.empty:
        return _vazio(ref)

    valor = float(pd.to_numeric(df["VALOR"], errors="coerce").fillna(0).sum())
    qtd = len(df)
    if valor <= 0:
        return _vazio(ref)

    return {
        "valor": round(valor, 2),
        "texto": _fmt_moeda_curta(valor),
        "titulo": f"{_fmt_moeda_cheia(valor)} em {qtd} venda(s) nova(s) "
                  f"na importação de {_fmt_ref(ref)}",
        "ref": ref,
    }


# ──────────────────────── auditoria ────────────────────────
def _mapa_empenho_cliente(backend) -> dict:
    """empenho normalizado → CLIENTE (vendas e reservas). Só para o consultor sem
    UF (Fase 5), que é identificado pelos clientes e não por UF. Sem cache próprio:
    é a leitura de duas colunas e só roda para esse perfil."""
    from services.utils import normalizar_empenho_ne_vectorized
    mapa: dict[str, str] = {}
    db = backend.contratos.db
    try:
        with db._conn_scope() as conn:
            v = pd.read_sql("SELECT DISTINCT empenho, cliente FROM vendas "
                            "WHERE empenho IS NOT NULL AND empenho <> ''", conn)
            r = pd.DataFrame()
            if conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                            "AND name='cache_reservas'").fetchone():
                r = pd.read_sql('SELECT DISTINCT "EMPENHO" AS empenho, '
                                '"CLIENTE CONTRATO" AS cliente FROM cache_reservas', conn)
        for base in (v, r):
            if base is None or base.empty:
                continue
            chaves = normalizar_empenho_ne_vectorized(base["empenho"])
            for k, c in zip(chaves, base["cliente"].astype(str).str.strip()):
                if k and c and c.upper() not in ("", "NAN", "NONE"):
                    mapa.setdefault(k, c)
    except Exception:
        logger.exception("mapa empenho→cliente")
    return mapa


def _mapa_empenho_uf(backend) -> dict:
    """empenho normalizado → UF, montado a partir de vendas e reservas.

    A auditoria devolve só o empenho, o remetente e o assunto do e-mail — não
    tem UF nem cliente. Para respeitar o filtro de consultor, a UF é
    descoberta aqui; o que não casar cai no fallback pelo domínio do
    remetente (ver `_uf_do_remetente`) e, se nem isso resolver, o achado só
    aparece para quem está com o filtro em TODOS.
    """
    db = backend.contratos.db
    ref = f"{db.get_meta('vendas_ultima_importacao')}|{db.get_meta('reservas_ultima_importacao')}"
    with _mapa_empenho_lock:
        if _mapa_empenho_cache["ref"] == ref and _mapa_empenho_cache["mapa"] is not None:
            return _mapa_empenho_cache["mapa"]

    from services.utils import normalizar_empenho_ne_vectorized

    mapa: dict[str, str] = {}
    try:
        with db._conn_scope() as conn:
            v = pd.read_sql(
                "SELECT DISTINCT empenho, uf FROM vendas "
                "WHERE empenho IS NOT NULL AND empenho <> ''", conn)
            r = pd.DataFrame()
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='cache_reservas'")
            if cur.fetchone():
                r = pd.read_sql(
                    'SELECT DISTINCT "EMPENHO" AS empenho, "UF CONTRATO" AS uf '
                    'FROM cache_reservas', conn)
        for base in (v, r):
            if base is None or base.empty:
                continue
            chaves = normalizar_empenho_ne_vectorized(base["empenho"])
            ufs = base["uf"].astype(str).str.strip().str.upper()
            for k, u in zip(chaves, ufs):
                if k and u and u not in ("", "NAN", "NONE"):
                    mapa.setdefault(k, u)
    except Exception:
        logger.exception("mapa empenho→UF")

    with _mapa_empenho_lock:
        _mapa_empenho_cache["ref"] = ref
        _mapa_empenho_cache["mapa"] = mapa
    return mapa


_UFS_BR = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
    "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO",
}


def _uf_do_remetente(email: str) -> str | None:
    """'cofin@saude.ce.gov.br' → 'CE'. Mesma heurística já usada dentro da
    auditoria para decidir se um empenho já existe (domínio de governo
    estadual segue <algo>.<uf>.gov.br)."""
    import re
    if not email:
        return None
    m = re.search(r"\.([a-z]{2})\.gov\.br", str(email).strip().lower())
    if m and m.group(1).upper() in _UFS_BR:
        return m.group(1).upper()
    return None


def auditoria_no_escopo(backend, df: pd.DataFrame, setor, ufs) -> tuple[pd.DataFrame, int]:
    """Achados da auditoria que o usuário pode ver + quantos ficaram sem UF.

    A auditoria só traz empenho, remetente e assunto — a UF de cada achado é
    descoberta pelo empenho (vendas/reservas) e, se não casar, pelo domínio do
    remetente. Extraída do contador em 04/12/2026 para a LISTA da tela
    (GET /api/auditoria/ultimo_resultado) usar exatamente o mesmo filtro: o
    contador já era filtrado por UF, a lista entregava as linhas de todas.
    """
    c_emp = _col(df, "EMPENHO ACHADO", "EMPENHO")
    c_rem = _col(df, "REMETENTE")

    from services.utils import normalizar_empenho_ne_vectorized
    mapa = _mapa_empenho_uf(backend)

    if c_emp is not None:
        chaves = normalizar_empenho_ne_vectorized(df[c_emp])
        uf_por_empenho = [mapa.get(k, "") for k in chaves]
    else:
        uf_por_empenho = ["" for _ in range(len(df))]

    uf_por_remetente = (
        [(_uf_do_remetente(e) or "") for e in df[c_rem]] if c_rem is not None
        else ["" for _ in range(len(df))]
    )
    df = df.copy()
    df["UF"] = [a or b for a, b in zip(uf_por_empenho, uf_por_remetente)]

    if ufs is not None and len(ufs) == 0 and setor:
        # Fase 5: consultor sem UF — o achado é dele se o empenho casa com uma
        # venda/reserva de cliente dele. Sem casar, não é atribuído (fail-closed).
        if c_emp is None:
            return df.iloc[:0], 0
        mc = _mapa_empenho_cliente(backend)
        df["ORGAO"] = [mc.get(k, "") for k in normalizar_empenho_ne_vectorized(df[c_emp])]
        return _filtrar_escopo(df[df["ORGAO"] != ""], "UF", "ORGAO", setor, ufs), 0
    sem_uf = int((df["UF"] == "").sum())
    if setor or ufs is not None:
        # Achado sem UF identificada não é atribuído a ninguém — não entra na
        # conta do consultor (na dúvida, o consultor não vê).
        df = _filtrar_escopo(df[df["UF"] != ""], "UF", None, setor, ufs)
        sem_uf = 0
    return df, sem_uf


def _badge_auditoria(backend, setor, ufs) -> dict:
    try:
        payload = backend.carregar_resultado_auditoria() or {}
    except Exception:
        logger.exception("badge de auditoria")
        return _vazio()

    dados = payload.get("dados") or []
    ref = str(payload.get("data_hora") or payload.get("data_auditoria") or "")
    if not dados or not ref:
        return _vazio(ref or None)

    df = pd.DataFrame(dados)
    if df.empty:
        return _vazio(ref)

    df, sem_uf = auditoria_no_escopo(backend, df, setor, ufs)

    total = len(df)
    if not total:
        return _vazio(ref)

    plural = "empenhos achados" if total > 1 else "empenho achado"
    titulo = f"{total} {plural} na auditoria de {ref}"
    if sem_uf:
        titulo += f" ({sem_uf} sem UF identificada)"
    return {
        "valor": total,
        "texto": str(total) if total <= 99 else "99+",
        "titulo": titulo,
        "ref": ref,
    }


# ───────────────────────── endpoints ─────────────────────────
@router.get("")
@router.get("/")
def listar_badges(
    consultor: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Números do menu lateral, já filtrados pelo escopo do usuário."""
    setor, ufs = escopo_usuario(current_user, consultor)
    username = str(current_user.get("username") or "")
    db = backend.contratos.db

    calculos = {
        "reservas": _badge_reservas,
        "auditoria": _badge_auditoria,
        "vendas": _badge_vendas,
    }

    saida = {}
    for modulo, fn in calculos.items():
        try:
            info = fn(backend, setor, ufs)
        except Exception:
            logger.exception("badge de %s", modulo)
            info = _vazio()
        # Já visto: zera até chegar importação/auditoria nova.
        ref = info.get("ref")
        if ref and str(db.get_meta(_chave_visto(username, modulo)) or "") == str(ref):
            info = _vazio(ref)
        saida[modulo] = info
    return saida


@router.post("/visto")
def marcar_visto(
    modulo: str = Query(..., description="reservas | auditoria | vendas"),
    consultor: str = Query(None),
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Marca a etiqueta como vista — chamado quando o usuário abre a tela."""
    if modulo not in MODULOS:
        return {"ok": False, "erro": "módulo desconhecido"}
    setor, ufs = escopo_usuario(current_user, consultor)
    username = str(current_user.get("username") or "")
    fn = {"reservas": _badge_reservas, "auditoria": _badge_auditoria,
          "vendas": _badge_vendas}[modulo]
    try:
        ref = fn(backend, setor, ufs).get("ref")
    except Exception:
        ref = None
    if ref:
        backend.contratos.db.set_meta(_chave_visto(username, modulo), str(ref))
    return {"ok": True, "ref": ref}
