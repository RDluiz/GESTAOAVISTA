"""Travas do vínculo órgão-comprador → órgão-publicador.

Cada teste aqui corresponde a um caso REAL medido em 09/09/2026 e registrado em
docs/historico/MEDICAO_VINCULO_ORGAO.md. Não são exemplos inventados.
"""
import pytest

from services.orgao_vinculos import (
    RAIZES_GENERICAS, garantir_tabela, decidir, expandir_por_uasg, identidades,
    LIMIAR_NOME_SOZINHO, filtro_de_identidades, pontuar, registrar,
    semelhanca_nome, sugestoes_pendentes, termos_de_busca, tokens_orgao,
    uasg_canonica,
)


# ── Trava 2: a UASG que parece nacional e não é ───────────────────────────────

@pytest.mark.parametrize("codigo", ["240001", "943001", "160050", "925550", "155020"])
def test_uasg_canonica_aceita_seis_digitos(codigo):
    assert uasg_canonica(codigo)


@pytest.mark.parametrize("codigo", [
    "0", "1", "01", "2", "5", "10", "21", "25", "27", "78", "93", "267",
    "0001", "0000", "000000001", "5795", "13102", "1501566", "04384829000196",
])
def test_uasg_local_nunca_e_canonica(codigo):
    """'1' aponta para São José do Rio Preto E Terra Roxa; '01' para Campina
    Grande E o Instituto de Proteção à Infância do RN. Chave nacional, não são."""
    assert not uasg_canonica(codigo)


def test_uasg_local_nao_vira_identidade_de_busca(db_vazio):
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "uasg", "01", status="aprovado",
              ancora_cnpj="07954480000179")
    assert "01" not in termos_de_busca(db_vazio, "07954571000104")


def test_uasg_canonica_vira_identidade_de_busca(db_vazio):
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "uasg", "240001", status="aprovado",
              ancora_cnpj="07954480000179")
    # B1: o que entra na CONSULTA é o CNPJ âncora; o código vale no pós-filtro.
    assert "07954480000179" in termos_de_busca(db_vazio, "07954571000104")


# ── Trava 1: a raiz de CNPJ que cobre o país ──────────────────────────────────

def test_raiz_generica_nao_pontua_sozinha():
    """00394502 é a Marinha inteira: 19 CNPJs em 13 UFs."""
    peso, sinais = pontuar("HOSP NAVAL DE NATAL", "00394502006428", "RN",
                           {"cnpj": "00394502000144", "orgao_nome": "COMANDO DA MARINHA",
                            "unidade_nome": "", "uf": "RN", "uasgs": []})
    assert "raiz_generica" in sinais and "raiz" not in sinais
    assert peso < 1.0


def test_raiz_propria_pontua():
    peso, sinais = pontuar("HOSP GERAL DE FORTALEZA", "10246060000223", "CE",
                           {"cnpj": "10246060000142", "orgao_nome": "HOSP GERAL DE FORTALEZA",
                            "unidade_nome": "", "uf": "CE", "uasgs": []})
    assert "raiz" in sinais and peso >= 2.0


def test_raizes_genericas_sao_as_cinco_medidas():
    assert RAIZES_GENERICAS == {"15126437", "00394429", "00394502", "00394544", "92787118"}


# ── O nome: casar em palavra genérica não é casar ─────────────────────────────

# ── B2: peso medido no lugar da lista à mão ─────────────────────────────────
# O que separa Marinha de Exército NÃO é um corte de "palavra rara": COMANDO tem
# idf 4,28 (1,4% dos nomes) e passaria em qualquer corte absoluto. O que separa
# é a comparação — EXERCITO (6,02) e MARINHA (5,32) DIFEREM e pesam mais do que
# o COMANDO que coincide.

@pytest.fixture(scope="module")
def idf_real():
    """IDF de um vocabulário pequeno, com as proporções medidas na base real."""
    import math
    nomes = (["MUNICIPIO DE X%d" % i for i in range(60)]
             + ["SECRETARIA DE SAUDE %d" % i for i in range(20)]
             + ["ESTADO DE Y%d" % i for i in range(10)]
             + ["FUNDO MUNICIPAL DE SAUDE %d" % i for i in range(10)]
             + ["COMANDO DO EXERCITO", "COMANDO DA MARINHA",
                "COMANDO DA AERONAUTICA", "ESTADO DO CEARA",
                "HOSPITAL GERAL DE FORTALEZA"])
    freq = {}
    for n in nomes:
        for t in tokens_orgao(n):
            freq[t] = freq.get(t, 0) + 1
    return {"n": len(nomes), "freq": freq, "teto": math.log(len(nomes))}


@pytest.mark.parametrize("a,b", [
    ("COMANDO DO EXERCITO", "COMANDO DA MARINHA"),
    ("COMANDO DA AERONAUTICA", "COMANDO DA MARINHA"),
    ("FUNDO MUNICIPAL DE SAUDE", "SECRETARIA DE ESTADO DA SAUDE"),
    ("HOSP NAVAL DE NATAL", "COMANDO DO EXERCITO"),
])
def test_os_casos_reprovados_ficam_abaixo_do_limiar(a, b, idf_real):
    """Os pares que o Luiz reprovou em 10/09/2026."""
    assert semelhanca_nome(a, b, idf_real) < LIMIAR_NOME_SOZINHO


