"""
pncp_api.py — Cliente para as APIs do PNCP (Portal Nacional de Contratações Públicas)
======================================================================================

Este módulo foi reescrito a partir de testes empíricos feitos direto contra a API
do PNCP em 2026-07-27. As decisões de implementação abaixo NÃO são suposições —
cada uma corrige um comportamento verificado da API:

  1. `tipos_documento` repetido na querystring NÃO faz OR. A API honra apenas a
     ÚLTIMA ocorrência. Enviar ["edital","ata","contrato"] retornava só contratos.
     → Fazemos UMA requisição por tipo de documento.

  2. NÃO existe filtro de data no lado do servidor. Todos os nomes de parâmetro
     testados (data_publicacao_pncp_inicial, data_pub_inicial, dataInicial, ...)
     são silenciosamente ignorados.
     → `ordenacao=-data` ordena por publicação DESC, o que permite parar de
       paginar assim que os resultados ficam mais antigos que `date_start`.

  3. `tam_pagina` aceita até 1000 (o app antigo usava 50).
     Paginação profunda é limitada a ~10.000 registros (pagina*tam_pagina).

  4. Dispensas Eletrônicas JÁ VÊM dentro de `tipos_documento=edital`.
     A antiga varredura via /consulta/v1/contratacoes/publicacao lia apenas a
     página 1 de ~1.985 páginas (cobertura de 0,05%), com sleep de 2s por bloco.
     → Removida por completo.

  5. `tipos_documento` válidos: edital, ata, contrato. Os valores
     "empenho", "pca", "dispensa" e "instrumentocobranca" retornam sempre 0.
     ATENÇÃO: isso NÃO significa que empenhos não sejam pesquisáveis. Eles vêm
     dentro de `tipos_documento=contrato`, identificados por
     `tipo_contrato_nome == "Empenho"` (numa amostra de 500 contratos de
     "medicamento", 205 eram empenhos).

  8. Tipo de documento e modalidade são EIXOS INDEPENDENTES:
       - `document_type`         → edital | ata | contrato
       - `tipo_contrato_nome`    → Empenho | Contrato (termo inicial) | Outros
       - `modalidade_licitacao_nome` → Pregão - Eletrônico | Dispensa |
         Inexigibilidade | Credenciamento | Concorrência | Pregão - Presencial
     Existe "Ata de um Pregão" e "Empenho de uma Dispensa", então filtrar os
     dois numa lista única produziria resultado errado.

  6. Identificador do órgão colocado no `q` funciona como filtro AND real:
     CNPJ (com ou sem máscara), código UASG e nome do órgão. O casamento é
     fuzzy, então aplicamos um pós-filtro estrito.

  7. A busca do PNCP INDEXA OS ITENS (produtos) do edital, não apenas o texto
     do objeto. Numa amostra de 200 resultados para "dipirona", apenas 2
     citavam o medicamento na descrição — os outros 198 diziam coisas como
     "Aquisição de medicamentos diversos", e a inspeção item a item confirmou
     que todos continham dipirona na lista de produtos.
     → Exigir a palavra-chave na descrição descartaria ~99% das oportunidades
       reais. Por isso o modo padrão (`MatchMode.AMPLO`) confia na relevância
       da API, e a confirmação item a item é opcional (`MatchMode.ITENS`).

  9. O fornecedor vencedor e o preço homologado existem, mas em endpoints de
     detalhe que a busca não devolve:
       - `/itens/{n}/resultados` → CNPJ e razão social do vencedor, quantidade
         homologada, valor unitário homologado, porte da empresa
       - `/contratos/{ano}/{seq}` → fornecedor do contrato/empenho e vigência
     Custam 1 a 2 requisições por resultado, então são opcionais.

 10. Paginação de `/orgaos/{cnpj}/compras/{ano}/{seq}/itens` e `/atas`
     (validado ao vivo em 2026-09-01, chave 05461142000170-2026-52):
       - `/itens` devolve uma LISTA PURA — sem `totalRegistros`/`totalPaginas`.
         `pagina=2` funciona (página 1 com 100 → página 2 com 45). O servidor
         aceita `tamanhoPagina` até 5000, mas devolve no máximo o total real
         da contratação (145 idênticos em 200/500/1000/2000/5000) — não existe
         teto de servidor observável; listas longas precisam do laço.
       - `/atas` devolve um DICT com `data`, `totalRegistros` e
         `totalPaginas`; `pagina` fora do total responde HTTP 400 (fora do
         range NÃO é erro — é sinal de fim da coleção).
       - A condição de parada, então, é POR TOTAL nas atas e POR PÁGINA
         MENOR que a pedida nos itens (ver `coletar_paginado`). O tamanho de
         página padrão é 500 (conservador; 5000 validado) — o anti-padrão
         era pedir 100 SEM laço, não o tamanho em si.
"""

from __future__ import annotations

import logging
import json
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Any, Callable, Iterable, Literal, Sequence

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

# ── Régua única da conferência (D4, 04/09/2026) ──────────────────────────────
# O cliente do monitor passa a usar a MESMA função que a varredura da aba
# Prospecção (`bate_grupo_tolerante` sobre `grupos_de_termos` — a terceira
# cópia da regra, aqui dentro, tinha os três defeitos da conferência: D1 item
# mudo, D2 grafia GOVITECAN×GOVITECANA, D3 combinação `;`/`+`).
#
# Import atrasado de PROPÓSITO, dentro da função que o usa: `services` importa
# `pncp_api` no bootstrap (reaproveita o cliente), e um import no topo criaria
# um CICLO (pncp_api → services.pncp_service → pncp_api) — o módulo parcial
# ainda não teria `ITENS_PAGE_SIZE`. O custo é uma resolução de módulo por
# tarefa de `enrich_with_itens`, irrelevante frente às requisições HTTP.
def _grupos_tolerantes():
    """(grupos_de_uma_molecula, bate_grupo_tolerante) ou (None, None) sem o
    projeto. `grupos_de_uma_molecula` (não `grupos_de_termos`): o _keyword do
    MatchMode.ITENS é UMA molécula vinda do vocabulário — a vírgula é parte
    do nome ("VACINA DENGUE 1, 2, 3 E 4"), não separador de lista."""
    try:
        from services.pncp_service import (  # import atrasado: evita ciclo
            grupos_de_uma_molecula, bate_grupo_tolerante)
        return grupos_de_uma_molecula, bate_grupo_tolerante
    except Exception:  # pragma: no cover - monitor instalado isolado
        return None, None

def _item_nao_e_medicamento():
    """`item_nao_e_medicamento` (régua única, 09/12/2026) ou None sem o projeto.
    Import atrasado pelo mesmo motivo de `_grupos_tolerantes` (ciclo)."""
    try:
        from services.item_nao_medicamento import item_nao_e_medicamento
        return item_nao_e_medicamento
    except Exception:  # pragma: no cover - monitor instalado isolado
        return None

# ── Constantes verificadas contra a API ──────────────────────────────────────
DEFAULT_TIMEOUT = 30
DEFAULT_MAX_RETRIES = 3

#: Máximo aceito por `tam_pagina` na /api/search/.
#: Verificado em 2026-08-28: HTTP 200 com 1000 itens de 240.305 totais
#: (consulta q=medicamento, tipos_documento=edital). Metade das requisições
#: de paginação em relação ao 500 que o app antigo usava.
SEARCH_PAGE_SIZE = 1000
#: A API rejeita (HTTP 400) offsets acima de ~10.000 registros.
SEARCH_MAX_OFFSET = 10_000
#: Máximo aceito por `tamanhoPagina` na /api/consulta/ (testado: 100 → 400).
CONSULTA_PAGE_SIZE = 50

#: Tamanho de página das listas de itens/atas (`tamanhoPagina`).
#: Validado ao vivo em 2026-09-01: 5000 aceito pelo servidor. 500 é escolha
#: conservadora (a maioria das contratações resolve em 1 requisição; o laço
#: cobre as que passam) — não é limite da API, e o laço+guarda continuam
#: obrigatórios para qualquer valor.
ITENS_PAGE_SIZE = 500
#: Teto de páginas por coleção (defesa contra fonte de terceiro com bug de
#: paginação — nunca laço infinito). 10 × 500 = 5.000 itens por contratação.
#: Ao atingir, `coletar_paginado` sinaliza `truncado=True` (log + flag).
ITENS_MAX_PAGINAS = 10

#: Tipos de documento realmente suportados pela /api/search/.
TIPOS_DOCUMENTO_VALIDOS = ("edital", "ata", "contrato")

#: Categorias apresentadas ao usuário. "Empenho" não é um `tipos_documento`
#: da API — é um contrato cujo `tipo_contrato_nome` é "Empenho".
CATEGORIAS = ("Edital", "Ata", "Contrato", "Empenho")

#: Modalidades observadas na API (eixo independente da categoria acima).
MODALIDADES = (
    "Pregão - Eletrônico",
    "Pregão - Presencial",
    "Dispensa",
    "Inexigibilidade",
    "Credenciamento",
    "Concorrência - Eletrônica",
    "Concorrência - Presencial",
    "Manifestação de Interesse",
    "Leilão - Eletrônico",
    "Diálogo Competitivo",
)

TipoDocumento = Literal["edital", "ata", "contrato"]
TipoIdentificador = Literal["cnpj", "uasg", "nome"]


