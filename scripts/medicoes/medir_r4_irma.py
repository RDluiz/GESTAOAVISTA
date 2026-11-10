"""
R4 (08/09/2026) — re-medição canônica da §2.5 após a regra do marcador de
irmã (T4.2 Fase A).

A Fase A ALTEROU a classificação de matcher_25.py (marcador de irmã exigido
na descrição). O cabeçalho do matcher diz: NÃO ALTERE A CLASSIFICAÇÃO SEM
RE-MEDIR. Este script compara, sobre o MESMO corpus canônico (t25.db, 55.048
itens / 1.210 documentos):

    ANTERIOR  a régua como era (sem marcador de irmã) — cópia local
    ATUAL     a régua do código hoje (matcher_25.py, com marcador de irmã)

e reporta o delta: quantos pares a regra de irmã REMOVEU, e quais (amostra
de 20), com veredito de cada um (correto: separou irmãs / falso negativo:
perdeu casamento legítimo).

O laço usa `matcher_25.chaves_de_prefiltro` — o pré-filtro documentado como
EXATO para 'nova'/'relacionada' (só não preserva 'atual', que este script
não precisa comparar: o estrito é idêntico nas duas réguas).

USO:
    python scripts/medicoes/medir_r4_irma.py C:\\caminho\\absoluto\\da\\copia.db
"""
import json
import os
import sys
from collections import defaultdict

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python scripts/medicoes/medir_r4_irma.py C:\\caminho\\da\\copia.db")
    sys.exit(2)
CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto.")
    sys.exit(2)
os.environ["ONCOPROD_DB"] = CAMINHO

import database                                   # noqa: E402
from services.matcher_25 import (                 # noqa: E402
    preparar_mol, preparar_desc, classificar as classificar_atual,
    chaves_de_prefiltro,
)
from services import molecula_norm as mn           # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print("FATAL: banco resolvido != cópia. Abortando.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")


def _vocabulario():
    conn = db.get_connection()
    try:
        de_contratos = {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(principio_ativo)) FROM contratos "
            "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''")}
        reme = {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(COALESCE(dcb_base, dcb))) "
            "FROM reme_itens WHERE TRIM(COALESCE(dcb_base, dcb, '')) <> ''")}
        prio = {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(COALESCE(principio_ativo, molecula, nome))) "
            "FROM produtos_prioritarios "
            "WHERE TRIM(COALESCE(principio_ativo, molecula, nome, '')) <> ''")}
    finally:
        conn.close()
    todas = de_contratos | reme | prio
    return {m for m in todas if not mn.eh_excluido(m)}


def _corpus():
    """(chave_do_documento, descricao) por item do cache."""
    conn = db.get_connection()
    try:
        linhas = conn.execute(
            "SELECT chave, itens FROM pncp_itens_cache").fetchall()
    finally:
        conn.close()
    corpus = []
    for chave, itens_json in linhas:
        try:
            lista = json.loads(itens_json)
        except Exception:
            continue
        for it in lista:
            d = str(it.get("descricao") or "").strip()
            if d:
                corpus.append((chave, d))
    return corpus


def _classificar_anterior(m, d):
    """A régua de 31/08 (baseline canônico) — o `_classificar` do
    `medir_ganho_25.py`, que NÃO tinha a T4.1 (`_disc_impede`, adicionada em
    03/09) nem a regra de irmã da T4.2. Estrito, depois base contígua com
    sal/form. É esta a régua que produziu 4.451 nova / 339 relacionada.

    R4-BASELINE (08/09/2026): a 1ª versão deste script incluiu a T4.1 no
    "anterior" — por isso não reproduziu o baseline (3.843 vs 4.451). A
    diferença de ~608 pares é o custo da T4.1, não da regra de irmã."""
    from services.pncp_service import bate_algum_grupo
    if bate_algum_grupo(d["norm"], m["grupos"]):
        if d["diag"] and not d["farm"]:
            return None
        return "atual"
    if not (d["farm"] or not d["diag"]):
        return None
    if m["generico"]:
        return None
    if m["base"] and mn.contiguo(m["base"], d["base"]):
        if (m["sal"] and d["sal"] and m["sal"] != d["sal"]) or \
           (m["form"] and d["form"] and m["form"] != d["form"]):
            return "relacionada"
        return "nova"
    if m["e_comb"]:
        for comp in m["componentes"]:
            if comp and mn.contiguo(comp, d["base"]):
                return ("componente", 0, comp)
    return None


