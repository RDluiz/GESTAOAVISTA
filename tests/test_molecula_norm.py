"""
Caracterização de `services/molecula_norm.py` — o critério da §2.5.

Este módulo nasceu na Onda 3 extraindo definições que estavam duplicadas em
`scripts/medicoes/medir_ganho_25.py` e `scripts/medicoes/medir_recall_25.py`. A extração foi
provada por confronto das duas implementações sobre 1.316 entradas do
vocabulário e 56.024 descrições reais do cache — ~1,08 milhão de
comparações, zero divergência (02/09/2026) — e, ponta a ponta, rodando os
dois scripts antes e depois sobre o mesmo banco: saída idêntica.

Aquela prova foi um confronto de uma vez só. Estes testes são o que fica:
travam o comportamento para que uma edição futura no módulo não mude
silenciosamente números que já foram publicados no
`docs/PNCP_MELHORIAS_BUSCA.md`.

Se um destes quebrar, a pergunta não é "o teste está errado?" — é "eu
acabei de invalidar a comparação com a §2.5 de propósito?". Se foi de
propósito, re-meça a linha de base no mesmo commit.
"""
from services import molecula_norm as mn


# ── Sal insensível à ordem — a razão de a R4 existir ─────────────────────

def test_sal_antes_e_sal_depois_dao_a_mesma_base():
    """Nós escrevemos `MESILATO DE DOXAZOSINA`; o CATMAT, `DOXAZOSINA
    MESILATO`. Sem isto, o Portão 1 mediria grafia, não molécula."""
    pares = [
        ("MESILATO DE DOXAZOSINA", "DOXAZOSINA MESILATO"),
        ("CLORIDRATO DE METFORMINA", "METFORMINA CLORIDRATO"),
        ("SULFATO DE ATROPINA", "ATROPINA SULFATO"),
        ("CLORIDRATO DE SELEGILINA", "SELEGILINA CLORIDRATO"),
        ("SUCCINATO DE METOPROLOL", "METOPROLOL SUCCINATO"),
    ]
    for nosso, deles in pares:
        assert mn.base_lista(mn.norm(nosso)) == mn.base_lista(mn.norm(deles))


def test_o_sal_sozinho_nunca_decide():
    """D1: removido o sal dos dois lados, o que sobra é que casa. Duas
    moléculas diferentes que compartilham só o contraíon não casam."""
    a = mn.base_lista(mn.norm("CLORIDRATO DE AMIODARONA"))
    b = mn.base_lista(mn.norm("CLORIDRATO DE VANCOMICINA"))
    assert a != b
    assert not mn.contiguo(a, b)


def test_acento_e_pontuacao_nao_separam():
    assert mn.norm("Ciprofloxacino, Cloridrato") == "CIPROFLOXACINO, CLORIDRATO"
    assert mn.ident("ONCO PROD-DISTRIBUIDORA") == "ONCOPRODDISTRIBUIDORA"


# ── Contiguidade: igual não é parecido ───────────────────────────────────

def test_contiguo_exige_sequencia_completa_e_encostada():
    assert mn.contiguo(["LEVOTIROXINA"], ["LEVOTIROXINA"]) is True
    # O caso real: o sal já saiu dos dois lados antes de chegar aqui.
    assert mn.base_lista(mn.norm("LEVOTIROXINA SODICA")) == ["LEVOTIROXINA"]
    assert mn.contiguo(["ROCURONIO"], ["UMECLIDINIO"]) is False
    assert mn.contiguo(["SACUBITRIL", "VALSARTANA"],
                       ["SACUBITRIL", "VALSARTANA", "COMPRIMIDO"]) is True
    # não é subconjunto: a ordem e a vizinhança contam.
    assert mn.contiguo(["SACUBITRIL", "VALSARTANA"],
                       ["SACUBITRIL", "ANLODIPINO", "VALSARTANA"]) is False


def test_lista_vazia_nunca_casa_com_nada():
    """Molécula que some inteira na normalização não pode casar com tudo."""
    assert mn.contiguo([], ["QUALQUER", "COISA"]) is False


# ── Tokens curtos, genéricos e exclusões ─────────────────────────────────

def test_token_curto_nao_entra_na_comparacao():
    """MIN_TOKEN=6 é o que impede "AGUA" e "VIRUS" de casarem meio mundo."""
    assert "AGUA" not in mn.tokens_lista("AGUA PARA INJETAVEIS")
    assert "INJETAVEIS" in mn.tokens_lista("AGUA PARA INJETAVEIS")


def test_genericos_pedem_a_forma_salina_completa():
    """LITIO e MAGNESIO são medicamentos de verdade; o problema é a palavra
    solta. O mapa guarda a forma que precisa aparecer na descrição."""
    assert mn.GENERICOS["LITIO"] == "CARBONATO DE LITIO"
    assert mn.GENERICOS["MAGNESIO"] == "SULFATO DE MAGNESIO"
    assert set(mn.GENERICOS) == {"LITIO", "MAGNESIO", "POTASSIO", "CALCIO",
                                 "ZINCO", "SODIO", "BICARBONATO"}


def test_exclusao_do_vocabulario_por_lista_e_por_padrao():
    assert mn.eh_excluido("MEDICAMENTO 3") is True
    assert mn.eh_excluido("medicamento3") is True
    assert mn.eh_excluido("GEL LUBRIFICANTE") is True
    assert mn.eh_excluido("BEVACIZUMABE") is False


# ── Sinal positivo: farmacêutico x diagnóstico (D2 v3) ───────────────────

