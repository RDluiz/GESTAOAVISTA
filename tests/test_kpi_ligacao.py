"""Fase 2 do KPI: ligação checklist ↔ proposta ↔ contrato ↔ venda (services/kpi_ligacao.py).

Números de aceitação medidos com a planilha real de 22/10/2026 e o banco de
26/10/2026 (docs/KPI_PROCESSOS.md): 92,2% dos itens ganhos até jun/26 ligados a
contrato; dispensa 24,0% checklist→venda, 34,0% cotado→venda, 46,2% ganho→venda —
os mesmos do estudo de 23/10, regional por regional.
"""
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from services import kpi_ligacao as L
from services import kpi_processos as K
from tests.test_kpi_processos import DB, _linha_cl, _linha_pr, _xlsx


def _base_comercial(path, contratos=(), vendas=()):
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE IF NOT EXISTS contratos (contrato TEXT, cnpj TEXT, processo TEXT,
                 item TEXT, uf_cliente TEXT, descricao TEXT, qtd_contratada REAL,
                 faturado REAL, saldo REAL, vl_total REAL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS vendas (contrato TEXT, uf TEXT, produto TEXT,
                 data_emissao TEXT, valor_total REAL)""")
    c.executemany("INSERT INTO contratos VALUES (?,?,?,?,?,?,?,?,?,?)", contratos)
    c.executemany("INSERT INTO vendas VALUES (?,?,?,?,?)", vendas)
    c.commit(); c.close()


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _carrega(db, tmp_path, cl, pr):
    return K.importar_arquivo(db, _xlsx(tmp_path / "KPI PROCESSOS 22.10.2026.xlsx", cl, pr))


def test_trio_liga_mesmo_com_zeros_e_pontuacao_diferentes(db, tmp_path):
    """'084.865/2024-52' (planilha) e '84865/2024-52' (contrato) são o mesmo
    processo; item '01287' e '1287' também. Foi esse descompasso que derrubou a
    ligação de 92% para 64% no primeiro cálculo."""
    _base_comercial(db.p, contratos=[
        ("12/2026", "03.501.509/0001-06", "84865/2024-52", "1287", "CE", "PROD X 10MG",
         10, 4, 6, 1000.0)],
        vendas=[("12/2026", "CE", "prod x  10mg", "2026-03-10", 400.0),
                ("12/2026", "CE", "PROD X 10MG", "2026-02-20", 100.0)])
    _carrega(db, tmp_path,
             [_linha_cl(**{"CNPJ": "3501509000106", "Cod. Processo": "084.865/2024-52",
                           "ID Item": "01287", "Data Abertura": datetime(2026, 1, 22)})],
             [_linha_pr()])
    v = L.ler_vinculos(db).iloc[0]
    assert v.tem_contrato == 1 and v.contratos == "12/2026"
    assert v.vendeu == 1 and v.qtd_faturada == 4 and v.saldo == 6
    assert v.valor_vendido == 500.0 and v.primeira_nf == "2026-02-20"
    assert v.dias_ate_1a_nf == 29
    assert v.resultado == "Ganho" and v.grupo == "Dispensa"


def test_mesmo_processo_em_outro_orgao_nao_liga(db, tmp_path):
    _base_comercial(db.p, contratos=[
        ("9/2026", "11.111.111/0001-11", "24001.024268/2024-71", "1287", "CE", "X", 1, 1, 0, 1.0)])
    _carrega(db, tmp_path, [_linha_cl()], [_linha_pr()])
    v = L.ler_vinculos(db).iloc[0]
    assert v.tem_contrato == 0 and v.processo_tem_contrato == 0 and v.vendeu == 0


def test_contrato_sem_faturamento_nao_e_venda(db, tmp_path):
    _base_comercial(db.p, contratos=[
        ("9/2026", "07.954.571/0001-04", "24001.024268/2024-71", "1287", "CE", "X", 5, 0, 5, 50.0)])
    _carrega(db, tmp_path, [_linha_cl()], [_linha_pr()])
    v = L.ler_vinculos(db).iloc[0]
    assert v.tem_contrato == 1 and v.vendeu == 0 and v.saldo == 5


def test_carga_sem_tabelas_comerciais_nao_quebra(db, tmp_path):
    r = _carrega(db, tmp_path, [_linha_cl()], [_linha_pr()])
    assert r["status"] == "ok" and r["ligacao"]["itens"] == 1
    assert r["ligacao"]["com_contrato"] == 0


def _vinc(**kw):
    base = dict(chave="c", codigo="1", seq="1", modalidade="DISPENSA DE LICITAÇÃO", grupo="Dispensa",
                regional="NE - LUIZ", uf="PB", cliente="X", status_checklist="Proposta",
                data_abertura="2026-01-10", valor_checklist=0, resultado="Ganho", tem_contrato=1,
                vendeu=1, valor_vendido=10.0, dias_ate_1a_nf=60)
    base.update(kw)
    return base


def test_funil_percentuais_e_setor():
    import pandas as pd
    v = pd.DataFrame([
        _vinc(chave="a"),                                              # ganho, vendeu
        _vinc(chave="b", vendeu=0, valor_vendido=0, dias_ate_1a_nf=None),  # ganho, não vendeu
        _vinc(chave="c", resultado="Perdido", vendeu=0, valor_vendido=0),   # cotado, perdido
        _vinc(chave="d", status_checklist="Negado", resultado=None, vendeu=0, valor_vendido=0),
        _vinc(chave="e", uf="CE", regional="NE - UILMA"),
        _vinc(chave="f", data_abertura="2024-12-31"),                  # fora do período
        _vinc(chave="g", grupo="Pregão"),
    ])
    f = L.funil(v, grupo="Dispensa")
    t = f["total"]
    assert (t["checklist"], t["cotados"], t["ganhos"], t["vendeu"]) == (5, 4, 3, 2)
    assert (t["pct_checklist_venda"], t["pct_cotado_venda"], t["pct_ganho_venda"]) == (40.0, 50.0, 66.7)
    assert [l["chave"] for l in f["linhas"]] == ["NE - LUIZ", "NE - UILMA"]
    # consultor só vê o seu setor; setor vazio (fail-closed) não vê nada
    assert L.funil(v, grupo="Dispensa", ufs=["PB"])["total"]["checklist"] == 4
    assert L.funil(v, grupo="Dispensa", ufs=[])["total"]["checklist"] == 0


def test_aceitacao_conta_so_ganhos_ate_o_corte():
    import pandas as pd
    v = pd.DataFrame([_vinc(chave="a"), _vinc(chave="b", tem_contrato=0),
                      _vinc(chave="c", data_abertura="2026-09-01", tem_contrato=0)])
    a = L.resumo(v)["aceitacao"]
    assert a["ganhos"] == 2 and a["pct_ganhos_com_contrato"] == 50.0


def test_recalcula_so_uma_vez_por_dia(db, tmp_path, monkeypatch):
    _carrega(db, tmp_path, [_linha_cl()], [_linha_pr()])
    assert L.recalcular_se_velho(db) is None          # a carga já calculou hoje
    c = sqlite3.connect(db.p)
    c.execute("UPDATE kpi_vinculos SET calculado_em = ?", ((date.today() - timedelta(days=1)).isoformat(),))
    c.commit(); c.close()
    assert L.recalcular_se_velho(db)["itens"] == 1


def test_rotas_da_fase_2_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    paths = app.openapi()["paths"]
    for p in ("/api/kpi/ligacao", "/api/kpi/funil", "/api/kpi/religar"):
        assert p in paths


def test_regra_nova_recalcula_no_mesmo_dia(db, tmp_path, monkeypatch):
    """Mudou VERSAO_REGRA → o próximo acesso recalcula, sem esperar o dia virar."""
    db.get_meta = lambda k, d=None: db.meta.get(k, d)
    _carrega(db, tmp_path, [_linha_cl()], [_linha_pr()])
    assert L.recalcular_se_velho(db) is None
    monkeypatch.setattr(L, "VERSAO_REGRA", "versao-nova")
    assert L.recalcular_se_velho(db)["itens"] == 1
    assert L.recalcular_se_velho(db) is None


# ── Ciclo do contrato (16/11/2026, caso TASIGNA checklist 36215) ────────────

def _base_com_data(path, contratos):
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE IF NOT EXISTS contratos (contrato TEXT, cnpj TEXT, processo TEXT,
                 item TEXT, uf_cliente TEXT, descricao TEXT, qtd_contratada REAL,
                 faturado REAL, saldo REAL, vl_total REAL, data_contrato TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS vendas (contrato TEXT, uf TEXT, produto TEXT,
                 data_emissao TEXT, valor_total REAL)""")
    c.executemany("INSERT INTO contratos VALUES (?,?,?,?,?,?,?,?,?,?,?)", contratos)
    c.commit(); c.close()


