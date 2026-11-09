"""Importação da planilha KPI DE PROCESSOS DIÁRIO (services/kpi_processos.py)."""
import sqlite3
from datetime import datetime

import openpyxl
import pytest

from services import kpi_processos as K


class DB:
    def __init__(self, path):
        self.p = str(path)
        self.meta = {}

    def get_connection(self):
        return sqlite3.connect(self.p)

    def set_meta(self, k, v):
        self.meta[k] = v


def _linha_cl(**kw):
    base = {c: None for c in K.COLUNAS_CL}
    base.update({"Código": 100, "CNPJ": "7954571000104", "UF": "CE", "Cliente": "SESA",
                 "Modalidade": "DISPENSA DE LICITAÇÃO", "Cod. Edital": "1/2026",
                 "Cod. Processo": "24001.024268/2024-71", "Status Checklist": "Proposta",
                 "Seq.": "01", "ID Item": "01287", "Produto": "X", "Preço Fábrica": "516.548,43",
                 "Valor Total": "1573351.64", "Data Abertura": datetime(2026, 1, 22),
                 "Data Lançamento": "27/09/2024"})
    base.update(kw)
    return base


def _linha_pr(**kw):
    base = {c: None for c in K.COLUNAS_PR}
    base.update({"Cod. Proposta": 7995, "Checklist Origem": 100.0, "Sequenc. Edital": "01",
                 "Id Item": "01287", "Status Item": "Ganho", "Processo": "24001.024268/2024-71",
                 "Valor Final": "1.050,89", "Subtotal": 1413156, "Data Sessão": datetime(2026, 1, 16, 8, 30)})
    base.update(kw)
    return base


