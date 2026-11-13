"""Cruzamento do Plano de Compras (PCA) com os nossos contratos.

O que este módulo responde, por item do PCA:

- temos contrato vigente com aquele órgão/estado para a molécula?
- o contrato vence antes da data em que o órgão pretende comprar?
- o saldo do contrato cobre a quantidade planejada?
- qual contrato, modalidade, vigência, saldo, preço e laboratório?
- o órgão planejou molécula em que temos contrato? (lista inversa de risco)

Regras medidas em 28/10/2026 contra o `dados.db` real:

MOLÉCULA — nome inteiro, não termo solto. O catálogo da aba (`dp_compras.moleculas`)
tem falsos positivos em descrições de vacina/biológico ("SUPERFICIE", "EXTERNA",
"HUMANO", "MEMBRANA", "PLASMA"). Aqui a molécula é o nome canônico de
`produtos_prioritarios`/`contratos.principio_ativo`, comparado por
`services.molecula_norm.base_lista` + `contiguo`: a sequência inteira da base
precisa aparecer na descrição, e marcadores de irmã (FATOR VIII, IMUNOGLOBULINA G,
ALFAINTERFERONA 2A) precisam estar presentes. Isso reduziu o PCA 2026 de 4.665
itens "com molécula" para 2.540 com molécula da carteira.

ÓRGÃO — nunca por nome. Só entra:
  - CNPJ do contrato igual ao CNPJ publicador do PCA (`orgao`);
  - vínculo `cnpj` aprovado em `orgao_vinculos` (`orgao_vinculado`);
  - vínculo `uasg` aprovado cujo `ancora_cnpj` é o publicador (`estado`).
    Nesse último o PCA não traz o código da unidade, então a unidade do plano
    NÃO é confirmada: fica `coberto_estado`, fora da contagem de cobertura plena.

APRESENTAÇÃO — dose/forma de `services.apresentacao`. Dose ou forma diferentes
mandam para "apresentação divergente" (oportunidade). Dose ausente de um dos
lados não é divergência: fica "não identificada" e o item continua coberto com
aviso.

SALDO — limitação medida: `contratos.unidade_tratamento` é ÁREA TERAPÊUTICA
(HOSPITALAR, ONCOLOGIA, ENDOCRINOLOGIA), não unidade de medida; a tabela de
contratos não tem coluna de unidade. O `saldo` é a quantidade do item como
vendido, muitas vezes a embalagem ("C 30 COMP", "5 AMP", "7 ENV"). Por isso
`saldo_insuficiente` só é afirmado quando a unidade é comprovável nos dois lados
e a descrição do contrato não traz embalagem > 1; nos demais casos mostramos
saldo e quantidade com `saldo_conferido=0`. Zero saldo é zero em qualquer
unidade e vira `saldo_insuficiente` mesmo sem unidade.

As tabelas `dp_pca_cobertura` e `dp_pca_sem_plano` são PRÉ-AGREGADAS: a tela lê
só elas, com índice. A reconstrução é transacional e roda depois da coleta do
PCA ou da importação de contratos; o `build_em` e a impressão digital das duas
fontes ficam em `dp_pca_cobertura_meta`.
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
import json
import re
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import date, datetime

from . import repositorio
from .classificacao import exame_ou_servico
from ..razao_social import tirar_razao_social
from .comum import GENERICOS, norm, raiz, so_digitos
from .. import apresentacao as A
from .. import molecula_norm as M
from .. import orgao_vinculos
from . import pca as _pca

# ── status ──────────────────────────────────────────────────────────────

STATUS_COBERTO = "coberto"
STATUS_COBERTO_ESTADO = "coberto_estado"
STATUS_COBERTO_APRESENTACAO = "coberto_apresentacao_diferente"
#: Um lado declara a forma, o outro não: não é cobertura pura (linha 47).
STATUS_APRESENTACAO_NAO_CONFERIDA = "apresentacao_nao_conferida"
#: Contrato sem unidade comparável com o plano: não é "coberto".
STATUS_SALDO_NAO_CONFERIDO = "saldo_nao_conferido"
STATUS_SALDO = "saldo_insuficiente"
STATUS_VENCE = "vence_antes"
#: Contrato que já estava encerrado antes do início do ano do plano: é
#: histórico, não "vence antes" (amostras 29–32, 34, 35 de 28/10/2026).
STATUS_ENCERRADO = "contrato_encerrado"
STATUS_SEM = "sem_contrato"
STATUS_TODOS = (STATUS_COBERTO, STATUS_COBERTO_ESTADO, STATUS_COBERTO_APRESENTACAO,
                STATUS_APRESENTACAO_NAO_CONFERIDA, STATUS_SALDO_NAO_CONFERIDO,
                STATUS_SALDO, STATUS_VENCE, STATUS_ENCERRADO, STATUS_SEM)

#: Status que consomem o saldo do contrato (ordem da data desejada), mesmo
#: quando o resultado final é uma ressalva. `vence_antes`, `contrato_encerrado`
#: e `sem_contrato` não consomem.
STATUS_USAM_CONTRATO = (STATUS_COBERTO, STATUS_COBERTO_ESTADO,
                        STATUS_COBERTO_APRESENTACAO, STATUS_APRESENTACAO_NAO_CONFERIDA,
                        STATUS_SALDO_NAO_CONFERIDO)

#: Status do card "Com contrato nosso" e do filtro de mesmo nome (decisão do
#: Luiz de 29/10/2026): as variantes de cobertura contam juntas, desde que o
#: contrato esteja vigente na data desejada e haja saldo disponível > 0.
#: `saldo_insuficiente`, `vence_antes` e `contrato_encerrado` ficam FORA —
#: têm card próprio. O filtro usa exatamente este conjunto.
COM_CONTRATO = (STATUS_COBERTO, STATUS_COBERTO_APRESENTACAO, STATUS_COBERTO_ESTADO,
                STATUS_APRESENTACAO_NAO_CONFERIDA, STATUS_SALDO_NAO_CONFERIDO)

#: Status da lista inversa (contrato sem plano). Só o primeiro é risco.
RISCO_SEM_PLANO = "sem_plano_completo"
RISCO_AGREGADO = "plano_agregado"
RISCO_NAO_COLETADO = "plano_nao_coletado"
RISCO_INCOMPLETO = "plano_incompleto"
#: Fonte parcial (CE no PNCP): plano que NÃO prova ausência. Visível, mas
#: nunca entra no card de risco.
RISCO_PARCIAL = "plano_parcial_fonte"
#: Compra reativa (bloqueio judicial, dispensa, aditivo): fora do planejamento,
#: visível, mas fora do card de risco.
RISCO_FORA = "fora_planejamento_judicial_dispensa"
RISCO_STATUS = (RISCO_SEM_PLANO, RISCO_AGREGADO, RISCO_NAO_COLETADO,
                RISCO_INCOMPLETO, RISCO_PARCIAL, RISCO_FORA)

#: Órgãos cujo PCA no PNCP é fonte PARCIAL. O CE é o caso medido em
#: 29/10/2026: PNCP 2027/SESA 1.884 itens contra 5.903 linhas do painel
#: oficial; 12 das 15 moléculas do risco estão planejadas no painel. A
#: configuração fica em `pca.ORGAOS` (`fonte_parcial`), com a evidência no
#: docstring da entrada. Até o item G trazer a fonte principal, o plano do CE
#: nunca gera `sem_plano_completo`.
_FONTES_PARCIAIS = {
    o["cnpj"]: o.get("fonte_parcial_motivo", "")
    for o in _pca.ORGAOS if o.get("fonte_parcial")
}

#: Contratos de TESTE que não entram nos cruzamentos (decisão do Luiz,
#: 29/10/2026): "TESTE TRIANGULAR" — Ministério 00.394.544/0008-51,
#: dispensa eletrônica 05/01/2026, PENTASA e HYQVIA, 2 unidades. A linha
#: CONTINUA na tabela `contratos`; só é ignorada na leitura do cruzamento.
_CONTRATOS_IGNORADOS = frozenset({"TESTE TRIANGULAR"})


# ── normalização e chaves ───────────────────────────────────────────────

def _componentes(nome) -> list[str]:
    """'VALSARTANA;SACUBITRIL' -> duas moléculas. Não quebra na palavra E."""
    return [p.strip() for p in re.split(r"[;+/]", str(nome or "")) if p.strip()]


def _lab(s) -> str:
    return norm(s).replace("�", "").strip()


def _texto(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("�", "")).strip()


def _marcadores(componente: str) -> frozenset[str]:
    """Tokens curtos que distinguem irmãs e precisam aparecer na descrição.

    `molecula_norm.marcador_irma` cobre VIII/IX/2A/ALFA/BCG/C. G de
    imunoglobulina e A/D/E/K de vitamina são unidades para aquela função e
    ficariam de fora; entram pela regra específica da família.
    """
    toks = [t for t in re.split(r"[^A-Z0-9]+", M.norm(componente)) if t]
    out = {t for t in toks if M.marcador_irma(t)}
    if "IMUNOGLOBULINA" in toks:
        out |= {t for t in toks if t in {"G", "A", "M", "D", "E"}}
    if "VITAMINA" in toks:
        out |= {t for t in toks if t in {"A", "D", "E", "K"}}
    return frozenset(out)


#: Hidratos que o `M.e_sal` não reconhece como sal: 'MEROPENEM TRI-HIDRATADO'
#: é o mesmo display canônico de 'MEROPENEM' (5ª pré-conferência, linha 4).
_HIDRATO = re.compile(r"^(?:TRI|DI|MONO)?-?HIDRATAD[OA]$")


def _display_sem_sal(nome_norm: str) -> str:
    """Display canônico, sem o sal: 'SUCCINATO SODICO DE HIDROCORTISONA' ->
    'HIDROCORTISONA' (4ª pré-conferência, cobertura 6). Nome sem sal fica."""
    palavras = [w for w in re.split(r"\s+", nome_norm) if w]
    restante = [w for w in palavras if not M.e_sal(w) and not _HIDRATO.match(w)]
    while restante and restante[0] in ("DE", "DA", "DO", "DAS", "DOS"):
        restante.pop(0)
    while restante and restante[-1] in ("DE", "DA", "DO", "DAS", "DOS"):
        restante.pop()
    return " ".join(restante) or nome_norm


def _universo(conn):
    """(chave -> display/marcadores/labs, índice pelo primeiro token).

    Fontes: cadastro de produtos prioritários e princípio ativo dos nossos
    contratos. A chave é `base_lista` (sem sal) e o display é a grafia mais
    curta da mesma chave, também sem sal ('METFORMINA' em vez de 'CLORIDRATO
    DE METFORMINA'; 'HIDROCORTISONA' em vez de 'SUCCINATO SODICO DE ...').
    """
    fontes: list[tuple[str, str]] = []
    for mol, pa, lab in conn.execute(
            "SELECT COALESCE(molecula,''), COALESCE(principio_ativo,''), COALESCE(laboratorio,'') "
            "FROM produtos_prioritarios"):
        for nome in (mol, pa):
            if nome.strip():
                # 09/11/2026: laboratório colado no princípio ativo (produto 598)
                fontes.append((tirar_razao_social(nome, lab), lab))
    for pa, lab in conn.execute(
            "SELECT DISTINCT principio_ativo, COALESCE(laboratorio,'') FROM contratos "
            "WHERE COALESCE(principio_ativo,'')<>''"):
        fontes.append((pa, lab))

    bruto: dict[tuple, dict] = {}
    for nome, lab in fontes:
        for parte in _componentes(nome):
            p = norm(parte)
            chave = tuple(M.base_lista(p))
            if not chave:
                continue
            # termo genérico sozinho (TA, SUPERFICIE...) não é molécula
            if all(t in GENERICOS for t in chave):
                continue
            d = bruto.setdefault(chave, {"display": Counter(), "marcadores": set(), "labs": set()})
            d["display"][_display_sem_sal(p)] += 1
            d["marcadores"] |= _marcadores(p)
            if _lab(lab):
                d["labs"].add(_lab(lab))

    universo = {}
    for chave, d in bruto.items():
        display = sorted(d["display"].items(), key=lambda kv: (len(kv[0]), -kv[1], kv[0]))[0][0]
        universo[chave] = {"display": display, "marcadores": frozenset(d["marcadores"]),
                           "labs": frozenset(d["labs"])}
    indice = defaultdict(list)
    for chave, d in universo.items():
        indice[chave[0]].append((chave, d))
    return universo, indice


def _mols_no_texto(descricao, indice) -> dict[tuple, str]:
    """Chaves de molécula cujo nome canônico INTEIRO aparece na descrição."""
    n = M.norm(descricao)
    toks = M.tokens_lista(n)
    if not toks:
        return {}
    todos = {t for t in re.split(r"[^A-Z0-9]+", n) if t}
    achados: dict[tuple, str] = {}
    for t in toks:
        for chave, d in indice.get(t, ()):
            if chave in achados:
                continue
            if not M.contiguo(list(chave), toks):
                continue
            if d["marcadores"] and not d["marcadores"].issubset(todos):
                continue
            achados[chave] = d["display"]
    return achados


# ── modalidade ──────────────────────────────────────────────────────────

def modalidade_grupo(valor) -> str:
    """Agrupa a modalidade mesmo com o texto corrompido da planilha
    ('PREG�O ELETR�NICO', 'DISPENSA DE LICITA��O')."""
    n = norm(valor)
    if "PREG" in n and "ELETR" in n:
        return "PREGÃO ELETRÔNICO"
    if "PREG" in n and "PRESEN" in n:
        return "PREGÃO PRESENCIAL"
    if "PREG" in n:
        return "PREGÃO"
    if "DISPENSA" in n and "ELETR" in n:
        return "DISPENSA ELETRÔNICA"
    if "DISPENSA" in n:
        return "DISPENSA DE LICITAÇÃO"
    if "ADES" in n:
        return "ADESÃO A ATA"
    if "INEXIG" in n:
        return "INEXIGIBILIDADE"
    if "BLOQUEIO" in n:
        return "BLOQUEIO JUDICIAL"
    if "ADITIVO" in n:
        return "ADITIVO"
    if "CONVITE" in n:
        return "CONVITE"
    if "CONCORR" in n:
        return "CONCORRÊNCIA PÚBLICA"
    if "TOMADA" in n:
        return "TOMADA DE PREÇOS"
    if "EMERGENC" in n:
        return "EMERGENCIAL"
    return _texto(valor).upper() or "OUTRA"


#: Prefixos das modalidades PLANEJÁVEIS: pregão, adesão a ata e ata. Bloqueio
#: judicial, dispensa, aditivo, inexigibilidade etc. são compras reativas e
#: não entram no card de risco (7ª conferência, 29/10/2026).
MODALIDADES_PLANEJAVEIS = ("PREG", "ADES", "ATA")


def modalidade_planejavel(row) -> bool:
    """A modalidade do contrato admite cobrança de plano (pregão/ata/adesão)."""
    return str(row.get("modalidade_grupo") or "").upper().startswith(MODALIDADES_PLANEJAVEIS)


def _status_risco_contrato(status, motivo, row) -> tuple[str, str]:
    """Status do contrato na lista inversa.

    A fonte parcial vence tudo (CE): é `plano_parcial_fonte`, nunca risco.
    Fora dela, compra reativa (judicial/dispensa/aditivo...) é
    `fora_planejamento_judicial_dispensa`; só pregão/ata/adesão pode ser risco.
    """
    if status == RISCO_PARCIAL:
        return RISCO_PARCIAL, "fonte_parcial"
    if not modalidade_planejavel(row):
        return RISCO_FORA, "fora_planejamento:judicial/dispensa"
    return (status or RISCO_SEM_PLANO), (motivo if status else "molecula_ausente")


# ── unidade de medida ───────────────────────────────────────────────────

#: Ordem importa: FRASCO-AMPOLA antes de FRASCO/AMPOLA, COMPRIMIDO antes de COMP.
_UNIDADES = (
    ("FRASCO-AMPOLA", "FRASCO_AMPOLA"), ("FRASCO/AMPOLA", "FRASCO_AMPOLA"),
    ("FRASCO AMPOLA", "FRASCO_AMPOLA"), ("FR-AM", "FRASCO_AMPOLA"), ("FRAM", "FRASCO_AMPOLA"),
    ("COMPRIMIDO", "COMPRIMIDO"), ("COMPRIMIDOS", "COMPRIMIDO"), ("COMPR", "COMPRIMIDO"),
    ("COMP", "COMPRIMIDO"),
    ("CAPSULA", "CAPSULA"), ("CAPSULAS", "CAPSULA"), ("CAPS", "CAPSULA"), ("CAP", "CAPSULA"),
    ("FRASCO", "FRASCO"), ("FRASCOS", "FRASCO"), ("FR", "FRASCO"),
    ("AMPOLA", "AMPOLA"), ("AMPOLAS", "AMPOLA"), ("AMP", "AMPOLA"), ("AM", "AMPOLA"),
    ("SERINGA", "SERINGA"), ("SERINGAS", "SERINGA"), ("SER", "SERINGA"),
    ("ADESIVO", "ADESIVO"), ("ADESIVOS", "ADESIVO"), ("ADE", "ADESIVO"),
    ("ENVELOPE", "ENVELOPE"), ("ENVELOPES", "ENVELOPE"), ("ENV", "ENVELOPE"),
    ("SACHE", "SACHE"), ("SACHES", "SACHE"),
    ("BISNAGA", "BISNAGA"), ("BIS", "BISNAGA"),
    ("BOLSA", "BOLSA"), ("BOL", "BOLSA"),
    ("CANETA", "CANETA"), ("REFIL", "REFIL"),
    ("UNIDADE", "UNIDADE"), ("UNIDADES", "UNIDADE"), ("UNID", "UNIDADE"), ("UN", "UNIDADE"),
    ("PECA", "PECA"), ("PECAS", "PECA"), ("PEÇA", "PECA"), ("PEÇAS", "PECA"),
    ("CAIXA", "CAIXA"), ("CAIXAS", "CAIXA"), ("CX", "CAIXA"),
    ("PACOTE", "PACOTE"), ("PACOTES", "PACOTE"), ("PCT", "PACOTE"),
    ("KIT", "KIT"), ("FA", "FRASCO_AMPOLA"),
)

#: Unidades equivalentes para a conta de saldo (contagem), mesmo com
#: apresentações/pack diferentes. Cápsula x comprimido, peça x adesivo e
#: peça x caneta x refil são contáveis (a "peça" do plano é a caneta/refil da
#: insulina no contrato); frasco/ampola/FA são o mesmo recipiente.
_EQUIV_UNIDADES = {
    "CAPSULA": {"CAPSULA", "COMPRIMIDO"},
    "COMPRIMIDO": {"CAPSULA", "COMPRIMIDO"},
    "PECA": {"PECA", "ADESIVO", "CANETA", "REFIL"},
    "ADESIVO": {"PECA", "ADESIVO", "CANETA", "REFIL"},
    "CANETA": {"PECA", "ADESIVO", "CANETA", "REFIL"},
    "REFIL": {"PECA", "ADESIVO", "CANETA", "REFIL"},
    "FRASCO": {"FRASCO", "AMPOLA", "FRASCO_AMPOLA"},
    "AMPOLA": {"FRASCO", "AMPOLA", "FRASCO_AMPOLA"},
    "FRASCO_AMPOLA": {"FRASCO", "AMPOLA", "FRASCO_AMPOLA"},
}
#: Item de DISPOSITIVO que cita uma molécula (stent farmacológico, balão
#: revestido com paclitaxel, cateter). Medido no plano do Ministério da Saúde
#: 2026: dois itens de PACLITAXEL eram stent/balão, não medicamento. O item
#: continua no PCA; só não entra no cruzamento de compra de remédio.
_DISPOSITIVO = re.compile(
    r"\b(CATETER|CATETERES|STENT|STENTS|BAL.O|BAL.OES|FIO GUIA|PR.TESE|PR.TESES|"
    r"SONDA|SONDAS|DRENO|DRENOS|C.NULA|C.NULAS|EQUIPO|ESCALPE|INTRODUTOR|INTRODUTORES|"
    r"LUVA|LUVAS|PRESERVATIVO|FILTRO DISTAL|MARCAS RADIOPACAS|AUTO EXPANS.VEL|"
    r"POLIPROPILENO|COLETA DE SANGUE|TAMPA DE VEDA|MOTOR DE BANCADA|BOMBA PERIST)\b")

#: Exame/serviço que cita hormônio, antígeno ou reagente e não é remédio.
# `exame_ou_servico` vem de `.classificacao` (regra única: sinal de exame
# sem sinal de remédio; `DOSAGEM:` é remédio, `DOSAGEM DE` é exame).

_UNIDADE_RE = re.compile(
    # dígito antes da unidade é permitido: '60CAPS', '7ENV', '5AMP'.
    r"(?<![A-Z])(" + "|".join(re.escape(u) for u, _ in _UNIDADES) + r")(?![A-Z0-9])")
_UNIDADE_MAPA = dict(_UNIDADES)
#: '4SERX0,5ML' (4 seringas) e 'SERINGA PRONTA/PREENCHIDA': o `_UNIDADE_RE`
#: não pega SER seguido de X; este padrão só vale para seringa.
_SER_RE = re.compile(
    r"(?<![A-Z])(SER|SERINGA|SERINGAS)\s*(?:X|PRONTA|PREENCHIDA)?(?![A-Z])")

#: A planilha do PCA chega com o acento perdido virado U+FFFD ('Cápsula' ->
#: 'C�psula'). Depois de `norm` o buraco fica no meio da palavra; estes
#: consertos são os casos medidos na base real.
_CONSERTA = (("C�PSULA", "CAPSULA"), ("PE�A", "PECA"), ("PE�AS", "PECAS"))


def _conserta_norm(s) -> str:
    t = norm(s)
    for de, para in _CONSERTA:
        t = t.replace(de, para)
    return t


def unidade_pca(valor) -> str:
    """'1.00000000 - Unidade' -> UNIDADE; 'FR-AM' -> FRASCO_AMPOLA."""
    n = _conserta_norm(valor)
    n = re.sub(r"^\s*[\d.,]+\s*-\s*", "", n)
    m = _UNIDADE_RE.search(n)
    return _UNIDADE_MAPA.get(m.group(1), "") if m else ""


def unidade_contrato(descricao) -> dict:
    """Unidade e embalagem lidas da descrição do contrato.

    Devolve {"unidade", "embalagem", "confiavel"}. `confiavel=False` quando a
    descrição declara embalagem > 1 ('C 30 COMP', '5 AMP', '7 ENV'): nesse caso
    o saldo pode estar em embalagens e a comparação com a quantidade do PCA
    (que costuma ser em unidades) não é afirmável.
    """
    n = _conserta_norm(descricao)
    m = _UNIDADE_RE.search(n)
    m_ser = _SER_RE.search(n)
    if m_ser and (not m or m_ser.start() < m.start()):
        m = m_ser
        unidade = "SERINGA"
    elif m:
        unidade = _UNIDADE_MAPA.get(m.group(1), "")
    else:
        return {"unidade": "", "embalagem": 1, "confiavel": False}
    # Embalagem externa não esconde a forma: 'NEUPRO 2MG 24H 7ENV ADE' é
    # adesivo (7 envelopes), não envelope. Vale para a conta de saldo.
    if unidade in ("ENVELOPE", "CAIXA", "PACOTE", "KIT"):
        for forma, padrao in (
                ("ADESIVO", r"(?<![A-Z])(ADESIVOS?|ADES|ADE)(?![A-Z])"),
                ("CANETA", r"(?<![A-Z])(CANETAS?|CANETA DESC|PEN)(?![A-Z])"),
                ("REFIL", r"(?<![A-Z])(REFIS?|REFIL)(?![A-Z])"),
                ("CAPSULA", r"(?<![A-Z])(CAPSULAS?|CAPS?|CPS)(?![A-Z])"),
                ("COMPRIMIDO", r"(?<![A-Z])(COMPRIMIDOS?|COMPR?|CPR?)(?![A-Z])"),
                ("FRASCO", r"(?<![A-Z])(FRASCOS?|FR)(?![A-Z])"),
                ("AMPOLA", r"(?<![A-Z])(AMPOLAS?|AMP)(?![A-Z])"),
                ("SERINGA", r"(?<![A-Z])(SERINGAS?|SER)(?![A-Z])"),
                ("SACHE", r"(?<![A-Z])(SACHES?|SACH)(?![A-Z])")):
            if re.search(padrao, n):
                unidade = forma
                break
    # número imediatamente antes da unidade, com C/X opcionais: C 30 COMP,
    # 60 CAPS, 5 AMP, 7 ENV, 1 FR. Não pega "150 MG AMPOLA" (o MG no meio).
    antes = n[max(0, m.start() - 24):m.start()]
    emb = 1
    m_emb = re.search(r"(\d+)\s*(?:X\s*)?(?:C\s*)?$", antes)
    if m_emb:
        emb = int(m_emb.group(1))
    return {"unidade": unidade, "embalagem": emb, "confiavel": emb <= 1}


# ── apresentação ────────────────────────────────────────────────────────

def _perto(x: float, y: float) -> bool:
    return abs(x - y) <= max(0.01, 0.005 * max(abs(x), abs(y)))


def _concentracao(a: A.Apresentacao) -> float | None:
    """Concentração mg/mL: a declarada ou a derivada de dose total ÷ volume."""
    if a.concentracao_mg_ml is not None:
        return a.concentracao_mg_ml
    if a.dose_mg is not None and a.volume_ml:
        return a.dose_mg / a.volume_ml
    return None


def _relacao_dose(a: A.Apresentacao, b: A.Apresentacao) -> tuple[str, str]:
    """('igual'|'divergente'|'nao_conferida'|'sem_dose', motivo).

    Concentração × dose total: com volume dos dois lados (ou do lado total),
    compara concentração; sem volume, não afirma diferença — vira
    `nao_conferida`/`concentracao` (4ª pré-conferência, linhas 37 e 38).
    """
    a_conc_only = a.concentracao_mg_ml is not None
    b_conc_only = b.concentracao_mg_ml is not None
    if a_conc_only or b_conc_only:
        ca, cb = _concentracao(a), _concentracao(b)
        if ca is not None and cb is not None:
            return ("igual", "") if _perto(ca, cb) else ("divergente", "dose")
        if a_conc_only and b.dose_mg is not None:
            return "nao_conferida", "concentracao"
        if b_conc_only and a.dose_mg is not None:
            return "nao_conferida", "concentracao"
        return "sem_dose", ""
    if a.dose_mg is not None and b.dose_mg is not None:
        return ("igual", "") if _perto(a.dose_mg, b.dose_mg) else ("divergente", "dose")
    return "sem_dose", ""


def relacao_apresentacao(a: A.Apresentacao, b: A.Apresentacao) -> tuple[str, str]:
    """('exato'|'inferido'|'nao_identificada'|'nao_conferida'|'divergente', motivo).

    Divergente só quando os dois lados declaram o mesmo atributo e ele difere.
    Falta de dose não é divergência — é ausência de informação. Protamina é
    exceção: a mistura 50/50 ou 25/75 não é a insulina simples do contrato
    mesmo quando a dose em UI não é comparável (amostras 47 e 48).

    `nao_conferida`: um lado declara a forma e o outro não, ou um lado declara
    concentração (mg/mL) e o outro só a dose total sem volume. Nesses casos o
    item não é "coberto puro" (3ª/4ª pré-conferências).
    """
    if a.protamina != b.protamina:
        return "divergente", "protamina"
    # Forma claramente diferente vence qualquer dúvida de dose/concentração:
    # testosterona injetável × gel tópico e vinorelbina injetável × cápsula
    # são "~ outra apresentação", não "não conferida" (7ª conferência).
    if a.forma and b.forma and a.forma != b.forma:
        return "divergente", "forma"
    dose, motivo_dose = _relacao_dose(a, b)
    if dose == "divergente":
        return "divergente", motivo_dose
    if dose == "nao_conferida":
        return "nao_conferida", motivo_dose
    if dose == "igual":
        if a.prolongada != b.prolongada:
            return "divergente", "liberacao"
        if a.forma and b.forma:
            return ("exato", "") if a.forma == b.forma else ("divergente", "forma")
        if a.forma or b.forma:
            return "nao_conferida", "forma"
        return "inferido", ""
    if a.forma and b.forma:
        return ("divergente", "forma") if a.forma != b.forma else ("nao_identificada", "")
    if a.forma or b.forma:
        return "nao_conferida", "forma"
    return "nao_identificada", ""


# ── contratos ───────────────────────────────────────────────────────────

def _data_iso(s) -> str:
    t = str(s or "").strip()
    if len(t) >= 10 and t[4] == "-" and t[7] == "-":
        return t[:10]
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", t)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def _data(s) -> date | None:
    iso = _data_iso(s)
    try:
        return date.fromisoformat(iso)
    except ValueError:
        return None


def _carregar_contratos(conn) -> list[dict]:
    """Contratos deduplicados por contrato/item/CNPJ/descrição.

    44 grupos de linhas repetidas foram medidos (mesmo contrato e item em
    lojas/regionais diferentes). Ficamos com o MAIOR saldo do grupo: somar
    duplicaria o saldo. O número do item vazio usa o id para não juntar itens
    distintos.
    """
    sql = """SELECT id, contrato, cnpj, orgao, uf_cliente, modalidade, data_contrato,
                    vigencia, item, descricao, principio_ativo, laboratorio,
                    qtd_contratada, valor_unt, vl_total, faturado, saldo, unidade_tratamento
             FROM contratos"""
    grupos: dict[tuple, dict] = {}
    for r in conn.execute(sql):
        (id_, contrato, cnpj, orgao, uf, modalidade, data_contrato, vigencia, item,
         descricao, principio_ativo, laboratorio, qtd, valor_unt, vl_total, faturado,
         saldo, unidade_tratamento) = r
        if _texto(contrato).upper() in _CONTRATOS_IGNORADOS:
            continue
        chaves = []
        for parte in _componentes(principio_ativo):
            base = tuple(M.base_lista(norm(parte)))
            if base:
                chaves.append(base)
        if not chaves:
            continue
        cnpj_d = so_digitos(cnpj)
        if not cnpj_d:
            continue
        try:
            saldo_f = float(saldo or 0)
        except (TypeError, ValueError):
            saldo_f = 0.0
        try:
            valor_f = float(valor_unt or 0)
        except (TypeError, ValueError):
            valor_f = 0.0
        mod_label = modalidade_grupo(modalidade)
        row = {
            "id": id_, "contrato": _texto(contrato), "cnpj": cnpj_d, "orgao": _texto(orgao),
            "uf": str(uf or "").strip().upper(), "modalidade": mod_label,
            "modalidade_grupo": norm(mod_label),
            "data_contrato": _data_iso(data_contrato), "vigencia": _data_iso(vigencia),
            "vigencia_dt": _data(vigencia), "item": str(item or "").strip(),
            "descricao": _texto(descricao), "principio_ativo": _texto(principio_ativo),
            "laboratorio": _lab(laboratorio), "qtd": qtd, "valor_unt": valor_f,
            "vl_total": vl_total, "faturado": faturado, "saldo": saldo_f,
            "unidade_tratamento": _texto(unidade_tratamento), "keys": tuple(chaves),
            "apres": A.analisar(f"{principio_ativo or ''} {descricao or ''}",
                                unidade=unidade_contrato(descricao)["unidade"]),
        }
        gkey = (row["contrato"], row["item"] or f"id:{id_}", row["cnpj"],
                row["descricao"], row["vigencia"], row["valor_unt"])
        atual = grupos.get(gkey)
        if atual is None or row["saldo"] > atual["saldo"]:
            grupos[gkey] = row
    return list(grupos.values())


def _identidades_do_pca(conn) -> tuple[dict, dict]:
    """(pares de CNPJ, âncoras UASG) a partir dos vínculos aprovados.

    pares: CNPJ alvo -> CNPJs equivalentes (vínculo tipo cnpj).
    âncoras: CNPJ publicador -> CNPJs de contratos com UASG aprovada sob ele.
    """
    pares = defaultdict(set)
    ancoras = defaultdict(set)
    try:
        vinculos = conn.execute(
            "SELECT cnpj_alvo, tipo, valor, ancora_cnpj FROM orgao_vinculos "
            "WHERE status='aprovado' AND ativo=1").fetchall()
    except sqlite3.OperationalError:
        return pares, ancoras
    for cnpj_alvo, tipo, valor, ancora in vinculos:
        alvo = so_digitos(cnpj_alvo)
        if tipo == "cnpj":
            outro = so_digitos(valor)
            if alvo and outro and alvo != outro:
                pares[alvo].add(outro)
                pares[outro].add(alvo)
        elif tipo == "uasg":
            anc = so_digitos(ancora)
            if alvo and anc:
                ancoras[anc].add(alvo)
    return pares, ancoras


def _identidades(pca_cnpj: str, pares: dict, ancoras: dict) -> list[tuple[str, str, int]]:
    """(cnpj do contrato, nível, unidade confirmada), do mais forte ao mais fraco."""
    c = so_digitos(pca_cnpj)
    out: list[tuple[str, str, int]] = []
    if c:
        out.append((c, "orgao", 1))
        for outro in sorted(pares.get(c, ())):
            out.append((outro, "orgao_vinculado", 1))
        for outro in sorted(ancoras.get(c, ())):
            out.append((outro, "estado", 0))
    vistos, final = set(), []
    for item in out:
        if item[0] not in vistos:
            vistos.add(item[0])
            final.append(item)
    return final


_NIVEL_RANK = {"orgao": 0, "orgao_vinculado": 1, "estado": 2}


def _rank_candidato(rec, data_ref: date):
    row, nivel, _uc, rel, _motivo = rec
    valido = bool(row["vigencia_dt"] and row["vigencia_dt"] >= data_ref)
    return (
        0 if valido else 1,
        0 if rel == "exato" else (1 if rel == "inferido" else 2),
        0 if (row["saldo"] or 0) > 0 else 1,
        _NIVEL_RANK.get(nivel, 9),
        -row["vigencia_dt"].toordinal() if row["vigencia_dt"] else 0,
        row["valor_unt"] or 0,
    )


def _detalhe(recs, achados, data_ref: date, uni_pca: str) -> list[dict]:
    out = []
    for row, nivel, uc, rel, motivo in sorted(recs, key=lambda r: _rank_candidato(r, data_ref))[:10]:
        out.append({
            "contrato": row["contrato"], "item": row["item"], "cnpj_contrato": row["cnpj"],
            "orgao_contrato": row["orgao"], "modalidade": row["modalidade"],
            "vigencia": row["vigencia"], "saldo": round(row["saldo"], 4),
            "valor_unt": round(row["valor_unt"], 4), "laboratorio": row["laboratorio"],
            "nivel": nivel, "unidade_confirmada": bool(uc),
            "apresentacao": rel, "motivo_apresentacao": motivo,
            "dose_contrato": row["apres"].dose_mg, "forma_contrato": row["apres"].forma,
            "saldo_comparavel": _saldo_comparavel(row, uni_pca, rel),
            "cobertura_parcial": bool(set(row["keys"]) < set(achados)),
            "descricao_contrato": row["descricao"],
        })
    return out


def unidades_equivalentes(a: str | None, b: str | None) -> bool:
    """CAPS=CAPSULA=COMP, PEÇA=ADESIVO, FRASCO/AMPOLA=FA etc."""
    if not a or not b:
        return False
    return a == b or b in _EQUIV_UNIDADES.get(a, set())


def _saldo_comparavel(row, uni_pca: str | None, rel: str = "") -> bool:
    """Unidade do contrato equivalente à do plano.

    O número da embalagem não bloqueia a conta (decisão de 28/10/2026): o
    saldo é comparado à quantidade; a embalagem fica como informação na tela.
    Apresentação EXATA (dose e forma iguais dos dois lados) torna o saldo
    comparável mesmo sem unidade reconhecida no contrato — a unidade é a
    apresentação (4ª pré-conferência, TIRZEPATIDA/CEMIPLIMABE).
    """
    if rel == "exato" and row["apres"].completa:
        return True
    if uni_pca is None:
        return False
    uc = unidade_contrato(row["descricao"])
    return bool(uc["unidade"] and unidades_equivalentes(uni_pca, uc["unidade"]))


def _classificar(item: dict, identidades: list[tuple[str, str, int]],
                 por_cnpj: dict, hoje: date) -> dict:
    achados = item["achados"]
    data_desejada = _data_iso(item.get("data_desejada"))
    data_dt = _data(data_desejada)
    data_passada = bool(data_dt and data_dt < hoje)
    # Data desejada no passado: vale a cobertura NA DATA (amostra 33), não a
    # de hoje. Sem data, usa hoje.
    data_ref = data_dt if (data_dt and data_passada) else (max(data_dt, hoje) if data_dt else hoje)
    uni_pca = unidade_pca(item.get("unidade_fornecimento"))
    # A unidade do plano completa a forma quando a descrição não a declara
    # (AMPOLA/SERINGA → injetável; BISNAGA/SACHÊ → tópico).
    apres_item = A.analisar(item.get("descricao") or "", unidade=uni_pca)

    candidatos: dict[int, tuple] = {}
    for cnpj_c, nivel, uc in identidades:
        for chave in achados:
            for row in por_cnpj.get((cnpj_c, chave), ()):
                if not set(row["keys"]).issubset(set(achados)):
                    continue
                atual = candidatos.get(row["id"])
                if atual is None or _NIVEL_RANK.get(nivel, 9) < _NIVEL_RANK.get(atual[1], 9):
                    candidatos[row["id"]] = (row, nivel, uc)

    base = {
        "cnpj": item["cnpj"], "ano": item["ano"], "sequencial": item["sequencial"],
        "numero_item": item["numero_item"], "uf": item.get("uf") or "",
        "orgao": item.get("orgao") or "", "unidade": item.get("unidade") or "",
        "descricao": item.get("descricao") or "",
        "descricao_norm": norm(item.get("descricao") or ""),
        "moleculas": "|".join(achados.values()), "molecula_chave": "",
        "dose_pca": apres_item.dose_mg, "forma_pca": apres_item.forma,
        "dose_contrato": None, "forma_contrato": "",
        "data_desejada": data_desejada, "data_referencia": data_ref.isoformat(),
        "data_passada": int(data_passada), "data_nao_confiavel": int(not data_dt),
        "quantidade": float(item.get("quantidade") or 0),
        "unidade_fornecimento": item.get("unidade_fornecimento") or "",
        "valor_unitario": float(item.get("valor_unitario") or 0),
        "valor_total": float(item.get("valor_total") or 0),
        "status": STATUS_SEM, "motivo": "sem_contrato", "nivel": "", "unidade_confirmada": 0,
        "apresentacao": "", "contrato": "", "cnpj_contrato": "", "orgao_contrato": "",
        "modalidade": "", "modalidade_grupo": "", "vigencia": "", "saldo": 0.0,
        "saldo_valor": 0.0, "valor_unt": 0.0, "laboratorio": "", "preco_delta_pct": None,
        "saldo_conferido": 0, "saldo_total": 0.0, "saldo_disponivel": None,
        "n_contratos": len(candidatos), "item_contrato": "", "contrato_item_id": None,
        "n_contratos_vigentes": 0, "cobertura_parcial": 0, "n_itens_contrato": 0,
        "n_itens_item": 0, "detalhe": "[]",
    }
    if not candidatos:
        return base

    recs = []
    for row, nivel, uc in candidatos.values():
        rel, motivo = relacao_apresentacao(apres_item, row["apres"])
        recs.append((row, nivel, uc, rel, motivo))

    compativeis = [r for r in recs if r[3] in ("exato", "inferido", "nao_identificada")]
    nao_conferidas = [r for r in recs if r[3] == "nao_conferida"]
    divergentes = [r for r in recs if r[3] == "divergente"]
    # Apresentação divergente NÃO volta para o balde de oportunidade: marca
    # com a ressalva "~ outra apresentação" (regra de 11/09/2026). Um contrato
    # compatível, se existir, continua tendo prioridade; a apresentação não
    # conferida vem depois do compatível e antes do divergente.
    usar = compativeis or nao_conferidas or divergentes
    usar.sort(key=lambda r: _rank_candidato(r, data_ref))
    best = usar[0]
    row, nivel, uc, rel, motivo = best
    caveat_div = rel == "divergente"
    caveat_nc = rel == "nao_conferida"
    validos = [r for r in usar if r[0]["vigencia_dt"] and r[0]["vigencia_dt"] >= data_ref]
    # Contratos com unidade comparável (equivalência). Os demais continuam na
    # lista, mas não entram na conta de saldo.
    validos_conf = [r for r in validos if _saldo_comparavel(r[0], uni_pca, r[3])]
    saldo_total = sum((r[0]["saldo"] or 0) for r in validos_conf)
    ano_inicio = date(int(item["ano"]), 1, 1)
    # A conta de saldo vale também para vínculo de estado e bloqueio judicial
    # (decisão de 28/10/2026).
    unidade_conf = int(bool(uc))
    saldo_conf = int(bool(validos_conf))
    # Saldo 0 é zero em QUALQUER unidade: não exige unidade comparável.
    sem_saldo = bool(validos) and all((r[0]["saldo"] or 0) <= 0 for r in validos)

    if row["vigencia_dt"] and row["vigencia_dt"] < ano_inicio:
        # Contrato encerrado antes do ano do plano: histórico (não é
        # "vence antes", que é o que ainda estava vigente e acaba no ano).
        status, motivo_status = STATUS_ENCERRADO, "vigencia_anterior_ao_ano"
        unidade_conf = 0
        saldo_conf = 0
    elif not validos:
        status, motivo_status = STATUS_VENCE, "vigencia"
        unidade_conf = 0
        saldo_conf = 0
    elif sem_saldo:
        # A conta de saldo vem ANTES da apresentação/estado (2ª pré-
        # conferência): saldo 0 nunca é coberto em nenhuma variante; a
        # apresentação divergente fica no campo `apresentacao`, não salva o
        # status (amostras 30, 34, 43 e 45).
        status, motivo_status = STATUS_SALDO, "sem_saldo"
    elif saldo_conf and item.get("quantidade") and saldo_total < float(item["quantidade"]):
        status, motivo_status = STATUS_SALDO, "quantidade"
    elif caveat_div:
        status, motivo_status = STATUS_COBERTO_APRESENTACAO, "apresentacao_diferente"
    elif caveat_nc:
        # Um lado declarou a forma e o outro não: não é cobertura pura.
        status, motivo_status = STATUS_APRESENTACAO_NAO_CONFERIDA, "apresentacao_nao_conferida"
    elif nivel == "estado":
        status = STATUS_COBERTO_ESTADO
        # Filial do mesmo órgão (mesma raiz de CNPJ): a unidade compradora
        # continua não confirmada, mas o motivo não é "órgão diferente".
        motivo_status = ("mesma_raiz_cnpj"
                         if raiz(item["cnpj"]) == raiz(row["cnpj"])
                         else "estado_nao_confirmado")
    elif not saldo_conf:
        # Sem unidade comparável não se afirma cobertura de saldo.
        status, motivo_status = STATUS_SALDO_NAO_CONFERIDO, "unidade"
    else:
        status, motivo_status = STATUS_COBERTO, "coberto"

    preco_delta = None
    if saldo_conf and float(item.get("valor_unitario") or 0) > 0 and row["valor_unt"] > 0:
        preco_delta = round((row["valor_unt"] - float(item["valor_unitario"])) / float(item["valor_unitario"]), 4)

    base.update({
        "status": status, "motivo": motivo_status, "nivel": nivel,
        "unidade_confirmada": unidade_conf, "apresentacao": rel,
        "dose_contrato": row["apres"].dose_mg, "forma_contrato": row["apres"].forma,
        "contrato": row["contrato"], "cnpj_contrato": row["cnpj"],
        "orgao_contrato": row["orgao"], "modalidade": row["modalidade"],
        "modalidade_grupo": row["modalidade_grupo"], "vigencia": row["vigencia"],
        "saldo": round(row["saldo"], 4), "saldo_valor": round(row["saldo"] * row["valor_unt"], 2),
        "valor_unt": round(row["valor_unt"], 4), "laboratorio": row["laboratorio"],
        "preco_delta_pct": preco_delta, "saldo_conferido": saldo_conf,
        "saldo_total": round(saldo_total, 4), "n_contratos_vigentes": len(validos),
        "item_contrato": row["item"] or f"id:{row['id']}", "contrato_item_id": row["id"],
        "n_itens_item": 1,
        "cobertura_parcial": int(set(row["keys"]) < set(achados)),
        "detalhe": json.dumps(_detalhe(recs, achados, data_ref, uni_pca), ensure_ascii=False),
    })
    # chave exibida: a do contrato escolhido; se ele cobre só parte da
    # combinação, a chave primária continua sendo a mais específica dele.
    base["molecula_chave"] = "|".join(" ".join(k) for k in sorted(row["keys"], key=len, reverse=True))
    return base


def _perfil_plano(conn, cnpj: str, ano: int, indice) -> dict:
    """Quanto o plano identifica molécula — e quanto é genérico/agregado.

    Mesmo critério de `consultas.plano`: detalhado quando há >= 20 descrições
    distintas e nenhum item responde por mais de 50% do valor de medicina.
    Exames/serviços e dispositivos ficam fora do denominador; o valor sem
    molécula é o "R$ X em itens genéricos" mostrado na tela.
    """
    itens = conn.execute(
        """SELECT i.descricao, i.valor_total, i.categoria, i.grupo, i.moleculas, i.identificado
           FROM dp_pca_itens i
           JOIN dp_pca_unidades u USING (cnpj, ano, sequencial)
           WHERE i.ano=? AND i.cnpj=? AND i.lido_em >= COALESCE(u.ultima_completa,'')""",
        (ano, cnpj)).fetchall()
    total = sem_val = maior = 0.0
    descs: set[str] = set()
    com = ex = disp = sem = revisar = identificados = outros = zero = 0
    for desc, vt, categoria, grupo, mols, ident_col in itens:
        vt = float(vt or 0)
        g = grupo or ""
        if g == "nao_medicamento":
            ex += 1
            continue
        if g == "outros":
            outros += 1
            continue
        if g == "a_revisar":
            revisar += 1
            continue
        if g == "" and exame_ou_servico(desc, categoria or ""):
            ex += 1
            continue
        if g in ("medicamento", "medicamento_sem_molecula"):
            tem_mol = bool(str(mols or "").strip())
            identificado = bool(int(ident_col or 0)) or tem_mol
            if tem_mol:
                com += 1
        else:  # legado
            achados = _mols_no_texto(desc, indice)
            if not achados and mols:
                achados = _mols_no_texto(str(mols).replace("|", " "), indice)
            if achados and _DISPOSITIVO.search(norm(desc)):
                disp += 1
                continue
            identificado = bool(achados) or bool(mols)
            if achados:
                com += 1
        total += vt
        if vt == 0:
            zero += 1
        descs.add(desc)
        maior = max(maior, vt)
        # Identificado = molécula da carteira OU código/PDM de medicamento OU
        # nome do PDM (produto fora da carteira também conta). Genérico é o
        # contrário: o plano não diz QUAL produto é.
        if identificado:
            identificados += 1
        else:
            sem += 1
            sem_val += vt
    pct_gen = sem_val / total if total else 0.0
    # Agregado (não prova ausência), critério de 28/10/2026: maior item de
    # remédio ≥ 50% do valor de remédio OU ≥ 50% em itens genéricos (sem
    # código/PDM de medicamento e sem molécula identificada). Remédio
    # identificado FORA da carteira conta como detalhado.
    # Quando a fonte manda valor 0 (CE 2026: 1.062 de 1.068), o valor não
    # informa nada: decide a contagem de itens COM molécula (7ª conferência).
    n_med = identificados + sem
    zero_share = zero / n_med if n_med else 0.0
    detalhado_valor = bool(total > 0 and maior < 0.5 * total and pct_gen < 0.5)
    detalhado_itens = bool(n_med > 0 and com >= 0.5 * n_med)
    detalhado = detalhado_itens if zero_share >= 0.5 else detalhado_valor
    return {
        "itens_lidos": len(itens), "com_molecula": com, "identificados": identificados,
        "sem_molecula": sem, "outros": outros,
        "itens_medicamento": n_med, "itens_sem_valor": zero,
        "valor_nao_informado": bool(zero_share >= 0.5),
        "exame_servico": ex, "dispositivo": disp, "a_revisar": revisar,
        "n_descricoes": len(descs),
        "valor_medicamento": round(total, 2), "valor_sem_molecula": round(sem_val, 2),
        "pct_sem_molecula": round(pct_gen, 4), "pct_generico": round(pct_gen, 4),
        "maior_share": round(maior / total, 4) if total else 0.0,
        "detalhado": detalhado, "agregado": not detalhado,
    }


def _status_plano(plano: dict | None, perfil: dict) -> tuple[str | None, str]:
    """Status da lista inversa para um plano. None = plano detalhado e completo.

    Fonte parcial (CE) vem primeiro: mesmo com `completo=1`, o PNCP não cobre
    o plano oficial e não prova ausência de compra.
    """
    if plano is None:
        return RISCO_NAO_COLETADO, "sem_plano_no_ano"
    if plano.get("fonte_parcial"):
        return RISCO_PARCIAL, "fonte_parcial"
    if not plano.get("completo"):
        return RISCO_INCOMPLETO, "leitura_incompleta"
    if int(plano.get("itens_lidos") or 0) <= 0:
        return RISCO_NAO_COLETADO, "plano_sem_itens"
    if not perfil.get("detalhado"):
        return RISCO_AGREGADO, "plano_agregado"
    return None, ""


def _tupla_risco(cnpj, ano, uf, orgao, status, motivo, plano, perfil,
                 cnpj_c, row, universo, nivel, agora) -> tuple:
    chave = "|".join(" ".join(x) for x in sorted(row["keys"], key=len, reverse=True))
    molecula = "|".join(universo[k]["display"] for k in row["keys"] if k in universo)
    plano = plano or {}
    perfil = perfil or {}
    return (
        cnpj, ano, uf or "", orgao or "", status, motivo,
        str(plano.get("coletado_em") or ""), int(bool(plano.get("completo"))),
        int(plano.get("itens_lidos") or 0), float(perfil.get("pct_sem_molecula") or 0),
        float(perfil.get("valor_sem_molecula") or 0),
        cnpj_c, row["orgao"], row["contrato"], row["item"],
        molecula or row["principio_ativo"], chave, row["modalidade"],
        row["modalidade_grupo"], row["vigencia"], round(row["saldo"], 4),
        round(row["saldo"] * row["valor_unt"], 2), round(row["valor_unt"], 4),
        row["laboratorio"], nivel, agora,
    )


#: Colunas da PK de `dp_pca_sem_plano` (plano + contrato/item/molécula).
_PK_RISCO = ("cnpj", "ano", "cnpj_contrato", "contrato", "item_contrato",
             "molecula_chave")


def _deduplicar_risco(risco: list[tuple]) -> list[tuple]:
    """Uma linha por PK de `dp_pca_sem_plano`.

    `_carregar_contratos` deduplica por contrato/item/CNPJ/descrição/vigência/
    preço; duas linhas do mesmo contrato e item com descrição diferente (lojas
    ou regionais) continuam sendo dois registros e geram a MESMA PK no risco,
    que não guarda a descrição. Fica a de maior saldo — mesmo critério da
    dedup dos contratos. Sem isso a reconstrução falha na PK (medido em
    29/10/2026, depois da coleta nova).
    """
    idx = {c: i for i, c in enumerate(_COLS_RISCO)}
    chave = tuple(idx[c] for c in _PK_RISCO)
    saldo_i = idx["saldo"]
    escolhidas: dict[tuple, tuple] = {}
    for row in risco:
        k = tuple(row[i] for i in chave)
        atual = escolhidas.get(k)
        if atual is None or (row[saldo_i] or 0) > (atual[saldo_i] or 0):
            escolhidas[k] = row
    return list(escolhidas.values())


# ── esquema ─────────────────────────────────────────────────────────────

_COLS_COB = (
    "cnpj", "ano", "sequencial", "numero_item", "uf", "orgao", "unidade", "descricao",
    "descricao_norm", "moleculas", "molecula_chave", "dose_pca", "forma_pca",
    "dose_contrato", "forma_contrato", "data_desejada",
    "data_referencia", "data_passada", "data_nao_confiavel", "quantidade",
    "unidade_fornecimento", "valor_unitario", "valor_total", "status", "motivo",
    "nivel", "unidade_confirmada", "apresentacao", "contrato", "cnpj_contrato",
    "orgao_contrato", "modalidade", "modalidade_grupo", "vigencia", "saldo",
    "saldo_valor", "valor_unt", "laboratorio", "preco_delta_pct", "saldo_conferido",
    "saldo_total", "saldo_disponivel", "n_contratos", "n_contratos_vigentes",
    "cobertura_parcial", "n_itens_contrato", "item_contrato", "contrato_item_id",
    "n_itens_item", "detalhe", "build_em",
)
_COLS_RISCO = (
    "cnpj", "ano", "uf", "orgao", "status_risco", "motivo_status", "plano_lido_em",
    "plano_completo", "plano_itens_lidos", "plano_agregado_pct", "plano_agregado_valor",
    "cnpj_contrato", "orgao_contrato", "contrato", "item_contrato", "molecula",
    "molecula_chave", "modalidade", "modalidade_grupo", "vigencia", "saldo",
    "saldo_valor", "valor_unt", "laboratorio", "nivel", "build_em",
)


# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabelas(db) -> None:
    # Num banco novo as tabelas de origem (dp_pca_*, orgao_vinculos) podem
    # ainda não existir. As duas funções são idempotentes.
    repositorio.garantir_tabelas(db)
    orgao_vinculos.garantir_tabela(db)
    conn = db.get_connection()
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pca_cobertura (
                    cnpj TEXT NOT NULL, ano INTEGER NOT NULL, sequencial INTEGER NOT NULL,
                    numero_item INTEGER NOT NULL, uf TEXT, orgao TEXT, unidade TEXT,
                    descricao TEXT, descricao_norm TEXT, moleculas TEXT, molecula_chave TEXT,
                    dose_pca REAL, forma_pca TEXT, dose_contrato REAL, forma_contrato TEXT,
                    data_desejada TEXT, data_referencia TEXT,
                    data_passada INTEGER, data_nao_confiavel INTEGER, quantidade REAL,
                    unidade_fornecimento TEXT, valor_unitario REAL, valor_total REAL,
                    status TEXT NOT NULL, motivo TEXT, nivel TEXT, unidade_confirmada INTEGER,
                    apresentacao TEXT, contrato TEXT, cnpj_contrato TEXT, orgao_contrato TEXT,
                    modalidade TEXT, modalidade_grupo TEXT, vigencia TEXT, saldo REAL,
                    saldo_valor REAL, valor_unt REAL, laboratorio TEXT, preco_delta_pct REAL,
                    saldo_conferido INTEGER, saldo_total REAL, saldo_disponivel REAL,
                    n_contratos INTEGER,
                    n_contratos_vigentes INTEGER, cobertura_parcial INTEGER, n_itens_contrato INTEGER,
                    item_contrato TEXT, contrato_item_id INTEGER, n_itens_item INTEGER DEFAULT 0,
                    detalhe TEXT, build_em TEXT,
                    PRIMARY KEY (cnpj, ano, sequencial, numero_item))""")
            # Migrações de builds anteriores (a tabela é derivada; os dados
            # são refeitos no próximo Recalcular).
            for col, ddl in (
                ("descricao_norm", "descricao_norm TEXT"),
                ("dose_contrato", "dose_contrato REAL"),
                ("forma_contrato", "forma_contrato TEXT"),
                ("cobertura_parcial", "cobertura_parcial INTEGER DEFAULT 0"),
                ("n_itens_contrato", "n_itens_contrato INTEGER DEFAULT 0"),
                ("saldo_disponivel", "saldo_disponivel REAL"),
                ("item_contrato", "item_contrato TEXT"),
                ("contrato_item_id", "contrato_item_id INTEGER"),
                ("n_itens_item", "n_itens_item INTEGER DEFAULT 0"),
            ):
                try:
                    conn.execute(f"SELECT {col} FROM dp_pca_cobertura LIMIT 1")
                except sqlite3.OperationalError:
                    conn.execute(f"ALTER TABLE dp_pca_cobertura ADD COLUMN {ddl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_cob_ano_uf_data ON dp_pca_cobertura(ano, uf, data_desejada)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_cob_ano_status ON dp_pca_cobertura(ano, status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_cob_ano_chave ON dp_pca_cobertura(ano, molecula_chave)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_cob_cnpj ON dp_pca_cobertura(cnpj)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_cob_ano_nivel ON dp_pca_cobertura(ano, nivel)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_cob_contrato ON dp_pca_cobertura(ano, cnpj_contrato, contrato)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pca_sem_plano (
                    cnpj TEXT NOT NULL, ano INTEGER NOT NULL, uf TEXT, orgao TEXT,
                    status_risco TEXT NOT NULL DEFAULT 'sem_plano_completo',
                    motivo_status TEXT DEFAULT '', plano_lido_em TEXT,
                    plano_completo INTEGER DEFAULT 0, plano_itens_lidos INTEGER DEFAULT 0,
                    plano_agregado_pct REAL DEFAULT 0, plano_agregado_valor REAL DEFAULT 0,
                    cnpj_contrato TEXT NOT NULL, orgao_contrato TEXT, contrato TEXT,
                    item_contrato TEXT, molecula TEXT, molecula_chave TEXT, modalidade TEXT,
                    modalidade_grupo TEXT, vigencia TEXT, saldo REAL, saldo_valor REAL,
                    valor_unt REAL, laboratorio TEXT, nivel TEXT, build_em TEXT,
                    PRIMARY KEY (cnpj, ano, cnpj_contrato, contrato, item_contrato, molecula_chave))""")
            for col, ddl in (
                ("status_risco", "status_risco TEXT NOT NULL DEFAULT 'sem_plano_completo'"),
                ("motivo_status", "motivo_status TEXT DEFAULT ''"),
                ("plano_lido_em", "plano_lido_em TEXT"),
                ("plano_completo", "plano_completo INTEGER DEFAULT 0"),
                ("plano_itens_lidos", "plano_itens_lidos INTEGER DEFAULT 0"),
                ("plano_agregado_pct", "plano_agregado_pct REAL DEFAULT 0"),
                ("plano_agregado_valor", "plano_agregado_valor REAL DEFAULT 0"),
            ):
                try:
                    conn.execute(f"SELECT {col} FROM dp_pca_sem_plano LIMIT 1")
                except sqlite3.OperationalError:
                    conn.execute(f"ALTER TABLE dp_pca_sem_plano ADD COLUMN {ddl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_risco_ano_uf ON dp_pca_sem_plano(ano, uf)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_risco_ano_status ON dp_pca_sem_plano(ano, status_risco)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_risco_ano_chave ON dp_pca_sem_plano(ano, molecula_chave)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_risco_cnpj ON dp_pca_sem_plano(cnpj)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pca_cobertura_meta (
                    id INTEGER PRIMARY KEY CHECK (id=1),
                    build_em TEXT, build_id TEXT, contratos_linhas INTEGER,
                    contratos_max_importacao TEXT, pca_linhas INTEGER, pca_max_lido_em TEXT,
                    itens_pca INTEGER, itens_com_molecula INTEGER, duracao_s REAL, detalhe TEXT)""")
    finally:
        conn.close()


