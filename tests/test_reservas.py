"""
recalcular_reservas — a regra de negócio mais delicada do sistema.

O que ela faz: recebe o histórico de "fotos" diárias da planilha de reservas
(uma exportação por dia) e colapsa em uma linha por reserva real, mantendo a
ocorrência mais recente de cada identidade.

Por que é delicada: a identidade de uma reserva é definida por uma LISTA BRANCA
de 13 colunas (COLUNAS_ESTAVEIS_RESERVA). Tudo que está fora dessa lista —
datas de etapa, status, quantidade, valores, NF, observação — pode mudar de um
dia para o outro sem que aquilo vire uma reserva nova.

Se a lista mudar sem cuidado, os dois erros possíveis são graves e silenciosos:
  - lista larga demais  -> a mesma reserva vira várias (foi o bug de 01/07/2026,
                           que gerava 100 linhas onde devia ter 1);
  - lista estreita demais -> reservas distintas se fundem e some trabalho real.

Nenhum dos dois gera exceção. Só número errado na tela.
"""
import pandas as pd
import pytest


def _monta(linha, *especs):
    return pd.DataFrame([linha(*e) for e in especs])


# --------------------------------------------------------------------------
# Colapso por identidade
# --------------------------------------------------------------------------

def test_mesma_identidade_em_varias_datas_colapsa_para_uma(utils, reservas_exemplo):
    """Três fotos da mesma reserva em dias diferentes = UMA reserva.

    Quantidade e status mudaram entre as fotos (10 → 8 → 5, ABERTO → ENTREGUE).
    Isso é o ciclo normal de uma entrega parcial, não três reservas.
    """
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("02/07/2026", "2026NE1", "PROD A", "8",  "PARCIAL"),
                ("03/07/2026", "2026NE1", "PROD A", "5",  "ENTREGUE"))
    r = utils.recalcular_reservas(df)
    assert len(r) == 1


def test_colapso_mantem_a_ocorrencia_mais_recente(utils, reservas_exemplo):
    """Ao colapsar, o que sobra é a foto MAIS NOVA — não a primeira.

    Importa muito: é de onde saem quantidade e status exibidos. Se sobrasse a
    mais antiga, a tela mostraria 10 unidades ABERTO para algo já entregue.
    """
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("03/07/2026", "2026NE1", "PROD A", "5",  "ENTREGUE"))
    r = utils.recalcular_reservas(df)
    assert r["DATA_REF_OUTLOOK"].iloc[0] == "03/07/2026"
    assert r["QTD"].iloc[0] == "5"
    assert r["STATUS"].iloc[0] == "ENTREGUE"


def test_identidades_diferentes_nao_colapsam(utils, reservas_exemplo):
    """Empenho e produto diferentes = reservas diferentes. Nada se funde."""
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("01/07/2026", "2026NE2", "PROD B", "10", "ABERTO"))
    assert len(utils.recalcular_reservas(df)) == 2


@pytest.mark.parametrize("coluna_mutavel, valor_novo", [
    ("QTD",    "999"),
    ("STATUS", "CANCELADO"),
])
def test_coluna_fora_da_identidade_nao_cria_reserva_nova(utils, reservas_exemplo,
                                                         coluna_mutavel, valor_novo):
    """O coração da regra: mudar coluna que NÃO é de identidade não duplica.

    Este é o teste que pega o bug de 01/07/2026 se ele voltar. Naquela versão,
    ~30 das 48 colunas entravam na identidade — bastava a quantidade cair por
    uma entrega parcial para o item virar "reserva nova", e o total inflava.
    """
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("02/07/2026", "2026NE1", "PROD A", "10", "ABERTO"))
    df.loc[1, coluna_mutavel] = valor_novo
    assert len(utils.recalcular_reservas(df)) == 1


@pytest.mark.parametrize("coluna_identidade, valor_novo", [
    ("EMPENHO",          "2026NE999"),
    ("PRODUTO",          "PROD OUTRO"),
    ("PEDIDO DE VENDA",  "PV999"),
    ("CONTRATO",         "99/2026"),
])
def test_coluna_de_identidade_cria_reserva_nova(utils, reservas_exemplo,
                                                coluna_identidade, valor_novo):
    """O inverso: mudar coluna de identidade TEM que separar as reservas.

    Se este teste quebrar, a lista branca encolheu e reservas distintas estão
    se fundindo — some trabalho real do relatório, sem nenhum aviso.
    """
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("02/07/2026", "2026NE1", "PROD A", "10", "ABERTO"))
    df.loc[1, coluna_identidade] = valor_novo
    assert len(utils.recalcular_reservas(df)) == 2


# --------------------------------------------------------------------------
# Marcação RESERVA ATUAL
# --------------------------------------------------------------------------

def test_reserva_atual_so_na_data_mais_recente(utils, reservas_exemplo):
    """"SIM" é exclusivo da data mais nova do lote inteiro."""
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("05/07/2026", "2026NE2", "PROD B", "10", "ABERTO"))
    r = utils.recalcular_reservas(df).set_index("DATA_REF_OUTLOOK")["RESERVA ATUAL"]
    assert r["05/07/2026"] == "SIM"
    assert r["01/07/2026"] == "NÃO"


def test_saida_ordenada_por_data_decrescente(utils, reservas_exemplo):
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("05/07/2026", "2026NE2", "PROD B", "10", "ABERTO"),
                ("03/07/2026", "2026NE3", "PROD C", "10", "ABERTO"))
    datas = utils.recalcular_reservas(df)["DATA_REF_OUTLOOK"].tolist()
    assert datas == ["05/07/2026", "03/07/2026", "01/07/2026"]


# --------------------------------------------------------------------------
# Bordas
# --------------------------------------------------------------------------

def test_dataframe_vazio_nao_quebra(utils):
    assert len(utils.recalcular_reservas(pd.DataFrame())) == 0


def test_none_nao_quebra(utils):
    assert utils.recalcular_reservas(None) is None


def test_sem_coluna_de_data_devolve_intacto(utils):
    """Sem DATA_REF_OUTLOOK não dá para decidir o que é mais recente.

    A função devolve o DataFrame como veio, em vez de inventar critério ou
    estourar exceção no meio de uma importação.
    """
    df = pd.DataFrame([{"X": 1}, {"X": 2}])
    assert len(utils.recalcular_reservas(df)) == 2


def test_memoizacao_nao_confunde_tipos(utils, reservas_exemplo):
    """A otimização de 30/07 memoriza a normalização por valor de célula.

    A chave do cache inclui o TIPO justamente porque `True` e `1` têm o mesmo
    hash e comparam iguais em Python — sem isso, uma coluna com booleano e
    inteiro misturados devolveria o valor normalizado errado e fundiria
    reservas distintas.
    """
    df = _monta(reservas_exemplo,
                ("01/07/2026", "2026NE1", "PROD A", "10", "ABERTO"),
                ("02/07/2026", "2026NE2", "PROD B", "10", "ABERTO"))
    df.loc[0, "CD"] = True
    df.loc[1, "CD"] = 1
    assert len(utils.recalcular_reservas(df)) == 2
