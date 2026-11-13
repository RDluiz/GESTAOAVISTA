"""Classificação única de exame/serviço × medicamento para o PCA.

Regra de 28/10/2026 (Erro 1): `DOSAGEM:` é campo de MEDICAMENTO no CATMAT; o
veto antigo tratava `DOSAGEM` como exame e excluía 5.168 itens (R$ 1,0 bi).

Ponto 7 + pré-conferência de 28/10/2026:
  correção manual > descrição vazia > exame/serviço > nutrição/suplemento >
  álcool/antisséptico > serviço/diagnóstico > dispositivo > sinal forte >
  forma+dose > equipamento > molécula da carteira (com genérico/fraco/marca/
  negação) > catálogo > PDM > texto > "a revisar".
  A classe informada pelo órgão nunca exclui sozinha; a do catálogo pode.
  Molécula: sal/ânion nunca sozinho; o PDM vence o texto; nutrientes não são
  molécula em suplemento.

Este módulo é puro (sem banco/rede). `cruzamento.exame_ou_servico` reexporta a
mesma função para a cobertura e a aba do plano; o adaptador `pca` também usa.
"""
from __future__ import annotations

import re

from .. import molecula_norm as M
from .comum import GENERICOS, TERMOS_FRACOS, norm

#: Início de exame/serviço. "DOSAGEM DE" (sem dois-pontos) é exame; "DOSAGEM:"
#: é medicamento e está em _MEDICAMENTO.
_EXAME = re.compile(
    r"^\W*(EXAME|EXAMES|REALIZACAO|PESQUISA\s+DE|DETERMINACAO\s+DE|"
    r"TESTE\s+RAPIDO|COLETA|ANALISE|AVALIACAO|SERVICOS?|LOCACAO|PRESTACAO|"
    r"CONTRATACAO|PAINEL|MANUTENCAO|INSTALACAO|CONFECCAO|ASSINATURA|"
    r"AQUISICAO\s+DE\s+EQUIPAMENTO|DOSAGEM\s+DE)\b")

#: Sinal de teste/reagente que vence a molécula (7ª conferência): teste
#: sorológico/PCR, cartão de gel, microplaca, microdiluição, concentração
#: inibitória, reveladora, kit/reagente e a unidade "TESTE". A exceção é
#: forma farmacêutica + dose explícitas (um produto com bula, não um teste).
_REAGENTE_TESTE = re.compile(
    r"\b(TEMPO\s+REAL|PCR|CARTAO|MICROPLACA|MICRODILUICAO|"
    r"CONCENTRACAO\s+INIBITORIA|REVELADORA|KIT|TESTE|REAGENTE)\b")
_UNIDADE_TESTE = frozenset({"TESTE", "TESTES"})

#: Sinal forte de medicamento. Vence o sinal de exame/serviço.
_MEDICAMENTO = re.compile(
    r"FORMA\s+FARMACEUTICA|PRINCIPIO\s+ATIVO|COMPOSICAO|"
    r"DOSAGEM\s*:|"
    r"(?:APRESENTACAO|USO|APLICACAO|FORMA\s+FARMACEUTICA)\s*:?\s*"
    r"(?:INJETAVEL|COMPRIMIDO|CAPSULA|CREME|SUSPENSAO|SOLUCAO|PO|GEL|POMADA|"
    r"XAROPE|GOTAS|SPRAY|ADESIVO|SUPOSITORIO|LIQUIDO|EMULSAO|COLIRIO|"
    r"FRASCO|AMPOLA|SACHE)\b|"
    r"\d+(?:[.,]\d+)?\s*(?:MG|MCG|UI|%|MG/ML|UI/ML)(?![A-Z0-9])")

#: Serviço por hora/profissional: "MEDICO - ... SEMANA DIURNO",
#: "ENFERMEIRO - SEMANA", "FARMACEUTICO ... - HORAS". É serviço, não remédio
#: (7ª pré-conferência). Checado antes de `_MEDICAMENTO`, porque
#: "FARMACEUTICO" também aparece em texto farmacêutico.
_SERVICO_HORA = re.compile(
    r"\b(MEDICO|MEDICA|ENFERMEIRO|ENFERMEIRA|FARMACEUTICO|FARMACEUTICA|"
    r"FISIOTERAPEUTA|NUTRICIONISTA|PSICOLOGO|DENTISTA)\b"
    r"[^.;]{0,100}\b(SEMANA|HORAS?|DIURNO|NOTURNO|PLANTAO|MENSAL)\b")


def exame_ou_servico(descricao, categoria="", unidade_fornecimento="") -> bool:
    """Item do PCA é exame/serviço/reagente (não medicamento)?

    `categoria` entra só como sinal de serviço quando a descrição já tem sinal
    de serviço; a categoria "Material" do PNCP não é sinal de nada. A unidade
    de fornecimento `TESTE` é o sinal mais direto de reagente.
    """
    n = norm(descricao)
    u = norm(unidade_fornecimento)
    # Teste/reagente vence a molécula, salvo forma farmacêutica + dose.
    if (_REAGENTE_TESTE.search(n) or u in _UNIDADE_TESTE):
        if not (_FORMA_FARMACEUTICA.search(n) and _DOSE_FARMACEUTICA.search(n)):
            return True
    # Serviço por hora/profissional vence "FARMACEUTICO"/dose no texto.
    if _SERVICO_HORA.search(n):
        return True
    if _MEDICAMENTO.search(n):
        return False
    if _EXAME.search(n):
        return True
    return norm(categoria).startswith(("SERVIC", "OBRA")) and bool(
        re.search(r"\b(EXAME|SERVICOS?|LOCACAO|MANUTENCAO|PRESTACAO)\b", n))


#: Termos de serviço dentro de `_EXAME`: a auditoria tem que dizer "serviço",
#: não "exame" ("PRESTACAO", "MANUTENCAO"...).
_TERMOS_SERVICO = ("PRESTACAO", "MANUTENCAO", "LOCACAO", "SERVICO",
                   "CONTRATACAO", "INSTALACAO", "CONFECCAO", "ASSINATURA",
                   "AQUISICAO")


