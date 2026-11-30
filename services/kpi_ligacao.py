"""Processos KPI — fase 2: ligação interna checklist ↔ proposta ↔ contrato ↔ venda.

Cada item ATIVO do checklist (planilha KPI, aba "1 - BASE CL") ganha uma linha
em `kpi_vinculos` dizendo o que aconteceu com ele depois:

    checklist ──(codigo + seq)──────────────────────► proposta  (resultado: Ganho, Perdido…)
    checklist ──(CNPJ + processo + item, só dígitos,
                 item sem zeros à esquerda)──────────► contratos (qtd, faturado, saldo)
    contrato  ──(contrato só dígitos + UF + produto)─► vendas    (1ª NF, valor faturado)

Chaves medidas no estudo de 23/10/2026 (docs/KPI_PROCESSOS.md):
  · checklist → contrato pelo trio CNPJ+processo+item liga 92,2% dos itens
    ganhos até jun/26; o processo sozinho repete entre órgãos e o item sozinho
    repete entre processos — só o trio é identidade;
  · `contratos.faturado > 0` é o "vendeu": conferido contra a tabela de vendas,
    concordam em 95% dos itens de contrato desde mar/24.

`kpi_vinculos` é DERIVADA: refaz-se inteira a cada recálculo (depois de cada
carga do KPI, e sob demanda). A regra "silêncio da fonte não apaga" vale para as
tabelas de origem (`kpi_checklist`, `kpi_proposta`), não para este cache — aqui
uma linha sumir só significa que o item saiu do checklist ativo.
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
from services.um_por_vez import nova_trava, serializar
import logging
import re
import sqlite3
import time
import unicodedata
from datetime import date, datetime

import pandas as pd

logger = logging.getLogger("oncoprod.kpi")

#: Versão da REGRA de cálculo. Mudou a regra → mude aqui: o próximo acesso
#: recalcula na hora, sem esperar o dia virar (em 26/10/2026 o de-para de
#: produtos entrou às 11:48 e os não captados do dia, feitos às 11:22, só
#: seriam refeitos no dia seguinte).
VERSAO_REGRA = "2026-11-25"   # molécula do item: acento e valor lixo (kpi_nao_captados._moleculas)
# 2026-11-16: contrato só do mesmo ciclo (processo judicial recorrente)
# 2026-10-26b: coluna moleculas (filtro produto/molécula)
_META_VERSAO = "kpi_versao_ligacao"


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

TABELA = "kpi_vinculos"

COLUNAS = ["chave", "codigo", "seq", "modalidade", "grupo", "regional", "uf", "cliente",
           "status_checklist", "data_abertura", "valor_checklist", "cod_edital", "produto",
           "id_erp", "cnpj", "resultado", "chave_proposta",
           "tem_contrato", "contratos", "n_contratos", "processo_tem_contrato",
           "qtd_contratada", "qtd_faturada", "saldo", "vl_contratado", "vigencia_contrato",
           "vendeu", "valor_vendido", "primeira_nf", "dias_ate_1a_nf", "moleculas", "calculado_em"]

#: Status de item da proposta que contam como vitória.
GANHO = "Ganho"


def grupo_modalidade(m) -> str:
    """Mesmo agrupamento do estudo: 'DISPENSA – PRIVADO' entra em Dispensa."""
    s = str(m or "").upper()
    if "DISPENSA" in s:
        return "Dispensa"
    if "PREG" in s:
        return "Pregão"
    if "JUDICIAL" in s:
        return "Bloqueio judicial"
    if "ADES" in s:
        return "Adesão de ata"
    return "Outras"


#: Contrato assinado até 30 dias ANTES da abertura ainda é do mesmo ciclo
#: (datas da planilha e do contrato nem sempre batem; 10% dos pares têm −3 dias).
TOLERANCIA_CONTRATO_DIAS = 30


def _dig(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def _proc(s) -> str:
    """Processo só dígitos e sem zeros à esquerda — igual a `kpi_checklist.processo_dig`.

    '084.865/2024-52' e '84865/2024-52' são o mesmo processo; sem tirar os
    zeros dos DOIS lados a ligação caía de 92% para 64% (medido em 26/10/2026).
    """
    return _dig(s).lstrip("0")


def _item(s) -> str:
    s = str(s if s is not None else "").strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s.lstrip("0")


def _prod(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").upper()).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip()


# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabela(db) -> None:
    conn = db.get_connection()
    try:
        # Tabela DERIVADA: se o esquema mudou (coluna nova), recria — o próximo
        # recálculo a enche de novo. Nada de origem se perde.
        tem = {r[1] for r in conn.execute(f"PRAGMA main.table_info({TABELA})")}
        if tem and not set(COLUNAS) <= tem:
            conn.execute(f"DROP TABLE main.{TABELA}")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABELA} (
            chave TEXT PRIMARY KEY,          -- = kpi_checklist.chave
            codigo TEXT, seq TEXT,
            modalidade TEXT, grupo TEXT, regional TEXT, uf TEXT, cliente TEXT,
            status_checklist TEXT, data_abertura TEXT, valor_checklist REAL,
            cod_edital TEXT, produto TEXT, id_erp TEXT, cnpj TEXT,
            resultado TEXT,                  -- status_item da proposta (NULL = sem proposta)
            chave_proposta TEXT,
            tem_contrato INTEGER, contratos TEXT, n_contratos INTEGER,
            processo_tem_contrato INTEGER,
            qtd_contratada REAL, qtd_faturada REAL, saldo REAL, vl_contratado REAL,
            vigencia_contrato TEXT,          -- maior vigência entre os contratos do trio
            vendeu INTEGER,                  -- contratos.faturado > 0
            moleculas TEXT,                  -- base da molécula do item ("PEMBROLIZUMABE"), p/ filtro
            valor_vendido REAL, primeira_nf TEXT, dias_ate_1a_nf INTEGER,
            calculado_em TEXT)""")
        for c in ("grupo", "regional", "resultado", "data_abertura"):
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{TABELA}_{c} ON {TABELA}({c})")
        conn.commit()
    finally:
        conn.close()


