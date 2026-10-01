"""Repara quantidades que o Excel guardou como data em cache_reservas.

Achado em 11/09/2026: 25 reservas com QTD = '1900-01-05 00:00:00'. É uma célula
NUMÉRICA formatada como Data na planilha de origem — o número continua lá, só a
exibição mudou. Com dtype=str o valor vira essa string e some do sistema: não
soma, não filtra, não aparece. Uma delas valia R$ 794.604,80 (128 unidades).

A conversão é exata e CONFERÍVEL: VALOR TOTAL / VALOR UNIT tem de bater com a
quantidade recuperada. Este script só grava a linha cuja conferência bate — o
resto ele lista e deixa como está, para olho humano.

A importação já foi protegida (services/utils.destravar_seriais_do_lote), então
isto é limpeza do que já está no banco, para rodar UMA vez.

Uso:
    python scripts/reparar_qtd_serial.py            # só mostra o que faria
    python scripts/reparar_qtd_serial.py --aplicar  # grava
"""
import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.utils import COLUNAS_NUMERICAS_RESERVA, destravar_serial_excel

BANCO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dados.db")


def _num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true", help="grava as correções")
    ap.add_argument("--banco", default=BANCO)
    args = ap.parse_args()

    conn = sqlite3.connect(args.banco)
    conn.row_factory = sqlite3.Row
    cols = [c[1] for c in conn.execute("PRAGMA table_info(cache_reservas)")]
    alvos = [c for c in cols if str(c).strip().upper() in COLUNAS_NUMERICAS_RESERVA]
    if not alvos:
        print("Nenhuma coluna numérica reconhecida em cache_reservas.")
        return 1

    confere, duvidosos = [], []
    for row in conn.execute("SELECT rowid, * FROM cache_reservas"):
        for col in alvos:
            atual = row[col]
            novo = destravar_serial_excel(atual)
            if str(novo) == str(atual):
                continue
            unit, total = _num(row["VALOR UNIT"]), _num(row["VALOR TOTAL"])
            esperado = (total / unit) if (unit and total is not None) else None
            bate = esperado is not None and abs(esperado - float(novo)) < 0.01
            item = (row["rowid"], col, atual, novo, esperado, row["PEDIDO DE VENDA"],
                    str(row["CLIENTE CONTRATO"])[:28], total)
            (confere if bate else duvidosos).append(item)

    print(f"Coluna(s) verificada(s): {', '.join(alvos)}")
    print(f"Confere com TOTAL/UNIT : {len(confere)}")
    print(f"NÃO confere (não toco) : {len(duvidosos)}\n")
    for rid, col, atual, novo, esp, ped, cli, total in confere:
        print(f"  ok   rowid={rid:<7} {col}: {str(atual)[:19]} -> {novo:<5} "
              f"| pedido {ped} | {cli} | R$ {total:,.2f}")
    for rid, col, atual, novo, esp, ped, cli, total in duvidosos:
        print(f"  ??   rowid={rid:<7} {col}: {str(atual)[:19]} -> {novo} "
              f"mas TOTAL/UNIT = {esp} | pedido {ped}")

    if not args.aplicar:
        print("\n(simulação — rode com --aplicar para gravar)")
        return 0
    if not confere:
        print("\nNada a gravar.")
        return 0
    for rid, col, _atual, novo, *_ in confere:
        conn.execute(f'UPDATE cache_reservas SET "{col}" = ? WHERE rowid = ?', (novo, rid))
    conn.commit()
    print(f"\n{len(confere)} valor(es) gravado(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
