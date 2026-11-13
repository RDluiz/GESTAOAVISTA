"""Processos KPI — fase 3: o que as abas do painel mostram.

Lê `kpi_vinculos` (fase 2) e as tabelas do sistema; não grava nada além das
decisões do usuário (`kpi_motivos`). Cada função recebe `ufs` (setor do usuário:
None = vê tudo, lista vazia = nada — o fail-closed de `get_user_ufs`) e, quando
faz sentido, `regional` (o rótulo da planilha, ex. "NE - LUIZ").

Regras de cada lista (medidas no estudo de 23/10/2026, docs/KPI_PROCESSOS.md):
  · DL ganha sem venda — item de dispensa GANHO, com contrato pelo trio
    CNPJ+processo+item, e quantidade faturada zero. Maiores valores primeiro.
  · Saldo a vencer — item de contrato vigente, assinado a partir de 2025, com
    saldo > 0 e vigência nos próximos N dias (padrão 90). Saldo em R$ =
    saldo × valor unitário. Menos dias primeiro.
  · Títulos vencidos — checklist recente de cliente com título vencido há mais
    de 30 dias em `inadimplencia` (ativo, não baixado). Liga pelo CÓDIGO do
    cliente no ERP (`kpi_checklist.id_erp` = `inadimplencia.cod`, 257 de 411
    devedores batem); o nome só entra quando o código não existe.
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
import logging
import re
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta

import pandas as pd

logger = logging.getLogger("oncoprod.kpi")

#: Motivos sugeridos para "DL ganha sem venda". "Outro" exige texto.
MOTIVOS = ["Cliente ainda não pediu", "Pedido em andamento", "Falta de estoque / produto",
           "Cliente bloqueado (inadimplência)", "Contrato cancelado ou suspenso",
           "Venda feita por outra via", "Outro"]

#: Dias de atraso a partir dos quais o título conta como vencido no aviso.
ATRASO_MINIMO = 30


def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "").upper()).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", s)).strip()


def _cod(s) -> str:
    return re.sub(r"\D", "", str(s or "")).lstrip("0")


def _filtra(df: pd.DataFrame, ufs, regional=None, col_uf="uf", col_reg="regional",
            filtrar=None, col_cliente="cliente", col_cnpj="cnpj", col_produto="produto") -> pd.DataFrame:
    """Setor (`ufs`), regional e, por fim, os filtros da tela (`filtrar`, montado
    no router: consultor, UF, cliente — ver routers/kpi.py::_filtro)."""
    if filtrar is not None:
        df = filtrar(df, col_uf, col_cliente, col_reg if col_reg in df.columns else None,
                     col_cnpj=col_cnpj if col_cnpj in df.columns else None,
                     col_produto=col_produto, col_mol="moleculas")
    if ufs is not None:
        df = df[df[col_uf].astype(str).str.upper().isin({u.upper() for u in ufs})]
    if regional and col_reg in df.columns:
        df = df[df[col_reg].astype(str).str.upper() == str(regional).upper()]
    return df


def _f(v):
    try:
        return None if v is None or pd.isna(v) else float(v)
    except (TypeError, ValueError):
        return None


# ── Motivos (decisão do usuário, não derivada) ─────────────────────────────

# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabelas(db) -> None:
    conn = db.get_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS kpi_motivos (
            chave TEXT PRIMARY KEY,      -- kpi_checklist.chave do item
            motivo TEXT NOT NULL, texto TEXT, usuario TEXT, em TEXT)""")
        conn.commit()
    finally:
        conn.close()


def registrar_motivo(db, chave: str, motivo: str, texto: str | None, usuario: str) -> dict:
    if motivo not in MOTIVOS:
        raise ValueError(f"Motivo inválido. Use um destes: {', '.join(MOTIVOS)}.")
    if motivo == "Outro" and not (texto or "").strip():
        raise ValueError('Para "Outro", descreva o motivo.')
    garantir_tabelas(db)
    em = datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        conn.execute("""INSERT INTO kpi_motivos (chave, motivo, texto, usuario, em) VALUES (?,?,?,?,?)
                        ON CONFLICT(chave) DO UPDATE SET motivo=excluded.motivo, texto=excluded.texto,
                        usuario=excluded.usuario, em=excluded.em""",
                     (chave, motivo, (texto or "").strip() or None, usuario, em))
        conn.commit()
    finally:
        conn.close()
    return {"chave": chave, "motivo": motivo, "texto": texto, "usuario": usuario, "em": em}


