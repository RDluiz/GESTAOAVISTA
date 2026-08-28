"""
Coerência do hash de deduplicação entre importação e recálculo.

Este arquivo existe por causa do bug mais caro já encontrado no sistema
(04/08/2026), e cada teste aqui protege um elo da cadeia que o produziu.

A cadeia era:

  1. `recalcular_hashes_vendas()` tinha o SELECT escrito à mão e cobria 7 dos
     9 campos de CAMPOS_HASH_VENDA — faltavam `valor_total` e `uf`;
  2. `hash_venda` substitui coluna ausente por string vazia, então o recálculo
     gravava hashes calculados com esses dois campos vazios;
  3. o método roda automaticamente na subida da API, uma vez, marcado em
     app_meta — então bastou um boot para os 65 mil hashes gravados deixarem
     de corresponder ao que a importação calcula;
  4. o `INSERT OR IGNORE` parou de ignorar;
  5. os relatórios são CUMULATIVOS (cada `ADM VENDAS LT <mês>` traz o
     histórico desde 2024), então a importação seguinte reinseriu a base
     inteira.

Nada disso deu erro. O único sintoma era o total de vendas crescendo.
"""
import sqlite3

import pandas as pd
import pytest


VENDA = {
    "DATA_EMISSAO": "2026-07-13",
    "PRODUTO": "ENTRESTO 100MG C  60 COMP",
    "LABORATORIO": "NOVARTIS",
    "CLIENTE": "SECREXECDE ESTADO DE SAUDE PUB  SES",
    "QUANTIDADE": 6.0,
    "VALOR_TOTAL": 1371.6,
    "UF": "PA",
    "NUMERO_NF": "839574",
    "SERIE_NF": "12",
}


# --------------------------------------------------------------------------
# O elo 1: a query do recálculo tem que cobrir TODOS os campos do hash
# --------------------------------------------------------------------------

def test_recalculo_cobre_todos_os_campos_do_hash(utils):
    """A query é derivada de CAMPOS_HASH_VENDA, não escrita à mão.

    Este teste falha se alguém reintroduzir a lista manual e ela ficar
    incompleta — que é exatamente como o bug nasceu.
    """
    import database
    import inspect
    fonte = inspect.getsource(database.DatabaseManager.recalcular_hashes_vendas)
    assert "CAMPOS_HASH_VENDA" in fonte, (
        "A query do recálculo deve ser derivada de CAMPOS_HASH_VENDA. "
        "Lista escrita à mão fica desatualizada e quebra a deduplicação em silêncio.")


def test_hash_muda_se_valor_ou_uf_faltarem(utils):
    """Demonstra POR QUE o campo faltante no SELECT era fatal.

    Não é comportamento a corrigir — é a prova de que omitir qualquer campo do
    hash produz um valor que a importação nunca reproduz.
    """
    completo = pd.DataFrame([VENDA])
    for faltando in ("VALOR_TOTAL", "UF"):
        parcial = pd.DataFrame([{k: v for k, v in VENDA.items() if k != faltando}])
        assert utils.hash_venda(completo).iloc[0] != utils.hash_venda(parcial).iloc[0], faltando


# --------------------------------------------------------------------------
# O elo 3: o marcador guarda VERSÃO, não um "1" genérico
# --------------------------------------------------------------------------

def test_marcador_guarda_versao_da_formula(utils, db_vazio):
    """Mudar a fórmula do hash tem que reagendar o recálculo automaticamente.

    Antes o marcador era `"1"`: uma vez gravado, nenhuma mudança de fórmula
    fazia o recálculo rodar de novo — os hashes ficavam obsoletos para sempre
    e a importação seguinte duplicava tudo.
    """
    db_vazio.set_meta(db_vazio.META_HASH_RECALC, str(utils.VERSAO_HASH_VENDA))
    assert db_vazio.recalcular_hashes_vendas().get("pulado") is True

    # Simula fórmula nova: versão gravada é antiga -> recálculo NÃO pula
    db_vazio.set_meta(db_vazio.META_HASH_RECALC, "1")
    assert db_vazio.recalcular_hashes_vendas().get("pulado") is not True


def test_versao_do_hash_e_inteiro_crescente(utils):
    assert isinstance(utils.VERSAO_HASH_VENDA, int) and utils.VERSAO_HASH_VENDA >= 2


# --------------------------------------------------------------------------
# Paridade ponta a ponta: importação vs recálculo lendo do banco
# --------------------------------------------------------------------------

