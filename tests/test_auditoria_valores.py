"""Auditor de integridade dos valores (15/12/2026): só leitura, uma checagem por tipo de erro medido
no dados.db nesse dia. Cada caso plantado abaixo deve acender EXATAMENTE uma checagem."""
import sqlite3

import pytest

from services import auditoria_valores as A

IDS = ["repetida_entre_fontes", "anulacao_sem_origem", "pago_acima_do_empenhado",
       "empenho_repetido_mesma_fonte", "medicamento_sem_molecula", "item_sem_preco", "item_sem_fornecedor"]


def _emp(conn, chave, tipo="empenho", num="1", orgao="O1", valor=100.0, pago=0.0, med=0, mols="", fonte="pb_empenhos",
         processo="P1", data="2026-01-10"):
    conn.execute("INSERT INTO dp_compras (uf, fonte, chave, tipo, data, orgao, fornecedor_raiz, num_empenho, processo, "
                 "valor, valor_pago, medicamento, moleculas) VALUES ('PB',?,?,?,?,?,'12345678',?,?,?,?,?,?)",
                 (fonte, chave, tipo, data, orgao, num, processo, valor, pago, med, mols))


def _item(conn, chave, fonte, raiz="33333333", qtd=10.0, preco=10.0, mols="BEVACIZUMABE"):
    conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, data, descricao, fornecedor_raiz, "
                 "moleculas, molecula_chave, quantidade, valor_unit_homologado) VALUES ('PB',?,?,'SES PB','2026-06-10','X',?,?,?,?,?)",
                 (chave, fonte, raiz, mols, mols, qtd, preco))


@pytest.fixture
def conn(db_vazio):
    from services.dados_publicos import licitacoes, repositorio
    repositorio.garantir_tabelas(db_vazio)
    licitacoes.garantir_tabela(db_vazio)
    c = db_vazio.get_connection()
    with c:
        # 1) mesma compra nas duas fontes do Compras.gov
        _item(c, "cg9253020500079202600002", "compras_gov")
        _item(c, "pp9253020500079202600002-33333333", "comprasgov_preco")
        # 2) anulação sem origem (X1) e anulação COM origem (X2)
        _emp(c, "a1", tipo="anulacao", num="X1", valor=-5.0, processo="PX")
        _emp(c, "a2", tipo="anulacao", num="X2", valor=-5.0, processo="PX")
        _emp(c, "e2", num="X2", valor=10.0, processo="PY")
        # anulação de nº sem origem MAS com empenho anterior do mesmo (fornecedor, processo): a herança do
        # sistema a resolve, então NÃO é órfã (investigação de 15/12/2026: 1.565 das 2.021 da PB)
        _emp(c, "a3", tipo="anulacao", num="X3", valor=-5.0, processo="PZ", data="2026-02-01")
        _emp(c, "e3", num="Z9", valor=10.0, processo="PZ", data="2026-01-05")
        # 3) pago acima do empenhado (R$ 0,02 acima) e pago na tolerância (R$ 0,01 acima)
        _emp(c, "p1", num="P1", valor=100.0, pago=100.02)
        _emp(c, "p2", num="P2", valor=100.0, pago=100.01)
        # 4) o mesmo empenho duas vezes na mesma fonte
        _emp(c, "r1", num="R1", valor=50.0)
        _emp(c, "r2", num="R1", valor=50.0)
        # mesmo nº e valor mas data e processo diferentes = empenhos distintos (33 casos no RJ), NÃO repetição
        _emp(c, "r3", num="R2", valor=50.0, processo="PA", data="2026-03-01")
        _emp(c, "r4", num="R2", valor=50.0, processo="PB", data="2026-04-01")
        # 5) empenho de medicamento sem molécula
        _emp(c, "m1", num="M1", valor=5.0, med=1, mols="")
        # 6) item com quantidade e sem preço; 7) item sem fornecedor
        _item(c, "sp1", "pb_compras", raiz="11111111", qtd=5.0, preco=0.0, mols="ACICLOVIR")
        _item(c, "sf1", "pb_compras", raiz="", qtd=1.0, preco=10.0, mols="")
    return c


@pytest.mark.parametrize("id_", IDS)
def test_cada_checagem_acusa_o_caso_plantado(conn, id_):
    r = {x["id"]: x for x in A.verificar(conn)}
    assert r[id_]["n"] == 1, r[id_]


def test_pago_acima_exemplo_tem_valor_e_uf(conn):
    r = {x["id"]: x for x in A.verificar(conn)}["pago_acima_do_empenhado"]
    assert r["por_uf"] == {"PB": 1} and r["valor"] == 100.0


def test_banco_sem_tabelas_devolve_zero():
    r = A.verificar(sqlite3.connect(":memory:"))
    assert [x["id"] for x in r] == IDS and all(x["n"] == 0 and x["valor"] == 0.0 for x in r)


def test_verificar_nao_grava(conn):
    antes = conn.total_changes
    A.verificar(conn)
    assert conn.total_changes == antes


