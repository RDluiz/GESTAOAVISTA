"""
Testes da baixa automática: quando um título some do CSV diário (foi baixado
no SAP) e o vínculo com a inadimplência é INEQUÍVOCO, a linha da
inadimplência é marcada como baixada — sem esperar a planilha do mês seguinte.

Os quatro critérios (todos obrigatórios):
  1. match único na inadimplência ativa
  2. valor confere (Montante == VALOR)
  3. nenhum outro título ABERTO aponta para a mesma linha
  4. a linha ainda não estava baixada

Na dúvida, NÃO baixa — apenas registra no log.
"""
import pandas as pd
import pytest

from services.titulos_service import TitulosService
from tests.test_inadimplencia_substituicao import (
    montar_xlsx_titulos, _linha_titulos, inserir_titulo,
)


@pytest.fixture
def svc(db_vazio):
    return TitulosService(db_vazio)


def _inserir_titulo_completo(db, ndoc, cnt_cred, tipo, referencia,
                             atribuicao, montante, status="ABERTO"):
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO titulos (ndoc, cnt_cred, tipo, referencia, atribuicao, "
            "montante, status) VALUES (?,?,?,?,?,?,?)",
            (ndoc, cnt_cred, tipo, referencia, atribuicao, montante, status),
        )
        conn.commit()
    finally:
        conn.close()


def _csv(tmp_path, linhas, nome="titulos_vencidos.csv"):
    """Monta um CSV diário mínimo no formato que o importador reconhece."""
    caminho = tmp_path / nome
    with open(caminho, "w", encoding="latin-1") as f:
        f.write("N doc.\tCnt. Créd.\tTipo\tReferência\tAtribuição\tMontante\tNome\n")
        for l in linhas:
            f.write("\t".join(str(x) for x in l) + "\n")
    return str(caminho)


def linha_inad(db, cod_sap, titulo):
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(
            "SELECT * FROM inadimplencia WHERE cod_sap=? AND titulo=?",
            conn, params=[cod_sap, titulo],
        )
        return df.iloc[0].to_dict() if not df.empty else None
    finally:
        conn.close()


def test_baixa_propagada_quando_inequivoco(svc, db_vazio, tmp_path):
    """Caso limpo: um documento, um título, valor batendo → baixa propagada."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2500809422", "391454", "DF",
                             "28000077164", "28000077164", 58.79)

    # CSV novo sem o documento → foi baixado
    res = svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ]))

    assert res["baixas_inad"] == 1
    linha = linha_inad(db_vazio, "391454", "77164")
    assert linha["baixado"] == 1
    assert linha["data_baixa"]
    assert linha["baixa_origem"] == "csv_diario"
    assert linha["baixa_ndoc"] == "2500809422"


def test_nao_baixa_se_outro_documento_segue_aberto(svc, db_vazio, tmp_path):
    """DF+DA da mesma fatura: a nota foi baixada mas a devolução continua
    aberta → a fatura NÃO está quitada, não pode baixar."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2500809422", "391454", "DF",
                             "28000077164", "28000077164", 58.79)
    _inserir_titulo_completo(db_vazio, "1600543560", "391454", "DA",
                             "20260526", "28000077164", 58.79)

    # Só o DF some do CSV; o DA continua na lista
    res = svc.importar_csv(_csv(tmp_path, [
        ["1600543560", "391454", "DA", "20260526", "28000077164", "58,79", "EBSERH"],
    ]))

    assert res["baixas_inad"] == 0
    assert linha_inad(db_vazio, "391454", "77164")["baixado"] == 0


def test_nao_baixa_com_valor_divergente(svc, db_vazio, tmp_path):
    """Sufixo casa mas o valor não bate → provável match errado, não baixa."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2500809422", "391454", "DF",
                             "28000077164", "28000077164", 999.00)

    res = svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ]))

    assert res["baixas_inad"] == 0
    assert linha_inad(db_vazio, "391454", "77164")["baixado"] == 0


def test_baixa_de_titulo_em_recuperacao_sinaliza_conferencia(svc, db_vazio, tmp_path):
    """Recuperação realizada: o título estava em recuperação e foi baixado.
    A baixa vale (os 4 critérios são estritos), mas fica sinalizada."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(201967, 778965, "FMS SOUSA",
                       **{"VALOR": 100.77, "PERDA": 0.0, "RECUPERAÇÃO": 100.77}),
    ]))
    _inserir_titulo_completo(db_vazio, "1600526013", "201967", "DA",
                             "20260522", "06000778965", 100.77)

    res = svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "201967", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ]))

    assert res["baixas_inad"] == 1
    assert res["baixas_conferir"] == 1
    linha = linha_inad(db_vazio, "201967", "778965")
    assert linha["baixado"] == 1
    assert linha["baixa_conferir"] == 1

    # O título também é fechado — o vínculo inequívoco supera a proteção
    conn = db_vazio.get_connection()
    try:
        st = conn.execute("SELECT status FROM titulos WHERE ndoc='1600526013'").fetchone()[0]
    finally:
        conn.close()
    assert st == "PAGO"