def _xlsx(path, cl, pr, cols_cl=None, dinamica=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = K.ABA_DINAMICA_CL
    if dinamica is not None:
        ws.cell(6, 5, "STATUS"); ws.cell(6, 6, "QTD ITENS"); ws.cell(6, 7, "QTD EDITAIS")
        for i, (st, (it, ed)) in enumerate(dinamica.items()):
            ws.cell(7 + i, 5, st); ws.cell(7 + i, 6, it); ws.cell(7 + i, 7, ed)
    cols_cl = cols_cl or K.COLUNAS_CL
    w1 = wb.create_sheet(K.ABA_CL)
    w1.append(cols_cl)
    for r in cl:
        w1.append([r.get(c) for c in cols_cl])
    w2 = wb.create_sheet(K.ABA_PR)
    w2.append(K.COLUNAS_PR)
    for r in pr:
        w2.append([r.get(c) for c in K.COLUNAS_PR])
    wb.save(path)
    return str(path)


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _um(db, sql, *a):
    c = sqlite3.connect(db.p)
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


def test_importa_e_converte_coluna_a_coluna(db, tmp_path):
    f = _xlsx(tmp_path / "KPI PROCESSOS 22.10.2026.xlsx",
              [_linha_cl(), _linha_cl(**{"Código": 101, "Preço Fábrica": "1.234", "Valor Total": "10.5"})],
              [_linha_pr()])
    r = K.importar_arquivo(db, f, origem="teste")
    assert r["status"] == "ok"
    assert r["data_planilha"] == "2026-10-22"
    assert r["resultado"]["cl"]["novos"] == 2
    row = _um(db, "SELECT cnpj, processo_dig, id_item, id_item_norm, seq_norm, preco_fabrica, "
                  "valor_total, data_abertura, data_lancamento FROM kpi_checklist WHERE codigo='100'")[0]
    assert row == ("07954571000104", "24001024268202471", "01287", "1287", "1", 516548.43,
                   1573351.64, "2026-01-22", "2024-09-27")
    # Coluna em padrão brasileiro: '1.234' é milhar; coluna com ponto decimal: '10.5' é 10,5
    assert _um(db, "SELECT preco_fabrica, valor_total FROM kpi_checklist WHERE codigo='101'")[0] == (1234.0, 10.5)
    pr = _um(db, "SELECT checklist_origem, valor_final, subtotal, data_sessao, id_item_norm FROM kpi_proposta")[0]
    assert pr == ("100", 1050.89, 1413156.0, "2026-01-16 08:30:00", "1287")


def test_mesmo_arquivo_nao_e_processado_duas_vezes(db, tmp_path):
    f = _xlsx(tmp_path / "KPI PROCESSOS 22.10.2026.xlsx", [_linha_cl()], [_linha_pr()])
    assert K.importar_arquivo(db, f)["status"] == "ok"
    r = K.importar_arquivo(db, f)
    assert r["status"] == "ja_importado"
    r = K.importar_arquivo(db, f, forcar=True)
    assert r["resultado"]["cl"] == {"novos": 0, "alterados": 0, "reativados": 0, "iguais": 1,
                                    "ausentes": 0, "ausentes_nao_marcados": 0, "historico": 0}


def test_alteracao_e_detectada(db, tmp_path):
    K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", [_linha_cl()], [_linha_pr()]))
    r = K.importar_arquivo(db, _xlsx(tmp_path / "b.xlsx", [_linha_cl(**{"Status Checklist": "Negado"})],
                                     [_linha_pr()]))
    assert r["resultado"]["cl"]["alterados"] == 1
    assert _um(db, "SELECT status_checklist, alterado_na_carga FROM kpi_checklist")[0] == ("Negado", r["carga_id"])


def test_linha_que_some_e_marcada_nunca_apagada_e_volta(db, tmp_path):
    cl = [_linha_cl(**{"Código": i}) for i in range(100, 110)]
    K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", cl, [_linha_pr()]))
    r = K.importar_arquivo(db, _xlsx(tmp_path / "b.xlsx", cl[:-1], [_linha_pr()]))
    assert r["resultado"]["cl"]["ausentes"] == 1
    assert _um(db, "SELECT COUNT(*), SUM(ativo) FROM kpi_checklist")[0] == (10, 9)
    assert _um(db, "SELECT ausente_desde_carga FROM kpi_checklist WHERE codigo='109'")[0][0] == r["carga_id"]
    r = K.importar_arquivo(db, _xlsx(tmp_path / "c.xlsx", cl, [_linha_pr()]))
    assert r["resultado"]["cl"]["reativados"] == 1
    assert _um(db, "SELECT SUM(ativo), COUNT(ausente_desde_carga) FROM kpi_checklist")[0] == (10, 0)


def test_arquivo_cortado_nao_marca_ausencia(db, tmp_path):
    cl = [_linha_cl(**{"Código": i}) for i in range(100, 110)]
    K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", cl, [_linha_pr()]))
    r = K.importar_arquivo(db, _xlsx(tmp_path / "b.xlsx", cl[:3], [_linha_pr()]))
    assert r["status"] == "ok"
    assert r["resultado"]["cl"]["ausentes"] == 0
    assert r["resultado"]["cl"]["ausentes_nao_marcados"] == 7
    assert any("NÃO marcadas" in a for a in r["avisos"])
    assert _um(db, "SELECT SUM(ativo) FROM kpi_checklist")[0][0] == 10


def test_coluna_faltando_recusa_a_carga_inteira(db, tmp_path):
    K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", [_linha_cl()], [_linha_pr()]))
    cols = [c for c in K.COLUNAS_CL if c != "Cod. Processo"]
    r = K.importar_arquivo(db, _xlsx(tmp_path / "b.xlsx", [_linha_cl(**{"Código": 999})], [_linha_pr()],
                                     cols_cl=cols))
    assert r["status"] == "erro"
    assert "Cod. Processo" in r["mensagem"]
    assert _um(db, "SELECT COUNT(*) FROM kpi_checklist")[0][0] == 1
    assert _um(db, "SELECT status FROM kpi_cargas ORDER BY id DESC LIMIT 1")[0][0] == "erro"


def test_coluna_nova_e_ignorada_com_aviso(db, tmp_path):
    cols = K.COLUNAS_CL + ["Coluna Nova"]
    r = K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", [_linha_cl()], [_linha_pr()], cols_cl=cols))
    assert r["status"] == "ok"
    assert any("Coluna Nova" in a for a in r["avisos"])


def test_duplicada_no_arquivo_e_contada(db, tmp_path):
    r = K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", [_linha_cl(), _linha_cl(Produto="Y")], [_linha_pr()]))
    assert r["duplicadas"]["cl"] == 1
    assert _um(db, "SELECT produto FROM kpi_checklist")[0][0] == "Y"


def test_confere_com_a_dinamica(db, tmp_path):
    cl = [_linha_cl(), _linha_cl(**{"Seq.": "02"}), _linha_cl(**{"Código": 200, "Status Checklist": "Negado"})]
    r = K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", cl, [_linha_pr()],
                                     dinamica={"Proposta": (2, 1), "Negado": (1, 1)}))
    assert r["conferencia_dinamica"]["Proposta"] == {"planilha": [2, 1], "base": [2, 1]}
    assert not any("Dinâmica" in a for a in r["avisos"])
    r = K.importar_arquivo(db, _xlsx(tmp_path / "b.xlsx", cl, [_linha_pr()],
                                     dinamica={"Proposta": (5, 1), "Negado": (1, 1)}), forcar=True)
    assert any("Dinâmica" in a for a in r["avisos"])