@pytest.mark.parametrize("a,b", [
    ("SECR DE SAUDE DO ESTADO DO CEARA", "ESTADO DO CEARA"),
    ("COMANDO DO EXERCITO", "COMANDO DO EXERCITO"),
    ("HOSP GERAL DE FORTALEZA", "HOSPITAL GERAL DE FORTALEZA"),
])
def test_os_casos_bons_ficam_acima_do_limiar(a, b, idf_real):
    assert semelhanca_nome(a, b, idf_real) >= LIMIAR_NOME_SOZINHO


def test_palavra_comum_sozinha_nao_sustenta_casamento(idf_real):
    """Dois 'FUNDO MUNICIPAL DE SAUDE' de municípios diferentes são idênticos no
    papel — o nome não distingue, e o veto tem que vir da estrutura."""
    assert semelhanca_nome("FUNDO MUNICIPAL DE SAUDE",
                           "FUNDO MUNICIPAL DE SAUDE", idf_real) == 1.0
    # …mas contra um nome de outra natureza, cai:
    assert semelhanca_nome("FUNDO MUNICIPAL DE SAUDE",
                           "MUNICIPIO DE X1", idf_real) < LIMIAR_NOME_SOZINHO


def test_token_rarissimo_nao_estoura_o_peso(idf_real):
    """Sem teto, um erro de digitação (token único no corpus) viraria a
    evidência mais forte da comparação."""
    from services.orgao_vinculos import _peso
    assert _peso("PALAVRAQUENAOEXISTE", idf_real) == idf_real["teto"]
    assert _peso("MUNICIPIO", idf_real) < _peso("CEARA", idf_real)


def test_exercito_casa_com_exercito_apesar_da_raiz_diferente(idf_real):
    """Nossa base tem o Exército sob 10295746; o PNCP publica sob 00394452."""
    peso, sinais = pontuar("COMANDO DO EXERCITO", "10295746000123", "RN",
                           {"cnpj": "00394452000103", "orgao_nome": "COMANDO DO EXERCITO",
                            "unidade_nome": "HOSPITAL GERAL DE NATAL", "uf": "RN",
                            "uasgs": ["160345"]}, idf_real)
    assert peso >= 3.0 and any(s.startswith("nome=") for s in sinais)


def test_aeronautica_nao_casa_com_marinha(idf_real):
    peso, sinais = pontuar("COMANDO DA AERONAUTICA", "00394429017429", "RJ",
                           {"cnpj": "00394502000144", "orgao_nome": "COMANDO DA MARINHA",
                            "unidade_nome": "", "uf": "RJ", "uasgs": ["765720"]}, idf_real)
    assert peso < 3.0
    assert any(s.startswith("nome_fraco") for s in sinais)


# ── O ciclo sugerir → decidir → usar ──────────────────────────────────────────

def test_sugestao_nao_entra_na_busca_antes_de_aprovada(db_vazio):
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "cnpj", "07954480000179")
    assert termos_de_busca(db_vazio, "07954571000104") == ["07954571000104"]


def test_aprovada_entra_e_o_cnpj_proprio_vem_primeiro(db_vazio):
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "cnpj", "07954480000179")
    alvo = identidades(db_vazio, "07954571000104", status="sugerido")[0]
    decidir(db_vazio, alvo["id"], True)
    termos = termos_de_busca(db_vazio, "07954571000104")
    assert termos[0] == "07954571000104" and "07954480000179" in termos


def test_rejeicao_impede_a_re_sugestao(db_vazio):
    """A rejeição é gravada, não apagada — é o que impede a descoberta semanal
    de ressuscitar o que o humano já recusou."""
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "cnpj", "07954605000160")
    alvo = identidades(db_vazio, "07954571000104", status="sugerido")[0]
    decidir(db_vazio, alvo["id"], False)
    assert registrar(db_vazio, "07954571000104", "cnpj", "07954605000160") is False
    assert termos_de_busca(db_vazio, "07954571000104") == ["07954571000104"]


def test_identidade_propria_nunca_e_gravada(db_vazio):
    garantir_tabela(db_vazio)
    assert registrar(db_vazio, "07954571000104", "cnpj", "07954571000104") is False


# ── A regra do Luiz, reescrita pelo B1 ───────────────────────────────────────
# Era "mesma UASG = mesma unidade para sempre, ainda que o CNPJ mude". Só que o
# código não é chave nacional, então "o código aprovado apareceu sob outro CNPJ"
# tem duas leituras. Vira sugestão de um clique, não aprovação silenciosa.

