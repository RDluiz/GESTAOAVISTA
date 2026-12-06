"""Falha de leitura no PNCP não apaga nem sobrescreve o que já foi conferido
(item 9 dos riscos, 05/12/2026).

Antes, `listar_itens`, `listar_resultados_item` e `detalhar_contrato`
devolviam vazio tanto na falha (rede, timeout, 5xx, 403, 429, 404, JSON
ilegível) quanto na resposta válida vazia (204), e a varredura dos
Cruzamentos não tinha como separar os dois casos:

  · vencedor não lido → o upsert gravava fornecedor vazio por cima do
    vencedor conferido (NOSSO/CONCORRENTE virava INDEFINIDO);
  · itens não lidos → a compra virava SEM_ITENS (amplo) ou sumia (estrito),
    as linhas já conhecidas dela eram APAGADAS como "não veio mais" e, no
    estrito, o par ainda ganhava a sentinela SEM_REGISTRO.

Medido no dados.db em 05/12/2026 (só leitura): 6.101 itens de edital com
vencedor conferido e 4.407 contratos/empenhos com fornecedor.

Regra (CLAUDE.md, "silêncio da fonte"): não vi ≠ não existe. Resposta
válida (200/204) continua valendo como antes.
"""
import json
import sqlite3
from datetime import datetime

import pandas as pd
import pytest
import requests

import services.pncp_service as svc
from pncp_api import FalhaLeituraPNCP, PNCPClient  # type: ignore
from tests.test_pncp_revarredura import _CNPJ, _CTRL, _PA, _dias_atras, _linha_achado


# ── Sessão HTTP falsa ───────────────────────────────────────────────────────

def _resp(status, corpo=None, bruto=None):
    r = requests.Response()
    r.status_code = status
    if bruto is not None:
        r._content = bruto
    else:
        r._content = b"" if corpo is None else json.dumps(corpo).encode("utf-8")
    return r


def _cliente(responder):
    """PNCPClient real, sem provider; a sessão responde `responder(url, params)`
    (Response ou exceção a levantar)."""
    c = PNCPClient()

    def get(url, params=None, timeout=None):
        saida = responder(url, dict(params or {}))
        if isinstance(saida, Exception):
            raise saida
        return saida

    c.session.get = get
    return c


#: Toda resposta que NÃO é válida: o PNCP não disse nada sobre o documento.
FALHAS = [
    pytest.param(lambda: _resp(500), id="500"),
    pytest.param(lambda: _resp(503), id="503"),
    pytest.param(lambda: _resp(403), id="403"),
    pytest.param(lambda: _resp(429), id="429"),
    pytest.param(lambda: _resp(404), id="404"),
    pytest.param(lambda: requests.ConnectionError("rede caiu"), id="rede"),
    pytest.param(lambda: requests.Timeout("timeout"), id="timeout"),
    pytest.param(lambda: _resp(200, bruto=b"<html>manutencao</html>"), id="json-ilegivel"),
]


def _itens(n, inicio=1):
    return [{"numeroItem": inicio + i, "descricao": f"ITEM {inicio + i}"} for i in range(n)]


def _item_pncp(numero=4, situacao="Homologado"):
    return {"numeroItem": numero, "descricao": "MESALAZINA 400MG", "quantidade": 100,
            "valorUnitarioEstimado": 1.0, "situacaoCompraItemNome": situacao}


_VENCEDOR = {"nomeRazaoSocialFornecedor": "FARMASA", "niFornecedor": "99999999000199",
             "quantidadeHomologada": 100, "valorUnitarioHomologado": 2.0,
             "valorTotalHomologado": 200.0}

_COMPRA = {"orgao_cnpj": _CNPJ, "ano": 2026, "numero_sequencial": 2142,
           "_tipo_documento": "edital", "numero_controle_pncp": _CTRL,
           "data_fim_vigencia": _dias_atras(10)}

_CONTRATO = {"orgao_cnpj": _CNPJ, "ano": 2026, "numero_sequencial": 4,
             "_tipo_documento": "contrato", "tipo_contrato_nome": "Contrato"}


