"""Modo rápido (27/10/2026): o backend serve as telas compiladas quando
SERVIR_TELAS=1. Guarda as três coisas que não podem quebrar:
rota da API nunca vira HTML, rota do React vira index.html, e não se sai
da pasta dist com ../."""
import sys
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "web" / "backend"))
from app.telas import montar_telas  # noqa: E402


@pytest.fixture
def cliente(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>INDEX</html>", encoding="utf-8")
    (tmp_path / "assets" / "index-abc123.js").write_text("x", encoding="utf-8")
    app = fastapi.FastAPI()

    @app.get("/api/health")
    def _h():
        return {"status": "ok"}

    assert montar_telas(app, tmp_path)
    return TestClient(app)


def test_rota_do_react_devolve_index(cliente):
    for u in ("/", "/contratos", "/kpi/processos"):
        r = cliente.get(u)
        assert r.status_code == 200 and "INDEX" in r.text
        assert r.headers["cache-control"] == "no-cache"


def test_api_continua_json(cliente):
    assert cliente.get("/api/health").json() == {"status": "ok"}
    r = cliente.get("/api/nao-existe")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")


def test_assets_com_cache_longo(cliente):
    r = cliente.get("/assets/index-abc123.js")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]


def test_nao_sai_da_pasta_dist(cliente):
    for u in ("/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd"):
        assert "INDEX" in cliente.get(u).text


def test_sem_build_nao_registra_nada(tmp_path):
    app = fastapi.FastAPI()
    assert montar_telas(app, tmp_path / "nada") is False
    assert app.routes == [] or all(getattr(r, "path", "") != "/{caminho:path}" for r in app.routes)


def test_montar_telas_e_a_ultima_coisa_do_main():
    """A rota coringa engoliria qualquer rota registrada depois dela."""
    src = (RAIZ / "web" / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert src.rfind("montar_telas(app)") > src.rfind("include_router(")
    assert src.rfind("montar_telas(app)") > src.rfind("@app.")
