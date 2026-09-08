"""
A régua da §2.5 — uma definição só (Onda 4, T4.0).

O QUE É
-------
Classifica o par (molécula do nosso vocabulário × descrição de item do PNCP)
nas faixas que a §2.5 desenhou e mediu em 31/08/2026:

    'atual'        o matcher ESTRITO de produção já casa
    'nova'         bases IGUAIS depois de remover sal/éster/formulação dos
                   DOIS lados, como sequência COMPLETA e CONTÍGUA
    'relacionada'  bases iguais, mas AMBOS os lados têm sal/formulação e
                   eles são DIFERENTES (metoprolol tartarato × succinato)
    ('componente', i, comp)   a molécula é combinação e a descrição traz a
                   base completa de UM dos componentes
    None           não casa, ou é exame (D2) sem marcador farmacêutico

POR QUE EXISTE
--------------
Esta lógica estava copiada em `scripts/medir_ganho_25.py` e, de novo, em
`scripts/medir_catmat_pdm.py`. A Onda 4 precisa dela em mais dois lugares —
o amostrador da T4.0 e, depois, o matcher de produção da T4.2. Quatro cópias
de uma régua que decide o que é achado é como se perde a comparabilidade
sem ninguém perceber.

**NÃO ALTERE A CLASSIFICAÇÃO SEM RE-MEDIR** (R4 da Onda 4). Os números
publicados da §2.5 — NOVA 8.022, RELACIONADA 505 — saíram desta régua sobre
o corpus de 147.968 itens. Mudou a régua, os números não são mais
comparáveis, e a §2.5 perde a base de decisão.

FAIXAS REJEITADAS — não implemente
----------------------------------
COMBINACAO, PARCIAL e RAIZ8 foram testadas e REJEITADAS com medição em
31/08. Elas vivem no `medir_recall_25.py` como gerador de CANDIDATOS (para
medir recall), nunca como regra de casamento. Se alguém for promovê-las,
que seja com medição nova, não "já que estamos mexendo aqui".
"""
import re

from services import molecula_norm as mn
from services.pncp_service import grupos_de_termos, bate_algum_grupo


def _marcadores_irma(texto: str) -> frozenset:
    """Marcadores de irmã presentes no texto (tokens curtos que distinguem
    produto da mesma família — ver `molecula_norm.marcador_irma`)."""
    return frozenset(t for t in mn.discriminadores_curtos(texto)
                     if mn.marcador_irma(t))


def preparar_mol(mol: str) -> dict:
    """Pré-computa o lado da MOLÉCULA (nosso vocabulário)."""
    grupos = grupos_de_termos(mol)
    norm = mn.norm(mol)
    if norm in mn.GENERICOS:
        # Termo genérico (LITIO, SODIO...): é medicamento de verdade, mas a
        # palavra solta casaria meio mundo. Exige a FORMA SALINA COMPLETA, e
        # por isso nunca produz 'nova'/'relacionada' — só 'atual'.
        forma = mn.GENERICOS[norm]
        g = grupos_de_termos(forma)
        return {"raw": mol, "grupos": [g[0]] if g else [],
                "base": mn.base_lista(forma), "sal": None, "form": None,
                "e_comb": False, "componentes": [], "generico": True,
                "disc": mn.discriminadores_curtos(forma),
                "irma": _marcadores_irma(forma)}
    comps = [c for c in re.split(r"[;+]+", norm) if c.strip()]
    return {"raw": mol, "grupos": grupos, "base": mn.base_lista(norm),
            "sal": mn.sal_de(norm), "form": mn.form_de(norm),
            "e_comb": len(comps) > 1,
            "componentes": [mn.base_lista(c) for c in comps
                            if mn.base_lista(c)],
            "generico": False,
            "disc": mn.discriminadores_curtos(norm),
            "irma": _marcadores_irma(norm)}


def preparar_desc(chave: str, desc: str) -> dict:
    """Pré-computa o lado da DESCRIÇÃO (item do PNCP)."""
    d = mn.norm(desc)
    return {"chave": chave, "orig": desc, "norm": d, "base": mn.base_lista(d),
            "sal": mn.sal_de(d), "form": mn.form_de(d),
            "farm": mn.marcador_farmaceutico(d),
            "diag": mn.marcador_diagnostico(d),
            "disc": mn.discriminadores_curtos(d)}


