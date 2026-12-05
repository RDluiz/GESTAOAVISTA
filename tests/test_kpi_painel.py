"""Fases 3 e 4 do KPI: abas do painel (services/kpi_painel.py, services/kpi_nao_captados.py).

Aceitação com a planilha real de 22/10/2026 e o banco de 26/10/2026 (ver
docs/KPI_PROCESSOS.md): NE (CE, PB, RN, PI, MA) com 284 não captados — o número
do estudo; NE-Luiz com 108 DLs ganhas sem venda (R$ 92,2 mi); 13 checklists de
clientes com título vencido, SESAP-RN com 5 e R$ 5,67 mi há 512 dias; saldo a
vencer em 90 dias R$ 5,37 mi com a data de 23/10 (igual ao estudo).
"""
import sqlite3
from datetime import date, timedelta

import pandas as pd
import pytest

from services import kpi_nao_captados as NC
from services import kpi_painel as P
from tests.test_kpi_processos import DB


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _exec(db, *sqls):
    c = sqlite3.connect(db.p)
    for s in sqls:
        if isinstance(s, tuple):
            c.executemany(s[0], s[1])
        else:
            c.execute(s)
    c.commit(); c.close()


# ── DL ganha sem venda + motivo ─────────────────────────────────────────────

def _v(**kw):
    b = dict(chave="k1", grupo="Dispensa", resultado="Ganho", tem_contrato=1, vendeu=0,
             data_abertura="2026-01-10", uf="PB", regional="NE - LUIZ", cliente="SES-PB",
             cod_edital="1/2026", produto="REVOLADE 50MG", contratos="13123-01-2026",
             vl_contratado=100.0, saldo=10.0, vigencia_contrato="2026-07-30")
    b.update(kw)
    return b


def test_dl_sem_venda_filtra_ordena_e_mostra_motivo(db):
    v = pd.DataFrame([_v(), _v(chave="k2", vl_contratado=500.0, vigencia_contrato="2027-01-01"),
                      _v(chave="k3", vendeu=1), _v(chave="k4", tem_contrato=0),
                      _v(chave="k5", resultado="Perdido"), _v(chave="k6", grupo="Pregão"),
                      _v(chave="k7", uf="SP", regional="SP - ALYNE")])
    P.registrar_motivo(db, "k1", "Cliente ainda não pediu", None, "luiz")
    r = P.dl_sem_venda(db, v, ufs=["PB"], hoje="2026-10-26")
    assert [i["chave"] for i in r["itens"]] == ["k2", "k1"]
    assert r["valor_total"] == 600.0 and r["com_motivo"] == 1
    assert r["itens"][1]["vencido"] is True and r["itens"][0]["vencido"] is False
    assert r["itens"][1]["motivo"]["usuario"] == "luiz"
    assert P.dl_sem_venda(db, v, ufs=[])["total"] == 0          # setor vazio não vê nada


def test_motivo_valida_e_sobrescreve(db):
    with pytest.raises(ValueError):
        P.registrar_motivo(db, "k", "inventado", None, "u")
    with pytest.raises(ValueError):
        P.registrar_motivo(db, "k", "Outro", "  ", "u")
    P.registrar_motivo(db, "k", "Outro", "cliente mudou de fornecedor", "u")
    P.registrar_motivo(db, "k", "Pedido em andamento", None, "v")
    assert P._motivos(db)["k"]["motivo"] == "Pedido em andamento"
    P.apagar_motivo(db, "k")
    assert P._motivos(db) == {}


# ── Saldo a vencer ──────────────────────────────────────────────────────────

def test_saldo_a_vencer_janela_e_valor(db):
    hoje = date(2026, 10, 26)
    d = lambda n: (hoje + timedelta(days=n)).isoformat() + " 00:00:00"
    _exec(db, """CREATE TABLE contratos (id INTEGER PRIMARY KEY, contrato TEXT, cnpj TEXT, principio_ativo TEXT, orgao TEXT, uf_cliente TEXT,
                 regional TEXT, descricao TEXT, laboratorio TEXT, modalidade TEXT, vigencia TEXT,
                 data_contrato TEXT, qtd_contratada REAL, faturado REAL, saldo REAL, valor_unt REAL)""",
          ("INSERT INTO contratos (id, contrato, orgao, uf_cliente, regional, descricao, laboratorio, modalidade, "
           "vigencia, data_contrato, qtd_contratada, faturado, saldo, valor_unt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
              (1, "A", "SES", "PB", "", "X", "", "", d(3), "2025-05-01", 10, 2, 8, 100.0),
              (2, "B", "SES", "PB", "", "Y", "", "", d(40), "2026-01-01", 5, 0, 5, 10.0),
              (3, "C", "SES", "PB", "", "Z", "", "", d(120), "2026-01-01", 5, 0, 5, 10.0),   # fora da janela
              (4, "D", "SES", "PB", "", "W", "", "", d(10), "2024-06-01", 5, 0, 5, 10.0),    # assinado antes de 2025
              (5, "E", "SES", "PB", "", "V", "", "", d(10), "2026-01-01", 5, 5, 0, 10.0),    # sem saldo
              (6, "F", "SES", "SP", "", "U", "", "", d(10), "2026-01-01", 5, 0, 5, 10.0),    # outra UF
              (7, "G", "SES", "PB", "", "T", "", "", d(-1), "2026-01-01", 5, 0, 5, 10.0)]))  # já venceu
    r = P.saldo_a_vencer(db, ufs=["PB"], hoje=hoje.isoformat())
    assert [i["contrato"] for i in r["itens"]] == ["A", "B"]
    assert r["saldo_total"] == 850.0 and r["saldo_sem_nota"] == 50.0
    assert r["itens"][0]["dias"] == 3 and r["por_faixa"]["ate_30"] == 800.0


