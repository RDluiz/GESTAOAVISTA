"""Recalcula o cruzamento do Plano de Compras (PCA) com os nossos contratos.

Uso (da raiz do projeto, com o backend PARADO — o banco está em WAL):
    python scripts/reconstruir_cobertura_pca.py
    python scripts/reconstruir_cobertura_pca.py --db dados.db

Com o backend no ar, use o botão "Recalcular" da aba Plano de compras (admin):
ele roda dentro do processo da API e não disputa o banco.

O comando é idempotente: apaga e regrava somente as tabelas derivadas
(`dp_pca_cobertura`, `dp_pca_sem_plano`) e a meta do build. Nenhum dado de
origem (contratos, PCA) é alterado.
"""
import argparse
import logging
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def main(argv=None) -> int:
    from database import DatabaseManager
    from services.dados_publicos import cruzamento

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = DatabaseManager(a.db)
    r = cruzamento.reconstruir(db)
    print(f"build: {r['build_em']} em {r['duracao_s']}s")
    print(f"itens do PCA: {r['itens_pca']} | linhas de cobertura: {r['linhas']} | "
          f"risco: {r['risco']} linhas ({r['risco_linhas']} no total, incluindo não risco)")
    for status, n in sorted(r["por_status"].items()):
        print(f"  {status}: {n}")
    if r.get("planos_incompletos"):
        print(f"  planos incompletos (fora da lista de risco): {r['planos_incompletos']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
