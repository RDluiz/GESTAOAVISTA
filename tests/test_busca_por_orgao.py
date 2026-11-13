"""Busca por ÓRGÃO — editais abertos de um órgão, item a item (15/10/2026).

Pedido do Luiz: "buscar editais não por nome do medicamento, mas por órgão —
tem muitos editais que os nomes não estão de acordo com minhas listas e ele
acaba não achando nada mesmo quando o edital está aberto".

As descrições usadas na classificação são REAIS, tiradas do pncp_itens_cache
em 15/10/2026. O caso SESA-CE é o de docs/historico/MEDICAO_VINCULO_ORGAO.md.
"""
import pytest

from services import busca_por_orgao as bpo
from services.busca_por_orgao import (
    BuscaPorOrgaoErro, Vocabulario, buscar, buscar_abertos_do_termo,
    classificar_item, resolver_consulta, tem_cara_de_medicamento,
)
from services.orgao_vinculos import garantir_tabela, registrar


# ── Classificação: tabela com descrições reais ────────────────────────────────

MEDICAMENTO = [
    "Cefepima Cloridrato concentração: 1, forma farmaceutica: pó liófilo p/ injetável",
    "SUXAMETÔNIO CLORETO SUXAMETÔNIO CLORETO, DOSAGEM: 100 MG, INDICAÇÃO: INJETÁVEL",
    "MANITOL FORMA FARMACÊUTICA: SOLUÇÃO INJETÁVEL, CARACTERÍSTICAS ADICIONAIS: SISTEMA FECHADO, DOSAGEM: 20%",
    "Propofol concentraçao: 20, forma farmaceutica: emulsão injetável, caracteristica adicional: seringa preenchida",
    "Bromoprida Bromoprida, Dosagem:5 MG/ML, Apresentação:Injetável",
    "ENOXAPARINA SODICA 40MG/0,4ML SOLUCAO INJETAVEL SERINGA PREENCHIDA",
    "DIPIRONA 500 MG COMPRIMIDO",
    "Escitalopram Oxalato concentração: 20, forma farmaceutica: orodispersível",
]
NAO_MEDICAMENTO = [
    "Seringa material: polipropileno, capacidade: 3, tipo bico: bico central luer lock ou slip",
    "Equipo De Infusão Venosa Gravitacional material: pvc transparente, sem dehp, câmara gotejamento: macrogotas",
    "FRASCO FRASCO, MATERIAL: VIDRO , COR: INCOLOR , CAPACIDADE: 3 ML, TIPO: FRASCO 2R (DIN) TERMINAÇÃO INJETÁVEL",
    "ANTIBIOGRAMA ANTIBIOGRAMA, PRINCIPIO ATIVO: CEFTAZIDIMA , DOSAGEM 1: 10 MCG",
    "Oxitetraciclina concentração: a 20%, forma física: solução injetável, uso*: uso veterinário",
    "Clorfenapir Clorfenapir, Concentração:24% P/V, Apresentação:Suspensão Concentrada, Número De Referência Química: CAS 122453-73-0",
    "Solução Padrão tipo: cromo, concentração: 1000, característica adicional: ácida",
    "Reagente Para Diagnóstico Clínico 5 tipo: glicose, apresentação: solução a 0,25",
    "Lâmina Bisturi",
    "Refrigerante material: água gasosa/xarope, sabor: guaraná",
    "LUVA PARA PROCEDIMENTO NAO CIRURGICO TAMANHO M",
]


@pytest.mark.parametrize("desc", MEDICAMENTO)
def test_medicamento_reconhecido_sem_estar_nas_listas(desc):
    assert tem_cara_de_medicamento(desc), desc


@pytest.mark.parametrize("desc", NAO_MEDICAMENTO)
def test_material_e_quimico_nao_viram_medicamento(desc):
    assert not tem_cara_de_medicamento(desc), desc


@pytest.mark.parametrize("desc", ["Ampicilina", "TRAMADOL CLORIDRATO", "Polimixina b"])
def test_nome_solto_so_vira_medicamento_pelo_objeto(desc):
    """Item sem dose nem forma — o objeto do edital decide, e a tela diz."""
    assert tem_cara_de_medicamento(desc) == ""
    assert tem_cara_de_medicamento(desc, objeto_medicamento=True) == "objeto"


