"""services/pncp_atualizacoes.py — "o que mudou desde ontem" no PNCP (23/11/2026).

Os nomes de campo das respostas falsas são os MEDIDOS ao vivo em 23/11/2026
(logs/medicao_fontes_lote_20261123_1612.txt) e os já usados pelo PNCPClient
para itens/resultados. Banco: fixture db_vazio, nunca o dados.db.
"""
from __future__ import annotations

from datetime import date

import pytest

from services import pncp_atualizacoes as pa

HOJE = date(2026, 11, 23)
DIA = "20261122"
COMPRA = "08761140000194-1-000113/2026"       # acompanhada
OUTRA = "99999999000199-1-000001/2026"        # NÃO acompanhada
CONTRATO = "08761140000194-2-000050/2026"
ITENS_URL = f"{pa.PNCP_API}/orgaos/08761140000194/compras/2026/113/itens"


class Resp:
    def __init__(self, status=200, corpo=None):
        self.status_code = status
        self._corpo = corpo
        self.content = b"" if corpo is None else b"x"

    def json(self):
        return self._corpo


class Sessao:
    """Responde por (url, chave) — o resto é 204 (dia sem mudança naquela modalidade)."""

    def __init__(self, rotas):
        self.rotas = rotas
        self.chamadas = []

    def get(self, url, params=None, timeout=None):
        params = params or {}
        self.chamadas.append((url, dict(params)))
        for (u, filtro), resp in self.rotas.items():
            if u == url and all(params.get(k) == v for k, v in filtro):
                return resp(params) if callable(resp) else resp
        return Resp(204)


def _pagina(dados):
    return Resp(200, {"data": dados, "totalRegistros": len(dados), "totalPaginas": 1,
                      "numeroPagina": 1, "paginasRestantes": 0, "empty": not dados})


def _compra(ncp, sit="Divulgada no PNCP", enc="2026-11-10T09:00:00"):
    return {"numeroControlePNCP": ncp, "situacaoCompraNome": sit, "dataEncerramentoProposta": enc,
            "dataAberturaProposta": "2026-10-27T08:00:00", "valorTotalHomologado": 1000.0,
            "dataAtualizacaoGlobal": "2026-11-22T10:00:00"}


def _rotas(extra=None):
    r = {
        (f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)):
            _pagina([_compra(COMPRA), _compra(OUTRA)]),
        (ITENS_URL, (("pagina", 1),)): Resp(200, [
            {"numeroItem": 1, "situacaoCompraItemNome": "Homologado", "temResultado": True},
            {"numeroItem": 2, "situacaoCompraItemNome": "Fracassado", "temResultado": False},
        ]),
        (f"{ITENS_URL}/1/resultados", ()): Resp(200, [
            {"niFornecedor": "11222333000144", "nomeRazaoSocialFornecedor": "CONCORRENTE LTDA",
             "quantidadeHomologada": 100, "valorUnitarioHomologado": 10.5, "valorTotalHomologado": 1050}]),
    }
    r.update(extra or {})
    return r


def _cruz(conn, **kw):
    base = {"cnpj_orgao": "08761140000194", "principio_ativo": "RITUXIMABE", "tipo": "Edital",
            "numero_controle_pncp": COMPRA, "numero_controle": COMPRA, "status": "INDEFINIDO",
            "numero_item": "1", "encerramento_proposta": "2026-11-10", "situacao_item": "Em andamento",
            "fornecedor": "", "cnpj_fornecedor": "", "situacao": "Divulgada no PNCP"}
    base.update(kw)
    cols = ",".join(base)
    conn.execute(f"INSERT INTO pncp_cruzamentos ({cols}) VALUES ({','.join('?' * len(base))})",
                 tuple(base.values()))


@pytest.fixture(autouse=True)
def _sem_espera(monkeypatch):
    esperas = []
    monkeypatch.setattr(pa, "_dormir", esperas.append)
    return esperas


@pytest.fixture
def db(db_vazio):
    db_vazio.set_meta(pa.META_ULTIMO_DIA, "2026-11-21")   # só falta o dia 22
    return db_vazio


