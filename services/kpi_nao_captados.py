"""Processos KPI — fase 4: contratações do PNCP que NÃO entraram no checklist.

É a "principal informação" que o Luiz pediu: edital publicado no PNCP, com
molécula que já cotamos alguma vez, e sem checklist correspondente.

Universo (o radar do sistema, sem consulta ao vivo): contratações de
`pncp_prospeccao` (tipo Edital), `pncp_oportunidades` e `pncp_cruzamentos`
(tipo Edital), agrupadas por `numero_controle`, publicadas desde 2025.
Credenciamento, pré-qualificação e manifestação de interesse ficam fora — não
são disputa de preço.

Uma contratação CASA com um checklist quando, na mesma UF:
  1. o órgão é o mesmo — por CNPJ, raiz do CNPJ, vínculo aprovado em
     `orgao_vinculos`, UASG citada nas observações do checklist, ou ao menos
     duas palavras do nome em comum (quem publica nem sempre é quem compra —
     ver memória "cegueira do CNPJ publicador");
  2. a abertura do checklist está a até 7 dias do fim da proposta (ou, sem
     fim de proposta, entre 5 dias antes e 60 depois da publicação);
  3. ao menos uma molécula em comum (base sem sal — `molecula_norm.base_lista`).

Classes (as mesmas do estudo de 23/10/2026):
  captado              · casou com 1+2+3
  data_remarcada       · casou com janela de 60 dias (sessão adiada)
  edital_sem_o_item    · órgão e data casam, a molécula não — o edital foi
                         captado mas este item não
  nao_captado          · nada casou

O resultado fica em `kpi_nao_captados` (DERIVADA, refeita a cada recálculo).
A decisão do usuário ("já captado", "não é nosso") fica em
`kpi_nc_decisoes`, que NÃO é derivada e nunca é apagada pelo recálculo.
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
from services.um_por_vez import nova_trava, serializar
import logging
import re
import time
import unicodedata
from datetime import date, datetime

import numpy as np
import pandas as pd

from services import molecula_norm as MN

logger = logging.getLogger("oncoprod.kpi")

#: Versão da REGRA de cálculo. Mudou a regra → mude aqui: o próximo acesso
#: recalcula na hora, sem esperar o dia virar (em 26/10/2026 o de-para de
#: produtos entrou às 11:48 e os não captados do dia, feitos às 11:22, só
#: seriam refeitos no dia seguinte).
VERSAO_REGRA = "2026-11-25"   # _moleculas normaliza acento; princípio ativo sem molécula não sobrescreve
_META_VERSAO = "kpi_versao_nao_captados"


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

TABELA = "kpi_nao_captados"
DECISOES = ["ja_captado", "nao_e_nosso"]
MODALIDADES_FORA = ("CREDENCIAMENTO", "PRE-QUALIFICACAO", "PRE QUALIFICACAO", "MANIFESTACAO DE INTERESSE")

#: Raízes de CNPJ que vários órgãos compartilham (governos estaduais etc.).
#: Raiz igual não basta para dizer que é o mesmo órgão; só vale na mesma UF.
RAIZES_GENERICAS = {"15126437", "00394429", "00394502", "00394544", "92787118"}

_STOP = set("DE DA DO DAS DOS E SECR SECRETARIA ESTADO EST ESTDE MUNICIPIO MUNIC PREFEITURA "
            "MUNICIPAL SAUDE FUNDO HOSP HOSPITAL GERAL NACIONAL FEDERAL REGIONAL CENTRO COMANDO "
            "UNIVERSIDADE INSTITUTO FUNDACAO EMPRESA BRASILEIRA SERV SERVICOS".split())

JANELA = 7
JANELA_REMARCADA = 60


def _dig(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _ascii(s) -> str:
    return unicodedata.normalize("NFKD", str(s or "").upper()).encode("ascii", "ignore").decode()


def _tokens(s) -> frozenset:
    return frozenset(t for t in re.findall(r"[A-Z]{3,}", _ascii(s)) if t not in _STOP)


def _moleculas(texto) -> frozenset:
    """Bases da molécula ("A|B" → {A, B}).

    CORRIGIDO em 25/11/2026: o texto ia CRU para `base_lista`, que espera
    maiúsculas sem acento (`MN.norm`). Acento cortava a palavra — "TIOTRÓPIO,
    BROM DE" virava vazio (92 itens de Spiriva sem molécula), "ACETILCISTEÍNA"
    virava "ACETILCISTE" — e minúscula ("Adalimumabe") sumia. Medido: 303 dos
    469 itens do checklist sem molécula eram isso.
    """
    out = set()
    for parte in str(texto or "").split("|"):
        b = " ".join(MN.base_lista(MN.norm(parte)))
        if b:
            out.add(b)
    return frozenset(out)


def _orgao_casa(cnpj_k, cnpj_e, uasg_e, uasg_obs, tk, te, vinculos) -> str:
    a, b = _dig(cnpj_k), _dig(cnpj_e)
    if a and a == b:
        return "cnpj"
    if a and b and a[:8] == b[:8]:
        return "raiz" if a[:8] not in RAIZES_GENERICAS else "raiz_generica_mesma_uf"
    if (a, _dig(uasg_e)) in vinculos or (a, b) in vinculos:
        return "vinculo"
    if uasg_obs and str(uasg_obs).lstrip("0") == str(uasg_e or "").lstrip("0"):
        return "uasg"
    if len(tk & te) >= 2:
        return "nome"
    return ""


# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabelas(db) -> None:
    conn = db.get_connection()
    try:
        # DERIVADA: coluna nova (uasg, 26/10/2026) → recria; o recálculo enche de novo.
        tem = {r[1] for r in conn.execute(f"PRAGMA main.table_info({TABELA})")}
        if tem and "uasg" not in tem:
            conn.execute(f"DROP TABLE main.{TABELA}")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABELA} (
            numero_controle TEXT PRIMARY KEY, uf TEXT, cnpj_orgao TEXT, uasg TEXT, orgao TEXT, unidade TEXT,
            modalidade TEXT, titulo TEXT, link TEXT, data_publicacao TEXT, encerramento TEXT,
            moleculas TEXT,              -- moléculas da contratação que já cotamos
            classe TEXT, codigo_checklist TEXT, casou_por TEXT,
            orgao_no_checklist INTEGER,  -- já cotamos algo deste órgão (qualquer data)
            aberto INTEGER, calculado_em TEXT)""")
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABELA}_classe ON {TABELA}(classe, uf)")
        conn.execute("""CREATE TABLE IF NOT EXISTS kpi_nc_decisoes (
            numero_controle TEXT PRIMARY KEY, decisao TEXT NOT NULL, obs TEXT,
            usuario TEXT, em TEXT)""")
        conn.commit()
    finally:
        conn.close()


