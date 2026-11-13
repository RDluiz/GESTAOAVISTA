"""Teste-guarda da ficha para o laboratório (06/10/2026).

O PONTO DESTE ARQUIVO
---------------------
A ficha existe para entregar os fatos de um edital SEM entregar a origem. Se
um dia ela vazar "PNCP", o número de controle ou o link, a funcionalidade
perde a razão de existir — e o vazamento seria silencioso, ninguém olha ficha
por ficha. Então o teste olha.

Roda a função REAL (`web/frontend/src/utils/fichaLab.js`) via Node, não uma
reimplementação em Python: régua única, como em `molecula_norm`.

Cobre dois conjuntos:
  1. linhas adversariais fixas — o órgão escreveu a origem DENTRO do texto
     livre (acontece: número de controle repetido na descrição, URL no objeto);
  2. até 50 linhas reais de `pncp_prospeccao`, quando o banco está presente.
"""
import json
import os
import shutil
import sqlite3
import subprocess

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(RAIZ, "scripts", "ficha_lab_cli.mjs")
BANCO = os.path.join(RAIZ, "dados.db")

#: Marcas que NUNCA podem sair na ficha. Minúsculas — a comparação é
#: case-insensitive.
PROIBIDOS = ("pncp", "uasg", "http", "www.", "comprasnet", "compras.gov.br")

#: Linhas desenhadas para furar a limpeza: a origem está escondida dentro de
#: campos legítimos, que é como o vazamento aconteceria de verdade.
ADVERSARIAIS = [
    {
        "principio_ativo": "RITUXIMABE",
        "descricao_item": "RITUXIMABE 500MG - vide PNCP 05461142000170-1-000052/2026",
        "objeto": "Aquisicao conforme https://pncp.gov.br/app/editais/123",
        "orgao": "HOSPITAL UNIVERSITARIO - UASG 150219",
        "unidade": "UNIDADE DE COMPRAS 240001",
        "uf": "CE", "municipio": "FORTALEZA",
        "modalidade": "Pregao Eletronico",
        "quantidade": 1200, "valor_total": 480000.0,
        "data_publicacao": "2026-10-01",
        "encerramento_proposta": "2026-10-20",
        "numero_controle": "05461142000170-1-000052/2026",
        "link": "https://pncp.gov.br/app/editais/123",
    },
    {   # tudo vazio menos o essencial: não pode sair "undefined"/"None"
        "principio_ativo": "DIPIRONA MONOIDRATADA",
        "descricao_item": "", "objeto": "", "orgao": "", "unidade": "",
        "uf": "PB", "municipio": "",
        "modalidade": "", "quantidade": None, "valor_total": None,
        "data_publicacao": "", "encerramento_proposta": "",
        "numero_controle": "", "link": "",
    },
]


def _node_ok():
    return shutil.which("node") is not None and os.path.exists(CLI)


def _fichas(linhas, **opts):
    """Roda a função real no Node e devolve a lista de fichas."""
    entrada = json.dumps({"linhas": linhas, "opts": opts}, ensure_ascii=False)
    r = subprocess.run(
        ["node", CLI], input=entrada, capture_output=True, text=True,
        encoding="utf-8", cwd=RAIZ, timeout=60,
    )
    assert r.returncode == 0, f"node falhou: {r.stderr}"
    return json.loads(r.stdout)


def _linhas_reais(limite=50):
    if not os.path.exists(BANCO):
        return []
    try:
        con = sqlite3.connect(f"file:{BANCO}?mode=ro&immutable=1", uri=True)
        con.row_factory = sqlite3.Row
        cur = con.execute(
            "SELECT * FROM pncp_prospeccao "
            "WHERE COALESCE(descricao_item,'') <> '' OR COALESCE(objeto,'') <> '' "
            "LIMIT ?", (limite,)
        )
        return [dict(r) for r in cur.fetchall()]
    except Exception:
        return []
    finally:
        try:
            con.close()
        except Exception:
            pass


pytestmark = pytest.mark.skipif(not _node_ok(), reason="node ou scripts/ficha_lab_cli.mjs ausente")


def _conferir_sem_origem(fichas, linhas):
    for ficha, linha in zip(fichas, linhas):
        baixa = ficha.lower()
        for marca in PROIBIDOS:
            assert marca not in baixa, f"ficha vazou {marca!r}:\n{ficha}"
        for campo in ("numero_controle", "link"):
            agulha = str(linha.get(campo) or "").strip()
            if len(agulha) >= 4:
                assert agulha not in ficha, f"ficha vazou {campo}:\n{ficha}"
        for lixo in ("undefined", "null", "NaN", "None"):
            assert lixo not in ficha, f"ficha com {lixo!r}:\n{ficha}"
        # Nenhuma linha pode sair com rótulo e valor vazio.
        for l in ficha.splitlines():
            assert l.strip(), f"linha em branco na ficha:\n{ficha}"
            assert not l.rstrip().endswith(":"), f"rotulo sem valor:\n{ficha}"


def test_ficha_nao_vaza_origem_em_linhas_adversariais():
    _conferir_sem_origem(_fichas(ADVERSARIAIS), ADVERSARIAIS)


def test_ficha_nao_vaza_origem_em_linhas_reais():
    linhas = _linhas_reais()
    if not linhas:
        pytest.skip("dados.db indisponivel nesta maquina")
    for opts in ({}, {"nomearOrgao": False}, {"incluirValor": True}):
        _conferir_sem_origem(_fichas(linhas, **opts), linhas)


def test_sem_nomear_orgao_o_nome_do_orgao_some():
    linha = dict(ADVERSARIAIS[0])
    ficha = _fichas([linha], nomearOrgao=False)[0]
    assert "HOSPITAL" not in ficha.upper()
    assert "UNIDADE DE COMPRAS" not in ficha.upper()
    assert "REGIÃO: FORTALEZA/CE" in ficha


def test_valor_so_aparece_quando_pedido():
    linha = ADVERSARIAIS[0]
    assert "R$" not in _fichas([linha])[0]
    assert "R$" in _fichas([linha], incluirValor=True)[0]


def test_quantidade_pode_ser_desligada():
    linha = ADVERSARIAIS[0]
    assert "QUANTIDADE" in _fichas([linha])[0]
    assert "QUANTIDADE" not in _fichas([linha], incluirQuantidade=False)[0]


@pytest.mark.parametrize("hoje,esperado", [
    ("2026-10-20", "encerra HOJE"),
    ("2026-10-19", "(1 dia)"),
    ("2026-10-10", "(10 dias)"),
    ("2026-10-25", "PRAZO ENCERRADO EM"),
])
def test_prazo_fala_a_verdade_sobre_a_data(hoje, esperado):
    ficha = _fichas([ADVERSARIAIS[0]], hoje=hoje)[0]
    assert esperado in ficha


def test_linha_vazia_nao_gera_ficha_suja():
    ficha = _fichas([ADVERSARIAIS[1]])[0]
    assert ficha.splitlines()[0].startswith("PRINCÍPIO ATIVO: DIPIRONA")
    assert "COMPRADOR" not in ficha   # orgao vazio -> linha some
    assert "MODALIDADE" not in ficha
