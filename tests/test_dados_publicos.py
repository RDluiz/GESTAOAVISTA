"""Aba Mercado — adaptadores PB/CE, gravação e consultas (services/dados_publicos).

Cada teste trava uma armadilha MEDIDA nas APIs em 27/10/2026, não uma
suposição. Nenhum teste acessa a rede: a sessão HTTP é falsa.
"""
import json
from datetime import date

import pytest

from services.dados_publicos import ba, ce, coleta, comum, consultas, es, go, ma, mg, pb, pca, pe, pi, repositorio, rj, sc


@pytest.fixture(autouse=True)
def _auto_dias_padrao(monkeypatch):
    """Os testes da rotina automática não podem depender do `.env` da máquina.

    CORRIGIDO em 13/11/2026: com `DADOS_PUBLICOS_AUTO_DIAS=0` no `.env` real
    (automático desligado pelo Luiz), 4 testes falhavam — mediam a escolha
    local, não o código. Fixa o padrão; quem quer testar o 0 seta no teste."""
    monkeypatch.setenv("DADOS_PUBLICOS_AUTO_DIAS", str(coleta.AUTO_DIAS_PADRAO))


class Resp:
    def __init__(self, status=200, corpo=None, texto=None):
        self.status_code = status
        self._corpo = corpo
        self.text = texto if texto is not None else json.dumps(corpo or {})

    def json(self):
        if self._corpo is None:
            raise ValueError("sem json")
        return self._corpo


class Sessao:
    """Responde por função: f(url, params) -> Resp. Guarda as chamadas."""
    def __init__(self, fn):
        self.fn = fn
        self.chamadas = []

    def get(self, url, params=None, timeout=None):
        self.chamadas.append((url, dict(params or {})))
        return self.fn(url, params or {})


def pb_pagina(dados, total=None, paginas=1, pagina=1):
    return Resp(200, {"dados": dados, "paginacao": {"total": len(dados) if total is None else total,
                                                    "pagina": pagina, "total_paginas": paginas}})


VAZIO_DETAIL = Resp(404, {"detail": "Nenhum dado encontrado para os critérios fornecidos"})
VAZIO_MESSAGE = Resp(404, {"message": "Nenhum dado encontrado para os critérios fornecidos. You have requested..."})


def ne(num, data, cnpj, nome, valor, desc, processo="SES-PRC-2026/1", pago=0):
    return {"codigoOrgao": 250001, "codigoUnidade": "25101", "numeroEmpenho": num, "dataEmpenho": data,
            "cpfCnpj": cnpj, "nomeCredor": nome, "valorEmpenhado": valor, "valorPago": pago,
            "descricaoEmpenho": desc, "processo": processo, "nomeSituacaoNE": "INTERNO"}


# ── normalização ────────────────────────────────────────────────────────

def test_cnpj_com_e_sem_zero_a_esquerda_e_com_pontuacao_viram_o_mesmo():
    assert comum.cnpj14("4307650002502") == "04307650002502"
    assert comum.cnpj14("04307650002502") == "04307650002502"
    assert comum.cnpj14("04.307.650/0012-98") == "04307650001298"
    assert comum.raiz("4307650002502") == comum.CNPJ_ONCOPROD_RAIZ


def test_cpf_mascarado_nao_vira_cnpj():
    assert comum.cnpj14("***.049.***-**") == ""


def test_anulacao_e_reconhecida_pela_descricao():
    assert comum.eh_anulacao("- ANULACAO TOTAL POR LAPSO NOHISTORICO")
    assert comum.eh_anulacao("Anulacao de empenho para posterior regularizacao")
    assert comum.eh_anulacao("- AQNULACAO PARCIAL CONFORME DESPACHO")
    assert not comum.eh_anulacao("AQUISICAO DE KEYTRUDA 100MG")


def test_marca_sai_da_descricao():
    assert comum.extrair_marca("AQUISICAO DE INSULINA ASPART. MARCA: NOVO NORDISK. A FIM DE ATENDER") == "NOVO NORDISK"
    assert comum.extrair_marca("AQUISICAO DE RIVASTIGMINA. FABRICANTE: NOVARTIS PARA ATENDER") == "NOVARTIS"
    assert comum.extrair_marca("AQUISICAO DE MEDICAMENTOS PARA ATENDER") == ""


def test_termos_nao_reduzem_ao_sal_e_insulina_procura_o_tipo():
    assert comum.termos_da_molecula("BROMETO DE ROCURÔNIO") == ["ROCURONIO"]
    assert comum.termos_da_molecula("FOSFATO DE RUXOLITINIBE") == ["RUXOLITINIBE"]
    assert comum.termos_da_molecula("VALSARTANA;SACUBITRIL") == ["VALSARTANA", "VALSARTAN", "SACUBITRIL"]
    assert "ASPARTE" in comum.termos_da_molecula("INSULINA ASPARTE")
    assert "INSULINA" not in comum.termos_da_molecula("INSULINA ASPARTE")


# ── adaptador PB ────────────────────────────────────────────────────────

@pytest.mark.parametrize("vazio", [VAZIO_DETAIL, VAZIO_MESSAGE], ids=["detail", "message"])
def test_pb_404_nenhum_dado_e_vazio_nos_dois_formatos(vazio):
    s = Sessao(lambda u, p: vazio)
    assert pb._todas_as_paginas(s, "/despesas/notas_empenho", {"ano": 2026, "mes": 1}) == []


def test_pb_outro_404_ou_500_e_erro_nunca_vazio():
    with pytest.raises(comum.ErroFonte):
        pb._todas_as_paginas(Sessao(lambda u, p: Resp(404, {"detail": "Not Found"})), "/x", {})
    with pytest.raises(comum.ErroFonte):
        pb._todas_as_paginas(Sessao(lambda u, p: Resp(500, {})), "/x", {})


def test_pb_pagina_todas_e_confere_o_total_declarado():
    def fn(u, p):
        return pb_pagina([{"i": p["page"]}], total=2, paginas=2, pagina=p["page"])
    assert len(pb._todas_as_paginas(Sessao(fn), "/x", {})) == 2
    with pytest.raises(comum.ErroFonte):
        pb._todas_as_paginas(Sessao(lambda u, p: pb_pagina([{"i": 1}], total=5)), "/x", {})


def test_pb_mes_com_falha_fica_incompleto_e_nao_vira_zero():
    def fn(u, p):
        if "notas_empenho" in u and p.get("codigoElemento") == 91:
            return Resp(502, None, "<html>bad gateway</html>")
        return VAZIO_DETAIL
    _, _, rels = pb.coletar_mes(Sessao(fn), 2026, 9)
    ne_rel = next(r for r in rels if r.fonte == "pb_empenhos")
    assert ne_rel.completo is False and ne_rel.detalhe


def test_pb_chave_do_empenho_inclui_orgao_e_ano():
    """O número do empenho se repete entre anos (e entre órgãos)."""
    c = pb.compra_de_empenho(ne("23636", "2026-09-01", "07484373000124", "UNI HOSPITALAR", 1, "X"), 30, "SES-PB")
    assert c.chave == "NE|250001|2026|23636"


# ── adaptador CE ────────────────────────────────────────────────────────

def ct(id_, sec, cnpj, valor, pago=0.0, sit="EM EXECUÇÃO - NORMAL", obj="AQUISIÇÃO DE PEMBROLIZUMABE 100MG"):
    return {"id": id_, "cod_secretaria": sec, "cod_orgao": "24200004", "cod_gestora": "240401",
            "plain_cpf_cnpj_financiador": cnpj, "descricao_nome_credor": "X", "descricao_objeto": obj,
            "valor_contrato": str(valor), "calculated_valor_pago": str(pago), "descricao_situacao": sit,
            "data_assinatura": "2026-09-10T00:00:00.000-03:00", "num_spu": "24001.1/2026"}


def test_ce_guarda_so_a_saude_e_repete_quando_volta_html(monkeypatch):
    monkeypatch.setattr(ce.time, "sleep", lambda s: None)
    estado = {"html_dado": False}

    def fn(u, p):
        if p["page"] == 1:
            return Resp(200, {"sumary": {"total_pages": 2, "total_records": 3},
                              "data": [ct(1, "24000000", "04307650002502", 100), ct(2, "10000000", "1", 5)]})
        if not estado["html_dado"]:
            estado["html_dado"] = True
            return Resp(502, None, "<html>erro</html>")
        return Resp(200, {"sumary": {}, "data": [ct(3, "24000000", "08958628000100", 200)]})

    compras, _, rels = ce.coletar_mes(Sessao(fn), 2026, 9)
    assert rels[0].completo
    assert sorted(c.chave for c in compras) == ["CT|1", "CT|3"]


def test_ce_html_persistente_deixa_o_mes_incompleto(monkeypatch):
    monkeypatch.setattr(ce.time, "sleep", lambda s: None)

    def fn(u, p):
        if p["page"] == 1:
            return Resp(200, {"sumary": {"total_pages": 2, "total_records": 2}, "data": [ct(1, "24000000", "1", 1)]})
        return Resp(200, None, "<html>erro</html>")

    _, _, rels = ce.coletar_mes(Sessao(fn), 2026, 9)
    assert rels[0].completo is False


# ── gravação e consultas ────────────────────────────────────────────────

@pytest.fixture
def db(db_vazio):
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO produtos_prioritarios (nome, marca, molecula, laboratorio) VALUES ('Keytruda','KEYTRUDA','PEMBROLIZUMABE','MERCK SHARP &amp; DOHME')")
        conn.execute("INSERT INTO produtos_prioritarios (nome, marca, molecula, laboratorio) VALUES ('Xolair','XOLAIR','OMALIZUMABE','NOVARTIS')")
        conn.execute("INSERT INTO produtos_prioritarios (nome, marca, molecula, laboratorio) VALUES ('Fiasp','FIASP','INSULINA ASPARTE','NOVO NORDISK')")
    conn.close()
    repositorio.garantir_tabelas(db_vazio)
    return db_vazio


