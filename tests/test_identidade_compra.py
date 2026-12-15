"""Mesma compra em duas fontes conta UMA vez; dispensa fica separada do pregão (pedido do Luiz, 15/12/2026).

Medido no dados.db nesse dia: 532 compras do Compras.gov estavam em `compras_gov` (PNCP) e em
`comprasgov_preco` ao mesmo tempo; 1.082 itens com a mesma chave (idCompra + item), quantidade idêntica.
"""
import pytest

from services import identidade_compra as I
from services import molecula_ficha as F

from tests.test_molecula_ficha import HOJE, db  # noqa: F401  (fixture reaproveitada)


@pytest.mark.parametrize("fonte,chave,raiz,esperado", [
    ("compras_gov", "cg9253020500079202600002", "33333333", ("92530205000792026", 2, "33333333")),
    ("comprasgov_preco", "pp9253020500079202600002-33333333", "33333333", ("92530205000792026", 2, "33333333")),
    ("comprasgov_preco", "pp9253020500079202600015-", "33333333", ("92530205000792026", 15, "33333333")),
    ("pb_compras", "1d6d3b64a7a7888f6e9c", "33333333", None),          # portal próprio: sem idCompra
    ("compras_gov", "cg925302", "33333333", None),                      # chave que não bate: não adivinha
    ("compras_gov", "cg9253020500079202600002", "", None),              # sem fornecedor: sem prova
])
def test_id_do_item(fonte, chave, raiz, esperado):
    assert I.id_do_item(fonte, chave, raiz) == esperado


@pytest.mark.parametrize("modalidade,fonte,esperado", [
    ("Pregão", "comprasgov_preco", "licitacao"), ("PREGÃO ELETRÔNICO", "pb_compras", "licitacao"),
    ("Ata de registro de preços", "comprasgov_preco", "licitacao"), ("Dispensa", "comprasgov_preco", "direta"),
    ("DISPENSA DE LICITAÇÃO", "pb_compras", "direta"), ("Dispensa Presencial", "x", "direta"),
    ("Inexigibilidade", "x", "direta"), ("INEXIGIBILIDADE", "pb_compras", "direta"),
    ("Contrato 000122025", "transparencia_contrato", "contrato"), ("", "", "licitacao"), (None, None, "licitacao"),
])
def test_tipo_contratacao(modalidade, fonte, esperado):
    assert I.tipo_contratacao(modalidade, fonte) == esperado


def _l(fonte, idc, forn="33333333", marca="", preco=10.0, qtd=100.0):
    return {"fonte_bruta": fonte, "id_item": idc, "fornecedor": forn, "marca_informada": marca, "marca": marca,
            "laboratorio": "", "preco": preco, "quantidade": qtd}


def test_deduplicar_fica_com_a_fonte_do_pncp_e_herda_a_marca():
    k = ("1", 2, "33333333")
    mantidas, removidas = I.deduplicar([_l("comprasgov_preco", k, marca="CALQUENCE", preco=394.64),
                                        _l("compras_gov", k, preco=394.6)])
    assert [r["fonte_bruta"] for r in mantidas] == ["compras_gov"] and len(removidas) == 1
    assert mantidas[0]["marca"] == "CALQUENCE" and mantidas[0]["preco"] == 394.6   # preço do PNCP, marca da outra


def test_deduplicar_nao_mexe_no_que_nao_e_provado():
    a, b = _l("compras_gov", ("1", 2, "33333333")), _l("comprasgov_preco", ("1", 2, "44444444"))   # outro fornecedor
    c, d = _l("compras_gov", ("1", 3, "33333333")), _l("comprasgov_preco", ("2", 3, "33333333"))   # outra compra
    e, f = _l("pb_compras", None), _l("comprasgov_preco", None)                                    # sem identidade
    out, rem = I.deduplicar([a, b, c, d, e, f])
    assert len(out) == 6 and rem == []


def test_deduplicar_duas_linhas_da_mesma_fonte_nao_sao_repeticao_entre_fontes():
    k = ("1", 2, "33333333")
    out, rem = I.deduplicar([_l("comprasgov_preco", k), _l("comprasgov_preco", k, preco=11.0)])
    assert len(out) == 2 and rem == []


def _lic(db, chave, fonte, forn_raiz, qtd, preco, mod="", numlic="", orgao="SES PB", data="2026-06-10"):
    with db.get_connection() as conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, data, descricao, fornecedor_nome, "
                     "fornecedor_raiz, fornecedor_cnpj, molecula_chave, marca, quantidade, valor_unit_homologado, "
                     "modalidade, numero_licitacao) VALUES ('PB',?,?,?,?,'BEVACIZUMABE 25 MG/ML','FORN',?,?,'BEVACIZUMABE',"
                     "'',?,?,?,?)", (chave, fonte, orgao, data, forn_raiz, forn_raiz + "000100", qtd, preco, mod, numlic))


def _pb(db):
    r = F.ficha(db, "bevacizumabe", hoje=HOJE)["concorrencia"]
    return r, next(u for u in r["contratado_total"]["ufs"] if u["uf"] == "PB")


def test_ficha_conta_a_mesma_compra_uma_vez_e_separa_a_dispensa(db):
    base = _pb(db)[1]["valor"]                       # linhas que já existiam no fixture
    _lic(db, "cg9253020500079202600002", "compras_gov", "33333333", 100, 10.0, "Pregão", "79/2026")
    _lic(db, "pp9253020500079202600002-33333333", "comprasgov_preco", "33333333", 100, 10.02, "Pregão", "79/2026")  # REPETIDA
    _lic(db, "pp9253020500079202600003-33333333", "comprasgov_preco", "33333333", 5, 50.0, "Pregão", "79/2026")     # item só aqui
    _lic(db, "pp9253020500088202600001-33333333", "comprasgov_preco", "33333333", 100, 10.0, "Pregão", "88/2026")  # outra compra
    _lic(db, "disp1", "pb_compras", "44444444", 2, 500.0, "DISPENSA DE LICITAÇÃO", "388/2025")
    conc, g = _pb(db)
    assert g["valor"] == round(base + 1000.0 + 250.0 + 1000.0 + 1000.0, 2)       # a repetida (R$ 1.002,00) ficou de fora
    assert conc["contratado_total"]["repetidas_removidas"] == {"itens": 1, "valor": 1002.0}
    assert g["valor_direta"] == 1000.0 and g["itens_direta"] == 1                 # dispensa separada
    assert g["valor_licitacao"] == round(g["valor"] - 1000.0, 2) and g["valor_contrato"] == 0.0
    assert g["valor_possivel_repeticao"] > 0        # mesma qtd em compras distintas: só aviso, valor mantido


@pytest.mark.parametrize("arq", ["web/frontend/src/pages/MoleculasPage.jsx", "web/frontend/src/utils/moleculaPdf.js"])
def test_tela_e_pdf_separam_dispensa_e_dizem_o_que_foi_deduplicado(arq):
    from pathlib import Path
    t = (Path(__file__).resolve().parents[1] / arq).read_text(encoding="utf-8")
    for trecho in ("Dispensa / inexigibilidade", "valor_direta", "valor_licitacao", "repetidas_removidas"):
        assert trecho in t, (arq, trecho)
