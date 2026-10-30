"""Esfera do órgão publicador (Município / Estado / União) — 30/10/2026.

Pedido do Luiz: nas abas do PNCP (Cruzamentos, Novidades, Prospecção,
Oportunidades) escolher ver só o que foi publicado por município, por estado,
pela União, ou combinações.

Nenhuma tabela do PNCP guardava a esfera. Ela vem do cadastro de órgãos do
próprio PNCP (`GET /api/pncp/v1/orgaos/{cnpj}` -> `esferaId`, conferido em
30/10/2026: SEPLAG-CE -> "E") e fica em `pncp_orgao_esfera`, UMA linha por
CNPJ — as tabelas de achados não mudam. A rotina diária completa só os CNPJs
que ainda não foram consultados; a primeira rodada cobre o acervo (~2.100
órgãos), as seguintes, só os órgãos novos do dia.

Códigos guardados: M (municipal), E (estadual — o Distrito Federal entra aqui,
decisão do Luiz), F (federal/União), '' (consultado e sem esfera). Na tela, o
'' e o órgão ainda não consultado aparecem como X = "Não identificado" —
NUNCA somem calados (regra do silêncio da fonte). Falha de rede ou recusa
(403/429) NÃO grava nada: o órgão continua pendente e volta na próxima rodada.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

logger = logging.getLogger(__name__)

URL_ORGAO = "https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}"
ESFERAS = ("M", "E", "F", "X")
_MAPA = {"M": "M", "E": "E", "D": "E", "F": "F", "U": "F"}

#: CNPJ do órgão PUBLICADOR em cada tabela de achados.
COLUNAS_CNPJ = {
    "pncp_prospeccao": "cnpj_orgao",
    "pncp_oportunidades": "cnpj_orgao",
    "pncp_cruzamentos": "substr(numero_controle, 1, 14)",
}

SQL_TABELA = """
CREATE TABLE IF NOT EXISTS pncp_orgao_esfera (
    cnpj          TEXT PRIMARY KEY,
    esfera        TEXT NOT NULL DEFAULT '',
    esfera_pncp   TEXT DEFAULT '',
    razao_social  TEXT DEFAULT '',
    consultado_em TEXT
)"""


def normalizar(valor) -> str:
    return _MAPA.get(str(valor or "").strip().upper(), "")


def garantir_tabela(conn) -> None:
    conn.execute(SQL_TABELA)


def _expr_esfera(coluna_cnpj: str) -> str:
    # Subconsulta pela chave primária: rápida e sem mexer no SELECT * de quem chama.
    return (f"COALESCE((SELECT e_.esfera FROM pncp_orgao_esfera e_ "
            f"WHERE e_.cnpj = {coluna_cnpj}), '')")


def ler_parametro(texto) -> list[str] | None:
    """'M,E' -> ['M','E']. None = sem filtro (vazio, inválido ou as quatro)."""
    if not texto:
        return None
    lista = [p.strip().upper() for p in str(texto).split(",") if p.strip()]
    lista = [p for p in dict.fromkeys(lista) if p in ESFERAS]
    if not lista or set(lista) == set(ESFERAS):
        return None
    return lista


def filtro_sql(coluna_cnpj: str, esferas) -> tuple[str, list]:
    """Fragmento de WHERE para as esferas pedidas. ('', []) = sem filtro."""
    if isinstance(esferas, str):
        esferas = ler_parametro(esferas)
    if not esferas or set(esferas) >= set(ESFERAS):
        return "", []
    valores = ["" if e == "X" else e for e in esferas]
    marcas = ",".join("?" * len(valores))
    return f"{_expr_esfera(coluna_cnpj)} IN ({marcas})", valores


def contar(conn, tabela: str, coluna_cnpj: str, clausula: str, params) -> dict:
    """Quantas linhas de cada esfera, com os MESMOS filtros da listagem (sem o
    de esfera) — o número ao lado de cada caixa nunca diverge da tabela."""
    garantir_tabela(conn)
    out = {e: 0 for e in ESFERAS}
    for esf, n in conn.execute(
            f"SELECT {_expr_esfera(coluna_cnpj)} AS esf, COUNT(*) FROM {tabela} "
            f"WHERE {clausula} GROUP BY esf", list(params)):
        out[esf if esf in ("M", "E", "F") else "X"] += int(n)
    return out


def esfera_de(db, cnpj: str):
    """Esfera gravada ('' = consultado sem esfera) ou None (nunca consultado)."""
    conn = db.get_connection()
    try:
        garantir_tabela(conn)
        r = conn.execute("SELECT esfera FROM pncp_orgao_esfera WHERE cnpj=?", (cnpj,)).fetchone()
        return r[0] if r else None
    finally:
        conn.close()


def pendentes(db) -> list[str]:
    """CNPJs publicadores presentes nos achados e ainda não consultados."""
    conn = db.get_connection()
    try:
        garantir_tabela(conn)
        existentes = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        partes = [f"SELECT {col} AS c FROM {t}" for t, col in COLUNAS_CNPJ.items()
                  if t in existentes]
        if not partes:
            return []
        sql = (f"SELECT DISTINCT c FROM ({' UNION '.join(partes)}) "
               f"WHERE length(c)=14 AND c GLOB '[0-9]*' "
               f"AND c NOT IN (SELECT cnpj FROM pncp_orgao_esfera) ORDER BY c")
        return [r[0] for r in conn.execute(sql)]
    finally:
        conn.close()


def _sessao_padrao():
    import requests
    s = requests.Session()
    s.headers.update({"Accept": "application/json",
                      "User-Agent": "GestaoAVista/1.0 (esfera do orgao)"})
    return s


def completar(db, sessao=None, limite: int | None = None, pausa: float = 0.25,
              parar=None, progresso=None) -> dict:
    """Consulta o cadastro do PNCP para os CNPJs pendentes e grava a esfera.

    200 -> grava a esfera (ou '' se o cadastro não trouxer); 404 -> grava ''
    (o PNCP não conhece o órgão). Rede/403/429/5xx -> PARA sem gravar aquele
    CNPJ: ele continua pendente (a próxima rodada tenta de novo)."""
    import requests
    fila = pendentes(db)
    if limite:
        fila = fila[:int(limite)]
    s = sessao or _sessao_padrao()
    res = {"pendentes": len(fila), "consultados": 0, "identificados": 0,
           "interrompido": False, "motivo": ""}
    lote = []

    def _gravar():
        if not lote:
            return
        conn = db.get_connection()
        try:
            garantir_tabela(conn)
            with conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO pncp_orgao_esfera "
                    "(cnpj, esfera, esfera_pncp, razao_social, consultado_em) "
                    "VALUES (?,?,?,?,?)", lote)
        finally:
            conn.close()
        lote.clear()

    for i, cnpj in enumerate(fila, 1):
        if parar and parar():
            res.update(interrompido=True, motivo="cancelado")
            break
        try:
            r = s.get(URL_ORGAO.format(cnpj=cnpj), timeout=20)
        except requests.RequestException as e:
            res.update(interrompido=True, motivo=f"rede: {e}"[:200])
            break
        if r.status_code == 200:
            try:
                j = r.json() or {}
            except ValueError:
                j = {}
            bruto = str(j.get("esferaId") or "")
            esf = normalizar(bruto)
            lote.append((cnpj, esf, bruto, str(j.get("razaoSocial") or "")[:200],
                         datetime.now().isoformat(timespec="seconds")))
            res["identificados"] += 1 if esf else 0
        elif r.status_code == 404:
            lote.append((cnpj, "", "", "", datetime.now().isoformat(timespec="seconds")))
        else:
            res.update(interrompido=True, motivo=f"HTTP {r.status_code}")
            break
        res["consultados"] += 1
        if len(lote) >= 50:
            _gravar()
        if progresso:
            progresso(i, len(fila))
        if pausa:
            time.sleep(pausa)
    _gravar()
    if res["interrompido"]:
        logger.warning("Esferas: parou em %s/%s (%s) — o resto fica para a próxima rodada.",
                       res["consultados"], len(fila), res["motivo"])
    else:
        logger.info("Esferas: %s órgãos consultados, %s com esfera.",
                    res["consultados"], res["identificados"])
    return res