def test_carimbo_de_carga_e_identidade(db, tmp_path):
    f = _xlsx(tmp_path / "a.xlsx", [_linha_cl()], [_linha_pr()])
    a = K.importar_arquivo(db, f)
    b = K.importar_arquivo(db, f, forcar=True)
    assert a["carimbo"] != b["carimbo"]
    assert len(a["carimbo"]) == 26  # com microssegundos


@pytest.mark.parametrize("v,br,esperado", [
    ("516.548,43", True, 516548.43), ("1573351.64", False, 1573351.64), ("1.234", True, 1234.0),
    ("1.234", False, 1.234), (12, False, 12.0), ("#DIV/0!", False, None), ("", False, None),
    ("R$ 1.050,89", True, 1050.89),
])
def test_numero(v, br, esperado):
    assert K.numero(v, br) == esperado


def test_data_do_arquivo():
    assert K.data_do_arquivo("KPI PROCESSOS 26.10.2026.xlsx") == "2026-10-26"
    assert K.data_do_arquivo("KPI_PROCESSOS_22.10.2026.xlsx") == "2026-10-22"
    assert K.data_do_arquivo("kpi.xlsx") is None


def test_anexo_reconhecido():
    assert K.RE_ANEXO.match("KPI PROCESSOS 26.10.2026.xlsx")
    assert K.RE_ANEXO.match("kpi processos 26.10.2026.XLSX")
    assert not K.RE_ANEXO.match("RELATÓRIO CONTRATOS 19.10.2026.xlsx")


def test_status_e_cargas(db, tmp_path):
    K.importar_arquivo(db, _xlsx(tmp_path / "KPI PROCESSOS 22.10.2026.xlsx", [_linha_cl()], [_linha_pr()]))
    st = K.status(db)
    assert st["totais"]["kpi_checklist"] == {"ativos": 1, "ausentes": 0}
    assert st["ultima_carga_ok"]["data_planilha"] == "2026-10-22"
    assert K.listar_cargas(db)[0]["resumo"]["registros"] == {"cl": 1, "pr": 1}


def test_rotina_pula_sem_outlook(monkeypatch, db):
    from app import rotinas as R
    monkeypatch.setattr(K, "outlook_disponivel", lambda: False)

    class B:
        pass
    b = B(); b.db = db
    assert R.kpi_processos(b) is None


def test_rotina_pula_quando_email_ainda_nao_chegou(monkeypatch, db):
    from app import rotinas as R
    monkeypatch.setattr(K, "outlook_disponivel", lambda: True)

    def sem_email(*a, **k):
        raise K.ErroCarga("Nenhum e-mail 'KPI DE PROCESSOS' com o anexo encontrado.")
    monkeypatch.setattr(K, "importar_do_outlook", sem_email)

    class B:
        pass
    b = B(); b.db = db
    assert R.kpi_processos(b) is None
    assert ("kpi_processos" in [n for n, *_ in R.ROTINAS])