# ── Títulos vencidos ────────────────────────────────────────────────────────

def _checklist(db, linhas):
    _exec(db, """CREATE TABLE kpi_checklist (codigo TEXT, id_erp TEXT, cliente TEXT, uf TEXT,
                 regional TEXT, data_abertura TEXT, status_checklist TEXT, ativo INTEGER, cnpj_dig TEXT)""",
          ("INSERT INTO kpi_checklist (codigo, id_erp, cliente, uf, regional, data_abertura, status_checklist, ativo) "
           "VALUES (?,?,?,?,?,?,?,1)", linhas))


def test_titulos_vencidos_liga_por_codigo_e_depois_por_nome(db):
    _checklist(db, [("1", "000016607", "SECR SAUDE CE", "CE", "NE - LUIZ", "2026-09-01", "Proposta"),
                    ("2", "000016607", "SECR SAUDE CE", "CE", "NE - LUIZ", "2026-10-01", "Negado"),
                    ("3", None, "MUNICIPIO DE CRATO", "CE", "NE - LUIZ", "2026-09-10", "Proposta"),
                    ("4", "999", "OUTRO", "CE", "NE - LUIZ", "2026-09-10", "Proposta"),
                    ("5", "000016607", "SECR SAUDE CE", "CE", "NE - LUIZ", "2026-05-01", "Proposta")])
    _exec(db, """CREATE TABLE inadimplencia (cod TEXT, cliente TEXT, uf TEXT, valor REAL, dias_atraso INTEGER,
                 ativo INTEGER, baixado INTEGER)""",
          ("INSERT INTO inadimplencia VALUES (?,?,?,?,?,?,?)", [
              ("16607", "SESA CE (nome diferente)", "CE", 1000.0, 90, 1, 0),
              ("16607", "SESA CE", "CE", 500.0, 40, 1, 0),
              ("", "Município de Crato", "CE", 70.0, 31, 1, 0),
              ("999", "OUTRO", "CE", 9.0, 10, 1, 0),           # atraso curto: não conta
              ("999", "OUTRO", "CE", 9.0, 400, 1, 1)]))        # baixado: não conta
    r = P.titulos_vencidos(db, desde="2026-07-01", hoje="2026-10-26")
    assert r["checklists"] == 3
    c = {x["cliente"]: x for x in r["clientes"]}
    assert c["SECR SAUDE CE"]["checklists"] == 2 and c["SECR SAUDE CE"]["valor_vencido"] == 1500.0
    assert c["SECR SAUDE CE"]["ligado_por"] == "código" and c["MUNICIPIO DE CRATO"]["ligado_por"] == "nome"


def test_titulos_vencidos_sem_tabela_nao_quebra(db):
    _checklist(db, [("1", "1", "X", "CE", "R", "2026-09-01", "Proposta")])
    assert P.titulos_vencidos(db, hoje="2026-10-26")["checklists"] == 0


# ── Não captados ────────────────────────────────────────────────────────────

def _pncp(**kw):
    b = dict(nc="NC1", pa="PEMBROLIZUMABE", titulo="Pregão nº 10/2026", cnpj_orgao="07954571000104",
             orgao="SECRETARIA DA SAUDE DO CEARA", unidade="", uasg="", uf="CE",
             modalidade="Pregão - Eletrônico", pub="2026-09-01", enc="2026-09-20", link="")
    b.update(kw)
    return b


def _k(**kw):
    b = dict(codigo="100", uf="CE", cnpj_dig="07954571000104", cliente="SECR SAUDE DO ESTADO DO CEARA",
             data_abertura="2026-09-22", observacoes_internas="", id_item_norm="1287")
    b.update(kw)
    return b


MAPA = pd.DataFrame([{"i": "1287", "pa": "PEMBROLIZUMABE"}, {"i": "55", "pa": "CICLOSPORINA"}])
VIN = pd.DataFrame(columns=["cnpj_alvo", "valor", "ancora_cnpj"])


def _classes(pncp, cl, hoje="2026-10-26"):
    out = NC.calcular(pd.DataFrame(pncp), pd.DataFrame(cl), MAPA, VIN, hoje=hoje)
    return dict(zip(out.numero_controle, out.classe)), out


