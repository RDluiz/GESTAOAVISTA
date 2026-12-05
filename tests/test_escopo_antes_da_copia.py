"""Etapa 4 do PLANO_ESCALA_100 (06/10/2026) — escopo antes da cópia.

Contratos, Reservas e CMM copiavam a tabela inteira a cada requisição e só
depois filtravam a UF do usuário. Agora o recorte vem primeiro. O contrato
destes testes: o RESULTADO não muda, só a memória.

A prova com dado real foi feita no dados.db de 06/10/2026 (admin, LUIZ,
ALYNE e ROBERTA x 15 rotas: respostas idênticas byte a byte) — ver
docs/PLANO_ESCALA_100.md. Aqui fica a guarda permanente, com dado sintético.
"""
import itertools
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

_APP_OK = True
try:
    from app.routers import contratos as C
    from app.routers import reservas as R
    from app.routers import cmm as M
except Exception:  # pragma: no cover
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app indisponível (SECRET_KEY/.env)")


@pytest.fixture(autouse=True)
def _mapa_sem_producao(mapa_isolado):
    """CORRIGIDO em 04/12/2026: o filtro de UF consulta o mapa de consultores
    (nome de consultor vira as UFs dele) e o mapa, com o cache frio, abria
    o dados.db de produção via get_backend_unsafe()."""


def _contratos():
    linhas = []
    for i, (uf, lab, orgao) in enumerate(itertools.product(
            ["PB", " rn", "SP", "CE ", None, "pb"], ["ROCHE", "PFIZER"], ["HOSPITAL A", "SESA"])):
        linhas.append({"contrato": f"C{i}", "uf_cliente": uf, "laboratorio": lab, "orgao": orgao,
                       "descricao": "PEMBROLIZUMABE 100MG", "principio_ativo": "PEMBROLIZUMABE",
                       "vigencia": "2027-01-01" if i % 2 else "2024-01-01", "saldo": i})
    df = pd.DataFrame(linhas)
    df[C.COL_BUSCA] = C._montar_blob(df)
    return df


ESCOPOS = [None, ["PB", "RN", "CE", "PI", "MA"], ["SP"], [], ["__SEM_ESCOPO__"]]
FILTROS = [{}, {"lab": "roche"}, {"vigencia": "SIM"}, {"termo": "SESA"}, {"uf": "PB"}]


@pytest.mark.parametrize("user_ufs", ESCOPOS)
@pytest.mark.parametrize("filtros", FILTROS)
def test_contratos_resultado_identico(user_ufs, filtros):
    base = _contratos()
    antigo = C._aplicar_filtros(base.copy(), user_ufs=user_ufs, **filtros)
    novo = C._aplicar_filtros(C._fatia_escopo(base, user_ufs), user_ufs=user_ufs, **filtros)
    pd.testing.assert_frame_equal(antigo, novo)


def test_fatia_nao_altera_a_base_em_cache():
    base = _contratos()
    antes = base.copy()
    fatia = C._fatia_escopo(base, ["PB"])
    fatia.loc[:, "saldo"] = -1
    pd.testing.assert_frame_equal(base, antes)


def test_fatia_sem_coluna_de_uf_e_fail_closed():
    df = pd.DataFrame({"contrato": ["X"], "valor": [1]})
    assert C._fatia_escopo(df, ["PB"]).empty
    assert len(C._fatia_escopo(df, None)) == 1


def test_reservas_usa_a_mesma_coluna_das_rotas():
    df = pd.DataFrame({"UF CONTRATO": ["PB", "SP"], "UF FATURAMENTO": ["SP", "PB"]})
    assert R._col_uf_reservas(df) == "UF CONTRATO"
    assert list(R._fatia_escopo_reservas(df, ["PB"])["UF CONTRATO"]) == ["PB"]
    # sem coluna de UF: devolve tudo e a rota decide (caminho por cliente)
    sem = pd.DataFrame({"CLIENTE": ["A"]})
    assert len(R._fatia_escopo_reservas(sem, ["PB"])) == 1


def test_cmm_so_recorta_por_uf_cliente():
    df = pd.DataFrame({"uf": ["PB", "SP"], "valor": [1, 2]})
    # base do CMM sem uf_cliente: não recorta (a regra de vigentes agrupa por uf_cliente)
    assert len(M._fatia_uf(df, ["PB"], exige="uf_cliente")) == 2
    df2 = pd.DataFrame({"uf_cliente": ["PB", "SP"], "valor": [1, 2]})
    assert list(M._fatia_uf(df2, ["PB"], exige="uf_cliente")["uf_cliente"]) == ["PB"]


# ── escopo no WHERE ──────────────────────────────────────────────────────

def test_agg_contratos_filtra_no_sql(db_vazio):
    with sqlite3.connect(db_vazio.db_path) as con:
        con.executemany("INSERT INTO agg_contratos (uf, laboratorio, vigencia_ano, vl_total) VALUES (?,?,?,?)",
                        [("PB", "L", 2026, 1.0), ("SP", "L", 2026, 2.0), ("RN", "L", 2026, 3.0)])
    assert set(db_vazio.carregar_agg_contratos(ufs_permitidas=["pb", "RN"])["uf"]) == {"PB", "RN"}
    assert db_vazio.carregar_agg_contratos(ufs_permitidas=[]).empty  # lista vazia = nada
    assert len(db_vazio.carregar_agg_contratos()) == 3                 # None = tudo


def test_contratos_gerencial_filtra_no_sql(db_vazio):
    with sqlite3.connect(db_vazio.db_path) as con:
        cols = [r[1] for r in con.execute("PRAGMA table_info(contratos)")]
        assert "uf_cliente" in cols
        for i, uf in enumerate(["PB", " pb ", "SP", None]):
            con.execute("INSERT INTO contratos (contrato, descricao, uf_cliente) VALUES (?,?,?)",
                        (f"C{i}", "X", uf))
    assert len(db_vazio.carregar_contratos_gerencial(ufs=["PB"])) == 2
    assert db_vazio.carregar_contratos_gerencial(ufs=[]).empty
    assert len(db_vazio.carregar_contratos_gerencial()) == 4
