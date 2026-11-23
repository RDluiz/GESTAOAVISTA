"""Capa do KPI (09/11/2026): números iguais aos da dinâmica 'Acompanhamento checklist'."""
from datetime import date, datetime

from services import kpi_dashboard as D
from services import kpi_processos as K
from tests.test_kpi_processos import DB, _linha_cl, _linha_pr, _xlsx

import pytest


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "t.db")
    linhas = [
        _linha_cl(**{"Código": 1, "Seq.": "01", "ID Item": "1", "Status Checklist": "Proposta", "Autoriz.": "s",
                     "INDUSTRIA": "NOVARTIS", "EQUIPE": "DISPENSA", "Responsavel Captação": "FELLIPE",
                     "Valor Total": 100.0, "ANO": 2026, "LD TIME LAB": 4}),
        _linha_cl(**{"Código": 1, "Seq.": "02", "ID Item": "2", "Status Checklist": "Negado", "Autoriz.": "n",
                     "INDUSTRIA": "NOVARTIS", "EQUIPE": "DISPENSA", "Responsavel Captação": "FELLIPE",
                     "Valor Total": 50.0, "ANO": 2026, "LD TIME LAB": 6}),
        _linha_cl(**{"Código": 2, "Seq.": "01", "ID Item": "3", "Status Checklist": "Solicitado", "Autoriz.": "ag",
                     "INDUSTRIA": "ROCHE", "EQUIPE": "PROCESSOS", "Responsavel Captação": "ISABELLA",
                     "Valor Total": 10.0, "ANO": 2025, "Data Solicitação": "01/11/2026"}),
    ]
    K.importar_arquivo(d, _xlsx(tmp_path / "a.xlsx", linhas, [_linha_pr(**{"Checklist Origem": 1.0})]),
                       origem="teste", nome_arquivo="KPI PROCESSOS 09.11.2026.xlsx")
    return d


def test_capa_conta_como_a_dinamica(db):
    p = D.painel(db, hoje=date(2026, 11, 9))
    k = p["kpis"]
    assert (k["itens"], k["editais"], k["valor"], k["proposta"]) == (3, 2, 160.0, 1)
    assert {s["nome"]: s["itens"] for s in p["status"]} == {"Proposta": 1, "Negado": 1, "Solicitado": 1}
    a = p["autorizacao"]
    assert (a["sim"], a["nao"], a["aguardando"]) == (1, 1, 1)
    nov = next(i for i in p["industria"] if i["nome"] == "NOVARTIS")
    assert (nov["itens"], nov["editais"], nov["sim"], nov["ld_lab"]) == (2, 1, 50.0, 5.0)   # LD = média
    assert {x["ano"]: x["itens"] for x in p["por_ano"]} == {2025: 1, 2026: 2}
    assert p["atencao"]["solicitados_parados"] == 1       # solicitado em 01/11, hoje 09/11


def test_filtros_da_capa(db):
    assert D.painel(db, equipe=["DISPENSA"], anos=[2026])["kpis"]["itens"] == 2
    p = D.painel(db, equipe=["DISPENSA"])
    assert "PROCESSOS" in p["opcoes"]["equipe"], "as opções não somem ao filtrar"
    assert D.painel(db, analista=["ISABELLA"])["kpis"]["itens"] == 1
    assert D.itens(db, busca="sesa")["total"] == 3
    assert D.itens(db, status=["Negado"])["total"] == 1


def test_resumo_da_proposta(db):
    r = D.proposta(db)
    assert r["kpis"]["ganhos"] == 1 and r["kpis"]["pct_ganho"] == 100.0
    assert r["resultado"][0]["nome"] == "Ganho"


def test_rotas_da_capa_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    paths = app.openapi()["paths"]
    for r in ("/api/kpi/dashboard", "/api/kpi/checklist_itens", "/api/kpi/proposta_resumo"):
        assert r in paths


