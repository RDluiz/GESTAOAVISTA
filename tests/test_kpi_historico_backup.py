"""Tarefa B5 (10/11/2026): reconstrução do KPI mantém só a última cópia de segurança (_bak_).

Prova (Foco 4):
1. Uma rodada de `reconstruir` cria exatamente 4 tabelas `kpi_*_bak_<carimbo>`;
2. Duas rodadas seguidas deixam exatamente 4 tabelas `_bak_` (com o carimbo mais
   recente e os dados da véspera da segunda rodada), nunca 0 nem 8 — as `_bak_`
   anteriores são removidas na mesma transação que cria as novas.
"""
from datetime import datetime as _dt

from services import kpi_historico as kh
from services import kpi_processos as kp


def _tabelas_bak(conn) -> list[str]:
    return sorted(
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'kpi_%_bak_%'"
        ).fetchall()
    )


def test_uma_rodada_cria_exatamente_4_tabelas_bak(db_vazio, monkeypatch):
    class _FakeDt:
        @staticmethod
        def now():
            return _dt(2026, 11, 10, 10, 0, 0)

    monkeypatch.setattr(kh, "datetime", _FakeDt)
    res = kh.reconstruir(db_vazio, "2026-10-01", [])
    assert res["backup"] == "20261110_100000"

    conn = db_vazio.get_connection()
    try:
        baks = _tabelas_bak(conn)
        assert len(baks) == 4
        assert baks == sorted(f"{t}_bak_20261110_100000" for t in kh.TABELAS_REFEITAS)
    finally:
        conn.close()


def test_duas_rodadas_mantem_apenas_as_4_bak_mais_recentes(db_vazio, monkeypatch):
    tempos = iter([
        _dt(2026, 11, 10, 10, 0, 0),
        _dt(2026, 11, 10, 10, 0, 1),
        _dt(2026, 11, 10, 10, 5, 0),
        _dt(2026, 11, 10, 10, 5, 1),
    ])

    class _FakeDt:
        @staticmethod
        def now():
            return next(tempos)

    monkeypatch.setattr(kh, "datetime", _FakeDt)
    kp.garantir_tabelas(db_vazio)

    # Popula 1 linha antes da 1ª rodada
    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "INSERT INTO kpi_cargas (carimbo, arquivo, data_planilha) "
            "VALUES ('2026-10-01T10:00:00', 'a.xlsx', '2026-10-01')"
        )
        conn.commit()
    finally:
        conn.close()

    r1 = kh.reconstruir(db_vazio, "2026-10-01", [])
    assert r1["backup"] == "20261110_100000"

    # Popula 2 linhas antes da 2ª rodada
    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "INSERT INTO kpi_cargas (carimbo, arquivo, data_planilha) "
            "VALUES ('2026-10-02T10:00:00', 'b.xlsx', '2026-10-02')"
        )
        conn.execute(
            "INSERT INTO kpi_cargas (carimbo, arquivo, data_planilha) "
            "VALUES ('2026-10-03T10:00:00', 'c.xlsx', '2026-10-03')"
        )
        conn.commit()
    finally:
        conn.close()

    r2 = kh.reconstruir(db_vazio, "2026-10-01", [])
    assert r2["backup"] == "20261110_100500"

    conn = db_vazio.get_connection()
    try:
        baks = _tabelas_bak(conn)
        assert len(baks) == 4, f"Esperava 4 tabelas _bak_, encontrou {len(baks)}: {baks}"
        assert baks == sorted(f"{t}_bak_20261110_100500" for t in kh.TABELAS_REFEITAS)
        n_cargas_bak = conn.execute("SELECT COUNT(*) FROM kpi_cargas_bak_20261110_100500").fetchone()[0]
        assert n_cargas_bak == 2
    finally:
        conn.close()
