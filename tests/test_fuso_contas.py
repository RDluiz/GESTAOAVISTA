"""Contas (não tela) que comparavam UTC cru com data local (Fase 2B, 07/12/2026).

- Estoque estimado: `data_ajuste` nasce do DEFAULT CURRENT_TIMESTAMP (UTC) e
  era comparada crua com o dia da última compra. ACEITE: ajuste às 22:30 de
  Brasília no dia da compra conta como do mesmo dia; às 00:30, como do dia
  seguinte.
- Oportunidades: o corte "vigência nos últimos 24 meses" usava DATE('now')
  (UTC); agora usa o dia local.
"""
from datetime import date

import pandas as pd

from services import oportunidades_service as oport
from services.vendas_service import escolher_base_estoque


def _base(compra: str, ajuste_gravado_utc: str):
    df = pd.DataFrame({"_last_date": [compra], "_last_qty": [10],
                       "_adj_date": [ajuste_gravado_utc], "_adj_qty": [3]})
    return escolher_base_estoque(df).iloc[0]


def test_ajuste_as_22h30_do_dia_da_compra_conta_como_do_mesmo_dia():
    # 22:30 de Brasília do dia 7 = 01:30 UTC do dia 8, como o banco grava
    r = _base("2026-12-07", "2026-12-08 01:30:00")
    assert r["_base_date"] == pd.Timestamp("2026-12-07 22:30:00")
    assert bool(r["_is_manual"]) and r["_base_qty"] == 3
    # compra registrada no dia 8: é ela a mais recente (o ajuste foi no dia 7)
    r = _base("2026-12-08", "2026-12-08 01:30:00")
    assert not bool(r["_is_manual"]) and r["_base_date"] == pd.Timestamp("2026-12-08")
    assert r["_base_qty"] == 10


def test_ajuste_as_00h30_conta_como_do_dia_seguinte():
    # 00:30 de Brasília do dia 8 = 03:30 UTC do dia 8
    r = _base("2026-12-07", "2026-12-08 03:30:00")
    assert r["_base_date"] == pd.Timestamp("2026-12-08 00:30:00")
    # compra do dia 8 e ajuste às 00:30 do dia 8: o ajuste vale (mesmo dia, depois)
    r = _base("2026-12-08", "2026-12-08 03:30:00")
    assert bool(r["_is_manual"]) and r["_base_qty"] == 3


def test_sem_ajuste_a_base_e_a_compra():
    r = _base("2026-12-07", None)
    assert not bool(r["_is_manual"]) and r["_base_date"] == pd.Timestamp("2026-12-07")


def test_corte_de_vigencia_das_oportunidades_usa_o_dia_local(db_vazio, monkeypatch):
    class _Hoje(date):
        @classmethod
        def today(cls):
            return cls(2030, 6, 15)
    monkeypatch.setattr(oport, "date", _Hoje)
    conn = db_vazio.get_connection()
    conn.executemany("INSERT INTO contratos (principio_ativo, vigencia, uf_cliente) VALUES (?,?,?)",
                     [("PEMBROLIZUMABE", "2028-06-15", "PB"), ("NIVOLUMABE", "2028-06-14", "PB")])
    conn.commit()
    conn.close()
    alvo = oport.moleculas_alvo(db_vazio, apenas_vigentes=True, fonte=oport.FONTE_CARTEIRA)
    assert [m for m in alvo] == [oport._norm("PEMBROLIZUMABE")], alvo
    alvo_pb = oport.moleculas_alvo(db_vazio, apenas_vigentes=True, fonte=oport.FONTE_CARTEIRA, ufs=["PB"])
    assert alvo_pb == alvo
