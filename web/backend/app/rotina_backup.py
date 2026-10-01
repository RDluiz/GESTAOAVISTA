"""Backup diário disparado pelo próprio app.

POR QUE EXISTE: `backup_auto.py` é um script solto, feito para um agendador
externo do Windows. Ele parou em **11/08/2026** e ninguém percebeu por um mês —
nada no sistema dependia dele para funcionar, então o silêncio não custava nada
até o dia em que fosse preciso restaurar. `Backups/status.json` registrava
`ultimo_sucesso: 2026-08-11T11:14:29` e `ultima_falha: null`: não falhou,
simplesmente deixou de ser chamado.

A disciplina aqui é a mesma das outras rotinas diárias (PNCP, Oportunidades,
CAPAG), com uma diferença deliberada: **o dia só é marcado depois do sucesso**.
Backup que falha e marca o dia como feito é pior do que backup nenhum, porque
mente no `status.json`.
"""
import logging
import threading
from datetime import datetime

logger = logging.getLogger("oncoprod.backup")

META_BACKUP = "backup_ultimo_dia"


def iniciar_backup_diario(backend, manter: int = 14) -> bool:
    """Dispara o backup em segundo plano se ainda não rodou hoje."""
    hoje = datetime.now().strftime("%Y-%m-%d")
    try:
        if backend.db.get_meta(META_BACKUP, "") == hoje:
            return False
    except Exception as e:
        logger.warning("Não foi possível ler a marca do backup (%s).", e)
        return False

    def _rodar():
        try:
            import sys
            from pathlib import Path
            raiz = Path(__file__).resolve().parents[3]
            if str(raiz) not in sys.path:
                sys.path.insert(0, str(raiz))
            import backup_auto
            ok = backup_auto.rodar(manter=manter)
            # `rodar` devolve 0 (sucesso) ou 1 (falha) — código de saída de
            # script, não booleano. O teste antigo era `ok is False`, e 1 NÃO
            # é False: um backup que falhava marcava o dia como feito, que é
            # exatamente a mentira que esta rotina existe para evitar.
            if ok is False or ok != 0:
                logger.error("BACKUP DIÁRIO FALHOU — o dia NÃO foi marcado; "
                             "o próximo boot tenta de novo.")
                return
            backend.db.set_meta(META_BACKUP, hoje)
            logger.info("Backup diário concluído.")
        except Exception:
            logger.exception("BACKUP DIÁRIO FALHOU — o dia NÃO foi marcado.")

    threading.Thread(target=_rodar, daemon=True).start()
    return True
