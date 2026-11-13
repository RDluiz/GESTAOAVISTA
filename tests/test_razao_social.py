"""Laboratório colado no princípio ativo virava "molécula" (09/11/2026).

Caso real: produto prioritário 598 (OJJAARA) com principio_ativo
"GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE MOMELOTINIBE MONOIDRATADO".
A aba Mercado ganhou as moléculas BRASIL, GLAXOSMITHKLINE e DICLORIDRATO;
BRASIL casou com "Policlínica Estadual Brasil" e a despesa virou medicamento.
"""
import pytest

from services.razao_social import tem_razao_social, tirar_razao_social
from services.dados_publicos import repositorio

PA_598 = "GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE MOMELOTINIBE MONOIDRATADO"
LAB_598 = "GLAXOSMITHKLINE BRASIL LTDA"


def test_tira_o_laboratorio_do_principio_ativo():
    assert tirar_razao_social(PA_598, LAB_598) == "DICLORIDRATO DE MOMELOTINIBE MONOIDRATADO"
    assert tem_razao_social(PA_598, LAB_598)


@pytest.mark.parametrize("pa,lab", [
    ("TRIFENATATO DE VILANTEROL", LAB_598),
    ("SULFATO DE MAGNESIO", "LABORATORIO X"),
    ("PEMBROLIZUMABE", "MERCK SHARP & DOHME"),
    ("CLORIDRATO DE SACUBITRIL + VALSARTANA", "NOVARTIS BIOCIENCIAS S.A"),
])
def test_principio_ativo_limpo_nao_muda(pa, lab):
    assert tirar_razao_social(pa, lab) == pa
    assert not tem_razao_social(pa, lab)


@pytest.fixture
def db(db_vazio):
    repositorio.garantir_tabelas(db_vazio)
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO produtos_prioritarios (nome, principio_ativo, molecula, laboratorio) "
                     "VALUES ('OJJAARA | momelotinibe 200 mg', ?, ?, ?)",
                     (PA_598, "GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE MOMELOTINIBE", LAB_598))
    conn.close()
    return db_vazio


def test_catalogo_do_mercado_nao_cria_molecula_brasil(db):
    cat = repositorio.carregar_catalogo(db)
    assert "MOMELOTINIBE" in cat.termos
    for falso in ("BRASIL", "GLAXOSMITHKLINE", "DICLORIDRATO", "LTDA"):
        assert falso not in cat.termos, falso
    assert cat.moleculas_em("MOMELOTINIBE 200 MG COMPRIMIDO") == ["MOMELOTINIBE"]


def test_policlinica_brasil_nao_vira_medicamento(db):
    """Descrição real (GO, AGIR, R$ 17,7 mi): repasse de contrato de gestão."""
    cat = repositorio.carregar_catalogo(db)
    desc = ("REPASSE DE RECURSOS FINANCEIROS, REFERENTE À PACTUAÇÃO DE CONTRATO DE GESTÃO PARA O "
            "GERENCIAMENTO E OPERACIONALIZAÇÃO DA POLICLÍNICA ESTADUAL BRASIL BRUNO DE BASTOS NETO")
    med, mols, _ = repositorio.classificar(desc, None, "empenho", cat)
    assert (med, mols) == (0, "")


def test_cruzamento_nao_cria_chave_com_laboratorio(db):
    from services.dados_publicos import cruzamento
    conn = db.get_connection()
    try:
        universo = cruzamento._universo(conn)
    finally:
        conn.close()
    chaves = universo[0]
    tokens = {t for chave in chaves for t in chave}
    assert "MOMELOTINIBE" in tokens
    for falso in ("GLAXOSMITHKLINE", "BRASIL", "LTDA"):
        assert falso not in tokens, falso
    # o laboratório continua guardado como laboratório, não como molécula
    labs = set().union(*(d["labs"] for d in chaves.values()))
    assert any("GLAXOSMITHKLINE" in l for l in labs)
