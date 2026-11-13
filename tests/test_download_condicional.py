"""Download condicional dos arquivos grandes (BA, PE, SC, MG) — 08/11/2026.

Sem rede: a fonte é simulada com o mesmo caminho das reais (catálogo CKAN ->
conferir_versao -> baixar -> mes_de_um_ano)."""
from services.dados_publicos import coleta
from services.dados_publicos.comum import Compra, ErroFonte, conferir_versao, mes_de_um_ano


class Sessao:
    pass


def _fonte(estado):
    """Fonte anual estilo SC: o catálogo diz a versão; baixar conta os downloads."""
    def carregar(sessao, ano):
        conferir_versao(sessao, "SC", {ano}, f"SC|{ano}", estado["rec"])
        if estado.get("falhar"):
            raise ErroFonte("SC: HTTP 503")
        estado["downloads"] += 1
        return [Compra(uf="SC", fonte="sc_empenhos", chave=f"NE|{ano}|1", tipo="empenho", data=f"{ano}-03-10",
                       orgao="FES", unidade="FES", fornecedor_cnpj="11222333000144", fornecedor_nome="X",
                       descricao="TRASTUZUMABE 440 MG", valor=10.0, elemento=30, num_empenho="1", processo="1")], []

    def coletar_mes(sessao, ano, mes):
        return mes_de_um_ano(sessao, "SC", "sc_empenhos", ano, mes, carregar)
    return coletar_mes


def test_nao_baixa_de_novo_arquivo_igual_e_mes_completo(db_vazio, monkeypatch):
    estado = {"rec": {"url": "u", "last_modified": "2026-10-01T10:00", "size": 111}, "downloads": 0}
    monkeypatch.setitem(coleta.FONTES, "SC", _fonte(estado))
    r1 = coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-04", sessao=Sessao())
    assert estado["downloads"] == 1 and r1["SC"]["sem_mudanca"] == 0 and not r1["SC"]["incompletos"]
    r2 = coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-04", sessao=Sessao())
    assert estado["downloads"] == 1 and r2["SC"]["sem_mudanca"] == 2          # nada baixado
    conn = db_vazio.get_connection()
    n = conn.execute("SELECT registros FROM dp_coletas WHERE uf='SC' AND ano_mes='2026-03'").fetchone()[0]
    conn.close()
    assert n == 1                                                             # o mês não foi zerado


def test_arquivo_novo_ou_mes_nunca_lido_baixa(db_vazio, monkeypatch):
    estado = {"rec": {"url": "u", "last_modified": "2026-10-01T10:00", "size": 111}, "downloads": 0}
    monkeypatch.setitem(coleta.FONTES, "SC", _fonte(estado))
    coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-03", sessao=Sessao())
    coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-05", sessao=Sessao())   # abril e maio nunca lidos
    assert estado["downloads"] == 2
    estado["rec"] = {"url": "u", "last_modified": "2026-11-01T10:00", "size": 120}        # governo atualizou
    coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-05", sessao=Sessao())
    assert estado["downloads"] == 3


def test_falha_nao_grava_versao(db_vazio, monkeypatch):
    estado = {"rec": {"url": "u", "last_modified": "2026-10-01T10:00", "size": 111}, "downloads": 0, "falhar": True}
    monkeypatch.setitem(coleta.FONTES, "SC", _fonte(estado))
    r = coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-03", sessao=Sessao())
    assert r["SC"]["incompletos"] == ["2026-03"]
    assert db_vazio.get_meta(coleta.META_VERSOES, "") in ("", None, "{}")
    estado["falhar"] = False
    coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-03", sessao=Sessao())
    assert estado["downloads"] == 1                                           # baixou de novo após a falha


def test_sem_data_de_alteracao_no_catalogo_sempre_baixa(db_vazio, monkeypatch):
    estado = {"rec": {"url": "u"}, "downloads": 0}
    monkeypatch.setitem(coleta.FONTES, "SC", _fonte(estado))
    coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-03", sessao=Sessao())
    coleta.coletar_periodo(db_vazio, ["SC"], "2026-03", "2026-03", sessao=Sessao())
    assert estado["downloads"] == 2
