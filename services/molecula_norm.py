"""
Normalização de nome de MOLÉCULA — o critério canônico da §2.5.

POR QUE ESTE MÓDULO EXISTE (Onda 3, 02/09/2026)
-----------------------------------------------
Até aqui o critério da §2.5 vivia DUPLICADO em `scripts/medicoes/medir_ganho_25.py` e
`scripts/medicoes/medir_recall_25.py`. A R4 da Onda 3 exige que a medição do CATMAT
reutilize exatamente o mesmo critério: se a Onda 3 escrevesse uma normalização
nova, os números dela deixariam de ser comparáveis com os 8.022 NOVA / 505
RELACIONADA da §2.5, e a medição perderia o sentido — que é justamente
comparar com o estado anterior.

Com três cópias da mesma lista de radicais de sal, a próxima onda que editar
UMA delas quebra a comparabilidade sem que nada avise. Este módulo é a
definição única. Os três scripts importam daqui.

REGRA DE MANUTENÇÃO: alterar qualquer constante aqui INVALIDA a comparação com
as medições anteriores. Se precisar mudar, re-meça a linha de base no mesmo
commit e escreva o novo número no `docs/PNCP_MELHORIAS_BUSCA.md`.

DUAS DEFINIÇÕES DE "DIAGNÓSTICO" QUE PARECEM UMA SÓ
---------------------------------------------------
`medir_recall_25.py` e `medir_ganho_25.py` tratam exame/diagnóstico de formas
DIFERENTES, e a duplicação escondia isso. Aqui elas ficam lado a lado, com
nome distinto, porque a diferença é deliberada:

  · `DIAG_CORPUS` / `e_diagnostico_corpus` (recall) — lista curta, comparação
    por `ident` (substring sem pontuação). Serve para EXCLUIR a descrição do
    corpus antes de gerar candidato: ali o objetivo é medir recall de
    MEDICAMENTO, e exame não deve nem entrar.
  · `DIAG_MARCADOR` / `marcador_diagnostico` (ganho) — lista longa (inclui
    ANTIHBS, ANTIDENGUE, GASOMETRIA...), comparação com FRONTEIRA de palavra.
    Serve de DESEMPATE (D2 v3): exame só exclui quando não há marcador
    farmacêutico junto.

A de fronteira é mais estrita de propósito: no caminho do ganho, um falso
positivo do filtro apagaria um achado real.

DIVERGÊNCIA CONHECIDA COM `pncp_service._norm`
----------------------------------------------
`services/pncp_service.py::_norm` faz `.strip()` e devolve "" para
"nan"/"none"/"nat". O `norm` daqui não faz nenhum dos dois — e é o que
produziu os números da §2.5. Mantido como está de propósito; NÃO unificar sem
re-medir.
"""
import re
import unicodedata

# ── Sal, éster, contraíon e formulação ───────────────────────────────────────