class MatchMode(str, Enum):
    """Como decidir se um resultado realmente interessa.

    AMPLO   Confia na relevância da API do PNCP, que indexa os itens (produtos)
            do edital. Máxima cobertura — é o comportamento correto para
            prospecção, porque a maioria dos editais de medicamento tem objeto
            genérico ("aquisição de medicamentos diversos").

    ITENS   Baixa a lista de itens de cada resultado e mantém só os que contêm
            de fato a palavra-chave. Máxima precisão, e traz de brinde
            quantidade, unidade e preço unitário estimado do produto.
            Custa 1 requisição extra por resultado (paralelizadas).

    TEXTO   Exige a palavra-chave no objeto/título. Rápido e restritivo demais
            para prospecção; útil quando se procura um termo literal.
    """

    AMPLO = "amplo"
    ITENS = "itens"
    TEXTO = "texto"


# ── Helpers de texto ─────────────────────────────────────────────────────────

def strip_accents(text: str) -> str:
    """Remove acentuação, preservando as letras base ('ÁCIDO' → 'ACIDO')."""
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalize(text: Any) -> str:
    """Normaliza para comparação: sem acento, maiúsculo, espaços colapsados."""
    if text is None:
        return ""
    return re.sub(r"\s+", " ", strip_accents(str(text)).upper()).strip()


def only_digits(text: Any) -> str:
    return re.sub(r"[^0-9]", "", str(text or ""))


def _num(value: Any) -> float:
    """Converte para float sem levantar exceção."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def categoria_do_item(item: dict) -> str:
    """Categoria apresentável: Edital, Ata, Contrato ou Empenho.

    Empenho é um contrato com `tipo_contrato_nome == "Empenho"` — a API não o
    expõe como tipo de documento próprio.
    """
    tipo = (item.get("_tipo_documento") or item.get("document_type") or "").lower()
    if tipo == "contrato":
        rotulo = normalize(item.get("tipo_contrato_nome"))
        if "EMPENHO" in rotulo:
            return "Empenho"
        return "Contrato"
    return {"edital": "Edital", "ata": "Ata"}.get(tipo, tipo.capitalize() or "—")


def format_cnpj(raw: Any) -> str:
    """Formata como XX.XXX.XXX/XXXX-XX; devolve a entrada se não for CNPJ."""
    d = only_digits(raw)
    if len(d) != 14:
        return str(raw or "")
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def is_valid_cnpj(raw: Any) -> bool:
    """Valida os dois dígitos verificadores do CNPJ (módulo 11)."""
    d = only_digits(raw)
    if len(d) != 14 or d == d[0] * 14:
        return False

    def check(digits: str, weights: Sequence[int]) -> int:
        total = sum(int(n) * w for n, w in zip(digits, weights))
        rest = total % 11
        return 0 if rest < 2 else 11 - rest

    w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    w2 = [6] + w1
    return check(d[:12], w1) == int(d[12]) and check(d[:13], w2) == int(d[13])


# ── Identificador do órgão ───────────────────────────────────────────────────

@dataclass(frozen=True)
class OrgIdentifier:
    """Um jeito de identificar quem publicou a licitação.

    O usuário pode informar CNPJ, código UASG ou o nome do órgão/unidade.
    O tipo é detectado automaticamente por `parse`.
    """

    raw: str
    kind: TipoIdentificador
    value: str

    @classmethod
    def parse(cls, raw: str) -> "OrgIdentifier":
        raw = (raw or "").strip()
        digits = only_digits(raw)
        # Só é CNPJ se a entrada for essencialmente numérica/mascarada.
        somente_numerico = bool(re.fullmatch(r"[0-9./\- ]+", raw)) if raw else False

        if somente_numerico and len(digits) == 14:
            return cls(raw=raw, kind="cnpj", value=digits)
        if somente_numerico and 4 <= len(digits) <= 9:
            return cls(raw=raw, kind="uasg", value=digits)
        return cls(raw=raw, kind="nome", value=normalize(raw))

    @property
    def query_term(self) -> str:
        """Termo a ser injetado no parâmetro `q` da busca."""
        if self.kind == "cnpj":
            return format_cnpj(self.value)
        return self.raw.strip()

    @property
    def label(self) -> str:
        if self.kind == "cnpj":
            return f"CNPJ {format_cnpj(self.value)}"
        if self.kind == "uasg":
            return f"UASG {self.value}"
        return f'"{self.raw.strip()}"'

    def matches(self, item: dict) -> bool:
        """Pós-filtro estrito — a busca do PNCP é fuzzy e traz vizinhos."""
        if self.kind == "cnpj":
            return only_digits(item.get("orgao_cnpj")) == self.value
        if self.kind == "uasg":
            return only_digits(item.get("unidade_codigo")) == self.value
        alvo = self.value
        return any(
            alvo in normalize(item.get(campo))
            for campo in ("orgao_nome", "unidade_nome", "orgao_subrogado_nome")
        )

    def is_valid(self) -> tuple[bool, str]:
        """Retorna (ok, mensagem_de_erro)."""
        if not self.raw.strip():
            return False, "Identificador vazio."
        if self.kind == "cnpj" and not is_valid_cnpj(self.value):
            return False, f"CNPJ {format_cnpj(self.value)} tem dígito verificador inválido."
        if self.kind == "nome" and len(self.value) < 4:
            return False, f'"{self.raw}" é curto demais para uma busca por nome.'
        return True, ""


# ── Configuração da busca ────────────────────────────────────────────────────

@dataclass
class SearchConfig:
    """Parâmetros de uma sessão de busca."""

    keywords: list[str] = field(default_factory=list)
    identifiers: list[OrgIdentifier] = field(default_factory=list)
    date_start: str = ""
    date_end: str = ""
    tipos_documento: tuple[TipoDocumento, ...] = ("edital",)
    #: Ver `MatchMode`. AMPLO é o padrão correto para prospecção.
    match_mode: MatchMode = MatchMode.AMPLO
    #: Categorias a manter (Edital/Ata/Contrato/Empenho). Vazio = todas.
    categorias: tuple[str, ...] = ()
    #: Modalidades a manter (Pregão, Dispensa…). Vazio = todas.
    modalidades: tuple[str, ...] = ()
    #: Busca fornecedor vencedor e preço homologado (1-2 requisições por item).
    incluir_vencedor: bool = False
    incluir_empenhos: bool = False
    ufs: list[str] = field(default_factory=list)
    #: Teto de segurança de registros varridos por (keyword × identificador × tipo).
    max_records: int = 5_000
    #: Requisições HTTP simultâneas.
    max_workers: int = 6

    @classmethod
    def from_defaults(cls) -> "SearchConfig":
        hoje = date.today()
        return cls(
            date_start=hoje.replace(day=1).isoformat(),
            date_end=hoje.isoformat(),
        )

    @classmethod
    def parse_identifiers(cls, texto: str) -> list[OrgIdentifier]:
        """Converte texto livre (um por linha, ou separado por ';') em identificadores."""
        partes = re.split(r"[\n;]+", texto or "")
        vistos: set[tuple[str, str]] = set()
        saida: list[OrgIdentifier] = []
        for p in partes:
            p = p.strip()
            if not p:
                continue
            ident = OrgIdentifier.parse(p)
            chave = (ident.kind, ident.value)
            if chave not in vistos:
                vistos.add(chave)
                saida.append(ident)
        return saida

    @staticmethod
    def tipos_para_categorias(categorias: Sequence[str]) -> tuple[TipoDocumento, ...]:
        """Traduz categorias da interface em `tipos_documento` da API.

        'Empenho' e 'Contrato' compartilham o mesmo tipo (`contrato`); a
        distinção entre eles acontece no pós-filtro, por `tipo_contrato_nome`.
        """
        mapa = {
            "edital": "edital",
            "ata": "ata",
            "contrato": "contrato",
            "empenho": "contrato",
        }
        tipos = {mapa[c.lower()] for c in categorias if c.lower() in mapa}
        return tuple(t for t in TIPOS_DOCUMENTO_VALIDOS if t in tipos)

    def date_start_dt(self) -> datetime:
        return _to_dt(self.date_start) or datetime.min

    def date_end_dt(self) -> datetime:
        dt = _to_dt(self.date_end)
        return dt.replace(hour=23, minute=59, second=59) if dt else datetime.max


_DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
    "%Y%m%d",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
)


def _to_dt(value: Any) -> datetime | None:
    """Converte str/date/datetime em datetime naive. Nunca levanta exceção."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)

    texto = str(value).strip()
    if not texto:
        return None

    # Caminho rápido: ISO 8601, com ou sem timezone.
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        pass

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(texto, fmt)
        except ValueError:
            continue
    return None


# ── Progresso ────────────────────────────────────────────────────────────────

#: Pausa antes de repetir uma página recusada (HTTP 403/429). A recusa do
#: PNCP vem em rajada (proteção contra excesso de chamadas) e passa em
#: segundos; repetir na hora só gera outra recusa.
PAUSA_RECUSA_S = 8.0


