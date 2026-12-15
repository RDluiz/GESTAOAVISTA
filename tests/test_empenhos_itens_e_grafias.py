"""Três correções de 15/12/2026 para o empenho estadual não "sumir" de uma molécula.

  A. GRAFIA ERRADA — a SES-PB escreve "ACALUBRUTINIBE", "DAPAGLIFOZINA", "CIPROFLOXACINA" e o
     catálogo só tem a grafia oficial. Tabela CURADA (variantes_grafia.py): a distância-1
     automática casaria remédios diferentes (HOMATROPINA × SOMATROPINA).
  B. MESMOS ITENS DA MESMA CONTRATAÇÃO — o empenho 10420 (PB, dispensa 388/2025) diz só
     "ITENS 1 E 2 DO PF" e fica sem molécula; o 10413 diz "ITENS 1 E 2 ... CALQUENCE ... TAGRISSO".
     O PNCP não tem o item (UM item genérico de R$ 9,75 mi), então a prova é o texto.
  C. NÃO ATRIBUÍDO — o que o texto não prova (itens 1, 2 e 3; item 3) aparece à parte e NÃO soma.
"""
import json
import re
from datetime import date
from pathlib import Path

import pytest

from services.dados_publicos import repositorio as R
from services.dados_publicos.comum import Catalogo
from services.dados_publicos.variantes_grafia import VARIANTES

RAIZ = Path(__file__).resolve().parents[1]
AZ = ("ASTRAZENECA DO BRASIL LTDA", "60318797")


# ── A. grafias ──────────────────────────────────────────────────────────────

def _cat():
    return Catalogo(termos={"ACALABRUTINIBE": "ACALABRUTINIBE", "CIPROFLOXACINO": "CIPROFLOXACINO",
                            "SOMATROPINA": "SOMATROPINA", "DAPAGLIFLOZINA": "DAPAGLIFLOZINA"}).compilar()


@pytest.mark.parametrize("texto,esperado", [
    ("AQUISICAO DE MALEATO DE ACALUBRUTINIBE 100 MG", ["ACALABRUTINIBE"]),
    ("DAPAGLIFOZINA10 MG COMPRIMIDO", ["DAPAGLIFLOZINA"]),            # grafia errada E dose colada
    ("CIPROFLOXACINA 500 MG", ["CIPROFLOXACINO"]),
])
def test_grafia_errada_curada_e_reconhecida(texto, esperado):
    assert _cat().moleculas_em(texto) == esperado


def test_remedio_diferente_a_uma_letra_nao_casa():
    """HOMATROPINA é outro remédio (colírio); a tabela curada não o confunde com SOMATROPINA."""
    assert _cat().moleculas_em("COLIRIO HOMATROPINA 2%") == []


def test_variante_cujo_alvo_nao_esta_no_catalogo_e_ignorada():
    assert Catalogo(termos={"SOMATROPINA": "SOMATROPINA"}).compilar().moleculas_em("ACALUBRUTINIBE 100 MG") == []


def test_grafia_do_catalogo_manda_sobre_a_variante():
    """Se a grafia 'errada' virar termo do catálogo, vale o catálogo."""
    cat = Catalogo(termos={"ACALABRUTINIBE": "ACALABRUTINIBE", "ACALUBRUTINIBE": "OUTRA MOLECULA"}).compilar()
    assert cat.moleculas_em("ACALUBRUTINIBE 100 MG") == ["OUTRA MOLECULA"]


def test_tabela_de_variantes_e_consistente():
    assert len(VARIANTES) > 200
    for v, alvo in VARIANTES.items():
        assert re.fullmatch(r"[A-Z]{10,}", v) and re.fullmatch(r"[A-Z]{6,}", alvo), (v, alvo)
        assert v != alvo
        assert alvo not in VARIANTES, f"{v} -> {alvo} é encadeada"
    for risco in ("HOMATROPINA", "ASPARAGINA", "FANCICLOVIR", "BNEOMICINA", "TRIHIDRATADO"):
        assert risco not in VARIANTES


