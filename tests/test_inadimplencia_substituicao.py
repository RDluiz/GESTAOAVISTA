"""
Testes da substituição total da base de inadimplência e da marcação
PAGO/REABERTO em títulos (services/titulos_service.py).

Comportamento decidido em 2026-08-04:
  - A cada importação, a base de inadimplência é a do arquivo novo; linhas
    antigas ficam inativas (ativo=0) como histórico, invisíveis na visão.
  - Títulos que saíram da inadimplência (não estão mais no arquivo) são
    marcados PAGO na tabela titulos (data_pagamento = dia da importação).
  - Títulos PAGO que voltam a aparecer na inadimplência são reabertos como
    ABERTO (data_pagamento limpa) — na importação e na reaplicação pós-CSV.

Usa a fixture db_vazio (banco temporário) — nunca toca o dados.db real.
"""
import pandas as pd
import pytest

from services.titulos_service import TitulosService


# ── Helpers de montagem de planilhas sintéticas ─────────────────────────

COLUNAS_TITULOS = [
    "LOJA", "COD SAP", "TITULO", "COD.", "CLIENTE", "UF", "CONSULTOR",
    "REGIONAL", "EMISSÃO", "VENCIMENTO", "VALOR", "DF/ DA", "EMPENHO",
    "MÊS", "DIAS EM ATRASO", "PERDA", "RECUPERAÇÃO",
]

COLUNAS_EXPORT = [
    "NF", "Empenho", "Cod", "Cliente", "UF", "Valor total",
    "Tipo", "Data doc.", "VencLíquid", "Provisão",
]


def _linha_titulos(cod_sap, titulo, cliente, **extra):
    """Linha do formato manual clássico (aba TITULOS), na ordem das colunas."""
    base = {
        "LOJA": "SP1", "COD SAP": cod_sap, "TITULO": titulo, "COD.": cod_sap,
        "CLIENTE": cliente, "UF": "SP", "CONSULTOR": "FULANO",
        "REGIONAL": "SUDESTE", "EMISSÃO": "2026-07-01",
        "VENCIMENTO": "2026-07-10", "VALOR": 1000.0, "DF/ DA": "NF",
        "EMPENHO": "2026NE0001", "MÊS": "JULHO", "DIAS EM ATRASO": 25,
        "PERDA": 100.0, "RECUPERAÇÃO": 0.0,
    }
    base.update(extra)
    return [base.get(c) for c in COLUNAS_TITULOS]


def montar_xlsx_titulos(tmp_path, nome, linhas):
    """Monta .xlsx no formato manual (aba TITULOS).

    O parser (_parse_inad_formato_titulos) lê com header=0 e depois reatribui
    o cabeçalho a partir da 1ª linha de dados — o relatório original tem 2
    linhas de cabeçalho. Por isso escrevemos COLUNAS 2x antes dos dados.
    """
    path = tmp_path / nome
    rows = [COLUNAS_TITULOS, COLUNAS_TITULOS] + linhas
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="TITULOS", header=False, index=False)
    return str(path)


def _linha_export(nf, cod, cliente, **extra):
    """Linha do formato Export/PBI (aba Export), na ordem das colunas."""
    base = {
        "NF": nf, "Empenho": "2026NE0001", "Cod": cod, "Cliente": cliente,
        "UF": "SP", "Valor total": 1000.0, "Tipo": "NF",
        "Data doc.": "2026-07-01", "VencLíquid": "2026-07-10",
        "Provisão": "",
    }
    base.update(extra)
    return [base.get(c) for c in COLUNAS_EXPORT]


def montar_xlsx_export(tmp_path, nome, linhas):
    """Monta .xlsx no formato Export (aba Export) — cabeçalho na 1ª linha."""
    path = tmp_path / nome
    rows = [COLUNAS_EXPORT] + linhas
    df = pd.DataFrame(rows)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Export", header=False, index=False)
    return str(path)


# ── Helpers de banco ────────────────────────────────────────────────────