def test_nome_solto_de_material_nao_vira_medicamento_pelo_objeto():
    assert tem_cara_de_medicamento("Lâmina Bisturi", objeto_medicamento=True) == ""


def test_servico_nunca_e_medicamento():
    assert not tem_cara_de_medicamento("DIPIRONA 500 MG COMPRIMIDO", "S")


def test_objeto_de_medicamento():
    assert bpo.objeto_e_de_medicamento("AQUISIÇÃO DE MEDICAMENTOS ONCOLÓGICOS")
    assert not bpo.objeto_e_de_medicamento("AQUISIÇÃO DE GÊNEROS ALIMENTÍCIOS")


def test_portfolio_ganha_de_medicamento_e_diz_qual_molecula():
    vocab = Vocabulario({"PEMBROLIZUMABE": {"prioritarios"},
                         "SITAGLIPTINA;METFORMINA": {"carteira"}})
    classe, mols, motivo = classificar_item(
        {"descricao": "PEMBROLIZUMABE 100MG/4ML SOLUCAO INJETAVEL", "materialOuServico": "M"},
        vocab)
    assert (classe, mols, motivo) == ("PORTFOLIO", ["PEMBROLIZUMABE"], "lista")


def test_vocabulario_indexado_da_o_mesmo_resultado_que_testar_tudo():
    """O índice por prefixo é EXATO: comparar com a força bruta."""
    from services.pncp_service import bate_grupo_tolerante, grupos_de_uma_molecula
    mols = {m: {"x"} for m in ["SACITUZUMABE GOVITECANA", "FATOR IX", "FATOR VIII",
                                "SITAGLIPTINA;METFORMINA", "METFORMINA", "BUDESONIDA;FUMARATO "
                                "DE FORMOTEROL DI-HIDRATADO", "INFLUENZA", "ACIDO ZOLEDRONICO"]}
    vocab = Vocabulario(mols)
    textos = ["SACITUZUMABE/GOVITECAN 180MG", "FATOR VIII DE COAGULACAO 500UI",
              "CLORIDRATO DE METFORMINA 850MG", "SITAGLIPTINA 50MG + METFORMINA 1000MG",
              "BUDESONIDA 6MCG + FORMOTEROL FUMARATO DIHIDRATADO 200MCG",
              "VACINA HAEMOPHILUS INFLUENZAE TIPO B", "ACIDO ZOLEDRONICO 4MG/5ML"]
    from services.pncp_service import _norm
    for t in textos:
        forca = sorted((m for m in mols
                        if bate_grupo_tolerante(_norm(t), grupos_de_uma_molecula(m))),
                       key=lambda m: (-len(m), m))
        assert vocab.casar(t) == forca, t


# ── Quem consultar: quem publica não é quem assina ───────────────────────────

def _contrato(db, cnpj, orgao, uf):
    conn = db.get_connection()
    conn.execute("INSERT INTO contratos (cnpj, orgao, uf_cliente, principio_ativo) "
                 "VALUES (?,?,?,?)", (cnpj, orgao, uf, "PEMBROLIZUMABE"))
    conn.commit()
    conn.close()


def test_sesa_ce_consulta_pelo_publicador_e_filtra_pela_unidade(db_vazio):
    """SESA-CE fatura como 07954571000104 e publica como unidade 240001 do
    ESTADO DO CEARÁ (07954480000179). O ESTADO publica para 252 unidades —
    a POLÍCIA MILITAR não pode entrar."""
    garantir_tabela(db_vazio)
    _contrato(db_vazio, "07.954.571/0001-04", "SECR DE SAUDE DO ESTADO DO CEARA", "CE")
    registrar(db_vazio, "07954571000104", "uasg", "240001", status="aprovado",
              ancora_cnpj="07954480000179")
    plano = resolver_consulta(db_vazio, "07954571000104")
    assert plano["tipo"] == "cliente"
    assert "07.954.480/0001-79" in plano["termos"]
    assert plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240001"})
    assert not plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240012"})
    assert plano["aceita"]({"orgao_cnpj": "07954571000104", "unidade_codigo": "1"})
    assert not plano["avisos"]


def test_cliente_sem_vinculo_avisa_da_cegueira(db_vazio):
    garantir_tabela(db_vazio)
    _contrato(db_vazio, "07954571000104", "SECR DE SAUDE DO ESTADO DO CEARA", "CE")
    plano = resolver_consulta(db_vazio, "07954571000104")
    assert any("NÃO é quem publica" in a for a in plano["avisos"])


