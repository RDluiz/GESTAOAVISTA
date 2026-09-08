"""Testes do matcher da §2.5 (`services/matcher_25.py`), incluindo a T4.1.

T4.1 (Onda 4, 03/09/2026): token curto que é a ÚNICA diferença entre duas
entradas do vocabulário nunca é descartado. Sem a regra, FATOR IX × FATOR
VIII × FATOR XIII colapsavam todos em "COAGULACAO" e a §2.5 casaria produtos
distintos como se fossem o mesmo (hemoderivados, interferonas, vacinas — a
faixa de maior valor por unidade).
"""
import os
import sys

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)
os.environ.setdefault("ONCOPROD_DB", ":memory:")

from services.matcher_25 import preparar_mol, preparar_desc, classificar  # noqa: E402


def _cls(mol: str, desc: str):
    m = preparar_mol(mol)
    d = preparar_desc("chave", desc)
    return classificar(m, d)


def test_fator_ix_nao_casa_com_fator_viii():
    """T4.1: FATOR IX não casa com FATOR VIII — colapsavam em COAGULACAO."""
    assert _cls("FATOR IX DE COAGULACAO", "FATOR VIII DE COAGULACAO 500 UI") is None
    assert _cls("FATOR IX DE COAGULACAO", "FATOR XIII DE COAGULACAO") is None


def test_alfa_beta_agalsidase_nao_casam():
    assert _cls("ALFA-AGALSIDASE", "BETA-AGALSIDASE 3,5 MG") is None


def test_alfainterferona_2a_nao_casa_2b():
    assert _cls("ALFAINTERFERONA 2A", "ALFAINTERFERONA 2B") is None


def test_vacinas_distintas_nao_casam():
    assert _cls("VACINA BCG", "VACINA HPV") is None
    assert _cls("VACINA BCG", "VAQTA - VACINA") is None


def test_sufixos_romanos_nao_casam():
    assert _cls("FATOR IX DE COAGULACAO", "FATOR IX 500 UI") is None  # base incompleta


def test_sal_continua_casando():
    """A regra não quebrou o casamento por sal — o objetivo da §2.5."""
    assert _cls("MESILATO DE DOXAZOSINA", "DOXAZOSINA MESILATO 2MG") == "nova"
    assert _cls("SULFATO DE SALBUTAMOL", "Salbutamol 100mcg") == "nova"
    assert _cls("CLORIDRATO DE VANCOMICINA", "VANCOMICINA 500 MG") == "nova"


def test_mesma_molecula_continua_casando():
    assert _cls("FATOR IX DE COAGULACAO", "FATOR IX DE COAGULACAO 500 UI") == "atual"
    assert _cls("DIPIRONA MONOIDRATADA", "DIPIRONA SODICA 500MG") == "relacionada"
