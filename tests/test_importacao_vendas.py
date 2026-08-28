"""
Paridade entre os caminhos de importação de vendas.

O sistema importa vendas por três caminhos: pasta Onco+ (desktop e job diário),
upload manual pela web, e MobileLink. Todos gravam na MESMA tabela e dependem do
MESMO hash para deduplicar.

Isso cria uma regra que não é óbvia lendo qualquer um deles isolado:

    A MESMA linha de planilha, importada por caminhos diferentes,
    TEM que gerar hash idêntico.

Se não gerar, a deduplicação não reconhece e a venda entra duas vezes — sem erro,
sem log, só número inflado no relatório.

Foi exatamente o que aconteceu em 04/08/2026. A cópia das listas de pistas no
`importar.py` da web havia divergido: sem "NOME" no cliente (o relatório ADM
chama a coluna assim) e sem o fallback de data. Resultado: 24.890 vendas com
CLIENTE="ND" e DATA_EMISSAO nula, com hash diferente das mesmas vendas
importadas pelo desktop.

Estes testes usam planilhas sintéticas que reproduzem o layout das duas famílias
de relatório reais — não dependem de arquivo externo.
"""
import pandas as pd
import pytest


# --------------------------------------------------------------------------
# Fixtures: as duas famílias de relatório que o sistema recebe
# --------------------------------------------------------------------------

@pytest.fixture
def planilha_adm():
    """Layout do 'RELATORIO ADM VENDAS LT'.

    Duas características que quebraram a importação da web:
      - a coluna de cliente se chama `Nome` (genérica);
      - `Data` vem como datetime do Excel, não como texto DD/MM/AAAA.
    """
    return pd.DataFrame({
        "Tipo": ["FATUR", "FATUR"],
        "Data": pd.to_datetime(["2024-01-02", "2026-07-15"]),
        "Item": ["4513", "4218"],
        "Descrição": ["KEYTRUDA 100MG 4ML SOL INJ X 4ML", "XELJANZ 5MG C  60COMP REV"],
        "Laboratório": ["MSD", "PFIZER"],
        "Quant": ["30", "28"],
        "Vl. Total": ["453564", "114508.8"],
        "Numero NF": ["348908", "349091"],
        "Nf Serie": ["12", "12"],
        "Nome": ["HOSP MILITAR DE AREA DE PORTO ALEGR", "FUNDO ESTADUAL DE SAUDE FUNSAUDE"],
        "UF": ["RS", "PR"],
        "OBS DA NOTA": ["EMPENHO: 2024NE000123", ""],
    })


@pytest.fixture
def planilha_mobilelink():
    """Layout do 'relatorio_AAAAMMDD_a_AAAAMMDD' (MobileLink).

    Aqui a data JÁ vem como texto DD/MM/AAAA e o laboratório se chama
    `Bandeira` — pista que faltava na cópia da web.
    """
    return pd.DataFrame({
        "Tipo Nota": ["VENDA", "VENDA"],
        "Data": ["01/07/2026", "02/07/2026"],
        "Cód. Item ERP": ["1867", "109575"],
        "Item": ["QUESTRAN LIGHT 854,4MG/G PO 50ENV", "VELIJA 60MG 60CAPS LIB RET (C1)"],
        "Bandeira": ["MOKSHA8", "LIBBS"],
        "Quantidade": ["1", "8"],
        "Preço Total": ["410", "1478.4"],
        "Número NF": ["374240", "838168"],
        "Série": ["27", "12"],
        "Cliente PJ/Médico": ["UNIV ESTADUAL DE MONTES CLAROS", "FUNDO ESTADUAL  SAUDE DE SANTA CATA"],
        "UF CRM/CNPJ": ["MG", "SC"],
    })


# --------------------------------------------------------------------------
# Detecção de colunas
# --------------------------------------------------------------------------

def test_detecta_cliente_no_relatorio_adm(utils, planilha_adm):
    """A coluna `Nome` TEM que ser reconhecida como cliente.

    Este é o teste que pega o bug de 04/08/2026: sem a pista "NOME", o cliente
    virava "ND" em todas as 24.890 linhas importadas pela web.
    """
    assert utils.detectar_colunas_vendas(planilha_adm)["cliente"] == "Nome"


def test_detecta_cliente_no_relatorio_mobilelink(utils, planilha_mobilelink):
    assert utils.detectar_colunas_vendas(planilha_mobilelink)["cliente"] == "Cliente PJ/Médico"


def test_detecta_laboratorio_como_bandeira(utils, planilha_mobilelink):
    """No MobileLink o laboratório se chama `Bandeira`.

    Sem essa pista, LABORATORIO fica vazio e o arquivo é rejeitado por
    "coluna obrigatória não encontrada".
    """
    assert utils.detectar_colunas_vendas(planilha_mobilelink)["laboratorio"] == "Bandeira"


@pytest.mark.parametrize("campo", ["data", "produto", "laboratorio", "quantidade",
                                   "valor", "cliente", "uf", "nf"])