# ── reconstrução ────────────────────────────────────────────────────────

def _ratear_saldo_compartilhado(linhas: list[dict]) -> None:
    """Rateia o saldo de UM contrato entre os itens do plano que o usam.

    O mesmo contrato cobre vários itens (caneta e refil da mesma insulina,
    apresentações irmãs) e o saldo é um só. Consome na ordem da data desejada
    (empate: número do item) e grava em `saldo_disponivel` o que restava para
    cada linha.

    Item MAIOR que o saldo restante não consome nada: vira
    `saldo_insuficiente` e o saldo continua disponível para os menores — a
    tela não representa cobertura parcial, e reservar o saldo para um item que
    não cabe tiraria a cobertura dos que cabem.

    O grupo é o ITEM do contrato escolhido, não o número do contrato: 183/2025
    tem itens de 1.768, 238 e 1.011, e ratear pelo contrato misturaria saldos
    diferentes (linha 43 com `saldo_disponivel` maior que o saldo). Valem
    TODOS os status que usam o contrato (coberto, estado, apresentação
    divergente/não conferida e saldo não conferido), em todos os anos.
    """
    grupos: dict[tuple, list[dict]] = defaultdict(list)
    for r in linhas:
        if not r["contrato"]:
            continue
        # Toda linha com contrato mostra o disponível do item escolhido.
        r["saldo_disponivel"] = round(float(r["saldo"] or 0), 4)
        r["n_itens_item"] = max(1, int(r.get("n_itens_item") or 0))
        if ((r["quantidade"] or 0) > 0 and _grupo_rateavel(r)
                and r["status"] not in (STATUS_VENCE, STATUS_ENCERRADO, STATUS_SEM)):
            grupos[(r["cnpj_contrato"], r["contrato"], r["contrato_item_id"])].append(r)
    for itens in grupos.values():
        itens.sort(key=lambda r: (r["data_desejada"] or "9999-12-31",
                                  r["numero_item"], r["sequencial"]))
        disponivel = float(itens[0]["saldo"] or 0)
        for r in itens:
            r["n_itens_item"] = len(itens)
            r["saldo_disponivel"] = round(disponivel, 4)
            qtd = float(r["quantidade"] or 0)
            if r["status"] == STATUS_SALDO:
                # Já insuficiente pela própria quantidade: não consome, mas
                # mostra o saldo que havia no seu momento.
                continue
            if qtd > disponivel:
                r["status"] = STATUS_SALDO
                r["motivo"] = "quantidade"
            else:
                disponivel = round(disponivel - qtd, 4)
                if r["status"] == STATUS_COBERTO and not r["saldo_conferido"]:
                    r["status"], r["motivo"] = STATUS_SALDO_NAO_CONFERIDO, "unidade"


