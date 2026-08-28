"""
Testes da correção dos KPIs da visão Inadimplência.

Bugs corrigidos (2026-08-04):
  1. Coluna real do relatório é 'PERDA+\nRECUPERAÇÃO' (com quebra de linha
     no nome) — não casava com o COL_MAP e perda_recuperacao ficava NULL.
  2. O relatório de agosto traz 'PERDA MÊS SETEMBRO' e 'PERDA MÊS OUTUBRO'
     (não tem 'PERDA MÊS AGOSTO') — perda_10_outubro não era persistida.
  3. carregar_inadimplencia agora aceita tipo_exibicao por nome de coluna
     e retorna (df, totais, meses_perda) para os KPIs dinâmicos.
"""
import pandas as pd
import pytest

from services.titulos_service import TitulosService, _normalizar_nome_coluna


COLUNAS_REAIS = [
    "LOJA", "COD SAP", "TITULO", "COD.", "CLIENTE", "UF", "CONSULTOR",
    "REGIONAL", "EMISSÃO", "VENCIMENTO", "VALOR", "DF/ DA", "EMPENHO",
    "MÊS", "DIAS EM ATRASO", "PERDA", "RECUPERAÇÃO",
    "PERDA MÊS SETEMBRO", "PERDA MÊS OUTUBRO", "PERDA+\nRECUPERAÇÃO",
]


def montar_xlsx(tmp_path, nome, linhas):
    """Monta .xlsx no formato TITULOS com as colunas reais do relatório."""
    path = tmp_path / nome
    rows = [COLUNAS_REAIS, COLUNAS_REAIS] + linhas
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="TITULOS", header=False, index=False)
    return str(path)


def linha(cod_sap, titulo, cliente, perda=0, recuperacao=0,
          p_setembro=0, p_outubro=0, p_recuperacao=0):
    return [f"OP01", cod_sap, titulo, "1234", cliente, "SP",
            "FULANO", "REGIONAL SP", "2026-07-01", "2026-08-10", 1000.0,
            "NF", "2026NE0001", "AGOSTO/2026", 5, perda, recuperacao,
            p_setembro, p_outubro, p_recuperacao]


@pytest.fixture
def svc(db_vazio):
    return TitulosService(db_vazio)


def linha_do_banco(db, cod_sap, titulo):
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(
            "SELECT * FROM inadimplencia WHERE cod_sap=? AND titulo=?",
            conn, params=[cod_sap, titulo],
        )
        return df.iloc[0].to_dict() if not df.empty else None
    finally:
        conn.close()


def perdas_do_banco(db, cod_sap, titulo):
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(
            "SELECT mes, valor FROM inadimplencia_perda WHERE cod_sap=? AND titulo=?",
            conn, params=[cod_sap, titulo],
        )
        return {r["mes"]: r["valor"] for _, r in df.iterrows()} if not df.empty else {}
    finally:
        conn.close()


def test_normalizar_nome_coluna():
    assert _normalizar_nome_coluna("PERDA+\nRECUPERAÇÃO") == "PERDA+ RECUPERAÇÃO"
    assert _normalizar_nome_coluna("PERDA  MÊS   SETEMBRO") == "PERDA MÊS SETEMBRO"
    assert _normalizar_nome_coluna("  LOJA  ") == "LOJA"


def test_parser_colunas_reais(svc, db_vazio, tmp_path):
    """Colunas reais do relatório (quebra de linha + OUTUBRO) são persistidas."""
    xlsx = montar_xlsx(tmp_path, "agosto.xlsx", [
        linha(26000225710, 10001, "HOSPITAL A", perda=1000.0, recuperacao=500.0,
              p_setembro=200.0, p_outubro=300.0, p_recuperacao=1500.0),
    ])
    res = svc.importar_inadimplencia(xlsx)
    assert "erro" not in res
    assert res["total"] == 1

    r = linha_do_banco(db_vazio, "26000225710", "10001")
    assert r is not None
    assert r["perda"] == 1000.0
    assert r["recuperacao"] == 500.0
    assert r["perda_recuperacao"] == 1500.0
    # Projeções por mês moram na tabela auxiliar
    perdas = perdas_do_banco(db_vazio, "26000225710", "10001")
    assert perdas.get("perda_9_setembro") == 200.0
    assert perdas.get("perda_10_outubro") == 300.0


def test_filtro_tipo_exibicao_por_coluna(svc, db_vazio, tmp_path):
    xlsx = montar_xlsx(tmp_path, "agosto.xlsx", [
        linha(26000225710, 10001, "HOSPITAL A", p_setembro=200.0),
        linha(26000225710, 10002, "HOSPITAL B", p_outubro=300.0),
        linha(26000225710, 10003, "HOSPITAL C"),
    ])
    svc.importar_inadimplencia(xlsx)

    df_set, _, _ = svc.carregar_inadimplencia(tipo_exibicao="perda_9_setembro")
    assert len(df_set) == 1
    assert df_set.iloc[0]["titulo"] == "10001"

    df_out, _, _ = svc.carregar_inadimplencia(tipo_exibicao="perda_10_outubro")
    assert len(df_out) == 1
    assert df_out.iloc[0]["titulo"] == "10002"

    # Aliases antigos continuam funcionando
    df_alias, _, _ = svc.carregar_inadimplencia(tipo_exibicao="perda_2_mes")
    assert len(df_alias) == 1
    assert df_alias.iloc[0]["titulo"] == "10001"

    # Sem filtro de tipo → todas
    df_todas, _, _ = svc.carregar_inadimplencia()
    assert len(df_todas) == 3