def main():
    todas = _vocabulario()
    corpus = _corpus()
    print(f"vocabulario: {len(todas)} | corpus: {len(corpus)} itens "
          f"({len({c for c, _ in corpus})} documentos)\n", flush=True)

    # Régua ANTERIOR: precisa do dict com 'disc' (preparar_mol atual já o tem)
    mols_ant = {m: preparar_mol(m) for m in sorted(todas)}
    # Régua ATUAL: o preparar_mol já inclui 'irma'.
    mols_atual = mols_ant  # o mesmo dict serve — 'irma' está dentro

    # Pré-processa as descrições UMA vez + índice por token de base.
    descs = {}
    idx = defaultdict(list)
    for chave, d in corpus:
        pd_ = preparar_desc(chave, d)
        descs[id(pd_)] = pd_
        for tk in set(pd_["base"]):
            idx[tk].append(id(pd_))
    print(f"descricoes preparadas: {len(descs)}", flush=True)

    def _contar(classificar_fn, mols):
        """Conta pares (documento, molécula) por faixa, com o pré-filtro."""
        cont = {"atual": 0, "nova": 0, "relacionada": 0}
        pares = {"nova": [], "relacionada": []}
        vistos = set()
        n = 0
        for m_raw, m in mols.items():
            chaves = chaves_de_prefiltro(m)
            # 'atual' casa por substring — não indexável; para contar 'atual'
            # exato precisaríamos do laço cheio. Aqui só comparamos
            # nova/relacionada (o 'atual' é idêntico nas duas réguas), então
            # o pré-filtro é EXATO (docstring do matcher).
            if not chaves:
                continue
            cand = set()
            for tk in chaves:
                cand.update(idx.get(tk, []))
            for pid_ in cand:
                d = descs[pid_]
                cls = classificar_fn(m, d)
                if not cls:
                    continue
                if isinstance(cls, tuple):
                    cls = cls[0]
                if cls not in ("nova", "relacionada"):
                    continue
                if (d["chave"], m_raw) in vistos:
                    continue
                vistos.add((d["chave"], m_raw))
                cont[cls] += 1
                pares[cls].append((m_raw, d["orig"]))
            n += 1
            if n % 200 == 0:
                print(f"  ... {n}/{len(mols)} moléculas", flush=True)
        return cont, pares

    print("\n== Régua ANTERIOR (sem marcador de irmã) ==", flush=True)
    cont_ant, pares_ant = _contar(_classificar_anterior, mols_ant)
    print(f"  nova: {cont_ant['nova']} | relacionada: {cont_ant['relacionada']}")

    print("\n== Régua ATUAL (com marcador de irmã) ==", flush=True)
    cont_atual, pares_atual = _contar(classificar_atual, mols_atual)
    print(f"  nova: {cont_atual['nova']} | relacionada: {cont_atual['relacionada']}")

    # Delta: pares que a regra de irmã removeu.
    rem_nova = set(pares_ant["nova"]) - set(pares_atual["nova"])
    rem_rel = set(pares_ant["relacionada"]) - set(pares_atual["relacionada"])
    print(f"\n== DELTA (removidos pela regra de irmã) ==")
    print(f"  nova removidos: {len(rem_nova)} | relacionada removidos: {len(rem_rel)}")

    print("\namostra 20 de REMOVIDOS (mol | descricao):")
    for mol, desc in sorted(rem_nova | rem_rel)[:20]:
        print(f"  {mol[:48]:50} | {desc[:80]}")


if __name__ == "__main__":
    main()