# ── B. mesmos itens ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("texto,esperado", [
    ("CONFORME ESPECIFICACOES NOS ITENS 1 E 2 DO PF.NO.349/2026", {1, 2}),
    ("CONFORME ESPECIFICACOES NOSITENS 1 E 2 DO PF.;NO.349/2026", {1, 2}),     # SES-PB cola as palavras
    ("CONFORME ESPECIFICACOES NOS ITENS 1, 2 E 3 DO PF.NO.562/2026", {1, 2, 3}),
    ("CONFORME ESPECIFICACOES NO ITEM 3 DO P.F.NO.737/2026", {3}),
    ("CONFORME DESCRICOESNOS ITENS 2.0 E 19.0 DO PREGAONo.124/2024", {2, 19}),
    ("AQUISICAO DE MEDICAMENTOS SEM NENHUM ITEM CITADO", set()),
    ("CONFORME ITEM 1.5 DO PREGAO", set()),                                    # item não inteiro: não arrisca
])
def test_itens_citados(texto, esperado):
    assert R._itens_citados(texto) == frozenset(esperado)


def _l(id_, desc, mols="", proc="SES-PRC-2025/37572", raiz="60318797"):
    return (id_, raiz, proc, desc, "2026-05-06", mols)


T12 = "CONFORME ESPECIFICACOES NOS ITENS 1 E 2 DO PF.NO.349/2026 - DISPENSA DE LICITACAO NO.388/2025"
T123 = "CONFORME ESPECIFICACOES NOS ITENS 1, 2 E 3 DO PF.NO.106/2026 - DISPENSA DE LICITACAO NO.388/2025"


def test_mesmo_conjunto_de_itens_herda_as_moleculas():
    rows = [_l(1, "CALQUENCE E TAGRISSO " + T12, "ACALABRUTINIBE|OSIMERTINIBE"), _l(2, "MEDICAMENTOS " + T12)]
    assert [(i, m) for i, m, _d, _t in R._decidir_por_itens(rows)] == [(2, ["ACALABRUTINIBE", "OSIMERTINIBE"])]


def test_conjunto_diferente_de_itens_nao_herda():
    """"ITENS 1, 2 E 3": o item 3 é desconhecido — não dá para dizer que são as mesmas moléculas."""
    rows = [_l(1, "CALQUENCE E TAGRISSO " + T12, "ACALABRUTINIBE|OSIMERTINIBE"), _l(2, "MEDICAMENTOS " + T123)]
    assert R._decidir_por_itens(rows) == []


def test_outro_processo_ou_fornecedor_nao_herda():
    base = _l(1, "CALQUENCE E TAGRISSO " + T12, "ACALABRUTINIBE|OSIMERTINIBE")
    assert R._decidir_por_itens([base, _l(2, "MEDICAMENTOS " + T12, proc="SES-PRC-2025/99999")]) == []
    assert R._decidir_por_itens([base, _l(2, "MEDICAMENTOS " + T12, raiz="11111111")]) == []


def test_fonte_com_mais_moleculas_que_itens_nao_serve_de_prova():
    rows = [_l(1, "CALQUENCE, TAGRISSO E LYNPARZA " + T12, "ACALABRUTINIBE|OSIMERTINIBE|OLAPARIBE"),
            _l(2, "MEDICAMENTOS " + T12)]
    assert R._decidir_por_itens(rows) == []


def test_fontes_que_discordam_nao_herdam():
    rows = [_l(1, "A " + T12, "ACALABRUTINIBE|OSIMERTINIBE"), _l(2, "B " + T12, "OLAPARIBE|SELUMETINIBE"),
            _l(3, "MEDICAMENTOS " + T12)]
    assert R._decidir_por_itens(rows) == []


def test_texto_de_anulacao_nunca_herda():
    rows = [_l(1, "CALQUENCE E TAGRISSO " + T12, "ACALABRUTINIBE|OSIMERTINIBE"),
            _l(2, "ANULACAO TOTAL POR LAPSO " + T12)]
    assert R._decidir_por_itens(rows) == []


# ── no banco: herança, rateio estimado e nao_atribuido na ficha ─────────────

@pytest.fixture
def db(db_vazio):
    from services.dados_publicos import licitacoes
    R.garantir_tabelas(db_vazio)
    licitacoes.garantir_tabela(db_vazio)
    return db_vazio


def _ins(conn, chave, tipo, data, valor, desc, num, mols="", pago=0.0, proc="SES-PRC-2025/37572"):
    conn.execute(
        "INSERT INTO dp_compras (uf, fonte, chave, tipo, data, ano_mes, orgao, unidade, fornecedor_cnpj, "
        "fornecedor_raiz, fornecedor_nome, descricao, elemento, num_empenho, processo, situacao, valor, "
        "valor_pago, medicamento, moleculas, marca, coletado_em, rateio_json, rateio_base, rateio_estimado, "
        "pago_calc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("PB", "pb_empenhos", chave, tipo, data, data[:7], "SES-PB", "25101", AZ[1] + "000100", AZ[1], AZ[0],
         desc, 91, num, proc, "", valor, pago, 1 if mols else 0, mols, "", "2026-12-14T00:00:00",
         json.dumps({"base": "igual", "fracoes": {m: 1 / len(mols.split("|")) for m in mols.split("|")}}) if mols else "",
         "igual" if mols else "", 1, pago))


