"""
Trava e volta da baixa automática pelo CSV diário de títulos vencidos.

Item 2 da lista de riscos (fase de 04/12/2026). O `importar_csv` dava como
PAGO todo título ABERTO que não estivesse no CSV do dia, sem trava e sem volta:

  · sem trava: CSV vazio, cortado, com linha ilegível (o leitor pulava a linha
    em silêncio) ou mais antigo que o último já aplicado marcava PAGO títulos
    que continuavam em aberto, e a baixa ainda era propagada à inadimplência;
  · sem volta: título PAGO que reaparecia no CSV caía no INSERT OR IGNORE
    (ndoc é UNIQUE) e ficava PAGO para sempre; a baixa propagada fazia o
    cruzamento do fim da importação do Outlook fechá-lo de novo.

Regra nova, da mesma família da trava dos 50% do KPI de processos e do "não vi
≠ não existe" do CLAUDE.md: só carga íntegra marca ausência, e estar no CSV é
prova de que o título continua em aberto.

Medido nos logs de 09/11 a 04/12/2026 (`Comparação (arquivo ...)`): a maior
baixa legítima num arquivo foi 17 de 73 abertos (23%); o normal é 0 a 7.
"""
import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from services.titulos_service import TitulosService
from tests.test_baixa_automatica import linha_inad
from tests.test_inadimplencia_substituicao import (
    _linha_titulos, inserir_titulo, montar_xlsx_titulos,
)

CABECALHO = "N doc.\tCnt. Créd.\tTipo\tReferência\tAtribuição\tMontante\tNome"
DEZ = [f"25000000{i:02d}" for i in range(10)]
SRC = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"


@pytest.fixture
def svc(db_vazio):
    return TitulosService(db_vazio)


def _linha(ndoc, cnt="100", montante="10,00"):
    return [ndoc, cnt, "DF", f"9{ndoc}", f"9{ndoc}", montante, f"CLIENTE {ndoc}"]


def _csv(tmp_path, nome, linhas, brutas=()):
    """CSV diário mínimo; `brutas` entram como estão (linha malformada)."""
    caminho = tmp_path / nome
    with open(caminho, "w", encoding="latin-1") as f:
        f.write(CABECALHO + "\n")
        for l in linhas:
            f.write("\t".join(str(x) for x in l) + "\n")
        for b in brutas:
            f.write(b + "\n")
    return str(caminho)


def _importar(svc, tmp_path, data, ndocs, **kw):
    caminho = _csv(tmp_path, f"titulos_{data}.csv", [_linha(n) for n in ndocs])
    return svc.importar_csv(caminho, data_arquivo=data, **kw)


def _titulos(db):
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(
            "SELECT ndoc, status, data_pagamento, data_arquivo, pago_origem FROM titulos",
            conn,
        )
    finally:
        conn.close()
    return {r["ndoc"]: r for r in df.to_dict("records")}


def _status(db):
    return {nd: r["status"] for nd, r in _titulos(db).items()}


# ── Trava: carga suspeita não dá ninguém como pago ──────────────────────────

def test_csv_so_com_cabecalho_nao_da_ninguem_como_pago(svc, db_vazio, tmp_path):
    """Exportação vazia marcava os 10 abertos como PAGO de uma vez."""
    _importar(svc, tmp_path, "2026-11-10", DEZ)

    res = _importar(svc, tmp_path, "2026-11-11", [])

    assert set(_status(db_vazio).values()) == {"ABERTO"}
    assert res["pagos"] == 0
    assert res["baixas_suspensas"] == 10
    assert res["forcavel"] is True
    assert res["avisos"]


