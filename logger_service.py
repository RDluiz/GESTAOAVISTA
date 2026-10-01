"""
Serviço centralizado de logging para o sistema GESTÃO A VISTA.
"""
import logging
import os
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from functools import wraps


def _get_runtime_dir() -> Path:
    cwd = Path.cwd()
    if (cwd / "config.json").exists():
        return cwd
    if getattr(sys, "frozen", False):
        try:
            return Path(sys.executable).resolve().parent
        except Exception:
            return cwd
    return Path(__file__).resolve().parent


def _limpar_logs_antigos(log_dir: Path, dias_manter: int = 30):
    """Remove arquivos de log com mais de `dias_manter` dias."""
    try:
        corte = datetime.now() - timedelta(days=dias_manter)
        for f in log_dir.glob("sistema_*.log"):
            try:
                # Extrai data do nome do arquivo: sistema_YYYYMMDD.log
                data_str = f.stem.split("_")[-1]
                data_arquivo = datetime.strptime(data_str, "%Y%m%d")
                if data_arquivo < corte:
                    f.unlink()
            except (ValueError, IndexError, OSError):
                pass
    except Exception:
        pass


# Prefixos dos loggers do PRÓPRIO sistema — entram no log a partir de INFO.
# Qualquer outro (bibliotecas) só a partir de WARNING, para não afogar o
# arquivo com o INFO do uvicorn/httpx.
PREFIXOS_SISTEMA = ("oncoprod", "services", "app", "database", "backup_auto",
                    "parsers_service", "statistics_service", "audit_gate",
                    "logger_service", "pncp_api", "__main__")


def eh_logger_do_sistema(nome: str) -> bool:
    n = (nome or "").lower()
    return any(n == p or n.startswith(p + ".") for p in PREFIXOS_SISTEMA)


class _FiltroSistema(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        return eh_logger_do_sistema(record.name)


class LoggerService:
    """Serviço centralizado de logging para o sistema."""

    _instance = None
    _handlers_setup = False
    # O sistema roda várias threads (importação de Outlook, varredura PNCP,
    # recálculo de hashes na subida da API). Sem o lock, duas threads podiam
    # passar pelo `if _instance is None` ao mesmo tempo e cada uma rodar
    # `_setup()` — o resultado era handler de arquivo duplicado e cada linha
    # de log gravada duas vezes.
    _lock = threading.Lock()

    def __new__(cls):
        # Double-checked locking: o teste rápido sem lock cobre o caso comum
        # (instância já existe), e o lock só é pago na primeira criação.
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    inst = super(LoggerService, cls).__new__(cls)
                    inst._setup()
                    # Só publica em _instance DEPOIS de _setup() concluído —
                    # senão outra thread poderia pegar um logger meio pronto.
                    cls._instance = inst
        return cls._instance

    def _setup(self):
        # ONCOPROD_LOG_DIR permite desviar os logs (a suíte de testes usa isso
        # para NÃO escrever na pasta logs/ de produção — até 01/10/2026 cada
        # rodada do pytest gravava "Logging Inicializado" no log do dia).
        dir_env = os.environ.get("ONCOPROD_LOG_DIR", "").strip()
        self.log_dir = Path(dir_env) if dir_env else _get_runtime_dir() / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)

        # Limpa logs antigos (>30 dias) uma vez por dia
        _limpar_logs_antigos(self.log_dir, dias_manter=30)

        self.log_file = self.log_dir / f"sistema_{datetime.now().strftime('%Y%m%d')}.log"
        self.logger = logging.getLogger("Oncoprod")
        self.logger.setLevel(logging.INFO)

        # LOG CEGO (corrigido em 01/10/2026): os handlers ficavam só no logger
        # "Oncoprod" (O maiúsculo). O sistema inteiro loga em "oncoprod.*"
        # (minúsculo) e em getLogger(__name__) ("services.pncp_service",
        # "app.routers..."), que NÃO são filhos de "Oncoprod" — nomes de logger
        # diferenciam maiúsculas. Resultado: nenhum WARNING/ERROR dos serviços
        # (data suspeita, lista truncada, Excel serial, falha de backup)
        # chegava ao arquivo; os logs de setembro só tinham esta linha de
        # inicialização. Agora os handlers ficam na RAIZ, com um filtro:
        # loggers do sistema entram a partir de INFO, os de terceiros
        # (uvicorn, httpx...) só a partir de WARNING.
        if not LoggerService._handlers_setup:
            fmt = logging.Formatter('%(asctime)s | %(levelname)-8s | %(name)s - %(message)s')
            filtro = _FiltroSistema()

            fh = logging.FileHandler(self.log_file, encoding='utf-8', mode='a')
            fh.setFormatter(fmt)
            fh.addFilter(filtro)

            sh = logging.StreamHandler(sys.stdout)
            sh.setFormatter(fmt)
            sh.addFilter(filtro)

            raiz = logging.getLogger()
            if raiz.level > logging.INFO or raiz.level == logging.NOTSET:
                raiz.setLevel(logging.INFO)
            raiz.addHandler(fh)
            raiz.addHandler(sh)
            LoggerService._handlers_setup = True

        self.logger.info("Sistema de Logging Inicializado.")

    def info(self, msg):
        self.logger.info(msg)

    def error(self, msg, exc_info=False):
        self.logger.error(msg, exc_info=exc_info)

    def warning(self, msg):
        self.logger.warning(msg)

    @staticmethod
    def log_error(func):
        """Decorador para capturar e logar erros em métodos."""

        @wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                LoggerService().error(f"Falha em {func.__name__}: {str(e)}")
                raise
        return wrapper


# Singleton global
logger = LoggerService()