def _ler(db, desde: str):
    conn = db.get_connection()
    try:
        def q(sql, params=()):
            try:
                return pd.read_sql_query(sql, conn, params=params)
            except Exception:  # tabela ausente (banco novo / testes)
                return pd.DataFrame()
        pncp = pd.concat([
            q("""SELECT numero_controle nc, principio_ativo pa, titulo, cnpj_orgao, orgao, unidade, uasg, uf,
                        modalidade, data_publicacao pub, encerramento_proposta enc, link
                 FROM pncp_prospeccao WHERE tipo='Edital' AND data_publicacao >= ?""", (desde,)),
            q("""SELECT numero_controle nc, principio_ativo pa, titulo, cnpj_orgao, orgao, unidade, uasg, uf,
                        modalidade, data_publicacao pub, encerramento_proposta enc, link
                 FROM pncp_oportunidades WHERE data_publicacao >= ?""", (desde,)),
            q("""SELECT numero_controle nc, principio_ativo pa, '' titulo, cnpj_orgao, orgao_pncp orgao,
                        unidade, uasg, uf_pncp uf, modalidade, data_publicacao pub,
                        encerramento_proposta enc, link
                 FROM pncp_cruzamentos WHERE tipo='Edital' AND data_publicacao >= ?""", (desde,)),
        ], ignore_index=True)
        cl = q("""SELECT codigo, uf, cnpj_dig, cliente, data_abertura, observacoes_internas, id_item_norm, produto
                  FROM kpi_checklist WHERE ativo = 1""")
        # item → princípio ativo: proposta (o mesmo código de item) e contratos
        # Ordem = prioridade crescente (calcular usa keep="last"): de-para
        # (entra na frente, logo abaixo) < contratos < proposta.
        mapa = pd.concat([
            q("SELECT item i, principio_ativo pa FROM contratos WHERE principio_ativo IS NOT NULL"),
            q("SELECT id_item_norm i, principio_ativo pa FROM kpi_proposta WHERE principio_ativo IS NOT NULL"),
        ], ignore_index=True)
        vin = q("""SELECT cnpj_alvo, valor, ancora_cnpj FROM orgao_vinculos
                   WHERE status='aprovado' AND ativo=1""")
    finally:
        conn.close()
    # De-para produto comercial → molécula (services/kpi_produtos.py): completa
    # os itens que nem a proposta nem os contratos resolvem pelo código.
    try:
        from services import kpi_produtos as KP
        KP.calcular(db)
        extra = KP.mapa(db)
        if extra:
            mapa = pd.concat([pd.DataFrame({"i": list(extra), "pa": list(extra.values())}), mapa],
                             ignore_index=True)
            cl = cl.copy()
            cl["id_item_norm"] = [KP.chave_item(i, p) if KP.chave_item(i, p) in extra else i
                                  for i, p in zip(cl.id_item_norm, cl.get("produto", [None] * len(cl)))]
    except Exception:  # noqa: BLE001 — de-para fora do ar não derruba o cruzamento
        logger.exception("KPI: de-para de produtos indisponível; seguindo sem ele.")
    return pncp, cl, mapa, vin