def test_catalogo_associacao_valsartana_com_hidroclorotiazida(db):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO produtos_prioritarios (nome, marca, molecula, laboratorio) "
                     "VALUES ('Diovan HCT','DIOVAN HCT','VALSARTANA','NOVARTIS')")
        conn.execute("INSERT INTO produtos_prioritarios (nome, marca, molecula, laboratorio) "
                     "VALUES ('Hidroclorotiazida','HIDROCLOROTIAZIDA','HIDROCLOROTIAZIDA','X')")
    conn.close()
    cat = repositorio.carregar_catalogo(db)
    mols = cat.moleculas_em("VALSARTAN 320 MG + HIDROCLOROTIAZIDA 12,5 MG")
    assert set(mols) == {"VALSARTANA", "HIDROCLOROTIAZIDA"}


def test_catalogo_acha_pela_marca_e_pela_grafia_sem_e(db):
    """Descrições reais de 27/10/2026: 'VOTRIENT 400MG' (só a marca) e
    'INSULINA, ASPART' (sem o E final)."""
    cat = repositorio.carregar_catalogo(db)
    assert cat.moleculas_em("AQUISICAO DE KEYTRUDA 100MG SOL INJ") == ["PEMBROLIZUMABE"]
    assert cat.moleculas_em("AQUISICAO DE INSULINA, ASPART, ACAO RAPIDA, 100 ML") == ["INSULINA ASPARTE"]
    assert cat.moleculas_em("PEMBROLIZUMAB 100 MG") == ["PEMBROLIZUMABE"]
    assert "MERCK SHARP & DOHME" in cat.laboratorio["PEMBROLIZUMABE"]


def test_catalogo_aceita_eltrombopag_sem_o_ue():
    """Plano do MA 2026: 'Eltrombopag olamina - Dosagem: 50 mg' (R$ 9,4 mi)."""
    cat = comum.Catalogo(termos={"ELTROMBOPAGUE": "ELTROMBOPAGUE", "PAZOPANIBE": "PAZOPANIBE"}).compilar()
    assert cat.moleculas_em("Eltrombopag olamina - Dosagem: 50 mg") == ["ELTROMBOPAGUE"]
    assert cat.moleculas_em("ELTROMBOPAGUE OLAMINA 25 MG") == ["ELTROMBOPAGUE"]
    assert cat.moleculas_em("PAZOPANIB 400 MG") == ["PAZOPANIBE"]
    assert cat.moleculas_em("ELTROMBOPAGU 50") == ["ELTROMBOPAGUE"]


def _carga_pb(db, linhas_ne):
    cat = repositorio.carregar_catalogo(db)
    compras = [pb.compra_de_empenho(x, 91, "SES-PB") for x in linhas_ne]
    rel = comum.RelatorioMes("PB", "2026-09", "pb_empenhos", registros=len(compras), total_fonte=len(compras))
    return repositorio.gravar(db, compras, [], [rel], cat)


def test_painel_mostra_participacao_e_posicao_da_oncoprod(db):
    _carga_pb(db, [
        ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "AQUISICAO DE KEYTRUDA. PRINCIPIO ATIVO: PEMBROLIZUMABE"),
        ne("2", "2026-09-02", "08958628000100", "ONCOEXO", 700, "AQUISICAO DE XOLAIR 150 MG. PRINCIPIO ATIVO: OMALIZUMABE"),
    ])
    p = consultas.painel(db, {"uf": "PB"})
    r = p["resumo"][0]
    assert r["mercado"] == 1000 and r["oncoprod"] == 300 and r["posicao"] == 2
    assert r["participacao"] == pytest.approx(0.3)
    assert [f["raiz"] for f in p["fornecedores"]] == ["08958628", "04307650"]
    mol = {m["molecula"]: m for m in p["moleculas"]}
    assert mol["OMALIZUMABE"]["lider"] == "ONCOEXO" and mol["OMALIZUMABE"]["oncoprod"] == 0


def test_anulacao_desconta_e_herda_a_molecula_do_original(db):
    _carga_pb(db, [
        ne("10", "2026-09-01", "08958628000100", "ONCOEXO", 500, "AQUISICAO DE XOLAIR. OMALIZUMABE", processo="SES-PRC-2026/00777"),
        ne("11", "2026-09-01", "08958628000100", "ONCOEXO", 500, "- ANULACAO TOTAL POR LAPSO", processo="SES-PRC-2026?00777"),
        ne("12", "2026-09-02", "08958628000100", "ONCOEXO", 500, "AQUISICAO DE XOLAIR. OMALIZUMABE", processo="SES-PRC-2026/00777"),
    ])
    p = consultas.painel(db, {"uf": "PB", "molecula": "OMALIZUMABE"})
    assert p["resumo"][0]["mercado"] == 500
    assert {m["molecula"]: m["total"] for m in p["moleculas"]}["OMALIZUMABE"] == 500


def test_filtro_de_molecula_usa_a_parte_da_molecula_na_compra_combinada(db):
    """Uma NE com duas moléculas não pode mostrar o valor inteiro no filtro.

    Medido em 28/10/2026 na PB: TOCILIZUMABE + OCRELIZUMABE na mesma nota de
    R$ 2,76 mi; filtrar por uma delas mostrava os R$ 2,76 mi no cartão
    "Mercado", como se o filtro não tivesse pego.
    """
    _carga_pb(db, [
        ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 1000,
           "AQUISICAO DE KEYTRUDA. PRINCIPIO ATIVO: PEMBROLIZUMABE. XOLAIR. PRINCIPIO ATIVO: OMALIZUMABE"),
        ne("2", "2026-09-02", "08958628000100", "ONCOEXO", 500,
           "AQUISICAO DE XOLAIR 150 MG. PRINCIPIO ATIVO: OMALIZUMABE"),
    ])
    assert consultas.painel(db, {"uf": "PB"})["resumo"][0]["mercado"] == 1500

    p = consultas.painel(db, {"uf": "PB", "molecula": "PEMBROLIZUMABE"})
    r = p["resumo"][0]
    assert r["mercado"] == 500 and r["oncoprod"] == 500 and r["compras"] == 1
    assert [m["molecula"] for m in p["moleculas"]] == ["PEMBROLIZUMABE"]
    assert [f["raiz"] for f in p["fornecedores"]] == ["04307650"]

    # OMALIZUMABE: 500 da NE combinada + 500 da NE 2
    q = consultas.painel(db, {"uf": "PB", "molecula": "OMALIZUMABE"})["resumo"][0]
    assert q["mercado"] == 1000


def test_painel_resumo_apenas_nao_monta_ranking_nem_serie(db):
    _carga_pb(db, [ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "PEMBROLIZUMABE 100MG")])
    p = consultas.painel(db, {"uf": "PB"}, resumo_apenas=True)
    assert p["resumo"][0]["mercado"] == 300
    assert p["serie"] == [] and p["fornecedores"] == [] and p["moleculas"] == []


def test_painel_de_varios_estados_devolve_uma_linha_por_uf(db):
    _carga_pb(db, [ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "PEMBROLIZUMABE 100MG")])
    p = consultas.painel(db, {"uf": ["PB", "CE"]}, resumo_apenas=True)
    assert [r["uf"] for r in p["resumo"]] == ["PB", "CE"]
    assert p["resumo"][0]["mercado"] == 300 and p["resumo"][1]["mercado"] == 0


def test_filtro_de_laboratorio_da_carteira_e_de_fornecedor(db):
    _carga_pb(db, [
        ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "PEMBROLIZUMABE 100MG"),
        ne("2", "2026-09-02", "08958628000100", "ONCOEXO", 700, "OMALIZUMABE 150 MG"),
    ])
    assert consultas.painel(db, {"uf": "PB", "laboratorio": "NOVARTIS"})["resumo"][0]["mercado"] == 700
    assert consultas.painel(db, {"uf": "PB", "fornecedor": "oncoexo"})["resumo"][0]["mercado"] == 700
    assert consultas.painel(db, {"uf": "PB", "fornecedor": "04307650"})["resumo"][0]["mercado"] == 300


def test_pagamento_liga_ao_empenho_do_mesmo_fornecedor_e_numero(db):
    """Pago = autorizações de pagamento ligadas ao empenho (mesmo fornecedor e
    número, data >= empenho). O número 23636 de outro fornecedor não conta."""
    cat = repositorio.carregar_catalogo(db)
    compras = [pb.compra_de_empenho(ne("23636", "2026-09-01", "4307650002502", "ONCO PROD", 1000, "XOLAIR 150 MG"), 91, "SES-PB")]
    ap = [{"codigoOrgao": 250001, "numeroDocumento": "1", "numeroEmpenho": "23636", "dataPagamento": "2026-09-20",
           "cnpjCpfCredor": "04307650002502", "nomeCredor": "ONCO PROD", "valorPago": 600},
          {"codigoOrgao": 250001, "numeroDocumento": "2", "numeroEmpenho": "23636", "dataPagamento": "2026-09-21",
           "cnpjCpfCredor": "07484373000124", "nomeCredor": "UNI HOSPITALAR", "valorPago": 999}]
    pags = [pb.pagamento_de_ap(x, "SES-PB") for x in ap]
    repositorio.gravar(db, compras, pags, [comum.RelatorioMes("PB", "2026-09", "pb_pagamentos")], cat)
    r = consultas.painel(db, {"uf": "PB"})["resumo"][0]
    assert r["oncoprod_pago"] == 600
    linhas = consultas.compras(db, {"uf": "PB"})["linhas"]
    assert linhas[0]["pago"] == 600
    assert "OMALIZUMABE" in consultas.opcoes(db)["moleculas"]


def test_busca_da_lista_de_compras_acha_molecula_empresa_marca_e_descricao(db):
    """Busca livre da aba Compras (23/11/2026). Sem acento e sem caixa; cada
    palavra precisa aparecer; a DESCRIÇÃO conta porque compra de molécula fora
    da carteira (DEFERIPRONA) chega com a coluna de molécula vazia."""
    _carga_pb(db, [
        ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "AQUISICAO DE KEYTRUDA. PEMBROLIZUMABE 100MG"),
        ne("2", "2026-09-02", "08958628000100", "ONCOEXO", 700, "AQUISICAO DE XOLAIR 150 MG. OMALIZUMABE. MARCA: NOVARTIS. PARA ATENDER"),
        ne("3", "2026-09-03", "07484373000124", "UNI HOSPITALAR CEARÁ", 50, "DEFERIPRONA 500MG COMPRIMIDO SODICO"),
    ])

    def achou(busca):
        r = consultas.compras(db, {"uf": "PB"}, busca=busca)
        assert r["total"] == len(r["linhas"])
        return sorted(l["empenho"] for l in r["linhas"])

    assert achou("") == ["1", "2", "3"]
    assert achou("pembrolizumabe") == ["1"]          # molécula
    assert achou("oncoexo") == ["2"]                 # empresa
    assert achou("ceara") == ["3"]                   # empresa, sem acento
    assert achou("08958628") == ["2"]                # raiz do CNPJ
    assert achou("novartis") == ["2"]                # marca
    assert achou("deferiprona") == ["3"]             # só na descrição
    assert achou("deferiprona sodico") == ["3"]      # palavras fora de ordem
    assert achou("deferiprona oncoexo") == []        # todas as palavras precisam aparecer
    assert achou("nada disso") == []


