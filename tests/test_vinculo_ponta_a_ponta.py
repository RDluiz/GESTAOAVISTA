"""Aprovar → varrer → achado: o caminho completo, com o PNCP simulado.

Existe porque o caminho real nunca pôde ser executado no ambiente de
desenvolvimento: nem o container nem a VM alcançam `pncp.gov.br` (a medição de
09/09/2026 foi feita pelo navegador da máquina do Luiz). Este teste fecha essa
lacuna com um cliente falso: o que ele prova é a NOSSA lógica — a identidade
aprovada entrar na busca, o filtro de UF cortar o que é de fora, e o achado
chegar em `pncp_cruzamentos` amarrado ao alvo certo.

O cenário é o real: SESA-CE fatura como 07954571000104, não publica nada, e a
compra dela sai como unidade 240001 do ESTADO DO CEARÁ (07954480000179).
"""
import pytest

from services import pncp_service as svc          # insere COMPRAS/monitor_pncp no sys.path
from pncp_api import PNCPClient                   # MESMO objeto de classe que o svc usa
                                                  # (importar por COMPRAS.monitor_pncp.pncp_api
                                                  # cria uma SEGUNDA classe, e o monkeypatch
                                                  # não pega a que a varredura chama)
from services.orgao_vinculos import decidir, garantir_tabela, identidades, registrar

ALVO = "07954571000104"
PUBLICADOR = "07954480000179"


def _registro(cnpj, uf, uasg, controle, pub="2026-08-24"):
    return {
        "orgao_cnpj": cnpj, "orgao_nome": "ESTADO DO CEARA",
        "unidade_codigo": uasg, "unidade_nome": "SECRETARIA DA SAUDE",
        "uf": uf, "municipio_nome": "Fortaleza",
        "numero_controle_pncp": controle, "data_publicacao_pncp": pub,
        "document_type": "edital", "modalidade_licitacao_nome": "Pregão - Eletrônico",
        "title": "Aquisição de medicamentos", "description": "medicamentos diversos",
        "ano": 2026, "numero_sequencial": "1",
    }


@pytest.fixture
def cenario_ceara(db_vazio, monkeypatch):
    conn = db_vazio.get_connection(); cur = conn.cursor()
    cur.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                   principio_ativo, descricao, vigencia, data_contrato, vl_total)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                ("1", "07.954.571/0001-04", "SECR DE SAUDE DO ESTADO DO CEARA", "CE",
                 "PEMBROLIZUMABE", "KEYTRUDA 100MG", "2026-10-08", "2026-04-08", 1000.0))
    conn.commit(); conn.close()
    garantir_tabela(db_vazio)

    # O PNCP tem os dois registros; o que entra depende das identidades do alvo.
    # O fake aplica o MESMO pós-filtro do cliente real (`OrgIdentifier.matches`,
    # pncp_api.py:304) — é justamente essa peça que o teste precisa exercitar,
    # então ela não pode ser simulada por fora.
    catalogo = [
        _registro(PUBLICADOR, "CE", "240001", f"{PUBLICADOR}-1-021800/2026"),
        _registro(PUBLICADOR, "MG", "990001", f"{PUBLICADOR}-1-000999/2026"),
        # Outra unidade do MESMO publicador: o ESTADO DO CEARÁ publica para 252,
        # incluindo Polícia Militar. Aprovar a Saúde não pode trazer esta.
        _registro(PUBLICADOR, "CE", "101031", f"{PUBLICADOR}-1-030000/2026"),
    ]

    def _search(self, config, progress_callback=None):
        idents = list(config.identifiers) or [None]
        saida, vistos = [], set()
        for item in catalogo:
            for ident in idents:
                if ident is None or ident.matches(item):
                    chave = item["numero_controle_pncp"]
                    if chave not in vistos:
                        vistos.add(chave)
                        saida.append(dict(item))
                    break
        return saida

    monkeypatch.setattr(PNCPClient, "search", _search)
    # O canário de contrato bate na rede de verdade; aqui ele não é o objeto do
    # teste e a VM não alcança o PNCP.
    monkeypatch.setattr(PNCPClient, "verificar_saude_busca",
                        lambda self: {"ok": True, "total": 1, "campos_ausentes": []})
    monkeypatch.setattr(svc, "_detalhar_itens",
                        lambda client, brutos, pa, **kw: {
                            i: [{"descricao": "PEMBROLIZUMABE 100MG", "fornecedor":
                                 "CM HOSPITALAR S.A.", "numero_item": "6"}]
                            for i in range(len(brutos))})
    return db_vazio


def _varrer(db):
    alvos = svc.listar_alvos(db, escopo="recentes")
    return svc.varrer(db, alvos, categorias=("edital",), dias=365)


def test_sem_vinculo_o_alvo_continua_cego(cenario_ceara):
    """O registro existe no PNCP, mas o CNPJ não bate: nada entra. É o estado
    que o Luiz viu na tela — 'CONTRATO NOVO — NADA ACHADO'."""
    r = _varrer(cenario_ceara)
    assert r["achados"] == 0
    assert r["sem_registro"] == 1


def test_com_vinculo_aprovado_o_achado_entra(cenario_ceara):
    db = cenario_ceara
    registrar(db, ALVO, "uasg", "240001", ancora_cnpj=PUBLICADOR,
              uf="CE", uf_candidato="CE")
    sug = identidades(db, ALVO, status="sugerido")[0]
    decidir(db, sug["id"], True)

    r = _varrer(db)
    assert r["achados"] >= 1, "o vínculo aprovado não chegou na busca"

    conn = db.get_connection()
    linhas = conn.execute(
        "SELECT cnpj_orgao, uf_pncp, numero_controle, fornecedor FROM pncp_cruzamentos "
        "WHERE numero_controle <> ''").fetchall()
    conn.close()
    assert linhas, "o achado não foi persistido"
    # O achado fica amarrado ao NOSSO alvo, não ao publicador.
    assert all(l[0] == ALVO for l in linhas)
    # E só o de CE entrou: o de MG veio pela identidade emprestada e foi cortado.
    assert {l[1] for l in linhas} == {"CE"}
    assert all("021800" in l[2] for l in linhas), \
        "entrou registro de outra unidade do mesmo órgão (B1)"


def test_o_registro_de_outra_uf_nunca_entra(cenario_ceara):
    db = cenario_ceara
    registrar(db, ALVO, "uasg", "240001", ancora_cnpj=PUBLICADOR,
              uf="CE", uf_candidato="CE")
    sug = identidades(db, ALVO, status="sugerido")[0]
    decidir(db, sug["id"], True)
    _varrer(db)
    conn = db.get_connection()
    n = conn.execute("SELECT COUNT(*) FROM pncp_cruzamentos WHERE uf_pncp='MG'").fetchone()[0]
    conn.close()
    assert n == 0, "vínculo cruzou UF — a trava 3 não segurou"