def test_baixa_de_titulo_sem_classificacao_nao_pede_conferencia(svc, db_vazio, tmp_path):
    """Título limpo (sem perda/recuperação) baixa direto, sem sinal."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH",
                       **{"VALOR": 58.79, "PERDA": 0.0, "RECUPERAÇÃO": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2500809422", "391454", "DF",
                             "28000077164", "28000077164", 58.79)

    res = svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ]))

    assert res["baixas_inad"] == 1
    assert res["baixas_conferir"] == 0
    assert linha_inad(db_vazio, "391454", "77164")["baixa_conferir"] == 0


def test_nao_baixa_sem_vinculo_na_inadimplencia(svc, db_vazio, tmp_path):
    """Documento baixado que não existe na inadimplência — nada a propagar."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2500000001", "999999", "DF",
                             "12345678901", "12345678901", 500.00)

    res = svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ]))

    assert res["baixas_inad"] == 0
    assert res["baixas_ignoradas"] >= 1


def test_planilha_mensal_reverte_baixa(svc, db_vazio, tmp_path):
    """Se o título reaparece no relatório oficial do mês, ele não estava
    quitado — a baixa do CSV diário é revertida."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "jul.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2500809422", "391454", "DF",
                             "28000077164", "28000077164", 58.79)
    svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ]))
    assert linha_inad(db_vazio, "391454", "77164")["baixado"] == 1

    # Agosto ainda traz o título → não estava pago
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))

    linha = linha_inad(db_vazio, "391454", "77164")
    assert linha["baixado"] == 0
    assert linha["data_baixa"] is None


def test_baixado_aparece_como_zona_no_painel_de_risco(svc, db_vazio, tmp_path):
    """Título baixado sai do radar de risco e ganha a zona 'baixado'."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "ago.xlsx", [
        _linha_titulos(391454, 77164, "EBSERH", **{"VALOR": 58.79, "PERDA": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2500809422", "391454", "DF",
                             "28000077164", "28000077164", 58.79)
    svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ]))

    df, resumo = svc.carregar_painel_risco()
    assert df.iloc[0]["zona"] == "baixado"
    assert resumo["zonas"]["baixado"]["qtd"] == 1
    # Não conta mais como valor em risco
    assert resumo["valor_em_risco"] == 0.0


def test_reaplicar_merge_nao_reabre_titulo_baixado_pelo_csv(svc, db_vazio, tmp_path):
    """Regressão: ao final da importação do Outlook, reaplicar_merge_inadimplencia()
    é chamado. Se o título acabou de ser baixado pelo CSV diário (baixado=1 na
    inadimplência), o merge NÃO pode reabri-lo para ABERTO nem apagar data_pagamento,
    e a data de baixa/pagamento deve respeitar data_arquivo do CSV."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "nov.xlsx", [
        _linha_titulos(386099, 2132221, "COMANDO DA MARINHA",
                       **{"VALOR": 21234.0, "PERDA": 0.0, "RECUPERAÇÃO": 0.0}),
    ]))
    _inserir_titulo_completo(db_vazio, "2501787922", "386099", "DF",
                             "25002132221", "25002132221", 21234.0)

    # 04/11: ainda aberto no CSV
    svc.importar_csv(_csv(tmp_path, [
        ["2501787922", "386099", "DF", "25002132221", "25002132221", "21.234,00", "COMANDO DA MARINHA"],
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ], nome="csv_0411.csv"), data_arquivo="2026-11-04")

    # 06/11: sumiu do CSV -> baixado
    res = svc.importar_csv(_csv(tmp_path, [
        ["9999999999", "391454", "DF", "28000099999", "28000099999", "10,00", "OUTRO"],
    ], nome="csv_0611.csv"), data_arquivo="2026-11-06")
    assert res["baixas_inad"] == 1

    # Simula o passo final de importar_titulos_outlook
    svc.reaplicar_merge_inadimplencia()

    linha = linha_inad(db_vazio, "386099", "2132221")
    assert linha["baixado"] == 1
    assert linha["data_baixa"] == "2026-11-06"

    conn = db_vazio.get_connection()
    try:
        row = conn.execute(
            "SELECT status, data_pagamento, data_arquivo FROM titulos WHERE ndoc='2501787922'"
        ).fetchone()
    finally:
        conn.close()
    assert row[0] == "PAGO"
    assert row[1] == "2026-11-06"
    assert row[2] == "2026-11-04"

