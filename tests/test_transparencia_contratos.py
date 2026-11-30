"""Contratos federais vigentes do Portal da Transparência (plano 2026-11-18).

Sessão HTTP falsa — nenhum teste chega à rede nem ao dados.db.
Descrições de itens copiadas da sondagem real de 18/11/2026."""
from __future__ import annotations

import json
from datetime import date

import pytest

from services.dados_publicos import transparencia_contratos as T
from services.dados_publicos import licitacoes as L

HOJE = date(2026, 11, 18)


class Resp:
    def __init__(self, status, dados):
        self.status_code = status
        self._dados = dados
        self.text = json.dumps(dados)[:200] if dados is not None else "erro"

    def json(self):
        if self._dados is None:
            raise ValueError("sem json")
        return self._dados


class ApiFalsa:
    """contratos[orgao] = lista de páginas; itens[id] = lista de itens."""

    def __init__(self, contratos=None, itens=None, falhar=None):
        self.contratos = contratos or {}
        self.itens = itens or {}
        self.falhar = falhar or set()      # {("contratos", orgao, pagina)} ou {("itens", id)}
        self.chamadas = []

    def get(self, url, params=None, headers=None, timeout=None):
        params = params or {}
        assert headers and headers.get("chave-api-dados") == "CHAVE-TESTE"
        if url.endswith("/contratos"):
            org, pag = params["codigoOrgao"], int(params["pagina"])
            self.chamadas.append(("contratos", org, pag))
            if ("contratos", org, pag) in self.falhar:
                return Resp(503, None)
            paginas = self.contratos.get(org, [])
            return Resp(200, paginas[pag - 1] if pag <= len(paginas) else [])
        if url.endswith("/contratos/itens-contratados"):
            cid, pag = int(params["id"]), int(params["pagina"])
            self.chamadas.append(("itens", cid, pag))
            if ("itens", cid) in self.falhar:
                raise ConnectionError("rede caiu")
            return Resp(200, self.itens.get(cid, []) if pag == 1 else self.itens.get(cid, []))
        raise AssertionError(url)


def contrato(cid, ug="155020", objeto="AQUISIÇÃO DE MEDICAMENTOS", valor=11400.0, fim="2026-12-31",
             assinatura="2024-12-20", forn="NSA DISTRIBUIDORA DE MEDICAMENTOS LTDA", cnpj="12.345.678/0001-90",
             inicio=None):
    return {"id": cid, "numero": f"{cid:05d}2025", "objeto": objeto, "dataAssinatura": assinatura,
            "dataInicioVigencia": inicio or assinatura,
            "dataFimVigencia": fim, "valorFinalCompra": valor,
            "fornecedor": {"nome": forn, "cnpjFormatado": cnpj},
            "unidadeGestora": {"codigo": ug, "nome": "EBSERH COMPLEXO HOSPITALAR DO CEARA",
                               "orgaoVinculado": {"cnpj": "15126437000143"}}}


def item(numero, descricao, comp="", qtd=300, valor="R$ 38,00"):
    return {"numero": numero, "descricao": descricao, "descComplementarItemCompra": comp,
            "quantidade": qtd, "valor": valor}


DOXO = item("1550200590063202400001", "DOXORRUBICINA CLORIDRATO", "DOXORRUBICINA CLORIDRATO 50 MG PÓ LIÓFILO INJETÁVEL")
REAG = item("1550200590063202400002", "Reagente Para Diagnóstico Clínico 5",
            "Reagente Para Diagnóstico Clínico 5 Tipo: Conjunto Completo Para Automação, Tipo De Análise: "
            "Quantitativo De Estradiol", qtd=1200, valor="R$ 7,20")
DISCO = item("1550200590063202400003", "Antibiograma",
             "princípio ativo: amicacina, dosagem: 30 DISCO AMICACINA 30 mcg", qtd=1100, valor="R$ 0,30")
AMAC = item("1550200590063202400004", "Amaciante de roupa",
            "Amaciante De Roupa Aspecto Físico: Líquido Viscoso, Composição: Cloreto De Dialquildimetilamônio",
            qtd=12, valor="R$ 1.010,00")