def test_marcador_farmaceutico_por_dose_ou_forma():
    assert mn.marcador_farmaceutico("DIPIRONA 500MG/ML") is True
    assert mn.marcador_farmaceutico("AMOXICILINA COMPRIMIDO") is True
    assert mn.marcador_farmaceutico("CIMETIDINA DOSAGEM: 400") is True
    assert mn.marcador_farmaceutico("CIMETIDINA") is False


def test_as_duas_listas_de_diagnostico_sao_diferentes_de_proposito():
    """A do ganho é maior e casa por fronteira; a do recall é curta e casa
    por `ident`. A duplicação antiga escondia essa diferença."""
    assert "GASOMETRIA" in mn.DIAG_MARCADOR
    assert "GASOMETRIA" not in mn.DIAG_CORPUS
    assert "ANTI-" in mn.DIAG_CORPUS

    # Fronteira de palavra: "EXAME" dentro de outra palavra não dispara o
    # marcador do ganho — onde um falso positivo apagaria achado real.
    assert mn.marcador_diagnostico("EXAME DE SANGUE") is True
    assert mn.marcador_diagnostico("EXAMES") is False
    # Já a exclusão do corpus, por `ident`, é deliberadamente mais larga.
    assert mn.e_diagnostico_corpus("EXAMES") is True


# ── A cegueira do MIN_TOKEN (limitação MEDIDA, não bug a consertar aqui) ──

def test_min_token_apaga_o_que_distingue_produto():
    """Trava a limitação medida em 03/09/2026 para que ninguém a "conserte"
    sem querer — e para que quem for implementar a §2.5 tropece nela aqui.

    A régua descarta tokens com menos de 6 caracteres. Isso é deliberado
    (sem o corte, "AGUA" e "VIRUS" casariam meio mundo), mas apaga junto os
    sufixos e prefixos que separam produtos de uma mesma família. Estes
    pares são PRODUTOS DIFERENTES, de preços diferentes, e a régua os vê
    como um só. 30 bases e 72 entradas do vocabulário (5,5%) estão nesta
    situação — ver `scripts/medicoes/auditar_min_token.py`.

    Se este teste quebrar porque as bases passaram a diferir, ótimo: alguém
    resolveu o problema. Atualize o teste e re-meça a §2.5 no mesmo commit.
    """
    indistinguiveis = [
        ("FATOR IX DE COAGULACAO", "FATOR VIII DE COAGULACAO"),
        ("ALFA-AGALSIDASE", "BETA-AGALSIDASE"),
        ("ALFAINTERFERONA 2A", "ALFAINTERFERONA 2B"),
        ("BETAINTERFERONA 1A", "BETAINTERFERONA 1B"),
        ("SULFADIAZINA", "SULFADIAZINA DE PRATA"),
    ]
    for a, b in indistinguiveis:
        assert mn.base_lista(mn.norm(a)) == mn.base_lista(mn.norm(b)), (
            f"{a!r} e {b!r} deixaram de colidir — a régua mudou?")


def test_discriminadores_curtos_separa_ruido_de_distincao():
    """A função que MEDE a exposição: o que sobra depois de tirar
    preposição, unidade, dose e sal é o que de fato distingue produto."""
    # Ruído: preposição e dose não são discriminador.
    assert mn.discriminadores_curtos("ACETATO DE ABIRATERONA") == frozenset()
    assert mn.discriminadores_curtos("CLOBAZAM 20 MG") == frozenset()
    # Distinção real. Repare que "FATOR" (5 letras) TAMBÉM cai no corte —
    # a base de "FATOR VIII DE COAGULACAO" é só ["COAGULACAO"]. Não é só o
    # numeral que some: o substantivo que nomeia a família some junto.
    assert mn.base_lista(mn.norm("FATOR VIII DE COAGULACAO")) == ["COAGULACAO"]
    assert mn.discriminadores_curtos("FATOR VIII DE COAGULACAO") == \
        frozenset({"FATOR", "VIII"})
    assert mn.discriminadores_curtos("ALFA-AGALSIDASE") == frozenset({"ALFA"})
    assert mn.discriminadores_curtos("ALFAINTERFERONA 2B") == frozenset({"2B"})
    # É por ISSO que os pares do teste acima são perigosos: mesma base,
    # discriminadores diferentes.
    a = mn.discriminadores_curtos("FATOR IX DE COAGULACAO")
    b = mn.discriminadores_curtos("FATOR VIII DE COAGULACAO")
    assert a != b and mn.base_lista(mn.norm("FATOR IX DE COAGULACAO")) == \
        mn.base_lista(mn.norm("FATOR VIII DE COAGULACAO"))


def test_colestiramina_sozinha_nao_e_sal():
    """COLESTIRAMINA é a resina (sal) de "DICLOFENACO DE COLESTIRAMINA", mas
    também é hipolipemiante sozinha. A lista fechada `MOLECULAS_SAL` só
    preserva o nome quando ele aparece SOZINHO."""
    assert mn.base_lista(mn.norm("COLESTIRAMINA")) == ["COLESTIRAMINA"]
    assert mn.base_lista(mn.norm("DICLOFENACO DE COLESTIRAMINA")) == ["DICLOFENACO"]
    assert mn.base_lista(mn.norm("DICLOFENACO DE COLESTIRAMINA, PO")) == ["DICLOFENACO"]
    # Outro sal sozinho continua sendo sal (não vira molécula).
    assert mn.base_lista(mn.norm("MEGLUMINA")) == []