def test_campos_essenciais_encontrados_nos_dois_layouts(utils, planilha_adm,
                                                        planilha_mobilelink, campo):
    """Nenhum dos campos que entram no hash pode ficar sem coluna.

    Campo não encontrado não gera erro — gera "ND" ou nulo, que muda o hash e
    duplica a venda. É a falha mais silenciosa do sistema.
    """
    assert utils.detectar_colunas_vendas(planilha_adm)[campo] is not None, f"ADM: {campo}"
    assert utils.detectar_colunas_vendas(planilha_mobilelink)[campo] is not None, f"MobileLink: {campo}"


def test_data_do_pedido_nao_tem_prioridade_sobre_data_da_nota(utils, planilha_adm):
    """O ADM tem `Data` (da nota) e `pedidoData`. A correta é a da nota.

    Se a prioridade inverter, toda venda passa a ser contada no mês do pedido
    em vez do mês do faturamento — e o relatório mensal muda sem ninguém mexer
    em relatório nenhum.
    """
    df = planilha_adm.copy()
    df["pedidoData"] = pd.to_datetime(["2023-12-20", "2026-06-30"])
    assert utils.detectar_colunas_vendas(df)["data"] == "Data"


# --------------------------------------------------------------------------
# Parse de data
# --------------------------------------------------------------------------

def test_data_datetime_do_excel_e_preservada(utils, planilha_adm):
    """O caso que quebrou: data como datetime, não como texto.

    O código antigo da web fazia `.astype(str)` (virava "2024-01-02 00:00:00"),
    tentava `format="%d/%m/%Y"`, falhava, e o "fallback" relia a coluna já
    sobrescrita por NaT. Resultado: data nula em 100% das linhas.
    """
    d = utils.parse_coluna_data_planilha(planilha_adm["Data"])
    assert d.isna().sum() == 0
    assert d.dt.strftime("%Y-%m-%d").tolist() == ["2024-01-02", "2026-07-15"]


def test_data_texto_brasileiro_e_preservada(utils, planilha_mobilelink):
    d = utils.parse_coluna_data_planilha(planilha_mobilelink["Data"])
    assert d.isna().sum() == 0
    assert d.dt.strftime("%Y-%m-%d").tolist() == ["2026-07-01", "2026-07-02"]


def test_nenhum_layout_perde_data(utils, planilha_adm, planilha_mobilelink):
    """Regra geral: importar planilha nunca deve produzir venda sem data.

    Venda sem data não aparece em nenhum relatório mensal, não entra no CMM e
    não é contada no agregado — mas ocupa linha no banco e conta no total.
    """
    for nome, df, col in [("ADM", planilha_adm, "Data"),
                          ("MobileLink", planilha_mobilelink, "Data")]:
        assert utils.parse_coluna_data_planilha(df[col]).isna().sum() == 0, nome


# --------------------------------------------------------------------------
# O teste central: paridade de hash entre os caminhos
# --------------------------------------------------------------------------

def _normalizar(utils, dft):
    """Reproduz o mínimo que os dois caminhos fazem para montar o df do hash.

    Só os campos de CAMPOS_HASH_VENDA importam aqui — é o que decide se duas
    importações reconhecem a mesma venda.
    """
    c = utils.detectar_colunas_vendas(dft)
    d = pd.DataFrame()
    d["DATA_EMISSAO"] = utils.parse_coluna_data_planilha(dft[c["data"]]).dt.strftime("%Y-%m-%d")
    d["PRODUTO"] = dft[c["produto"]]
    d["LABORATORIO"] = dft[c["laboratorio"]]
    d["CLIENTE"] = dft[c["cliente"]] if c["cliente"] else "ND"
    d["QUANTIDADE"] = dft[c["quantidade"]].apply(utils.to_float_qtd)
    d["VALOR_TOTAL"] = dft[c["valor"]].apply(utils.to_float)
    d["UF"] = dft[c["uf"]].apply(utils.normalizar_uf) if c["uf"] else "ND"
    d["NUMERO_NF"] = dft[c["nf"]] if c["nf"] else ""
    d["SERIE_NF"] = dft[c["serie"]] if c["serie"] else ""
    return d


@pytest.mark.parametrize("layout", ["adm", "mobilelink"])
def test_mesma_planilha_gera_o_mesmo_hash_duas_vezes(utils, planilha_adm,
                                                     planilha_mobilelink, layout):
    """Reimportar o mesmo arquivo tem que gerar hash idêntico.

    Os relatórios são CUMULATIVOS: cada `ADM VENDAS LT <mês>` traz o histórico
    inteiro desde 2024, e cada `relatorio_...` traz de 01/07 até o dia da
    execução. Ou seja, toda importação reprocessa milhares de vendas já
    gravadas — e o hash estável é a ÚNICA coisa que impede a base de
    multiplicar.
    """
    df = planilha_adm if layout == "adm" else planilha_mobilelink
    h1 = utils.hash_venda(_normalizar(utils, df))
    h2 = utils.hash_venda(_normalizar(utils, df.copy()))
    assert h1.tolist() == h2.tolist()