def apagar_motivo(db, chave: str) -> None:
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        conn.execute("DELETE FROM kpi_motivos WHERE chave = ?", (chave,))
        conn.commit()
    finally:
        conn.close()


def _motivos(db) -> dict:
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        return {r[0]: {"motivo": r[1], "texto": r[2], "usuario": r[3], "em": r[4]}
                for r in conn.execute("SELECT chave, motivo, texto, usuario, em FROM kpi_motivos")}
    finally:
        conn.close()


# ── DL ganha sem venda ─────────────────────────────────────────────────────

def dl_sem_venda(db, v: pd.DataFrame, ufs=None, regional=None, de="2025-01-01", ate=None,
                 hoje: str | None = None, filtrar=None) -> dict:
    hoje = hoje or date.today().isoformat()
    ate = ate or hoje
    p = v[(v.grupo == "Dispensa") & (v.resultado == "Ganho") & (v.tem_contrato == 1) & (v.vendeu == 0)
          & (v.data_abertura >= de) & (v.data_abertura <= ate)]
    p = _filtra(p, ufs, regional, filtrar=filtrar).sort_values("vl_contratado", ascending=False)
    mot = _motivos(db)
    itens = []
    for r in p.to_dict(orient="records"):
        vig = r.get("vigencia_contrato")
        itens.append({
            "chave": r["chave"], "cliente": r.get("cliente"), "uf": r.get("uf"),
            "regional": r.get("regional"), "edital": r.get("cod_edital"), "produto": r.get("produto"),
            "contrato": r.get("contratos"), "valor_contratado": _f(r.get("vl_contratado")),
            "saldo": _f(r.get("saldo")), "vigencia": vig,
            "vencido": bool(vig and vig < hoje), "data_abertura": r.get("data_abertura"),
            "motivo": mot.get(r["chave"]),
        })
    return {"itens": itens, "total": len(itens),
            "valor_total": round(sum(i["valor_contratado"] or 0 for i in itens), 2),
            "com_motivo": sum(1 for i in itens if i["motivo"]), "motivos": MOTIVOS}


# ── Saldo a vencer ─────────────────────────────────────────────────────────

def saldo_a_vencer(db, ufs=None, dias: int = 90, assinados_desde: str = "2025-01-01",
                   hoje: str | None = None, filtrar=None) -> dict:
    hoje = hoje or date.today().isoformat()
    limite = (date.fromisoformat(hoje) + timedelta(days=dias)).isoformat()
    conn = db.get_connection()
    try:
        df = pd.read_sql_query("""
            SELECT id, contrato, cnpj, orgao, uf_cliente AS uf, regional, descricao, principio_ativo, laboratorio,
                   modalidade, substr(vigencia,1,10) AS vigencia, substr(data_contrato,1,10) AS data_contrato,
                   qtd_contratada, faturado, saldo, valor_unt
            FROM contratos
            WHERE substr(vigencia,1,10) >= ? AND substr(vigencia,1,10) <= ?
              AND substr(data_contrato,1,10) >= ? AND COALESCE(saldo,0) > 0""",
            conn, params=(hoje, limite, assinados_desde))
    finally:
        conn.close()
    if filtrar is not None and not df.empty:   # molécula do contrato, para o filtro produto/molécula
        from services import kpi_nao_captados as NC
        df["moleculas"] = df.principio_ativo.map(lambda p: ", ".join(sorted(NC._moleculas(p))) or None)
    df = _filtra(df, ufs, filtrar=filtrar, col_cliente="orgao", col_reg="_sem_regional", col_produto="descricao")
    for c in ("qtd_contratada", "faturado", "saldo", "valor_unt"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0.0)
    df["saldo_rs"] = df.saldo * df.valor_unt
    df["dias"] = (pd.to_datetime(df.vigencia) - pd.Timestamp(hoje)).dt.days
    df["sem_nota"] = df.faturado <= 0
    df = df.sort_values(["dias", "saldo_rs"], ascending=[True, False])
    itens = [{"id": int(r["id"]), "contrato": r["contrato"], "orgao": r["orgao"], "uf": r["uf"],
              "produto": r["descricao"], "laboratorio": r["laboratorio"], "vigencia": r["vigencia"],
              "dias": int(r["dias"]), "qtd_contratada": r["qtd_contratada"], "faturado": r["faturado"],
              "saldo": r["saldo"], "saldo_rs": round(r["saldo_rs"], 2), "sem_nota": bool(r["sem_nota"])}
             for r in df.to_dict(orient="records")]
    return {"dias": dias, "itens": itens, "total": len(itens),
            "saldo_total": round(float(df.saldo_rs.sum()), 2),
            "saldo_sem_nota": round(float(df.loc[df.sem_nota, "saldo_rs"].sum()), 2),
            "por_faixa": {f"ate_{n}": round(float(df.loc[df.dias <= n, "saldo_rs"].sum()), 2)
                          for n in (30, 60, 90) if n <= dias}}


