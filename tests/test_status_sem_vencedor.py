"""Status SEM_VENCEDOR — item fracassado, deserto ou anulado (09/11/2026).

Medido no dados.db em 09/11/2026: das 4.443 linhas INDEFINIDO do cruzamento
com proposta encerrada, 1.959 (44%) tinham, no cache de itens, situação
"Fracassado" (1.136), "Deserto" (727) ou "Anulado/Revogado/Cancelado" (96).
Não é "o PNCP ainda não divulgou o vencedor": é "ninguém venceu". O olho
mostrava as duas coisas com a mesma cor amarela e o mesmo rótulo.

Plano: docs/superpowers/plans/2026-11-09-status-sem-vencedor.md
"""


def test_pncp_cruzamentos_tem_situacao_item(db_vazio):
    conn = db_vazio.get_connection()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(pncp_cruzamentos)")]
    assert "situacao_item" in cols


# --- transporte: item do PNCP -> linha do cruzamento -> banco -------------

ALVO = {"cnpj_orgao": "07954571000104", "principio_ativo": "PEMBROLIZUMABE",
        "orgao": "SESA CE", "uf_cliente": "CE", "contratos": "", "data_referencia": "",
        "vigencia_max": ""}
REG = {"Nº Controle PNCP": "07954571000104-1-000010/2026", "Tipo": "Edital",
       "numero_controle_pncp": "07954571000104-1-000010/2026", "Data Publicação": "2026-03-01"}


def _item(**extra):
    item = {"numero_item": "3", "descricao": "PEMBROLIZUMABE 100MG", "quantidade": 10,
            "preco_estimado": 0, "fornecedor": "", "cnpj_fornecedor": "",
            "qtd_homologada": 0, "preco_homologado": 0, "valor_homologado": 0,
            "contratacao_origem": "", "abertura_proposta": "2026-03-01",
            "encerramento_proposta": "2026-03-15"}
    item.update(extra)
    return item


def test_linha_cruzamento_carrega_a_situacao_do_item():
    from services.pncp_service import _linha_cruzamento
    linha = _linha_cruzamento(ALVO, REG, _item(situacao_item="Fracassado"),
                              tokens=(), raizes=())
    assert linha["situacao_item"] == "Fracassado"


def test_persistir_grava_a_situacao_do_item(db_vazio):
    from services import pncp_service as svc
    linha = svc._linha_cruzamento(ALVO, REG, _item(situacao_item="Deserto"),
                                  tokens=(), raizes=())
    svc._persistir(db_vazio, [linha], [])
    conn = db_vazio.get_connection()
    assert conn.execute("SELECT situacao_item FROM pncp_cruzamentos").fetchone()[0] == "Deserto"


# --- a decisão pura ---------------------------------------------------------

from datetime import date, timedelta  # noqa: E402

import pytest  # noqa: E402

from services.pncp_service import (  # noqa: E402
    STATUS_ABERTO, STATUS_CONCORRENTE, STATUS_INDEFINIDO, STATUS_SEM_VENCEDOR,
    status_do_item,
)

ONTEM = (date.today() - timedelta(days=1)).isoformat()
AMANHA = (date.today() + timedelta(days=1)).isoformat()


@pytest.mark.parametrize("sit", ["Fracassado", "DESERTO", " deserto ", "Anulado/Revogado/Cancelado"])
def test_encerrado_sem_fornecedor_com_situacao_terminal_e_sem_vencedor(sit):
    assert status_do_item(ONTEM, "", "", sit, tokens=(), raizes=()) == STATUS_SEM_VENCEDOR


@pytest.mark.parametrize("sit", ["Em andamento", "Homologado", "", None, "Suspenso"])
def test_encerrado_sem_fornecedor_e_sem_situacao_terminal_fica_indefinido(sit):
    assert status_do_item(ONTEM, "", "", sit, tokens=(), raizes=()) == STATUS_INDEFINIDO


def test_fornecedor_declarado_manda_mesmo_com_situacao_fracassado():
    assert status_do_item(ONTEM, "CM HOSPITALAR", "12345678000199", "Fracassado",
                          tokens=(), raizes=()) == STATUS_CONCORRENTE


def test_proposta_aberta_vence_tudo():
    assert status_do_item(AMANHA, "", "", "Deserto", tokens=(), raizes=()) == STATUS_ABERTO


# --- o olho (carregar_flags) e o resumo ------------------------------------

HOJE = date.today()
INICIO = (HOJE - timedelta(days=200)).isoformat()
VIGENCIA = (HOJE + timedelta(days=165)).isoformat()
CNPJ_CE = "07954571000104"
PA_CE = "PEMBROLIZUMABE"
NOSSA = "KEYTRUDA 100MG 4ML SOL INJ X 4ML"