def _rebaixar_saldo_indisponivel(linhas: list[dict]) -> None:
    """Quantidade maior que o saldo do item escolhido → `saldo_insuficiente`.

    A checagem vale depois de QUALQUER decisão de apresentação e do rateio
    (5ª pré-conferência, linha 37): a linha mostra UM contrato; se a
    quantidade não cabe no `saldo_disponivel` desse item, não é cobertura —
    mesmo que a soma de outros contratos comparáveis cobrisse. Só para
    unidades comparáveis (`saldo_conferido`), como no aceite.
    """
    for r in linhas:
        if (r["status"] in COM_CONTRATO and r["saldo_conferido"]
                and float(r["quantidade"] or 0) > float(r["saldo_disponivel"] or 0)):
            r["status"], r["motivo"] = STATUS_SALDO, "quantidade"


def _grupo_rateavel(r: dict) -> bool:
    """O saldo do item escolhido é INTEIRO do contrato desta linha?

    Com unidade comparável, o total dos contratos comparáveis tem que ser o
    do escolhido; com unidade não comparável, não pode haver outro contrato
    comparável (senão a linha é coberta por ele, e ratear pelo escolhido
    subestimaria a cobertura).
    """
    total = float(r["saldo_total"] or 0)
    saldo = float(r["saldo"] or 0)
    if r["saldo_conferido"]:
        return abs(total - saldo) < 0.005
    return total == 0


