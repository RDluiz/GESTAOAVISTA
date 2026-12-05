"""Linha do tempo de um item do Processos KPI, aberta de qualquer aba (12/11/2026).

Pedido do Luiz: clicar no item e ver tudo o que aconteceu com ele na planilha.
Trava: checklist + proposta do mesmo item juntos; marcos (datas da planilha)
e mudanças (kpi_mudancas) em ordem; eventos iguais de vários itens viram um;
alvo por checklist inteiro e por item de contrato; setor aplicado (item de
fora some e a resposta diz por quê); e a rota antiga /mudancas/item, que
devolvia qualquer chave sem olhar o setor.

Valores esperados tirados da execução das funções (testes de caracterização).
"""
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

from services import kpi_linha_tempo as LT
from services import kpi_processos as K
from tests.test_kpi_processos import DB, _linha_cl, _linha_pr, _xlsx

RAIZ = Path(__file__).resolve().parents[1]
FRONT = RAIZ / "web" / "frontend" / "src"


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _dia(db, tmp_path, dia, cl, pr):
    return K.importar_arquivo(db, _xlsx(tmp_path / f"KPI PROCESSOS {dia}.10.2026.xlsx", cl, pr))


def _cl(cod, seq="01", item="01287", **kw):
    return _linha_cl(**{"Código": cod, "Seq.": seq, "ID Item": item, "Cliente": f"CLIENTE {cod}", **kw})


def _carregar_dois_dias(db, tmp_path):
    """Checklist 100 com dois itens; a proposta 7995 é do item seq 01."""
    cl = [_cl(100, "01", "01287", **{"Status Checklist": "Solicitado"}), _cl(100, "02", "04386")]
    pr = [_linha_pr(**{"Status Item": "Cadastro Proposta"})]
    _dia(db, tmp_path, "22", cl, pr)
    cl2 = [_cl(100, "01", "01287", **{"Status Checklist": "Proposta"}), _cl(100, "02", "04386")]
    pr2 = [_linha_pr(**{"Status Item": "Ganho", "Data Homolog.": datetime(2026, 10, 23)})]
    _dia(db, tmp_path, "23", cl2, pr2)


def _so(r):
    return [(e["data"], e["aba"], e["tipo"], e.get("campo"), e.get("de"), e.get("para"), len(e["chaves"]))
            for e in r["eventos"]]


def test_proposta_traz_o_checklist_do_mesmo_item(db, tmp_path):
    _carregar_dois_dias(db, tmp_path)
    r = LT.linha_do_tempo(db, aba="pr", chave="7995|1|1287", hoje="2026-11-12")
    assert r["motivo"] is None
    # só o item da mesma sequência (01) — o seq 02 do mesmo checklist fica de fora
    assert [(i["aba"], i["chave"]) for i in r["itens"]] == [("cl", "100|1|1287"), ("pr", "7995|1|1287")]
    assert _so(r) == [
        ("2024-09-27", "cl", "marco", "data_lancamento", None, None, 1),
        ("2026-01-16", "pr", "marco", "data_sessao", None, None, 1),
        ("2026-01-22", "cl", "marco", "data_abertura", None, None, 1),
        ("2026-10-23", "cl", "alterado", "status_checklist", "Solicitado", "Proposta", 1),
        ("2026-10-23", "pr", "marco", "data_homolog", None, None, 1),
        ("2026-10-23", "pr", "alterado", "status_item", "Cadastro Proposta", "Ganho", 1),
    ]
    # a homologação preenchida (vazio → data) não se repete como mudança: já é o marco
    assert not any(e["campo"] == "data_homolog" and e["tipo"] == "alterado" for e in r["eventos"])
    assert r["eventos"][1]["hora"] == "08:30"          # hora da sessão vem da própria data
    # o mesmo resultado abrindo pelo checklist
    r2 = LT.linha_do_tempo(db, aba="cl", chave="100|1|1287", hoje="2026-11-12")
    assert _so(r2) == _so(r)


def test_checklist_inteiro_junta_eventos_iguais(db, tmp_path):
    _carregar_dois_dias(db, tmp_path)
    r = LT.linha_do_tempo(db, codigo="100", hoje="2026-11-12")
    assert len(r["itens"]) == 3                 # 2 itens de checklist + 1 de proposta
    lanc = [e for e in r["eventos"] if e.get("campo") == "data_lancamento"]
    assert len(lanc) == 1 and sorted(lanc[0]["chaves"]) == ["100|1|1287", "100|2|4386"]
    # "100.0" ou "0100" (como vem de outras telas) é o mesmo checklist
    assert len(LT.linha_do_tempo(db, codigo="0100")["itens"]) == 3


def test_futuro_marcado_como_previsto(db, tmp_path):
    _carregar_dois_dias(db, tmp_path)
    r = LT.linha_do_tempo(db, aba="cl", chave="100|1|1287", hoje="2026-01-20")
    fut = {e["campo"]: e["futuro"] for e in r["eventos"] if e["tipo"] == "marco"}
    assert fut == {"data_lancamento": False, "data_sessao": False, "data_abertura": True, "data_homolog": True}


