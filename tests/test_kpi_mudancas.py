"""Histórico de mudanças do KPI (kpi_processos._gravar_aba → kpi_mudancas).

Pedido do Luiz (26/10/2026): "um dia pode estar como solicitado, e no outro
aparecer como negado" — antes a linha era atualizada e o valor anterior se
perdia. Três dias de planilha simulados.
"""
import sqlite3

from services import kpi_mudancas as MUD
from services import kpi_processos as K
from tests.test_kpi_processos import DB, _linha_cl, _linha_pr, _xlsx

import pytest


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _cl(cod, status="Solicitado", **kw):
    return _linha_cl(**{"Código": cod, "Status Checklist": status, "Cliente": f"CLIENTE {cod}", **kw})


def _dia(db, tmp_path, dia, cl, pr):
    return K.importar_arquivo(db, _xlsx(tmp_path / f"KPI PROCESSOS {dia}.10.2026.xlsx", cl, pr))


def _hist(db):
    c = sqlite3.connect(db.p)
    try:
        return c.execute("SELECT carga_id, aba, chave, tipo, campo, de, para FROM kpi_mudancas ORDER BY id").fetchall()
    finally:
        c.close()


def test_tres_dias_de_planilha(db, tmp_path):
    pr = [_linha_pr(**{"Checklist Origem": 100.0, "Status Item": "Cadastro Proposta"})]
    # dia 1: primeira carga — 4 itens, nada vai para o histórico (seria tudo "novo")
    r1 = _dia(db, tmp_path, "22", [_cl(100), _cl(101), _cl(102), _cl(103)], pr)
    assert r1["resultado"]["cl"]["historico"] == 0 and _hist(db) == []

    # dia 2: 101 negado, valor do 102 muda, 103 some, 104 entra; proposta ganha
    pr2 = [_linha_pr(**{"Checklist Origem": 100.0, "Status Item": "Ganho", "Valor Final": "999,90"})]
    r2 = _dia(db, tmp_path, "23", [_cl(100), _cl(101, "Negado"), _cl(102, **{"Valor Total": "2000"}), _cl(104)], pr2)
    h = {(a, t, c, d, p) for _, a, _, t, c, d, p in _hist(db)}
    assert ("cl", "alterado", "status_checklist", "Solicitado", "Negado") in h
    assert ("cl", "alterado", "valor_total", "1573351.64", "2000") in h
    assert ("cl", "saiu", None, None, None) in h and ("cl", "novo", None, None, None) in h
    assert ("pr", "alterado", "status_item", "Cadastro Proposta", "Ganho") in h
    assert ("pr", "alterado", "valor_final", "1050.89", "999.9") in h
    assert r2["resultado"]["cl"]["historico"] == 4

    # dia 3: 103 volta, 101 aprovado
    _dia(db, tmp_path, "24", [_cl(100), _cl(101, "Aprovado"), _cl(102, **{"Valor Total": "2000"}),
                              _cl(103), _cl(104)], pr2)
    tl = MUD.linha_do_tempo(db, "cl", [k for _, a, k, t, c, d, p in _hist(db) if c == "status_checklist"][0])
    assert [(x["data_planilha"], x["de"], x["para"]) for x in tl] == [
        ("2026-10-23", "Solicitado", "Negado"), ("2026-10-24", "Negado", "Aprovado")]
    # o 103 sumiu num dia e voltou no seguinte: oscilação da planilha, não do item
    # — o "saiu" do dia 23 é apagado e não há "voltou"
    assert not any(t in ("voltou", "saiu") and k.startswith("103|") for _, _, k, t, _, _, _ in _hist(db))


def test_resumo_agrupa_transicoes_e_filtra(db, tmp_path):
    _dia(db, tmp_path, "22", [_cl(100), _cl(101), _cl(102, UF="SP")], [_linha_pr()])
    _dia(db, tmp_path, "23", [_cl(100, "Negado"), _cl(101, "Negado"), _cl(102, "Negado", UF="SP")], [_linha_pr()])
    r = MUD.resumo(db)
    assert r["comparada_com"] == "2026-10-22" and r["carga"]["data_planilha"] == "2026-10-23"
    assert r["transicoes"][0] == {"aba": "cl", "campo": "status_checklist", "rotulo": "Status do checklist",
                                  "de": "Solicitado", "para": "Negado", "n": 3, "documentos": 3}
    so_ce = MUD.resumo(db, filtrar=lambda df, cu, *a, **k: df[df[cu] == "CE"])
    assert so_ce["transicoes"][0]["n"] == 2 and so_ce["total"] == 2
    assert MUD.resumo(db, campo="status_checklist", para="Negado")["total"] == 3
    assert MUD.cargas(db)[0]["mudancas"] == 3