def _linha(db, id_=1):
    conn = db.get_connection()
    try:
        conn.row_factory = __import__("sqlite3").Row
        return dict(conn.execute("SELECT * FROM pncp_cruzamentos WHERE id=?", (id_,)).fetchone())
    finally:
        conn.close()


def test_dias_a_ler_primeira_rodada_incremental_e_teto():
    # 24/11/2026: era 30 dias na 1ª rodada e até 31 por rodada; agora só os
    # últimos MAX_DIAS_ATRASO (3) — o mais antigo é pulado (rodízio cobre).
    ultimos = [date(2026, 11, 20), date(2026, 11, 21), date(2026, 11, 22)]
    assert pa.dias_a_ler("", HOJE) == ultimos and pa.dias_pulados("", HOJE) is None
    assert pa.dias_a_ler("2026-11-20", HOJE) == [date(2026, 11, 21), date(2026, 11, 22)]
    assert pa.dias_a_ler("2026-11-22", HOJE) == []          # em dia: nada a ler
    assert pa.dias_a_ler("2026-10-27", HOJE) == ultimos
    assert pa.dias_pulados("2026-10-27", HOJE) == (date(2026, 10, 28), date(2026, 11, 19))
    assert pa.dias_pulados("2026-11-19", HOJE) is None


def test_partes_controle():
    assert pa.partes_controle(COMPRA) == ("08761140000194", 2026, 113)
    assert pa.partes_controle("lixo") is None


def test_compra_acompanhada_ganha_vencedor_preco_e_status(db):
    conn = db.get_connection()
    with conn:
        _cruz(conn)                                          # id 1, item 1
        _cruz(conn, numero_item="2")                         # id 2, item 2 (fracassado)
    conn.close()
    s = Sessao(_rotas())
    rel = pa.rodar(db, sessao=s, hoje=HOJE)
    assert rel["completo"] and rel["dias_lidos"] == ["2026-11-22"]
    l1, l2 = _linha(db, 1), _linha(db, 2)
    assert l1["status"] == "CONCORRENTE"
    assert l1["cnpj_fornecedor"] == "11222333000144" and l1["fornecedor"] == "CONCORRENTE LTDA"
    assert l1["preco_homologado"] == 10.5 and l1["situacao_item"] == "Homologado"
    assert l2["status"] == "SEM_VENCEDOR" and l2["situacao_item"] == "Fracassado"
    assert rel["fornecedores_preenchidos"] == 1 and rel["precos_preenchidos"] == 1
    assert rel["status_alterados"] == {"INDEFINIDO->CONCORRENTE": 1, "INDEFINIDO->SEM_VENCEDOR": 1}
    assert db.get_meta(pa.META_ULTIMO_DIA) == "2026-11-22"
    # compra que o sistema não acompanha: nenhuma requisição de itens para ela
    assert not any("99999999000199" in u for u, _ in s.chamadas)


def test_nao_sobrescreve_fornecedor_nem_rebaixa_status(db):
    conn = db.get_connection()
    with conn:
        _cruz(conn, status="NOSSO", fornecedor="ONCOPROD", cnpj_fornecedor="00000000000191",
              preco_homologado=0)
    conn.close()
    # prazo reaberto no PNCP: a regra da varredura daria ABERTO — mas NOSSO não é
    # status pendente e não pode ser trocado por esta rotina
    rotas = _rotas({(f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)):
                    _pagina([_compra(COMPRA, enc="2099-12-05T09:00:00")])})
    pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE)
    l = _linha(db)
    assert l["encerramento_proposta"] == "2099-12-05"
    assert l["status"] == "NOSSO" and l["fornecedor"] == "ONCOPROD"
    assert l["cnpj_fornecedor"] == "00000000000191"
    assert l["preco_homologado"] == 10.5                     # só o vazio foi preenchido


