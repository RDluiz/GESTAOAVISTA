"""Agendador das rotinas diárias — processo separado da API.

PLANO_ESCALA_100, etapa 2 (06/10/2026).

Por que existe: as rotinas (varredura do PNCP, Oportunidades, CAPAG, backup,
manutenção do banco) rodavam dentro da API, e só quando ela era reiniciada.
Com a API em mais de um processo (para aguentar 100 usuários), cada processo
disparava tudo de novo. Aqui elas rodam num processo só, num horário fixo,
todo dia — e a trava no banco garante que nada roda em dobro mesmo assim.

Como usar (de dentro de web/backend):
    python agendador.py              # fica de pé; confere a cada 10 min
    python agendador.py --uma-vez    # roda a rodada do dia e sai
                                       (útil no Agendador de Tarefas do Windows)

No .env da raiz:
    AGENDADOR_EXTERNO=1   → a API para de disparar as rotinas no boot
    HORA_ROTINAS=6        → a partir de que hora (0-23) as rotinas do dia rodam

Sem AGENDADOR_EXTERNO=1, a API continua disparando as rotinas no boot e este
processo apenas disputa a mesma trava — nada roda em dobro, mas o certo é
ligar a variável quando o agendador estiver de pé.
"""
import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
if str(AQUI) not in sys.path:
    sys.path.insert(0, str(AQUI))

import app.config  # noqa: E402,F401 — carrega o .env e põe a raiz no sys.path
from app import rotinas  # noqa: E402

logger = logging.getLogger("oncoprod.agendador")
INTERVALO_S = 600


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Agendador das rotinas diárias do GESTÃO A VISTA")
    ap.add_argument("--uma-vez", action="store_true", help="roda a rodada do dia e sai")
    ap.add_argument("--intervalo", type=int, default=INTERVALO_S,
                    help="segundos entre conferências (padrão 600)")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(levelname)-8s | %(name)s - %(message)s")
    from app.deps import get_backend
    b = get_backend()
    if not rotinas.agendador_externo():
        logger.warning("AGENDADOR_EXTERNO não está ligado no .env: a API também dispara as "
                       "rotinas no boot. A trava evita rodar em dobro, mas ligue a variável.")
    logger.info("Agendador de pé. Rotinas do dia a partir das %02d:00.", rotinas.hora_rotinas())

    while True:
        try:
            r = rotinas.rodar_rotinas_do_dia(b)
            if r:
                logger.info("Rodada %s: %s", datetime.now().strftime("%H:%M"),
                            ", ".join(f"{k}={v}" for k, v in r.items()))
        except Exception:
            logger.exception("Rodada do agendador falhou — tenta de novo no próximo intervalo.")
        if args.uma_vez:
            return 0
        time.sleep(max(60, args.intervalo))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