@pytest.fixture
def db(db_vazio, monkeypatch):
    monkeypatch.setenv("TRANSPARENCIA_CHAVE", "CHAVE-TESTE")
    T.garantir_tabelas(db_vazio)
    conn = db_vazio.get_connection()
    with conn:
        from services.dados_publicos import pesquisa_preco as P
        P.garantir_tabela_uasg(conn)
        conn.execute("INSERT INTO dp_uasg (codigo, cnpj_orgao, nome, uf, atualizado_em) VALUES "
                     "('155020','15126437000143','EBSERH COMPLEXO HOSPITALAR DO CEARA','CE','2026-11-01')")
        conn.execute("INSERT INTO dp_uasg (codigo, cnpj_orgao, nome, uf, atualizado_em) VALUES "
                     "('160045','00394452000103','HOSPITAL MILITAR DE AREA DE MANAUS','AM','2026-11-01')")
    conn.close()
    # carteira mínima: a régua precisa conhecer a molécula (mesmo caminho da produção)
    conn = db_vazio.get_connection()
    with conn:
        for m in ("DOXORRUBICINA", "AMICACINA", "ESTRADIOL"):
            conn.execute("INSERT INTO produtos_prioritarios (nome, molecula, principio_ativo, laboratorio) VALUES (?,?,?,?)",
                         (m, m, m, "LAB"))
    conn.close()
    return db_vazio


def _q(db, sql, *a):
    conn = db.get_connection()
    try:
        return conn.execute(sql, a).fetchall()
    finally:
        conn.close()


def _rodar(db, api, **kw):
    kw.setdefault("hoje", HOJE)
    kw.setdefault("forcar", True)
    return T.atualizar(db, sessao=api, dormir=lambda s: None, intervalo=0, orgaos={"26443": "EBSERH"}, **kw)


# ── Tarefa 1: tabelas ────────────────────────────────────────────────────

def test_tabelas_criadas_e_idempotentes(db):
    T.garantir_tabelas(db)
    nomes = {r[0] for r in _q(db, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"dp_tf_contratos", "dp_tf_coletas", "dp_licitacao_itens"} <= nomes
    cols = {r[1] for r in _q(db, "PRAGMA table_info(dp_licitacao_itens)")}
    assert "vigencia_fim" in cols


def test_valor_em_reais():
    assert T.valor_reais("R$ 1.010,00") == 1010.0
    assert T.valor_reais("R$ 0,30") == 0.3
    assert T.valor_reais(6414.1) == 6414.1
    assert T.valor_reais("") == 0.0


# ── Tarefa 2: listagem incremental ───────────────────────────────────────

def test_pagina_ate_vazia_sem_teto(db):
    paginas = [[contrato(i * 100 + j) for j in range(15)] for i in range(1, 4)]
    api = ApiFalsa(contratos={"26443": paginas})
    r = _rodar(db, api, limite_itens=0)
    assert r["orgaos"]["26443"]["contratos"] == 45
    assert r["orgaos"]["26443"]["completo"] is True
    assert ("contratos", "26443", 4) in api.chamadas


def test_falha_na_pagina_marca_incompleto_e_nao_encerra_nada(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)], [contrato(2)]]})
    _rodar(db, api, limite_itens=0)
    api2 = ApiFalsa(contratos={"26443": [[contrato(1)], [contrato(2)]]}, falhar={("contratos", "26443", 2)})
    r = _rodar(db, api2, limite_itens=0)
    assert r["orgaos"]["26443"]["completo"] is False
    assert r["completo"] is False
    assert len(_q(db, "SELECT id FROM dp_tf_contratos")) == 2       # nada apagado
    assert _q(db, "SELECT completo FROM dp_tf_coletas WHERE orgao='26443'") == [(0,)]


def test_objeto_obvio_nao_medicamento_e_pulado(db):
    api = ApiFalsa(contratos={"26443": [[contrato(7, objeto="OPERAÇÃO CARRO-PIPA - DISTRIBUIÇÃO DE ÁGUA")]]})
    _rodar(db, api)
    assert _q(db, "SELECT itens_estado FROM dp_tf_contratos WHERE id=7") == [("pulado_objeto",)]
    assert not [c for c in api.chamadas if c[0] == "itens"]


def test_uf_vem_da_uasg(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]})
    _rodar(db, api, limite_itens=0)
    assert _q(db, "SELECT uf, orgao_cnpj FROM dp_tf_contratos WHERE id=1") == [("CE", "15126437000143")]


def test_valor_alterado_volta_a_pendente_e_rele_itens(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO]})
    _rodar(db, api)
    assert _q(db, "SELECT itens_estado FROM dp_tf_contratos WHERE id=1") == [("lido",)]
    api2 = ApiFalsa(contratos={"26443": [[contrato(1, valor=99999.0)]]}, itens={1: [DOXO]})
    _rodar(db, api2)
    assert ("itens", 1, 1) in api2.chamadas


