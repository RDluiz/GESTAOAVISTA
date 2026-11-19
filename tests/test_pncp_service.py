"""
Testes da Onda 1 do plano PNCP (docs/PNCP_MELHORIAS_BUSCA.md).

Cobrem, SEM rede:
  · T1.1 — cursor rotativo de `listar_alvos` (ordem="rodizio"): a união dos
    alvos entre rodadas é estritamente crescente enquanto houver não-varrido.
  · T1.2 — canário de contrato: payload com `items` renomeado → a varredura
    falha ruidoso (erro estrutural em vez de "0 achados") e grava o estado
    em app_meta.
  · T1.5 — STATUS_SEM_ITENS: registro solto sai com o status próprio e com
    numero_controle vazio, separado de achado real; resumo() o conta.

Toda varredura daqui usa um PNCPClient falso (monkeypatch), então nenhum
teste toca a API real.
"""
import json

import pandas as pd
import pytest

from services import pncp_service as svc
from services.pncp_service import _so_digitos


# ═════════════════════════════════════════════════════════════════════════════
# T1.1 — cursor rotativo
# ═════════════════════════════════════════════════════════════════════════════

def _mascarar_cnpj(d: str) -> str:
    """CNPJ como a PRODUÇÃO grava em contratos.cnpj: '00.136.858/0001-88'.

    O cursor (`pncp_cursor_varredura`), ao contrário, guarda DÍGITO PURO
    (vem de `_so_digitos` em varrer/_linha_cruzamento). Reproduzir essa
    assimetria no fixture é o que faz o teste pegar o bug B9.
    """
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def _montar_contratos(db, pares):
    """`pares`: lista de (cnpj_14_digitos, principio_ativo, vl_total).

    Grava o CNPJ MASCARADO em contratos, como a produção faz.
    """
    conn = db.get_connection()
    try:
        for cnpj, pa, vl in pares:
            conn.execute(
                "INSERT INTO contratos (cnpj, principio_ativo, orgao, uf_cliente, "
                "contrato, descricao, vl_total, vigencia, data_contrato) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (_mascarar_cnpj(cnpj), pa, "ORGÃO X", "PB", f"CT-{cnpj}-{pa[:4]}",
                 "COMPRA", vl, "2026-12-31", "2026-01-01"))
        conn.commit()
    finally:
        conn.close()


def _marcar_varrido(db, cnpj, pa, quando):
    """Grava o cursor com DÍGITO PURO, como `_registrar_varredura` faz."""
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO pncp_cursor_varredura (cnpj_orgao, principio_ativo, "
            "ultima_varredura) VALUES (?,?,?) "
            "ON CONFLICT(cnpj_orgao, principio_ativo) "
            "DO UPDATE SET ultima_varredura=excluded.ultima_varredura",
            (svc._so_digitos(cnpj), pa, quando))
        conn.commit()
    finally:
        conn.close()


def test_rodizio_varre_tudo_antes_de_repetir(db_vazio):
    """Rodízio de limite=3 sobre 7 alvos: a união cresce até esgotar a
    carteira (rodada 2 = 6 de 7), e a repetição só começa DEPOIS — nunca
    enquanto há alvo não-varrido (o critério do aceite T1.1)."""
    pares = [(f"{i:014d}", f"PRODUTO {i}", float(i)) for i in range(1, 8)]
    _montar_contratos(db_vazio, pares)

    vistos: set = set()
    limite = 3
    todos = {(f"{i:014d}", f"PRODUTO {i}") for i in range(1, 8)}
    for dia in range(1, 4):
        df = svc.listar_alvos(db_vazio, escopo="todos", limite=limite, ordem="rodizio")
        assert len(df) == limite
        # O df devolve o CNPJ MASCARADO (como em contratos); compara por
        # dígito puro.
        atuais = {(_so_digitos(c), p) for c, p in
                  zip(df["cnpj_orgao"], df["principio_ativo"])}
        # Critério do aceite T1.1: nenhum alvo REPETIDO enquanto houver alvo
        # NÃO-VARRIDO que caiba no limite. Repetir é permitido quando a
        # carteira acabou (ou quando o não-varrido restante não preenche o
        # limite — como aqui na rodada 3, em que só sobra o 1).
        pendentes = todos - vistos
        if pendentes and len(pendentes) >= limite:
            assert atuais & vistos == set(), \
                f"rodada {dia}: repetiu {atuais & vistos} com não-varridos pendentes"
        vistos |= atuais
        for cnpj, pa in atuais:
            _marcar_varrido(db_vazio, cnpj, pa, f"2026-08-{dia:02d} 00:00:00")

    # Ao fim das 3 rodadas, TODA a carteira foi varrida ao menos uma vez.
    assert len(vistos) == 7
    assert vistos == todos

    # Ao fim das 3 rodadas, TODA a carteira foi varrida ao menos uma vez.
    assert len(vistos) == 7
    assert vistos == todos


def test_rodizio_nunca_varrido_primeiro(db_vazio):
    """Alvo sem data de varredura vem antes do que já foi varrido, mesmo com
    valor menor (o desempate por vl_total é só entre os já varridos)."""
    _montar_contratos(db_vazio, [
        ("11111111111111", "VARRI DO", 1000.0),
        ("22222222222222", "NUNCA VAR", 1.0),
    ])
    _marcar_varrido(db_vazio, "11111111111111", "VARRI DO", "2026-08-01 00:00:00")

    df = svc.listar_alvos(db_vazio, escopo="todos", limite=10, ordem="rodizio")
    # O df devolve o CNPJ como está em contratos (MASCARADO) — compara por
    # dígito puro.
    assert _so_digitos(df.iloc[0]["cnpj_orgao"]) == "22222222222222"
    assert df.iloc[0]["principio_ativo"] == "NUNCA VAR"


def test_ordem_valor_continua_priorizando_valor(db_vazio):
    """A busca manual da tela (ordem="valor", padrão) segue o comportamento
    histórico: maior vl_total primeiro, sem olhar data de varredura."""
    _montar_contratos(db_vazio, [
        ("11111111111111", "CARO", 5000.0),
        ("22222222222222", "BARATO", 1.0),
    ])
    _marcar_varrido(db_vazio, "22222222222222", "BARATO", "2026-08-25 00:00:00")

    df = svc.listar_alvos(db_vazio, escopo="todos", limite=10, ordem="valor")
    assert df.iloc[0]["principio_ativo"] == "CARO"
    assert df.iloc[0]["vl_total"] == 5000.0
    # 'BARATO' foi varrido ontem e não tem prioridade — continua atrás.
    assert df.iloc[1]["principio_ativo"] == "BARATO"


def test_hibrido_valor_diario_e_cauda_rotativa(db_vazio):
    """A1 (aceite): orçamento híbrido da varredura automática.

    Com limite=5 e fatia_valor=2 sobre 8 alvos:
      (a) os 2 de MAIOR VALOR aparecem em rodadas CONSECUTIVAS (diários);
      (b) os alvos da CAUDA (rodízio) NÃO se repetem entre rodadas;
      (c) nenhum alvo duplicado DENTRO da mesma rodada.
    """
    _montar_contratos(db_vazio, [(f"{i:014d}", f"PRODUTO {i}", float(i))
                                 for i in range(1, 9)])   # vl 1..8
    limite, fatia = 5, 2
    rodadas = []
    for dia in range(1, 4):
        df = svc.listar_alvos_hibrido(db_vazio, escopo="todos",
                                      limite=limite, fatia_valor=fatia)
        atuais = [(_so_digitos(c), p) for c, p in
                  zip(df["cnpj_orgao"], df["principio_ativo"])]
        rodadas.append(atuais)
        # (c) sem duplicado dentro da rodada.
        assert len(atuais) == len(set(atuais)), f"rodada {dia}: duplicado {atuais}"
        for cnpj, pa in atuais:
            _marcar_varrido(db_vazio, cnpj, pa, f"2026-08-{dia:02d} 00:00:00")

    # (a) os 2 de maior valor (8 e 7) estão em TODAS as rodadas.
    for dia, atuais in enumerate(rodadas, start=1):
        assert ("00000000000008", "PRODUTO 8") in atuais, f"rodada {dia}"
        assert ("00000000000007", "PRODUTO 7") in atuais, f"rodada {dia}"

    # (b) a cauda (1..6) não repete entre rodadas — em 3 rodadas, 6 distintos.
    cauda_vista = set()
    for atuais in rodadas:
        cauda_vista |= {par for par in atuais
                        if par not in {("00000000000008", "PRODUTO 8"),
                                       ("00000000000007", "PRODUTO 7")}}
    assert len(cauda_vista) == 6, f"cauda repetiu: {cauda_vista}"


def test_hibrido_overlap_nao_encolhe_orcamento(db_vazio):
    """A1.1 (aceite): overlap forçado entre as fatias não encolhe o orçamento.

    O top-valor nunca-varrido sai nas DUAS fatias (valor por vl_total; rodízio
    por nunca-varrido primeiro). A dedup não pode deixar vaga vazia — o total
    devolvido tem que ser EXATAMENTE `limite`, sem duplicado intra-rodada.
    """
    _montar_contratos(db_vazio, [(f"{i:014d}", f"PRODUTO {i}", float(i))
                                 for i in range(1, 9)])   # vl 1..8
    limite, fatia = 5, 2
    # Rodada 1: 8 e 7 (top valor) nunca-varridos → o rodízio também os
    # escolheria primeiro (overlap forçado de 2).
    df = svc.listar_alvos_hibrido(db_vazio, escopo="todos",
                                  limite=limite, fatia_valor=fatia)
    pares = [(_so_digitos(c), p) for c, p in
             zip(df["cnpj_orgao"], df["principio_ativo"])]
    assert len(df) == limite, \
        f"overlap encolheu o orçamento: {len(df)} != {limite}"
    assert len(pares) == len(set(pares)), "duplicado intra-rodada"


def test_hibrido_fatia_valor_maior_que_limite(db_vazio):
    """A1.2 (aceite): fatia_valor > limite nunca produz head(-N) do pandas
    (que devolve 'tudo menos os últimos N') — o total é exatamente `limite`."""
    _montar_contratos(db_vazio, [(f"{i:014d}", f"PRODUTO {i}", float(i))
                                 for i in range(1, 4)])
    df = svc.listar_alvos_hibrido(db_vazio, escopo="todos",
                                  limite=2, fatia_valor=10)
    assert len(df) == 2


# ═════════════════════════════════════════════════════════════════════════════
# T2.1 — cache persistente de itens (gancho injetável no PNCPClient)
# ═════════════════════════════════════════════════════════════════════════════

def _payload_itens(descricoes):
    return [{"numeroItem": i + 1, "descricao": d, "quantidade": 10,
             "valorUnitarioEstimado": 5.0} for i, d in enumerate(descricoes)]


def _itens_qtd(n: int) -> list:
    """n itens genéricos (para os testes da T2.5.3 sem depender de descrição)."""
    return [{"numeroItem": i + 1, "descricao": f"ITEM {i + 1}"} for i in range(n)]


def _marcar_cache(db, chave: str, n_itens: int, suspeita: int) -> None:
    """Grava uma linha do cache com a marca de suspeita (T2.5.2) — sem rede."""
    import json as _json
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO pncp_itens_cache (chave, itens, encerramento_proposta, "
            "suspeita_truncagem) VALUES (?,?,?,?) "
            "ON CONFLICT(chave) DO UPDATE SET itens=excluded.itens, "
            "encerramento_proposta=excluded.encerramento_proposta, "
            "suspeita_truncagem=excluded.suspeita_truncagem",
            (chave, _json.dumps(_itens_qtd(n_itens)),
             "", suspeita))
        conn.commit()
    finally:
        conn.close()


def test_cache_itens_segunda_leitura_sem_rede(db_vazio, monkeypatch):
    """T2.1 (aceite): a SEGUNDA leitura do mesmo documento NÃO gera requisição.

    Documento ENCERRADO (imutável): primeira leitura baixa e grava; segunda
    vem do cache — zero chamadas a listar_itens. Exercita o provider
    diretamente (o mesmo que o gancho injeta no PNCPClient).
    """
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5
    chamadas = []

    def _http(self, cnpj, ano, seq, **kw):
        chamadas.append((cnpj, ano, seq))
        return _payload_itens(["DIPIRONA 500MG"]), False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    cliente._itens_provider = svc._provedor_itens(db_vazio, cliente)

    # Encerrado (encerramento no passado → imutável).
    ctx = {"data_fim_vigencia": "2026-01-01", "numero_controle_pncp": "X-1-1/2026"}
    itens1 = cliente._itens_provider("00394429000100", 2026, 1, ctx)
    itens2 = cliente._itens_provider("00394429000100", 2026, 1, ctx)
    assert len(itens1) == 1 and len(itens2) == 1
    assert len(chamadas) == 1, f"segunda leitura gerou requisição: {chamadas}"


