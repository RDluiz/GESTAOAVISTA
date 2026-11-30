"""Ficha da molécula × checklist do KPI — pedido do Luiz, 25/11/2026.

"Aqui em moléculas, conseguimos linkar com o KPI para ver se pedimos
credenciamento do item?" Cada edital aberto (Próximas compras) ganha
`checklist`, com resposta POR ITEM da molécula consultada:

- pedido          · item da molécula no checklist (credenciamento, Autoriz.
                    s/n/ag = autorizado / negado pelo lab / aguardando lab);
- item_nao_pedido · edital no checklist, nenhum item desta molécula — o caso
                    que o casamento por edital (`kpi_nao_captados`) esconde;
- item_incerto    · nenhum item casou, mas há item sem molécula: não afirma
                    "não pedido" (silêncio da fonte);
- nao_captado     · o cálculo olhou e nenhum checklist casou;
- sem_calculo     · edital fora do cálculo — o sistema não sabe;
- item sem molécula cadastrada casa pela MARCA conhecida desta molécula
  (catálogo, nossos contratos, vencedores) ou pelo nome da molécula no
  produto — marcado `por_marca` (25/11/2026);
- módulo KPI desligado → a ficha não diz nada do checklist;
- tabelas do KPI ausentes → fonte indisponível, nunca "não pedimos".
Banco temporário (db_vazio); nada toca o dados.db.
"""
from datetime import date

import pytest

from services import molecula_ficha as F

HOJE = date(2026, 11, 25)
CALC = "2026-11-25T09:22:39"