def test_rota_de_compras_repassa_a_busca(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.deps import get_current_user, get_backend

    visto = {}

    def falso(db, f, pagina, por_pagina, busca=""):
        visto.update(busca=busca, pagina=pagina)
        return {"total": 0, "pagina": 1, "linhas": []}

    monkeypatch.setattr(consultas, "compras", falso)
    app.dependency_overrides[get_current_user] = lambda: {"username": "admin", "role": "admin"}
    app.dependency_overrides[get_backend] = lambda: type("B", (), {"db": None})()
    try:
        r = TestClient(app).get("/api/mercado/compras", params={"uf": "PB", "busca": "dipirona", "pagina": 2})
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_backend, None)
    assert r.status_code == 200, r.text
    assert visto == {"busca": "dipirona", "pagina": 2}


def test_coleta_seguinte_sem_a_linha_nao_apaga_nada(db):
    """Silêncio da fonte: o que não voltou não foi necessariamente cancelado."""
    _carga_pb(db, [ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "PEMBROLIZUMABE 100MG"),
                   ne("2", "2026-09-02", "08958628000100", "ONCOEXO", 700, "OMALIZUMABE 150 MG")])
    _carga_pb(db, [ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "PEMBROLIZUMABE 100MG")])
    conn = db.get_connection()
    n = conn.execute("SELECT COUNT(*) FROM dp_compras").fetchone()[0]
    conn.close()
    assert n == 2


def test_contrato_rescindido_fica_fora_do_mercado(db):
    cat = repositorio.carregar_catalogo(db)
    compras = [ce.compra_de_contrato(ct(1, "24000000", "04307650002502", 100)),
               ce.compra_de_contrato(ct(2, "24000000", "12420164000100", 900, sit="RESCINDIDO"))]
    repositorio.gravar(db, compras, [], [comum.RelatorioMes("CE", "2026-09", "ce_contratos")], cat)
    r = consultas.painel(db, {"uf": "CE"})["resumo"][0]
    assert r["mercado"] == 100 and r["rescindido"] == 900


def test_mes_incompleto_aparece_como_aviso(db):
    cat = repositorio.carregar_catalogo(db)
    repositorio.gravar(db, [], [], [comum.RelatorioMes("PB", "2026-09", "pb_empenhos", completo=False)], cat)
    assert any("2026-09" in a for a in consultas.painel(db, {"uf": "PB"})["avisos"])


def test_rotina_registrada_e_desligavel_pela_flag():
    from app import rotinas
    nomes = {n: m for n, _, _, m in rotinas.ROTINAS}
    assert nomes.get("dados_publicos") == "mercado"


def test_rotas_do_mercado_exigem_login():
    from app.main import app
    from app.deps import get_current_user, require_admin

    def deps(r):
        out, pilha = set(), list(r.dependant.dependencies)
        while pilha:
            d = pilha.pop()
            out.add(d.call)
            pilha.extend(d.dependencies)
        return out

    rotas = {}

    def rec(rs):
        for r in rs:
            sub = getattr(r, "original_router", None)
            if sub is not None:
                rec(sub.routes)
            elif getattr(r, "path", "").startswith("/api/mercado"):
                rotas[(r.path, tuple(sorted(r.methods)))] = deps(r)
    rec(app.routes)
    assert rotas, "rotas /api/mercado não registradas"
    for (path, metodos), ds in rotas.items():
        assert get_current_user in ds, path
        if "POST" in metodos:
            assert require_admin in ds, path



# ── plano de compras (PCA, PNCP) ────────────────────────────────────────

ORG_MA = {"cnpj": "02973240000106", "uf": "MA", "sigla": "SES-MA"}
ORG_CE = {"cnpj": "07954480000179", "uf": "CE", "sigla": "Estado do Ceará", "so_saude": True}
CNPJ_INVALIDO = Resp(404, {"status": "404", "message": "CNPJ do Órgão/Entidade inválido."})
SEM_PLANO = Resp(404, {"status": "404", "message": "Nenhum Plano de Contratações Anual cadastrado para o ano informado"})


def un(seq, qtd, nome=None):
    return {"sequencialPca": seq, "nomeUnidade": nome or f"UNIDADE {seq}", "quantidade": qtd,
            "valorTotal": 10.0 * qtd, "codigoUnidade": str(seq)}


def it(n, desc, valor=100.0, data="2026-12-31", cod="2185", nome="OUTROS MEDICAMENTOS PARA DOENCAS", qtd=10):
    return {"numeroItem": n, "descricao": desc, "classificacaoSuperiorCodigo": cod, "classificacaoSuperiorNome": nome,
            "categoriaItemPcaNome": "Material", "unidadeFornecimento": "UN", "quantidade": qtd,
            "valorUnitario": valor / qtd, "valorTotal": valor, "dataDesejada": data, "nomeUnidade": "SES"}


def fonte_pca(unidades_por_pagina, itens_por_seq, total=None, falha_itens=()):
    """PNCP falso: unidades em páginas de 10 (como a fonte real), 404 'CNPJ
    inválido' depois da última página, itens com 204 no fim."""
    todas = [u for pag in unidades_por_pagina for u in pag]
    total = sum(u["quantidade"] for u in todas) if total is None else total

    def fn(url, params):
        if url.endswith("/consolidado"):
            return Resp(200, {"razaoSocial": "SES MA", "valorTotal": 999.0, "quantidade": total,
                              "dataAtualizacao": "2026-06-01T10:00:00"})
        if url.endswith("/consolidado/unidades"):
            p = int(params.get("pagina", 1))
            return Resp(200, unidades_por_pagina[p - 1]) if p <= len(unidades_por_pagina) else CNPJ_INVALIDO
        seq = int(url.rstrip("/").split("/")[-2])
        if seq in falha_itens:
            return Resp(500, {"message": "erro"})
        p = int(params.get("pagina", 1))
        lote = itens_por_seq.get(seq, [])[(p - 1) * 500: p * 500]
        return Resp(200, lote) if lote else Resp(204, None, "")
    return Sessao(fn)


def test_pca_le_todas_as_unidades_de_10_em_10():
    """O defeito antigo: a fonte devolve 10 unidades por página e quem
    esperava 50 parava na primeira. A SES-PB tem 40 unidades."""
    paginas = [[un(10 * p + i + 1, 1) for i in range(10)] for p in range(4)]
    itens = {u["sequencialPca"]: [it(1, "X")] for pag in paginas for u in pag}
    _, uns, rel = pca.coletar_orgao(fonte_pca(paginas, itens), ORG_MA, 2026)
    assert len(uns) == 40
    assert rel.completo and rel.itens_lidos == 40


def test_pca_404_cnpj_invalido_na_primeira_pagina_e_erro():
    def fn(url, params):
        if url.endswith("/consolidado"):
            return Resp(200, {"razaoSocial": "X", "valorTotal": 1, "quantidade": 3})
        return CNPJ_INVALIDO
    itens, _, rel = pca.coletar_orgao(Sessao(fn), ORG_MA, 2026)
    assert itens == [] and rel.existe and not rel.completo and rel.detalhe


def test_pca_sem_plano_no_ano_e_resposta_completa_nao_erro():
    itens, _, rel = pca.coletar_orgao(Sessao(lambda u, p: SEM_PLANO), ORG_MA, 2027)
    assert itens == [] and not rel.existe and rel.completo


def test_pca_unidade_com_menos_itens_que_o_declarado_fica_incompleta():
    paginas = [[un(1, 3), un(2, 1)]]
    itens = {1: [it(1, "A"), it(2, "B")], 2: [it(1, "C")]}
    _, uns, rel = pca.coletar_orgao(fonte_pca(paginas, itens), ORG_MA, 2026)
    assert not rel.completo
    assert [u.completa for u in uns] == [False, True]


def test_pca_medicamento_pelo_grupo_65_decide_pela_descricao():
    i = lambda d: pca.item_de(it(1, d, cod="65", nome="EQUIPAMENTOS E ARTIGOS DE USO MEDICO"), ORG_MA, "X", 2026, 1)
    assert pca.eh_medicamento_pca(i("(3397823) - ELTROMBOPAGUE OLAMINA - CONCENTRACAO/DOSAGEM 50 MG"))
    assert not pca.eh_medicamento_pca(i("SERINGA DESCARTAVEL 10 ML"))
    j = pca.item_de(it(1, "Furoato de fluticasona", cod="2174", nome="OUTROS MEDICAMENTOS PARA DOENCAS"), ORG_MA, "X", 2026, 1)
    assert pca.eh_medicamento_pca(j)
    k = pca.item_de(it(1, "LOCAÇÃO de monitor", cod="33913900", nome="SERVICOS"), ORG_MA, "X", 2026, 1)
    assert not pca.eh_medicamento_pca(k)


def test_pca_classificacao_real_do_maranhao():
    """MA 2026: remédio em classes sem 'medicamento' no nome e pinça na 65xx."""
    i = lambda d, c, n: pca.item_de(it(1, d, cod=c, nome=n), ORG_MA, "X", 2026, 1)
    assert pca.eh_medicamento_pca(i("Eltrombopag olamina - Dosagem: 50 mg; Apresentação: cápsula, comprimido ou drágea.",
                                     "2194", "OUTROS PRODUTOS TERAPEUTICOS"))
    assert pca.eh_medicamento_pca(i("Insulina lispro - Concentração: 100 UI/ml; Apresentação: solução injetável",
                                     "2106", "MEDICAMENTOS UTILIZADOS NO DIABETES"))
    assert not pca.eh_medicamento_pca(i("PINCA HOSPITALAR - TIPO: KOCHER CURVA; MATERIAL: ACO INOXIDAVEL",
                                         "6515", "EQUIPAMENTOS, APARELHOS E INSTRUMENTOS"))
    assert pca.eh_medicamento_pca(i("ADALIMUMABE 40 MG", "6505", "DROGAS E MEDICAMENTOS"))


