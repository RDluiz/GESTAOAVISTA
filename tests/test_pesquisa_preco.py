"""Busca por molécula — Pesquisa de Preço do Compras.gov.br (pesquisa_preco.py).

Registros com os campos REAIS de 1_consultarMaterial (medidos em 08/11/2026:
RN, trastuzumabe deruxtecana, DUBEM, marca Daiichi Sankyo, R$ 14.000). Sem rede.
"""
from datetime import date

import pytest

from services.dados_publicos import br_compras as B
from services.dados_publicos import licitacoes as L
from services.dados_publicos import pesquisa_preco as P

HOJE = date(2026, 11, 8)


def _reg(id_item="9255500600387202600025", uf="RN", forn="49460023000178", nome="DUBEM DISTRIBUICAO HOSPITALAR LTDA",
         marca="DAIICHI SANKYO", qtd=108, unit=14000, data="2026-10-01", pdm="TRASTUZUMABE",
         desc="TRASTUZUMABE, COMPOSIÇÃO: DERUXTECANA , CONCENTRAÇÃO: 100 MG"):
    return {"idCompra": id_item[:17], "dataCompra": "2026-08-02", "forma": "SISPP", "modalidade": 6,
            "niFornecedor": forn, "nomeFornecedor": nome, "marca": marca, "quantidade": qtd, "precoUnitario": unit,
            "descricaoItem": desc, "descricaoDetalhadaItem": desc.lower(), "siglaUnidadeFornecimento": "FR-AM",
            "nomeUnidadeFornecimento": "FRASCO-AMPOLA", "dataResultado": data, "codigoUasg": "925550",
            "nomeUasg": "ERN - SECRETARIA DE ESTADO DA SAÚDE PÚBLICA", "nomeOrgao": "ERN - SES",
            "estado": uf, "esfera": "E", "codigoClasse": 6505, "idCompraItem": id_item,
            "codigoPdm": 18503, "nomePdm": pdm}


class Resp:
    def __init__(self, j, status=200):
        self._j, self.status_code = j, status
        self.headers = {"Content-Type": "application/json"}

    def json(self):
        return self._j