def test_arquivo_igual_a_um_antigo_e_reprocessado(db, tmp_path):
    """A trava contra repetição olha só a última carga boa."""
    cl = [_linha_cl(**{"Código": i}) for i in range(100, 104)]
    a = _xlsx(tmp_path / "a.xlsx", cl, [_linha_pr()])
    K.importar_arquivo(db, a)
    K.importar_arquivo(db, _xlsx(tmp_path / "b.xlsx", cl[:3], [_linha_pr()]))
    r = K.importar_arquivo(db, a)
    assert r["status"] == "ok"
    assert r["resultado"]["cl"]["reativados"] == 1


def test_rotas_registradas():
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web", "backend"))
    from app.main import app
    paths = app.openapi()["paths"]
    for p in ("/api/kpi/status", "/api/kpi/cargas", "/api/kpi/importar", "/api/kpi/importar_outlook"):
        assert p in paths


def test_planilha_mais_antiga_que_a_ultima_e_recusada(db, tmp_path):
    cl = [_linha_cl(**{"Código": i}) for i in range(100, 104)]
    K.importar_arquivo(db, _xlsx(tmp_path / "KPI PROCESSOS 22.10.2026.xlsx", cl, [_linha_pr()]))
    velha = _xlsx(tmp_path / "KPI PROCESSOS 17.11.2025.xlsx", cl[:2], [_linha_pr()])
    r = K.importar_arquivo(db, velha)
    assert r["status"] == "erro" and "mais antiga" in r["mensagem"]
    assert _um(db, "SELECT SUM(ativo) FROM kpi_checklist")[0][0] == 4
    # decisão humana explícita passa
    assert K.importar_arquivo(db, velha, forcar=True)["status"] == "ok"


class _Att:
    def __init__(self, nome): self.FileName = nome
    def SaveAsFile(self, p): open(p, "wb").write(b"x")


class _Msg:
    Class = 43
    def __init__(self, rt, assunto, anexos):
        self.ReceivedTime = rt; self.Subject = assunto
        self._a = [_Att(n) for n in anexos]
        class _C:
            pass
        self.Attachments = _C(); self.Attachments.Count = len(self._a)
        self.Attachments.Item = lambda i: self._a[i - 1]


class _Itens:
    def __init__(self, msgs): self.msgs = list(msgs); self.i = 0
    def Sort(self, campo, desc): self.msgs.sort(key=lambda m: m.ReceivedTime, reverse=desc)
    def GetFirst(self): self.i = 0; return self.msgs[0] if self.msgs else None
    def GetNext(self):
        self.i += 1
        return self.msgs[self.i] if self.i < len(self.msgs) else None


def _outlook_falso(monkeypatch, msgs):
    import sys, types
    pasta = types.SimpleNamespace(Items=_Itens(msgs), Folders=[], Name="Caixa de Entrada")
    ns = types.SimpleNamespace(Folders=[], GetDefaultFolder=lambda n: pasta)
    app = types.SimpleNamespace(GetNamespace=lambda x: ns)
    client = types.SimpleNamespace(Dispatch=lambda n: app)
    win32com = types.ModuleType("win32com"); win32com.client = client
    monkeypatch.setitem(sys.modules, "win32com", win32com)
    monkeypatch.setitem(sys.modules, "win32com.client", client)


def test_outlook_pega_o_mais_recente_mesmo_com_caixa_desordenada(monkeypatch, tmp_path):
    msgs = [
        _Msg(datetime(2025, 11, 17, 9, 42), "KPI DE PROCESSOS DIÁRIO", ["KPI PROCESSOS 17.11.2025.xlsx"]),
        _Msg(datetime(2026, 10, 26, 8, 20), "KPI DE PROCESSOS DIÁRIO", ["KPI PROCESSOS 26.10.2026.xlsx"]),
        _Msg(datetime(2026, 10, 26, 9, 0), "Outro assunto", ["KPI PROCESSOS 99.99.9999.xlsx"]),
        _Msg(datetime(2026, 10, 23, 8, 15), "KPI DE PROCESSOS DIÁRIO", ["KPI PROCESSOS 23.10.2026.xlsx"]),
    ]
    _outlook_falso(monkeypatch, msgs)
    caminho, rt, nome = K.buscar_anexo_outlook(str(tmp_path))
    assert nome == "KPI PROCESSOS 26.10.2026.xlsx" and rt == datetime(2026, 10, 26, 8, 20)