def test_cnpj_que_nao_e_cliente_filtra_por_igualdade(db_vazio):
    garantir_tabela(db_vazio)
    plano = resolver_consulta(db_vazio, "07.954.480/0001-79")
    assert plano["tipo"] == "cnpj"
    assert plano["aceita"]({"orgao_cnpj": "07954480000179"})
    assert not plano["aceita"]({"orgao_cnpj": "07954571000104"})


def test_nome_curto_e_recusado(db_vazio):
    with pytest.raises(ValueError):
        resolver_consulta(db_vazio, "SES")


# ── Coleta: silêncio da fonte ────────────────────────────────────────────────

class _Resp:
    def __init__(self, status, corpo):
        self.status_code, self._corpo = status, corpo

    def json(self):
        return self._corpo


class _Sessao:
    def __init__(self, respostas):
        self.respostas, self.chamadas = list(respostas), []

    def get(self, url, params=None, timeout=None):
        self.chamadas.append(dict(params or {}))
        return self.respostas.pop(0)


def _reg(controle, cnpj="07954480000179", uasg="240001", uf="CE", fim="2099-01-01",
         objeto="AQUISIÇÃO DE MEDICAMENTOS"):
    return {"numero_controle_pncp": controle, "orgao_cnpj": cnpj,
            "orgao_nome": "ESTADO DO CEARÁ", "unidade_codigo": uasg,
            "unidade_nome": "SECRETARIA DA SAUDE", "uf": uf, "description": objeto,
            "title": "Pregão", "data_fim_vigencia": fim}


def test_http_500_e_erro_nunca_zero_editais():
    s = _Sessao([_Resp(500, None)])
    with pytest.raises(BuscaPorOrgaoErro):
        buscar_abertos_do_termo(s, "07.954.480/0001-79", None)


def test_pede_so_editais_abertos_e_ufs_repetidas():
    s = _Sessao([_Resp(200, {"items": [], "total": 0})])
    buscar_abertos_do_termo(s, "X", ["CE", "RN"])
    p = s.chamadas[0]
    assert p["status"] == "recebendo_proposta" and p["tipos_documento"] == "edital"
    assert p["ufs"] == ["CE", "RN"]


def test_pagina_cheia_continua_e_teto_marca_truncado(monkeypatch):
    monkeypatch.setattr(bpo, "TAM_PAGINA", 2)
    monkeypatch.setattr(bpo, "MAX_OFFSET", 4)
    cheia = {"items": [_reg("a"), _reg("b")], "total": 99}
    s = _Sessao([_Resp(200, cheia), _Resp(200, cheia)])
    regs, truncado = buscar_abertos_do_termo(s, "X", None)
    assert len(regs) == 4 and truncado and len(s.chamadas) == 2


def test_para_quando_a_pagina_vem_menor():
    s = _Sessao([_Resp(200, {"items": [_reg("a")], "total": 1})])
    regs, truncado = buscar_abertos_do_termo(s, "X", None)
    assert len(regs) == 1 and not truncado


# ── Ponta a ponta com cliente falso ──────────────────────────────────────────

class _SessaoFixa(_Sessao):
    """Responde a mesma página a qualquer `q` (uma consulta por termo)."""

    def __init__(self, registros):
        super().__init__([])
        self.registros = registros

    def get(self, url, params=None, timeout=None):
        self.chamadas.append(dict(params or {}))
        return _Resp(200, {"items": self.registros, "total": len(self.registros)})


class _Cliente:
    timeout = 5

    def __init__(self, registros, itens):
        self.session = _SessaoFixa(registros)
        self.itens = itens

    def listar_itens(self, cnpj, ano, seq, contexto=None):
        return self.itens.get((cnpj, ano, seq), [])


