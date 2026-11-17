"""Medição de tempo por rota (P1 da varredura de 10/11/2026).

Não havia NENHUMA medição: os logs não diziam o que era lento, e toda conversa
sobre desempenho era palpite. O middleware loga uma linha quando a rota passa
do limite (padrão 1000 ms; `LOG_ROTA_LENTA_MS`, 0 desliga).
"""
import logging
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.middleware_tempo import TempoMiddleware


def _app(limite_ms):
    app = FastAPI()
    app.add_middleware(TempoMiddleware, limite_ms=limite_ms)

    @app.get("/api/lenta")
    def lenta():
        time.sleep(0.05)
        return {"ok": True}

    @app.get("/api/rapida")
    def rapida():
        return {"ok": True}
    return app


def test_rota_acima_do_limite_gera_uma_linha_com_rota_e_ms(caplog):
    with caplog.at_level(logging.WARNING, logger="oncoprod.tempo"):
        assert TestClient(_app(10)).get("/api/lenta?uf=PB").status_code == 200
    linhas = [r.getMessage() for r in caplog.records if r.name == "oncoprod.tempo"]
    assert len(linhas) == 1
    assert "GET /api/lenta" in linhas[0] and " ms" in linhas[0] and "200" in linhas[0]
    assert "uf=PB" not in linhas[0], "querystring fica fora do log (pode ter nome de cliente)"


def test_rota_rapida_nao_gera_linha(caplog):
    with caplog.at_level(logging.WARNING, logger="oncoprod.tempo"):
        TestClient(_app(1000)).get("/api/rapida")
    assert not [r for r in caplog.records if r.name == "oncoprod.tempo"]


def test_limite_zero_desliga(caplog):
    with caplog.at_level(logging.WARNING, logger="oncoprod.tempo"):
        TestClient(_app(0)).get("/api/lenta")
    assert not [r for r in caplog.records if r.name == "oncoprod.tempo"]


def test_main_registra_o_middleware():
    from pathlib import Path
    main = (Path(__file__).resolve().parent.parent / "web" / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert "TempoMiddleware" in main


def test_tarefa_em_segundo_plano_nao_entra_na_conta(caplog):
    """17/11/2026: o POST /pncp/varrer aparecia com 702 s porque o relógio
    incluía as BackgroundTasks — a resposta já tinha saído na hora."""
    from fastapi import BackgroundTasks

    app = FastAPI()
    app.add_middleware(TempoMiddleware, limite_ms=100)

    @app.post("/api/dispara")
    def dispara(bg: BackgroundTasks):
        bg.add_task(time.sleep, 0.3)
        return {"ok": True}

    with caplog.at_level(logging.WARNING, logger="oncoprod.tempo"):
        assert TestClient(app).post("/api/dispara").status_code == 200
    assert not [r for r in caplog.records if r.name == "oncoprod.tempo"]