def test_codigo_ja_aprovado_sob_cnpj_novo_vira_sugestao(db_vazio):
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "uasg", "240001", status="aprovado",
              ancora_cnpj="07954480000179")
    linhas = [{"cnpj_orgao": "07954571000104", "uasg": "240001",
               "numero_controle": "00394536000139-1-000001/2026",
               "orgao_pncp": "COMISSAO DEMARCADORA DE LIMITES"}]
    expandidos = expandir_por_uasg(db_vazio, linhas)
    assert len(expandidos) == 1
    assert expandidos[0]["cnpj_novo"] == "00394536000139"
    assert "00394536000139" not in termos_de_busca(db_vazio, "07954571000104")
    assert any(i["valor"] == "00394536000139"
               for i in identidades(db_vazio, "07954571000104", status="sugerido"))


def test_cnpj_ja_conhecido_nao_vira_sugestao_repetida(db_vazio):
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "uasg", "240001", status="aprovado",
              ancora_cnpj="07954480000179")
    linhas = [{"cnpj_orgao": "07954571000104", "uasg": "240001",
               "numero_controle": "07954480000179-1-021800/2026",
               "orgao_pncp": "ESTADO DO CEARA"}]
    assert expandir_por_uasg(db_vazio, linhas) == []


def test_uasg_local_nao_absorve_nada(db_vazio):
    """'1' casaria São José do Rio Preto com Terra Roxa."""
    garantir_tabela(db_vazio)
    registrar(db_vazio, "45132495000140", "uasg", "1", status="aprovado",
              ancora_cnpj="46634291000170")
    linhas = [{"cnpj_orgao": "45132495000140", "uasg": "1",
               "numero_controle": "46634291000170-1-001177/2025",
               "orgao_pncp": "MUNICIPIO DE ITAPETININGA"}]
    assert expandir_por_uasg(db_vazio, linhas) == []


# ── Trava 3: o vínculo não cruza UF, e alguns nem dentro dela ─────────────────
# Regra do Luiz (09/09/2026): órgão só se vincula a órgão da mesma UF, e há
# órgãos cujas unidades compram separado — a EBSERH é o caso. Medido no PNCP no
# mesmo dia, contando UFs de um único CNPJ publicador:
#   00394452000103 EXÉRCITO 24 UFs · 15126437000305 EBSERH 25 UFs
#   00394429000100 AERONÁUTICA 18 · 00394502000144 MARINHA 18
#   07954480000179 ESTADO DO CEARÁ 1

from services.orgao_vinculos import cnpj_e_identidade_segura
from services.pncp_service import _filtrar_por_vinculo


def test_cnpj_de_uma_uf_e_poucas_unidades_serve_de_identidade():
    assert cnpj_e_identidade_segura(["RN"], 1)      # SESAP-RN


@pytest.mark.parametrize("ufs", [
    ["CE", "SP"],
    ["AL","AM","AP","BA","CE","DF","ES","GO","MA","MG"],   # EBSERH
])
def test_cnpj_nacional_nao_serve_de_identidade(ufs):
    """A EBSERH usa UM CNPJ em 25 UFs; cada hospital compra por si."""
    assert not cnpj_e_identidade_segura(ufs, 1)


def test_sem_medicao_nao_vincula():
    """Na dúvida não se vincula — não medir não é o mesmo que estar tudo bem."""
    assert not cnpj_e_identidade_segura([])
    assert not cnpj_e_identidade_segura(["CE"], None)


def test_vinculo_entre_ufs_diferentes_e_recusado(db_vazio):
    garantir_tabela(db_vazio)
    ok = registrar(db_vazio, "07954571000104", "cnpj", "08241754000145",
                   uf="CE", uf_candidato="RN")
    assert ok is False
    assert termos_de_busca(db_vazio, "07954571000104") == ["07954571000104"]


def test_cnpj_da_ebserh_e_recusado_e_a_uasg_e_aceita(db_vazio):
    garantir_tabela(db_vazio)
    ufs_ebserh = ["AL","AM","AP","BA","CE","DF","ES","GO","MA","MG","MS","MT",
                  "PA","PB","PE","PI","PR","RJ","RN","RR","RS","SC","SE","SP","TO"]
    assert registrar(db_vazio, "15126437001468", "cnpj", "15126437000305",
                     uf="CE", uf_candidato="CE", ufs_do_publicador=ufs_ebserh) is False
    assert registrar(db_vazio, "15126437001468", "uasg", "155020",
                     ancora_cnpj="15126437000305",
                     uf="CE", uf_candidato="CE") is True


def test_cnpj_estreito_nos_dois_eixos_e_aceito(db_vazio):
    garantir_tabela(db_vazio)
    assert registrar(db_vazio, "07954571000104", "cnpj", "08241754000145",
                     uf="CE", uf_candidato="CE", ufs_do_publicador=["CE"],
                     unidades_do_publicador=1) is True


# ── A rede embaixo: mesmo aprovado, o achado de outra UF cai ──────────────────

