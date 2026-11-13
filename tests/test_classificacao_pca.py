"""Classificação exame/serviço × medicamento no PCA (Erro 1, 28/10/2026).

As sete descrições de medicamento abaixo são reais do `dp_pca_itens` e somam
R$ 1,0 bi; o veto antigo as excluía por começarem com "DOSAGEM". As duas de
exame são reais da PB.
"""
import pytest

from services.dados_publicos import classificacao


MEDICAMENTOS = [
    "DOSAGEM: 50, CARACTERÍSTICAS ADICIONAIS: LIPOSOMAL, APLICAÇÃO: INJETÁVEL",
    "DOSAGEM: 250",
    "DOSAGEM: 250, USO: INJETÁVEL",
    "DOSAGEM: 2, USO: INJETÁVEL",
    "DOSAGEM: 100.000 UI/ML, APRESENTAÇÃO: SUSPENSÃO ORAL",
    "DOSAGEM: 25.000 UI/G, APRESENTAÇÃO: CREME VAGINAL",
    "DOSAGEM: 2%, APRESENTAÇÃO: INJETÁVEL",
]

EXAMES = [
    "EXAME ESTRADIOL.",
    "REALIZAÇÃO de exame de Dosagem de Testosterona Livre",
]


@pytest.mark.parametrize("desc", MEDICAMENTOS)
def test_dosagem_dois_pontos_e_medicamento(desc):
    assert classificacao.exame_ou_servico(desc) is False
    assert classificacao.regra_exame(desc) == ""


@pytest.mark.parametrize("desc", EXAMES)
def test_exame_de_verdade_continua_exame(desc):
    assert classificacao.exame_ou_servico(desc) is True
    assert classificacao.regra_exame(desc)


def test_medicamento_com_forma_vence_sinal_de_servico():
    # "APLICAÇÃO: INJETÁVEL" é sinal de remédio mesmo que a descrição cite
    # "CARACTERÍSTICAS ADICIONAIS".
    assert not classificacao.exame_ou_servico(
        "CARACTERÍSTICAS ADICIONAIS: LIPOSOMAL, APLICAÇÃO: INJETÁVEL, DOSAGEM: 50")


def test_material_nao_e_exame_por_texto():
    # A classificação de "não medicamento" é do ponto 7; aqui só garantimos
    # que material não é capturado como exame/serviço.
    assert not classificacao.exame_ou_servico(
        "MATERIAL: SILICONE, FINALIDADE: TREINAMENTO DE EMERGÊNCIA")
    assert not classificacao.exame_ou_servico(
        "MATERIAL: AÇO INOXIDÁVEL, RODAS: SEM RODÍZIOS, PÉS FIXO, COMPRIMENTO: 2 M")


def classificar(**kw):
    base = dict(descricao="", categoria="", classificacao_cod="", classificacao_nome="",
                codigo_item="", pdm_codigo="", moleculas_carteira=(),
                moleculas_pdm=(), catalogo_item=None, catalogo_pdm=None, correcao=None,
                unidade_fornecimento="")
    base.update(kw)
    return classificacao.classificar_item(**base)


def test_classe_do_orgao_nao_exclui_sozinha():
    """Ajuste A: 6520/6504 sem sinal não vira 'não medicamento'."""
    r = classificar(descricao="NIVOLUMABE 10MG/ML SOL INJ", classificacao_cod="6520",
                    classificacao_nome="INSTRUMENTOS, EQUIPAMENTOS E SUPRIMENTOS DENTÁRIOS")
    assert r["grupo"] != classificacao.GRUPO_NAO_MEDICAMENTO
    r2 = classificar(descricao="ACESSÓRIO DIVERSO", classificacao_cod="6515",
                     classificacao_nome="EQUIPAMENTOS E ARTIGOS DE USO MÉDICO")
    assert r2["grupo"] != classificacao.GRUPO_NAO_MEDICAMENTO


def test_classe_6504_com_nome_medicinal_confirma():
    r = classificar(descricao="AMOXICILINA+CLAVULANATO 500MG+100MG PÓ LIÓFILO",
                    classificacao_cod="6504",
                    classificacao_nome="Medicamentos; Anti-infecciosos")
    assert r["grupo"] in classificacao.GRUPOS_MEDICAMENTO


def test_classe_do_catalogo_pode_excluir():
    r = classificar(descricao="PINÇA CIRÚRGICA",
                    catalogo_item={"codigo_classe": "6515",
                                   "nome_classe": "INSTRUMENTOS E SUPRIMENTOS MÉDICOS"})
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO


