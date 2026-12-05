"""Painel de Regras por órgão e laboratório (11/11/2026).

Trava: carga inicial uma vez só, validação de tipo/CNPJ, desativar não apaga,
escopo do consultor na leitura, e quem pode escrever (admin/supervisor).
Valores esperados saíram de EXECUTAR o código (regra da casa).
"""
import json

import pytest

from services import regras as svc


def _orgao(**k):
    base = dict(orgao="SES AL", uf="al", tipo="INADIMPLENTE", texto="Órgão inadimplente",
                cnpjs="12.200.259/0001-65", termos="SECRETARIA ESTADO SAUDE")
    base.update(k)
    return base


def test_tabelas_nascem_com_a_carga_inicial_e_ela_nao_volta(db_vazio):
    regras = svc.listar_orgaos(db_vazio)
    esperado = len(json.load(open(svc.ARQUIVO_INICIAL, encoding="utf-8"))["orgaos"])
    assert len(regras) == esperado and esperado >= 10
    assert all(r["origem"] == "oncolicita" for r in regras)
    # desativa tudo; forçar o DDL de novo não pode ressuscitar a carga
    for r in regras:
        assert svc.desativar(db_vazio, "regras_orgao", r["id"], "luiz")
    svc.garantir_tabelas(db_vazio, forcar=True)
    assert svc.listar_orgaos(db_vazio) == []
    assert len(svc.listar_orgaos(db_vazio, incluir_inativas=True)) == esperado


def test_salvar_normaliza_uf_e_cnpj_e_registra_quem(db_vazio):
    ok, _, rid = svc.salvar_orgao(db_vazio, _orgao(orgao="ORGAO TESTE"), "luiz")
    assert ok
    r = next(x for x in svc.listar_orgaos(db_vazio) if x["id"] == rid)
    assert r["uf"] == "AL" and r["cnpjs"] == "12200259000165"
    assert r["criado_por"] == "luiz" and r["origem"] == "manual"
    # editar mantém o id e marca quem alterou
    ok, _, rid2 = svc.salvar_orgao(db_vazio, _orgao(id=rid, orgao="ORGAO TESTE", tipo="NAO_COTAR"), "edir")
    r = next(x for x in svc.listar_orgaos(db_vazio) if x["id"] == rid)
    assert rid2 == rid and r["tipo"] == "NAO_COTAR" and r["alterado_por"] == "edir"


def test_recusa_tipo_e_cnpj_invalidos_e_orgao_vazio(db_vazio):
    assert svc.salvar_orgao(db_vazio, _orgao(tipo="QUALQUER"), "x")[0] is False
    ok, msg, _ = svc.salvar_orgao(db_vazio, _orgao(cnpjs="123"), "x")
    assert ok is False and "123" in msg          # diz QUAL está errado, não some com ele
    assert svc.salvar_orgao(db_vazio, _orgao(orgao="  "), "x")[0] is False


def test_consultor_ve_so_as_suas_ufs_e_as_regras_sem_uf(db_vazio):
    svc.salvar_orgao(db_vazio, _orgao(orgao="REGRA GERAL", uf="", cnpjs=""), "x")
    vistos = svc.listar_orgaos(db_vazio, ufs=["PB"])
    assert {r["uf"] for r in vistos} == {"PB", ""}
    assert any(r["orgao"] == "REGRA GERAL" for r in vistos)
    assert svc.listar_orgaos(db_vazio, ufs=[]) == [r for r in vistos if r["uf"] == ""]


def test_laboratorio_salva_e_desativa_sem_apagar(db_vazio):
    # A carga inicial já traz laboratórios (63 em 11/11/2026): o teste usa um
    # nome próprio e conta a diferença, não o total.
    nomes = lambda **k: [r["laboratorio"] for r in svc.listar_laboratorios(db_vazio, **k)]
    antes = len(nomes())
    ok, _, rid = svc.salvar_laboratorio(
        db_vazio, dict(laboratorio="LAB DE TESTE", credenciamento="DOL/SOLUTION", obs="x"), "luiz")
    assert ok and "LAB DE TESTE" in nomes() and len(nomes()) == antes + 1
    assert svc.desativar(db_vazio, "regras_laboratorio", rid, "luiz")
    assert "LAB DE TESTE" not in nomes() and len(nomes()) == antes
    assert "LAB DE TESTE" in nomes(incluir_inativas=True)
    assert svc.desativar(db_vazio, "regras_laboratorio", rid, "luiz") is False   # já estava


def test_rotas_leitura_para_todos_escrita_so_admin_e_supervisor(db_vazio, mapa_isolado):
    fastapi = pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from app.main import app
    from app.deps import get_backend, get_current_user

    class _B:
        class contratos:
            db = db_vazio
    papel = {"role": "consultor", "username": "ana", "setor": "ANA"}
    app.dependency_overrides[get_backend] = lambda: _B()
    app.dependency_overrides[get_current_user] = lambda: papel
    try:
        c = TestClient(app)          # SEM `with`: o lifespan abriria o dados.db real
        r = c.get("/api/regras/orgaos")
        assert r.status_code == 200 and r.json()["pode_editar"] is False
        assert c.post("/api/regras/orgaos", json=_orgao()).status_code == 403
        assert c.post("/api/regras/laboratorios", json={"laboratorio": "X"}).status_code == 403
        papel["role"] = "supervisor"
        r = c.post("/api/regras/orgaos", json=_orgao(orgao="NOVA"))
        assert r.status_code == 200
        assert c.post(f"/api/regras/orgaos/{r.json()['id']}/desativar").status_code == 200
        assert c.post("/api/regras/orgaos", json=_orgao(cnpjs="1")).status_code == 400
    finally:
        app.dependency_overrides.clear()
