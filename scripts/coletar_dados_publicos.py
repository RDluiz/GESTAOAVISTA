"""Carga dos dados abertos (aba Mercado) pela linha de comando.

Uso (da raiz do projeto, com o backend PARADO — o banco está em WAL):
    python scripts/coletar_dados_publicos.py                  # PB e CE, jan/2025 até hoje
    python scripts/coletar_dados_publicos.py --ufs PB --desde 2026-01
    python scripts/coletar_dados_publicos.py --ufs CE --desde 2026-09 --ate 2026-10

Com o backend no ar, use o botão "Coletar agora" da aba Mercado (admin):
ele roda dentro do processo da API e não disputa o banco.
"""
import argparse
import logging
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def main(argv=None) -> int:
    from database import DatabaseManager
    from services.dados_publicos import coleta

    hoje = date.today()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ufs", default=",".join(coleta.ufs_ativas()))
    ap.add_argument("--desde", default=coleta.INICIO_PADRAO)
    ap.add_argument("--ate", default=f"{hoje.year:04d}-{hoje.month:02d}")
    ap.add_argument("--db", default="dados.db")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ufs = [u.strip().upper() for u in a.ufs.split(",") if u.strip().upper() in coleta.FONTES]
    db = DatabaseManager(a.db)
    res = coleta.coletar_periodo(db, ufs, a.desde, a.ate)
    for uf, r in res.items():
        inc = ", ".join(r["incompletos"]) or "nenhum"
        print(f"{uf}: {r['meses']} meses, {r['compras']} compras, {r['pagamentos']} pagamentos; incompletos: {inc}")
    return 0 if all(not r["incompletos"] for r in res.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
