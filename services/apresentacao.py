"""
Leitura da apresentação farmacêutica a partir de uma descrição livre.

Por que isto existe
-------------------
Um edital de MESALAZINA na SES-PB teve quatro itens e três vencedores
diferentes. Dois deles têm a MESMA dose:

    MESALAZINA, 500 MG, USO RETAL              → CM HOSPITALAR
    MESALAZINA 500mg POR LIBERAÇÃO PROLONGADA  → JASMED

Ou seja, comparar só o princípio ativo mistura fornecedores, e comparar só a
dose ainda mistura. O que separa é o par **dose + forma farmacêutica**, mais o
modificador de liberação prolongada.

O mesmo produto é escrito de dois jeitos bem diferentes nos dois lados:

    nosso : MESACOL 250MG C 15 SUP          (marca, dose, embalagem, forma)
    PNCP  : MESALAZINA, 250 MG, USO RETAL   (princípio ativo, dose, via)

Este módulo reduz os dois a uma chave comparável: (dose_mg, forma, prolongada).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

# ── Formas farmacêuticas ─────────────────────────────────────────────────────
# Ordem importa: a primeira que casar vence. ENEMA vem antes de SUPOSITORIO
# porque "1G ENEMA" também é de uso retal, e cair em supositório seria errado.
#
# Os padrões usam (?<![A-Z]) em vez de \b porque as nossas descrições grudam
# número e forma ("50COMP 500MG"), onde \b não existiria.
FORMAS: tuple[tuple[str, str], ...] = (
    ("ENEMA",       r"(?<![A-Z])ENEMAS?(?![A-Z])"),
    ("SUPOSITORIO", r"(?<![A-Z])(SUPOSITORIOS?|SUP)(?![A-Z])|USO\s+RETAL|(?<![A-Z])RETAL(?![A-Z])"),
    ("SACHE",       r"(?<![A-Z])(SACHES?|SACH|GRANULADO)(?![A-Z])"),
    # Adesivo antes de cápsula: "PATCH ... 30ADE" tem que virar adesivo, e não
    # cair em nenhuma das outras formas por acidente.
    ("ADESIVO",     r"(?<![A-Z])(ADESIVOS?|ADES|ADE|PATCH|TRANSDERMICO)(?![A-Z])"),
    ("CAPSULA",     r"(?<![A-Z])(CAPSULAS?|CAPS?|CPS)(?![A-Z])"),
    ("COMPRIMIDO",  r"(?<![A-Z])(COMPRIMIDOS?|COMPR?|CPR?|DRAGEAS?)(?![A-Z])|(?<![A-Z])REV(?![A-Z])"),
    ("INJETAVEL",   r"(?<![A-Z])(INJETAVEL|INJ|AMPOLAS?|AMP|SERINGAS?|SER|FA|FRASCO[- ]AMPOLA)(?![A-Z])"),
    ("SOLUCAO",     r"(?<![A-Z])(SOLUCAO|SOL|SUSPENSAO|SUSP|XAROPE|XPE|GOTAS?)(?![A-Z])"),
    ("TOPICO",      r"(?<![A-Z])(POMADA|POM|CREME|CREM|GEL)(?![A-Z])"),
)

#: Marcadores de liberação modificada. MMX é a tecnologia do Mesacol MMX;
#: LP/XR/ER aparecem em marcas importadas.
PROLONGADA = r"(LIB(ERACAO)?\.?\s*(PROLONG\w*|PROL\w*))|(?<![A-Z])(MMX|XR|ER|LP)(?![A-Z])"

#: Insulina com protamina (NPH, misturas 50/50 e 25/75) não é a insulina
#: simples: a apresentação diverge mesmo quando nenhum dos lados declara dose
#: em MG (a dose de insulina é em UI, que `extrair_dose_mg` não compara).
PROTAMINA = r"(?<![A-Z])PROTAMINA(?![A-Z])"

#: A unidade de fornecimento do plano diz a forma quando a descrição não diz
#: (3ª pré-conferência: TESTOSTERONA em AMPOLA × gel tópico do contrato).
FORMA_POR_UNIDADE = {
    "AMPOLA": "INJETAVEL",
    "FRASCO_AMPOLA": "INJETAVEL",
    "SERINGA": "INJETAVEL",
    "BISNAGA": "TOPICO",
    "SACHE": "TOPICO",
    "GEL": "TOPICO",
    # COMPR/CAPS na unidade de fornecimento definem a forma (5ª pré-
    # conferência, linha 45: "CONCENTRAÇÃO: 50" em COMPR × comprimido 50 mg).
    "COMPRIMIDO": "COMPRIMIDO",
    "CAPSULA": "CAPSULA",
}

#: Ésteres típicos de injetável (testosterona, estradiol). Dois ou mais na
#: mesma descrição já caracterizam a forma injetável, mesmo sem dose em MG.
ESTERES_INJETAVEIS = re.compile(
    r"(?<![A-Z])(PROPIONATO|ISOCAPROATO|DECANOATO|FEMPROPIONATO|ENANTATO|"
    r"CIPIONATO|UNDECILATO|UNDECANOATO)(?![A-Z])")

#: Unidades de massa aceitas, com o fator para miligramas.
_UNIDADES = {"MCG": 0.001, "MG": 1.0, "G": 1000.0, "GR": 1000.0}


def _limpar(texto) -> str:
    """Maiúsculas, sem acento, com o 'x' de embalagem virando separador.

    'PENTASA SACHE 1Gx30 UNIDADES' vira '... 1G X 30 ...', senão o 'G' de 1G
    ficaria colado no 'x' e a dose não seria reconhecida.
    """
    if texto is None:
        return ""
    return _limpar_str(str(texto))


@lru_cache(maxsize=50000)
def _limpar_str(texto: str) -> str:
    """Memoizado (17/11/2026): numa carga dos selos do PNCP a mesma descrição
    era limpa ~65 mil vezes (cada extrator chama `_limpar` de novo), ~2 s
    dos 7-9 s da rota /api/pncp/flags — medido com cProfile numa cópia do banco."""
    s = unicodedata.normalize("NFKD", texto)
    s = "".join(c for c in s if not unicodedata.combining(c)).upper()
    s = re.sub(r"(?<=[0-9A-Z])X(?=[0-9])", " X ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class Apresentacao:
    """Dose em mg, forma farmacêutica, liberação, protamina, concentração e volume.

    `dose_mg` é a dose TOTAL declarada. `concentracao_mg_ml` é a concentração
    quando o texto diz `X MG/ML` ou `CONCENTRAÇÃO: X` (injetável sem unidade
    de massa); `volume_ml` é o volume do frasco/seringa. A comparação usa a
    concentração quando um dos lados só a declara (4ª pré-conferência).
    """

    dose_mg: float | None
    forma: str
    prolongada: bool
    texto: str = ""
    protamina: bool = False
    concentracao_mg_ml: float | None = None
    volume_ml: float | None = None

    @property
    def chave(self) -> str:
        """Identidade comparável entre a nossa descrição e o item do PNCP."""
        dose = f"{self.dose_mg:g}" if self.dose_mg else "?"
        conc = f"{self.concentracao_mg_ml:g}" if self.concentracao_mg_ml else "?"
        return (f"{dose}|{conc}|{self.forma or '?'}|{'LP' if self.prolongada else '-'}"
                f"|{'PROT' if self.protamina else '-'}")

    @property
    def completa(self) -> bool:
        """Só uma apresentação com dose E forma permite afirmar um casamento."""
        return self.dose_mg is not None and bool(self.forma)

    def descrever(self) -> str:
        partes = []
        if self.dose_mg:
            partes.append(f"{self.dose_mg:g} mg")
        if self.concentracao_mg_ml:
            partes.append(f"{self.concentracao_mg_ml:g} mg/mL")
        if self.volume_ml:
            partes.append(f"{self.volume_ml:g} mL")
        if self.forma:
            partes.append(self.forma.lower())
        if self.prolongada:
            partes.append("liberação prolongada")
        if self.protamina:
            partes.append("com protamina")
        return ", ".join(partes) or "não identificada"


def extrair_dose_mg(texto) -> float | None:
    """Dose em miligramas.

    Quando há mais de um número com unidade ('PENTASA 50COMP 500MG'), vence o
    MAIOR: a embalagem costuma ser o número pequeno e a dose o grande. Volumes
    em ML são ignorados de propósito — '1G ENEMA, 100ML' tem dose 1000 mg.
    """
    s = _limpar(texto)
    if not s:
        return None

    doses: list[float] = []
    for numero, unidade in re.findall(r"(\d+(?:[.,]\d+)?)\s*(MCG|MG|GR|G)(?![A-Z])", s):
        # '1.000MG' é mil, não um. Ponto separa milhar quando seguido de 3 dígitos.
        limpo = re.sub(r"\.(?=\d{3}\b)", "", numero).replace(",", ".")
        try:
            doses.append(float(limpo) * _UNIDADES[unidade])
        except (ValueError, KeyError):
            continue
    if doses:
        return max(doses)
    # O plano do órgão publica "CONCENTRAÇÃO: 80" sem unidade. Para comparar
    # a apresentação (80 x 40), o número da concentração vale como dose.
    m = re.search(r"CONCENTRACAO\s*:?\s*(\d+(?:[.,]\d+)?)", s)
    if m:
        limpo = re.sub(r"\.(?=\d{3}\b)", "", m.group(1)).replace(",", ".")
        try:
            return float(limpo)
        except ValueError:
            return None
    return None


def _num(texto) -> float | None:
    limpo = re.sub(r"\.(?=\d{3}\b)", "", texto).replace(",", ".")
    try:
        return float(limpo)
    except (TypeError, ValueError):
        return None


def extrair_concentracao_mg_ml(texto, forma: str = "") -> float | None:
    """Concentração em mg/mL declarada no texto.

    Vale `X MG/ML` explícito e `CONCENTRAÇÃO: X` sem unidade de massa quando a
    forma é **líquida injetável** (solução/suspensão/emulsão). Em pó liófilo,
    o número solto é a dose TOTAL do frasco (HERZUMA 150 MG, por exemplo), não
    concentração; `CONCENTRAÇÃO: 40MG` também é dose total.
    """
    s = _limpar(texto)
    if not s:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*MG\s*/\s*ML", s)
    if m:
        return _num(m.group(1))
    m = re.search(r"CONCENTRACAO\s*:?\s*(\d+(?:[.,]\d+)?)"
                  r"(?!\s*(?:MG|MCG|GR|G|%)\b)", s)
    if m and forma == "INJETAVEL" and not re.search(r"LIOFIL", s) \
            and re.search(r"SOLUCAO|SUSPENSAO|EMULSAO", s):
        return _num(m.group(1))
    return None


def extrair_volume_ml(texto) -> float | None:
    """Volume do frasco/seringa em mL ('4 ML', 'FRASCO COM 10ML', '5 L')."""
    s = _limpar(texto)
    if not s:
        return None
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(ML|L)(?![A-Z0-9])", s):
        ini = m.start(1)
        # 'MG/ML' não tem número antes do ML; '40MG/4ML' tem (o 4 é volume).
        if s[max(0, ini - 1):ini] == "/" or s[max(0, ini - 2):ini] == " /":
            continue
        valor = _num(m.group(1))
        if valor is None:
            continue
        return valor * (1000.0 if m.group(2) == "L" else 1.0)
    return None


def doses_distintas(texto) -> int:
    """Quantas doses DIFERENTES o texto declara.

    Serve para decidir se dá para confiar no `objeto` de uma contratação como
    descrição do produto. O objeto é o texto do edital inteiro: quando ele diz
    "Abemaciclibe 200 mg comprimido revestido - ATA 98/2025" é o produto; quando
    lista 150 mg e 200 mg, não dá para saber qual item é qual, e
    `extrair_dose_mg` devolveria só a maior — casando a linha errada.
    """
    s = _limpar(texto)
    if not s:
        return 0
    doses = set()
    for numero, unidade in re.findall(r"(\d+(?:[.,]\d+)?)\s*(MCG|MG|GR|G)(?![A-Z])", s):
        limpo = re.sub(r"\.(?=\d{3}\b)", "", numero).replace(",", ".")
        try:
            doses.add(float(limpo) * _UNIDADES[unidade])
        except (ValueError, KeyError):
            continue
    return len(doses)


def analisar_inequivoco(texto) -> Apresentacao:
    """Como `analisar`, mas só quando o texto declara UMA dose.

    Com duas ou mais, devolve uma apresentação vazia — preferimos não afirmar
    nada a afirmar a apresentação errada. É a mesma disciplina de `casar`.
    """
    if doses_distintas(texto) != 1:
        return Apresentacao(None, "", False, str(texto or ""))
    return analisar(texto)


def extrair_forma(texto) -> str:
    """Forma farmacêutica, ou '' quando não reconhecida."""
    s = _limpar(texto)
    for nome, padrao in FORMAS:
        if re.search(padrao, s):
            return nome
    return ""


def e_prolongada(texto) -> bool:
    return bool(re.search(PROLONGADA, _limpar(texto)))


def e_protamina(texto) -> bool:
    """A descrição é mistura com protamina (NPH, 50/50, 25/75)?"""
    return bool(re.search(PROTAMINA, _limpar(texto)))


def forma_da_unidade(unidade) -> str:
    """Forma farmacêutica inferida da unidade de fornecimento ('AMPOLA'...)."""
    return FORMA_POR_UNIDADE.get(str(unidade or "").strip().upper(), "")


def e_injetavel_por_esteres(texto) -> bool:
    """Dois ou mais ésteres de injetável na mesma descrição."""
    return len(set(ESTERES_INJETAVEIS.findall(_limpar(texto)))) >= 2


@lru_cache(maxsize=20000)
def _analisar_cached(texto: str, unidade: str = "") -> Apresentacao:
    forma = extrair_forma(texto)
    if not forma:
        forma = forma_da_unidade(unidade)
    if not forma and e_injetavel_por_esteres(texto):
        forma = "INJETAVEL"
    return Apresentacao(
        dose_mg=extrair_dose_mg(texto),
        forma=forma,
        prolongada=e_prolongada(texto),
        texto=texto.strip(),
        protamina=e_protamina(texto),
        concentracao_mg_ml=extrair_concentracao_mg_ml(texto, forma),
        volume_ml=extrair_volume_ml(texto),
    )


def analisar(texto, unidade="") -> Apresentacao:
    """Lê uma descrição livre (nossa ou do PNCP) como uma apresentação.

    `unidade` é a unidade de fornecimento já normalizada ('AMPOLA',
    'FRASCO_AMPOLA', 'BISNAGA'...): quando a descrição não diz a forma, ela
    decide. Memoizado: numa carga de flags, 92% das 18 mil descrições são
    repetidas (só 1.451 distintas), e cada análise custa três varreduras de
    regex.
    """
    return _analisar_cached(str(texto or ""), str(unidade or ""))


NIVEL_EXATO = "exato"
NIVEL_INFERIDO = "inferido"


def nivel_compatibilidade(a: Apresentacao, b: Apresentacao) -> str | None:
    """Quão seguro é dizer que as duas descrições são o mesmo produto.

    'exato'     dose, forma e liberação batem.
    'inferido'  dose e liberação batem, mas um dos lados não declarou a forma.
                Acontece muito no PNCP, que escreve só "MESALAZINA, 800 MG"
                para o comprimido. Sozinho isso não basta — quem decide é
                `casar`, que só aceita quando o candidato é único.
    None        incompatíveis, ou sem dose para comparar.
    """
    if a.dose_mg is None or b.dose_mg is None:
        return None
    if a.dose_mg != b.dose_mg or a.prolongada != b.prolongada:
        return None
    if a.forma and b.forma:
        return NIVEL_EXATO if a.forma == b.forma else None
    return NIVEL_INFERIDO


def compatíveis(a: Apresentacao, b: Apresentacao) -> bool:
    """Compatibilidade estrita — dose, forma e liberação, todos presentes."""
    return nivel_compatibilidade(a, b) == NIVEL_EXATO


compativeis = compatíveis   # alias sem acento


def casar(nossa: Apresentacao, candidatos: list) -> tuple[int | None, str | None]:
    """Escolhe, entre os itens do PNCP, aquele que é a nossa apresentação.

    Recebe `candidatos` como lista de Apresentacao e devolve (índice, nível).

    A regra que evita erro: um casamento apenas inferido (forma ausente de um
    dos lados) só é aceito quando existe **um único** candidato naquela dose.
    Havendo dois produtos de 500 mg em formas diferentes, preferimos não
    afirmar nada — é exatamente o caso que motivou tudo isto.
    """
    exatos = [(i, c) for i, c in enumerate(candidatos)
              if nivel_compatibilidade(nossa, c) == NIVEL_EXATO]
    if exatos:
        return exatos[0][0], NIVEL_EXATO

    inferidos = [(i, c) for i, c in enumerate(candidatos)
                 if nivel_compatibilidade(nossa, c) == NIVEL_INFERIDO]
    if len(inferidos) == 1:
        return inferidos[0][0], NIVEL_INFERIDO

    return None, None
