"""Mede UMA rodada da prospecção nacional antes de ligá-la no agendador (18/11/2026).

Roda `prospeccao_service.varrer` com N moléculas (padrão 20) em TODO o Brasil,
do mesmo jeito que a rotina `prospeccao_nacional` faria, e mostra tempo,
achados e se abortou. Os achados são gravados normalmente (é a busca real).

USO (no Windows, na pasta do sistema, com o sistema aberto ou fechado):
    python scripts\\medicoes\\medir_prospeccao_nacional.py
    python scripts\\medicoes\\medir_prospeccao_nacional.py --n 40

Depois, no .env: PROSPECCAO_NACIONAL_POR_RODADA=<quantas cabem em ~2 h>
(a trava da rotina é de 6 h; o agendador confere a cada 10 min).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    a = ap.parse_args(argv)
    import database
    from services import prospeccao_service as PS
    db = database.DatabaseManager()
    alvos = sorted({m for f in (PS.FONTE_CONTRATOS, PS.FONTE_PRIORITARIOS)
                    for m in (PS.moleculas_de(db, f, None, limite=10**9) or []) if m})
    lote = alvos[:a.n]
    print(f"{len(alvos)} moléculas no rodízio; medindo {len(lote)} em todo o Brasil…", flush=True)
    t0 = time.time()
    r = PS.varrer(db, moleculas=lote, ufs=None,
                  progresso=lambda msg, at, tot: print(f"  [{time.time() - t0:5.0f}s] {msg}", flush=True))
    dt = time.time() - t0
    print(f"\nok={r.get('ok')} abortado={r.get('abortado')} achados={r.get('achados')} "
          f"em {dt:.0f}s ({dt / max(1, len(lote)):.1f}s por molécula)")
    if r.get("erro") or r.get("motivo_aborto"):
        print("motivo:", r.get("erro") or r.get("motivo_aborto"))
    por_rodada = int(2 * 3600 / max(1.0, dt / max(1, len(lote))))
    print(f"\nSugestão: PROSPECCAO_NACIONAL_POR_RODADA={min(por_rodada, len(alvos))} "
          f"(~2 h por rodada; o rodízio inteiro leva {len(alvos) / max(1, min(por_rodada, len(alvos))):.0f} rodadas)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