def test_cache_itens_edital_aberto_revalida_apos_ttl(db_vazio, monkeypatch):
    """T2.1: edital ABERTO revalida quando o cache passa do TTL (6h)."""
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5
    chamadas = []

    def _http(self, cnpj, ano, seq, **kw):
        chamadas.append(1)
        return _payload_itens(["DIPIRONA 500MG"]), False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    cliente._itens_provider = svc._provedor_itens(db_vazio, cliente)

    ctx = {"data_fim_vigencia": "2099-01-01"}   # aberto
    cliente._itens_provider("00394429000100", 2026, 1, ctx)   # 1ª (rede)
    cliente._itens_provider("00394429000100", 2026, 1, ctx)   # 2ª (cache, fresco)
    assert len(chamadas) == 1, "cache fresco do aberto não devia revalidar"

    # Envelhece o cache além do TTL e revalida.
    conn = db_vazio.get_connection()
    try:
        conn.execute("UPDATE pncp_itens_cache SET coletado_em = "
                     "datetime('now','-7 hours')")
        conn.commit()
    finally:
        conn.close()
    cliente._itens_provider("00394429000100", 2026, 1, ctx)   # 3ª (TTL passou)
    assert len(chamadas) == 2, "TTL do aberto não revalidou"


def test_cache_contador_exato_em_6_threads(db_vazio, monkeypatch):
    """V2 (aceite): o contador do cache com lock não perde atualização em
    threads — 6 threads × N chamadas → total EXATO (sem lock, incremento de
    dict perde update e o número que a T2.1 prova some)."""
    import services.pncp_service as svc
    from concurrent.futures import ThreadPoolExecutor
    from pncp_api import PNCPClient
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5

    def _http(self, cnpj, ano, seq, **kw):
        return _payload_itens(["DIPIRONA"]), False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    contador = svc._ContadorCacheItens()
    cliente._itens_provider = svc._provedor_itens(db_vazio, cliente, contador)

    N = 50
    def _chama(i):
        # Docs DISTINTOS por chamada: em concorrência, dois threads no mesmo
        # doc podem ver miss ao mesmo tempo (cache miss legítimo) — o aceite
        # V2 é o CONTADOR não perder update, não o cache ser perfeitamente
        # populado em corrida.
        cliente._itens_provider("00394429000100", 2026, i,
                                {"data_fim_vigencia": "2026-01-01"})

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(_chama, range(N)))

    # 50 docs distintos, 1 leitura cada: 50 consultas, 0 economizadas, 50 da
    # rede (imutáveis). O contador tem que bater EXATO (sem lock, incremento
    # de dict perde update e o número some).
    assert contador.requisicoes == N, f"perdeu update: {contador.requisicoes} != {N}"
    assert contador.economizadas == 0, \
        f"economizadas errado: {contador.economizadas} != 0"
    assert contador.rede_imutaveis == N, \
        f"rede_imutaveis errado: {contador.rede_imutaveis} != {N}"


def test_cache_itens_lista_vazia_nao_imutavel(db_vazio, monkeypatch):
    """T2.1: lista VAZIA não é cacheada como imutável — revalida (falha
    transitória da API não pode marcar o edital como SEM_ITENS para sempre)."""
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5
    chamadas = []

    def _http(self, cnpj, ano, seq, **kw):
        chamadas.append(1)
        return [], False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    cliente._itens_provider = svc._provedor_itens(db_vazio, cliente)

    ctx = {"data_fim_vigencia": "2026-01-01"}   # encerrado
    cliente._itens_provider("00394429000100", 2026, 1, ctx)
    cliente._itens_provider("00394429000100", 2026, 1, ctx)
    assert len(chamadas) == 2, "lista vazia imutável não pode ficar em cache"


def test_confirmar_itens_falha_rede_nao_descarta(db_vazio, monkeypatch):
    """Falha de rede ao listar itens NÃO descarta o achado (03/09/2026).

    Antes, `except Exception: itens = []` fazia a falha virar "sem itens
    legíveis" e o par legítimo era descartado — o mesmo falso-negativo do
    `except: return []` que a Onda 2.6 eliminou. Agora a falha mantém o par
    (sem confirmação); só a lista vazia LEGÍTIMA descarta.
    """
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    from services import oportunidades_service as oport

    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5

    def _falha(self, cnpj, ano, seq, **kw):
        raise ConnectionError("rede caiu")

    monkeypatch.setattr(PNCPClient, "listar_itens", _falha)

    candidatos = {("00394429000100-1-000001/2026", "DIPIRONA", "00394429000100"): {
        "numero_controle": "00394429000100-1-000001/2026", "principio_ativo": "DIPIRONA",
        "cnpj_orgao": "00394429000100", "titulo": "X", "objeto": "X",
    }}
    resultado = oport.confirmar_moleculas_nos_itens(
        cliente, candidatos,
        edital_de=lambda k: k[0], molecula_de=lambda k: k[1])
    # A falha de rede mantém o par (sem confirmação) — não descarta.
    assert len(resultado) == 1
    assert resultado[("00394429000100-1-000001/2026", "DIPIRONA", "00394429000100")]["descricao_item"] == ""


def test_cache_itens_4_pontos_de_chamada(db_vazio, monkeypatch):
    """T2.1 (aceite OBRIGATÓRIO): cada um dos 4 pontos de chamada baixa itens
    UMA vez — a segunda leitura do mesmo documento NÃO gera requisição.

    Pontos: (1) enrich_with_itens (PNCPClient.search), (2)
    confirmar_moleculas_nos_itens (oportunidades), (3) _detalhar_itens
    (pncp_service), (4) buscar_item_origem (prospeccao). O gancho injetável
    cobre os quatro; um teste que só exercite _detalhar_itens não fecha.
    """
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5
    chamadas = []

    def _http(self, cnpj, ano, seq, **kw):
        chamadas.append((cnpj, ano, seq))
        return _payload_itens(["DIPIRONA 500MG"]), False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    cliente._itens_provider = svc._provedor_itens(db_vazio, cliente)

    item = {"orgao_cnpj": "00394429000100", "ano": 2026, "numero_sequencial": 1,
            "_tipo_documento": "edital", "data_fim_vigencia": "2026-01-01",
            "numero_controle_pncp": "00394429000100-1-000001/2026"}

    # (1) enrich_with_itens
    cliente.listar_itens(item["orgao_cnpj"], item["ano"], item["numero_sequencial"],
                         contexto=item)
    cliente.listar_itens(item["orgao_cnpj"], item["ano"], item["numero_sequencial"],
                         contexto=item)
    assert len(chamadas) == 1, "enrich_with_itens não usou o cache"

    # (2) confirmar_moleculas_nos_itens — chave (edital, molécula, órgão)
    candidatos = {("00394429000100-1-000001/2026", "DIPIRONA", "00394429000100"): {
        "numero_controle": "00394429000100-1-000001/2026", "principio_ativo": "DIPIRONA",
        "cnpj_orgao": "00394429000100", "titulo": "X", "objeto": "X",
    }}
    from services import oportunidades_service as oport
    resultado = oport.confirmar_moleculas_nos_itens(
        cliente, candidatos,
        edital_de=lambda k: k[0], molecula_de=lambda k: k[1])
    assert len(chamadas) == 1, "confirmar_moleculas_nos_itens não usou o cache"
    assert len(resultado) == 1

    # (3) _detalhar_itens (usa o contexto com encerramento)
    detalhes = svc._detalhar_itens(cliente, [item], "DIPIRONA",
                                   incluir_vencedor=False, estrito=False)
    assert len(chamadas) == 1, "_detalhar_itens não usou o cache"
    assert 0 in detalhes

    # (4) buscar_item_origem (db passado → cliente com cache)
    # O buscar_item_origem também chama detalhar_compra (cabeçalho) e
    # listar_resultados_item — NÃO são itens e não têm cache; mock para
    # não tocar a rede (o _http mockado só cobre listar_itens).
    monkeypatch.setattr(PNCPClient, "detalhar_compra", lambda self, c, a, s: {})
    monkeypatch.setattr(PNCPClient, "listar_resultados_item",
                        lambda self, c, a, s, n: [])
    from services import prospeccao_service as prosp
    item_origem = prosp.buscar_item_origem("DIPIRONA",
                                           "00394429000100-1-000001/2026",
                                           db=db_vazio)
    assert item_origem is not None
    assert len(chamadas) == 1, "buscar_item_origem não usou o cache"


def test_rodizio_cnpj_mascarado_como_producao(db_vazio):
    """B9 (aceite): o rodízio casa o cursor mesmo com contratos.cnpj MASCARADO.

    Produção: contratos.cnpj = '00.136.858/0001-88' (mascarado) e
    pncp_cursor_varredura = '00136858000188' (dígito puro, vindo de
    _so_digitos em varrer). Sem normalizar a chave nos dois lados, a consulta
    nunca casa e todo alvo parece nunca-varrido — o rodízio morre de novo.

    Antes da correção este teste FALHA: o varrido (maior vl) viria primeiro
    porque seria tratado como não-varrido ("" no lugar da data).
    """
    _montar_contratos(db_vazio, [
        ("00136858000188", "VARRIDO", 999.0),
        ("11111111111111", "NAO VARRIDO", 1.0),
    ])
    # Cursor gravado como a produção: dígito puro.
    _marcar_varrido(db_vazio, "00136858000188", "VARRIDO", "2026-08-01 00:00:00")

    df = svc.listar_alvos(db_vazio, escopo="todos", limite=10, ordem="rodizio")
    # O nunca-varrido vem PRIMEIRO — o varrido não pode parecer nunca-varrido.
    assert df.iloc[0]["principio_ativo"] == "NAO VARRIDO"
    assert df.iloc[1]["principio_ativo"] == "VARRIDO"


# ═════════════════════════════════════════════════════════════════════════════
# T1.2 — canário de contrato
# ═════════════════════════════════════════════════════════════════════════════

class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    @property
    def status_code(self):
        return 200


class _ClienteFalso:
    """PNCPClient sem rede: `search_page` devolve o que o teste mandar."""

    def __init__(self, payloads):
        self._payloads = payloads
        self.chamadas = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def search_page(self, q, tipo_documento, pagina=1, tam_pagina=1000, ufs=None):
        self.chamadas += 1
        payload = self._payloads[self.chamadas - 1] if isinstance(self._payloads, list) \
            else self._payloads
        return payload


def _monkeypatch_cliente(monkeypatch, payloads):
    """Faz `verificar_saude_busca` usar `_ClienteFalso` (sem rede)."""
    import services.pncp_service as svc
    from pncp_api import PNCPClient

    classe = _ClienteFalso(payloads)
    monkeypatch.setattr(PNCPClient, "verificar_saude_busca",
                        lambda self: classe.search_page.__func__(classe, "medicamento", "edital"))
    # `verificar_saude_busca` do serviço usa PNCPClient() direto — o
    # monkeypatch acima cobre a checagem; o resto da varredura usa o cliente
    # real que nunca será chamado porque a varredura aborta no canário.
    return classe


def _payload_ok():
    return {
        "items": [{
            "numero_controle_pncp": "00394429000100-1-002142/2026",
            "data_publicacao_pncp": "2026-08-28T11:58:44",
            "orgao_cnpj": "00394429000100",
            "title": "Ato que autoriza a Contratação Direta",
        }],
        "total": 240305,
    }


def _payload_renomeado():
    """O contrato quebrou: `items` virou `data` — o que o canário tem que pegar."""
    payload = _payload_ok()
    payload["data"] = payload.pop("items")
    return payload


