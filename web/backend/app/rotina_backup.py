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


def ja_rodou_hoje(backend) -> bool | None:
    """True/False; None se não deu para ler a marca (aí não se roda)."""
    hoje = datetime.now().strftime("%Y-%m-%d")
    try:
        return backend.db.get_meta(META_BACKUP, "") == hoje
    except Exception as e:
        logger.warning("Não foi possível ler a marca do backup (%s).", e)
        return None


def executar_backup_diario(backend, manter: int | None = None) -> bool | None:
    """Roda o backup do dia AGORA, na thread de quem chama.

    Devolve None se já rodou hoje (nada a fazer), True em sucesso, False em
    falha. Separado de `iniciar_backup_diario` em 06/10/2026 para o agendador
    (PLANO_ESCALA_100, etapa 2) poder esperar o fim e segurar a trava.
    """
    feito = ja_rodou_hoje(backend)
    if feito is None or feito:
        return None
    hoje = datetime.now().strftime("%Y-%m-%d")
    try:
        import sys
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[3]
        if str(raiz) not in sys.path:
            sys.path.insert(0, str(raiz))
        import backup_auto
        if manter is None:
            manter = backup_auto.MANTER_PADRAO
        ok = backup_auto.rodar(manter=manter)
        # `rodar` devolve 0 (sucesso) ou 1 (falha) — código de saída de
        # script, não booleano. O teste antigo era `ok is False`, e 1 NÃO
        # é False: um backup que falhava marcava o dia como feito, que é
        # exatamente a mentira que esta rotina existe para evitar.
        if ok is False or ok != 0:
            logger.error("BACKUP DIÁRIO FALHOU — o dia NÃO foi marcado; "
                         "a próxima rodada tenta de novo.")
            return False
        backend.db.set_meta(META_BACKUP, hoje)
        logger.info("Backup diário concluído.")
        return True
    except Exception:
        logger.exception("BACKUP DIÁRIO FALHOU — o dia NÃO foi marcado.")
        return False


def iniciar_backup_diario(backend, manter: int | None = None) -> bool:
    """Dispara o backup em segundo plano se ainda não rodou hoje."""
    if ja_rodou_hoje(backend) is not False:
        return False
    threading.Thread(target=executar_backup_diario, args=(backend, manter),
                     daemon=True).start()
    return True
