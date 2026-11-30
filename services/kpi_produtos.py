"""Processos KPI — de-para produto comercial → molécula (26/10/2026).

O checklist traz o NOME COMERCIAL ("ENTYVIO 108MG…"). A molécula de cada item
vem do CÓDIGO do item: da proposta (Principio Ativo) e dos contratos. Medido
em 26/10/2026: 98,5% dos itens resolvem assim; 385 itens (166 produtos) não.
Sem molécula, o item não entra no cruzamento com o PNCP — 23 moléculas que
cotamos (aciclovir, carmustina, gefitinibe…) ficavam FORA do universo dos não
captados: 511 contratações no radar, 53 no NE.

Este módulo completa a molécula desses produtos, nesta ordem de confiança:
  manual          · alguém disse (tela Processos KPI → Não captados). Vence sempre.
  catalogo        · a marca (1ª palavra do nome) está em `produtos_prioritarios`
                    com UMA molécula só. Conferidas uma a uma em 26/10: 94 de 94 certas.
  nome_generico   · o próprio nome traz uma molécula conhecida ("CL VANCOMICINA
                    500MG", "ABIRATERONA 250MG"). Só quando há UM candidato.
  (pendente)      · nada acima — aparece na lista para preencher.

`kpi_produto_molecula` guarda tudo; as linhas automáticas são refeitas a cada
cálculo, as manuais nunca são apagadas por ele.

Fora do escopo, por decisão do Luiz (26/10/2026, depois de medir): casar
contrato → venda por marca+dose (muda 3 itens de 974) e conferir a
apresentação no PNCP (6 de 284; 63% do PNCP sem descrição de item).
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
import logging
import re
import unicodedata
from datetime import datetime

import pandas as pd

logger = logging.getLogger("oncoprod.kpi")

TABELA = "kpi_produto_molecula"

#: Primeiras palavras que não são marca ("VAC INFLUENZA", "SOL INJ"…).
_NAO_MARCA = {"VAC", "SOL", "INJ", "COMP", "CAPS", "KIT", "CL", "CLOR", "SUC", "MET", "FR", "AMP"}


def _ascii(s) -> str:
    return unicodedata.normalize("NFKD", str(s or "").upper()).encode("ascii", "ignore").decode()


def _n(s) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", _ascii(s))).strip()


def _z(s) -> str:
    s = str(s if s is not None else "").strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s.lstrip("0")


def chave_item(id_item, produto) -> str:
    """Código do item quando existe; senão o nome normalizado."""
    z = _z(id_item)
    return z if z else f"N:{_n(produto)}"


def marca(produto) -> str:
    for w in _n(produto).split():
        if len(w) >= 3 and not w.isdigit() and w not in _NAO_MARCA:
            return w
    return ""


# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabela(db) -> None:
    conn = db.get_connection()
    try:
        conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABELA} (
            chave TEXT PRIMARY KEY,        -- código do item (sem zeros) ou "N:<nome>"
            produto TEXT, principio_ativo TEXT,
            origem TEXT,                   -- manual | catalogo | nome_generico
            usuario TEXT, em TEXT, itens INTEGER)""")
        conn.commit()
    finally:
        conn.close()


def _q(conn, sql):
    try:
        return pd.read_sql_query(sql, conn)
    except Exception:  # noqa: BLE001 — tabela ausente em banco novo / testes
        return pd.DataFrame()


def _mapa_origem(conn) -> dict:
    """código do item → princípio ativo, da proposta e dos contratos."""
    # 25/11/2026: valor que não vira molécula ("1", "MAT MED") é ignorado — não
    # pode sobrescrever o bom (OZURDEX, item 3725: DEXAMETASONA no contrato e
    # "1" na proposta, que vencia; 46 itens sem molécula).
    from services.kpi_nao_captados import _moleculas
    m = {}
    ct = _q(conn, "SELECT item i, principio_ativo pa FROM contratos WHERE principio_ativo IS NOT NULL")
    pr = _q(conn, "SELECT id_item_norm i, principio_ativo pa FROM kpi_proposta WHERE principio_ativo IS NOT NULL")
    for df in (ct, pr):            # proposta por último: ela vence
        if not df.empty:
            m.update({_z(i): p for i, p in zip(df.i, df.pa) if _z(i) and str(p).strip() and _moleculas(p)})
    return m


