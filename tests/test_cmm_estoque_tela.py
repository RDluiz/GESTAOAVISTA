"""Estoque, dias de estoque e base do CMM calculados na TELA (11/11/2026).

Roda a função real (`web/frontend/src/utils/cmm.js`) via Node — régua única.

O QUE ESTAVA ERRADO (medido no dado real em 11/11/2026):
  * EST. CAL. partia só da ÚLTIMA compra: a sobra das compras anteriores
    sumia (1.286 grupos, 1,16 milhão de unidades) e a tela mandava COMPRAR
    em ~350 itens que ainda tinham estoque;
  * DIAS EST. ficava EM BRANCO em 69% das linhas: quando o estoque dava zero
    o número era 0 e a formatação escondia o zero;
  * o estoque informado pela secretaria só decaía — uma compra feita DEPOIS
    da data informada não entrava;
  * só existia o consumo por contrato. Agora o usuário escolhe a base.
"""
import json
import os
import shutil
import subprocess

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(RAIZ, "scripts", "cmm_cli.mjs")
AGORA = "2026-11-11"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="sem node")


def calc(linha, base="contrato"):
    r = subprocess.run(["node", CLI], input=json.dumps(
        {"linhas": [linha], "opts": {"base": base, "agora": AGORA}}),
        capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)[0]


def test_estoque_soma_a_sobra_das_compras_anteriores():
    # 600 em 13/08 e 600 em 12/10, consumo 100/mês. Na última compra ainda
    # havia ~403 da primeira; hoje (30 dias depois) restam ~904, não ~501.
    r = calc({"_CMM_CONTRATO": 100,
              "_COMPRAS_CONTRATO": [["2026-08-13", 600], ["2026-10-12", 600]]})
    assert r["_EST_CAL"] == pytest.approx(1200 - 100 / 30.44 * 90, abs=0.01)
    assert r["_DIAS_ESTOQUE"] == pytest.approx(r["_EST_CAL"] / 100 * 30.44, abs=0.01)


def test_estoque_zerado_mostra_zero_dias_e_nao_fica_em_branco():
    r = calc({"_CMM_CONTRATO": 100, "_COMPRAS_CONTRATO": [["2025-01-10", 300]]})
    assert r["_EST_CAL"] == 0
    assert r["_DIAS_ESTOQUE"] == 0
    assert r["_PREV_COMPRA"] == "COMPRAR"


def test_devolucao_sai_do_estoque():
    r = calc({"_CMM_CONTRATO": 0,
              "_COMPRAS_CONTRATO": [["2026-10-01", 500], ["2026-10-20", -200]]})
    assert r["_EST_CAL"] == 300


def test_usuario_escolhe_a_base_contrato_ou_cliente():
    linha = {"_CMM_CONTRATO": 10, "_CMM_CONTRATO_METODO": "ENTRE COMPRAS",
             "_COMPRAS_CONTRATO": [["2026-10-12", 120]],
             "_CMM_CLIENTE": 200, "_CMM_CLIENTE_METODO": "ENTRE COMPRAS",
             "_COMPRAS_CLIENTE": [["2026-04-12", 1200], ["2026-10-12", 1200]]}
    ct, cli = calc(linha, "contrato"), calc(linha, "cliente")
    assert ct["_CONS_MES_CALC"] == 10 and ct["_CMM_METODO_CALC"] == "ENTRE COMPRAS"
    assert cli["_CONS_MES_CALC"] == 200 and cli["_CMM_METODO_CALC"] == "ENTRE COMPRAS"
    assert ct["_EST_CAL"] == pytest.approx(120 - 10 / 30.44 * 30, abs=0.01)
    assert cli["_EST_CAL"] == pytest.approx(1200 - 200 / 30.44 * 30, abs=0.01)


def test_cmm_manual_vence_nas_duas_bases():
    linha = {"CMM_OVERRIDE": "50", "_CMM_CONTRATO": 10, "_CMM_CLIENTE": 200,
             "_COMPRAS_CONTRATO": [["2026-10-12", 120]]}
    for base in ("contrato", "cliente"):
        r = calc(linha, base)
        assert r["_CONS_MES_CALC"] == 50
        assert r["_CMM_METODO_CALC"] == "MANUAL"