def inserir_titulo(db, ndoc, cnt_cred, tipo="NF", referencia="",
                   atribuicao="", status="ABERTO", data_pagamento=None):
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO titulos (ndoc, cnt_cred, tipo, referencia, "
            "atribuicao, status, data_pagamento) VALUES (?,?,?,?,?,?,?)",
            (ndoc, cnt_cred, tipo, referencia, atribuicao, status, data_pagamento),
        )
        conn.commit()
    finally:
        conn.close()


def titulo_por_ndoc(db, ndoc):
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(
            "SELECT * FROM titulos WHERE ndoc=?", conn, params=[ndoc]
        )
        return df.iloc[0].to_dict() if not df.empty else None
    finally:
        conn.close()


def linhas_inad(db, ativo=None):
    conn = db.get_connection()
    try:
        sql = "SELECT * FROM inadimplencia"
        params = None
        if ativo is not None:
            sql += " WHERE ativo=?"
            params = [ativo]
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


# ── Cenários ────────────────────────────────────────────────────────────

@pytest.fixture
def svc(db_vazio):
    return TitulosService(db_vazio)


def _setup_titulos(db):
    """T1/T2/T3 do mesmo cliente (cod_sap 26000225710), docs 10001/10002/10003."""
    inserir_titulo(db, "1001", "26000225710", tipo="NF", referencia="10001")
    inserir_titulo(db, "1002", "26000225710", tipo="NF", referencia="10002")
    inserir_titulo(db, "1003", "26000225710", tipo="NF", referencia="10003")


def test_mes1_importa_e_vincula(svc, db_vazio, tmp_path):
    _setup_titulos(db_vazio)
    xlsx = montar_xlsx_titulos(tmp_path, "mes1.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "JULHO"}),
    ])

    res = svc.importar_inadimplencia(xlsx)

    assert "erro" not in res
    assert res["fonte"] == "TITULOS_MANUAL"
    assert res["total"] == 2
    assert res["vinculados"] == 2
    assert res["pagos"] == 0

    t1 = titulo_por_ndoc(db_vazio, "1001")
    assert t1["status"] == "ABERTO"
    assert t1["inad_mes"] == "JULHO"
    assert t1["consultor"] == "FULANO"

    # Título que nunca esteve na inadimplência fica intocado
    t3 = titulo_por_ndoc(db_vazio, "1003")
    assert t3["status"] == "ABERTO"
    assert t3["inad_mes"] is None

    inad = linhas_inad(db_vazio)
    assert len(inad) == 2
    assert (inad["ativo"] == 1).all()


def test_mes2_substitui_e_marca_pago(svc, db_vazio, tmp_path):
    _setup_titulos(db_vazio)
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "mes1.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "JULHO"}),
    ]))

    res = svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "mes2.xlsx", [
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "AGOSTO"}),
        _linha_titulos(26000225710, 10003, "HOSPITAL C", **{"MÊS": "AGOSTO"}),
    ]))

    assert res["pagos"] == 1  # T1 saiu do arquivo

    t1 = titulo_por_ndoc(db_vazio, "1001")
    assert t1["status"] == "PAGO"
    assert t1["data_pagamento"]  # preenchido com a data da importação

    t2 = titulo_por_ndoc(db_vazio, "1002")
    assert t2["status"] == "ABERTO"
    assert t2["inad_mes"] == "AGOSTO"

    # Histórico preservado: 3 linhas, só 2 ativas (a visão mostra a base nova)
    inad = linhas_inad(db_vazio)
    assert len(inad) == 3
    assert (inad["ativo"] == 1).sum() == 2
    assert (inad["ativo"] == 0).sum() == 1
    df_visao, _, _ = svc.carregar_inadimplencia()
    assert len(df_visao) == 2


