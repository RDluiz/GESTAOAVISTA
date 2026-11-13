"""Aborto da Prospecção precisa aparecer na tela (13/11/2026).

Relato do Luiz: "quando peço para buscar por origem (nossos contratos, lista
prioritária, REME) ele só acha itens que já tinha achado". Causa: a varredura
abortava na 1ª/2ª molécula ("API instável" — na verdade 204 contado como
falha, ver test_pncp_204_nao_e_falha.py) e:
  · o serviço devolvia `abortado`, mas não dizia ATÉ ONDE tinha ido;
  · a rota escrevia "Concluída." por cima e a tela pintava a caixa de verde.
Como a lista é alfabética, cada clique refazia as mesmas primeiras moléculas.
"""
from pathlib import Path

import services.prospeccao_service as prosp

RAIZ = Path(__file__).resolve().parent.parent


def _mock_canario_ok(monkeypatch):
    monkeypatch.setattr(prosp, "verificar_saude_busca",
                        lambda db, sem_cache=False: {"ok": True})


def test_varrer_reporta_ate_onde_foi_quando_aborta(db_vazio, monkeypatch):
    _mock_canario_ok(monkeypatch)

    def _buscar(client, molecula, ufs, categorias, dias,
                incluir_vencedor=True, estrito=False):
        # A 1ª molécula deixa o cliente "degradado" — a 2ª nem é consultada.
        client.falhas_consecutivas = 10
        return []

    monkeypatch.setattr(prosp, "buscar", _buscar)
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "BEVACIZUMABE", "CETUXIMABE"],
                     ufs=["CE"], fonte="digitada", com_historico=set())
    assert r["abortado"] is True
    assert r["moleculas"] == 3
    assert r["moleculas_varridas"] == 1
    assert r["parou_em"] == "BEVACIZUMABE"


def test_varrer_completo_reporta_todas(db_vazio, monkeypatch):
    _mock_canario_ok(monkeypatch)
    monkeypatch.setattr(prosp, "buscar", lambda *a, **k: [])
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "BEVACIZUMABE"],
                     ufs=["CE"], fonte="digitada", com_historico=set())
    assert not r.get("abortado")
    assert r["moleculas_varridas"] == 2
    assert r["parou_em"] == ""


class _SvcFalso:
    FONTE_DIGITADA = "digitada"

    def __init__(self, r):
        self._r = r

    def varrer(self, db, **kw):
        return self._r


def _rodar_executar(monkeypatch, r):
    from app.routers import prospeccao as rota

    class _B:
        db = None

    monkeypatch.setattr(rota, "_svc", lambda: _SvcFalso(r))
    monkeypatch.setattr("app.deps.get_backend", lambda: _B())
    rota._estado.update({"rodando": True, "erro": "", "abortado": False,
                         "lista_truncada": False, "moleculas_cortadas": 0})
    rota._executar(rota.VarrerRequest(fonte="contratos"), None)
    return dict(rota._estado)


def test_rota_nao_diz_concluida_quando_abortou(monkeypatch):
    st = _rodar_executar(monkeypatch, {
        "ok": True, "achados": 42, "novos": 42, "orgaos": 6,
        "abortado": True, "motivo_aborto": "10 falhas de rede consecutivas",
        "moleculas": 189, "moleculas_varridas": 1, "parou_em": "ABEMACICLIBE"})
    assert st["abortado"] is True
    assert st["mensagem"].startswith("ABORTADA")
    assert "1 de 189" in st["mensagem"]
    assert "ABEMACICLIBE" in st["mensagem"]
    assert "Concluída" not in st["mensagem"]


def test_rota_mostra_falha_quando_nao_ok(monkeypatch):
    st = _rodar_executar(monkeypatch, {"ok": False, "achados": 0,
                                       "erro": "Canário do contrato PNCP falhou"})
    assert st["mensagem"].startswith("Falhou")
    assert "Concluída" not in st["mensagem"]


def test_rota_completa_continua_concluida(monkeypatch):
    st = _rodar_executar(monkeypatch, {"ok": True, "achados": 5, "novos": 1,
                                       "orgaos": 2, "moleculas": 3,
                                       "moleculas_varridas": 3, "parou_em": ""})
    assert st["mensagem"] == "Concluída."
    assert st["abortado"] is False


def test_tela_separa_aborto_da_caixa_verde():
    jsx = (RAIZ / "web" / "frontend" / "src" / "components" /
           "ProspeccaoTab.jsx").read_text(encoding="utf-8")
    assert "(varredura.abortado || varredura.erro)" in jsx
    assert "!varredura.erro && !varredura.abortado" in jsx