def _cliente_pncp(itens, resultados):
    """/itens e /resultados respondem o que as fábricas `itens()` e
    `resultados()` devolverem."""
    def responder(url, params):
        return (resultados if url.endswith("/resultados") else itens)()
    return _cliente(responder)


# ── Cliente: falha levanta só quando pedido ─────────────────────────────────

@pytest.mark.parametrize("falha", FALHAS)
def test_resultado_do_item_sem_resposta_valida_levanta(falha):
    c = _cliente(lambda url, params: falha())
    with pytest.raises(FalhaLeituraPNCP):
        c.listar_resultados_item(_CNPJ, 2026, 2142, 4, levantar=True)


@pytest.mark.parametrize("falha", FALHAS)
def test_resultado_do_item_sem_levantar_continua_vazio(falha):
    """Os outros chamadores (Prospecção, enrich_with_vencedor) não mudam."""
    c = _cliente(lambda url, params: falha())
    assert c.listar_resultados_item(_CNPJ, 2026, 2142, 4) == []


def test_resultado_do_item_204_e_resposta_valida():
    c = _cliente(lambda url, params: _resp(204))
    assert c.listar_resultados_item(_CNPJ, 2026, 2142, 4, levantar=True) == []


def test_resultado_do_item_200_devolve_o_vencedor():
    c = _cliente(lambda url, params: _resp(200, [_VENCEDOR]))
    assert c.listar_resultados_item(_CNPJ, 2026, 2142, 4, levantar=True) == [_VENCEDOR]


@pytest.mark.parametrize("falha", FALHAS)
def test_itens_sem_resposta_valida_levantam(falha):
    c = _cliente(lambda url, params: falha())
    with pytest.raises(FalhaLeituraPNCP):
        c._listar_itens_http_com_flag(_CNPJ, 2026, 2142, levantar=True)


@pytest.mark.parametrize("falha", FALHAS)
def test_itens_sem_levantar_continuam_vazios(falha):
    c = _cliente(lambda url, params: falha())
    assert c._listar_itens_http_com_flag(_CNPJ, 2026, 2142) == ([], False)


def test_itens_com_erro_inesperado_na_pagina_levantam():
    """`coletar_paginado` engole qualquer exceção da 1ª página como lista
    vazia; com `levantar`, nem essa passa por resposta."""
    c = _cliente(lambda url, params: RuntimeError("erro inesperado"))
    assert c._listar_itens_http_com_flag(_CNPJ, 2026, 2142) == ([], False)
    with pytest.raises(FalhaLeituraPNCP):
        c._listar_itens_http_com_flag(_CNPJ, 2026, 2142, levantar=True)


def test_itens_204_e_lista_vazia_valida():
    c = _cliente(lambda url, params: _resp(204))
    assert c._listar_itens_http_com_flag(_CNPJ, 2026, 2142, levantar=True) == ([], False)


def test_itens_com_a_segunda_pagina_sem_resposta_levantam():
    """Carga parcial: a 1ª página veio cheia e a 2ª não respondeu. A lista
    incompleta não pode valer como a lista da compra."""
    def responder(url, params):
        return _resp(200, _itens(3)) if params["pagina"] == 1 else _resp(502)
    c = _cliente(responder)
    with pytest.raises(FalhaLeituraPNCP):
        c._listar_itens_http_com_flag(_CNPJ, 2026, 2142, tamanho=3, levantar=True)


def test_itens_400_depois_da_primeira_pagina_e_fim_da_colecao():
    """400 fora do range é o fim da coleção (nota 10 do pncp_api), não falha."""
    def responder(url, params):
        return _resp(200, _itens(3)) if params["pagina"] == 1 else _resp(400, {"status": 400})
    c = _cliente(responder)
    itens, truncado = c._listar_itens_http_com_flag(_CNPJ, 2026, 2142, tamanho=3,
                                                    levantar=True)
    assert [i["numeroItem"] for i in itens] == [1, 2, 3]
    assert truncado is False


def test_listar_itens_sem_provider_levanta_so_quando_pedido():
    c = _cliente(lambda url, params: _resp(503))
    assert c.listar_itens(_CNPJ, 2026, 2142) == []
    with pytest.raises(FalhaLeituraPNCP):
        c.listar_itens(_CNPJ, 2026, 2142, levantar=True)


