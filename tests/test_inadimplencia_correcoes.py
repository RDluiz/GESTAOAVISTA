"""
Testes de regressão para os bugs encontrados em 2026-08-04 (dados reais do
usuário — planilha de agosto, consultor Luiz Vergilio):

  1. PERDA/RECUPERAÇÃO não zeravam quando um título mudava de classificação
     (ex.: estava em PERDA num mês, virou RECUPERAÇÃO no mês seguinte com
     perda=0) — o UPSERT tratava o 0 novo como "sem informação" e preservava
     o valor antigo (COALESCE(NULLIF(x,0), antigo)).
  2. A lista/KPIs de inadimplência duplicavam títulos que têm dois documentos
     vinculados no banco de títulos (um DF e um DA para a mesma fatura) — o
     LEFT JOIN casava as duas linhas e inflava contagem e somas.
"""
import pandas as pd
import pytest

from services.titulos_service import TitulosService
from tests.test_inadimplencia_substituicao import (
    montar_xlsx_titulos, _linha_titulos, inserir_titulo, linhas_inad,
)


@pytest.fixture
def svc(db_vazio):
    return TitulosService(db_vazio)


def test_perda_zera_quando_reclassificada_para_recuperacao(svc, db_vazio, tmp_path):
    """Caso real: título em PERDA em julho, RECUPERAÇÃO (perda=0) em agosto —
    a perda tem que ir para 0, não ficar presa no valor antigo."""
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "julho.xlsx", [
        _linha_titulos(203612, 1887086, "MUNIC DE FORTALEZA SMS",
                       **{"PERDA": 519.84, "RECUPERAÇÃO": 0.0}),
    ]))
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "agosto.xlsx", [
        _linha_titulos(203612, 1887086, "MUNIC DE FORTALEZA SMS",
                       **{"PERDA": 0.0, "RECUPERAÇÃO": 519.84}),
    ]))

    linha = linhas_inad(db_vazio, ativo=1).iloc[0]
    assert linha["perda"] == 0.0, "perda deveria zerar após a reclassificação"
    assert linha["recuperacao"] == 519.84

    _, totais, _ = svc.carregar_inadimplencia()
    assert totais["perda"] == 0.0
    assert totais["recuperacao"] == 519.84


def test_export_sem_perda_preserva_valor_anterior(svc, db_vazio, tmp_path):
    """O formato Export não traz PERDA/RECUPERAÇÃO — nesse caso (valor
    realmente ausente, não um 0 explícito) o valor anterior deve ser
    preservado, não zerado."""
    from tests.test_inadimplencia_substituicao import montar_xlsx_export, _linha_export

    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "julho.xlsx", [
        _linha_titulos(203612, 1887086, "MUNIC DE FORTALEZA SMS",
                       **{"PERDA": 519.84, "RECUPERAÇÃO": 0.0}),
    ]))
    svc.importar_inadimplencia(montar_xlsx_export(tmp_path, "agosto_export.xlsx", [
        _linha_export(1887086, 203612, "MUNIC DE FORTALEZA SMS"),
    ]))

    linha = linhas_inad(db_vazio, ativo=1).iloc[0]
    assert linha["perda"] == 519.84, "Export não traz perda — deve preservar o valor anterior"


def test_kpi_pagos_conta_titulos_sem_vinculo_em_titulos(svc, db_vazio, tmp_path):
    """Bug crítico: o KPI Pagos comparava pelo vínculo com a tabela `titulos`,
    que só tem os documentos do CSV diário (dezenas de linhas) enquanto a
    inadimplência tem milhares. Títulos que saíam do relatório mas não tinham
    documento correspondente eram invisíveis — o KPI vivia zerado.

    Aqui NENHUM título é inserido na tabela `titulos`: mesmo assim, o que
    saiu do relatório entre um mês e outro tem que contar como pago.
    """
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "julho.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"VALOR": 1000.0}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"VALOR": 2500.0}),
        _linha_titulos(26000225710, 10003, "HOSPITAL C", **{"VALOR": 700.0}),
    ]))
    res = svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "agosto.xlsx", [
        _linha_titulos(26000225710, 10003, "HOSPITAL C", **{"VALOR": 700.0}),
        _linha_titulos(26000225710, 10004, "HOSPITAL D", **{"VALOR": 900.0}),
    ]))

    # 10001 e 10002 saíram do relatório = pagos, mesmo sem vínculo
    assert res["pagos_inad"] == 2

    _, totais, _ = svc.carregar_inadimplencia()
    assert totais["pagos"] == 3500.0  # 1000 + 2500

    df_pagos, _, _ = svc.carregar_inadimplencia(tipo_exibicao="pagos")
    assert len(df_pagos) == 2
    assert set(df_pagos["titulo"]) == {"10001", "10002"}


def test_titulo_com_doc_df_e_da_nao_duplica_linha(svc, db_vazio, tmp_path):
    """Título com dois documentos vinculados (um DF, um DA — mesma fatura)
    não pode aparecer duas vezes na lista nem duplicar os KPIs."""
    inserir_titulo(db_vazio, "2500809422", "391454", tipo="DF",
                   referencia="28000077164", atribuicao="28000077164")
    inserir_titulo(db_vazio, "1600543560", "391454", tipo="DA",
                   referencia="20260526", atribuicao="28000077164")

    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "agosto.xlsx", [
        _linha_titulos(391454, 77164, "EMPRESA BRASILEIRA DE SERV HOSP EBS",
                       **{"VALOR": 58.79, "PERDA": 58.79, "UF": "PB"}),
    ]))

    df, totais, _ = svc.carregar_inadimplencia()
    assert len(df) == 1, "título com doc DF+DA não pode duplicar a linha"
    assert totais["total"] == 1
    assert totais["perda"] == 58.79, "perda não pode ser contada em dobro"
