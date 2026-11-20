"""Brasil — dados abertos do Compras.gov.br (services/dados_publicos/br_compras.py).

Campos com os nomes REAIS da resposta de
2_consultarItensContratacoes_PNCP_14133 (medidos em 03/11/2026). Sem rede.
"""
from datetime import date

import pytest

from services.dados_publicos import br_compras as B
from services.dados_publicos import licitacoes as L
from services.dados_publicos.comum import ErroFonte


def _item(id_, desc, classe="6505", forn="21595464000168", nome="UNI HOSPITALAR CEARA LTDA", tem=True,
          qtd=660000, unit=1.8, data="2025-03-10 00:00:00.0000000", cnpj="08241754000145", inclusao=None,
          material="M"):
    return {"idCompraItem": id_, "orgaoEntidadeCnpj": cnpj, "unidadeOrgaoCodigoUnidade": "925550",
            "dataInclusaoPncp": (inclusao or data)[:10] + "T10:00:00", "materialOuServico": material,
            "descricaoResumida": desc, "descricaodetalhada": desc + " - detalhe", "codigoClasse": classe,
            "unidadeMedida": "COMPRIMIDO", "quantidade": qtd, "valorUnitarioEstimado": unit * 1.2,
            "temResultado": tem, "codFornecedor": forn, "nomeFornecedor": nome, "quantidadeResultado": qtd,
            "valorUnitarioResultado": unit, "valorTotalResultado": round(qtd * unit, 2), "dataResultado": data,
            "numeroControlePNCPCompra": f"{cnpj}-1-000051/2025", "criterioJulgamentoNome": "Menor preço"}


@pytest.fixture(autouse=True)
def _leitura_desde_2025(monkeypatch):
    """Os testes antigos simulam só 2025+; a janela de 2024 tem teste próprio."""
    monkeypatch.setattr(B, "INICIO_LEITURA", "2025-01-01")
    monkeypatch.setattr(B, "ESPERA_QUEDA", 0.0)
    monkeypatch.setattr(B, "ESPERA_LIMITE", 0.0)


class Resp:
    def __init__(self, j, status=200, headers=None):
        self._j, self.status_code = j, status
        self.headers = headers or {"Content-Type": "application/json"}

    def json(self):
        return self._j


