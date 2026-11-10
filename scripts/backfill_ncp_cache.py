"""Deriva `numero_controle_pncp` a partir da `chave` para linhas antigas de `pncp_itens_cache`
(Tarefa A3 — 10/11/2026).

Nenhuma chamada de rede. Por padrão roda em dry-run (somente leitura) e só imprime a contagem;
passe `--aplicar` (com o sistema fechado) para gravar.

Uso:
    python scripts/backfill_ncp_cache.py             # dry-run (somente leitura)
    python scripts/backfill_ncp_cache.py --aplicar   # grava no banco
"""
import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.pncp_service import preencher_numero_controle_do_cache  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--banco", default="dados.db", help="Caminho do SQLite (default: dados.db)")
    ap.add_argument("--aplicar", action="store_true", help="Grava no banco (default: dry-run)")
    args = ap.parse_args()

    # ADICIONADO em 10/11/2026: dry-run abre em modo somente leitura (file:...?mode=ro)
    if args.aplicar:
        conn = sqlite3.connect(args.banco)
    else:
        conn = sqlite3.connect(f"file:{args.banco}?mode=ro", uri=True)
    try:
        r = preencher_numero_controle_do_cache(conn, aplicar=args.aplicar)
    finally:
        conn.close()

    modo = "APLICADO" if args.aplicar else "DRY-RUN (nada gravado; passe --aplicar para gravar)"
    print(f"[{modo}] {args.banco}")
    for k, v in r.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