def _fingerprint(conn) -> tuple:
    try:
        c_count = int(conn.execute("SELECT COUNT(*) FROM contratos").fetchone()[0] or 0)
        try:
            c_max = str(conn.execute("SELECT COALESCE(MAX(data_importacao),'') FROM contratos").fetchone()[0] or "")
        except sqlite3.OperationalError:
            c_max = ""
    except sqlite3.OperationalError:
        c_count, c_max = 0, ""
    try:
        p_count = int(conn.execute("SELECT COUNT(*) FROM dp_pca_itens").fetchone()[0] or 0)
        try:
            p_max = str(conn.execute("SELECT COALESCE(MAX(lido_em),'') FROM dp_pca_itens").fetchone()[0] or "")
        except sqlite3.OperationalError:
            p_max = ""
    except sqlite3.OperationalError:
        p_count, p_max = 0, ""
    return c_count, c_max, p_count, p_max


def reconstruir(db, anos=None, hoje: date | None = None,
                somente_cnpj: str | None = None) -> dict:
    """Recalcula as duas tabelas de cruzamento. Operação de escrita.

    Chamada depois da coleta do PCA e da importação de contratos. Também pode
    ser chamada pelo endpoint admin ou pelo script CLI (backend parado).
    `somente_cnpj` limita a reconstrução a um plano (correção manual): as
    linhas dele são refeitas e as dos demais ficam intactas. Nesse modo a meta
    global não é atualizada — ela continua sendo a da última reconstrução
    completa.
    """
    t0 = time.perf_counter()
    garantir_tabelas(db)
    hoje = hoje or date.today()
    agora = datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        universo, indice = _universo(conn)
        display_idx = {norm(d["display"]): k for k, d in universo.items()}
        pares, ancoras = _identidades_do_pca(conn)
        contratos = _carregar_contratos(conn)
        por_cnpj = defaultdict(list)
        for row in contratos:
            por_cnpj[row["cnpj"]].append(row)
        por_cnpj_chave = defaultdict(list)
        for row in contratos:
            for chave in row["keys"]:
                por_cnpj_chave[(row["cnpj"], chave)].append(row)

        if anos is None:
            anos = [r[0] for r in conn.execute("SELECT DISTINCT ano FROM dp_pca_itens ORDER BY ano")]
        anos = [int(a) for a in (anos or [])]

        linhas: list[dict] = []
        risco: list[tuple] = []
        contagem: Counter = Counter()
        planos_incompletos = planos_agregados = planos_nao_coletados = 0
        for ano in anos:
            if somente_cnpj:
                rows_planos = conn.execute(
                    """SELECT cnpj, uf, orgao, completo, itens_lidos, coletado_em
                       FROM dp_pca_planos WHERE ano=? AND existe=1 AND cnpj=?""",
                    (ano, somente_cnpj))
            else:
                rows_planos = conn.execute(
                    """SELECT cnpj, uf, orgao, completo, itens_lidos, coletado_em
                       FROM dp_pca_planos WHERE ano=? AND existe=1""", (ano,))
            planos = {
                r[0]: {"cnpj": r[0], "uf": r[1] or "", "orgao": r[2] or "",
                       "completo": r[3], "itens_lidos": r[4], "coletado_em": r[5] or "",
                       "fonte_parcial": r[0] in _FONTES_PARCIAIS,
                       "fonte_parcial_motivo": _FONTES_PARCIAIS.get(r[0], "")}
                for r in rows_planos
            }
            perfis = {cnpj: _perfil_plano(conn, cnpj, ano, indice) for cnpj in planos}
            status_planos = {cnpj: _status_plano(planos[cnpj], perfis[cnpj]) for cnpj in planos}
            planos_agregados += sum(1 for s, _ in status_planos.values() if s == RISCO_AGREGADO)
            planos_nao_coletados += sum(1 for s, _ in status_planos.values() if s == RISCO_NAO_COLETADO)
            sql_itens = """SELECT i.cnpj, i.ano, i.sequencial, i.numero_item, i.uf, i.orgao,
                                  i.unidade, i.descricao, i.quantidade, i.unidade_fornecimento,
                                  i.valor_unitario, i.valor_total, i.data_desejada, i.categoria,
                                  i.grupo, i.moleculas
                           FROM dp_pca_itens i
                           JOIN dp_pca_unidades u USING (cnpj, ano, sequencial)
                           WHERE i.ano=? AND i.lido_em >= COALESCE(u.ultima_completa,'')"""
            if somente_cnpj:
                sql_itens += " AND i.cnpj=?"
                itens = conn.execute(sql_itens, (ano, somente_cnpj)).fetchall()
            else:
                itens = conn.execute(sql_itens, (ano,)).fetchall()
            achados_do_plano: dict[tuple, set] = defaultdict(set)
            for r in itens:
                (cnpj_p, ano_i, seq, num, uf, orgao, unidade, desc, qtd, unif,
                 vu, vt, data_des, categoria, grupo, mols) = r
                g = grupo or ""
                if g == "nao_medicamento":
                    contagem["ignorado_nao_medicamento"] += 1
                    continue
                if g == "outros":
                    contagem["outros"] += 1
                    continue
                if g == "a_revisar":
                    contagem["a_revisar"] += 1
                    continue
                if g == "" and exame_ou_servico(desc, categoria or ""):
                    contagem["ignorado_exame_servico"] += 1
                    continue
                if g in ("medicamento", "medicamento_sem_molecula"):
                    # usa a molécula QUE O CLASSIFICADOR DECIDIU (com
                    # genérico/fraco/marca/negação já aplicados), não uma
                    # segunda leitura do texto
                    achados = {}
                    for m in str(mols or "").split("|"):
                        if not m:
                            continue
                        k = display_idx.get(norm(m))
                        if k:
                            achados[k] = universo[k]["display"]
                        else:
                            # Molécula do PDM/associação fora do universo
                            # (CEFTAZIDIMA numa associação cujo contrato não
                            # está no universo): mantém o display para a
                            # associação mostrar as duas (5ª pré-conferência,
                            # linha 3). A chave sintética não casa contrato.
                            partes = tuple(M.base_lista(norm(m))) or (norm(m),)
                            achados.setdefault(partes, m.strip())
                    if not achados and mols:
                        achados = _mols_no_texto(str(mols).replace("|", " "), indice)
                else:  # legado (coletado antes do Ponto 7)
                    achados = _mols_no_texto(desc, indice)
                    if not achados and mols:
                        achados = _mols_no_texto(str(mols).replace("|", " "), indice)
                    if achados and _DISPOSITIVO.search(norm(desc)):
                        contagem["dispositivo"] += 1
                        continue
                if achados:
                    achados_do_plano[(cnpj_p, ano_i)].update(achados.keys())
                    p = planos.get(cnpj_p, {})
                    item = {
                        "cnpj": cnpj_p, "ano": ano_i, "sequencial": seq, "numero_item": num,
                        "uf": uf or p.get("uf", ""), "orgao": orgao or p.get("orgao", ""),
                        "unidade": unidade, "descricao": desc, "quantidade": qtd,
                        "unidade_fornecimento": unif, "valor_unitario": vu,
                        "valor_total": vt, "data_desejada": data_des, "achados": achados,
                    }
                    row = _classificar(item, _identidades(cnpj_p, pares, ancoras), por_cnpj_chave, hoje)
                    row["build_em"] = agora
                    linhas.append(row)
                else:
                    contagem["sem_molecula"] += 1

            # Lista inversa. O ano só admite contrato que ainda vale no ano
            # (vigência >= 01/01/Y) e no build. Plano agregado/incompleto/não
            # coletado NÃO prova ausência: fica com status próprio, fora do risco.
            ref_ano = max(hoje, date(ano, 1, 1))
            mapa_contrato_plano: dict[str, list[tuple[str, str]]] = defaultdict(list)
            for cnpj in planos:
                for cnpj_c, nivel, _uc in _identidades(cnpj, pares, ancoras):
                    mapa_contrato_plano[cnpj_c].append((cnpj, nivel))
            vistos = set()
            for cnpj, p in planos.items():
                status, motivo = status_planos[cnpj]
                if status == RISCO_INCOMPLETO:
                    planos_incompletos += 1
                perfil = perfis[cnpj]
                for cnpj_c, nivel, _uc in _identidades(cnpj, pares, ancoras):
                    if nivel == "estado" and status is None:
                        continue
                    for row in por_cnpj.get(cnpj_c, ()):
                        if not (row["vigencia_dt"] and row["vigencia_dt"] >= ref_ano):
                            continue
                        if (row["saldo"] or 0) <= 0:
                            continue
                        if all(k in achados_do_plano[(cnpj, ano)] for k in row["keys"]):
                            continue
                        k = (cnpj, cnpj_c, row["id"])
                        if k in vistos:
                            continue
                        vistos.add(k)
                        st, mt = _status_risco_contrato(status, motivo, row)
                        risco.append(_tupla_risco(
                            cnpj, ano, p.get("uf"), p.get("orgao"),
                            st, mt,
                            p, perfil, cnpj_c, row, universo, nivel, agora))

            # Contratos de órgãos SEM plano no ano: também entram na tabela,
            # mas como "plano não coletado" (não risco). Na reconstrução de um
            # plano só (correção manual), este bloco não roda: ele é global.
            if somente_cnpj:
                continue
            for cnpj_c, rows in por_cnpj.items():
                if cnpj_c in mapa_contrato_plano:
                    continue
                for row in rows:
                    if not (row["vigencia_dt"] and row["vigencia_dt"] >= ref_ano):
                        continue
                    if (row["saldo"] or 0) <= 0:
                        continue
                    k = (None, cnpj_c, row["id"])
                    if k in vistos:
                        continue
                    vistos.add(k)
                    st, mt = _status_risco_contrato(RISCO_NAO_COLETADO, "sem_plano_no_ano", row)
                    risco.append(_tupla_risco(
                        cnpj_c, ano, row["uf"], row["orgao"],
                        st, mt, None, None,
                        cnpj_c, row, universo, "orgao", agora))

        # O saldo de cada contrato é um só: rateia entre as linhas que o usam
        # e só então conta os status (o rateio pode rebaixar linha para
        # saldo_insuficiente).
        _ratear_saldo_compartilhado(linhas)
        _rebaixar_saldo_indisponivel(linhas)
        for row in linhas:
            contagem[row["status"]] += 1
        linhas_t = [tuple(r[c] for c in _COLS_COB) for r in linhas]
        risco = _deduplicar_risco(risco)
        risco_sem_plano = sum(1 for row in risco if row[4] == RISCO_SEM_PLANO)
        fp = _fingerprint(conn)
        duracao = round(time.perf_counter() - t0, 3)
        with conn:
            if somente_cnpj:
                conn.execute("DELETE FROM dp_pca_cobertura WHERE cnpj=?", (somente_cnpj,))
                conn.execute("DELETE FROM dp_pca_sem_plano WHERE cnpj=?", (somente_cnpj,))
            else:
                conn.execute("DELETE FROM dp_pca_cobertura")
            if linhas_t:
                conn.executemany(
                    f"INSERT INTO dp_pca_cobertura ({','.join(_COLS_COB)}) VALUES ({','.join('?' * len(_COLS_COB))})",
                    linhas_t)
                # O mesmo contrato pode cobrir vários itens do plano; o saldo é
                # um só. A tela mostra "compartilhado entre N itens" em vez de
                # deixar o usuário somar o mesmo saldo várias vezes.
                conn.execute("""
                    UPDATE dp_pca_cobertura AS a
                    SET n_itens_contrato = (
                        SELECT COUNT(*) FROM dp_pca_cobertura b
                        WHERE b.ano=a.ano AND b.cnpj_contrato=a.cnpj_contrato AND b.contrato=a.contrato)
                    WHERE a.contrato<>''""")
            if not somente_cnpj:
                conn.execute("DELETE FROM dp_pca_sem_plano")
            if risco:
                conn.executemany(
                    f"INSERT INTO dp_pca_sem_plano ({','.join(_COLS_RISCO)}) VALUES ({','.join('?' * len(_COLS_RISCO))})",
                    risco)
            if somente_cnpj:
                # Reconstrução de um plano só: a meta global continua a da
                # última reconstrução completa.
                return {"linhas": len(linhas), "risco": risco_sem_plano,
                        "risco_linhas": len(risco), "duracao_s": duracao,
                        "por_status": dict(contagem), "escopo_cnpj": somente_cnpj}
            conn.execute(
                """INSERT INTO dp_pca_cobertura_meta
                   (id, build_em, build_id, contratos_linhas, contratos_max_importacao,
                    pca_linhas, pca_max_lido_em, itens_pca, itens_com_molecula, duracao_s, detalhe)
                   VALUES (1,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET build_em=excluded.build_em, build_id=excluded.build_id,
                       contratos_linhas=excluded.contratos_linhas,
                       contratos_max_importacao=excluded.contratos_max_importacao,
                       pca_linhas=excluded.pca_linhas, pca_max_lido_em=excluded.pca_max_lido_em,
                       itens_pca=excluded.itens_pca, itens_com_molecula=excluded.itens_com_molecula,
                       duracao_s=excluded.duracao_s, detalhe=excluded.detalhe""",
                (agora, agora.replace(":", "").replace("-", "").replace("T", ""), fp[0], fp[1],
                 fp[2], fp[3], sum(contagem.values()), sum(contagem[s] for s in STATUS_TODOS),
                 duracao, json.dumps({"por_status": dict(contagem), "risco": risco_sem_plano,
                                      "risco_linhas": len(risco),
                                      "planos_incompletos": planos_incompletos,
                                      "planos_agregados": planos_agregados,
                                      "planos_nao_coletados": planos_nao_coletados},
                                     ensure_ascii=False)))
    finally:
        conn.close()
    return {"build_em": agora, "duracao_s": duracao, "linhas": len(linhas),
            "risco": risco_sem_plano, "risco_linhas": len(risco),
            "por_status": dict(contagem), "itens_pca": sum(contagem.values()),
            "planos_incompletos": planos_incompletos,
            "planos_agregados": planos_agregados,
            "planos_nao_coletados": planos_nao_coletados}


