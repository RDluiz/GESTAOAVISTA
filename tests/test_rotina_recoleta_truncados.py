"""Tarefa A2 (10/11/2026): recoleta dos itens truncados dentro da rotina diária.

Prova:
1. `varredura_pncp(b)` chama `recoletar_itens_truncados(b.db, limite=50)` DEPOIS
   da varredura;
2. Se `recoletar_itens_truncados` levantar exceção (ex.: `RuntimeError`),
   `varredura_pncp(b)` captura, loga e ainda devolve `True` (Foco 2).
"""
from app import rotinas
from app.routers import pncp as pncp_router
from services import pncp_service


class _FakeBackend:
    def __init__(self, db):
        self.db = db


def test_varredura_pncp_chama_recoleta_depois_com_limite_50(db_vazio, monkeypatch):
    ordem = []
    args_recoleta = {}

    def fake_iniciar(b, *a, **kw):
        ordem.append("varredura")
        return True

    def fake_esperar(m, *a, **kw):
        ordem.append("esperar_fim")

    def fake_recoletar(db, limite=100, ativo=None):
        ordem.append("recoleta")
        args_recoleta["db"] = db
        args_recoleta["limite"] = limite
        return {"ok": True, "marcadas": 3, "total": 3, "recoletadas": 3, "falhas": 0}

    monkeypatch.setattr(pncp_router, "iniciar_varredura_automatica", fake_iniciar)
    monkeypatch.setattr(rotinas, "_esperar_fim", fake_esperar)
    monkeypatch.setattr(pncp_service, "recoletar_itens_truncados", fake_recoletar)

    b = _FakeBackend(db_vazio)
    assert rotinas.varredura_pncp(b) is True
    assert ordem == ["varredura", "esperar_fim", "recoleta"]
    assert args_recoleta == {"db": db_vazio, "limite": 50}


def test_varredura_pncp_nao_cai_se_recoleta_levantar_excecao(db_vazio, monkeypatch):
    monkeypatch.setattr(pncp_router, "iniciar_varredura_automatica", lambda b, *a, **kw: True)
    monkeypatch.setattr(rotinas, "_esperar_fim", lambda m, *a, **kw: None)
    chamou = []

    def boom(db, limite=100, ativo=None):
        chamou.append(limite)
        raise RuntimeError("PNCP fora do ar")

    monkeypatch.setattr(pncp_service, "recoletar_itens_truncados", boom)

    b = _FakeBackend(db_vazio)
    # Foco 2: PNCP fora do ar na recoleta não derruba a rotina diária
    assert rotinas.varredura_pncp(b) is True
    assert chamou == [50]