#: RADICAIS de sal/éster/contraíon (D1) — removidos dos DOIS lados da
#: comparação. Cobrir por RADICAL (e não por palavra exata) pega as variações
#: de gênero/número: SODIC cobre SÓDICA/SÓDICO/SÓDIO; POTASS cobre
#: POTÁSSIO/POTÁSSICO; ACETAT cobre ACETATO/ACETATOS.
#:
#: É esta lista que torna o casamento INSENSÍVEL À ORDEM do sal, e é por isso
#: que ela é obrigatória na Onda 3: o `nomePdm` do CATMAT escreve o sal DEPOIS
#: do nome (`DOXAZOSINA MESILATO`, `METFORMINA CLORIDRATO`) e o nosso
#: vocabulário escreve ANTES (`MESILATO DE DOXAZOSINA`). Removido o sal dos
#: dois lados, sobra `DOXAZOSINA` de um lado e `DOXAZOSINA` do outro.
SAL_RADICAIS = [
    "ACETAT", "CLORIDRAT", "SUCCINAT", "FUMARAT", "MALEAT", "CITRAT",
    "FOSFAT", "SULFAT", "MESILAT", "BESILAT", "TARTRAT", "BROMIDRAT",
    "SODIC", "SODIO", "POTASS", "CALCIC", "CALCIO", "MAGNESIC",
    "MAGNESIO", "HIDRATAD", "MONOIDRAT", "DIIDRAT",
    # ÂNIONS que faltavam (BASE-VIRA-O-SAL, 09/09/2026). A lista cobria os
    # ânions ácidos (CLORIDRAT/SULFAT/ACETAT...) mas não os ânions de sais
    # neutros: "BROMETO DE ROCURÔNIO" e "ROCURONIO BROMETO" (a ordem que o
    # PNCP usa) não colapsavam — o ânion BROMETO sobrevivia e virava a base.
    # Sem isto, a base de "CARBONATO DE LITIO" era ['CARBONATO'] (o catião
    # LITIO cai no MIN_TOKEN, CALCIO é removido como catião) e lítio casava
    # com cálcio. Remover o ânion dos DOIS lados deixa o princípio.
    "BROMET", "CARBONAT", "CLORET",
    # Sais/contraíons que apareceram como "molécula" nas amostras de 28/10/2026
    # (SUNITINIBE MALATO, IOXAGLATO DE MEGLUMINA, RINGER LACTATO,
    # DABIGATRANA ETEXILATO).
    "MALAT", "MEGLUMIN", "LACTAT", "ETEXILAT", "TARTARAT",
    # 2ª pré-conferência (28/10/2026): PROPIONATO/DIPROPIONATO são ésteres,
    # DISSODICO/SIDICA são o contraíon e COLESTIRAMINA é a resina em
    # "DICLOFENACO DE COLESTIRAMINA".
    "PROPIONAT", "DIPROPIONAT", "DISSODIC", "SIDIC", "COLESTIRAMIN",
    "XINAFOAT", "BENZATIN",
    # 3ª pré-conferência (28/10/2026): o sal aparecia em `moleculas`/extras.
    "HEMIFUMARAT", "LEVOMALAT", "TOSILAT", "MONONITRAT", "DINITRAT",
    "DIASPARTAT",
]

#: CLASSES que nunca podem ser a BASE sozinhas (BASE-VIRA-O-SAL, 09/09/2026).
#: Diferente dos ânions (removidos como sal), uma classe é o PRÓPRIO domínio
#: do fármaco: "IMUNOGLOBULINA G" tem base ['IMUNOGLOBULINA'] porque G é
#: unidade — a classe sozinha casaria com IMUNOGLOBULINA A/M/ANTI-RHO. Quando
#: a base final da molécula for composta SÓ destas (e sem marcador de irmã),
#: a entrada não produz 'nova'/'relacionada' — cai em sem casamento, como os
#: genéricos (LITIO/SODIO). Lista explícita e extensível, nunca heurística.
CLASSES_BASE = frozenset({"IMUNOGLOBULINA", "VACINA", "ALBUMINA"})

#: Radicais de FORMULAÇÃO — não são sal, mas distinguem produtos da mesma
#: base (anfotericina desoxicolato x lipossomal). Contam para RELACIONADA
#: quando diferentes nos dois lados.
FORMULACAO_RADICAIS = ["DESOXICOLAT", "LIPOSSOMAL"]

#: Tokens menores que isto não entram na comparação — evita que "AGUA",
#: "VIRUS", "INSULINA" gerem casamento por palavra curta comum.
MIN_TOKEN = 6

#: Raiz comum mínima para o casamento por raiz do RELAXADO (ZOLEDRONATO x
#: ZOLEDRONICO). Usado só na medição de recall.
RAIZ = 8


def norm(s) -> str:
    """Maiúsculas, sem acento. (Sem `.strip()` e sem guarda de 'nan' — ver
    a divergência documentada no cabeçalho.)"""
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


def ident(s) -> str:
    """Só letras e dígitos, maiúsculo e sem acento."""
    return re.sub(r"[^A-Z0-9]", "", norm(s))


def e_sal(token: str) -> bool:
    """O token é palavra de sal/éster/contraíon (por radical)?"""
    return any(token.startswith(r) for r in SAL_RADICAIS)


def e_formulacao(token: str) -> bool:
    """O token é palavra de formulação (por radical)?"""
    return any(token.startswith(r) for r in FORMULACAO_RADICAIS)


def tokens_lista(texto: str, minlen: int = MIN_TOKEN) -> list:
    """Tokens >= minlen, EM ORDEM e com repetição (usado pelo ganho)."""
    return [t for t in re.split(r"[^A-Z0-9]+", texto) if len(t) >= minlen]


def tokens_set(texto: str, minlen: int = MIN_TOKEN) -> set:
    """Tokens >= minlen como CONJUNTO (usado pelo recall)."""
    return {t for t in re.split(r"[^A-Z0-9]+", texto) if len(t) >= minlen}