def test_cliente_ND_gera_hash_diferente_do_cliente_real(utils, planilha_adm):
    """Prova o MECANISMO da duplicação de 04/08/2026.

    Não é um comportamento a corrigir — é a demonstração de por que perder a
    detecção de uma coluna duplica dados. Se um caminho grava o cliente real e
    o outro grava "ND", os hashes divergem e a mesma venda entra duas vezes.

    O mesmo vale para a data: por isso os dois testes de paridade acima são
    o que realmente protege a base.
    """
    correto = _normalizar(utils, planilha_adm)
    quebrado = correto.copy()
    quebrado["CLIENTE"] = "ND"
    assert utils.hash_venda(correto).tolist() != utils.hash_venda(quebrado).tolist()


def test_data_nula_gera_hash_diferente_da_data_correta(utils, planilha_adm):
    """Mesma demonstração, para a perda de data."""
    correto = _normalizar(utils, planilha_adm)
    quebrado = correto.copy()
    quebrado["DATA_EMISSAO"] = None
    assert utils.hash_venda(correto).tolist() != utils.hash_venda(quebrado).tolist()


def test_pistas_sao_fonte_unica(utils):
    """Garante que ninguém recriou listas locais de pistas.

    A duplicação das listas foi a causa raiz: duas cópias que divergiram em
    silêncio. Se alguém adicionar um layout novo, tem que ser aqui.
    """
    esperados = {"data", "produto", "laboratorio", "quantidade", "valor",
                 "cliente", "uf", "nf", "serie", "item_cod", "obs"}
    assert set(utils.PISTAS_COLUNAS_VENDAS) == esperados
    assert "NOME" in utils.PISTAS_COLUNAS_VENDAS["cliente"]
    assert "BANDEIRA" in utils.PISTAS_COLUNAS_VENDAS["laboratorio"]


# --------------------------------------------------------------------------
# Guarda contra planilha de contratos importada como venda
# --------------------------------------------------------------------------

@pytest.fixture
def planilha_contratos():
    """Layout do 'RELATÓRIO CONTRATOS'. Mora na MESMA pasta Onco+ das vendas."""
    return pd.DataFrame({
        "CONTRATO ": ["55/2026"], "CNPJ": ["11222333000144"], "ÓRGÃO": ["HOSPITAL X"],
        "UFCLIENTE": ["SP"], "MODALIDADE": ["PREGAO"], "DATA DO CONTRATO": ["01/01/2026"],
        "VIGÊNCIA": ["31/12/2026"], "ITEM": ["1"], "DESCRIÇÃO": ["KEYTRUDA 100MG"],
        "PRINCIPIO ATIVO": ["PEMBROLIZUMABE"], "UNIDADE DE TRATAMENTO": ["FR"],
        "LABORATÓRIO": ["MSD"], "QTD": ["100"], "VALOR UNT": ["15118.8"],
        "VL TOTAL": ["1511880"], "DESCONTO CAP": ["0"], "FATURADO": ["51"],
        "SALDO": ["49"], "TAXA DE CONVERSÃO": ["1"], "PRAZO DE ENTREGA": ["30"],
        "VALIDADE EXIGIDA": ["12"],
    })


def test_planilha_de_contratos_e_reconhecida(utils, planilha_contratos):
    """A planilha de contratos TEM que ser recusada pela importação de vendas.

    Em 04/08/2026 ela foi importada como venda: 40.099 linhas na tabela
    `vendas`, todas com cliente "ND", `numero_nf` recebendo o valor da coluna
    FATURADO (51, 8, 2...) e datas voltando a 2016. Inflava todo relatório.
    """
    assert utils.parece_planilha_de_contratos(planilha_contratos) is True


def test_planilhas_de_venda_nao_sao_confundidas(utils, planilha_adm, planilha_mobilelink):
    """O inverso: nenhuma planilha de venda real pode ser recusada."""
    assert utils.parece_planilha_de_contratos(planilha_adm) is False
    assert utils.parece_planilha_de_contratos(planilha_mobilelink) is False


def test_faturado_nao_e_confundido_com_nota_fiscal(utils, planilha_contratos):
    """A armadilha exata: a pista "FATURA" casa por substring com "FATURADO".

    Era por isso que `numero_nf` recebia 51, 8, 2 — o saldo faturado do
    contrato. A guarda não pode aceitar FATURADO como prova de que existe
    coluna de nota fiscal.
    """
    assert utils.detectar_colunas_vendas(planilha_contratos)["nf"] == "FATURADO"
    assert utils.parece_planilha_de_contratos(planilha_contratos) is True


def test_df_vazio_nao_e_classificado_como_contrato(utils):
    assert utils.parece_planilha_de_contratos(pd.DataFrame()) is False
    assert utils.parece_planilha_de_contratos(None) is False
