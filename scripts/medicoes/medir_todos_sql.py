"""Mede o 'Todos os estados' em SQL puro contra o painel atual (pandas).

Cria um banco TEMPORÁRIO com volume equivalente a 11 UFs (as 4 UFs reais +
7 cópias rotuladas ES, SC, PE, RJ, PI, GO e BA), copia compras/pagamentos,
cria um índice composto em dp_compras e mede p50/p95 de:

- `consultas.painel(..., resumo_apenas=True)` — caminho atual;
- a consulta SQL de resumo por UF — candidata a substituir a tabela de 40 MB.

Não escreve no banco de produção. Uso:
    python scripts/medicoes/medir_todos_sql.py
"""
import argparse
import os
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

UFS_REAIS = ("CE", "MA", "MG", "PB")
UFS_NOVAS = ("ES", "SC", "PE", "RJ", "PI", "GO", "BA")
UFS = UFS_REAIS + UFS_NOVAS

COLS_COMPRAS = (
    "uf, fonte, chave, tipo, data, ano_mes, orgao, unidade, fornecedor_cnpj, fornecedor_raiz, "
    "fornecedor_nome, descricao, elemento, num_empenho, processo, situacao, valor, valor_pago, "
    "medicamento, moleculas, marca, rateio_json, rateio_base, rateio_estimado, coletado_em"
)
COLS_PAG = (
    "uf, chave, data, ano_mes, orgao, num_empenho, fornecedor_cnpj, fornecedor_raiz, "
    "fornecedor_nome, valor, coletado_em"
)

SQL_RESUMO = """
WITH base AS (
  SELECT uf, fornecedor_raiz,
         CASE WHEN tipo='anulacao' THEN -valor ELSE valor END AS v,
         CASE WHEN tipo='anulacao' THEN 0 ELSE COALESCE(valor_pago,0) END AS pago,
         CASE WHEN tipo!='anulacao' THEN 1 ELSE 0 END AS compra,
         CASE WHEN situacao='RESCINDIDO' THEN valor ELSE 0 END AS resc
  FROM dp_compras
  WHERE medicamento=1 AND ano_mes BETWEEN ? AND ?
), por_forn AS (
  SELECT uf, fornecedor_raiz, SUM(v) v, SUM(pago) pago, SUM(compra) compras, SUM(resc) resc
  FROM base GROUP BY uf, fornecedor_raiz
), ranking AS (
  SELECT uf, fornecedor_raiz, v, pago, compras, resc,
         ROW_NUMBER() OVER (PARTITION BY uf ORDER BY v DESC) pos
  FROM por_forn WHERE v > 0
)
SELECT uf,
       ROUND(SUM(v),2) mercado,
       ROUND(SUM(CASE WHEN fornecedor_raiz='04307650' THEN v ELSE 0 END),2) oncoprod,
       MAX(CASE WHEN fornecedor_raiz='04307650' THEN pos END) posicao,
       COUNT(*) fornecedores,
       SUM(compras) compras,
       ROUND(SUM(pago),2) pago,
       ROUND(SUM(resc),2) rescindido
FROM ranking GROUP BY uf ORDER BY uf
"""