class Sessao:
    """por_pdm[pdm] = registros da esfera estadual; por_pdm[(pdm, esfera)] = de outra esfera."""
    def __init__(self, por_pdm, falha=(), limite=0):
        self.por_pdm, self.falha, self.chamadas, self.limite = por_pdm, set(falha), [], limite

    uasgs = {"RN": [{"codigoUasg": "925550", "cnpjCpfOrgao": "08241754000145",
                     "nomeUasg": "ERN - SECRETARIA DE ESTADO DA SAÚDE PÚBLICA"}]}

    def get(self, url, params=None, timeout=None):
        if "1_consultarUasg" in url:
            assert params["statusUasg"] in ("true", "false")
            lista = self.uasgs.get(params["siglaUf"], []) if params["statusUasg"] == "true" else []
            return Resp({"resultado": lista, "totalRegistros": len(lista), "totalPaginas": 1 if lista else 0})
        assert "1_consultarMaterial" in url and params["esfera"] in ("E", "M", "F") and params["tipo"] == "codigoPdm"
        self.chamadas.append((params["codigo"], params["esfera"]))
        if self.limite:                       # as primeiras `limite` respostas são 429
            self.limite -= 1
            return Resp({"message": "Too Many Requests"}, 429)
        if params["codigo"] in self.falha:
            return Resp({}, 500)
        e = params["esfera"]
        todos = self.por_pdm.get(params["codigo"], []) if e == "E" else self.por_pdm.get((params["codigo"], e), [])
        tam, pg = int(params["tamanhoPagina"]), int(params["pagina"])
        return Resp({"resultado": todos[(pg - 1) * tam: pg * tam], "totalRegistros": len(todos),
                     "totalPaginas": (len(todos) + tam - 1) // tam})


@pytest.fixture(autouse=True)
def _sem_espera(monkeypatch):
    monkeypatch.setattr(B, "ESPERA_LIMITE", 0.0)
    monkeypatch.setattr(P, "INTERVALO", 0.0)
    monkeypatch.setattr(P, "ESPERA_429", 0.0)
    monkeypatch.setattr(P, "PAUSA_SEGUNDA_CHANCE", 0.0)


def _catalogo(db, *pdms):
    L.garantir_tabela(db)
    conn = db.get_connection()
    with conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS dp_catalogo_pdm (codigo_pdm TEXT PRIMARY KEY, nome_pdm TEXT,
                        codigo_classe TEXT, nome_classe TEXT, codigo_grupo TEXT, nome_grupo TEXT, consultado_em TEXT)""")
        for cod, nome, classe in pdms:
            conn.execute("INSERT INTO dp_catalogo_pdm (codigo_pdm, nome_pdm, codigo_classe) VALUES (?,?,?)",
                         (cod, nome, classe))
        conn.execute("INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, principio_ativo, vigencia) "
                     "VALUES ('C1','08241754000145','SESAP','RN','TRASTUZUMABE','2027-01-01')")
    conn.close()


def _linhas(db, sql="SELECT uf, fonte, fornecedor_nome, marca, valor_unit_homologado, numero_licitacao, moleculas "
                    "FROM dp_licitacao_itens ORDER BY chave"):
    conn = db.get_connection()
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_registro_real_vira_linha_com_marca():
    it = P.item_pp(_reg())
    assert it["uf"] == "RN" and it["fonte"] == "comprasgov_preco" and it["marca"] == "DAIICHI SANKYO"
    assert it["fornecedor_cnpj"] == "49460023000178" and it["fornecedor_raiz"] == "49460023"
    assert it["numero_licitacao"] == "387/2026" and it["modalidade"] == "Dispensa"
    assert it["valor_total_homologado"] == 108 * 14000 and it["unidade_medida"] == "FRASCO-AMPOLA"
    assert it["orgao"].endswith("UASG 925550") and it["data"] == "2026-10-01"
    assert P.item_pp(_reg(forn="12345678901"))["fornecedor_cnpj"] == ""          # CPF não é guardado
    assert P.item_pp(_reg(uf="")) is None


def test_so_carteira_classe_6505(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"), ("9999", "TRASTUZUMABE", "6510"),
              ("10216", "OMEPRAZOL", "6505"))
    conn = db_vazio.get_connection()
    try:
        assert P.pdms_da_carteira(conn) == {"18503": "TRASTUZUMABE"}
    finally:
        conn.close()


def test_varredura_grava_todos_os_estados_e_respeita_a_frequencia(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    s = Sessao({"18503": [_reg(), _reg(id_item="9255500600387202600026", uf="SP", forn="07724173000444",
                                       nome="ROCHE", marca="ROCHE", unit=7625.71),
                          _reg(id_item="1111110500001202400001", data="2024-12-20")]})       # antes de 2025: fora
    r = L.busca_por_molecula(db_vazio, s, HOJE)
    assert r["completo"] and r["gravados"] == 2 and r["medicamentos"] == 1
    linhas = _linhas(db_vazio)
    assert {(x[0], x[3]) for x in linhas} == {("RN", "DAIICHI SANKYO"), ("SP", "ROCHE")}
    assert all(x[6] == "TRASTUZUMABE" for x in linhas)
    # 23/11/2026: era "1×/dia"; agora 2×/semana — no mesmo dia, em dia, sem consultar
    assert L.busca_por_molecula(db_vazio, s, HOJE) == {"em_dia": True, "ultima": "2026-11-08",
                                                        "proxima": "2026-11-11"}
    assert sorted(s.chamadas) == [("18503", "E"), ("18503", "F"), ("18503", "M")]


def test_pdm_que_falha_deixa_incompleto_e_nao_marca_o_dia(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"), ("12996", "PEMBROLIZUMABE", "6505"))
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, principio_ativo, vigencia) "
                     "VALUES ('C2','x','SES','RN','PEMBROLIZUMABE','2027-01-01')")
    conn.close()
    s = Sessao({"18503": [_reg()]}, falha={"12996"})
    r = L.busca_por_molecula(db_vazio, s, HOJE)
    assert not r["completo"] and r["gravados"] == 1
    assert db_vazio.get_meta(P.META_DIA, "") == ""
    rn = next(x for x in L.situacao(db_vazio) if x["uf"] == "RN")
    assert rn["incompleto"] and any("PEMBROLIZUMABE" in (a["detalhe"] or "") for a in rn["anos"])


def test_catalogo_vazio_nao_vira_zero(db_vazio):
    L.garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS dp_catalogo_pdm (codigo_pdm TEXT PRIMARY KEY, nome_pdm TEXT,
                        codigo_classe TEXT, nome_classe TEXT, codigo_grupo TEXT, nome_grupo TEXT, consultado_em TEXT)""")
    conn.close()
    r = L.busca_por_molecula(db_vazio, Sessao({}), HOJE)
    assert r == {"completo": False, "medicamentos": 0}
    assert all(x["incompleto"] for x in L.situacao(db_vazio))


def test_mesma_compra_pelos_dois_caminhos_conta_uma_vez_com_marca(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    # caminho por órgão (PNCP) já gravou a compra, sem marca e com outra data
    orgao = B.item_br({"idCompraItem": 77, "orgaoEntidadeCnpj": "08241754000145", "descricaoResumida":
                       "TRASTUZUMABE 100 MG PO LIOFILO", "quantidadeResultado": 108, "valorUnitarioResultado": 14000,
                       "codFornecedor": "49460023000178", "nomeFornecedor": "DUBEM", "temResultado": True,
                       "dataResultado": "2026-09-20", "numeroControlePNCPCompra": "08241754000145-1-000387/2026"},
                      "RN", "SESAP-RN", 2026)
    L.gravar(db_vazio, [orgao], [{"uf": "RN", "fonte": "compras_gov", "ano": 2026, "completo": True, "lidos": 1,
                                  "declarados": 1, "gravados": 0, "detalhe": []}])
    r = L.busca_por_molecula(db_vazio, Sessao({"18503": [_reg()]}), HOJE)
    assert r["repetidos_fundidos"] == 1
    linhas = _linhas(db_vazio)
    assert len(linhas) == 1 and linhas[0][1] == "compras_gov" and linhas[0][3] == "DAIICHI SANKYO"
    # nova coleta do órgão (sem marca) não apaga a marca
    L.gravar(db_vazio, [orgao], [])
    assert _linhas(db_vazio)[0][3] == "DAIICHI SANKYO"
    # e a referência do plano de compras leva a marca
    ref = L.vencedores_por_chave(db_vazio, [("RN", "TRASTUZUMABE")])
    assert ref[("RN", "TRASTUZUMABE")]["marca"] == "DAIICHI SANKYO"


def test_falha_da_busca_nao_derruba_o_estado(db_vazio, monkeypatch):
    monkeypatch.setattr(L, "busca_por_molecula", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert L._busca_segura(db_vazio, None, HOJE, None) == {"erro": "x"}


def test_municipal_e_federal_entram_com_esfera_e_filtro(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    mun = dict(_reg(id_item="9811110500010202500003", forn="11222333000144", nome="DISTRIB X", unit=9000),
               esfera="M", municipio="MOSSORO", nomeUasg="PREFEITURA MUNICIPAL")
    fed = dict(_reg(id_item="1550200500020202600001", forn="55666777000100", nome="DISTRIB Y", unit=12000),
               esfera="F", nomeUasg="HOSPITAL UNIVERSITARIO ONOFRE LOPES")
    s = Sessao({"18503": [_reg()], ("18503", "M"): [mun], ("18503", "F"): [fed]})
    r = L.busca_por_molecula(db_vazio, s, HOJE)
    assert r["completo"] and r["gravados"] == 3
    todos = L.listar(db_vazio, {"uf": "RN"})
    assert todos["total"] == 3
    assert todos["resumo"]["por_esfera"] == {"E": {"itens": 1, "valor": 1512000.0}, "M": {"itens": 1, "valor": 972000.0},
                                             "F": {"itens": 1, "valor": 1296000.0}}
    m = L.listar(db_vazio, {"uf": "RN", "esfera": "M"})["linhas"]
    assert len(m) == 1 and m[0]["orgao"].startswith("PREFEITURA MUNICIPAL (MOSSORO)")
    assert {x["esfera"] for x in L.listar(db_vazio, {"uf": "RN", "esfera": "E,F"})["linhas"]} == {"E", "F"}


def test_linhas_antigas_viram_estaduais(db_vazio):
    conn = db_vazio.get_connection()
    with conn:       # tabela como estava antes da coluna esfera/marca
        conn.execute("""CREATE TABLE dp_licitacao_itens (
                    uf TEXT NOT NULL, chave TEXT NOT NULL, fonte TEXT, orgao TEXT, orgao_cnpj TEXT,
                    processo TEXT, numero_licitacao TEXT, modalidade TEXT, registro_preco INTEGER,
                    numero_controle_pncp TEXT, data TEXT, ano_mes TEXT, descricao TEXT,
                    unidade_medida TEXT, quantidade REAL, valor_unit_estimado REAL,
                    valor_unit_homologado REAL, valor_total_homologado REAL,
                    fornecedor_cnpj TEXT, fornecedor_raiz TEXT, fornecedor_nome TEXT,
                    moleculas TEXT, molecula_chave TEXT, dose_mg REAL, forma TEXT,
                    coletado_em TEXT, PRIMARY KEY (uf, chave))""")
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte) VALUES ('PB','x','pb_compras')")
    conn.close()
    L.garantir_tabela(db_vazio)
    assert _linhas(db_vazio, "SELECT esfera, marca FROM dp_licitacao_itens") == [("E", None)]


def test_429_espera_e_tenta_de_novo(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    s = Sessao({"18503": [_reg()]}, limite=2)
    r = L.busca_por_molecula(db_vazio, s, HOJE)
    assert r["completo"] and r["gravados"] == 1 and len(s.chamadas) == 5


def test_429_insistente_deixa_incompleto(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    r = L.busca_por_molecula(db_vazio, Sessao({"18503": [_reg()]}, limite=99), HOJE)
    assert not r["completo"] and db_vazio.get_meta(P.META_DIA, "") == ""
    rn = next(x for x in L.situacao(db_vazio) if x["uf"] == "RN")
    assert any("limite de requisições" in (a["detalhe"] or "") for a in rn["anos"])


def test_cnpj_do_orgao_vem_do_cadastro_de_uasg(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    r = L.busca_por_molecula(db_vazio, Sessao({"18503": [_reg()]}), HOJE)
    assert r["unidades"]["orgaos_preenchidos"] == 1 and not r["unidades"]["falhas"]
    assert _linhas(db_vazio, "SELECT orgao_cnpj FROM dp_licitacao_itens") == [("08241754000145",)]
    assert db_vazio.get_meta(P.META_UASG, "") == HOJE.isoformat()


def test_consulta_que_falha_ganha_segunda_chance(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))

    class Instavel(Sessao):
        def get(self, url, params=None, timeout=None):
            if "1_consultarMaterial" in url and params["esfera"] == "F" and not getattr(self, "_falhou", False):
                self._falhou = True
                return Resp({}, 500)
            return super().get(url, params, timeout)

    r = L.busca_por_molecula(db_vazio, Instavel({"18503": [_reg()]}), HOJE)
    assert r["completo"] and db_vazio.get_meta(P.META_DIA, "") == HOJE.isoformat()


# ── 23/11/2026: 2×/semana, retomada após reinício, fora de cada estado ───

def test_frequencia_duas_vezes_por_semana(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    db_vazio.set_meta(P.META_DIA, "2026-11-06")              # 2 dias antes: em dia
    s = Sessao({"18503": [_reg()]})
    assert L.busca_por_molecula(db_vazio, s, HOJE)["em_dia"] and s.chamadas == []
    assert not L.busca_molecula_pendente(db_vazio, HOJE)
    db_vazio.set_meta(P.META_DIA, "2026-11-05")              # 3 dias: roda
    assert L.busca_molecula_pendente(db_vazio, HOJE)
    assert L.busca_por_molecula(db_vazio, s, HOJE)["completo"] and len(s.chamadas) == 3


def test_reiniciado_no_meio_continua_de_onde_parou(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"))
    # o sistema caiu depois de guardar a estadual e a municipal
    P.guardar_progresso(db_vazio, [(P.chave_tarefa("18503", "E"), [_reg()]),
                                   (P.chave_tarefa("18503", "M"), [])], HOJE)
    s = Sessao({"18503": [_reg(uf="SP")]})                   # se consultasse a E de novo, viria SP
    r = L.busca_por_molecula(db_vazio, s, HOJE)
    assert r["completo"] and s.chamadas == [("18503", "F")]
    assert [x[0] for x in _linhas(db_vazio)] == ["RN"]       # a estadual veio do guardado
    assert P.progresso_guardado(db_vazio, HOJE) == {}        # completa: guardado limpo


def test_incompleta_guarda_o_que_respondeu_e_so_refaz_o_que_faltou(db_vazio):
    _catalogo(db_vazio, ("18503", "TRASTUZUMABE", "6505"), ("12996", "PEMBROLIZUMABE", "6505"))
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, principio_ativo, vigencia) "
                     "VALUES ('C2','x','SES','RN','PEMBROLIZUMABE','2027-01-01')")
    conn.close()
    assert not L.busca_por_molecula(db_vazio, Sessao({"18503": [_reg()]}, falha={"12996"}), HOJE)["completo"]
    assert len(P.progresso_guardado(db_vazio, HOJE)) == 3      # as 3 do trastuzumabe
    s = Sessao({"18503": [_reg()]})
    assert L.busca_por_molecula(db_vazio, s, HOJE)["completo"]
    assert sorted(s.chamadas) == [("12996", "E"), ("12996", "F"), ("12996", "M")]


def test_guardado_vencido_sai(db_vazio):
    P.guardar_progresso(db_vazio, [("1|E", [_reg()])], date(2026, 11, 5))
    P.guardar_progresso(db_vazio, [("2|E", [])], date(2026, 11, 7))
    assert list(P.progresso_guardado(db_vazio, HOJE)) == ["2|E"]


def test_retomada_mostra_brasil_e_quanto_falta():
    avisos = []
    pdms = {str(c): f"MOL{c}" for c in range(100, 140)}         # 40 × 3 = 120 consultas
    feitas = {P.chave_tarefa(c, "E"): [] for c in pdms}
    P.coletar(Sessao({}), pdms, ["RN"], HOJE, progresso=avisos.append, feitas=feitas)
    assert avisos[0] == "vencedores por molécula (Brasil) · continua de 40 de 120"
    assert all("AL" not in a and a.startswith("vencedores por molécula (Brasil)") for a in avisos)
    assert any(" de 120 · falta ~" in a for a in avisos) and avisos[-1] == "vencedores por molécula (Brasil) · 120 de 120"


def test_coleta_de_um_estado_nao_dispara_mais_a_busca(db_vazio, monkeypatch):
    from services.dados_publicos import se_compras
    monkeypatch.setattr(se_compras, "coletar", lambda *a, **k: ([], [{"uf": "SE", "fonte": "se_compras", "ano": 2026,
                        "completo": True, "lidos": 0, "declarados": 0, "gravados": 0, "detalhe": []}]))
    monkeypatch.setattr(L, "busca_por_molecula", lambda *a, **k: pytest.fail("busca dentro do estado"))
    r = L.atualizar(db_vazio, "SE", sessao=object(), hoje=HOJE)
    assert r["completo"] and "busca_molecula" not in r
