"""Um recálculo do KPI por vez (17/11/2026).

Medido no log de rotas lentas: às 08:07 de 17/11 a carga do e-mail e as três
consultas da tela recalcularam a mesma ligação em paralelo (4× em 20 s, cada
uma levando 12-26 s em vez de ~5 s). Com a trava, quem chega no meio espera
e, ao entrar, encontra o resultado pronto — não recalcula de novo.
"""
import threading
import time
from datetime import date

import pytest

from services import kpi_dl_andamento, kpi_ligacao, kpi_nao_captados


@pytest.mark.parametrize("mod", [kpi_ligacao, kpi_nao_captados, kpi_dl_andamento])
def test_pedidos_simultaneos_calculam_uma_vez(mod, monkeypatch):
    estado = {"quando": "2026-01-01T08:00", "calculos": 0}

    def _lento(db, *a, **k):
        estado["calculos"] += 1
        time.sleep(0.3)
        estado["quando"] = date.today().isoformat() + "T08:07"
        return {}

    monkeypatch.setattr(mod, "recalcular", _lento)
    monkeypatch.setattr(mod, "calculado_em", lambda db: estado["quando"])
    monkeypatch.setattr(mod, "_versao_gravada", lambda db: mod.VERSAO_REGRA)

    threads = [threading.Thread(target=mod.recalcular_se_velho, args=(None,)) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert estado["calculos"] == 1


def test_recalcular_e_se_velho_usam_a_mesma_trava():
    for mod in (kpi_ligacao, kpi_nao_captados, kpi_dl_andamento):
        assert mod.recalcular.trava is mod.recalcular_se_velho.trava is mod._TRAVA_RECALCULO
