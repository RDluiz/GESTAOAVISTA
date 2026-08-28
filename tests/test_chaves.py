"""
Chaves de cruzamento e deduplicação.

Estas funções são a espinha dorsal do sistema: decidem se duas linhas de
planilhas diferentes falam da MESMA coisa. Um erro aqui não gera exceção —
gera contrato órfão, venda duplicada e reserva fantasma, em silêncio.

É por isso que este é o primeiro arquivo de teste do projeto.
"""
import pandas as pd
import pytest


# --------------------------------------------------------------------------
# normalizar_num_contrato
# --------------------------------------------------------------------------

@pytest.mark.parametrize("entrada, esperado", [
    # Grafias do mesmo contrato que apareciam em planilhas diferentes.
    # Eram 947 reservas e 1.010 vendas órfãs antes desta normalização.
    ("02/2025",            "2/2025"),
    ("02/2025 R",          "2/2025"),    # sufixo de renovação
    ("02/2025 R.",         "2/2025"),    # com ponto
    ("0078/2024",          "78/2024"),   # zeros à esquerda
    ("CONTRATO 15/2023",   "15/2023"),   # prefixo textual
    (" 7/2025 ",           "7/2025"),    # espaços
    # Vazios e nulos viram string vazia, nunca None nem "NAN"
    ("",                   ""),
    (None,                 ""),
])
def test_normalizar_num_contrato(utils, entrada, esperado):
    assert utils.normalizar_num_contrato(entrada) == esperado


def test_aditivo_nao_e_o_mesmo_contrato(utils):
    """A normalização é conservadora DE PROPÓSITO.

    "1 ADITIVO 429/2025" NÃO vira "429/2025". Afirmar que um aditivo é o mesmo
    contrato que o original é decisão de negócio, não de formatação — e se um
    dia for tomada, tem que ser explícita, não um efeito colateral de regex.

    Se este teste quebrar, alguém tornou a normalização mais agressiva. Isso
    pode ser certo, mas precisa ser uma decisão consciente: vai fundir
    contratos que hoje são contados separado.
    """
    assert utils.normalizar_num_contrato("1 ADITIVO 429/2025") == "1 ADITIVO 429/2025"


# --------------------------------------------------------------------------
# hash_venda — chave de deduplicação
# --------------------------------------------------------------------------

def _venda(**kw):
    base = {
        "DATA_EMISSAO": "01/07/2026", "PRODUTO": "PROD A", "LABORATORIO": "LAB Y",
        "CLIENTE": "HOSPITAL X", "QUANTIDADE": "10", "VALOR_TOTAL": "1000,00",
        "UF": "SP", "NUMERO_NF": "1001", "SERIE_NF": "1",
    }
    base.update(kw)
    return pd.DataFrame([base])


def test_hash_venda_e_estavel(utils):
    """A mesma venda tem que gerar o mesmo hash em execuções diferentes.

    Se falhar, a deduplicação está cega: reimportar a mesma planilha duplica
    a base inteira.
    """
    assert utils.hash_venda(_venda()).iloc[0] == utils.hash_venda(_venda()).iloc[0]


def test_hash_venda_e_md5_de_32_chars(utils):
    h = utils.hash_venda(_venda()).iloc[0]
    assert len(h) == 32 and all(c in "0123456789abcdef" for c in h)


@pytest.mark.parametrize("campo, novo_valor", [
    ("NUMERO_NF",    "9999"),
    ("PRODUTO",      "PROD B"),
    ("QUANTIDADE",   "11"),
    ("VALOR_TOTAL",  "2000,00"),
    ("DATA_EMISSAO", "02/07/2026"),
    ("CLIENTE",      "HOSPITAL Z"),
    ("UF",           "RJ"),
    ("SERIE_NF",     "2"),
    ("LABORATORIO",  "LAB Z"),
])
def test_hash_venda_muda_quando_campo_de_identidade_muda(utils, campo, novo_valor):
    """Cada campo de CAMPOS_HASH_VENDA precisa realmente entrar no hash.

    Um campo que não afeta o hash faz duas vendas diferentes colidirem — e uma
    delas some no INSERT OR IGNORE, sem erro nenhum.
    """
    assert utils.hash_venda(_venda()).iloc[0] != utils.hash_venda(_venda(**{campo: novo_valor})).iloc[0]


def test_hash_venda_df_vazio_nao_quebra(utils):
    assert len(utils.hash_venda(pd.DataFrame())) == 0


def test_hash_venda_ignora_colunas_fora_da_identidade(utils):
    """Coluna extra na planilha não pode mudar o hash.

    Se mudasse, uma exportação com uma coluna a mais recriaria a base inteira
    como se fossem vendas novas.
    """
    a = utils.hash_venda(_venda()).iloc[0]
    b = utils.hash_venda(_venda(OBSERVACOES="qualquer coisa", COLUNA_NOVA="x")).iloc[0]
    assert a == b


# --------------------------------------------------------------------------
# normalizar_empenho_ne
# --------------------------------------------------------------------------

@pytest.mark.parametrize("entrada, esperado", [
    ("2026NE000123", "2026NE123"),   # zeros à esquerda do serial somem
    ("2026ne123",    "2026NE123"),   # caixa
    ("NE 123/2026",  ""),            # formato não reconhecido → vazio
    ("",             ""),
    ("x",            ""),
])
def test_normalizar_empenho_ne(utils, entrada, esperado):
    assert utils.normalizar_empenho_ne(entrada) == esperado


# --------------------------------------------------------------------------
# normalizar_uf
# --------------------------------------------------------------------------

@pytest.mark.parametrize("entrada, esperado", [
    ("sp",  "SP"),
    ("SP ", "SP"),
    ("XX",  "XX"),   # não valida contra lista de UFs — só normaliza grafia
    ("",    ""),
])
def test_normalizar_uf(utils, entrada, esperado):
    assert utils.normalizar_uf(entrada) == esperado


def test_normalizar_uf_none_vira_ND(utils):
    """COMPORTAMENTO ATUAL, possivelmente não intencional.

    `None` vira "ND" mas string vazia vira "". Duas representações do mesmo
    "não sei", tratadas diferente — o que significa que um agrupamento por UF
    pode gerar as duas categorias separadas na mesma tela.

    Não corrigi porque mudar isso mexe em agrupamento de relatório que hoje
    funciona. O teste existe para registrar a inconsistência e para que a
    decisão, se vier, seja deliberada.
    """
    assert utils.normalizar_uf(None) == "ND"
    assert utils.normalizar_uf("") == ""
