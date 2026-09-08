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

    df = prosp.carregar(db_vazio, principio_ativo="PEMBROLIZUMABE, ELTROMBOPAGUE")
    # As DUAS moléculas voltam — nunca zero.
    assert set(df["principio_ativo"]) == {"PEMBROLIZUMABE", "ELTROMBOPAGUE"}, \
        set(df["principio_ativo"])

    # Sanidade: uma molécula só continua filtrando uma.
    df1 = prosp.carregar(db_vazio, principio_ativo="PEMBROLIZUMABE")
    assert set(df1["principio_ativo"]) == {"PEMBROLIZUMABE"}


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
