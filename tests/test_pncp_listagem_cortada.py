"""Tarefa A1 (10/11/2026): aba PNCP avisa que a lista foi cortada pelo limite.

Prova:
1. `carregar_cruzamentos(db, limite=5)` com 7 linhas devolve `len(df) == 5` e
   `df.attrs["total_sem_limite"] == 7`;
2. Com `limite=7`, `len(df) == 7` e `df.attrs["total_sem_limite"] == 7`;
3. Com filtro `empresa` (caminho pandas), `total_sem_limite` conta depois do
   filtro por empresa e antes do `head(limite)`;
4. Na rota `/api/pncp/cruzamentos`, `truncado` é `True` somente quando
   `total_sem_limite > total`, e `False` quando `total == limite` (Foco 1).
"""
from fastapi.testclient import TestClient

from app.deps import get_backend, get_current_user
from app.main import app
from services import pncp_service as svc
from tests.test_pncp_revarredura import _linha_achado


def _popular_sete(db):
    linhas = [
        _linha_achado(
            numero_item=str(i),
            fornecedor="ONCOPROD DISTRIBUIDORA" if i <= 4 else "OUTRA EMPRESA LTDA",
            cnpj_fornecedor="11111111000111" if i <= 4 else "22222222000122",
        )
        for i in range(1, 8)
    ]
    svc._persistir(db, linhas, [])


def test_carregar_cruzamentos_expoe_total_sem_limite(db_vazio):
    _popular_sete(db_vazio)

    df_cortado = svc.carregar_cruzamentos(db_vazio, limite=5)
    assert len(df_cortado) == 5
    assert df_cortado.attrs["total_sem_limite"] == 7

    df_exato = svc.carregar_cruzamentos(db_vazio, limite=7)
    assert len(df_exato) == 7
    assert df_exato.attrs["total_sem_limite"] == 7


def test_carregar_cruzamentos_total_sem_limite_caminho_empresa(db_vazio):
    _popular_sete(db_vazio)

    df_emp_cortado = svc.carregar_cruzamentos(db_vazio, empresa="ONCOPROD", limite=2)
    assert len(df_emp_cortado) == 2
    assert df_emp_cortado.attrs["total_sem_limite"] == 4

    df_emp_exato = svc.carregar_cruzamentos(db_vazio, empresa="ONCOPROD", limite=4)
    assert len(df_emp_exato) == 4
    assert df_emp_exato.attrs["total_sem_limite"] == 4


def test_rota_cruzamentos_devolve_truncado_e_total_sem_limite(db_vazio, mapa_isolado):
    _popular_sete(db_vazio)

    class _FakeBackend:
        db = db_vazio

    app.dependency_overrides[get_current_user] = lambda: {"username": "admin", "role": "admin"}
    app.dependency_overrides[get_backend] = lambda: _FakeBackend()
    try:
        client = TestClient(app)

        r_cortado = client.get("/api/pncp/cruzamentos?limite=5")
        assert r_cortado.status_code == 200
        corpo = r_cortado.json()
        assert corpo["total"] == 5
        assert corpo["total_sem_limite"] == 7
        assert corpo["truncado"] is True

        # Foco 1: total == limite sem sobra -> truncado é False
        r_exato = client.get("/api/pncp/cruzamentos?limite=7")
        assert r_exato.status_code == 200
        corpo_exato = r_exato.json()
        assert corpo_exato["total"] == 7
        assert corpo_exato["total_sem_limite"] == 7
        assert corpo_exato["truncado"] is False
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_backend, None)
