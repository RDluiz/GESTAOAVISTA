"""
Benchmark da conferência nos itens — P1 (04/09/2026).

Reproduz as MESMAS condições do relato de lentidão (máquina do Luiz):
400 editais do `pncp_itens_cache` (= 56.024 descrições), 60 moléculas do
vocabulário prioritário — 3,36M pares. Compara:

    ANTIGA            a régua da Onda 2.6 (`split` + `all(t in d)`)
    NOVA como estava  `bate_grupo_tolerante` re-normalizando/re-tokenizando
                      a cada par (28x mais lenta — o bug do P1)
    NOVA pré-token.   a mesma régua com palavras pré-calculadas por texto
                      (P1) — tem que ser ~5x mais rápida que a "como estava"
                      e produzir EXATAMENTE os mesmos casamentos

Aceites do P1:
  1. tempo da régua nova pré-tokenizada <= 7s (o relato mediu 28,06s);
  2. o número de casamentos continua EXATAMENTE o mesmo das duas novas
     (873 no relato — pode variar com o banco, mas as duas novas têm que
     bater entre si);
  3. semântica intocada: nada de tolerância, exceção ou MIN_TOKEN mudado.

USO:
    python scripts/benchmark_conferencia.py [n_editais] [n_moleculas]
    (padrão: 400 editais / 60 moléculas — o mesmo do relato)
"""
import json
import os
import sqlite3
import sys
import time

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

from services import pncp_service as _svc  # noqa: E402
from services.pncp_service import (   # noqa: E402
    _norm, grupos_de_uma_molecula, bate_grupo_tolerante,
)

CAMINHO = os.environ.get("ONCOPROD_DB") or os.path.join(_RAIZ, "dados.db")


def _regra_antiga(molecula: str, descricoes: list) -> bool:
    """A conferência como era antes da onda: split + substring exata."""
    alvo = molecula.split()
    return any(alvo and all(t in d for t in alvo) for d in descricoes)


def main():
    n_editais = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    n_mol = int(sys.argv[2]) if len(sys.argv) > 2 else 60

    conn = sqlite3.connect(CAMINHO)
    conn.row_factory = sqlite3.Row
    try:
        linhas = conn.execute(
            "SELECT itens FROM pncp_itens_cache ORDER BY coletado_em "
            "LIMIT ?", (n_editais,)).fetchall()
        mols = [r[0] for r in conn.execute(
            "SELECT DISTINCT molecula FROM produtos_prioritarios "
            "WHERE monitorar = 1 AND TRIM(COALESCE(molecula,'')) <> '' "
            "ORDER BY molecula LIMIT ?", (n_mol,))]
    finally:
        conn.close()

    editais = []
    for r in linhas:
        try:
            # 10/11/2026: a coluna pode estar comprimida.
            itens = json.loads(_svc.desempacotar_itens(r["itens"]))
        except (TypeError, ValueError):
            continue
        descs = [_norm(i.get("descricao")) for i in (itens or [])]
        if descs:
            editais.append(descs)
    n_desc = sum(len(d) for d in editais)
    print(f"editais: {len(editais)} | descrições: {n_desc} | "
          f"moléculas: {len(mols)} | pares: {len(editais) * len(mols)}")

    grupos_por_mol = {m: grupos_de_uma_molecula(m) for m in mols}

    # ── ANTIGA ────────────────────────────────────────────────────────────
    t0 = time.perf_counter()
    casa_antiga = 0
    for descricoes in editais:
        for m in mols:
            if _regra_antiga(m, descricoes):
                casa_antiga += 1
    t_antiga = time.perf_counter() - t0
    print(f"\nANTIGA            : {t_antiga:6.2f}s  ({casa_antiga} casamentos)")

    # ── NOVA "como estava" (re-normaliza e re-tokeniza a cada par) ────────
    t0 = time.perf_counter()
    casa_nova1 = 0
    for descricoes in editais:
        for m in mols:
            grupos = grupos_por_mol[m]
            if grupos and any(bate_grupo_tolerante(d, grupos)
                              for d in descricoes):
                casa_nova1 += 1
    t_nova1 = time.perf_counter() - t0
    print(f"NOVA como estava : {t_nova1:6.2f}s  ({casa_nova1} casamentos)")

    # ── NOVA pré-tokenizada (P1) — pré-tokeniza por descrição, uma vez ────
    def _preparar(texto_norm: str):
        return (texto_norm,
                __import__("re").findall(r"[A-Z0-9]+", texto_norm),
                __import__("re").findall(r"[A-Z0-9]+(?:-[A-Z0-9]+)*",
                                         texto_norm))

    t0 = time.perf_counter()
    casa_nova2 = 0
    for descricoes in editais:
        preparadas = [_preparar(d) for d in descricoes]
        for m in mols:
            grupos = grupos_por_mol[m]
            if not grupos:
                continue
            if any(bate_grupo_tolerante(
                    tt[0], grupos, palavras=tt[1], palavras_h=tt[2],
                    ja_normalizado=True) for tt in preparadas):
                casa_nova2 += 1
    t_nova2 = time.perf_counter() - t0
    print(f"NOVA pré-tokeniz.: {t_nova2:6.2f}s  ({casa_nova2} casamentos)")

    # ── Verdicto ──────────────────────────────────────────────────────────
    print("\n== VEREDITO ==")
    ok = True
    if casa_nova1 != casa_nova2:
        print(f"FALHA: casamentos divergem entre as duas novas "
              f"({casa_nova1} != {casa_nova2})")
        ok = False
    if t_nova2 > 7.0:
        print(f"FALHA: pré-tokenizada em {t_nova2:.2f}s > 7s (aceite 1)")
        ok = False
    if ok:
        print(f"OK: {casa_nova2} casamentos idênticos; {t_nova2:.2f}s <= 7s; "
              f"{t_nova2 / t_nova1:.1f}x mais rápida que 'como estava'")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
