"""
Produtos prioritários — o catálogo do que a empresa trabalha.

Por que importa
---------------
A varredura de oportunidades precisa saber *o que procurar*. Tirar isso dos
contratos limita a busca ao que já vendemos, e é justamente o produto novo que
interessa prospectar. Esta lista resolve: das 648 moléculas do catálogo, 183
nunca foram fornecidas em lugar nenhum.

A planilha vem do LICITASYS com Status, Nome, Descrição, Laboratório, Princípio
Ativo, Marca e Apresentação. Guardamos tudo, mas quem dirige a busca é a
**molécula** — sem sal, porque o edital raramente repete a grafia da planilha.
"""
from __future__ import annotations

import logging

import pandas as pd

from .apresentacao import analisar as analisar_apresentacao
from .reme import molecula_base
from .pncp_service import _norm
from .razao_social import tirar_razao_social

logger = logging.getLogger("oncoprod.produtos")

#: Nomes aceitos para cada coluna — a planilha pode variar de origem.
_COLUNAS = {
    "status": ("STATUS",),
    "nome": ("NOME", "PRODUTO"),
    "descricao": ("DESCRICAO", "DESCRIÇÃO"),
    "laboratorio": ("LABORATORIO", "LABORATÓRIO", "FABRICANTE"),
    "principio_ativo": ("PRINCIPIO ATIVO", "PRINCÍPIO ATIVO", "PRINCIPIO_ATIVO"),
    "marca": ("MARCA",),
    "apresentacao": ("APRESENTACAO", "APRESENTAÇÃO"),
}

_COLS_BD = ["status", "nome", "descricao", "laboratorio", "principio_ativo",
            "molecula", "marca", "apresentacao", "dose_mg", "forma", "monitorar"]


def _mapear(df: pd.DataFrame) -> dict:
    """Liga os nomes reais da planilha aos nossos, sem depender de acento."""
    reais = {_norm(c): c for c in df.columns}
    saida = {}
    for chave, aceitos in _COLUNAS.items():
        for a in aceitos:
            if _norm(a) in reais:
                saida[chave] = reais[_norm(a)]
                break
    return saida


def importar(db, caminho: str, apenas_ativos: bool = False,
             monitorar_inativos: bool = False) -> dict:
    """Importa a lista de produtos, substituindo a anterior.

    `monitorar_inativos=False` deixa os itens inativos gravados mas fora da
    varredura: eles contam história, não prospecção.
    """
    try:
        df = pd.read_excel(caminho)
    except Exception as e:
        return {"ok": False, "erro": f"Não foi possível ler a planilha: {e}", "itens": 0}

    mapa = _mapear(df)
    if "principio_ativo" not in mapa:
        return {"ok": False, "itens": 0,
                "erro": "Coluna 'PRINCIPIO ATIVO' não encontrada na planilha."}

    linhas = []
    for r in df.to_dict(orient="records"):
        pa = str(r.get(mapa["principio_ativo"], "") or "").strip()
        if not pa:
            continue
        # 09/11/2026: a planilha do LICITASYS trouxe o laboratório colado no
        # princípio ativo ("GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE
        # MOMELOTINIBE MONOIDRATADO", produto OJJAARA). Cada palavra virava
        # termo de busca na aba Mercado — nasceu a "molécula" BRASIL.
        lab_planilha = str(r.get(mapa.get("laboratorio", ""), "") or "").strip()
        pa = tirar_razao_social(pa, lab_planilha)
        status = str(r.get(mapa.get("status", ""), "") or "Ativo").strip() or "Ativo"
        if apenas_ativos and _norm(status) != "ATIVO":
            continue
        apresentacao = str(r.get(mapa.get("apresentacao", ""), "") or "").strip()
        apres = analisar_apresentacao(apresentacao)
        ativo = _norm(status) == "ATIVO"
        linhas.append({
            "status": status,
            "nome": str(r.get(mapa.get("nome", ""), "") or "").strip()[:300],
            "descricao": str(r.get(mapa.get("descricao", ""), "") or "").strip()[:300],
            "laboratorio": str(r.get(mapa.get("laboratorio", ""), "") or "").strip()[:150],
            "principio_ativo": _norm(pa),
            "molecula": molecula_base(pa),
            "marca": str(r.get(mapa.get("marca", ""), "") or "").strip()[:150],
            "apresentacao": apresentacao[:300],
            "dose_mg": apres.dose_mg,
            "forma": apres.forma,
            "monitorar": 1 if (ativo or monitorar_inativos) else 0,
        })

    if not linhas:
        return {"ok": False, "itens": 0, "erro": "Nenhuma linha válida na planilha."}

    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM produtos_prioritarios")
        cur.executemany(
            f"INSERT OR REPLACE INTO produtos_prioritarios ({', '.join(_COLS_BD)}) "
            f"VALUES ({', '.join('?' * len(_COLS_BD))})",
            [[l[c] for c in _COLS_BD] for l in linhas])
        conn.commit()
    finally:
        conn.close()

    ativos = sum(1 for l in linhas if l["monitorar"])
    return {"ok": True, "itens": len(linhas),
            "moleculas": len({l["molecula"] for l in linhas}),
            "monitoradas": len({l["molecula"] for l in linhas if l["monitorar"]}),
            "ativos": ativos, "inativos": len(linhas) - ativos}