def test_listar_itens_com_provider_que_quebra_levanta_so_quando_pedido():
    """Erro qualquer do provider (ex.: banco travado na leitura do cache)
    também é "não li"."""
    c = PNCPClient()

    def provider(cnpj, ano, seq, contexto=None):
        raise sqlite3.OperationalError("database is locked")

    c._itens_provider = provider
    assert c.listar_itens(_CNPJ, 2026, 2142) == []
    with pytest.raises(FalhaLeituraPNCP):
        c.listar_itens(_CNPJ, 2026, 2142, levantar=True)


@pytest.mark.parametrize("falha", FALHAS)
def test_detalhe_do_contrato_sem_resposta_valida_levanta(falha):
    c = _cliente(lambda url, params: falha())
    with pytest.raises(FalhaLeituraPNCP):
        c.detalhar_contrato(_CNPJ, 2026, 4, levantar=True)


@pytest.mark.parametrize("falha", FALHAS)
def test_detalhe_do_contrato_sem_levantar_continua_vazio(falha):
    c = _cliente(lambda url, params: falha())
    assert c.detalhar_contrato(_CNPJ, 2026, 4) == {}


def test_detalhe_do_contrato_200_sem_objeto_levanta():
    c = _cliente(lambda url, params: _resp(200, []))
    assert c.detalhar_contrato(_CNPJ, 2026, 4) == {}
    with pytest.raises(FalhaLeituraPNCP):
        c.detalhar_contrato(_CNPJ, 2026, 4, levantar=True)


# ── Cache de itens: falha não é gravada e chega a quem pediu ────────────────

def _cache(db, chave):
    conn = db.get_connection()
    try:
        return conn.execute(
            "SELECT itens, suspeita_truncagem FROM pncp_itens_cache WHERE chave=?",
            (chave,)).fetchone()
    finally:
        conn.close()


def test_provider_repassa_a_falha_e_nao_grava_no_cache(db_vazio):
    c = _cliente(lambda url, params: _resp(503))
    c._itens_provider = svc._provedor_itens(db_vazio, c)
    assert c.listar_itens(_CNPJ, 2026, 2142) == []          # outros chamadores
    with pytest.raises(FalhaLeituraPNCP):
        c.listar_itens(_CNPJ, 2026, 2142, contexto={"numero_controle_pncp": _CTRL},
                       levantar=True)
    assert _cache(db_vazio, svc.chave_cache_itens(_CNPJ, 2026, 2142)) is None


def test_recoleta_com_falha_nao_apaga_o_cache(db_vazio, monkeypatch):
    """A recoleta de listas suspeitas de truncagem gravava [] por cima do
    cache (e tirava a marca de suspeita) quando a rede falhava."""
    chave = svc.chave_cache_itens(_CNPJ, 2026, 2142)
    svc._gravar_cache_itens(db_vazio, chave, _itens(500), suspeita_truncagem=1)
    antes = _cache(db_vazio, chave)
    assert antes is not None and antes[1] == 1

    monkeypatch.setattr(requests.Session, "get",
                        lambda self, url, params=None, timeout=None, **kw: _resp(503))
    r = svc.recoletar_itens_truncados(db_vazio, limite=10, ativo=True)

    assert (r["recoletadas"], r["falhas"]) == (0, 1)
    assert _cache(db_vazio, chave) == antes


# ── _detalhar_itens: marca o que não foi lido ───────────────────────────────

@pytest.mark.parametrize("estrito", [False, True], ids=["amplo", "estrito"])
def test_itens_nao_lidos_marcam_a_compra(estrito):
    c = _cliente_pncp(itens=lambda: _resp(503), resultados=lambda: _resp(200, [_VENCEDOR]))
    detalhes = svc._detalhar_itens(c, [_COMPRA], _PA, incluir_vencedor=True, estrito=estrito)
    assert 0 in detalhes and detalhes[0] is None


