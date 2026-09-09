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


# ═════════════════════════════════════════════════════════════════════════════
# T4.2 — marcador de irmã + aceites da implementação em produção (08/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def test_aceite_seis_pares_casam_nova():
    """Aceite T4.2: os 6 pares do enunciado, hoje sem casamento, casam 'nova'."""
    casos = [
        ("DIPIRONA MONOIDRATADA", "DIPIRONA 500MG/ML"),
        ("LEVOTIROXINA SODICA", "LEVOTIROXINA 100 MG COMP"),
        ("ROSUVASTATINA CALCICA", "ROSUVASTATINA 10 MG COMPRIMIDO"),
        ("MALEATO DE ENALAPRIL", "Enalapril Maleato dosagem: 20"),
        ("CLORIDRATO DE CIPROFLOXACINO MONOIDRATADO",
         "Ciprofloxacino Cloridrato dosagem: 500"),
        ("ACETATO DE LEUPRORRELINA", "Leuprorrelina Acetato concentração: 22,5"),
    ]
    for mol, desc in casos:
        assert _cls(mol, desc) == "nova", f"{mol} x {desc}"


def test_irma_exigida_mesmo_sem_colisao_no_vocabulario():
    """T4.2: a regra vale mesmo sem colisão no vocabulário — a descrição da
    irmã que NÃO vendemos não pode casar com a nossa (FATOR VIII x FATOR IX)."""
    # Só carregamos FATOR VIII; a descrição é de FATOR IX — NÃO pode casar.
    assert _cls("FATOR VIII DE COAGULACAO", "FATOR IX DE COAGULACAO 500 UI") is None
    # Descrição GENÉRICA (sem o marcador): não casa — pode ser qualquer irmã.
    assert _cls("FATOR VIII DE COAGULACAO", "FATOR DE COAGULACAO 500 UI") is None
    # A irmã certa, com o marcador, casa.
    assert _cls("FATOR VIII DE COAGULACAO", "FATOR VIII DE COAGULACAO 500 UI") == "atual"


def test_alfa_agalsidase_nao_casa_beta_sem_colisao():
    """Só carregamos ALFA-AGALSIDASE; descrição de BETA não casa."""
    assert _cls("ALFA-AGALSIDASE", "BETA-AGALSIDASE 3,5 MG") is None
    assert _cls("ALFA-AGALSIDASE", "AGALSIDASE 3,5 MG") is None  # genérica


def test_vacina_bcg_nao_casa_hpv_sem_colisao():
    assert _cls("VACINA BCG", "VACINA HPV") is None
    assert _cls("VACINA BCG", "VACINA") is None  # genérica sem o marcador


def test_sulfadiazina_de_prata_nao_vira_nova():
    """SULFADIAZINA x SULFADIAZINA DE PRATA: a molécula NÃO tem marcador de
    irmã (a 'irmã' PRATA está só na descrição), então a regra de irmã não se
    aplica. O casamento 'atual' por substring é PRÉ-EXISTENTE (o estrito de
    produção já casa hoje) e o kill-switch desligado o preserva byte a byte.
    O que esta onda não pode fazer é piorar: a descrição não pode virar
    'nova'/'relacionada' quando o estrito não casar. (Separar PRATA de
    TRI-HIDRATADA — mesmo padrão, que DEVE casar — exige semântica de
    segundo-ativo, fora do alcance de regra de forma.)"""
    r = _cls("SULFADIAZINA", "SULFADIAZINA DE PRATA POMADA")
    assert r in (None, "atual")  # nunca 'nova'/'relacionada'
    assert r != "nova" and r != "relacionada"


def test_proteina_c_nao_casa_descricao_sem_marcador():
    """PROTEINA C x descrição que contém PROTEINA mas SEM o marcador 'C' —
    pode ser a proteína C reativa (exame) ou outra — não casa (a guarda de
    irmã exige o C como PALAVRA na descrição)."""
    assert _cls("PROTEINA C", "DETERMINACAO QUANTITATIVA DE PROTEINA") is None
    # Com o marcador C presente como palavra, casa (é a molécula).
    assert _cls("PROTEINA C", "PROTEINA C 500 UI") == "atual"


def test_irma_certa_com_base_contigua_casa_nova():
    """A irmã correta (marcador presente + base contígua) segue casando."""
    assert _cls("ALFAINTERFERONA 2A", "ALFAINTERFERONA 2A 3 MUI") == "atual"
    assert _cls("BETAINTERFERONA 1A", "BETAINTERFERONA 1A 30 MCG") == "atual"


def test_t41_afrouxada_azitromicina_volta():
    """Decisão do Luiz (09/09): com a T4.1 subordinada ao marcador_irma,
    AZITROMICINA DI-HIDRATADA x 'AZITROMICINA 500 MG' volta a casar 'nova'
    (o DI/TRI não é marcador de irmã — era falso negativo da T4.1)."""
    assert _cls("AZITROMICINA DI-HIDRATADA", "AZITROMICINA 500 MG COMPRIMIDO") == "nova"
    assert _cls("HEPARINA SODICA SUINA", "HEPARINA SODICA 5 ML IV SOLUCAO INJETAVEL 5000UI/ML") == "nova"
    assert _cls("MEROPENEM TRI-HIDRATADO", "MEROPENEM 500 MG PO PARA SOLUCAO INJETAVEL") == "nova"


def test_t41_afrouxada_irmas_continuam_bloqueadas():
    """O aceite crítico: os bloqueios de irmã (que a T4.2 cobre) continuam —
    FATOR VIII x FATOR IX NÃO pode voltar a casar."""
    assert _cls("FATOR VIII DE COAGULACAO", "FATOR IX DE COAGULACAO 500 UI") is None
    assert _cls("ALFA-AGALSIDASE", "BETA-AGALSIDASE 3,5 MG") is None
    assert _cls("VACINA BCG", "VACINA HPV") is None
    assert _cls("PROTEINA C", "DETERMINACAO QUANTITATIVA DE PROTEINA") is None
    # A irmã certa continua casando.
    assert _cls("FATOR VIII DE COAGULACAO", "FATOR VIII DE COAGULACAO 500 UI") == "atual"


def test_brometo_rocuronio_nao_casa_brometo_tiotropio():
    """BASE-VIRA-O-SAL: ânion BROMETO removido dos dois lados — ROCURÔNIO
    (bloqueador neuromuscular) não casa com TIOTRÓPIO (broncodilatador)."""
    assert _cls("BROMETO DE ROCURÔNIO", "BROMETO DE TIOTROPIO 2,5 MCG") is None


def test_carbonato_litio_nao_casa_carbonato_calcio():
    """BASE-VIRA-O-SAL: CARBONATO não pode ser a base — lítio não casa com cálcio."""
    assert _cls("CARBONATO DE LITIO", "CARBONATO DE CALCIO 500MG COMPRIMIDO") is None


def test_imunoglobulina_g_nao_casa_anti_rho():
    """BASE-VIRA-O-SAL: classe IMUNOGLOBULINA sozinha não casa (G é unidade)."""
    assert _cls("IMUNOGLOBULINA G", "IMUNOGLOBULINA ANTI-RHO (D) 300MCG") is None


def test_brometo_rocuronio_casa_rocuronio_brometo():
    """BASE-VIRA-O-SAL: com o ânion removível dos dois lados, a ordem do PNCP
    ('Rocurônio Brometo') casa com a nossa ('BROMETO DE ROCURÔNIO') como 'nova'
    — a correção não pode ser cega demais."""
    assert _cls("BROMETO DE ROCURÔNIO", "Rocurônio Brometo 10 MG/ML") == "nova"
