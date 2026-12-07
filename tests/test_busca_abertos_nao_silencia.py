"""Busca de editais EM ABERTO não pode transformar falha em "nada aberto".

Achado na varredura de 13/11/2026 (Oportunidades e Prospecção "somente em
aberto"): HTTP != 200 ou exceção davam `break` e a molécula saía com zero
disputas — sem log no caso do HTTP e sem alimentar o contador de degradação
do cliente. Nas Oportunidades, a página de 50×4 ainda cortava em 200 editais
por molécula em silêncio.
"""
from pathlib import Path

import pytest
import requests

import services.oportunidades_service as op
import services.prospeccao_service as prosp

RAIZ = Path(__file__).resolve().parent.parent


def _resp(status, json=None):
    r = requests.Response()
    r.status_code = status
    import json as _j
    r._content = _j.dumps(json).encode() if json is not None else b""
    return r


class _Cliente:
    timeout = 5

    def __init__(self, respostas):
        self._resp = list(respostas)
        self.falhas = 0
        self.sucessos = 0
        self.params = []
        self.session = self

    def get(self, url, params=None, timeout=None):
        self.params.append(params)
        r = self._resp.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def _registrar_falha(self):
        self.falhas += 1

    def _registrar_sucesso(self):
        self.sucessos += 1


@pytest.mark.parametrize("resp", [_resp(503), _resp(403), requests.ConnectionError("caiu")])
def test_oportunidades_falha_levanta(resp):
    c = _Cliente([resp])
    with pytest.raises(op.BuscaAbertosFalhou):
        op.buscar_abertos(c, "RITUXIMABE", ["CE"])
    assert c.falhas == 1


def test_oportunidades_204_e_vazio_legitimo():
    c = _Cliente([_resp(204)])
    assert op.buscar_abertos(c, "RITUXIMABE", ["CE"]) == []
    assert c.falhas == 0 and c.sucessos == 1


def test_oportunidades_pagina_de_500_e_teto_avisado():
    cheia = {"items": [{"numero_controle_pncp": str(i)} for i in range(500)], "total": 2500}
    c = _Cliente([_resp(200, cheia)] * 4)
    truncados = []
    achados = op.buscar_abertos(c, "DIPIRONA", None, truncados=truncados)
    assert c.params[0]["tam_pagina"] == 500
    assert len(achados) == 2000
    assert truncados == ["DIPIRONA"]


@pytest.mark.parametrize("resp", [_resp(500), requests.Timeout("lento")])
def test_prospeccao_em_aberto_falha_levanta(resp):
    c = _Cliente([resp])
    with pytest.raises(RuntimeError):
        prosp.buscar_em_aberto(c, "RITUXIMABE", ["CE"])
    assert c.falhas == 1


def test_prospeccao_em_aberto_204_e_vazio():
    c = _Cliente([_resp(204)])
    assert prosp.buscar_em_aberto(c, "RITUXIMABE", ["CE"]) == ([], False)


def test_rota_oportunidades_marca_incompleta_com_falha():
    rota = (RAIZ / "web" / "backend" / "app" / "routers" / "oportunidades.py").read_text(encoding="utf-8")
    assert 'not int(r.get("falhas_busca") or 0)' in rota
    jsx = (RAIZ / "web" / "frontend" / "src" / "components" / "OportunidadesTab.jsx").read_text(encoding="utf-8")
    assert "falhas_busca > 0" in jsx
    assert "varredura.resultado && !varredura.erro" in jsx


def test_rota_pncp_nao_diz_concluida_quando_falhou(monkeypatch, caplog):
    # 05/12/2026: o texto do fim saiu do `finally` para `_mensagem_final`.
    # Antes este teste procurava o f-string no fonte; agora roda a rota com
    # um serviço que falha e confere a mensagem que a tela recebe.
    # 07/12/2026 (Fase 3, item 7): MUDOU DE PROPÓSITO. A tela recebia o texto
    # cru da exceção ("Falhou: cliente PNCP indisponível"); agora recebe a
    # mensagem genérica com um id, e o texto da exceção vai só para o log, com
    # o mesmo id. O que o teste protege continua: falha não vira "concluída".
    import logging
    import re
    from types import SimpleNamespace

    import pandas as pd
    from app.routers import pncp as rota

    class _SvcQueFalha:
        def alvos_por_pares(self, db, pares, limite=None):
            return pd.DataFrame([{"cnpj_orgao": p["cnpj"], "principio_ativo": p["principio_ativo"]}
                                 for p in pares])

        def varrer(self, db, alvos, **kw):
            raise RuntimeError("cliente PNCP indisponível")

    monkeypatch.setattr(rota, "_svc", lambda: _SvcQueFalha())
    monkeypatch.setattr("app.deps.get_backend", lambda: SimpleNamespace(db=None))
    monkeypatch.setattr(rota, "_estado", {"rodando": True, "mensagem": "", "erro": "",
                                          "resultado": None, "cancelar": False})
    req = rota.VarrerRequest(pares=[{"cnpj": "00394544000851", "principio_ativo": "RITUXIMABE"}])
    with caplog.at_level(logging.ERROR, logger="oncoprod.erros_api"):
        rota._executar_varredura(req, None)
    msg = rota._estado["mensagem"]
    m = re.fullmatch(r"Falhou: Erro interno \(id ([0-9a-f]{8})\)\. O detalhe ficou no log do servidor\.", msg)
    assert m, msg
    assert "indisponível" not in msg
    assert any(f"[erro {m.group(1)}]" in r.getMessage() and "cliente PNCP indisponível" in r.getMessage()
               for r in caplog.records)
    assert rota._estado["rodando"] is False
    jsx = (RAIZ / "web" / "frontend" / "src" / "pages" / "ContratosPage.jsx").read_text(encoding="utf-8")
    assert "varredura.resultado && !varredura.erro" in jsx


def test_varrer_oportunidades_conta_molecula_que_falhou(db_vazio, monkeypatch):
    monkeypatch.setattr(op, "verificar_saude_busca", lambda db, *a, **k: {"ok": True})

    def _busca(client, m, ufs, truncados=None):
        if m == "BEVACIZUMABE":
            raise op.BuscaAbertosFalhou("PNCP devolveu HTTP 503")
        return []

    monkeypatch.setattr(op, "buscar_abertos", _busca)
    r = op.varrer(db_vazio, moleculas=["ABATACEPTE", "BEVACIZUMABE", "CETUXIMABE"],
                  ufs=["CE"], confirmar_itens=False)
    assert r["falhas_busca"] == 1
    assert "BEVACIZUMABE" in r["falhas_busca_exemplos"][0]