def carregar(db, status: str | None = None, termo: str | None = None,
             apenas_monitorados: bool = False, limite: int = 5000) -> pd.DataFrame:
    where, params = ["1=1"], []
    if status:
        where.append("UPPER(status) = ?")
        params.append(_norm(status))
    if termo:
        alvo = f"%{_norm(termo)}%"
        where.append("(UPPER(principio_ativo) LIKE ? OR UPPER(nome) LIKE ? "
                     "OR UPPER(marca) LIKE ? OR UPPER(laboratorio) LIKE ?)")
        params += [alvo] * 4
    if apenas_monitorados:
        where.append("monitorar = 1")
    params.append(int(limite))

    conn = db.get_connection()
    try:
        return pd.read_sql_query(
            f"SELECT * FROM produtos_prioritarios WHERE {' AND '.join(where)} "
            f"ORDER BY principio_ativo, apresentacao LIMIT ?", conn, params=params)
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()


def resumo(db) -> dict:
    """Cobertura do catálogo contra a carteira — onde está a oportunidade."""
    conn = db.get_connection()
    try:
        cur = conn.execute("""
            SELECT COUNT(*), COUNT(DISTINCT molecula),
                   SUM(CASE WHEN monitorar=1 THEN 1 ELSE 0 END),
                   COUNT(DISTINCT laboratorio), COALESCE(MAX(importado_em),'')
            FROM produtos_prioritarios
        """)
        itens, moleculas, monitorados, labs, atualizado = cur.fetchone()
        if not itens:
            return {"itens": 0, "moleculas": 0, "monitoradas": 0,
                    "ja_fornecemos": 0, "nunca_fornecemos": 0}

        monitoradas = {r[0] for r in conn.execute(
            "SELECT DISTINCT molecula FROM produtos_prioritarios WHERE monitorar=1")}
        nossas = {r[0] for r in conn.execute(
            "SELECT DISTINCT principio_ativo FROM contratos "
            "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''")}
    except Exception as e:
        return {"erro": str(e), "itens": 0, "moleculas": 0}
    finally:
        conn.close()

    nossas_base = {molecula_base(p) for p in nossas}
    return {
        "itens": itens or 0,
        "moleculas": moleculas or 0,
        "monitoradas": len(monitoradas),
        "laboratorios": labs or 0,
        "ja_fornecemos": len(monitoradas & nossas_base),
        "nunca_fornecemos": len(monitoradas - nossas_base),
        "atualizado_em": atualizado or "",
    }


def alternar_monitoramento(db, molecula: str, monitorar: bool) -> int:
    conn = db.get_connection()
    try:
        cur = conn.execute(
            "UPDATE produtos_prioritarios SET monitorar=? WHERE molecula=?",
            (1 if monitorar else 0, _norm(molecula)))
        conn.commit()
        return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    finally:
        conn.close()
