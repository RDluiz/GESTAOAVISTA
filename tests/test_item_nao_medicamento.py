"""Item que NÃO é medicamento não confirma molécula (09/12/2026).

O defeito: o pregão 4814/2026 da EBSERH-CE (materiais de laboratório) aparecia em
Oportunidades porque o item "Antibiograma princípio ativo: ciprofloxacino,
dosagem: 5" (disco de teste) cita a molécula. A conferência de itens de
Oportunidades/Prospecção e a de Cruzamentos só olhavam se o NOME da molécula
estava no texto; só a busca por órgão excluía antibiograma, reagente e exame.
Descrições abaixo são reais (cache de itens / dados.db).
"""
import pytest

from services.item_nao_medicamento import item_nao_e_medicamento


@pytest.mark.parametrize("desc", [
    "Antibiograma princípio ativo: ciprofloxacino, dosagem: 5",
    "ANTIBIOTICO PARA ANTIBIOGRAMA-VANCOMICINA .- 50 DISCOS.",
    "Reagente Para Diagnóstico Clínico 3 tipo: conjunto completo para automação",
    "DOSAGEM DE CARBAMAZEPINA",
    "DOSAGEM DE FIBRINOGENIO",
    "EXAME DE SANGUE (HEMOGRAMA) CARBAMAZEPINA",
    "TESTE, dosagem de progesterona, em soro ou plasma humano",
])
def test_item_de_laboratorio_nao_e_medicamento(desc):
    assert item_nao_e_medicamento(desc) is True


@pytest.mark.parametrize("desc", [
    "AFLIBERCEPTE 40MG/ML SERINGA PRENCHIDA",
    "ALTEPLASE 20 MG/20 ML. CONTEM: 1 FRASCO-AMPOLA COM 0,9 G DE PO LIOFILIZADO",
    "BEVACIZUMABE 25 MG/ML SOLUCAO INJETAVEL (FRASCO-AMPOLA 16 ML).",
    "Ampicilina",
    "VANCOMICINA 500 MG PO LIOFILIZADO",
    "CARBAMAZEPINA 200 MG COMPRIMIDO",
])
def test_medicamento_de_verdade_continua_passando(desc):
    assert item_nao_e_medicamento(desc) is False


def test_servico_nao_e_medicamento():
    assert item_nao_e_medicamento("CIPROFLOXACINO 500 MG", "S") is True
    assert item_nao_e_medicamento("CIPROFLOXACINO 500 MG", "M") is False


def test_descricao_vazia_nao_derruba():
    assert item_nao_e_medicamento("") is False
    assert item_nao_e_medicamento(None) is False
