"""O passado do órgão estava invisível — e é informação de venda.

`carregar_flags` só entregava à tela os achados POSTERIORES ao fim do nosso
contrato (a pergunta da sucessão: quem ficou com o contrato novo). Tudo que veio
ANTES ficava fora, misturado numa lista única com teto de 30 que o sucessor
disputava com o histórico.

Medido no acervo em 11/09/2026: **5.349 achados anteriores** com registro real —
1.899 de concorrente, 1.617 nossos, 1.819 indefinidos — e **2.649 com preço
homologado**. É o que responde duas perguntas que a sucessão não responde: quem
é o concorrente instalado neste órgão, e por quanto ele entrou. O pembrolizumabe
de 13/03 no Ceará é um desses registros.

Agora a flag traz `historico` (do mais novo para o mais antigo) e
`historico_total`, com teto PRÓPRIO — para o histórico nunca empurrar o
sucessor para fora, nem o contrário. E quando corta, a tela avisa: "não vi"
nunca é "não existe".
"""
import pytest

from services.pncp_service import carregar_flags

CNPJ = "07954571000104"
PA = "PEMBROLIZUMABE"


def _achado(conn, *, controle, publicacao, posterior, status, fornecedor, preco=0.0):
    conn.execute(
        """INSERT INTO pncp_cruzamentos
           (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente, numero_controle,
            data_publicacao, posterior, status, fornecedor, preco_homologado,
            descricao_item)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (CNPJ, PA, "SESA CE", "CE", controle, publicacao, posterior, status,
         fornecedor, preco, "KEYTRUDA 100MG"))


@pytest.fixture
def base(db_vazio):
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("1", "07.954.571/0001-04", "SESA CE", "CE", PA,
                  "KEYTRUDA 100MG", "2026-01-31", "2025-01-15", 1000.0))
    # dois do passado (histórico) e um depois do nosso fim (sucessão)
    _achado(conn, controle="C-2025-A", publicacao="2025-03-13", posterior=0,
            status="CONCORRENTE", fornecedor="CONCORRENTE ANTIGO", preco=1500.0)
    _achado(conn, controle="C-2025-B", publicacao="2025-08-02", posterior=0,
            status="NOSSO", fornecedor="ONCOPROD", preco=1400.0)
    _achado(conn, controle="C-2026-Z", publicacao="2026-04-10", posterior=1,
            status="CONCORRENTE", fornecedor="CONCORRENTE NOVO", preco=1300.0)
    conn.commit(); conn.close()
    return db_vazio


def _flag(db):
    return carregar_flags(db)[f"{CNPJ}|{PA}"]


def test_historico_traz_o_que_veio_antes(base):
    f = _flag(base)
    assert f["historico_total"] == 2
    assert [h["numero_controle"] for h in f["historico"]] == ["C-2025-B", "C-2025-A"], \
        "histórico vem do mais NOVO para o mais antigo — o recente é que pauta preço"


def test_o_preco_do_concorrente_instalado_chega_na_tela(base):
    """O motivo de existir da seção: referência de preço e de concorrente."""
    antigo = [h for h in _flag(base)["historico"] if h["numero_controle"] == "C-2025-A"][0]
    assert antigo["fornecedor"] == "CONCORRENTE ANTIGO"
    assert antigo["preco_homologado"] == 1500.0
    assert antigo["data_publicacao"] == "2025-03-13"


def test_itens_e_historico_nao_se_misturam(base):
    f = _flag(base)
    assert all(i["posterior"] == 1 for i in f["itens"]), "itens = só sucessão"
    assert all(h["posterior"] == 0 for h in f["historico"]), "histórico = só passado"
    assert {i["numero_controle"] for i in f["itens"]} == {"C-2026-Z"}


def test_o_historico_nao_empurra_o_sucessor_para_fora(db_vazio):
    """Teto PRÓPRIO por seção — antes era um teto único de 30 para os dois."""
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("1", "07.954.571/0001-04", "SESA CE", "CE", PA,
                  "KEYTRUDA 100MG", "2026-01-31", "2025-01-15", 1000.0))
    for n in range(40):
        _achado(conn, controle=f"H{n:03d}", publicacao=f"2025-01-{(n % 28) + 1:02d}",
                posterior=0, status="CONCORRENTE", fornecedor="ANTIGO")
    _achado(conn, controle="SUCESSOR", publicacao="2026-04-10", posterior=1,
            status="CONCORRENTE", fornecedor="NOVO")
    conn.commit(); conn.close()

    f = carregar_flags(db_vazio)[f"{CNPJ}|{PA}"]
    assert "SUCESSOR" in {i["numero_controle"] for i in f["itens"]}, \
        "com 40 registros antigos, o sucessor tem de continuar aparecendo"
    assert f["historico_total"] == 40
    assert len(f["historico"]) == 30, "o teto vale por seção"
    assert f["historico_total"] > len(f["historico"]), \
        "a tela usa esta diferença para avisar que cortou"


def test_sem_historico_a_secao_nao_existe(db_vazio):
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("1", "07.954.571/0001-04", "SESA CE", "CE", PA,
                  "KEYTRUDA 100MG", "2026-01-31", "2025-01-15", 1000.0))
    _achado(conn, controle="C-2026-Z", publicacao="2026-04-10", posterior=1,
            status="CONCORRENTE", fornecedor="NOVO")
    conn.commit(); conn.close()
    f = carregar_flags(db_vazio)[f"{CNPJ}|{PA}"]
    assert f["historico"] == []
    assert f["historico_total"] == 0