def regra_exame(descricao, categoria="", unidade_fornecimento="") -> str:
    """Regra/termo que decidiu (auditoria). '' quando não é exame/serviço."""
    n = norm(descricao)
    u = norm(unidade_fornecimento)
    m_re = _REAGENTE_TESTE.search(n)
    if (m_re or u in _UNIDADE_TESTE) and not (
            _FORMA_FARMACEUTICA.search(n) and _DOSE_FARMACEUTICA.search(n)):
        return f"texto:reagente:{(m_re.group(1) if m_re else u)}"
    m_hora = _SERVICO_HORA.search(n)
    if m_hora:
        return "texto:servico:HORAS"
    m = _MEDICAMENTO.search(n)
    if m:
        return ""
    m = _EXAME.search(n)
    if m:
        termo = m.group(1)
        tipo = "servico" if termo.startswith(_TERMOS_SERVICO) else "exame"
        return f"texto:{tipo}:{termo}"
    if norm(categoria).startswith(("SERVIC", "OBRA")):
        m = re.search(r"\b(EXAME|SERVICOS?|LOCACAO|MANUTENCAO|PRESTACAO)\b", n)
        if m:
            return f"texto:servico:{m.group(1)}"
    return ""


# ── grupos do item planejado (Ponto 7) ──────────────────────────────────

GRUPO_MEDICAMENTO = "medicamento"
GRUPO_MEDICAMENTO_SEM_MOLECULA = "medicamento_sem_molecula"
GRUPO_NAO_MEDICAMENTO = "nao_medicamento"
GRUPO_A_REVISAR = "a_revisar"
#: Nutrição enteral/parenteral, suplemento e probiótico: aparece com etiqueta
#: própria, fora dos totais de medicamento e da cobertura (decisão de 28/10).
GRUPO_OUTROS = "outros"

GRUPOS_MEDICAMENTO = (GRUPO_MEDICAMENTO, GRUPO_MEDICAMENTO_SEM_MOLECULA)

#: Classe 6505 ("Drogas e medicamentos") e grupo 64 (classes de 4 dígitos)
#: são medicamento. As demais classes NÃO confirmam; 6515/6520/6525/6530 são
#: instrumentos/equipamentos, e há órgão que informa 6520 para NIVOLUMABE.
CLASSE_MEDICAMENTO = "6505"
PREFIXO_GRUPO_MEDICAMENTO = "64"

#: Dispositivo que cita uma molécula (stent farmacológico, balão revestido com
#: paclitaxel, cateter). Continua no PCA, mas não é compra de remédio.
_DISPOSITIVO = re.compile(
    r"\b(CATETER|CATETERES|STENT|STENTS|BAL.O|BAL.OES|FIO GUIA|PR.TESE|PR.TESES|"
    r"SONDA|SONDAS|DRENO|DRENOS|C.NULA|C.NULAS|EQUIPO|ESCALPE|INTRODUTOR|INTRODUTORES|"
    r"LUVA|LUVAS|PRESERVATIVO|FILTRO DISTAL|MARCAS RADIOPACAS|AUTO EXPANS.VEL|"
    r"POLIPROPILENO|COLETA DE SANGUE|TAMPA DE VEDA|MOTOR DE BANCADA|BOMBA PERIST)\b")

#: Equipamento/material que pode citar vacina, medicamento ou uma marca da
#: carteira ("GELADEIRA ... CONSERVACAO DE VACINAS E MEDICAMENTOS").
_EQUIPAMENTO = re.compile(
    r"\b(GELADEIRA|FREEZER|REFRIGERADOR|CAMARA FRIA|CAMARA CLIMATIZADA|ESTUFA|"
    r"AUTOCLAVE|CENTRIFUGA|MICROSCOPIO|BALANCA|INCUBADORA|ULTRASSOM|TOMOGRAFO|"
    r"RESSONANCIA|MONITOR|COMPUTADOR|IMPRESSORA|NOBREAK|AR CONDICIONADO|"
    r"LUMINARIA|CADEIRA|MACA|MESA|ARMARIO|ESTANTE|VEICULO|AMBULANCIA|"
    r"EQUIPAMENTO|APARELHO|MICROSSERRA)\b")

#: Sinal de material na descrição. Só vale quando NÃO há sinal de remédio.
_MATERIAL = re.compile(
    r"\b((?:MATERIAL|MATERIAIS)(?!\s+FARMACOLOG)|GARRAFA\s+TERMICA|AMPOLA\s+VIDRO|"
    r"CAPSULA\s+ENDOSCOPICA|SERINGA[^.;]{0,30}INSULINA|TOMADA\s+DE\s+AR(?:\s+COMPRIMIDO)?|"
    r"SUPERFICIE|ACABAMENTO|COR|ESTERILIDADE|RODAS?|RODIZIOS?|"
    r"COMPRIMENTO|LARGURA|ALTURA|DIMENSOES|PESO|CAPACIDADE|TENSAO|VOLTAGEM|"
    r"POTENCIA|FINALIDADE|APLICACAO EM|LATEX|BORRACHA|POLIETILENO|POLIPROPILENO|"
    r"MANEQUIM|MACA|CADEIRA|MESA|ARMARIO|ESTANTE|LUMINARIA|REFRIGERADOR|"
    r"EQUIPAMENTOS?|APARELHOS?|INSTRUMENTAIS?|INSTRUMENTOS?|FERRAMENTAS?|"
    r"SUPRIMENTOS?|FORMULARIOS?|REAGENTES?|DIAGNOSTICO|FILMES?|RADIOLOGIC|"
    r"COMPRESSAS?|CURATIVOS?|OSTOMIA|MICROCOMPUTADOR|INFORMATICA|"
    r"ALCOOL|DETERGENTE|SABAO|SABONETE|SANEANTE|DESINFETANTE|HIPOCLORITO|CLORO|LIMPEZA|"
    r"RESINA|ACRILICA|ODONTOLOGIC\w*|ALGINATO|HEMOSTATICO|FLUORETO|CREME\s+DENTAL|PIGMENTO|"
    r"ELISA|QUIMIOLUMINESCENCIA|"
    r"IMUNOENSAIO|CITOMETRIA|CROMATOGRAFIA|ESPECTROMETRIA|METODO\s*:|TESTE|"
    r"ALIMENTOS?|BISCOITO|CESTA|AGUA\s+MINERAL|GAS|GLP|ARGAMASSA|TINTA|"
    r"ESPONJA|CONDUTOR|LUBRIFICANTE|LIMA|BROCA|PAPEL|POLIURETANO|POLIMERO|"
    r"ESTERILIZACAO|EMBALAGEM|PINCA|BASE DE AGUA|LC-MS|INDICADOR QUIMICO|MACACAO)\b")

