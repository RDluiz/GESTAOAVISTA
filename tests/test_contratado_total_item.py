"""Valor total contratado do item, por UF, de TODOS os fornecedores (pedido do Luiz, 15/12/2026).

Caso real (acalabrutinibe/PB): dois pregões da AstraZeneca com 14.400 comprimidos cada
(Compras PB 103/2026 a R$ 386,08 e Compras.gov 79/2026 a R$ 394,64) = R$ 11.242.368,00,
com alerta de possível repetição por terem a mesma quantidade.
"""
from pathlib import Path

import pytest

from services.molecula_ficha import totais_contratados

RAIZ = Path(__file__).resolve().parents[1]


def _l(uf="PB", forn="60318797", qtd=14400.0, preco=386.08, nosso=False, numero="103/2026", ata=True, origem="Compras PB"):
    return {"uf": uf, "fornecedor_raiz": forn, "fornecedor": "AZ", "quantidade": qtd, "preco": preco, "nosso": nosso,
            "numero": numero, "registro_preco": ata, "origem": origem}


def test_soma_quantidade_vezes_preco_de_todos_os_fornecedores():
    t = totais_contratados([_l(), _l(forn="11111111", qtd=10.0, preco=100.0, numero="5/2026", ata=False),
                            _l(forn="22222222", qtd=2.0, preco=50.0, nosso=True, numero="9/2026", ata=False)])
    g = t["ufs"][0]
    assert g["valor"] == round(14400 * 386.08 + 1000.0 + 100.0, 2)
    assert g["valor_nosso"] == 100.0 and g["valor_outros"] == round(14400 * 386.08 + 1000.0, 2)
    assert g["valor_ata"] == round(14400 * 386.08, 2)            # só a ata é "teto"
    assert g["itens"] == 3 and g["fornecedores"] == 3 and t["valor"] == g["valor"]


def test_caso_real_acalabrutinibe_pb_com_alerta_de_repeticao():
    t = totais_contratados([_l(), _l(preco=394.64, numero="79/2026", ata=False, origem="Compras.gov.br")])
    g = t["ufs"][0]
    assert g["valor"] == 11242368.0
    assert g["licitacoes_mesma_qtd"] == 2 and g["valor_possivel_repeticao"] == 5559552.0   # o menor dos dois


def test_mesma_licitacao_em_duas_linhas_nao_e_repeticao():
    """Duas linhas do MESMO pregão com a mesma quantidade (itens iguais) não disparam o alerta."""
    t = totais_contratados([_l(), _l(preco=390.0)])
    assert t["ufs"][0]["valor_possivel_repeticao"] == 0.0 and t["ufs"][0]["licitacoes_mesma_qtd"] == 0


def test_linha_sem_preco_ou_quantidade_fica_fora_e_e_contada():
    t = totais_contratados([_l(), _l(preco=None, numero="2"), _l(qtd=0.0, numero="3")])
    assert t["itens"] == 1 and t["sem_valor"] == 2 and t["valor"] == round(14400 * 386.08, 2)


def test_ufs_separadas_e_ordenadas_pelo_valor():
    t = totais_contratados([_l(uf="PB", qtd=1.0, preco=10.0), _l(uf="CE", qtd=1.0, preco=99.0, numero="7")])
    assert [g["uf"] for g in t["ufs"]] == ["CE", "PB"]


def test_sem_linhas():
    assert totais_contratados([]) == {"ufs": [], "valor": 0.0, "itens": 0, "sem_valor": 0}


@pytest.mark.parametrize("arq", ["web/frontend/src/pages/MoleculasPage.jsx", "web/frontend/src/utils/moleculaPdf.js"])
def test_tela_e_pdf_mostram_o_total_contratado(arq):
    t = (RAIZ / arq).read_text(encoding="utf-8")
    assert "Valor total contratado do item" in t and "valor_ata" in t and "valor_possivel_repeticao" in t