def test_mes3_reativa_quem_voltou(svc, db_vazio, tmp_path):
    _setup_titulos(db_vazio)
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "mes1.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "JULHO"}),
    ]))
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "mes2.xlsx", [
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "AGOSTO"}),
        _linha_titulos(26000225710, 10003, "HOSPITAL C", **{"MÊS": "AGOSTO"}),
    ]))
    id_t1_inativo = linhas_inad(db_vazio).query("titulo == '10001'").iloc[0]["id"]

    res = svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "mes3.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "SETEMBRO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "SETEMBRO"}),
        _linha_titulos(26000225710, 10003, "HOSPITAL C", **{"MÊS": "SETEMBRO"}),
    ]))

    assert res["pagos"] == 0

    t1 = titulo_por_ndoc(db_vazio, "1001")
    assert t1["status"] == "ABERTO"
    assert t1["data_pagamento"] is None
    assert t1["inad_mes"] == "SETEMBRO"

    # A linha antiga foi REATIVADA no mesmo id — nada duplicou
    inad = linhas_inad(db_vazio)
    assert len(inad) == 3
    assert (inad["ativo"] == 1).all()
    assert id_t1_inativo in inad["id"].tolist()


def test_reaplicar_reabre_titulo_pago(svc, db_vazio, tmp_path):
    _setup_titulos(db_vazio)
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "mes1.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10003, "HOSPITAL C", **{"MÊS": "JULHO"}),
    ]))

    # Simula o CSV diário marcando T2 como pago (sumiu da lista de abertos)
    conn = db_vazio.get_connection()
    conn.execute(
        "UPDATE titulos SET status='PAGO', data_pagamento='2026-08-01' WHERE ndoc='1002'"
    )
    conn.commit()
    conn.close()

    res = svc.reaplicar_merge_inadimplencia()

    assert res["pagos"] == 0  # reaplicação não marca PAGO — só a importação
    assert set(res["ndocs_vinculados"]) == {"1001", "1002", "1003"}

    # Como T2 ainda está na inadimplência ativa, foi reaberto
    t2 = titulo_por_ndoc(db_vazio, "1002")
    assert t2["status"] == "ABERTO"
    assert t2["data_pagamento"] is None


def test_reaplicar_sem_dados_retorna_shape(svc, db_vazio):
    res = svc.reaplicar_merge_inadimplencia()
    assert res == {"total": 0, "vinculados": 0, "sem_vinculo": 0,
                   "ndocs_vinculados": [], "pagos": 0}


def test_reimportar_mesmo_arquivo_nao_gera_pagos(svc, db_vazio, tmp_path):
    _setup_titulos(db_vazio)
    xlsx = montar_xlsx_titulos(tmp_path, "mes1.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "JULHO"}),
    ])

    r1 = svc.importar_inadimplencia(xlsx)
    r2 = svc.importar_inadimplencia(xlsx)

    assert r1["pagos"] == 0
    assert r2["pagos"] == 0
    assert titulo_por_ndoc(db_vazio, "1001")["status"] == "ABERTO"
    assert titulo_por_ndoc(db_vazio, "1002")["status"] == "ABERTO"
    assert len(linhas_inad(db_vazio)) == 2


def test_troca_de_formato_substitui_base(svc, db_vazio, tmp_path):
    """O caso que duplicava antes: mês 1 no formato TITULOS, mês 2 no Export."""
    _setup_titulos(db_vazio)
    svc.importar_inadimplencia(montar_xlsx_titulos(tmp_path, "mes1.xlsx", [
        _linha_titulos(26000225710, 10001, "HOSPITAL A", **{"MÊS": "JULHO"}),
        _linha_titulos(26000225710, 10002, "HOSPITAL B", **{"MÊS": "JULHO"}),
    ]))

    res = svc.importar_inadimplencia(montar_xlsx_export(tmp_path, "mes2_export.xlsx", [
        _linha_export(10002, 26000225710, "HOSPITAL B"),
        _linha_export(10003, 26000225710, "HOSPITAL C"),
    ]))

    assert res["fonte"] == "PBI_EXPORT"
    assert res["pagos"] == 1  # T1 saiu — as fontes agora se substituem

    assert titulo_por_ndoc(db_vazio, "1001")["status"] == "PAGO"
    df_visao, _, _ = svc.carregar_inadimplencia()
    assert len(df_visao) == 2  # visão = só o Export

    # O upsert preserva campos que o Export não traz (ex.: consultor)
    t2_linha = linhas_inad(db_vazio).query("titulo == '10002'").iloc[0]
    assert t2_linha["fonte"] == "PBI_EXPORT"
    assert t2_linha["consultor"] == "FULANO"