def test_csv_cortado_atualiza_os_presentes_e_nao_marca_os_ausentes(svc, db_vazio, tmp_path):
    _importar(svc, tmp_path, "2026-11-10", DEZ)

    res = _importar(svc, tmp_path, "2026-11-11", DEZ[:3])

    t = _titulos(db_vazio)
    assert {nd: r["status"] for nd, r in t.items()} == {nd: "ABERTO" for nd in DEZ}
    assert [t[nd]["data_arquivo"] for nd in DEZ[:3]] == ["2026-11-11"] * 3
    assert t[DEZ[3]]["data_arquivo"] == "2026-11-10"
    assert res["atualizados"] == 3
    assert res["baixas_suspensas"] == 7


@pytest.mark.parametrize("presentes, pagos", [(5, 5), (4, 0)])
def test_limite_da_trava_e_mais_da_metade_dos_abertos(svc, db_vazio, tmp_path, presentes, pagos):
    """5 de 10 sumindo (a metade) ainda é baixa normal; 6 de 10 já trava."""
    _importar(svc, tmp_path, "2026-11-10", DEZ)

    res = _importar(svc, tmp_path, "2026-11-11", DEZ[:presentes])

    assert res["pagos"] == pagos
    assert list(_status(db_vazio).values()).count("PAGO") == pagos


def test_baixa_normal_marca_pago_com_data_e_origem(svc, db_vazio, tmp_path):
    _importar(svc, tmp_path, "2026-11-10", DEZ)

    res = _importar(svc, tmp_path, "2026-11-11", DEZ[2:])

    t = _titulos(db_vazio)
    for nd in DEZ[:2]:
        assert t[nd]["status"] == "PAGO"
        assert t[nd]["data_pagamento"] == "2026-11-11"
        assert t[nd]["pago_origem"] == "csv_diario"
    assert res["pagos"] == 2
    assert res["baixas_suspensas"] == 0
    assert res["avisos"] == []


@pytest.mark.parametrize("abertos, esperado", [(1, "PAGO"), (2, "ABERTO")])
def test_um_titulo_sumindo_sozinho_nunca_trava(svc, db_vazio, tmp_path, abertos, esperado):
    """Base pequena: 1 de 1 sumindo é baixa normal (o título foi pago); a trava
    começa quando 2 ou mais somem juntos e passam da metade."""
    _importar(svc, tmp_path, "2026-11-10", DEZ[:abertos])

    _importar(svc, tmp_path, "2026-11-11", ["2599999999"])

    assert {_status(db_vazio)[nd] for nd in DEZ[:abertos]} == {esperado}


def test_forcar_marca_os_ausentes_mesmo_com_a_trava(svc, db_vazio, tmp_path):
    """Pagamento grande de verdade: quem importa confirma e a baixa acontece."""
    _importar(svc, tmp_path, "2026-11-10", DEZ)
    primeira = _importar(svc, tmp_path, "2026-11-11", DEZ[:3])
    assert primeira["forcavel"] is True

    res = _importar(svc, tmp_path, "2026-11-11", DEZ[:3], forcar=True)

    assert res["pagos"] == 7
    assert res["baixas_suspensas"] == 0
    assert list(_status(db_vazio).values()).count("PAGO") == 7


def test_linha_ilegivel_suspende_as_baixas_mesmo_forcando(svc, db_vazio, tmp_path):
    """Linha com um campo a mais (separador dentro do texto) era pulada em
    silêncio pelo leitor, e o título dela virava PAGO. Forçar não resolve:
    não há como saber de qual título era a linha."""
    _importar(svc, tmp_path, "2026-11-10", DEZ)
    ilegivel = "\t".join(_linha(DEZ[9]) + ["CAMPO A MAIS"])
    caminho = _csv(tmp_path, "titulos_2026-11-11.csv",
                   [_linha(n) for n in DEZ[:9]], brutas=[ilegivel])

    res = svc.importar_csv(caminho, data_arquivo="2026-11-11")

    assert _status(db_vazio)[DEZ[9]] == "ABERTO"
    assert res["baixas_suspensas"] == 1
    assert res["forcavel"] is False
    assert any("ilegíve" in a for a in res["avisos"])

    svc.importar_csv(caminho, data_arquivo="2026-11-11", forcar=True)
    assert _status(db_vazio)[DEZ[9]] == "ABERTO"