#: Sinal forte de remédio na classificação — mais estrito que o do exame.
#: `COMPOSICAO` NÃO é sinal forte (desinfetante, sabonete, argamassa e água
#: mineral usam composição). `PRINCIPIO ATIVO` só com dose.
_FORTE_CLASSIF = re.compile(
    r"DOSAGEM\s*:|FORMA\s+FARMACEUTICA|CONCENTRACAO/DOSAGEM|"
    r"CONCENTRACAO\s*:?\s*\d+(?:[.,]\d+)?\s*(?:MG|MCG|UI|%|MG/ML|UI/ML)\b")
_FORMA_CLASSIF = re.compile(
    r"COMPRIMID|CAPSULA|INJETAVEL|LIOFILIZADO|SOLUCAO ORAL|DRAGEA|SUSPENSAO ORAL|"
    r"SOLUCAO PARA INALACAO|POMADA|\bCREME\b|XAROPE|GOTAS|SPRAY|SUPOSITORIO|"
    r"COLIRIO|SACHE|EMULSAO")
_DOSE_CLASSIF = re.compile(r"\d\s?(?:MG|MCG|UI)\b|MG/ML|UI/ML|\d\s?%")
#: dose para contexto de marca/termo fraco: só unidades farmacêuticas, nunca
#: "%" sozinho (composição de tecido/percentual de material não é dose)
_DOSE_FARMA = re.compile(r"\d\s?(?:MG|MCG|UI)\b|MG/ML|UI/ML")

#: Forma farmacêutica para a regra "forma+dose vence EMBALAGEM/LIMPEZA".
#: NÃO inclui recipiente/dispositivo (AMPOLA, FRASCO, SERINGA): uma garrafa
#: térmica com "AMPOLA VIDRO" ou uma seringa de insulina 50UI continuam
#: material, mesmo com dose no texto.
_FORMA_FARMACEUTICA = re.compile(
    r"\b(COMPRIMID\w*|CAPSULA\w*|DRAGEA\w*|"
    r"SOLUCAO\s+(?:ORAL|RETAL|OFTALMICA|INJETAVEL|PARA)|"
    r"SUSPENSAO(?:\s+ORAL)?|EMULSAO\w*|GEL|CREME|POMADA|LIOFILIZAD\w*|"
    r"PO\s+(?:LIOFILIZADO|PARA\s+SOLUCAO)|XAROPE|ELIXIR|SUPOSITORIO\w*|COLIRIO|"
    r"SPRAY|AEROSSOL|SACHE)\b")
#: Dose/concentração farmacêutica, incluindo UTR e "8G" (sachê), sem abrir
#: para "300 GRAMA" de produto de limpeza.
_DOSE_FARMACEUTICA = re.compile(
    r"\d\s?(?:MG|MCG|G|UI|UTR)\b|MG/ML|UI/ML|\d\s?%")

#: Descrição que, junto com código medicinal do catálogo, é conflito e vai
#: para "a revisar" (cânula, creme dental, sonda, cateter, luva, pinça).
_CONFLITO_MATERIAL = re.compile(
    r"\b(C.NULA|CANULA|CREME\s+DENTAL|FIO\s+DENTAL|ESCOVA\s+DENTAL|SONDA|"
    r"CATETER|LUVA|PINCA|EQUIPO|SERINGA)\b")

#: Saneante/limpeza e álcool/antisséptico: NÃO são remédio, mesmo com PDM ou
#: classe 6505 (decisão de 28/10/2026). Checado antes do sinal forte.
_SANEANTE = re.compile(
    r"\b(ALCOOL|ALCOOLIC\w*|ANTISSEPTIC\w*|CLOREXIDINA|IODOPOVIDONA|PVPI|"
    r"DEGERMANTE|HIPOCLORITO|DETERGENTE|DESINFETANTE|SANEANTE|AGUA SANITARIA|"
    r"CLORO|SABONETE|PHMB|POLIHEXANIDA)\b")

#: Serviço/diagnóstico que citam reagente/antígeno e não são compra de remédio.
_SERVICO_DIAGNOSTICO = re.compile(
    r"\b(PROCEDIMENTO|EXAME|LOCACAO|KIT|REAGENTE|SEQUENCIAMENTO|GENOTIPAGEM|"
    r"FICOERITRINA|CALIBRACAO|CONJUNTO\s+DE\s+DIAGNOSTICO|CONJUNTO\s+IMUNOENZIMATICO|"
    r"TESTE\s+PARA\s+DETERMINACAO|DIAGNOSTICO\s+IN\s+VITRO|LC-MS|CLORETO\s+DE\s+ALUMINIO|"
    r"GRAU\s+LC-MS|IMUNOHISTOQUIMICA|MONOCLONAL\s+DE\s+(?:CAMUNDONGO|COELHO)|"
    r"\d+\s+DISCOS?|FITA\s+PARA\s+LABORATORIO|ESTERILIZACAO|INDICADOR|TIPO\s+DE\s+ANALISE|"
    r"APRESENTACAO\s*:?\s*TESTE|SORO\s+FETAL|HEMODIALISE|DIALISE)\b")
#: "MÉTODO:" termina em dois-pontos; o \b do regex acima não fecharia. O
#: grupo 1 existe para a mensagem de auditoria (`m_diag.group(1)`).
_METODO = re.compile(r"\b(METODO\s*:)")
#: Descrição que começa com rótulo de campo é fragmento do item, não o nome
#: do produto (usado no conflito PDM × descrição).
_INICIO_DESCRITOR = re.compile(
    r"^\s*(COMPOSICAO|PRINCIPIO\s+ATIVO|CARACTERISTICAS?|FORMA|TIPO|APRESENTACAO|"
    r"CONCENTRACAO|ADITIVOS?|COMPONENTES?|NOME|UNIDADE|ESPECIFICACAO|MODELO|"
    r"MATERIAL|COR|PESO|DIMENSOES|VOLUME)\b")
_VETERINARIO = re.compile(r"\b(VETERINARI[OA]|USO\s+VETERINARIO)\b")