def test_pca_erro_de_digitacao_fica_fora_das_somas(db):
    ferro = it(2, "Sacarato de hidróxido de ferro III - Dosagem: 20 mg/mL", 6_146_560_000.0, qtd=78400)
    ferro["valorUnitario"] = 78400
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG", 1000.0), ferro])
    p = consultas.plano(db, {"ano": 2026, "so_carteira": "0"})
    assert p["resumo"]["valor"] == 1000.0
    assert any("erro de digitação" in a and "78.400" in a for a in p["avisos"])


def _grava_pca(db, itens_seq1, completo=True, agora="2026-10-27T10:00:00", org=ORG_MA,
               nome_unidade=None):
    qtd = len(itens_seq1) + (0 if completo else 1)
    sess = fonte_pca([[un(1, qtd, nome_unidade)]], {1: itens_seq1})
    itens, uns, rel = pca.coletar_orgao(sess, org, 2026)
    return repositorio.gravar_pca(db, itens, uns, rel, repositorio.carregar_catalogo(db), agora=agora)


def _produto(db, molecula):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO produtos_prioritarios (nome, marca, molecula, laboratorio) "
                     "VALUES (?,?,?,?)", (molecula, molecula, molecula, "X"))
    conn.close()


def test_pca_ce_nome_do_item_vira_descricao_e_nao_classe(db):
    """6ª pré-conferência: no CE `classificacaoSuperiorNome` é o NOME do item,
    não a classe; ele vira descrição e a classe fica vazia. Sem isso, o
    anestésico odontológico (LIDOCAÍNA em tubete) cairia em não-medicamento."""
    _produto(db, "RITUXIMABE")
    _produto(db, "LIDOCAINA")
    nome_ri = "RITUXIMABE, 10MG/ML, SOLUCAO PARA DILUICAO PARA INFUSAO, FRASCO 50ML"
    r = _grava_pca(db, [it(1, None, cod="6505", nome=nome_ri)], org=ORG_CE, nome_unidade="SESA")
    assert r["medicamentos"] == 1 and r["com_molecula"] == 1
    conn = db.get_connection()
    row = conn.execute("SELECT descricao, classificacao_nome, grupo, moleculas, motivo "
                       "FROM dp_pca_itens").fetchone()
    conn.close()
    assert row[0] == nome_ri and row[1] == ""
    assert row[2] == "medicamento" and "RITUXIMABE" in row[3]
    assert row[4].startswith("descricao_de_classificacao_superior")
    item = pca.item_de(it(1, None, cod="6505", nome=nome_ri), ORG_CE,
                       "Estado do Ceará", 2026, 1)
    assert item.descricao_origem == "descricao_de_classificacao_superior"
    assert pca.eh_medicamento_pca(item, ["RITUXIMABE"])

    nome_li = ("LIDOCAINA, CLORIDRATO, 2%, ASSOCIADA COM EPINEFRINA, SOLUCAO INJETAVEL, "
               "USO ODONTOLOGICO, TUBETE 1,8ML")
    r2 = _grava_pca(db, [it(1, None, cod="6505", nome=nome_li)],
                    org=ORG_CE, nome_unidade="SESA")
    assert r2["medicamentos"] == 1 and r2["com_molecula"] == 1
    conn = db.get_connection()
    row = conn.execute("SELECT grupo, moleculas FROM dp_pca_itens").fetchone()
    conn.close()
    assert row[0] == "medicamento" and "LIDOCAINA" in row[1]


def test_pca_valor_zero_usa_contagem_de_moleculas(db):
    """CE 2026: valor 0 da fonte não é 'linha agregada' quando há molécula."""
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG", 0.0, qtd=10)])
    p = consultas.plano(db, {"ano": 2026, "uf": "MA"})
    lp = p["planos"][0]
    assert lp["detalhado"] is True
    assert lp["valor_medicamento_nao_informado"] is True
    assert lp["itens_sem_valor"] == 1 and lp["itens_com_molecula"] == 1
    assert not any("linha agregada" in a for a in p["avisos"])


def test_pca_reclassificar_preserva_origem_da_descricao(db):
    _produto(db, "RITUXIMABE")
    nome = "RITUXIMABE, 10MG/ML, SOLUCAO PARA DILUICAO PARA INFUSAO, FRASCO 50ML"
    _grava_pca(db, [it(1, None, cod="6505", nome=nome)], org=ORG_CE, nome_unidade="SESA")
    repositorio.reclassificar_pca(db, repositorio.carregar_catalogo(db))
    conn = db.get_connection()
    row = conn.execute(
        "SELECT descricao, classificacao_nome, grupo, moleculas, motivo FROM dp_pca_itens").fetchone()
    conn.close()
    assert row[0] == nome and row[1] == ""
    assert row[2] == "medicamento" and "RITUXIMABE" in row[3]
    assert row[4].startswith("descricao_de_classificacao_superior")


def test_pca_ce_aviso_1000_so_nas_unidades_lidas(db):
    """O aviso de corte vale para SESA (lida), não para ESCOLA (fora do
    filtro so_saude, nem lida)."""
    paginas = [[un(1, 1000, "SESA"), un(2, 1000, "ESCOLA")]]
    itens = {1: [it(n, "OMALIZUMABE 150 MG") for n in range(1, 1001)],
             2: [it(n, "OMALIZUMABE 150 MG") for n in range(1, 1001)]}
    itens_l, uns, rel = pca.coletar_orgao(fonte_pca(paginas, itens), ORG_CE, 2026)
    assert [u.nome for u in uns] == ["SESA"]
    assert [u.possivel_corte for u in uns] == [True]
    assert len(rel.avisos) == 1 and "SESA" in rel.avisos[0]
    assert not any("ESCOLA" in a for a in rel.avisos)
    assert not rel.completo
    r = repositorio.gravar_pca(db, itens_l, uns, rel, repositorio.carregar_catalogo(db))
    assert r["possivel_corte"] is True and r["completo"] is False
    p = consultas.plano(db, {"ano": 2026, "uf": "CE"})
    assert p["planos"][0]["possivel_corte"] is True
    assert any("possível corte" in a for a in p["avisos"])


def test_pca_ce_sem_1000_nao_avisa(db):
    paginas = [[un(1, 999, "SESA")]]
    itens = {1: [it(n, "OMALIZUMABE 150 MG") for n in range(1, 1000)]}
    _, _, rel = pca.coletar_orgao(fonte_pca(paginas, itens), ORG_CE, 2027)
    assert not rel.avisos and rel.completo


def test_pca_unidades_banco_antigo_abre_sem_coluna_codigo_unidade(db_vazio):
    """`codigo_unidade` é campo de `UnidadePca` (memória), NÃO coluna nova de
    `dp_pca_unidades`. Um banco antigo abre e `garantir_tabelas` é idempotente."""
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("""CREATE TABLE dp_pca_unidades (
            cnpj TEXT NOT NULL, ano INTEGER NOT NULL, sequencial INTEGER NOT NULL,
            nome TEXT, quantidade_fonte INTEGER, valor_fonte REAL, itens_lidos INTEGER,
            lido_em TEXT, ultima_completa TEXT, PRIMARY KEY(cnpj, ano, sequencial))""")
    conn.close()
    repositorio.garantir_tabelas(db_vazio)
    repositorio.garantir_tabelas(db_vazio)
    conn = db_vazio.get_connection()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(dp_pca_unidades)")]
    conn.close()
    assert "codigo_unidade" not in cols
    assert {"cnpj", "ano", "sequencial", "nome", "quantidade_fonte", "valor_fonte",
            "itens_lidos", "lido_em", "ultima_completa"} <= set(cols)


def test_pca_ce_filtro_inclui_hosp_e_penitenciaria():
    for nome in ("HOSP.GERAL POLICIA MILITAR", "SECRETARIA DA ADMINISTRACAO PENITENCIARIA", "SESA"):
        assert pca.UNIDADE_SAUDE.search(pca.norm(nome))
    assert not pca.UNIDADE_SAUDE.search(pca.norm("ESCOLA ESTADUAL"))


def test_pca_guarda_so_medicamento_e_casa_molecula(db):
    r = _grava_pca(db, [it(1, "Omalizumabe - Dosagem: 150 mg; solução injetável", 2_060_520.0),
                        it(2, "LOCAÇÃO de monitor", 500.0, cod="33913900", nome="SERVICOS")])
    assert r["medicamentos"] == 1 and r["com_molecula"] == 1
    p = consultas.plano(db, {"ano": 2026, "uf": "MA"})
    assert p["moleculas"][0]["molecula"] == "OMALIZUMABE"
    assert p["moleculas"][0]["planejado"] == 2_060_520.0


def test_pca_item_que_saiu_numa_releitura_completa_deixa_de_valer_mas_fica(db):
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG"), it(2, "KEYTRUDA 100 MG")], agora="2026-10-20T10:00:00")
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG")], agora="2026-10-27T10:00:00")
    mols = {m["molecula"] for m in consultas.plano(db, {"ano": 2026})["moleculas"]}
    assert mols == {"OMALIZUMABE"}
    conn = db.get_connection()
    assert conn.execute("SELECT COUNT(*) FROM dp_pca_itens").fetchone()[0] == 2
    conn.close()


def test_pca_releitura_incompleta_nao_tira_nada_do_plano(db):
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG"), it(2, "KEYTRUDA 100 MG")], agora="2026-10-20T10:00:00")
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG")], completo=False, agora="2026-10-27T10:00:00")
    p = consultas.plano(db, {"ano": 2026})
    assert {m["molecula"] for m in p["moleculas"]} == {"OMALIZUMABE", "PEMBROLIZUMABE"}
    assert any("incompleta" in a for a in p["avisos"])