def _contrato(conn):
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("12844-03-2026", "07.954.571/0001-04", "SESA CE", "CE", PA_CE,
                  NOSSA, VIGENCIA, INICIO, 1000.0))


OUTRA_DOSE = "PEMBROLIZUMABE 50MG SOL INJ"   # não casa com a nossa apresentação


def _achado(conn, controle, dias_atras, status, situacao_item, numero_item="1",
            descricao=OUTRA_DOSE):
    conn.execute("""INSERT INTO pncp_cruzamentos
                    (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente,
                     numero_controle, numero_item, data_publicacao, posterior, status,
                     fornecedor, descricao_item, situacao_item,
                     encerramento_proposta)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (CNPJ_CE, PA_CE, "SESA CE", "CE", controle, numero_item,
                  (HOJE - timedelta(days=dias_atras)).isoformat(), 1, status,
                  "", descricao, situacao_item,
                  (HOJE - timedelta(days=dias_atras - 10)).isoformat()))


def _flag(db):
    """A flag da APRESENTAÇÃO da nossa linha de contrato — é ela que pinta o
    olho (`flagDaLinha` tenta a chave com descrição antes da agregada)."""
    from services.pncp_service import carregar_flags, chave_alvo, _norm
    flags = carregar_flags(db)
    return flags[f"{chave_alvo(CNPJ_CE, PA_CE)}|{_norm(NOSSA)}"]


def test_olho_fica_sem_vencedor_quando_todo_achado_posterior_e_sem_vencedor(db_vazio):
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 60, STATUS_SEM_VENCEDOR, "Deserto")
    _achado(conn, "C-2", 30, STATUS_SEM_VENCEDOR, "Fracassado")
    conn.commit(); conn.close()
    flag = _flag(db_vazio)
    assert flag["status"] == STATUS_SEM_VENCEDOR
    assert flag["situacao_item"] == "Fracassado", "a situação é a do achado mais recente"


def test_olho_sem_vencedor_tambem_quando_a_apresentacao_casa(db_vazio):
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 30, STATUS_SEM_VENCEDOR, "Deserto", descricao=NOSSA)
    conn.commit(); conn.close()
    flag = _flag(db_vazio)
    assert flag["status"] == STATUS_SEM_VENCEDOR
    assert flag["situacao_item"] == "Deserto"


def test_olho_fica_indefinido_se_algum_posterior_ainda_esta_em_andamento(db_vazio):
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 60, STATUS_SEM_VENCEDOR, "Deserto")
    _achado(conn, "C-2", 30, STATUS_INDEFINIDO, "Em andamento")
    conn.commit(); conn.close()
    assert _flag(db_vazio)["status"] == STATUS_INDEFINIDO


def test_resumo_conta_sem_vencedor(db_vazio):
    from services.pncp_service import resumo
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 30, STATUS_SEM_VENCEDOR, "Deserto")
    conn.commit(); conn.close()
    assert resumo(db_vazio)["sem_vencedor"] == 1


# --- backfill offline a partir do cache de itens ---------------------------

import json  # noqa: E402

from services.pncp_service import backfill_situacao_item  # noqa: E402

NCP = "07954571000104-1-000777/2026"


def _cache(conn, itens):
    conn.execute("INSERT INTO pncp_itens_cache (chave, itens, numero_controle_pncp) VALUES (?,?,?)",
                 (NCP, json.dumps(itens), NCP))


def _linha_bruta(conn, status, numero_item="2", fornecedor="", cnpj=""):
    conn.execute("""INSERT INTO pncp_cruzamentos
                    (cnpj_orgao, principio_ativo, numero_controle, numero_controle_pncp,
                     numero_item, status, fornecedor, cnpj_fornecedor,
                     encerramento_proposta, data_publicacao, posterior, visto)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (CNPJ_CE, PA_CE, NCP, NCP, numero_item, status, fornecedor, cnpj,
                  ONTEM, ONTEM, 1, 0))


def _le(conn):
    return conn.execute("SELECT status, situacao_item, visto FROM pncp_cruzamentos").fetchone()