def test_achado_de_vinculo_em_outra_uf_e_descartado(db_vazio):
    garantir_tabela(db_vazio)
    registrar(db_vazio, "10295746000123", "uasg", "160345",
              ancora_cnpj="00394452000103", uf="RN", uf_candidato="RN",
              status="aprovado")
    brutos = [
        {"orgao_cnpj": "10295746000123", "uf": "RN", "unidade_codigo": "1"},  # próprio
        {"orgao_cnpj": "00394452000103", "uf": "RN", "unidade_codigo": "160345"},
        {"orgao_cnpj": "00394452000103", "uf": "MG", "unidade_codigo": "160345"},
        {"orgao_cnpj": "00394452000103", "uf": "PB", "unidade_codigo": "160345"},
    ]
    saida = _filtrar_por_vinculo(db_vazio, brutos, "10295746000123", "RN")
    assert len(saida) == 2
    assert all(b["uf"] == "RN" for b in saida)


def test_cnpj_proprio_nunca_e_cortado(db_vazio):
    """O CNPJ do alvo não é vínculo: é o comportamento histórico, e mexer nele
    mudaria resultado que já estava certo."""
    garantir_tabela(db_vazio)
    brutos = [{"orgao_cnpj": "10295746000123", "uf": "MG", "unidade_codigo": "9"}]
    assert _filtrar_por_vinculo(db_vazio, brutos, "10295746000123", "RN") == brutos


def test_sem_vinculo_aprovado_nada_de_terceiro_passa(db_vazio):
    """Antes o filtro só olhava UF: um registro de outro órgão na MESMA UF
    passava sem que ninguém tivesse aprovado aquele órgão."""
    garantir_tabela(db_vazio)
    brutos = [{"orgao_cnpj": "00394452000103", "uf": "RN", "unidade_codigo": "160345"}]
    assert _filtrar_por_vinculo(db_vazio, brutos, "10295746000123", "RN") == []


# ── B1: o código de unidade só vale colado no órgão ──────────────────────────

def test_unidade_aprovada_nao_casa_o_mesmo_codigo_em_outro_orgao(db_vazio):
    """MEDIDO 10/09/2026: o código 240001 é a SECRETARIA DA SAUDE dentro do
    ESTADO DO CEARÁ e a 1ª COMISSÃO DEMARCADORA DE LIMITES (Belém/PA) no
    cadastro federal. Aprovar 'a unidade 240001' não pode trazer as duas."""
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "uasg", "240001",
              ancora_cnpj="07954480000179", uf="CE", uf_candidato="CE",
              status="aprovado")
    brutos = [
        {"orgao_cnpj": "07954480000179", "uf": "CE", "unidade_codigo": "240001"},
        {"orgao_cnpj": "00394536000139", "uf": "CE", "unidade_codigo": "240001"},
    ]
    saida = _filtrar_por_vinculo(db_vazio, brutos, "07954571000104", "CE")
    assert [b["orgao_cnpj"] for b in saida] == ["07954480000179"]


def test_unidade_aprovada_nao_traz_as_outras_do_mesmo_orgao(db_vazio):
    """O ESTADO DO CEARÁ publica para 252 unidades. Aprovar a Saúde não pode
    trazer Polícia Militar e Bombeiros."""
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "uasg", "240001",
              ancora_cnpj="07954480000179", uf="CE", uf_candidato="CE",
              status="aprovado")
    brutos = [
        {"orgao_cnpj": "07954480000179", "uf": "CE", "unidade_codigo": "240001"},
        {"orgao_cnpj": "07954480000179", "uf": "CE", "unidade_codigo": "101031"},
        {"orgao_cnpj": "07954480000179", "uf": "CE", "unidade_codigo": "101041"},
    ]
    saida = _filtrar_por_vinculo(db_vazio, brutos, "07954571000104", "CE")
    assert [b["unidade_codigo"] for b in saida] == ["240001"]


def test_vinculo_de_unidade_consulta_pelo_cnpj_ancora(db_vazio):
    """A consulta vai pelo CNPJ (o código não é chave nacional); a precisão sai
    do pós-filtro."""
    garantir_tabela(db_vazio)
    registrar(db_vazio, "07954571000104", "uasg", "240001",
              ancora_cnpj="07954480000179", uf="CE", uf_candidato="CE",
              status="aprovado")
    termos = termos_de_busca(db_vazio, "07954571000104")
    assert termos == ["07954571000104", "07954480000179"]
    assert "240001" not in termos


def test_unidade_sem_ancora_e_recusada(db_vazio):
    garantir_tabela(db_vazio)
    assert registrar(db_vazio, "07954571000104", "uasg", "240001",
                     uf="CE", uf_candidato="CE") is False


# ── Um comprador, vários CNPJs: propagação ───────────────────────────────────
# Caso do Luiz: no CE a SESA aparece sob 5 inscrições (/0001-04, /0013-48,
# /0014-29, /0022-39, /0038-04) e o FUNDO ESTADUAL DE SAUDE (74031865000151)
# está unificado a ela à mão em `clientes_unificados`. São 179 alvos de um
# comprador só — aprovar quatro vezes a mesma coisa deixaria três cegos.

from services.orgao_vinculos import irmaos, propagar_para_irmaos