def test_comparar_so_acusa_aumento(conn):
    r = A.verificar(conn)
    base = {x["id"]: x["n"] for x in r}
    assert A.comparar(r, base) == []                      # igual à base: nada
    assert A.comparar(r, {**base, "anulacao_sem_origem": 0})[0]["id"] == "anulacao_sem_origem"   # subiu
    assert A.comparar(r, {k: v + 5 for k, v in base.items()}) == []    # abaixo da base: nada


# ── T7: rotina diária, relatório em logs/ e alerta no health ────────────────
import json  # noqa: E402
from datetime import date  # noqa: E402

HOJE = date(2026, 12, 15)
BASE_ZERO = {i: 0 for i in IDS}


def test_rotina_grava_relatorio_em_logs_e_nao_toca_o_banco(conn, tmp_path):
    antes = conn.total_changes
    r = A.rodar(conn, pasta=tmp_path, base=BASE_ZERO, hoje=HOJE)
    assert (tmp_path / "auditoria_valores_20261215.txt").exists()
    assert conn.total_changes == antes and r["erros"] == []


def test_alerta_quando_passa_da_linha_de_base(conn, tmp_path):
    base = {**BASE_ZERO, "anulacao_sem_origem": 1}               # há 1 plantada: igual à base, sem alerta
    A.rodar(conn, pasta=tmp_path, base=base, hoje=HOJE)
    assert A.ler_ultimo(tmp_path)["alertas"] == [] or "anulacao_sem_origem" not in [
        a["id"] for a in A.ler_ultimo(tmp_path)["alertas"]]
    r = A.rodar(conn, pasta=tmp_path, base=BASE_ZERO, hoje=HOJE)   # base 0: a plantada vira alerta
    assert "anulacao_sem_origem" in [a["id"] for a in r["alertas"]]
    texto = (tmp_path / "auditoria_valores_20261215.txt").read_text(encoding="utf-8")
    assert "ALERTA" in texto and "anulacao_sem_origem" in texto
    ult = A.ler_ultimo(tmp_path)
    assert ult["gerado_em"].startswith("2026-12-15") and "anulacao_sem_origem" in [a["id"] for a in ult["alertas"]]


def test_sem_linha_de_base_nao_alerta_e_avisa(conn, tmp_path):
    r = A.rodar(conn, pasta=tmp_path, base=None, hoje=HOJE, arquivo_base=tmp_path / "nao_existe.json")
    assert r["alertas"] == [] and r["base_ausente"] is True
    assert "linha de base ausente" in (tmp_path / "auditoria_valores_20261215.txt").read_text(encoding="utf-8")


def test_checagem_com_erro_vira_falha_visivel(tmp_path):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE dp_compras (uf TEXT)")           # tabela existe, colunas não: a consulta quebra
    r = A.rodar(c, pasta=tmp_path, base=BASE_ZERO, hoje=HOJE)
    assert r["erros"] and "ERRO" in (tmp_path / "auditoria_valores_20261215.txt").read_text(encoding="utf-8")


def test_ler_ultimo_sem_arquivo_nao_quebra(tmp_path):
    assert A.ler_ultimo(tmp_path) == {"gerado_em": None, "alertas": [], "erros": []}


def test_funcao_da_rotina_devolve_ok_e_usa_a_conexao_de_leitura(conn, tmp_path, monkeypatch):
    from app import rotinas as R
    monkeypatch.setenv("ONCOPROD_LOG_DIR", str(tmp_path))

    class _DB:
        def get_read_connection(self):
            return conn

    class _B:
        db = _DB()

    assert R.auditoria_valores(_B()) is True
    assert list(tmp_path.glob("auditoria_valores_*.txt"))
    assert "auditoria_valores" in [n for n, *_ in R.ROTINAS]


def test_rota_health_nao_expoe_a_nao_admin(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app import main as M
    monkeypatch.setenv("ONCOPROD_LOG_DIR", str(tmp_path))
    (tmp_path / "auditoria_valores_ultimo.json").write_text(
        json.dumps({"gerado_em": "2026-12-15T06:00:00", "alertas": [{"id": "x", "n": 3, "base": 1}], "erros": []}),
        encoding="utf-8")
    cli = TestClient(M.app)                                   # SEM with: o lifespan abriria o dados.db real
    anonimo = cli.get("/api/health").json()
    assert "auditoria_valores" not in anonimo and set(anonimo) == {"status"}
    monkeypatch.setattr(M, "_admin_no_cabecalho", lambda request: True)
    admin = cli.get("/api/health").json()
    assert admin["auditoria_valores"]["alertas"][0]["id"] == "x"


def test_funcao_da_rotina_devolve_falso_se_uma_checagem_quebra(tmp_path, monkeypatch):
    from app import rotinas as R
    monkeypatch.setenv("ONCOPROD_LOG_DIR", str(tmp_path))
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE dp_compras (uf TEXT)")

    class _B:
        class db:  # noqa: N801
            @staticmethod
            def get_read_connection():
                return c

    assert R.auditoria_valores(_B()) is False