PROC_JUD = "0807338-66.2021.8.15.0000"


def _cl_jud(codigo, abertura, equipe="DISPENSA"):
    return _linha_cl(**{"Código": codigo, "Cod. Processo": PROC_JUD, "ID Item": "4197",
                        "Data Abertura": abertura, "EQUIPE": equipe})


def test_processo_judicial_nao_herda_contrato_do_ciclo_anterior(db, tmp_path):
    """A SES-PB repete o nº do processo judicial a cada dispensa do paciente.
    O checklist de nov/2026 não pode ligar no contrato de fev/2026."""
    _base_com_data(db.p, [
        ("12338-11-2025", "07.954.571/0001-04", PROC_JUD, "4197", "CE", "TASIGNA", 13, 7, 6, 1.0, "2026-02-27")])
    _carrega(db, tmp_path, [_cl_jud(100, datetime(2026, 2, 10)), _cl_jud(200, datetime(2026, 11, 10))], [_linha_pr()])
    v = L.ler_vinculos(db).set_index("codigo")
    assert v.loc["100"].contratos == "12338-11-2025" and v.loc["100"].vendeu == 1
    assert v.loc["200"].tem_contrato == 0 and v.loc["200"].vendeu == 0


def test_contrato_novo_fica_com_o_checklist_mais_recente(db, tmp_path):
    _base_com_data(db.p, [
        ("A", "07.954.571/0001-04", PROC_JUD, "4197", "CE", "X", 1, 1, 0, 1.0, "2026-02-27"),
        ("B", "07.954.571/0001-04", PROC_JUD, "4197", "CE", "X", 1, 0, 1, 1.0, "2026-11-20")])
    # o 100 é ganho (ciclo antigo), o 200 ainda não tem resultado: o contrato B é do 200
    _carrega(db, tmp_path, [_cl_jud(100, datetime(2026, 2, 10)), _cl_jud(200, datetime(2026, 11, 10))], [_linha_pr()])
    v = L.ler_vinculos(db).set_index("codigo")
    assert v.loc["100"].contratos == "A"
    assert v.loc["200"].contratos == "B" and v.loc["200"].vendeu == 0