def test_silencio_da_fonte_nao_avanca_o_dia_nem_grava(db):
    conn = db.get_connection()
    with conn:
        _cruz(conn)
    conn.close()
    rotas = _rotas({(f"{pa.PNCP_CONSULTA}/atas/atualizacao", ()): Resp(500)})
    rel = pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE)
    assert rel["completo"] is False and "HTTP 500" in rel["erro"]
    assert db.get_meta(pa.META_ULTIMO_DIA) == "2026-11-21"   # o dia 22 será refeito
    assert _linha(db)["status"] == "INDEFINIDO"


def test_falha_na_releitura_tambem_segura_o_dia(db):
    conn = db.get_connection()
    with conn:
        _cruz(conn)
    conn.close()
    rotas = _rotas({(f"{ITENS_URL}/1/resultados", ()): Resp(503)})
    rel = pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE)
    assert rel["completo"] is False
    assert db.get_meta(pa.META_ULTIMO_DIA) == "2026-11-21"


def test_situacao_prazo_oportunidade_e_vigencia_de_contrato(db):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO pncp_oportunidades (numero_controle, principio_ativo, situacao, "
                     "encerramento_proposta) VALUES (?,?,?,?)", (COMPRA, "RITUXIMABE", "Divulgada no PNCP", "2026-11-01"))
        _cruz(conn, tipo="Contrato", numero_controle_pncp=CONTRATO, numero_controle=CONTRATO,
              status="CONCORRENTE", numero_item="", fornecedor="X", cnpj_fornecedor="1", fim_vigencia="")
    conn.close()
    rotas = _rotas({
        (f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)):
            _pagina([_compra(COMPRA, sit="Revogada", enc="2026-12-05T09:00:00")]),
        (f"{pa.PNCP_CONSULTA}/contratos/atualizacao", ()): _pagina([
            {"numeroControlePNCP": CONTRATO, "numeroControlePncpCompra": "", "niFornecedor": "1",
             "nomeRazaoSocialFornecedor": "X", "dataVigenciaFim": "2027-11-21", "valorGlobal": 5.0}]),
    })
    pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE)
    conn = db.get_connection()
    try:
        sit, enc = conn.execute("SELECT situacao, encerramento_proposta FROM pncp_oportunidades").fetchone()
        fim = conn.execute("SELECT fim_vigencia FROM pncp_cruzamentos WHERE id=1").fetchone()[0]
    finally:
        conn.close()
    assert (sit, enc) == ("Revogada", "2026-12-05")
    assert fim == "2027-11-21"


def test_paginacao_le_todas_as_paginas():
    def contratacoes(params):
        p = params["pagina"]
        return Resp(200, {"data": [_compra(f"08761140000194-1-{p:06d}/2026")], "totalPaginas": 3,
                          "paginasRestantes": 3 - p})
    s = Sessao({(f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)): contratacoes})
    lido = pa.ler_dia(s, date(2026, 11, 22))
    assert len(lido["compras"]) == 3


def test_rotina_registrada_no_agendador_e_no_atualizador():
    from app import rotinas as R
    from app import atualizador
    assert ("pncp_atualizacoes", R.pncp_atualizacoes, 2 * 3600, "pncp") in R.ROTINAS
    etapa = {e.nome: e for e in atualizador.etapas_padrao()}["atualizacoes"]
    assert etapa.trava == "pncp_atualizacoes" and etapa.modulo == "pncp"


# ── 24/11/2026: nova tentativa, andamento por página, limite de tempo, atraso pulado ─

def _contratacoes_em_paginas(n, falhas=None):
    """Modalidade 6 com n páginas; `falhas` = {pagina: [status, ...]} devolvidos antes do 200."""
    falhas = {k: list(v) for k, v in (falhas or {}).items()}
    pedidas = []

    def resp(params):
        p = params["pagina"]
        pedidas.append(p)
        if falhas.get(p):
            return Resp(falhas[p].pop(0), {})
        ncp = COMPRA if p == n else f"99999999000199-1-{p:06d}/2026"
        return Resp(200, {"data": [_compra(ncp)], "totalPaginas": n, "paginasRestantes": n - p})
    return resp, pedidas


