"""Olhos leves: `/api/pncp/flags` sem as listas pesadas (10/11/2026).

Medido em 10/11/2026 com o middleware de tempo e numa cópia do banco:
`/api/pncp/flags` levava 8–10 s e devolvia 67 MB a CADA abertura da aba
Contratos; 90% do peso eram `itens` e `historico` de cada uma das 16.456
flags — detalhe que a tela só usa quando o cartão do contrato é aberto. Só a
conversão para JSON custava 3,3 s por requisição, mesmo com o cálculo em cache.

Agora: a lista devolve a flag leve (com `chave`, `itens_total`,
`historico_total`), o corpo JSON fica guardado pronto, e o cartão busca
`/api/pncp/flags/detalhe?chave=` ao abrir.
"""
import json
from datetime import date, timedelta
from types import SimpleNamespace

from services import pncp_service as svc

HOJE = date.today()
CNPJ, PA = "07954571000104", "PEMBROLIZUMABE"
NOSSA = "KEYTRUDA 100MG 4ML SOL INJ X 4ML"
CHAVE_APRES = f"{CNPJ}|{PA}|{svc._norm(NOSSA)}"


def _popular(db, uf="CE"):
    conn = db.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, principio_ativo,
                    descricao, vigencia, data_contrato, vl_total) VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("C-1", "07.954.571/0001-04", "SESA CE", uf, PA, NOSSA,
                  (HOJE + timedelta(days=100)).isoformat(), (HOJE - timedelta(days=200)).isoformat(), 1.0))
    for n, dias in (("N-1", 60), ("N-2", 30)):
        conn.execute("""INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente,
                        numero_controle, numero_item, data_publicacao, posterior, status, fornecedor,
                        descricao_item) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                     (CNPJ, PA, "SESA CE", uf, n, "1", (HOJE - timedelta(days=dias)).isoformat(), 1,
                      "CONCORRENTE", "CM HOSPITALAR", NOSSA))
    conn.commit(); conn.close()
    svc.invalidar_cache_flags()


def test_flags_leves_tiram_as_listas_e_guardam_os_totais(db_vazio):
    _popular(db_vazio)
    cheias = svc.carregar_flags(db_vazio)
    leves = svc.flags_leves(cheias)
    assert set(leves) == set(cheias)
    f = leves[CHAVE_APRES]
    assert "itens" not in f and "historico" not in f
    assert f["chave"] == CHAVE_APRES
    assert f["itens_total"] == len(cheias[CHAVE_APRES]["itens"]) == 2
    assert f["status"] == cheias[CHAVE_APRES]["status"] and f["fornecedor"] == "CM HOSPITALAR"
    assert "itens" in cheias[CHAVE_APRES], "a flag cheia do cache não pode ser alterada"


def test_corpo_json_fica_guardado_ate_o_dado_mudar(db_vazio):
    _popular(db_vazio)
    a = svc.flags_leves_json(db_vazio, None)
    assert isinstance(a, bytes) and json.loads(a)["flags"][CHAVE_APRES]["itens_total"] == 2
    assert svc.flags_leves_json(db_vazio, None) is a, "mesma versão dos dados = mesmo corpo, sem remontar"
    svc.invalidar_cache_flags()
    assert svc.flags_leves_json(db_vazio, None) is not a


def test_detalhe_da_flag_devolve_as_listas_de_uma_chave(db_vazio):
    _popular(db_vazio)
    d = svc.detalhe_da_flag(db_vazio, None, CHAVE_APRES)
    assert len(d["itens"]) == 2 and "historico" in d and "historico_total" in d
    assert svc.detalhe_da_flag(db_vazio, None, "nao|existe") == {"itens": [], "historico": [], "historico_total": 0}


def test_detalhe_respeita_o_escopo_de_uf(db_vazio):
    _popular(db_vazio, uf="CE")
    assert svc.detalhe_da_flag(db_vazio, ["PB"], CHAVE_APRES)["itens"] == []
    assert len(svc.detalhe_da_flag(db_vazio, ["CE"], CHAVE_APRES)["itens"]) == 2


def test_rota_flags_devolve_flag_leve(db_vazio, mapa_isolado):
    _popular(db_vazio)
    from app.routers.pncp import flags_pncp
    user = {"username": "admin", "role": "admin"}
    backend = SimpleNamespace(db=db_vazio)
    r = flags_pncp(current_user=user, backend=backend)
    assert r.status_code == 200 and r.media_type == "application/json"
    dados = json.loads(r.body.decode("utf-8"))
    f = dados["flags"][CHAVE_APRES]
    assert "itens" not in f and "historico" not in f and f["itens_total"] == 2


def test_rota_detalhe_devolve_as_listas(db_vazio, mapa_isolado):
    _popular(db_vazio)
    from app.routers.pncp import flag_detalhe_pncp
    user = {"username": "admin", "role": "admin"}
    backend = SimpleNamespace(db=db_vazio)
    d = flag_detalhe_pncp(chave=CHAVE_APRES, current_user=user, backend=backend)
    assert len(d["itens"]) == 2


def test_tela_busca_o_detalhe_ao_abrir_o_cartao():
    from pathlib import Path
    src = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"
    api = (src / "api" / "pncp.js").read_text(encoding="utf-8")
    pagina = (src / "pages" / "ContratosPage.jsx").read_text(encoding="utf-8")
    assert "'/pncp/flags/detalhe'" in api, "sem /api na frente: o axios já tem baseURL '/api'"
    assert "getFlagDetalhePncp(flagLeve.chave)" in pagina
