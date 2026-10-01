"""O arquivo de log recebe os avisos do sistema (01/10/2026).

Os handlers ficavam só em "Oncoprod"; o sistema loga em "oncoprod.*" e
__name__, que não são filhos dele. O arquivo de setembro só tinha a linha de
inicialização — nenhum WARNING jamais chegou lá.
"""
import logging
from pathlib import Path

import logger_service


def _texto():
    return Path(logger_service.logger.log_file).read_text(encoding="utf-8")


def test_log_vai_para_pasta_de_teste_nao_producao():
    raiz = Path(logger_service.__file__).resolve().parent
    assert Path(logger_service.logger.log_dir).resolve() != (raiz / "logs").resolve()


def test_warning_de_oncoprod_minusculo_chega_ao_arquivo():
    logging.getLogger("oncoprod.pncp").warning("SENTINELA_PNCP_123")
    assert "SENTINELA_PNCP_123" in _texto()


def test_warning_de_modulo_por_name_chega_ao_arquivo():
    logging.getLogger("services.titulos_service").warning("SENTINELA_NAME_456")
    assert "SENTINELA_NAME_456" in _texto()


def test_info_do_sistema_entra_info_de_terceiro_nao():
    logging.getLogger("oncoprod.backup").info("SENTINELA_INFO_SIS")
    logging.getLogger("httpx").info("SENTINELA_INFO_TERCEIRO")
    t = _texto()
    assert "SENTINELA_INFO_SIS" in t
    assert "SENTINELA_INFO_TERCEIRO" not in t


def test_sem_linha_duplicada():
    logging.getLogger("oncoprod.x").warning("SENTINELA_DUP_789")
    assert _texto().count("SENTINELA_DUP_789") == 1


def test_eh_logger_do_sistema():
    f = logger_service.eh_logger_do_sistema
    assert f("oncoprod.pncp") and f("Oncoprod") and f("services.x") and f("app.routers.y")
    assert not f("uvicorn.access") and not f("httpx") and not f("appdirs")
