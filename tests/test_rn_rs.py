"""Atas da SESAP-RN e dados abertos da SES-RS (plano 2026-11-18-rn-atas-rs-saude.md).

As linhas abaixo são copiadas da sondagem real de 18/11/2026
(scripts/medicoes/amostras/sondagem_rs_rn_20261118_1340). Sessão HTTP falsa."""
from __future__ import annotations

import csv
import io
import zipfile
from datetime import date

import pytest

from services.dados_publicos import licitacoes as L
from services.dados_publicos import rn_atas as RN
from services.dados_publicos import rs_saude as RS

HOJE = date(2026, 11, 18)

CAB_RN = ["ITEM", "CATMAT", "DESCRIÇÃO", "UND", "MARCA", "CNPJ", "FORNECEDOR", "VALOR UNITÁRIO", "QTD",
          "REGISTRO DE PREÇOS", "PREGÃO ELETRÔNICO", "UNIDADE DETENTORA", "PROCESSO ", "VIGÊNCIA"]
ABA_1 = [CAB_RN,
         ["1", "", "AMOXICILINA 500mg", "CAP", "EMS", "", "F WILTON", "0,2100", "", "90010/2024 - UNICAT/SH",
          "", "", "00610256.000297/2024-18", "30/07/2025"],
         ["5", "", "AMPICILINA 1 g", "F/A", "BLAUSIEGEL", "", "MULTIFARMA", "4,2400", "", "90010/2024 - UNICAT/SH",
          "", "", "00610256.000297/2024-18", "30/07/2025"],
         ["9", "", "AMPICILINA 1 g", "F/A", "BLAUSIEGEL", "", "MULTIFARMA", "4,2400", "", "RP 059/2010",
          "", "", "", "3/4/2012"]]
ABA_2026 = [["Contagem de Atas =", "", "", "", "", "", "41", "", "", "", "", "", "", ""], CAB_RN,
            ["5", "", "GLIBENCLAMIDA 5 MG", "COM", "GEOLAB", "", "DROGAFONTE LTDA", "0,0300", "12.600",
             "ARP 26/2026 -  PE 90025/2026", "", "", "00610256.001241/2025-61", "20/05/2027"],
            ["13", "267674", "HIDROCLOROTIAZIDA 25mg", "COM", "TEUTO", "07.055.280.0001/84",
             "F WILTON CAVALCANTE MONTEIRO LTDA", "0,0300", "76.800", "89/2026", "377/2026", "UNICAT Hospitalar",
             "00610256.000375/2026-46", "28/10/2027"],
            ["2", "272434", "ANLODIPINO, besilato 5mg", "COM", "BRAINFARMA (GO)", "08.778.201/0001-26",
             "DROGAFONTE LTDA", "0,0330", "63.900", "89/2026", "377/2026", "UNICAT Hospitalar",
             "00610256.000375/2026-46", "28/10/2027"]]
FORNECEDORES = [["NUMERO DO CNPJ", "NOME DO FORNCEDOR"], ["44.734.671/0001-51", "CRISTÁLIA PRODUTOS QUÍMICOS FARMACÊUTICOS LTDA,"],
                ["12.345.678/0001-90", "MULTIFARMA COMERCIO LTDA"]]


def _csv(linhas, sep=","):
    b = io.StringIO()
    csv.writer(b, delimiter=sep).writerows(linhas)
    return b.getvalue()


class Resp:
    def __init__(self, texto="", conteudo=None, status=200):
        self.text = texto
        self.content = conteudo if conteudo is not None else texto.encode("utf-8")
        self.status_code = status
        self.encoding = "utf-8"

    def raise_for_status(self):
        if self.status_code != 200:
            raise RuntimeError(f"HTTP {self.status_code}")


class Sessao:
    def __init__(self, rotas):
        self.rotas = rotas
        self.urls = []

    def get(self, url, timeout=None, **kw):
        self.urls.append(url)
        for trecho, resp in self.rotas.items():
            if trecho in url:
                return resp() if callable(resp) else resp
        return Resp("", status=404)


