"""A importação de contratos não pode falhar nem esperar a reconstrução.

Ajuste 6 de 28/10/2026: a reconstrução do cruzamento/preços/rateio roda em
BackgroundTasks, depois do commit e da resposta, com a trava das rotinas e o
lock de escrita. Se ela levantar, a importação conclui e o cruzamento fica
desatualizado.
"""
import threading
from io import BytesIO

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import trava_rotina
from app.deps import get_backend, require_admin
from app.main import app
from services.dados_publicos import cruzamento


class _FakeDB:
    _write_lock = threading.RLock()

    def salvar_dataframe(self, *a, **k):
        return None

    def set_meta(self, *a, **k):
        return None


class _FakeContratosDB:
    def inserir_contratos(self, df, ano_minimo=None):
        return True, "ok"


class _FakeContratos:
    db = _FakeContratosDB()


class _FakeBackend:
    db = _FakeDB()
    contratos = _FakeContratos()


@pytest.fixture
def cliente(monkeypatch):
    chamou = {"rebuild": False}

    def boom(db):
        chamou["rebuild"] = True
        raise RuntimeError("falha proposital na reconstrução")

    monkeypatch.setattr(cruzamento, "reconstruir", boom)
    monkeypatch.setattr(trava_rotina, "reivindicar", lambda *a, **k: True)
    monkeypatch.setattr(trava_rotina, "liberar", lambda *a, **k: None)
    app.dependency_overrides[require_admin] = lambda: {"role": "admin"}
    app.dependency_overrides[get_backend] = lambda: _FakeBackend()
    try:
        yield TestClient(app), chamou
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_backend, None)


def test_importacao_conclui_quando_reconstrucao_levanta(cliente):
    client, chamou = cliente
    bio = BytesIO()
    pd.DataFrame({"CONTRATO": ["1"], "CNPJ": ["00.000.000/0001-00"],
                  "VIGENCIA": ["2027-01-01"]}).to_excel(bio, index=False)
    bio.seek(0)
    r = client.post(
        "/api/importar/contratos",
        files={"file": ("contratos.xlsx", bio.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    # o TestClient executa a BackgroundTask antes de retornar; ela foi
    # chamada e a exceção foi engolida pelo wrapper seguro
    assert chamou["rebuild"] is True