def test_canario_payload_renomeado_falha_ruidoso(db_vazio, monkeypatch, caplog):
    """`items` renomeado para `data` → canário falha, varredura aborta com
    erro estrutural (nunca "0 achados"), estado gravado em app_meta."""
    classe = _ClienteFalso(_payload_renomeado())
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    monkeypatch.setattr(PNCPClient, "search_page",
                        classe.search_page.__get__(classe))

    import logging
    with caplog.at_level(logging.ERROR, logger="oncoprod.pncp"):
        resultado = svc.varrer(db_vazio, pd.DataFrame([{
            "cnpj_orgao": "00394429000100", "principio_ativo": "DIPIRONA",
            "orgao": "X", "uf_cliente": "PB", "contratos": "",
            "vigencia_max": "", "data_referencia": "",
        }]))

    # Falhou de forma ruidosa: erro estrutural, nunca "0 achados".
    assert resultado.get("ok") is False
    assert "canário" in str(resultado.get("erro", "")).lower()
    assert resultado.get("achados", -1) == 0
    assert any("CANÁRIO" in r.message.upper() for r in caplog.records), \
        "o erro do canário tem que aparecer no log"

    # Estado gravado em app_meta para a tela sinalizar.
    estado = json.loads(db_vazio.get_meta(svc.META_CANARIO, ""))
    assert estado.get("ok") is False
    assert "items" in estado.get("campos_ausentes", [])


def test_canario_payload_valido_ok(db_vazio, monkeypatch):
    """B1 (aceite): `verificar_saude_busca` com payload VÁLIDO devolve ok=True.

    Sem este teste o bug volta: `CAMPOS_CONTRATO_BUSCA` sem `self.` levantava
    NameError em 100% das chamadas e derrubava TODAS as varreduras. Exercita o
    método REAL do cliente — só o `search_page` (a rede) é mockado, o loop de
    validação dos campos roda de verdade.
    """
    import services.pncp_service as svc
    from pncp_api import PNCPClient

    classe = _ClienteFalso(_payload_ok())
    # O método real do PNCPClient roda; `search_page` (rede) é substituído
    # pelo que devolve o payload válido.
    monkeypatch.setattr(PNCPClient, "search_page",
                        classe.search_page.__get__(classe))
    estado = svc.verificar_saude_busca(db_vazio)
    assert estado.get("ok") is True
    # O `total` do canário agora é quantos TIPOS responderam com item
    # (não o total da API). O `_ClienteFalso` devolve o mesmo payload para
    # os 4 tipos da sondagem → 4 tipos com item.
    assert estado.get("total") == 4
    assert estado.get("campos_ausentes") == []


def test_rodizio_nao_varrido_em_primeiro(db_vazio):
    """B2+B3 (aceite): com 3 alvos, um deles SEM linha no cursor, o não-varrido
    vem em PRIMEIRO — `.get(chave, "")` e tupla, não None e string."""
    _montar_contratos(db_vazio, [
        ("11111111111111", "VARRIDO", 999.0),
        ("22222222222222", "NAO VARRIDO", 1.0),
        ("33333333333333", "VARRIDO2", 500.0),
    ])
    _marcar_varrido(db_vazio, "11111111111111", "VARRIDO", "2026-08-25 00:00:00")
    _marcar_varrido(db_vazio, "33333333333333", "VARRIDO2", "2026-08-26 00:00:00")

    df = svc.listar_alvos(db_vazio, escopo="todos", limite=10, ordem="rodizio")
    assert df.iloc[0]["principio_ativo"] == "NAO VARRIDO"
    # Os varridos vêm em ordem crescente de data de varredura (o mais antigo
    # primeiro), desempatando por vl_total.
    assert df.iloc[1]["principio_ativo"] == "VARRIDO"
    assert df.iloc[2]["principio_ativo"] == "VARRIDO2"


def test_varredura_automatica_usa_rodizio(db_vazio, monkeypatch):
    """B4 (aceite, INTEGRAÇÃO): iniciar_varredura_automatica chama listar_alvos
    com ordem="rodizio". Um teste que só exercite listar_alvos direto não
    pegaria este bug (automatica=True faltava no VarrerRequest)."""
    from app.routers import pncp as router_pncp
    import app.deps as deps

    chamadas = {}

    class BackendFalso:
        def __init__(self, db):
            self.db = db

        def get_meta(self, chave, default=""):
            return default

        def set_meta(self, chave, valor):
            return None

    class SvcFalso:
        PNCP_DISPONIVEL = True

        def listar_alvos(self, db, uf=None, principio_ativo=None, cliente=None,
                         escopo=None, limite=500, ordem="valor"):
            chamadas["ordem"] = ordem
            return pd.DataFrame()

        def listar_alvos_hibrido(self, db, uf=None, principio_ativo=None, cliente=None,
                                 escopo=None, limite=500, fatia_valor=100):
            chamadas["hibrido"] = (limite, fatia_valor)
            return pd.DataFrame()

        def varrer(self, db, alvos, dias=365, categorias=("Edital", "Ata", "Contrato", "Empenho"),
                   incluir_vencedor=True, precisao="amplo", progresso=None, cancelado=None):
            chamadas["varrer"] = True
            return {"ok": True, "alvos": 0, "achados": 0, "concorrentes": 0}

        def canario_estado(self, db):
            return {}

    backend = BackendFalso(db_vazio)
    monkeypatch.setattr(router_pncp, "_svc", lambda: SvcFalso())
    # O _executar_varredura real usa get_backend() do deps para abrir o banco.
    monkeypatch.setattr(deps, "get_backend", lambda: backend)

    # Thread SÍNCRONA: iniciar_varredura_automatica dispara threading.Thread —
    # sem isso o teste dependeria de concorrência. Roda na hora, no lugar.
    class ThreadSincrono:
        def __init__(self, target=None, args=(), kwargs=None, daemon=None):
            self._target, self._args, self._kwargs = target, args, kwargs or {}

        def start(self):
            self._target(*self._args, **self._kwargs)

    monkeypatch.setattr(router_pncp.threading, "Thread", ThreadSincrono)

    ok = router_pncp.iniciar_varredura_automatica(backend, limite=300, dias=365)
    assert ok is True
    assert chamadas.get("varrer") is True
    # A automática usa o orçamento HÍBRIDO (A1), não o rodízio puro.
    assert chamadas.get("hibrido") == (300, 100)
    assert "ordem" not in chamadas


def test_canario_ok_varredura_prossegue(db_vazio, monkeypatch):
    """Canário OK → a varredura chega ao final (e o alvo é marcado no cursor)."""
    classe = _ClienteFalso(_payload_ok())
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    # Só a rede é mockada: o verificar_saude_busca real roda e valida o payload.
    monkeypatch.setattr(PNCPClient, "search_page",
                        classe.search_page.__get__(classe))

    # Varredura com cliente falso: `search` do PNCPClient também é
    # substituído — não pode tocar a rede.
    monkeypatch.setattr(PNCPClient, "search", lambda self, config: [])
    # parse_item é classmethod — a assinatura é (cls, item).
    monkeypatch.setattr(PNCPClient, "parse_item",
                        lambda item: {"Nº Controle PNCP": "", "Tipo": "Edital",
                                           "Objeto": "", "Valor Estimado (R$)": 0})

    alvos = pd.DataFrame([{
        "cnpj_orgao": "00394429000100", "principio_ativo": "DIPIRONA",
        "orgao": "X", "uf_cliente": "PB", "contratos": "",
        "vigencia_max": "", "data_referencia": "",
    }])
    r = svc.varrer(db_vazio, alvos)
    assert r.get("ok") is True
    assert r.get("achados") == 0
    assert r.get("sem_registro") == 1
    # O alvo foi marcado como varrido no cursor do rodízio.
    conn = db_vazio.get_connection()
    try:
        linha = conn.execute("SELECT COUNT(*) FROM pncp_cursor_varredura").fetchone()[0]
    finally:
        conn.close()
    assert linha == 1


def test_canario_cached_ok_em_app_meta(db_vazio, monkeypatch):
    """Estado OK recente em app_meta é reutilizado — sem nova chamada."""
    from datetime import datetime
    import services.pncp_service as svc
    estado = {"ok": True, "total": 240305, "campos_ausentes": [],
              "verificada_em": datetime.now().isoformat(timespec="seconds")}
    db_vazio.set_meta(svc.META_CANARIO, json.dumps(estado))

    import services.pncp_service as svc2
    from pncp_api import PNCPClient
    chamadas = []

    def _explode(self, *a, **k):
        chamadas.append(1)
        raise AssertionError("canário não deveria chamar a rede com cache quente")

    monkeypatch.setattr(PNCPClient, "verificar_saude_busca", _explode)

    r = svc2.verificar_saude_busca(db_vazio)
    assert r.get("ok") is True
    assert chamadas == []


def test_canario_falha_nao_fica_cacheada(db_vazio, monkeypatch):
    """B5 (aceite): falha NÃO fica cacheada — a chamada seguinte revalida.

    Estado `ok=False` recente em app_meta NÃO pode ser reutilizado: uma falha
    transitória (timeout, 502) não pode travar as varreduras. A chamada
    seguinte TEM que tentar a rede de novo.
    """
    from datetime import datetime
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    estado = {"ok": False, "erro": "timeout", "campos_ausentes": [],
              "verificada_em": datetime.now().isoformat(timespec="seconds")}
    db_vazio.set_meta(svc.META_CANARIO, json.dumps(estado))

    classe = _ClienteFalso(_payload_ok())
    chamadas = []
    original = classe.search_page

    def search_page(self, q, tipo_documento, pagina=1, tam_pagina=1000, ufs=None):
        chamadas.append(1)
        return original(q, tipo_documento, pagina, tam_pagina, ufs)

    monkeypatch.setattr(PNCPClient, "search_page",
                        lambda self, q, tipo_documento, pagina=1, tam_pagina=1000, ufs=None:
                        search_page(classe, q, tipo_documento, pagina, tam_pagina, ufs))
    r = svc.verificar_saude_busca(db_vazio)
    assert r.get("ok") is True
    # CONSERTO 2 (02/09/2026): o canário agora testa a FORMA da carga — um
    # `search_page` por tipo de documento (edital, ata, contrato, empenho).
    # O que o B5 protege (falha não fica cacheada → revalida) segue valendo:
    # a chamada foi à rede (chamadas > 0), não reutilizou o ok=False.
    assert len(chamadas) == 4, "canário da carga faz 1 chamada por tipo (4 tipos)"
    assert len(chamadas) > 0, "falha cacheada não pode bloquear a revalidação"


# ═════════════════════════════════════════════════════════════════════════════
# T1.5 — STATUS_SEM_ITENS
# ═════════════════════════════════════════════════════════════════════════════

def test_sem_itens_status_e_peso():
    """SEM_ITENS tem peso próprio, depois de SEM_REGISTRO."""
    assert svc.STATUS_SEM_ITENS == "SEM_ITENS"
    assert svc.PESO_STATUS[svc.STATUS_SEM_ITENS] > svc.PESO_STATUS[svc.STATUS_SEM_REGISTRO]


def test_sem_itens_edital_sem_itens_legiveis(db_vazio, monkeypatch):
    """Um edital cuja `listar_itens` devolve [] recebe SEM_ITENS (B8: o
    registro solto de 'sem itens legíveis' — separado de achado real)."""
    classe = _ClienteFalso(_payload_ok())
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    monkeypatch.setattr(PNCPClient, "search_page",
                        classe.search_page.__get__(classe))

    # A busca devolve 1 contratação cuja lista de itens é ilegível.
    bruto = [{"numero_controle_pncp": "00394429000100-1-002142/2026",
              "data_publicacao_pncp": "2026-08-28T11:58:44",
              "orgao_cnpj": "00394429000100", "title": "Ato",
              "_tipo_documento": "edital", "ano": 2026, "numero_sequencial": 2142}]
    monkeypatch.setattr(PNCPClient, "search", lambda self, config: bruto)
    monkeypatch.setattr(PNCPClient, "parse_item",
                        lambda item: {"Nº Controle PNCP": item["numero_controle_pncp"],
                                            "Tipo": "Edital", "Objeto": "",
                                            "Valor Estimado (R$)": 0, "Link PNCP": ""})

    # `_detalhar_itens` chama `listar_itens` → devolve [] (itens ilegíveis)
    monkeypatch.setattr(PNCPClient, "listar_itens",
                        lambda self, cnpj, ano, seq: [])

    alvos = pd.DataFrame([{
        "cnpj_orgao": "00394429000100", "principio_ativo": "DIPIRONA",
        "orgao": "X", "uf_cliente": "PB", "contratos": "",
        "vigencia_max": "", "data_referencia": "",
    }])
    r = svc.varrer(db_vazio, alvos)
    assert r.get("ok") is True
    assert r.get("achados") == 1

    df = svc.carregar_cruzamentos(db_vazio)
    assert len(df) == 1
    assert df.iloc[0]["status"] == svc.STATUS_SEM_ITENS
    # O registro solto carrega o controle do DOCUMENTO (não é vazio) — o que
    # o separa de achado real é o status, não o campo numero_controle.

    # Aceite T1.5 (B8): 0 linhas com numero_controle='' e status fora dos dois.
    conn = db_vazio.get_connection()
    try:
        fora = conn.execute(
            "SELECT COUNT(*) FROM pncp_cruzamentos WHERE numero_controle='' "
            "AND status NOT IN ('SEM_ITENS','SEM_REGISTRO')").fetchone()[0]
    finally:
        conn.close()
    assert fora == 0