def test_lista_de_itens_vazia_valida_segue_como_antes():
    """204 em /itens: amplo grava o registro solto SEM_ITENS, estrito descarta."""
    c = _cliente_pncp(itens=lambda: _resp(204), resultados=lambda: _resp(204))
    amplo = svc._detalhar_itens(c, [_COMPRA], _PA, incluir_vencedor=True, estrito=False)
    assert [i.get("sem_itens") for i in amplo[0]] == [1]
    assert svc._detalhar_itens(c, [_COMPRA], _PA, incluir_vencedor=True, estrito=True) == {}


def test_vencedor_nao_lido_marca_o_item():
    c = _cliente_pncp(itens=lambda: _resp(200, [_item_pncp()]), resultados=lambda: _resp(503))
    [item] = svc._detalhar_itens(c, [_COMPRA], _PA, incluir_vencedor=True, estrito=False)[0]
    assert item["vencedor_nao_lido"] == 1
    assert item["fornecedor"] == ""


def test_item_sem_resultado_publicado_nao_e_falha():
    c = _cliente_pncp(itens=lambda: _resp(200, [_item_pncp()]), resultados=lambda: _resp(204))
    [item] = svc._detalhar_itens(c, [_COMPRA], _PA, incluir_vencedor=True, estrito=False)[0]
    assert not item.get("vencedor_nao_lido")


def test_item_com_vencedor_lido_nao_e_marcado():
    c = _cliente_pncp(itens=lambda: _resp(200, [_item_pncp()]),
                      resultados=lambda: _resp(200, [_VENCEDOR]))
    [item] = svc._detalhar_itens(c, [_COMPRA], _PA, incluir_vencedor=True, estrito=False)[0]
    assert not item.get("vencedor_nao_lido")
    assert item["fornecedor"] == "FARMASA"


def test_sem_buscar_vencedor_o_item_vai_marcado():
    """"Buscar fornecedor vencedor" desmarcado na tela: não pedir o vencedor
    também não é saber que não há vencedor."""
    c = _cliente_pncp(itens=lambda: _resp(200, [_item_pncp()]),
                      resultados=lambda: _resp(200, [_VENCEDOR]))
    [item] = svc._detalhar_itens(c, [_COMPRA], _PA, incluir_vencedor=False, estrito=False)[0]
    assert item["vencedor_nao_lido"] == 1


def test_detalhe_do_contrato_nao_lido_marca_o_registro():
    c = _cliente(lambda url, params: _resp(503))
    [reg] = svc._detalhar_itens(c, [_CONTRATO], _PA, incluir_vencedor=True, estrito=False)[0]
    assert reg["vencedor_nao_lido"] == 1


def test_detalhe_do_contrato_lido_nao_e_marcado():
    detalhe = {"nomeRazaoSocialFornecedor": "FARMASA", "niFornecedor": "99999999000199",
               "valorGlobal": 500.0}
    c = _cliente(lambda url, params: _resp(200, detalhe))
    [reg] = svc._detalhar_itens(c, [_CONTRATO], _PA, incluir_vencedor=True, estrito=False)[0]
    assert not reg.get("vencedor_nao_lido")
    assert reg["fornecedor"] == "FARMASA"


# ── _persistir: o que não foi lido fica como estava ─────────────────────────

def _linhas(db):
    """{(numero_controle, numero_item): (fornecedor, cnpj, status, valor_homologado,
    contratacao_origem)} do par sob prova."""
    conn = db.get_connection()
    try:
        return {(r[0], r[1]): tuple(r[2:]) for r in conn.execute(
            "SELECT numero_controle, COALESCE(numero_item,''), fornecedor, "
            "cnpj_fornecedor, status, valor_homologado, contratacao_origem "
            "FROM pncp_cruzamentos WHERE cnpj_orgao=? AND principio_ativo=?",
            (_CNPJ, _PA))}
    finally:
        conn.close()


def _sem_vencedor(**extra):
    """A linha que a varredura monta quando o vencedor não veio."""
    campos = dict(fornecedor="", cnpj_fornecedor="", valor_homologado=0.0,
                  contratacao_origem="", status=svc.STATUS_INDEFINIDO)
    campos.update(extra)
    return _linha_achado(**campos)