def test_saneante_nao_e_remedio():
    for desc in ("ÁLCOOL ETÍLICO 70%, FRASCO 1000 ML", "HIPOCLORITO 1%"):
        assert classificar(descricao=desc)["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    # DOSAGEM: (sinal forte) continua vencendo
    r = classificar(descricao="DOSAGEM: 2%, APRESENTAÇÃO: INJETÁVEL")
    assert r["grupo"] in classificacao.GRUPOS_MEDICAMENTO


def test_acao_judicial_e_etiqueta_e_nao_grupo():
    r = classificar(descricao="MEDICAMENTOS ACAO JUDICIAL - NIVOLUMABE",
                    moleculas_carteira=["NIVOLUMABE"])
    assert r["grupo"] == classificacao.GRUPO_MEDICAMENTO
    assert r["acao_judicial"] == 1


def test_pdm_identifica_produto_fora_da_carteira():
    r = classificar(
        descricao="COMPOSIÇÃO: SÓDICA, CONCENTRAÇÃO: 200, FORMA FARMACÊUTICA: INJETÁVEL",
        catalogo_item={"codigo_classe": "6505", "nome_classe": "DROGAS E MEDICAMENTOS",
                       "codigo_pdm": "30010", "nome_pdm": "LUMASIRANA"})
    assert r["grupo"] == classificacao.GRUPO_MEDICAMENTO
    assert r["pdm_nome"] == "LUMASIRANA"
    assert r["identificado"] == 1


def test_regra_de_servico_nao_sai_como_exame():
    assert classificacao.regra_exame("PRESTAÇÃO de serviços de manutenção") == "texto:servico:PRESTACAO"
    assert classificacao.regra_exame("MANUTENÇÃO de equipamentos") == "texto:servico:MANUTENCAO"
    assert classificacao.regra_exame("EXAME ESTRADIOL.") == "texto:exame:EXAME"


CASOS_EMBALAGEM_MEDICAMENTO = [
    "ANESTESICO, TOPICO GEL A BASE DE BENZOCAINA A 2%, EMBALAGEM COM 12 G, EMBALAGEM 1.0 UNIDADE",
    "METILCELULOSE, 2%, SOLUCAO OFTALMICA 2,5ML, SERINGA PREENCHIDA COM CANULA DE INFUSAO, "
    "USO NAS CIRURGIAS OFTÁLMICAS DE CATARATA. ESTÉRIL, EMBALAGEM 1.0 UNIDADE",
    "MANIPULADO, POLIETILENOGLICOL PEG, 4000, PO PARA SOLUCAO ORAL, SACHE 8G, EMBALAGEM 1.0 UNIDADE",
    "HIALURONIDASE, FRASCO AMPOLA OU AMPOLA + DILUENTE 5 ML, 2000 UTR, PO LIOFILIZADO PARA "
    "SOLUCAO INJETAVEL MANIPULADO, EMBALAGEM 1.0 UNIDADE",
    "GLICERINA, 120MG/ML (12%), SOLUCAO RETAL, FRASCO OU BOLSA 500ML, EMBALAGEM 1.0 UNIDADE",
    "GLICINATO FERRICO, BISGLICINATO FERROSO, 250MG/5ML EQUIVALENTE A 50 MG DE FERRO ELEMENTAR "
    "EM 5ML DE SUSPENSAO, FLACONETES 5ML, EMBALAGEM 1.0 UNIDADE",
]

CASOS_MATERIAL_GUARDA = [
    "GARRAFA TERMICA, 03 LITROS, TAMPA PRESSAO, POLIPROPILENO VIRGEM, ALCA, AMPOLA VIDRO, "
    "BICO COM SISTEMA ANTI GOTAS, EMBALAGEM 1.0 UNIDADE",
    "CAPSULA ENDOSCOPICA, DESCARTAVEL, EMBALAGEM 1.0 UNIDADE",
    "SERINGA DE INSULINA 50UI, DESCARTAVEL, EMBALAGEM 1.0 UNIDADE",
    "TOMADA DE AR COMPRIMIDO, PARA EQUIPAMENTO ODONTOLOGICO, EMBALAGEM 1.0 UNIDADE",
    "AMPOLA VIDRO, 5 ML, EMBALAGEM 1.0 UNIDADE",
]


@pytest.mark.parametrize("desc", CASOS_EMBALAGEM_MEDICAMENTO)
def test_embalagem_nao_vence_forma_e_dose(desc):
    """7ª conferência: EMBALAGEM/LIMPEZA é sinal fraco; forma farmacêutica +
    dose mantém medicamento (GLICERINA, BENZOCAINA, HIALURONIDASE...)."""
    r = classificar(descricao=desc)
    assert r["grupo"] in classificacao.GRUPOS_MEDICAMENTO
    assert r["regra"] == "texto:forma+dose:material_fraco"


@pytest.mark.parametrize("desc,unidade", [
    ("APRESENTAÇÃO: TEMPO REAL, COMPONENTES: INFLUENZA A E B, RSV A E B, HMPV A E B, "
     "ADENOVÍRUS, COMPONENTES ADICIONAIS: MYCOPLASMA PNEUMONIAE, COMPOSIÇÃO BÁSICA: "
     "CONJUNTO COMPLETO, METODOLOGIA APLICADA: DETECÇÃO DIFERENCIAL VÍRUS RESPIRATÓRIOS",
     "TESTE"),
    ("Cartão contendo, no mínimo, anti-imunoglobulina monoespecífico (anti-IgG de coelho,) "
     "suspensos no gel destinado à pesquisa de anticorpos irregulares (Coombs Indireto).",
     "TESTE"),
    ("CARACTERÍSTICAS ADICIONAIS: SOLUÇÃO REVELADORA E MICROPLACA, DOSAGEM: 0,125 A 64, "
     "PRINCÍPIO ATIVO: POLIMIXINA B", "UN"),
    ("SISTEMA, MICRODILUICAO, DETERMINACAO DA CONCENTRACAO INIBITORIA MINIMA CIM DE "
     "POLIMIXINA B PAR BACILOS GRAM NEGATIVOS MULTIRRESISTENTES", "EMBALAGEM 1.0 UNIDADE"),
])
def test_teste_reagente_vence_a_molecula(desc, unidade):
    """7ª conferência: teste/reagente não é remédio, mesmo citando molécula."""
    r = classificar(descricao=desc, unidade_fornecimento=unidade)
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    assert r["regra"].startswith("texto:reagente:")


def test_teste_com_forma_e_dose_continua_medicamento():
    """A exceção é forma farmacêutica + dose explícitas, não o KIT sozinho."""
    r = classificar(descricao="KIT SOLUCAO ORAL 50 MG", unidade_fornecimento="UN")
    assert r["grupo"] in classificacao.GRUPOS_MEDICAMENTO


def test_servico_nao_recebe_molecula_de_pdm():
    """SERVIÇOS HOSPITALARES/ODONTOLOGIA não ganham molécula do PDM."""
    r = classificar(descricao="SERVIÇOS HOSPITALARES", moleculas_pdm=("ENCORAFENIBE",))
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    r2 = classificar(
        descricao="SAUDE ODONTOLOGIA SEMI PERMANENTES",
        moleculas_pdm=("DEXAMETASONA",),
        catalogo_item={"codigo_classe": "6505", "nome_classe": "DROGAS E MEDICAMENTOS",
                       "nome_pdm": "DEXAMETASONA"})
    assert r2["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO


def test_gel_phmb_de_limpeza_continua_saneante():
    """LIMPEZA + GEL + % não vira remédio: PHMB/poliexanida é saneante."""
    r = classificar(descricao="GEL, PHMB, COMPOSTO DE AGENTE SURFACTANTE, EMOLIENTE, "
                              "POLIHEXANIDA ENTRE 0,1 A 0,2% E AGUA PURIFICADA PARA LIMPEZA")
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    assert r["regra"] == "texto:saneante"


@pytest.mark.parametrize("desc", CASOS_MATERIAL_GUARDA)
def test_recipiente_ou_dispositivo_continua_material(desc):
    """Não abrir a regra para AMPOLA/SERINGA/CAPSULA sozinhas."""
    r = classificar(descricao=desc)
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO


def test_dieta_e_alimento_proteico_vao_para_outros():
    r = classificar(descricao="DIETA, ENTERAL, LIQUIDA, SISTEMA ABERTO, POLIMERICA, "
                              "HIPERPROTEICA MINIMO 20%, EMBALAGEM MINIMO 500ML, UNIDADE 1.0 MILILITRO")
    assert r["grupo"] == classificacao.GRUPO_OUTROS
    r2 = classificar(descricao="ALIMENTO, EM PO, A BASE DE PROTEINA ISOLADA DE SOJA, "
                               "81G DE PROTEINAS, VITAMINAS E MINERAIS, LATA 300G")
    assert r2["grupo"] == classificacao.GRUPO_OUTROS


@pytest.mark.parametrize("desc", [
    "MEDICO - ESPECIALISTA - SEMANA DIURNO , UNIDADE 1.0 MEDIDA",
    "ENFERMEIRO - SEMANA - DIURNO",
    "FARMACEUTICO BIOQUIMICO - SEMANA - DIURNO",
    "MEDICO - ESPECIALISTA CIRURGIAO GERAL - HORAS - SEMANA DIURNO",
])
def test_servico_por_hora_nao_e_a_revisar(desc):
    r = classificar(descricao=desc)
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    assert r["regra"] == "texto:servico:HORAS"


def test_reposicao_hidroeletrolitica_e_medicamento():
    """5ª pré-conferência: soro/reposição hidroeletrolítica é medicamento; só
    a nutrição parenteral completa (aminoácidos/lipídios) fica em "outros"."""
    r = classificar(
        descricao="ALIMENTACAO E REPOSICAO HIDROELETROLITICA PARENTERAIS. "
                  "SOLUÇÃO DE NUTRIÇÃO PARENTERAL PRONTA PARA USO EM SISTEMA FECHADO, "
                  "900 A 1300 KCAL, BOLSA 900 A 1250",
        classificacao_cod="6506", classificacao_nome="Medicamentos; Nutrientes")
    assert r["grupo"] in classificacao.GRUPOS_MEDICAMENTO
    r2 = classificar(
        descricao="NUTRICAO PARENTERAL COM AMINOACIDOS E LIPIDIOS, BOLSA 1000 ML",
        classificacao_cod="6506", classificacao_nome="Medicamentos; Nutrientes")
    assert r2["grupo"] == classificacao.GRUPO_OUTROS


CASOS_PRECONFERENCIA = [
    ("MICROSSERRA, TIPO: RECIPROCANTE, VELOCIDADE: 12.600 MOV./MIN.; REDUCAO 3:1; "
     "AMPLITUDE: 1,8MM; SISTEMA DE IRRIGACAO EXTERNA; MATERIA", {}, "nao_medicamento"),
    ("CURATIVO, DESCRITIVO: CURATIVO PARA CONTROLE DE ODOR, NAO ADESIVO, ESTERIL, "
     "COMPOSTO DE CARVAO ATIVADO", {}, "nao_medicamento"),
    ("GRUPO CEMA 0242 - KIT PARA DOSAGEM - , DESCRICAO: CEMA0242.2095 - CREATININA - "
     "CONJUNTO DE DIAGNOSTICO IN VITRO PARA DETERMINACAO", {}, "nao_medicamento"),
    ("ACABAMENTO: FOSCO, APLICACAO: SUPERFICIE ALVENARIA, COR: BRANCA, METODO APLICACAO: "
     "ROLO, PINCEL, PISTOLA", {}, "nao_medicamento"),
    ("ATIVIDADE: ANTI CD 13 HUMANO, TIPO: MONOCLONAL DE CAMUNDONGO, ADITIVOS: CONJUGADO "
     "A FICOERITRINA", {}, "nao_medicamento"),
    ("APLICACAO: PARA SEQUENCIAMENTO NOVA GERACAO, APRESENTACAO: ATE 12 AMOSTRAS, "
     "CARACTERISTICAS ADICIONAIS: P/ GENOTIPAGEM SNPS HUMANO", {}, "nao_medicamento"),
    ("ANTIGENO. ANTIGENO - TESTE PARA DETERMINACAO DE ANTICORPOS ANTI-BRUCELLA.",
     {}, "nao_medicamento"),
    ("CONJUNTO DE ANTIGENOS. CONJUNTO DE ANTIGENOS - CONJUNTO IMUNOENZIMATICO PARA "
     "ANTICORPOS IGM- DENGUE", {}, "nao_medicamento"),
    ("PINCA, TIPO: BIPOLAR; APLICACAO: NEUROCIRURGIA, PARA COAGULACAO, DISSECCAO, CORTE "
     "OU FULGURACAO ELETROCIRURGICA; MATERIAL: ACO INOX", {}, "nao_medicamento"),
    ("BISCOITO SALGADO, TIPO: CREAM CRACKER, COMPOSICAO: FARINHA DE TRIGO, GORDURA "
     "VEGETAL HIDROGENADA, AMIDO", {}, "nao_medicamento"),
    ("PROCEDIMENTO DE IODOTERAPIA carcinoma diferenciado de tireoide (100 MCI), sem "
     "alfatirotropina, conforme Termo de Referencia.", {}, "nao_medicamento"),
    ("LOCACAO de Usina Geradora de gases medicinais com instalacao, (Em regime de "
     "comodato). Com capacidade de producao e pureza minima:", {}, "nao_medicamento"),
    ("FORNECIMENTO PASSAGEM RODOVIARIA", {"classificacao_cod": "643"}, "nao_medicamento"),
    ("TEOR ALCOOLICO: 70%_(70 GL), TIPO: HIDRATADO, APRESENTACAO: GEL", {}, "nao_medicamento"),
    ("ABERTURA FRONTAL, ESTRUTURA: APOIO MENTONIANO, OCCIPITAL E ESTERNAL, MATERIAL: ESPUMA",
     {"achados_carteira": [("FRONTAL", "ALPRAZOLAM", 0, 7)]}, "nao_medicamento"),
    ("ALTURA: 1U, APLICACAO: REDE DE INFORMATICA, CATEGORIA: 6A, INSTALACAO: RACK",
     {"achados_carteira": [("FRONTAL", "ALPRAZOLAM", 0, 7)]}, "nao_medicamento"),
    ("NUTRICAO ENTERAL LIQUIDA, HIPERCALORICA E HIPERPROTEICA", {}, "outros"),
    ("SUPLEMENTO ALIMENTAR, PARA CICATRIZACAO, SUPLEMENTADO COM ARGININA", {}, "outros"),
    ("PROBIOTICO, APLICACAO: RECOMPOSICAO DA FLORA INTESTINAL", {}, "outros"),
    ("ACAO JUDICIAL - GLUTAMINA 4G + ARGININA 1G + TAURINA 300MG", {}, "outros"),
    ("", {}, "a_revisar"),
]


@pytest.mark.parametrize("desc,kw,esperado", CASOS_PRECONFERENCIA)
def test_preconferencia_grupo(desc, kw, esperado):
    assert classificar(descricao=desc, **kw)["grupo"] == esperado


def test_preconferencia_moleculas_corretas():
    sunitinibe = classificar(
        descricao="COMPOSICAO: MALATO, CONCENTRACAO: 50",
        catalogo_item={"codigo_classe": "6505", "nome_classe": "DROGAS E MEDICAMENTOS",
                       "codigo_pdm": "18714", "nome_pdm": "SUNITINIBE"},
        conhecidos={"SUNITINIBE"})
    assert "SUNITINIBE" in sunitinibe["moleculas"] + sunitinibe["moleculas_extras"]
    brimonidina = classificar(
        descricao="COMPOSICAO: ASSOCIADA COM TIMOLOL MALEATO, CONCENTRACAO: 2 MG + 5, "
                  "FORMA FARMACEUTICA: SOLUCAO OFTALMICA",
        moleculas_carteira=["TIMOLOL"],
        moleculas_pdm=["BRIMONIDINA"], pdm_nome="BRIMONIDINA TARTARATO",
        catalogo_item={"codigo_classe": "6505", "nome_classe": "DROGAS E MEDICAMENTOS",
                       "codigo_pdm": "12553", "nome_pdm": "BRIMONIDINA TARTARATO"})
    assert {"BRIMONIDINA", "TIMOLOL"} <= set(brimonidina["moleculas"])
    ioxaglato = classificar(
        descricao="MEIO DE CONTRASTE RADIOLOGICO, FORMA FARMACEUTICA: SOLUCAO INJETAVEL; "
                  "PRINCIPIO ATIVO: IOXAGLATO DE MEGLUMINA + IOXAGLATO DE SODIO; CONCENTRACAO: 59%",
        conhecidos={"IOXAGLATO"})
    assert "IOXAGLATO" in ioxaglato["moleculas_extras"]
    ezetimibe = classificar(
        descricao="ACAO JUDICIAL - EZETIMIBE 10MG + SINVASTATINA 20 MG",
        moleculas_carteira=["SINVASTATINA"], conhecidos={"EZETIMIBE"})
    assert "SINVASTATINA" in ezetimibe["moleculas"]
    assert "EZETIMIBE" in ezetimibe["moleculas_extras"]


# ── 2ª pré-conferência (28/10/2026) ─────────────────────────────────────

_CAT6505 = {"codigo_classe": "6505", "nome_classe": "DROGAS E MEDICAMENTOS"}


def _cat(pdm, cod="1"):
    return dict(_CAT6505, nome_pdm=pdm, codigo_pdm=cod)


CASOS_SEGUNDA = [
    # decisões do Luiz: fórmula infantil, carnitina e dialítica → "outros"
    ("FORMULA DE NUTRIENTES EM PO, FORMULA PARA RECEM NASCIDOS DE ALTO RISCO, "
     "UTILIZADA COMO COMPLEMENTO MATERNO; COMPOSTO DE 100% PROTEINA DO SORO E "
     "MALTODEXTRINA COMO FONTE DE CARBOIDRATOS", {}, "outros"),
    ("AMINOACIDOS. AMINOACIDOS - L-CARNITINA 100 MG/ML, SOLUCAO ORAL, FRASCO 30 ML.",
     {}, "outros"),
    ("SOLUCOES DIALITICAS. SOLUCOES DIALITICAS - CPHD BASICA COM BICARBONATO DE "
     "SODIO A 8,4%, GALAO 5 LITROS", {}, "outros"),
    # antissépticos (inclusive quando a CLOREXIDINA está só no PDM)
    ("CLOREXIDINA, FORMA FARMACEUTICA: TINTURA ALCOOLICA; CONCENTRACAO: 2%; "
     "UNIDADE DE FORNECIMENTO: ALMOTOLIA COM 30ML.", {}, "nao_medicamento"),
    ("CONCENTRACAO: A 10% ( TEOR DE IODO 1% ), FORMA FARMACEUTICA: SOLUCAO DEGERMANTE",
     {"pdm_nome": "IODOPOVIDONA (PVPI)", "catalogo_item": _cat("IODOPOVIDONA (PVPI)", "2")},
     "nao_medicamento"),
    ("FORMA FARMACEUTICA: GEL, CONCENTRACAO: 2%",
     {"pdm_nome": "CLOREXIDINA DIGLUCONATO",
      "catalogo_item": _cat("CLOREXIDINA DIGLUCONATO", "3")}, "nao_medicamento"),
    ("CONCENTRACAO: 2, FORMA FISICA: SOLUCAO INJETAVEL, USO: USO VETERINARIO",
     {"pdm_nome": "DEXAMETASONA", "catalogo_item": _cat("DEXAMETASONA", "4")},
     "nao_medicamento"),
    # diagnóstico/laboratório
    ("APRESENTACAO: TESTE, TIPO: SISTEMA IDENTIFICACAO BIOQUIMICA, TIPO DE ANALISE: "
     "NEISSERIA E HAEMOPHILUS",
     {"achados_carteira": [("NEISSERIA", "NEISSERIA", 60, 69),
                           ("HAEMOPHILUS", "HAEMOPHILUS", 72, 82)]}, "nao_medicamento"),
    ("APRESENTACAO: TESTE, METODO: QUIMIOLUMINESCENCIA, TIPO: CONJUNTO COMPLETO PARA "
     "AUTOMACAO, TIPO DE ANALISE: QUANTITATIVO DE TESTOSTERONA",
     {"achados_carteira": [("TESTOSTERONA", "TESTOSTERONA", 100, 112)]},
     "nao_medicamento"),
    ("APLICACAO: PARA ESTERILIZACAO POR PEROXIDO DE HIDROGENIO, APRESENTACAO: COM "
     "AMPOLAS PLASTICAS, CARACTERISTICAS ADICIONAIS: 58% DE PEROXIDO DE HIDROGENIO, "
     "COMPOSICAO: COM INDICADOR QUIMICO", {}, "nao_medicamento"),
    ("ADITIVOS 1: PARA IMUNOHISTOQUIMICA, INCLUSO EM PARAFINA, ATIVIDADE 2: ANTI "
     "NKX2.2 HUMANO, TIPO: MONOCLONAL DE COELHO", {}, "nao_medicamento"),
    ("FITA PARA LABORATORIO. FITA PARA LABORATORIO - FITA PLASTICA, INERTE, "
     "GRADIENTE EXPONENCIAL - POSACONAZOL.", {}, "nao_medicamento"),
    ("MEROPENEM. CONCENTRACAO: 10 MG. FORMA DE APRESENTACAO: FRASCO COM 50 DISCOS.",
     {}, "nao_medicamento"),
    # material/marca
    ("CARACTERISTICAS ADICIONAIS: ELASTICO NOS PUNHOS,TONOZELOS,CAPUZ, COMPONENTES: "
     "MACAO DESCARTavel COM CAPUZ, ZIFER FRONTAL, MATERIAL: 100% POLIETILENO, "
     "TAMANHO: GRANDE, TIPO USO: PROTECAO INDIVIDUAL",
     {"achados_carteira": [("FRONTAL", "ALPRAZOLAM", 120, 127)]}, "nao_medicamento"),
    ("ASPECTO FISICO: LIQUIDO, COMPOSICAO: TENSOATIVOS NAO-IONICO E ACIDULANTE, "
     "PRINCIPIO ATIVO: ACIDO FOSFORICO 25 A 35%, TIPO: LIMPEZA PESADA",
     {}, "nao_medicamento"),
    # odontológico
    ("ALGINATO ODONTOLOGICO, tipo I, presa rapida e livre de poeira (pacote 400 g).",
     {}, "nao_medicamento"),
    ("GEL ODONTOLOGICO a base de fluoreto de sodio 2%, tixotropico, pH neutro "
     "(frasco 200 mL).", {}, "nao_medicamento"),
    ("HEMOSTATICO ODONTOLOGICO solucao topica (frasco 10 mL).", {}, "nao_medicamento"),
    # conflito catálogo × descrição: cânula e creme dental com código de remédio
    ("CANULA PARA CIRCULACAO EXTRACORPOREA, TIPO: VENOSA, ARAMADA, UNICO ESTAGIO, "
     "PONTA RETA; DIAMETRO/TAMANHO: 22FR; ESTERIL E APIROGENICA.",
     {"pdm_nome": "NORELGESTROMINA", "catalogo_item": _cat("NORELGESTROMINA", "5")},
     "a_revisar"),
    ("CREME DENTAL, TIPO: INFANTIL; COMPOSICAO ATIVO: FLUORETO DE SODIO A 1.100 PPM "
     "DE FLUOR; ABRASIVO: SILICA; UNIDADE DE FORNECIMENTO: TUBO DE PLASTICO COM 50G.",
     {"pdm_nome": "PROTIRRELINA", "catalogo_item": _cat("PROTIRRELINA", "6")},
     "a_revisar"),
]


@pytest.mark.parametrize("desc,kw,esperado", CASOS_SEGUNDA)
def test_segunda_preconferencia_grupo(desc, kw, esperado):
    assert classificar(descricao=desc, **kw)["grupo"] == esperado


def test_segunda_preconferencia_extras_sem_lixo():
    """Embalagem, forma, seção e sal não viram `moleculas_extras`; a molécula
    de fora da carteira continua aparecendo."""
    casos = [
        # (descrição, kwargs, molécula esperada, extras proibidos)
        ("DOSAGEM: 400MCG/ML, CARACTERISTICAS ADICIONAIS: SUSPENSAO PARA INALACAO",
         {"pdm_nome": "BECLOMETASONA DIPROPIONATO", "moleculas_pdm": ["BECLOMETASONA"],
          "catalogo_item": _cat("BECLOMETASONA DIPROPIONATO", "7")},
         "BECLOMETASONA", {"SUSPENSAO", "INALACAO"}),
        ("Xinafoato de salmeterol + propionato de fluticasona - Dosagem: 50 mcg + 500 mcg; "
         "Apresentacao: po para aspiracao; Embalagem: dispositivo plastico no formato de "
         "disco, com 60 doses.",
         {"achados_carteira": [("SALMETEROL", "SALMETEROL", 0, 0),
                               ("FLUTICASONA", "FLUTICASONA", 0, 0)]},
         "SALMETEROL", {"PLASTICO", "DISCO", "FORMATO", "SUSPENSAO", "PROPIONATO"}),
        ("PRINCIPIO ATIVO: DE PRATA, DOSAGEM: 1%, INDICACAO: CREME",
         {"pdm_nome": "SULFADIAZINA", "moleculas_pdm": ["SULFADIAZINA"],
          "catalogo_item": _cat("SULFADIAZINA", "8")},
         "SULFADIAZINA", {"INDICACAO", "CREME"}),
        ("MEPIVACAINA 30 mg/mL (3,0%) solucao injetavel (tubete 1,8 mL).",
         {}, "MEPIVACAINA", {"TUBETE"}),
        ("EMETICOS E ANTIEMETICOS - BROMOPRIDA 4MG/ML, SOLUCAO ORAL, FRASCO 20ML.",
         {}, "BROMOPRIDA", {"FRASCO"}),
        ("PREPARACOES OFTALMOLOGICAS - FLUORESCEINA SODICA 20%,200MG/ML,SOLUCAO "
         "INJETAVEL,AMP. 5ML.", {}, "FLUORESCEINA", {"SIDICA", "AMPOLA"}),
        ("CROMOGLICATO DISSODICO, FORMA FARMACEUTICA: SOLUCAO OFTALMICA, CONCENTRACAO: 4%.",
         {}, "CROMOGLICATO", {"DISSODICO"}),
    ]
    for desc, kw, esperada, proibidas in casos:
        r = classificar(descricao=desc, conhecidos={esperada}, **kw)
        achadas = set(r["moleculas"] + r["moleculas_extras"])
        assert esperada in achadas, (desc, r)
        assert not (proibidas & achadas), (desc, r)


def test_diclofenaco_de_colestiramina_e_diclofenaco():
    """COLESTIRAMINA é a resina (sal) em 'DICLOFENACO DE COLESTIRAMINA'; a
    molécula é o DICLOFENACO e o contrato de colestiramina não casa."""
    from services.dados_publicos.comum import Catalogo, termos_da_molecula
    termos = {}
    for nome in ("DICLOFENACO SODICO;FOSFATO DE CODEINA HEMI-HIDRATADO", "COLESTIRAMINA"):
        for t in termos_da_molecula(nome):
            termos[t] = t          # mesmo display de carregar_catalogo
    cat = Catalogo(termos).compilar()

    diclo = ("ACAO JUDICIAL (EXCLUSIVO ALMOX.450/495) - DICLOFENACO DE "
             "COLESTIRAMINA 70MG. DICLOFENACO DE COLESTIRAMINA 70MG")
    r = classificar(descricao=diclo, achados_carteira=cat.achados_em(diclo))
    assert r["grupo"] == classificacao.GRUPO_MEDICAMENTO
    assert "DICLOFENACO" in r["moleculas"] and "COLESTIRAMINA" not in r["moleculas"]

    # COLESTIRAMINA sozinha continua sendo medicamento identificado
    coles = ("ANTILIPEMICOS - HIPOLIPEMICOS - COLESTIRAMINA - PO. "
             "(ENVELOPE DE 4 A 12 G.)")
    r2 = classificar(descricao=coles, achados_carteira=cat.achados_em(coles))
    assert "COLESTIRAMINA" in r2["moleculas"]


# ── 3ª pré-conferência (28/10/2026) ─────────────────────────────────────

def test_terceira_extras_so_do_whitelist():
    """Aceite da 3ª pré-conferência: o que não está no whitelist não é extra."""
    casos = [
        ("Acetato de gosserrelina - Dosagem: 3,6 mg; Apresentação: liberação "
         "prolongada; Embalagem: seringa preenchida; Acompanha: dispositivo de "
         "proteção de agulha.",
         {"conhecidos": {"GOSSERRELINA"}}, "GOSSERRELINA", {"PROTECAO"}),
        ("Acido URSODESÓXICÓLICO - Via de administração: oral; Contem: 300 mg; "
         "Apresentação: comprimido.",
         {"conhecidos": {"URSODESOXICOLICO"}}, "URSODESOXICOLICO",
         {"ADMINISTRACAO", "CONTEM"}),
        ("COMPOSIÇÃO: À BASE DE ÓLEO DE PAPOULA IODADO, CONCENTRAÇÃO: A 38% P/P, "
         "COM 480 MG/ML DE IODO, FORMA FARMACEUTICA: SOLUÇÃO INJETÁVEL",
         {"conhecidos": {"CONTRASTE", "PAPOULA"}}, None, {"CONTRASTE", "PAPOULA"}),
        ("DOSAGEM: 50, APRESENTAÇÃO: GRANULADO PARA SUSPENSÃO ORAL",
         {"conhecidos": {"CLARITROMICINA"}, "pdm_nome": "CLARITROMICINA",
          "catalogo_item": _cat("CLARITROMICINA", "11")},
         "CLARITROMICINA", {"GRANULADO"}),
        ("PRINCÍPIO ATIVO: SAL MONONITRATO, DOSAGEM: 10, TIPO MEDICAMENTO: "
         "SOLUÇÃO INJETÁVEL", {"conhecidos": {"ISOSSORBIDA"},
                               "pdm_nome": "ISOSSORBIDA",
                               "catalogo_item": _cat("ISOSSORBIDA", "14")},
         "ISOSSORBIDA", {"MONONITRATO"}),
        ("CARACTERISTICA ADICIONAL: SISTEMA FECHADO, BOLSA/FRASCO ISENTO DE PVC, "
         "CONCENTRAÇAO: 50%, FORMA FARMACEUTICA: SOLUÇÃO INJETÁVEL",
         {"conhecidos": {"GLICOSE"}, "pdm_nome": "GLICOSE",
          "catalogo_item": _cat("GLICOSE", "12")}, "GLICOSE", {"ISENTO"}),
        ("APRESENTAÇÃO: SUPOSITÓRIO INFANTIL, DOSAGEM: 95%",
         {"conhecidos": {"GLICEROL"}, "pdm_nome": "GLICEROL",
          "catalogo_item": _cat("GLICEROL", "13")}, "GLICEROL", {"INFANTIL"}),
    ]
    for desc, kw, esperada, proibidas in casos:
        r = classificar(descricao=desc, **kw)
        achadas = set(r["moleculas"] + r["moleculas_extras"])
        if esperada:
            assert esperada in achadas, (desc, r)
        assert not (proibidas & achadas), (desc, r)


def test_goserelina_encontra_gosserrelina_da_carteira():
    """Grafia do plano (GOSERELINA) encontra a molécula canônica da carteira."""
    from services.dados_publicos.comum import Catalogo, termos_da_molecula
    termos = {"GOSSERRELINA": "GOSSERRELINA", "GOSERELINA": "GOSSERRELINA"}
    cat = Catalogo(termos).compilar()
    desc = ("GRUPO CEMA 0104 - MEDICAMENTO DE ALTO CUSTO/EXCEPCIONAL - "
            "DENOMINACAO COMUM BRASILEIRA: GOSERELINA SOLUCAO INJ. SUBCUTANEA, "
            "CONCENTRACAO: 3,6MG, APRESENTACAO: SERINGA PREENCHIDA")
    r = classificar(descricao=desc, achados_carteira=cat.achados_em(desc))
    assert "GOSSERRELINA" in r["moleculas"]
    assert "SUBCUTANEA" not in r["moleculas_extras"]


def test_conflito_pdm_x_descricao_linha_10():
    """PDM LACTULOSE com descrição de METILPREDNISOLONA: fica a do texto."""
    r = classificar(
        descricao="METILPREDNISOLONA (SUCCINATO SODICO), FORMA FARMACEUTICA: PO "
                  "LIOFILIZADO PARA SOLUCAO INJETAVEL; CONCENTRACAO: 125MG; "
                  "FORMA DE APRESENTACAO: FRASCO AMPOLA.",
        moleculas_carteira=["METILPREDNISOLONA"], pdm_nome="LACTULOSE",
        catalogo_item=dict(_CAT6505, nome_pdm="LACTULOSE", codigo_pdm="9"),
        conhecidos={"METILPREDNISOLONA", "LACTULOSE"})
    assert r["moleculas"] == ["METILPREDNISOLONA"]
    assert "LACTULOSE" not in r["moleculas"] + r["moleculas_extras"]


def test_sais_nao_entram_em_moleculas():
    from services import molecula_norm as M
    for termo, mol in (("HEMIFUMARATO", "BISOPROLOL"),
                       ("LEVOMALATO", "CABOZANTINIBE"),
                       ("TOSILATO", "SORAFENIBE"),
                       ("MONONITRATO", "ISOSSORBIDA")):
        assert M.e_sal(termo) is True
        assert M.base_lista(f"{mol} {termo}") == [mol]


def test_terceira_grupos_citados():
    assert classificar(
        descricao="ASPECTO FÍSICO: LÍQUIDO, TIPO: SORO FETAL BOVINO")["grupo"] == "nao_medicamento"
    assert classificar(
        descricao="CARACTERÍSTICA ADICIONAL: NEUTRO, CONCENTRAÇÃO: 2%, "
                  "FORMA FARMACÊUTICA: GEL TIXOTRÓPICO",
        pdm_nome="FLUORETO DE SÓDIO",
        catalogo_item=dict(_CAT6505, nome_pdm="FLUORETO DE SÓDIO", codigo_pdm="10"))["grupo"] \
        == "nao_medicamento"
    assert classificar(
        descricao="SUPLEMENTOS (ORDENS JUDICIAIS) - FITOESTEROIS EM CAPSULA, "
                  "DUPLOSTAT 800MG.")["grupo"] == "outros"
    assert classificar(
        descricao="MATERIAL: PVC CRISTAL, TIPO GOTEJADOR: GOTA PADRÃO, TIPO BOMBA: "
                  "PERISTÁLTICA LINEAR, TIPO CONECTOR: CONECTOR ESCALONADO P/ SONDA, "
                  "TIPO: P/ NUTRIÇÃO ENTERAL")["grupo"] == "nao_medicamento"
    assert classificar(
        descricao="HEMODIÁLISE p/pacientes renais agudos/crônicos agudizados sem "
                  "tratamento dialítico iniciado, Pediátrica e Neonatal.")["grupo"] \
        == "nao_medicamento"


def test_meio_de_cultura_nao_e_nutricao():
    """4ª pré-conferência: ágar/placa e suplemento seletivo para Listeria são
    diagnóstico/laboratório, não nutrição."""
    r = classificar(
        descricao="ADITIVOS: COM SUPLEMENTO NUTRICIONAL, APRESENTAÇÃO: SÓLIDO, "
                  "CARACTERÍSTICA ADICIONAL: PLACA 90MM, TIPO: ÁGAR CHOCOLATE")
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    assert r["regra"] == "texto:meio_cultura"
    r2 = classificar(
        descricao="SUPLEMENTO SELETIVO - SUPLEMENTO SELETIVO I P/ALOA LISTERIA: "
                  "SUKF.POLIM.B,38350UI.")
    assert r2["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    assert r2["regra"] == "texto:meio_cultura"


def test_equipamento_que_cita_medicamento_nao_e_remedio():
    # Amostra real AM 2026: a marca "FRONTAL" (ALPRAZOLAM) casava dentro da
    # descrição da geladeira de vacinas.
    r = classificar(descricao="GELADEIRA, APLICAÇÃO: PARA ARMAZENAGEM E CONSERVAÇÃO "
                              "DE VACINAS E MEDICAMENTOS; SISTEMA DE ALARME",
                    moleculas_carteira=["ALPRAZOLAM"])
    assert r["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
    assert r["regra"] == "texto:equipamento"


def test_correcao_manual_vence_a_regra():
    r = classificar(descricao="MATERIAL: SILICONE",
                    correcao={"grupo": "medicamento", "molecula": "", "usuario": "luiz"})
    assert r["grupo"] == classificacao.GRUPO_MEDICAMENTO_SEM_MOLECULA
    assert r["regra"] == "manual:medicamento"
    r2 = classificar(descricao="OMALIZUMABE 150 MG",
                     correcao={"grupo": "nao_medicamento", "usuario": "luiz"})
    assert r2["grupo"] == classificacao.GRUPO_NAO_MEDICAMENTO
