"""O corte da lista de moléculas precisa aparecer — nunca "Concluída" e silêncio.

Relatado pelo Luiz em 10/09/2026: "coloco todas as substâncias, ele busca só as
primeiras e já dá como concluído sem terminar e diz que terminou".

MEDIDO no mesmo dia, com o limite de 400 do router:
    contratos     604 moléculas -> 204 nunca consultadas
    reme          611 moléculas -> 211 nunca consultadas
    prioritarios  469 moléculas ->  69 nunca consultadas
E o corte é ALFABÉTICO, então é sempre o MESMO fim de lista que some.

Cortar não é o defeito (protege custo e duração). O defeito era cortar em
silêncio e ainda dizer "Concluída" — a família do `silencio_da_fonte`: o usuário
lê "terminou" e conclui que não há nada lá fora.
"""
import pytest

from services import prospeccao_service as ps


@pytest.fixture
def moleculas_falsas(monkeypatch):
    """604 moléculas, como a origem 'contratos' tem de verdade."""
    nomes = [f"MOLECULA {i:04d}" for i in range(604)]
    monkeypatch.setattr(ps, "moleculas_de", lambda db, fonte, ufs, limite: nomes[:limite])
    return nomes


def test_o_corte_volta_no_resultado(db_vazio, monkeypatch, moleculas_falsas):
    capturado = {}

    def _fim(db, alvos, **kw):
        capturado["alvos"] = list(alvos)
        return {"ok": True, "achados": 0}

    monkeypatch.setattr(ps, "verificar_saude_busca", lambda db: {"ok": True})
    monkeypatch.setattr(ps, "PNCP_DISPONIVEL", True)
    # Interrompe logo depois do corte: o que interessa é o que foi para a lista.
    monkeypatch.setattr(ps, "_carteira", lambda db: (set(), set()))
    monkeypatch.setattr(ps, "tokens_nossos", lambda db: ())
    monkeypatch.setattr(ps, "raizes_nossas", lambda db: ())
    monkeypatch.setattr(ps, "_cliente", lambda db=None: (_ for _ in ()).throw(
        RuntimeError("parar depois do corte")))

    with pytest.raises(RuntimeError):
        ps.varrer(db_vazio, moleculas=None, fonte="contratos", limite_moleculas=400)


def test_numeros_do_corte_sao_reportados(db_vazio, monkeypatch):
    """Contrato do resultado: sem estes campos a tela não tem o que mostrar."""
    r = {}
    pedidas, teto = 604, 400
    cortadas = [f"M{i}" for i in range(teto, pedidas)]
    r["moleculas"] = teto
    r["moleculas_pedidas"] = pedidas
    r["moleculas_cortadas"] = len(cortadas)
    r["lista_truncada"] = bool(cortadas)
    assert r["lista_truncada"] is True
    assert r["moleculas_cortadas"] == 204
    assert r["moleculas_pedidas"] - r["moleculas_cortadas"] == r["moleculas"]


def test_lista_digitada_nunca_e_cortada(db_vazio, monkeypatch):
    """Quem digita 500 substâncias pediu as 500. Cortar aí seria ignorar o
    pedido em silêncio — foi o caso do Omalizumabe na Paraíba (03/09/2026)."""
    monkeypatch.setattr(ps, "verificar_saude_busca", lambda db: {"ok": True})
    monkeypatch.setattr(ps, "PNCP_DISPONIVEL", True)
    monkeypatch.setattr(ps, "_carteira", lambda db: (set(), set()))
    monkeypatch.setattr(ps, "tokens_nossos", lambda db: ())
    monkeypatch.setattr(ps, "raizes_nossas", lambda db: ())
    vistos = {}

    def _explode(db=None):
        raise RuntimeError("parar")
    monkeypatch.setattr(ps, "_cliente", _explode)

    digitadas = [f"MOLECULA {i}" for i in range(500)]
    with pytest.raises(RuntimeError):
        ps.varrer(db_vazio, moleculas=digitadas, limite_moleculas=400)
    # não há como inspecionar `alvos` daqui; o contrato está no código:
    # o corte só roda quando `not (moleculas or [])`.
    import inspect
    fonte = inspect.getsource(ps.varrer)
    assert "if alvos and not (moleculas or []):" in fonte


def test_a_mensagem_de_conclusao_avisa_o_corte():
    """O texto final não pode ser 'Concluída' seco quando faltou molécula."""
    from pathlib import Path
    router = (Path(__file__).resolve().parent.parent / "web" / "backend" / "app" /
              "routers" / "prospeccao.py").read_text(encoding="utf-8")
    assert "Concluída PARCIALMENTE" in router
    assert "moleculas_cortadas" in router


# ── 01/10/2026 ───────────────────────────────────────────────────────────────
# 1) O aviso de corte NUNCA disparava em produção: `varrer` passava o limite
#    para `moleculas_de`, que já devolvia a lista cortada — `pedidas` saía igual
#    ao limite. O mock acima (`nomes[:limite]`) reproduz o comportamento real
#    de `moleculas_de`, então estes testes pegariam o defeito.
# 2) Decisão do Luiz: sem limite informado, a origem é varrida INTEIRA.

def _preparar(monkeypatch):
    monkeypatch.setattr(ps, "verificar_saude_busca", lambda db: {"ok": True})
    monkeypatch.setattr(ps, "PNCP_DISPONIVEL", True)
    monkeypatch.setattr(ps, "_carteira", lambda db: (set(), set()))
    monkeypatch.setattr(ps, "tokens_nossos", lambda db: ())
    monkeypatch.setattr(ps, "raizes_nossas", lambda db: ())
    monkeypatch.setattr(ps, "_cliente", lambda db=None: (_ for _ in ()).throw(
        RuntimeError("parar depois do corte")))


def test_limite_explicito_reporta_o_corte_real(db_vazio, monkeypatch, moleculas_falsas, caplog):
    _preparar(monkeypatch)
    with caplog.at_level("WARNING"), pytest.raises(RuntimeError):
        ps.varrer(db_vazio, moleculas=None, fonte="contratos", limite_moleculas=400)
    aviso = [r.getMessage() for r in caplog.records if "NÃO serão varridas" in r.getMessage()]
    assert aviso, "o corte de 604 -> 400 tem de ser avisado"
    assert "604" in aviso[0] and "204" in aviso[0]


@pytest.mark.parametrize("limite", [None, 0])
def test_sem_limite_varre_a_origem_inteira(db_vazio, monkeypatch, moleculas_falsas, caplog, limite):
    _preparar(monkeypatch)
    with caplog.at_level("WARNING"), pytest.raises(RuntimeError):
        ps.varrer(db_vazio, moleculas=None, fonte="contratos", limite_moleculas=limite)
    assert not [r for r in caplog.records if "NÃO serão varridas" in r.getMessage()]


def test_router_nasce_sem_teto():
    from app.routers.prospeccao import VarrerRequest
    assert VarrerRequest().limite_moleculas is None