def remover_sal(texto: str) -> str:
    """Remove palavras de sal/éster, deixando o resto intacto (recall).

    Atenção: aqui NÃO há filtro de tamanho — tokens curtos ("DE", "P") são
    preservados. É diferente de `base_lista`, que só considera tokens >=
    MIN_TOKEN. Os dois comportamentos são os originais dos scripts.
    """
    return " ".join(t for t in re.split(r"[^A-Z0-9]+", texto)
                    if t and not e_sal(t))


#: Nomes que SÃO, eles mesmos, um radical de sal dentro de outra molécula, mas
#: também são medicamento sozinhos. A COLESTIRAMINA é a resina de
#: "DICLOFENACO DE COLESTIRAMINA" (a molécula ali é o DICLOFENACO) e é um
#: hipolipemiante quando aparece sozinha. Lista FECHADA: só vale para nome de
#: um único token; "DICLOFENACO DE COLESTIRAMINA" continua virando DICLOFENACO.
MOLECULAS_SAL = frozenset({"COLESTIRAMINA"})


def base_lista(texto: str) -> list:
    """Tokens sem sal/éster/formulação, EM ORDEM — a 'base' da molécula.

    Nome de um token só que é, ele mesmo, uma molécula da lista fechada
    `MOLECULAS_SAL` (COLESTIRAMINA) não é apagado: a resina vira sal apenas
    quando acompanha outra base ("DICLOFENACO DE COLESTIRAMINA").
    """
    base = [t for t in tokens_lista(texto)
            if not e_sal(t) and not e_formulacao(t)]
    if base:
        return base
    toks = tokens_lista(texto)
    if len(toks) == 1 and toks[0] in MOLECULAS_SAL:
        return toks
    return []


def sal_de(texto: str):
    """Primeiro radical de sal presente no texto, ou None."""
    for t in tokens_lista(texto):
        for r in SAL_RADICAIS:
            if t.startswith(r):
                return r
    return None


def form_de(texto: str):
    """Primeiro radical de formulação presente no texto, ou None."""
    for t in tokens_lista(texto):
        for r in FORMULACAO_RADICAIS:
            if t.startswith(r):
                return r
    return None


def contiguo(seq: list, alvo: list) -> bool:
    """`seq` aparece como subsequência CONTÍGUA (na ordem) em `alvo`.

    Não é subconjunto, não é prefixo, não é interseção: é a sequência
    completa, em ordem, encostada. LEVOTIROXINA = LEVOTIROXINA ✓;
    ROCURONIO != UMECLIDINIO ✗.
    """
    if not seq:
        return False
    n = len(seq)
    return any(alvo[i:i + n] == seq for i in range(len(alvo) - n + 1))


# ── O que a régua DESCARTA (limitação medida em 03/09/2026) ──────────────

#: Palavras curtas sem valor discriminante: preposições, artigos, conectivos.
STOPWORDS_CURTAS = frozenset({
    "DE", "DA", "DO", "DAS", "DOS", "E", "COM", "P", "PARA", "EM", "A", "O",
    "AS", "OS", "NA", "NO", "POR", "SEM", "SOB", "FN", "OU", "AO", "N",
})

#: Unidades de dose — ruído de apresentação, não identidade de produto.
UNIDADES = frozenset({"MG", "MCG", "G", "ML", "UI", "IU", "KG", "MM", "CM",
                      "L", "%"})