def test_outlook_respeita_o_corte_de_data(monkeypatch, tmp_path):
    msgs = [_Msg(datetime(2026, 10, 23, 8, 15), "KPI DE PROCESSOS DIÁRIO", ["KPI PROCESSOS 23.10.2026.xlsx"])]
    _outlook_falso(monkeypatch, msgs)
    with pytest.raises(K.ErroCarga):
        K.buscar_anexo_outlook(str(tmp_path), desde=datetime(2026, 10, 26))


def test_rotina_ignora_anexo_que_nao_e_de_hoje(monkeypatch, db, tmp_path):
    """A falha de 26/10/2026: e-mail recebido HOJE (encaminhado, ou filtro de
    data do Outlook falhando) trazendo planilha de OUTRO dia. A rotina não
    importa, não registra falha e não entra na espera de 1 h."""
    from app import rotinas as R
    from app.routers import kpi as rk
    monkeypatch.setattr(K, "outlook_disponivel", lambda: True)
    monkeypatch.setattr(rk, "pasta_anexos", lambda: str(tmp_path))
    hoje = datetime.now().replace(hour=8, minute=20, second=0, microsecond=0)
    _outlook_falso(monkeypatch, [
        _Msg(hoje, "KPI DE PROCESSOS DIÁRIO", ["KPI PROCESSOS 17.11.2025.xlsx"])])

    class B:
        pass
    b = B(); b.db = db
    assert R.kpi_processos(b) is None
    assert K.listar_cargas(db) == []
    assert not list(tmp_path.glob("*.xlsx")), "anexo de outro dia não fica na pasta"


def test_botao_manual_aceita_anexo_de_outro_dia(monkeypatch, db, tmp_path):
    """Sem `data_exigida` (botão), o anexo é importado normalmente."""
    nome = "KPI PROCESSOS 23.10.2026.xlsx"
    _outlook_falso(monkeypatch, [_Msg(datetime(2026, 10, 26, 8, 20), "KPI DE PROCESSOS DIÁRIO", [nome])])
    real = _xlsx(tmp_path / "fonte.xlsx", [_linha_cl()], [_linha_pr()])
    monkeypatch.setattr(_Att, "SaveAsFile", lambda self, p: __import__("shutil").copy(real, p))
    r = K.importar_do_outlook(db, str(tmp_path / "anexos"))
    assert r["status"] == "ok"


def test_importar_do_outlook_recupera_os_dias_que_faltaram(monkeypatch, db, tmp_path):
    """Caso real de 09/11/2026: o backend ficou desligado em 04, 05 e 06/11.
    Ao importar a planilha de 09/11, as que faltaram são baixadas e entram
    ANTES, em ordem — o item lançado em 04/11 'entra' em 04/11, não em 09/11."""
    import shutil
    base = tmp_path / "fontes"; base.mkdir()
    # 03/11 já está no banco
    K.importar_arquivo(db, _xlsx(base / "KPI PROCESSOS 03.11.2026.xlsx", [_linha_cl()], [_linha_pr()]),
                       origem="teste", nome_arquivo="KPI PROCESSOS 03.11.2026.xlsx")
    novo = _linha_cl(**{"Código": 200, "Status Checklist": "Solicitado"})
    fontes = {
        "04.11": _xlsx(base / "04.xlsx", [_linha_cl(), novo], [_linha_pr()]),
        "05.11": _xlsx(base / "05.xlsx", [_linha_cl(), {**novo, "Status Checklist": "Em análise"}], [_linha_pr()]),
        # 06/11 não veio por e-mail (feriado/não enviado): segue sem ele
        "09.11": _xlsx(base / "09.xlsx", [_linha_cl(), {**novo, "Status Checklist": "Proposta"}], [_linha_pr()]),
    }
    msgs = [_Msg(datetime(2026, 11, int(d[:2]), 8, 20), "KPI DE PROCESSOS DIÁRIO",
                 [f"KPI PROCESSOS {d}.2026.xlsx"]) for d in fontes]
    _outlook_falso(monkeypatch, msgs)
    monkeypatch.setattr(_Att, "SaveAsFile",
                        lambda self, p: shutil.copy(fontes[self.FileName[14:19]], p))
    r = K.importar_do_outlook(db, str(tmp_path / "anexos"))
    assert r["status"] == "ok"
    assert [(x["data"], x["status"]) for x in r["lacunas_recuperadas"]] == [
        ("2026-11-04", "ok"), ("2026-11-05", "ok"), ("2026-11-06", "nao_encontrada")]
    datas = [c["data_planilha"] for c in K.listar_cargas(db) if c["status"] == "ok"]
    assert sorted(datas) == ["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-09"]
    conn = db.get_connection()
    try:
        prim = conn.execute("SELECT c.data_planilha FROM kpi_checklist k JOIN kpi_cargas c "
                            "ON c.id = k.primeira_carga WHERE k.codigo = '200'").fetchone()[0]
        mud = conn.execute("SELECT COUNT(*) FROM kpi_mudancas WHERE chave LIKE '200|%' "
                           "AND campo LIKE '%status%'").fetchone()[0]
    finally:
        conn.close()
    assert prim == "2026-11-04"
    assert mud >= 2, "Solicitado → Em análise → Proposta ficam no histórico"