def test_vencedor_nao_lido_mantem_o_vencedor_conferido(db_vazio):
    svc._persistir(db_vazio, [_linha_achado(valor_homologado=200.0,
                                            contratacao_origem="ORIGEM-1")], [])
    svc._persistir(db_vazio, [_sem_vencedor(vencedor_nao_lido=1)], [])
    assert _linhas(db_vazio)[(_CTRL, "4")] == (
        "FARMASA", "99999999000199", svc.STATUS_CONCORRENTE, 200.0, "ORIGEM-1")


def test_resposta_valida_sem_vencedor_continua_atualizando(db_vazio):
    """Sem a marca (204 = item sem resultado publicado), a linha nova manda."""
    svc._persistir(db_vazio, [_linha_achado(valor_homologado=200.0)], [])
    svc._persistir(db_vazio, [_sem_vencedor()], [])
    assert _linhas(db_vazio)[(_CTRL, "4")] == ("", "", svc.STATUS_INDEFINIDO, 0.0, "")


def test_vencedor_nao_lido_sem_linha_antiga_grava_como_veio(db_vazio):
    svc._persistir(db_vazio, [_sem_vencedor(vencedor_nao_lido=1)], [])
    assert _linhas(db_vazio)[(_CTRL, "4")] == ("", "", svc.STATUS_INDEFINIDO, 0.0, "")


def test_vencedor_nao_lido_refaz_o_status_com_o_que_acabou_de_ser_lido(db_vazio):
    """O status não é copiado da linha antiga: é refeito com o vencedor
    conhecido + prazo e situação do item lidos agora. A proposta estava
    aberta; agora encerrou e o item deu deserto (a linha nova chega com o
    status que `_linha_cruzamento` calcula para isso)."""
    svc._persistir(db_vazio, [_linha_achado(fornecedor="", cnpj_fornecedor="",
                                            status=svc.STATUS_ABERTO,
                                            encerramento_proposta=_dias_atras(-5))], [])
    svc._persistir(db_vazio, [_sem_vencedor(encerramento_proposta=_dias_atras(5),
                                            situacao_item="Deserto",
                                            status=svc.STATUS_SEM_VENCEDOR,
                                            vencedor_nao_lido=1)], [])
    assert _linhas(db_vazio)[(_CTRL, "4")][2] == svc.STATUS_SEM_VENCEDOR


@pytest.mark.parametrize("nao_lidas, fica", [
    pytest.param(None, False, id="lida-e-sumiu"),
    pytest.param({(_CNPJ, _PA): {_CTRL}}, True, id="nao-lida"),
])
def test_compra_com_itens_nao_lidos_mantem_as_linhas(db_vazio, nao_lidas, fica):
    svc._persistir(db_vazio, [_linha_achado()], [])
    outra = _linha_achado(numero_controle="00394429000100-1-000099/2026", numero_item="1")
    svc._persistir(db_vazio, [outra], [], nao_lidas=nao_lidas)
    assert ((_CTRL, "4") in _linhas(db_vazio)) is fica


# ── varrer: do PNCP ao banco ────────────────────────────────────────────────

_ALVO = pd.DataFrame([{"cnpj_orgao": _CNPJ, "principio_ativo": _PA, "orgao": "X",
                       "uf_cliente": "PB", "contratos": "", "vigencia_max": "",
                       "data_referencia": ""}])


def _controle(seq):
    return f"{_CNPJ}-1-{seq:06d}/2026"


def _varrer(db, monkeypatch, itens, resultados, compras=(2142,), **kw):
    """Varredura de verdade com o PNCP falso: canário ok em cache, a busca
    devolve as `compras` (sequenciais; 2142 é a `_CTRL`) e /itens e
    /resultados respondem `itens(url)` / `resultados(url)`."""
    db.set_meta(svc.META_CANARIO, json.dumps({
        "ok": True, "total": 4, "campos_ausentes": [],
        "verificada_em": datetime.now().isoformat(timespec="seconds")}))
    brutos = [{"numero_controle_pncp": _controle(seq), "orgao_cnpj": _CNPJ,
               "title": "Pregão", "_tipo_documento": "edital", "ano": 2026,
               "numero_sequencial": seq} for seq in compras]
    monkeypatch.setattr(PNCPClient, "search", lambda self, config: [dict(b) for b in brutos])
    monkeypatch.setattr(PNCPClient, "parse_item", lambda item: {
        "Nº Controle PNCP": item["numero_controle_pncp"], "Tipo": "Edital",
        "Objeto": "", "Valor Estimado (R$)": 0, "Link PNCP": "",
        "Data Publicação": _dias_atras(30)})

    def get(self, url, params=None, timeout=None, **_):
        saida = (resultados if url.endswith("/resultados") else itens)(url)
        if isinstance(saida, Exception):
            raise saida
        return saida

    monkeypatch.setattr(requests.Session, "get", get)
    return svc.varrer(db, _ALVO, **kw)


