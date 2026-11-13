"""Re-coleta o Plano de Compras (PCA) das UFs que já estão no banco.

Guarda TODOS os itens do plano (medicamento, medicamento sem molécula, não
medicamento e a revisar) e reporta o crescimento de `dp_pca_itens` em linhas e
MB — o pedido de 28/10/2026 (o BR 2026 tem ~47 mil itens).

Uso (raiz do projeto, backend PARADO — o banco está em WAL):
    python scripts/recoletar_pca.py --db dados.db
    python scripts/recoletar_pca.py --db dados.db --ufs PB,BR --anos 2026
"""
import argparse
import logging
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def _medidas(db) -> dict:
    conn = db.get_connection()
    try:
        por_ano = conn.execute(
            "SELECT ano, COUNT(*) FROM dp_pca_itens GROUP BY ano ORDER BY ano").fetchall()
        por_grupo = conn.execute(
            "SELECT grupo, COUNT(*) FROM dp_pca_itens GROUP BY grupo ORDER BY grupo").fetchall()
        total = conn.execute("SELECT COUNT(*) FROM dp_pca_itens").fetchone()[0]
    finally:
        conn.close()
    return {"arquivo_mb": round(os.path.getsize(db.db_path) / 1024 / 1024, 1),
            "total": total, "por_ano": por_ano, "por_grupo": por_grupo}


def main(argv=None) -> int:
    from database import DatabaseManager
    from services.dados_publicos import coleta, pca

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--ufs", default="", help="ex.: PB,BR (padrão: todas as já coletadas)")
    ap.add_argument("--anos", default="2026,2027")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = DatabaseManager(a.db)
    conn = db.get_connection()
    cnpjs = {r[0] for r in conn.execute(
        "SELECT DISTINCT cnpj FROM dp_pca_planos WHERE existe=1")}
    conn.close()
    ufs = {u.strip().upper() for u in (a.ufs or "").split(",") if u.strip()}
    orgaos = [o for o in pca.ORGAOS if o["cnpj"] in cnpjs and (not ufs or o["uf"] in ufs)]
    anos = [int(x) for x in a.anos.split(",") if x.strip().isdigit()]
    print(f"órgãos: {[(o['uf'], o['sigla']) for o in orgaos]} | anos: {anos}")

    antes = _medidas(db)
    print(f"antes: {antes['total']} itens, {antes['arquivo_mb']} MB | {dict(antes['por_grupo'])}")
    t0 = time.perf_counter()
    r = coleta.coletar_pca(db, orgaos=orgaos, anos=anos)
    dur = time.perf_counter() - t0
    for k, v in r.items():
        print(f"  {k}: {v}")
    depois = _medidas(db)
    print(f"depois: {depois['total']} itens, {depois['arquivo_mb']} MB | {dict(depois['por_grupo'])}")
    print(f"crescimento: +{depois['total'] - antes['total']} linhas, "
          f"{depois['arquivo_mb'] - antes['arquivo_mb']:+.1f} MB, {dur:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
