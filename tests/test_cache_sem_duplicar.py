"""Reservas em dobro no Relatório (01/10/2026).

`cache_relatorio_final` tinha 25.820 linhas = exatamente 2 × 12.910 de um
processamento limpo; cada uma das 555 reservas atuais aparecia duas vezes.
`cache_reservas` estava limpo. Causa: `to_sql(replace)` é DROP + CREATE +
INSERT em passos separados, e duas gravações simultâneas (duas requisições
com cache miss logo após a importação) inseriam na mesma tabela.
"""
import threading

import pandas as pd


def _df(n=500, marca="A"):
    return pd.DataFrame({"PEDIDO": [f"{marca}{i}" for i in range(n)], "QTD": [str(i) for i in range(n)]})


def test_gravacoes_simultaneas_nao_duplicam(db_vazio):
    dfs = [_df(800, m) for m in "ABCDEFGH"]
    erros = []

    def gravar(d):
        ok, msg = db_vazio.salvar_dataframe(d, "cache_relatorio_final")
        if not ok:
            erros.append(msg)

    ts = [threading.Thread(target=gravar, args=(d,)) for d in dfs]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert not erros
    salvo = db_vazio.carregar_dataframe("cache_relatorio_final")
    assert len(salvo) == 800, f"cache com {len(salvo)} linhas (esperado 800)"
    assert salvo["PEDIDO"].str[0].nunique() == 1  # uma gravação inteira, não mistura


def test_regravar_substitui(db_vazio):
    db_vazio.salvar_dataframe(_df(10, "A"), "cache_reservas")
    db_vazio.salvar_dataframe(_df(7, "B"), "cache_reservas")
    salvo = db_vazio.carregar_dataframe("cache_reservas")
    assert len(salvo) == 7 and set(salvo["PEDIDO"].str[0]) == {"B"}
    conn = db_vazio.get_connection()
    try:
        sobras = conn.execute("SELECT name FROM sqlite_master WHERE instr(name, '__novo') > 0").fetchall()
    finally:
        conn.close()
    assert not sobras


def test_relatorio_descarta_cache_de_tamanho_errado(db_vazio):
    from services.relatorio_service import RelatorioService

    db_vazio.set_meta("reservas_ultima_importacao", "R1")
    db_vazio.set_meta("contratos_ultima_importacao", "C1")
    db_vazio.set_meta("vendas_ultima_importacao", "V1")
    db_vazio.set_meta("relatorio_cache_sig", "R:R1|C:C1|V:V1")
    db_vazio.salvar_dataframe(pd.concat([_df(5), _df(5)]), "cache_relatorio_final")  # em dobro
    db_vazio.set_meta("relatorio_cache_linhas", "5")

    class _Contratos:
        def carregar_base(self, _):
            return pd.DataFrame()  # força o caminho de reprocessamento

    df, err = RelatorioService(db_vazio, _Contratos()).processar_relatorio_final()
    # Não usou o cache dobrado: foi reprocessar (e aqui a base está vazia).
    assert df is None and "vazia" in err


def test_relatorio_usa_cache_de_tamanho_certo(db_vazio):
    from services.relatorio_service import RelatorioService
    db_vazio.set_meta("relatorio_cache_sig", "R:|C:|V:")
    db_vazio.salvar_dataframe(_df(5), "cache_relatorio_final")
    db_vazio.set_meta("relatorio_cache_linhas", "5")
    df, err = RelatorioService(db_vazio, None).processar_relatorio_final()
    assert err is None and len(df) == 5
