"""Refaz a tabela de preços de referência e o rateio das compras já gravadas.

Uso (backend PARADO — escreve no dados.db):
    python scripts/recalcular_rateio_compras.py
    python scripts/recalcular_rateio_compras.py --db dados.db

O rateio usa, nesta ordem: valor por item da descrição; quantidade x preço de
referência (contratos/PCA, mesma UF ou nacional, com data); divisão igual.
Só o primeiro é não estimado. Nenhum contrato ou compra é alterado.
"""
import argparse
import logging
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def main(argv=None) -> int:
    from database import DatabaseManager
    from services.dados_publicos import repositorio

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = DatabaseManager(a.db)
    p = repositorio.reconstruir_precos(db)
    r = repositorio.recalcular_rateio(db)
    pg = repositorio.recalcular_pago_calc(db)
    print(f"preços: {p['referencias']} referências, {p['moleculas']} moléculas, "
          f"{p['outliers']} outliers marcados, {p['grupos']} grupos dose/forma")
    print(f"rateio: {r['atualizadas']} compras atualizadas com {r['referencias']} referências")
    print(f"pago_calc: {pg['atualizadas']} compras atualizadas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