#: Nutrição enteral/parenteral, suplemento e probiótico → grupo "outros".
#: Só com sinal de ALIMENTO (3ª pré-conferência): equipo/bomba/frasco de
#: nutrição é material, não nutrição. `DIALITIC` só como solução dialítica.
_OUTROS = re.compile(
    r"NUTRICAO\s+(ENTERAL|PARENTERAL)|SUPLEMENTOS?(?:\s+ALIMENTAR)?|PROBIOTICO|"
    r"DIETA[\s,;]+(ENTERAL|PARENTERAL)|FORMULA\s+(ENTERAL|PARENTERAL)|"
    r"ALIMENTO[^.;]{0,80}PROTEINA|PROTEINA[^.;]{0,80}ALIMENTO|"
    r"NUTRICAO\s+LIQUIDA|NUTRICAO\s+EM\s+PO|FORMULA\s+(INFANTIL|DE\s+NUTRIENTES)|"
    r"RECEM\s+NASCIDOS|NUTRIENTES|CARNITINA|FITOESTEROI\w*|FITOSTEROL\w*|"
    r"SOLUCOES?\s+DIALITIC\w*|CPHD")
#: Meio de cultura é diagnóstico/laboratório, não nutrição (4ª pré-conferência:
#: "PLACA 90MM, TIPO: ÁGAR" e "SUPLEMENTO SELETIVO ... LISTERIA"). Checado
#: ANTES de `_OUTROS`, senão "SUPLEMENTO" puxa para nutrição.
_MEIO_CULTURA = re.compile(
    r"\b(AGAR|PLACA|MEIO\s+DE\s+CULTURA|CALDO|SELETIVO|LISTERIA|SALMONELLA)\b")
#: "NUTRIÇÃO PARENTERAL - PROCEDIMENTOS CLÍNICOS" é serviço, não o alimento.
#: Checado antes de `_OUTROS`; o gate de diagnóstico (que também tem
#: PROCEDIMENTO) roda depois da nutrição.
_PROCEDIMENTO = re.compile(r"\bPROCEDIMENTOS?\b")
#: Reposição hidroeletrolítica/soro é medicamento; só a nutrição parenteral
#: completa (com aminoácidos/lipídios) fica em "outros" (5ª pré-conferência,
#: amostra_outros_10 linha 9). Checado antes de `_OUTROS`, porque a descrição
#: do soro também cita "NUTRIÇÃO PARENTERAL".
_HIDROELETROLITICA = re.compile(
    r"\bREPOSICAO\s+HIDROELETROLITICA\b|\bHIDROELETROLITICA\b")
_NUTRICAO_COMPLETA = re.compile(
    r"\b(AMINOACIDOS?|LIPIDIOS?|LIPIDEOS?|LIPIDIC[OA]S?)\b")

#: Embalagem/dispositivo de nutrição: o item é o EQUIPO/BOMBA, não o alimento.
#: FRASCO/KIT só contam quando são "para nutrição" — um frasco de solução oral
#: de L-CARNITINA não é material.
_EQUIPAMENTO_NUTRICAO = re.compile(
    r"\b(EQUIPO|BOMBA|CONECTOR|CAMARA|CIRCUITO|SONDA)\b|"
    r"\b(FRASCO|KIT|SERINGA|TAMPA)\b[^.;]{0,25}\b(?:PARA\s+)?"
    r"(NUTRICAO|DIETA|ENTERAL|PARENTERAL)\b")
_NUTRIENTES = ("ARGININA", "GLUTAMINA", "TAURINA", "PROLINA")

#: Rótulos de campo, embalagem, seção e sal que nunca são molécula no
#: fallback de texto.
_CAMPOS_EXTRAS = frozenset("""DOSAGEM CONCENTRACAO APRESENTACAO FORMA FISICA
MINIMO MAXIMO COMPOSICAO PRINCIPIO ATIVO SOLUCAO ASSOCIADO ASSOCIADA
SISTEMA FECHADO CARACTERISTICA ADICIONAL ADITIVOS ATIVIDADE JUDICIAL ACAO
EXCLUSIVO ALMOX IODO FRASCO FRASCOS AMPOLA AMPOLAS TUBETE TUBETES BISNAGA
BISNAGAS CAIXA CAIXAS ENVELOPE ENVELOPES INDICACAO INDICAC CONTENDO
PRODUTOS QUIMICOS PREPARACOES OFTALMOLOGICAS AMINOACIDOS DIALITICAS
EMETICOS ANTIEMETICOS CARACTERISTICAS ADICIONAIS ASPIRACAO EMBALAGEM
DISPOSITIVO SUSPENSAO SUSPENSOES INALACAO INALADOR INALATORIO PLASTICO
PLASTICA FORMATO DISCO TELA TECIDO COMPRIMIDO COMPRIMIDOS CAPSULA CAPSULAS
INJETAVEL LIOFILIZADO DRAGEA XAROPE GOTAS SPRAY POMADA CREME GEL
SUPOSITORIO COLIRIO EMULSAO ADESIVO SERINGA FARMACEUTICA FARMACIA
APLICACAO EXTRATO MEDICAMENTO UNIDADE UNIDADES LIBERACAO PREENCHIDA
OFTALMICA OFTALMICO VAGINAL RETAL NASAL TOPICO ORAL DOSEADOR SUPORTE
VALVULA DILUENTE HIDROXIDO PETROLATO LIOFILO MEDICINAL CONTROLADA
AEROGADOR NEBULIZACAO INALANTE INALATORIAS INFUSAO PRIMARIA OSMOLARIDADE
ANTIBIOGRAMA OLIGOELEMENTOS COLETA NUTRICAO ARTICULAR CONTADOR ROTACAO
LIPOSOMAL ESTERIL ESTERILIDADE SEMENTE ORIGEM FOLHETO SURFACTANTE EQUIPO
BARREIRA SELANTE SHAMPOO QUELADO ANTICORPO""".split())

#: Linha orçamentária/serviço que o órgão publica no plano.
_NAO_MEDICAMENTO_TEXTO = re.compile(
    r"\b(SERVICOS?|AQUISICAO|MANUT|VIGILANCIA|SOFTWARE|GENEROS DE ALIMENTACAO|"
    r"ALIMENTOS?|MOBILIARIO|MAQUINAS?|INSTALACOES|UTENSILIOS|GAS|PESSOA JURIDICA|"
    r"OBRA|REFORMA|PUBLICIDADE|SEGURO|TRANSPORTE|ENERGIA|TELEFONIA|HOSPEDAGENS?|"
    r"FORNECIMENTO|SEGURANCA|RETELHAMENTO|HEMODIALISE|ALMOCO|JANTAR|LANCHE|"
    r"DIARIAS|UNIFORMES|VEICULOS|ANUIDADES|PERIODICOS|ASSINATURAS|TRANSMISSAO|"
    r"EVENTO|PASSAGENS?|AEROVIARIA|TECNICOS?|CONSULTORIA|PALESTRA|CURSO|"
    r"CAPACITACAO|TREINAMENTO|FILMAGEM|SONORIZACAO|ILUMINACAO|DIETETICOS?|"
    r"FERTILIZANTES?|INFORMATICA|ODONTOLOGIA|ODONTOLOGIC\w*)\b")

