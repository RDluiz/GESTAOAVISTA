"""scripts/reclassificar_dp_compras.py — corrige o que já estava gravado (15/12/2026).

Banco temporário (fixture `db_vazio`); nunca o dados.db real.
"""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

from services.dados_publicos import comum, repositorio

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reclassificar_dp_compras.py"
_spec = importlib.util.spec_from_file_location("reclassificar_dp_compras", _SCRIPT)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)

CAT = comum.Catalogo(termos={"ACALABRUTINIBE": "ACALABRUTINIBE", "OSIMERTINIBE": "OSIMERTINIBE"}).compilar()


@pytest.fixture
def db(db_vazio):
    repositorio.garantir_tabelas(db_vazio)
    return db_vazio


def _ins(conn, chave, tipo, data, valor, desc, mols="", med=0, marca="", processo="SES-PRC-1", pago=0.0, uf="PB"):
    conn.execute(
        "INSERT INTO dp_compras (uf, fonte, chave, tipo, data, ano_mes, orgao, unidade, fornecedor_cnpj, "
        "fornecedor_raiz, fornecedor_nome, descricao, elemento, num_empenho, processo, situacao, valor, valor_pago, "
        "medicamento, moleculas, marca, coletado_em, rateio_json, rateio_base, rateio_estimado, pago_calc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (uf, "pb_empenhos", chave, tipo, data, data[:7], "SES-PB", "1", "60318797000100", "60318797", "AZ", desc, 91,
         chave, processo, "", valor, pago, med, mols, marca, "2026-12-14", "", "", 1, pago))


def _linha(conn, chave):
    conn.row_factory = sqlite3.Row
    return dict(conn.execute("SELECT * FROM dp_compras WHERE chave=?", (chave,)).fetchone())


@pytest.fixture
def banco(db):
    conn = db.get_connection()
    with conn:
        # original conhecido + cancelamento sem a palavra "ANUL" no início (a falha 1)
        _ins(conn, "orig", "empenho", "2026-05-06", 500.0, "AQUISICAO DE ACALABRUTINIBE 100 MG COMPRIMIDO",
             mols="ACALABRUTINIBE", med=1, pago=500.0)
        _ins(conn, "canc", "empenho", "2026-05-07", 500.0, "CANCELAMENTO TOTAL DA NOTA DE EMPENHO POR ERRO",
             mols="", med=1, pago=500.0)
        # molécula colada (a falha 2)
        _ins(conn, "colado", "empenho", "2026-06-01", 962.0, "AQUISICAO DE ACALABRUTINIBE100 MG, COMPRIMIDO",
             mols="", med=1, processo="SES-PRC-2")
        # já correto e sem relação: não pode ser tocado
        _ins(conn, "ok", "empenho", "2026-06-02", 10.0, "AQUISICAO DE OSIMERTINIBE 80 MG", mols="OSIMERTINIBE", med=1,
             processo="SES-PRC-3")
        # molécula gravada difere do catálogo por OUTRO motivo: deixada como está
        _ins(conn, "drift", "empenho", "2026-06-03", 20.0, "AQUISICAO DE ACALABRUTINIBE 100 MG", mols="OUTRAMOL", med=1,
             processo="SES-PRC-4")
    yield db.get_connection()
    db.get_connection().close()


def test_simulacao_acha_o_que_precisa_e_nao_grava(banco):
    plano = S.planejar(banco, CAT)
    assert [x["id"] for x in plano["anulacoes"]] == [_linha(banco, "canc")["id"]]
    assert [x["id"] for x in plano["moleculas"]] == [_linha(banco, "colado")["id"]]
    assert plano["moleculas"][0]["depois"] == ["ACALABRUTINIBE"]
    assert plano["divergentes"] == 1
    assert _linha(banco, "canc")["tipo"] == "empenho" and _linha(banco, "colado")["moleculas"] == ""