def test_ponta_a_ponta_classifica_e_mantem_edital_sem_itens(db_vazio):
    garantir_tabela(db_vazio)
    c1 = "07954480000179-1-000010/2026"
    c2 = "07954480000179-1-000011/2026"
    c_pm = "07954480000179-1-000012/2026"     # outra unidade — fora do filtro
    registros = [_reg(c1), _reg(c2), _reg(c_pm, uasg="240012")]
    itens = {("07954480000179", "2026", "10"): [
        {"numeroItem": 1, "descricao": "PEMBROLIZUMABE 100MG/4ML SOL INJ", "materialOuServico": "M",
         "quantidade": 850, "valorUnitarioEstimado": 16395.5, "valorTotal": 13936175},
        {"numeroItem": 2, "descricao": "Ampicilina", "materialOuServico": "M"},
        {"numeroItem": 3, "descricao": "LUVA PARA PROCEDIMENTO M", "materialOuServico": "M"},
    ]}
    cli = _Cliente(registros, itens)
    vocab = Vocabulario({"PEMBROLIZUMABE": {"prioritarios"}})
    r = buscar(db_vazio, "07954480000179", client=cli, vocab=vocab, hoje="2026-10-15")
    # CNPJ livre (não é cliente): aceita TODAS as unidades do publicador — a
    # tela lista as unidades para o usuário filtrar. O recorte por unidade é
    # do caminho "cliente com vínculo aprovado" (teste abaixo).
    assert {e["numero_controle"] for e in r["editais"]} == {c1, c2, c_pm}
    assert {u["unidade"] for u in r["unidades"]} == {"SECRETARIA DA SAUDE (240001)",
                                                     "SECRETARIA DA SAUDE (240012)"}
    classes = {(l["numero_controle"], l["numero_item"]): (l["classe"], l["motivo"]) for l in r["linhas"]}
    assert classes[(c1, 1)] == ("PORTFOLIO", "lista")
    assert classes[(c1, 2)] == ("MEDICAMENTO", "objeto")
    assert classes[(c1, 3)] == ("OUTRO", "")
    assert classes[(c2, "")] == ("SEM_ITENS", "")
    pem = next(l for l in r["linhas"] if l["numero_item"] == 1)
    assert pem["quantidade"] == 850 and pem["valor_total_item"] == 13936175


def test_ponta_a_ponta_cliente_corta_outra_unidade(db_vazio):
    garantir_tabela(db_vazio)
    _contrato(db_vazio, "07954571000104", "SECR DE SAUDE DO ESTADO DO CEARA", "CE")
    registrar(db_vazio, "07954571000104", "uasg", "240001", status="aprovado",
              ancora_cnpj="07954480000179")
    c1 = "07954480000179-1-000010/2026"
    c_pm = "07954480000179-1-000012/2026"
    cli = _Cliente([_reg(c1), _reg(c_pm, uasg="240012")], {})
    r = buscar(db_vazio, "07954571000104", client=cli, vocab=Vocabulario({}), hoje="2026-10-15")
    assert [e["numero_controle"] for e in r["editais"]] == [c1]
    assert [ch["q"] for ch in cli.session.chamadas] == ["07.954.571/0001-04",
                                                         "07.954.480/0001-79"]


def test_zero_editais_diz_o_escopo(db_vazio):
    garantir_tabela(db_vazio)
    cli = _Cliente([], {})
    r = buscar(db_vazio, "07954480000179", client=cli, vocab=Vocabulario({}), hoje="2026-10-15")
    assert r["editais"] == [] and any("SÓ a esse publicador" in a for a in r["avisos"])


def test_consultor_nao_olha_fora_do_setor(db_vazio):
    garantir_tabela(db_vazio)
    cli = _Cliente([_reg("07954480000179-1-000010/2026", uf="SP")], {})
    r = buscar(db_vazio, "07954480000179", ufs=["SP"], ufs_permitidas=["CE"],
               client=cli, vocab=Vocabulario({}), hoje="2026-10-15")
    assert cli.session.chamadas[0]["ufs"] == ["CE"]
    assert r["editais"] == []


def test_prazo_vencido_fica_de_fora(db_vazio):
    garantir_tabela(db_vazio)
    cli = _Cliente([_reg("07954480000179-1-000010/2026", fim="2026-10-01")], {})
    r = buscar(db_vazio, "07954480000179", client=cli, vocab=Vocabulario({}), hoje="2026-10-15")
    assert r["editais"] == []


# ── Autocomplete por UF (pedido do Luiz, 15/10/2026) ─────────────────────────

def _carteira(db):
    garantir_tabela(db)
    _contrato(db, "07954571000104", "SECR DE SAUDE DO ESTADO DO CEARA", "CE")
    _contrato(db, "06553564000128", "SECRETARIA DE ESTADO DA SAUDE DO MARANHAO", "MA")
    _contrato(db, "08241754000145", "SECRETARIA DE ESTADO DA SAUDE PUBLICA RN", "RN")