def test_pca_proximos_90_dias_e_plano_agregado_avisado(db):
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG", 100.0, data="2026-11-15"),
                    it(2, "OMALIZUMABE 150 MG FRASCO", 50.0, data="2027-06-30")])
    pb_org = {"cnpj": "08778268000160", "uf": "PB", "sigla": "SES-PB"}
    _grava_pca(db, [it(1, "MATERIAL FARMACOLOGICO", 756_604_000.0, data="2027-06-30", cod="33903009", nome="MATERIAL FARMACOLOGICO")], org=pb_org)
    from datetime import timedelta
    p = consultas.plano(db, {"ano": 2026, "so_carteira": "0"})
    hoje, lim = date.today().isoformat(), (date.today() + timedelta(days=90)).isoformat()
    esperado = sum(v for v, d in ((100.0, "2026-11-15"), (50.0, "2027-06-30")) if hoje <= d <= lim)
    assert p["resumo"]["proximos_90"] == esperado
    pl = {x["sigla"]: x for x in p["planos"]}
    assert pl["SES-MA"]["detalhado"] is False      # 2 itens < 20: tratado como agregado
    assert any("SES-PB" in a and "agregada" in a for a in p["avisos"])


def test_pca_cruza_com_o_ja_comprado_no_mesmo_estado(db):
    pb_org = {"cnpj": "08778268000160", "uf": "PB", "sigla": "SES-PB"}
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG", 1000.0)], org=pb_org)
    _carga_pb(db, [ne("9", "2026-09-02", "4307650002502", "ONCO PROD", 400, "AQUISICAO DE XOLAIR 150 MG")])
    m = consultas.plano(db, {"ano": 2026, "uf": "PB"})["moleculas"][0]
    assert m["comprado"] == 400 and m["comprado_oncoprod"] == 400
    _grava_pca(db, [it(1, "OMALIZUMABE 150 MG", 1000.0)])          # MA não tem base de compras
    m2 = consultas.plano(db, {"ano": 2026, "uf": "MA"})["moleculas"][0]
    assert m2["comprado"] is None


class _B:
    def __init__(self, db):
        self.db = db


def _fonte_pb_fake(monkeypatch, completo=lambda a, m: True):
    pedidos = []

    def fake_mes(sessao, ano, mes):
        pedidos.append(f"{ano}-{mes:02d}")
        return [], [], [comum.RelatorioMes("PB", f"{ano}-{mes:02d}", "pb_empenhos", completo=completo(ano, mes))]
    monkeypatch.setitem(coleta.FONTES, "PB", fake_mes)
    monkeypatch.setattr(coleta, "nova_sessao", lambda: None)
    monkeypatch.setenv("DADOS_PUBLICOS_UFS", "PB")
    return pedidos


def test_automatico_busca_estado_com_leitor_mesmo_nunca_pedido(db, monkeypatch):
    """Decisão do Luiz (18/11/2026), substitui a de busca só por demanda: a
    coleta é nacional — estado com leitor entra sozinho, em fatias."""
    pedidos = _fonte_pb_fake(monkeypatch)
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: {})
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 27)) is False     # 1ª fatia
    assert pedidos[0] == "2025-01" and len(pedidos) == coleta.meses_por_rodada()


def test_primeira_busca_por_demanda_vai_desde_jan_2025(db, monkeypatch):
    pedidos = _fonte_pb_fake(monkeypatch)
    r = coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 27))
    assert pedidos[0] == "2025-01" and pedidos[-1] == "2026-10"
    assert r["incompletos"] == []
    assert coleta.ultima_atualizacao(db, "PB") == date(2026, 10, 27)


def test_atualizar_busca_so_o_que_falta_mais_a_releitura(db, monkeypatch):
    pedidos = _fonte_pb_fake(monkeypatch)
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 3, 10))
    pedidos.clear()
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 27))      # ficou 7 meses parado
    assert pedidos[0] == "2026-02" and pedidos[-1] == "2026-10"     # do mês anterior à última até hoje
    pedidos.clear()
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 28))      # no dia seguinte: só a releitura
    assert pedidos == ["2026-07", "2026-08", "2026-09", "2026-10"]


def test_automatico_atualiza_so_o_que_venceu(db, monkeypatch):
    pedidos = _fonte_pb_fake(monkeypatch)
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: {})
    db.set_meta(coleta.META_PCA, "2026-10-20")
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 20))
    pedidos.clear()
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 26)) is None    # 6 dias: ainda em dia
    assert pedidos == []
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 27)) is True    # 7 dias: atualiza
    assert pedidos and coleta.ultima_atualizacao(db, "PB") == date(2026, 10, 27)
    pedidos.clear()
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 27)) is None    # já está em dia
    assert pedidos == []


def test_automatico_desligado_com_zero_dias(db, monkeypatch):
    pedidos = _fonte_pb_fake(monkeypatch)
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 1, 5))
    pedidos.clear()
    monkeypatch.setenv("DADOS_PUBLICOS_AUTO_DIAS", "0")
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 27)) is None
    assert pedidos == []


def test_atualizacao_incompleta_nao_marca_a_data_e_o_automatico_tenta_de_novo(db, monkeypatch):
    falha = {"mes": "2026-10"}
    pedidos = _fonte_pb_fake(monkeypatch, completo=lambda a, m: f"{a}-{m:02d}" != falha["mes"])
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: {})
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 9, 1))
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 27)) is False
    assert coleta.ultima_atualizacao(db, "PB") == date(2026, 9, 1)
    falha["mes"] = ""
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 27)) is True


def test_plano_automatico_quando_vencido_mesmo_sem_uso(db, monkeypatch):
    """18/11/2026: o plano de compras também é nacional — não espera alguém usar."""
    _fonte_pb_fake(monkeypatch)
    db.set_meta(coleta.META_UF.format(uf="PB"), "2026-10-27")
    chamadas = []
    monkeypatch.setattr(coleta, "coletar_pca", lambda db_, anos=None, sessao=None, catalogo=None: chamadas.append(anos) or {})
    db.set_meta(coleta.META_PCA, "2026-10-25")
    assert coleta.rotina_automatica(_B(db), date(2026, 10, 27)) is None and chamadas == []
    assert coleta.rotina_automatica(_B(db), date(2026, 11, 1)) is True
    assert chamadas == [[2026, 2027]]


def test_situacao_para_a_tela(db, monkeypatch):
    _fonte_pb_fake(monkeypatch)
    coleta.atualizar_estado(db, "PB", desde="2026-08", ate="2026-09", hoje=date(2026, 10, 1))
    s = coleta.situacao(db, hoje=date(2026, 10, 27))
    pb_ = next(e for e in s["estados"] if e["uf"] == "PB")
    assert pb_["em_uso"] and pb_["desatualizado"] and pb_["meses"] == 2 and pb_["de"] == "2026-08"
    assert s["auto_dias"] == 7 and s["plano"]["em_uso"] is False


def test_pca_servico_que_cita_molecula_nao_e_remedio(db):
    """SES-PB 2026: 'REALIZAÇÃO do procedimento de hormonioterapia…' e
    'PAINEL … estrutura externa' (EXTERNA vinha da vacina meningocócica B)."""
    i = lambda d, cat="Material": pca.item_de({**it(1, d), "categoriaItemPcaNome": cat}, ORG_MA, "X", 2026, 1)
    assert not pca.eh_medicamento_pca(i("REALIZAÇÃO do procedimento de hormonioterapia com triptorrelina"), ["TRIPTORRELINA"])
    # A categoria "Serviço" do órgão não vence o sinal de remédio (dose 11,25 mg).
    assert pca.eh_medicamento_pca(i("TRIPTORRELINA 11,25 MG", cat="Serviço"), ["TRIPTORRELINA"])
    assert pca.eh_medicamento_pca(i("Triptorrelina - Dosagem: 11,25 mg"), ["TRIPTORRELINA"])
    # NEISSERIA virou genérico na 2ª pré-conferência (28/10/2026): sozinha é
    # palavra de vacina/teste, não molécula; o termo útil é MENINGITIDIS.
    assert comum.termos_da_molecula("VESICULAS DE MEMBRANA EXTERNA (OMV) DE NEISSERIA MENINGITIDIS") == ["MENINGITIDIS"]


def test_pca_plano_com_uma_linha_dominante_e_agregado(db):
    pb_org = {"cnpj": "08778268000160", "uf": "PB", "sigla": "SES-PB"}
    linhas = [it(1, "MATERIAL FARMACOLOGICO", 757_000_000.0, cod="33903009", nome="MATERIAL FARMACOLOGICO")]
    linhas += [it(k, f"DIPIRONA {k} MG COMPRIMIDO", 1000.0) for k in range(2, 30)]
    _grava_pca(db, linhas, org=pb_org)
    pl = {x["sigla"]: x for x in consultas.plano(db, {"ano": 2026})["planos"]}
    assert pl["SES-PB"]["detalhado"] is False



# ── Maranhão (API consulta-despesas) ────────────────────────────────────

def ma_linha(num, orig, cred, nome, emp, desc, el=32, num_ob=None, ob=None, data="2026-08-10", dt_ob=None):
    """Formato real de /api/consulta-despesas (27/10/2026): valores como texto,
    valor_ob/num_ob nulos quando não pago."""
    return {"ano": 2026, "data": data, "credor": cred, "codigo": 210901, "unidade_gestora": "FES/Unidade Central",
            "num_doc": num, "data_emissao": data, "num_empenho_original": orig, "valor_emp": emp,
            "valor_nl": emp, "valor_op": emp, "credor_nome": nome + "     ", "codigo_funcao": "10",
            "descricao": desc, "num_processo": "2026.110222.1 ", "dt_ob": dt_ob, "num_ob": num_ob,
            "valor_ob": ob, "codigo_el": el, "nome_el": "Distribuição Gratuita"}


def test_ma_empenho_com_dois_pagamentos_conta_uma_vez():
    linhas = [
        ma_linha("2026NE010173", "2026NE010173", "09944371000368", "SULMEDIC COMERCIO DE MEDICAMENTOS", "477588",
                 "Aquisição emergencial dos medicamentos do Programa SES", num_ob="2026PP1", ob="200000", dt_ob="2026-08-20"),
        ma_linha("2026NE010173", "2026NE010173", "09944371000368", "SULMEDIC COMERCIO DE MEDICAMENTOS", "477588",
                 "Aquisição emergencial dos medicamentos do Programa SES", num_ob="2026PP2", ob="277588", dt_ob="2026-09-02"),
    ]
    c, p = ma.converter(linhas, "FES-MA", "210901")
    assert len(c) == 1 and c[0].valor == 477588 and c[0].fornecedor_cnpj == "09944371000368"
    assert sorted(x.valor for x in p) == [200000, 277588]
    assert all(x.num_empenho == "2026NE010173" for x in p)


