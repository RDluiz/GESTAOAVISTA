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

#: Unidades de massa aceitas, com o fator para miligramas.
_UNIDADES = {"MCG": 0.001, "MG": 1.0, "G": 1000.0, "GR": 1000.0}


def _limpar(texto) -> str:
    """Maiúsculas, sem acento, com o 'x' de embalagem virando separador.

    'PENTASA SACHE 1Gx30 UNIDADES' vira '... 1G X 30 ...', senão o 'G' de 1G
    ficaria colado no 'x' e a dose não seria reconhecida.
    """
    if texto is None:
        return ""
    s = unicodedata.normalize("NFKD", str(texto))
    s = "".join(c for c in s if not unicodedata.combining(c)).upper()
    s = re.sub(r"(?<=[0-9A-Z])X(?=[0-9])", " X ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class Apresentacao:
    """Dose em mg, forma farmacêutica e se é de liberação prolongada."""

    dose_mg: float | None
    forma: str
    prolongada: bool
    texto: str = ""

    @property
    def chave(self) -> str:
        """Identidade comparável entre a nossa descrição e o item do PNCP."""
        dose = f"{self.dose_mg:g}" if self.dose_mg else "?"
        return f"{dose}|{self.forma or '?'}|{'LP' if self.prolongada else '-'}"

    @property
    def completa(self) -> bool:
        """Só uma apresentação com dose E forma permite afirmar um casamento."""
        return self.dose_mg is not None and bool(self.forma)

    def descrever(self) -> str:
        partes = []
        if self.dose_mg:
            partes.append(f"{self.dose_mg:g} mg")
        if self.forma:
            partes.append(self.forma.lower())
        if self.prolongada:
            partes.append("liberação prolongada")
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
    return max(doses) if doses else None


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


@lru_cache(maxsize=20000)
def _analisar_cached(texto: str) -> Apresentacao:
    return Apresentacao(
        dose_mg=extrair_dose_mg(texto),
        forma=extrair_forma(texto),
        prolongada=e_prolongada(texto),
        texto=texto.strip(),
    )


def analisar(texto) -> Apresentacao:
    """Lê uma descrição livre (nossa ou do PNCP) como uma apresentação.

    Memoizado: numa carga de flags, 92% das 18 mil descrições são repetidas
    (só 1.451 distintas), e cada análise custa três varreduras de regex.
    """
    return _analisar_cached(str(texto or ""))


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
