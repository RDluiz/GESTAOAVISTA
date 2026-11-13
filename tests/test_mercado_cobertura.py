"""Cruzamento PCA × contratos (services/dados_publicos/cruzamento.py).

Cada teste usa uma amostra REAL medida em 28/10/2026 no `dados.db`:
ROTIGOTINA/SC (2 mg adesivo), DULOXETINA/SC (60 mg cápsula), METFORMINA/AM
(comprimido) e o vínculo UASG SESA-CE → Estado do Ceará. Nenhum teste acessa
a rede nem o banco de produção.
"""
from datetime import date

import pytest

from services import apresentacao as A
from services import orgao_vinculos
from services.dados_publicos import cruzamento, repositorio

HOJE = date(2026, 10, 28)
SES_PB = "08778268000160"
SESA_CE = "07954571000104"
ESTADO_CE = "07954480000179"
CE = ESTADO_CE


@pytest.fixture
def dbc(db_vazio):
    repositorio.garantir_tabelas(db_vazio)
    orgao_vinculos.garantir_tabela(db_vazio)
    return db_vazio


def _prod(db, *moleculas, lab="LAB"):
    conn = db.get_connection()
    with conn:
        for m in moleculas:
            conn.execute(
                "INSERT INTO produtos_prioritarios (nome, molecula, principio_ativo, laboratorio) "
                "VALUES (?,?,?,?)", (m, m, m, lab))
    conn.close()


