"""Aba Reservas: o teto de 5.000 cortava a lista E os totais, sem avisar (10/11/2026).

Medido numa cópia do banco: `cache_reservas` tem 13.698 linhas; sem filtro a
rota devolvia `total: 5000` e `/reservas/totais` somava valor e média só das
5.000 primeiras ("Limita ao mesmo head da listagem para consistência") — a
tela mostrava "5.000 registros" e uma soma de 37% do acervo como se fosse tudo.

Regra: a LISTA continua limitada (é o que a tela aguenta), mas diz o total
verdadeiro e que foi cortada; os TOTAIS são sempre do conjunto filtrado inteiro.
"""
import pandas as pd
import pytest

from app.routers import reservas as R

ADMIN = {"username": "admin", "role": "admin"}


@pytest.fixture
def sete(monkeypatch):
    df = pd.DataFrame({"CONTRATO": [f"C{i}" for i in range(7)], "UF": ["PB"] * 7,
                       "CLIENTE": ["SES PB"] * 7, "VALOR": ["10,00"] * 7,
                       "RESERVA ATUAL": ["SIM"] * 7})
    monkeypatch.setattr(R, "_carregar_reservas", lambda backend, user_ufs=None, clientes=None: df.copy())
    monkeypatch.setattr(R, "_adicionar_processo", lambda d: d.assign(PROCESSO=""))
    monkeypatch.setattr(R, "get_user_ufs", lambda u: None)
    monkeypatch.setattr(R, "LIMITE_LISTAGEM", 5)
    return df


def _listar(**k):
    return R.listar_reservas(termo=k.get("termo"), uf=None, consultor=None, atual=None,
                             current_user=ADMIN, backend=object())


def _totais(**k):
    return R.totais_reservas(termo=k.get("termo"), uf=None, consultor=None, atual=None,
                             current_user=ADMIN, backend=object())


def test_lista_cortada_diz_o_total_verdadeiro(sete):
    r = _listar()
    assert len(r["reservas"]) == 5
    assert r["total"] == 7 and r["truncado"] is True and r["limite"] == 5


def test_lista_que_cabe_no_limite_nao_e_truncada(sete, monkeypatch):
    monkeypatch.setattr(R, "LIMITE_LISTAGEM", 7)
    r = _listar()
    assert len(r["reservas"]) == 7 and r["total"] == 7 and r["truncado"] is False


def test_totais_somam_o_conjunto_inteiro_e_nao_so_o_que_a_lista_mostra(sete):
    r = _totais()
    assert r["total"] == 7
    assert r["soma_valor"] == pytest.approx(70.0)


def test_tela_avisa_quando_a_lista_foi_cortada():
    from pathlib import Path
    pagina = (Path(__file__).resolve().parent.parent / "web" / "frontend" / "src" / "pages"
              / "ReservasPage.jsx").read_text(encoding="utf-8")
    assert "data.truncado" in pagina and "data.limite" in pagina