@pytest.fixture
def db_ceara(db_vazio):
    conn = db_vazio.get_connection()
    cur = conn.cursor()
    for cnpj, orgao in [
        ("07.954.571/0001-04", "SECR DE SAUDE DO ESTADO DO CEARA"),
        ("07.954.571/0014-29", "SECR DA SAUDE DO EST DO CEARA"),
        ("07.954.571/0038-04", "SECR DA SAUDE DO EST DO CEARA"),
        ("74.031.865/0001-51", "FUNDO ESTADUAL DE SAUDE"),
        ("15.126.437/0014-68", "EMPRESA BRASILEIRA DE SERV HOSP EBS"),
        ("15.126.437/0003-05", "EMPRESA BRASILEIRA DE SERVICOS HOSPITALARES"),
        ("42.498.717/0001-55", "SECRDE ESTDE SAUDE DO RJ"),
    ]:
        cur.execute("INSERT INTO contratos (cnpj, orgao, uf_cliente, principio_ativo) "
                    "VALUES (?,?,?,?)",
                    (cnpj, orgao, "RJ" if "RJ" in orgao else "CE", "TESTE"))
    cur.execute("INSERT INTO clientes_unificados (uf, cliente_a, cliente_b) VALUES (?,?,?)",
                ("CE", "FUNDO ESTADUAL DE SAUDE", "SECR DE SAUDE DO ESTADO DO CEARA"))
    conn.commit(); conn.close()
    garantir_tabela(db_vazio)
    return db_vazio


def test_irmaos_acha_as_filiais_e_o_cliente_unificado(db_ceara):
    achados = {i["cnpj"]: i["motivo"] for i in irmaos(db_ceara, "07954571000104")}
    assert achados["07954571001429"] == "mesma raiz de CNPJ na mesma UF"
    assert achados["07954571003804"] == "mesma raiz de CNPJ na mesma UF"
    assert achados["74031865000151"] == "unificação de clientes"


def test_irmaos_nao_atravessa_uf(db_ceara):
    assert all(i["uf"] == "CE" for i in irmaos(db_ceara, "07954571000104"))
    assert "42498717000155" not in {i["cnpj"] for i in irmaos(db_ceara, "07954571000104")}


def test_filial_de_ebserh_nao_e_irma(db_ceara):
    """Mesma raiz, mesma UF — e ainda assim compram separado. Raiz genérica
    nunca vira irmandade."""
    assert irmaos(db_ceara, "15126437001468") == []


def test_aprovar_propaga_para_o_fundo_e_as_filiais(db_ceara):
    registrar(db_ceara, "07954571000104", "cnpj", "08241754000145",
              uf="CE", uf_candidato="CE", ufs_do_publicador=["CE"],
              unidades_do_publicador=1)
    sug = identidades(db_ceara, "07954571000104", status="sugerido")[0]
    r = decidir(db_ceara, sug["id"], True)
    alcancados = {p["cnpj_alvo"] for p in r["propagados"]}
    assert alcancados == {"07954571001429", "07954571003804", "74031865000151"}
    # e o vínculo passa a valer de verdade na busca dos três
    for c in alcancados:
        assert "08241754000145" in termos_de_busca(db_ceara, c)


def test_rejeitar_nao_propaga(db_ceara):
    registrar(db_ceara, "07954571000104", "cnpj", "08241754000145",
              uf="CE", uf_candidato="CE", ufs_do_publicador=["CE"],
              unidades_do_publicador=1)
    sug = identidades(db_ceara, "07954571000104", status="sugerido")[0]
    r = decidir(db_ceara, sug["id"], False)
    assert r["propagados"] == []
    assert termos_de_busca(db_ceara, "74031865000151") == ["74031865000151"]


def test_uasg_nao_propaga_para_irmao_de_mesma_raiz(db_vazio):
    """O COMANDO DO EXÉRCITO tem duas inscrições no RN. A UASG 160345 é de UMA
    unidade — dar essa identidade à outra inscrição atribuiria a compra errada."""
    conn = db_vazio.get_connection(); cur = conn.cursor()
    for cnpj, orgao in [("10.295.746/0001-23", "COMANDO DO EXERCITO"),
                        ("10.295.746/0002-04", "COMANDO DO EXERCITO")]:
        cur.execute("INSERT INTO contratos (cnpj, orgao, uf_cliente, principio_ativo) "
                    "VALUES (?,?,?,?)", (cnpj, orgao, "RN", "TESTE"))
    conn.commit(); conn.close()
    garantir_tabela(db_vazio)
    registrar(db_vazio, "10295746000123", "uasg", "160345", uf="RN", uf_candidato="RN",
              ancora_cnpj="00394452000103")
    sug = identidades(db_vazio, "10295746000123", status="sugerido")[0]
    r = decidir(db_vazio, sug["id"], True)
    assert r["propagados"] == []
    assert termos_de_busca(db_vazio, "10295746000204") == ["10295746000204"]