def test_com_uf_so_aparecem_orgaos_daquela_uf(db_vazio):
    _carteira(db_vazio)
    s = bpo.sugerir_orgaos(db_vazio, "SAUDE", ufs=["MA"])
    assert [x["uf"] for x in s] == ["MA"]


def test_com_uf_e_campo_vazio_lista_os_clientes_da_uf(db_vazio):
    _carteira(db_vazio)
    s = bpo.sugerir_orgaos(db_vazio, "", ufs=["CE", "RN"])
    assert sorted(x["uf"] for x in s) == ["CE", "RN"]


def test_sem_uf_e_sem_texto_nao_lista_nada(db_vazio):
    _carteira(db_vazio)
    assert bpo.sugerir_orgaos(db_vazio, "") == []


def test_setor_do_consultor_vale_por_cima_da_uf_pedida(db_vazio):
    _carteira(db_vazio)
    assert bpo.sugerir_orgaos(db_vazio, "", ufs=["MA"], ufs_permitidas=["CE"]) == []


# ── Contador da última busca ao lado do nome (pedido do Luiz, 15/10/2026) ────

def test_ultima_busca_aparece_na_sugestao_do_orgao(db_vazio):
    _carteira(db_vazio)
    cli = _Cliente([_reg("06553564000128-1-000010/2026", cnpj="06553564000128", uf="MA"),
                    _reg("06553564000128-1-000011/2026", cnpj="06553564000128", uf="MA")],
                   {("06553564000128", "2026", "10"): [
                       {"numeroItem": 1, "descricao": "PEMBROLIZUMABE 100MG", "materialOuServico": "M"}]})
    r = buscar(db_vazio, "06.553.564/0001-28", ufs=["MA"], client=cli,
               vocab=Vocabulario({"PEMBROLIZUMABE": {"x"}}), hoje="2026-10-15")
    bpo.gravar_ultima_busca(db_vazio, "06.553.564/0001-28", r, quando="2026-10-15T16:52")
    s = bpo.sugerir_orgaos(db_vazio, "", ufs=["MA"])
    assert s[0]["ultima_busca"] == {"editais": 2, "portfolio": 1, "medicamento": 0,
                                    "ufs": "MA", "buscado_em": "2026-10-15T16:52"}


def test_nova_busca_substitui_o_contador(db_vazio):
    _carteira(db_vazio)
    bpo.gravar_ultima_busca(db_vazio, "06553564000128", {"editais": [{}] * 5}, quando="2026-10-14T10:00")
    bpo.gravar_ultima_busca(db_vazio, "06553564000128", {"editais": []}, quando="2026-10-15T10:00")
    s = bpo.sugerir_orgaos(db_vazio, "MARANHAO")
    assert s[0]["ultima_busca"]["editais"] == 0


def test_orgao_nunca_buscado_nao_tem_contador(db_vazio):
    _carteira(db_vazio)
    assert all(x["ultima_busca"] is None for x in bpo.sugerir_orgaos(db_vazio, "SAUDE"))


# ── Caso HGu João Pessoa (16/10/2026): o nome da NOSSA base não é o do PNCP ──
#
# Busca "HOSP DE GUARNICAO DE JOAO PESSOA" em PB veio zero. O CNPJ do contrato
# (09.544.418/0001-34) não publica; quem publica é o COMANDO DO EXERCITO
# (00.394.452/0001-03), unidade 160139 "HOSPITAL DE GUARNICAO DE JOAO PESSOA" —
# e a pncp_prospeccao real tinha 30 registros desse par.

@pytest.fixture(autouse=True)
def _sem_cache_de_publicadores():
    bpo._CACHE_PUB.update(em=0.0, dados=None)
    yield
    bpo._CACHE_PUB.update(em=0.0, dados=None)


def _acervo(db, linhas):
    conn = db.get_connection()
    conn.execute("CREATE TABLE IF NOT EXISTS pncp_prospeccao (id INTEGER PRIMARY KEY, "
                 "cnpj_orgao TEXT, orgao TEXT, unidade TEXT, uasg TEXT, uf TEXT)")
    conn.executemany("INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, cnpj_orgao, "
                     "orgao, unidade, uasg, uf) VALUES (?,?,?,?,?,?,?)",
                     [(f"CTRL-{i}", "X", *l) for i, l in enumerate(linhas)])
    conn.commit()
    conn.close()