def test_hash_do_banco_bate_com_o_da_importacao(utils, db_vazio):
    """O teste que fecha a cadeia inteira.

    Grava uma venda com o hash da importação, roda o recálculo (que lê do
    banco) e confere que o hash não mudou. Se mudar, a deduplicação está cega
    contra a própria base — e a próxima importação a duplica.
    """
    df = pd.DataFrame([VENDA])
    hash_importacao = utils.hash_venda(df).iloc[0]

    conn = sqlite3.connect(db_vazio.db_path)
    conn.execute(
        "INSERT INTO vendas (data_emissao, produto, laboratorio, cliente, quantidade,"
        " valor_total, uf, numero_nf, serie_nf, hash_registro)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (VENDA["DATA_EMISSAO"], VENDA["PRODUTO"], VENDA["LABORATORIO"], VENDA["CLIENTE"],
         VENDA["QUANTIDADE"], VENDA["VALOR_TOTAL"], VENDA["UF"], VENDA["NUMERO_NF"],
         VENDA["SERIE_NF"], hash_importacao))
    conn.commit()
    conn.close()

    db_vazio.recalcular_hashes_vendas(forcar=True)

    conn = sqlite3.connect(db_vazio.db_path)
    hash_no_banco = conn.execute("SELECT hash_registro FROM vendas").fetchone()[0]
    conn.close()

    assert hash_no_banco == hash_importacao, (
        "O recálculo mudou o hash de uma venda que a importação acabou de gravar. "
        "Com isso o INSERT OR IGNORE deixa de ignorar e a base duplica.")


# --------------------------------------------------------------------------
# Canonização do produto (aprovada em 04/08/2026)
# --------------------------------------------------------------------------

@pytest.mark.parametrize("grafia_adm, grafia_mobilelink", [
    ("ENTRESTO 100MG C  60 COMP",        "ENTRESTO 100MG C/ 60 COMP"),
    ("VEGZELMA 25MG ML SOL DIF FA 16ML", "VEGZELMA 25MG/ML SOL DIF FA 16ML"),
    ("IMPLANON NXT IMPLANTE C  1 APLIC", "IMPLANON NXT IMPLANTE C/ 1 APLIC"),
    ("AGATHA 100 MG C 21 CAP DURA",      "AGATHA 100 MG C/21 CAP DURA"),
    ("ZEJULA 100MG C  56 CAPS",          "ZEJULA 100MG C/56 CAPS"),
    ("REVOLADE 50 MG C  14 COMPR. REV.", "REVOLADE 50 MG C/ 14 COMPR. REV."),
    ("TEGRETOL 200MG C 60 COMP LP (C1)", "TEGRETOL 200MG C 60 COMP LP C1"),
])
def test_mesma_venda_em_fontes_diferentes_tem_hash_igual(utils, grafia_adm, grafia_mobilelink):
    """Pares reais colhidos das duas planilhas, mesma NF, mesma quantidade e valor.

    Nas 570 linhas que as duas fontes reportam em comum, produto era o único
    campo divergente — 340 delas geravam hash diferente e duplicavam.
    """
    adm = pd.DataFrame([{**VENDA, "PRODUTO": grafia_adm}])
    mob = pd.DataFrame([{**VENDA, "PRODUTO": grafia_mobilelink}])
    assert utils.hash_venda(adm).iloc[0] == utils.hash_venda(mob).iloc[0]


@pytest.mark.parametrize("a, b", [
    ("ENTRESTO 100MG C 60 COMP",  "ENTRESTO 50MG C 60 COMP"),    # dosagem
    ("ZEJULA 100MG C 56 CAPS",    "ZEJULA 100MG C 16 CAPS"),     # quantidade na caixa
    ("KEYTRUDA 100MG 4ML",        "OPDIVO 100MG 4ML"),           # produto diferente
])
def test_produtos_realmente_diferentes_continuam_diferentes(utils, a, b):
    """A canonização mexe só em pontuação. Dosagem e apresentação continuam
    separando produtos — senão a correção da duplicação criaria uma fusão
    indevida, que é um erro pior.
    """
    assert (utils.hash_venda(pd.DataFrame([{**VENDA, "PRODUTO": a}])).iloc[0]
            != utils.hash_venda(pd.DataFrame([{**VENDA, "PRODUTO": b}])).iloc[0])


def test_canonizacao_nao_altera_o_nome_gravado(utils):
    """A canonização é só para o hash.

    O nome do produto continua sendo gravado como vem da planilha — foi a
    opção escolhida para não mudar o texto exibido nas telas.
    """
    assert utils.canonizar_produto_para_hash("ENTRESTO 100MG C/ 60 COMP") == "ENTRESTO 100MG C 60 COMP"
    # a função é pura: não recebe nem devolve DataFrame, não toca em nada gravado
    df = pd.DataFrame([VENDA])
    antes = df["PRODUTO"].iloc[0]
    utils.hash_venda(df)
    assert df["PRODUTO"].iloc[0] == antes