def test_ma_cpf_completado_com_zeros_nao_vira_cnpj_e_elemento_fora_e_ignorado():
    linhas = [ma_linha("2026NE012164", "2026NE012164", "00001673383238", "ADRIANA RIBEIRO DO NASCIMENTO", "4840",
                       "SEQUESTRO JUDICIAL", el=91),
              ma_linha("2026NE011228", "2026NE000488", "18519709000163", "EMPRESA MARANHENSE", "0", "PISO", el=39),
              ma_linha("2026NE011229", "2026NE000489", "18519709000163", "EMPRESA MARANHENSE", "0", "REFORÇO", el=32)]
    c, _ = ma.converter(linhas, "FES-MA", "210901")
    assert len(c) == 1 and c[0].fornecedor_cnpj == ""          # pessoa física; nota de valor 0 fica fora


def test_ma_mes_com_falha_fica_incompleto():
    def fn(url, params):
        return Resp(500, {"x": 1}) if params["codigo_ug"] == "210901" else Resp(200, [])
    _, _, rels = ma.coletar_mes(Sessao(fn), 2026, 9)
    assert rels[0].completo is False


# ── Espírito Santo (CKAN DataStore) ─────────────────────────────────────

def es_linha(doc, orig, data, cnpj, nome, emp="0,0000", pago="0,0000", hist="", ug="440910", el="30"):
    return {"Data": f"{data} 00:00:00", "ValorEmpenho": emp, "ValorPago": pago, "CpfCnpjNis": cnpj,
            "Favorecido": nome, "HistoricoDocumento": hist, "Documento": doc, "DocumentoEmpenho": orig,
            "Processo": None, "CodigoUnidadeGestora": ug, "UnidadeGestora": "HOSPITAL INFANTIL", "CodigoElementoDespesa": el}


ES_LINHAS = [
    es_linha("2026NE00944", "2026NE00944", "07/05/2026", "23864942000113", "UNIQUE DISTRIBUIDORA DE MEDICAMENTOS",
             emp="4.680,0000", hist="NE PROCESSO MEDICAMENTOS - OMALIZUMABE 150 MG"),
    es_linha("2026NE01342", "2026NE00944", "14/05/2026", "23864942000113", "UNIQUE DISTRIBUIDORA DE MEDICAMENTOS",
             emp="-680,0000", hist="ANULAÇÃO PARCIAL"),
    es_linha("2026OB01105", "2026NE00944", "05/06/2026", "23864942000113", "UNIQUE DISTRIBUIDORA DE MEDICAMENTOS",
             pago="4.000,0000"),
    es_linha("2026NL00001", "2026NE00944", "20/05/2026", "23864942000113", "UNIQUE", hist="LIQUIDAÇÃO"),
    es_linha("2026NE00350", "2026NE00350", "30/04/2026", "###.394.877-##", "PESSOA", emp="688,5000"),
]


def test_es_converte_documentos_do_mes():
    c, p = es.converter(ES_LINHAS, "2026-05")
    assert [(x.tipo, x.valor) for x in c] == [("empenho", 4680.0), ("anulacao", 680.0)]
    assert c[1].num_empenho == "2026NE00944" and c[0].data == "2026-05-07"
    assert p == []                                   # o pagamento é de junho
    _, p6 = es.converter(ES_LINHAS, "2026-06")
    assert [x.valor for x in p6] == [4000.0]
    c4, _ = es.converter(ES_LINHAS, "2026-04")
    assert c4[0].fornecedor_cnpj == ""               # CPF mascarado


def _sessao_es(total=None, falha=False):
    chamadas = []

    def fn(url, params):
        chamadas.append(url)
        if url.endswith("package_show"):
            return Resp(200, {"success": True, "result": {"resources": [
                {"name": "Despesas-2026.csv", "id": "rid26", "datastore_active": True}]}})
        if falha:
            return Resp(504, None, "<html>")
        off = int(params["offset"])
        assert json.loads(params["filters"])["CodigoFuncao"] == "10"
        lote = ES_LINHAS[off:off + 2]
        return Resp(200, {"success": True, "result": {"records": lote, "total": total or len(ES_LINHAS)}})
    s = Sessao(fn)
    s.chamadas_url = chamadas
    return s


def test_es_baixa_o_ano_uma_vez_por_sessao(monkeypatch):
    monkeypatch.setattr(es, "POR_PAGINA", 2)
    s = _sessao_es()
    c5, _, r5 = es.coletar_mes(s, 2026, 5)
    c6, p6, r6 = es.coletar_mes(s, 2026, 6)
    assert len(c5) == 2 and len(p6) == 1 and r5[0].completo and r6[0].completo
    assert sum(1 for u in s.chamadas_url if u.endswith("datastore_search")) == 3   # 5 linhas, páginas de 2


def test_es_total_que_nao_bate_ou_falha_deixa_o_mes_incompleto(monkeypatch):
    monkeypatch.setattr(es, "POR_PAGINA", 2)
    _, _, r = es.coletar_mes(_sessao_es(total=9), 2026, 5)
    assert r[0].completo is False
    _, _, r = es.coletar_mes(_sessao_es(falha=True), 2026, 5)
    assert r[0].completo is False and r[0].detalhe


def test_es_anulacao_herda_a_molecula_e_desconta(db, monkeypatch):
    monkeypatch.setattr(es, "POR_PAGINA", 10)
    cat = repositorio.carregar_catalogo(db)
    c, p, r = es.coletar_mes(_sessao_es(), 2026, 5)
    repositorio.gravar(db, c, p, r, cat)
    c6, p6, r6 = es.coletar_mes(_sessao_es(), 2026, 6)
    repositorio.gravar(db, c6, p6, r6, cat)
    painel = consultas.painel(db, {"uf": "ES"})
    m = {x["molecula"]: x for x in painel["moleculas"]}
    assert m["OMALIZUMABE"]["total"] == 4000.0                    # 4.680 - 680
    assert painel["resumo"][0]["pago"] == 4000.0



# ── estados com arquivo anual (SC, PE, MG), RJ, PI e GO ────────────────

class RespBytes(Resp):
    def __init__(self, conteudo: bytes, status=200):
        super().__init__(status, None, "")
        self.content = conteudo


def _ckan(recursos, arquivos):
    """CKAN falso: package_show devolve `recursos`; a URL devolve o arquivo."""
    def fn(url, params):
        if url.endswith("package_show"):
            return Resp(200, {"success": True, "result": {"resources": recursos}})
        return RespBytes(arquivos[url]) if url in arquivos else Resp(404, {"x": 1})
    return Sessao(fn)


SC_CSV = ("CDTIPOEMPENHO;NMTIPOEMPENHO;UGEMPENHO;NUNOTAEMPENHO;DTLANCAMENTO;DEHISTORICOEMPENHO;NUNOTAEMPENHOORIGINAL;"
          "NUIDENTIFICACAO;NMCREDOR;CDORGAO;NMORGAO;CDUNIDADEGESTORA;NMUNIDADEGESTORA;CDSUBELEMENTO;NMSUBELEMENTO;VLEMPENHO\r\n"
          "1;Emissão;480091|2026NE013972;2026NE013972;2026-05-14 00:00:00.0;'SES 00117341/2026 AF Nº: 14408/2026 PARA GEJUD\r\n"
          "REFERENTE AQUISIÇÃO OMALIZUMABE 150 mg';;04307650001298;ONCO PROD DISTRIBUIDORA;48000;Secretaria de Estado da Saúde;"
          "480091;FES;33903009;Material Farmacológico;471666\r\n"
          "3;Anulação;480091|2026NE014000;2026NE014000;2026-05-20 00:00:00.0;'ANULAÇÃO PARCIAL';2026NE013972;04307650001298;"
          "ONCO PROD DISTRIBUIDORA;48000;Secretaria de Estado da Saúde;480091;FES;33903009;Material Farmacológico;-1666\r\n"
          "1;Emissão;450001|2026NE002819;2026NE002819;2026-02-27 00:00:00.0;'ALIMENTOS';;20603864000105;AAAB;45000;Educação;"
          "450001;SED;33903007;Gêneros;9638.8\r\n")


def test_sc_le_aspas_simples_com_quebra_de_linha_e_desconta_anulacao(db):
    s = _ckan([{"name": "empenhos-2026.csv", "url": "u/sc26"}], {"u/sc26": SC_CSV.encode("utf-8")})
    c, _, r = sc.coletar_mes(s, 2026, 5)
    assert r[0].completo and [(x.tipo, x.valor) for x in c] == [("empenho", 471666.0), ("anulacao", 1666.0)]
    assert "OMALIZUMABE" in c[0].descricao and c[1].num_empenho == "2026NE013972"
    repositorio.gravar(db, c, [], r, repositorio.carregar_catalogo(db))
    m = {x["molecula"]: x for x in consultas.painel(db, {"uf": "SC"})["moleculas"]}
    assert m["OMALIZUMABE"]["oncoprod"] == 470000.0


PE_CSV = ('"numero_empenho";"unidade_gestora";"credor";"cd_nm_funcao";"obs";"cd_nm_elemento";vlrempenhado;vlrliquidado;vlrtotalpago\r\n'
          '"2026NE000100";"FUNDO ESTADUAL DE SAÚDE";"04307650002693 - ONCO PROD DISTRIBUIDORA";"10 - SAÚDE";'
          '"AQUISIÇÃO DE MEDICAMENTO KEYTRUDA";"30 - MATERIAL DE CONSUMO"; 5000.0; 0.0; 3000.0\r\n'
          '"2024NE000001";"FUNDO ESTADUAL DE SAÚDE";"04307650002693 - ONCO PROD";"10 - SAÚDE";"RESTO";"30 - MATERIAL DE CONSUMO"; 0.0; 0.0; 900.0\r\n'
          '"2026NE000200";"SEC EDUCACAO";"12345678000199 - X";"12 - EDUCAÇÃO";"LIVROS";"30 - MATERIAL DE CONSUMO"; 10.0; 0.0; 0.0\r\n')