#: Serviço/odontologia que NÃO recebe molécula de PDM/código. É mais estreito
#: que `_NAO_MEDICAMENTO_TEXTO`: "UNIDADE DE FORNECIMENTO" é rótulo de campo,
#: não serviço; e creme dental com código de remédio continua a_revisar.
_SERVICO_SEM_PRODUTO = re.compile(r"\b(SERVICOS?|ODONTOLOGIA|ODONTOLOGIC\w*)\b")

#: Nome da classificação do órgão que confirma medicamento.
_NOME_MEDICAMENTO = re.compile(r"MEDICAMENT|FARMAC|DROGA")

#: Nome de classificação que nega medicamento mesmo com "farmac" no texto.
_NAO_REMEDIO = re.compile(r"PESTICID|DESINFET|SANEANT|LIMPEZA|ODONTOLOG")

#: Ação judicial: etiqueta, não grupo.
_JUDICIAL = re.compile(r"\b(ACAO|DEMANDA|SEQUESTRO)\s+JUDICIAL\b")

#: Classes que o catálogo usa para medicamento em alguns órgãos, mas cujo
#: nome precisa confirmar (6508 é "cosméticos de natureza medicinal").
CLASSES_MEDICAMENTO_POR_NOME = {"6504", "6506", "6508", "6509"}


def eh_dispositivo(descricao) -> bool:
    return bool(_DISPOSITIVO.search(norm(descricao)))


def _classe_medicamento(classe) -> bool:
    """6505 ou grupo 64 — grupo 64 só com classe de 4 dígitos (643 não é)."""
    c = str(classe or "").strip()
    return c == CLASSE_MEDICAMENTO or (len(c) == 4 and c.startswith(PREFIXO_GRUPO_MEDICAMENTO))


def _classe_confirma_medicamento(classe, nome="") -> bool:
    c = str(classe or "").strip()
    if _classe_medicamento(c):
        return True
    return c in CLASSES_MEDICAMENTO_POR_NOME and bool(_NOME_MEDICAMENTO.search(norm(nome)))


def _contexto_farma(n, confirma_cat) -> bool:
    """Há contexto farmacêutico para um termo fraco/marca valer?

    Dose com unidade farmacêutica (MG/MCG/UI/ML) vale; percentual sozinho
    ("100% polipropileno") NÃO — é composição de material.
    """
    if confirma_cat:
        return True
    if _FORTE_CLASSIF.search(n):
        return True
    if re.search(r"PRINCIPIO\s+ATIVO", n) and _DOSE_FARMA.search(n):
        return True
    if _FORMA_CLASSIF.search(n) and _DOSE_CLASSIF.search(n):
        return True
    return bool(_DOSE_FARMA.search(n))


def _mols_da_carteira(achados, n, contexto) -> list:
    """Moléculas válidas: sem genérico, sem sal, sem fraco sem contexto,
    sem ocorrência negada ('SEM <termo>') e sem marca sem contexto."""
    out = []
    for termo, mol, ini, fim in achados or []:
        if termo in GENERICOS:
            continue
        antes = n[max(0, ini - 30):ini]
        # Nome que é sal dentro de OUTRA molécula ("DICLOFENACO DE
        # COLESTIRAMINA") não identifica a molécula; sozinho, COLESTIRAMINA é
        # medicamento e vale (MOLECULAS_SAL em molecula_norm).
        if M.e_sal(termo) and (termo not in norm(mol)
                               or re.search(r"[A-Z]{5,}\s+DE\s+$", antes)):
            continue
        if termo in TERMOS_FRACOS and not contexto:
            continue
        if re.search(r"\bSEM\b[^,;.]{0,24}$", antes):
            continue
        # marca: termo que não é parte do nome da molécula exige contexto
        if termo not in norm(mol).split() and termo not in norm(mol) and not contexto:
            continue
        if mol not in out:
            out.append(mol)
    return out


def _base_do_nome(nome) -> str:
    """Primeira base de molécula de um nome (PDM/texto), sem sal/genérico."""
    if not nome:
        return ""
    for t in M.base_lista(norm(nome)):
        if (len(t) >= 6 and t not in GENERICOS and t not in TERMOS_FRACOS
                and t not in _CAMPOS_EXTRAS and not M.e_sal(t)):
            return t
    return ""


#: Moléculas aceitas nas pré-conferências que não estão no catálogo local
#: (fora das classes carregadas). O whitelist é a única porta das extras: um
#: termo fora dele NUNCA vira `moleculas_extras`, mesmo que pareça remédio.
MOLECULAS_EXTRA_VALIDADAS = frozenset({
    "IOXAGLATO", "EZETIMIBE", "CLOBETASOL", "CROMOGLICATO", "INDOCIANINA",
    "RINGER",
})


def _extras_do_texto(n, ja, conhecidos=None) -> list:
    """Moléculas do WHITELIST citadas no texto e ainda não listadas em `ja`.

    Whitelist = carteira + nomes de PDM/descrição de item do CATMAT local +
    `MOLECULAS_EXTRA_VALIDADAS` (montado por `repositorio.lexico_moleculas`).
    Sem whitelist, sem extra: é o contrário da stoplist, que sempre ficava
    atrás de um termo novo ('PROTECAO', 'GRANULADO', 'SUBCUTANEA'...).
    Só roda em item já reconhecido como medicamento.
    """
    from .comum import SINONIMOS
    sinonimo_de = {s: t for t, variantes in SINONIMOS.items() for s in variantes}
    conhecidos = conhecidos or set()

    def valido(t):
        return (len(t) >= 5 and t[0].isalpha() and t in conhecidos
                and t not in GENERICOS and t not in TERMOS_FRACOS
                and t not in _CAMPOS_EXTRAS and not M.e_sal(t))

    extras = []

    def add(t):
        if (t and valido(t) and t not in ja and t not in extras
                and sinonimo_de.get(t) not in ja):
            extras.append(t)

    # 1. campo que declara o princípio ativo/composição
    m = re.search(r"(?:PRINCIPIO\s+ATIVO|COMPOSICAO)\s*:\s*(.+)", n)
    if m:
        trecho = re.split(r";|CONCENTRACAO|FORMA\s+FARMACEUTICA", m.group(1))[0]
        for parte in re.split(r"\+|;", trecho):
            achada = next((t for t in M.base_lista(parte) if valido(t)), None)
            add(achada)
        return extras

    # 2. segmentos: só a molécula que existe no whitelist (palavra inteira).
    for seg in re.split(r"\+|;|\.| - ", n):
        achada = next((t for t in M.base_lista(seg) if valido(t)), None)
        add(achada)
    return extras


