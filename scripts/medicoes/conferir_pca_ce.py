"""Relatório do PCA do Ceará (somente leitura).

Este é o relatório da CLI com o SQL corrigido: `ORDER BY COUNT(*) DESC` no
lugar do alias `n`, que o SQLite não aceita dentro do GROUP BY.

Uso:
    python scripts/medicoes/conferir_pca_ce.py --db dados.db
"""
import argparse
import json
import sqlite3
import sys

CE = "07954480000179"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    a = ap.parse_args(argv)
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        planos = [dict(r) for r in con.execute(
            """SELECT ano, existe, completo, itens_lidos, quantidade_fonte,
                      itens_medicamento, valor_medicamento, atualizado_fonte, detalhe
               FROM dp_pca_planos WHERE cnpj=? ORDER BY ano""", (CE,))]
        unidades = [dict(r) for r in con.execute(
            """SELECT ano, COUNT(*) n, SUM(itens_lidos) itens,
                      SUM(CASE WHEN quantidade_fonte=1000 THEN 1 ELSE 0 END) cortes
               FROM dp_pca_unidades WHERE cnpj=? GROUP BY ano ORDER BY ano""", (CE,))]
        grupos = [dict(r) for r in con.execute(
            """SELECT ano, grupo, COUNT(*) n, ROUND(SUM(valor_total),2) valor
               FROM dp_pca_itens WHERE cnpj=? GROUP BY ano, grupo
               ORDER BY ano, COUNT(*) DESC""", (CE,))]
        ritux = [dict(r) for r in con.execute(
            """SELECT ano, sequencial, grupo, moleculas, COUNT(*) n
               FROM dp_pca_itens WHERE cnpj=? AND moleculas LIKE '%RITUXIMABE%'
               GROUP BY ano, sequencial, grupo, moleculas ORDER BY ano""", (CE,))]
        vazias = con.execute(
            "SELECT COUNT(*) FROM dp_pca_itens WHERE cnpj=? AND COALESCE(TRIM(descricao),'')=''",
            (CE,)).fetchone()[0]
        origem = con.execute(
            "SELECT COUNT(*) FROM dp_pca_itens WHERE cnpj=? AND motivo LIKE 'descricao_de_classificacao_superior%'",
            (CE,)).fetchone()[0]
    finally:
        con.close()
    out = {"planos": planos, "unidades": unidades, "grupos": grupos,
           "rituximabe": ritux, "descricao_vazia": vazias, "origem": origem}
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