def test_totais_e_meses_perda(svc, db_vazio, tmp_path):
    xlsx = montar_xlsx(tmp_path, "agosto.xlsx", [
        linha(26000225710, 10001, "HOSPITAL A", perda=1000.0, recuperacao=500.0,
              p_setembro=200.0, p_outubro=300.0, p_recuperacao=1500.0),
        linha(26000225710, 10002, "HOSPITAL B", perda=50.0, p_setembro=10.0),
        linha(26000225710, 10003, "HOSPITAL C"),
    ])
    svc.importar_inadimplencia(xlsx)

    df, totais, meses_perda = svc.carregar_inadimplencia()

    assert len(df) == 3
    assert totais["total"] == 3
    assert totais["perda"] == 1050.0
    assert totais["recuperacao"] == 500.0
    assert totais["perda_9_setembro"] == 210.0
    assert totais["perda_10_outubro"] == 300.0
    assert totais["perda_recuperacao"] == 1500.0
    # Só meses que o relatório realmente traz
    assert meses_perda == {"perda_9_setembro": "Setembro", "perda_10_outubro": "Outubro"}


def test_totais_nao_mudam_com_tipo_ativo(svc, db_vazio, tmp_path):
    """Totais são da base inteira — ativar um KPI não muda os valores dos outros."""
    xlsx = montar_xlsx(tmp_path, "agosto.xlsx", [
        linha(26000225710, 10001, "HOSPITAL A", perda=1000.0, p_outubro=300.0),
        linha(26000225710, 10002, "HOSPITAL B", p_outubro=700.0),
    ])
    svc.importar_inadimplencia(xlsx)

    _, totais_geral, _ = svc.carregar_inadimplencia()
    _, totais_out, _ = svc.carregar_inadimplencia(tipo_exibicao="perda_10_outubro")

    assert totais_out["perda"] == totais_geral["perda"] == 1000.0
    assert totais_out["perda_10_outubro"] == totais_geral["perda_10_outubro"] == 1000.0


def test_mes_novo_novembro_dinamico(svc, db_vazio, tmp_path):
    """O relatório de setembro trará OUTUBRO/NOVEMBRO — o parser deve reconhecer."""
    colunas = COLUNAS_REAIS + ["PERDA MÊS NOVEMBRO"]
    path = tmp_path / "setembro.xlsx"
    # recria com a coluna extra
    linha_nov = [f"OP01", 26000225710, 10001, "1234", "HOSPITAL A", "SP",
                 "FULANO", "REGIONAL SP", "2026-08-01", "2026-09-10", 1000.0,
                 "NF", "2026NE0001", "SETEMBRO/2026", 5, 1000.0, 0.0,
                 200.0, 300.0, 0.0, 400.0]
    rows = [colunas, colunas, linha_nov]
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="TITULOS", header=False, index=False)

    res = svc.importar_inadimplencia(str(path))
    assert "erro" not in res
    assert res["total"] == 1

    df_visao, totais, meses = svc.carregar_inadimplencia()
    assert "perda_11_novembro" in meses
    assert meses["perda_11_novembro"] == "Novembro"
    assert totais["perda_11_novembro"] == 400.0
    # O pivot trouxe a coluna dinâmica
    assert "perda_11_novembro" in df_visao.columns
    assert float(df_visao.iloc[0]["perda_11_novembro"]) == 400.0


def test_filtros_afetam_totais(svc, db_vazio, tmp_path):
    """KPIs respeitam os filtros de UF/cliente (aplicados via permitidas)."""
    xlsx = montar_xlsx(tmp_path, "agosto.xlsx", [
        linha(26000225710, 10001, "HOSPITAL A", perda=1000.0, p_setembro=200.0),
        linha(26000225711, 10002, "HOSPITAL B", perda=50.0, p_setembro=10.0),
    ])
    svc.importar_inadimplencia(xlsx)

    _, totais_todos, _ = svc.carregar_inadimplencia()
    _, totais_sp, _ = svc.carregar_inadimplencia(permitidas=["SP"])
    # Todas as linhas de teste são UF SP — mas simulando filtro por outra UF:
    _, totais_outra, _ = svc.carregar_inadimplencia(permitidas=["RJ"])

    assert totais_todos["perda"] == 1050.0
    assert totais_sp["perda"] == 1050.0  # todas são SP
    assert totais_outra["perda"] == 0.0  # nenhuma em RJ


def test_permitidas_filtra_totais_e_lista(svc, db_vazio, tmp_path):
    """O filtro de setor (permitidas) corta lista E totais juntos."""
    # Linha em SP e linha em RJ
    def linha_uf(uf, titulo, perda):
        return [f"OP01", 26000225710, titulo, "1234", f"HOSPITAL {titulo}", uf,
                "FULANO", "REGIONAL", "2026-07-01", "2026-08-10", 1000.0,
                "NF", "2026NE0001", "AGOSTO/2026", 5, perda, 0.0,
                0.0, 0.0, 0.0, 0.0]
    path = tmp_path / "ufs.xlsx"
    colunas = COLUNAS_REAIS
    rows = [colunas, colunas,
            linha_uf("SP", 10001, 1000.0),
            linha_uf("RJ", 10002, 500.0)]
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="TITULOS", header=False, index=False)
    svc.importar_inadimplencia(str(path))

    df_sp, totais_sp, _ = svc.carregar_inadimplencia(permitidas=["SP"])
    assert len(df_sp) == 1
    assert df_sp.iloc[0]["titulo"] == "10001"
    assert totais_sp["perda"] == 1000.0
    assert totais_sp["total"] == 1
