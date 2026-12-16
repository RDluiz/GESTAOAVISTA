"""Rótulos de fidelidade na ficha de molécula (15/12/2026): "pago acima do empenhado" (T3) e selo de
confiança do grupo de empenhos (T4). O número da fonte NÃO muda; só ganha um aviso ao lado."""
from pathlib import Path

from services import molecula_ficha as F
from tests.test_empenhos_liquidos_e_colados import HOJE, _dp, _grupo_az, db  # noqa: F401  (fixture)

RAIZ = Path(__file__).resolve().parent.parent
TELA = (RAIZ / "web/frontend/src/pages/MoleculasPage.jsx").read_text(encoding="utf-8")
PDF = (RAIZ / "web/frontend/src/utils/moleculaPdf.js").read_text(encoding="utf-8")


def _um_empenho(db, valor, pago, num="1"):
    conn = db.get_connection()
    with conn:
        _dp(conn, "E" + num, "empenho", "2026-03-01", valor, "ACALABRUTINIBE", num, pago=pago)
    conn.close()
    return _grupo_az(db)[1]


# ── T3: pago acima do empenhado ─────────────────────────────────────────────
def test_pago_acima_marca_o_grupo(db):
    assert _um_empenho(db, 1000.00, 1000.02)["pago_acima"] is True


def test_pago_igual_nao_marca(db):
    assert _um_empenho(db, 1000.00, 1000.01)["pago_acima"] is False       # tolerância de R$ 0,01


def test_pago_zero_nao_marca(db):
    assert _um_empenho(db, 1000.00, 0.0)["pago_acima"] is False


def test_empenho_totalmente_anulado_com_pago_nao_quebra(db):
    conn = db.get_connection()
    with conn:
        _dp(conn, "E1", "empenho", "2026-03-01", 500.0, "ACALABRUTINIBE", "1", pago=50.0)
        _dp(conn, "A1", "anulacao", "2026-03-02", 500.0, "ACALABRUTINIBE", "2", pago=0.0)
    conn.close()
    g = _grupo_az(db)[1]
    assert g["valor"] == 0.0 and g["pago"] == 50.0 and g["pago_acima"] is True


def test_tela_e_pdf_mostram_o_rotulo():
    for src in (TELA, PDF):
        assert "pago_acima" in src and "pago acima do empenhado" in src


# ── T4: selo de confiança do grupo ──────────────────────────────────────────
import pytest  # noqa: E402


@pytest.mark.parametrize("estimado,nao_atrib,valor,esperado", [
    (False, 0.0, 100.0, "confirmado"),
    (True, 0.0, 100.0, "estimado"),
    (False, 700.0, 0.0, "nao_atribuido"),
    (True, 700.0, 0.0, "nao_atribuido"),       # nada atribuído a esta molécula: domina o rateio
    (False, 700.0, 100.0, "confirmado"),       # há valor atribuído: o não atribuído só aparece como nota
    (False, 700.0, None, "confirmado"),
])
def test_selo_do_grupo(estimado, nao_atrib, valor, esperado):
    assert F.selo_do_grupo(estimado, nao_atrib, valor) == esperado


def test_selo_confirmado(db):
    assert _um_empenho(db, 1000.00, 0.0)["selo"] == "confirmado"


def test_selo_estimado_rateio_igual(db):
    mix = {"ACALABRUTINIBE": 0.5, "OSIMERTINIBE": 0.5}
    conn = db.get_connection()
    with conn:
        _dp(conn, "D", "empenho", "2026-06-30", 784221.60, "ACALABRUTINIBE|OSIMERTINIBE", "16092",
            pago=0.0, fracoes=mix, estimado=1)
    conn.close()
    assert _grupo_az(db)[1]["selo"] == "estimado"


def test_selo_nao_atribuido(db):
    conn = db.get_connection()
    with conn:
        _dp(conn, "E1", "empenho", "2026-03-01", 500.0, "ACALABRUTINIBE", "1")
        _dp(conn, "A1", "anulacao", "2026-03-02", 500.0, "ACALABRUTINIBE", "2")
        _dp(conn, "S1", "empenho", "2026-03-03", 700.0, "", "3")        # mesmo processo, sem molécula no texto
    conn.close()
    g = _grupo_az(db)[1]
    assert g["valor"] == 0.0 and g["nao_atribuido"] == 700.0 and g["selo"] == "nao_atribuido"


def test_tela_e_pdf_mostram_o_selo():
    for src in (TELA, PDF):
        assert "selo" in src
        for rotulo in ("confirmado", "estimado", "não atribuído"):
            assert rotulo in src


# ── 15/12/2026 (noite): "valor contratado aparece como 0" — empenhos e contrato nosso na linha da UF ──
def test_contratado_total_traz_o_empenhado_por_uf_fora_da_soma(db):
    _um_empenho(db, 1000.00, 0.0)
    r = F.ficha(db, "acalabrutinibe", filtro=F.Filtro(ufs={"PB"}, hoje=HOJE))
    ct = r["concorrencia"]["contratado_total"]
    pb = [u for u in ct["ufs"] if u["uf"] == "PB"]
    assert len(pb) == 1
    assert pb[0]["empenhado"] == 1000.0          # a dispensa por empenho deixa de aparecer como zero
    assert pb[0]["valor"] == 0.0                 # mas NÃO entra no total contratado (pode ser a mesma compra do item)
    assert ct["valor"] == 0.0 and ct["empenhado"] == 1000.0


def test_tela_e_pdf_mostram_empenhado_e_contrato_nosso():
    for src in (TELA, PDF):
        assert "empenhado" in src and "contratoNosso" in src