EXERCITO = [("00394452000103", "COMANDO DO EXERCITO", "HOSPITAL DE GUARNICAO DE JOAO PESSOA", "160139", "PB")] * 3 + \
           [("00394452000103", "COMANDO DO EXERCITO", "HOSPITAL DE GUARNICAO DE NATAL", "160345", "RN")] * 5


def test_nome_abreviado_acha_a_unidade_por_token(db_vazio):
    _acervo(db_vazio, EXERCITO)
    achados = bpo.achar_publicadores(db_vazio, "HOSP DE GUARNICAO DE JOAO PESSOA", ufs=["PB"])
    assert [(a["cnpj"], a["uasg"]) for a in achados] == [("00394452000103", "160139")]


def test_cliente_sem_vinculo_usa_a_unidade_achada_pelo_nome_e_avisa(db_vazio):
    garantir_tabela(db_vazio)
    _contrato(db_vazio, "09.544.418/0001-34", "HOSP DE GUARNICAO DE JOAO PESSOA", "PB")
    _acervo(db_vazio, EXERCITO)
    for entrada in ("HOSP DE GUARNICAO DE JOAO PESSOA", "09544418000134"):
        plano = resolver_consulta(db_vazio, entrada, ufs=["PB"])
        assert plano["tipo"] == "cliente"
        assert "00.394.452/0001-03" in plano["termos"]
        assert plano["aceita"]({"orgao_cnpj": "00394452000103", "unidade_codigo": "160139"})
        # o Exército inteiro NÃO entra — Natal é outra unidade
        assert not plano["aceita"]({"orgao_cnpj": "00394452000103", "unidade_codigo": "160345"})
        assert any("aprove o vínculo" in a for a in plano["avisos"])


def test_unidade_escolhida_no_autocomplete_consulta_o_par(db_vazio):
    _acervo(db_vazio, EXERCITO)
    plano = resolver_consulta(db_vazio, "00394452000103:160139")
    assert plano["tipo"] == "unidade" and plano["termos"] == ["00.394.452/0001-03"]
    assert plano["aceita"]({"orgao_cnpj": "00394452000103", "unidade_codigo": "160139"})
    assert not plano["aceita"]({"orgao_cnpj": "00394452000103", "unidade_codigo": "160345"})


def test_varias_unidades_marcadas_buscam_juntas(db_vazio):
    """Luiz, 28/10/2026: marcar as 3 secretarias estaduais da PB e buscar de uma vez."""
    escolha = "08778268000160:25101+08761140000194:925302+08761140000194:19101"
    plano = resolver_consulta(db_vazio, escolha)
    assert plano["tipo"] == "unidades"
    # uma consulta por CNPJ, não por par
    assert plano["termos"] == ["08.778.268/0001-60", "08.761.140/0001-94"]
    for c, u in (("08778268000160", "25101"), ("08761140000194", "925302"),
                 ("08761140000194", "19101")):
        assert plano["aceita"]({"orgao_cnpj": c, "unidade_codigo": u})
    # outra unidade do mesmo CNPJ continua de fora
    assert not plano["aceita"]({"orgao_cnpj": "08761140000194", "unidade_codigo": "999"})
    # o par único não engole o "+"
    assert not bpo._RE_PAR.match(escolha)
    # mesmo conjunto em outra ordem = mesma chave do contador
    assert bpo.chave_do_orgao(escolha) == bpo.chave_do_orgao(
        "08761140000194:19101+08778268000160:25101+08761140000194:925302")


def test_nome_desconhecido_vai_por_extenso_e_filtra_por_token(db_vazio):
    garantir_tabela(db_vazio)
    plano = resolver_consulta(db_vazio, "HOSP UNIV DE CAMPINA GRANDE")
    assert plano["tipo"] == "nome"
    assert "HOSPITAL" in plano["termos"][0] and " DE " not in f" {plano['termos'][0]} "
    assert plano["aceita"]({"orgao_nome": "EBSERH",
                            "unidade_nome": "HOSPITAL UNIVERSITARIO DE CAMPINA GRANDE"})