def test_estoque_manual_da_secretaria_vence_o_calculado():
    # informado 400 em 12/10 (30 dias atrás), consumo 100/mês
    r = calc({"_CMM_CONTRATO": 100, "ESTOQUE_SECRETARIA": 400,
              "ESTOQUE_SECRETARIA_DATA": "2026-10-12",
              "_COMPRAS_CONTRATO": [["2026-01-10", 9999]]})
    assert r["_EST_SEC_VIVO"] == 400            # a coluna mostra o que foi informado
    assert r["_EST_BASE"] == pytest.approx(400 - 100 / 30.44 * 30, abs=0.01)
    assert r["_DIAS_ESTOQUE"] == pytest.approx(r["_EST_BASE"] / 100 * 30.44, abs=0.01)


def test_compra_depois_do_estoque_informado_entra_na_conta():
    r = calc({"_CMM_CONTRATO": 100, "ESTOQUE_SECRETARIA": 400,
              "ESTOQUE_SECRETARIA_DATA": "2026-09-12 14:30:00",
              "_COMPRAS_CONTRATO": [["2026-08-01", 5000], ["2026-10-12", 600]]})
    # 400 em 12/09, -30 dias de consumo, +600 em 12/10, -30 dias de consumo
    assert r["_EST_BASE"] == pytest.approx(400 + 600 - 100 / 30.44 * 60, abs=0.01)


def test_estoque_manual_sem_consumo_ainda_aparece():
    r = calc({"ESTOQUE_SECRETARIA": 80, "ESTOQUE_SECRETARIA_DATA": "2026-10-12"})
    assert r["_EST_BASE"] == 80
    assert r["_DIAS_ESTOQUE"] is None           # sem consumo não há dias


def test_linha_antiga_sem_historico_continua_funcionando():
    # Resposta sem as colunas novas (cache velho): cai na última compra.
    r = calc({"_CONS_MES_MAT": 100, "_ULT_COMPRA_QTD": 600,
              "_ULT_COMPRA_DATA": "2026-10-12"})
    assert r["_CONS_MES_CALC"] == 100
    assert r["_EST_CAL"] == pytest.approx(600 - 100 / 30.44 * 30, abs=0.01)


def test_consolidado_usa_o_historico_do_cliente():
    r = calc({"_IS_POR_PRODUTO": True, "_CONS_MES_MAT": 100,
              "_COMPRAS": [["2026-08-13", 600], ["2026-10-12", 600]]})
    assert r["_EST_CAL"] == pytest.approx(1200 - 100 / 30.44 * 90, abs=0.01)


def test_compra_unica_nao_inventa_estoque_zero():
    # Com uma compra só, consumo = total ÷ tempo desde a compra; abater isso do
    # próprio total dá zero SEMPRE. Antes de travar isto, 628 dos 1.169
    # contratos vigentes apareciam com estoque 0 e COMPRAR (medido 11/11/2026).
    from services.cmm_consumo import METODO_UNICA
    linha = {"_CMM_CONTRATO": 100, "_CMM_CONTRATO_METODO": METODO_UNICA,
             "_COMPRAS_CONTRATO": [["2026-08-11", 300]]}
    r = calc(linha)
    assert r["_CONS_MES_CALC"] == 100
    assert r["_EST_CAL"] is None and r["_DIAS_ESTOQUE"] is None
    assert r["_PREV_COMPRA"] == "N/A"
    # com consumo MANUAL a conta volta a fazer sentido...
    r = calc(dict(linha, CMM_OVERRIDE="50"))
    assert r["_EST_CAL"] == pytest.approx(300 - 50 / 30.44 * 92, abs=0.01)
    # ...e com estoque informado também
    r = calc(dict(linha, ESTOQUE_SECRETARIA=200, ESTOQUE_SECRETARIA_DATA="2026-10-12"))
    assert r["_DIAS_ESTOQUE"] == pytest.approx((200 - 100 / 30.44 * 30) / 100 * 30.44, abs=0.01)