def test_sem_mudanca_nao_rele_itens(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO]})
    _rodar(db, api)
    api2 = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO]})
    _rodar(db, api2)
    assert not [c for c in api2.chamadas if c[0] == "itens"]


def test_aditivo_so_de_vigencia_propaga_para_os_itens(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1, fim="2026-12-31")]]}, itens={1: [DOXO]})
    _rodar(db, api)
    api2 = ApiFalsa(contratos={"26443": [[contrato(1, fim="2027-06-30")]]}, itens={1: [DOXO]})
    _rodar(db, api2)
    assert not [c for c in api2.chamadas if c[0] == "itens"]
    assert _q(db, "SELECT vigencia_fim FROM dp_licitacao_itens WHERE fonte=?", T.FONTE) == [("2027-06-30",)]


# ── Tarefa 3: itens e filtro ─────────────────────────────────────────────

def test_reagente_disco_amaciante_ficam_fora_e_remedio_entra(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO, REAG, DISCO, AMAC]})
    r = _rodar(db, api)
    linhas = _q(db, "SELECT moleculas, quantidade, valor_unit_homologado, uf, esfera, vigencia_fim, data, "
                    "fornecedor_raiz, orgao_cnpj, processo FROM dp_licitacao_itens WHERE fonte=?", T.FONTE)
    assert len(linhas) == 1
    mol, qtd, unit, uf, esfera, fim, data, raiz, ocnpj, processo = linhas[0]
    assert "DOXORRUBICINA" in mol and qtd == 300 and unit == 38.0
    assert (uf, esfera, fim, data, raiz) == ("CE", "F", "2026-12-31", "2024-12-20", "12345678")
    assert ocnpj == "15126437000143" and processo == "15502005900632024"
    assert r["itens"]["descartados"] == 3


def test_item_repetido_na_resposta_nao_duplica(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO, DOXO]})
    _rodar(db, api)
    _rodar(db, ApiFalsa(contratos={"26443": [[contrato(1, valor=1.0)]]}, itens={1: [DOXO, DOXO]}))
    assert len(_q(db, "SELECT chave FROM dp_licitacao_itens WHERE fonte=?", T.FONTE)) == 1


# ── Tarefa 4: sem duplicar a Pesquisa de Preço ───────────────────────────

def test_item_ja_na_pesquisa_de_preco_so_ganha_vigencia(db):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, data, fornecedor_raiz, molecula_chave) "
                     "VALUES ('CE', 'pp1550200590063202400001-12345678', 'comprasgov_preco', '2024-12-10', "
                     "'12345678', 'DOXORRUBICINA')")
    conn.close()
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO]})
    r = _rodar(db, api)
    assert _q(db, "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte=?", T.FONTE) == [(0,)]
    assert _q(db, "SELECT vigencia_fim FROM dp_licitacao_itens WHERE chave LIKE 'pp%'") == [("2026-12-31",)]
    assert r["itens"]["ja_na_pesquisa_de_preco"] == 1


def test_pesquisa_de_preco_regravada_nao_apaga_vigencia(db):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, data, fornecedor_raiz, vigencia_fim) "
                     "VALUES ('CE', 'pp9-1', 'comprasgov_preco', '2025-02-01', '1', '2026-12-31')")
        linha = {c: None for c in L._COLS}
        linha.update(uf="CE", chave="pp9-1", fonte="comprasgov_preco", data="2025-02-01", coletado_em="x")
        conn.execute(L._SQL, tuple(linha.get(k) for k in L._COLS))
    conn.close()
    assert _q(db, "SELECT vigencia_fim FROM dp_licitacao_itens WHERE chave='pp9-1'") == [("2026-12-31",)]


# ── Tarefa 5: orquestração ───────────────────────────────────────────────

def test_sem_chave_nao_vira_zero(db, monkeypatch):
    monkeypatch.delenv("TRANSPARENCIA_CHAVE", raising=False)
    monkeypatch.setattr(T, "ler_chave", lambda: "")
    r = T.atualizar(db, sessao=ApiFalsa(), hoje=HOJE, forcar=True)
    assert r["completo"] is False and "chave" in r["erro"].lower()
    assert db.get_meta(T.META_DIA, "") in ("", None)


def test_uma_vez_por_dia(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO]})
    assert _rodar(db, api)["completo"] is True
    r = T.atualizar(db, sessao=api, hoje=HOJE, dormir=lambda s: None, intervalo=0, orgaos={"26443": "EBSERH"})
    assert r == {"ja_feita_hoje": True}


