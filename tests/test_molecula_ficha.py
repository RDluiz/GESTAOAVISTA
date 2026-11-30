"""Ficha da molécula (services/molecula_ficha.py) — pedido do Luiz, 09/11/2026.

Trava as regras de negócio da consulta por molécula:
- marca ATUAL da UF/órgão = evento mais recente (contrato OU empenho), 3 anos;
  no mesmo dia o empenho vence o contrato;
- associação entra marcada; molécula irmã (TRASTUZUMABE ENTANSINA) não entra;
- concorrência só a partir de 2025 e sem compras de molécula irmã (ENHERTU);
- escopo por UF em todos os blocos com UF; catálogo é igual para todos;
- preço só compara apresentação identificada; R$ 0,01 não é preço;
- fonte ausente vira "indisponível", nunca zero.
Banco temporário (db_vazio); nada toca o dados.db.
"""
from datetime import date

import pytest

from services import molecula_ficha as F

HOJE = date(2026, 11, 9)
ONCO = "04307650"


def _contrato(conn, uf, orgao, contrato, desc, lab, pa, data, qtd=10, vu=200.0, fat=2, saldo=8, cnpj="11111111000111"):
    conn.execute(
        "INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, descricao, laboratorio, principio_ativo, "
        "data_contrato, vigencia, qtd_contratada, valor_unt, vl_total, faturado, saldo, item) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (contrato, cnpj, orgao, uf, desc, lab, pa, f"{data} 00:00:00", "2027-12-31 00:00:00", qtd, vu, qtd * vu,
         fat, saldo, "1"))