def discriminadores_curtos(texto: str) -> frozenset:
    """Tokens que o MIN_TOKEN joga fora mas que AINDA distinguem produto.

    A régua da §2.5 descarta todo token com menos de `MIN_TOKEN` (6)
    caracteres. A intenção era boa — sem isso, "AGUA", "VIRUS" e "MEDICAMENTO"
    casariam meio mundo. Mas ninguém tinha medido o que a regra DESTRÓI junto:

        FATOR IX DE COAGULACAO  ·  FATOR VIII DE COAGULACAO  ·  FATOR XIII ...
        ALFA-AGALSIDASE         ·  BETA-AGALSIDASE
        ALFAINTERFERONA 2A      ·  ALFAINTERFERONA 2B       ·  ALFAINTERFERONA B
        VACINA BCG              ·  HPV - VACINA             ·  VAQTA - VACINA
        SULFADIAZINA            ·  SULFADIAZINA DE PRATA
        ... MAIOR DE 1 ANO      ·  ... MENOR DE 1 ANO

    Depois de remover o sal e os tokens curtos, cada linha dessas colapsa
    numa base ÚNICA. São produtos diferentes, de preços diferentes — dois
    fatores de coagulação distintos, três vacinas sem parentesco, um
    antibiótico oral e um curativo de prata. Para a régua, são o mesmo.

    Medido sobre o vocabulário curado (1.307 entradas pós-D3) em 03/09/2026:
    **30 bases, 72 entradas, 5,5% do vocabulário** ficam indistinguíveis.
    Cerca de metade é confusão real de produto; o resto é o mesmo princípio
    ativo escrito de duas formas (`AMOXICILINA` × `AMOXICILINA TRI-HIDRATADA`).

    Esta função devolve os tokens curtos que SOBRAM depois de tirar
    preposição, unidade, dose numérica e sal — isto é, os que de fato
    carregam a distinção. Serve para MEDIR a exposição, não para mudar a
    régua: alterar o casamento aqui tornaria os números incomparáveis com a
    §2.5 (R4). Quem for implementar a §2.5 em produção precisa desta lista
    na mão — ver `scripts/medicoes/auditar_min_token.py`.
    """
    fora = set()
    for t in re.split(r"[^A-Z0-9]+", norm(texto)):
        if not t or len(t) >= MIN_TOKEN or e_sal(t):
            continue
        if t in STOPWORDS_CURTAS or t in UNIDADES or t.isdigit():
            continue
        fora.add(t)
    return frozenset(fora)


#: Prefixos gregos que distinguem irmãs biológicas (ALFA- × BETA-AGALSIDASE,
#: ALFAINTERFERONA × BETAINTERFERONA). Classe, não caso — GAMA/DELTA entram
#: pela mesma razão se um dia o vocabulário as carregar.
PREFIXOS_GREGOS = frozenset({"ALFA", "BETA", "GAMA", "DELTA"})

#: Numeral romano — FATOR IX × VIII × XIII, IMUNOGLOBULINA ANTI-RHO (D) usa
#: letra isolada; MENINGOCOCICA ACWY é sigla (tratada abaixo).
_RE_ROMANO = re.compile(r"^[IVXLCDM]{1,4}$")

#: Sufixo alfanumérico com dígito — ALFAINTERFERONA 2A × 2B, BETAINTERFERONA
#: 1A × 1B (dose numérica pura já é excluída antes por `discriminadores_curtos`;
#: aqui só entra o MISTO letra+dígito, que é marca de variante biológica).
_RE_ALFANUM = re.compile(r"^[A-Z0-9]{2,5}$")

#: Letra isolada que distingue irmã — IMUNOGLOBULINA ANTI-RHO (D) × G,
#: MENINGOCOCICA C × ACWY, PROTEINA C. Só letras ÚNICAS, e nunca vogal
#: isolada (A é artigo/stopword) — é a diferença entre "C" (marcador) e
#: "A"/"E" (ruído). O `discriminadores_curtos` já removeu stopwords.
_RE_LETRA = re.compile(r"^[BCDFGHJKLMNPQRSTVWXZ]$")

#: Siglas curtas de vacina/família — VACINA BCG, HPV, VAQTA. Lista FECHADA
#: por classe (vacina) e pequena; NÃO é heurística de "qualquer sigla" —
#: aquilo marcaria PRATA/TRI/ACIDO como irmã e quebraria o recall.
SIGLAS_VACINA = frozenset({"BCG", "HPV", "VAQTA", "DTP", "VIP", "VOP", "SCR",
                           "ACWY", "HBV", "HAV"})

#: Prefixos de QUANTIDADE (di- = 2, tri- = 3) que aparecem colados por hífen
#: a um radical de sal/hidratação: DI-HIDRATADA, TRI-HIDRATADA. Não são
#: marcador de irmã — "DI" sozinho (D e I são símbolos romanos) era pego
#: pelo `_RE_ROMANO` e bloqueava AZITROMICINA DI-HIDRATADA × "AZITROMICINA
#: 500 MG" (falso negativo medido no R4: 55 pares legítimos removidos).
PREFIXOS_QUANTIDADE = frozenset({"DI", "TRI", "TETRA", "MONO", "HEMI",
                                 "SESQUI"})


