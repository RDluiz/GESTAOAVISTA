"""Marcar o concorrente mesmo sem casar a apresentação — decisão do Luiz.

11/09/2026, nas palavras dele:

    "vamos fazer assim para casos parecidos: marque que ficou com concorrente e
     sinalize que pode ser outra apresentação, mas MARQUE, é importante, pois
     provavelmente o órgão mudou de apresentação até por mudança na indústria,
     e será esse a partir de agora — ou seja, atualizou para aquela apresentação
     contratada mais recente."

Antes, sem casar dose/forma o status caía para INDEFINIDO (amarelo) e o item
sumia do radar mesmo com um concorrente comprando ali. Medido no acervo, isso
acontecia em **464 chaves por apresentação**: viraram **297 CONCORRENTE** e
**167 NOSSO** — perdas e ganhos que estavam invisíveis.

Escolhemos o achado posterior MAIS RECENTE com vencedor declarado, pelo
argumento dele: a apresentação nova é a que passa a valer.

O que isto NÃO faz: não reabre o caso que motivou o casamento por apresentação
(a MESALAZINA da SES-PB, quatro doses e três vencedores). Lá a apresentação
CASA, e este ramo nem é alcançado — ele só roda quando a alternativa era dizer
"não sei".
"""
import pytest

from services.pncp_service import carregar_flags

CNPJ = "07954571000104"
PA = "MESALAZINA"
NOSSA = "MESACOL 250MG C 15 SUP"


def _contrato(conn, descricao=NOSSA, vigencia="2026-01-31"):
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("1", "07.954.571/0001-04", "SESA CE", "CE", PA,
                  descricao, vigencia, "2025-01-15", 1000.0))


def _achado(conn, *, controle, publicacao, status, fornecedor,
            descricao_item, posterior=1, objeto=""):
    conn.execute("""INSERT INTO pncp_cruzamentos
                    (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente,
                     numero_controle, data_publicacao, posterior, status,
                     fornecedor, descricao_item, objeto)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                 (CNPJ, PA, "SESA CE", "CE", controle, publicacao, posterior,
                  status, fornecedor, descricao_item, objeto))


def _flag(db):
    return carregar_flags(db)[f"{CNPJ}|{PA}|{NOSSA}"]


def test_dose_diferente_agora_MARCA_o_concorrente(db_vazio):
    """O nosso é 250 mg supositório; o órgão comprou 500 mg comprimido."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, controle="C1", publicacao="2026-05-10", status="CONCORRENTE",
            fornecedor="CM HOSPITALAR", descricao_item="MESALAZINA 500 MG COMPRIMIDO")
    conn.commit(); conn.close()

    f = _flag(db_vazio)
    assert f["status"] == "CONCORRENTE", "antes ficava INDEFINIDO e sumia do radar"
    assert f["fornecedor"] == "CM HOSPITALAR"
    assert f["apresentacao_divergente"] is True, "a ressalva é obrigatória"


def test_vale_o_mais_RECENTE_com_vencedor(db_vazio):
    """'atualizou para aquela apresentação contratada mais recente'."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, controle="VELHO", publicacao="2026-02-01", status="NOSSO",
            fornecedor="ONCOPROD", descricao_item="MESALAZINA 800 MG COMPRIMIDO")
    _achado(conn, controle="NOVO", publicacao="2026-07-20", status="CONCORRENTE",
            fornecedor="JASMED", descricao_item="MESALAZINA 500 MG COMPRIMIDO")
    conn.commit(); conn.close()

    f = _flag(db_vazio)
    assert f["numero_controle"] == "NOVO"
    assert f["fornecedor"] == "JASMED"
    assert f["status"] == "CONCORRENTE"


def test_ganho_invisivel_tambem_aparece(db_vazio):
    """Não é só perda: 167 chaves viraram NOSSO pela mesma regra."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, controle="C1", publicacao="2026-05-10", status="NOSSO",
            fornecedor="ONCOPROD", descricao_item="MESALAZINA 500 MG COMPRIMIDO")
    conn.commit(); conn.close()

    f = _flag(db_vazio)
    assert f["status"] == "NOSSO"
    assert f["apresentacao_divergente"] is True


def test_achado_sem_vencedor_nao_decide_nada(db_vazio):
    """Sem fornecedor não há o que afirmar — continua amarelo."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, controle="C1", publicacao="2026-05-10", status="INDEFINIDO",
            fornecedor="", descricao_item="MESALAZINA 500 MG COMPRIMIDO")
    conn.commit(); conn.close()

    f = _flag(db_vazio)
    assert f["status"] == "INDEFINIDO"
    assert f["apresentacao_divergente"] is False


def test_achado_ANTERIOR_nao_acende(db_vazio):
    """A regra vale para a sucessão. O passado é histórico, não perda."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, controle="C1", publicacao="2025-05-10", status="CONCORRENTE",
            fornecedor="CM HOSPITALAR", descricao_item="MESALAZINA 500 MG COMPRIMIDO",
            posterior=0)
    conn.commit(); conn.close()

    f = _flag(db_vazio)
    assert f["status"] == "INDEFINIDO"
    assert f["apresentacao_divergente"] is False
    assert f["historico_total"] == 1, "ele continua visível — na seção de histórico"


def test_quando_a_apresentacao_CASA_nao_ha_ressalva(db_vazio):
    """O caso MESALAZINA continua intacto: casando, a afirmação é firme."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, controle="C1", publicacao="2026-05-10", status="CONCORRENTE",
            fornecedor="CM HOSPITALAR", descricao_item="MESALAZINA, 250 MG, USO RETAL")
    conn.commit(); conn.close()

    f = _flag(db_vazio)
    assert f["status"] == "CONCORRENTE"
    assert f["nivel_casamento"] == "exato"
    assert f["apresentacao_divergente"] is False


def test_proposta_aberta_continua_tendo_prioridade(db_vazio):
    """Disputa em andamento é acionável: não pode ser encoberta pela regra nova."""
    conn = db_vazio.get_connection()
    _contrato(conn)
    _achado(conn, controle="DECIDIDO", publicacao="2026-05-10", status="CONCORRENTE",
            fornecedor="CM HOSPITALAR", descricao_item="MESALAZINA 500 MG COMPRIMIDO")
    conn.execute("""INSERT INTO pncp_cruzamentos
                    (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente,
                     numero_controle, data_publicacao, posterior, status,
                     fornecedor, descricao_item, encerramento_proposta)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                 (CNPJ, PA, "SESA CE", "CE", "ABERTA", "2026-08-01", 1,
                  "ABERTO", "", "MESALAZINA 500 MG COMPRIMIDO", "2099-12-31"))
    conn.commit(); conn.close()

    assert _flag(db_vazio)["status"] == "ABERTO"