def test_pe_sem_data_grava_o_ano_uma_vez_no_mes_corrente(monkeypatch):
    from datetime import date as _d
    hoje = _d.today()
    recs = [{"name": f"Despesas_Detalhadas_{hoje.year}_20261027", "format": "CSV", "url": "u/pe"}]
    s = _ckan(recs, {"u/pe": PE_CSV.replace("2026NE", f"{hoje.year}NE").encode("utf-8")})
    c, _, r = pe.coletar_mes(s, hoje.year, hoje.month)
    assert len(c) == 1 and c[0].fornecedor_cnpj == "04307650002693" and c[0].valor_pago == 3000.0
    assert c[0].data == f"{hoje.year}-01-01"
    outro = 1 if hoje.month != 1 else 2
    c2, _, r2 = pe.coletar_mes(s, hoje.year, outro)
    assert c2 == [] and r2[0].completo                     # o ano entra uma vez só


MG_CSV = ("ano_de_exercicio;unidade_orcamentaria_sigla;unidade_orcamentaria_codigo;unidade_orcamentaria_nome;"
          "valor_despesa_empenhada;razao_social_credor;numero_processo_compra_siad;numero_empenho;"
          "licitacao_descricao_da_modalidade;item_despesa_descricao;item_despesa_codigo;elemento_despesa_codigo;"
          "data_registro_doc_empenho;cnpj_cpf_credor_formatado;valor_pago_financeiro\n"
          "2026;FES;4291;FUNDO ESTADUAL DE SAUDE;943945,56;ABBVIE FARMACEUTICA LTDA.;1321129 000485/2026;1711;"
          "REGISTRO DE PRECO;MEDICAMENTOS;12;30;2026-05-12;15.800.545/0004-00;932618,22\n"
          "2026;FES;4291;FUNDO ESTADUAL DE SAUDE;100,0;LIMPA LTDA;1;1712;PREGAO;ARTIGOS PARA LIMPEZA;17;30;2026-05-12;11.111.111/0001-11;0\n"
          "2026;AGE;1081;ADVOCACIA GERAL;2960,0;ACESSOTI;1;111;PREGAO;ASSINATURAS;11;39;2026-01-30;00.891.833/0001-90;0\n")


def test_mg_so_saude_e_medicamento_pela_descricao_do_item(db):
    s = _ckan([{"name": "Empenho 2026", "url": "u/mg"}], {"u/mg": MG_CSV.encode("utf-8")})
    c, _, r = mg.coletar_mes(s, 2026, 5)
    assert [x.fornecedor_nome for x in c] == ["ABBVIE FARMACEUTICA LTDA.", "LIMPA LTDA"]
    assert c[0].valor == 943945.56 and c[0].valor_pago == 932618.22
    repositorio.gravar(db, c, [], r, repositorio.carregar_catalogo(db))
    forn = consultas.painel(db, {"uf": "MG"})["fornecedores"]
    assert [f["nome"] for f in forn] == ["ABBVIE FARMACEUTICA LTDA."]   # limpeza não é remédio


def test_rj_sem_nome_e_sem_descricao_usa_os_outros_estados(db):
    # O fornecedor aparece vendendo remédio na PB, com nome.
    _carga_pb(db, [ne("1", "2026-09-01", "4307650002502", "ONCO PROD", 300, "AQUISICAO DE KEYTRUDA")])
    pagina = {"Empenhos": [
        {"Unidade": "FS - FUNDAÇÃO SAÚDE ERJ", "Ano": 2026, "Mes": 9, "NumeroEmpenho": 7, "TipoPessoa": "JURÍDICA",
         "CPFCNPJ": "04307650000140", "Funcao": "SAÚDE", "Empenho": 1000.0, "AnulacaoEmpenho": 100.0, "Pago": 500.0},
        {"Unidade": "FS - FUNDAÇÃO SAÚDE ERJ", "Ano": 2026, "Mes": 9, "NumeroEmpenho": 8, "TipoPessoa": "FÍSICA",
         "CPFCNPJ": "11*******80", "Funcao": "SAÚDE", "Empenho": 50.0, "AnulacaoEmpenho": 0, "Pago": 0},
        {"Unidade": "SEEDUC", "Ano": 2026, "Mes": 9, "NumeroEmpenho": 9, "TipoPessoa": "JURÍDICA",
         "CPFCNPJ": "04307650000140", "Funcao": "EDUCAÇÃO", "Empenho": 9.0, "AnulacaoEmpenho": 0, "Pago": 0}],
        "Count": 3}
    s = Sessao(lambda url, params: Resp(200, pagina))
    c, _, r = rj.coletar_mes(s, 2026, 9)
    assert len(c) == 2 and c[0].valor == 900.0 and c[1].fornecedor_cnpj == ""
    repositorio.gravar(db, c, [], r, repositorio.carregar_catalogo(db))
    repositorio.marcar_sem_descricao(db)
    p = consultas.painel(db, {"uf": "RJ"})
    assert p["resumo"][0]["oncoprod"] == 900.0
    assert p["fornecedores"][0]["nome"] == "ONCO PROD"            # nome vindo da PB


def test_pi_confere_o_total_declarado():
    def pagina(n, total, prox):
        return Resp(200, {"count": total, "next": "x" if prox else None, "results": [
            {"documento_codigo": f"2026NE{n}", "emissao_data": "2026-09-30", "credor_codigo": "04.307.650/0001-40",
             "credor_titulo": "ONCO PROD", "unidade_gestora_codigo": "170101", "unidade_gestora_titulo": "FUNDO DE SAUDE",
             "natureza_codigo": "339030", "orig_empenhado_saldo": "100.00", "temp_pago_saldo": "50.00"}]})
    ok = Sessao(lambda u, p: pagina(p["page"], 2, p["page"] == 1))
    c, _, r = pi.coletar_mes(ok, 2026, 9)
    assert r[0].completo and len(c) == 2 and c[0].descricao == "" and c[0].valor_pago == 50.0
    curto = Sessao(lambda u, p: pagina(p["page"], 5, False))
    _, _, r = pi.coletar_mes(curto, 2026, 9)
    assert r[0].completo is False


GO_CSV = ("SALDO_EMPENHADO;RAZAO_SOCIAL_CREDOR;DATA_EMPENHO;NUMR_ANO;NUM_MES;DOTACAO;NOME_ORGAO;CODG_ORGAO;CPF_CNPJ;"
          "NUMR_EMPENHO;NUMR_PROCESSO_EMPENHO;DESCRICAO_EMPENHO\n"
          '550839.24;"1pure assessoria ltda";2026-08-17;2026;8;215;"fundo estadual de saúde - fes";2850;09.325.999/0001-13;'
          '2026285021500047;202600005013866;"atender ação judicial. medicamento - ata - inexigibilidade"\n'
          '50000.00;"prefeitura";2026-08-24;2026;8;256;"gabinete da educação";2401;01.616.319/0001-09;1;2;"emenda"\n')


def test_go_mes_publicado_e_mes_ainda_nao_publicado():
    recs = [{"name": "Empenhos - Agosto/2026", "url": "u/go8"}]
    s = _ckan(recs, {"u/go8": GO_CSV.encode("utf-8")})
    c, _, r = go.coletar_mes(s, 2026, 8)
    assert r[0].completo and len(c) == 1 and c[0].fornecedor_cnpj == "09325999000113"
    _, _, r9 = go.coletar_mes(s, 2026, 9)
    assert r9[0].completo is False and "não publicado" in r9[0].detalhe[0]


def test_todos_os_estados_registrados_tem_nome_e_releitura():
    for uf in coleta.FONTES:
        assert uf in coleta.NOMES and uf in coleta.RELEITURA



def test_ba_le_o_zip_em_fluxo_so_saude_e_remedio():
    import io as _io
    import zipfile as _zf
    cab = ('"Nº do Empenho";"Objeto do PED";"Data do Empenho";"Valor do Empenho";"Função";"Unidade Orçamentária";'
           '"Unidade Gestora";"Elemento da Despesa";"Credor";"CPF/CNPJ Credor";"Nº do Processo SEI"\r\n')
    linhas = ('"1";"AQUISIÇÃO DE OMALIZUMABE 150 MG";"04/05/2026 00:00:00";"1.000,00";"Saúde";"FES";"HGE";'
              '"Material de Consumo";"ONCO PROD";"04.307.650/0001-40";"1"\r\n'
              '"2";"REFORMA";"05/05/2026 00:00:00";"9,00";"Saúde";"FES";"HGE";"Obras e Instalações";"X";"11.111.111/0001-11";"2"\r\n'
              '"3";"LIVROS";"05/05/2026 00:00:00";"9,00";"Educação";"SEC";"SEC";"Material de Consumo";"Y";"22.222.222/0001-22";"3"\r\n'
              '"4";"ANTIGO";"05/05/2019 00:00:00";"9,00";"Saúde";"FES";"HGE";"Material de Consumo";"Z";"33.333.333/0001-33";"4"\r\n')
    buf = _io.BytesIO()
    with _zf.ZipFile(buf, "w", _zf.ZIP_DEFLATED) as z:
        z.writestr("Empenhos.csv", (cab + linhas).encode("utf-8"))
    dados = buf.getvalue()

    class RespStream(Resp):
        def __init__(self):
            super().__init__(200, None, "")

        def iter_content(self, n):
            for i in range(0, len(dados), 7):
                yield dados[i:i + 7]

    def fn(url, params):
        if url.endswith("package_show"):
            return Resp(200, {"success": True, "result": {"resources": [{"format": "ZIP", "url": "u/ba"}]}})
        return RespStream()

    class S(Sessao):
        def get(self, url, params=None, timeout=None, stream=False):
            return super().get(url, params, timeout)
    s = S(fn)
    c, _, r = ba.coletar_mes(s, 2026, 5)
    assert r[0].completo and [(x.num_empenho, x.valor, x.elemento) for x in c] == [("1", 1000.0, 30)]
    c4, _, _ = ba.coletar_mes(s, 2026, 4)
    assert c4 == [] and sum(1 for u, _ in s.chamadas if u == "u/ba") == 1     # baixado uma vez



