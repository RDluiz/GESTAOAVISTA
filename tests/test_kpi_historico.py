"""Reconstrução do histórico do KPI (services/kpi_historico.py)."""
import json
import os
import sqlite3

import pytest

from services import kpi_historico as H
from services import kpi_processos as K
from tests.test_kpi_mudancas import _cl
from tests.test_kpi_processos import DB, _linha_pr, _xlsx


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _um(db, sql):
    c = sqlite3.connect(db.p)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_reconstroi_em_ordem_com_backup_e_historico(db, tmp_path):
    hist = tmp_path / "historico"; hist.mkdir()
    # a carga "de hoje" já está no banco
    hoje = _xlsx(tmp_path / "KPI PROCESSOS 26.10.2026.xlsx", [_cl(100, "Negado"), _cl(101)], [_linha_pr()])
    K.importar_arquivo(db, hoje)
    # planilhas antigas fora de ordem na pasta + uma de 2025 que deve ficar de fora
    _xlsx(hist / "KPI PROCESSOS 02.10.2026.xlsx", [_cl(100, "Liberado"), _cl(101)], [_linha_pr()])
    _xlsx(hist / "KPI PROCESSOS 01.10.2026.xlsx", [_cl(100)], [_linha_pr()])
    _xlsx(hist / "KPI PROCESSOS 17.11.2025.xlsx", [_cl(999)], [_linha_pr()])
    arq = H.planilhas_em_ordem(str(hist), "2026-10-01", [hoje])
    assert [d for d, _ in arq] == ["2026-10-01", "2026-10-02", "2026-10-26"]

    r = H.reconstruir(db, "2026-10-01", arq)
    assert [c["status"] for c in r["cargas"]] == ["ok", "ok", "ok"]
    # backup das tabelas antes de limpar
    assert _um(db, f"SELECT COUNT(*) FROM kpi_checklist_bak_{r['backup']}")[0][0] == 2
    # estado final = planilha de hoje; histórico com a sequência do item 100
    assert _um(db, "SELECT status_checklist FROM kpi_checklist WHERE codigo='100'") == [("Negado",)]
    seq = _um(db, """SELECT c.data_planilha, m.de, m.para FROM kpi_mudancas m JOIN kpi_cargas c ON c.id=m.carga_id
                     WHERE m.campo='status_checklist' ORDER BY m.id""")
    assert seq == [("2026-10-02", "Solicitado", "Liberado"), ("2026-10-26", "Liberado", "Negado")]
    assert _um(db, "SELECT tipo FROM kpi_mudancas WHERE tipo='novo'") == [("novo",)]   # o 101 entrou em 02/10


def test_atende_pedido_por_arquivo(db, tmp_path, monkeypatch):
    base = tmp_path / "KPI"; hist = base / "historico"; hist.mkdir(parents=True)
    monkeypatch.setattr(H, "pasta", lambda: str(hist))
    _xlsx(hist / "KPI PROCESSOS 01.10.2026.xlsx", [_cl(100)], [_linha_pr()])
    _xlsx(base / "KPI PROCESSOS 26.10.2026.xlsx", [_cl(100, "Negado")], [_linha_pr()])
    baixados = []
    monkeypatch.setattr(K, "baixar_anexos_periodo", lambda p, d, a=None, callback=None: baixados.append((d, a)) or [])
    (hist / "pedido_baixar.json").write_text(json.dumps({"desde": "2026-10-01", "ate": "2026-10-26"}))
    (hist / "pedido_reconstruir.json").write_text(json.dumps({"desde": "2026-10-01"}))
    assert H.atender_pedidos(db) == ["baixar", "reconstruir"]
    assert str(baixados[0][0]) == "2026-10-01"
    res = json.loads((hist / "resultado_reconstruir.json").read_text(encoding="utf-8"))
    assert [c["data"] for c in res["cargas"]] == ["2026-10-01", "2026-10-26"]
    assert not (hist / "pedido_reconstruir.json").exists()
    assert any(f.startswith("pedido_reconstruir.feito_") for f in os.listdir(hist))
    assert H.atender_pedidos(db) == []          # pedido não roda duas vezes


def test_sem_pasta_nao_faz_nada(db, tmp_path, monkeypatch):
    monkeypatch.setattr(H, "pasta", lambda: str(tmp_path / "nao_existe"))
    assert H.atender_pedidos(db) == []


def test_historico_sem_data_do_fato_pede_reconstrucao(db, tmp_path):
    """Histórico gravado antes de 09/11/2026 não tem data do fato: pede refazer, uma vez."""
    from services import kpi_historico as H
    from services import kpi_processos as K
    db.get_meta = lambda k: db.meta.get(k)
    K.garantir_tabelas(db)
    assert H.precisa_preencher_data_do_fato(db) is None          # sem histórico
    conn = db.get_connection()
    conn.execute("INSERT INTO kpi_cargas (carimbo, arquivo, data_planilha, status) VALUES ('x','a','2026-10-01','ok')")
    conn.execute("INSERT INTO kpi_mudancas (carga_id, aba, chave, tipo) VALUES (1,'cl','k','novo')")
    conn.commit()
    assert H.precisa_preencher_data_do_fato(db) == "2026-10-01"
    (tmp_path / "h").mkdir()
    import unittest.mock as um
    with um.patch.object(H, "pasta", lambda: str(tmp_path / "h")), \
         um.patch.object(H, "reconstruir", lambda *a, **k: {"cargas": []}):
        H.atender_pedidos(db)
    assert db.meta.get(H.META_DATA_FATO)                          # uma vez só
    assert H.precisa_preencher_data_do_fato(db) is None
    conn.close()