# ── Checklist de cliente com título vencido ────────────────────────────────

def titulos_vencidos(db, ufs=None, regional=None, desde: str | None = None,
                     hoje: str | None = None, filtrar=None) -> dict:
    """Checklists abertos desde `desde` (padrão: 1º dia de 3 meses atrás) de
    clientes com título vencido há mais de ATRASO_MINIMO dias."""
    hoje_d = date.fromisoformat(hoje) if hoje else date.today()
    if not desde:
        m = hoje_d.month - 3
        desde = date(hoje_d.year + (m <= 0) * -1, (m - 1) % 12 + 1, 1).isoformat()
    conn = db.get_connection()
    try:
        try:
            ina = pd.read_sql_query("""
                SELECT cod, cliente, uf, valor, dias_atraso FROM inadimplencia
                WHERE ativo = 1 AND COALESCE(baixado,0) <> 1 AND dias_atraso > ?""",
                conn, params=(ATRASO_MINIMO,))
        except (sqlite3.OperationalError, pd.errors.DatabaseError):
            ina = pd.DataFrame(columns=["cod", "cliente", "uf", "valor", "dias_atraso"])
        cl = pd.read_sql_query("""
            SELECT codigo, id_erp, cliente, cnpj_dig AS cnpj, uf, regional, MIN(data_abertura) AS data_abertura,
                   GROUP_CONCAT(DISTINCT status_checklist) AS status
            FROM kpi_checklist WHERE ativo = 1 AND data_abertura >= ?
            GROUP BY codigo""", conn, params=(desde,))
    finally:
        conn.close()
    cl = _filtra(cl, ufs, regional, filtrar=filtrar)
    if ina.empty or cl.empty:
        return {"desde": desde, "checklists": 0, "clientes": [], "valor_vencido": 0.0}
    ina["valor"] = pd.to_numeric(ina.valor, errors="coerce").fillna(0.0)
    ina["dias_atraso"] = pd.to_numeric(ina.dias_atraso, errors="coerce").fillna(0)
    ina["kc"] = ina.cod.map(_cod)
    ina["kn"] = list(zip(ina.cliente.map(_norm), ina.uf.astype(str).str.upper()))
    por_cod = ina[ina.kc != ""].groupby("kc").agg(valor=("valor", "sum"), dias=("dias_atraso", "max"),
                                                  titulos=("valor", "size"))
    por_nome = ina.groupby("kn").agg(valor=("valor", "sum"), dias=("dias_atraso", "max"),
                                     titulos=("valor", "size"))
    por_cod = por_cod.to_dict(orient="index")
    por_nome = por_nome.to_dict(orient="index")   # chave = (nome, UF); dict evita o .loc de tupla
    linhas = []
    for r in cl.to_dict(orient="records"):
        k = _cod(r.get("id_erp"))
        hit, via = (por_cod[k], "código") if k and k in por_cod else (None, None)
        if hit is None:
            kn = (_norm(r.get("cliente")), str(r.get("uf") or "").upper())
            if kn in por_nome:
                hit, via = por_nome[kn], "nome"
        if hit is not None:
            linhas.append({**r, "valor_vencido": float(hit["valor"]), "dias_atraso": int(hit["dias"]),
                           "titulos": int(hit["titulos"]), "ligado_por": via})
    if not linhas:
        return {"desde": desde, "checklists": 0, "clientes": [], "valor_vencido": 0.0}
    d = pd.DataFrame(linhas)
    g = (d.groupby(["cliente", "uf"])
          .agg(checklists=("codigo", "nunique"), valor_vencido=("valor_vencido", "first"),
               dias_atraso=("dias_atraso", "max"), titulos=("titulos", "first"),
               ligado_por=("ligado_por", "first"), ultimo=("data_abertura", "max"))
          .reset_index().sort_values(["checklists", "valor_vencido"], ascending=False))
    return {"desde": desde, "checklists": int(d.codigo.nunique()),
            "valor_vencido": round(float(g.valor_vencido.sum()), 2),
            "clientes": g.to_dict(orient="records")}
