"""Filtro por esfera (Município / Estado / União) nas abas do PNCP — 30/10/2026.

Pedido do Luiz: ver só o que foi publicado por município, por estado, pela
União, ou combinações. Nenhuma tabela do PNCP guardava a esfera; ela vem do
cadastro de órgãos do PNCP (/api/pncp/v1/orgaos/{cnpj} -> esferaId) e fica em
pncp_orgao_esfera, uma linha por CNPJ. Órgão sem esfera conhecida aparece como
"Não identificado" (X) — nunca some calado (regra do silêncio da fonte).
"""
import pytest

from services import esfera_orgao as eo


class _Resp:
    def __init__(self, status, corpo=None):
        self.status_code = status
        self._c = corpo or {}

    def json(self):
        return self._c


class _Sessao:
    def __init__(self, mapa):
        self.mapa, self.urls = mapa, []
        self.headers = {}

    def get(self, url, timeout=None):
        self.urls.append(url)
        cnpj = url.rstrip("/").rsplit("/", 1)[-1]
        r = self.mapa.get(cnpj, _Resp(404))
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def db(db_vazio):
    db_vazio.init_db()
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS pncp_prospeccao (id INTEGER PRIMARY KEY, cnpj_orgao TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS pncp_oportunidades (id INTEGER PRIMARY KEY, cnpj_orgao TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS pncp_cruzamentos (id INTEGER PRIMARY KEY, numero_controle TEXT)")
        conn.executemany("INSERT INTO pncp_prospeccao (cnpj_orgao) VALUES (?)",
                         [("11111111000111",), ("22222222000122",), ("33333333000133",)])
        conn.execute("INSERT INTO pncp_cruzamentos (numero_controle) VALUES ('44444444000144-1-000001/2026')")
    conn.close()
    return db_vazio


def test_normaliza_esfera_do_pncp():
    assert eo.normalizar("F") == "F" and eo.normalizar("e") == "E" and eo.normalizar("M") == "M"
    assert eo.normalizar("D") == "E", "Distrito Federal conta como Estado (decisão do Luiz)"
    assert eo.normalizar("N") == "" and eo.normalizar(None) == ""


def test_completa_os_orgaos_pendentes_e_nao_repete(db):
    s = _Sessao({"11111111000111": _Resp(200, {"esferaId": "M"}),
                 "22222222000122": _Resp(200, {"esferaId": "E"}),
                 "44444444000144": _Resp(200, {"esferaId": "F"})})
    r = eo.completar(db, sessao=s, pausa=0)
    assert r["consultados"] == 4 and r["identificados"] == 3 and not r["interrompido"]
    assert eo.esfera_de(db, "11111111000111") == "M"
    assert eo.esfera_de(db, "44444444000144") == "F"
    assert eo.esfera_de(db, "33333333000133") == ""      # 404: consultado, sem esfera
    s.urls.clear()
    eo.completar(db, sessao=s, pausa=0)
    assert s.urls == [], "órgão já consultado não é consultado de novo"


def test_falha_de_rede_nao_grava_e_para(db):
    """Falha/recusa não vira 'não identificado' gravado: fica pendente e é
    consultado de novo na próxima rodada."""
    import requests
    s = _Sessao({"11111111000111": requests.ConnectionError("caiu"),
                 "22222222000122": _Resp(429)})
    r = eo.completar(db, sessao=s, pausa=0)
    assert r["interrompido"]
    assert eo.pendentes(db)[:1], "nada foi marcado como consultado"
    assert eo.esfera_de(db, "11111111000111") is None


def test_filtro_sql_e_contagem(db):
    s = _Sessao({"11111111000111": _Resp(200, {"esferaId": "M"}),
                 "22222222000122": _Resp(200, {"esferaId": "E"})})
    eo.completar(db, sessao=s, pausa=0)
    conn = db.get_connection()
    try:
        def ids(esferas):
            frag, ps = eo.filtro_sql("cnpj_orgao", esferas)
            sql = "SELECT cnpj_orgao FROM pncp_prospeccao" + (f" WHERE {frag}" if frag else "")
            return sorted(r[0][:2] for r in conn.execute(sql, ps))
        assert ids(None) == ["11", "22", "33"]
        assert ids(["M", "E", "F", "X"]) == ["11", "22", "33"], "tudo marcado = sem filtro"
        assert ids(["M"]) == ["11"]
        assert ids(["E", "M"]) == ["11", "22"]
        assert ids(["X"]) == ["33"], "não identificado tem a sua caixa"
        assert ids(["F"]) == []
        cont = eo.contar(conn, "pncp_prospeccao", "cnpj_orgao", "1=1", [])
        assert cont == {"M": 1, "E": 1, "F": 0, "X": 1}
    finally:
        conn.close()


def test_parametro_da_url():
    assert eo.ler_parametro(None) is None
    assert eo.ler_parametro("") is None
    assert eo.ler_parametro("m,e") == ["M", "E"]
    assert eo.ler_parametro("M,E,F,X") is None, "todas marcadas = sem filtro"
    assert eo.ler_parametro("Z") is None, "valor inválido não filtra nada"


# ── As quatro listagens respeitam o filtro e devolvem a contagem ───────────
@pytest.fixture
def acervo(db_vazio):
    db_vazio.init_db()
    conn = db_vazio.get_connection()
    with conn:
        eo.garantir_tabela(conn)
        conn.executemany("INSERT INTO pncp_orgao_esfera (cnpj, esfera) VALUES (?,?)",
                         [("11111111000111", "M"), ("22222222000122", "E"), ("44444444000144", "F")])
        for cnpj in ("11111111000111", "22222222000122", "44444444000144", "99999999000199"):
            conn.execute("INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, numero_controle, "
                         "status, uf_cliente, visto, primeira_vez_em, data_publicacao) "
                         "VALUES ('00000000000000', 'X', ?, 'CONCORRENTE', 'CE', 0, '2026-10-29', '2026-10-28')",
                         (f"{cnpj}-1-000001/2026",))
            conn.execute("INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, cnpj_orgao, uf, "
                         "data_publicacao) VALUES (?, 'X', ?, 'CE', '2026-10-28')", (f"{cnpj}-p", cnpj))
            conn.execute("INSERT INTO pncp_oportunidades (numero_controle, principio_ativo, cnpj_orgao, uf, "
                         "encerramento_proposta, data_publicacao) VALUES (?, 'X', ?, 'CE', '2099-01-01', "
                         "'2026-10-28')", (f"{cnpj}-o", cnpj))
    conn.close()
    return db_vazio


def _raizes(df, col):
    return sorted(str(v)[:2] for v in df[col])


def test_cruzamentos_e_novidades_filtram_pela_esfera(acervo):
    from services import pncp_service as ps
    df = ps.carregar_cruzamentos(acervo, esferas=["M", "F"])
    assert _raizes(df, "numero_controle") == ["11", "44"]
    assert df.attrs["contagem_esfera"] == {"M": 1, "E": 1, "F": 1, "X": 1}
    assert len(ps.carregar_cruzamentos(acervo)) == 4
    nov = ps.listar_novidades(acervo, esferas=["X"])
    assert _raizes(nov, "numero_controle") == ["99"]
    assert nov.attrs["contagem_esfera"]["X"] == 1


def test_prospeccao_e_oportunidades_filtram_e_contam(acervo):
    from services import prospeccao_service as pr, oportunidades_service as op
    df, total = pr.carregar(acervo, esferas=["E"])
    assert total == 1 and _raizes(df, "cnpj_orgao") == ["22"]
    assert pr.contar_esferas(acervo) == {"M": 1, "E": 1, "F": 1, "X": 1}
    assert pr.resumo(acervo, esferas=["E"])["achados"] == 1, "cartões no mesmo recorte da tabela"
    df, total = op.carregar(acervo, esferas=["M", "E"])
    assert total == 2 and _raizes(df, "cnpj_orgao") == ["11", "22"]
    assert op.contar_esferas(acervo)["F"] == 1
    assert op.resumo(acervo, esferas=["M", "E"])["total"] == 2


# ── Telas ──────────────────────────────────────────────────────────────────
from pathlib import Path  # noqa: E402

_SRC = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src" / "components"


@pytest.mark.parametrize("arquivo", ["PncpTab.jsx", "PncpNovidades.jsx", "ProspeccaoTab.jsx",
                                     "OportunidadesTab.jsx"])
def test_as_quatro_abas_tem_o_filtro_e_buscam_por_efeito(arquivo):
    js = (_SRC / arquivo).read_text(encoding="utf-8")
    assert "<EsferaFiltro" in js and "paramEsferas(esferas)" in js
    assert "esferas.join(',')]" in js, "a busca tem de ser efeito do estado `esferas`"
    assert "contagem_esfera" in js


def test_rotina_diaria_completa_as_esferas():
    from app import rotinas as R
    assert any(n == "esferas_pncp" for n, *_ in R.ROTINAS)