@pytest.fixture
def db(db_vazio):
    L.garantir_tabela(db_vazio, forcar=True)
    conn = db_vazio.get_connection()
    with conn:
        for m in ("AMOXICILINA", "AMPICILINA", "GLIBENCLAMIDA", "HIDROCLOROTIAZIDA", "ANLODIPINO",
                  "ALFAEPOETINA", "ATORVASTATINA", "AMANTADINA"):
            conn.execute("INSERT INTO produtos_prioritarios (nome, molecula, principio_ativo, laboratorio) "
                         "VALUES (?,?,?,?)", (m, m, m, "LAB"))
    conn.close()
    return db_vazio


def _q(db, sql, *a):
    conn = db.get_connection()
    try:
        return conn.execute(sql, a).fetchall()
    finally:
        conn.close()


# ── RN ───────────────────────────────────────────────────────────────────

def test_numeros_e_datas_da_planilha():
    assert RN.numero_br("0,0300") == 0.03
    assert RN.numero_br("12.600") == 12600
    assert RN.numero_br("R$ 4,18") == 4.18
    assert RN.numero_br("1.680,0800") == 1680.08
    assert RN.data_br("3/4/2012") == "2012-04-03"
    assert RN.data_br("20/05/2027") == "2027-05-20"


def test_cabecalho_achado_mesmo_com_linha_de_contagem():
    linhas = RN.ler_aba(_csv(ABA_2026))
    assert len(linhas) == 3 and linhas[0]["descricao"] == "GLIBENCLAMIDA 5 MG"
    assert RN.ler_aba(_csv([["NUMERO DO CNPJ", "NOME"]])) is None


def _sessao_rn(aba1=ABA_1, aba2=ABA_2026):
    return Sessao({"gid=1692561182": Resp(_csv(FORNECEDORES)), "gid=299177704": Resp(_csv(aba1)),
                   "gid=1560321314": Resp(_csv(aba2)), "gid=": Resp(_csv(aba2)), "htmlview": Resp("")})


def test_rn_grava_pela_vigencia_completa_cnpj_e_nao_duplica(db):
    r = RN.atualizar(db, sessao=_sessao_rn(), hoje=HOJE, forcar=True)
    assert r["completo"] is True
    linhas = {d: (forn, cnpj, unit, qtd, fim, marca) for d, forn, cnpj, unit, qtd, fim, marca in _q(
        db, "SELECT descricao, fornecedor_nome, fornecedor_cnpj, valor_unit_homologado, quantidade, vigencia_fim, "
            "marca FROM dp_licitacao_itens WHERE fonte=?", RN.FONTE)}
    assert "AMPICILINA 1 g" in linhas and linhas["AMPICILINA 1 g"][1] == "12345678000190"   # CNPJ pelo cadastro
    assert linhas["GLIBENCLAMIDA 5 MG"][1] == "08778201000126"     # aprendido da própria aba (DROGAFONTE LTDA)
    assert linhas["GLIBENCLAMIDA 5 MG"][2:5] == (0.03, 12600, "2027-05-20")
    assert linhas["AMOXICILINA 500mg"][1] == "07055280000184"      # "F WILTON" → único que começa assim
    assert r["fora_da_vigencia"] == 1                              # RP 059/2010, vigência 2012
    assert len(linhas) == 5
    RN.atualizar(db, sessao=_sessao_rn(), hoje=HOJE, forcar=True)
    assert _q(db, "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte=?", RN.FONTE) == [(5,)]


def test_rn_aba_conhecida_sem_cabecalho_fica_incompleta(db):
    r = RN.atualizar(db, sessao=_sessao_rn(aba1=[["outra", "coisa"]]), hoje=HOJE, forcar=True)
    assert r["completo"] is False and db.get_meta(RN.META_DIA, "") in ("", None)


def test_rn_queda_brusca_nao_grava(db):
    RN.atualizar(db, sessao=_sessao_rn(), hoje=HOJE, forcar=True)
    db.set_meta(RN.META_LINHAS, "100")
    r = RN.atualizar(db, sessao=_sessao_rn(), hoje=HOJE, forcar=True)
    assert r["completo"] is False and r["gravados"] == 0


# ── RS ───────────────────────────────────────────────────────────────────