def test_pca_plano_unico_do_estado_le_so_as_unidades_de_saude():
    """CE publica um plano para o governo todo (590 unidades, 208 mil itens):
    só as unidades de saúde são lidas, e a coleta continua 'completa'."""
    paginas = [[{**un(1, 2), "nomeUnidade": "SECRETARIA DA SAUDE"}, {**un(2, 3), "nomeUnidade": "SECRETARIA DA EDUCACAO"}]]
    itens = {1: [it(1, "OMALIZUMABE 150 MG"), it(2, "KEYTRUDA 100 MG")], 2: [it(1, "LIVRO")] * 3}
    sess = fonte_pca(paginas, itens)
    org = {"cnpj": "07954480000179", "uf": "CE", "sigla": "Estado do Ceará", "so_saude": True}
    lidos, uns, rel = pca.coletar_orgao(sess, org, 2026)
    assert [u.sequencial for u in uns] == [1] and len(lidos) == 2 and rel.completo
    assert not any(u.endswith("/2/itens") for u, _ in sess.chamadas)


# ── 19/11/2026: mês "ainda não publicado" e buracos que a rotina não relia ──
# GO publica com ~2 meses de atraso: "mês ainda não publicado" virava falha e a
# rotina tentava de hora em hora o dia inteiro. E MA fev/2025 e mar/2026 (HTTP
# 500 em 28/10) saíram da janela de releitura e NUNCA mais foram buscados.

def _fonte_pb_com_detalhe(monkeypatch, falha: dict):
    """falha[ano_mes] = texto do erro (mês incompleto); ausente = completo."""
    pedidos = []

    def fake_mes(sessao, ano, mes):
        am = f"{ano}-{mes:02d}"
        pedidos.append(am)
        ok = am not in falha
        return [], [], [comum.RelatorioMes("PB", am, "pb_empenhos", completo=ok,
                                           detalhe=[] if ok else [falha[am]])]
    monkeypatch.setitem(coleta.FONTES, "PB", fake_mes)
    monkeypatch.setattr(coleta, "nova_sessao", lambda: None)
    monkeypatch.setenv("DADOS_PUBLICOS_UFS", "PB")
    return pedidos


def _completo(db, am):
    return next(c["completo"] for c in repositorio.coletas(db) if c["uf"] == "PB" and c["ano_mes"] == am)


def test_mes_ainda_nao_publicado_e_espera_nao_falha(db, monkeypatch):
    _fonte_pb_com_detalhe(monkeypatch, {"2026-10": "PB 2026-10: mês ainda não publicado"})
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: {})
    r = coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 27))
    assert r["incompletos"] == [] and r["aguardando"] == ["2026-10"]
    assert coleta.ultima_atualizacao(db, "PB") == date(2026, 10, 27)
    assert not _completo(db, "2026-10")                 # continua pendente: nada concluído por ausência


def test_buraco_fora_da_janela_e_relido(db, monkeypatch):
    falha = {"2025-02": "PB UG 1 02/2025: HTTP 500"}
    pedidos = _fonte_pb_com_detalhe(monkeypatch, falha)
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 3, 10))
    db.set_meta(coleta.META_UF.format(uf="PB"), "2026-03-10")      # o resto ficou completo e marcado
    falha.clear()
    pedidos.clear()
    r = coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 27))
    assert "2025-02" in pedidos and r["buracos"] == {"relidos": ["2025-02"], "pendentes": []}
    assert _completo(db, "2025-02")


def test_buraco_que_continua_falhando_nao_trava_a_marcacao(db, monkeypatch):
    falha = {"2025-02": "PB UG 1 02/2025: HTTP 500"}
    _fonte_pb_com_detalhe(monkeypatch, falha)
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 3, 10))
    db.set_meta(coleta.META_UF.format(uf="PB"), "2026-03-10")
    r = coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 27))
    assert r["incompletos"] == [] and r["buracos"]["pendentes"] == ["2025-02"]
    assert coleta.ultima_atualizacao(db, "PB") == date(2026, 10, 27)


def test_buraco_que_a_fonte_nao_publica_nao_e_relido(db, monkeypatch):
    falha = {"2025-02": "PB: não há CSV de despesas detalhadas de 2025"}
    pedidos = _fonte_pb_com_detalhe(monkeypatch, falha)
    coleta.atualizar_estado(db, "PB", hoje=date(2026, 3, 10))
    db.set_meta(coleta.META_UF.format(uf="PB"), "2026-03-10")
    pedidos.clear()
    r = coleta.atualizar_estado(db, "PB", hoje=date(2026, 10, 27))
    assert "2025-02" not in pedidos and r["buracos"] == {"relidos": [], "pendentes": []}


def test_mes_ainda_nao_publicado_nao_e_confundido_com_fonte_que_nao_publica():
    # 19/11/2026: "n[ãa]o publica" casava com "não publicaDO" — o buraco de GO
    # seria tratado como "a fonte nunca publica" e nunca mais relido.
    assert not coleta._FONTE_NAO_PUBLICA.search("GO 2026-09: mês ainda não publicado")
    assert coleta._FONTE_NAO_PUBLICA.search("PE: não há CSV de despesas detalhadas de 2025")
    assert coleta._FONTE_NAO_PUBLICA.search("a fonte não publica despesa detalhada")


def test_estado_ja_coletado_com_releitura_longa_nao_fica_preso_em_fatias(db, monkeypatch):
    """19/11/2026: CE (releitura de 12 meses) e MA (6) ficaram presos — a rotina
    fatiava de 6 em 6 meses, a fatia nunca chegava a hoje, a data não era marcada
    e a rodada seguinte recomeçava do MESMO mês. "Falhou" toda hora, para sempre."""
    pedidos = _fonte_pb_fake(monkeypatch)
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: {})
    db.set_meta(coleta.META_PCA, "2026-11-19")
    monkeypatch.setitem(coleta.RELEITURA, "PB", 12)
    coleta.coletar_periodo(db, ["PB"], "2025-01", "2026-11")          # tudo já coletado, sem data marcada
    pedidos.clear()
    assert coleta.rotina_automatica(_B(db), date(2026, 11, 19)) is True
    assert coleta.ultima_atualizacao(db, "PB") == date(2026, 11, 19)


@pytest.mark.parametrize("plano, esperado", [
    ({"SES-PE 2026": {"completo": False, "possivel_corte": True}}, True),     # teto de 1.000 do PNCP
    ({"SES-PE 2026": {"completo": False, "possivel_corte": False}}, False),   # falha de verdade
])
def test_corte_de_1000_no_plano_nao_e_falha_da_rotina(db, monkeypatch, plano, esperado):
    """19/11/2026: SES-PE, HEMOPE e Estado do Ceará publicam exatamente 1.000 itens
    (teto do PNCP). O aviso fica no plano, mas a rotina não pode "falhar" e tentar
    de hora em hora — repetir traz os mesmos 1.000."""
    _fonte_pb_fake(monkeypatch)
    db.set_meta(coleta.META_UF.format(uf="PB"), "2026-11-19")
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: plano)
    assert coleta.rotina_automatica(_B(db), date(2026, 11, 19)) is esperado


def test_situacao_separa_falha_de_espera_e_de_fonte_que_nao_publica(db, monkeypatch):
    """20/11/2026: a tela mostrava "PE · 12 incompletos" e "GO · 3 incompletos" como
    falha — PE 2025 a fonte não publica e GO ainda vai publicar. Só MA era buraco."""
    _fonte_pb_com_detalhe(monkeypatch, {"2026-08": "PB UG 1 08/2026: HTTP 500",
                                        "2026-09": "PB 2026-09: mês ainda não publicado",
                                        "2025-03": "PB: não há CSV de despesas detalhadas de 2025"})
    coleta.coletar_periodo(db, ["PB"], "2025-01", "2026-10")
    e = next(x for x in coleta.situacao(db, hoje=date(2026, 10, 27))["estados"] if x["uf"] == "PB")
    assert e["incompletos"] == ["2026-08"]
    assert e["aguardando"] == ["2026-09"]
    assert e["fonte_nao_publica"] == ["2025-03"]


def test_plano_lista_tambem_os_orgaos_sem_plano_e_os_nunca_lidos(db, monkeypatch):
    """23/11/2026: o quadro "Planos coletados" mostrava só quem TEM plano; quem
    não publicou sumia e o Luiz não tinha como saber se o sistema olhou. Agora
    o plano devolve `orgaos_sem_plano` com a situação de cada um. Falha de
    leitura (existe=0, completo=0) NÃO vira "sem plano" (silêncio da fonte)."""
    org_pb = {"cnpj": "08778268000160", "uf": "PB", "sigla": "SES-PB"}
    org_pi = {"cnpj": "06553564000146", "uf": "PI", "sigla": "SESAPI"}
    org_rn = {"cnpj": "08241754000145", "uf": "RN", "sigla": "SESAP-RN"}
    from services.dados_publicos import coleta
    monkeypatch.setattr(coleta, "orgaos_pca", lambda: [ORG_MA, org_pb, org_pi, org_rn])

    _grava_pca(db, [it(1, "PEMBROLIZUMABE 100MG")])  # MA: tem plano
    cat = repositorio.carregar_catalogo(db)
    sem = pca.RelatorioPca(cnpj=org_pb["cnpj"], uf="PB", ano=2026, existe=False, completo=True)
    repositorio.gravar_pca(db, [], [], sem, cat, agora="2026-11-19T10:00:00")
    falhou = pca.RelatorioPca(cnpj=org_rn["cnpj"], uf="RN", ano=2026, existe=False, completo=False,
                              detalhe=["timeout"])
    repositorio.gravar_pca(db, [], [], falhou, cat, agora="2026-11-19T10:00:00")

    p = consultas.plano(db, {"ano": 2026})
    assert [x["uf"] for x in p["planos"]] == ["MA"]
    sit = {x["sigla"]: x["situacao"] for x in p["orgaos_sem_plano"]}
    assert sit == {"SES-PB": "sem_plano", "SESAPI": "nunca_lido", "SESAP-RN": "leitura_incompleta"}
    assert [x["uf"] for x in p["orgaos_sem_plano"]] == ["PB", "PI", "RN"]
    assert next(x for x in p["orgaos_sem_plano"] if x["uf"] == "PB")["coletado_em"].startswith("2026-11-19")

    # o recorte por UF (região do consultor) vale também para a lista
    q = consultas.plano(db, {"ano": 2026, "uf": "PB"})
    assert [x["sigla"] for x in q["orgaos_sem_plano"]] == ["SES-PB"] and q["planos"] == []