def _ler_se_existe(conn, tabela: str, colunas: list[str]) -> pd.DataFrame:
    """Lê a tabela; se ela não existe (vale também para banco anexado), vazio."""
    try:
        cur = conn.execute(f"SELECT * FROM {tabela} LIMIT 0")
    except sqlite3.OperationalError:
        return pd.DataFrame(columns=colunas)
    tem = {d[0] for d in cur.description}
    sel = [c if c in tem else f"NULL AS {c}" for c in colunas]  # coluna ausente = vazia
    return pd.read_sql_query(f"SELECT {', '.join(sel)} FROM {tabela}", conn)


def _ler(db):
    conn = db.get_connection()
    try:
        cl = pd.read_sql_query("""
            SELECT chave, codigo, seq_norm AS seq, cnpj_dig, processo_dig, id_item_norm,
                   modalidade, regional, uf, cliente, status_checklist, data_abertura,
                   valor_total AS valor_checklist, cod_edital, produto, id_erp, cnpj, equipe
            FROM kpi_checklist WHERE ativo = 1""", conn)
        pr = pd.read_sql_query("""
            SELECT chave, checklist_origem, seq_norm, status_item
            FROM kpi_proposta WHERE ativo = 1 ORDER BY id""", conn)
        # Sem a tabela (banco novo, testes do módulo KPI) = nada ligado, não erro.
        ct = _ler_se_existe(conn, "contratos", [
            "contrato", "cnpj", "processo", "item", "uf_cliente", "descricao",
            "qtd_contratada", "faturado", "saldo", "vl_total", "vigencia", "data_contrato"])
        vd = _ler_se_existe(conn, "vendas", ["contrato", "uf", "produto", "data_emissao", "valor_total"])
    finally:
        conn.close()
    return cl, pr, ct, vd