def test_arquivo_cortado_nao_grava_saidas(db, tmp_path):
    """Menos da metade das linhas: não marca ausência — e não grava 'saiu'."""
    _dia(db, tmp_path, "22", [_cl(c) for c in range(100, 110)], [_linha_pr()])
    _dia(db, tmp_path, "23", [_cl(100, "Negado")], [_linha_pr()])
    tipos = [t for _, _, _, t, _, _, _ in _hist(db)]
    assert "saiu" not in tipos and tipos == ["alterado"]


def test_rotas_mudancas_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    p = app.openapi()["paths"]
    for r in ("/api/kpi/mudancas", "/api/kpi/mudancas/cargas", "/api/kpi/mudancas/item"):
        assert r in p



def test_sumico_de_varios_dias_fica_no_historico(db, tmp_path):
    base = [_cl(c) for c in (100, 101, 102)]
    _dia(db, tmp_path, "20", base, [_linha_pr()])
    _dia(db, tmp_path, "21", base[:2], [_linha_pr()])          # 102 sai
    _dia(db, tmp_path, "22", base[:2] + [_cl(103)], [_linha_pr()])   # continua fora (outro conteúdo)
    _dia(db, tmp_path, "23", base, [_linha_pr()])              # volta
    tipos = [t for _, _, k, t, _, _, _ in _hist(db) if k.startswith("102|")]
    assert tipos == ["saiu", "voltou"]   # fora em DUAS cargas: fica no histórico


def test_troca_do_codigo_do_item_vira_trocou_item(db, tmp_path):
    """Mesmo checklist e sequência: sai o item 309818, entra o 309881."""
    _dia(db, tmp_path, "22", [_cl(100), _cl(101, **{"ID Item": "309818"})], [_linha_pr()])
    c = sqlite3.connect(db.p)
    c.execute("CREATE TABLE IF NOT EXISTS kpi_motivos (chave TEXT PRIMARY KEY, motivo TEXT, texto TEXT, usuario TEXT, em TEXT)")
    c.execute("INSERT INTO kpi_motivos VALUES ('101|1|309818','Pedido em andamento',NULL,'luiz','x')"); c.commit(); c.close()
    _dia(db, tmp_path, "23", [_cl(100), _cl(101, "Negado", **{"ID Item": "309881"})], [_linha_pr()])
    h = [(k, t, c_, d, p) for _, _, k, t, c_, d, p in _hist(db)]
    assert h == [("101|1|309881", "trocou_item", "id_item", "101|1|309818", "101|1|309881")]
    assert _um(db, "SELECT chave FROM kpi_motivos") == [("101|1|309881",)]
    _dia(db, tmp_path, "24", [_cl(100), _cl(101, "Aprovado", **{"ID Item": "309881"})], [_linha_pr()])
    tl = MUD.linha_do_tempo(db, "cl", "101|1|309881")
    assert [(x["tipo"], x["para"]) for x in tl] == [("trocou_item", "101|1|309881"), ("alterado", "Aprovado")]


def _um(db, sql):
    c = sqlite3.connect(db.p)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_cota_me_epp_vira_linha_propria(tmp_path):
    f = _xlsx(tmp_path / "KPI PROCESSOS 22.10.2026.xlsx",
              [_cl(100, **{"Me Epp": "n", "Qtde Edital": 45000}), _cl(100, **{"Me Epp": "s", "Qtde Edital": 5000}),
               _cl(101), _cl(101)], [_linha_pr()])
    lido = K.ler_planilha(f)
    q = {k: r["qtde_edital"] for k, r in lido["cl"].items()}
    assert q == {"100|1|1287": 45000, "100|1|1287|ME": 5000, "101|1|1287": None} or \
        set(q) == {"100|1|1287", "100|1|1287|ME", "101|1|1287"}
    assert q["100|1|1287"] == 45000 and q["100|1|1287|ME"] == 5000
    assert lido["duplicadas"]["cl"] == 1          # o 101 repetido idêntico


