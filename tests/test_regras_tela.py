"""Como a regra do painel acha o órgão do edital (11/11/2026).

Roda a função real da tela (`web/frontend/src/utils/regras.js`) via Node.
O apelido da regra ("SES AL") não é o nome que o PNCP publica: casa por CNPJ
ou por termos + UF. Sem UF, termo não casa (pegaria o país inteiro).
"""
import json
import os
import shutil
import subprocess

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(RAIZ, "scripts", "regras_cli.mjs")
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="sem node")

REGRAS = [
    dict(id=1, orgao="SES AL", uf="AL", tipo="INADIMPLENTE", texto="Órgão inadimplente",
         cnpjs="12200259000165, 11659171000143", termos="SECRETARIA ESTADO SAUDE; FUNDO ESTADUAL SAUDE"),
    dict(id=2, orgao="SMS FORTALEZA", uf="CE", tipo="SO_EXCLUSIVOS", texto="Só exclusivos",
         cnpjs="", termos="SAUDE FORTALEZA"),
    dict(id=3, orgao="SES AL (extra)", uf="AL", tipo="NAO_COTAR", texto="", cnpjs="12200259000165", termos=""),
    dict(id=4, orgao="SEM NADA", uf="PB", tipo="ATENCAO", texto="x", cnpjs="", termos=""),
    dict(id=5, orgao="TERMO SEM UF", uf="", tipo="ATENCAO", texto="x", cnpjs="", termos="SAUDE"),
    dict(id=6, orgao="DESATIVADA", uf="AL", tipo="NAO_COTAR", texto="x", cnpjs="99999999000199", termos="", ativo=0),
]


def rodar(orgaos):
    r = subprocess.run(["node", CLI], input=json.dumps({"regras": REGRAS, "orgaos": orgaos}),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_casa_por_cnpj_com_ou_sem_mascara_e_mostra_a_mais_grave_primeiro():
    o = rodar([dict(cnpj="12.200.259/0001-65", orgao="QUALQUER NOME", uf="SP")])["orgaos"][0]
    assert o["ids"] == [3, 1]
    assert o["texto"] == "NÃO COTAR | INADIMPLENTE — Órgão inadimplente"


def test_casa_por_termos_na_mesma_uf_ignorando_acento_e_usando_a_unidade():
    saida = rodar([
        dict(orgao="Secretaria de Estado da Saúde", uf="AL"),
        dict(orgao="MUNICIPIO DE FORTALEZA", unidade="Secretaria Municipal da Saúde", uf="CE"),
        dict(orgao="SECRETARIA DE ESTADO DA SAUDE", uf="GO"),          # outra UF: não casa
        dict(orgao="MUNICIPIO DE FORTALEZA", uf="CE"),                  # sem "saúde": não casa
    ])["orgaos"]
    assert [o["ids"] for o in saida] == [[1], [2], [], []]


def test_termo_sem_uf_regra_vazia_e_regra_desativada_nao_avisam():
    saida = rodar([dict(orgao="FUNDO MUNICIPAL DE SAUDE", uf="PB"),
                   dict(cnpj="99999999000199", orgao="X", uf="AL")])
    assert [o["ids"] for o in saida["orgaos"]] == [[], []]
    # o painel usa isto para marcar a regra que não consegue avisar
    assert saida["avisa"] == [True, True, True, False, False, True]