def calcular(cl, pr, ct, vd, hoje: str | None = None) -> pd.DataFrame:
    """Função pura (DataFrames in, DataFrame out) — é o que os testes exercitam."""
    hoje = hoje or date.today().isoformat()
    x = cl.copy()

    # 1) resultado da sessão — 1ª linha da proposta para (checklist, sequência)
    pr = pr.copy()
    pr["k"] = list(zip(pr.checklist_origem.astype(str).str.strip(), pr.seq_norm.astype(str)))
    pr = pr.drop_duplicates("k")
    res = dict(zip(pr.k, pr.status_item))
    chp = dict(zip(pr.k, pr.chave))
    kk = list(zip(x.codigo.astype(str).str.strip(), x.seq.astype(str)))
    x["resultado"] = [res.get(k) for k in kk]
    x["chave_proposta"] = [chp.get(k) for k in kk]

    # 2) contratos pelo trio CNPJ + processo + item
    ct = ct.copy()
    for c in ("qtd_contratada", "faturado", "saldo", "vl_total"):
        ct[c] = pd.to_numeric(ct[c], errors="coerce").fillna(0.0)
    ct["k"] = list(zip(ct.cnpj.map(_dig), ct.processo.map(_proc), ct.item.map(_item)))
    ct["kp"] = list(zip(ct.cnpj.map(_dig), ct.processo.map(_proc)))

    # 3) vendas por contrato + UF + produto, agregadas por item de contrato
    vd = vd.copy()
    vd["valor_total"] = pd.to_numeric(vd.valor_total, errors="coerce").fillna(0.0)
    vd["kv"] = list(zip(vd.contrato.map(_dig), vd.uf.astype(str).str.upper(), vd["produto"].map(_prod)))
    v_ini = vd.groupby("kv").data_emissao.min().to_dict()
    v_val = vd.groupby("kv").valor_total.sum().to_dict()
    ct["kv"] = list(zip(ct.contrato.map(_dig), ct.uf_cliente.astype(str).str.upper(), ct.descricao.map(_prod)))
    ct["primeira_nf"] = pd.to_datetime(ct.kv.map(v_ini), errors="coerce")
    ct["valor_vendido"] = ct.kv.map(v_val).fillna(0.0)

    # 16/11/2026 (caso TASIGNA, checklist 36215): o trio CNPJ + processo + item
    # NÃO identifica uma compra quando o processo é judicial — a SES-PB usa o
    # mesmo nº do processo (0807338-66.2021.8.15.0000) em cada nova dispensa
    # para o paciente. O checklist de nov/2026 ligava no contrato de fev/2026
    # (ciclo anterior) e mostrava "vendeu" com nota de mar/2026. Medido:
    # 758 pares com contrato mais de 30 dias antes da abertura (dispensa 457,
    # ação judicial 171, prorrogações 122). Regra:
    #  - contrato só vale para checklist aberto até 30 dias depois dele
    #    (data do contrato >= abertura − 30 dias);
    #  - entre os checklists do mesmo trio, o contrato fica com o último aberto
    #    até a data dele (o ciclo dele); se nenhum, com o primeiro aberto depois
    #    — o ciclo anterior não herda o contrato do seguinte e vice-versa;
    #  - havendo checklist "Ganho" aberto até 90 dias antes do contrato, só eles concorrem;
    #  - processo vazio (dos dois lados) só liga com contrato até 180 dias
    #    depois da abertura — sem processo, só a data separa as compras;
    #  - PRORROGAÇÕES liga a qualquer contrato do trio (é o contrato que se prorroga).
    ct["_id"] = range(len(ct))
    x["k"] = list(zip(x.cnpj_dig.fillna("").map(_dig), x.processo_dig.fillna("").map(_proc), x.id_item_norm.fillna("").map(_item)))
    if "equipe" not in x.columns:
        x["equipe"] = None
    pares = x[["chave", "k", "data_abertura", "equipe", "resultado"]].merge(ct, on="k")
    if len(pares):
        ab = pd.to_datetime(pares.data_abertura, errors="coerce")
        dc = pd.to_datetime(pares.data_contrato, errors="coerce")
        prorr = pares.equipe.fillna("").astype(str).str.upper().str.startswith("PRORROG")
        sem_proc = pares.k.map(lambda k: not k[1])
        ok = dc.isna() | ab.isna() | (dc >= ab - pd.Timedelta(days=TOLERANCIA_CONTRATO_DIAS))
        ok &= ~sem_proc | dc.isna() | ab.isna() | (dc <= ab + pd.Timedelta(days=180))
        ok |= prorr & ~sem_proc
        pares = pares[ok].assign(_ab=ab[ok], _dc=dc[ok], _prorr=prorr[ok])
        ciclo = pares[~pares._prorr].copy()
        # contrato nasce de item ganho: havendo candidato "Ganho", só eles concorrem
        # (só os abertos até 90 dias antes do contrato: o ganho de um ciclo antigo
        # não puxa o contrato novo enquanto o checklist atual ainda está em sessão)
        ganho = ciclo.resultado.eq("Ganho") & (ciclo._dc.isna() | ciclo._ab.isna()
                                                | (ciclo._ab >= ciclo._dc - pd.Timedelta(days=90)))
        ciclo = ciclo[ganho | ~ganho.groupby(ciclo._id).transform("any")]
        antes = ciclo._ab.notna() & ciclo._dc.notna() & (ciclo._ab <= ciclo._dc)
        ultimo_antes = ciclo._ab.where(antes).groupby(ciclo._id).transform("max")
        primeiro_depois = ciclo._ab.where(~antes).groupby(ciclo._id).transform("min")
        alvo = ultimo_antes.fillna(primeiro_depois)
        fica = ciclo._ab.isna() | ciclo._dc.isna() | alvo.isna() | (ciclo._ab == alvo)
        pares = pd.concat([ciclo[fica], pares[pares._prorr]], ignore_index=True)
    g = pares.groupby("chave").agg(
        n_contratos=("contrato", "nunique"),
        contratos=("contrato", lambda s: " | ".join(sorted({str(v) for v in s if v})[:5])),
        qtd_contratada=("qtd_contratada", "sum"), qtd_faturada=("faturado", "sum"),
        saldo=("saldo", "sum"), vl_contratado=("vl_total", "sum"),
        valor_vendido=("valor_vendido", "sum"), primeira_nf=("primeira_nf", "min"),
        vigencia_contrato=("vigencia", lambda s: max((str(v)[:10] for v in s if v), default=None)))
    procs = {kp for kp in ct.kp if kp[1]}
    x = x.join(g, on="chave")
    x["tem_contrato"] = x.n_contratos.notna().astype(int)
    x["processo_tem_contrato"] = [int((_dig(a), _proc(b)) in procs) for a, b in zip(x.cnpj_dig.fillna(""), x.processo_dig.fillna(""))]
    for c in ("n_contratos", "qtd_contratada", "qtd_faturada", "saldo", "vl_contratado", "valor_vendido"):
        x[c] = x[c].fillna(0)
    x["n_contratos"] = x.n_contratos.astype(int)
    x["vendeu"] = (x.qtd_faturada > 0).astype(int)
    ab = pd.to_datetime(x.data_abertura, errors="coerce")
    nf = pd.to_datetime(x.primeira_nf, errors="coerce")
    x["dias_ate_1a_nf"] = (nf - ab).dt.days
    x["primeira_nf"] = nf.dt.strftime("%Y-%m-%d").where(nf.notna(), None)
    x["grupo"] = x.modalidade.map(grupo_modalidade)
    x["calculado_em"] = datetime.now().isoformat(timespec="seconds")
    for c in ("cod_edital", "produto", "id_erp", "cnpj"):
        if c not in x.columns:
            x[c] = None
    if "vigencia_contrato" not in x.columns:
        x["vigencia_contrato"] = None
    if "moleculas" not in x.columns:
        x["moleculas"] = None          # preenchida em recalcular (precisa do banco)
    out = x[COLUNAS].copy()
    out["dias_ate_1a_nf"] = out.dias_ate_1a_nf.astype("Int64")
    return out


