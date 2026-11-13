"""Corrige as "moléculas" que nasceram de razão social (BRASIL, GLAXOSMITHKLINE...).

Caso de 09/11/2026: o produto prioritário 598 (OJJAARA, momelotinibe) foi
importado com o laboratório colado no princípio ativo ("GLAXOSMITHKLINE BRASIL
LTDA DICLORIDRATO DE MOMELOTINIBE MONOIDRATADO"). A aba Mercado transformou
cada palavra em termo de busca e marcou como medicamento qualquer compra com
"Brasil" na descrição (Consórcio Brasil Central, Policlínica Estadual Brasil,
CS Brasil Frotas...). O código já foi corrigido (services/razao_social.py);
este script conserta o que JÁ ESTÁ GRAVADO, mexendo só nas linhas afetadas.

Uso (raiz do projeto, BACKEND PARADO para --aplicar):
    python scripts/corrigir_molecula_razao_social.py            # simulação, não grava
    python scripts/corrigir_molecula_razao_social.py --aplicar  # grava

O que faz com --aplicar:
 1. limpa principio_ativo/molecula dos produtos prioritários com razão social;
 2. reclassifica (medicamento/molécula/marca) as compras com molécula falsa,
    refaz a herança das anulações e o rateio dessas compras;
 3. reclassifica os itens do PCA dos planos afetados;
 4. refaz dp_preco_referencia e o cruzamento PCA x contratos;
 5. avisa os caches (versao_dados).
"""
import argparse
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


class _SoLeitura:
    """DatabaseManager mínimo, somente leitura (simulação)."""
    def __init__(self, caminho):
        self.caminho = caminho

    def get_connection(self):
        return sqlite3.connect(f"file:{self.caminho}?mode=ro", uri=True)


def _produtos_sujos(conn):
    from services.razao_social import tem_razao_social, tirar_razao_social
    out = []
    for id_, pa, mol, lab in conn.execute(
            "SELECT id, COALESCE(principio_ativo,''), COALESCE(molecula,''), "
            "COALESCE(laboratorio,'') FROM produtos_prioritarios"):
        if tem_razao_social(pa, lab) or tem_razao_social(mol, lab):
            out.append((id_, pa, mol, lab, tirar_razao_social(pa, lab)))
    return out