def test_backfill_grava_situacao_e_promove_indefinido_terminal(db_vazio):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_INDEFINIDO)
    _cache(conn, [{"numeroItem": 1, "situacaoCompraItemNome": "Homologado"},
                  {"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    rel = backfill_situacao_item(conn, aplicar=True)
    assert _le(conn) == (STATUS_SEM_VENCEDOR, "Deserto", 0)
    assert rel["status_para_sem_vencedor"] == 1 and rel["situacao_gravada"] == 1


def test_backfill_nao_rebaixa_concorrente(db_vazio):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_CONCORRENTE, fornecedor="CM HOSPITALAR", cnpj="12345678000199")
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Fracassado"}])
    conn.commit()
    backfill_situacao_item(conn, aplicar=True)
    assert _le(conn) == (STATUS_CONCORRENTE, "Fracassado", 0)


def test_backfill_em_andamento_fica_indefinido(db_vazio):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_INDEFINIDO)
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Em andamento"}])
    conn.commit()
    rel = backfill_situacao_item(conn, aplicar=True)
    assert _le(conn) == (STATUS_INDEFINIDO, "Em andamento", 0)
    assert rel["status_para_sem_vencedor"] == 0


def test_backfill_sem_item_no_cache_nao_toca_a_linha(db_vazio):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_INDEFINIDO, numero_item="9")
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    rel = backfill_situacao_item(conn, aplicar=True)
    assert _le(conn) == (STATUS_INDEFINIDO, "", 0)
    assert rel["sem_item_no_cache"] == 1


def test_backfill_dry_run_nao_grava(db_vazio):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_INDEFINIDO)
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    rel_seco = backfill_situacao_item(conn, aplicar=False)
    assert _le(conn) == (STATUS_INDEFINIDO, "", 0)
    rel_real = backfill_situacao_item(conn, aplicar=True)
    assert rel_seco == rel_real


def test_backfill_cria_a_coluna_num_banco_antigo(tmp_path):
    """Rodado antes do backend subir, o banco ainda não tem `situacao_item`."""
    import sqlite3
    conn = sqlite3.connect(str(tmp_path / "antigo.db"))
    conn.execute("CREATE TABLE pncp_cruzamentos (id INTEGER PRIMARY KEY, numero_controle_pncp TEXT,"
                 " numero_item TEXT, status TEXT, fornecedor TEXT, cnpj_fornecedor TEXT,"
                 " encerramento_proposta TEXT)")
    conn.execute("CREATE TABLE pncp_itens_cache (chave TEXT, itens TEXT, numero_controle_pncp TEXT)")
    conn.execute("INSERT INTO pncp_cruzamentos VALUES (1,?,?,?,?,?,?)",
                 (NCP, "2", STATUS_INDEFINIDO, "", "", ONTEM))
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    rel = backfill_situacao_item(conn, aplicar=True)
    assert conn.execute("SELECT status, situacao_item FROM pncp_cruzamentos").fetchone() == \
        (STATUS_SEM_VENCEDOR, "Deserto")
    assert rel["status_para_sem_vencedor"] == 1


# --- revisão independente de 10/11/2026 -------------------------------------

def _achado_concorrente_so_cnpj(conn, controle, dias_atras, descricao=OUTRA_DOSE):
    """Vencedor com CNPJ mas sem nome — `decididos` do olho exige nome."""
    conn.execute("""INSERT INTO pncp_cruzamentos
                    (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente,
                     numero_controle, numero_item, data_publicacao, posterior, status,
                     fornecedor, cnpj_fornecedor, descricao_item, encerramento_proposta)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (CNPJ_CE, PA_CE, "SESA CE", "CE", controle, "1",
                  (HOJE - timedelta(days=dias_atras)).isoformat(), 1, STATUS_CONCORRENTE,
                  "", "12345678000199", descricao,
                  (HOJE - timedelta(days=dias_atras - 10)).isoformat()))


def test_olho_casado_misto_fica_indefinido(db_vazio):
    """Foco 3 na apresentação CASADA: Deserto + Em andamento na nossa dose."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 60, STATUS_SEM_VENCEDOR, "Deserto", descricao=NOSSA)
    _achado(conn, "C-2", 30, STATUS_INDEFINIDO, "Em andamento", descricao=NOSSA)
    conn.commit(); conn.close()
    assert _flag(db_vazio)["status"] == STATUS_INDEFINIDO


def test_flag_agregada_mista_fica_indefinido(db_vazio):
    from services.pncp_service import carregar_flags, chave_alvo
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 60, STATUS_SEM_VENCEDOR, "Deserto")
    _achado(conn, "C-2", 30, STATUS_INDEFINIDO, "Em andamento")
    conn.commit(); conn.close()
    assert carregar_flags(db_vazio)[chave_alvo(CNPJ_CE, PA_CE)]["status"] == STATUS_INDEFINIDO