def test_interrompida_continua_dos_pendentes(db):
    contratos = [[contrato(1), contrato(2), contrato(3, assinatura="2024-01-01"), contrato(4, assinatura="2023-01-01")]]
    itens = {i: [dict(DOXO, numero=f"155020059006320240000{i}")] for i in range(1, 5)}
    api = ApiFalsa(contratos={"26443": contratos}, itens=itens, falhar={("itens", 3)})
    r = _rodar(db, api)
    assert r["completo"] is False
    estados = dict(_q(db, "SELECT id, itens_estado FROM dp_tf_contratos"))
    assert estados[3] == "erro" and estados[1] == estados[2] == estados[4] == "lido"
    api2 = ApiFalsa(contratos={"26443": contratos}, itens=itens)
    r2 = _rodar(db, api2)
    assert [c for c in api2.chamadas if c[0] == "itens"] == [("itens", 3, 1)]
    assert r2["completo"] is True and db.get_meta(T.META_DIA, "") == HOJE.isoformat()


def test_limite_de_itens_por_rodada(db):
    contratos = [[contrato(i) for i in range(1, 6)]]
    api = ApiFalsa(contratos={"26443": contratos}, itens={i: [] for i in range(1, 6)})
    r = _rodar(db, api, limite_itens=2)
    assert r["itens"]["contratos_lidos"] == 2 and r["completo"] is False
    assert r["itens"]["pendentes"] == 3


def test_chave_nunca_aparece_no_resultado(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, falhar={("contratos", "26443", 1)})
    r = _rodar(db, api)
    assert "CHAVE-TESTE" not in json.dumps(r, default=str)


# ── Tarefa 6: na tela ────────────────────────────────────────────────────

def test_aparece_no_mercado_com_vigencia_mesmo_com_compra_de_2024(db):
    from services.dados_publicos import contratos_mercado as CM
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO]})
    _rodar(db, api)
    conn = db.get_connection()
    try:
        linhas = CM._linhas(conn, ["CE"])
    finally:
        conn.close()
    achados = [d for v in linhas.values() for d in v if d["fonte"] == T.FONTE]
    assert achados and achados[0]["vigencia_fim"] == "2026-12-31"
    a = CM.achado(achados[0], {"data_referencia": "2025-06-01"})
    assert a["fim_vigencia"] == "2026-12-31" and "Transparência" in a["fonte_externa"]
    assert CM._uasg(achados[0]) == "155020"


def test_listar_devolve_vigencia(db):
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO]})
    _rodar(db, api)
    res = L.listar(db, {"uf": "CE"})
    assert any(r.get("vigencia_fim") == "2026-12-31" for r in res["linhas"])


# 18/11/2026 — medido em sondar_filtro_vigencia (EBSERH): a API devolve o contrato
# cuja vigência INTEIRA cabe na janela (início ≥ dataInicial e fim ≤ dataFinal).
# Janela 2025→hoje: 0 vigentes; 2026→2026: 18; 2025→2031: 471 nas 900 primeiras.

class ApiPorJanela(ApiFalsa):
    """Simula o filtro real: início ≥ dataInicial e fim ≤ dataFinal."""

    def __init__(self, contratos_lista, itens=None):
        super().__init__(itens=itens)
        self.lista = contratos_lista
        self.janelas = []

    def get(self, url, params=None, headers=None, timeout=None):
        if url.endswith("/contratos"):
            ini, fim = params["dataInicial"], params["dataFinal"]
            self.janelas.append((ini, fim, int(params["pagina"])))
            iso = lambda d: f"{d[-4:]}-{d[3:5]}-{d[:2]}"
            dentro = [c for c in self.lista
                      if c["dataInicioVigencia"] >= iso(ini) and c["dataFimVigencia"] <= iso(fim)]
            return Resp(200, dentro if int(params["pagina"]) == 1 else [])
        return super().get(url, params, headers, timeout)


def test_vigente_que_atravessa_os_anos_e_coletado(db):
    api = ApiPorJanela([contrato(1, inicio="2025-03-01", fim="2027-03-31"),
                        contrato(2, inicio="2024-06-01", fim="2026-05-31"),
                        contrato(3, inicio="2026-02-01", fim="2031-01-31")])
    r = _rodar(db, api, limite_itens=0)
    assert r["orgaos"]["26443"]["contratos"] == 3
    assert api.janelas[0][:2] == ("01/01/2023", "31/12/2032")