def test_uasg_propaga_quando_o_humano_unificou(db_ceara):
    """Se o Luiz declarou que os dois são o mesmo comprador, a unidade vale
    para os dois — a declaração dele é mais forte que a inferência por raiz."""
    registrar(db_ceara, "07954571000104", "uasg", "240001", uf="CE", uf_candidato="CE",
              ancora_cnpj="07954480000179")
    sug = identidades(db_ceara, "07954571000104", status="sugerido")[0]
    r = decidir(db_ceara, sug["id"], True)
    assert {p["cnpj_alvo"] for p in r["propagados"]} == {"74031865000151"}
    # a âncora vai para a consulta; o par vai para o pós-filtro
    assert "07954480000179" in termos_de_busca(db_ceara, "74031865000151")
    assert ("07954480000179", "240001") in \
        filtro_de_identidades(db_ceara, "74031865000151")["pares"]


# ── Segundo eixo: o CNPJ largo POR UNIDADES, não por UFs ─────────────────────
# Observação do Luiz: "a fundação talvez não seja quem compre ou publique, mas
# quem assina o contrato conosco". Medido no PNCP no mesmo dia: nem o FUNDO
# ESTADUAL DE SAUDE (74031865000151) nem a SECRETARIA (07954571000104) publicam
# UM registro sequer. Quem publica é o ESTADO DO CEARÁ — 1 UF e 252 unidades,
# entre elas POLÍCIA MILITAR, CORPO DE BOMBEIROS e PERÍCIA FORENSE.

def test_estado_do_ceara_e_largo_demais_para_ser_cnpj():
    """1 UF passa no primeiro eixo. 252 unidades reprovam no segundo."""
    assert not cnpj_e_identidade_segura(["CE"], 252)


@pytest.mark.parametrize("unidades,esperado", [
    (1, True), (2, True), (3, True), (4, True), (6, True),   # medidos: órgão único
    (34, False), (36, False), (41, False), (252, False),     # medidos: governo inteiro
])
def test_o_corte_de_unidades_segue_o_vao_medido(unidades, esperado):
    """A distribuição medida vai de 6 para 34 sem nada no meio."""
    assert cnpj_e_identidade_segura(["CE"], unidades) is esperado


def test_cnpj_do_estado_e_recusado_e_a_unidade_da_saude_e_aceita(db_vazio):
    garantir_tabela(db_vazio)
    assert registrar(db_vazio, "07954571000104", "cnpj", "07954480000179",
                     uf="CE", uf_candidato="CE", ufs_do_publicador=["CE"],
                     unidades_do_publicador=252) is False
    assert registrar(db_vazio, "07954571000104", "uasg", "240001",
                     ancora_cnpj="07954480000179",
                     uf="CE", uf_candidato="CE", status="aprovado") is True
    assert termos_de_busca(db_vazio, "07954571000104") == ["07954571000104",
                                                          "07954480000179"]


def test_uasg_vira_sugestao_para_irmao_de_raiz_em_vez_de_sumir(db_ceara):
    """As 5 inscrições da SESA são a mesma secretaria; as 2 do Exército no RN são
    unidades diferentes. Mesma forma, respostas opostas — então quem decide é o
    humano, com um clique, e não o silêncio."""
    registrar(db_ceara, "07954571000104", "uasg", "240001", uf="CE", uf_candidato="CE",
              ancora_cnpj="07954480000179")
    sug = identidades(db_ceara, "07954571000104", status="sugerido")[0]
    r = decidir(db_ceara, sug["id"], True)
    # o cliente unificado entra sozinho…
    assert {p["cnpj_alvo"] for p in r["propagados"]} == {"74031865000151"}
    # …e as filiais de mesma raiz viram sugestão, não vínculo
    pendentes = {i["cnpj_alvo"] for i in sugestoes_pendentes(db_ceara)}
    assert {"07954571001429", "07954571003804"} <= pendentes
    assert termos_de_busca(db_ceara, "07954571001429") == ["07954571001429"]


def test_sugestao_pre_b1_nao_e_oferecida_para_aprovacao(db_vazio):
    """Vínculo de unidade gravado antes do B1 não tem CNPJ âncora — não dá para
    honrar, então não pode aparecer na tela pedindo um clique."""
    garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO orgao_vinculos
        (cnpj_alvo,uf,tipo,valor,ancora_cnpj,status,origem,score,sinais,evidencia,
         criado_em,ativo) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
        ("07954571000104", "CE", "uasg", "240001", "", "sugerido", "sugerido",
         4.5, "", "{}", "2026-09-09"))
    conn.commit(); conn.close()
    assert sugestoes_pendentes(db_vazio) == []


# ── B3: veto por esfera — o caso que o Luiz reprovou ─────────────────────────
# "teve casos de querer juntar ... fundação municipal com secretaria estadual".
# MEDIDO 10/09/2026: `esfera_nome` vem preenchido em 50/50 registros da
# /api/search/ ("Estadual", "Municipal", "Federal"), e `contratos.esfera` já
# está preenchida na nossa base. Custo do veto: zero requisição.