def test_prorrogacao_liga_no_contrato_que_prorroga(db, tmp_path):
    _base_com_data(db.p, [
        ("72/2025", "07.954.571/0001-04", PROC_JUD, "4197", "CE", "X", 1, 1, 0, 1.0, "2025-11-04")])
    _carrega(db, tmp_path, [_cl_jud(300, datetime(2026, 11, 4), equipe="PRORROGAÇÕES")], [_linha_pr()])
    assert L.ler_vinculos(db).iloc[0].contratos == "72/2025"


def test_processo_vazio_so_liga_perto_da_data(db, tmp_path):
    """Sem processo dos dois lados, só a data separa as compras (até 180 dias)."""
    _base_com_data(db.p, [("S/N", "07.954.571/0001-04", "", "1287", "CE", "X", 1, 1, 0, 1.0, "2026-01-30"),
                          ("VELHO", "07.954.571/0001-04", "", "1287", "CE", "X", 1, 1, 0, 1.0, "2024-01-30"),
                          ("LONGE", "07.954.571/0001-04", "", "1287", "CE", "X", 1, 1, 0, 1.0, "2026-12-30")])
    _carrega(db, tmp_path, [_linha_cl(**{"Cod. Processo": "-"})], [_linha_pr()])   # abertura 22/01/2026
    v = L.ler_vinculos(db).iloc[0]
    assert v.contratos == "S/N" and v.processo_tem_contrato == 0


def test_checklist_aberto_logo_depois_nao_rouba_o_contrato(db, tmp_path):
    """Caso 28318 × 28660: contrato 2 dias depois da abertura do 1º; o 2º abriu
    25 dias depois — o contrato é do 1º."""
    _base_com_data(db.p, [("C", "07.954.571/0001-04", PROC_JUD, "4197", "CE", "X", 1, 1, 0, 1.0, "2025-07-25")])
    _carrega(db, tmp_path, [_cl_jud(100, datetime(2025, 7, 23)), _cl_jud(200, datetime(2025, 8, 19))], [_linha_pr()])
    v = L.ler_vinculos(db).set_index("codigo")
    assert v.loc["100"].contratos == "C" and v.loc["200"].tem_contrato == 0


def test_contrato_prefere_o_checklist_ganho(db, tmp_path):
    """Caso 26384 (ganho, 02/04) × 26492 (sem resultado, 07/04): contrato de 29/04 é do ganho."""
    _base_com_data(db.p, [("C", "07.954.571/0001-04", PROC_JUD, "4197", "CE", "X", 1, 1, 0, 1.0, "2025-04-29")])
    _carrega(db, tmp_path, [_cl_jud(100, datetime(2025, 4, 2)), _cl_jud(200, datetime(2025, 4, 7))],
             [_linha_pr(**{"Checklist Origem": 100.0, "Sequenc. Edital": "01", "Id Item": "4197"})])
    v = L.ler_vinculos(db).set_index("codigo")
    assert v.loc["100"].resultado == "Ganho"
    assert v.loc["100"].contratos == "C" and v.loc["200"].tem_contrato == 0