def calcular(pncp, cl, mapa, vin, hoje: str | None = None) -> pd.DataFrame:
    hoje = hoje or date.today().isoformat()
    vazio = pd.DataFrame(columns=["numero_controle"])
    if pncp.empty or cl.empty:
        return vazio
    vinculos = set()
    if not vin.empty:
        vinculos = ({(_dig(a), _dig(b)) for a, b in zip(vin.cnpj_alvo, vin.valor)} |
                    {(_dig(a), _dig(b)) for a, b in zip(vin.cnpj_alvo, vin.ancora_cnpj)})

    # ── checklist no nível do edital ──
    mapa = mapa.dropna().copy()
    # 25/11/2026: princípio ativo que não vira molécula ("1", "MAT MED", "kit")
    # não pode sobrescrever o bom — o OZURDEX (item 3725) é DEXAMETASONA no
    # contrato e "1" numa linha da proposta, que vencia (keep="last").
    mapa = mapa[mapa.pa.map(lambda p: bool(_moleculas(p)))]
    mapa["i"] = mapa.i.astype(str).str.strip().map(lambda s: s if s.startswith("N:") else s.lstrip("0"))
    pa_do_item = mapa.drop_duplicates("i", keep="last").set_index("i").pa.to_dict()
    cl = cl.copy()
    cl["pa"] = cl.id_item_norm.astype(str).map(lambda s: s if s.startswith("N:") else s.lstrip("0")).map(pa_do_item)
    K = cl.groupby("codigo").agg(uf=("uf", "first"), cnpj=("cnpj_dig", "first"), cli=("cliente", "first"),
                                 ab=("data_abertura", "first"), obs=("observacoes_internas", "first"),
                                 pas=("pa", lambda s: "|".join(sorted({x for x in s if isinstance(x, str)})))
                                 ).reset_index()
    K["ab"] = pd.to_datetime(K.ab, errors="coerce")
    K = K[K.ab.notna()]
    K["uasg_obs"] = K.obs.astype(str).str.extract(r"UASG[:\s]*([0-9]{5,6})", flags=re.I)[0]
    K["tk"] = K.cli.map(_tokens)
    K["mk"] = K.pas.map(_moleculas)
    portfolio = frozenset().union(*K.mk) if len(K) else frozenset()

    # ── PNCP no nível da contratação ──
    p = pncp.copy()
    p["mod_n"] = p.modalidade.map(_ascii)
    p = p[~p.mod_n.str.contains("|".join(MODALIDADES_FORA), regex=True)]
    if p.empty:
        return vazio
    E = p.groupby("nc").agg(uf=("uf", "first"), cnpj=("cnpj_orgao", "first"), orgao=("orgao", "first"),
                            unidade=("unidade", "first"), uasg=("uasg", "first"),
                            titulo=("titulo", lambda s: next((x for x in s if x), "")),
                            mod=("modalidade", "first"), link=("link", lambda s: next((x for x in s if x), "")),
                            pub=("pub", "min"), enc=("enc", "max"),
                            pas=("pa", lambda s: "|".join(sorted({str(x) for x in s if x})))).reset_index()
    E["me"] = E.pas.map(_moleculas).map(lambda m: m & portfolio)
    E = E[E.me.map(len) > 0].copy()
    if E.empty:
        return vazio
    E["pub_d"] = pd.to_datetime(E.pub, errors="coerce")
    E["enc_d"] = pd.to_datetime(E.enc.replace("", None), errors="coerce")
    E["te"] = [_tokens(a) | _tokens(b) for a, b in zip(E.orgao, E.unidade)]

    # ── casamento, UF a UF, com a data filtrada em matriz antes do órgão ──
    classe = dict.fromkeys(E.nc, "nao_captado")
    melhor: dict[str, tuple] = {}
    ordem = {"captado": 0, "data_remarcada": 1, "edital_sem_o_item": 2}
    org_conhecido = {}
    for uf, eu in E.groupby("uf"):
        ku = K[K.uf == uf]
        if ku.empty:
            for nc in eu.nc:
                org_conhecido[nc] = False
            continue
        ab = ku.ab.values.astype("datetime64[D]")
        enc = eu.enc_d.values.astype("datetime64[D]")
        pub = eu.pub_d.values.astype("datetime64[D]")
        d_enc = (ab[None, :] - enc[:, None]).astype("timedelta64[D]").astype(float)
        d_pub = (ab[None, :] - pub[:, None]).astype("timedelta64[D]").astype(float)
        tem_enc = ~np.isnat(enc)[:, None]
        perto60 = np.where(tem_enc, np.abs(d_enc) <= JANELA_REMARCADA, (d_pub >= -5) & (d_pub <= 60))
        perto7 = np.where(tem_enc, np.abs(d_enc) <= JANELA, (d_pub >= -5) & (d_pub <= 60))
        ki = ku.reset_index(drop=True)
        ei = eu.reset_index(drop=True)
        # Colunas como listas: `iloc` linha a linha custava ~90 s no acervo inteiro.
        k_cnpj, k_uasg, k_tk, k_mk, k_cod = (list(ki.cnpj), list(ki.uasg_obs), list(ki.tk),
                                             list(ki.mk), [str(c) for c in ki.codigo])
        e_nc, e_cnpj, e_uasg, e_te, e_me = (list(ei.nc), list(ei.cnpj), list(ei.uasg),
                                            list(ei.te), list(ei.me))
        # "órgão já trabalhado" (qualquer data): conjuntos por UF em vez de pares
        cnpjs = {_dig(c) for c in k_cnpj if c}
        raizes = {c[:8] for c in cnpjs}
        uasgs = {str(u).lstrip("0") for u in k_uasg if isinstance(u, str) and u}
        alvos_vinc = {v for (a, v) in vinculos if a in cnpjs}
        nomes = {t for t in k_tk if len(t) >= 2}
        for nc, c, u, te in zip(e_nc, e_cnpj, e_uasg, e_te):
            d = _dig(c)
            org_conhecido[nc] = bool(
                d in cnpjs or (d and d[:8] in raizes) or d in alvos_vinc or _dig(u) in alvos_vinc
                or (u and str(u).lstrip("0") in uasgs) or any(len(t & te) >= 2 for t in nomes))
        cache_org: dict[tuple, str] = {}
        for i, j in zip(*np.nonzero(perto60)):
            ck = (i, k_cnpj[j], k_uasg[j], k_tk[j])
            via = cache_org.get(ck)
            if via is None:
                via = _orgao_casa(k_cnpj[j], e_cnpj[i], e_uasg[i], k_uasg[j], k_tk[j], e_te[i], vinculos)
                cache_org[ck] = via
            if not via:
                continue
            mol = bool(e_me[i] & k_mk[j])
            c = ("captado" if perto7[i, j] else "data_remarcada") if mol else (
                "edital_sem_o_item" if perto7[i, j] else None)
            if c is None:
                continue
            dist = abs(d_enc[i, j]) if not np.isnan(d_enc[i, j]) else abs(d_pub[i, j])
            nc = e_nc[i]
            atual = melhor.get(nc)
            cand = (ordem[c], dist, k_cod[j], via)
            if atual is None or cand < atual:
                melhor[nc] = cand
                classe[nc] = c
    agora = datetime.now().isoformat(timespec="seconds")
    out = pd.DataFrame({
        "numero_controle": E.nc, "uf": E.uf, "cnpj_orgao": E.cnpj, "uasg": E.uasg.map(lambda u: _dig(u) or None),
        "orgao": E.orgao, "unidade": E.unidade,
        "modalidade": E["mod"], "titulo": E.titulo, "link": E.link,
        "data_publicacao": E.pub_d.dt.strftime("%Y-%m-%d"),
        "encerramento": E.enc_d.dt.strftime("%Y-%m-%d"),
        "moleculas": E.me.map(lambda m: ", ".join(sorted(m))),
        "classe": E.nc.map(classe),
        "codigo_checklist": E.nc.map(lambda n: melhor[n][2] if n in melhor else None),
        "casou_por": E.nc.map(lambda n: melhor[n][3] if n in melhor else None),
        "orgao_no_checklist": E.nc.map(lambda n: int(org_conhecido.get(n, False))),
        "aberto": (E.enc_d.notna() & (E.enc_d >= pd.Timestamp(hoje))).astype(int),
        "calculado_em": agora,
    })
    return out.where(pd.notna(out), None)


