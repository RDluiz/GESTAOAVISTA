"""Amostra de itens excluídos como exame/serviço (Erro 1) para conferência.

Lê o `dados.db` em modo somente leitura, aplica o classificador único e grava
`amostra_excluidos_exame_100.csv` com `conferido_luiz` em branco.
"""
import argparse
import csv
import sqlite3
import sys
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

CAMPOS = ["cnpj", "ano", "sequencial", "numero_item", "uf", "orgao", "unidade",
          "descricao", "classificacao_cod", "classificacao_nome", "categoria",
          "quantidade", "unidade_fornecimento", "valor_total", "data_desejada",
          "regra_exame", "conferido_luiz"]


def main(argv=None) -> int:
    from services.dados_publicos.classificacao import exame_ou_servico, regra_exame

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--n", type=int, default=100)
    # ADICIONADO em 10/11/2026 (Tarefa C2): saída padrão em scripts/medicoes/amostras/
    ap.add_argument("--saida", default="scripts/medicoes/amostras/amostra_excluidos_exame_100.csv")
    a = ap.parse_args(argv)

    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    rows = []
    for r in con.execute(
            """SELECT cnpj, ano, sequencial, numero_item, uf, orgao, unidade, descricao,
                      classificacao_cod, classificacao_nome, categoria, quantidade,
                      unidade_fornecimento, valor_total, data_desejada
               FROM dp_pca_itens ORDER BY uf, cnpj, ano, sequencial, numero_item"""):
        if exame_ou_servico(r[7], r[10] or ""):
            rows.append(r)
    con.close()
    if not rows:
        print("nenhum item excluído como exame/serviço")
        return 0
    # amostra sistemática (cobre UF/plano sem carregar tudo)
    passo = max(1, len(rows) / a.n)
    amostra = [rows[min(len(rows) - 1, int(i * passo))] for i in range(min(a.n, len(rows)))]
    with open(a.saida, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CAMPOS)
        for r in amostra:
            w.writerow([*r, regra_exame(r[7], r[10] or ""), ""])
    print(f"excluídos: {len(rows)} | amostra: {len(amostra)} em {Path(a.saida).resolve()}")
    for r in amostra[:15]:
        print(f"  {r[4]} {r[1]} | {regra_exame(r[7], r[10] or ''):28s} | {r[7][:90]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