def test_arquivo_mais_antigo_que_o_ultimo_aplicado_e_ignorado(svc, db_vazio, tmp_path):
    """E-mail de 09/11 relido depois do de 10/11: o título que entrou no dia 10
    não estava no dia 9 e virava PAGO."""
    _importar(svc, tmp_path, "2026-11-10", DEZ)

    res = _importar(svc, tmp_path, "2026-11-09", DEZ[:9])

    t = _titulos(db_vazio)
    assert {r["status"] for r in t.values()} == {"ABERTO"}
    assert {r["data_arquivo"] for r in t.values()} == {"2026-11-10"}
    assert res["ignorado"] is True
    assert res["pagos"] == 0
    assert res["avisos"]


def test_reprocessar_o_arquivo_do_mesmo_dia_nao_e_ignorado(svc, db_vazio, tmp_path):
    """A importação do Outlook relê o último e-mail aplicado (janela de 1 dia):
    a mesma data não conta como mais antiga."""
    _importar(svc, tmp_path, "2026-11-10", DEZ)

    res = _importar(svc, tmp_path, "2026-11-10", DEZ)

    assert not res.get("ignorado")
    assert res["atualizados"] == 10


# ── Volta: presença no CSV reabre o que foi dado como pago ──────────────────

def test_titulo_pago_que_volta_ao_csv_e_reaberto(svc, db_vazio, tmp_path):
    _importar(svc, tmp_path, "2026-11-10", DEZ)
    _importar(svc, tmp_path, "2026-11-11", DEZ[1:])
    assert _status(db_vazio)[DEZ[0]] == "PAGO"

    res = _importar(svc, tmp_path, "2026-11-12", DEZ)

    t = _titulos(db_vazio)[DEZ[0]]
    assert t["status"] == "ABERTO"
    assert t["data_pagamento"] is None
    assert t["pago_origem"] is None
    assert t["data_arquivo"] == "2026-11-12"
    assert res["reabertos"] == 1
    assert res["novos"] == 0


def test_volta_desfaz_a_baixa_propagada_e_o_cruzamento_nao_fecha_de_novo(svc, db_vazio, tmp_path):
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "nov.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))
    ebserh = ["2500809422", "391454", "DF", "28000077164", "28000077164", "58,79", "EBSERH"]
    outros = [_linha(n) for n in DEZ[:3]]
    svc.importar_csv(_csv(tmp_path, "d10.csv", [ebserh] + outros), data_arquivo="2026-11-10")
    res = svc.importar_csv(_csv(tmp_path, "d11.csv", outros), data_arquivo="2026-11-11")
    assert res["baixas_inad"] == 1

    svc.importar_csv(_csv(tmp_path, "d12.csv", [ebserh] + outros), data_arquivo="2026-11-12")
    svc.reaplicar_merge_inadimplencia()  # passo final da importação do Outlook

    assert _status(db_vazio)["2500809422"] == "ABERTO"
    linha = linha_inad(db_vazio, "391454", "77164")
    assert linha["baixado"] == 0
    assert linha["data_baixa"] is None
    assert linha["baixa_ndoc"] is None
    assert linha["baixa_revertida"] == 1
    assert linha["baixa_revertida_ndoc"] == "2500809422"
    assert linha["baixa_revertida_origem"] == "csv_diario"
    assert linha["baixa_revertida_em"]


def test_pago_manual_continua_pago_mesmo_no_csv(svc, db_vazio, tmp_path):
    """Marcação manual é decisão de gente (ex.: o cliente mandou o comprovante
    e o SAP ainda não baixou): o CSV não desfaz."""
    _importar(svc, tmp_path, "2026-11-10", DEZ)
    svc.marcar_pago_manual(DEZ[0])

    res = _importar(svc, tmp_path, "2026-11-11", DEZ)

    t = _titulos(db_vazio)[DEZ[0]]
    assert t["status"] == "PAGO"
    assert t["pago_origem"] == "manual"
    assert res["reabertos"] == 0


