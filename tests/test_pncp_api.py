"""
Testes de contrato do cliente PNCP (COMPRAS/monitor_pncp/pncp_api.py).

Estes testes NUNCA fazem chamada de rede — rodam contra payloads REAIS
gravados em tests/fixtures/pncp/, capturados da API ao vivo em 2026-08-28
(q=medicamento, ordenacao=-data; e os detalhes do primeiro edital/contrato
daquela busca).

São testes de CONTRATO: se o PNCP renomear um campo, o fixture continua
sendo o documento do contrato antigo e o teste falha na hora — que é
exatamente o alarme que o projeto não tinha (ver docs/PNCP_MELHORIAS_BUSCA.md
§2.7 e o canário em pncp_service.verificar_saude_busca).
"""
import json
from pathlib import Path

import pytest

from pncp_api import (
    OrgIdentifier,
    PNCPClient,
    ProgressReporter,
    SearchConfig,
    categoria_do_item,
    format_cnpj,
    only_digits,
)

RAIZ_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "pncp"


def _payload(nome: str):
    return json.loads((RAIZ_FIXTURES / nome).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def busca_edital():
    return _payload("search_edital.json")


@pytest.fixture(scope="module")
def busca_ata():
    return _payload("search_ata.json")


@pytest.fixture(scope="module")
def busca_contrato():
    return _payload("search_contrato.json")


@pytest.fixture(scope="module")
def itens_edital():
    return _payload("itens_edital.json")


@pytest.fixture(scope="module")
def resultados_item():
    return _payload("resultados_item.json")


@pytest.fixture(scope="module")
def contrato_detalhe():
    return _payload("contrato_detalhe.json")


# ═════════════════════════════════════════════════════════════════════════════
# Contrato do payload — os campos que o cliente inteiro lê
# ═════════════════════════════════════════════════════════════════════════════

def test_contrato_busca_campos_essenciais(busca_edital):
    """O contrato não documentado: items, total e os campos lidos pelo código."""
    assert isinstance(busca_edital.get("items"), list) and busca_edital["items"]
    assert isinstance(busca_edital.get("total"), int) and busca_edital["total"] > 0
    item = busca_edital["items"][0]
    for campo in ("numero_controle_pncp", "data_publicacao_pncp",
                  "orgao_cnpj", "orgao_nome", "unidade_codigo",
                  "modalidade_licitacao_nome", "tipo_contrato_nome",
                  "ano", "numero_sequencial", "title", "description"):
        assert campo in item, f"campo {campo} ausente no payload real"


def test_contrato_busca_por_tipo():
    """Um fixture por tipo de documento — o contrato vale para os três."""
    for t in ("edital", "ata", "contrato"):
        payload = _payload(f"search_{t}.json")
        assert payload.get("items"), f"busca {t} sem items"
        assert payload.get("total", 0) > 0, f"busca {t} sem total"


# ═════════════════════════════════════════════════════════════════════════════
# Parsing (parse_item) e categorias
# ═════════════════════════════════════════════════════════════════════════════

def test_parse_item_edital(busca_edital):
    """parse_item achata um item da busca no dicionário legível."""
    bruto = busca_edital["items"][0]
    bruto["_tipo_documento"] = "edital"   # o que _run_query marca antes de parsear
    reg = PNCPClient.parse_item(bruto)
    assert reg["Tipo"] == "Edital"
    assert reg["Nº Controle PNCP"] == bruto["numero_controle_pncp"]
    # CNPJ é devolvido FORMATADO (máscara), como o resto do sistema usa.
    assert reg["CNPJ Órgão"] == format_cnpj(bruto["orgao_cnpj"])
    assert reg["Data Publicação"] is not None
    assert reg["Valor Estimado (R$)"] >= 0
    # O parse_item devolve o item_url do payload como veio (a rota /compras/
    # do portal é quebrada — o _link_portal do pncp_service a corrige depois).
    assert reg["Link PNCP"] == (f"https://pncp.gov.br{bruto.get('item_url', '')}"
                                if bruto.get("item_url", "").startswith("/")
                                else bruto.get("item_url", ""))


def test_categoria_do_item_empenho_contrato():
    """Nota 8 do cabeçalho: tipo_contrato_nome distingue Empenho de Contrato."""
    assert categoria_do_item({"_tipo_documento": "contrato",
                              "tipo_contrato_nome": "Empenho"}) == "Empenho"
    assert categoria_do_item({"_tipo_documento": "contrato",
                              "tipo_contrato_nome": "Contrato"}) == "Contrato"
    assert categoria_do_item({"_tipo_documento": "edital"}) == "Edital"
    assert categoria_do_item({"_tipo_documento": "ata"}) == "Ata"


def test_categoria_empenho_no_payload_real(busca_contrato):
    """No payload real de contrato, a categoria sai por tipo_contrato_nome."""
    for bruto in busca_contrato["items"]:
        bruto["_tipo_documento"] = "contrato"
        cat = categoria_do_item(bruto)
        assert cat in ("Contrato", "Empenho")
        # Se algum dia a API expuser um tipo_contrato_nome inesperado, o teste
        # avisa aqui antes de o código inteiro ler errado.
        esperado = ("Empenho" if "EMPENHO" in (bruto.get("tipo_contrato_nome") or "").upper()
                    else "Contrato")
        assert cat == esperado


# ═════════════════════════════════════════════════════════════════════════════
# Deduplicação (build_item_id)
# ═════════════════════════════════════════════════════════════════════════════

def test_build_item_id_por_controle(busca_edital):
    """A chave de dedup é o numero_controle_pncp — estável entre formatos."""
    item = busca_edital["items"][0]
    chave = PNCPClient.build_item_id(item)
    assert chave == item["numero_controle_pncp"]
    # O mesmo documento nos dois formatos (busca e consulta) deduplica igual.
    variante = dict(item)
    variante.pop("numero_controle_pncp", None)
    variante["numeroControlePNCP"] = item["numero_controle_pncp"]
    assert PNCPClient.build_item_id(variante) == chave


def test_build_item_id_fallback_posicional():
    """Sem número de controle, a chave é (tipo|cnpj|ano|seq)."""
    item = {"_tipo_documento": "edital", "orgao_cnpj": "00394429000100",
            "ano": 2026, "numero_sequencial": 2142}
    assert PNCPClient.build_item_id(item) == "edital|00394429000100|2026|2142"


# ═════════════════════════════════════════════════════════════════════════════
# Pós-filtro estrito (OrgIdentifier.matches) — a busca do PNCP é fuzzy
# ═════════════════════════════════════════════════════════════════════════════

def test_org_identifier_matches_cnpj_estrito(busca_edital):
    """CNPJ pedido ≠ CNPJ do resultado → corta (fuzzy traz vizinho)."""
    item = busca_edital["items"][0]
    cnpj_real = only_digits(item["orgao_cnpj"])
    ident = OrgIdentifier.parse(format_cnpj(cnpj_real))
    assert ident.kind == "cnpj"
    assert ident.matches(item) is True

    outro = dict(item)
    outro["orgao_cnpj"] = "99999999999999"
    assert ident.matches(outro) is False


def test_org_identifier_matches_nome(busca_edital):
    """Nome do órgão — casamento por substring nos campos de órgão/unidade."""
    item = busca_edital["items"][0]
    nome = str(item.get("orgao_nome") or "")
    if not nome:
        pytest.skip("payload sem orgao_nome")
    ident = OrgIdentifier.parse(nome[:20])
    assert ident.kind == "nome"
    assert ident.matches(item) is True


def test_org_identifier_matches_uasg(busca_edital):
    """UASG — casamento por unidade_codigo."""
    item = busca_edital["items"][0]
    uasg = str(item.get("unidade_codigo") or "")
    if not uasg:
        pytest.skip("payload sem unidade_codigo")
    ident = OrgIdentifier.parse(uasg)
    assert ident.kind == "uasg"
    assert ident.matches(item) is True


# ═════════════════════════════════════════════════════════════════════════════
# Parada antecipada por data (_run_query) — o que torna a busca viável (R4)
# ═════════════════════════════════════════════════════════════════════════════

def test_run_query_para_na_primeira_pagina_antiga(monkeypatch):
    """Página inteira mais antiga que date_start → para sem baixar a página 2.

    Ordenação `-data` (publicação DESC): a página 1 contém as mais recentes.
    Se nem ela alcança o início da janela, não há o que procurar adiante.
    """
    chamadas: list[dict] = []
    pagina_antiga = [
        {"numero_controle_pncp": f"00394429000100-1-{i:06d}/2026",
         "data_publicacao_pncp": "2025-01-10T00:00:00",
         "orgao_cnpj": "00394429000100"}
        for i in range(1, 4)
    ]

    def search_page_falso(self, q, tipo_documento, pagina=1, tam_pagina=1000, ufs=None):
        chamadas.append({"pagina": pagina, "tam_pagina": tam_pagina})
        return {"items": pagina_antiga, "total": 3}

    client = PNCPClient.__new__(PNCPClient)      # sem rede: nunca chama __init__
    client.session = None
    client.timeout = 5
    monkeypatch.setattr(PNCPClient, "search_page", search_page_falso)

    config = SearchConfig(keywords=["medicamento"], date_start="2026-08-01",
                          date_end="2026-08-28", tipos_documento=("edital",))
    reporter = ProgressReporter(None, 1)
    itens = PNCPClient._run_query(client, "medicamento", None, "edital", config, reporter)

    # Nenhuma chamada além da página 1, e nenhum item coletado.
    assert [c.get("pagina") for c in chamadas] == [1]
    assert itens == []


def test_run_query_para_no_limite_da_janela(monkeypatch):
    """Página 1 dentro da janela, página 2 inteira fora → PARA na 2 (R4:
    a parada antecipada por `ordenacao=-data` é o que torna a busca viável).

    Com `date_start=2026-08-15`, a página 2 (toda de 01/07) cai antes do
    início da janela → o laço encerra sem buscar a página 3.
    """
    chamadas: list[dict] = []
    pagina1 = [
        {"numero_controle_pncp": f"00394429000100-1-{i:06d}/2026",
         "data_publicacao_pncp": "2026-08-20T00:00:00",
         "orgao_cnpj": "00394429000100"}
        for i in range(1, 4)
    ]
    pagina2 = [
        {"numero_controle_pncp": f"00394429000100-1-{i:06d}/2026",
         "data_publicacao_pncp": "2026-07-01T00:00:00",
         "orgao_cnpj": "00394429000100"}
        for i in range(4, 7)
    ]

    def search_page_falso(self, q, tipo_documento, pagina=1, tam_pagina=1000, ufs=None):
        chamadas.append({"pagina": pagina})
        if pagina == 1:
            return {"items": pagina1, "total": 1500}
        return {"items": pagina2, "total": 1500}

    client = PNCPClient.__new__(PNCPClient)
    client.session = None
    client.timeout = 5
    monkeypatch.setattr(PNCPClient, "search_page", search_page_falso)

    config = SearchConfig(keywords=["medicamento"], date_start="2026-08-15",
                          date_end="2026-08-28", tipos_documento=("edital",))
    reporter = ProgressReporter(None, 1)
    itens = PNCPClient._run_query(client, "medicamento", None, "edital", config, reporter)

    # A página 2 foi baixada (para detectar que ficou antiga) e a 3 não.
    assert [c.get("pagina") for c in chamadas] == [1, 2]
    # Só os 3 da página 1 passaram pelo filtro de data.
    assert len(itens) == 3


def test_degradacao_apos_falhas_consecutivas(monkeypatch):
    """Falhas de rede em série marcam o cliente como degradado (03/09/2026).

    O `varrer` usa isso para abortar com aviso em vez de queimar ~30s por
    timeout contra um PNCP instável. Uma chamada ok zera o contador.
    """
    client = PNCPClient.__new__(PNCPClient)
    client.session = None
    client.timeout = 5
    client.falhas_consecutivas = 0
    client.falhas_para_avisar = 5

    # O contrato: `search_page` real registra a falha no except e relança.
    # Aqui simulamos a rede caindo N vezes chamando o registro diretamente
    # (o mock do método não passa pelo except real).
    for _ in range(4):
        client._registrar_falha()
    assert client.degradado is False
    assert client.falhas_consecutivas == 4

    client._registrar_falha()
    assert client.degradado is True
    assert client.falhas_consecutivas == 5


def test_sucesso_zera_contador_de_falhas(monkeypatch):
    """Uma chamada ok zera o contador — a API voltou a responder."""
    client = PNCPClient.__new__(PNCPClient)
    client.session = None
    client.timeout = 5
    client.falhas_consecutivas = 0
    client.falhas_para_avisar = 5

    for _ in range(3):
        client._registrar_falha()
    assert client.falhas_consecutivas == 3

    # Uma chamada ok zera.
    client._registrar_sucesso()
    assert client.falhas_consecutivas == 0
    assert client.degradado is False