class BuscaIncompleta(requests.RequestException):
    """Alguma combinação da busca não respondeu (403, 429 após a nova
    tentativa, rede, tarefa cancelada por degradação).

    Varredura de 30/10/2026: antes o `_run_query` engolia a falha e devolvia
    lista vazia — o chamador não tinha como distinguir "a fonte recusou" de
    "varrido e nada encontrado", e os Cruzamentos gravavam SEM_REGISTRO por
    cima de uma recusa (regra do silêncio da fonte). Subclasse de
    RequestException de propósito: todos os chamadores já tratam essa
    exceção como falha da busca (registram erro / abortam a rodada).
    """

    def __init__(self, falhas: list[str], parciais: int = 0) -> None:
        self.falhas = list(falhas)
        self.parciais = parciais
        resumo = "; ".join(self.falhas[:5]) + (" ..." if len(self.falhas) > 5 else "")
        super().__init__(
            f"Busca incompleta — {len(self.falhas)} consulta(s) sem resposta do PNCP "
            f"(nada foi considerado 'sem registro'): {resumo}")


class FalhaLeituraPNCP(requests.RequestException):
    """O PNCP não respondeu de forma válida à leitura dos itens de uma compra,
    do resultado de um item ou do detalhe de um contrato (rede, timeout, 5xx,
    403, 429, 404, JSON ilegível, página do meio sem resposta).

    ADICIONADO em 05/12/2026 (item 9 dos riscos): `listar_itens`,
    `listar_resultados_item` e `detalhar_contrato` devolviam vazio tanto na
    falha quanto na resposta válida vazia (204), e a varredura dos
    Cruzamentos gravava "sem itens"/"sem vencedor" por cima do que já
    estava conferido. Só quem pede `levantar=True` recebe esta exceção; sem
    o parâmetro, a falha continua virando vazio, como antes. Subclasse de
    RequestException pelo mesmo motivo da `BuscaIncompleta`.
    """


class ProgressReporter:
    """Coleta progresso das threads e o entrega apenas na thread principal.

    O callback normalmente desenha na interface (Streamlit), e frameworks de UI
    não aceitam ser chamados de threads secundárias — o Streamlit reclama com
    'missing ScriptRunContext!' a cada chamada. Por isso as workers apenas
    empilham mensagens aqui, e quem as consome é o laço principal de `search`,
    através de `drain()`.
    """

    def __init__(self, callback: Callable[[str, int, int], None] | None, total: int) -> None:
        self._callback = callback
        self._total = max(total, 1)
        self._done = 0
        self._found = 0
        self._ultima_mensagem = ""
        self._lock = threading.Lock()
        #: Consultas que não responderam — `search` levanta BuscaIncompleta.
        self.falhas: list[str] = []

    def registrar_falha(self, descricao: str) -> None:
        with self._lock:
            self.falhas.append(descricao)

    def step(self, mensagem: str, novos: int = 0, concluiu_tarefa: bool = False) -> None:
        """Chamado pelas workers. Nunca toca na interface."""
        with self._lock:
            if concluiu_tarefa:
                self._done += 1
            self._found += novos
            self._ultima_mensagem = mensagem

    def drain(self) -> None:
        """Chamado só pela thread principal: repassa o estado atual à interface."""
        if not self._callback:
            return
        with self._lock:
            mensagem, done, total, found = (
                self._ultima_mensagem, self._done, self._total, self._found
            )
        if not mensagem:
            return
        try:
            self._callback(f"{mensagem} — {found} resultado(s)", done, total)
        except Exception:  # nunca deixar a UI derrubar a busca
            logger.debug("progress_callback falhou", exc_info=True)


# ── Cliente ──────────────────────────────────────────────────────────────────

#: Chamada de página única de uma coleção paginada do PNCP. Devolve
#: `(pagina, total)` — `pagina` como o cliente monta (dict DTO ou lista);
#: `total` como a API informa (int) ou -1 quando a resposta NÃO traz total.
PaginaCall = Callable[[int, int], tuple[Any, int]]


def coletar_paginado(
    chamar: PaginaCall,
    url: str,
    tamanho_pagina: int = ITENS_PAGE_SIZE,
    max_paginas: int = ITENS_MAX_PAGINAS,
) -> tuple[list[dict], bool]:
    """GUARDA DE MÉTODO — toda coleção paginada passa por aqui (T2.5.1).

    A regra que fica é maior que o bug do teto de 100: **uma coleção cujo
    tamanho é exatamente igual ao `tamanhoPagina` pedido JAMAIS é tratada
    como completa** (a assinatura estatística do truncamento: distribuição
    natural não tem teto exato).

    Regras de parada, conforme o contrato real validado em 2026-09-01
    (nota 10 do cabeçalho):

      · `total >= 0` (dict com totalRegistros/totalPaginas — /atas): páginas
        até o total informado. A guarda também vale aqui: se a última página
        vier cheia e o total disser que acabou, o total vence, mas um
        `len == tamanho_pagina` na última página sinaliza truncado (defesa
        em profundidade contra total mentiroso).
      · `total < 0` (lista pura — /itens): para quando uma página vier
        MENOR que a pedida. Página cheia ⇒ há mais (a guarda).
        Um HTTP 400 fora do range NÃO é erro — é fim de coleção: devolve o
        que já foi acumulado (o servidor rejeita página além do total).
      · Teto de páginas (`max_paginas`): nunca laço infinito contra fonte de
        terceiro. Ao bater, `logger.warning` + `truncado=True` — o chamador
        decide o destino da flag; nunca parada silenciosa.

    Devolve `(lista_acumulada, truncado)`. Em falha de rede/HTTP na página 1
    (≠ 400 fora do range), devolve `([], False)` — o mesmo "[] em qualquer
    falha" que `listar_itens` sempre teve.
    """
    acumulado: list[dict] = []
    for pagina in range(1, max_paginas + 1):
        try:
            corpo, total = chamar(pagina, tamanho_pagina)
        except Exception as e:
            if not acumulado:
                return [], False
            logger.warning("Página %s de %s falhou (%s) — devolvendo %s itens "
                           "acumulados (T2.5.1).", pagina, url, e, len(acumulado))
            return acumulado, True
        if corpo is None:
            # HTTP ≠ 200 (exceto 400 fora do range, tratado dentro de chamar).
            if not acumulado:
                return [], False
            logger.warning("Fim de %s: página %s veio sem corpo após %s itens "
                           "acumulados (T2.5.1).", url, pagina, len(acumulado))
            return acumulado, True
        if total < 0:
            # Lista pura (itens): página cheia ⇒ há mais; menor ⇒ acabou.
            if len(corpo) < tamanho_pagina:
                return acumulado + corpo, False
        else:
            # Dict com total (atas): para assim que o acumulado cobre o total.
            acumulado += corpo
            if len(acumulado) >= total:
                return acumulado, len(corpo) >= tamanho_pagina
            continue
        acumulado += corpo
        if len(acumulado) >= max_paginas * tamanho_pagina:
            break
    # Bateu no teto de páginas com a última página cheia — há mais e não
    # fomos buscar. NUNCA silencioso.
    logger.warning("Coleção %s TRUNCADA no teto de %s páginas: %s itens "
                   "acumulados (T2.5.1).", url, max_paginas, len(acumulado))
    return acumulado, True