def marcador_irma(token: str) -> bool:
    """O token curto é MARCADOR DE IRMÃ — distingue produtos da mesma família?

    O MIN_TOKEN (6) descarta tokens curtos; quando a base colapsa igual
    (FATOR IX × FATOR VIII → ambos 'COAGULACAO'), o que separa os produtos é
    exatamente o token descartado. A regra da T4.1 (`_disc_impede`) só bloqueia
    quando os DOIS lados têm discriminadores DIFERENTES — mas o risco é
    relativo ao MERCADO, não ao nosso vocabulário: se carregamos FATOR VIII e
    não FATOR IX, não há colisão para detectar, e a descrição de FATOR IX
    casaria como se fosse a nossa irmã.

    Esta função reconhece a CLASSE do marcador (não o caso): numeral romano
    (IX/VIII/XIII), sufixo alfanumérico com dígito (2A/2B/1A), prefixo grego
    (ALFA/BETA), letra isolada consoante (C de PROTEINA C, D de ANTI-RHO(D),
    G de IMUNOGLOBULINA G) e sigla de vacina de lista fechada (BCG/HPV).

    A lista é DELIBERADAMENTE restrita: palavras curtas comuns (ACIDO, TRI,
    PRATA, SODIO, ORAL) NÃO são marcador de irmã — marcá-las faria a molécula
    exigir uma palavra que a descrição legítima pode não repetir, e o recall
    da §2.5 cairia (R4: os números publicados saíram da régua SEM esta
    exigência). Quando a molécula tem um marcador destes, o casamento passa a
    EXIGIR que ele apareça na descrição — mesmo que a descrição não traga
    discriminador nenhum.

    Medido (03/09/2026): 40 das 114 entradas com discriminador curto
    desprotegido são marcador de irmã com base genérica — hemoderivados,
    interferonas, imunoglobulinas e vacinas, a faixa de maior valor da
    carteira. Um falso positivo aí anuncia a irmã errada.
    """
    if not token or len(token) >= MIN_TOKEN:
        return False
    if token in STOPWORDS_CURTAS or token in UNIDADES or token.isdigit():
        return False
    if token in PREFIXOS_QUANTIDADE:
        # DI/TRI de DI-HIDRATADA/TRI-HIDRATADA não é irmã (ver const.).
        return False
    if _RE_ROMANO.match(token):
        return True
    if _RE_ALFANUM.match(token) and any(c.isdigit() for c in token) \
            and any(c.isalpha() for c in token):
        return True
    if token in PREFIXOS_GREGOS:
        return True
    if _RE_LETRA.match(token):
        return True
    if token in SIGLAS_VACINA:
        return True
    return False


# ── Vocabulário: exclusões e termos genéricos ────────────────────────────────

#: Exclusão do vocabulário (decisão 31/08/2026, D3) — lista, nunca DELETE.
#: Espelha `pncp_service.VOCABULARIO_EXCLUIDOS`; a cópia existe porque os
#: scripts de medição rodam contra CÓPIA do banco e não devem depender da
#: leitura de `app_meta`.
EXCLUIR_VOCAB = [
    "MEDICAMENTO 1", "MEDICAMENTO 2", "MEDICAMENTO 3", "MEDICAMENTO 4",
    "MEDICAMENTO 5", "MEDICAMENTO 6", "MEDICAMENTO 7", "NC",
    "AGULHA PARA CANETA APLICADORA DE INSULINA",
    "CANETA PARA APLICACAO DE INSULINA", "GEL LUBRIFICANTE",
    "LANCETAS PARA PUNCAO DIGITAL", "PRESERVATIVO EXTERNO",
    "PRESERVATIVO INTERNO",
    "SERINGAS COM AGULHA ACOPLADA PARA APLICACAO DE INSULINA",
    "TIRAS REAGENTES DE MEDIDA DE GLICEMIA CAPILAR",
    # Limpeza de 09/09/2026 — espelho de pncp_service.VOCABULARIO_EXCLUIDOS.
    "NAN",
    "CLOBAZAM 20 MG",
    "GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE MOMELOTINIBE",
    "PEGCETACOPLANA 54 MG/ML - 1080 MG",
    "METFORMINA, CLORI DE",
    "MICONAZOL, NIT DE",
    "CLOR DE PAROXETINA",
    "PINAVÉRIO, BROM DE",
    "RASAGILINA, MESIL DE",
    "VONOPRAZANA, FUM DE",
    "NALOXONA, CLORI DE + OXICODONA",
    "FORMOTEROL, FUM DE + BUDESONID",
    "ANLODIPINO, BESIL DE + OLMESAR",
    "DICLORIDRATO DE MOMELOTINIBE M",
    "IRINOTECANO TRII, CLORIDRATO D",
]

