"""Coleta, agora, as atas da SESAP-RN e os dados da SES-RS (contratos e estoque) — 18/11/2026.

O agendador já faz isto 1×/dia (rotina licitacoes_nacional); este script serve
para a primeira carga ou para conferir. Pode rodar com o sistema aberto.
USO: python scripts\\coletar_rn_rs.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    import database
    from services.dados_publicos import rn_atas, rs_saude
    db = database.DatabaseManager()
    for nome, m in (("Atas SESAP-RN", rn_atas), ("SES-RS", rs_saude)):
        print(f"\n== {nome}", flush=True)
        r = m.atualizar(db, forcar=True, progresso=lambda t: print("  ", t, flush=True))
        for k, v in r.items():
            print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