def _relatorio(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS cache_relatorio_final ("UF" TEXT, "ORGÃO" TEXT, "Nº CONTRATO" TEXT, '
                 '"PRODUTO" TEXT, "LABORATÓRIO" TEXT, "PRINC. ATIVO" TEXT, "EMPENHO" TEXT, "QTDE EMPENHO" TEXT, '
                 '"VALOR TOTAL" TEXT, "CAD EMPENHO" TEXT, "DATA PEDIDO" TEXT)')


def _empenho(conn, uf, orgao, contrato, prod, lab, pa, emp, qtd, valor, cad):
    conn.execute('INSERT INTO cache_relatorio_final VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                 (uf, orgao, contrato, prod, lab, pa, emp, str(qtd), valor, cad, ""))


@pytest.fixture
def db(db_vazio):
    from services.dados_publicos import licitacoes, repositorio
    repositorio.garantir_tabelas(db_vazio)
    licitacoes.garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    with conn:
        _relatorio(conn)
        conn.execute('CREATE TABLE IF NOT EXISTS cache_reservas ("PRODUTO" TEXT, "INDUSTRIA" TEXT)')
        # PB: contrato Avastin (2025) e depois empenho de Vegzelma (2026) -> atual VEGZELMA
        _contrato(conn, "PB", "SES PB", "10/2025", "AVASTIN 100 MG 4 ML SOLINJ", "ROCHE", "BEVACIZUMABE", "2025-01-10", vu=1500)
        _contrato(conn, "PB", "SES PB", "20/2026", "VEGZELMA 25MG ML SOL DIF FA X4ML", "CELLTRION", "BEVACIZUMABE", "2026-02-01")
        _empenho(conn, "PB", "SES PB", "20/2026", "VEGZELMA 25MG ML SOL DIF FA X4ML", "CELLTRION", "BEVACIZUMABE",
                 "2026NE1", 5, "R$ 1.000,00", "01/03/2026")
        # CE: contrato e empenho no MESMO dia, marcas diferentes -> empenho vence
        _contrato(conn, "CE", "SESA CE", "30/2026", "ZIRABEV 25MG ML SOL DIL FA X 4ML", "PFIZER", "BEVACIZUMABE", "2026-05-05")
        _empenho(conn, "CE", "SESA CE", "31/2026", "ABEVMY SOL INJ 1FA 25MG MLX4ML", "MYLAN", "BEVACIZUMABE",
                 "2026NE9", 2, "R$ 400,00", "05/05/2026")
        conn.execute('INSERT INTO cache_reservas VALUES (?,?)', ("ABEVMY SOL INJ 1FA 25MG MLX4ML", "BIOCON"))
        # PI: órgão MUNICIPAL (esfera pelo nome; não está em pncp_orgao_esfera)
        _contrato(conn, "PI", "FUNDO MUNICIPAL DE SAUDE DE TERESINA", "50/2026", "VEGZELMA 25MG ML SOL DIF FA 16ML",
                  "CELLTRION", "BEVACIZUMABE", "2026-04-01", cnpj="22222222000122")
        # RN: contrato de mais de 3 anos -> fora
        _contrato(conn, "RN", "SESAP RN", "1/2022", "AVASTIN 100 MG 4 ML SOLINJ", "ROCHE", "BEVACIZUMABE", "2022-03-01")
        # trastuzumabe: associação entra, irmã não
        _contrato(conn, "PB", "SES PB", "40/2026", "PHESGO 600MG 600MG SOL INJ", "ROCHE", "PERTUZUMABE;TRASTUZUMABE", "2026-01-01")
        _contrato(conn, "PB", "SES PB", "41/2026", "KADCYLA 100 MG PO LIOF", "ROCHE", "TRASTUZUMABE ENTANSINA", "2026-01-01")
        _contrato(conn, "PB", "SES PB", "42/2026", "HERZUMA 440MG PO LIOF", "CELLTRION", "TRASTUZUMABE", "2026-01-02")
        # catálogo (com a TROCA de colunas que a planilha real tem)
        cat = [("Ativo", "BEVACIZUMABE | bevacizumabe 25 mg/ml - 100 mg/4 ml - ABEVMY (BIOCON)", "ABEVMY", "BEVACIZUMABE",
                "BEVACIZUMABE", "BIOCON", "25 MG/ML SOL DIL INFUS IV CT FA VD TRANS X 4 ML"),
               ("Ativo", "VEGZELMA | Bevacizumabe 25 mg/ml - 100 mg/4 ml", "CELLTRION HEALTHCARE LTDA", "BEVACIZUMABE",
                "BEVACIZUMABE", "VEGZELMA", "25 MG/ML SOL DIL INFUS IV CT FA VD TRANS X 4 ML"),
               ("Inativo", "AVASTIN | Bevacizumabe 25 mg/ml - 100 mg/4 ml", "PRODUTOS ROCHE QUÍMICOS E FARMACÊUTICOS S.A.",
                "BEVACIZUMABE", "BEVACIZUMABE", "AVASTIN", "25 MG/ML SOL DIL INFUS IV CT FA VD TRANS X 4 ML"),
               ("Ativo", "ENHERTU | trastuzumabe deruxtecana 100 mg", "DAIICHI SANKYO", "TRASTUZUMABE DERUXTECANA",
                "TRASTUZUMABE DERUXTECANA", "ENHERTU", "100 MG PO LIOF")]
        for c in cat:
            conn.execute("INSERT INTO produtos_prioritarios (status, nome, laboratorio, principio_ativo, molecula, marca, "
                         "apresentacao) VALUES (?,?,?,?,?,?,?)", c)
        # concorrência (dp_licitacao_itens)
        lic = [
            ("PB", "pb1", "pb_compras", "SES PB", "2026-06-01", "BEVACIZUMABE 25 MG/ML", "SEMEAR", "99999999", "BEVACIZUMABE",
             "BIOCON/ABEVMY 100MG", 50, 210.0),
            ("CE", "ce1", "compras_gov", "SESA CE", "2026-07-01", "BEVACIZUMABE 25 MG/ML", "ONCOEXO", "88888888", "BEVACIZUMABE",
             "VEGZELMA/CELLTRION", 10, 0.01),
            ("PB", "pb0", "pb_compras", "SES PB", "2024-06-01", "BEVACIZUMABE 25 MG/ML", "ANTIGA", "77777777", "BEVACIZUMABE",
             "AVASTIN", 5, 999.0),
            ("PB", "pb2", "pb_compras", "SES PB", "2026-06-02", "BEVACIZUMABE 25 MG/ML X4ML", "ONCOPROD", ONCO, "BEVACIZUMABE",
             "VEGZELMA", 5, 230.0),
            ("PB", "tz1", "compras_gov", "SES PB", "2026-06-03", "TRASTUZUMABE 100MG", "DIST X", "66666666", "TRASTUZUMABE",
             "ENHERTU 100 MG / DAIICHI", 5, 9000.0),
            ("PB", "tz2", "compras_gov", "SES PB", "2026-06-04", "TRASTUZUMABE 440MG", "DIST Y", "55555555", "TRASTUZUMABE",
             "KANJINTI/AMGEN", 5, 1300.0),
        ]
        for (uf, ch, fonte, org, data, desc, forn, raiz, mk, marca, qtd, preco) in lic:
            conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, data, descricao, fornecedor_nome, "
                         "fornecedor_raiz, fornecedor_cnpj, molecula_chave, marca, quantidade, valor_unit_homologado) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (uf, ch, fonte, org, data, desc, forn, raiz, raiz + "000100", mk, marca, qtd, preco))
        conn.execute("INSERT INTO dp_pca_itens (cnpj, ano, sequencial, numero_item, uf, orgao, descricao, moleculas, "
                     "quantidade, valor_unitario, data_desejada, acao_judicial) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("1", 2027, 1, 1, "CE", "SESA CE", "BEVACIZUMABE 100MG/4ML", "BEVACIZUMABE", 100, 300.0, "2027-03-01", 0))
        conn.execute("INSERT INTO dp_pca_itens (cnpj, ano, sequencial, numero_item, uf, orgao, descricao, moleculas, "
                     "quantidade, valor_unitario, data_desejada, acao_judicial) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("1", 2026, 1, 2, "CE", "SESA CE", "BEVACIZUMABE", "BEVACIZUMABE", 1, 1.0, "2026-01-01", 0))
    conn.close()
    return db_vazio


def _uf(r, uf):
    return next(u for u in r["ufs"] if u["uf"] == uf)


def test_marca_atual_e_o_evento_mais_recente(db):
    r = F.ficha(db, "Bevacizumabe", hoje=HOJE)
    pb = _uf(r, "PB")
    assert (pb["marca_atual"], pb["fonte_atual"], pb["data_atual"]) == ("VEGZELMA", "empenho", "2026-03-01")
    assert pb["outras_marcas"] == ["AVASTIN"]


def test_mesmo_dia_empenho_vence_contrato(db):
    ce = _uf(F.ficha(db, "bevacizumabe", hoje=HOJE), "CE")
    assert (ce["marca_atual"], ce["fonte_atual"]) == ("ABEVMY", "empenho")
    assert ce["outras_marcas"] == ["ZIRABEV"]


def test_corte_de_tres_anos(db):
    r = F.ficha(db, "bevacizumabe", hoje=HOJE)
    assert r["corte_nossos"] == "2023-11-09"
    assert "RN" not in {u["uf"] for u in r["ufs"]}


def test_laboratorio_mostra_industria_da_reserva(db):
    labs = {l["laboratorio"]: l for l in F.ficha(db, "bevacizumabe", hoje=HOJE)["laboratorios"]}
    assert labs["MYLAN"]["industria_reserva"] == ["BIOCON"]
    assert labs["CELLTRION"]["vendemos"] is True


def test_catalogo_corrige_colunas_trocadas_e_marca_vendemos(db):
    r = F.ficha(db, "bevacizumabe", hoje=HOJE)
    abevmy = next(c for c in r["catalogo"] if c["marca"] == "ABEVMY")
    assert (abevmy["laboratorio"], abevmy["colunas_trocadas"]) == ("BIOCON", True)
    assert {c["marca"]: c["vendemos"] for c in r["catalogo"]} == {"ABEVMY": True, "VEGZELMA": True, "AVASTIN": True}
    assert r["resumo"]["marcas_fora_catalogo"] == ["ZIRABEV"]
    assert any("ZIRABEV" in a for a in r["avisos"])


def test_associacao_entra_marcada_e_irma_fica_fora(db):
    r = F.ficha(db, "trastuzumabe", hoje=HOJE)
    prods = {e["marca"]: e["associacao"] for e in r["eventos"]}
    assert prods == {"HERZUMA": False, "PHESGO": True}  # KADCYLA (entansina) não entra


def test_concorrencia_corte_2025_irma_e_nosso(db):
    r = F.ficha(db, "bevacizumabe", hoje=HOJE)
    venc = r["concorrencia"]["vencedores"]
    assert {v["fornecedor"] for v in venc} == {"SEMEAR", "ONCOEXO", "ONCOPROD"}  # 2024 fora
    assert next(v for v in venc if v["fornecedor"] == "ONCOPROD")["nosso"] is True
    assert next(v for v in venc if v["fornecedor"] == "ONCOEXO")["preco"] is None  # R$ 0,01 não é preço
    semear = next(v for v in venc if v["fornecedor"] == "SEMEAR")
    assert (semear["marca"], semear["laboratorio"], semear["mg"]) == ("ABEVMY", "BIOCON", 100.0)
    assert [f["fornecedor"] for f in r["concorrencia"]["fornecedores"]] == ["ONCOEXO", "SEMEAR"] or \
        sorted(f["fornecedor"] for f in r["concorrencia"]["fornecedores"]) == ["ONCOEXO", "SEMEAR"]
    t = F.ficha(db, "trastuzumabe", hoje=HOJE)["concorrencia"]
    assert [v["marca"] for v in t["vencedores"]] == ["KANJINTI"]
    assert t["excluidas_outra_molecula"] == 1


def test_preco_so_com_apresentacao_identificada(db):
    p = F.ficha(db, "bevacizumabe", hoje=HOJE)["precos"]
    a = {x["rotulo"]: x for x in p["apresentacoes"]}
    assert set(a) == {"100 mg", "400 mg"}  # 400 mg = o Vegzelma 16 ml do PI
    cem = a["100 mg"]
    assert cem["concorrente"] == {"n": 1, "min": 210.0, "mediana": 210.0, "max": 210.0}
    marcas = {m["marca"]: m for m in cem["por_marca"]}
    assert marcas["ABEVMY"]["concorrente"]["n"] == 1 and marcas["AVASTIN"]["nosso"]["mediana"] == 1500.0


def test_escopo_por_uf(db):
    r = F.ficha(db, "bevacizumabe", ufs=["PB"], hoje=HOJE)
    assert {u["uf"] for u in r["ufs"]} == {"PB"}
    assert {v["uf"] for v in r["concorrencia"]["vencedores"]} == {"PB"}
    assert r["proximas"]["plano"] == []  # o plano é do CE
    assert r["escopo_restrito"] is True
    assert len(r["catalogo"]) == 3  # catálogo não tem UF
    vazio = F.ficha(db, "bevacizumabe", ufs=[], hoje=HOJE)
    assert vazio["ufs"] == [] and vazio["concorrencia"]["vencedores"] == [] and vazio["eventos"] == []


def test_proximas_compras_so_futuras(db):
    plano = F.ficha(db, "bevacizumabe", hoje=HOJE)["proximas"]["plano"]
    assert [(p["uf"], p["data_desejada"], p["rotulo"]) for p in plano] == [("CE", "2027-03-01", "100 mg")]


def test_fonte_ausente_vira_indisponivel_e_nao_zero(db_vazio):
    r = F.ficha(db_vazio, "bevacizumabe", hoje=HOJE)
    assert r["fontes"]["empenhos"]["ok"] is False
    assert r["fontes"]["licitacoes"]["ok"] is False
    assert r["fontes"]["contratos"] == {"ok": True, "linhas": 0}


def test_texto_sem_molecula_devolve_erro(db_vazio):
    assert F.ficha(db_vazio, "xx", hoje=HOJE)["erro"]


@pytest.mark.parametrize("texto,extra,esperado", [
    ("VEGZELMA 25MG ML SOL DIF FA X4ML", "", 100.0),
    ("VEGZELMA 25MG ML SOL DIF FA 16ML", "", 400.0),
    ("AVASTIN 400 MG 16 ML SOL INJ", "", 400.0),
    ("ABEVMY SOL INJ 1FA 25MG MLX4ML", "", 100.0),
    ("ELOVIE 25MG ML SOL 4ML C 100MG", "", 100.0),
    ("BEVACIZUMABE, CONCENTRAÇÃO: 25 MG/ML, FORMA FARMACEUTICA: SOLUÇÃO INJETÁVEL", "", None),
    ("BEVACIZUMABE, CONCENTRAÇÃO: 25 MG/ML", "BIOCON/ABEVMY 400MG/PRODUTO IMPORTADO", 400.0),
    ("Bevacizumabe 100mg/4ml", "", 100.0),
])
def test_mg_total(texto, extra, esperado):
    assert F.mg_total(texto, extra) == esperado


@pytest.mark.parametrize("texto,esperado", [
    ("MVASI/AMGEN/1024400120014", ("MVASI", "AMGEN")),
    ("BIOCON/ABEVMY 400MG/PRODUTO IMPORTADO", ("ABEVMY", "BIOCON")),
    ("BIOCON", ("", "BIOCON")),
    ("RMS Nº 1166400010016", ("", "")),
    ("100 MG PO LIOF SOL I", ("", "")),
    ("BEVACIZUMABE", ("GENÉRICO", "")),
    ("CELLTRION-RMS 1234", ("", "CELLTRION")),
])
def test_marca_informada(texto, esperado):
    assert F._marca_informada(texto, {"ABEVMY", "VEGZELMA"}, {"BIOCON", "CELLTRION"}, "BEVACIZUMABE",
                              frozenset({"PERTUZUMABE"})) == esperado


def test_marca_informada_nao_confunde_molecula_com_marca():
    assert F._marca_informada("PERTUZUMABE + TRASTUZUMABE", set(), set(), "TRASTUZUMABE",
                              frozenset({"PERTUZUMABE", "TRASTUZUMABE"})) == ("GENÉRICO", "")


def test_sugestoes(db):
    # quem começa com o texto vem primeiro, depois o nome mais curto
    assert F.sugestoes(db, "trastu") == ["TRASTUZUMABE", "TRASTUZUMABE ENTANSINA", "TRASTUZUMABE DERUXTECANA",
                                         "PERTUZUMABE;TRASTUZUMABE"]
    assert F.sugestoes(db, "tr") == []


# ── rotas ──────────────────────────────────────────────────────────────────

class _Backend:
    def __init__(self, db):
        self.db = db


@pytest.fixture
def mapa_falso(monkeypatch):
    """LUIZ = PB+CE; DIANE = RS; ROBERTA só tem o cliente SESA CE (sem UF)."""
    import app.mapa as mapa
    monkeypatch.setattr(mapa, "get_mapa_consultores", lambda: {"LUIZ": ["PB", "CE"], "DIANE": ["RS"], "ROBERTA": []})
    monkeypatch.setattr(mapa, "get_consultor_clientes", lambda: {"ROBERTA": ["SESA CE"]})
    monkeypatch.setattr(mapa, "get_todos_clientes_alocados", lambda: {"SESA CE"})


def _cliente(db, user):
    from fastapi.testclient import TestClient
    from app import deps
    from app.main import app
    app.dependency_overrides[deps.get_backend] = lambda: _Backend(db)
    app.dependency_overrides[deps.get_current_user] = lambda: user
    return TestClient(app), app


CONSULTOR_LUIZ = {"username": "luiz", "role": "consultor", "setor": "LUIZ"}
ADMIN = {"username": "adm", "role": "admin"}


def test_rota_consultor_nao_amplia_escopo_forjando_parametro(db, mapa_falso):
    c, app = _cliente(db, CONSULTOR_LUIZ)
    try:
        r = c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe", "consultor": "DIANE"}).json()
        # PB e CE são do LUIZ, mas o SESA CE é cliente da ROBERTA: sai
        assert {u["uf"] for u in r["ufs"]} == {"PB"}
        m = c.get("/api/moleculas/mercado", params={"nome": "bevacizumabe", "consultor": "TODOS"}).json()
        assert {v["uf"] for v in m["concorrencia"]["vencedores"]} == {"PB"}
        assert c.get("/api/moleculas/sugestoes", params={"q": "bevac"}).json() == {"itens": ["BEVACIZUMABE"]}
    finally:
        app.dependency_overrides.clear()


def test_rota_admin_escolhe_consultor_so_de_clientes(db, mapa_falso):
    c, app = _cliente(db, ADMIN)
    try:
        r = c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe", "consultor": "ROBERTA"}).json()
        assert [(u["uf"], [o["orgao"] for o in u["orgaos"]]) for u in r["ufs"]] == [("CE", ["SESA CE"])]
        tudo = c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe"}).json()
        assert {u["uf"] for u in tudo["ufs"]} == {"PB", "CE", "PI"}
        so_pi = c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe", "uf": "pi"}).json()
        assert {u["uf"] for u in so_pi["ufs"]} == {"PI"}
        # estado marcado fora do consultor: não amplia
        nada = c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe", "consultor": "DIANE", "uf": "PB"}).json()
        assert nada["ufs"] == []
    finally:
        app.dependency_overrides.clear()


def test_rota_filtros_de_esfera_e_periodo(db, mapa_falso):
    c, app = _cliente(db, ADMIN)
    try:
        mun = c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe", "esfera": "M"}).json()
        assert [(u["uf"], u["orgaos"][0]["esfera"]) for u in mun["ufs"]] == [("PI", "M")]
        r12 = c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe", "meses": 12}).json()
        assert r12["corte_nossos"] >= "2025-11-01"
        assert _uf(r12, "PB")["outras_marcas"] == []  # o Avastin de jan/2025 saiu
        assert c.get("/api/moleculas/ficha", params={"nome": "bevacizumabe", "meses": 6}).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_rotas_exigem_login():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    for rota in ("/api/moleculas/ficha?nome=bevacizumabe", "/api/moleculas/mercado?nome=bevacizumabe",
                 "/api/moleculas/sugestoes?q=bev"):
        assert c.get(rota).status_code == 401


def test_filtro_periodo_externo_e_corte():
    f = F.Filtro(meses_nossos=12, meses_externos=6, hoje=HOJE)
    assert (f.corte_nossos, f.corte_externos) == ("2025-11-09", "2026-05-09")
    assert F.Filtro(meses_externos=12, hoje=date(2025, 6, 1)).corte_externos == "2025-01-01"  # nunca antes de 2025
    assert F._menos_meses(date(2026, 3, 31), 1) == "2026-02-28"


def test_concorrencia_respeita_periodo_externo(db):
    f = F.Filtro(meses_externos=6, hoje=date(2026, 12, 2))  # corte 02/06/2026: SEMEAR (01/06) sai
    venc = F.ficha(db, "bevacizumabe", filtro=f)["concorrencia"]["vencedores"]
    assert {v["fornecedor"] for v in venc} == {"ONCOEXO", "ONCOPROD"}  # a SEMEAR é de 01/06


def test_filtro_esfera_inclui_nao_identificada_so_quando_pedido(db):
    f = F.Filtro(esferas={"E"}, hoje=HOJE)
    r = F.ficha(db, "bevacizumabe", filtro=f)
    assert {u["uf"] for u in r["ufs"]} == {"PB", "CE"}


@pytest.mark.parametrize("nome,esfera", [
    ("SECR MUNIC DE SAUDE DE JOAO PESSOA", "M"),
    ("FUNDO MUNICIPAL DE SAUDE", "M"),
    ("CONSORCIO INTERMUNICIPAL DE DESENVOLVIMENTO REGIONAL - CONDER", "M"),
    ("SECR DE SAUDE DO ESTADO DO CEARA", "E"),
    ("SECRETARIA DE ESTADO DE SAÚDE - DF", "E"),
    ("GOVDO EST ACRE SECRET ESTADO DE SAU", "E"),
    ("EMP BRASILEIRA DE SERV HOSPES EBSE", "F"),
    ("HOSPDAS CLIN FAC DE MED DA U", "X"),
    ("HOSP DAS CLIN DA UNIV FED DE UBERLANDIA", "F"),
    ("COMANDO DA MARINHA HOSP NAVAL DE BE", "F"),
    ("DEPART DE LOGIS ESPLANADA DO MINIST", "F"),
    ("SECRETARIA DA SAUDE", "X"),
    ("HOSP DE GUARNICAO DE SANTA MARIA", "F"),
    ("FUNDO NACIONAL DE SAUDE", "F"),
    ("SECRDE ESTDE SAUDE DO RJ", "E"),
    ("DRS IX MARILIA", "E"),
])
def test_esfera_por_nome(nome, esfera):
    assert F.esfera_por_nome(nome) == esfera


def test_empenhos_estaduais_com_filtro_nao_caem_em_indisponivel(db):
    r = F.ficha(db, "bevacizumabe", filtro=F.Filtro(ufs={"PB"}, hoje=HOJE))
    assert r["fontes"]["empenhos_estaduais"]["ok"] is True


# ── a régua de preço da TELA tem de bater com a do servidor ────────────────

def _node_preco(pontos, fator):
    import json
    import os
    import shutil
    import subprocess
    cli = os.path.join(os.path.dirname(__file__), "..", "scripts", "molecula_preco_cli.mjs")
    if not shutil.which("node"):
        pytest.skip("node ausente")
    r = subprocess.run(["node", cli], input=json.dumps({"pontos": pontos, "fator": fator}),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _sem_pontos(apres):
    return [{k: v for k, v in a.items()} for a in apres]


def test_preco_da_tela_igual_ao_do_servidor(db):
    p = F.ficha(db, "bevacizumabe", hoje=HOJE)["precos"]
    js = _node_preco(p["pontos"], p["fator_curva"])
    assert js["apresentacoes"] == _sem_pontos(p["apresentacoes"])
    assert js["fora_da_curva"] == p["fora_da_curva"]


def test_preco_da_tela_fora_da_curva_e_mediana_par():
    pontos = [{"mg": 100.0, "lado": "nosso", "uf": "PB", "preco": v, "marca": "A"} for v in (100, 200)] + \
             [{"mg": 100.0, "lado": "concorrente", "uf": "CE", "preco": v, "marca": "B"} for v in (150, 99999)]
    esperado = F.comparar_precos([], [])  # só para garantir que a função existe com a mesma assinatura
    assert esperado["apresentacoes"] == []
    js = _node_preco(pontos, 10)
    a = js["apresentacoes"][0]
    assert (a["nosso"]["mediana"], a["concorrente"]["n"], js["fora_da_curva"]) == (150.0, 1, 1)


# ── guardas da tela ────────────────────────────────────────────────────────

def _pagina():
    import os
    p = os.path.join(os.path.dirname(__file__), "..", "web", "frontend", "src", "pages", "MoleculasPage.jsx")
    return open(p, encoding="utf-8").read()


def test_tela_le_consultores_do_contexto_e_nao_do_modulo():
    # mapa_consultores_reativo: MAPA_CONSULTORES do módulo não re-renderiza
    s = _pagina()
    assert "MAPA_CONSULTORES" not in s and "useConsultor()" in s


def test_tela_manda_os_filtros_do_servidor_com_os_nomes_da_rota():
    s = _pagina()
    for p in ("uf:", "consultor:", "esfera:", "meses:", "meses_externos:"):
        assert p in s.split("function paramsServidor")[1].split("}")[0]


def test_tela_consulta_com_filtros_por_parametro_e_nao_do_closure():
    # chip_estagio_stale_closure: o efeito dos filtros chama consultar(nome, f)
    s = _pagina()
    assert "consultar(consultado, f)" in s and "const consultar = (nome, filtros)" in s


# ── PDF da ficha (10/11/2026) ──────────────────────────────────────────────

def _node_pdf(dados):
    import json
    import os
    import shutil
    import subprocess
    cli = os.path.join(os.path.dirname(__file__), "..", "scripts", "molecula_pdf_cli.mjs")
    if not shutil.which("node"):
        pytest.skip("node ausente")
    # CORRIGIDO em 30/11/2026: sem encoding, o Windows lê a saída do Node em cp1252;
    # UTF-8 com "Á"/"Í" (bytes 0x81/0x8D) não existe em cp1252, a thread de leitura
    # falha e r.stdout volta None ("NoneType is not iterable"). No Linux passava.
    r = subprocess.run(["node", cli], input=json.dumps(dados), capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_pdf_leva_os_dados_da_tela_e_os_filtros(db):
    r = F.ficha(db, "bevacizumabe", hoje=HOJE)
    html = _node_pdf({
        "molecula": r["molecula"], "gerado_em": "10/11/2026", "corte_nossos": r["corte_nossos"],
        "corte_externos": r["corte_externos"], "filtros": ["LUIZ", "PB"],
        "cards": {"marcasVendidas": ["VEGZELMA"], "ufs": 1, "contratado": 1234.5, "faturado": 0},
        "ufs": [{**u, "vl": 1234.5, "fat": 0} for u in r["ufs"]],
        "catalogo": r["catalogo"], "laboratorios": r["laboratorios"], "fornecedores": [],
        "compras": r["concorrencia"]["vencedores"], "empenhos": [], "precos": r["precos"],
        "editais": [], "plano": r["proximas"]["plano"], "avisos": r["avisos"],
        "fontesIndisponiveis": ["PNCP ainda não varrido"],
    })
    assert "Ficha da molécula — BEVACIZUMABE" in html
    assert '<span class="chip">LUIZ</span>' in html and '<span class="chip">PB</span>' in html
    assert "R$ 1.234,50" in html
    assert "SEMEAR" in html and "VEGZELMA" in html
    assert "Fonte sem dado nesta consulta" in html  # silêncio da fonte vai para o papel


def test_pdf_escapa_texto_das_fontes_e_avisa_corte():
    compras = [{"data": "2026-01-01", "uf": "PB", "orgao": "<script>x</script>", "fornecedor": "F", "nosso": False,
                "marca": "", "marca_informada": "", "quantidade": 1, "preco": 10, "mg": None,
                "origem": "Compras.gov.br (pesquisa de preço)"}] * 45
    html = _node_pdf({"molecula": "X", "compras": compras})
    assert "<script>x</script>" not in html and "&lt;script&gt;" in html
    assert "Mostrando 40 de 45" in html
    assert ">Compras.gov<" in html  # nome curto da origem


# ── link da molécula nas abas Prospecção e Oportunidades (10/11/2026) ──────

def _src(rel):
    import os
    return open(os.path.join(os.path.dirname(__file__), "..", "web", "frontend", "src", rel), encoding="utf-8").read()


def test_prospeccao_e_oportunidades_ligam_a_molecula_a_ficha():
    for aba in ("components/ProspeccaoTab.jsx", "components/OportunidadesTab.jsx"):
        s = _src(aba)
        assert "import { urlFichaMolecula } from '../api/moleculas'" in s, aba
        assert "cellLinks={{ PRINCIPIO_ATIVO: { href: row => urlFichaMolecula(row.PRINCIPIO_ATIVO)" in s, aba


def test_link_da_celula_abre_aba_nova_sem_disparar_o_clique_da_linha():
    s = _src("components/DataTable.jsx")
    trecho = s.split("cellLinks?.[c] && cellLinks[c].href(row)")[1].split("</a>")[0]
    assert 'target="_blank"' in trecho and "e.stopPropagation()" in trecho


def test_url_da_ficha_e_a_rota_da_tela_e_nao_da_api():
    s = _src("api/moleculas.js")
    assert "export const urlFichaMolecula = nome => (nome ? `/moleculas?nome=${encodeURIComponent(" in s


def test_tela_abre_a_molecula_que_veio_no_endereco():
    s = _src("pages/MoleculasPage.jsx")
    assert "new URLSearchParams(window.location.search).get('nome')" in s
    assert "const [consultado, setConsultado] = useState(inicial)" in s
