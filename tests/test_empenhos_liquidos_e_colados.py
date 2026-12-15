"""Empenhos estaduais da ficha de molécula — líquido, rateio, pago — e as duas
falhas de classificação achadas em 15/12/2026 com o acalabrutinibe da PB.

O QUE ACONTECIA (medido no dados.db real):
  1. A seção "Empenhos dos estados" somava `valor` BRUTO de dp_compras: a anulação
     (que herda a molécula do empenho original) entrava como compra, e o empenho
     dividido entre duas moléculas entrava INTEIRO em cada uma. Acalabrutinibe/PB:
     R$ 4.470.213,00 na tela; o certo, com os dados da época, era menos.
  2. "ACALABRUTINIBE100 MG" (colado) não era reconhecido: o `\\b` do final do
     termo exige fronteira entre "E" e "1", que não existe. 59 empenhos, R$ 4,4 mi.
  3. `eh_anulacao` só olhava o INÍCIO da descrição: "CANCELAMENTO DO VALOR...",
     "EMPENHO DE ANULACAO...", "O EMPENHO N X FOI TOTALMENTE ANULADO" ficavam como
     empenho (453 linhas, R$ 13 mi, quase todas na PB).

Valor esperado vem de EXECUTAR a função, nunca de cabeça (ver tests/README.md).
"""
import json
from datetime import date

import pytest

from services import molecula_ficha as F
from services.dados_publicos import comum

HOJE = date(2026, 12, 15)
AZ = ("ASTRAZENECA DO BRASIL LTDA", "60318797")


# ── 1. detector de anulação ────────────────────────────────────────────────

@pytest.mark.parametrize("texto", [
    "CANCELAMENTO DO VALOR TOTAL DEVIDO ERRO DE DIGITACAO",
    "EMPENHO DE ANULACAO TOTAL DO EMPENHO NUMERO 01565 CONFORME SOLICITACAO",
    "EMPENHO CANCELADO TOTALMENTE ERRO NA DESCRICAO.",
    "O EMPENHO N 07601/2025 FOI TOTALMENTE ANULADO CONFORME SOLICITACAO FORMAL",
    "- ANUALACAO TOTAL POR INFORMAR O NUMERO DO TCE NA NOTA DE EMPENHO INCORRETO.",
    "ESTORNO TOTAL DE EMPENHO N 9018 REF. A ERRO NA QUANTIDADE",
    "AQUISICAO DE ANULACAO PARCIAL DA NE 8422, PARA ATENDER A DEMANDA DO COMPLEXO",
    "CANCELAMENTO DO SALDO DA NE 18153 REFERENTE AO PROCESSO 2025/21976",
])
def test_anulacao_com_outras_grafias_e_reconhecida(texto):
    assert comum.eh_anulacao(texto)


@pytest.mark.parametrize("texto", [
    # compra de verdade: o empenho NOVO substitui um anulado
    "EMPENHO SUBSTITUI O EMPENHO DE N38173 ANULADO PELAS GDS DE N 287 E 288.",
    "EM SUBSTITUICAO A NE 4306 O QUAL FOI ANULADO CONFORME DESPACHO 637",
    # valor deste processo "havia sido cancelado" no ano anterior: é compra
    "REFERIDO VALOR DESTE PROCESSO HAVIA SIDO CANCELADO NO FINAL DE DEZEMBRO DE 2024, PELA SES.",
    # "CANULA" contém "ANULA": palavra inteira, nunca pedaço
    "AQUISICAO DE CANULA ENDOTRAQUEAL CONFORME AFM 123",
    "AQUISICAO DE KEYTRUDA 100MG",
])
def test_compra_comum_nao_vira_anulacao(texto):
    assert not comum.eh_anulacao(texto)


# ── 2. molécula colada na dose ─────────────────────────────────────────────

def _cat():
    return comum.Catalogo(termos={"ACALABRUTINIBE": "ACALABRUTINIBE", "DAPAGLIFLOZINA": "DAPAGLIFLOZINA"}).compilar()


@pytest.mark.parametrize("texto,esperado", [
    ("- AQUISICAO DE ACALABRUTINIBE100 MG, COMPRIMIDO. ASTRAZENECA.", ["ACALABRUTINIBE"]),
    ("- AQUISICAO DE DAPAGLIFLOZINA10MG COMPRIMIDO. PARA ATENDER", ["DAPAGLIFLOZINA"]),
    ("AQUISICAO DE ACALABRUTINIBE 100 MG", ["ACALABRUTINIBE"]),     # com espaço continua igual
])
def test_molecula_colada_na_dose_e_reconhecida(texto, esperado):
    assert _cat().moleculas_em(texto) == esperado


def test_molecula_continuada_por_letra_nao_casa():
    # o limite novo só abre para DÍGITO; letra depois ainda é outra palavra
    assert _cat().moleculas_em("ACALABRUTINIBEXYZ 100 MG") == []


# ── 3. ficha: empenhos estaduais líquidos, rateados e com o pago ──────────

@pytest.fixture
def db(db_vazio):
    from services.dados_publicos import licitacoes, repositorio
    repositorio.garantir_tabelas(db_vazio)
    licitacoes.garantir_tabela(db_vazio)
    return db_vazio