#: Termos genéricos: são MEDICAMENTOS de verdade, não lixo. O problema é a
#: palavra solta. Para casar, exigem a FORMA SALINA COMPLETA na descrição.
GENERICOS = {
    "LITIO": "CARBONATO DE LITIO",
    "MAGNESIO": "SULFATO DE MAGNESIO",
    "POTASSIO": "CLORETO DE POTASSIO",
    "CALCIO": "GLUCONATO DE CALCIO",
    "ZINCO": "SULFATO DE ZINCO",
    "SODIO": "CLORETO DE SODIO",
    "BICARBONATO": "BICARBONATO DE SODIO",
}


def eh_excluido(pa: str) -> bool:
    """A entrada do vocabulário está na lista de exclusão (D3)?"""
    i = ident(pa)
    if re.fullmatch(r"MEDICAMENTO\d", i):
        return True
    return any(ident(x) == i for x in EXCLUIR_VOCAB)


# ── Sinal positivo (D2 v3): farmacêutico x diagnóstico ───────────────────────

#: Dose COM unidade.
DOSE = r"\d+(?:[.,]\d+)?\s*(?:MG|MCG|G|ML|UI|IU|%)"
#: Dose SEM unidade, precedida de DOSAGEM:/CONCENTRACAO: (ex.: "dosagem: 10").
DOSE_NUA = r"(?:DOSAGEM|CONCENTRACAO)\s*[:]\s*\d+(?:[.,]\d+)?"

#: Forma farmacêutica (ampliada com o que a medição de 31/08 mostrou faltando).
FORMAS = ["COMPRIMIDO", "CAPSULA", "AMPOLA", "FRASCO-AMPOLA", "FRASCO",
          "POMADA", "XAROPE", "SPRAY", "SOLUCAO INJETAVEL", "INJETAVEL",
          "SOLUCAO P/ INFUSAO", "SOL INJ", "PO LIOFILIZADO", "LIOFILIZADO",
          "SUSPENSAO", "EMULSAO", "COLIRIO", "SERINGA PREENCHIDA", "BOLSA",
          "GOTAS", "SACHE", "CREME", "GEL", "DRAGEA", "SUPOSITORIO",
          "CANETA", "ADESIVO", "ENXAGUATORIO", "LOCAO"]

#: DESEMPATE do ganho — fronteira de palavra. Ver cabeçalho.
DIAG_MARCADOR = ["DOSAGEM DE", "PESQUISA DE ANTICORPOS", "PESQUISA DE ANTIGENO",
                 "DETERMINACAO DE", "REAGENTE PARA DIAGNOSTICO", "EXAME",
                 "SOROLOGIA", "ANALISE DE", "AVALIACAO DE", "TAXA DE",
                 "TEMPO DE", "REAGENTE", "ANTIHBS", "ANTIHBE", "ANTIHBC",
                 "ANTIDENGUE", "ANTIRUBEOLA", "ANTITOXOPLASMA", "ANTICMV",
                 "ANTIHCV", "ANTIHIV", "ANTIHTLV", "ANTICORPOS",
                 "ANTIBIOGRAMA", "GASOMETRIA"]

#: EXCLUSÃO do corpus no recall — por `ident`, lista curta. Ver cabeçalho.
DIAG_CORPUS = ["DOSAGEM DE", "PESQUISA DE ANTICORPOS", "DETERMINACAO DE",
               "REAGENTE PARA DIAGNOSTICO", "EXAME", "ANTI-", "SOROLOGIA",
               "ANALISE DE", "AVALIACAO DE", "TAXA DE", "TEMPO DE",
               "REAGENTE"]


def marcador_farmaceutico(desc_n: str) -> bool:
    """A descrição tem dose com unidade ou forma farmacêutica?"""
    if re.search(DOSE, desc_n) or re.search(DOSE_NUA, desc_n):
        return True
    i = ident(desc_n)
    return any(ident(f) in i for f in FORMAS)


def marcador_diagnostico(desc_n: str) -> bool:
    """Marcador de exame, com FRONTEIRA de palavra (desempate do ganho)."""
    return any(re.search(r"(?<![A-Z0-9])" + re.escape(d) + r"(?![A-Z0-9])",
                         desc_n) for d in DIAG_MARCADOR)


def e_diagnostico_corpus(texto_norm: str) -> bool:
    """A descrição parece exame (D2), por `ident` — exclusão do corpus."""
    i = ident(texto_norm)
    return any(ident(t) in i for t in DIAG_CORPUS)