CAB_EST = ["Órgão Dispensador", "Município", "Nome do Medicamento", "Tipo de Medicamento",
           "Responsabilidade de Aquisição", "Quantidade em Estoque", "Código GCE", "Data Última Atualização"]


def _zip(arquivos: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for nome, linhas in arquivos.items():
            z.writestr(nome, _csv(linhas, ";").encode("cp1252"))
    return b.getvalue()


def _estadual(sit_amantadina="Disponível"):
    return _zip({
        "Acegua_estoque_responsabilidade_aquisicao_estadual.csv": [
            CAB_EST,
            ["Acegua", "ACEGUA", "AMANTADINA 100 MG (COMPRIMIDO)", "Especializado", "Estadual", sit_amantadina,
             "0884.0017.000010", "18/11/2026 05:35:19"],
            ["Acegua", "ACEGUA", "ATORVASTATINA 40 MG (COMPRIMIDO)", "Especializado", "Estadual", "Disponível",
             "0884.0014.000006", "18/11/2026 05:35:19"]],
        "Alecrim_estoque_responsabilidade_aquisicao_estadual.csv": [
            CAB_EST,
            ["Alecrim", "ALECRIM", "ATORVASTATINA 40 MG (COMPRIMIDO)", "Especializado", "Estadual", "Indisponível",
             "0884.0014.000006", "18/11/2026 05:35:19"]]})


FEDERAL = _zip({"Acegua_estoque_responsabilidade_aquisicao_federal.csv": [
    CAB_EST,
    ["Acegua", "ACEGUA", "ALFAEPOETINA 10.000 UI INJETÁVEL (FRASCO-AMPOLA)", "Especializado", "Federal",
     "Indisponível", "", "18/11/2026 05:35:18"]]})

CAB_CT = ["Código GCE", "Sigla Unidade Medida", "Valor Unitário", "Valor Total", "Qtd. Previsão", "Qtd. Consumida",
          "CPF/CNPJ Credor", "Razão Social Credor", "Código Credor", "Nro Ata Registro de Preço",
          "Ano Ata Registro de Preço", "Nro Pregão", "Ano Pregão", "Data Início Vigência", "Data Fim Vigência",
          "Data Início Vigência Prorrogada", "Data Fim Vigência Prorrogada", "Descrição Situação",
          "Data Última Atualização"]
CONTRATOS = _csv([CAB_CT,
                  ["0884.0014.000006", "cp", "1,8770", "14.265,2000", "7600", "3600", "04.071.245/0001-60",
                   "LICIMED DISTRIBUIDORA DE MEDICAMENTOS", "29854962", "353", "2026", "103", "2026",
                   "16/06/2026 00:00:00", "16/06/2027 00:00:00", "", "", "Vigente", "18/11/2026 05:35:21"],
                  ["0888.0330.000002", "fa", "1.680,0800", "504.024,0000", "300", "580", "04.071.245/0001-60",
                   "LICIMED DISTRIBUIDORA DE MEDICAMENTOS", "29854962", "239", "2026", "52", "2026",
                   "27/03/2026 00:00:00", "27/03/2027 00:00:00", "", "", "Vigente", "18/11/2026 05:35:21"]], ";")


def _sessao_rs(estadual=None, federal=FEDERAL, contratos=CONTRATOS):
    est = estadual if estadual is not None else _estadual()
    return Sessao({"aquisicao_estadual.zip": Resp(conteudo=est), "aquisicao_federal.zip": Resp(conteudo=federal),
                   "contrato.csv": Resp(conteudo=("﻿" + contratos).encode("utf-8"))})


def test_rs_contrato_ganha_nome_pelo_gce_e_consumo(db):
    r = RS.atualizar(db, sessao=_sessao_rs(), hoje=HOJE, forcar=True)
    assert r["completo"] is True
    rows = dict((d, (q, qc, unit, cnpj, fim)) for d, q, qc, unit, cnpj, fim in _q(
        db, "SELECT descricao, quantidade, quantidade_consumida, valor_unit_homologado, fornecedor_cnpj, "
            "vigencia_fim FROM dp_licitacao_itens WHERE fonte=?", RS.FONTE))
    assert rows["ATORVASTATINA 40 MG (COMPRIMIDO)"] == (7600, 3600, 1.877, "04071245000160", "2027-06-16")
    assert rows["GCE 0888.0330.000002"][2] == 1680.08          # sem nome: guardado e contado, não some
    assert r["contratos_sem_nome"] == 1


def test_rs_estoque_resumo_por_situacao(db):
    RS.atualizar(db, sessao=_sessao_rs(), hoje=HOJE, forcar=True)
    chave = _q(db, "SELECT molecula_chave FROM dp_rs_estoque WHERE medicamento LIKE 'ATORVASTATINA%' LIMIT 1")[0][0]
    res = RS.resumo_estoque(db, chave)
    sits = {s["situacao"]: s["municipios"] for s in res["situacoes"]}
    assert sits == {"Indisponível": 1, "Disponível": 1}
    assert res["situacoes"][0]["situacao"] == "Indisponível"


def test_rs_situacao_desde_so_muda_quando_a_situacao_muda(db):
    RS.atualizar(db, sessao=_sessao_rs(), hoje=date(2026, 11, 10), forcar=True)
    RS.atualizar(db, sessao=_sessao_rs(), hoje=date(2026, 11, 11), forcar=True)
    q = "SELECT situacao, situacao_desde FROM dp_rs_estoque WHERE medicamento LIKE 'AMANTADINA%'"
    assert _q(db, q) == [("Disponível", "2026-11-10")]
    RS.atualizar(db, sessao=_sessao_rs(estadual=_estadual("Indisponível")), hoje=date(2026, 11, 12), forcar=True)
    assert _q(db, q) == [("Indisponível", "2026-11-12")]


def test_rs_estoque_com_falha_mantem_o_retrato(db):
    RS.atualizar(db, sessao=_sessao_rs(), hoje=HOJE, forcar=True)
    antes = _q(db, "SELECT COUNT(*) FROM dp_rs_estoque")
    s = _sessao_rs()
    s.rotas["aquisicao_federal.zip"] = Resp(status=500)
    r = RS.atualizar(db, sessao=s, hoje=HOJE, forcar=True)
    assert r["completo"] is False and _q(db, "SELECT COUNT(*) FROM dp_rs_estoque") == antes


def test_rs_contrato_aparece_no_mercado_com_vigencia(db):
    from services.dados_publicos import contratos_mercado as CM
    RS.atualizar(db, sessao=_sessao_rs(), hoje=HOJE, forcar=True)
    conn = db.get_connection()
    try:
        linhas = CM._linhas(conn, ["RS"])
    finally:
        conn.close()
    achados = [d for v in linhas.values() for d in v if d["fonte"] == RS.FONTE]
    assert achados and achados[0]["vigencia_fim"] == "2027-06-16"
    assert achados[0]["quantidade_consumida"] == 3600


def test_rn_cnpj_pelas_outras_fontes_do_banco(db):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, fornecedor_nome, fornecedor_cnpj, "
                     "fornecedor_raiz) VALUES ('CE','pp1-x','comprasgov_preco','EMMARKA DISTRIBUIDORA DE "
                     "MEDICAMENTOS LTDA','11222333000144','11222333')")
    conn.close()
    aba = [CAB_RN, ["7", "", "AMPICILINA 1 g", "F/A", "X", "", "EMMARKA DISTRIBUIDORA DE MEDICAMENTOS EIRELI",
                    "4,2400", "", "RP 1/2026", "", "", "proc", "01/01/2027"]]
    RN.atualizar(db, sessao=_sessao_rn(aba1=aba), hoje=HOJE, forcar=True)
    assert _q(db, "SELECT fornecedor_cnpj FROM dp_licitacao_itens WHERE fonte=? AND descricao='AMPICILINA 1 g' "
                  "AND fornecedor_nome LIKE 'EMMARKA%'", RN.FONTE) == [("11222333000144",)]


def test_nome_abreviado_ambiguo_fica_sem_cnpj():
    cad = {"UNI HOSPITALAR CEARA": "11111111000111", "UNI FARMA": "22222222000122"}
    assert RN.cnpj_do_fornecedor("UNI", cad) == ""
    assert RN.cnpj_do_fornecedor("Uni Hospitalar Ceará Ltda", cad) == "11111111000111"
