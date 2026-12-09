"""A conferência de itens ignora item que não é medicamento (09/12/2026)."""
from services.oportunidades_service import confirmar_moleculas_nos_itens

CONTROLE = "15126437000305-1-004814/2026"
LAB = {"numeroItem": 11, "descricao": "Antibiograma princípio ativo: ciprofloxacino, dosagem: 5",
       "materialOuServico": "M", "quantidade": 3.0}
REMEDIO = {"numeroItem": 2, "descricao": "CIPROFLOXACINO 500 MG COMPRIMIDO",
           "materialOuServico": "M", "quantidade": 100.0}


class _Cliente:
    def __init__(self, itens):
        self._itens = itens

    def listar_itens(self, cnpj, ano, seq):
        return self._itens


def _rodar(itens, objeto="aquisição dos materiais de laboratório"):
    cand = {(CONTROLE, "CIPROFLOXACINO"): {
        "numero_controle": CONTROLE, "objeto": objeto, "titulo": "",
        "quantidade": 0.0, "preco_unitario": 0.0, "valor_total": 0.0}}
    descartes = []
    out = confirmar_moleculas_nos_itens(
        _Cliente(itens), cand, edital_de=lambda k: k[0], molecula_de=lambda k: k[1],
        descartes=descartes)
    return out, descartes


def test_so_antibiograma_nao_confirma_e_vira_descarte():
    out, descartes = _rodar([LAB])
    assert out == {}
    assert descartes and descartes[0]["principio_ativo"] == "CIPROFLOXACINO"


def test_edital_com_remedio_de_verdade_confirma_pelo_remedio():
    out, _ = _rodar([LAB, REMEDIO])
    linha = out[(CONTROLE, "CIPROFLOXACINO")]
    assert linha["confirmado_por"] == "item"
    assert "COMPRIMIDO" in linha["descricao_item"]
    assert linha["quantidade"] == 100.0   # números do item certo, não do disco


def test_cruzamentos_enrich_with_itens_ignora_antibiograma(monkeypatch):
    """Mesmo defeito no caminho de Cruzamentos (pncp_api.enrich_with_itens)."""
    from pncp_api import MatchMode, PNCPClient, SearchConfig

    cliente = PNCPClient.__new__(PNCPClient)
    monkeypatch.setattr(PNCPClient, "degradado", False)

    class _Rep:
        def step(self, *a, **k): ...
        def drain(self): ...

    cfg = SearchConfig.__new__(SearchConfig)
    cfg.match_mode = MatchMode.ITENS
    cfg.max_workers = 1

    def _fake(itens_do_edital):
        monkeypatch.setattr(PNCPClient, "listar_itens",
                            lambda self, *a, **k: itens_do_edital)
        item = {"orgao_cnpj": "15126437000305", "ano": 2026,
                "numero_sequencial": 4814, "_keyword": "CIPROFLOXACINO"}
        return cliente.enrich_with_itens([item], cfg, _Rep())

    assert _fake([LAB]) == []                       # só disco de teste: descarta
    ok = _fake([LAB, REMEDIO])                      # com remédio de verdade: fica
    assert len(ok) == 1
    assert [p["numeroItem"] for p in ok[0]["_itens"]] == [2]