def test_classes_de_casamento():
    cl = [_k(), _k(codigo="200", id_item_norm="55", data_abertura="2026-06-01"),
          _k(codigo="300", uf="PB", cnpj_dig="09284001000180", cliente="SES PB", id_item_norm="55",
             data_abertura="2026-09-01")]
    c, out = _classes([
        _pncp(),                                                        # mesmo órgão, ±7d, molécula → captado
        _pncp(nc="NC2", enc="2026-11-15"),                              # 54 dias → data remarcada
        _pncp(nc="NC3", pa="CICLOSPORINA", enc="2026-06-03"),           # captado pelo checklist 200
        _pncp(nc="NC4", pa="CICLOSPORINA"),                             # órgão e data casam, molécula não
        _pncp(nc="NC5", cnpj_orgao="11111111000111", orgao="MUNICIPIO DE ITAREMA"),  # ninguém
        _pncp(nc="NC6", pa="DIPIRONA"),                                 # molécula que nunca cotamos: fora
        _pncp(nc="NC7", modalidade="Credenciamento"),                   # não é disputa: fora
        _pncp(nc="NC8", uf="PB", cnpj_orgao="09284001000180", orgao="SES PB", pa="CICLOSPORINA",
              enc="", pub="2026-08-20"),                                # sem fim de proposta: pub→abertura 12 dias
    ], cl)
    assert c == {"NC1": "captado", "NC2": "data_remarcada", "NC3": "captado", "NC4": "edital_sem_o_item",
                 "NC5": "nao_captado", "NC8": "captado"}
    o = out.set_index("numero_controle")
    assert o.loc["NC5", "orgao_no_checklist"] == 0 and o.loc["NC4", "orgao_no_checklist"] == 1
    assert o.loc["NC1", "casou_por"] == "cnpj"


def test_orgao_por_nome_uasg_e_vinculo():
    cl = [_k(cnpj_dig="00000000000001", cliente="HOSPITAL UNIVERSITARIO WALTER CANTIDIO",
             observacoes_internas="pregão UASG: 155010 ...")]
    c, out = _classes([
        _pncp(nc="N1", cnpj_orgao="15126437000143", orgao="EBSERH WALTER CANTIDIO", unidade="HU UFC"),
        _pncp(nc="N2", cnpj_orgao="99999999000199", orgao="QUALQUER", uasg="155010"),
        _pncp(nc="N3", cnpj_orgao="88888888000188", orgao="QUALQUER"),
    ], cl)
    assert c["N1"] == "captado" and c["N2"] == "captado" and c["N3"] == "nao_captado"
    vin = pd.DataFrame([{"cnpj_alvo": "00000000000001", "valor": "88888888000188", "ancora_cnpj": ""}])
    out = NC.calcular(pd.DataFrame([_pncp(nc="N3", cnpj_orgao="88888888000188", orgao="QUALQUER")]),
                      pd.DataFrame(cl), MAPA, vin, hoje="2026-10-26")
    assert out.classe.iloc[0] == "captado" and out.casou_por.iloc[0] == "vinculo"


def test_decisao_tira_da_lista_e_volta_ao_desfazer(db):
    NC.garantir_tabelas(db)
    _, out = _classes([_pncp(nc="X1", cnpj_orgao="1", orgao="ORGAO NOVO A", enc="2026-10-30"),
                       _pncp(nc="X2", cnpj_orgao="2", orgao="ORGAO NOVO B", enc="2026-09-01")], [_k()])
    c = sqlite3.connect(db.p)
    cols = list(out.columns)
    c.executemany(f"INSERT INTO kpi_nao_captados ({','.join(cols)}) VALUES ({','.join('?'*len(cols))})",
                  out.astype(object).itertuples(index=False, name=None))
    c.commit(); c.close()
    r = NC.listar(db)
    assert [i["numero_controle"] for i in r["itens"]] == ["X1", "X2"] and r["abertos"] == 1
    NC.decidir(db, "X1", "nao_e_nosso", "luiz")
    assert [i["numero_controle"] for i in NC.listar(db)["itens"]] == ["X2"]
    assert NC.listar(db, incluir_decididos=True)["itens"][0]["decisao"] == "nao_e_nosso"
    NC.decidir(db, "X1", None, "luiz")
    assert NC.listar(db)["total"] == 2
    with pytest.raises(ValueError):
        NC.decidir(db, "X1", "talvez", "luiz")
    assert NC.listar(db, ufs=["SP"])["total"] == 0


def test_recalcular_em_banco_sem_pncp_nao_quebra(db):
    assert NC.recalcular(db)["contratacoes"] == 0


def test_rotas_das_abas_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    paths = app.openapi()["paths"]
    for p in ("/api/kpi/painel", "/api/kpi/dispensas", "/api/kpi/motivo", "/api/kpi/motivo/{chave}",
              "/api/kpi/nao_captados", "/api/kpi/nao_captados/decisao", "/api/kpi/saldo_a_vencer"):
        assert p in paths, p


# ── Filtros da tela: consultor, regional, UF, cliente ───────────────────────

def _rotas_kpi(monkeypatch, mapa, clientes):
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.routers import kpi as R
    from app import filtros as F
    monkeypatch.setattr(F, "get_mapa_consultores", lambda: mapa)
    monkeypatch.setattr(F, "get_consultor_clientes", lambda: clientes)
    monkeypatch.setattr(F, "get_todos_clientes_alocados", lambda: [c for l in clientes.values() for c in l])
    return R


