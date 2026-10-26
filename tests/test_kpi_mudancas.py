"""Histórico de mudanças do KPI (kpi_processos._gravar_aba → kpi_mudancas).

Pedido do Luiz (26/10/2026): "um dia pode estar como solicitado, e no outro
aparecer como negado" — antes a linha era atualizada e o valor anterior se
perdia. Três dias de planilha simulados.
"""
import sqlite3

from services import kpi_mudancas as MUD
from services import kpi_processos as K
from tests.test_kpi_processos import DB, _linha_cl, _linha_pr, _xlsx

import pytest


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _cl(cod, status="Solicitado", **kw):
    return _linha_cl(**{"Código": cod, "Status Checklist": status, "Cliente": f"CLIENTE {cod}", **kw})


def _dia(db, tmp_path, dia, cl, pr):
    return K.importar_arquivo(db, _xlsx(tmp_path / f"KPI PROCESSOS {dia}.10.2026.xlsx", cl, pr))


def _hist(db):
    c = sqlite3.connect(db.p)
    try:
        return c.execute("SELECT carga_id, aba, chave, tipo, campo, de, para FROM kpi_mudancas ORDER BY id").fetchall()
    finally:
        c.close()


def test_tres_dias_de_planilha(db, tmp_path):
    pr = [_linha_pr(**{"Checklist Origem": 100.0, "Status Item": "Cadastro Proposta"})]
    # dia 1: primeira carga — 4 itens, nada vai para o histórico (seria tudo "novo")
    r1 = _dia(db, tmp_path, "22", [_cl(100), _cl(101), _cl(102), _cl(103)], pr)
    assert r1["resultado"]["cl"]["historico"] == 0 and _hist(db) == []

    # dia 2: 101 negado, valor do 102 muda, 103 some, 104 entra; proposta ganha
    pr2 = [_linha_pr(**{"Checklist Origem": 100.0, "Status Item": "Ganho", "Valor Final": "999,90"})]
    r2 = _dia(db, tmp_path, "23", [_cl(100), _cl(101, "Negado"), _cl(102, **{"Valor Total": "2000"}), _cl(104)], pr2)
    h = {(a, t, c, d, p) for _, a, _, t, c, d, p in _hist(db)}
    assert ("cl", "alterado", "status_checklist", "Solicitado", "Negado") in h
    assert ("cl", "alterado", "valor_total", "1573351.64", "2000") in h
    assert ("cl", "saiu", None, None, None) in h and ("cl", "novo", None, None, None) in h
    assert ("pr", "alterado", "status_item", "Cadastro Proposta", "Ganho") in h
    assert ("pr", "alterado", "valor_final", "1050.89", "999.9") in h
    assert r2["resultado"]["cl"]["historico"] == 4

    # dia 3: 103 volta, 101 aprovado
    _dia(db, tmp_path, "24", [_cl(100), _cl(101, "Aprovado"), _cl(102, **{"Valor Total": "2000"}),
                              _cl(103), _cl(104)], pr2)
    tl = MUD.linha_do_tempo(db, "cl", [k for _, a, k, t, c, d, p in _hist(db) if c == "status_checklist"][0])
    assert [(x["data_planilha"], x["de"], x["para"]) for x in tl] == [
        ("2026-10-23", "Solicitado", "Negado"), ("2026-10-24", "Negado", "Aprovado")]
    assert any(t == "voltou" for _, _, _, t, _, _, _ in _hist(db))


def test_resumo_agrupa_transicoes_e_filtra(db, tmp_path):
    _dia(db, tmp_path, "22", [_cl(100), _cl(101), _cl(102, UF="SP")], [_linha_pr()])
    _dia(db, tmp_path, "23", [_cl(100, "Negado"), _cl(101, "Negado"), _cl(102, "Negado", UF="SP")], [_linha_pr()])
    r = MUD.resumo(db)
    assert r["comparada_com"] == "2026-10-22" and r["carga"]["data_planilha"] == "2026-10-23"
    assert r["transicoes"][0] == {"aba": "cl", "campo": "status_checklist", "rotulo": "Status do checklist",
                                  "de": "Solicitado", "para": "Negado", "n": 3}
    so_ce = MUD.resumo(db, filtrar=lambda df, cu, *a, **k: df[df[cu] == "CE"])
    assert so_ce["transicoes"][0]["n"] == 2 and so_ce["total"] == 2
    assert MUD.resumo(db, campo="status_checklist", para="Negado")["total"] == 3
    assert MUD.cargas(db)[0]["mudancas"] == 3


def test_arquivo_cortado_nao_grava_saidas(db, tmp_path):
    """Menos da metade das linhas: não marca ausência — e não grava 'saiu'."""
    _dia(db, tmp_path, "22", [_cl(c) for c in range(100, 110)], [_linha_pr()])
    _dia(db, tmp_path, "23", [_cl(100, "Negado")], [_linha_pr()])
    tipos = [t for _, _, _, t, _, _, _ in _hist(db)]
    assert "saiu" not in tipos and tipos == ["alterado"]


def test_rotas_mudancas_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    p = app.openapi()["paths"]
    for r in ("/api/kpi/mudancas", "/api/kpi/mudancas/cargas", "/api/kpi/mudancas/item"):
        assert r in p