def _semear(db):
    conn = db.get_connection()
    with conn:
        _ins(conn, "orig", "empenho", "2026-05-06", 525889.20, "CALQUENCE ACALABRUTINIBE E TAGRISSO " + T12, "10413",
             "ACALABRUTINIBE|OSIMERTINIBE")
        _ins(conn, "anul", "anulacao", "2026-05-06", 525889.20, "ANULACAO TOTAL POR LAPSO NO HISTORICO.", "10419",
             "ACALABRUTINIBE|OSIMERTINIBE")
        # reemissão: mesmo PF, SEM nome de remédio
        _ins(conn, "reemit", "empenho", "2026-05-06", 525889.20, "AQUISICAO DE MEDICAMENTOS. " + T12, "10420",
             pago=525889.20)
        # itens 1, 2 e 3: o 3 é desconhecido -> NÃO atribuído
        _ins(conn, "gen123", "empenho", "2026-02-25", 2889757.20, "AQUISICAO DE MEDICAMENTOS. " + T123, "3220",
             pago=2889757.20)
        # anulação de um genérico: entra negativa no não atribuído
        _ins(conn, "gen_anul", "anulacao", "2026-02-25", 100.00, "ANULACAO TOTAL POR LAPSO NO PF.", "3216")
        # outro processo da mesma AZ: não pode entrar no não atribuído
        _ins(conn, "outro", "empenho", "2026-03-01", 777.0, "MEDICAMENTOS GRUPO 2 ITEM 1 DO PF 555/2025", "1",
             proc="SES-PRC-2025/01484")


def _ficha(db):
    from services import molecula_ficha as F
    r = F.ficha(db, "acalabrutinibe", filtro=F.Filtro(ufs={"PB"}, hoje=date(2026, 12, 15)))
    return {g["fornecedor"]: g for g in r["concorrencia"]["empenhos_estaduais"]}


def test_ficha_mostra_nao_atribuido_a_parte_sem_somar(db):
    _semear(db)
    g = _ficha(db)[AZ[0]]
    # 10413 (+) e anulação 10419 (−) se anulam; o 10420 ainda NÃO herdou (só a coleta/reclassificador herda)
    assert g["valor"] == 0.0
    # 10420 + 3220 − anulação de 100; o empenho de OUTRO processo (R$ 777) fica de fora
    assert g["nao_atribuido"] == round(525889.20 + 2889757.20 - 100.00, 2)
    assert g["nao_atribuido_empenhos"] == 2


def test_depois_da_heranca_o_10420_entra_na_soma_e_sai_do_nao_atribuido(db):
    _semear(db)
    conn = db.get_connection()
    with conn:
        n = R._herdar_por_itens(conn, {"PB"})
        R._herdar_anulacoes(conn, {"PB"})
    assert n == 1
    ln = dict(conn.execute("SELECT num_empenho, moleculas FROM dp_compras WHERE tipo='empenho'").fetchall())
    assert ln["10420"] == "ACALABRUTINIBE|OSIMERTINIBE" and ln["3220"] == ""
    g = _ficha(db)[AZ[0]]
    # 10413 (+) e 10419 (−) se anulam; sobra o 10420, metade (rateio igual, ESTIMADO) é do acalabrutinibe
    assert g["valor"] == round(525889.20 / 2, 2)
    assert g["rateado"] and g["rateio_estimado"]
    assert g["nao_atribuido"] == round(2889757.20 - 100.00, 2)         # só o 3220 (itens 1,2,3), líquido da anulação


def test_heranca_por_itens_e_idempotente(db):
    _semear(db)
    conn = db.get_connection()
    with conn:
        assert R._herdar_por_itens(conn, {"PB"}) == 1
        assert R._herdar_por_itens(conn, {"PB"}) == 0


def _ler(rel):
    return (RAIZ / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("arq", ["web/frontend/src/pages/MoleculasPage.jsx", "web/frontend/src/utils/moleculaPdf.js"])
def test_tela_e_pdf_mostram_o_nao_atribuido_fora_da_soma(arq):
    t = _ler(arq)
    assert "nao_atribuido" in t and "nao_atribuido_empenhos" in t
    assert "não somado" in t