V_FILTRO = pd.DataFrame([
    {"uf": "PB", "regional": "NE - LUIZ", "cliente": "SECRDE ESTADO DA SAUDE DA PARAIBA"},
    {"uf": "PB", "regional": "NE - LUIZ", "cliente": "COMANDO DO EXERCITO"},
    {"uf": "CE", "regional": "NE - LUIZ", "cliente": "SECR DE SAUDE DO ESTADO DO CEARA"},
    {"uf": "BA", "regional": "NE - UILMA", "cliente": "SESAB"},
    {"uf": "SP", "regional": "SP - ALYNE", "cliente": "COMANDO DO EXERCITO"},
])


def _f(R, user=None, **kw):
    f = R._filtro(user or {"role": "admin"}, V_FILTRO, **kw)
    df = f(V_FILTRO, "uf", "cliente", "regional")
    return sorted(f"{u}|{c[:12]}" for u, c in zip(df.uf, df.cliente))


def test_filtro_consultor_usa_a_regra_do_sistema(monkeypatch):
    """LUIZ cobre PB e CE; ROBERTA tem o Comando do Exército como cliente
    exclusivo — sai do LUIZ e aparece na ROBERTA em qualquer UF."""
    R = _rotas_kpi(monkeypatch, {"LUIZ": ["PB", "CE"], "ROBERTA": []},
                   {"ROBERTA": ["COMANDO DO EXERCITO"]})
    assert _f(R, consultor="luiz") == ["CE|SECR DE SAUD", "PB|SECRDE ESTAD"]
    assert _f(R, consultor="ROBERTA") == ["PB|COMANDO DO E", "SP|COMANDO DO E"]
    assert len(_f(R, consultor="TODOS")) == 5


def test_filtro_regional_uf_cliente_e_setor(monkeypatch):
    R = _rotas_kpi(monkeypatch, {}, {})
    assert _f(R, regional="ne - luiz") == ["CE|SECR DE SAUD", "PB|COMANDO DO E", "PB|SECRDE ESTAD"]
    assert _f(R, ufs="pb, ce", cliente="paraíba") == ["PB|SECRDE ESTAD"]
    assert _f(R, cliente="exercito") == ["PB|COMANDO DO E", "SP|COMANDO DO E"]
    # setor do usuário vale sempre, mesmo pedindo outra UF
    monkeypatch.setattr(R, "get_user_ufs", lambda u: ["SP"])
    assert _f(R, ufs="PB") == []
    assert _f(R) == ["SP|COMANDO DO E"]


def test_filtro_regional_sem_coluna_vira_ufs(monkeypatch):
    """Contrato e PNCP não têm a regional da planilha: usa as UFs dela."""
    R = _rotas_kpi(monkeypatch, {}, {})
    f = R._filtro({"role": "admin"}, V_FILTRO, regional="NE - LUIZ")
    df = pd.DataFrame({"uf": ["PB", "BA", "CE"], "orgao": ["A", "B", "C"]})
    assert list(f(df, "uf", "orgao", None).uf) == ["PB", "CE"]
    assert f.descricao["ufs_da_regional"] == ["CE", "PB"]


def test_rota_opcoes_registrada():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    assert "/api/kpi/opcoes" in app.openapi()["paths"]



# ── Cliente por CNPJ (caso ROBERTA, 26/10/2026) ─────────────────────────────

DLOG = "00394544000851"          # Departamento de Logística — quem COMPRA
MINISTERIO = "00394544000185"    # Ministério da Saúde — quem PUBLICA no PNCP


def _db_vinculo(db):
    _exec(db, """CREATE TABLE orgao_vinculos (cnpj_alvo TEXT, tipo TEXT, valor TEXT, ancora_cnpj TEXT,
                 status TEXT, ativo INTEGER)""",
          ("INSERT INTO orgao_vinculos VALUES (?,?,?,?,?,?)", [
              (DLOG, "uasg", "250005", MINISTERIO, "aprovado", 1),
              (DLOG, "uasg", "999999", MINISTERIO, "rejeitado", 1)]),
          "CREATE TABLE contratos (orgao TEXT, cnpj TEXT)",
          ("INSERT INTO contratos VALUES (?,?)", [("DEPART DE LOGIS ESPLANADA DO MINIST", "00.394.544/0008-51")]))


PNCP_DF = pd.DataFrame([
    {"uf": "DF", "orgao": "MINISTERIO DA SAUDE", "cnpj_orgao": MINISTERIO, "uasg": "250005"},   # DLOG pelo vínculo
    {"uf": "DF", "orgao": "MINISTERIO DA SAUDE", "cnpj_orgao": MINISTERIO, "uasg": "999999"},   # vínculo rejeitado
    {"uf": "DF", "orgao": "MINISTERIO DA SAUDE", "cnpj_orgao": MINISTERIO, "uasg": "250110"},   # outra UASG
    {"uf": "PB", "orgao": "DLOG DIRETO", "cnpj_orgao": "00.394.544/0008-51", "uasg": ""},       # o próprio CNPJ
    {"uf": "PB", "orgao": "SES PB", "cnpj_orgao": "08778268000160", "uasg": "925001"},
])
V_CNPJ = pd.DataFrame([
    {"uf": "DF", "regional": "DLOG - ROBERTA", "cliente": "DEPART DE LOGIS ESPLANADA DO MINIST", "cnpj": DLOG},
    {"uf": "PB", "regional": "NE - LUIZ", "cliente": "SES PB", "cnpj": "08778268000160"},
])