# ── consultas (somente as tabelas pré-agregadas) ────────────────────────

def _lista(v) -> list[str]:
    if v is None or v == "":
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v).split(",") if x.strip()]


def _meta(conn) -> dict:
    try:
        r = conn.execute(
            "SELECT build_em, build_id, contratos_linhas, contratos_max_importacao, pca_linhas, "
            "pca_max_lido_em, itens_pca, itens_com_molecula, duracao_s, detalhe "
            "FROM dp_pca_cobertura_meta WHERE id=1").fetchone()
    except sqlite3.OperationalError:
        return {}
    if not r:
        return {}
    cols = ("build_em", "build_id", "contratos_linhas", "contratos_max_importacao",
            "pca_linhas", "pca_max_lido_em", "itens_pca", "itens_com_molecula",
            "duracao_s", "detalhe")
    out = dict(zip(cols, r))
    try:
        out["detalhe"] = json.loads(out["detalhe"] or "{}")
    except (TypeError, ValueError):
        out["detalhe"] = {}
    fp = _fingerprint(conn)
    out["desatualizado"] = bool(
        not out or out["contratos_linhas"] != fp[0] or out["contratos_max_importacao"] != fp[1]
        or out["pca_linhas"] != fp[2] or out["pca_max_lido_em"] != fp[3])
    return out