@pytest.mark.parametrize("precisao", ["amplo", "itens"])
def test_varredura_com_itens_nao_lidos_mantem_o_achado(db_vazio, monkeypatch, precisao):
    svc._persistir(db_vazio, [_linha_achado()], [])
    r = _varrer(db_vazio, monkeypatch, itens=lambda url: _resp(503),
                resultados=lambda url: _resp(200, [_VENCEDOR]), precisao=precisao)
    assert r["ok"] is True
    assert r["sem_registro"] == 0
    assert _linhas(db_vazio) == {
        (_CTRL, "4"): ("FARMASA", "99999999000199", svc.STATUS_CONCORRENTE, 0.0, "")}
    # Lido só em parte não é erro de busca: vai para `incompletos` (05/12/2026).
    assert r["erros"] == []
    assert len(r["incompletos"]) == 1 and "itens de 1 compra(s)" in r["incompletos"][0]


def test_varredura_com_uma_compra_nao_lida_e_outra_lida(db_vazio, monkeypatch):
    """O par voltou com outra compra: só a que não foi lida fica protegida."""
    svc._persistir(db_vazio, [_linha_achado()], [])
    _varrer(db_vazio, monkeypatch, compras=(2142, 99),
            itens=lambda url: (_resp(503) if "/2142/" in url
                               else _resp(200, [_item_pncp(numero=1)])),
            resultados=lambda url: _resp(200, [_VENCEDOR]))
    assert set(_linhas(db_vazio)) == {(_CTRL, "4"), (_controle(99), "1")}


def test_varredura_sem_buscar_vencedor_mantem_o_gravado_sem_avisar(db_vazio, monkeypatch):
    """Não pedir o vencedor não é falha (sem aviso) e não apaga o gravado."""
    svc._persistir(db_vazio, [_linha_achado(valor_homologado=200.0)], [])
    r = _varrer(db_vazio, monkeypatch, itens=lambda url: _resp(200, [_item_pncp()]),
                resultados=lambda url: _resp(503), incluir_vencedor=False)
    assert _linhas(db_vazio)[(_CTRL, "4")][:4] == (
        "FARMASA", "99999999000199", svc.STATUS_CONCORRENTE, 200.0)
    assert r["erros"] == []


def test_varredura_com_vencedor_nao_lido_mantem_o_vencedor(db_vazio, monkeypatch):
    svc._persistir(db_vazio, [_linha_achado(valor_homologado=200.0)], [])
    r = _varrer(db_vazio, monkeypatch, itens=lambda url: _resp(200, [_item_pncp()]),
                resultados=lambda url: _resp(503))
    assert r["ok"] is True
    assert _linhas(db_vazio)[(_CTRL, "4")] == (
        "FARMASA", "99999999000199", svc.STATUS_CONCORRENTE, 200.0, "")
    assert r["concorrentes"] == 1          # a contagem bate com o gravado
    assert r["erros"] == []
    assert len(r["incompletos"]) == 1 and "vencedor de 1 item(ns)" in r["incompletos"][0]


def test_varredura_com_resposta_valida_atualiza_o_vencedor(db_vazio, monkeypatch):
    """Controle: com o PNCP respondendo, o vencedor novo substitui o antigo."""
    svc._persistir(db_vazio, [_linha_achado(fornecedor="OUTRA", cnpj_fornecedor="")], [])
    r = _varrer(db_vazio, monkeypatch, itens=lambda url: _resp(200, [_item_pncp()]),
                resultados=lambda url: _resp(200, [_VENCEDOR]))
    fornecedor, cnpj, status, valor, _ = _linhas(db_vazio)[(_CTRL, "4")]
    assert (fornecedor, status, valor) == ("FARMASA", svc.STATUS_CONCORRENTE, 200.0)
    assert r["erros"] == []