def _termos_da_whitelist(n, conhecidos=None) -> list:
    """Termos do whitelist que aparecem como palavra inteira na descrição."""
    if not conhecidos:
        return []
    tokens = set(re.split(r"[^A-Z0-9]+", n))
    return [t for t in conhecidos if t in tokens and not M.e_sal(t)]


def _resultado(grupo, moleculas, regra, motivo, n, pdm_nome="", identificado=None,
               moleculas_extras=()) -> dict:
    mols = [m for m in dict.fromkeys(moleculas or []) if m]
    extras = [m for m in dict.fromkeys(moleculas_extras or []) if m]
    if identificado is None:
        identificado = bool(mols) or bool(extras) or bool(pdm_nome)
    return {
        "grupo": grupo,
        "moleculas": mols,
        "moleculas_extras": extras,
        "pdm_nome": str(pdm_nome or "").strip(),
        "identificado": 1 if identificado else 0,
        "regra": regra or "",
        "motivo": motivo or "",
        "acao_judicial": 1 if _JUDICIAL.search(n) else 0,
    }


def classificar_item(descricao, categoria="", classificacao_cod="", classificacao_nome="",
                     codigo_item="", pdm_codigo="", moleculas_carteira=(),
                     moleculas_pdm=(), catalogo_item=None, catalogo_pdm=None,
                     correcao=None, achados_carteira=None, pdm_nome="",
                     conhecidos=None, unidade_fornecimento="") -> dict:
    """Classifica o item do plano em medicamento / sem molécula / não
    medicamento / outros / a revisar, com a regra que decidiu (auditoria).

    `achados_carteira` é a lista (termo, molécula, início, fim) do catálogo da
    carteira; sem ela, usa `moleculas_carteira` (compatibilidade com testes).
    `pdm_nome` é o nome do PDM do catálogo (produto fora da carteira conta).
    `conhecidos` é o léxico de moléculas/PDM para validar as extras.
    """
    # a planilha do órgão às vezes troca a letra acentuada por ¥/� (FLUORESCE¥NA)
    n = norm(descricao).replace("¥", "I").replace("�", "")
    nome = norm(classificacao_nome)
    classe_cat = str((catalogo_item or {}).get("codigo_classe")
                     or (catalogo_pdm or {}).get("codigo_classe") or "").strip()
    nome_cat = str((catalogo_item or {}).get("nome_classe")
                   or (catalogo_pdm or {}).get("nome_classe") or "").strip()
    nome_pdm = str(pdm_nome or (catalogo_item or {}).get("nome_pdm")
                   or (catalogo_pdm or {}).get("nome_pdm") or "").strip()
    confirma_cat = bool(classe_cat) and _classe_confirma_medicamento(classe_cat, nome_cat)
    contexto = _contexto_farma(n, confirma_cat)
    pdm_med = nome_pdm if (not classe_cat or confirma_cat) else ""
    id_cat = 1 if (confirma_cat or pdm_med) else 0
    mols_pdm = [m for m in (moleculas_pdm or [])
                if norm(m) not in GENERICOS and not M.e_sal(norm(m))]
    # se o chamador só passou as moléculas (sem os achados), monta os achados
    if achados_carteira is None:
        achados_carteira = [(norm(m), m, -1, -1) for m in (moleculas_carteira or [])]
    mols = _mols_da_carteira(achados_carteira, n, contexto)
    extra_vazia = []
    base_pdm = _base_do_nome(nome_pdm) if pdm_med else ""
    # Whitelist é a única porta das extras (3ª pré-conferência).
    if base_pdm and base_pdm not in (conhecidos or set()):
        base_pdm = ""
    # Conflito PDM × descrição: a descrição identifica uma molécula e o PDM
    # aponta outra que NÃO aparece no texto (amostra 10: METILPREDNISOLONA ×
    # LACTULOSE). Mantém a do texto e descarta a do PDM.
    termos_texto = set(_termos_da_whitelist(n, conhecidos))
    for m in mols:
        termos_texto.update(norm(m).split())
    termos_pdm = set()
    for m in mols_pdm:
        termos_pdm.update(norm(m).split())
    if base_pdm:
        termos_pdm.add(base_pdm)
    # "COMPOSICAO: ASSOCIADA COM TIMOLOL" é o par do PDM (BRIMONIDINA), não
    # conflito: só descarta o PDM quando o texto nomeia o produto principal.
    # Descrição que começa por rótulo (COMPOSICAO/CARACTERISTICA/FORMA...) é
    # fragmento do item, não o nome do produto: aí o PDM é quem manda.
    conflito_pdm = bool(termos_pdm and termos_texto
                        and not (termos_pdm & termos_texto)
                        and not re.search(r"\bASSOCIAD[OA]\b", n)
                        and not _INICIO_DESCRITOR.search(n))
    if conflito_pdm:
        mols_pdm, base_pdm, pdm_med = [], "", ""
    if base_pdm and base_pdm not in [norm(m) for m in mols_pdm] and base_pdm not in [norm(m) for m in mols]:
        extra_vazia.append(base_pdm)

    def _med(regra, motivo):
        if conflito_pdm:
            regra = "conflito:pdm_descricao"
            motivo = "PDM do catálogo não confere com a descrição; mantida a molécula do texto"
        todos = list(dict.fromkeys(mols_pdm + mols))
        ex = extra_vazia + _extras_do_texto(n, {norm(m) for m in todos}, conhecidos)
        ident = bool(todos) or bool(ex) or id_cat
        return _resultado(
            GRUPO_MEDICAMENTO if ident else GRUPO_MEDICAMENTO_SEM_MOLECULA,
            todos, regra, motivo, n, pdm_nome=pdm_med, identificado=ident,
            moleculas_extras=ex)

    # 1. correção manual vence tudo e vale em toda reconstrução.
    if correcao:
        g = str(correcao.get("grupo") or "")
        quem = str(correcao.get("usuario") or "").strip()
        if g in (GRUPO_MEDICAMENTO, GRUPO_MEDICAMENTO_SEM_MOLECULA):
            mol = str(correcao.get("molecula") or "").strip()
            mols_manual = [mol] if mol else mols
            ident = bool(mols_manual) or id_cat
            return _resultado(
                GRUPO_MEDICAMENTO if ident else GRUPO_MEDICAMENTO_SEM_MOLECULA,
                mols_manual, "manual:medicamento",
                f"correção manual{f' ({quem})' if quem else ''}", n,
                pdm_nome=pdm_med, identificado=ident)
        if g in (GRUPO_NAO_MEDICAMENTO, GRUPO_OUTROS):
            return _resultado(g, [], f"manual:{g}",
                              f"correção manual{f' ({quem})' if quem else ''}", n)

    # 2. descrição vazia: só o PDM/código do catálogo identifica; classe do
    # órgão sozinha (6505) NÃO confirma (amostras 57/147).
    if not n.strip():
        org_cod = str(classificacao_cod or "").strip()
        if (norm(categoria).startswith(("SERVIC", "OBRA"))
                or org_cod[:1] in ("7", "9")):
            # AC 2026/2027: linha de SERVIÇO (9311) com PDM medicinal trocado
            # na fonte (ENCORAFENIBE × "consulta médica"). PDM não confirma.
            return _resultado(GRUPO_A_REVISAR, [], "sem_descricao:servico",
                              "descrição vazia e linha de serviço; PDM medicinal não confirma", n)
        if pdm_med or mols_pdm:
            return _resultado(GRUPO_MEDICAMENTO, mols_pdm, "catalogo:pdm_vazio",
                              "descrição vazia; PDM do catálogo identifica", n,
                              pdm_nome=pdm_med, identificado=1)
        return _resultado(GRUPO_A_REVISAR, [], "sem_descricao",
                          "sem descrição e sem PDM/código de catálogo", n)

    # 3. exame/serviço de verdade (sinal de exame sem sinal de remédio).
    if exame_ou_servico(descricao, categoria, unidade_fornecimento):
        return _resultado(GRUPO_NAO_MEDICAMENTO, [],
                          regra_exame(descricao, categoria, unidade_fornecimento),
                          "exame/serviço", n)

    # 3b. meio de cultura é diagnóstico/laboratório, mesmo com "SUPLEMENTO".
    m_cult = _MEIO_CULTURA.search(n)
    if m_cult:
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:meio_cultura",
                          f"meio de cultura: {m_cult.group(1)}", n)
    # 3c. "NUTRIÇÃO PARENTERAL - PROCEDIMENTOS CLÍNICOS" é serviço, não produto.
    if _PROCEDIMENTO.search(n) and not _FORMA_CLASSIF.search(n):
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:servico:PROCEDIMENTO",
                          "procedimento/serviço no texto", n)

    # 3d. reposição hidroeletrolítica/soro é medicamento; só a nutrição
    #     parenteral completa (aminoácidos/lipídios) é "outros".
    if _HIDROELETROLITICA.search(n) and not _NUTRICAO_COMPLETA.search(n):
        return _med("texto:reposicao_hidroeletrolitica",
                    "reposição hidroeletrolítica/soro")

    # 4. nutrição enteral/parenteral, suplemento e probiótico → "outros".
    #    Equipo/bomba/frasco/conector de nutrição é MATERIAL, não alimento.
    nutrientes = sum(1 for t in _NUTRIENTES if re.search(rf"\b{t}\b", n))
    if _OUTROS.search(n) or (nutrientes >= 2 and not _FORTE_CLASSIF.search(n)):
        m_equip = _EQUIPAMENTO_NUTRICAO.search(n)
        if m_equip:
            return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:material_nutricao",
                              f"equipamento de nutrição: {m_equip.group(1)}", n)
        return _resultado(GRUPO_OUTROS, [], "outros:nutricao",
                          "nutrição/suplemento/probiótico", n)

    # 5. álcool/antisséptico e saneante: não é remédio, mesmo com PDM/classe.
    #    O nome do PDM entra na checagem (106: "CLOREXIDINA" só no PDM).
    m_san = _SANEANTE.search(f"{n} {norm(pdm_med or nome_pdm)}".strip())
    if m_san:
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:saneante",
                          f"saneante/antisséptico no texto: {m_san.group(1)}", n)

    # 5b. uso veterinário não é remédio do nosso mercado.
    m_vet = _VETERINARIO.search(n)
    if m_vet:
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:veterinario",
                          f"uso veterinário: {m_vet.group(1)}", n)

    # 5c. gel odontológico de flúor: o PDM pode ser só FLUORETO DE SÓDIO e a
    # descrição não dizer "odontológico" (linha 132). Com molécula da
    # carteira, continua remédio.
    if re.search(r"\bGEL\b", n) and not mols:
        m_fl = re.search(r"\bFLUORETO\b|\bFLUOR\b", f"{n} {norm(pdm_med or nome_pdm)}")
        if m_fl:
            return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:odontologico",
                              f"gel odontológico de flúor: {m_fl.group(0)}", n)

    # 6. serviço/diagnóstico (kit, reagente, procedimento...) antes da molécula.
    m_diag = _SERVICO_DIAGNOSTICO.search(n) or _METODO.search(n)
    if m_diag and not (
            m_diag.group(1) in ("KIT", "REAGENTE")
            and _FORMA_FARMACEUTICA.search(n) and _DOSE_FARMACEUTICA.search(n)):
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:servico_diagnostico",
                          f"serviço/diagnóstico no texto: {m_diag.group(1)}", n)

    # 6b. descrição de serviço/odontologia NÃO recebe molécula de PDM/código.
    # Só a molécula que aparece no texto (mols) confirma remédio aqui.
    m_nao_cedo = _SERVICO_SEM_PRODUTO.search(n)
    if m_nao_cedo and not mols:
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:servico_sem_produto",
                          f"serviço no texto: {m_nao_cedo.group(1)}", n)

    # 7. dispositivo que cita molécula não é compra de remédio.
    if (mols or mols_pdm) and _DISPOSITIVO.search(n):
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:dispositivo",
                          "dispositivo que cita molécula", n)

    # 8. sinal forte de remédio (COMPOSICAO não conta; PRINCIPIO ATIVO + dose).
    m = _FORTE_CLASSIF.search(n)
    if m:
        return _med("texto:medicamento",
                    f"sinal de remédio no texto: {m.group(0).strip()[:40]}")
    if re.search(r"PRINCIPIO\s+ATIVO", n) and _DOSE_FARMA.search(n):
        return _med("texto:medicamento", "PRINCÍPIO ATIVO com dose")
    m_forma = _FORMA_CLASSIF.search(n)
    if m_forma and _DOSE_CLASSIF.search(n):
        return _med("texto:forma+dose", f"forma {m_forma.group(0)} com dose")

    # 9. equipamento que cita vacina/medicamento/marca da carteira.
    m_eq = _EQUIPAMENTO.search(n)
    if m_eq:
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:equipamento",
                          f"equipamento no texto: {m_eq.group(1)}", n)

    # 10. molécula da carteira na descrição (com as regras de termo).
    if mols or (mols_pdm and not classe_cat):
        return _med("carteira:molecula", "molécula da carteira na descrição")

    # 11. classe do CATÁLOGO (código do item resolvido): pode excluir.
    if classe_cat:
        if confirma_cat:
            # descrição de material/dispositivo com código de remédio é
            # conflito — nunca vira medicamento (cânula, creme dental...)
            if _CONFLITO_MATERIAL.search(n):
                return _resultado(
                    GRUPO_A_REVISAR, [], "conflito:catalogo_descricao",
                    "descrição de material/dispositivo com código de medicamento", n)
            # o código identifica o produto mesmo sem a molécula na carteira
            extra_cat = _base_do_nome(nome_pdm)
            if extra_cat and extra_cat not in (conhecidos or set()):
                extra_cat = ""
            return _resultado(
                GRUPO_MEDICAMENTO, list(dict.fromkeys(mols_pdm + mols)),
                f"catalogo:{classe_cat}",
                f"classe {classe_cat} {nome_cat}".strip(), n,
                pdm_nome=nome_pdm, identificado=1,
                moleculas_extras=([extra_cat] if extra_cat and not mols_pdm else []))
        if mols_pdm:
            # Ajuste A: classe de material não exclui quando o PDM é molécula.
            return _resultado(GRUPO_MEDICAMENTO, mols_pdm,
                              f"catalogo:material:{classe_cat}",
                              "classe de material, mas PDM é molécula da carteira", n,
                              pdm_nome="", identificado=1)
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], f"catalogo:material:{classe_cat}",
                          f"classe {classe_cat} {nome_cat}".strip(), n)

    # 12. classe informada pelo ÓRGÃO: só CONFIRMA; nunca exclui sozinha.
    org = str(classificacao_cod or "").strip()
    if org.isdigit() and len(org) <= 4 and _classe_confirma_medicamento(org, classificacao_nome):
        ident = bool(mols_pdm) or bool(pdm_med)
        return _resultado(
            GRUPO_MEDICAMENTO if ident else GRUPO_MEDICAMENTO_SEM_MOLECULA,
            mols_pdm, f"orgao:{org}",
            f"classe {org} informada pelo órgão {classificacao_nome[:60]}".strip(), n,
            pdm_nome=pdm_med, identificado=ident)

    # 13. só o nome do PDM (sem classe) já pode revelar a molécula.
    if mols_pdm or pdm_med:
        extra_pdm = _base_do_nome(nome_pdm)
        if extra_pdm and extra_pdm not in (conhecidos or set()):
            extra_pdm = ""
        ex = [extra_pdm] if extra_pdm and not mols_pdm else []
        return _resultado(GRUPO_MEDICAMENTO, mols_pdm, "catalogo:pdm",
                          "PDM do catálogo identifica a molécula", n,
                          pdm_nome=pdm_med, identificado=1, moleculas_extras=ex)

    # 14. texto sem código: material × medicamento × indeterminado.
    nome = norm(classificacao_nome)
    if _NAO_REMEDIO.search(nome):
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:classificacao",
                          f"classificação do órgão: {classificacao_nome[:60]}", n)
    m_nao = _NAO_MEDICAMENTO_TEXTO.search(f"{n} {nome}".strip())
    if m_nao:
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:nao_medicamento",
                          f"linha orçamentária/serviço no texto: {m_nao.group(1)}", n)
    if _MATERIAL.search(n):
        m = _MATERIAL.search(n)
        # EMBALAGEM/LIMPEZA é sinal FRACO: quando há forma farmacêutica + dose,
        # não exclui (GLICERINA solução retal, BENZOCAINA gel 2%, etc.). Os
        # recipientes/dispositivos (AMPOLA VIDRO, SERINGA DE INSULINA) não
        # entram em `_FORMA_FARMACEUTICA`, então continuam material.
        if (m.group(1) in ("EMBALAGEM", "LIMPEZA")
                and _FORMA_FARMACEUTICA.search(n) and _DOSE_FARMACEUTICA.search(n)):
            forma = _FORMA_FARMACEUTICA.search(n)
            return _med("texto:forma+dose:material_fraco",
                        f"forma {forma.group(0)} com dose; {m.group(1)} não exclui")
        return _resultado(GRUPO_NAO_MEDICAMENTO, [], "texto:material",
                          f"sinal de material no texto: {m.group(1)}", n)
    if _NOME_MEDICAMENTO.search(nome):
        return _resultado(GRUPO_MEDICAMENTO_SEM_MOLECULA, [], "texto:classificacao",
                          f"classificação do órgão indica medicamento: {classificacao_nome[:60]}", n)

    # 14b. dose com unidade em recipiente farmacêutico: é remédio mesmo sem
    # classe/molécula explícita (INDOCIANINA VERDE 5 MG AMPOLA).
    if _DOSE_FARMA.search(n) and re.search(r"\b(AMPOLA|FRASCO|TUBETE|SERINGA|BISNAGA)\b", n):
        return _med("texto:dose+recipiente", "dose com unidade em recipiente farmacêutico")

    # 15. sem código, sem sinal: não exclui em silêncio.
    return _resultado(GRUPO_A_REVISAR, [], "sem_codigo:sem_sinal",
                      "sem código de catálogo e sem sinal de remédio/material", n)