def _disc_impede(m_disc: frozenset, d_disc: frozenset,
                 m_irma: frozenset = frozenset()) -> bool:
    """Discriminador curto impede o casamento? (T4.1 + T4.2)

    A régua joga fora tokens < MIN_TOKEN. Quando a base colapsa IGUAL
    (FATOR IX DE COAGULACAO × FATOR VIII DE COAGULACAO → ambos 'COAGULACAO'),
    o que separa os produtos é exatamente o token curto que foi descartado
    ('IX' × 'VIII').

    T4.1 (regra existente): se AMBOS os lados têm discriminadores e eles
    DIFEREM, são produtos distintos — não casa. Se um lado não tem
    (descrição sem o discriminador), a base domina: casa.

    T4.2 (08/09/2026, esta onda): a regra da T4.1 NÃO BASTA — ela é relativa
    ao NOSSO vocabulário e o risco é relativo ao MERCADO. Se carregamos
    FATOR VIII e não FATOR IX, não há colisão para detectar, e a descrição
    da irmã que não vendemos casaria como se fosse a nossa. Por isso, quando
    a molécula tem MARCADOR DE IRMÃ (numeral romano IX/VIII, sufixo
    alfanumérico 2A/2B, prefixo grego ALFA/BETA, sigla de vacina BCG/HPV,
    letra isolada — ver `molecula_norm.marcador_irma`), o casamento passa a
    EXIGIR que o marcador apareça na descrição — haja ou não colisão no
    vocabulário. A descrição genérica ("FATOR DE COAGULACAO") deixa de casar
    com FATOR VIII: pode ser a IX. O falso negativo resultante (edital
    genérico que era VIII de verdade) é medido na Fase C — o risco de
    anunciar a irmã errada é maior que o de perder o genérico.
    """
    if m_irma:
        # A molécula carrega marcador de irmã: ele TEM que estar na
        # descrição. Sem isso, qualquer descrição da família casaria.
        if not (m_irma <= d_disc):
            return True
    if not m_disc:
        return False                     # molécula não tem discriminador
    if not d_disc:
        return False                     # descrição não tem — base domina
    return not (m_disc <= d_disc)        # molécula exige algo que falta


def classificar(m: dict, d: dict):
    """'atual' | 'nova' | 'relacionada' | ('componente', i, comp) | None."""
    # T4.2: a guarda de irmã vale no matcher INTEIRO, inclusive no estrito —
    # FATOR VIII não pode casar (nem por substring) com edital de FATOR IX ou
    # com descrição genérica da família. O marcador de irmã da molécula tem de
    # aparecer como PALAVRA na descrição (token), não como substring solta
    # ("C" de PROTEINA C não pode casar com o C dentro de qualquer palavra).
    if m["irma"]:
        palavras = set(re.split(r"[^A-Z0-9]+", d["norm"]))
        if not (m["irma"] <= palavras):
            return None
    if bate_algum_grupo(d["norm"], m["grupos"]):
        # Casa pelo estrito. O desempate D2 v3: exame exclui, o resto mantém.
        if d["diag"] and not d["farm"]:
            return None
        return "atual"
    if not (d["farm"] or not d["diag"]):
        return None                     # diagnóstico e sem marcador farmacêutico
    if m["generico"]:
        return None                     # só a forma completa casa (já testada)
    if m["base"] and mn.contiguo(m["base"], d["base"]):
        # T4.1/T4.2: bases colapsaram iguais — o discriminador curto decide.
        # `m["irma"]` (T4.2) exige o marcador de irmã da molécula na
        # descrição, haja ou não colisão no vocabulário.
        if _disc_impede(m["disc"], d["disc"], m["irma"]):
            return None
        if (m["sal"] and d["sal"] and m["sal"] != d["sal"]) or \
           (m["form"] and d["form"] and m["form"] != d["form"]):
            return "relacionada"
        return "nova"
    if m["e_comb"]:
        for i, comp in enumerate(m["componentes"]):
            if comp and mn.contiguo(comp, d["base"]):
                return ("componente", i, comp)
    return None


def chaves_de_prefiltro(m: dict) -> set:
    """Primeiros tokens de base que a molécula PRECISA ver na descrição.

    Base de um índice EXATO — não é heurística. `classificar` só devolve
    'nova', 'relacionada' ou 'componente' quando `mn.contiguo(seq, base)` é
    verdadeiro para `m["base"]` ou para algum componente; e contiguidade
    EXIGE que o primeiro token da sequência apareça na base da descrição.
    Logo, descrição que não contenha nenhuma destas chaves não pode produzir
    nenhuma dessas três faixas.

    **O que o prefiltro NÃO preserva:** a faixa 'atual'. Ela vem do matcher
    estrito, que casa por SUBSTRING (`CIPROFLOXACINO` dentro de
    `CIPROFLOXACINOA`) e portanto não é indexável por token. Quem usar o
    prefiltro pode contar 'nova'/'relacionada'/'componente' com exatidão,
    mas NÃO pode reportar o total de 'atual'. Devolve conjunto vazio para
    molécula que não pode gerar nenhuma das três faixas (genérico, ou base
    e componentes vazios).
    """
    if m["generico"]:
        return set()
    chaves = set()
    if m["base"]:
        chaves.add(m["base"][0])
    if m["e_comb"]:
        for comp in m["componentes"]:
            if comp:
                chaves.add(comp[0])
    return chaves
