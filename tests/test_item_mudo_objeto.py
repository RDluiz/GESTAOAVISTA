"""Achado sem descrição de item — o olho ficava amarelo mesmo sabendo quem levou.

Relatado pelo Luiz em 11/09/2026, no contrato 12844-03-2026 da SESA-CE: o cartão
dizia "CONTRATO NOVO — SEM VENCEDOR / nenhum item do PNCP casou com esta
apresentação", e logo abaixo listava três achados, os três 🔴 CM HOSPITALAR S.A.

A causa: o casamento de apresentação lia SÓ `descricao_item`, e os três itens
vieram vazios. Sem dose nem forma não há casamento, e sem casamento o status cai
para INDEFINIDO — amarelo. Mas o OBJETO dizia tudo:

    "AQUISIÇÃO DE PEMBROLIZUMABE, SOLUCAO INJETAVEL, FRASCO/AMPOLA 4ML, 100MG/4ML"

que é exatamente a nossa "KEYTRUDA 100MG 4ML SOL INJ X 4ML".

Tamanho medido: **1.203 dos 6.815 achados (17,7%) chegam sem descrição de item**;
entre os POSTERIORES — os que decidem a cor — são **342 de 1.466 (23,3%)**, e em
**262** deles o objeto declara dose ou volume.

O objeto é o texto do EDITAL, não do item. Por isso só vale quando declara UMA
dose: listando 150 mg e 200 mg, `extrair_dose_mg` devolveria a maior e casaria a
linha errada. É a trava de `analisar_inequivoco`.
"""
from datetime import date, timedelta

import pytest

from services.apresentacao import analisar_inequivoco, doses_distintas
from services.pncp_service import carregar_flags

CNPJ = "07954571000104"
PA = "PEMBROLIZUMABE"
NOSSA = "KEYTRUDA 100MG 4ML SOL INJ X 4ML"
# Datas RELATIVAS a hoje. O teste nasceu com vigência fixa em 08/10/2026 e
# "quebrou" sozinho em 26/10/2026: vencido o contrato, a referência passa a ser
# o fim da vigência (`referencia = ini if vig >= hoje else vig` em
# `carregar_flags`) e o achado de 21/08 vira ANTERIOR — amarelo, como a regra
# manda. O que se testa aqui é o item mudo, não a passagem do calendário: o
# contrato fica sempre vigente e o achado sempre depois do início.
HOJE = date.today()
INICIO = (HOJE - timedelta(days=200)).isoformat()
VIGENCIA = (HOJE + timedelta(days=165)).isoformat()
PUBLICACAO = (HOJE - timedelta(days=60)).isoformat()

OBJETO = ("AQUISIÇÃO DE PEMBROLIZUMABE, SOLUCAO INJETAVEL, FRASCO/AMPOLA 4ML, "
          "100MG/4ML PARA ATENDER DEMANDA JUDICIAL")


def _monta(conn, *, objeto, descricao_item="", fornecedor="CM HOSPITALAR S.A."):
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("12844-03-2026", "07.954.571/0001-04", "SESA CE", "CE", PA,
                  NOSSA, VIGENCIA, INICIO, 1000.0))
    conn.execute("""INSERT INTO pncp_cruzamentos
                    (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente,
                     numero_controle, data_publicacao, posterior, status,
                     fornecedor, descricao_item, objeto)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                 (CNPJ, PA, "SESA CE", "CE", "C-2026-1", PUBLICACAO, 1,
                  "CONCORRENTE", fornecedor, descricao_item, objeto))
    conn.commit()


@pytest.fixture
def caso_do_luiz(db_vazio):
    conn = db_vazio.get_connection()
    _monta(conn, objeto=OBJETO)
    conn.close()
    return db_vazio


def test_item_mudo_com_objeto_claro_deixa_de_ser_amarelo(caso_do_luiz):
    f = carregar_flags(caso_do_luiz)[f"{CNPJ}|{PA}|{NOSSA}"]
    assert f["status"] == "CONCORRENTE", "o objeto diz a apresentação; não é 'sem vencedor'"
    assert f["fornecedor"] == "CM HOSPITALAR S.A."


def test_a_tela_sabe_que_a_apresentacao_veio_do_objeto(caso_do_luiz):
    """Casar pelo objeto é afirmação mais fraca do que casar item a item."""
    f = carregar_flags(caso_do_luiz)[f"{CNPJ}|{PA}|{NOSSA}"]
    assert f["casado_por_objeto"] is True
    assert f["apresentacao_divergente"] is False, \
        "aqui a apresentação CASOU (pelo objeto) — não é o caso divergente"


def test_item_descrito_nao_usa_o_objeto(db_vazio):
    conn = db_vazio.get_connection()
    _monta(conn, objeto="AQUISIÇÃO DE MEDICAMENTOS DIVERSOS 500MG",
           descricao_item="PEMBROLIZUMABE 100MG SOLUCAO INJETAVEL")
    conn.close()
    f = carregar_flags(db_vazio)[f"{CNPJ}|{PA}|{NOSSA}"]
    assert f["status"] == "CONCORRENTE"
    assert f["casado_por_objeto"] is False, "havendo descrição de item, o objeto não entra"


def test_objeto_com_duas_doses_nao_casa_a_apresentacao(db_vazio):
    """A trava: com 150 mg E 200 mg no objeto não dá para saber qual item é qual.

    A apresentação NÃO casa — mas, pela regra do Luiz (ver
    test_apresentacao_divergente.py), o achado decidido ainda acende, com a
    ressalva `apresentacao_divergente`. O que este teste garante é que o
    casamento não aconteceu: `casado_por_objeto` continua falso.
    """
    conn = db_vazio.get_connection()
    _monta(conn, objeto="ATA 98/2025 — Abemaciclibe 150 mg e 200 mg comprimido revestido")
    conn.close()
    f = carregar_flags(db_vazio)[f"{CNPJ}|{PA}|{NOSSA}"]
    assert f["casado_por_objeto"] is False, "duas doses: o objeto não pode casar"
    assert f["apresentacao_divergente"] is True, "acende, mas com ressalva"


def test_objeto_generico_nao_casa_a_apresentacao(db_vazio):
    conn = db_vazio.get_connection()
    _monta(conn, objeto="AQUISIÇÃO DE MEDICAMENTOS DIVERSOS PARA A REDE")
    conn.close()
    f = carregar_flags(db_vazio)[f"{CNPJ}|{PA}|{NOSSA}"]
    assert f["casado_por_objeto"] is False
    assert f["apresentacao_divergente"] is True


@pytest.mark.parametrize("texto,doses", [
    ("PEMBROLIZUMABE, SOLUCAO INJETAVEL, FRASCO/AMPOLA 4ML, 100MG/4ML", 1),
    ("Abemaciclibe 200 mg comprimido revestido - ATA 98/2025", 1),
    ("Abemaciclibe 150 mg e 200 mg comprimido revestido", 2),
    ("aquisição de medicamentos diversos", 0),
])
def test_contagem_de_doses_distintas(texto, doses):
    assert doses_distintas(texto) == doses


def test_analisar_inequivoco_recusa_ambiguidade():
    assert analisar_inequivoco("Abemaciclibe 150 mg e 200 mg comprimido").dose_mg is None
    assert analisar_inequivoco("Abemaciclibe 200 mg comprimido").dose_mg == 200.0
