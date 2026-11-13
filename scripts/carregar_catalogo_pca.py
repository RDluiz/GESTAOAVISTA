"""Carrega o catálogo CATMAT/PDM dos códigos presentes no PCA (Ponto 7).

Mostra a medição (códigos, chamadas, bytes e tempo) ANTES de gravar. Sem
`--gravar` só mede; nada é escrito no banco.

Uso (raiz do projeto):
    python scripts/carregar_catalogo_pca.py --db dados.db            # só mede
    python scripts/carregar_catalogo_pca.py --db dados.db --gravar   # mede e grava

Regras: ritmo de 1 req/s; só 408/425/429/5xx são repetidos (com Retry-After);
4xx não repete. Falha não apaga nada: o cache anterior fica intacto.
"""
import argparse
import json
import logging
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def _mostra(r: dict) -> None:
    f = r["faltavam"]
    print("faltavam no cache: "
          f"{f['faltam_item']} códigos de item, {f['faltam_pdm']} PDMs, "
          f"{len(f['classes'])} classes")
    print(f"encontrados: {r['encontrados_item']} itens, {r['encontrados_pdm']} PDMs | "
          f"{r['chamadas']} chamadas | {r['bytes']/1024/1024:.2f} MB | "
          f"{r['duracao_s']}s | HTTP {r['http']}")


def main(argv=None) -> int:
    from database import DatabaseManager
    from services.dados_publicos import catalogo

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--gravar", action="store_true",
                    help="grava o cache depois de mostrar a medição")
    ap.add_argument("--limite-classes", type=int, default=None,
                    help="baixa só as N primeiras classes (piloto)")
    ap.add_argument("--por-codigo", action="store_true",
                    help="retentativa limitada: consulta item por item")
    ap.add_argument("--limite-codigos", type=int, default=200,
                    help="quantos códigos consultar no modo --por-codigo")
    ap.add_argument("--intervalo", type=float, default=1.0,
                    help="segundos entre chamadas (padrão 1.0)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = DatabaseManager(a.db)
    sessao = catalogo.SessaoLenta(intervalo=a.intervalo)
    r = catalogo.carregar(db, sessao=sessao, gravar_resultado=a.gravar,
                          limite_classes=a.limite_classes, ao_medir=_mostra,
                          por_codigo=a.por_codigo, limite_codigos=a.limite_codigos)
    if not r.get("ok"):
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 1
    if a.gravar:
        print(f"gravado: {r['gravado']} | reclassificados: {r.get('reclassificados', 0)}")
    else:
        print("modo medição: nada gravado (use --gravar para gravar)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
