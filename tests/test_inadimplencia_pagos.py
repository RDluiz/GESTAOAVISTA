"""
Testes do KPI "Pagos" da visão Inadimplência.

O KPI Pagos mostra o que foi PAGO comparando a importação anterior com a
atual (ex.: estavam em julho e não estão mais em agosto). A importação
marca esses títulos como PAGO na tabela titulos e grava uma cópia da linha
antiga em inadimplencia_pagos (substituída a cada importação).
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


def _setup(db):
    """T1/T2/T3 do mesmo cliente (cod_sap 26000225710)."""
    inserir_titulo(db, "1001", "26000225710", tipo="NF", referencia="10001")
    inserir_titulo(db, "1002", "26000225710", tipo="NF", referencia="10002")
    inserir_titulo(db, "1003", "26000225710", tipo="NF", referencia="10003")


def pagos_no_banco(db):
    conn = db.get_connection()
    try:
        df = pd.read_sql_query("SELECT * FROM inadimplencia_pagos", conn)
        return df.to_dict("records") if not df.empty else []
    finally:
        conn.close()


def test_kpi_pagos_compara_importacoes(svc, db_vazio, tmp_path):
    """Mês 1 com T1/T2; mês 2 só com T2 → T1 é o 'pago' da comparação."""
    _setup(db_vazio)
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "julho.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "JULHO"}),
    ]))
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "agosto.xlsx", [
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "AGOSTO"}),
    ]))

    df, totais, _ = svc.carregar_inadimplencia()
    assert totais["pagos"] == 1000.0  # valor do T1 (HOSPITAL A)
    assert totais["total"] == 1  # visão normal = só agosto

    # Filtro tipo 'pagos' → mostra as linhas pagas
    df_pagos, totais_pagos, _ = svc.carregar_inadimplencia(tipo_exibicao="pagos")
    assert len(df_pagos) == 1
    assert df_pagos.iloc[0]["titulo"] == "10001"
    assert df_pagos.iloc[0]["cliente"] == "HOSPITAL A"
    assert df_pagos.iloc[0]["valor"] == 1000.0
    assert df_pagos.iloc[0]["data_pagamento"]

    # A tabela de pagos registrou a linha antiga
    pagos = pagos_no_banco(db_vazio)
    assert len(pagos) == 1
    assert pagos[0]["cod_sap"] == "26000225710"
    assert pagos[0]["titulo"] == "10001"


def test_kpi_pagos_reimportacao_zera(svc, db_vazio, tmp_path):
    """Reimportar o mesmo arquivo não gera pagos — a comparação é vazia."""
    _setup(db_vazio)
    xlsx = montar_xlsx_titulos(tmp_path, "agosto.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "AGOSTO"}),
    ])
    svc.importar_inadimplencia(xlsx)
    svc.importar_inadimplencia(xlsx)

    _, totais, _ = svc.carregar_inadimplencia()
    assert totais["pagos"] == 0.0
    df_pagos, _, _ = svc.carregar_inadimplencia(tipo_exibicao="pagos")
    assert df_pagos.empty
    assert pagos_no_banco(db_vazio) == []


def test_kpi_pagos_sem_importacao_zero(svc, db_vazio):
    """Sem importação anterior, o KPI Pagos é zero."""
    _, totais, _ = svc.carregar_inadimplencia()
    assert totais["pagos"] == 0.0


def test_mudanca_de_classificacao_nao_eh_pago(svc, db_vazio, tmp_path):
    """O caso real do usuário: título que muda de PERDA → RECUPERAÇÃO NÃO é
    pago — ele continua no relatório (mesmo cod_sap/titulo), só mudou a
    classificação. Se tivesse sido pago, não estaria mais no relatório."""
    # Julho: título em PERDA
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "julho.xlsx", [
        _linha_titulos(26000225710, 1887086, "MUNIC DE FORTALEZA SMS",
                       **{"PERDA": 519.84, "RECUPERAÇÃO": 0.0}),
    ]))
    # Agosto: o MESMO título agora em RECUPERAÇÃO (perda zerada)
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "agosto.xlsx", [
        _linha_titulos(26000225710, 1887086, "MUNIC DE FORTALEZA SMS",
                       **{"PERDA": 0.0, "RECUPERAÇÃO": 519.84}),
    ]))

    # O título continua na inadimplência ativa de agosto (não saiu)
    df, totais, _ = svc.carregar_inadimplencia()
    assert len(df) == 1
    assert totais["recuperacao"] == 519.84  # agora é recuperação
    # Mas NÃO é pago — o KPI Pagos fica zero
    assert totais["pagos"] == 0.0
    df_pagos, _, _ = svc.carregar_inadimplencia(tipo_exibicao="pagos")
    assert df_pagos.empty
    assert pagos_no_banco(db_vazio) == []


def test_csv_diario_nao_marca_pago_se_inad_ativa_mostra_perda(svc, db_vazio, tmp_path):
    """A fatura 77164: o CSV diário a removeu da lista de títulos em aberto,
    mas a inadimplência ativa ainda mostra PERDA=58,79. O sistema NÃO deve
    marcar PAGO — o relatório mensal oficial prevalece.
    """
    # Título no banco (como o CSV diário cria): ndoc 2500809422, DA/DF 77164
    inserir_titulo(db_vazio, "2500809422", "391454", tipo="DF",
                   referencia="28000077164", atribuicao="28000077164")
    # Inadimplência ativa com o 77164 em perda
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "agosto.xlsx", [
        _linha_titulos(391454, 77164, "EMPRESA BRASILEIRA DE SERV HOSP EBS",
                       **{"VALOR": 58.79, "PERDA": 58.79, "UF": "PB"}),
    ]))

    # Simula o CSV diário: o 2500809422 NÃO está mais na lista de abertos
    # (mas o 1600543560, outra representação da mesma fatura, continua)
    import tempfile, os
    csv_path = os.path.join(str(tmp_path), "titulos_vencidos.csv")
    with open(csv_path, "w", encoding="latin-1") as f:
        f.write("N doc.\tNome\tMontante\n")
        f.write("1600543560\tEMPRESA BRASILEIRA DE SERV HOSP EBS\t58.79\n")

    res = svc.importar_csv(csv_path)

    # O 2500809422 NÃO foi marcado PAGO (inadimplência ativa mostra perda)
    from tests.test_inadimplencia_substituicao import titulo_por_ndoc
    t = titulo_por_ndoc(db_vazio, "2500809422")
    assert t["status"] == "ABERTO", "não deve marcar PAGO com inadimplência ativa em perda"
    # O contador de candidatos a pago pode ser 1, mas o título NÃO foi marcado
