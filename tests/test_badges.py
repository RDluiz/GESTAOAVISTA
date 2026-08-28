"""Etiquetas do menu lateral (/api/badges).

O que estes testes travam:

1. A primeira sincronização do snapshot de reservas NÃO pode acusar a base
   inteira como "novidade" — a base já existe há meses e não tem histórico de
   primeira aparição. Ela grava uma linha de base e devolve zero.
2. Depois de uma importação nova, só as reservas que não estavam no snapshot
   contam como novas.
3. Vendas soma o valor das linhas da última data de importação.
4. Os dois contadores respeitam o filtro de consultor (UF).

Como rodar (da raiz):
    python -m pytest tests/test_badges.py -v
"""
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

_OK = True
try:
    from app.routers import badges
except Exception:  # pragma: no cover — sem .env/SECRET_KEY o app não importa
    _OK = False

pytestmark = pytest.mark.skipif(not _OK, reason="módulos do app indisponíveis")


# ── banco de mentira, só com o que as etiquetas leem ──────────────────
class _DB:
    def __init__(self, path):
        self.db_path = path

    def get_connection(self):
        return sqlite3.connect(self.db_path, timeout=30)

    @contextmanager
    def _conn_scope(self):
        conn = self.get_connection()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def get_meta(self, chave, default=None):
        with self._conn_scope() as c:
            r = c.execute("SELECT valor FROM app_meta WHERE chave=?", (chave,)).fetchone()
        return r[0] if r else default

    def set_meta(self, chave, valor):
        with self._conn_scope() as c:
            c.execute("INSERT INTO app_meta(chave,valor) VALUES(?,?) "
                      "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (chave, valor))

    def carregar_dataframe(self, tabela):
        with self._conn_scope() as c:
            return pd.read_sql(f"SELECT * FROM [{tabela}]", c)


def _linha_reserva(pv, cod, uf, cliente, valor):
    return {
        "PEDIDO DE VENDA": pv, "COD": cod, "UF CONTRATO": uf,
        "CLIENTE CONTRATO": cliente, "VALOR TOTAL": valor, "RESERVA ATUAL": "SIM",
    }


@pytest.fixture
def backend(tmp_path):
    caminho = str(tmp_path / "t.db")
    with sqlite3.connect(caminho) as conn:
        conn.execute("CREATE TABLE app_meta (chave TEXT PRIMARY KEY, valor TEXT)")
        conn.execute("CREATE TABLE vendas (id INTEGER PRIMARY KEY, uf TEXT, "
                     "cliente TEXT, valor_total REAL, data_importacao TEXT, empenho TEXT)")
        conn.executemany(
            "INSERT INTO vendas (uf, cliente, valor_total, data_importacao, empenho) "
            "VALUES (?,?,?,?,?)",
            [("SP", "HOSP SP", 1000.0, "2026-08-28 10:00:00", "2026NE1"),
             ("BA", "HOSP BA", 500.0, "2026-08-28 10:00:00", "2026NE2"),
             ("SP", "HOSP SP", 9999.0, "2026-08-20 10:00:00", "2026NE3")],
        )
        pd.DataFrame([
            _linha_reserva("1", "10", "SP", "HOSP SP", 100.0),
            _linha_reserva("2", "20", "BA", "HOSP BA", 200.0),
        ]).to_sql("cache_reservas", conn, index=False)
        conn.execute("INSERT INTO app_meta VALUES ('reservas_ultima_importacao','2026-08-27T09:40')")
        conn.execute("INSERT INTO app_meta VALUES ('vendas_ultima_importacao','2026-08-28T10:17')")

    db = _DB(caminho)
    return SimpleNamespace(db=db, contratos=SimpleNamespace(db=db),
                           carregar_resultado_auditoria=lambda: {"total": 0, "dados": []})


def _nova_importacao(backend, ref, linhas):
    """Regrava cache_reservas e avança a marca de importação."""
    with sqlite3.connect(backend.db.db_path) as conn:
        conn.execute("DROP TABLE cache_reservas")
        pd.DataFrame(linhas).to_sql("cache_reservas", conn, index=False)
    backend.db.set_meta("reservas_ultima_importacao", ref)


def test_primeira_sincronizacao_nao_acusa_novidade(backend):
    """Linha de base: a base que já existia não vira '2 reservas novas'."""
    assert badges._badge_reservas(backend, None, None)["valor"] == 0


def test_reserva_nova_entra_na_contagem(backend):
    badges._badge_reservas(backend, None, None)  # cria a linha de base
    _nova_importacao(backend, "2026-08-28T09:40", [
        _linha_reserva("1", "10", "SP", "HOSP SP", 100.0),
        _linha_reserva("2", "20", "BA", "HOSP BA", 200.0),
        _linha_reserva("3", "30", "SP", "HOSP SP", 300.0),
    ])
    info = badges._badge_reservas(backend, None, None)
    assert info["valor"] == 1
    assert info["texto"] == "1"


def test_reserva_nova_respeita_consultor(backend, monkeypatch):
    monkeypatch.setattr(badges, "aplicar_filtro_consultor",
                        lambda df, cons, col_uf="UF", col_cliente="ORGAO":
                        df[df[col_uf] == ("SP" if cons == "X_SP" else "BA")])
    badges._badge_reservas(backend, None, None)
    _nova_importacao(backend, "2026-08-28T09:40", [
        _linha_reserva("1", "10", "SP", "HOSP SP", 100.0),
        _linha_reserva("3", "30", "SP", "HOSP SP", 300.0),
        _linha_reserva("4", "40", "BA", "HOSP BA", 400.0),
    ])
    assert badges._badge_reservas(backend, "X_SP", None)["valor"] == 1
    assert badges._badge_reservas(backend, "X_BA", None)["valor"] == 1
    assert badges._badge_reservas(backend, None, None)["valor"] == 2


def test_vendas_soma_apenas_a_ultima_importacao(backend):
    info = badges._badge_vendas(backend, None, None)
    assert info["valor"] == 1500.0          # 9999 é de uma importação anterior
    assert info["texto"] == "+2 mil"   # arredonda: etiqueta é resumo


def test_vendas_respeita_uf_do_setor(backend):
    assert badges._badge_vendas(backend, None, ["SP"])["valor"] == 1000.0
    assert badges._badge_vendas(backend, None, ["BA"])["valor"] == 500.0


def test_formatacao_do_valor_curto():
    assert badges._fmt_moeda_curta(6_034_971.93) == "+6,0 mi"
    assert badges._fmt_moeda_curta(164_529.32) == "+165 mil"
    assert badges._fmt_moeda_curta(-2_500_000) == "-2,5 mi"


def test_uf_do_remetente():
    assert badges._uf_do_remetente("madson.lopes@ses.pb.gov.br") == "PB"
    assert badges._uf_do_remetente("cofin@saude.ce.gov.br") == "CE"
    assert badges._uf_do_remetente("fulano@gmail.com") is None
