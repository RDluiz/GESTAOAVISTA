"""HTTP 204 do PNCP é resposta válida ("sem conteúdo"), não falha de rede.

DEFEITO medido em 13/11/2026: `listar_atas` contava qualquer status != 200
como falha. Quase nenhum edital tem ata (na base, 4 de 897 editais com
vigência), e o PNCP responde 204 quando não há ata. Com 5 desses o cliente
ficava `degradado`, a Prospecção abortava na 1ª/2ª molécula dizendo "API do
PNCP instável" — e a tela mostrava "Concluída". Cada clique refazia as mesmas
primeiras moléculas da lista; o Luiz via "só acha o que já tinha achado".
"""
import requests

from pncp_api import PNCPClient, ProgressReporter, SearchConfig  # type: ignore

CNPJ = "07735178000120"


def _resp(status, corpo=b""):
    r = requests.Response()
    r.status_code = status
    r._content = corpo
    return r


def _cliente(atas=204, itens=200, resultados=204):
    c = PNCPClient()

    def get(url, params=None, timeout=None):
        if url.endswith("/atas"):
            return _resp(atas)
        if url.endswith("/resultados"):
            return _resp(resultados, b"[]" if resultados == 200 else b"")
        if url.endswith("/itens"):
            return _resp(itens, b"[]" if itens == 200 else b"")
        return _resp(200, b"{}")

    c.session.get = get
    return c


def _editais(n):
    return [{"orgao_cnpj": CNPJ, "ano": 2026, "numero_sequencial": i,
             "tipo_documento": "edital", "_itens": [{"numeroItem": 1}]}
            for i in range(1, n + 1)]


def test_atas_204_e_vazio_sem_falha():
    c = _cliente(atas=204)
    assert c.listar_atas(CNPJ, 2026, 148) == []
    assert c.falhas_consecutivas == 0


def test_atas_204_zera_contador():
    c = _cliente(atas=204)
    c.falhas_consecutivas = 3
    c.listar_atas(CNPJ, 2026, 148)
    assert c.falhas_consecutivas == 0


def test_atas_500_continua_sendo_falha():
    c = _cliente(atas=500)
    assert c.listar_atas(CNPJ, 2026, 148) == []
    assert c.falhas_consecutivas == 1


def test_resultados_204_sem_falha_e_500_com_falha():
    c = _cliente(resultados=204)
    assert c.listar_resultados_item(CNPJ, 2026, 1, 1) == []
    assert c.falhas_consecutivas == 0
    c = _cliente(resultados=503)
    c.listar_resultados_item(CNPJ, 2026, 1, 1)
    assert c.falhas_consecutivas == 1


def test_resultados_200_zera_contador():
    c = _cliente(resultados=200)
    c.falhas_consecutivas = 4
    c.listar_resultados_item(CNPJ, 2026, 1, 1)
    assert c.falhas_consecutivas == 0


def test_itens_204_sem_falha_e_500_com_falha():
    c = _cliente(itens=204)
    assert c._listar_itens_http(CNPJ, 2026, 1) == []
    assert c.falhas_consecutivas == 0
    c = _cliente(itens=502)
    assert c._listar_itens_http(CNPJ, 2026, 1) == []
    assert c.falhas_consecutivas == 1


def test_quarenta_editais_sem_ata_nao_degradam_o_cliente():
    """O cenário real da Prospecção: antes deste conserto, 5 editais sem ata
    bastavam para `degradado=True` e a varredura abortava."""
    c = _cliente(atas=204, resultados=204)
    c.enrich_with_vencedor(_editais(40), SearchConfig.from_defaults(),
                           ProgressReporter(None, total=1))
    assert c.falhas_consecutivas == 0
    assert c.degradado is False


def test_servidor_caindo_ainda_degrada():
    """A válvula continua viva: 5xx em série ainda derruba."""
    c = _cliente(atas=503, resultados=503)
    c.enrich_with_vencedor(_editais(40), SearchConfig.from_defaults(),
                           ProgressReporter(None, total=1))
    assert c.degradado is True