def _filtros(f: dict | None) -> dict:
    f = dict(f or {})
    ano = str(f.get("ano") or "").strip()
    return {
        "ano": int(ano) if ano.isdigit() else date.today().year,
        "uf": [u.upper() for u in _lista(f.get("uf"))],
        "molecula": [norm(m) for m in _lista(f.get("molecula"))],
        "laboratorio": _lab(f.get("laboratorio") or ""),
        "modalidade": [norm(m) for m in _lista(f.get("modalidade"))],
        "status": [str(s).lower() for s in _lista(f.get("status"))],
        "motivo": [str(s).lower() for s in _lista(f.get("motivo"))],
        "status_risco": [str(s).lower() for s in _lista(f.get("status_risco"))],
        "so_com_contrato": str(f.get("so_com_contrato", "")).lower() in ("1", "true", "sim", "on"),
        "busca": norm(f.get("busca") or ""),
        "data_ini": (f.get("data_ini") or "")[:10],
        "data_fim": (f.get("data_fim") or "")[:10],
        "pagina": max(1, int(f.get("pagina") or 1)),
        "por_pagina": min(500, max(10, int(f.get("por_pagina") or 50))),
    }


def _cond_com_contrato_nosso() -> tuple[str, list]:
    """Condição única do card e do filtro "só com contrato nosso".

    A vigência na data desejada já é garantida pelos status de `COM_CONTRATO`
    (quem vence antes ou já encerrou recebe outro status); a comparação com
    `data_referencia` fica explícita para o card não depender só do rótulo.
    `saldo_disponivel` é o saldo do item do contrato ANTES do rateio entre os
    itens do plano — é o "disponível" no momento desta linha.
    """
    cond = ("status IN (%s) AND contrato<>'' AND vigencia<>'' "
            "AND vigencia>=data_referencia AND COALESCE(saldo_disponivel,0)>0"
            % ",".join("?" * len(COM_CONTRATO)))
    return cond, list(COM_CONTRATO)