def test_cliente_por_cnpj_chega_ao_pncp_pelo_vinculo(db, monkeypatch):
    R = _rotas_kpi(monkeypatch, {}, {})
    _db_vinculo(db)
    f = R._filtro({"role": "admin"}, V_CNPJ, clientes="00.394.544/0008-51", db=db)
    assert list(f(PNCP_DF, "uf", "orgao", None, col_cnpj="cnpj_orgao", col_uasg="uasg").uasg) == ["250005", ""]
    assert list(f(V_CNPJ, "uf", "cliente", "regional", col_cnpj="cnpj").cnpj) == [DLOG]
    # sem coluna de CNPJ não dá para afirmar o cliente: vazio, não "tudo"
    assert f(PNCP_DF.drop(columns=["cnpj_orgao"]), "uf", "orgao", None).empty


def test_consultor_de_clientes_exclusivos_chega_ao_pncp(db, monkeypatch):
    """ROBERTA não tem UF, só o DLOG (por nome). No PNCP o publicador é o
    Ministério — o nome não casa; o CNPJ + vínculo casa. E o DLOG sai do LUIZ."""
    R = _rotas_kpi(monkeypatch, {"LUIZ": ["PB", "DF"], "ROBERTA": []},
                   {"ROBERTA": ["DEPART DE LOGIS ESPLANADA DO MINIST"]})
    monkeypatch.setattr(R, "get_consultor_clientes", lambda: {"ROBERTA": ["DEPART DE LOGIS ESPLANADA DO MINIST"]})
    _db_vinculo(db)
    rob = R._filtro({"role": "admin"}, V_CNPJ, consultor="roberta", db=db)
    assert sorted(rob(PNCP_DF, "uf", "orgao", None, col_cnpj="cnpj_orgao", col_uasg="uasg").uasg) == ["", "250005"]
    luiz = R._filtro({"role": "admin"}, V_CNPJ, consultor="LUIZ", db=db)
    assert sorted(luiz(PNCP_DF, "uf", "orgao", None, col_cnpj="cnpj_orgao", col_uasg="uasg").uasg) == ["250110", "925001", "999999"]


def test_opcoes_lista_clientes_por_cnpj(db, monkeypatch, mapa_isolado):
    R = _rotas_kpi(monkeypatch, {}, {})
    monkeypatch.setattr(R, "_vinculos", lambda _db: pd.concat([V_CNPJ, V_CNPJ.iloc[[0]]], ignore_index=True))
    class B: pass
    b = B(); b.db = db
    o = R.kpi_opcoes(current_user={"role": "admin"}, backend=b)
    assert o["clientes"][0] == {"cnpj": DLOG, "nome": "DEPART DE LOGIS ESPLANADA DO MINIST",
                                "nomes": ["DEPART DE LOGIS ESPLANADA DO MINIST"], "uf": "DF", "itens": 2}


# ── De-para produto comercial → molécula ────────────────────────────────────

from services import kpi_produtos as KP  # noqa: E402


def _base_produtos(db):
    _exec(db,
          "CREATE TABLE kpi_checklist (id_item_norm TEXT, produto TEXT, ativo INTEGER)",
          ("INSERT INTO kpi_checklist VALUES (?,?,1)", [
              ("1287", "KEYTRUDA 100MG", ), ("632", "ENTYVIO 108MG 0,68ML INJ C 2 CAN"),
              ("1076", "CLOR VANCOMICINA 500MG 20AMP BLA"), ("153", "LEVOID 25MCG C 30 COMP"),
              ("700", "AUSTEDO 12MG"), ("", "PRODUTO SEM CODIGO XYZ")]),
          "CREATE TABLE kpi_proposta (id_item_norm TEXT, principio_ativo TEXT)",
          ("INSERT INTO kpi_proposta VALUES (?,?)", [("1287", "PEMBROLIZUMABE")]),
          "CREATE TABLE contratos (item TEXT, principio_ativo TEXT)",
          ("INSERT INTO contratos VALUES (?,?)", [("999", "CLORIDRATO DE VANCOMICINA")]),
          "CREATE TABLE produtos_prioritarios (nome TEXT, marca TEXT, principio_ativo TEXT)",
          ("INSERT INTO produtos_prioritarios VALUES (?,?,?)", [
              ("VEDOLIZUMABE | 300 mg", "ENTYVIO", "VEDOLIZUMABE"),
              ("DEUTETRABENAZINA 9", "AUSTEDO", "DEUTETRABENAZINA"),
              ("DEUTETRABENAZINA 12", "AUSTEDO", "DEUTETRABENAZINA")]))