def test_503_e_429_tentam_de_novo_a_mesma_pagina(db, _sem_espera):
    conn = db.get_connection()
    with conn:
        _cruz(conn)
    conn.close()
    resp, pedidas = _contratacoes_em_paginas(3, {2: [503, 429]})
    rotas = _rotas({(f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)): resp})
    rel = pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE)
    assert rel["completo"] and pedidas == [1, 2, 2, 2, 3]
    assert [e for e in _sem_espera if e != pa.INTERVALO] == [10, 30]
    assert _linha(db)["status"] == "CONCORRENTE"


def test_falha_persistente_continua_da_mesma_pagina(db):
    conn = db.get_connection()
    with conn:
        _cruz(conn)
    conn.close()
    resp, pedidas = _contratacoes_em_paginas(4, {3: [503] * 4})        # esgota as tentativas
    rotas = _rotas({(f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)): resp})
    rel = pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE)
    assert not rel["completo"] and "HTTP 503" in rel["erro"]
    assert db.get_meta(pa.META_ULTIMO_DIA) == "2026-11-21"             # dia não conta como lido
    pedidas.clear()
    rel = pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE)                # a fonte voltou
    assert rel["completo"] and pedidas == [3, 4]                       # páginas 1 e 2 não foram relidas
    assert _linha(db)["status"] == "CONCORRENTE" and db.get_meta(pa.META_ANDAMENTO) == ""


def test_limite_de_tempo_pausa_e_continua(db):
    conn = db.get_connection()
    with conn:
        _cruz(conn)
    conn.close()
    resp, pedidas = _contratacoes_em_paginas(4)
    rotas = _rotas({(f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)): resp})
    # cada consulta ao relógio: +10 s. Modalidades 1-5 (vazias) gastam 50 s; a 6
    # lê as páginas 1 e 2 e pausa antes da 3.
    relogio = iter(range(0, 10_000, 10))
    rel = pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE, limite_segundos=75, relogio=lambda: next(relogio))
    assert rel["pausado"] and not rel["completo"] and "pausada no limite" in rel["erro"]
    assert db.get_meta(pa.META_ULTIMO_DIA) == "2026-11-21"
    feitas = len(pedidas)
    assert pedidas == [1, 2]
    rel = pa.rodar(db, sessao=Sessao(rotas), hoje=HOJE, limite_segundos=0)
    assert rel["completo"] and pedidas[feitas:] == list(range(feitas + 1, 5))
    assert _linha(db)["status"] == "CONCORRENTE"


def test_atraso_e_pulado_e_registrado_sem_ler(db_vazio):
    db_vazio.set_meta(pa.META_ULTIMO_DIA, "2026-10-27")
    s = Sessao(_rotas())
    rel = pa.rodar(db_vazio, sessao=s, hoje=HOJE)
    assert rel["completo"] and rel["dias_lidos"] == ["2026-11-20", "2026-11-21", "2026-11-22"]
    assert rel["dias_pulados"] == "28/10/2026 a 19/11/2026"
    assert __import__("json").loads(db_vazio.get_meta(pa.META_PULADOS)) == [["2026-10-28", "2026-11-19"]]
    datas = {p.get("dataInicial") for _u, p in s.chamadas if p.get("dataInicial")}
    assert datas == {"20261120", "20261121", "20261122"}               # nenhum dia pulado foi pedido
    assert "pulados 28/10/2026 a 19/11/2026" in pa.resumo(rel)


def test_guarda_so_o_que_acompanhamos():
    alvo = {"compras": {COMPRA}, "contratos": set()}
    s = Sessao({(f"{pa.PNCP_CONSULTA}/contratacoes/atualizacao", (("codigoModalidadeContratacao", 6),)):
                _pagina([_compra(COMPRA), _compra(OUTRA)])})
    andamento = {}
    lido = pa.ler_dia(s, date(2026, 11, 22), alvo, andamento)
    assert [c["numeroControlePNCP"] for c in lido["compras"]] == [COMPRA]
    assert lido["totais"]["compras"] == 2                              # o total do país continua contado
    assert andamento["consultas"]["c6"]["regs"] == lido["compras"]     # o andamento guarda só o nosso
