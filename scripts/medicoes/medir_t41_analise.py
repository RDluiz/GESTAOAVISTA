"""
T4.1 — análise dos ~720 pares que a regra de irmã custou (09/09/2026).

Roda 4 configurações da régua de casamento sobre o t25.db canônico e cruza
os CONJUNTOS de pares (doc × molécula) classificados como 'nova'/'relacionada':

    base            sem T4.1, sem regra de irmã   (a régua de 31/08)
    base + T4.1     com _disc_impede de 2 lados
    base + irmã     com a regra de irmã da T4.2
    base + T4.1+irmã  produção hoje

Reporta:
  1. sobreposição: |só T4.1|, |só irmã|, |ambas| (dos removidos vs base);
  2. os conjuntos salvos em JSON (para o julgamento de 30 pares);
  3. distribuição por família de risco dos removidos pela T4.1.

NÃO altera régua nenhuma — só mede. O prefiltro (chaves_de_prefiltro) é
EXATO para nova/relacionada (docstring do matcher), então vale nas 4 configs.

USO:
    python scripts/medicoes/medir_t41_analise.py C:\\caminho\\da\\copia.db [saida.json]
"""
import json
import os
import re
import sys
from collections import defaultdict

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) < 2:
    print("uso: python scripts/medicoes/medir_t41_analise.py C:\\copia.db [saida.json]")
    sys.exit(2)
CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
SAIDA = os.path.abspath(os.path.expanduser(sys.argv[2])) if len(sys.argv) > 2 else None
os.environ["ONCOPROD_DB"] = CAMINHO

import database                                   # noqa: E402
from services import molecula_norm as mn           # noqa: E402
from services.pncp_service import bate_algum_grupo  # noqa: E402
from services.matcher_25 import (                  # noqa: E402
    preparar_mol, preparar_desc, chaves_de_prefiltro,
)

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print("FATAL: banco resolvido != cópia.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")


def regra(m, d, com_t41, com_irma):
    """Classifica com a combinação de réguas pedida.

    ATENÇÃO (09/09/2026): a config 'atual' (com_t41=True, com_irma=True) usa o
    `classificar` REAL do matcher_25 — que hoje tem a T4.1 ESTREITADA
    (subordinada ao marcador_irma). As configs intermediárias (t41 sem irmã,
    irmã sem t41) usam a réplica local para o cruzamento de conjuntos.
    """
    if com_t41 and com_irma:
        from services.matcher_25 import classificar as _cls_real
        r = _cls_real(m, d)
        if isinstance(r, tuple):
            return None
        return r
    if bate_algum_grupo(d["norm"], m["grupos"]):
        if d["diag"] and not d["farm"]:
            return None
        return "atual"
    if not (d["farm"] or not d["diag"]):
        return None
    if m["generico"]:
        return None
    if m["base"] and mn.contiguo(m["base"], d["base"]):
        if com_irma and m["irma"]:
            palavras = set(re.split(r"[^A-Z0-9]+", d["norm"]))
            if not (m["irma"] <= palavras):
                return None
        if com_t41 and m["disc"] and d["disc"] and not (m["disc"] <= d["disc"]):
            return None
        if (m["sal"] and d["sal"] and m["sal"] != d["sal"]) or \
           (m["form"] and d["form"] and m["form"] != d["form"]):
            return "relacionada"
        return "nova"
    return None


FAMILIAS = [
    ("hemoderivado",   re.compile(r"FATOR|COAGULACAO|HEMOFILIA|ANTI-RHO|FIBRINOGENIO", re.I)),
    ("interferona",    re.compile(r"INTERFERONA", re.I)),
    ("imunoglobulina", re.compile(r"IMUNOGLOBULINA", re.I)),
    ("vacina",         re.compile(r"VACINA", re.I)),
    ("outra",          re.compile(r".*")),
]


def familia_de(mol: str) -> str:
    for nome, rx in FAMILIAS:
        if rx.search(mol):
            return nome
    return "outra"