class Sessao:
    """dados[(cnpj, ano, classe)] = lista de itens (a chave só organiza: a busca
    é por órgão e DATA DE INCLUSÃO, sem filtro de classe — como a produção
    desde 09/11/2026). Paginação de 500 real."""
    def __init__(self, dados, falha=None, mentir_total=False):
        self.dados, self.falha, self.mentir, self.chamadas = dados, falha, mentir_total, []
        self.sondagens, self.resultados = [], {}

    def get(self, url, params=None, timeout=None):
        p = dict(params)
        if "3_consultarResultado" in url:              # contagem de resultados do órgão
            self.sondagens.append(p)
            cnpj = p["orgaoEntidadeCnpj"]
            n = sum(1 for (c, _a, _k), v in self.dados.items() if c == cnpj for x in v if x.get("temResultado"))
            return Resp({"resultado": [], "totalRegistros": self.resultados.get(cnpj, n), "totalPaginas": 1})
        self.chamadas.append(p)
        assert "codigoClasse" not in p and "materialOuServico" not in p, "filtro no servidor deixa a API lenta"
        ano = int(p["dataInclusaoPncpInicial"][:4])
        if self.falha and tuple(self.falha[:2]) == (p["orgaoEntidadeCnpj"], ano):
            return Resp({}, 500)
        ini, fim = p["dataInclusaoPncpInicial"], p["dataInclusaoPncpFinal"]
        todos = [x for (c, _a, _k), v in self.dados.items() if c == p["orgaoEntidadeCnpj"] for x in v
                 if ini <= x["dataInclusaoPncp"][:10] <= fim]
        tam, pg = int(p["tamanhoPagina"]), int(p["pagina"])
        fatia = todos[(pg - 1) * tam: pg * tam]
        total = len(todos) + (1 if self.mentir else 0)
        return Resp({"resultado": fatia, "totalRegistros": total,
                     "totalPaginas": (len(todos) + tam - 1) // tam, "paginasRestantes": 0})


def test_mapeia_vencedor_preco_e_numero_pncp():
    it = B.item_br(_item(7, "DAPAGLIFLOZINA 10 MG COMPRIMIDO"), "RN", "SESAP-RN", 2025)
    assert it["chave"] == "cg7" and it["fornecedor_cnpj"] == "21595464000168" and it["fornecedor_raiz"] == "21595464"
    assert it["valor_unit_homologado"] == 1.8 and it["quantidade"] == 660000 and it["data"] == "2025-03-10"
    assert it["numero_controle_pncp"] == "08241754000145-1-000051/2025"
    assert it["descricao"].endswith("- detalhe") and it["orgao"] == "SESAP-RN · UASG 925550"
    pf = B.item_br(_item(8, "X", forn="12345678901"), "RN", "SESAP-RN", 2025)
    assert pf["fornecedor_cnpj"] == "" and pf["fornecedor_raiz"] == ""        # CPF não é guardado


def test_pagina_ate_o_fim_e_so_item_com_vencedor(monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "RN", [("08241754000145", "SESAP-RN")])
    muitos = [_item(i, f"DAPAGLIFLOZINA {i} MG", tem=(i % 2 == 0)) for i in range(1, 1201)]
    s = Sessao({("08241754000145", 2025, "6505"): muitos})
    itens, rels = B.coletar(s, "RN", date(2025, 11, 3))
    assert len(itens) == 600 and rels[0]["completo"] is True
    assert sum(1 for c in s.chamadas if c["dataInclusaoPncpInicial"] == "2025-03-01") == 3   # 1.200 / 500
    assert s.chamadas[-1]["dataInclusaoPncpFinal"] == "2025-11-03"                  # mês a mês até hoje


def test_orgao_que_nao_usa_a_classe_le_tudo_e_pula_o_que_nao_e_65xx(monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "MA", [("02973240000106", "SES-MA")])
    s = Sessao({("02973240000106", 2025, None): [_item(1, "RITUXIMABE 500 MG", classe=None, cnpj="02973240000106"),
                                                  _item(2, "PAPEL A4", classe="7530", cnpj="02973240000106")]})
    itens, rels = B.coletar(s, "MA", date(2025, 12, 1))
    assert [i["chave"] for i in itens] == ["cg1"]
    assert "sem classe" in rels[0]["detalhe"][0]


def test_total_que_nao_bate_e_falha_viram_ano_incompleto(monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "TO", [("25053117000164", "SES-TO")])
    s = Sessao({("25053117000164", 2025, "6505"): [_item(1, "X", cnpj="25053117000164")]}, mentir_total=True)
    _, rels = B.coletar(s, "TO", date(2025, 6, 1))
    assert rels[0]["completo"] is False
    s = Sessao({}, falha=("25053117000164", 2025, "6505"))
    s.resultados["25053117000164"] = 10
    _, rels = B.coletar(s, "TO", date(2025, 6, 1))
    assert rels[0]["completo"] is False
    with pytest.raises(ErroFonte):
        B._todas(Sessao({}, falha=("25053117000164", 2025, "6505")),
                 {"orgaoEntidadeCnpj": "25053117000164", "dataInclusaoPncpInicial": "2025-01-01",
                  "dataInclusaoPncpFinal": "2025-06-01", "codigoClasse": "6505"})


def test_estado_sem_orgao_mapeado_fica_incompleto_nao_zero(monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "PR", [])
    _, rels = B.coletar(Sessao({}), "PR", date(2025, 6, 1))
    assert rels[0]["completo"] is False and "sem órgão" in rels[0]["detalhe"][0]


def test_atualizar_rn_pela_api_cruza_com_contrato_e_aposenta_ma_pdf(db_vazio, monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "RN", [("08241754000145", "SESAP-RN")])
    L.garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO contratos (contrato, uf_cliente, principio_ativo) VALUES ('C1','RN','DAPAGLIFLOZINA')")
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, descricao) VALUES ('MA','velho','ma_siga','X')")
    conn.close()
    s = Sessao({("08241754000145", 2025, "6505"): [_item(1, "DAPAGLIFLOZINA 10 MG COMPRIMIDO")],
                ("08241754000145", 2026, "6505"): [_item(2, "PAPEL A4 RESMA", data="2026-02-01 00:00:00")]})
    res = L.atualizar(db_vazio, "RN", sessao=s, hoje=date(2026, 11, 3))
    assert res["completo"] is True and res["gravados"] == 1
    linhas = L.listar(db_vazio, {"uf": "RN"})["linhas"]
    assert [r["relacao"] for r in linhas] == ["concorrente_com_contrato_nosso"]
    assert L.listar(db_vazio, {"uf": "MA", "so_carteira": False})["total"] == 0      # PDF do MA aposentado
    assert L.FONTES["MA"] == "compras_gov" and L.FONTES["PB"] == "pb_compras" and L.FONTES["SE"] == "se_comprasnet"
    assert len(L.situacao(db_vazio)) == 27


def test_orgao_sem_resultado_no_pncp_e_pulado_sem_ler_itens(monkeypatch):
    """O caso do Acre (03/11/2026): SESACRE com 0 resultados — antes lia o ano inteiro à toa."""
    monkeypatch.setitem(B.ORGAOS, "AC", [("04034526000143", "SESACRE")])
    s = Sessao({("04034526000143", 2025, None): [_item(i, f"ITEM {i}", classe=None, tem=False, cnpj="04034526000143")
                                                  for i in range(1, 2001)]})
    avisos = []
    itens, rels = B.coletar(s, "AC", date(2026, 11, 3), progresso=avisos.append)
    assert itens == [] and s.chamadas == []                        # nenhuma página de itens
    # 2025 (em fatias de até 365 dias — a API recusa mais) e 2026
    assert len(s.sondagens) == 3
    assert all((date.fromisoformat(x["dataResultadoPncpFinal"]) - date.fromisoformat(x["dataResultadoPncpInicial"])).days
               < 365 for x in s.sondagens)
    assert all(r["completo"] for r in rels)
    assert "não lança resultado no PNCP" in rels[0]["detalhe"][0]
    assert any("SESACRE" in a for a in avisos)


def test_leitura_sem_classe_tem_teto_de_paginas(monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "MA", [("02973240000106", "SES-MA")])
    monkeypatch.setattr(B, "LIMITE_PAGINAS_MES", 2)
    s = Sessao({("02973240000106", 2025, None): [_item(i, f"RITUXIMABE {i}", classe=None, cnpj="02973240000106")
                                                  for i in range(1, 1600)]})
    _, rels = B.coletar(s, "MA", date(2025, 12, 1))
    assert rels[0]["completo"] is False and "limite 2" in rels[0]["detalhe"][0]


def test_progresso_mostra_pagina(monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "RN", [("08241754000145", "SESAP-RN")])
    s = Sessao({("08241754000145", 2025, "6505"): [_item(i, f"DAPAGLIFLOZINA {i} MG") for i in range(1, 1001)]})
    avisos = []
    B.coletar(s, "RN", date(2025, 11, 3), progresso=avisos.append)
    assert "SESAP-RN · 2025-03 · página 2 de 2" in avisos


def test_janelas_completa_comeca_em_2024_e_incremental_relê_90_dias(monkeypatch):
    monkeypatch.setattr(B, "INICIO_LEITURA", "2024-01-01")
    assert B.janelas(date(2026, 11, 8), 2025) == [("2024-01-01", "2024-12-31", 2025),
                                                   ("2025-01-01", "2025-12-31", 2025),
                                                   ("2026-01-01", "2026-11-08", 2026)]
    assert B.janelas(date(2026, 11, 8), 2025, ultima="2026-11-03") == [("2026-08-05", "2026-11-08", 2026)]
    assert B.janelas(date(2026, 2, 1), 2025, ultima="2026-01-10") == [("2025-10-12", "2025-12-31", 2025),
                                                                      ("2026-01-01", "2026-02-01", 2026)]


def test_item_publicado_em_2024_e_homologado_em_2025_entra(monkeypatch):
    monkeypatch.setattr(B, "INICIO_LEITURA", "2024-01-01")
    monkeypatch.setitem(B.ORGAOS, "RN", [("08241754000145", "SESAP-RN")])
    s = Sessao({("08241754000145", 2024, "6505"): [_item(9, "TRASTUZUMABE 440 MG", data="2025-02-10 00:00:00")]})
    itens, rels = B.coletar(s, "RN", date(2025, 6, 1))
    assert [i["chave"] for i in itens] == ["cg9"] and itens[0]["ano_item"] == 2025
    assert rels[0]["ano"] == 2025 and rels[0]["lidos"] == 1


def test_atualizacao_incremental_le_so_a_janela(db_vazio, monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "RN", [("08241754000145", "SESAP-RN")])
    db_vazio.set_meta(L.META.format(uf="RN"), "2026-11-03")
    db_vazio.set_meta(L.META_MENSAL.format(uf="RN"), "2026-11-03")
    s = Sessao({("08241754000145", 2026, "6505"): [_item(1, "DAPAGLIFLOZINA 10 MG", data="2026-10-01 00:00:00")]})
    L.atualizar(db_vazio, "RN", sessao=s, hoje=date(2026, 11, 8))
    inicios = sorted(c["dataInclusaoPncpInicial"] for c in s.chamadas)
    assert inicios == ["2026-08-05", "2026-09-01", "2026-10-01", "2026-11-01"]     # 90 dias, mês a mês


def test_pagina_html_no_lugar_do_json_e_limite_espera_e_tenta_de_novo(monkeypatch):
    chamadas = []

    class S:
        def get(self, url, params=None, timeout=None):
            chamadas.append(1)
            if len(chamadas) == 1:
                return Resp(None, 200, {"Content-Type": "text/html", "Retry-After": "0"})
            return Resp({"resultado": [], "totalRegistros": 0, "totalPaginas": 0})
    assert B._get(S(), {"orgaoEntidadeCnpj": "x"})["totalRegistros"] == 0 and len(chamadas) == 2

    class S2:
        def get(self, url, params=None, timeout=None):
            return Resp(None, 429, {"Retry-After": "0"})
    with pytest.raises(ErroFonte, match="limite"):
        B._get(S2(), {"orgaoEntidadeCnpj": "x"})


def test_descricao_pobre_usa_o_nome_do_catalogo(db_vazio):
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO contratos (contrato, uf_cliente, principio_ativo) VALUES ('C1','RN','TRASTUZUMABE')")
    conn.close()
    x = _item(5, "Medicamento conforme termo de referência", classe="6505")
    x["nomePdm"] = "TRASTUZUMABE"
    it = B.item_br(x, "RN", "SESAP-RN", 2025)
    conn = db_vazio.get_connection()
    try:
        _u, indice = L._universo(conn)
    finally:
        conn.close()
    c = L.classificar(it, indice)
    assert c is not None and c["molecula_chave"] == "TRASTUZUMABE"


def test_sondagem_de_resultados_nunca_pede_mais_de_365_dias(monkeypatch):
    """A API devolve HTTP 400 para período > 365 dias (08/11/2026: derrubou o RN 2025)."""
    from datetime import date as _d
    pedidos = []

    def total(sessao, base, url=B.URL):
        i, f = _d.fromisoformat(base["dataResultadoPncpInicial"]), _d.fromisoformat(base["dataResultadoPncpFinal"])
        assert (f - i).days < 365, (i, f)
        pedidos.append((i, f))
        return 7 if i.year == 2025 else 0

    monkeypatch.setattr(B, "_total", total)
    assert B.resultados_desde(None, "x", "2025-01-01", _d(2026, 11, 8)) == 7
    assert pedidos[0][1] == _d(2026, 11, 8) and pedidos[-1][0] >= _d(2025, 1, 1)
    monkeypatch.setattr(B, "_total", lambda *a, **k: 0)
    assert B.resultados_desde(None, "x", "2025-01-01", _d(2026, 11, 8)) == 0


def test_queda_de_conexao_tenta_mais_uma_vez():
    import requests

    class Cai:
        n = 0

        def get(self, url, params=None, timeout=None):
            Cai.n += 1
            if Cai.n == 1:
                raise requests.ConnectionError("caiu")
            return Resp({"resultado": [], "totalRegistros": 0, "totalPaginas": 0})

    assert B._get(Cai(), {"orgaoEntidadeCnpj": "x"})["resultado"] == [] and Cai.n == 2

    class SempreCai:
        def get(self, *a, **k):
            raise requests.ConnectionError("caiu")

    with pytest.raises(B.ErroFonte, match="não respondeu"):
        B._get(SempreCai(), {"orgaoEntidadeCnpj": "x"})


def test_item_recente_sem_classe_entra_e_servico_nao(monkeypatch):
    """09/11/2026: itens recentes vêm com codigoClasse null (HC-SP: PEMBROLIZUMABE).
    O filtro de classe no servidor devolvia zero; agora lê tudo e separa aqui."""
    monkeypatch.setitem(B.ORGAOS, "SP", [("24082016000159", "HC-SP")])
    c = "24082016000159"
    s = Sessao({(c, 2026, None): [
        _item(1, "PEMBROLIZUMABE 25 MG/ML", classe=None, cnpj=c, data="2026-06-10 00:00:00"),
        _item(2, "MANUTENCAO DE EQUIPAMENTO", classe=None, cnpj=c, data="2026-06-10 00:00:00", material="S"),
        _item(3, "HASTE INTRAMEDULAR", classe="6515", cnpj=c, data="2026-06-10 00:00:00"),
        _item(4, "CADEIRA", classe="7110", cnpj=c, data="2026-06-10 00:00:00"),
        _item(5, "RITUXIMABE", classe=None, cnpj=c, data="2026-06-10 00:00:00", tem=False)]})
    itens, rels = B.coletar(s, "SP", date(2026, 7, 1))
    assert sorted(i["chave"] for i in itens) == ["cg1", "cg3"]       # o classificador separa o 6515 depois
    assert rels[-1]["completo"] and "1 sem classe" in " ".join(rels[-1]["detalhe"])


def test_mes_grande_demais_e_dividido_ao_meio(monkeypatch):
    monkeypatch.setitem(B.ORGAOS, "SP", [("46374500000194", "SES-SP")])
    monkeypatch.setattr(B, "LIMITE_PAGINAS_MES", 2)
    c = "46374500000194"
    itens = [_item(i, f"DIPIRONA {i}", cnpj=c, data=f"2025-03-{1 + i % 28:02d} 00:00:00") for i in range(1, 1401)]
    s = Sessao({(c, 2025, None): itens})
    lidos, rels = B.coletar(s, "SP", date(2025, 3, 31))
    assert len(lidos) == 1400 and rels[0]["completo"]
    assert any(ch["dataInclusaoPncpFinal"] == "2025-03-16" for ch in s.chamadas)      # metade do mês


def test_primeira_leitura_mensal_e_completa_mesmo_com_coleta_antiga(db_vazio, monkeypatch):
    """Coleta antiga (filtro de classe) não pode virar incremental: perderia jan–ago."""
    monkeypatch.setitem(B.ORGAOS, "RN", [("08241754000145", "SESAP-RN")])
    db_vazio.set_meta(L.META.format(uf="RN"), "2026-11-03")
    s = Sessao({("08241754000145", 2026, None): [_item(1, "DAPAGLIFLOZINA 10 MG", classe=None,
                                                       data="2026-03-01 00:00:00")]})
    res = L.atualizar(db_vazio, "RN", sessao=s, hoje=date(2026, 11, 8))
    assert min(c["dataInclusaoPncpInicial"] for c in s.chamadas) == "2025-01-01"
    assert res["completo"] and db_vazio.get_meta(L.META_MENSAL.format(uf="RN"), "") == "2026-11-08"


def test_orgao_incluido_depois_da_ultima_leitura_e_lido_desde_o_inicio(db_vazio, monkeypatch):
    """19/11/2026: a SEADPREV-PI (central de compras do PI, PNCP 06553481000300)
    entrou no mapa depois da última leitura completa do PI. Na leitura
    incremental ela seria lida só dos últimos 90 dias — o 2025 dela sumiria."""
    monkeypatch.setitem(B.ORGAOS, "RN", [("08241754000145", "SESAP-RN"), ("11111111000191", "CENTRAL-RN")])
    monkeypatch.setitem(B.INCLUIDO_EM, "11111111000191", "2026-11-05")
    db_vazio.set_meta(L.META.format(uf="RN"), "2026-11-03")
    db_vazio.set_meta(L.META_MENSAL.format(uf="RN"), "2026-11-03")
    s = Sessao({})
    s.resultados = {"08241754000145": 1, "11111111000191": 1}     # os dois lançam resultado no PNCP
    L.atualizar(db_vazio, "RN", sessao=s, hoje=date(2026, 11, 8))
    ini = {}
    for c in s.chamadas:
        ini.setdefault(c["orgaoEntidadeCnpj"], []).append(c["dataInclusaoPncpInicial"])
    assert min(ini["11111111000191"]) == B.INICIO_LEITURA          # órgão novo: desde o início
    assert min(ini["08241754000145"]) == "2026-08-05"              # o antigo continua incremental


def test_centrais_de_compras_estaduais_no_mapa():
    # 19/11/2026: compravam medicamento e só apareciam pela busca por molécula
    # (PE 1.440 itens/281 moléculas, AL 778/243, AC 291/163)
    for uf, cnpj in (("PI", "06553481000300"), ("PE", "10572022000180"), ("AL", "07424905000138"),
                     ("AC", "16958425000148")):
        assert cnpj in {c for c, _n in B.ORGAOS[uf]}, uf
        assert B.INCLUIDO_EM.get(cnpj) == "2026-11-19", uf


def test_orgao_ja_lido_inteiro_no_dia_da_inclusao_volta_ao_incremental():
    """20/11/2026: incluídos em 19/11 e lidos inteiros em 19/11 — com ">=" a
    leitura completa (2 h com a API lenta) se repetia em 20/11."""
    assert B._ultima_do_orgao("06553481000300", "2026-11-19") == "2026-11-19"   # incremental
    assert B._ultima_do_orgao("06553481000300", "2026-11-18") == ""             # ainda não lido inteiro
