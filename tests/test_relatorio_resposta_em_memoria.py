"""Relatório: resposta pronta em memória (17/11/2026).

Log de rotas lentas: 99 pedidos acima de 1 s numa semana (mediana 1,5 s) com
o cache do banco válido. O custo era reler as linhas, classificar a REME e
serializar a cada pedido. Agora a resposta serializada fica guardada pela
assinatura (importações + REME) e pelo escopo do usuário.
"""
import json

import pandas as pd

from app.routers import relatorio as rota


class _Backend:
    def __init__(self):
        self.chamadas = 0
        self.db = None

    def processar_relatorio_final(self):
        self.chamadas += 1
        return pd.DataFrame({"uf": ["CE", "PB"], "orgao": ["A", "B"], "PRODUTO": ["X", "Y"]}), None


def _preparar(monkeypatch, sig=("r1", "c1", "v1", (10, 99))):
    rota.invalidar_cache_resposta()
    monkeypatch.setattr(rota, "_assinatura", lambda b: sig)
    monkeypatch.setattr(rota, "escopo_usuario", lambda u, c: (u.get("setor"), None))
    monkeypatch.setattr(rota, "aplicar_filtro_consultor",
                        lambda df, setor, col_uf, col_cliente: df[df[col_uf] == "CE"])
    import app.reme_col as rc
    monkeypatch.setattr(rc, "anexar_por_produto", lambda b, df: None)


def test_segundo_pedido_nao_reprocessa(monkeypatch):
    _preparar(monkeypatch)
    b = _Backend()
    r1 = rota.gerar_relatorio(current_user={}, backend=b)
    r2 = rota.gerar_relatorio(current_user={}, backend=b)
    assert b.chamadas == 1
    assert r1.body == r2.body
    assert json.loads(r1.body)["total"] == 2


def test_escopo_do_consultor_tem_resposta_propria(monkeypatch):
    _preparar(monkeypatch)
    b = _Backend()
    admin = json.loads(rota.gerar_relatorio(current_user={}, backend=b).body)
    consultor = json.loads(rota.gerar_relatorio(current_user={"setor": "LUIZ"}, backend=b).body)
    assert admin["total"] == 2 and consultor["total"] == 1
    assert b.chamadas == 2


def test_importacao_nova_reprocessa(monkeypatch):
    _preparar(monkeypatch)
    b = _Backend()
    rota.gerar_relatorio(current_user={}, backend=b)
    monkeypatch.setattr(rota, "_assinatura", lambda b: ("r2", "c1", "v1", (10, 99)))
    rota.gerar_relatorio(current_user={}, backend=b)
    assert b.chamadas == 2


def test_versao_dados_limpa_a_resposta():
    from app import versao_dados
    assert ("app.routers.relatorio", "invalidar_cache_resposta") in versao_dados.INVALIDADORES
