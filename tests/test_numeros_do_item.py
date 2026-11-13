"""A conferência não pode mais jogar fora quantidade e preço (06/10/2026).

O defeito: `confirmar_moleculas_nos_itens` baixava o item COM quantidade e
preço, usava só a descrição para confirmar a molécula e descartava os números.
22.336 linhas ficaram com 0. Ver `item_sem_quantidade_e_preco` na memória.
"""
import pytest

from services.oportunidades_service import _completar_numeros_do_item


ITEM = {"descricao": "PONATINIBE 15 MG", "quantidade": 9720.0,
        "valorUnitarioEstimado": 324.62, "valorTotal": 3155306.40}


def _linha_prospeccao(**extra):
    base = {"quantidade": 0.0, "preco_unitario": 0.0, "valor_total": 0.0}
    base.update(extra)
    return base


def test_preenche_os_tres_campos_zerados():
    linha = _linha_prospeccao()
    _completar_numeros_do_item(linha, ITEM)
    assert linha["quantidade"] == 9720.0
    assert linha["preco_unitario"] == 324.62
    assert linha["valor_total"] == 3155306.40


def test_nunca_sobrescreve_valor_homologado():
    """Preço praticado pelo concorrente vale mais que estimativa de edital."""
    linha = _linha_prospeccao(quantidade=500.0, preco_unitario=99.0, valor_total=49500.0)
    _completar_numeros_do_item(linha, ITEM)
    assert linha["quantidade"] == 500.0
    assert linha["preco_unitario"] == 99.0
    assert linha["valor_total"] == 49500.0


def test_item_sem_numeros_nao_inventa_nada():
    linha = _linha_prospeccao()
    _completar_numeros_do_item(linha, {"descricao": "X"})
    assert linha == {"quantidade": 0.0, "preco_unitario": 0.0, "valor_total": 0.0}


def test_nao_calcula_total_a_partir_de_qtd_vezes_unitario():
    """Total ausente é total ausente — estimativa nossa não vira dado do edital."""
    linha = _linha_prospeccao()
    _completar_numeros_do_item(
        linha, {"quantidade": 10, "valorUnitarioEstimado": 5.0})
    assert linha["quantidade"] == 10
    assert linha["preco_unitario"] == 5.0
    assert linha["valor_total"] == 0.0


def test_preenche_parcialmente_quando_so_a_quantidade_existe():
    linha = _linha_prospeccao()
    _completar_numeros_do_item(linha, {"quantidade": 12})
    assert linha["quantidade"] == 12
    assert linha["preco_unitario"] == 0.0


def test_so_mexe_em_chave_que_a_linha_ja_tem():
    """Oportunidades e Prospecção têm formatos diferentes (_COLS)."""
    linha = {"valor_estimado": 0.0}          # formato Oportunidades
    _completar_numeros_do_item(linha, ITEM)
    assert linha == {"valor_estimado": 3155306.40}
    assert "quantidade" not in linha


@pytest.mark.parametrize("ruim", [None, "", "abc", -5, 0])
def test_valor_invalido_ou_negativo_e_ignorado(ruim):
    linha = _linha_prospeccao()
    _completar_numeros_do_item(linha, {"quantidade": ruim})
    assert linha["quantidade"] == 0.0