def _moleculas_dos_itens(db) -> dict:
    """chave do item (código sem zeros ou "N:<nome>") → bases da molécula, "A, B"."""
    try:
        from services import kpi_nao_captados as NC
        from services import kpi_produtos as KP
        conn = db.get_connection()
        try:
            m = KP._mapa_origem(conn)
        finally:
            conn.close()
        m.update({k: v for k, v in KP.mapa(db).items() if k not in m})
        return {k: ", ".join(sorted(NC._moleculas(v))) or None for k, v in m.items()}
    except Exception:  # noqa: BLE001 — sem molécula o filtro só usa o nome
        logger.exception("KPI ligação: moléculas dos itens indisponíveis")
        return {}


@serializar(_TRAVA_RECALCULO)
def recalcular(db) -> dict:
    """Refaz `kpi_vinculos` e devolve o resumo de aceitação."""
    t0 = time.time()
    garantir_tabela(db)
    cl, pr, ct, vd = _ler(db)
    mol_item = _moleculas_dos_itens(db)
    if cl.empty:
        return {"status": "vazio", "mensagem": "Nenhum item ativo no checklist."}
    out = calcular(cl, pr, ct, vd)
    # Molécula do item (proposta > contratos > de-para), para o filtro
    # "Produto / molécula": o PNCP não tem marca, só molécula.
    from services import kpi_produtos as KP
    ids = dict(zip(cl.chave, zip(cl.id_item_norm, cl.get("produto", pd.Series([None] * len(cl))))))
    out["moleculas"] = [mol_item.get(KP.chave_item(*ids.get(ch, (None, None))))
                        or mol_item.get(str((ids.get(ch) or (None,))[0] or "").strip().lstrip("0")) for ch in out.chave]
    linhas = [tuple(None if pd.isna(v) else (int(v) if isinstance(v, (bool,)) else v)
                    for v in r) for r in out.astype(object).itertuples(index=False, name=None)]
    conn = db.get_connection()
    try:
        conn.execute(f"DELETE FROM {TABELA}")
        conn.executemany(
            f"INSERT INTO {TABELA} ({','.join(out.columns)}) VALUES ({','.join('?' * len(out.columns))})",
            linhas)
        conn.commit()
    finally:
        conn.close()
    r = resumo(out)
    r["segundos"] = round(time.time() - t0, 1)
    try:
        db.set_meta("kpi_vinculos_calculado_em", datetime.now().isoformat(timespec="minutes"))
    except Exception:
        pass
    logger.info("KPI ligação: %s itens, ganhos ligados %s%%, %ss",
                r["itens"], r["aceitacao"]["pct_ganhos_com_contrato"], r["segundos"])
    _gravar_versao(db)
    return r