# ── Mensagem do fim da varredura (ajuste pedido pelo Luiz em 05/12/2026) ────
# "esses não foram consultados de verdade" vale para erro de busca; o par lido
# só em parte ganha texto próprio na mensagem e nas duas telas.

def _mensagem(**resultado):
    from app.routers import pncp as router_pncp
    return router_pncp._mensagem_final({"resultado": {"ok": True, **resultado}})


def test_mensagem_so_com_erro_de_busca_fica_igual():
    assert _mensagem(erros=["a", "b"]) == (
        "Concluída com 2 alvo(s) com erro de busca "
        "— esses não foram consultados de verdade.")


def test_mensagem_com_alvo_lido_so_em_parte():
    msg = _mensagem(erros=[], incompletos=["x"])
    assert "1 alvo(s) lido(s) só em parte" in msg
    assert "o que já estava gravado" in msg
    assert "não foram consultados" not in msg


def test_mensagem_com_os_dois_casos():
    assert _mensagem(erros=["a"], incompletos=["x", "y"]) == (
        "Concluída com 1 alvo(s) com erro de busca — esses não foram consultados "
        "de verdade; 2 alvo(s) lido(s) só em parte — o PNCP não respondeu para "
        "algumas compras ou vencedores, e o que já estava gravado nesses foi mantido.")


def test_rota_entrega_o_aviso_de_lido_so_em_parte(monkeypatch):
    # Ligação: `_executar_varredura` usa `_mensagem_final` e repassa a lista
    # `incompletos` no resultado que a tela lê pelo /varredura/status.
    from types import SimpleNamespace

    from app.routers import pncp as rota

    class _Svc:
        def alvos_por_pares(self, db, pares, limite=None):
            return pd.DataFrame([{"cnpj_orgao": p["cnpj"], "principio_ativo": p["principio_ativo"]}
                                 for p in pares])

        def varrer(self, db, alvos, **kw):
            return {"ok": True, "erros": [], "cancelado": False,
                    "incompletos": ["RITUXIMABE @ 00394544000851: PNCP sem resposta"]}

    monkeypatch.setattr(rota, "_svc", lambda: _Svc())
    monkeypatch.setattr("app.deps.get_backend", lambda: SimpleNamespace(db=None))
    monkeypatch.setattr(rota, "_estado", {"rodando": True, "mensagem": "", "erro": "",
                                          "resultado": None, "cancelar": False})
    req = rota.VarrerRequest(pares=[{"cnpj": "00394544000851", "principio_ativo": "RITUXIMABE"}])
    rota._executar_varredura(req, None)
    assert rota._estado["mensagem"] == (
        "Concluída com 1 alvo(s) lido(s) só em parte — o PNCP não respondeu para "
        "algumas compras ou vencedores, e o que já estava gravado nesses foi mantido.")
    assert rota._estado["resultado"]["incompletos"] == [
        "RITUXIMABE @ 00394544000851: PNCP sem resposta"]


def test_mensagem_sem_pendencia():
    assert _mensagem(erros=[], incompletos=[]) == "Concluída."


def test_mensagem_de_falha_e_de_cancelamento_nao_mudam():
    from app.routers import pncp as router_pncp
    assert router_pncp._mensagem_final({"erro": "canário"}) == "Falhou: canário"
    assert router_pncp._mensagem_final(
        {"resultado": {"cancelado": True, "incompletos": ["x"]}}) == (
        "Cancelada — o que já foi achado foi gravado.")


@pytest.mark.parametrize("tela", ["components/PncpTab.jsx", "pages/ContratosPage.jsx"])
def test_telas_mostram_alvo_lido_so_em_parte(tela):
    from pathlib import Path
    jsx = (Path(__file__).resolve().parents[1] / "web" / "frontend" / "src" / tela
           ).read_text(encoding="utf-8")
    assert "incompletos?.length > 0" in jsx
    assert "lido(s) só em parte" in jsx