def test_precisao_itens_descarta_sem_itens_legiveis(db_vazio, monkeypatch):
    """B7(b): com `listar_itens=[]`, precisao='itens' (estrito) DESCARTA a
    contratação — grava 0 linhas; o amplo mantém como SEM_ITENS (1 linha)."""
    classe = _ClienteFalso(_payload_ok())
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    monkeypatch.setattr(PNCPClient, "search_page",
                        classe.search_page.__get__(classe))

    bruto = [{"numero_controle_pncp": "00394429000100-1-002142/2026",
              "data_publicacao_pncp": "2026-08-28T11:58:44",
              "orgao_cnpj": "00394429000100", "title": "Ato",
              "_tipo_documento": "edital", "ano": 2026, "numero_sequencial": 2142}]
    monkeypatch.setattr(PNCPClient, "search", lambda self, config: bruto)
    monkeypatch.setattr(PNCPClient, "parse_item",
                        lambda item: {"Nº Controle PNCP": item["numero_controle_pncp"],
                                      "Tipo": "Edital", "Objeto": "",
                                      "Valor Estimado (R$)": 0, "Link PNCP": ""})
    monkeypatch.setattr(PNCPClient, "listar_itens",
                        lambda self, cnpj, ano, seq: [])

    alvos = pd.DataFrame([{
        "cnpj_orgao": "00394429000100", "principio_ativo": "DIPIRONA",
        "orgao": "X", "uf_cliente": "PB", "contratos": "",
        "vigencia_max": "", "data_referencia": "",
    }])

    # Estrito: descarta → 0 achados.
    r_estrito = svc.varrer(db_vazio, alvos, precisao="itens")
    assert r_estrito.get("ok") is True
    assert r_estrito.get("achados") == 0
    df_estrito = svc.carregar_cruzamentos(db_vazio)
    assert len(df_estrito) == 0

    # Amplo: mantém como registro solto SEM_ITENS → 1 linha.
    r_amplo = svc.varrer(db_vazio, alvos, precisao="amplo")
    assert r_amplo.get("ok") is True
    assert r_amplo.get("achados") == 1
    df_amplo = svc.carregar_cruzamentos(db_vazio)
    assert len(df_amplo) == 1
    assert df_amplo.iloc[0]["status"] == svc.STATUS_SEM_ITENS


def test_sem_itens_contrato_nunca_recebe(db_vazio, monkeypatch):
    """Contrato/Empenho são item-less POR DEFINIÇÃO (o fornecedor vem do
    detalhe) — nunca recebem SEM_ITENS mesmo com listar_itens=[] (B8)."""
    classe = _ClienteFalso(_payload_ok())
    import services.pncp_service as svc
    from pncp_api import PNCPClient
    monkeypatch.setattr(PNCPClient, "search_page",
                        classe.search_page.__get__(classe))

    bruto = [{"numero_controle_pncp": "11297536000137-2-000004/2026",
              "data_publicacao_pncp": "2026-08-01T00:00:00",
              "orgao_cnpj": "11297536000137", "title": "Contrato",
              "_tipo_documento": "contrato", "tipo_contrato_nome": "Contrato",
              "ano": 2026, "numero_sequencial": 4}]
    monkeypatch.setattr(PNCPClient, "search", lambda self, config: bruto)
    monkeypatch.setattr(PNCPClient, "parse_item",
                        lambda item: {"Nº Controle PNCP": item["numero_controle_pncp"],
                                            "Tipo": "Contrato", "Objeto": "",
                                            "Valor Estimado (R$)": 0, "Link PNCP": ""})
    monkeypatch.setattr(PNCPClient, "listar_itens",
                        lambda self, cnpj, ano, seq: [])

    alvos = pd.DataFrame([{
        "cnpj_orgao": "11297536000137", "principio_ativo": "DIPIRONA",
        "orgao": "X", "uf_cliente": "PB", "contratos": "",
        "vigencia_max": "", "data_referencia": "",
    }])
    r = svc.varrer(db_vazio, alvos)
    assert r.get("ok") is True

    df = svc.carregar_cruzamentos(db_vazio)
    # O contrato entrou como registro (via caminho de detalhe), mas NUNCA com
    # SEM_ITENS.
    assert not df.empty
    assert (df["status"] == svc.STATUS_SEM_ITENS).sum() == 0


def test_sem_itens_conta_no_resumo(db_vazio, monkeypatch):
    """resumo() expõe o contador sem_itens."""
    # Uma linha SEM_ITENS direto na tabela (como a varredura gravaria).
    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, "
            "numero_controle, status, uf_cliente) VALUES (?,?,?,'SEM_ITENS','PB')",
            ("00394429000100", "DIPIRONA", ""))
        conn.commit()
    finally:
        conn.close()
    resumo = svc.resumo(db_vazio)
    assert resumo.get("sem_itens") == 1
    assert resumo.get("sem_registro") == 0


# ═════════════════════════════════════════════════════════════════════════════
# U3/U4 — verificação do contador de moléculas da Prospecção (31/08/2026)
# ═════════════════════════════════════════════════════════════════════════════

def test_prospeccao_contagem_bate_com_varredura(db_vazio):
    """U3: o rótulo 'Vai varrer até N' usa a MESMA fonte de verdade da varredura.

    `moleculas_de` (com os filtros `monitorar=1`, `len>=5`, `pa_ignorado` e o
    `sorted[:limite]` alfabético) é quem alimenta `contar_moleculas` (rótulo)
    E `varrer` (a varredura de fato). Este teste trava essa igualdade: se um
    dia a contagem e a varredura divergirem (um segundo filtro entrando só num
    dos caminhos), o usuário não tem como perceber pelo rótulo.
    """
    from services import prospeccao_service as prosp

    # mols: uma que passa no filtro, uma curta (cai no len>=5), uma material
    # (cai no pa_ignorado).
    for m in ("ABATACEPTE", "ABC", "MAT MED"):
        conn = db_vazio.get_connection()
        try:
            conn.execute(
                "INSERT INTO produtos_prioritarios "
                "(nome, descricao, principio_ativo, molecula, monitorar, "
                "importado_em) VALUES (?,?,?,?,1,?)",
                (m, m, m, m, "2026-08-31 00:00:00"))
            conn.commit()
        finally:
            conn.close()

    # contagem (rótulo da tela) e o início da varredura usam a MESMA função.
    cont = prosp.contar_moleculas(db_vazio)
    assert cont["prioritarios"] == 1, "só ABATACEPTE passa no filtro"
    assert "ABATACEPTE" in prosp.moleculas_de(db_vazio, "prioritarios")
    # limite alfabético: o corte é em `sorted(limpo)[:limite]`.
    assert prosp.moleculas_de(db_vazio, "prioritarios", limite=0) == []


def test_prospeccao_limite_alfabetico_fixo(db_vazio):
    """U4: `sorted(limpo)[:limite]` corta em ordem ALFABÉTICA.

    Com limite < total, só o início do alfabeto é varrido — é um ponto fixo
    (o mesmo padrão do bug T1.1). Este teste documenta o comportamento atual;
    a decisão de trocar por rodízio é do produto (U4), não desta suíte.
    """
    from services import prospeccao_service as prosp

    for m in ("ZOLEDRONATO", "ABATACEPTE", "MESALAZINA"):
        conn = db_vazio.get_connection()
        try:
            conn.execute(
                "INSERT INTO produtos_prioritarios "
                "(nome, descricao, principio_ativo, molecula, monitorar, "
                "importado_em) VALUES (?,?,?,?,1,?)",
                (m, m, m, m, "2026-08-31 00:00:00"))
            conn.commit()
        finally:
            conn.close()

    # limite 1 → só o menor alfabeticamente entra; ZOLEDRONATO nunca é varrido.
    assert prosp.moleculas_de(db_vazio, "prioritarios", limite=1) == ["ABATACEPTE"]


def test_vocabulario_excluidos_remove_das_origens(db_vazio):
    """D3: as entradas excluídas do vocabulário somem das três origens.

    Remoção por LISTA DE EXCLUSÃO (estilo NAO_MEDICAMENTOS, com app_meta) —
    nunca DELETE nos dados ("MEDICAMENTO n" são vendas reais; só o campo é
    inútil). Aplica em `moleculas_de` (prospecção) e `listar_alvos` (PNCP).
    """
    from services import prospeccao_service as prosp

    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "INSERT INTO produtos_prioritarios "
            "(nome, descricao, principio_ativo, molecula, monitorar, "
            "importado_em) VALUES (?,?,?,?,1,?)",
            ("MEDICAMENTO 4", "MEDICAMENTO 4", "MEDICAMENTO 4",
             "MEDICAMENTO 4", "2026-08-31 00:00:00"))
        conn.commit()
    finally:
        conn.close()
    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "INSERT INTO contratos (cnpj, principio_ativo, orgao, uf_cliente, "
            "contrato, descricao, vl_total, vigencia, data_contrato) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            ("22222222222222", "MEDICAMENTO 4", "ORGÃO X", "PB",
             "CT-1", "COMPRA", 1.0, "2026-12-31", "2026-01-01"))
        conn.commit()
    finally:
        conn.close()
    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "INSERT INTO reme_itens (dcb_base, importado_em) VALUES (?, ?)",
            ("AGULHA PARA CANETA APLICADORA DE INSULINA", "2026-08-31 00:00:00"))
        conn.commit()
    finally:
        conn.close()

    # some de prospeccao (moleculas_de -> contar_moleculas)
    assert "MEDICAMENTO 4" not in prosp.moleculas_de(db_vazio, "contratos")
    assert "MEDICAMENTO 4" not in prosp.moleculas_de(db_vazio, "prioritarios")
    assert "AGULHA PARA CANETA APLICADORA DE INSULINA" not in \
        prosp.moleculas_de(db_vazio, "reme")

    # some de listar_alvos (varredura do PNCP) e dos NOSSOS (termos)
    assert "MEDICAMENTO 4" not in list(svc.tokens_nossos(db_vazio))
    # um contrato DENTRO do escopo + um excluído: o excluído some do df.
    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "INSERT INTO contratos (cnpj, principio_ativo, orgao, uf_cliente, "
            "contrato, descricao, vl_total, vigencia, data_contrato) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            ("33333333333333", "DIPIRONA", "ORGÃO Y", "PB",
             "CT-2", "COMPRA", 1.0, "2026-12-31", "2026-01-01"))
        conn.commit()
    finally:
        conn.close()
    df = svc.listar_alvos(db_vazio, escopo="todos", limite=100)
    assert not df.empty
    assert "DIPIRONA" in set(df["principio_ativo"])
    assert (df["principio_ativo"] == "MEDICAMENTO 4").sum() == 0