def test_contrato_que_terminou_antes_de_2025_nao_busca_itens(db):
    api = ApiPorJanela([contrato(1, inicio="2023-02-01", fim="2024-01-31")], itens={1: [DOXO]})
    _rodar(db, api)
    assert _q(db, "SELECT itens_estado FROM dp_tf_contratos WHERE id=1") == [("fora_do_periodo",)]
    assert not [c for c in api.chamadas if c[0] == "itens"]


def test_dia_a_dia_le_so_a_janela_recente_e_completa_por_semana(db):
    lst = [contrato(1, inicio="2025-03-01", fim="2027-03-31"), contrato(2, inicio="2026-10-01", fim="2027-09-30")]
    api = ApiPorJanela(lst)
    _rodar(db, api, limite_itens=0, hoje=date(2026, 11, 18))
    api2 = ApiPorJanela(lst)
    _rodar(db, api2, limite_itens=0, hoje=date(2026, 11, 19))
    assert api2.janelas[0][0] == "22/07/2026"                  # 120 dias atrás
    api3 = ApiPorJanela(lst)
    _rodar(db, api3, limite_itens=0, hoje=date(2026, 11, 25))
    assert api3.janelas[0][0] == "01/01/2023"                  # 7 dias depois: completa de novo


def test_lista_completa_que_falhou_e_refeita_no_dia_seguinte(db):
    lst = [contrato(1, inicio="2025-03-01", fim="2027-03-31")]
    api = ApiPorJanela(lst)
    api.falhar = {("contratos", "26443", 1)}
    orig = ApiPorJanela.get

    def get(url, params=None, headers=None, timeout=None):
        if url.endswith("/contratos"):
            api.janelas.append((params["dataInicial"], params["dataFinal"], int(params["pagina"])))
            return Resp(503, None)
        return orig(api, url, params, headers, timeout)
    api.get = get
    _rodar(db, api, limite_itens=0, hoje=date(2026, 11, 18))
    api2 = ApiPorJanela(lst)
    _rodar(db, api2, limite_itens=0, hoje=date(2026, 11, 19))
    assert api2.janelas[0][0] == "01/01/2023"


DOCE = item("1550200590063202400009", "Doce confeitado", "Doce Confeitado Tipo: Brigadeiro , Peso: 50 G", qtd=100,
            valor="R$ 2,00")
AGUA = item("1550200590063202400010", "Análise Físico - Química Água",
            "Análise Físico - Química Água - SERVIÇO de coleta e análise: alcalinidade em BICARBONATO", qtd=1,
            valor="R$ 80,00")
NPT = item("1550200590063202400011", "Nutrição Parenteral e Enteral - Procedimentos Clínicos / Cirúrgicos",
           "Nutrição Parenteral, Composição: Sol. Aminoácidos 10% + HEPARINA SUINA", qtd=1000, valor="R$ 0,35")


def test_servico_e_alimento_ficam_fora(db):
    conn = db.get_connection()
    with conn:
        for m in ("BICARBONATO DE SODIO", "HEPARINA"):
            conn.execute("INSERT INTO produtos_prioritarios (nome, molecula, principio_ativo, laboratorio) "
                         "VALUES (?,?,?,?)", (m, m, m, "LAB"))
    conn.close()
    api = ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO, DOCE, AGUA, NPT]})
    _rodar(db, api)
    assert [d for (d,) in _q(db, "SELECT descricao FROM dp_licitacao_itens WHERE fonte=?", T.FONTE)] == \
        ["DOXORRUBICINA CLORIDRATO DOXORRUBICINA CLORIDRATO 50 MG PÓ LIÓFILO INJETÁVEL"]


def test_linhas_antigas_que_o_filtro_novo_recusa_saem(db):
    conn = db.get_connection()
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, descricao) VALUES "
                     "('RN','tc1-x',?, 'Nutrição Parenteral e Enteral - Procedimentos Clínicos')", (T.FONTE,))
    conn.close()
    _rodar(db, ApiFalsa(contratos={"26443": [[]]}))
    assert _q(db, "SELECT COUNT(*) FROM dp_licitacao_itens WHERE chave='tc1-x'") == [(0,)]




