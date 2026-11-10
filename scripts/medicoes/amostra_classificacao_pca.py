"""Amostras para conferência da classificação do item planejado (Ponto 7).

Grava dois CSVs com `conferido_luiz` em branco:
- `amostra_medicamento_200.csv`: 200 itens classificados como medicamento
  (com ou sem molécula), estratificados por UF;
- `amostra_excluidos_100.csv`: 100 itens classificados como não medicamento,
  estratificados por UF, com a regra/motivo que os excluiu.

Só lê o banco (modo somente leitura).

Uso:
    python scripts/medicoes/amostra_classificacao_pca.py --db dados.db --ano 2026
"""
import argparse
import csv
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

CAMPOS = ["cnpj", "ano", "sequencial", "numero_item", "uf", "orgao", "unidade",
          "descricao", "classificacao_cod", "classificacao_nome", "categoria",
          "codigo_item", "pdm_codigo", "pdm_nome", "identificado", "grupo", "regra",
          "motivo", "moleculas", "moleculas_extras", "valor_total", "data_desejada",
          "conferido_luiz"]


def _amostra(rows, n):
    """Sistemática, mas sem repetir linha (cobre UF/plano)."""
    if not rows:
        return []
    if len(rows) <= n:
        return rows
    passo = len(rows) / n
    return [rows[min(len(rows) - 1, int(i * passo))] for i in range(n)]


def _estratificada(con, where, n, min_por_uf=10):
    rows = con.execute(
        f"""SELECT cnpj, ano, sequencial, numero_item, uf, orgao, unidade, descricao,
                   classificacao_cod, classificacao_nome, categoria, codigo_item,
                   pdm_codigo, pdm_nome, identificado, grupo, regra, motivo, moleculas,
                   moleculas_extras, valor_total, data_desejada
            FROM dp_pca_itens WHERE {where}
            ORDER BY uf, cnpj, ano, sequencial, numero_item""").fetchall()
    por_uf = defaultdict(list)
    for r in rows:
        por_uf[r[4] or ""].append(r)
    if not por_uf:
        return []
    total = len(rows)
    ufs = sorted(por_uf)
    # Mínimo por UF (o Luiz conhece melhor as do Nordeste) e o resto
    # proporcional ao tamanho; UF pequena é limitada ao que tem.
    if n >= min_por_uf * len(ufs):
        cotas = {uf: min_por_uf for uf in ufs}
        resto = n - min_por_uf * len(ufs)
        exato = {uf: resto * len(por_uf[uf]) / total for uf in ufs}
        for uf in ufs:
            cotas[uf] += int(exato[uf])
        sobra = n - sum(cotas.values())
        for uf in sorted(ufs, key=lambda u: exato[u] - int(exato[u]), reverse=True)[:sobra]:
            cotas[uf] += 1
    else:
        cotas = {uf: max(1, round(n * len(por_uf[uf]) / total)) for uf in ufs}
    for uf in ufs:
        cotas[uf] = min(cotas[uf], len(por_uf[uf]))
    saida = []
    for uf in ufs:
        saida.extend(_amostra(por_uf[uf], cotas[uf]))
    if len(saida) < n:
        usados = {(r[0], r[1], r[2], r[3]) for r in saida}
        for r in rows:
            if len(saida) >= n:
                break
            k = (r[0], r[1], r[2], r[3])
            if k not in usados:
                saida.append(r)
                usados.add(k)
    return saida[:n]


def _grava(arquivo, linhas):
    with open(arquivo, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CAMPOS)
        for r in linhas:
            w.writerow([*r, ""])
    print(f"{len(linhas)} linhas em {Path(arquivo).resolve()}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--ano", type=int, default=2026)
    ap.add_argument("--medicamento", type=int, default=200)
    ap.add_argument("--excluidos", type=int, default=100)
    ap.add_argument("--outros", type=int, default=10,
                    help="linhas do grupo outros (nutrição/suplemento)")
    ap.add_argument("--somente", choices=("all", "medicamento", "excluidos", "outros"),
                    default="all", help="gera só a amostra pedida (4ª conferência)")
    ap.add_argument("--min-por-uf", type=int, default=10,
                    help="mínimo de linhas por UF que tiver itens")
    a = ap.parse_args(argv)

    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    try:
        med = ([] if a.somente not in ("all", "medicamento") else _estratificada(
            con,
            f"ano={a.ano} AND grupo IN ('medicamento','medicamento_sem_molecula')",
            a.medicamento, a.min_por_uf))
        exc = ([] if a.somente not in ("all", "excluidos") else _estratificada(
            con, f"ano={a.ano} AND grupo='nao_medicamento'", a.excluidos, a.min_por_uf))
        rev = con.execute(
            f"SELECT COUNT(*) FROM dp_pca_itens WHERE ano={a.ano} AND grupo='a_revisar'"
        ).fetchone()[0]
        out = ([] if a.somente not in ("all", "outros") else _estratificada(
            con, f"ano={a.ano} AND grupo='outros'", a.outros, 1))
    finally:
        con.close()
    # ADICIONADO em 10/11/2026 (Tarefa C2): saída padrão em scripts/medicoes/amostras/
    if a.somente in ("all", "medicamento"):
        _grava("scripts/medicoes/amostras/amostra_medicamento_200.csv", med)
    if a.somente in ("all", "excluidos"):
        _grava("scripts/medicoes/amostras/amostra_excluidos_100.csv", exc)
    if a.somente in ("all", "outros"):
        _grava(f"scripts/medicoes/amostras/amostra_outros_{a.outros}.csv", out)
    print(f"a revisar no ano {a.ano}: {rev} (fora das amostras)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