from services.orgao_vinculos import esfera_do_alvo, esfera_norm, esferas_conflitam


@pytest.mark.parametrize("valor,esperado", [
    ("Estadual", "E"), ("ESTADUAL", "E"), ("Municipal", "M"), ("MUNICIPAL", "M"),
    ("Federal", "F"), ("FEDERAL", "F"), ("Distrital", "E"),
])
def test_esfera_normaliza_os_dois_vocabularios(valor, esperado):
    assert esfera_norm(valor) == esperado


@pytest.mark.parametrize("valor", ["AUTARQUIA", "INSTITUIÇÃO", "PRIVADO", "", None])
def test_forma_juridica_nao_e_esfera_e_nao_veta(valor):
    """Vetar com base em dado que não é esfera seria trocar um erro por outro."""
    assert esfera_norm(valor) == ""
    assert not esferas_conflitam("ESTADUAL", valor)
    assert not esferas_conflitam(valor, "Municipal")


def test_municipal_e_estadual_conflitam():
    assert esferas_conflitam("MUNICIPAL", "Estadual")
    assert esferas_conflitam("ESTADUAL", "Municipal")


def test_mesma_esfera_nao_conflita():
    assert not esferas_conflitam("ESTADUAL", "Estadual")
    assert not esferas_conflitam("FEDERAL", "Federal")


def test_fundacao_municipal_nao_vincula_a_secretaria_estadual(db_vazio):
    garantir_tabela(db_vazio)
    ok = registrar(db_vazio, "11242822000103", "cnpj", "08778268000160",
                   uf="PB", uf_candidato="PB",
                   ufs_do_publicador=["PB"], unidades_do_publicador=1,
                   esfera_alvo="MUNICIPAL", esfera_candidato="Estadual")
    assert ok is False
    assert termos_de_busca(db_vazio, "11242822000103") == ["11242822000103"]


def test_esfera_igual_continua_passando(db_vazio):
    garantir_tabela(db_vazio)
    assert registrar(db_vazio, "07954571000104", "cnpj", "08241754000145",
                     uf="CE", uf_candidato="CE",
                     ufs_do_publicador=["CE"], unidades_do_publicador=1,
                     esfera_alvo="ESTADUAL", esfera_candidato="Estadual") is True


def test_esfera_do_alvo_le_da_base(db_vazio):
    conn = db_vazio.get_connection()
    for esfera in ("ESTADUAL", "ESTADUAL", "MUNICIPAL"):
        conn.execute("INSERT INTO contratos (cnpj, orgao, uf_cliente, esfera, "
                     "principio_ativo) VALUES (?,?,?,?,?)",
                     ("07.954.571/0001-04", "SESA", "CE", esfera, "X"))
    conn.commit(); conn.close()
    assert esfera_do_alvo(db_vazio, "07954571000104") == "ESTADUAL"


def test_piso_derruba_os_candidatos_que_o_luiz_reprovou(idf_real):
    """Todos eles somam 1,5 — 'mesma UF' + 'código bem-formado', que descreve
    metade do PNCP. Sem evidência de identidade, não entram na fila."""
    from services.orgao_vinculos import PISO_DA_SUGESTAO
    reprovados = [
        ("COMANDO DO EXERCITO", "10295746000123", "RN", "COMANDO DA MARINHA"),
        ("COMANDO DA AERONAUTICA", "00394429017429", "RJ", "COMANDO DA MARINHA"),
        ("HOSP NAVAL DE NATAL", "00394502006428", "RN", "COMANDO DO EXERCITO"),
        ("HOSP GERAL DE FORTALEZA", "10246060000223", "CE", "ESTADO DO CEARA"),
    ]
    for alvo, cnpj, uf, cand in reprovados:
        peso, _ = pontuar(alvo, cnpj, uf,
                          {"cnpj": "00000000000191", "orgao_nome": cand,
                           "unidade_nome": "", "uf": uf, "uasgs": ["160345"]}, idf_real)
        assert peso < PISO_DA_SUGESTAO, f"{alvo} × {cand} ainda seria sugerido"


def test_piso_nao_derruba_o_ceara(idf_real):
    from services.orgao_vinculos import PISO_DA_SUGESTAO
    peso, _ = pontuar("SECR DE SAUDE DO ESTADO DO CEARA", "07954571000104", "CE",
                      {"cnpj": "07954480000179", "orgao_nome": "ESTADO DO CEARA",
                       "unidade_nome": "", "uf": "CE", "uasgs": ["240001"]}, idf_real)
    assert peso >= PISO_DA_SUGESTAO


# ── Truncamento: casar por prefixo sem abrir a porta para falso positivo ─────

def test_prefixo_recupera_o_nome_truncado(idf_real):
    """'HOSPITAL GERAL DE FORTALEZ' é como o PNCP nomeia a unidade; a nossa base
    tem 'HOSP GERAL DE FORTALEZA'. Como token, são palavras diferentes."""
    assert semelhanca_nome("HOSP GERAL DE FORTALEZA",
                           "HOSPITAL GERAL DE FORTALEZ", idf_real) >= LIMIAR_NOME_SOZINHO