def _edital(conn, nc, pa="OMALIZUMABE", uf="CE", orgao="ESTADO DO CEARA", pub="2026-11-24"):
    conn.execute("INSERT INTO pncp_oportunidades (numero_controle, principio_ativo, uf, orgao, modalidade, "
                 "data_publicacao, encerramento_proposta, valor_estimado, link, cnpj_orgao) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (nc, pa, uf, orgao, "Pregão - Eletrônico", pub, "2026-12-09", 1000.0, "http://x", "07954480000179"))


def _nc(conn, nc, classe, codigo=None):
    conn.execute("INSERT INTO kpi_nao_captados (numero_controle, classe, codigo_checklist, calculado_em) "
                 "VALUES (?,?,?,?)", (nc, classe, codigo, CALC))


def _item(conn, chave, codigo, seq, produto, molecula, autoriz, cred, retorno=None, status="Solicitado"):
    conn.execute("INSERT INTO kpi_checklist (chave, codigo, seq_norm, produto, autoriz, data_credenciamento, "
                 "data_retorno_lab, status_checklist, data_abertura, ativo) VALUES (?,?,?,?,?,?,?,?,?,1)",
                 (chave, codigo, seq, produto, autoriz, cred, retorno, status, "2026-12-09"))
    conn.execute("INSERT INTO kpi_vinculos (chave, codigo, moleculas) VALUES (?,?,?)", (chave, codigo, molecula))


@pytest.fixture
def db(db_vazio):
    from services import kpi_ligacao, kpi_nao_captados, kpi_processos
    kpi_processos.garantir_tabelas(db_vazio)
    kpi_ligacao.garantir_tabela(db_vazio)
    kpi_nao_captados.garantir_tabelas(db_vazio)
    conn = db_vazio.get_connection()
    with conn:
        # 1) pedido: item de omalizumabe no checklist 100 (aguardando lab)
        _edital(conn, "E1")
        _nc(conn, "E1", "captado", "100")
        _item(conn, "c100-2", "100", "2", "OMLYCLO 150MG ML 1ML INJ SER", "OMALIZUMABE", "ag", "2026-11-23")
        _item(conn, "c100-3", "100", "3", "IFOSFAMIDA 1G", "IFOSFAMIDA", "s", "2026-11-23")
        # 2) edital captado por OUTRA molécula — o item de omalizumabe não foi pedido
        _edital(conn, "E2")
        _nc(conn, "E2", "captado", "200")
        _item(conn, "c200-1", "200", "1", "ZOLADEX LA 10,8", "GOSSERRELINA", "s", "2026-11-20")
        # 3) idem, mas com item sem molécula identificada -> incerto
        _edital(conn, "E3")
        _nc(conn, "E3", "captado", "300")
        _item(conn, "c300-1", "300", "1", "PRODUTO QUALQUER", None, "n", "2026-11-20", "2026-11-22")
        # 4) não captado, com decisão do usuário
        _edital(conn, "E4")
        _nc(conn, "E4", "nao_captado")
        conn.execute("INSERT INTO kpi_nc_decisoes (numero_controle, decisao, usuario, em) VALUES (?,?,?,?)",
                     ("E4", "nao_e_nosso", "admin", CALC))
        # 5) fora do cálculo
        _edital(conn, "E5")
        # 6) negado pelo lab, com retorno
        _edital(conn, "E6")
        _nc(conn, "E6", "data_remarcada", "600")
        _item(conn, "c600-9", "600", "9", "XOLAIR 150MG FR.AMP.+DIL.2ML", "OMALIZUMABE", "n", "2026-11-18", "2026-11-24",
              status="Negado")
    conn.close()
    return db_vazio


def _por_nc(r):
    return {e["numero_controle"]: e["checklist"] for e in r["proximas"]["editais"]}


def test_cada_situacao(db):
    r = F.ficha_mercado(db, "omalizumabe", hoje=HOJE)
    c = _por_nc(r)
    assert c["E1"]["situacao"] == "pedido"
    assert c["E1"]["codigo"] == "100"
    # só o item da molécula consultada — a ifosfamida do mesmo checklist fica fora
    assert c["E1"]["itens"] == [{"seq": "2", "produto": "OMLYCLO 150MG ML 1ML INJ SER",
                                 "autorizacao": "aguardando lab", "credenciamento": "2026-11-23",
                                 "retorno_lab": "", "status": "Solicitado", "por_marca": False}]
    assert c["E2"]["situacao"] == "item_nao_pedido"
    assert c["E3"] == {"codigo": "300", "calculado_em": CALC, "status": "Solicitado", "abertura": "2026-12-09",
                       "situacao": "item_incerto", "sem_molecula": 1,
                       "produtos_sem_molecula": ["PRODUTO QUALQUER"]}
    assert c["E4"] == {"situacao": "nao_captado", "decisao": "nao_e_nosso", "calculado_em": CALC}
    assert c["E5"] == {"situacao": "sem_calculo"}
    assert c["E6"]["situacao"] == "pedido"
    assert c["E6"]["itens"][0]["autorizacao"] == "negado pelo lab"
    assert c["E6"]["itens"][0]["retorno_lab"] == "2026-11-24"
    assert r["fontes"]["checklist_kpi"] == {"ok": True, "calculado_em": CALC}


def test_modulo_kpi_desligado_nao_diz_nada(db):
    r = F.ficha_mercado(db, "omalizumabe", hoje=HOJE, filtro=F.Filtro(com_kpi=False))
    assert "checklist_kpi" not in r["fontes"]
    assert all("checklist" not in e for e in r["proximas"]["editais"])
    assert len(r["proximas"]["editais"]) == 6


def test_sem_tabelas_do_kpi_vira_indisponivel(db_vazio):
    conn = db_vazio.get_connection()
    with conn:
        _edital(conn, "E1")
    conn.close()
    r = F.ficha_mercado(db_vazio, "omalizumabe", hoje=HOJE)
    assert r["fontes"]["checklist_kpi"]["ok"] is False
    assert [e["checklist"] for e in r["proximas"]["editais"]] == [None]


def test_escopo_por_uf_continua_valendo(db):
    conn = db.get_connection()
    with conn:
        _edital(conn, "PB1", uf="PB", orgao="SES PB")
        _nc(conn, "PB1", "captado", "100")
    conn.close()
    r = F.ficha_mercado(db, "omalizumabe", hoje=HOJE, filtro=F.Filtro(ufs={"PB"}))
    assert [(e["uf"], e["checklist"]["situacao"]) for e in r["proximas"]["editais"]] == [("PB", "pedido")]


@pytest.fixture
def db_marca(db):
    conn = db.get_connection()
    with conn:
        # catálogo: XOLAIR é omalizumabe; OMLYCLO não está no catálogo
        conn.execute("INSERT INTO produtos_prioritarios (status, nome, laboratorio, principio_ativo, molecula, marca, "
                     "apresentacao) VALUES (?,?,?,?,?,?,?)",
                     ("Ativo", "XOLAIR | omalizumabe 150 mg", "NOVARTIS", "OMALIZUMABE", "OMALIZUMABE", "XOLAIR",
                      "150 MG PO LIOF"))
        # 7) item pedido pela MARCA, sem molécula cadastrada no checklist
        _edital(conn, "E7")
        _nc(conn, "E7", "captado", "700")
        _item(conn, "c700-1", "700", "1", "XOLAIR 150MG FR.AMP.+DIL.2ML", None, "s", "2026-11-21")
        # 8) item pedido pelo NOME DA MOLÉCULA, sem molécula cadastrada
        _edital(conn, "E8")
        _nc(conn, "E8", "captado", "800")
        _item(conn, "c800-1", "800", "1", "Omalizumabe 150 mg inj", None, "ag", "2026-11-21")
        # 9) marca de OUTRA molécula, sem molécula: não casa — fica "confira"
        _edital(conn, "E9")
        _nc(conn, "E9", "captado", "900")
        _item(conn, "c900-1", "900", "1", "KEYTRUDA 100MG", None, "s", "2026-11-21")
    conn.close()
    return db


def test_item_pedido_pelo_nome_comercial(db_marca):
    c = _por_nc(F.ficha_mercado(db_marca, "omalizumabe", hoje=HOJE))
    assert c["E7"]["situacao"] == "pedido"
    assert [(i["produto"], i["por_marca"], i["autorizacao"]) for i in c["E7"]["itens"]] == [
        ("XOLAIR 150MG FR.AMP.+DIL.2ML", True, "autorizado")]
    assert c["E8"]["situacao"] == "pedido" and c["E8"]["itens"][0]["por_marca"] is True
    assert c["E9"]["situacao"] == "item_incerto"
    assert c["E9"]["produtos_sem_molecula"] == ["KEYTRUDA 100MG"]
    # o item com molécula cadastrada continua marcado como NÃO casado pela marca
    assert c["E1"]["itens"][0]["por_marca"] is False


def test_marca_de_vencedor_tambem_conta(db):
    from services.dados_publicos import licitacoes, repositorio
    repositorio.garantir_tabelas(db)
    licitacoes.garantir_tabela(db)
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, orgao, data, descricao, fornecedor_nome, "
                     "fornecedor_raiz, fornecedor_cnpj, molecula_chave, marca, quantidade, valor_unit_homologado) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("CE", "v1", "compras_gov", "SESA CE", "2026-06-01", "OMALIZUMABE 150 MG", "DIST", "99999999",
                      "99999999000100", "OMALIZUMABE", "OMLYCLO", 10, 900.0))
        _edital(conn, "E10")
        _nc(conn, "E10", "captado", "1000")
        _item(conn, "c1000-1", "1000", "1", "OMLYCLO 150MG ML 1ML INJ SER", None, "ag", "2026-11-22")
    conn.close()
    c = _por_nc(F.ficha_mercado(db, "omalizumabe", hoje=HOJE))
    assert c["E10"]["situacao"] == "pedido" and c["E10"]["itens"][0]["por_marca"] is True