def _dp(conn, chave, tipo, data, valor, mols, num, *, pago=None, fracoes=None, estimado=0,
        forn=AZ, uf="PB", marca=""):
    rj = json.dumps({"base": "igual" if fracoes else "unico", "fracoes": fracoes or {mols.split("|")[0]: 1.0}})
    conn.execute(
        "INSERT INTO dp_compras (uf, fonte, chave, tipo, data, ano_mes, orgao, unidade, fornecedor_cnpj, "
        "fornecedor_raiz, fornecedor_nome, descricao, elemento, num_empenho, processo, situacao, valor, "
        "valor_pago, medicamento, moleculas, marca, coletado_em, rateio_json, rateio_base, rateio_estimado, "
        "pago_calc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (uf, "pb_empenhos", chave, tipo, data, data[:7], "SES-PB", "25101", forn[1] + "000100", forn[1], forn[0],
         "descricao", 91, num, "SES-PRC-2025/37572", "", valor, pago if pago is not None else 0.0, 1, mols, marca,
         "2026-12-14T00:00:00", rj, "igual" if fracoes else "unico", estimado, pago))


def _semear_acalabrutinibe_pb(db):
    mix = {"ACALABRUTINIBE": 0.5, "OSIMERTINIBE": 0.5}
    conn = db.get_connection()
    with conn:
        _dp(conn, "A", "empenho", "2025-11-11", 962060.40, "ACALABRUTINIBE", "34237", pago=962060.40)
        # par empenho + anulação total do MESMO valor (a anulação herda a molécula do original)
        _dp(conn, "B", "empenho", "2026-05-06", 525889.20, "ACALABRUTINIBE|OSIMERTINIBE", "10413",
            pago=0.0, fracoes=mix, estimado=1)
        _dp(conn, "C", "anulacao", "2026-05-06", 525889.20, "ACALABRUTINIBE|OSIMERTINIBE", "10419",
            pago=0.0, fracoes=mix, estimado=1)
        # empenho dividido com Tagrisso (osimertinibe): só a metade é desta molécula
        _dp(conn, "D", "empenho", "2026-06-30", 784221.60, "ACALABRUTINIBE|OSIMERTINIBE", "16092",
            pago=784221.60, fracoes=mix, estimado=1)
        _dp(conn, "E", "empenho", "2026-12-13", 1672152.60, "ACALABRUTINIBE", "33939", pago=0.0)
    conn.close()


def _grupo_az(db, **kw):
    r = F.ficha(db, "acalabrutinibe", filtro=F.Filtro(ufs={"PB"}, hoje=HOJE, **kw))
    grupos = [g for g in r["concorrencia"]["empenhos_estaduais"] if g["fornecedor"].startswith("ASTRAZENECA")]
    assert len(grupos) == 1, r["concorrencia"]["empenhos_estaduais"]
    return r, grupos[0]


def test_empenhos_estaduais_sao_liquidos_de_anulacao_e_rateados(db):
    _semear_acalabrutinibe_pb(db)
    r, g = _grupo_az(db)
    assert g["empenhos"] == 4 and g["anulacoes"] == 1
    # 962.060,40 + (525.889,20 - 525.889,20) + 784.221,60 x 0,5 + 1.672.152,60
    assert g["valor"] == round(962060.40 + 0.5 * 784221.60 + 1672152.60, 2)
    assert r["fontes"]["empenhos_estaduais"]["ok"] is True


def test_empenhos_estaduais_trazem_o_valor_pago_e_avisam_rateio_estimado(db):
    _semear_acalabrutinibe_pb(db)
    _r, g = _grupo_az(db)
    assert g["pago"] == round(962060.40 + 0.5 * 784221.60, 2)   # o 33939 é de 13/12 e ainda não foi pago
    assert g["rateado"] is True
    assert g["rateio_estimado"] is True


def test_anulacao_sem_empenho_na_janela_nao_cria_linha_negativa(db):
    conn = db.get_connection()
    with conn:
        _dp(conn, "X", "anulacao", "2026-03-01", 1000.0, "ACALABRUTINIBE", "1", forn=("OUTRO LTDA", "11111111"))
    conn.close()
    r = F.ficha(db, "acalabrutinibe", filtro=F.Filtro(ufs={"PB"}, hoje=HOJE))
    assert not [g for g in r["concorrencia"]["empenhos_estaduais"] if g["fornecedor"] == "OUTRO LTDA"]


def test_empenho_sem_rateio_gravado_cai_na_divisao_igual(db):
    conn = db.get_connection()
    with conn:
        _dp(conn, "Y", "empenho", "2026-03-01", 1000.0, "ACALABRUTINIBE|OSIMERTINIBE", "2", pago=1000.0)
        conn.execute("UPDATE dp_compras SET rateio_json='' WHERE chave='Y'")
    conn.close()
    _r, g = _grupo_az(db)
    assert g["valor"] == 500.0 and g["pago"] == 500.0


# ── 4. a tela e o PDF mostram o líquido, as anuladas e o pago ──────────────

def _ler(rel):
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("arq", ["web/frontend/src/pages/MoleculasPage.jsx", "web/frontend/src/utils/moleculaPdf.js"])
def test_tela_e_pdf_de_empenhos_mostram_liquido_anuladas_e_pago(arq):
    fonte = _ler(arq)
    for rotulo in ("Anuladas", "Valor líquido", "Pago"):
        assert rotulo in fonte, f"{arq} sem a coluna {rotulo!r}"
    assert "g.anulacoes" in fonte and "g.pago" in fonte