# ── Leituras ────────────────────────────────────────────────────────────────

#: Corte da aceitação: item ganho com abertura até aqui já teve tempo de virar
#: contrato (o estudo usou jun/26 com a planilha de 22/10/2026).
CORTE_ACEITACAO = "2026-06-30"


def resumo(v: pd.DataFrame, corte: str = CORTE_ACEITACAO) -> dict:
    gan = v[(v.resultado == GANHO) & (v.data_abertura <= corte)]
    return {
        "itens": int(len(v)),
        "com_resultado": int(v.resultado.notna().sum()),
        "com_contrato": int(v.tem_contrato.sum()),
        "vendeu": int(v.vendeu.sum()),
        "aceitacao": {
            "corte": corte, "ganhos": int(len(gan)),
            "ganhos_com_contrato": int(gan.tem_contrato.sum()),
            "pct_ganhos_com_contrato": round(gan.tem_contrato.mean() * 100, 1) if len(gan) else None,
            "meta_pct": 92.0,
        },
    }


def _pct(a, b):
    return round(float(a) * 100.0 / float(b), 1) if b else None


def funil(v: pd.DataFrame, de: str = "2025-01-01", ate: str = "2026-07-31",
          grupo: str | None = None, por: str | None = "regional",
          ufs: list[str] | None = None, por_limite: int | None = None) -> dict:
    """Funil checklist → cotado → ganho → vendeu.

    "Cotado" = status do checklist 'Proposta'. Percentuais como no estudo:
    % checklist→venda, % cotado→venda, % ganho→venda (ganho entre os cotados).
    """
    p = v[(v.data_abertura >= de) & (v.data_abertura <= ate)]
    if ufs is not None:  # setor do usuário (None = vê tudo; lista vazia = nada)
        p = p[p.uf.astype(str).str.upper().isin({u.upper() for u in ufs})]
    if grupo:
        p = p[p.grupo == grupo]

    def linha(g):
        cot = g[g.status_checklist == "Proposta"]
        gan = cot[cot.resultado == GANHO]
        dias = g.loc[g.vendeu == 1, "dias_ate_1a_nf"].dropna()
        return {
            "checklist": int(len(g)), "cotados": int(len(cot)), "ganhos": int(len(gan)),
            "vendeu": int(g.vendeu.sum()),
            "pct_checklist_venda": _pct(g.vendeu.sum(), len(g)),
            "pct_cotado_venda": _pct(cot.vendeu.sum(), len(cot)),
            "pct_ganho_venda": _pct(gan.vendeu.sum(), len(gan)),
            "faturado": round(float(g.valor_vendido.sum()), 2),
            "dias_1a_nf_mediana": float(dias.median()) if len(dias) else None,
        }

    out = {"de": de, "ate": ate, "grupo": grupo, "total": linha(p)}
    if por:
        out["por"] = por
        out["linhas"] = sorted(({"chave": k, **linha(g)} for k, g in p.groupby(p[por].fillna("(vazio)"))),
                               key=lambda r: -r["checklist"])
        if por_limite and len(out["linhas"]) > por_limite:   # ex.: por cliente, milhares de linhas
            out["linhas_total"] = len(out["linhas"])
            out["linhas"] = out["linhas"][:por_limite]
    return out


def calculado_em(db) -> str | None:
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        r = conn.execute(f"SELECT MAX(calculado_em) FROM {TABELA}").fetchone()
        return r[0] if r else None
    finally:
        conn.close()


@serializar(_TRAVA_RECALCULO)
def recalcular_se_velho(db) -> dict | None:
    """Recalcula quando a tabela está vazia ou é de outro dia.

    Contratos e vendas entram por outras rotinas ao longo do dia; uma vez por
    dia basta para o funil (o recálculo leva ~2 s com o acervo de 26/10/2026)."""
    quando = calculado_em(db)
    if quando and quando[:10] == date.today().isoformat() and _versao_gravada(db) == VERSAO_REGRA:
        return None
    return recalcular(db)


def ler_vinculos(db) -> pd.DataFrame:
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        return pd.read_sql_query(f"SELECT * FROM {TABELA}", conn)
    finally:
        conn.close()