# ── 18/11/2026 (2ª carga real): ruído que sobrou nos vigentes ────────────
# Medido: contrato de camas (LINET), de software (MCR SISTEMAS), de tomógrafo
# (CHINA MEHECO) e de gêneros alimentícios voltavam itens com nome de remédio
# (aciclovir R$ 17.900, clonidina, abemaciclibe). O item não é daquele contrato:
# quem decide é o OBJETO. Com "medicamento/farmac/insumo/nutrição/diálise/comodato"
# no objeto, o item continua entrando.

BOLO = item("1550200590063202400010", "BOLO ALIMENTÍCIO", "BOLO ALIMENTÍCIO, SABOR GOTAS DE CHOCOLATE, TIPO PANETONE")
PDP = item("1550200590063202400011", "OUTROS CONTRATOS DE TRANSFERÊNCIA DE TECNOLOGIA",
           "TRANSFERÊNCIA DE TECNOLOGIA DO DOXORRUBICINA 50 MG: ESTIMATIVAS DE VALOR")


@pytest.mark.parametrize("objeto", [
    "O OBJETO DO PRESENTE INSTRUMENTO É A AQUISIÇÃO DE 05 (CINCO) CAMAS HOSPITALARES ELÉTRICAS",
    "CONTRATAÇÃO DE SOLUÇÃO DE TECNOLOGIA DA INFORMAÇÃO E COMUNICAÇÃO DE LICENÇAS DE SOFTWARES",
    "AQUISIÇÃO, REALIZAÇÃO DOS SERVIÇOS DE ADEQUAÇÃO E INSTALAÇÃO DE APARELHO DE TOMOGRAFIA",
    "CONTRATAÇÃO DE AQUISIÇÃO DE GÊNEROS ALIMENTÍCIOS",
    "MANUTENÇÃO EM EQUIPAMENTOS DE COZINHA INDUSTRIAL",
    "FORNECIMENTO DE ENERGIA ELÉTRICA NA MODALIDADE VAREJISTA",   # Raízen → aciclovir R$ 2,6 mi
    "AQUISIÇÃO DE ÓLEO DIESEL MARÍTIMO (ODM)",
])
def test_contrato_de_equipamento_ti_servico_ou_alimento_nao_grava_remedio(db, objeto):
    api = ApiFalsa(contratos={"26443": [[contrato(1, objeto=objeto)]]}, itens={1: [DOXO]})
    r = _rodar(db, api)
    assert _q(db, "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte=?", T.FONTE) == [(0,)]
    assert r["itens"]["descartados"] == 1
    assert _q(db, "SELECT itens_estado FROM dp_tf_contratos WHERE id=1") == [("lido",)]


@pytest.mark.parametrize("objeto", [
    "FORNECIMENTO CONTINUADO DE MEDICAMENTOS COM COMODATO DE EQUIPAMENTOS",
    "AQUISIÇÃO DE MATERIAL DE CONSUMO FARMACOLÓGICO",
    "DISPONIBILIZAÇÃO EM REGIME DE COMODATO DE EQUIPAMENTO",
])
def test_objeto_que_fala_de_medicamento_continua_gravando(db, objeto):
    _rodar(db, ApiFalsa(contratos={"26443": [[contrato(1, objeto=objeto)]]}, itens={1: [DOXO]}))
    assert _q(db, "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte=?", T.FONTE) == [(1,)]


def test_bolo_e_transferencia_de_tecnologia_ficam_fora(db):
    _rodar(db, ApiFalsa(contratos={"26443": [[contrato(1)]]}, itens={1: [DOXO, BOLO, PDP]}))
    assert _q(db, "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte=?", T.FONTE) == [(1,)]


def test_linha_antiga_de_contrato_de_equipamento_sai_e_a_de_remedio_fica(db):
    _rodar(db, ApiFalsa(contratos={"26443": [[contrato(1), contrato(2, objeto="AQUISIÇÃO DE MEDICAMENTOS")]]},
                        itens={1: [DOXO], 2: [item("1550200590063202400099", "DOXORRUBICINA CLORIDRATO")]}))
    assert _q(db, "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte=?", T.FONTE) == [(2,)]
    conn = db.get_connection()          # o contrato 1 era, na verdade, de camas (gravado antes do filtro)
    with conn:
        conn.execute("UPDATE dp_tf_contratos SET objeto='AQUISIÇÃO DE CAMAS HOSPITALARES ELÉTRICAS' WHERE id=1")
    conn.close()
    _rodar(db, ApiFalsa(contratos={"26443": [[]]}))
    assert [c for (c,) in _q(db, "SELECT chave FROM dp_licitacao_itens WHERE fonte=?", T.FONTE)] == \
        ["tc1550200590063202400099-12345678"]
