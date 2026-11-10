"""
T4.0 (Onda 4) — corte de ROTULAGEM das decisões ADOTADAS do desenho §2.5.

Re-sorteia (mesma semente 20260831) e imprime as amostras que sustentam as
decisões de ADOÇÃO do desenho, no corpus ATUAL (cópia t40.db, 03/09/2026),
com o critério ÚNICO de `services/molecula_norm.py` (R4). As faixas
REJEITADAS (COMBINACAO, PARCIAL, RAIZ8) saem de `medir_recall_25.py` — aqui
só o que foi ADOTADO:

  · NOVA        (ganho exato pós-sal, ~8.022 na medição de 01/09)
  · RELACIONADA (sal/formação diferente, ~505)
  · Q2b         (removidas pela exclusão D2 no corpus e na prospecção)

Cada faixa sai com seus CONTADORES atuais (para conferir contra a medição de
01/09) e um REPRO_HASH sobre as linhas impressas — 3 execuções, mesmo hash.

O corte é o que o Luiz rotula: verdadeiro / fronteira / falso por linha.
"""
import os
import re
import sys
import json
import random
import hashlib
import unicodedata

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python corte_rotulagem_t40.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
os.environ["ONCOPROD_DB"] = CAMINHO

import database                          # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'. Abortando.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")

# Critério ÚNICO da §2.5 — o mesmo dos scripts de medição (R4).
import services.molecula_norm as _mn     # noqa: E402
from services.pncp_service import grupos_de_termos, bate_algum_grupo  # noqa: E402

_norm = _mn.norm
_ident = _mn.ident
_e_sal = _mn.e_sal
_e_formulacao = _mn.e_formulacao
_tokens = _mn.tokens_set
_base_lista = _mn.base_lista
_sal_de = _mn.sal_de
_form_de = _mn.form_de
_contiguo = _mn.contiguo
_marcador_farmaceutico = _mn.marcador_farmaceutico
_marcador_diagnostico = _mn.marcador_diagnostico
_eh_excluido = _mn.eh_excluido

# ── D2 (mesmos marcadores do medir_removidos_q2b) ────────────────────────
DOSE = r"\d+(?:[.,]\d+)?\s*(?:MG|MCG|G|ML|UI|IU|%)"
DOSE_NUA = r"(?:DOSAGEM|CONCENTRACAO)\s*[:]\s*\d+(?:[.,]\d+)?"
FORMAS = ["COMPRIMIDO", "CAPSULA", "AMPOLA", "FRASCO-AMPOLA", "FRASCO",
          "POMADA", "XAROPE", "SPRAY", "SOLUCAO INJETAVEL", "INJETAVEL",
          "SOLUCAO P/ INFUSAO", "SOL INJ", "PO LIOFILIZADO", "LIOFILIZADO",
          "SUSPENSAO", "EMULSAO", "COLIRIO", "SERINGA PREENCHIDA", "BOLSA",
          "GOTAS", "SACHE", "CREME", "GEL", "DRAGEA", "SUPOSITORIO",
          "CANETA", "ADESIVO", "ENXAGUATORIO", "LOCAO"]
DIAG = ["DOSAGEM DE", "PESQUISA DE ANTICORPOS", "PESQUISA DE ANTIGENO",
        "DETERMINACAO DE", "REAGENTE PARA DIAGNOSTICO", "EXAME", "SOROLOGIA",
        "ANALISE DE", "AVALIACAO DE", "TAXA DE", "TEMPO DE", "REAGENTE",
        "ANTIHBS", "ANTIHBE", "ANTIHBC", "ANTIDENGUE", "ANTIRUBEOLA",
        "ANTITOXOPLASMA", "ANTICMV", "ANTIHCV", "ANTIHIV", "ANTIHTLV",
        "ANTICORPOS", "ANTIBIOGRAMA", "GASOMETRIA"]


def _farm(n: str) -> bool:
    if re.search(DOSE, n) or re.search(DOSE_NUA, n):
        return True
    ident = _ident(n)
    return any(_ident(f) in ident for f in FORMAS)


def _diag(n: str) -> bool:
    return any(re.search(r"(?<![A-Z0-9])" + re.escape(d) + r"(?![A-Z0-9])",
                         n) for d in DIAG)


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
    return {m for m in todas if not _eh_excluido(m)}


def _corpus():
    """(chave do documento, descricao original) por item do cache."""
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