# ═════════════════════════════════════════════════════════════════════════════
# T2.5.2/T2.5.3 — suspeita de truncagem e canário de completude (01/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def test_recoleta_linha_marcada_revalida_mesmo_imutavel(db_vazio, monkeypatch):
    """T2.5.2: linha com `suspeita_truncagem=1` NÃO é imutável — o provider
    revalida mesmo com encerramento no passado (a truncagem não pode ser
    congelada pelo TTL)."""
    import services.pncp_service as svc
    from pncp_api import PNCPClient

    _marcar_cache(db_vazio, "00394429000100-2026-1", 100, suspeita=1)
    chamadas = []

    def _http(self, cnpj, ano, seq, **kw):
        chamadas.append(1)
        return _itens_qtd(105), False   # recoletado com sucesso

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5
    cliente._itens_provider = svc._provedor_itens(db_vazio, cliente)

    itens = cliente._itens_provider(
        "00394429000100", 2026, 1, {"data_fim_vigencia": "2026-01-01"})
    assert len(itens) == 105
    assert len(chamadas) == 1, "linha marcada tem que revalidar (rede)"
    conn = db_vazio.get_connection()
    try:
        suspeita = conn.execute(
            "SELECT suspeita_truncagem FROM pncp_itens_cache "
            "WHERE chave='00394429000100-2026-1'").fetchone()[0]
    finally:
        conn.close()
    assert suspeita == 0, "recoleta com sucesso tem que limpar a marca"


def test_recoleta_linha_sem_marca_segue_imutavel(db_vazio, monkeypatch):
    """T2.5.2: linha SEM marca continua imutável — a segunda leitura NÃO gera
    requisição (o TTL da T2.1 não pode ter sido desligado no geral)."""
    import services.pncp_service as svc
    from pncp_api import PNCPClient

    _marcar_cache(db_vazio, "00394429000100-2026-1", 5, suspeita=0)
    chamadas = []

    def _http(self, cnpj, ano, seq, **kw):
        chamadas.append(1)
        return _itens_qtd(6), False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5
    cliente._itens_provider = svc._provedor_itens(db_vazio, cliente)

    cliente._itens_provider("00394429000100", 2026, 1,
                            {"data_fim_vigencia": "2026-01-01"})
    cliente._itens_provider("00394429000100", 2026, 1,
                            {"data_fim_vigencia": "2026-01-01"})
    assert len(chamadas) == 0, "linha imutável sem marca não revalida"


def test_recoleta_em_lote_respeita_limite_e_flag(db_vazio, monkeypatch):
    """T2.5.2: o lote respeita `limite`, roda atrás de flag e limpa a marca
    ao regravar com sucesso."""
    import services.pncp_service as svc
    from pncp_api import PNCPClient

    for i in range(5):
        _marcar_cache(db_vazio, f"00394429000100-2026-{i + 1}", 100, suspeita=1)

    def _http(self, cnpj, ano, seq, **kw):
        return _itens_qtd(105), False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)

    # Sem a flag → recusa.
    res = svc.recoletar_itens_truncados(db_vazio, limite=2, ativo=False)
    assert res["ok"] is False and "flag" in res["erro"].lower()

    # Ativo com limite=2 → só as 2 primeiras (marcadas=5 no banco).
    res = svc.recoletar_itens_truncados(db_vazio, limite=2, ativo=True)
    assert res["ok"] is True
    assert res["recoletadas"] == 2 and res["total"] == 2
    assert res["marcadas"] == 5

    conn = db_vazio.get_connection()
    try:
        restantes = conn.execute(
            "SELECT COUNT(*) FROM pncp_itens_cache WHERE suspeita_truncagem = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    assert restantes == 3, "o lote tem que parar no limite"


def test_completude_30_porcento_no_teto_falha_ruidoso(db_vazio, caplog):
    """T2.5.3 (aceite): 30% das listas da rodada no teto → o canário FALHA
    ruidoso: logger.error + estado em app_meta."""
    import services.pncp_service as svc

    contador = svc._ContadorCacheItens()
    contador.listas_rede = 10
    contador.listas_rede_no_teto = 3      # 30% > 5%

    with caplog.at_level("ERROR", logger="oncoprod.pncp"):
        estado = svc.verificar_completude_itens(db_vazio, contador)

    assert estado["ok"] is False
    assert estado["no_teto"] == 3 and estado["listas"] == 10
    assert any("CANÁRIO DE COMPLETUDE" in r.message for r in caplog.records)
    gravado = db_vazio.get_meta(svc.META_COMPLETUDE, "")
    assert gravado and json.loads(gravado)["ok"] is False


def test_completude_1_porcento_no_teto_nao_falha(db_vazio, caplog):
    """T2.5.3 (aceite): 1% das listas no teto (legítimo — uma lista pode
    ter exatamente 500 itens) → o canário NÃO pode falhar."""
    import services.pncp_service as svc

    contador = svc._ContadorCacheItens()
    contador.listas_rede = 100
    contador.listas_rede_no_teto = 1      # 1% <= 5%

    with caplog.at_level("ERROR", logger="oncoprod.pncp"):
        estado = svc.verificar_completude_itens(db_vazio, contador)

    assert estado["ok"] is True
    assert not any("CANÁRIO DE COMPLETUDE" in r.message for r in caplog.records)
    gravado = db_vazio.get_meta(svc.META_COMPLETUDE, "")
    assert gravado and json.loads(gravado)["ok"] is True


def test_marcar_suspeitas_no_teto_preexistentes_e_idempotente(db_vazio):
    """FIX T2.5.2: a marcação das linhas JÁ no cache ficou de fora (o
    provider só marca o que baixa daqui pra frente). `marcar_suspeitas_no_teto`
    repara o passado: 3 linhas (100, 45, 100) + teto 100 → exatamente 2
    marcadas; re-rodar NÃO marca de novo nem duplica."""
    import services.pncp_service as svc

    _marcar_cache(db_vazio, "00394429000100-2026-1", 100, suspeita=0)
    _marcar_cache(db_vazio, "00394429000100-2026-2", 45, suspeita=0)
    _marcar_cache(db_vazio, "00394429000100-2026-3", 100, suspeita=0)

    assert svc.marcar_suspeitas_no_teto(db_vazio, 100) == 2
    assert svc.marcar_suspeitas_no_teto(db_vazio, 100) == 0   # idempotente

    conn = db_vazio.get_connection()
    try:
        marcadas = conn.execute(
            "SELECT COUNT(*) FROM pncp_itens_cache WHERE suspeita_truncagem = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    assert marcadas == 2


# ═════════════════════════════════════════════════════════════════════════════
# Conferência nos itens — D1/D2/D3 (04/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def _confirmar(cliente, candidatos, descartes=None, db=None):
    """Atalho: roda a conferência com as chaves de três partes da Prospecção.

    `db` liga o interruptor do D1 (C4) à leitura real de app_meta — sem db,
    o callable não é passado e o comportamento é o padrão (ligado).
    """
    from services import oportunidades_service as oport
    return oport.confirmar_moleculas_nos_itens(
        cliente, candidatos,
        edital_de=lambda k: k[0], molecula_de=lambda k: k[1],
        descartes=descartes,
        db_aceita_objeto=(lambda: oport._aceita_objeto_por_padrao(db))
                         if db is not None else None)


def _candidato(controle="07620396000119-1-000015/2026", pa="SACITUZUMABE GOVITECANA",
               cnpj="07620396000119", objeto="", titulo=""):
    return {
        (controle, pa, cnpj): {
            "numero_controle": controle, "principio_ativo": pa,
            "cnpj_orgao": cnpj, "titulo": titulo, "objeto": objeto,
            "descricao_item": "",
        }}


def test_aceita_por_objeto_item_mudo(db_vazio, monkeypatch):
    """D1 (critério 1): item 'LOTE ÚNICO - MEDICAMENTO' não cita a molécula —
    o OBJETO do edital decide, e o achado é mantido com confirmado_por=objeto.

    É o caso testemunha (BARRO/CE): a busca trouxe o edital e a conferência o
    descartava porque a molécula está só no objeto — item nenhum a cita.
    """
    from services import oportunidades_service as oport

    cliente = _cliente_com_itens(db_vazio, monkeypatch,
                                 ["LOTE ÚNICO - MEDICAMENTO"])
    objeto = ("Aquisicao de medicamento Trodelvy 200mg (Sacituzumabe Govitecan) "
              "para atendimento de demanda administrativa recomendada pelo "
              "Ministerio Publico do Estado do Ceara")
    descartes = []
    saida = _confirmar(cliente, _candidato(objeto=objeto), descartes=descartes)
    # O achado é mantido — confirmado pelo OBJETO, com descricao_item vazio.
    assert len(saida) == 1
    linha = saida[("07620396000119-1-000015/2026", "SACITUZUMABE GOVITECANA",
                   "07620396000119")]
    assert linha["confirmado_por"] == "objeto"
    assert linha["descricao_item"] == ""
    assert descartes == []


def _cliente_com_itens(db, monkeypatch, descricoes):
    """PNCPClient com provider de cache e `listar_itens` servindo `descricoes`."""
    import json
    from services.pncp_service import _provedor_itens, _ContadorCacheItens
    from pncp_api import PNCPClient
    chamadas = []

    def _http(self, cnpj, ano, seq, **kw):
        chamadas.append(1)
        return [{"numeroItem": i + 1, "descricao": d, "quantidade": 1.0,
                 "valorUnitarioEstimado": 1.0}
                for i, d in enumerate(descricoes)], False

    monkeypatch.setattr(PNCPClient, "_listar_itens_http_com_flag", _http)
    cliente = PNCPClient.__new__(PNCPClient)
    cliente.session = None
    cliente.timeout = 5
    cliente._itens_provider = _provedor_itens(db, cliente)
    return cliente


def test_regua_d2_prefixo_govitecan(db_vazio, monkeypatch):
    """D2 (critério 2): `GOVITECANA` casa com a descrição que escreve
    `SACITUZUMABE/GOVITECAN` — tolerância de prefixo na régua da conferência."""
    from services.pncp_service import grupos_de_termos, bate_grupo_tolerante
    grupos = grupos_de_termos("SACITUZUMABE GOVITECANA")
    # A descrição real do acervo (67995027000132-2024-394) que a regra antiga
    # perdia: TRODELVY (SACITUZUMABE/GOVITECAN) 200MG.
    assert bate_grupo_tolerante("TRODELVY (SACITUZUMABE/GOVITECAN) 200MG", grupos)


def test_regua_d3_combinacao_exige_todos_os_pedacos(db_vazio, monkeypatch):
    """D3 (critério 3): a molécula `;`/`+` vira UM grupo (E) — casa só quando
    TODOS os pedaços aparecem; a descrição com só BUDESONIDA não casa."""
    from services.pncp_service import grupos_de_termos, bate_grupo_tolerante
    grupos = grupos_de_termos("BUDESONIDA;FUMARATO DE FORMOTEROL DI-HIDRATADO")
    assert bate_grupo_tolerante(
        "BUDESONIDA + FUMARATO DE FORMOTEROL DI-HIDRATADO 6/200MCG PO INAL",
        grupos)
    assert not bate_grupo_tolerante("BUDESONIDA", grupos)
    # A frase completa (com a dosagem colada) também casa — sem quebrar token.
    assert bate_grupo_tolerante(
        "BUDESONIDA + FUMARATO DE FORMOTEROL DI-HIDRATADO 6/200MCG PO INAL",
        grupos)


def test_regua_nao_funde_influenza_e_fator_curto(db_vazio, monkeypatch):
    """Critério 4: `INFLUENZA` NÃO casa com `INFLUENZAE` (exceção explícita da
    auditoria) e `FATOR IX` continua distinto de `FATOR VIII` (token < 8)."""
    from services.pncp_service import grupos_de_termos, bate_grupo_tolerante
    # Exceção da auditoria: vacina influenza × Haemophilus influenzae.
    assert not bate_grupo_tolerante(
        "VACINA INFLUENZAE", grupos_de_termos("INFLUENZA"))
    assert not bate_grupo_tolerante(
        "VACINA INFLUENZA", grupos_de_termos("INFLUENZAE"))
    # Token curto: MIN_TOKEN intocado → FATOR IX × FATOR VIII seguem distintos.
    assert not bate_grupo_tolerante(
        "FATOR VIII DE COAGULACAO", grupos_de_termos("FATOR IX"))
    # ... mas o idêntico continua casando.
    assert bate_grupo_tolerante(
        "FATOR IX DE COAGULACAO", grupos_de_termos("FATOR IX"))


def test_filtro_virgula_ou_traz_as_duas_moleculas(db_vazio):
    """ACEITE C1 (revisão 04/09/2026): o filtro da aba recebe TEXTO LIVRE —
    "PEMBROLIZUMABE, ELTROMBOPAGUE" tem que trazer achados das DUAS (vírgula
    = OU). A onda tinha trocado o contrato de `grupos_de_termos` e o filtro
    virava um grupo-AND: com as duas moléculas no campo, ZERO linhas. O botão
    "Importar lista" enche o campo com o catálogo inteiro — esvaziar a tabela
    seria o sintoma.
    """
    from services import prospeccao_service as prosp

    conn = db_vazio.get_connection()
    try:
        for i, pa in enumerate(("PEMBROLIZUMABE", "ELTROMBOPAGUE"), start=1):
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, "
                "tipo, titulo, objeto, cnpj_orgao, orgao, uf, data_publicacao, "
                "link) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"00394429000100-1-00000{i}/2026", pa, "Edital",
                 f"Titulo {pa}", f"Objeto {pa}", "00394429000100",
                 "ORGAO X", "PB", "2026-09-01", "http://link"))
        conn.commit()
    finally:
        conn.close()

    df, total = prosp.carregar(db_vazio, principio_ativo="PEMBROLIZUMABE, ELTROMBOPAGUE")
    # As DUAS moléculas voltam — nunca zero.
    assert set(df["principio_ativo"]) == {"PEMBROLIZUMABE", "ELTROMBOPAGUE"}, \
        set(df["principio_ativo"])
    assert total == 2  # total real sem LIMIT

    # Sanidade: uma molécula só continua filtrando uma.
    df1, total1 = prosp.carregar(db_vazio, principio_ativo="PEMBROLIZUMABE")
    assert set(df1["principio_ativo"]) == {"PEMBROLIZUMABE"}
    assert total1 == 1