def test_proposta_fica_com_o_primeiro_colocado_e_lista_todos(tmp_path):
    pr = [_linha_pr(**{"Concorrente": c, "Colocação Conc.": col, "Valor Final Conc.": v})
          for c, col, v in (("HOSPINOVA", 4, "26998,44"), ("ONCOVIT", 1, "20699,39"), ("ELFA", 3, "26998,44"))]
    lido = K.ler_planilha(_xlsx(tmp_path / "KPI PROCESSOS 22.10.2026.xlsx", [_cl(100)], pr))
    reg = next(iter(lido["pr"].values()))
    assert reg["concorrente"] == "ONCOVIT" and reg["colocacao_conc"] == 1
    import json
    assert [c["concorrente"] for c in json.loads(reg["concorrentes"])] == ["ONCOVIT", "ELFA", "HOSPINOVA"]
    assert lido["duplicadas"]["pr"] == 0


def test_relatorio_de_qualidade(db, tmp_path):
    from services import kpi_qualidade as QL
    _dia(db, tmp_path, "22", [_cl(100, "Proposta", **{"Me Epp": "n"}), _cl(100, "Proposta", **{"Me Epp": "s"}),
                              _cl(101, "Proposta", **{"Seq.": "2"})],
         [_linha_pr(), _linha_pr(**{"Cod. Proposta": 8000, "Checklist Origem": 999.0})])
    r = {i["id"]: i for i in QL.relatorio(db)["itens"]}
    assert r["cota_me_epp"]["n"] == 1 and r["cota_me_epp"]["tratado"]
    assert r["proposta_sem_checklist"]["n"] == 1                       # checklist 999 não existe
    assert r["proposta_sem_linha"]["n"] == 1 and r["proposta_sem_linha"]["total"] == 3   # 101 seq 2
    assert all(not i["tratado"] for i in QL.relatorio(db)["itens"] if i["id"] in ("proposta_sem_linha",))


def test_dias_sem_planilha_entre_as_comparadas():
    """09/11 comparada com 03/11: faltam 04, 05 e 06/11 (sábado e domingo não contam)."""
    from services.kpi_mudancas import dias_sem_planilha
    assert dias_sem_planilha("2026-11-03", "2026-11-09") == ["2026-11-04", "2026-11-05", "2026-11-06"]
    assert dias_sem_planilha("2026-11-06", "2026-11-09") == []
    assert dias_sem_planilha(None, "2026-11-09") == []


def test_data_do_fato_pela_coluna_da_planilha():
    """09/11/2026: o CABOMETYX lançado em 04/11 14:18 e visto na planilha de
    05/11 'aconteceu' em 04/11 — a data vem da Data Lançamento."""
    from services.kpi_processos import data_do_fato
    reg = {"data_lancamento": "2026-11-04 14:18:00", "data_solicitacao": "2026-11-04"}
    assert data_do_fato("cl", "novo", None, None, None, reg, "2026-11-04", "2026-11-05") == \
        ("2026-11-04 14:18", "data_lancamento")
    # laboratório respondeu: Data Retorno Lab
    reg = {"data_retorno_lab": "2026-11-05"}
    assert data_do_fato("cl", "alterado", "status_checklist", "Solicitado", "Proposta", reg,
                        "2026-11-05", "2026-11-06") == ("2026-11-05", "data_retorno_lab")
    # data no futuro ou velha demais não vale; mudança sem coluna fica sem data
    assert data_do_fato("cl", "novo", None, None, None, {"data_lancamento": "2026-12-01"},
                        "2026-11-04", "2026-11-05") == (None, None)
    assert data_do_fato("cl", "novo", None, None, None, {"data_lancamento": "2025-01-01"},
                        "2026-11-04", "2026-11-05") == (None, None)
    assert data_do_fato("cl", "alterado", "status_checklist", "Liberado", "Proposta", {},
                        "2026-11-04", "2026-11-05") == (None, None)
    # campo de data que mudou: o próprio valor novo
    assert data_do_fato("pr", "alterado", "data_homolog", None, "2026-11-03", {},
                        "2026-11-03", "2026-11-04") == ("2026-11-03", "data_homolog")