def main():
    conn = db.get_connection()
    todas = set()
    for sql in (
        "SELECT DISTINCT UPPER(TRIM(principio_ativo)) FROM contratos "
        "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''",
        "SELECT DISTINCT UPPER(TRIM(COALESCE(dcb_base, dcb))) FROM reme_itens "
        "WHERE TRIM(COALESCE(dcb_base, dcb, '')) <> ''",
        "SELECT DISTINCT UPPER(TRIM(COALESCE(principio_ativo, molecula, nome))) "
        "FROM produtos_prioritarios "
        "WHERE TRIM(COALESCE(principio_ativo, molecula, nome, '')) <> ''",
    ):
        todas |= {r[0] for r in conn.execute(sql)}
    todas = {m for m in todas if not mn.eh_excluido(m)}

    corpus = []
    for chave, j in conn.execute("SELECT chave, itens FROM pncp_itens_cache"):
        try:
            lista = json.loads(j)
        except Exception:
            continue
        for it in lista:
            d = str(it.get("descricao") or "").strip()
            if d:
                corpus.append((chave, d))
    conn.close()
    print(f"vocab {len(todas)} | corpus {len(corpus)} itens / "
          f"{len({c for c, _ in corpus})} docs\n", flush=True)

    # Índice por token de base (pré-filtro exato).
    idx = defaultdict(list)
    descs = {}
    for chave, d0 in corpus:
        pd_ = preparar_desc(chave, d0)
        descs[id(pd_)] = pd_
        for tk in set(pd_["base"]):
            idx[tk].append(id(pd_))

    # Roda as 4 configs numa passada só por par candidato.
    conjuntos = {k: set() for k in ("base", "t41", "irma", "atual")}
    n = 0
    for m_raw in sorted(todas):
        m = preparar_mol(m_raw)
        ch = chaves_de_prefiltro(m)
        if not ch:
            continue
        cands = set()
        for tk in ch:
            cands.update(idx.get(tk, []))
        for pid_ in cands:
            d = descs[pid_]
            r_base = regra(m, d, False, False)
            r_t41 = regra(m, d, True, False)
            r_irma = regra(m, d, False, True)
            r_atual = regra(m, d, True, True)
            for k, r in (("base", r_base), ("t41", r_t41),
                         ("irma", r_irma), ("atual", r_atual)):
                if r in ("nova", "relacionada"):
                    conjuntos[k].add((d["chave"], m_raw, r, d["orig"]))
        n += 1
        if n % 200 == 0:
            print(f"  ... {n}/{len(todas)} moléculas", flush=True)

    # Totais por faixa (contagem por par, faixas separadas).
    def _totais(cj):
        t = {"nova": 0, "relacionada": 0}
        for _, _, r, _ in cj:
            t[r] += 1
        return t

    print("\n== Totais por configuração (nova / relacionada) ==")
    for k in ("base", "t41", "irma", "atual"):
        print(f"  {k:16s} {_totais(conjuntos[k])}")

    # Conjuntos de PARES (doc, mol) por config, p/ cruzar.
    pares = {k: {(c, m) for c, m, _, _ in v} for k, v in conjuntos.items()}
    base = pares["base"]
    r_t41 = base - pares["t41"]          # removidos pela T4.1
    r_irma = base - pares["irma"]        # removidos pela irmã
    so_t41 = r_t41 - r_irma              # só a T4.1 remove
    so_irma = r_irma - r_t41             # só a irmã remove
    ambas = r_t41 & r_irma               # ambas removem

    print("\n== SOBREPOSIÇÃO (removidos vs base) ==")
    print(f"  removidos só pela T4.1 : {len(so_t41)}")
    print(f"  removidos só pela irmã : {len(so_irma)}")
    print(f"  removidos pelas duas   : {len(ambas)}")
    print(f"  removidos na produção (T4.1+irmã): {len(base - pares['atual'])}")

    # Famílias dos removidos pela T4.1.
    print("\n== Famílias dos removidos pela T4.1 ==")
    fam = defaultdict(int)
    for c, m in r_t41:
        fam[familia_de(m)] += 1
    for k, v in sorted(fam.items(), key=lambda x: -x[1]):
        print(f"  {k:16s} {v}")

    # Salva os conjuntos (com descrição) p/ o julgamento.
    if SAIDA:
        # Apenas os removidos pela T4.1, com a descrição que casava na base.
        detalhe = {}
        for c, m, r, d0 in conjuntos["base"]:
            if (c, m) in r_t41:
                detalhe.setdefault(("só_t41" if (c, m) in so_t41 else "ambas"), []).append(
                    {"doc": c, "mol": m, "faixa": r, "desc": d0[:200]})
        with open(SAIDA, "w", encoding="utf-8") as fh:
            json.dump({"so_t41": len(so_t41), "so_irma": len(so_irma),
                       "ambas": len(ambas), "detalhe": detalhe},
                      fh, ensure_ascii=False, indent=1)
        print(f"\nsalvo em {SAIDA}")


if __name__ == "__main__":
    main()