def _resumo_com_contrato_nosso(conn, f: dict) -> dict:
    """Card "Com contrato nosso": total e quebra por variante.

    Os filtros de status/motivo/`so_com_contrato` não entram: o card é o
    universo do recorte (UF, ano, datas, molécula, laboratório, busca). Só a
    tabela e a paginação respeitam o status escolhido — mesmo critério do
    resumo do risco inverso.
    """
    base = {**f, "status": [], "motivo": [], "so_com_contrato": False}
    where, args = _where_cobertura(base)
    cond, cond_args = _cond_com_contrato_nosso()
    rows = conn.execute(
        f"""SELECT status, COUNT(*), COALESCE(SUM(valor_total),0)
            FROM dp_pca_cobertura WHERE {where} AND {cond} GROUP BY status""",
        args + cond_args).fetchall()
    por_status = {r[0]: {"itens": int(r[1]), "valor": round(float(r[2]), 2)} for r in rows}
    variantes = {s: por_status.get(s, {"itens": 0, "valor": 0.0}) for s in COM_CONTRATO}
    return {
        "itens": sum(v["itens"] for v in variantes.values()),
        "valor": round(sum(v["valor"] for v in variantes.values()), 2),
        "variantes": variantes,
    }


def _where_cobertura(f: dict) -> tuple[str, list]:
    sql, args = ["ano=?"], [f["ano"]]
    if f["uf"]:
        sql.append("uf IN (%s)" % ",".join("?" * len(f["uf"])))
        args += f["uf"]
    if f["molecula"]:
        sql.append("(" + " OR ".join("instr('|'||moleculas||'|', '|'||?||'|')>0" for _ in f["molecula"]) + ")")
        args += f["molecula"]
    if f["laboratorio"]:
        sql.append("laboratorio LIKE ?")
        args.append(f"%{f['laboratorio']}%")
    if f["modalidade"]:
        sql.append("modalidade_grupo IN (%s)" % ",".join("?" * len(f["modalidade"])))
        args += f["modalidade"]
    if f["status"]:
        sql.append("status IN (%s)" % ",".join("?" * len(f["status"])))
        args += f["status"]
    if f["motivo"]:
        sql.append("motivo IN (%s)" % ",".join("?" * len(f["motivo"])))
        args += f["motivo"]
    if f["so_com_contrato"]:
        cond, cond_args = _cond_com_contrato_nosso()
        sql.append(cond)
        args += cond_args
    if f["busca"]:
        sql.append("descricao_norm LIKE ?")
        args.append(f"%{f['busca']}%")
    if f["data_ini"]:
        sql.append("data_desejada>=?")
        args.append(f["data_ini"])
    if f["data_fim"]:
        sql.append("data_desejada<=?")
        args.append(f["data_fim"])
    return " AND ".join(sql), args