@pytest.mark.parametrize("a,b", [
    ("COMANDO DO EXERCITO", "COMANDO DA MARINHA"),
    ("COMANDO DA AERONAUTICA", "COMANDO DA MARINHA"),
    ("HOSP NAVAL DE NATAL", "COMANDO DO EXERCITO"),
])
def test_prefixo_nao_ressuscita_os_reprovados(a, b, idf_real):
    """A tolerância a truncamento não pode reabrir o que o Luiz reprovou."""
    assert semelhanca_nome(a, b, idf_real) < LIMIAR_NOME_SOZINHO


def test_prefixo_curto_nao_cola_palavras_diferentes():
    from services.orgao_vinculos import _mesmo_token
    assert not _mesmo_token("SAO", "SAUDE")
    assert not _mesmo_token("INST", "INSTITUTO")     # curto demais
    assert _mesmo_token("FORTALEZ", "FORTALEZA")
    assert _mesmo_token("ARARAQ", "ARARAQUARA")
    assert not _mesmo_token("EXERCITO", "MARINHA")


def test_sugestao_gravada_sob_regra_velha_some_da_fila(db_vazio):
    """As regras evoluem. Sugestão que não alcança o piso ATUAL não pode
    continuar pedindo um clique só porque foi gravada antes."""
    from services.orgao_vinculos import PISO_DA_SUGESTAO
    garantir_tabela(db_vazio)
    conn = db_vazio.get_connection()
    for score, valor in ((1.5, "07954605000160"), (4.5, "07954480000179")):
        conn.execute("""INSERT INTO orgao_vinculos
            (cnpj_alvo,uf,tipo,valor,ancora_cnpj,status,origem,score,sinais,evidencia,
             criado_em,ativo) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)""",
            ("07954571000104", "CE", "cnpj", valor, "", "sugerido", "sugerido",
             score, "uf+uasg_canonica", "{}", "2026-09-09"))
    conn.commit(); conn.close()
    fila = sugestoes_pendentes(db_vazio)
    assert [s["valor"] for s in fila] == ["07954480000179"]
    assert all(s["score"] >= PISO_DA_SUGESTAO for s in fila)


def test_sugestao_de_irmao_nao_e_julgada_pelo_piso_do_nome(db_ceara):
    """A evidência de um irmão é estrutural — 'outro CNPJ do mesmo comprador já
    tem este vínculo'. Medir isso com a régua da semelhança de nome seria usar
    o instrumento errado."""
    registrar(db_ceara, "07954571000104", "uasg", "240001", uf="CE", uf_candidato="CE",
              ancora_cnpj="07954480000179")
    sug = identidades(db_ceara, "07954571000104", status="sugerido")[0]
    decidir(db_ceara, sug["id"], True)
    irmaos_sugeridos = [s for s in sugestoes_pendentes(db_ceara) if s["origem"] == "irmao"]
    assert irmaos_sugeridos, "a sugestão de irmão sumiu por causa do piso do nome"


def test_cnpj_proprio_de_raiz_nacional_TAMBEM_respeita_a_uf(db_vazio):
    """A EBSERH usa UM CNPJ em 25 UFs e cada hospital compra separado. Auditoria
    de 10/09/2026: 298 achados (4% do acervo) vinham de outra UF, todos de
    alvos EBSERH e Ministério da Saúde — 106 marcados como CONCORRENTE e 9 como
    proposta ABERTA, com base em licitação de outro estado."""
    garantir_tabela(db_vazio)
    brutos = [
        {"orgao_cnpj": "15126437000143", "uf": "DF", "unidade_codigo": "155000"},
        {"orgao_cnpj": "15126437000143", "uf": "MG", "unidade_codigo": "153000"},
        {"orgao_cnpj": "15126437000143", "uf": "AL", "unidade_codigo": "150000"},
    ]
    saida = _filtrar_por_vinculo(db_vazio, brutos, "15126437000143", "DF")
    assert [b["uf"] for b in saida] == ["DF"]


def test_cnpj_proprio_comum_continua_poupado(db_vazio):
    """Só as 5 raízes medidas como nacionais mudam de comportamento; o resto
    segue como sempre foi, para não mexer em resultado que já estava certo."""
    garantir_tabela(db_vazio)
    brutos = [{"orgao_cnpj": "07954571000104", "uf": "SP", "unidade_codigo": "1"}]
    assert _filtrar_por_vinculo(db_vazio, brutos, "07954571000104", "CE") == brutos


def test_uf_vazia_no_registro_nao_e_outra_uf(db_vazio):
    """Desconhecido não veta. Sem isto, registro sem o campo preenchido sumiria
    em silêncio — o defeito que esta varredura existe para não repetir."""
    garantir_tabela(db_vazio)
    brutos = [{"orgao_cnpj": "15126437000143", "uf": "", "unidade_codigo": "155000"}]
    assert _filtrar_por_vinculo(db_vazio, brutos, "15126437000143", "DF") == brutos