def _preparar(origem: str, destino: str) -> dict:
    from services.dados_publicos import repositorio

    class DB:
        def get_connection(self):
            return sqlite3.connect(destino)

    repositorio.garantir_tabelas(DB())
    real = sqlite3.connect(f"file:{origem}?mode=ro", uri=True)
    mem = sqlite3.connect(destino)
    compras = real.execute(f"SELECT {COLS_COMPRAS} FROM dp_compras").fetchall()
    pags = real.execute(f"SELECT {COLS_PAG} FROM dp_pagamentos").fetchall()
    mem.executemany(
        f"INSERT INTO dp_compras ({COLS_COMPRAS}) VALUES ({','.join('?' * 25)})", compras)
    mem.executemany(
        f"INSERT INTO dp_pagamentos ({COLS_PAG}) VALUES ({','.join('?' * 11)})", pags)
    # 7 UFs sintéticas com o volume MÉDIO das 4 reais (11 UFs no total,
    # ~186 mil compras — não 8x o volume real).
    alvo = max(1, len(compras) // len(UFS_REAIS))
    alvo_pag = max(1, len(pags) // len(UFS_REAIS))
    for i, uf in enumerate(UFS_NOVAS):
        base = compras[(i % len(UFS_REAIS))::len(UFS_REAIS)][:alvo]
        mem.executemany(
            f"INSERT INTO dp_compras ({COLS_COMPRAS}) VALUES ({','.join('?' * 25)})",
            [tuple([uf, *r[1:2], f"SIM|{uf}|{r[2]}", *r[3:]]) for r in base])
        base_p = pags[(i % len(UFS_REAIS))::len(UFS_REAIS)][:alvo_pag]
        mem.executemany(
            f"INSERT INTO dp_pagamentos ({COLS_PAG}) VALUES ({','.join('?' * 11)})",
            [tuple([uf, f"SIM|{uf}|{r[1]}", *r[2:]]) for r in base_p])
    t0 = time.perf_counter()
    mem.execute("""CREATE INDEX IF NOT EXISTS idx_dp_compras_resumo
                   ON dp_compras(medicamento, ano_mes, uf, tipo, fornecedor_raiz,
                                 valor, valor_pago, situacao)""")
    mem.commit()
    idx_s = time.perf_counter() - t0
    n = mem.execute("SELECT COUNT(*) FROM dp_compras").fetchone()[0]
    mem.close()
    real.close()
    return {"compras": n, "pagamentos": len(pags) * 11 // 4, "indice_s": round(idx_s, 2),
            "tamanho_mb": round(os.path.getsize(destino) / 1024 / 1024, 1)}


def main(argv=None) -> int:
    from services.dados_publicos import consultas

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--voltas", type=int, default=20)
    a = ap.parse_args(argv)

    tmp = tempfile.mktemp(suffix=".db")
    try:
        print(f"preparando 11 UFs em {tmp}...")
        info = _preparar(a.db, tmp)
        print(info)

        class DB:
            def get_connection(self):
                return sqlite3.connect(tmp)

        db = DB()
        f = {"uf": list(UFS), "data_ini": "2025-01-01", "data_fim": "2026-12-31"}
        # caminho antigo: força o pandas mesmo no modo resumo_apenas
        original = consultas._pode_resumo_sql
        consultas._pode_resumo_sql = lambda _f: False
        consultas.painel(db, f, resumo_apenas=True)
        t_pandas = []
        for _ in range(max(1, a.voltas // 4)):
            t0 = time.perf_counter()
            consultas.painel(db, f, resumo_apenas=True)
            t_pandas.append(time.perf_counter() - t0)
        consultas._pode_resumo_sql = original

        # caminho novo: consultas.painel -> _resumo_sql
        consultas.painel(db, f, resumo_apenas=True)
        t_sql, res = [], []
        for _ in range(a.voltas):
            t0 = time.perf_counter()
            res = consultas.painel(db, f, resumo_apenas=True)
            t_sql.append(time.perf_counter() - t0)

        def p95(v):
            return sorted(v)[max(0, int(len(v) * 0.95) - 1)] * 1000

        print(f"painel pandas: p50={statistics.median(t_pandas)*1000:.0f}ms p95={p95(t_pandas):.0f}ms")
        print(f"SQL puro:      p50={statistics.median(t_sql)*1000:.0f}ms p95={p95(t_sql):.0f}ms")
        print(f"SQL: {len(res['resumo'])} UFs; exemplo {res['resumo'][0] if res['resumo'] else None}")
        print(f"rateio no SQL: {res.get('rateio')}")

        # filtro de molécula no modo Todos
        fm = {**f, "molecula": ["TOCILIZUMABE"]}
        consultas.painel(db, fm, resumo_apenas=True)
        t_sql_mol = []
        for _ in range(a.voltas):
            t0 = time.perf_counter()
            rm = consultas.painel(db, fm, resumo_apenas=True)
            t_sql_mol.append(time.perf_counter() - t0)
        consultas._pode_resumo_sql = lambda _f: False
        consultas.painel(db, fm, resumo_apenas=True)
        t_pd_mol = []
        for _ in range(max(1, a.voltas // 4)):
            t0 = time.perf_counter()
            consultas.painel(db, fm, resumo_apenas=True)
            t_pd_mol.append(time.perf_counter() - t0)
        consultas._pode_resumo_sql = original
        print(f"molécula SQL:  p50={statistics.median(t_sql_mol)*1000:.0f}ms "
              f"p95={p95(t_sql_mol):.0f}ms")
        print(f"molécula pandas: p50={statistics.median(t_pd_mol)*1000:.0f}ms "
              f"p95={p95(t_pd_mol):.0f}ms | rateio={rm.get('rateio')}")
        return 0
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