def test_filtro_por_valores_usa_barra_e_nao_some_com_o_de_virgula():
    """'_lista' (vírgula) já existia no router — a capa usa '_valores' (barra),
    porque nomes de indústria/analista podem ter vírgula."""
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.routers import kpi as R
    assert R._valores("A, B|C") == ["A, B", "C"]
    assert R._lista("pb, ce") != ["pb, ce"]


def test_busca_por_edital_processo_cnpj_e_palavras(db):
    """23/11/2026: o Luiz não achou o checklist 35236 — a busca só olhava
    cliente/produto/código/molécula e exigia o trecho exato."""
    assert D.itens(db, busca="1/2026")["total"] == 3                     # Cod. Edital
    assert D.itens(db, busca="24001.024268/2024-71")["total"] == 3       # Cod. Processo
    assert D.itens(db, busca="07.954.571/0001-04")["total"] == 3         # CNPJ com pontuação
    assert D.itens(db, busca="roche sesa")["total"] == 1                 # palavras em qualquer ordem
    assert D.itens(db, busca="sésa")["total"] == 3                       # sem acento
    assert D.itens(db, busca="SESAMO")["total"] == 3                     # abreviação: SESA ⊂ SESAMO
    assert D.itens(db, busca="2")["itens"][0]["codigo"] == "2"           # código exato primeiro


def test_data_do_arquivo_sem_ano():
    """'KPI PROCESSOS 23.11.xlsx' (23/11/2026) chegou sem o ano."""
    assert K.data_do_arquivo("KPI PROCESSOS 23.11.xlsx", "2026-11-23T11:37") == "2026-11-23"
    assert K.data_do_arquivo("KPI PROCESSOS 30.12.xlsx", "2027-01-02T08:00") == "2026-12-30"
    assert K.data_do_arquivo("KPI PROCESSOS 23.11.2026.xlsx") == "2026-11-23"
    assert K.data_do_arquivo("KPI PROCESSOS.xlsx") is None


def test_carga_sem_data_e_consertada(tmp_path):
    import sqlite3
    d = DB(tmp_path / "x.db")
    K.garantir_tabelas(d)
    c = d.get_connection()
    c.execute("INSERT INTO kpi_cargas (carimbo, arquivo, data_planilha, status, email_recebido_em) "
              "VALUES ('2026-11-23T11:39', 'KPI PROCESSOS 23.11.xlsx', NULL, 'ok', '2026-11-23T11:37')")
    c.commit(); c.close()
    K.garantir_tabelas(d)
    c = d.get_connection()
    assert c.execute("SELECT data_planilha FROM kpi_cargas").fetchone()[0] == "2026-11-23"
    c.close()


def test_procurar_nas_duas_agendas(db):
    """23/11/2026: uma busca acha o processo esteja ele na agenda checklist
    ou já na agenda proposta, com o grupo inteiro (itens + propostas)."""
    r = D.procurar(db, "1")              # nº do checklist 1 (tem proposta)
    g = next(x for x in r["grupos"] if x["codigo"] == "1")
    assert g["exato"] and g["fase"] == "proposta" and len(g["checklist"]) == 2
    assert g["propostas"][0]["cod_proposta"] == "7995"
    r = D.procurar(db, "7995")           # nº da proposta acha o checklist de origem
    assert [x["codigo"] for x in r["grupos"]] == ["1"]
    r = D.procurar(db, "roche")          # só no checklist
    assert [(x["codigo"], x["fase"]) for x in r["grupos"]] == [("2", "checklist")]
    r = D.procurar(db, "7995")           # casou pela proposta: itens dela marcados, os do checklist não
    g = r["grupos"][0]
    assert all(i["casou"] for p in g["propostas"] for i in p["itens"])
    assert not any(i["casou"] for i in g["checklist"])
    assert D.procurar(db, "  ")["total"] == 0


def test_rota_procurar_registrada():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    assert "/api/kpi/procurar" in app.openapi()["paths"]