def test_aplicar_corrige_tipo_molecula_e_herda_na_anulacao(banco, tmp_path):
    plano = S.planejar(banco, CAT)
    r = S.aplicar(banco, plano, tmp_path / "bk.db")
    assert r["anulacoes"] == 1 and r["moleculas"] == 1
    canc = _linha(banco, "canc")
    assert canc["tipo"] == "anulacao" and canc["pago_calc"] == 0.0
    assert canc["moleculas"] == "ACALABRUTINIBE"            # herdou do original (mesmo fornecedor e processo)
    colado = _linha(banco, "colado")
    assert colado["moleculas"] == "ACALABRUTINIBE" and colado["medicamento"] == 1
    assert json.loads(colado["rateio_json"])["fracoes"] == {"ACALABRUTINIBE": 1.0}
    assert _linha(banco, "drift")["moleculas"] == "OUTRAMOL"  # só acrescenta; divergência fica
    assert _linha(banco, "ok")["moleculas"] == "OSIMERTINIBE"


def test_backup_guarda_as_linhas_como_estavam(banco, tmp_path):
    plano = S.planejar(banco, CAT)
    S.aplicar(banco, plano, tmp_path / "bk.db")
    bk = sqlite3.connect(tmp_path / "bk.db")
    antes = {r[0]: r[1] for r in bk.execute("SELECT chave, tipo FROM dp_compras_antes")}
    assert antes["canc"] == "empenho" and "colado" in antes
    assert "ok" not in antes and "drift" not in antes


def test_segunda_rodada_nao_muda_mais_nada(banco, tmp_path):
    S.aplicar(banco, S.planejar(banco, CAT), tmp_path / "bk.db")
    plano = S.planejar(banco, CAT)
    assert plano["anulacoes"] == [] and plano["moleculas"] == []


def test_sem_nada_a_fazer_nao_cria_backup(db, tmp_path):
    conn = db.get_connection()
    r = S.aplicar(conn, {"anulacoes": [], "moleculas": [], "divergentes": 0}, tmp_path / "bk.db")
    assert r["anulacoes"] == 0 and not (tmp_path / "bk.db").exists()


# ── grafias e mesmos itens (15/12/2026) ─────────────────────────────────────

CAT2 = comum.Catalogo(termos={"ACALABRUTINIBE": "ACALABRUTINIBE", "OSIMERTINIBE": "OSIMERTINIBE"}).compilar()
T12 = "CONFORME ESPECIFICACOES NOSITENS 1 E 2 DO PF.NO.349/2026 - DISPENSA DE LICITACAO NO.388/2025"


@pytest.fixture
def banco_itens(db):
    conn = db.get_connection()
    with conn:
        _ins(conn, "fonte", "empenho", "2026-05-06", 500.0,
             "AQUISICAO CALQUENCE ACALABRUTINIBE E TAGRISSO OSIMERTINIBE " + T12,
             mols="ACALABRUTINIBE|OSIMERTINIBE", med=1, processo="SES-PRC-3")
        _ins(conn, "reemit", "empenho", "2026-05-06", 500.0, "AQUISICAO DE MEDICAMENTOS. " + T12, processo="SES-PRC-3")
        _ins(conn, "typo", "empenho", "2026-06-01", 70.0, "AQUISICAO DE MALEATO DE ACALUBRUTINIBE 100 MG", processo="SES-PRC-4")
    yield db.get_connection()
    db.get_connection().close()


def test_grafia_errada_e_itens_entram_no_plano_e_na_gravacao(banco_itens, tmp_path):
    plano = S.planejar(banco_itens, CAT2)
    assert [x["id"] for x in plano["moleculas"]] == [_linha(banco_itens, "typo")["id"]]       # ACALUBRUTINIBE
    assert [x["id"] for x in plano["itens"]] == [_linha(banco_itens, "reemit")["id"]]         # mesmos itens 1 e 2
    assert _linha(banco_itens, "reemit")["moleculas"] == ""                                    # simulação não grava
    r = S.aplicar(banco_itens, plano, tmp_path / "bk.db")
    assert r["moleculas"] == 1 and r["itens"] == 1
    assert _linha(banco_itens, "typo")["moleculas"] == "ACALABRUTINIBE"
    re_ = _linha(banco_itens, "reemit")
    assert re_["moleculas"] == "ACALABRUTINIBE|OSIMERTINIBE" and re_["medicamento"] == 1 and re_["rateio_estimado"] == 1
    bk = sqlite3.connect(tmp_path / "bk.db")
    assert {r[0] for r in bk.execute("SELECT chave FROM dp_compras_antes")} >= {"typo", "reemit"}
    assert S.planejar(banco_itens, CAT2)["itens"] == []                                        # 2ª rodada: nada a fazer
