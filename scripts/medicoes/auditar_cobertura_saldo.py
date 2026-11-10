"""Audita as invariantes do saldo compartilhado na cobertura PCA × contratos.

Invariantes (3ª pré-conferência, 28/10/2026):

1. toda linha com contrato tem `saldo_disponivel` preenchido;
2. `0 <= saldo_disponivel <= saldo`;
3. por ITEM de contrato, a soma das quantidades das linhas cobertas
   (`coberto`, `coberto_estado`, `coberto_apresentacao_diferente`,
   `apresentacao_nao_conferida`, `saldo_nao_conferido`) não passa do saldo;
4. nenhuma linha em COM_CONTRATO, com unidade comparável
   (`saldo_conferido=1`), tem `quantidade > saldo_disponivel` do item
   escolhido — a checagem vale depois de qualquer decisão de apresentação
   (5ª pré-conferência, 29/10/2026, linha 37).

Linhas cobertas por MAIS DE UM contrato comparável (`saldo_total > saldo`)
não são atribuíveis a um item só: a cobertura delas é conferida contra a soma
(`quantidade <= saldo_total`) e elas são reportadas à parte, fora da conta
por item. A invariante 4 é mais estrita: a linha exibida é um contrato só.

Uso (backend parado, banco em WAL):
    python scripts/medicoes/auditar_cobertura_saldo.py
    python scripts/medicoes/auditar_cobertura_saldo.py --db dados.db

Sai com código 1 quando encontra violação. Só lê o banco.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

COBERTOS = ("coberto", "coberto_estado", "coberto_apresentacao_diferente",
            "apresentacao_nao_conferida", "saldo_nao_conferido")
EPS = 1e-6


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    a = ap.parse_args(argv)
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    try:
        sem_disp = con.execute(
            """SELECT COUNT(*) FROM dp_pca_cobertura
               WHERE contrato<>'' AND saldo_disponivel IS NULL""").fetchone()[0]
        fora = con.execute(
            """SELECT COUNT(*) FROM dp_pca_cobertura
               WHERE contrato<>'' AND (saldo_disponivel < -? OR saldo_disponivel > saldo + ?)""",
            (EPS, EPS)).fetchone()[0]
        marcas = ",".join("?" * len(COBERTOS))
        estouro = con.execute(
            f"""SELECT contrato_item_id, contrato, MAX(saldo), SUM(quantidade)
                FROM dp_pca_cobertura
                WHERE contrato<>'' AND status IN ({marcas})
                  AND saldo_total <= saldo + ?
                GROUP BY contrato_item_id
                HAVING SUM(quantidade) > MAX(saldo) + ?""",
            (*COBERTOS, EPS, EPS)).fetchall()
        multi_total, multi_estouro = con.execute(
            f"""SELECT COUNT(*),
                       COALESCE(SUM(CASE WHEN quantidade > saldo_total + ? THEN 1 ELSE 0 END), 0)
                FROM dp_pca_cobertura
                WHERE contrato<>'' AND status IN ({marcas}) AND saldo_total > saldo + ?""",
            (EPS, *COBERTOS, EPS)).fetchone()
        # Card "Com contrato nosso": quantidade não pode passar do saldo do
        # item escolhido, mesmo quando a soma de outros contratos cobriria.
        card_estouro = con.execute(
            f"""SELECT COUNT(*) FROM dp_pca_cobertura
                WHERE status IN ({marcas}) AND saldo_conferido=1
                  AND quantidade > saldo_disponivel + ?""",
            (*COBERTOS, EPS)).fetchone()[0]
        total = con.execute("SELECT COUNT(*) FROM dp_pca_cobertura").fetchone()[0]
        com_contrato = con.execute(
            "SELECT COUNT(*) FROM dp_pca_cobertura WHERE contrato<>''").fetchone()[0]
    finally:
        con.close()

    print(f"linhas: {total} | com contrato: {com_contrato}")
    print(f"sem saldo_disponivel: {sem_disp}")
    print(f"saldo_disponivel fora de [0, saldo]: {fora}")
    print(f"itens de contrato com consumo acima do saldo: {len(estouro)}")
    for item_id, contrato, saldo, consumo in estouro[:20]:
        print(f"  item {item_id} contrato {contrato}: consumo {consumo:g} > saldo {saldo:g}")
    print(f"linhas cobertas por mais de um contrato (conferidas contra a soma): "
          f"{multi_total} (acima da soma: {multi_estouro})")
    print(f"linhas em COM_CONTRATO acima do saldo_disponivel do item: {card_estouro}")
    violacoes = sem_disp + fora + len(estouro) + multi_estouro + card_estouro
    print("OK: nenhuma violação" if not violacoes else f"FALHA: {violacoes} violação(ões)")
    return 0 if not violacoes else 1


if __name__ == "__main__":
    sys.exit(main())
