"""Backfill de `situacao_item` e do status SEM_VENCEDOR no cruzamento PNCP (09/11/2026).

POR QUE EXISTE
--------------
Medido no dados.db em 09/11/2026: das 4.443 linhas INDEFINIDO de
`pncp_cruzamentos` com proposta encerrada, o `pncp_itens_cache` dizia que
1.136 eram "Fracassado", 727 "Deserto" e 96 "Anulado/Revogado/Cancelado" —
1.959 (44%) em que NINGUÉM venceu. O olho mostrava tudo como "sem vencedor
divulgado" (amarelo). A varredura nova já grava a situação e decide
SEM_VENCEDOR (`services.pncp_service.status_do_item`); este script conserta o
passado, OFFLINE: zero requisição ao PNCP.

REGRAS (a lógica mora em `pncp_service.backfill_situacao_item`, testada em
tests/test_status_sem_vencedor.py)
· `situacao_item` é gravado em toda linha cujo item existe no cache.
· `status` só muda de INDEFINIDO para SEM_VENCEDOR. Nunca rebaixa nada.
· Nenhum DELETE; `visto`, `primeira_vez_em`, `data_varredura` ficam.
· Simulação é o PADRÃO. Para gravar, `--aplicar`.

USO (na máquina do sistema; avise "banco ocupado" antes e "banco livre" depois)
    python scripts/backfill_situacao_item.py             # simula e reporta (nada gravado, nem esquema)
    python scripts/backfill_situacao_item.py --aplicar   # grava

FECHE O BACKEND ANTES do --aplicar e abra de novo depois: o cache de flags em
memória (`carregar_flags_cache`) só se renova por COUNT/MAX(data_varredura)/
SUM(visto), que este script NÃO altera de propósito — com o backend no ar o
olho continuaria amarelo até a próxima varredura.
    python scripts/backfill_situacao_item.py --banco dados_antes_emagrecer.db  # numa cópia
"""
import argparse
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.pncp_service import backfill_situacao_item  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--banco", default="dados.db")
    ap.add_argument("--aplicar", action="store_true", help="grava de verdade (sem isto, só simula)")
    args = ap.parse_args()
    if not os.path.exists(args.banco):
        print(f"Banco não encontrado: {args.banco}")
        return 1
    con = sqlite3.connect(args.banco, timeout=30)
    t0 = time.time()
    try:
        rel = backfill_situacao_item(con, aplicar=args.aplicar)
    finally:
        con.close()
    print(f"({time.time() - t0:.0f}s)")
    modo = "GRAVADO" if args.aplicar else "SIMULAÇÃO (nada gravado; use --aplicar)"
    print(f"[{modo}] banco: {args.banco}")
    print(f"  linhas lidas (com nº de controle PNCP): {rel['linhas_lidas']}")
    print(f"  com item no cache: {rel['com_item_no_cache']}   sem item no cache: {rel['sem_item_no_cache']}")
    for st, n in sorted(rel["sem_item_por_status"].items(), key=lambda kv: -kv[1]):
        print(f"      sem item, status {st}: {n}")
    print(f"  situacao_item gravado/atualizado: {rel['situacao_gravada']}")
    print(f"  INDEFINIDO -> SEM_VENCEDOR: {rel['status_para_sem_vencedor']}")
    print("  por situação do item:")
    for sit, n in sorted(rel["por_situacao"].items(), key=lambda kv: -kv[1]):
        print(f"    {n:6d}  {sit or '(vazia)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