@serializar(_TRAVA_RECALCULO)
def recalcular(db, desde: str = "2025-01-01") -> dict:
    t0 = time.time()
    garantir_tabelas(db)
    out = calcular(*_ler(db, desde))
    conn = db.get_connection()
    try:
        conn.execute(f"DELETE FROM {TABELA}")
        if not out.empty:
            cols = list(out.columns)
            conn.executemany(f"INSERT INTO {TABELA} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                             [tuple(None if (isinstance(v, float) and np.isnan(v)) else v for v in r)
                              for r in out.astype(object).itertuples(index=False, name=None)])
        conn.commit()
    finally:
        conn.close()
    cont = out.classe.value_counts().to_dict() if not out.empty else {}
    r = {"contratacoes": int(len(out)), "classes": cont, "segundos": round(time.time() - t0, 1)}
    logger.info("KPI não captados: %s", r)
    _gravar_versao(db)
    return r


def calculado_em(db) -> str | None:
    garantir_tabelas(db)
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


def decidir(db, numero_controle: str, decisao: str | None, usuario: str, obs: str | None = None) -> dict:
    """Marca 'ja_captado' / 'nao_e_nosso'; decisao=None desfaz."""
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        if decisao is None:
            conn.execute("DELETE FROM kpi_nc_decisoes WHERE numero_controle = ?", (numero_controle,))
        else:
            if decisao not in DECISOES:
                raise ValueError(f"Decisão inválida: use {DECISOES}.")
            conn.execute("""INSERT INTO kpi_nc_decisoes (numero_controle, decisao, obs, usuario, em)
                            VALUES (?,?,?,?,?) ON CONFLICT(numero_controle) DO UPDATE SET
                            decisao=excluded.decisao, obs=excluded.obs, usuario=excluded.usuario, em=excluded.em""",
                         (numero_controle, decisao, obs, usuario, datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    finally:
        conn.close()
    return {"numero_controle": numero_controle, "decisao": decisao}


def listar(db, ufs=None, somente_abertos=False, classe="nao_captado", incluir_decididos=False,
           limite: int = 500, filtrar=None) -> dict:
    """`filtrar(df, col_uf, col_cliente, col_reg)` vem do router (consultor, UF,
    cliente). Aqui o "cliente" é o órgão publicador do PNCP."""
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(f"""
            SELECT n.*, d.decisao, d.usuario AS decidido_por, d.em AS decidido_em
            FROM {TABELA} n LEFT JOIN kpi_nc_decisoes d USING (numero_controle)""", conn)
    finally:
        conn.close()
    if df.empty:
        return {"itens": [], "total": 0, "abertos": 0, "contagem": {}, "calculado_em": None}
    if ufs is not None:
        df = df[df.uf.astype(str).str.upper().isin({u.upper() for u in ufs})]
    if filtrar is not None:
        df = filtrar(df, "uf", "orgao", None, col_cnpj="cnpj_orgao", col_uasg="uasg", col_mol="moleculas")
    if df.empty:
        return {"itens": [], "total": 0, "abertos": 0, "contagem": {}, "decididos": 0, "calculado_em": None}
    contagem = df.classe.value_counts().to_dict()
    sel = df[df.classe == classe] if classe else df
    if not incluir_decididos:
        sel = sel[sel.decisao.isna()]
    abertos = int(sel.aberto.sum())
    if somente_abertos:
        sel = sel[sel.aberto == 1]
    sel = sel.sort_values(["aberto", "encerramento", "data_publicacao"], ascending=[False, True, False])
    # abertos: o que fecha primeiro em cima; encerrados: o mais recente em cima
    ab, fe = sel[sel.aberto == 1], sel[sel.aberto != 1].sort_values("data_publicacao", ascending=False)
    sel = pd.concat([ab, fe])
    total = len(sel)
    itens = sel.head(limite).where(pd.notna(sel.head(limite)), None).to_dict(orient="records")
    return {"itens": itens, "total": total, "abertos": abertos, "contagem": contagem,
            "decididos": int(df.decisao.notna().sum()), "calculado_em": df.calculado_em.max()}