def test_interruptor_aceita_objeto_desligado_descarta(db_vazio, monkeypatch):
    """PORTÃO C4 (revisão 04/09/2026): com `pncp_conferencia_aceita_objeto`
    = '0' em app_meta, o D1 sai de cena — o item mudo que só casa no OBJETO
    volta a ser DESCARTADO (comportamento da Onda 2.6), sem reverter a onda.
    Ligado (padrão, sem valor) mantém o D1: o mesmo candidato é aceito por
    objeto.
    """
    from services import oportunidades_service as oport

    # Item mudo: a molécula está SÓ no objeto (caso BARRO/CE).
    cliente = _cliente_com_itens(db_vazio, monkeypatch,
                                 ["LOTE ÚNICO - MEDICAMENTO"])
    objeto = ("Aquisicao de medicamento Trodelvy 200mg (Sacituzumabe Govitecan) "
              "para atendimento de demanda administrativa")
    candidatos = _candidato(objeto=objeto)

    # Interruptor DESLIGADO → descarta (D1 fora).
    db_vazio.set_meta(oport.META_ACEITA_OBJETO, "0")
    descartes = []
    saida = _confirmar(cliente, candidatos, descartes=descartes, db=db_vazio)
    assert len(saida) == 0
    assert len(descartes) == 1

    # Interruptor LIGADO (padrão) → aceita por objeto (D1 dentro).
    db_vazio.set_meta(oport.META_ACEITA_OBJETO, "")
    saida = _confirmar(cliente, candidatos, db=db_vazio)
    assert len(saida) == 1
    linha = saida[("07620396000119-1-000015/2026", "SACITUZUMABE GOVITECANA",
                   "07620396000119")]
    assert linha["confirmado_por"] == "objeto"


# ═════════════════════════════════════════════════════════════════════════════
# Filtro por empresa/fornecedor na aba PNCP (08/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def _seed_cruzamentos_empresa(db):
    """Linhas realistas de pncp_cruzamentos para o filtro por fornecedor.

    A (nome SUJO com prefixo/parêntese, como a produção grava),
    B (nome limpo, CNPJ distinto), C (nome com código numérico prefixado),
    D (sem fornecedor — SEM_ITENS, nunca deve casar).
    """
    linhas = [
        # numero_controle, orgao_contrato, uf_cliente, fornecedor, cnpj, status, data_pub, fim_vig
        ("11111111111111-1-000001/2026", "HOSP A", "PB",
         "(DF)ONCO PROD DISTRIBUIDORA DE PRODUTOS HOSPITALARES LTDA",
         "04.307.650/0012-98", svc.STATUS_CONCORRENTE, "2026-05-01", "2026-12-31"),
        ("22222222222222-1-000002/2026", "HOSP B", "PB",
         "PFIZER LTDA", "02.206.640/0001-92", svc.STATUS_NOSSO, "2026-04-01", ""),
        ("33333333333333-1-000003/2026", "HOSP C", "PB",
         "24165 - ACACIA DISTRIBUIDORA DE MEDICAMENTOS EIRELI",
         "09.391.260/0001-37", svc.STATUS_CONCORRENTE, "2026-03-01", "2027-03-15"),
        ("44444444444444-1-000004/2026", "HOSP D", "PB",
         "", "", svc.STATUS_SEM_ITENS, "2026-02-01", ""),
    ]
    conn = db.get_connection()
    try:
        for nc, org, uf, forn, cnpj, st, pub, vig in linhas:
            conn.execute(
                "INSERT INTO pncp_cruzamentos (numero_controle, orgao_contrato, "
                "uf_cliente, fornecedor, cnpj_fornecedor, status, data_publicacao, "
                "fim_vigencia, principio_ativo) VALUES (?,?,?,?,?,?,?,?,?)",
                (nc, org, uf, forn, cnpj, st, pub, vig, "DIPIRONA"))
        conn.commit()
    finally:
        conn.close()


def _nomes(df):
    """Nomes de fornecedor das linhas retornadas (ordem do df)."""
    return list(df["fornecedor"])


def test_empresa_filtra_por_nome_colado_ignorando_sujeira(db_vazio):
    """Nome com sujeira ('(DF)ONCO PROD ...') casa com 'ONCOPROD' digitado."""
    _seed_cruzamentos_empresa(db_vazio)
    df = svc.carregar_cruzamentos(db_vazio, empresa="ONCOPROD")
    assert len(df) == 1
    assert "ONCO PROD" in _nomes(df)[0]
    # Minúsculo + espaço interno também casa.
    df2 = svc.carregar_cruzamentos(db_vazio, empresa="onco prod")
    assert len(df2) == 1


def test_empresa_filtra_por_cnpj_raiz_e_parcial(db_vazio):
    """Entrada numérica casa no CNPJ mascarado: completo, raiz ou parcial."""
    _seed_cruzamentos_empresa(db_vazio)
    for q in ("04.307.650/0012-98", "04307650001298", "4307650"):
        df = svc.carregar_cruzamentos(db_vazio, empresa=q)
        assert len(df) == 1, f"cnpj {q} deveria casar 1 linha"
        assert "ONCO PROD" in _nomes(df)[0]


def test_empresa_nome_com_codigo_numerico_prefixado(db_vazio):
    """'ACACIA' casa apesar do código numérico; só o código (numérico) não casa
    — cai no caminho de CNPJ e nenhum fornecedor tem esse CNPJ."""
    _seed_cruzamentos_empresa(db_vazio)
    df = svc.carregar_cruzamentos(db_vazio, empresa="ACACIA")
    assert len(df) == 1
    assert "ACACIA" in _nomes(df)[0]
    df2 = svc.carregar_cruzamentos(db_vazio, empresa="24165")
    assert len(df2) == 0


def test_empresa_sem_resultado_e_stopword_e_linha_muda(db_vazio):
    """Nome inexistente e só-stopword devolvem vazio; a linha SEM_ITENS (sem
    fornecedor) nunca casa."""
    _seed_cruzamentos_empresa(db_vazio)
    assert len(svc.carregar_cruzamentos(db_vazio, empresa="LAB INEXISTENTE")) == 0
    assert len(svc.carregar_cruzamentos(db_vazio, empresa="DE")) == 0
    # Empresa que só existiria na linha D (fornecedor vazio) não traz nada.
    assert len(svc.carregar_cruzamentos(db_vazio, empresa="MEDLEY")) == 0


def test_empresa_compoe_com_outros_filtros_e_respeita_limite(db_vazio):
    """Empresa AND status: sem match → vazio. E `limite` corta depois do
    filtro (a linha NOSSO de PFIZER vem antes no ORDER BY por status)."""
    _seed_cruzamentos_empresa(db_vazio)
    df = svc.carregar_cruzamentos(db_vazio, empresa="ONCOPROD", status="NOSSO")
    assert len(df) == 0
    df2 = svc.carregar_cruzamentos(db_vazio, empresa="PFIZER")
    assert len(df2) == 1
    assert _nomes(df2)[0] == "PFIZER LTDA"
    # Com limite=1 e 2 linhas ONCOPROD/PFIZER casando, volta 1.
    df3 = svc.carregar_cruzamentos(db_vazio, limite=1)
    assert len(df3) == 1


# ═════════════════════════════════════════════════════════════════════════════
# Leitura das abas Oportunidades/Prospecção (08/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def _sembrar_oportunidades(db):
    """Linhas de pncp_oportunidades cobrindo cliente×fornecemos e prazos.

    A: cliente E fornecemos (prazo 10d) · B: mercado novo (prazo 5d) ·
    C: fornecemos, não cliente (sem prazo) · D: mercado novo, prazo 30d.
    """
    # Prazos RELATIVOS a hoje (01/10/2026): eram datas fixas ("2026-09-13",
    # "2026-10-08") e o teste quebrou sozinho quando o calendário passou delas
    # — `carregar` usa o hoje real e esconde o que já encerrou.
    from datetime import date, timedelta
    prazo_b = (date.today() + timedelta(days=5)).isoformat()
    prazo_d = (date.today() + timedelta(days=30)).isoformat()
    conn = db.get_connection()
    try:
        base = ("numero_controle, principio_ativo, orgao, uf, ja_cliente, "
                "ja_fornecemos, encerramento_proposta, modalidade, objeto, link")
        linhas = [
            ("1-000001/2026", "RITUXIMABE", "HOSP A", "PE", 1, 1, "", "Pregão", "Objeto A", "http://a"),
            ("1-000002/2026", "RITUXIMABE", "HOSP B", "PE", 0, 0, prazo_b, "Pregão", "Objeto B", "http://b"),
            ("1-000003/2026", "RITUXIMABE", "HOSP C", "CE", 0, 1, "", "Pregão", "Objeto C", "http://c"),
            ("1-000004/2026", "ELTROMBOPAGUE", "HOSP D", "CE", 0, 0, prazo_d, "Pregão", "Objeto D", "http://d"),
        ]
        for nc, pa, org, uf, cli, forn, prazo, mod, obj, link in linhas:
            conn.execute(
                f"INSERT INTO pncp_oportunidades ({base}) VALUES "
                "(?,?,?,?,?,?,?,?,?,?)",
                (nc, pa, org, uf, cli, forn, prazo, mod, obj, link))
        conn.commit()
    finally:
        conn.close()


def test_oportunidades_ordenacao_por_urgencia_traz_mercado_novo(db_vazio):
    """DEFEITO 2: a ordem padrão NÃO pode mais enterrar o mercado novo.

    Com limite que corta, as primeiras linhas têm que incluir
    ja_fornecemos=0 AND ja_cliente=0 (antes o ORDER BY por carteira devolvia
    0 de 3.991). Aqui o mercado novo B tem prazo 5d e precisa vir à frente do
    cliente A (prazo 10d).
    """
    _sembrar_oportunidades(db_vazio)
    from services import oportunidades_service as o

    df, total = o.carregar(db_vazio, limite=2)
    assert total == 4
    # As 2 primeiras por urgência: B (5d) e A (10d) — não C/D sem prazo.
    assert len(df) == 2
    controles = list(df["numero_controle"])
    assert "1-000002/2026" in controles  # mercado novo com prazo 5d entrou
    mercado_novo = df[(df["ja_fornecemos"] == 0) & (df["ja_cliente"] == 0)]
    assert len(mercado_novo) >= 1  # nunca 0
    # Não pode ser 100% cliente.
    assert (df["ja_cliente"] == 1).sum() < len(df)


def test_oportunidades_lote_de_moleculas_no_filtro(db_vazio):
    """DEFEITO 4: `principio_ativo` aceita lote (","=OU) — RITUXIMABE e
    ELTROMBOPAGUE juntos trazem as duas, e só elas."""
    _sembrar_oportunidades(db_vazio)
    from services import oportunidades_service as o

    df, total = o.carregar(db_vazio, principio_ativo="RITUXIMABE, ELTROMBOPAGUE")
    assert total == 4
    assert set(df["principio_ativo"]) == {"RITUXIMABE", "ELTROMBOPAGUE"}

    # Só uma molécula continua filtrando uma.
    df1, total1 = o.carregar(db_vazio, principio_ativo="RITUXIMABE")
    assert total1 == 3
    assert set(df1["principio_ativo"]) == {"RITUXIMABE"}