def test_sem_lacuna_nao_procura_nada(db):
    assert K.recuperar_lacunas(db, "/nao/existe", "2026-11-09") == []


def test_vigia_repete_a_rotina_no_modo_padrao(monkeypatch):
    """Modo padrão: a API só rodava as rotinas no boot (08:24), e o e-mail chega
    ~8h30 — a planilha do dia esperava o próximo reinício. A vigia repete."""
    from app import rotinas as R
    chamadas, sonos = [], []
    monkeypatch.setattr(R, "executar_com_trava", lambda *a, **k: chamadas.append(a[0]) or "pulada")
    R._vigia("kpi_processos", None, None, 3600, 600, _dormir=sonos.append, _voltas=3)
    assert chamadas == ["kpi_processos"] * 3 and sonos == [600] * 3
    assert R.REPETIR_NO_BOOT["kpi_processos"] == 600


def test_vigia_sobrevive_a_excecao(monkeypatch):
    from app import rotinas as R
    n = []
    def explode(*a, **k):
        n.append(1); raise RuntimeError("x")
    monkeypatch.setattr(R, "executar_com_trava", explode)
    R._vigia("kpi_processos", None, None, 3600, 1, _dormir=lambda s: None, _voltas=2)
    assert len(n) == 2


def test_cadeia_aponta_dias_faltando_e_buracos(db, tmp_path):
    from datetime import date as _date
    for d in ("03.11", "05.11"):
        K.importar_arquivo(db, _xlsx(tmp_path / f"{d}.xlsx", [_linha_cl(**{"Valor Total": d})], [_linha_pr()]),
                           origem="teste", nome_arquivo=f"KPI PROCESSOS {d}.2026.xlsx")
    c = K.cadeia(db, hoje=_date(2026, 11, 11))
    assert c["ultima"] == "2026-11-05"
    assert c["faltando"] == ["2026-11-06", "2026-11-09", "2026-11-10"]   # fim de semana não conta
    assert c["buracos"] == ["2026-11-04"]


def test_mudanca_grava_data_do_fato(db, tmp_path):
    K.importar_arquivo(db, _xlsx(tmp_path / "a.xlsx", [_linha_cl()], [_linha_pr()]),
                       origem="teste", nome_arquivo="KPI PROCESSOS 04.11.2026.xlsx")
    novo = _linha_cl(**{"Código": 200, "Data Lançamento": datetime(2026, 11, 4, 14, 18)})
    K.importar_arquivo(db, _xlsx(tmp_path / "b.xlsx", [_linha_cl(), novo], [_linha_pr()]),
                       origem="teste", nome_arquivo="KPI PROCESSOS 05.11.2026.xlsx")
    conn = db.get_connection()
    try:
        r = conn.execute("SELECT data_fato, fonte_fato FROM kpi_mudancas WHERE chave LIKE '200|%' "
                         "AND tipo='novo'").fetchone()
    finally:
        conn.close()
    assert tuple(r) == ("2026-11-04 14:18", "data_lancamento")