def test_deserto_mais_sem_itens_fica_indefinido(db_vazio):
    from services.pncp_service import STATUS_SEM_ITENS
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 60, STATUS_SEM_VENCEDOR, "Deserto")
    _achado(conn, "C-2", 30, STATUS_SEM_ITENS, "")
    conn.commit(); conn.close()
    assert _flag(db_vazio)["status"] == STATUS_INDEFINIDO


def test_deserto_mais_concorrente_so_cnpj_nao_e_sem_vencedor(db_vazio):
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 60, STATUS_SEM_VENCEDOR, "Deserto")
    _achado_concorrente_so_cnpj(conn, "C-2", 30)
    conn.commit(); conn.close()
    assert _flag(db_vazio)["status"] != STATUS_SEM_VENCEDOR


def test_sem_vencedor_em_outra_apresentacao_marca_divergente(db_vazio):
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, "C-1", 30, STATUS_SEM_VENCEDOR, "Deserto")   # OUTRA_DOSE
    conn.commit(); conn.close()
    flag = _flag(db_vazio)
    assert flag["status"] == STATUS_SEM_VENCEDOR and flag["apresentacao_divergente"] is True


def test_so_cnpj_do_fornecedor_ja_e_concorrente_mesmo_fracassado():
    assert status_do_item(ONTEM, "", "12345678000199", "Fracassado",
                          tokens=(), raizes=()) == STATUS_CONCORRENTE


def test_so_nome_do_fornecedor_ja_e_concorrente_mesmo_fracassado():
    assert status_do_item(ONTEM, "CM HOSPITALAR", "", "Fracassado",
                          tokens=(), raizes=()) == STATUS_CONCORRENTE


@pytest.mark.parametrize("status_antes", ["NOSSO", "ABERTO", "SEM_ITENS", "SEM_REGISTRO"])
def test_backfill_nao_rebaixa_nenhum_outro_status(db_vazio, status_antes):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, status_antes)
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    backfill_situacao_item(conn, aplicar=True)
    assert _le(conn)[0] == status_antes


@pytest.mark.parametrize("itens_json", ["{nao e json", "{}", "null", None])
def test_backfill_cache_ilegivel_nao_toca_a_linha(db_vazio, itens_json):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_INDEFINIDO)
    if itens_json is not None:
        conn.execute("INSERT INTO pncp_itens_cache (chave, itens, numero_controle_pncp) VALUES (?,?,?)",
                     (NCP, itens_json, NCP))
    conn.commit()
    rel = backfill_situacao_item(conn, aplicar=True)
    assert _le(conn) == (STATUS_INDEFINIDO, "", 0)
    assert rel["sem_item_no_cache"] == 1


def test_backfill_preserva_primeira_vez_e_data_varredura(db_vazio):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_INDEFINIDO)
    conn.execute("UPDATE pncp_cruzamentos SET primeira_vez_em='2026-01-01 00:00:00', "
                 "data_varredura='2026-02-02 00:00:00'")
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    backfill_situacao_item(conn, aplicar=True)
    assert conn.execute("SELECT primeira_vez_em, data_varredura FROM pncp_cruzamentos").fetchone() == \
        ("2026-01-01 00:00:00", "2026-02-02 00:00:00")


def test_backfill_dry_run_nao_altera_o_esquema_de_banco_antigo(tmp_path):
    import sqlite3
    conn = sqlite3.connect(str(tmp_path / "antigo.db"))
    conn.execute("CREATE TABLE pncp_cruzamentos (id INTEGER PRIMARY KEY, numero_controle_pncp TEXT,"
                 " numero_item TEXT, status TEXT, fornecedor TEXT, cnpj_fornecedor TEXT,"
                 " encerramento_proposta TEXT)")
    conn.execute("CREATE TABLE pncp_itens_cache (chave TEXT, itens TEXT, numero_controle_pncp TEXT)")
    conn.execute("INSERT INTO pncp_cruzamentos VALUES (1,?,?,?,?,?,?)",
                 (NCP, "2", STATUS_INDEFINIDO, "", "", ONTEM))
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    rel = backfill_situacao_item(conn, aplicar=False)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(pncp_cruzamentos)")]
    assert "situacao_item" not in cols
    assert rel["status_para_sem_vencedor"] == 1


def test_backfill_relata_sem_item_no_cache_por_status(db_vazio):
    conn = db_vazio.get_connection()
    _linha_bruta(conn, STATUS_INDEFINIDO, numero_item="9")
    _cache(conn, [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}])
    conn.commit()
    rel = backfill_situacao_item(conn, aplicar=False)
    assert rel["sem_item_por_status"] == {STATUS_INDEFINIDO: 1}
