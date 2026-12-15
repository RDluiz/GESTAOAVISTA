"""Propõe novas grafias erradas de molécula para services/dados_publicos/variantes_grafia.py.

SÓ LÊ (nada é gravado) — a decisão é HUMANA. A distância de 1 letra casa remédios diferentes
(HOMATROPINA × SOMATROPINA, ASPARAGINA × ASPARAGINASE) e sais (TRIHIDRATADA): por isso o
resultado é uma LISTA PARA REVISAR, nunca uma regra automática. Leia cada linha; copie para
VARIANTES só a que é a MESMA molécula do alvo.

    python scripts\\sugerir_variantes_grafia.py [--min-ocorrencias 1] [--limite 200]
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TAMANHO_MINIMO = 10


def a_uma_letra(a: str, b: str) -> bool:
    """True se `a` e `b` diferem por exatamente 1 troca, inserção ou remoção."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:]
    if len(a) < len(b):
        return a[i:] == b[i + 1:]
    return a[i + 1:] == b[i:]


def candidatos(vocabulario: Counter, termos, ja_tratadas=()) -> list:
    """[(ocorrencias, palavra, [alvos])] das palavras que NÃO são termo do catálogo, nem já
    estão na tabela, e estão a 1 letra de algum termo de 10+ letras. Mais frequentes primeiro."""
    alvos = [t for t in termos if len(t) >= TAMANHO_MINIMO and t.isalpha()]
    por_tamanho = defaultdict(list)
    for t in alvos:
        por_tamanho[len(t)].append(t)
    ja = set(ja_tratadas) | set(termos)
    out = []
    for palavra, n in vocabulario.items():
        if palavra in ja or len(palavra) < TAMANHO_MINIMO:
            continue
        perto = [t for L in (len(palavra) - 1, len(palavra), len(palavra) + 1)
                 for t in por_tamanho.get(L, ()) if a_uma_letra(palavra, t)]
        if perto:
            out.append((n, palavra, sorted(perto)))
    return sorted(out, key=lambda x: (-x[0], x[1]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--min-ocorrencias", type=int, default=1)
    ap.add_argument("--limite", type=int, default=200)
    args = ap.parse_args(argv)

    import database
    from services.dados_publicos import repositorio as R
    from services.dados_publicos.comum import norm
    from services.dados_publicos.variantes_grafia import VARIANTES

    db = database.DatabaseManager()
    cat = R.carregar_catalogo(db)
    conn = db.get_connection()
    try:
        tok = re.compile(r"[A-Z]{%d,}" % TAMANHO_MINIMO)
        vocab: Counter = Counter()
        for (desc,) in conn.execute("SELECT descricao FROM dp_compras WHERE tipo='empenho' AND descricao IS NOT NULL"):
            for t in set(tok.findall(norm(desc))):
                vocab[t] += 1
    finally:
        conn.close()
    lista = [c for c in candidatos(vocab, set(cat.termos) | set(cat._sem_e), VARIANTES) if c[0] >= args.min_ocorrencias]
    print(f"{len(lista)} palavras a revisar (as já tratadas em VARIANTES não aparecem):\n")
    for n, palavra, alvos in lista[:args.limite]:
        print(f"{n:5d}  {palavra:30s} ~ {', '.join(alvos)}")
    print("\nCopie para VARIANTES só o que for a MESMA molécula; depois rode o reclassificar_dp_compras.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