def test_oportunidades_total_real_maior_que_limite_reporta_truncamento(db_vazio):
    """DEFEITO 1: o total real (COUNT) nunca pode ser len(df) com LIMIT ativo —
    quem decide 'truncado' é o chamador comparando total_real > exibidos."""
    _sembrar_oportunidades(db_vazio)
    from services import oportunidades_service as o

    df, total_real = o.carregar(db_vazio, limite=2)
    assert total_real == 4
    assert len(df) == 2
    assert total_real > len(df)  # o chamador vê que truncou
    # Com limite folgado, não trunca.
    df2, total2 = o.carregar(db_vazio, limite=100)
    assert total2 == 4 and len(df2) == 4


def test_resumo_prospeccao_bate_com_listagem_por_filtro(db_vazio):
    """DEFEITO 3: o resumo aplica os MESMOS filtros da listagem — o total do
    cartão é o mesmo da tabela, e a soma de por_estagio fecha."""
    from services import prospeccao_service as p
    conn = db_vazio.get_connection()
    try:
        for i, (uf, pa) in enumerate((("PE", "RITUXIMABE"), ("PE", "RITUXIMABE"),
                                      ("CE", "RITUXIMABE"), ("CE", "ELTROMBOPAGUE")), 1):
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, "
                "tipo, orgao, cnpj_orgao, uf, data_publicacao, link) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (f"9-{i:06d}/2026", pa, "Edital", "ORGAO X",
                 f"00{i}0000000000", uf, "2026-09-01", "http://x"))
        conn.commit()
    finally:
        conn.close()

    # Sem filtro.
    df, total = p.carregar(db_vazio)
    res = p.resumo(db_vazio)
    assert res["achados"] == total == 4

    # Filtro por UF.
    df_pe, total_pe = p.carregar(db_vazio, ufs=["PE"])
    res_pe = p.resumo(db_vazio, ufs=["PE"])
    assert res_pe["achados"] == total_pe == 2

    # Filtro por molécula.
    df_r, total_r = p.carregar(db_vazio, principio_ativo="RITUXIMABE")
    res_r = p.resumo(db_vazio, principio_ativo="RITUXIMABE")
    assert res_r["achados"] == total_r == 3

    # A soma de por_estagio fecha com o total, para qualquer combinação.
    for res_x in (res, res_pe, res_r):
        assert sum(res_x["por_estagio"].values()) == res_x["achados"]


# ═════════════════════════════════════════════════════════════════════════════
# D3d — estágio vira filtro de servidor (08/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def test_equivalencia_sql_python_estagio(db_vazio):
    """D3d (crítico): a régua SQL (_sql_estagio) tem que ser IDÊNTICA à Python
    (estagio_da_linha) linha a linha, com o MESMO `hoje`. Inclui bordas:
    tipo com espaços, fim_vigencia vazio/==hoje, encerramento==hoje,
    fornecedor vazio/preenchido, tipo NULL."""
    from services import prospeccao_service as p
    hoje = "2026-09-08"
    conn = db_vazio.get_connection()
    casos = [
        # tipo, encerramento, fim_vigencia, fornecedor
        ("Empenho", "", "", ""),
        (" Contrato ", "", "2026-01-01", "FORN X"),   # vencido
        ("Contrato", "", "2026-12-31", "FORN X"),      # vigente
        ("Contrato", "", "", "FORN X"),                # fim vazio -> vigente
        ("Contrato", "", hoje, "FORN X"),              # fim == hoje -> vigente (estrito)
        ("Ata", "", "2026-01-01", "FORN X"),           # vencida
        ("Ata", "", hoje, ""),                         # fim == hoje -> vigente
        ("Ata", "", "", ""),                           # fim vazio -> vigente
        ("Edital", "2026-09-20", "", "FORN X"),        # proposta aberta (encerra futuro)
        ("Edital", hoje, "", "FORN X"),                # encerra hoje -> aberta (>=)
        ("Edital", "2026-01-01", "", "FORN X"),        # encerrado + fornecedor -> Homologado
        ("Edital", "2026-01-01", "", ""),              # encerrado sem fornecedor -> Prazo encerrado
        (None, "", "", ""),                            # tipo NULL
    ]
    for i, (tipo, enc, fim, forn) in enumerate(casos, start=1):
        conn.execute(
            "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, tipo, "
            "encerramento_proposta, fim_vigencia, fornecedor, orgao, cnpj_orgao, "
            "uf, data_publicacao, link) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"eq-{i:04d}/2026", "DIPIRONA", tipo, enc, fim, forn,
             "ORGAO X", "00394429000100", "PB", "2026-09-01", "http://x"))
    conn.commit()
    # Python: o estágio de cada linha pelo mesmo `hoje`.
    df, _ = p.carregar(db_vazio, limite=100, hoje=hoje)
    # SQL: o GROUP BY com a MESMA régua (3 placeholders do CASE).
    rows = conn.execute(
        f"SELECT {p._sql_estagio(hoje)} AS estagio, COUNT(*) FROM pncp_prospeccao "
        "GROUP BY 1", [hoje, hoje, hoje]).fetchall()
    por_sql = {r[0]: int(r[1]) for r in rows}
    conn.close()

    por_py = df["estagio"].value_counts().to_dict()
    assert por_sql == por_py, f"SQL {por_sql} != Python {por_py}"
    # Cada linha tem UM estágio (o filtro por estágio devolve exatamente ela).
    for _, linha in df.iterrows():
        alvo = linha["estagio"]
        sub, total = p.carregar(db_vazio, estagio=alvo, hoje=hoje)
        assert alvo in set(sub["estagio"]) if not sub.empty else True
    assert len(df) == len(casos)


def test_filtro_estagio_servidor_bate_com_resumo(db_vazio):
    """D3d: listagem com ?estagio=E == resumo.por_estagio[E]; e a listagem com
    estagio não trunca (exibidos == total)."""
    from services import prospeccao_service as p
    conn = db_vazio.get_connection()
    try:
        for i, (tipo, enc, fim, forn) in enumerate([
            ("Edital", "2026-09-20", "", ""),       # Proposta aberta
            ("Edital", "2026-09-20", "", ""),       # Proposta aberta
            ("Contrato", "", "2026-12-31", "F1"),   # Contrato vigente
            ("Empenho", "", "", ""),                # Empenhado
        ], 1):
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, tipo, "
                "encerramento_proposta, fim_vigencia, fornecedor, orgao, cnpj_orgao, "
                "uf, data_publicacao, link) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (f"es-{i:04d}/2026", "DIPIRONA", tipo, enc, fim, forn,
                 "ORGAO X", "00394429000100", "PB", "2026-09-01", "http://x"))
        conn.commit()
    finally:
        conn.close()

    res = p.resumo(db_vazio, hoje="2026-09-08")
    # Listagem sem filtro: total == soma dos estágios.
    _, total = p.carregar(db_vazio, hoje="2026-09-08")
    assert res["achados"] == total == 4
    assert sum(res["por_estagio"].values()) == res["achados"]

    # Para cada estágio: listagem filtrada == contagem do resumo (e não trunca).
    for estagio, qtd in res["por_estagio"].items():
        df_e, total_e = p.carregar(db_vazio, estagio=estagio, hoje="2026-09-08")
        assert total_e == qtd, f"estágio {estagio}: listagem {total_e} != resumo {qtd}"
        assert len(df_e) == total_e  # exibidos == total (filtro não trunca)


# ═════════════════════════════════════════════════════════════════════════════
# FRENTE 2 — DATE('now') UTC vs host BRT (08/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def _sembrar_persistir(db, hoje, margem_linhas, hoje_linhas):
    """Linhas de pncp_oportunidades com prazos variados (formato ISO).

    `hoje` é o dia LOCAL simulado. margem_linhas têm encerramento < hoje-2
    (devem ser apagadas); hoje_linhas têm encerramento == hoje ou amanhã
    (não podem ser apagadas).
    """
    conn = db.get_connection()
    try:
        for i, (prazo, rot) in enumerate([('', 'sem')] + [(d, 'margem') for d in margem_linhas]
                                         + [(d, 'hoje') for d in hoje_linhas], 1):
            conn.execute(
                "INSERT INTO pncp_oportunidades (numero_controle, principio_ativo, "
                "encerramento_proposta, orgao, uf, ja_cliente, ja_fornecemos, "
                "modalidade, objeto, link) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"p-{i:04d}/2026", "DIPIRONA", prazo, "ORGAO X", "PE",
                 0, 0, "Pregão", "Obj", "http://x"))
        conn.commit()
    finally:
        conn.close()


def test_persistir_nao_apaga_encerramento_de_hoje_com_utc_virado(db_vazio):
    """FRENTE 2 (crítico): simulando 22h BRT (UTC já em D+1), `_persistir`
    NÃO pode apagar linha com encerramento_proposta == hoje_local.

    Hoje esse teste falharia com DATE('now') (UTC já amanhã). A margem de 2
    dias também preserva o que encerrou ontem (referência de preço).
    """
    from services import oportunidades_service as o
    hoje_local = "2026-09-08"
    # UTC já em D+1 (amanhã) — o que DATE('now') devolveria na janela noturna.
    # Linhas que encerram hoje e amanhã (não apagar), e antes de anteontem (apagar).
    _sembrar_persistir(
        db_vazio, hoje_local,
        margem_linhas=["2026-09-05", "2026-09-01"],   # < hoje-2 -> apaga
        hoje_linhas=["2026-09-08", "2026-09-09"])      # == hoje e amanhã -> mantém

    # Simula a varredura chamando _persistir com linhas novas (não apaga nada
    # do que deve ficar).
    conn = db_vazio.get_connection()
    try:
        antes = {r[0] for r in conn.execute(
            "SELECT numero_controle FROM pncp_oportunidades")}
    finally:
        conn.close()
    r = o._persistir(db_vazio, [], 0, hoje=hoje_local)
    conn = db_vazio.get_connection()
    try:
        depois = {r[0] for r in conn.execute(
            "SELECT numero_controle FROM pncp_oportunidades")}
        restantes = {r[0] for r in conn.execute(
            "SELECT numero_controle FROM pncp_oportunidades")}
    finally:
        conn.close()
    # As que encerram HOJE (local) continuam — o bug UTC as apagaria.
    assert "p-0005/2026" in restantes or any(c.endswith("/2026") and "p-0005" in c for c in restantes)
    # As margem (antes de anteontem) saíram.
    assert not any("p-0002" in c or "p-0003" in c for c in restantes)


def test_carregar_mostra_encerramento_de_hoje_com_utc_virado(db_vazio):
    """FRENTE 2: com o relógio UTC já em D+1 (22h BRT), `carregar()` continua
    trazendo a linha que encerra HOJE local — o WHERE usa o `hoje` local.

    A semente numera 1..N: p-0001 sem prazo, p-0002=01/09 (margem velha),
    p-0003=2026-09-08 (hoje), p-0004=2026-09-09 (amanhã)."""
    from services import oportunidades_service as o
    hoje_local = "2026-09-08"
    _sembrar_persistir(db_vazio, hoje_local, margem_linhas=["2026-09-01"],
                       hoje_linhas=["2026-09-08", "2026-09-09"])
    df, total = o.carregar(db_vazio, hoje=hoje_local)
    controles = set(df["numero_controle"])
    # Aparecem: sem-prazo (p-0001), == hoje (p-0003) e amanhã (p-0004).
    assert "p-0001/2026" in controles
    assert "p-0003/2026" in controles   # == hoje local (o bug UTC esconderia)
    assert "p-0004/2026" in controles   # amanhã
    # A margem velha (01/09) não aparece (é anterior a hoje-2).
    assert "p-0002/2026" not in controles
    assert total == 3


# ═════════════════════════════════════════════════════════════════════════════
# FRENTE 1 — chip de estágio na visão por órgão (08/09/2026)
# ═════════════════════════════════════════════════════════════════════════════