def test_pago_pela_planilha_de_inadimplencia_registra_a_origem(svc, db_vazio, tmp_path):
    inserir_titulo(db_vazio, "1001", "26000225710", tipo="NF", referencia="10001")
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "jul.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A"),
    ]))

    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(26000225710, 10002, "HOSPITAL B"),
    ]))

    t = _titulos(db_vazio)["1001"]
    assert t["status"] == "PAGO"
    assert t["pago_origem"] == "inadimplencia"


# ── Outlook, rota e tela ─────────────────────────────────────────────────────

class _OutlookFalso:
    def __init__(self, emails):
        self.emails = emails

    def buscar_todos_titulos_csv_outlook(self, callback_status=None, data_limite=None):
        return list(self.emails), None


def test_outlook_mostra_os_avisos_de_cada_arquivo(svc, db_vazio, tmp_path):
    from services.backend import BackendLogica

    _importar(svc, tmp_path, "2026-11-10", DEZ)
    emails = [
        (_csv(tmp_path, "e09.csv", [_linha(n) for n in DEZ[:9]]), datetime(2026, 11, 9, 7, 0)),
        (_csv(tmp_path, "e11.csv", [_linha(n) for n in DEZ[:3]]), datetime(2026, 11, 11, 7, 0)),
    ]
    falso = SimpleNamespace(titulos=svc, outlook=_OutlookFalso(emails))
    mensagens = []

    res = BackendLogica.importar_titulos_outlook(falso, callback_status=mensagens.append)

    assert "erro" not in res
    assert set(_status(db_vazio).values()) == {"ABERTO"}
    assert res["baixas_suspensas"] == 7
    assert [a[:10] for a in res["avisos"]] == ["09/11/2026", "11/11/2026"]
    assert sum(m.startswith("⚠") for m in mensagens) == 2


def test_rota_de_importacao_repassa_o_forcar():
    from fastapi.testclient import TestClient

    from app.deps import get_backend, require_admin_ou_supervisor
    from app.main import app

    chamadas = []

    class _DB:
        def set_meta(self, *a, **k):
            return None

    class _Backend:
        db = _DB()

        def importar_titulos_csv(self, caminho_csv, forcar=False):
            chamadas.append(forcar)
            return {"novos": 0, "atualizados": 0, "reabertos": 0, "pagos": 0,
                    "baixas_suspensas": 0, "forcavel": False, "avisos": []}

    app.dependency_overrides[require_admin_ou_supervisor] = lambda: {"role": "admin"}
    app.dependency_overrides[get_backend] = lambda: _Backend()
    try:
        client = TestClient(app)
        for url in ("/api/titulos/importar", "/api/titulos/importar?forcar=true"):
            r = client.post(url, files={"file": ("titulos_vencidos.csv", b"x", "text/csv")})
            assert r.status_code == 200, r.text
    finally:
        app.dependency_overrides.pop(require_admin_ou_supervisor, None)
        app.dependency_overrides.pop(get_backend, None)

    assert chamadas == [False, True]


def test_tela_mostra_os_avisos_e_pede_confirmacao_para_forcar():
    texto = (SRC / "pages" / "TitulosPage.jsx").read_text(encoding="utf-8")
    inicio = texto.index("async function importarCSV")
    corpo = texto[inicio:texto.index("async function marcarPagoBatch", inicio)]

    assert "forcar=true" in corpo
    assert re.search(r"\.forcavel\b", corpo)
    assert "confirm(" in corpo
    assert re.search(r"\.avisos\b", corpo)
    assert re.search(r"\.reabertos\b", corpo)