def _preparar_mol(mol: str):
    grupos = grupos_de_termos(mol)
    norm = _norm(mol)
    if norm in _mn.GENERICOS:
        forma = _mn.GENERICOS[norm]
        return {"raw": mol, "grupos": [grupos_de_termos(forma)[0]] if grupos_de_termos(forma) else [],
                "base": _base_lista(forma), "sal": None, "form": None,
                "e_comb": False, "componentes": [], "generico": True}
    comps = [c for c in re.split(r"[;+]+", norm) if c.strip()]
    e_comb = len(comps) > 1
    return {"raw": mol, "grupos": grupos,
            "base": _base_lista(norm), "sal": _sal_de(norm), "form": _form_de(norm),
            "e_comb": e_comb,
            "componentes": [_base_lista(c) for c in comps if _base_lista(c)],
            "generico": False}


def _preparar_desc(chave: str, desc: str):
    d = _norm(desc)
    return {"chave": chave, "orig": desc, "norm": d, "base": _base_lista(d),
            "sal": _sal_de(d), "form": _form_de(d),
            "farm": _marcador_farmaceutico(d), "diag": _marcador_diagnostico(d)}


def _classificar(m, d):
    """'atual' | 'nova' | 'relacionada' | None"""
    if bate_algum_grupo(d["norm"], m["grupos"]):
        if d["diag"] and not d["farm"]:
            return None
        return "atual"
    if not (d["farm"] or not d["diag"]):
        return None
    if m["generico"]:
        return None
    if m["base"] and _contiguo(m["base"], d["base"]):
        if (m["sal"] and d["sal"] and m["sal"] != d["sal"]) or \
           (m["form"] and d["form"] and m["form"] != d["form"]):
            return "relacionada"
        return "nova"
    return None


def _corpus_removidas():
    """Descrições que a exclusão D2 (diag E não-farm) REMOVE no corpus."""
    conn = db.get_connection()
    try:
        linhas = conn.execute("SELECT itens FROM pncp_itens_cache").fetchall()
    finally:
        conn.close()
    removidas = []
    for (itens_json,) in linhas:
        try:
            lista = json.loads(itens_json)
        except Exception:
            continue
        for it in lista:
            d = str(it.get("descricao") or "").strip()
            if d and _diag(_norm(d)) and not _farm(_norm(d)):
                removidas.append(d)
    return removidas


def main():
    h = hashlib.md5()

    def _linha(s):
        h.update(s.encode("utf-8", "replace"))

    todas = _vocabulario()
    corpus = _corpus()
    print(f"vocabulario (pos exclusao): {len(todas)} | "
          f"corpus: {len(corpus)} itens ({len({c for c, _ in corpus})} documentos)\n")

    mols = [_preparar_mol(m) for m in sorted(todas)]
    descs = [_preparar_desc(c, d) for c, d in corpus]
    cont = {"atual": 0, "nova": 0, "relacionada": 0}
    pares = {"atual": [], "nova": [], "relacionada": []}
    vistos = set()
    for d in descs:
        for m in mols:
            cls = _classificar(m, d)
            if not cls or (d["chave"], m["raw"]) in vistos:
                continue
            vistos.add((d["chave"], m["raw"]))
            cont[cls] += 1
            pares[cls].append((m["raw"], d["orig"]))

    print("pares (documento, molecula) no corpus atual:")
    for k in ("atual", "nova", "relacionada"):
        print(f"  {k:12} {cont[k]:6}")

    rng = random.Random(20260831)
    print(f"\n== ROTULAGEM — amostra 20 de NOVAS (seed 20260831) ==")
    print("decisao ADOTADA em 31/08; revalidar no corpus atual:")
    for mol, desc in rng.sample(pares["nova"], min(20, len(pares["nova"]))):
        s = f"  {mol[:48]:50} | {desc[:90]}"
        print(s)
        _linha(s)

    print(f"\n== ROTULAGEM — amostra 10 de RELACIONADA (seed 20260831) ==")
    print("decisao ADOTADA em 31/08; revalidar no corpus atual:")
    for mol, desc in rng.sample(pares["relacionada"], min(10, len(pares["relacionada"]))):
        s = f"  {mol[:48]:50} | {desc[:90]}"
        print(s)
        _linha(s)

    removidas = _corpus_removidas()
    print(f"\n== ROTULAGEM — amostra 20 REMOVIDAS pela exclusao D2 (seed 20260831) ==")
    print(f"corpus: {len(removidas)} removidas (diag E nao-farm); "
          f"decisao ADOTADA em 31/08; revalidar (falso negativo invisivel):")
    for d in rng.sample(removidas, min(20, len(removidas))):
        s = f"    {d[:110]!r}"
        print(s)
        _linha(s)

    print(f"\nREPRO_HASH (md5 das linhas de amostra acima): {h.hexdigest()}")


if __name__ == "__main__":
    main()