def main(argv=None) -> int:
    from services.dados_publicos import repositorio
    from services.dados_publicos import rateio as _rateio
    from services.pncp_service import _norm
    from services.reme import molecula_base

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(RAIZ / "dados.db"))
    ap.add_argument("--aplicar", action="store_true")
    a = ap.parse_args(argv)

    ro = _SoLeitura(a.db)
    conn = ro.get_connection()
    sujos = _produtos_sujos(conn)
    print(f"Produtos prioritários com razão social no princípio ativo: {len(sujos)}")
    for id_, pa, mol, lab, limpo in sujos:
        print(f"  id {id_}: '{pa}'  ->  '{_norm(limpo)}' (molécula '{molecula_base(limpo)}')  [lab {lab}]")

    # O catálogo já sai limpo (o código tira a razão social na leitura).
    cat = repositorio.carregar_catalogo(ro)
    validas = set(cat.termos.values())
    falsas, afetadas = set(), []
    for id_, uf, desc, el, tipo, mols, med, valor in conn.execute(
            "SELECT id, uf, descricao, elemento, tipo, COALESCE(moleculas,''), medicamento, "
            "COALESCE(valor,0) FROM dp_compras WHERE COALESCE(moleculas,'')<>''"):
        ruins = {m for m in mols.split("|") if m and m not in validas}
        if ruins:
            falsas |= ruins
            afetadas.append((id_, uf, desc, el, tipo, mols, med, valor))
    print(f"\nMoléculas gravadas que o catálogo corrigido NÃO reconhece: {sorted(falsas)}")

    novas = {}
    por_uf = defaultdict(lambda: [0, 0, 0.0, 0.0])  # linhas, viraram não-med, valor que saiu, valor total
    for id_, uf, desc, el, tipo, mols, med, valor in afetadas:
        n_med, n_mols, n_marca = repositorio.classificar(desc, el, tipo, cat)
        novas[id_] = (n_med, n_mols, n_marca)
        p = por_uf[uf]
        p[0] += 1
        p[3] += valor
        if med and not n_med:
            p[1] += 1
            p[2] += valor
    print(f"Compras afetadas: {len(afetadas)}")
    print(f"  {'UF':3} {'linhas':>7} {'deixam de ser medicamento':>26} {'R$ que sai do mercado':>22}")
    for uf in sorted(por_uf):
        l, n, v, _ = por_uf[uf]
        print(f"  {uf:3} {l:7d} {n:26d} {v:22,.2f}")
    exemplos = sorted(afetadas, key=lambda r: -r[7])[:8]
    print("  Maiores (antes -> depois):")
    for id_, uf, desc, el, tipo, mols, med, valor in exemplos:
        n = novas[id_]
        print(f"    {uf} R$ {valor:14,.2f}  med {med}->{n[0]}  '{mols}' -> '{n[1]}'  | {(desc or '')[:70]}")

    planos = set()
    for cnpj, ano, mols in conn.execute(
            "SELECT cnpj, ano, COALESCE(moleculas,'') FROM dp_pca_itens WHERE COALESCE(moleculas,'')<>''"):
        if any(m in falsas for m in mols.split("|")):
            planos.add((cnpj, ano))
    print(f"\nPlanos de compras (PCA) com item marcado com molécula falsa: {len(planos)}")
    conn.close()

    if not a.aplicar:
        print("\nSIMULAÇÃO — nada foi gravado. Rode com --aplicar (backend parado).")
        return 0

    from database import DatabaseManager
    from services.dados_publicos import cruzamento
    db = DatabaseManager(a.db)
    print("\nbanco ocupado — gravando...")
    w = db.get_connection()
    try:
        with w:
            for id_, pa, mol, lab, limpo in sujos:
                w.execute("UPDATE produtos_prioritarios SET principio_ativo=?, molecula=? WHERE id=?",
                          (_norm(limpo), molecula_base(limpo), id_))
            for id_, (n_med, n_mols, n_marca) in novas.items():
                w.execute("UPDATE dp_compras SET medicamento=?, moleculas=?, marca=? WHERE id=?",
                          (n_med, n_mols, n_marca, id_))
            precos = repositorio._carregar_precos(w)
            for id_, uf, desc, el, tipo, mols, med, valor in afetadas:
                n_mols = novas[id_][1]
                if tipo == "anulacao" or not n_mols:
                    w.execute("UPDATE dp_compras SET rateio_json='', rateio_base='', rateio_estimado=1 "
                              "WHERE id=?", (id_,))
                    continue
                data = w.execute("SELECT data FROM dp_compras WHERE id=?", (id_,)).fetchone()[0]
                r = _rateio.calcular(desc or "", n_mols.split("|"), precos,
                                     repositorio._data_iso(data), uf or "")
                w.execute("UPDATE dp_compras SET rateio_json=?, rateio_base=?, rateio_estimado=? WHERE id=?",
                          (_rateio.json_rateio(r), r["base"], r["estimado"], id_))
            repositorio._herdar_anulacoes(w, set(por_uf))
            repositorio._marcar_sem_descricao(w)
    finally:
        w.close()
    print(f"  compras reclassificadas: {len(novas)}")
    cat_db = repositorio.carregar_catalogo(db)
    n_pca = sum(repositorio.reclassificar_pca(db, cat_db, cnpj=c, ano=an) for c, an in sorted(planos))
    print(f"  itens do PCA reclassificados: {n_pca}")
    print(f"  preços de referência: {repositorio.reconstruir_precos(db)}")
    r = cruzamento.reconstruir(db)
    print(f"  cruzamento PCA x contratos: {r if not isinstance(r, dict) else {k: r[k] for k in list(r)[:6]}}")
    w = db.get_connection()
    try:
        with w:
            w.execute("INSERT INTO app_meta(chave, valor) VALUES('versao_dados','1') "
                      "ON CONFLICT(chave) DO UPDATE SET valor=CAST(CAST(valor AS INTEGER)+1 AS TEXT)")
    finally:
        w.close()
    print("banco livre.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