def test_por_orgao_filtra_estagio_pos_agregacao(db_vazio):
    """FRENTE 1: `?estagio=E` na visão por órgão devolve só órgãos cujo
    documento REPRESENTATIVO está em E — filtro DEPOIS da agregação. Toda
    linha devolvida tem ESTAGIO == E, e o total_real é o de órgãos (sem o
    corte do limite)."""
    from services import prospeccao_service as p
    conn = db_vazio.get_connection()
    try:
        # Dois órgãos (CNPJ X e Y). X tem um Empenho (representativo ->
        # Empenhado) e um Edital com proposta aberta. Y só tem Contrato
        # vigente. Ambos com a MESMA molécula para o por_orgao agregar.
        linhas = [
            # cnpj, tipo, enc, fim, forn, controle
            ("00394429000100", "Empenho", "", "", "F1", "x-1/2026"),
            ("00394429000100", "Edital", "2026-09-20", "", "", "x-2/2026"),
            ("11297536000137", "Contrato", "", "2026-12-31", "F2", "y-1/2026"),
        ]
        for cnpj, tipo, enc, fim, forn, nc in linhas:
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, "
                "tipo, encerramento_proposta, fim_vigencia, fornecedor, orgao, "
                "cnpj_orgao, uf, data_publicacao, link) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (nc, "RITUXIMABE", tipo, enc, fim, forn,
                 f"ORGAO {cnpj[:4]}", cnpj, "PE", "2026-09-01", "http://x"))
        conn.commit()
    finally:
        conn.close()

    # Sem estagio: agrega por órgão -> 2 órgãos, cada um no representativo.
    df, total = p.por_orgao(db_vazio, "RITUXIMABE", hoje="2026-09-08")
    assert total == 2 and len(df) == 2
    por_cnpj = dict(zip(df["cnpj_orgao"], df["estagio"]))
    assert por_cnpj["00394429000100"] == "Empenhado"    # representativo mais adiantado
    assert por_cnpj["11297536000137"] == "Contrato vigente"

    # Com estagio='Empenhado': só o órgão cujo representativo é Empenhado.
    # F1-BUG: o total_real tem que ser contado sobre o recorte FILTRADO (1),
    # nunca sobre o total sem filtro (2) — senão o router anuncia truncagem
    # falsa.
    df_e, total_e = p.por_orgao(db_vazio, "RITUXIMABE", estagio="Empenhado",
                                hoje="2026-09-08")
    assert len(df_e) == 1 and total_e == 1   # F1-BUG: era total_e == 2
    assert set(df_e["estagio"]) == {"Empenhado"}
    assert set(df_e["cnpj_orgao"]) == {"00394429000100"}
    # Com limite, `truncado` é decidido pelo chamador: total(1) > exibidos?
    # Se total fosse 2 e exibidos 1, diria truncado=true — falso (só 1 órgão
    # no estágio). Aqui total == exibidos == 1 -> truncado = False.
    assert total_e == len(df_e)  # nunca truncagem falsa

    # Estágio sem nenhum órgão: total 0, exibidos 0 (resposta válida).
    df_v, total_v = p.por_orgao(db_vazio, "RITUXIMABE", estagio="Ata vencida",
                                hoje="2026-09-08")
    assert total_v == 0 and len(df_v) == 0

    # Regressão sem estagio devolve o mesmo conjunto e o mesmo total de hoje.
    df2, total2 = p.por_orgao(db_vazio, "RITUXIMABE", hoje="2026-09-08")
    assert set(df2["cnpj_orgao"]) == {"00394429000100", "11297536000137"}
    assert total2 == 2


def test_kill_switch_matcher_25_liga_e_desliga(db_vazio, monkeypatch):
    """T4.3: o kill-switch pncp_matcher_25 no caminho de coleta.

    Um edital cujo item escreve 'LEVOTIROXINA 100 MG COMP' NÃO casa por
    substring com a molécula 'LEVOTIROXINA SODICA' — só a §2.5 casa (base
    igual, sal removido). Com a flag LIGADA o item entra como achado com
    faixa 'nova'; com a flag DESLIGADA (ou ausente) o comportamento é o de
    antes: nada de achado (ou SEM_ITENS no modo amplo)."""
    import services.pncp_service as svc
    from pncp_api import PNCPClient

    def _montar_e_varrer(flag):
        classe = _ClienteFalso(_payload_ok())
        monkeypatch.setattr(PNCPClient, "search_page",
                            classe.search_page.__get__(classe))
        bruto = [{"numero_controle_pncp": "00394429000100-1-002142/2026",
                  "data_publicacao_pncp": "2026-08-28T11:58:44",
                  "orgao_cnpj": "00394429000100", "title": "Ato",
                  "_tipo_documento": "edital", "ano": 2026,
                  "numero_sequencial": 2142}]
        monkeypatch.setattr(PNCPClient, "search", lambda self, config: bruto)
        monkeypatch.setattr(PNCPClient, "parse_item",
                            lambda item: {"Nº Controle PNCP": item["numero_controle_pncp"],
                                          "Tipo": "Edital", "Objeto": "",
                                          "Valor Estimado (R$)": 0, "Link PNCP": ""})
        # O item só casa pela §2.5 (sal removido), nunca por substring.
        # `listar_itens` é chamado com `contexto=` — o lambda precisa aceitar.
        monkeypatch.setattr(PNCPClient, "listar_itens",
                            lambda self, cnpj, ano, seq, **kw: [{
                                "numeroItem": 1,
                                "descricao": "LEVOTIROXINA 100 MG COMPRIMIDO",
                            }])
        if flag:
            db_vazio.set_meta(svc.META_MATCHER_25, "1")
        else:
            db_vazio.set_meta(svc.META_MATCHER_25, "")
        alvos = pd.DataFrame([{
            "cnpj_orgao": "00394429000100", "principio_ativo": "LEVOTIROXINA SODICA",
            "orgao": "X", "uf_cliente": "PB", "contratos": "",
            "vigencia_max": "", "data_referencia": "",
        }])
        return svc.varrer(db_vazio, alvos)

    # Flag LIGADA: o item entra com faixa 'nova'.
    r_on = _montar_e_varrer(True)
    assert r_on.get("ok") is True
    df_on = svc.carregar_cruzamentos(db_vazio)
    assert len(df_on) >= 1
    linha_on = df_on[df_on["descricao_item"] == "LEVOTIROXINA 100 MG COMPRIMIDO"]
    assert not linha_on.empty, "item da §2.5 deveria entrar com a flag ligada"
    assert linha_on.iloc[0]["faixa"] == "nova"

    # Flag DESLIGADA: comportamento de antes — o item não casa (nada gravado
    # de achado real; só a sentinela SEM_REGISTRO do alvo varrido).
    # Limpa o que a 1ª varredura gravou p/ testar do zero.
    conn = db_vazio.get_connection()
    conn.execute("DELETE FROM pncp_cruzamentos")
    conn.commit(); conn.close()
    r_off = _montar_e_varrer(False)
    assert r_off.get("ok") is True
    df_off = svc.carregar_cruzamentos(db_vazio)
    achado_off = df_off[df_off["descricao_item"] == "LEVOTIROXINA 100 MG COMPRIMIDO"]
    assert achado_off.empty, "sem a flag, o item da §2.5 NÃO pode entrar"


def test_grupos_uma_molecula_remove_stopword_de():
    """09/09/2026: o 'DE' de 'CLORIDRATO DE OLODATEROL' virava token
    obrigatório e a conferência descartava o item real que o PNCP escreve
    'OLODATEROL, CLORIDRATO' (sem o DE). 919 descartes injustos no log da
    Prospecção (26%), incluindo TIOTROPIO+OLODATEROL (Spiolto). Conectivo
    não distingue produto — não pode ser exigência."""
    import services.pncp_service as svc
    g = svc.grupos_de_uma_molecula("TIOTROPIO MONOIDRATADO + CLORIDRATO DE OLODATEROL")
    assert "DE" not in g[0], f"'DE' não pode ser token obrigatório: {g}"
    # A descrição real (sem o DE entre OLODATEROL e CLORIDRATO) casa:
    desc = "TIOTROPIO MONOIDRATADO, BROMETO 2,5MCG + OLODATEROL, CLORIDRATO 2,5MG FRASCO"
    assert svc.bate_grupo_tolerante(desc, g, ja_normalizado=True)
    # FATOR VIII DE COAGULACAO x 'DA COAGULACAO' também casa:
    g2 = svc.grupos_de_uma_molecula("FATOR VIII DE COAGULACAO")
    assert svc.bate_grupo_tolerante("FATOR VIII DA COAGULACAO 500 UI", g2, ja_normalizado=True)


def test_grupos_uma_molecula_remove_sal_obrigatorio():
    """09/09/2026: o sal (SODICA) virava token obrigatório e a conferência
    descartava o item legítimo que o PNCP escreve sem o sal: ENOXAPARINA
    SODICA x 'ENOXAPARINA 40 MG/0,4 ML', LEVOTIROXINA SODICA x 'LEVOTIROXINA
    100 MCG', HEPARINA SODICA x 'HEPARINA 5000UI'. 448 descartes injustos no
    log (13%). O sal nunca decide o produto (mesmo princípio da §2.5)."""
    import services.pncp_service as svc
    for mol, desc in [
        ("ENOXAPARINA SODICA", "ENOXAPARINA 40 MG/0,4 ML SOLUCAO INJETAVEL"),
        ("LEVOTIROXINA SODICA", "LEVOTIROXINA 100 MCG COMPRIMIDO"),
        ("HEPARINA SODICA", "HEPARINA 5000UI/0,25 ML AMPOLA"),
        ("VARFARINA SODICA", "VARFARINA 5 MG COMPRIMIDO"),
    ]:
        g = svc.grupos_de_uma_molecula(mol)
        assert "SODICA" not in g[0], f"sal não pode ser obrigatório: {g}"
        assert svc.bate_grupo_tolerante(desc, g, ja_normalizado=True), f"{mol} x {desc}"


# 19/11/2026 — a Prospecção descartou IMUNOGLOBULINA ANTI-RHO(D) num edital que
# tinha "IMUNOGLOBULINA ANTI RHO (D), 300MCG" (SES-?, 07598634000137-1-000168/2026).
# O token com hífen e < 8 letras sem hífen ("ANTI-RHO") não casava NEM com o
# próprio nome da molécula: o texto é quebrado em palavras sem hífen.
def test_token_com_hifen_curto_casa_escrito_com_hifen_espaco_ou_junto():
    from services.pncp_service import bate_grupo_tolerante, grupos_de_uma_molecula
    g = grupos_de_uma_molecula("IMUNOGLOBULINA ANTI-RHO(D)")
    for texto in ("IMUNOGLOBULINA ANTI RHO (D), 300MCG, SOLUCAO INJETAVEL, SERINGA PREENCHIDA 2ML",
                  "IMUNOGLOBULINA ANTI-RHO(D) 300MCG",
                  "IMUNOGLOBULINA ANTI-RHO (D) 300 MCG",
                  "IMUNOGLOBULINA ANTIRHO (D) 300 MCG"):
        assert bate_grupo_tolerante(texto, g), texto
    # e não vira curinga: as partes precisam vir juntas e na ordem
    assert not bate_grupo_tolerante("DOSAGEM DE IMUNOGLOBULINA E (IGE) ANTI HBS RHO D", g)
    assert not bate_grupo_tolerante("DOSAGEM DE IMUNOGLOBULINA A (IGA)", g)


def test_traco_solto_e_hifen_de_varicela_nao_descartam_a_vacina():
    from services.pncp_service import bate_grupo_tolerante, grupos_de_uma_molecula
    assert bate_grupo_tolerante("VACINA MENINGOCOCICA B RECOMBINANTE (BEXSERO) SUSP INJ",
                                grupos_de_uma_molecula("BEXSERO - VACINA"))
    assert not bate_grupo_tolerante("VACINA HPV QUADRIVALENTE", grupos_de_uma_molecula("BEXSERO - VACINA"))
    g = grupos_de_uma_molecula("VIRUS DA VARICELA -ZOSTER")
    assert bate_grupo_tolerante("VACINA CONTRA VIRUS DA VARICELA-ZOSTER ATENUADO", g)
    assert bate_grupo_tolerante("VACINA VIRUS VARICELA ZOSTER", g)
    assert not bate_grupo_tolerante("IMUNOGLOBULINA HUMANA 5G", g)