def calcular(db) -> dict:
    """Refaz as sugestões automáticas para os itens do checklist sem molécula."""
    from services import kpi_nao_captados as NC   # _moleculas (mesma régua do cruzamento)
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        cl = _q(conn, """SELECT id_item_norm, produto, COUNT(*) n FROM kpi_checklist
                          WHERE ativo = 1 GROUP BY id_item_norm, produto""")
        if cl.empty:
            return {"sem_molecula": 0}
        origem = _mapa_origem(conn)
        cat = _q(conn, "SELECT nome, marca, principio_ativo FROM produtos_prioritarios")
        manuais = {r[0] for r in conn.execute(f"SELECT chave FROM {TABELA} WHERE origem='manual'")}

        # marca → moléculas no catálogo
        por_marca: dict[str, set] = {}
        if not cat.empty:
            for nome, mc, pa in cat.itertuples(index=False):
                m = marca(mc if str(mc or "").strip() else nome)
                if m and str(pa or "").strip():
                    por_marca.setdefault(m, set()).add(str(pa).strip())
        # moléculas conhecidas (base sem sal) → um princípio ativo de exemplo
        conhecidas: dict[str, str] = {}
        for pa in list(origem.values()) + ([p for p in cat.principio_ativo if p] if not cat.empty else []):
            for b in NC._moleculas(pa):
                if len(b) >= 5:
                    conhecidas.setdefault(b, pa)

        linhas, pend = [], 0
        agora = datetime.now().isoformat(timespec="seconds")
        for i, prod, n in cl.itertuples(index=False):
            if _z(i) and _z(i) in origem:
                continue                                  # já resolve pelo código
            ch = chave_item(i, prod)
            if ch in manuais:
                continue
            sug, como = None, None
            mm = por_marca.get(marca(prod), set())
            if len(mm) == 1:
                sug, como = next(iter(mm)), "catalogo"
            else:
                nome = f" {_n(prod)} "
                cands = {b for b in conhecidas if f" {b} " in nome}
                cands = {b for b in cands if not any(b != o and b in o for o in cands)}  # fica a mais longa
                if len(cands) == 1:
                    sug, como = conhecidas[next(iter(cands))], "nome_generico"
            if sug:
                linhas.append((ch, prod, sug, como, None, agora, int(n)))
            else:
                pend += 1
                linhas.append((ch, prod, None, "pendente", None, agora, int(n)))
        conn.execute(f"DELETE FROM {TABELA} WHERE origem <> 'manual'")
        conn.executemany(f"""INSERT OR REPLACE INTO {TABELA}
                             (chave, produto, principio_ativo, origem, usuario, em, itens) VALUES (?,?,?,?,?,?,?)""",
                         linhas)
        conn.commit()
    finally:
        conn.close()
    r = {"sem_molecula_pelo_codigo": len(linhas) + len(manuais), "pendentes": pend,
         "automaticos": len(linhas) - pend, "manuais": len(manuais)}
    logger.info("KPI produtos→molécula: %s", r)
    return r


def mapa(db) -> dict:
    """chave do item → princípio ativo (manual e automático; pendente fica de fora)."""
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        return {c: p for c, p in conn.execute(
            f"SELECT chave, principio_ativo FROM {TABELA} WHERE principio_ativo IS NOT NULL")}
    finally:
        conn.close()


def listar(db) -> dict:
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(f"SELECT * FROM {TABELA} ORDER BY itens DESC, produto", conn)
        conhecidas = sorted({p for (p,) in conn.execute(
            "SELECT DISTINCT principio_ativo FROM contratos WHERE principio_ativo IS NOT NULL")} |
            {p for (p,) in conn.execute(f"SELECT DISTINCT principio_ativo FROM {TABELA} WHERE principio_ativo IS NOT NULL")})
    except Exception:  # noqa: BLE001
        conhecidas = []
    finally:
        conn.close()
    df = df.where(pd.notna(df), None)
    reg = df.to_dict(orient="records")
    return {"pendentes": [r for r in reg if r["origem"] == "pendente"],
            "automaticos": [r for r in reg if r["origem"] in ("catalogo", "nome_generico")],
            "manuais": [r for r in reg if r["origem"] == "manual"],
            "moleculas_conhecidas": conhecidas[:5000]}


def salvar(db, chave: str, produto: str, principio_ativo: str | None, usuario: str) -> dict:
    """Grava (ou, com principio_ativo vazio, desfaz) o de-para MANUAL."""
    garantir_tabela(db)
    pa = (principio_ativo or "").strip().upper()
    conn = db.get_connection()
    try:
        if not pa:
            conn.execute(f"DELETE FROM {TABELA} WHERE chave=? AND origem='manual'", (chave,))
        else:
            ant = conn.execute(f"SELECT itens FROM {TABELA} WHERE chave=?", (chave,)).fetchone()
            conn.execute(f"""INSERT OR REPLACE INTO {TABELA}
                             (chave, produto, principio_ativo, origem, usuario, em, itens)
                             VALUES (?,?,?,'manual',?,?,?)""",
                         (chave, produto, pa, usuario, datetime.now().isoformat(timespec="seconds"),
                          ant[0] if ant else None))
        conn.commit()
    finally:
        conn.close()
    return {"chave": chave, "principio_ativo": pa or None}