class PNCPClient:
    """Cliente HTTP para as APIs de Busca e de Consulta do PNCP.

    Exemplo:

        client = PNCPClient()
        config = SearchConfig(
            keywords=["DIPIRONA"],
            identifiers=SearchConfig.parse_identifiers("26.989.715/0001-02"),
            date_start="2026-01-01",
            date_end="2026-07-27",
            tipos_documento=("edital", "ata"),
        )
        itens = client.search(config)
        df = client.to_dataframe(itens)
    """

    SEARCH_BASE = "https://pncp.gov.br/api/search"
    CONSULTA_BASE = "https://pncp.gov.br/api/consulta/v1"
    #: Itens (produtos) ficam sob /api/pncp/v1, não sob /api/consulta/v1.
    PNCP_BASE = "https://pncp.gov.br/api/pncp/v1"
    PORTAL_BASE = "https://pncp.gov.br"

    def __init__(
        self,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        pool_size: int = 12,
        itens_provider: Callable[[str, Any, Any, dict | None], list[dict]] | None = None,
    ) -> None:
        self.timeout = timeout
        self.session = self._build_session(max_retries, pool_size)
        #: Gancho opcional para `listar_itens` (ex.: cache com banco). O
        #: cliente continua SEM dependência de banco — só chama um callable.
        #: Assinatura: (cnpj, ano, sequencial, contexto=None) -> list[dict].
        #: `contexto` é o item da busca quando disponível (o provider com
        #: cache usa para decidir a política de TTL).
        self._itens_provider = itens_provider
        #: Falhas HTTP consecutivas (timeout/erro de rede). Uma chamada
        #: bem-sucedida zera. Quando passa de `falhas_para_avisar`, o cliente
        #: fica `degrado` — a varredura pode avisar o usuário em vez de
        #: continuar queimando 30s por timeout contra um PNCP instável.
        self.falhas_consecutivas = 0
        self.falhas_para_avisar = 5

    def _registrar_falha(self) -> None:
        """Incrementa o contador de falhas consecutivas (timeout/rede)."""
        self.falhas_consecutivas += 1

    def _registrar_sucesso(self) -> None:
        """Uma chamada ok zera o contador — a API voltou a responder."""
        self.falhas_consecutivas = 0

    @property
    def degradado(self) -> bool:
        """True quando a API vem falhando em série — varredura deve avisar."""
        return self.falhas_consecutivas >= self.falhas_para_avisar

    # ── Sessão HTTP ──────────────────────────────────────────────────────

    @staticmethod
    def _build_session(retries: int, pool_size: int) -> requests.Session:
        session = requests.Session()
        session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
            "Accept-Language": "pt-BR,pt;q=0.9",
            "Referer": "https://pncp.gov.br/app/editais",
        })
        retry = Retry(
            total=retries,
            connect=retries,
            read=retries,
            backoff_factor=0.8,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET"]),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(
            max_retries=retry,
            pool_connections=pool_size,
            pool_maxsize=pool_size,
        )
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "PNCPClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── API de Busca ─────────────────────────────────────────────────────

    def search_page(
        self,
        q: str,
        tipo_documento: TipoDocumento,
        pagina: int = 1,
        tam_pagina: int = SEARCH_PAGE_SIZE,
        ufs: Sequence[str] | None = None,
    ) -> dict:
        """Uma página da /api/search/.

        IMPORTANTE: `tipo_documento` é escalar de propósito. A API honra apenas
        a última ocorrência do parâmetro quando repetido, então cada tipo exige
        sua própria requisição.
        """
        params: dict[str, Any] = {
            "q": q,
            "tipos_documento": tipo_documento,
            "ordenacao": "-data",          # publicação DESC → permite parar cedo
            "pagina": pagina,
            "tam_pagina": min(tam_pagina, 1000),
        }
        if ufs:
            # Lista → o requests serializa como parâmetro REPETIDO
            # (`ufs=SP&ufs=RJ`). A API devolve 0 quando as UFs vêm numa string
            # única separada por vírgula (`ufs=SP,RJ`) — medido em 03/09/2026:
            # 1 UF = 317 resultados; 2+ UFs em string = total=0; repetido = ok.
            params["ufs"] = list(ufs)

        try:
            resp = self.session.get(f"{self.SEARCH_BASE}/", params=params, timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json()
        except requests.RequestException:
            self._registrar_falha()
            raise
        self._registrar_sucesso()
        if not isinstance(payload, dict):
            return {"items": [], "total": 0}
        return payload

    # ── Canário de contrato ─────────────────────────────────────────────

    #: Campos que a /api/search/ precisa devolver — o contrato não documentado
    #: que todo o cliente lê (`payload.get("items")` em todas as varreduras).
    #: Verificado em 2026-08-28: consulta q=medicamento, tipos_documento=edital
    #: → HTTP 200, total=240.305, todos os campos presentes no 1º item.
    CAMPOS_CONTRATO_BUSCA = (
        "items", "total",
        "numero_controle_pncp", "data_publicacao_pncp", "orgao_cnpj",
    )

    def verificar_saude_busca(self) -> dict:
        """Canário de contrato: uma consulta da MESMA FAMÍLIA da carga real.

        CONSERTO 2 (02/09/2026, Onda 2.6): o canário consultava q=medicamento,
        tipo_documento=edital, tam_pagina=50 — uma consulta LEVE. A carga real
        é q=<molécula>, 4 tipos de documento, UFs, janela longa, tam_pagina=1000.
        A API falha SELETIVAMENTE (medido hoje: a leve respondeu HTTP 200 e a
        pesada, no mesmo minuto, ConnectionError 10054) — um canário que testa
        um contrato que a rodada não usa não é canário. Aqui a consulta tem a
        MESMA FORMA: `q` de molécula, vários tipos, UFs e janela longa (não
        precisa ser cara; precisa ser da mesma família — uma página basta).

        O critério continua sendo o CONTRATO: a estrutura (`items` lista,
        `total` int, campos presentes em pelo menos um item). Vale para os
        DOIS caminhos (prospecção e cruzamentos). `total=0` por tipo é
        legítimo (molécula sem aquele tipo de documento) — não é falha.

        Devolve {ok, total, campos_ausentes, payload_truncado, erro,
        verificada_em}. `payload_truncado` (só quando falha) existe para o
        log/estado mostrarem o que a API devolveu sem estourar a memória.
        """
        # A carga real (buscar da prospecção): q=<molécula>, tipo ESCALAR
        # (a API honra só a última ocorrência — cada tipo é uma requisição),
        # UFs. A data NÃO vai na requisição (nota 2: a API não filtra data no
        # servidor; o cliente corta por ordenacao=-data). O canário faz a
        # MESMA chamada para TODOS os tipos da carga (o `search` engole falha
        # por tipo e devolve parcial — um canário que testa 1 tipo ficaria
        # verde enquanto a rodada perde os outros, medido em 02/09: edital/ata
        # 200 e contrato/empenho ConnectionError no mesmo minuto). Exige que
        # TODOS respondam; qualquer falha (após o retry do cliente) derruba.
        # q="DIPIRONA" (não "ABATACEPTE"): a molécula de teste precisa TER
        # resultado na combinação usada — ABATACEPTE com 8 UFs filtra para 0
        # legitimamente (medido 03/09/2026: 1 UF=46, 8 UFs=0), e o canário
        # derrubava toda varredura por isso. DIPIRONA é comum em todas as UFs.
        tipos = ("edital", "ata", "contrato", "empenho")
        ufs = ("SP", "RJ", "RS", "DF", "PE", "MG", "BA", "PB")
        ausentes: list[str] = []
        erros_tipos: list[str] = []
        payloads: list[dict] = []
        for tipo in tipos:
            try:
                payload = self.search_page(
                    q="DIPIRONA", tipo_documento=tipo,
                    pagina=1, tam_pagina=50, ufs=ufs,
                )
                payloads.append(payload)
            except requests.RequestException as exc:
                erros_tipos.append(f"{tipo}: {exc}")
        if erros_tipos:
            # Algum tipo da carga falhou — a rodada estaria incompleta.
            return {"ok": False, "total": 0, "campos_ausentes": [],
                    "payload_truncado": "", "erro": "HTTP: " + "; ".join(erros_tipos),
                    "verificada_em": datetime.now().isoformat(timespec="seconds")}

        # Estrutura por tipo: `items` lista e `total` int (0 é legítimo —
        # uma molécula pode não ter ata/empenho). `total<=0` NÃO é falha de
        # contrato; era o que fazia o canário derrubar varreduras quando o
        # tipo de teste não tinha resultado (medido 03/09/2026: ABATACEPTE
        # tem 0 empenhos em qualquer UF).
        com_item = 0
        for payload in payloads:
            if not isinstance(payload, dict):
                ausentes.append("(payload não é objeto)")
                continue
            itens = payload.get("items")
            total = payload.get("total")
            if not isinstance(itens, list):
                ausentes.append("items")
            if not isinstance(total, int):
                ausentes.append("total")
            if isinstance(itens, list) and itens:
                com_item += 1
        # Os campos do contrato só podem ser validados onde há item; basta
        # UM tipo com item (a molécula pode não ter todos os tipos).
        for payload in payloads:
            itens = payload.get("items")
            if isinstance(itens, list) and itens:
                for campo in self.CAMPOS_CONTRATO_BUSCA[2:]:
                    if campo not in itens[0]:
                        ausentes.append(campo)
                break
        if com_item == 0:
            # Nenhum tipo trouxe item: ou a molécula de teste sumiu do índice
            # (mudança real) ou a API está devolvendo vazio. Sem item não dá
            # para validar os campos — falha ruidoso (o antigo "items vazia").
            ausentes.append("items (vazia em todos os tipos)")

        ok = not ausentes
        truncado = ""
        if not ok:
            try:
                truncado = json.dumps(payloads, ensure_ascii=False)[:500]
            except Exception:
                truncado = str(payloads)[:500]
        return {"ok": ok, "total": com_item, "campos_ausentes": ausentes,
                "payload_truncado": truncado,
                "erro": "" if ok else "Estrutura do contrato da /api/search/ mudou",
                "verificada_em": datetime.now().isoformat(timespec="seconds")}

    # ── Uma unidade de trabalho ──────────────────────────────────────────

    def _run_query(
        self,
        keyword: str,
        identifier: OrgIdentifier | None,
        tipo: TipoDocumento,
        config: SearchConfig,
        reporter: ProgressReporter,
    ) -> list[dict]:
        """Varre as páginas de uma combinação (keyword × identificador × tipo).

        Como os resultados vêm ordenados por data DESC, interrompemos assim que
        uma página inteira cai abaixo de `date_start` — é isso que torna a
        busca rápida mesmo em bases de dezenas de milhares de registros.
        """
        termos = [t for t in (identifier.query_term if identifier else "", keyword) if t]
        q = " ".join(termos)
        rotulo = f"{tipo} · {keyword}" + (f" · {identifier.label}" if identifier else "")

        inicio = config.date_start_dt()
        fim = config.date_end_dt()
        coletados: list[dict] = []
        pagina = 1
        repetiu_pagina = False

        while True:
            if (pagina - 1) * SEARCH_PAGE_SIZE >= min(config.max_records, SEARCH_MAX_OFFSET):
                break
            try:
                payload = self.search_page(
                    q=q, tipo_documento=tipo, pagina=pagina,
                    tam_pagina=SEARCH_PAGE_SIZE, ufs=config.ufs,
                )
            except requests.RequestException as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in (403, 429) and not repetiu_pagina:
                    # Recusa em rajada: espera e tenta UMA vez de novo.
                    repetiu_pagina = True
                    logger.info("PNCP recusou [%s] página %s (HTTP %s) — nova tentativa em %ss.",
                                rotulo, pagina, status, PAUSA_RECUSA_S)
                    time.sleep(PAUSA_RECUSA_S)
                    continue
                logger.warning("Falha em [%s] página %s: %s", rotulo, pagina, exc)
                reporter.registrar_falha(
                    f"{rotulo} pág. {pagina}: " + (f"HTTP {status}" if status else str(exc)[:80]))
                break
            repetiu_pagina = False

            itens = payload.get("items") or []
            if not itens:
                break

            todos_antigos = True
            novos = 0
            for item in itens:
                publicado = _to_dt(item.get("data_publicacao_pncp"))
                if publicado is not None and publicado >= inicio:
                    todos_antigos = False
                if not self._dentro_do_periodo(publicado, inicio, fim):
                    continue
                if identifier and not identifier.matches(item):
                    continue
                # No modo ITENS a confirmação acontece depois, em lote — aqui
                # ela custaria uma requisição por item dentro do laço.
                if config.match_mode is MatchMode.TEXTO and not self._contem_keyword(item, keyword):
                    continue
                item["_tipo_documento"] = tipo
                # Empenho x Contrato só se distinguem depois de marcar o tipo.
                if config.categorias and categoria_do_item(item) not in config.categorias:
                    continue
                if config.modalidades and item.get("modalidade_licitacao_nome") not in config.modalidades:
                    continue
                item["_keyword"] = keyword
                coletados.append(item)
                novos += 1

            reporter.step(f"🔎 {rotulo} · pág. {pagina}", novos=novos)

            # Ordenado DESC: se a página inteira ficou antes do início, acabou.
            if todos_antigos:
                break
            total = int(payload.get("total") or 0)
            if pagina * SEARCH_PAGE_SIZE >= total:
                break
            pagina += 1

        reporter.step(f"✅ {rotulo}", concluiu_tarefa=True)
        return coletados

    @staticmethod
    def _dentro_do_periodo(publicado: datetime | None, inicio: datetime, fim: datetime) -> bool:
        """Sem data de publicação o registro é descartado (antes era aceito)."""
        if publicado is None:
            return False
        return inicio <= publicado <= fim

    @staticmethod
    def _contem_keyword(item: dict, keyword: str) -> bool:
        """Confirma a palavra-chave no texto — a busca do PNCP é fuzzy."""
        alvo = normalize(keyword)
        if not alvo:
            return True
        blob = normalize(
            f"{item.get('title', '')} {item.get('description', '')} "
            f"{item.get('objetoCompra', '')}"
        )
        # Todos os tokens precisam aparecer (permite "DIPIRONA SODICA").
        return all(token in blob for token in alvo.split())

    # ── Orquestração ─────────────────────────────────────────────────────

    def search(
        self,
        config: SearchConfig,
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> list[dict]:
        """Executa a busca completa, em paralelo, e devolve itens deduplicados."""
        keywords = [k.strip() for k in config.keywords if k and k.strip()] or [""]
        identificadores: list[OrgIdentifier | None] = list(config.identifiers) or [None]
        tipos = tuple(t for t in config.tipos_documento if t in TIPOS_DOCUMENTO_VALIDOS)
        if not tipos:
            tipos = ("edital",)

        tarefas = [
            (kw, ident, tipo)
            for kw in keywords
            for ident in identificadores
            for tipo in tipos
        ]
        reporter = ProgressReporter(progress_callback, total=len(tarefas))

        resultados: list[dict] = []
        vistos: set[str] = set()

        with ThreadPoolExecutor(max_workers=max(1, config.max_workers)) as pool:
            futuros = {
                pool.submit(self._run_query, kw, ident, tipo, config, reporter): (kw, ident, tipo)
                for kw, ident, tipo in tarefas
            }
            pendentes = set(futuros)
            while pendentes:
                # Timeout curto: a interface é atualizada em ritmo constante,
                # sempre a partir desta thread (a principal).
                concluidos, pendentes = wait(pendentes, timeout=0.25)
                reporter.drain()
                for futuro in concluidos:
                    try:
                        itens = futuro.result()
                    except Exception as exc:
                        logger.exception("Tarefa de busca falhou: %s", futuros[futuro])
                        reporter.registrar_falha(f"{futuros[futuro][0]}: {exc}"[:120])
                        continue
                    for item in itens:
                        chave = self.build_item_id(item)
                        if chave in vistos:
                            continue
                        vistos.add(chave)
                        resultados.append(item)
                # API degradada (timeouts/erros em série): cancela o resto e
                # devolve o parcial — o `varrer` aborta com aviso em vez de
                # queimar minutos em retries contra um PNCP instável.
                if self.degradado and pendentes:
                    for f in pendentes:
                        f.cancel()
                    reporter.registrar_falha(
                        f"{len(pendentes)} consulta(s) canceladas — API degradada "
                        f"({self.falhas_consecutivas} falhas seguidas)")
                    logger.warning(
                        "Busca ABORTADA por degradação da API (%s falhas "
                        "consecutivas) — devolvendo %s resultado(s) parciais.",
                        self.falhas_consecutivas, len(resultados))
                    break

        if reporter.falhas:
            # Devolver o parcial como se fosse completo é o que fazia uma
            # recusa virar "sem registro". Quem chama decide: registrar erro
            # do par (Cruzamentos) ou abortar a rodada (Prospecção).
            raise BuscaIncompleta(reporter.falhas, parciais=len(resultados))

        if config.match_mode is MatchMode.ITENS:
            resultados = self.enrich_with_itens(resultados, config, reporter)

        if config.incluir_vencedor:
            # Editais/atas precisam dos itens carregados para chegar ao vencedor.
            precisa_itens = [
                i for i in resultados
                if categoria_do_item(i) not in ("Contrato", "Empenho") and "_itens" not in i
            ]
            if precisa_itens:
                self.enrich_with_itens(precisa_itens, config, reporter)
            self.enrich_with_vencedor(resultados, config, reporter)

        if config.incluir_empenhos:
            self.enrich_with_empenhos(resultados, reporter)

        resultados.sort(
            key=lambda i: _to_dt(i.get("data_publicacao_pncp")) or datetime.min,
            reverse=True,
        )
        return resultados

    # Alias de compatibilidade com a versão anterior.
    search_comprehensive = search

    @staticmethod
    def build_item_id(item: dict) -> str:
        """Chave de deduplicação estável entre os formatos de busca e consulta."""
        controle = item.get("numero_controle_pncp") or item.get("numeroControlePNCP")
        if controle:
            return str(controle)
        cnpj = only_digits(
            item.get("orgao_cnpj") or (item.get("orgaoEntidade") or {}).get("cnpj")
        )
        ano = item.get("ano") or item.get("anoCompra") or ""
        seq = (
            item.get("numero_sequencial")
            or item.get("sequencialCompra")
            or item.get("numero")
            or ""
        )
        tipo = item.get("_tipo_documento") or item.get("document_type") or ""
        return f"{tipo}|{cnpj}|{ano}|{seq}"

    # ── Itens (produtos) da contratação ──────────────────────────────────

    def listar_itens(self, cnpj: str, ano: Any, sequencial: Any,
                     contexto: dict | None = None,
                     levantar: bool = False) -> list[dict]:
        """Itens (produtos) de uma contratação. Devolve [] em qualquer falha.

        É este endpoint que revela o que de fato está sendo comprado: a busca
        do PNCP indexa estas descrições, mas não as devolve no resultado.

        Com `itens_provider` injetado (cache persistente — T2.1), a decisão
        passa para ele; o cliente continua sem banco, só chama um callable.
        `contexto` é o item da busca quando disponível — o provider usa para
        a política de TTL (encerramento de proposta).

        `levantar=True` (05/12/2026, item 9 dos riscos): a falha vira
        `FalhaLeituraPNCP` em vez de [] — inclusive erro do provider (ex.:
        banco travado ao ler o cache). Aí [] só quer dizer "o PNCP respondeu
        que não há itens".
        """
        if self._itens_provider is not None:
            try:
                return self._itens_provider(cnpj, ano, sequencial, contexto) or []
            except Exception as e:
                if not levantar:
                    return []
                if isinstance(e, FalhaLeituraPNCP):
                    raise
                raise FalhaLeituraPNCP(
                    f"Itens de {cnpj}/{ano}/{sequencial}: {e}") from e
        if levantar:
            return self._listar_itens_http_com_flag(
                cnpj, ano, sequencial, levantar=True)[0]
        return self._listar_itens_http(cnpj, ano, sequencial)

    def _listar_itens_http(self, cnpj: str, ano: Any, sequencial: Any) -> list[dict]:
        """Caminho HTTP puro de `listar_itens` — o fallback do provider.

        Existe separado para o provider com cache poder chamar a rede SEM
        passar de novo pelo gancho (evita recursão).

        T2.5.1: paginação real. A API devolve LISTA PURA sem totais (nota 10
        do cabeçalho), então a parada é por página menor que a pedida, via
        `coletar_paginado`. Nenhuma contratação pode voltar truncada sem o
        sistema saber. A flag de truncamento fica na variante
        `_listar_itens_http_com_flag` (o provider usa); esta mantém o
        contrato antigo de devolver só a lista.
        """
        return self._listar_itens_http_com_flag(cnpj, ano, sequencial)[0]

    def _listar_itens_http_com_flag(
        self, cnpj: str, ano: Any, sequencial: Any,
        tamanho: int = ITENS_PAGE_SIZE, max_paginas: int = ITENS_MAX_PAGINAS,
        levantar: bool = False,
    ) -> tuple[list[dict], bool]:
        """`_listar_itens_http` com a flag de truncamento (T2.5.1).

        Devolve `(itens, truncado)` — `truncado=True` quando a coleção bateu
        no teto de páginas (nunca parada silenciosa). É o que o provider de
        cache precisa para marcar `suspeita_truncagem` (T2.5.2).

        `levantar=True` (05/12/2026, item 9 dos riscos): página sem resposta
        válida (rede, timeout, 5xx, 403, 429, 404, JSON ilegível) levanta
        `FalhaLeituraPNCP`, na 1ª página e também no meio da coleção — lista
        parcial não é a lista da compra. Continuam valendo como resposta o
        200, o 204 e o 400 de página além do fim (nota 10).
        """
        cnpj_limpo = only_digits(cnpj)
        if len(cnpj_limpo) != 14 or ano in (None, "") or sequencial in (None, ""):
            return [], False
        url = f"{self.PNCP_BASE}/orgaos/{cnpj_limpo}/compras/{ano}/{sequencial}/itens"
        # Páginas sem resposta válida. `coletar_paginado` trata a página que
        # falhou como página vazia (fim da coleção), então a falha só fica
        # visível se for anotada aqui (05/12/2026).
        sem_resposta: list[int] = []

        def _pagina(pagina: int, tamanho_p: int) -> tuple[list[dict], int]:
            status = None
            try:
                resp = self.session.get(
                    url, params={"pagina": pagina, "tamanhoPagina": tamanho_p},
                    timeout=self.timeout,
                )
                status = resp.status_code
                if resp.status_code == 204:
                    # CORRIGIDO em 13/11/2026: 204 = "sem conteúdo", resposta
                    # VÁLIDA do PNCP (não é falha de rede). A API respondeu,
                    # então zera o contador de degradação.
                    self._registrar_sucesso()
                    return [], -1
                if resp.status_code >= 500 or resp.status_code in (403, 429):
                    # Servidor caindo/recusando (já após o Retry da sessão):
                    # ESTA é a falha que deve pesar na degradação.
                    self._registrar_falha()
                    corpo = None
                else:
                    corpo = resp.json() if resp.status_code == 200 else None
                    if corpo is not None:
                        self._registrar_sucesso()
            except (requests.RequestException, ValueError):
                self._registrar_falha()
                corpo = None
            except Exception:
                # Erro inesperado: `coletar_paginado` o engole na 1ª página.
                sem_resposta.append(pagina)
                raise
            if corpo is None:
                # 400 depois da 1ª página é o fim da coleção, não falha.
                if not (status == 400 and pagina > 1):
                    sem_resposta.append(pagina)
                return [], -1
            if isinstance(corpo, dict):
                return corpo.get("data") or [], -1
            return corpo or [], -1

        itens, truncado = coletar_paginado(_pagina, url, tamanho, max_paginas)
        if levantar and sem_resposta:
            raise FalhaLeituraPNCP(
                f"Itens de {url}: página {sem_resposta[0]} sem resposta válida do PNCP")
        return itens, truncado

    def listar_atas(self, cnpj: str, ano: Any, sequencial: Any) -> list[dict]:
        """Atas de Registro de Preço vinculadas a uma compra. [] em qualquer falha.

        Um Edital não tem vigência própria — quem tem é a Ata que ele gera.
        Este é o endpoint que devolve isso (`vigenciaInicio`/`vigenciaFim`,
        por ata), a mesma aba "Atas de Registro de Preço" que aparece na
        página da contratação no portal.
        """
        cnpj_limpo = only_digits(cnpj)
        if len(cnpj_limpo) != 14 or ano in (None, "") or sequencial in (None, ""):
            return []
        url = f"{self.PNCP_BASE}/orgaos/{cnpj_limpo}/compras/{ano}/{sequencial}/atas"

        def _pagina(pagina: int, tamanho: int) -> tuple[list[dict], int]:
            try:
                resp = self.session.get(
                    url, params={"pagina": pagina, "tamanhoPagina": tamanho},
                    timeout=self.timeout,
                )
            except requests.RequestException as e:
                self._registrar_falha()
                logger.warning("Página %s de %s falhou (%s) — devolvendo o "
                               "acumulado (T2.5.1).", pagina, url, e)
                return [], -1
            # HTTP 400 = página fora do total (nota 10): a API sinaliza fim
            # de coleção com 400, não com página vazia. Não é erro.
            if resp.status_code == 400:
                return [], 0
            # CORRIGIDO em 13/11/2026: HTTP 204 = compra SEM ata (a maioria
            # dos editais — na base, 4 de 897 têm vigência). Antes caía no
            # `!= 200` abaixo e contava como FALHA DE REDE: com 5 editais sem
            # ata o cliente ficava "degradado", a Prospecção abortava na 1ª
            # ou 2ª molécula com "API instável" e a tela mostrava "Concluída".
            # Cada clique refazia as mesmas primeiras moléculas da lista.
            if resp.status_code == 204:
                self._registrar_sucesso()
                return [], 0
            if resp.status_code != 200:
                # Só servidor caindo/recusando pesa na degradação; um 404 de
                # compra sem ata publicada não é instabilidade da API.
                if resp.status_code >= 500 or resp.status_code in (403, 429):
                    self._registrar_falha()
                return None, 0
            self._registrar_sucesso()
            try:
                corpo = resp.json()
            except ValueError:
                return None, 0
            if isinstance(corpo, list):
                return corpo, -1
            if isinstance(corpo, dict):
                data = corpo.get("data") or []
                total = int(corpo.get("totalRegistros") or len(data))
                return data, total
            return None, 0

        return coletar_paginado(_pagina, url)[0]

    def enrich_with_itens(
        self,
        itens: list[dict],
        config: SearchConfig,
        reporter: ProgressReporter,
    ) -> list[dict]:
        """Anexa os itens que casam com a palavra-chave.

        No modo ITENS, resultados sem nenhum item correspondente são removidos.
        """
        if not itens:
            return itens
        reporter.step(f"🧪 Conferindo itens de {len(itens)} resultado(s)")
        reporter.drain()

        def _tarefa(item: dict) -> None:
            if self.degradado:
                # API caindo em série: não queimar mais um timeout por item.
                item["_itens_total"] = 0
                item["_itens"] = []
                return
            produtos = self.listar_itens(
                item.get("orgao_cnpj", ""), item.get("ano"), item.get("numero_sequencial"),
                contexto=item)

            # D4 (04/09/2026): a conferência NÃO é mais a terceira cópia da
            # regra (normalize + split + all(...)) — o `molecula.split()`
            # separava só por espaço e quebrava combinações `;`/`+`
            # (`BUDESONIDA;FUMARATO...` virava o token impossível
            # `BUDESONIDA;FUMARATO`), e o casamento por substring exata
            # perdia grafias como `GOVITECAN` × `GOVITECANA`. Agora a régua é
            # a mesma da aba Prospecção (`bate_grupo_tolerante` sobre
            # `grupos_de_uma_molecula` — o _keyword é UMA molécula do
            # vocabulário); os grupos são pré-computados uma vez por
            # palavra-chave no `_tarefa`, e cada produto é comparado contra
            # eles.
            _gd, _bt = _grupos_tolerantes()
            _keyword = normalize(item.get("_keyword") or "")
            # 09/12/2026: item que não é medicamento (antibiograma, reagente,
            # exame, veterinário, serviço) não confirma molécula. `_itens_total`
            # continua contando TODOS (falha de leitura ≠ sem medicamento).
            _nao_med = _item_nao_e_medicamento()
            if _nao_med is not None:
                produtos_med = [p for p in produtos if not _nao_med(
                    p.get("descricao"), p.get("materialOuServico") or "M")]
            else:  # pragma: no cover
                produtos_med = produtos
            if _gd is not None and _bt is not None:
                _grupos = _gd(_keyword)
                casados = ([p for p in produtos_med
                            if _bt(normalize(p.get("descricao")), _grupos)]
                           if _grupos else [])
            else:  # pragma: no cover - fallback sem o restante do projeto
                _alvo = _keyword.split()
                casados = [p for p in produtos_med
                           if _alvo and all(t in normalize(p.get("descricao")) for t in _alvo)]
            item["_itens_total"] = len(produtos)
            item["_itens"] = casados

        with ThreadPoolExecutor(max_workers=max(1, config.max_workers)) as pool:
            list(pool.map(_tarefa, itens))

        if config.match_mode is not MatchMode.ITENS:
            return itens
        # Mantém o resultado quando houve casamento OU quando não foi possível
        # ler os itens (evita descartar por falha de rede).
        return [i for i in itens if i.get("_itens") or not i.get("_itens_total")]

    # ── Fornecedor vencedor e preço homologado ───────────────────────────

    def listar_resultados_item(
        self, cnpj: str, ano: Any, sequencial: Any, numero_item: Any,
        levantar: bool = False,
    ) -> list[dict]:
        """Resultado(s) de um item: quem venceu e por quanto.

        É o mesmo bloco "RESULTADO(S)" que o portal mostra ao detalhar um item.

        `levantar=True` (05/12/2026, item 9 dos riscos): sem resposta válida
        (rede, timeout, 5xx, 403, 429, 404, JSON ilegível) levanta
        `FalhaLeituraPNCP` em vez de []. O 204 (item sem resultado
        publicado) continua sendo [].
        """
        cnpj_limpo = only_digits(cnpj)
        if len(cnpj_limpo) != 14 or not all([ano, sequencial, numero_item]):
            return []
        url = (
            f"{self.PNCP_BASE}/orgaos/{cnpj_limpo}/compras/{ano}/{sequencial}"
            f"/itens/{numero_item}/resultados"
        )
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                # 204 = item sem resultado homologado publicado (resposta
                # válida, ver docs/RELATORIO_FASE0_FONTES_EXTERNAS.md). Só
                # servidor caindo/recusando pesa na degradação (13/11/2026).
                if resp.status_code >= 500 or resp.status_code in (403, 429):
                    self._registrar_falha()
                else:
                    self._registrar_sucesso()
                if levantar and resp.status_code != 204:
                    raise FalhaLeituraPNCP(
                        f"Resultado do item {numero_item} ({url}): HTTP {resp.status_code}")
                return []
            corpo = resp.json()
        except FalhaLeituraPNCP:
            raise
        except (requests.RequestException, ValueError) as e:
            self._registrar_falha()
            if levantar:
                raise FalhaLeituraPNCP(
                    f"Resultado do item {numero_item} ({url}): {e}") from e
            return []
        # CORRIGIDO em 13/11/2026: sucesso aqui não zerava o contador — falhas
        # esparsas se somavam ao longo da molécula como se fossem seguidas.
        self._registrar_sucesso()
        if isinstance(corpo, list):
            return corpo
        if isinstance(corpo, dict):
            return corpo.get("data") or []
        return []

    def detalhar_contrato(self, cnpj: str, ano: Any, sequencial: Any,
                          levantar: bool = False) -> dict:
        """Detalhe de um contrato/empenho: fornecedor, valor e vigência.

        `levantar=True` (05/12/2026, item 9 dos riscos): sem resposta válida
        (só vale 200 com objeto) levanta `FalhaLeituraPNCP` em vez de {}.
        """
        cnpj_limpo = only_digits(cnpj)
        if len(cnpj_limpo) != 14 or not ano or not sequencial:
            return {}
        url = f"{self.PNCP_BASE}/orgaos/{cnpj_limpo}/contratos/{ano}/{sequencial}"
        try:
            resp = self.session.get(url, timeout=self.timeout)
            if resp.status_code != 200:
                if levantar:
                    raise FalhaLeituraPNCP(
                        f"Detalhe do contrato ({url}): HTTP {resp.status_code}")
                return {}
            corpo = resp.json()
        except FalhaLeituraPNCP:
            raise
        except (requests.RequestException, ValueError) as e:
            if levantar:
                raise FalhaLeituraPNCP(f"Detalhe do contrato ({url}): {e}") from e
            return {}
        if not isinstance(corpo, dict):
            if levantar:
                raise FalhaLeituraPNCP(f"Detalhe do contrato ({url}): resposta sem objeto")
            return {}
        return corpo

    def detalhar_compra(self, cnpj: str, ano: Any, sequencial: Any) -> dict:
        """Detalhe de uma compra/edital: órgão, unidade, modalidade, datas.

        Usada quando um documento não veio de uma busca por palavra-chave —
        o objeto do edital raramente cita a molécula, então a busca nunca o
        traz sozinho — mas o número de controle já é conhecido (veio do
        `numeroControlePncpCompra` de um Empenho vinculado). Devolve o
        payload de "Consultar Compra" descrito no manual do PNCP:
        `orgaoEntidade`, `unidadeOrgao`, `modalidadeNome`,
        `situacaoCompraNome`, `dataPublicacaoPncp`, `dataEncerramentoProposta`
        etc.

        Tenta as duas famílias de API do PNCP nessa ordem — `/consulta/v1`
        (a pública, documentada no manual de integração, mesma base que
        `listar_empenhos` já usa por CNPJ/ano/sequencial) e `/pncp/v1` (a
        mesma de `detalhar_contrato`/`listar_itens`, que sabidamente funciona
        para os outros detalhes desta classe). Sem confirmação de qual delas
        expõe o detalhe da COMPRA em si (sem "/itens"), tentar as duas é mais
        seguro do que apostar numa só e devolver tudo em branco se errar.
        """
        cnpj_limpo = only_digits(cnpj)
        if len(cnpj_limpo) != 14 or not ano or not sequencial:
            return {}
        for base in (self.CONSULTA_BASE, self.PNCP_BASE):
            url = f"{base}/orgaos/{cnpj_limpo}/compras/{ano}/{sequencial}"
            try:
                resp = self.session.get(url, timeout=self.timeout)
                if resp.status_code != 200:
                    continue
                corpo = resp.json()
            except (requests.RequestException, ValueError):
                continue
            if isinstance(corpo, dict) and corpo:
                return corpo
        return {}

    def enrich_with_vencedor(
        self, itens: list[dict], config: SearchConfig, reporter: ProgressReporter
    ) -> None:
        """Anexa fornecedor vencedor e preço homologado.

        Contratos e empenhos já trazem o fornecedor no próprio detalhe. Editais
        e atas exigem descer até o resultado de um item, então esse caminho só
        funciona quando os itens já foram carregados (modo ITENS).
        """
        if not itens:
            return
        reporter.step(f"🏆 Buscando vencedor de {len(itens)} resultado(s)")
        reporter.drain()

        def _tarefa(item: dict) -> None:
            if self.degradado:
                # API caindo em série: não queimar mais um timeout por item.
                return
            cnpj = item.get("orgao_cnpj", "")
            ano = item.get("ano")
            seq = item.get("numero_sequencial")

            if categoria_do_item(item) in ("Contrato", "Empenho"):
                detalhe = self.detalhar_contrato(cnpj, ano, seq)
                if detalhe:
                    item["_vencedor_ni"] = detalhe.get("niFornecedor") or ""
                    item["_vencedor_nome"] = detalhe.get("nomeRazaoSocialFornecedor") or ""
                    item["_valor_homologado"] = _num(
                        detalhe.get("valorGlobal") or detalhe.get("valorInicial")
                    )
                    item["_contratacao_origem"] = detalhe.get("numeroControlePncpCompra") or ""
                    # Início/fim de vigência do contrato — mesmo detalhe já
                    # baixado acima, sem requisição extra nenhuma.
                    item["_vigencia_inicio"] = detalhe.get("dataVigenciaInicio") or ""
                    item["_vigencia_fim"] = detalhe.get("dataVigenciaFim") or ""
                    # Reforço de órgão/unidade/UF/município: o hit de busca já
                    # traz isso normalmente, então só preenche se vier vazio —
                    # mesmo detalhe já baixado acima (RecuperarContratoDTO),
                    # sem requisição extra. Campos confirmados no DTO oficial
                    # (orgaoEntidade.razaoSocial, unidadeOrgao.*).
                    if not item.get("orgao_nome"):
                        orgao_entidade = detalhe.get("orgaoEntidade") or {}
                        nome = orgao_entidade.get("razaoSocial")
                        if nome:
                            item["orgao_nome"] = nome
                    unidade_orgao = detalhe.get("unidadeOrgao") or {}
                    if not item.get("unidade_nome") and unidade_orgao.get("nomeUnidade"):
                        item["unidade_nome"] = unidade_orgao.get("nomeUnidade")
                    if not item.get("uf") and unidade_orgao.get("ufSigla"):
                        item["uf"] = unidade_orgao.get("ufSigla")
                    if not item.get("municipio_nome") and unidade_orgao.get("municipioNome"):
                        item["municipio_nome"] = unidade_orgao.get("municipioNome")
                return

            # Edital/Ata: o vencedor está no resultado de cada item.
            produtos = item.get("_itens") or []
            for produto in produtos[:3]:
                resultados = self.listar_resultados_item(
                    cnpj, ano, seq, produto.get("numeroItem")
                )
                if not resultados:
                    continue
                vencedor = resultados[0]
                item["_vencedor_ni"] = vencedor.get("niFornecedor") or ""
                item["_vencedor_nome"] = vencedor.get("nomeRazaoSocialFornecedor") or ""
                item["_qtd_homologada"] = _num(vencedor.get("quantidadeHomologada"))
                item["_preco_homologado"] = _num(vencedor.get("valorUnitarioHomologado"))
                item["_valor_homologado"] = _num(vencedor.get("valorTotalHomologado"))
                break

            # Vigência: fonte própria, as Atas de Registro de Preço vinculadas
            # a esta compra (aba "Atas de Registro de Preço" da contratação no
            # portal) — não o edital em si, que não tem vigência. Roda para
            # Edital E Ata: um Edital mostra a vigência da(s) ata(s) que ele
            # gerou; uma Ata (se vier como hit próprio) confirma a dela mesma.
            # Com mais de uma ata na mesma compra, fica a da primeira — não
            # há como saber qual o usuário quer sem um contexto que a busca
            # não dá.
            atas = self.listar_atas(cnpj, ano, seq)
            if atas:
                primeira = atas[0]
                # CORRIGIDO: o campo aqui é `dataVigenciaInicio`/`dataVigenciaFim`
                # (confirmado no DTO oficial da API `/orgaos/.../atas`, mesmo
                # padrão do Contrato). `vigenciaInicio`/`vigenciaFim` (sem o
                # "data") é de uma API PÚBLICA DIFERENTE do PNCP (a de consulta
                # por período de vigência) — nome parecido, campo errado, por
                # isso a vigência nunca vinha mesmo com a chamada funcionando.
                item["_vigencia_inicio"] = primeira.get("dataVigenciaInicio") or ""
                item["_vigencia_fim"] = primeira.get("dataVigenciaFim") or ""

        with ThreadPoolExecutor(max_workers=max(1, config.max_workers)) as pool:
            list(pool.map(_tarefa, itens))

    # ── Empenhos (API de consulta) ───────────────────────────────────────

    def listar_empenhos(self, cnpj: str, ano: Any, sequencial: Any) -> list[dict]:
        """Empenhos de um contrato. Devolve [] em qualquer falha."""
        cnpj_limpo = only_digits(cnpj)
        if len(cnpj_limpo) != 14 or not ano or not sequencial:
            return []
        url = (
            f"{self.CONSULTA_BASE}/orgaos/{cnpj_limpo}/contratos/"
            f"{ano}/{sequencial}/empenhos"
        )
        try:
            resp = self.session.get(
                url, params={"pagina": 1, "tamanhoPagina": CONSULTA_PAGE_SIZE},
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return []
            corpo = resp.json()
        except (requests.RequestException, ValueError):
            return []
        if isinstance(corpo, list):
            return corpo
        return corpo.get("data") or []

    def enrich_with_empenhos(self, itens: list[dict], reporter: ProgressReporter) -> None:
        """Anexa empenhos aos contratos encontrados.

        'empenho' não é um `tipos_documento` válido na API de busca (retorna
        sempre 0), então só é possível chegar neles a partir de um contrato.
        """
        contratos = [i for i in itens if i.get("_tipo_documento") == "contrato"]
        if not contratos:
            return
        reporter.step(f"💰 Buscando empenhos de {len(contratos)} contrato(s)")
        reporter.drain()

        def _tarefa(item: dict) -> None:
            empenhos = self.listar_empenhos(
                item.get("orgao_cnpj", ""),
                item.get("ano"),
                item.get("numero_sequencial"),
            )
            item["_empenhos"] = empenhos
            item["_empenhos_valor"] = sum(
                float(e.get("valorEmpenhado") or 0) for e in empenhos
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(_tarefa, contratos))

    # ── Normalização para DataFrame ──────────────────────────────────────

    @classmethod
    def parse_item(cls, item: dict) -> dict:
        """Achata um item da API de busca em um dicionário legível."""
        cnpj = only_digits(item.get("orgao_cnpj"))
        ano = str(item.get("ano") or "")
        seq = str(item.get("numero_sequencial") or "")
        tipo = item.get("_tipo_documento") or item.get("document_type") or ""

        item_url = str(item.get("item_url") or "")
        if item_url.startswith("http"):
            link = item_url
        elif item_url.startswith("/"):
            link = f"{cls.PORTAL_BASE}{item_url}"
        elif cnpj and ano and seq:
            rota = {"ata": "atas", "contrato": "contratos"}.get(tipo, "editais")
            link = f"{cls.PORTAL_BASE}/app/{rota}/{cnpj}/{ano}/{seq}"
        else:
            link = ""

        publicado = _to_dt(item.get("data_publicacao_pncp"))
        atualizado = _to_dt(item.get("data_atualizacao_pncp"))
        fim_vigencia = _to_dt(item.get("data_fim_vigencia"))

        try:
            valor = float(item.get("valor_global") or 0)
        except (TypeError, ValueError):
            valor = 0.0

        # Itens que casaram com a palavra-chave (preenchidos no modo ITENS).
        produtos = item.get("_itens") or []
        descricoes = " | ".join(
            str(p.get("descricao") or "").strip() for p in produtos[:5]
        )
        qtd_total = sum(_num(p.get("quantidade")) for p in produtos)
        unitarios = [_num(p.get("valorUnitarioEstimado")) for p in produtos]
        unitarios = [v for v in unitarios if v > 0]

        return {
            "Tipo": categoria_do_item(item),
            "Nº Controle PNCP": item.get("numero_controle_pncp") or "",
            "Ano": ano,
            "Órgão": item.get("orgao_nome") or "",
            "CNPJ Órgão": format_cnpj(cnpj) if cnpj else "",
            "UASG": item.get("unidade_codigo") or "",
            "Unidade": item.get("unidade_nome") or "",
            "UF": item.get("uf") or "",
            "Município": item.get("municipio_nome") or "",
            "Objeto": item.get("description") or item.get("title") or "",
            "Modalidade": item.get("modalidade_licitacao_nome") or "",
            "Situação": item.get("situacao_nome") or "",
            "Cancelado": bool(item.get("cancelado")),
            "Data Publicação": publicado,
            "Data Atualização": atualizado,
            "Fim Vigência": fim_vigencia,
            "Valor Estimado (R$)": valor,
            "Itens Encontrados": len(produtos),
            "Descrição do Item": descricoes,
            "Qtd. Solicitada": qtd_total,
            "Preço Unit. Médio (R$)": (sum(unitarios) / len(unitarios)) if unitarios else 0.0,
            "Fornecedor Vencedor": item.get("_vencedor_nome") or "",
            "CNPJ Vencedor": format_cnpj(item["_vencedor_ni"]) if item.get("_vencedor_ni") else "",
            "Qtd. Homologada": _num(item.get("_qtd_homologada")),
            "Preço Homologado (R$)": _num(item.get("_preco_homologado")),
            "Valor Homologado (R$)": _num(item.get("_valor_homologado")),
            "Contratação de Origem": item.get("_contratacao_origem") or "",
            "Empenhado (R$)": float(item.get("_empenhos_valor") or 0),
            "Qtd. Empenhos": len(item.get("_empenhos") or []),
            "Palavra-chave": item.get("_keyword") or "",
            "Link PNCP": link,
        }

    COLUNAS = (
        "Tipo", "Modalidade", "Nº Controle PNCP", "Órgão", "UASG", "Unidade",
        "UF", "Município", "Objeto",
        "Descrição do Item", "Qtd. Solicitada", "Preço Unit. Médio (R$)",
        "Fornecedor Vencedor", "CNPJ Vencedor", "Qtd. Homologada",
        "Preço Homologado (R$)", "Valor Homologado (R$)",
        "Itens Encontrados", "Situação", "Data Publicação", "Fim Vigência",
        "Valor Estimado (R$)", "Empenhado (R$)", "Qtd. Empenhos",
        "Contratação de Origem", "Palavra-chave", "CNPJ Órgão", "Ano",
        "Data Atualização", "Cancelado", "Link PNCP",
    )

    #: Colunas numéricas — convertidas em bloco no DataFrame.
    COLUNAS_NUMERICAS = (
        "Valor Estimado (R$)", "Empenhado (R$)", "Qtd. Solicitada",
        "Preço Unit. Médio (R$)", "Qtd. Homologada",
        "Preço Homologado (R$)", "Valor Homologado (R$)",
    )

    @classmethod
    def to_dataframe(cls, itens: Iterable[dict]) -> pd.DataFrame:
        """Converte itens brutos em um DataFrame tipado e ordenado."""
        registros = [cls.parse_item(i) for i in itens]
        if not registros:
            return pd.DataFrame(columns=list(cls.COLUNAS))

        df = pd.DataFrame(registros)
        for coluna in ("Data Publicação", "Data Atualização", "Fim Vigência"):
            df[coluna] = pd.to_datetime(df[coluna], errors="coerce")
        for coluna in cls.COLUNAS_NUMERICAS:
            df[coluna] = pd.to_numeric(df[coluna], errors="coerce").fillna(0.0)

        df = df[[c for c in cls.COLUNAS if c in df.columns]]
        return df.sort_values("Data Publicação", ascending=False).reset_index(drop=True)


# ── Demonstração via linha de comando ────────────────────────────────────────

def cli_demo() -> pd.DataFrame:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    config = SearchConfig(
        keywords=["DIPIRONA"],
        identifiers=[],
        date_start=(date.today() - timedelta(days=30)).isoformat(),
        date_end=date.today().isoformat(),
        tipos_documento=("edital",),
    )

    print("=" * 72)
    print("  Monitor PNCP — demonstração")
    print(f"  Palavras-chave : {', '.join(config.keywords)}")
    print(f"  Período        : {config.date_start} → {config.date_end}")
    print("=" * 72)

    t0 = time.perf_counter()
    with PNCPClient() as client:
        itens = client.search(config, progress_callback=lambda m, c, t: print(f"  [{c}/{t}] {m}"))
        df = client.to_dataframe(itens)
    print(f"\n⏱️  {time.perf_counter() - t0:.1f}s · {len(df)} resultado(s)\n")

    if not df.empty:
        print(df[["Órgão", "UF", "Modalidade", "Data Publicação"]].head(15).to_string(index=False))
    return df


if __name__ == "__main__":
    cli_demo()