def _contrato(db, num="001/2026", cnpj=SES_PB, pa="PEMBROLIZUMABE",
              desc="KEYTRUDA 100MG FRASCO", vig="2027-12-31", saldo=100, vu=1000,
              modalidade="PREGÃO ELETRÔNICO", item="1", orgao="SES-PB", uf="PB", lab="MERCK"):
    conn = db.get_connection()
    with conn:
        conn.execute("""INSERT INTO contratos
            (contrato, cnpj, orgao, uf_cliente, modalidade, vigencia, item, descricao,
             principio_ativo, laboratorio, qtd_contratada, valor_unt, vl_total, faturado, saldo)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (num, cnpj, orgao, uf, modalidade, vig + " 00:00:00", item, desc,
                      pa, lab, saldo, vu, saldo * vu, 0, saldo))
    conn.close()


def _plano(db, cnpj=SES_PB, uf="PB", orgao="SES-PB", ano=2026, completo=1, itens=5):
    conn = db.get_connection()
    with conn:
        conn.execute("""INSERT INTO dp_pca_planos
            (cnpj, ano, uf, orgao, existe, completo, valor_fonte, quantidade_fonte, itens_lidos,
             itens_medicamento, valor_medicamento, atualizado_fonte, detalhe, coletado_em)
            VALUES (?,?,?,?,1,?,0,?,?, ?,0,'','','2026-10-01')""",
                     (cnpj, ano, uf, orgao, completo, itens, itens, itens))
        conn.execute("""INSERT INTO dp_pca_unidades
            (cnpj, ano, sequencial, nome, quantidade_fonte, valor_fonte, itens_lidos,
             lido_em, ultima_completa) VALUES (?,?,1,'UNIDADE SAUDE',?,0,?,'2026-10-01','2026-10-01')""",
                     (cnpj, ano, itens, itens))
    conn.close()


def _item(db, num=1, desc="PEMBROLIZUMABE 100MG FRASCO", qtd=50, unif="FR",
          data="2027-01-01", vu=100, vt=None, cnpj=SES_PB, uf="PB", orgao="SES-PB", ano=2026,
          grupo="", identificado=0, pdm_nome="", moleculas=""):
    conn = db.get_connection()
    with conn:
        conn.execute("""INSERT INTO dp_pca_itens
            (cnpj, ano, sequencial, numero_item, uf, orgao, unidade, descricao,
             classificacao_cod, classificacao_nome, categoria, unidade_fornecimento,
             quantidade, valor_unitario, valor_total, data_desejada, atualizado_fonte,
             grupo, identificado, pdm_nome, moleculas, lido_em)
            VALUES (?,?,1,?,?,?,'UNIDADE',?,'','','',?,?,?,?,?,'',?,?,?,?,'2026-10-01')""",
                     (cnpj, ano, num, uf, orgao, desc, unif, qtd, vu,
                      vt if vt is not None else qtd * vu, data,
                      grupo, identificado, pdm_nome, moleculas))
    conn.close()


def _cobertura(db, **filtros):
    f = {"ano": "2026", **filtros}
    return cruzamento.consultar_cobertura(db, f)


def test_coberto_com_cnpj_exato_e_saldo_conferido(dbc):
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, saldo=100, vu=1000)
    _plano(dbc)
    _item(dbc, qtd=50, unif="FR", vu=100)
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["por_status"].get("coberto") == 1
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto" and linha["nivel"] == "orgao"
    assert linha["contrato"] == "001/2026" and linha["saldo_conferido"] == 1
    assert linha["saldo_total"] == 100
    assert linha["preco_delta_pct"] == pytest.approx(9.0)


def test_contrato_que_vence_antes_da_data_desejada(dbc):
    _prod(dbc, "OMALIZUMABE")
    _contrato(dbc, pa="OMALIZUMABE", desc="XOLAIR 150MG FRASCO", vig="2026-06-01")
    _plano(dbc)
    _item(dbc, desc="OMALIZUMABE 150MG FRASCO", qtd=10, unif="UN")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "vence_antes" and linha["motivo"] == "vigencia"


def test_contrato_encerrado_antes_do_ano_e_historico(dbc):
    """Vigência anterior a 01/01 do ano do plano é 'contrato_encerrado'."""
    _prod(dbc, "OMALIZUMABE")
    _contrato(dbc, pa="OMALIZUMABE", desc="XOLAIR 150MG FRASCO", vig="2025-01-01")
    _plano(dbc)
    _item(dbc, desc="OMALIZUMABE 150MG FRASCO", qtd=10, unif="UN")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "contrato_encerrado"
    assert linha["motivo"] == "vigencia_anterior_ao_ano"


def test_saldo_insuficiente_quando_a_unidade_e_comprovavel(dbc):
    _prod(dbc, "METFORMINA")
    _contrato(dbc, pa="CLORIDRATO DE METFORMINA", desc="METFORMINA 500MG COMPRIMIDO",
              saldo=10, vu=2, lab="MEDLEY")
    _plano(dbc)
    _item(dbc, desc="METFORMINA 500MG COMPRIMIDO", qtd=20, unif="COMPR", vu=3)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "quantidade" and linha["saldo_conferido"] == 1
    assert linha["saldo_total"] == 10


def test_apresentacao_diferente_vira_coberto_com_ressalva(dbc):
    """Regra de 11/09/2026: mesma molécula com outra dose/forma é cobertura
    com a ressalva '~ outra apresentação', não oportunidade."""
    _prod(dbc, "DULOXETINA")
    _contrato(dbc, pa="CLORIDRATO DE DULOXETINA", desc="VELIJA 60MG 60CAPS LIB RET",
              lab="LIBBS")
    _plano(dbc)
    _item(dbc, desc="DULOXETINA, CLORIDRATO 30MG", qtd=10, unif="CAPS")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto_apresentacao_diferente"
    assert linha["motivo"] == "apresentacao_diferente"
    assert linha["apresentacao"] == "divergente" and linha["contrato"] == "001/2026"
    assert linha["dose_pca"] == 30 and linha["dose_contrato"] == 60


def test_vinculo_uasg_entra_como_estado_sem_confirmar_unidade(dbc):
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, cnpj=SESA_CE, orgao="SESA-CE")
    _plano(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _item(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    conn = dbc.get_connection()
    with conn:
        conn.execute("""INSERT INTO orgao_vinculos
            (cnpj_alvo, uf, tipo, ancora_cnpj, valor, status, ativo)
            VALUES (?, 'CE','uasg',?,'240001','aprovado',1)""", (SESA_CE, ESTADO_CE))
    conn.close()
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto_estado"
    assert linha["nivel"] == "estado" and linha["unidade_confirmada"] == 0
    # unidade do contrato (FRASCO) é equivalente à do plano (FR): a conta de
    # saldo vale também no vínculo de estado (decisão de 28/10/2026)
    assert linha["saldo_conferido"] == 1


def _vinculo_estado(dbc):
    conn = dbc.get_connection()
    with conn:
        conn.execute("""INSERT INTO orgao_vinculos
            (cnpj_alvo, uf, tipo, ancora_cnpj, valor, status, ativo)
            VALUES (?, 'CE','uasg',?,'240001','aprovado',1)""", (SESA_CE, ESTADO_CE))
    conn.close()


def test_estado_com_saldo_zero_e_unidade_equivalente_e_insuficiente(dbc):
    """Saldo 0 nunca é 'coberto' quando a unidade é comparável (decisão de
    28/10/2026) — inclusive em vínculo de estado."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, cnpj=SESA_CE, orgao="SESA-CE", saldo=0)
    _plano(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _item(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _vinculo_estado(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "sem_saldo"
    assert linha["saldo_conferido"] == 1


def test_estado_sem_unidade_comprovada_fica_saldo_nao_conferido(dbc):
    """Sem unidade comparável e COM saldo, não é 'saldo insuficiente':
    coberto_estado com saldo não conferido."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, cnpj=SESA_CE, orgao="SESA-CE", saldo=100, desc="KEYTRUDA 100MG")
    _plano(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _item(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _vinculo_estado(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto_estado"
    assert linha["saldo_conferido"] == 0


def test_saldo_zero_sem_unidade_tambem_e_insuficiente(dbc):
    """Saldo 0 é zero em qualquer unidade: insuficiente mesmo sem unidade
    comparável (2ª pré-conferência, linhas 43 e 45)."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, cnpj=SESA_CE, orgao="SESA-CE", saldo=0, desc="KEYTRUDA 100MG")
    _plano(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _item(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _vinculo_estado(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "sem_saldo"
    assert linha["saldo_conferido"] == 0


def test_data_passada_nao_e_vence_antes(dbc):
    """Data desejada 05/08/2026, contrato vigente até 13/10/2026: a referência
    é a data desejada; não é 'vence_antes' (amostra 33). O saldo continua
    valendo (saldo 0 aqui → saldo_insuficiente, nunca 'coberto')."""
    _prod(dbc, "INSULINA ASPARTE")
    _contrato(dbc, pa="INSULINA ASPARTE", desc="FIASP 100UI/ML FRASCO",
              vig="2026-10-13", saldo=0)
    _plano(dbc)
    _item(dbc, desc="INSULINA ASPARTE 100UI/ML FRASCO", qtd=10, unif="FR",
          data="2026-08-05")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["data_passada"] == 1
    assert linha["status"] != "vence_antes"
    assert linha["status"] == "saldo_insuficiente"


def test_saldo_com_unidade_equivalente_capsula(dbc):
    """'12 CAPS' no contrato x 'Cápsula' no plano: a embalagem não bloqueia."""
    _prod(dbc, "DULOXETINA")
    _contrato(dbc, pa="DULOXETINA", desc="DULOXETINA 12 CAPS", saldo=12, vu=1)
    _plano(dbc)
    _item(dbc, desc="DULOXETINA 30MG CAPSULA", qtd=137160, unif="CAPS", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "quantidade" and linha["saldo_conferido"] == 1


def test_saldo_com_unidade_peca_adesivo(dbc):
    _prod(dbc, "ROTIGOTINA")
    _contrato(dbc, pa="ROTIGOTINA", desc="ROTIGOTINA 2MG ADESIVO", saldo=288, vu=1)
    _plano(dbc)
    _item(dbc, desc="ROTIGOTINA 2MG ADESIVO", qtd=336, unif="PECA", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"


def test_saldo_zero_vem_antes_da_apresentacao(dbc):
    """2ª pré-conferência (linhas 30 e 34): saldo 0 não é 'coberto ~ outra
    apresentação' — a apresentação divergente fica registrada no campo."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, pa="PEMBROLIZUMABE", desc="KEYTRUDA 40MG", saldo=0)
    _plano(dbc)
    _item(dbc, desc="PEMBROLIZUMABE 80MG", qtd=10, unif="FR")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "sem_saldo"
    assert linha["apresentacao"] == "divergente"


def test_saldo_zero_com_apresentacao_divergente(dbc):
    """Linha 34: saldo 0 + apresentação divergente + unidade não comparável
    continua sendo saldo insuficiente, nunca coberto."""
    _prod(dbc, "MIRABEGRONA")
    _contrato(dbc, pa="MIRABEGRONA", desc="MYRBETRIC 50MG C 30 COMP REV",
              saldo=0, vu=10)
    _plano(dbc)
    _item(dbc, desc="MIRABEGRONA, COMPRIMIDO REVESTIDO DE LIBERACAO PROLONGADA; "
                    "CONCENTRACAO: 50MG", qtd=180, unif="unidade", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "sem_saldo"


def test_peca_caneta_refil_sao_a_mesma_unidade(dbc):
    """Linha 50: 'Peça' no plano x 'REFIL 5X3ML' no contrato — comparável."""
    _prod(dbc, "INSULINA LISPRO")
    _contrato(dbc, pa="INSULINA LISPRO", desc="INSULINA HUMALOG REFIL 5X3ML",
              saldo=1384, vu=1)
    _plano(dbc)
    _item(dbc, desc="INSULINA LISPRO 100UI/ML, REFIL 3 ML", qtd=15076, unif="Peça", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["saldo_conferido"] == 1
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "quantidade"


def test_kit_caneta_pen_conta_como_peca(dbc):
    """Linha 46: 'FORTEO COL PEN KIT' é caneta; 'Peça' no plano é comparável
    e 361 planejados sobre 290 em saldo é insuficiente."""
    _prod(dbc, "TERIPARATIDA")
    _contrato(dbc, pa="TERIPARATIDA", desc="FORTEO COL PEN KIT 250 ML 2,4ML",
              saldo=290, vu=1)
    _plano(dbc)
    _item(dbc, desc="TERIPARATIDA 250MCG/ML SOLUCAO INJETAVEL",
          qtd=361, unif="Peça", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "quantidade"


def test_protamina_diverge_da_insulina_simples(dbc):
    """Linhas 47 e 48: mistura 50/50 ou 25/75 com protamina não é a insulina
    lispro simples do contrato, mesmo sem dose em MG dos dois lados."""
    _prod(dbc, "INSULINA LISPRO")
    _contrato(dbc, pa="INSULINA LISPRO", desc="INSULINA HUMALOG REFIL 5X3ML",
              saldo=1384, vu=1)
    _plano(dbc)
    _item(dbc, desc="INSULINA LISPRO 50 UI + LISPRO PROTAMINA 50 UI, REFIL 3 ML",
          qtd=72, unif="Peça", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto_apresentacao_diferente"
    assert linha["motivo"] == "apresentacao_diferente"
    assert linha["apresentacao"] == "divergente"


def test_saldo_compartilhado_rateia_na_ordem_da_data(dbc):
    """Linhas 47, 48 e 50 do contrato 887/2025: 72 + 130 + 15.076 sobre
    1.384. Os menores cabem; o maior vira saldo insuficiente e o disponível
    fica registrado em cada linha."""
    _prod(dbc, "INSULINA LISPRO")
    _contrato(dbc, pa="INSULINA LISPRO", desc="INSULINA HUMALOG REFIL 5X3ML",
              saldo=1384, vu=1)
    _plano(dbc, itens=3)
    _item(dbc, num=1, desc="INSULINA LISPRO 100UI/ML REFIL 3 ML",
          qtd=72, unif="Peça", vu=1, data="2026-03-30")
    _item(dbc, num=2, desc="INSULINA LISPRO 100UI/ML REFIL 3 ML",
          qtd=130, unif="Peça", vu=1, data="2026-03-30")
    _item(dbc, num=3, desc="INSULINA LISPRO 100UI/ML REFIL 3 ML",
          qtd=15076, unif="Peça", vu=1, data="2026-03-30")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linhas = {l["numero_item"]: l for l in _cobertura(dbc)["linhas"]}
    assert linhas[1]["status"] == "coberto" and linhas[1]["saldo_disponivel"] == 1384
    assert linhas[2]["status"] == "coberto" and linhas[2]["saldo_disponivel"] == 1312
    assert linhas[3]["status"] == "saldo_insuficiente"
    assert linhas[3]["saldo_disponivel"] == 1182
    assert all(l["n_itens_contrato"] == 3 for l in linhas.values())


def test_rateio_por_item_do_contrato_nao_pelo_numero(dbc):
    """183/2025 tem itens de 1.768 e 1.011: o disponível não pode passar do
    saldo do item escolhido (linha 43)."""
    _prod(dbc, "ABEMACICLIBE")
    _contrato(dbc, num="183/2025", pa="ABEMACICLIBE",
              desc="VERZENIOS 150MG X 30 COMP REV", saldo=1768, vu=1, item="110756")
    _contrato(dbc, num="183/2025", pa="ABEMACICLIBE",
              desc="VERZENIOS 50MG C 30 COMP REV", saldo=1011, vu=1, item="110762")
    _plano(dbc, itens=2)
    _item(dbc, num=1, desc="ABEMACICLIBE 50MG COMPRIMIDO", qtd=720, unif="COMPR",
          vu=1, data="2026-03-31")
    _item(dbc, num=2, desc="ABEMACICLIBE 150MG COMPRIMIDO", qtd=500, unif="COMPR",
          vu=1, data="2026-03-31")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linhas = {l["numero_item"]: l for l in _cobertura(dbc)["linhas"]}
    assert linhas[1]["saldo"] == 1011
    assert linhas[1]["saldo_disponivel"] <= 1011
    assert linhas[2]["saldo"] == 1768
    assert linhas[2]["saldo_disponivel"] <= 1768


def test_rateio_sem_unidade_comparavel_e_em_estado(dbc):
    """90081/2025: contrato sem unidade reconhecida e vínculo de estado; o
    consumo vale para estado e a linha de 9.000 não cabe nos 5.650."""
    _prod(dbc, "BECLOMETASONA")
    _contrato(dbc, num="90081/2025.", cnpj=SESA_CE, orgao="SESA-CE",
              pa="DIPROPIONATO DE BECLOMETASONA", desc="BECLOSOL 200 DOS",
              saldo=5650, vu=1)
    _plano(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará", itens=3)
    _item(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará", num=1,
          desc="BECLOMETASONA AEROSSOL", qtd=200, unif="FR", data="2026-02-02")
    _item(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará", num=2,
          desc="BECLOMETASONA AEROSSOL", qtd=9000, unif="FR", data="2026-08-31")
    _item(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará", num=3,
          desc="BECLOMETASONA AEROSSOL", qtd=300, unif="FR", data="2026-12-30")
    _vinculo_estado(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linhas = {l["numero_item"]: l for l in _cobertura(dbc)["linhas"]}
    assert linhas[1]["status"] == "coberto_estado"
    assert linhas[1]["saldo_disponivel"] == 5650
    assert linhas[2]["status"] == "saldo_insuficiente"
    assert linhas[2]["saldo_disponivel"] == 5450
    assert linhas[3]["status"] == "coberto_estado"
    assert linhas[3]["saldo_disponivel"] == 5450


def test_frasco_depois_dos_refis_fica_sem_saldo(dbc):
    """887/2025: 72 refis consomem antes; 2.041 frascos não cabem em 1.312."""
    _prod(dbc, "INSULINA LISPRO")
    _contrato(dbc, pa="INSULINA LISPRO", desc="INSULINA HUMALOG REFIL 5X3ML",
              saldo=1384, vu=1)
    _plano(dbc, itens=2)
    _item(dbc, num=1, desc="INSULINA LISPRO 50 UI + LISPRO PROTAMINA 50 UI, REFIL 3 ML",
          qtd=72, unif="Peça", vu=1, data="2026-03-30")
    _item(dbc, num=2, desc="INSULINA LISPRO 100UI/ML, FRASCO 10 ML",
          qtd=2041, unif="FRASCO", vu=1, data="2026-08-21")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linhas = {l["numero_item"]: l for l in _cobertura(dbc)["linhas"]}
    assert linhas[1]["saldo_disponivel"] == 1384
    assert linhas[2]["status"] == "saldo_insuficiente"
    assert linhas[2]["saldo_disponivel"] == 1312


def test_forma_da_unidade_detecta_injetavel(dbc):
    """Linha 47: testosterona com 4 ésteres em AMPOLA × gel tópico do
    contrato — divergente, nunca 'coberto'."""
    _prod(dbc, "TESTOSTERONA")
    _contrato(dbc, pa="TESTOSTERONA", desc="TESTOSTERONA GEL TOPICO 50MG",
              saldo=48, vu=1)
    _plano(dbc)
    _item(dbc, desc="TESTOSTERONA, PROPIONATO+ISOCAPROATO+DECANOATO+FEMPROPIONATO",
          qtd=48, unif="Ampola", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["forma_pca"] == "INJETAVEL"
    assert linha["status"] == "coberto_apresentacao_diferente"
    assert linha["apresentacao"] == "divergente"


def test_apresentacao_nao_conferida_quando_um_lado_nao_tem_forma(dbc):
    _prod(dbc, "OMALIZUMABE")
    _contrato(dbc, pa="OMALIZUMABE", desc="XOLAIR 150MG SOLUCAO INJETAVEL",
              saldo=100, vu=1)
    _plano(dbc)
    _item(dbc, desc="OMALIZUMABE 150MG", qtd=10, unif="UN", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "apresentacao_nao_conferida"
    assert linha["motivo"] == "apresentacao_nao_conferida"


def test_saldo_nao_conferido_quando_unidade_nao_e_comparavel(dbc):
    """Sem unidade comparável e com saldo, não é 'coberto' puro."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, desc="KEYTRUDA 100MG", saldo=100, vu=1)
    _plano(dbc)
    _item(dbc, desc="PEMBROLIZUMABE 100MG", qtd=50, unif="FR", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "saldo_nao_conferido"
    assert linha["motivo"] == "unidade"
    assert linha["saldo_disponivel"] == 100


def test_invariante_saldo_e_consumo_por_item(dbc):
    """Σ quantidade coberta por item de contrato ≤ saldo; 0 ≤ disponível ≤ saldo."""
    _prod(dbc, "INSULINA LISPRO")
    _contrato(dbc, pa="INSULINA LISPRO", desc="INSULINA HUMALOG REFIL 5X3ML",
              saldo=1384, vu=1)
    _plano(dbc, itens=3)
    _item(dbc, num=1, desc="INSULINA LISPRO REFIL 3 ML", qtd=72, unif="Peça",
          vu=1, data="2026-03-30")
    _item(dbc, num=2, desc="INSULINA LISPRO REFIL 3 ML", qtd=130, unif="Peça",
          vu=1, data="2026-03-30")
    _item(dbc, num=3, desc="INSULINA LISPRO REFIL 3 ML", qtd=15076, unif="Peça",
          vu=1, data="2026-03-30")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    conn = dbc.get_connection()
    try:
        linhas = conn.execute(
            "SELECT status, quantidade, saldo, saldo_disponivel, contrato_item_id "
            "FROM dp_pca_cobertura").fetchall()
        cobertos = {}
        for status, qtd, saldo, disp, item_id in linhas:
            assert disp is not None and 0 <= disp <= saldo + 1e-6
            if status in ("coberto", "coberto_estado", "coberto_apresentacao_diferente",
                          "apresentacao_nao_conferida", "saldo_nao_conferido"):
                cobertos[item_id] = cobertos.get(item_id, 0) + (qtd or 0)
        saldos = {r[0]: r[1] for r in conn.execute(
            "SELECT contrato_item_id, MAX(saldo) FROM dp_pca_cobertura GROUP BY contrato_item_id")}
        for item_id, qtd in cobertos.items():
            assert qtd <= saldos[item_id] + 1e-6
    finally:
        conn.close()


def test_seringa_pronta_e_frasco_sao_comparaveis(dbc):
    """Linha 49: '4SERX0,5ML' no contrato é seringa; 54 ≥ 48 → coberto."""
    _prod(dbc, "TIRZEPATIDA")
    _contrato(dbc, pa="TIRZEPATIDA", desc="MOUNJARO 2,5MG INJ 4SERX0,5ML",
              saldo=54, vu=1)
    _plano(dbc)
    _item(dbc, desc="TIRZEPATIDA 2,5MG, SOL. INJ., SERINGA PR. 0,5ML",
          qtd=48, unif="Seringa Pronta", vu=1)
    assert cruzamento.unidade_contrato("MOUNJARO 2,5MG INJ 4SERX0,5ML")["unidade"] == "SERINGA"
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto"
    assert linha["saldo_conferido"] == 1
    assert linha["saldo_disponivel"] == 54


def test_apresentacao_exata_sem_unidade_no_contrato_libera_saldo(dbc):
    """Linha 50: LIBTAYO 350MG/7ML sem unidade reconhecida, mas dose e forma
    iguais dos dois lados → saldo comparável e coberto."""
    _prod(dbc, "CEMIPLIMABE")
    _contrato(dbc, pa="CEMIPLIMABE", desc="LIBTAYO 350MG SOL DIL INFUS 7ML",
              saldo=216, vu=1)
    _plano(dbc)
    _item(dbc, desc="CEMIPLIMABE 350MG SOL DIL 7ML", qtd=216, unif="Frasco", vu=1)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["apresentacao"] == "exato"
    assert linha["saldo_conferido"] == 1
    assert linha["status"] == "coberto"
    assert linha["saldo_disponivel"] == 216


def test_concentracao_sem_volume_vira_nao_conferida(dbc):
    """Linha 37: PACLITAXEL 6 mg/mL × 100 mg sem volume não é divergente."""
    _prod(dbc, "PACLITAXEL")
    _contrato(dbc, pa="PACLITAXEL", desc="ABRAXANE 100MG C 1 AMP", saldo=864, vu=1)
    _plano(dbc)
    _item(dbc, desc="CONCENTRACAO: 6, FORMA FARMACEUTICA: SOLUCAO INJETAVEL",
          qtd=42, unif="FR", vu=1, moleculas="PACLITAXEL")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "apresentacao_nao_conferida"
    assert linha["apresentacao"] == "nao_conferida"


def test_concentracao_com_volume_e_mesma_apresentacao(dbc):
    """Linha 38: 10 mg/mL × 40 mg/4 mL → mesma apresentação, não divergente."""
    _prod(dbc, "NIVOLUMABE")
    _contrato(dbc, pa="NIVOLUMABE", desc="OPDIVO 40MG SOL INJ C 1FA X 4ML",
              saldo=42, vu=1)
    _plano(dbc)
    _item(dbc, desc="CONCENTRACAO: 10, FORMA FARMACEUTICA: SOLUCAO INJETAVEL",
          qtd=30, unif="FR", vu=1, moleculas="NIVOLUMABE")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["apresentacao"] == "exato"
    assert linha["status"] == "coberto"


def test_quantidade_acima_do_saldo_do_item_escolhido_e_insuficiente(dbc):
    """Linha 37: a soma dos contratos comparáveis cobre (2 + 40 = 42), mas o
    item escolhido tem saldo 2 e a quantidade é 30 → `saldo_insuficiente`.
    A checagem vale depois de qualquer decisão de apresentação (5ª
    pré-conferência)."""
    _prod(dbc, "NIVOLUMABE")
    _contrato(dbc, num="001/2026", pa="NIVOLUMABE", desc="OPDIVO 40MG SOL INJ C 1FA X 4ML",
              saldo=2, vu=1, vig="2027-12-31")
    _contrato(dbc, num="002/2026", pa="NIVOLUMABE", desc="OPDIVO 40MG SOL INJ C 1FA X 4ML",
              saldo=40, vu=2, vig="2027-06-30")
    _plano(dbc)
    _item(dbc, desc="CONCENTRACAO: 10, FORMA FARMACEUTICA: SOLUCAO INJETAVEL",
          qtd=30, unif="FR", vu=1, moleculas="NIVOLUMABE")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    d = _cobertura(dbc)
    linha = d["linhas"][0]
    assert linha["saldo_total"] == 42
    assert linha["contrato"] == "001/2026" and linha["saldo_disponivel"] == 2
    assert linha["status"] == "saldo_insuficiente"
    assert linha["motivo"] == "quantidade"
    # invariante do card: nenhuma linha em COM_CONTRATO acima do disponível
    assert not [l for l in d["linhas"]
                if l["status"] in cruzamento.COM_CONTRATO and l["saldo_conferido"]
                and l["quantidade"] > l["saldo_disponivel"]]


def test_unidade_comprimido_define_a_forma(dbc):
    """Linha 45: 'CONCENTRAÇÃO: 50' em COMPR × comprimido 50 mg é a mesma
    apresentação — a unidade de fornecimento define a forma."""
    _prod(dbc, "ABEMACICLIBE")
    _contrato(dbc, num="183/2025", pa="ABEMACICLIBE", desc="VERZENIO 50MG COMPRIMIDO",
              saldo=1011, vu=1)
    _plano(dbc)
    _item(dbc, desc="CONCENTRACAO: 50", qtd=720, unif="COMPR", vu=1,
          moleculas="ABEMACICLIBE")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert A.analisar("CONCENTRACAO: 50", unidade="COMPRIMIDO").forma == "COMPRIMIDO"
    assert linha["forma_pca"] == "COMPRIMIDO"
    assert linha["apresentacao"] == "exato"
    assert linha["status"] == "coberto"


def test_associacao_mostra_as_duas_moleculas_fora_do_universo(dbc):
    """Linha 3: o item tem CEFTAZIDIMA|AVIBACTAM, mas o universo só conhece
    AVIBACTAM (não há contrato de CEFTAZIDIMA); a linha mostra as duas."""
    _prod(dbc, "AVIBACTAM")
    _plano(dbc)
    _item(dbc, desc="COMPOSICAO: ASSOCIADO AO AVIBACTAM, CONCENTRACAO: 2000 MG + 500, "
                    "FORMA FARMACEUTICA: INJETAVEL",
          qtd=72, unif="FR-AM", vu=1, grupo="medicamento",
          pdm_nome="CEFTAZIDIMA", moleculas="CEFTAZIDIMA|AVIBACTAM")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "sem_contrato"
    assert set(linha["moleculas"].split("|")) == {"CEFTAZIDIMA", "AVIBACTAM"}


def test_forma_diferente_e_divergente_mesmo_sem_dose_comparavel():
    """Testosterona injetável × gel e vinorelbina injetável × cápsula são
    '~ outra apresentação', não 'apresentação não conferida' (7ª conferência)."""
    a = A.analisar("TESTOSTERONA UNDECILATO, AMPOLA 4ML, 250 MG/ML, SOLUCAO INJETAVEL",
                   unidade="AMPOLA")
    b = A.analisar("TESTOSTERONA UNDECILATO, GEL 50 MG/G", unidade="BISNAGA")
    assert cruzamento.relacao_apresentacao(a, b) == ("divergente", "forma")
    v = A.analisar("VINORELBINA, SOLUCAO INJETAVEL, 10 MG/ML", unidade="FRASCO")
    c = A.analisar("VINORELBINA, CAPSULA 20 MG", unidade="CAPSULA")
    assert cruzamento.relacao_apresentacao(v, c) == ("divergente", "forma")


def test_contrato_teste_triangular_fora_do_cruzamento(dbc):
    """Contrato TESTE TRIANGULAR é ignorado no cruzamento, mas fica em contratos."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, num="TESTE TRIANGULAR", cnpj="00394544000851", orgao="MINISTERIO",
              pa="MESALAZINA", desc="PENTASA 2G LIB PROL 30 SACH")
    _plano(dbc)
    _item(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    conn = dbc.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM contratos").fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM dp_pca_cobertura WHERE contrato='TESTE TRIANGULAR'").fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM dp_pca_sem_plano WHERE contrato='TESTE TRIANGULAR'").fetchone()[0] == 0
    finally:
        conn.close()


def test_display_do_universo_sem_sal(dbc):
    """Cobertura 6 e linha 4: SUCCINATO SODICO DE HIDROCORTISONA aparece
    HIDROCORTISONA e MEROPENEM TRI-HIDRATADO aparece MEROPENEM."""
    _prod(dbc, "SUCCINATO SODICO DE HIDROCORTISONA", "MEROPENEM TRI-HIDRATADO")
    conn = dbc.get_connection()
    try:
        universo, _ = cruzamento._universo(conn)
    finally:
        conn.close()
    assert {d["display"] for d in universo.values()} >= {"HIDROCORTISONA", "MEROPENEM"}


def test_mesma_raiz_de_cnpj_tem_motivo_proprio(dbc):
    """Filial do Ministério (mesma raiz) via UASG: unidade segue não
    confirmada, mas o motivo é 'mesma raiz de CNPJ'."""
    _prod(dbc, "PEMBROLIZUMABE")
    ms, filial = "00394544000185", "00394544000851"
    _contrato(dbc, cnpj=filial, orgao="MINISTERIO DA SAUDE - FILIAL")
    _plano(dbc, cnpj=ms, uf="BR", orgao="MINISTERIO DA SAUDE")
    _item(dbc, cnpj=ms, uf="BR", orgao="MINISTERIO DA SAUDE")
    conn = dbc.get_connection()
    with conn:
        conn.execute("""INSERT INTO orgao_vinculos
            (cnpj_alvo, uf, tipo, ancora_cnpj, valor, status, ativo)
            VALUES (?, 'BR','uasg',?,'250001','aprovado',1)""", (filial, ms))
    conn.close()
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto_estado"
    assert linha["motivo"] == "mesma_raiz_cnpj"


def test_bloqueio_judicial_conta_como_contrato(dbc):
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, modalidade="BLOQUEIO JUDICIAL", saldo=100)
    _plano(dbc)
    _item(dbc, qtd=50)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto"
    assert linha["modalidade"] == "BLOQUEIO JUDICIAL"


def test_nome_igual_sem_vinculo_nao_casa(dbc):
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, cnpj="11111111000111", orgao="SES-PB")
    _plano(dbc)
    _item(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "sem_contrato" and linha["n_contratos"] == 0


def _plano_detalhado(dbc, **kw):
    """Plano com 20 descrições distintas e molécula identificada: detalhado.

    Os itens precisam ter molécula: desde 28/10/2026 um plano com mais de
    metade do valor de medicina sem molécula é "plano agregado" (não prova
    ausência) — ver `_perfil_plano`.
    """
    _prod(dbc, "OMALIZUMABE")
    _plano(dbc, itens=20, **kw)
    for n in range(1, 21):
        _item(dbc, num=n, desc=f"OMALIZUMABE 150 MG FRASCO {n:02d}",
              qtd=1, unif="FR", vu=10, **{k: v for k, v in kw.items()
                                          if k in ("cnpj", "uf", "orgao", "ano")})


def test_risco_inverso_so_em_plano_completo(dbc):
    _prod(dbc, "INSULINA ASPARTE")
    _contrato(dbc, pa="INSULINA ASPARTE", desc="FIASP 100UI/ML FRASCO", lab="NOVO")
    _plano_detalhado(dbc)
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["risco"] == 1 and r["risco_linhas"] == 1
    risco = cruzamento.consultar_risco(dbc, {"ano": "2026"})
    assert risco["risco_total"] == 1
    assert risco["linhas"][0]["molecula"] == "INSULINA ASPARTE"
    assert risco["linhas"][0]["status_risco"] == "sem_plano_completo"

    # Plano incompleto não prova ausência: não gera risco.
    conn = dbc.get_connection()
    with conn:
        conn.execute("UPDATE dp_pca_planos SET completo=0 WHERE cnpj=?", (SES_PB,))
    conn.close()
    r2 = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r2["risco"] == 0 and r2["planos_incompletos"] == 1
    assert r2["risco_linhas"] == 1
    linha = cruzamento.consultar_risco(dbc, {"ano": "2026"})["linhas"][0]
    assert linha["status_risco"] == "plano_incompleto"


def test_ce_fonte_parcial_nao_gera_risco(dbc):
    """CE é fonte parcial no PNCP: nem com completo=1 prova ausência."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, cnpj=CE, orgao="ESTADO DO CEARA", pa="PEMBROLIZUMABE")
    _plano_detalhado(dbc, cnpj=CE, uf="CE", orgao="ESTADO DO CEARA")
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["risco"] == 0
    conn = dbc.get_connection()
    try:
        rows = dict(conn.execute(
            "SELECT status_risco, COUNT(*) FROM dp_pca_sem_plano WHERE cnpj=? GROUP BY status_risco",
            (CE,)).fetchall())
    finally:
        conn.close()
    assert rows == {"plano_parcial_fonte": 1}
    d = cruzamento.consultar_risco(dbc, {"ano": "2026"})
    assert d["risco_total"] == 0
    assert d["resumo"]["plano_parcial_fonte"]["contratos"] == 1


def test_risco_so_para_pregao_ata_adesao(dbc):
    """Dispensa, bloqueio e aditivo são compras reativas: fora do risco."""
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc, num="P1", pa="PEMBROLIZUMABE", modalidade="PREGÃO ELETRÔNICO")
    _contrato(dbc, num="A1", pa="PEMBROLIZUMABE", modalidade="ADESÃO A ATA")
    _contrato(dbc, num="D1", pa="PEMBROLIZUMABE", modalidade="DISPENSA DE LICITAÇÃO")
    _contrato(dbc, num="B1", pa="PEMBROLIZUMABE", modalidade="BLOQUEIO JUDICIAL")
    _contrato(dbc, num="T1", pa="PEMBROLIZUMABE", modalidade="ADITIVO")
    _plano_detalhado(dbc)
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    conn = dbc.get_connection()
    try:
        rows = dict(conn.execute(
            "SELECT status_risco, COUNT(*) FROM dp_pca_sem_plano GROUP BY status_risco").fetchall())
    finally:
        conn.close()
    assert rows.get("sem_plano_completo") == 2
    assert rows.get("fora_planejamento_judicial_dispensa") == 3
    d = cruzamento.consultar_risco(dbc, {"ano": "2026"})
    assert d["risco_total"] == 2
    assert d["resumo"]["fora_planejamento_judicial_dispensa"]["contratos"] == 3


def test_plano_agregado_nao_conta_como_risco(dbc):
    _prod(dbc, "ELTROMBOPAGUE")
    _contrato(dbc, pa="ELTROMBOPAGUE", desc="REVOLADE 50MG COMPRIMIDO", lab="NOVARTIS")
    _plano(dbc, itens=1)
    _item(dbc, desc="MATERIAL FARMACOLOGICO", qtd=1, unif="UN", vu=1000)
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["risco"] == 0
    assert r["risco_linhas"] == 1
    linha = cruzamento.consultar_risco(
        dbc, {"ano": "2026", "status_risco": "plano_agregado"})["linhas"][0]
    assert linha["status_risco"] == "plano_agregado"
    assert linha["plano_agregado_pct"] == pytest.approx(1.0)
    assert linha["plano_lido_em"]


def test_plano_com_mais_de_metade_sem_molecula_e_agregado(dbc):
    """Limiar medido em 28/10/2026: >50% do valor de medicina sem molécula
    não prova ausência. O plano tem 20 itens genéricos e 2 com molécula; o
    contrato de INSULINA não aparece — sem o limiar viraria "risco"."""
    _prod(dbc, "INSULINA ASPARTE", "OMALIZUMABE")
    _contrato(dbc, pa="INSULINA ASPARTE", desc="FIASP 100UI/ML FRASCO", lab="NOVO")
    _plano(dbc, itens=22)
    for n in range(1, 21):
        _item(dbc, num=n, desc=f"MEDICAMENTO GENERICO {n:02d} 1MG COMPRIMIDO",
              qtd=1, unif="COMPR", vu=10)
    for n in range(21, 23):
        _item(dbc, num=n, desc=f"OMALIZUMABE 150 MG FRASCO {n:02d}",
              qtd=1, unif="FR", vu=1)
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["risco"] == 0 and r["risco_linhas"] == 1
    linha = cruzamento.consultar_risco(
        dbc, {"ano": "2026", "status_risco": "plano_agregado"})["linhas"][0]
    assert linha["plano_agregado_pct"] > 0.5


def test_plano_com_valor_zero_usa_contagem_de_moleculas(dbc):
    """CE 2026: 1.062 de 1.068 medicamentos com valor 0. O perfil não pode
    chamar de 'plano agregado' quando os itens têm molécula."""
    _prod(dbc, "OMALIZUMABE")
    _plano(dbc, itens=1)
    _item(dbc, desc="OMALIZUMABE 150 MG", qtd=10, unif="UN", vu=0, vt=0,
          grupo="medicamento", moleculas="OMALIZUMABE")
    conn = dbc.get_connection()
    try:
        _, indice = cruzamento._universo(conn)
        perfil = cruzamento._perfil_plano(conn, SES_PB, 2026, indice)
    finally:
        conn.close()
    assert perfil["detalhado"] is True
    assert perfil["itens_sem_valor"] == 1
    assert perfil["com_molecula"] == 1
    assert perfil["itens_medicamento"] == 1


def test_plano_detalhado_sem_molecula_da_carteira(dbc):
    """Remédio identificado FORA da carteira (PDM do catálogo) é detalhado.

    O critério de agregado mede se o plano identifica o produto, não se o
    produto é nosso: 20 itens com PDM, nenhuma molécula da carteira, maior
    item de 5% → detalhado; o contrato de INSULINA (ausente) vira risco.
    """
    _prod(dbc, "INSULINA ASPARTE")
    _contrato(dbc, pa="INSULINA ASPARTE", desc="FIASP 100UI/ML FRASCO", lab="NOVO")
    _plano(dbc, itens=20)
    for n in range(1, 21):
        _item(dbc, num=n, desc=f"PRODUTO CATALOGO {n:02d}", qtd=1, unif="FR", vu=10,
              grupo="medicamento", identificado=1, pdm_nome=f"PRODUTO {n:02d}")
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["risco"] == 1 and r["risco_linhas"] == 1
    linha = cruzamento.consultar_risco(dbc, {"ano": "2026"})["linhas"][0]
    assert linha["status_risco"] == "sem_plano_completo"


def test_contrato_que_vence_antes_do_ano_nao_entra_no_risco_do_ano(dbc):
    _prod(dbc, "ELTROMBOPAGUE")
    _contrato(dbc, pa="ELTROMBOPAGUE", desc="REVOLADE 50MG COMPRIMIDO",
              vig="2026-12-31", lab="NOVARTIS")
    _plano_detalhado(dbc, ano=2027)
    r = cruzamento.reconstruir(dbc, anos=[2027], hoje=HOJE)
    assert r["risco"] == 0
    conn = dbc.get_connection()
    n = conn.execute("SELECT COUNT(*) FROM dp_pca_sem_plano WHERE ano=2027").fetchone()[0]
    conn.close()
    assert n == 0


def test_orgao_sem_plano_fica_como_nao_coletado(dbc):
    _prod(dbc, "INSULINA ASPARTE")
    _contrato(dbc, cnpj="11111111000111", orgao="ORGAO SEM PCA",
              pa="INSULINA ASPARTE", desc="FIASP 100UI/ML FRASCO", lab="NOVO")
    _plano_detalhado(dbc)
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["risco"] == 0
    d = cruzamento.consultar_risco(dbc, {"ano": "2026"})
    assert d["risco_total"] == 0
    assert d["resumo"]["plano_nao_coletado"]["contratos"] >= 1
    assert any(l["status_risco"] == "plano_nao_coletado" and
               l["cnpj_contrato"] == "11111111000111" for l in d["linhas"])


def test_matcher_estrito_nao_casa_termo_solto_de_vacina(dbc):
    _prod(dbc, "INIBIDOR DE C1 ESTERASE DERIVADO DE PLASMA HUMANO")
    conn = dbc.get_connection()
    universo, indice = cruzamento._universo(conn)
    conn.close()
    assert cruzamento._mols_no_texto("PLASMA HUMANO", indice) == {}
    assert cruzamento._mols_no_texto(
        "INIBIDOR DE C1 ESTERASE DERIVADO DE PLASMA HUMANO 500 UI", indice)


def test_cobertura_parcial_de_combinação(dbc):
    _prod(dbc, "VALSARTANA", "SACUBITRIL")
    _contrato(dbc, pa="VALSARTANA", desc="DIOVAN 160MG COMPRIMIDO", saldo=100, vu=10)
    _plano(dbc)
    _item(dbc, desc="VALSARTANA + SACUBITRIL 160MG/97MG COMPRIMIDO", qtd=10, unif="COMPR")
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linha = _cobertura(dbc)["linhas"][0]
    assert linha["status"] == "coberto" and linha["cobertura_parcial"] == 1


def test_saldo_compartilhado_entre_itens_do_plano(dbc):
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc)
    _plano(dbc)
    _item(dbc, num=1)
    _item(dbc, num=2)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    linhas = _cobertura(dbc)["linhas"]
    assert len(linhas) == 2
    assert all(l["n_itens_contrato"] == 2 for l in linhas)


def test_dispositivo_com_molecula_fica_fora_do_cruzamento(dbc):
    """Plano do MS 2026: stent/balão revestido de PACLITAXEL não é remédio."""
    _prod(dbc, "PACLITAXEL")
    _contrato(dbc, num="90010/2026", cnpj="00394544000185", orgao="MINISTERIO DA SAUDE",
              pa="PACLITAXEL", desc="STENT FARMACOLOGICO", lab="BIOTRONIK")
    _plano(dbc, cnpj="00394544000185", uf="BR", orgao="MINISTERIO DA SAUDE")
    _item(dbc, cnpj="00394544000185", uf="BR", orgao="MINISTERIO DA SAUDE",
          desc="COMPATIBILIDADE: P/ FIO GUIA. COMPRIMENTO BAL�O: 151 A 200. "
               "REVESTIMENTO: PACLITAXEL", qtd=60, unif="UN")
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["por_status"].get("dispositivo") == 1
    assert _cobertura(dbc)["total"] == 0


def test_medicamento_com_agulha_na_apresentacao_nao_vira_dispositivo(dbc):
    """ETANERCEPTE em cartucho com agulha é remédio; não pode ser excluído."""
    _prod(dbc, "ETANERCEPTE")
    _contrato(dbc, pa="ETANERCEPTE", desc="ENBREL 25MG CARTUCHO", lab="PFIZER")
    _plano(dbc)
    _item(dbc, desc="ETANERCEPTE, PO LIOFILIZADO PARA SOLUCAO INJETAVEL; "
                    "CARTUCHO CONTENDO 4 ESTOJOS; ACOMPANHA AGULHA", qtd=4, unif="UN")
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["por_status"].get("dispositivo") is None
    assert _cobertura(dbc)["total"] == 1


def test_meta_avisa_quando_contrato_muda_depois_do_build(dbc):
    _prod(dbc, "PEMBROLIZUMABE")
    _contrato(dbc)
    _plano(dbc)
    _item(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)
    assert cruzamento.meta(dbc)["desatualizado"] is False
    _contrato(dbc, num="002/2026", item="2")
    assert cruzamento.meta(dbc)["desatualizado"] is True
    cruzamento.reconstruir(dbc, hoje=HOJE)
    assert cruzamento.meta(dbc)["desatualizado"] is False


def test_risco_deduplica_mesma_chave_de_contrato(dbc):
    """Duas linhas do mesmo contrato/item/CNPJ/molécula (descrição diferente)
    têm a mesma PK em dp_pca_sem_plano: fica a de maior saldo, sem
    IntegrityError na reconstrução (coleta de 29/10/2026)."""
    _prod(dbc, "PEMBROLIZUMABE")
    _plano_detalhado(dbc)  # plano completo e detalhado, só de OMALIZUMABE
    _contrato(dbc, num="001/2026", item="1", desc="KEYTRUDA 100MG FRASCO",
              saldo=100, vu=1000)
    _contrato(dbc, num="001/2026", item="1", desc="KEYTRUDA 100 MG FRASCO FILIAL",
              saldo=80, vu=2000)
    r = cruzamento.reconstruir(dbc, hoje=HOJE)
    assert r["risco_linhas"] == 1
    conn = dbc.get_connection()
    try:
        linhas = conn.execute(
            "SELECT saldo, saldo_valor FROM dp_pca_sem_plano").fetchall()
    finally:
        conn.close()
    assert len(linhas) == 1 and linhas[0][0] == 100


def test_card_com_contrato_nosso_soma_variantes_e_filtro_usa_o_mesmo_conjunto(dbc):
    """Decisão do Luiz (29/10/2026): o card soma as variantes de cobertura com
    contrato vigente na data e saldo disponível > 0. Saldo insuficiente,
    vence antes, contrato encerrado e sem contrato ficam FORA; o filtro "só
    com contrato nosso" devolve exatamente o conjunto do card."""
    _prod(dbc, "PEMBROLIZUMABE", "OMALIZUMABE", "METFORMINA", "RITUXIMABE")
    # coberto: SES-PB, vigente na data desejada e com saldo.
    _contrato(dbc, num="001/2026", saldo=100, vu=1000)
    # vence antes da data desejada.
    _contrato(dbc, num="002/2026", pa="OMALIZUMABE", desc="XOLAIR 150MG FRASCO",
              vig="2026-06-01")
    # encerrado antes de 01/01/2026.
    _contrato(dbc, num="003/2026", pa="METFORMINA", desc="METFORMINA 500MG COMPRIMIDO",
              vig="2025-12-31")
    # coberto_estado: contrato da SESA-CE via UASG, plano do Estado do Ceará.
    _contrato(dbc, num="004/2026", cnpj=SESA_CE, orgao="SESA-CE", saldo=100, vu=1000)
    _plano(dbc)
    _plano(dbc, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará")
    _item(dbc, num=1, qtd=50, unif="FR", vu=100, data="2027-01-01")
    _item(dbc, num=2, qtd=200, unif="FR", vu=100, data="2027-02-01")  # > saldo
    _item(dbc, num=3, desc="OMALIZUMABE 150MG FRASCO", qtd=10, unif="UN", data="2027-01-01")
    _item(dbc, num=4, desc="METFORMINA 500MG COMPRIMIDO", qtd=10, unif="COMPR", data="2027-01-01")
    _item(dbc, num=5, desc="RITUXIMABE 500MG FRASCO", qtd=10, unif="FR", data="2027-01-01")
    _item(dbc, num=1, cnpj=ESTADO_CE, uf="CE", orgao="Estado do Ceará",
          qtd=50, unif="FR", vu=100, data="2027-01-01")
    _vinculo_estado(dbc)
    cruzamento.reconstruir(dbc, hoje=HOJE)

    d = _cobertura(dbc)
    assert {l["status"] for l in d["linhas"]} == {
        "coberto", "saldo_insuficiente", "vence_antes", "contrato_encerrado",
        "sem_contrato", "coberto_estado"}
    card = d["com_contrato_nosso"]
    assert set(card["variantes"]) == set(cruzamento.COM_CONTRATO)
    assert card["itens"] == sum(v["itens"] for v in card["variantes"].values())
    assert card["valor"] == pytest.approx(
        sum(v["valor"] for v in card["variantes"].values()))
    assert card["variantes"]["coberto"]["itens"] == 1
    assert card["variantes"]["coberto_estado"]["itens"] == 1
    assert card["itens"] == 2

    filtrado = _cobertura(dbc, so_com_contrato=1)
    assert filtrado["total"] == card["itens"]
    assert {l["status"] for l in filtrado["linhas"]} == {"coberto", "coberto_estado"}


def test_apresentacao_le_protamina():
    from services import apresentacao as A
    mista = A.analisar("INSULINA LISPRO 50 UI + LISPRO PROTAMINA 50 UI, REFIL 3 ML")
    simples = A.analisar("INSULINA HUMALOG REFIL 5X3ML")
    assert mista.protamina is True and simples.protamina is False
    assert cruzamento.relacao_apresentacao(mista, simples) == ("divergente", "protamina")