def test_de_para_catalogo_generico_e_pendente(db):
    _base_produtos(db)
    r = KP.calcular(db)
    m = KP.mapa(db)
    assert m == {"632": "VEDOLIZUMABE", "1076": "CLORIDRATO DE VANCOMICINA", "700": "DEUTETRABENAZINA"}
    l = KP.listar(db)
    assert {x["produto"] for x in l["pendentes"]} == {"LEVOID 25MCG C 30 COMP", "PRODUTO SEM CODIGO XYZ"}
    assert {x["chave"]: x["origem"] for x in l["automaticos"]} == {"632": "catalogo", "1076": "nome_generico",
                                                                    "700": "catalogo"}
    assert r["pendentes"] == 2


def test_de_para_manual_vence_e_sobrevive_ao_recalculo(db):
    _base_produtos(db)
    KP.calcular(db)
    KP.salvar(db, "153", "LEVOID 25MCG C 30 COMP", "levotiroxina sodica", "luiz")
    KP.salvar(db, "632", "ENTYVIO", "VEDOLIZUMABE (CORRIGIDO)", "luiz")
    KP.calcular(db)
    m = KP.mapa(db)
    assert m["153"] == "LEVOTIROXINA SODICA" and m["632"] == "VEDOLIZUMABE (CORRIGIDO)"
    assert {x["chave"] for x in KP.listar(db)["manuais"]} == {"153", "632"}
    KP.salvar(db, "632", "ENTYVIO", "", "luiz")        # desfaz → volta o automático
    KP.calcular(db)
    assert KP.mapa(db)["632"] == "VEDOLIZUMABE"


def test_nao_captados_usa_o_de_para():
    """Item sem molécula pelo código passa a contar: o edital vira 'captado'."""
    pncp = pd.DataFrame([_pncp(nc="E1", pa="VEDOLIZUMABE")])
    cl = pd.DataFrame([_k(id_item_norm="632")])
    sem = NC.calcular(pncp, cl, MAPA, VIN, hoje="2026-10-26")
    assert sem.empty                                   # vedolizumabe fora do portfólio
    com = NC.calcular(pncp, cl, pd.concat([pd.DataFrame([{"i": "632", "pa": "VEDOLIZUMABE"}]), MAPA]),
                      VIN, hoje="2026-10-26")
    assert com.classe.tolist() == ["captado"]


def test_rotas_de_para_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    p = app.openapi()["paths"]
    assert "/api/kpi/produtos_molecula" in p and "/api/kpi/produto_molecula" in p


# ── Andamento das DL no PNCP ────────────────────────────────────────────────

from services import kpi_dl_andamento as DLA  # noqa: E402


def _dl_k(**kw):
    b = dict(codigo="500", uf="PB", cnpj_dig="08778268000160", cliente="SES PB", regional="NE - LUIZ",
             modalidade="DISPENSA DE LICITAÇÃO", cod_edital="25931/2025", cod_processo="0800496-14.2025",
             data_abertura="2026-03-01", observacoes_internas="", id_item_norm="1287", produto="KEYTRUDA",
             status_checklist="Proposta")
    b.update(kw)
    return b


def _dl_p(**kw):
    b = dict(nc="08778268000160-1-000450/2026", tipo="Edital", origem="", pa="PEMBROLIZUMABE", titulo="",
             cnpj_orgao="08778268000160", orgao="SES PB", unidade="", uasg="", uf="PB", situacao="Divulgada no PNCP",
             fornecedor="", status="", preco=None, pub="2026-03-20", link="")
    b.update(kw)
    return b


RES_DL = pd.DataFrame([{"codigo": "500", "status_item": "Ganho"}, {"codigo": "501", "status_item": "Perdido"}])


def _anda(pncp, cl, conf=None):
    return DLA.calcular(pd.DataFrame(pncp), pd.DataFrame(cl), RES_DL, VIN, MAPA, conf, hoje="2026-10-26").set_index("codigo")


def test_etapas_e_vencedor_por_molecula():
    cl = [_dl_k(), _dl_k(codigo="501", cnpj_dig="11111111000111", cliente="MUNICIPIO X"),
          _dl_k(codigo="502", data_abertura="2026-10-01")]
    pncp = [
        _dl_p(),                                                            # aviso da DL 500
        _dl_p(nc="E2", tipo="Edital", fornecedor="CM HOSPITALAR", status="CONCORRENTE", pa="CICLOSPORINA",
              origem="", pub="2026-03-20"),                                 # outra molécula: não decide
        _dl_p(nc="C1", tipo="Contrato", origem="08778268000160-1-000450/2026", fornecedor="ONCOPROD",
              status="NOSSO", preco=100.0, pub="2026-04-10"),                # contrato → etapa contrato, nós
    ]
    a = _anda(pncp, cl)
    assert a.loc["500", "etapa"] == "contrato" and a.loc["500", "nosso_venceu"] == 1 and a.loc["500", "preco"] == 100.0
    assert a.loc["501", "etapa"] == "sem_publicacao"                       # órgão não casa
    assert a.loc["502", "etapa"] == "sem_publicacao"                       # publicação já foi para a 500