def test_vazio_mostra_quem_o_pncp_devolveu(db_vazio):
    garantir_tabela(db_vazio)
    cli = _Cliente([_reg("00394452000103-1-000010/2026", cnpj="00394452000103", uasg="160345",
                         uf="RN")], {})
    r = buscar(db_vazio, "HOSPITAL MILITAR DE AREA", client=cli, vocab=Vocabulario({}),
               hoje="2026-10-15")
    assert r["editais"] == []
    assert r["recusados"][0]["uasg"] == "160345" and r["recusados"][0]["editais"] == 1


def test_sugestao_traz_unidades_que_publicam(db_vazio):
    _acervo(db_vazio, EXERCITO)
    u = bpo.sugerir_unidades(db_vazio, "GUARNICAO", ufs=["PB"])
    assert [x["chave"] for x in u] == ["00394452000103:160139"]
    assert bpo.sugerir_unidades(db_vazio, "", ufs=["RN"])[0]["uasg"] == "160345"
    assert bpo.sugerir_unidades(db_vazio, "", ufs=["RN"], ufs_permitidas=["PB"])[0]["uasg"] == "160139"


# ── Travas da unidade usada SEM o humano escolher (medidas em 16/10/2026) ────

def test_nome_generico_nunca_decide_sozinho(db_vazio):
    """O nosso cliente "FUNDO MUNICIPAL DE SAUDE" (PE) casava o fundo de AFRÂNIO."""
    _acervo(db_vazio, [("11111111000111", "MUNICIPIO DE AFRANIO", "FUNDO MUNICIPAL DE SAUDE", "000130", "PE")])
    achados = bpo.achar_publicadores(db_vazio, "FUNDO MUNICIPAL DE SAUDE", ufs=["PE"])
    assert achados and achados[0]["exato"]
    assert bpo.usar_sem_perguntar(achados, bpo._tokens("FUNDO MUNICIPAL DE SAUDE")) == []
    # truncado também é genérico: "MUNI" é MUNICIPIO
    assert not bpo.tem_identidade(bpo._tokens("FUNDO MUNICIPAL DE SAUDE DO MUNI"))


def test_palavra_a_mais_no_pncp_e_outro_orgao(db_vazio):
    """"ESTADO DO TOCANTINS" não é a "DEFENSORIA PÚBLICA DO ESTADO DO TOCANTINS"."""
    _acervo(db_vazio, [("22222222000122", "DEFENSORIA PUBLICA DO ESTADO",
                        "DEFENSORIA PUBLICA DO ESTADO DO TOCANTINS", "926040", "TO")])
    achados = bpo.achar_publicadores(db_vazio, "ESTADO DO TOCANTINS", ufs=["TO"])
    assert achados and not achados[0]["exato"]
    assert bpo.usar_sem_perguntar(achados, bpo._tokens("ESTADO DO TOCANTINS")) == []


def test_dois_publicadores_com_codigo_local_e_ambiguo(db_vazio):
    """"MUNICIPIO DE GUARA" (truncado) casava GUARANTÃ e GUARACI, ambos UASG "1"."""
    _acervo(db_vazio, [("33333333000133", "MUNICIPIO DE GUARANTA", "MUNICIPIO DE GUARANTA", "1", "SP"),
                       ("44444444000144", "MUNICIPIO DE GUARACI", "MUNICIPIO DE GUARACI", "1", "SP")])
    achados = bpo.achar_publicadores(db_vazio, "MUNICIPIO DE GUARA", ufs=["SP"])
    assert bpo.usar_sem_perguntar(achados, bpo._tokens("MUNICIPIO DE GUARA")) == []


def test_mesma_uasg_canonica_sob_dois_publicadores_passa(db_vazio):
    """HMA de Brasília: Exército e Base Administrativa, mesma 160088."""
    _acervo(db_vazio, [("00394452000103", "COMANDO DO EXERCITO", "HOSPITAL MILITAR DE AREA DE BRASILIA", "160088", "DF"),
                       ("55555555000155", "BASE ADMINISTRATIVA", "HOSPITAL MILITAR DE AREA DE BRASILIA", "160088", "DF")])
    achados = bpo.achar_publicadores(db_vazio, "HOSP MILITAR DE AREA DE BRASILIA", ufs=["DF"])
    assert len(bpo.usar_sem_perguntar(achados, bpo._tokens("HOSP MILITAR DE AREA DE BRASILIA"))) == 2