def consultar_cobertura(db, filtros: dict | None = None) -> dict:
    f = _filtros(filtros)
    conn = db.get_connection()
    try:
        where, args = _where_cobertura(f)
        try:
            total = conn.execute(f"SELECT COUNT(*) FROM dp_pca_cobertura WHERE {where}", args).fetchone()[0]
            resumo = conn.execute(
                f"""SELECT status, COUNT(*) n, COALESCE(SUM(valor_total),0) v
                    FROM dp_pca_cobertura WHERE {where} GROUP BY status""", args).fetchall()
            linhas = conn.execute(
                f"""SELECT {','.join(_COLS_COB)} FROM dp_pca_cobertura WHERE {where}
                    ORDER BY data_desejada, valor_total DESC LIMIT ? OFFSET ?""",
                args + [f["por_pagina"], (f["pagina"] - 1) * f["por_pagina"]]).fetchall()
            card = _resumo_com_contrato_nosso(conn, f)
            meta = _meta(conn)
        except sqlite3.OperationalError:
            total, resumo, linhas, meta = 0, [], [], {}
            card = {"itens": 0, "valor": 0.0,
                    "variantes": {s: {"itens": 0, "valor": 0.0} for s in COM_CONTRATO}}
    finally:
        conn.close()
    resumo_d = {r[0]: {"itens": int(r[1]), "valor": round(float(r[2]), 2)} for r in resumo}
    out = []
    for r in linhas:
        d = dict(zip(_COLS_COB, r))
        try:
            d["detalhe"] = json.loads(d["detalhe"] or "[]")
        except (TypeError, ValueError):
            d["detalhe"] = []
        out.append(d)
    avisos = []
    if meta.get("desatualizado"):
        avisos.append("cruzamento desatualizado: contratos ou PCA mudaram depois da última reconstrução")
    if not meta:
        avisos.append("cruzamento ainda não foi construído; use o botão Recalcular")
    return {"filtros": f, "total": int(total), "pagina": f["pagina"], "por_pagina": f["por_pagina"],
            "linhas": out, "resumo": resumo_d, "com_contrato_nosso": card,
            "meta": meta, "avisos": avisos}


def consultar_risco(db, filtros: dict | None = None) -> dict:
    f = _filtros(filtros)
    conn = db.get_connection()
    try:
        sql, args = ["ano=?"], [f["ano"]]
        if f["uf"]:
            sql.append("uf IN (%s)" % ",".join("?" * len(f["uf"])))
            args += f["uf"]
        if f["molecula"]:
            sql.append("(" + " OR ".join("instr('|'||molecula||'|', '|'||?||'|')>0" for _ in f["molecula"]) + ")")
            args += f["molecula"]
        if f["laboratorio"]:
            sql.append("laboratorio LIKE ?")
            args.append(f"%{f['laboratorio']}%")
        if f["modalidade"]:
            sql.append("modalidade_grupo IN (%s)" % ",".join("?" * len(f["modalidade"])))
            args += f["modalidade"]
        where_base, args_base = " AND ".join(sql), list(args)
        if f["status_risco"]:
            sql.append("status_risco IN (%s)" % ",".join("?" * len(f["status_risco"])))
            args += f["status_risco"]
        where = " AND ".join(sql)
        try:
            # O resumo dos cards é o universo todo (sem o filtro de status);
            # só a tabela/paginação respeita o filtro.
            resumo_rows = conn.execute(
                f"""SELECT status_risco, COUNT(*), COALESCE(SUM(saldo_valor),0)
                    FROM dp_pca_sem_plano WHERE {where_base} GROUP BY status_risco""",
                args_base).fetchall()
            linhas = conn.execute(
                f"""SELECT {','.join(_COLS_RISCO)} FROM dp_pca_sem_plano WHERE {where}
                    ORDER BY saldo_valor DESC LIMIT ? OFFSET ?""",
                args + [f["por_pagina"], (f["pagina"] - 1) * f["por_pagina"]]).fetchall()
            meta = _meta(conn)
        except sqlite3.OperationalError:
            resumo_rows, linhas, meta = [], [], {}
    finally:
        conn.close()
    resumo = {r[0]: {"contratos": int(r[1]), "valor": round(float(r[2]), 2)} for r in resumo_rows}
    selecionados = set(f["status_risco"])
    total = sum(x["contratos"] for k, x in resumo.items()
                if not selecionados or k in selecionados)
    valor = sum(x["valor"] for k, x in resumo.items()
                if not selecionados or k in selecionados)
    risco = resumo.get(RISCO_SEM_PLANO, {"contratos": 0, "valor": 0})
    return {"filtros": f, "total": total, "valor": round(valor, 2),
            "risco_total": risco["contratos"], "risco_valor": risco["valor"],
            "resumo": resumo, "pagina": f["pagina"], "por_pagina": f["por_pagina"],
            "linhas": [dict(zip(_COLS_RISCO, r)) for r in linhas], "meta": meta,
            "avisos": (["cruzamento desatualizado"] if meta.get("desatualizado") else [])}


def meta(db) -> dict:
    conn = db.get_connection()
    try:
        return _meta(conn)
    finally:
        conn.close()
