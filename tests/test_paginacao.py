"""
Testes da T2.5.1 — paginação real de itens e atas (teto de 100).

Cobrem, SEM rede (a sessão HTTP do cliente é mockada):

  (a) 250 itens em 3 páginas (100+100+50) → devolve 250;
  (b) exatamente 100 itens em 1 página e página 2 vazia → devolve 100 SEM
      marcar truncamento;
  (c) teto de páginas atingido → devolve o que tem E marca truncamento;
  (d) atas com `totalRegistros` → páginas até o total, sem 400;
  (e) atas: página seguinte devolve 400 → devolve o acumulado, sem flag de
      erro.

A guarda de método `coletar_paginado` nunca trata como completa uma lista
com tamanho exatamente igual ao `tamanhoPagina` pedido (T2.5.1). O default
de produção é `tamanhoPagina=500` (validado ao vivo em 2026-09-01); os
testes passam tamanhos menores só para exercitar o laço sem estourar memória.

Os fixtures de resposta gerados aqui simulam o contrato real da API
(nota 10 do cabeçalho do pncp_api.py): /itens devolve lista pura sem
totais; /atas devolve dict com `data`, `totalRegistros` e `totalPaginas`,
e responde HTTP 400 para página fora do total.
"""
import pytest

from pncp_api import PNCPClient, ITENS_PAGE_SIZE


@pytest.fixture
def ultimo():
    """Dicionário compartilhado: a última (url, params) pedida pelo stub."""
    return {}


def _cliente(respostas: list, ultimo: dict) -> PNCPClient:
    """PNCPClient com a sessão trocada por um stub que devolve `respostas`.

    `respostas`: lista de (status_code, corpo) — consumida uma por chamada
    GET; ao esgotar, a chamada seguinte levanta AssertionError (nenhum teste
    pode pedir mais requisições do que o cenário declara).
    """
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.timeout = 5

    class _StubSession:
        def __init__(self, fila):
            self._fila = list(fila)

        def get(self, url, params=None, timeout=None):
            assert self._fila, f"requisição a mais do que o previsto: {url} {params}"
            status, corpo = self._fila.pop(0)
            ultimo["url"] = url
            ultimo["params"] = dict(params)

            class _R:
                status_code = status

                def json(self):
                    return corpo

            return _R()

    cliente.session = _StubSession(respostas)
    return cliente


def _itens(n: int, inicio: int = 0) -> list:
    return [{"numeroItem": inicio + i, "descricao": f"ITEM {inicio + i}"}
            for i in range(n)]


# ═════════════════════════════════════════════════════════════════════════════
# (a) 250 itens em 3 páginas → 250
# ═════════════════════════════════════════════════════════════════════════════

def test_listar_itens_pagina_cheia_segue_para_proxima(ultimo):
    """Página cheia (100) ⇒ há mais; o laço vai buscar a página 2 e a 3."""
    cliente = _cliente([
        (200, _itens(100)),
        (200, _itens(100, 100)),
        (200, _itens(50, 200)),
    ], ultimo)
    itens, truncado = cliente._listar_itens_http_com_flag(
        "05461142000170", 2026, 52, tamanho=100)
    assert len(itens) == 250
    assert itens[0]["numeroItem"] == 0
    assert itens[-1]["numeroItem"] == 249
    assert truncado is False
    assert ultimo["params"]["pagina"] == 3


def test_listar_itens_usa_tamanho_padrao_de_producao(ultimo):
    """O default de produção é ITENS_PAGE_SIZE (500, validado ao vivo) —
    a maioria das contratações resolve em uma requisição."""
    cliente = _cliente([(200, _itens(30))], ultimo)
    itens, _ = cliente._listar_itens_http_com_flag("05461142000170", 2026, 52)
    assert len(itens) == 30
    assert ultimo["params"]["tamanhoPagina"] == ITENS_PAGE_SIZE


# ═════════════════════════════════════════════════════════════════════════════
# (b) exatamente `tamanhoPagina` itens em 1 página e página 2 vazia → SEM flag
# ═════════════════════════════════════════════════════════════════════════════

def test_listar_itens_tamanho_exato_nao_marca_truncado(ultimo):
    """Lista do tamanho exato do pedido NÃO é completa: o laço confere a
    página seguinte. Se ela vier vazia, acabou — 100 itens, sem truncamento."""
    cliente = _cliente([
        (200, _itens(100)),
        (200, []),
    ], ultimo)
    itens, truncado = cliente._listar_itens_http_com_flag(
        "05461142000170", 2026, 52, tamanho=100)
    assert len(itens) == 100
    assert truncado is False
    assert ultimo["params"]["pagina"] == 2   # a guarda conferiu a página 2


# ═════════════════════════════════════════════════════════════════════════════
# (c) teto de páginas atingido → devolve o que tem E marca truncamento
# ═════════════════════════════════════════════════════════════════════════════

def test_listar_itens_teto_de_paginas_marca_truncado(ultimo):
    """Todas as páginas vêm cheias até o teto: devolve o acumulado e o
    truncamento é sinalizado — nunca parada silenciosa."""
    cliente = _cliente([
        (200, _itens(100)) for _ in range(4)   # 4 páginas de 100 cheias
    ], ultimo)
    itens, truncado = cliente._listar_itens_http_com_flag(
        "05461142000170", 2026, 52, tamanho=100, max_paginas=4)
    assert len(itens) == 400
    assert truncado is True


# ═════════════════════════════════════════════════════════════════════════════
# (d) atas com totalRegistros → páginas até o total, sem 400
# ═════════════════════════════════════════════════════════════════════════════

def test_listar_atas_para_no_total(ultimo):
    """/atas traz totalRegistros: o laço para assim que o acumulado cobre o
    total — sem pedir página fora do range (que devolveria 400)."""
    cliente = _cliente([
        (200, {"data": _itens(500), "totalRegistros": 600, "totalPaginas": 2}),
        (200, {"data": _itens(100, 500), "totalRegistros": 600, "totalPaginas": 2}),
    ], ultimo)
    atas = cliente.listar_atas("05461142000170", 2026, 52)
    assert len(atas) == 600
    assert ultimo["params"]["pagina"] == 2   # não tentou a página 3


# ═════════════════════════════════════════════════════════════════════════════
# (e) atas: página seguinte devolve 400 → devolve o acumulado, sem flag de erro
# ═════════════════════════════════════════════════════════════════════════════

def test_listar_atas_400_fora_do_total_nao_e_erro(ultimo):
    """HTTP 400 na página seguinte = fim de coleção (página além do total) —
    pode acontecer quando o totalRegistros vem maior que o real. Devolve o
    acumulado; não é erro e não marca truncamento."""
    cliente = _cliente([
        (200, {"data": _itens(120), "totalRegistros": 1000, "totalPaginas": 10}),
        (400, {"status": 400, "error": "fora do range"}),
    ], ultimo)
    atas = cliente.listar_atas("05461142000170", 2026, 52)
    assert len(atas) == 120


def test_listar_itens_falha_na_primeira_pagina_devolve_vazio(ultimo):
    """Falha na página 1 (sem nada acumulado) mantém o contrato antigo:
    [] em qualquer falha — quem decide o destino do [] é o provider (TTL)."""
    cliente = _cliente([(500, {"status": 500})], ultimo)
    itens, truncado = cliente._listar_itens_http_com_flag(
        "05461142000170", 2026, 52)
    assert itens == []
    assert truncado is False