def test_alvo_por_item_de_contrato(db, tmp_path):
    _carregar_dois_dias(db, tmp_path)
    c = sqlite3.connect(db.p)
    c.execute("CREATE TABLE contratos (id INTEGER PRIMARY KEY, cnpj TEXT, processo TEXT, item TEXT)")
    c.execute("INSERT INTO contratos VALUES (1, '07.954.571/0001-04', '024001.024268/2024-71', '1287.0')")
    c.execute("INSERT INTO contratos VALUES (2, '07954571000104', '24001.024268/2024-71', '999')")
    c.commit(); c.close()
    r = LT.linha_do_tempo(db, contrato_id=1)
    assert [i["chave"] for i in r["itens"]] == ["100|1|1287", "7995|1|1287"]
    assert LT.linha_do_tempo(db, contrato_id=2)["motivo"] == "nao_encontrado"
    assert LT.linha_do_tempo(db, contrato_id=3)["motivo"] == "nao_encontrado"


def test_setor_esconde_e_explica(db, tmp_path):
    _carregar_dois_dias(db, tmp_path)
    so_sp = lambda df, col_uf, *a, **k: df[df[col_uf] == "SP"]   # noqa: E731 — os itens são do CE
    r = LT.linha_do_tempo(db, aba="cl", chave="100|1|1287", filtrar=so_sp)
    assert r["motivo"] == "fora_do_setor" and r["itens"] == [] and r["eventos"] == []
    assert LT.linha_do_tempo(db, aba="cl", chave="nao|existe")["motivo"] == "nao_encontrado"


def test_checklist_grande_avisa_o_corte(db, tmp_path, monkeypatch):
    _carregar_dois_dias(db, tmp_path)
    monkeypatch.setattr(LT, "MAX_ITENS", 1)
    r = LT.linha_do_tempo(db, codigo="100")
    assert r["cortado"] is True and r["n_itens_total"] == 3
    assert [i["chave"] for i in r["itens"]] == ["100|1|1287", "7995|1|1287"]


# ── Rotas ──────────────────────────────────────────────────────────────────

@pytest.fixture
def cliente(db, tmp_path):
    if not os.environ.get("SECRET_KEY"):
        pytest.skip("sem SECRET_KEY o app não importa")
    sys.path.insert(0, str(RAIZ / "web" / "backend"))
    from fastapi.testclient import TestClient
    from app.main import app
    from app.deps import get_backend, get_current_user

    _carregar_dois_dias(db, tmp_path)

    class _Backend:
        pass
    b = _Backend(); b.db = db
    usuario = {"u": {"role": "admin", "sub": "admin"}}
    app.dependency_overrides[get_backend] = lambda: b
    app.dependency_overrides[get_current_user] = lambda: usuario["u"]
    try:
        yield TestClient(app), usuario     # sem `with`: o lifespan abriria o dados.db real
    finally:
        app.dependency_overrides.pop(get_backend, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_rota_linha_do_tempo_e_setor(cliente, mapa_isolado):
    tc, usuario = cliente
    assert tc.get("/api/kpi/linha_do_tempo").status_code == 422
    r = tc.get("/api/kpi/linha_do_tempo", params={"aba": "pr", "chave": "7995|1|1287"}).json()
    assert len(r["itens"]) == 2 and r["motivo"] is None
    assert len(tc.get("/api/kpi/mudancas/item", params={"aba": "cl", "chave": "100|1|1287"}).json()) == 1
    # consultor de setor não cadastrado: fail-closed — não vê o item nem pela rota antiga
    usuario["u"] = {"role": "consultor", "sub": "x", "setor": "SETOR_QUE_NAO_EXISTE_TESTE"}
    r = tc.get("/api/kpi/linha_do_tempo", params={"aba": "pr", "chave": "7995|1|1287"}).json()
    assert r["motivo"] == "fora_do_setor" and r["itens"] == []
    assert tc.get("/api/kpi/mudancas/item", params={"aba": "cl", "chave": "100|1|1287"}).json() == []


# ── Telas: cada aba abre o painel com o alvo certo ─────────────────────────

def _ler(rel):
    return (FRONT / rel).read_text(encoding="utf-8")


def test_telas_abrem_a_linha_do_tempo_em_todas_as_abas():
    pag = _ler("pages/KpiProcessosPage.jsx")
    assert "<LinhaDoTempoProvider>" in pag and "</LinhaDoTempoProvider>" in pag
    painel = _ler("components/KpiPainel.jsx")
    abas = _ler("components/KpiAbas.jsx")
    esperado = [
        (painel, "abrir({ aba: 'cl', chave: x.chave })"),       # Checklist
        (painel, "abrir({ aba: 'pr', chave: x.chave })"),       # Proposta
        (abas, "abrir({ aba: 'cl', chave: i.chave })"),         # Dispensas: DL ganha sem venda
        (abas, "abrir({ codigo: r.codigo_checklist })"),        # Não captados (quando casou)
        (abas, "abrir({ contrato_id: r.id })"),                 # Contratos e vendas: saldo a vencer
        (abas, "abrir({ codigo: x.codigo })"),                  # Dispensas: andamento no PNCP
        (abas, "abrir({ aba: x.aba, chave: x.chave })"),        # Histórico
    ]
    for txt, trecho in esperado:
        assert trecho in txt, trecho
    # a linha clicável não rouba o clique de botão/link (motivo, conferir, decisão)
    lt = _ler("components/KpiLinhaDoTempo.jsx")
    assert re.search(r"closest\('button, a, input, select, textarea, label, form'\)", lt)
    # o painel antigo, espremido na coluna, saiu
    assert "function LinhaDoTempo(" not in abas
    assert "getKpiLinhaDoTempo = (params) => api.get('/kpi/linha_do_tempo'" in _ler("api/kpi.js")