def test_uma_publicacao_vai_para_um_checklist_so_o_mais_proximo():
    cl = [_dl_k(codigo="A", data_abertura="2025-08-15"), _dl_k(codigo="B", data_abertura="2026-03-15")]
    a = _anda([_dl_p(pub="2026-03-20")], cl)
    assert a.loc["B", "etapa"] == "aviso" and a.loc["A", "etapa"] == "sem_publicacao"


def test_conferencia_nao_confere_veta_o_par_e_confere_marca():
    cl = [_dl_k()]
    veto = pd.DataFrame([{"codigo": "500", "numero_controle": "08778268000160-1-000450/2026", "resultado": "nao_confere"}])
    assert _anda([_dl_p()], cl, veto).loc["500", "etapa"] == "sem_publicacao"
    ok = veto.assign(resultado="confere")
    assert _anda([_dl_p()], cl, ok).loc["500", "conferencia"] == "confere"


def test_conferir_pelo_processo_no_pncp(db, monkeypatch):
    DLA.garantir_tabela(db)
    c = sqlite3.connect(db.p)
    c.execute(f"INSERT INTO {DLA.TABELA} (codigo, numero_controle, cod_processo, cod_edital) VALUES (?,?,?,?)",
              ("500", "08778268000160-1-000450/2026", "0800496-14.2025.8.15.7701", "25931/2025"))
    c.commit(); c.close()
    monkeypatch.setattr(DLA, "recalcular", lambda db: None)
    chamadas = []

    class Fake:
        def __init__(self, resp): self.resp = resp
        def detalhar_compra(self, cnpj, ano, seq):
            chamadas.append((cnpj, ano, seq)); return self.resp
    r = DLA.conferir(db, "500", "luiz", Fake({"processo": "0800496-14.2025.8.15.7701", "numeroCompra": "191"}))
    assert r["resultado"] == "confere" and chamadas == [("08778268000160", "2026", "450")]
    r = DLA.conferir(db, "500", "luiz", Fake({"processo": "999", "numeroCompra": "7"}))
    assert r["resultado"] == "nao_confere"
    assert DLA.conferir(db, "500", "luiz", Fake({}))["resultado"] == "erro"
    with pytest.raises(ValueError):
        DLA.conferir(db, "inexistente", "luiz", Fake({}))


def test_listar_resumo_e_divergencia(db):
    DLA.garantir_tabela(db)
    linhas = [("1", "PB", "contrato", 1, "Ganho 1", 100), ("2", "PB", "resultado", 0, "Ganho 2", 100),
              ("3", "PB", "sem_publicacao", None, None, 20), ("4", "PB", "sem_publicacao", None, None, 200)]
    c = sqlite3.connect(db.p)
    c.executemany(f"INSERT INTO {DLA.TABELA} (codigo, uf, etapa, nosso_venceu, resultado_nosso, dias_desde_abertura, "
                  "data_abertura, calculado_em) VALUES (?,?,?,?,?,?,'2026-01-01','2026-10-26T10:00:00')", linhas)
    c.commit(); c.close()
    r = DLA.listar(db)
    assert r["resumo"]["publicadas"] == 2 and r["resumo"]["sem_publicacao_ate_60d"] == 1
    assert r["resumo"]["divergencia_ganho_x_concorrente"] == 1
    assert [i["codigo"] for i in DLA.listar(db, etapa="divergencia")["itens"]] == ["2"]
    assert [i["codigo"] for i in DLA.listar(db, etapa="aguardando")["itens"]] == ["3"]


def test_rotas_andamento_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    p = app.openapi()["paths"]
    assert "/api/kpi/dl_andamento" in p and "/api/kpi/dl_andamento/conferir" in p


# ── Filtro produto / molécula ───────────────────────────────────────────────

V_PROD = pd.DataFrame([
    {"uf": "CE", "regional": "NE - LUIZ", "cliente": "SESA", "cnpj": "1", "produto": "KEYTRUDA 100MG 4ML", "moleculas": "PEMBROLIZUMABE"},
    {"uf": "CE", "regional": "NE - LUIZ", "cliente": "SESA", "cnpj": "1", "produto": "KEYTRUDA SFI 100MG", "moleculas": "PEMBROLIZUMABE"},
    {"uf": "PB", "regional": "NE - LUIZ", "cliente": "SES", "cnpj": "2", "produto": "OPDIVO 40MG", "moleculas": "NIVOLUMABE"},
    {"uf": "PB", "regional": "NE - LUIZ", "cliente": "SES", "cnpj": "2", "produto": "ENTYVIO 300MG", "moleculas": None},
])