# ── Aprendizado e prioridade do publicador (pedido do Luiz, 16/10/2026) ──────
# "Quando eu escrevo SECRETARIA DE ESTADO DE SAUDE com CE, são vários CNPJs —
# o sistema deve direcionar sempre como prioridade o CNPJ/UASG do publicador."

def _sesa(db):
    garantir_tabela(db)
    for cnpj, nome in (("07954571000104", "SECR DE SAUDE DO ESTADO DO CEARA"),
                       ("07954571001429", "SECR DA SAUDE DO EST DO CEARA")):
        _contrato(db, cnpj, nome, "CE")
        registrar(db, cnpj, "uasg", "240001", status="aprovado", ancora_cnpj="07954480000179")
        registrar(db, cnpj, "cnpj", "07954480000179", status="aprovado")
    _acervo(db, [("07954480000179", "ESTADO DO CEARA", "SECRETARIA DA SAUDE", "240001", "CE")] * 3
            + [("07954480000179", "ESTADO DO CEARA", "POLICIA MILITAR", "240012", "CE")])


def test_texto_generico_vai_para_a_uasg_do_publicador_dos_clientes(db_vazio):
    _sesa(db_vazio)
    plano = resolver_consulta(db_vazio, "secretaria de estado de saude", ufs=["CE"])
    assert plano["termos"] == ["07.954.480/0001-79"]
    assert plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240001"})
    assert not plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240012"})


def test_cliente_com_uasg_aprovada_nao_traz_o_cnpj_inteiro(db_vazio):
    """O vínculo de CNPJ inteiro do ESTADO DO CEARÁ traria a Polícia Militar."""
    _sesa(db_vazio)
    plano = resolver_consulta(db_vazio, "07954571000104", ufs=["CE"])
    assert plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240001"})
    assert not plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240012"})


def test_lista_poe_o_publicador_primeiro_e_junta_os_cnpjs(db_vazio):
    _sesa(db_vazio)
    pubs = bpo.sugerir_unidades(db_vazio, "SECRETARIA DE ESTADO DE SAUDE", ufs=["CE"])
    assert pubs[0]["chave"] == "07954480000179:240001" and pubs[0]["origem"] == "vinculo"
    assert len(pubs[0]["clientes"]) == 2          # dois CNPJs nossos, UMA linha
    clientes = bpo.sugerir_orgaos(db_vazio, "SECRETARIA DE ESTADO DE SAUDE", ufs=["CE"])
    assert {c["cnpj"] for c in clientes} == {"07954571000104", "07954571001429"}
    assert "SECRETARIA DA SAUDE (UASG 240001)" in clientes[0]["publica_como"]


def test_escolha_do_usuario_e_aprendida_e_passa_a_valer(db_vazio):
    _sesa(db_vazio)
    # o usuário digitou um nome que não casa com nada e escolheu a unidade
    assert bpo.aprender(db_vazio, "sesa ceara", ["CE"], "07954480000179:240001",
                        "SECRETARIA DA SAUDE — ESTADO DO CEARA (UASG 240001)",
                        quando="2026-10-16T09:00:00")
    plano = resolver_consulta(db_vazio, "SESA  CEARÁ", ufs=["CE"])   # grafia diferente, mesmas palavras
    assert plano["tipo"] == "unidade" and plano["aprendido"]["vezes"] == 1
    assert plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240001"})
    assert "sua escolha em 16/10" in plano["avisos"][0]
    # aprendizado é por UF: em RN o texto não leva lá
    assert "aprendido" not in resolver_consulta(db_vazio, "sesa ceara", ufs=["RN"])
    # e aparece em primeiro na lista, marcado
    assert bpo.sugerir_unidades(db_vazio, "sesa ceara", ufs=["CE"])[0]["origem"] == "escolha"


def test_escolha_mais_recente_manda(db_vazio):
    _sesa(db_vazio)
    bpo.aprender(db_vazio, "sesa", ["CE"], "07954480000179:240001", quando="2026-10-16T09:00:00")
    bpo.aprender(db_vazio, "sesa", ["CE"], "07954480000179:240012", quando="2026-10-16T10:00:00")
    plano = resolver_consulta(db_vazio, "sesa", ufs=["CE"])
    assert plano["aceita"]({"orgao_cnpj": "07954480000179", "unidade_codigo": "240012"})


def test_buscar_pelo_proprio_texto_nao_aprende(db_vazio):
    assert not bpo.aprender(db_vazio, "SESA", ["CE"], "sesa")