def test_filtro_produto_marca_vira_molecula_no_pncp(monkeypatch):
    R = _rotas_kpi(monkeypatch, {}, {})
    f = R._filtro({"role": "admin"}, V_PROD, produto="keytruda")
    assert f.descricao["moleculas_do_produto"] == ["PEMBROLIZUMABE"]
    assert len(f(V_PROD, "uf", "cliente", "regional", col_produto="produto", col_mol="moleculas")) == 2
    pncp = pd.DataFrame([{"uf": "CE", "orgao": "X", "moleculas": "PEMBROLIZUMABE"},
                         {"uf": "CE", "orgao": "Y", "moleculas": "NIVOLUMABE, PEMBROLIZUMABE"},
                         {"uf": "CE", "orgao": "Z", "moleculas": "NIVOLUMABE"}])
    assert list(f(pncp, "uf", "orgao", None, col_mol="moleculas").orgao) == ["X", "Y"]


def test_filtro_produto_por_molecula_e_por_nome_sem_molecula(monkeypatch):
    R = _rotas_kpi(monkeypatch, {}, {})
    f = R._filtro({"role": "admin"}, V_PROD, produto="Nivolumabe")
    assert list(f(V_PROD, "uf", "cliente", "regional", col_produto="produto", col_mol="moleculas").produto) == ["OPDIVO 40MG"]
    f2 = R._filtro({"role": "admin"}, V_PROD, produto="entyvio")       # item sem molécula: casa pelo nome
    assert list(f2(V_PROD, "uf", "cliente", "regional", col_produto="produto", col_mol="moleculas").produto) == ["ENTYVIO 300MG"]
    contratos = pd.DataFrame([{"uf": "CE", "orgao": "A", "descricao": "KEYTRUDA SOL INJ", "moleculas": None},
                              {"uf": "CE", "orgao": "B", "descricao": "PEMBROLIZUMABE GENERICO", "moleculas": "PEMBROLIZUMABE"},
                              {"uf": "CE", "orgao": "C", "descricao": "OUTRO", "moleculas": "OUTRA"}])
    fk = R._filtro({"role": "admin"}, V_PROD, produto="keytruda")
    assert list(fk(contratos, "uf", "orgao", None, col_produto="descricao", col_mol="moleculas").orgao) == ["A", "B"]


def test_filtro_produto_nao_se_aplica_onde_nao_ha_produto(monkeypatch):
    """Aviso de títulos (por cliente) não tem produto: o filtro não esvazia."""
    R = _rotas_kpi(monkeypatch, {}, {})
    f = R._filtro({"role": "admin"}, V_PROD, produto="keytruda")
    tit = pd.DataFrame([{"uf": "CE", "cliente": "SESA"}])
    assert len(f(tit, "uf", "cliente", None)) == 1


# ── molécula do item: acento e valor lixo (25/11/2026) ──────────────────────
# Medido no dados.db: 469 itens ativos do checklist sem molécula; 303 eram
# estes dois defeitos (Spiriva, Lokelma, Ozurdex, Trisenox…). Sem molécula, o
# item some do cruzamento com o PNCP e da aba Moléculas.

@pytest.mark.parametrize("texto,esperado", [
    ("TIOTRÓPIO, BROM DE", {"TIOTROPIO"}),               # antes: vazio
    ("ACETILCISTEÍNA", {"ACETILCISTEINA"}),              # antes: "ACETILCISTE"
    ("Adalimumabe", {"ADALIMUMABE"}),                    # antes: vazio (minúscula)
    ("PEMBROLIZUMABE", {"PEMBROLIZUMABE"}),
    ("1", set()), ("MAT MED", set()),
])
def test_moleculas_normaliza_acento_e_caixa(texto, esperado):
    assert set(NC._moleculas(texto)) == esperado


def test_valor_lixo_da_proposta_nao_apaga_a_molecula_do_contrato(db):
    # OZURDEX (item 3725): DEXAMETASONA no contrato, "1" na proposta — a proposta vencia
    _exec(db,
          "CREATE TABLE contratos (item TEXT, principio_ativo TEXT)",
          ("INSERT INTO contratos VALUES (?,?)", [("3725", "DEXAMETASONA")]),
          "CREATE TABLE kpi_proposta (id_item_norm TEXT, principio_ativo TEXT)",
          ("INSERT INTO kpi_proposta VALUES (?,?)", [("3725", "1"), ("1287", "PEMBROLIZUMABE")]))
    c = sqlite3.connect(db.p)
    try:
        m = KP._mapa_origem(c)
    finally:
        c.close()
    assert m == {"3725": "DEXAMETASONA", "1287": "PEMBROLIZUMABE"}


def test_cruzamento_usa_a_molecula_acentuada_e_ignora_lixo():
    mapa = pd.DataFrame([{"i": "77", "pa": "TIOTRÓPIO, BROM DE"},
                         {"i": "3725", "pa": "DEXAMETASONA"}, {"i": "3725", "pa": "1"}])
    cl = [_k(id_item_norm="77"), _k(codigo="200", id_item_norm="3725", data_abertura="2026-06-01")]
    out = NC.calcular(pd.DataFrame([_pncp(pa="TIOTROPIO"),
                                    _pncp(nc="NC2", pa="DEXAMETASONA", enc="2026-06-03")]),
                      pd.DataFrame(cl), mapa, VIN, hoje="2026-10-26")
    assert dict(zip(out.numero_controle, out.classe)) == {"NC1": "captado", "NC2": "captado"}
