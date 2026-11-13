"""Leitores × respostas REAIS gravadas por scripts/gravar_amostras_reais.py.

Cada teste é pulado enquanto a amostra não existir (o script roda no Windows,
que alcança os sites). Quando existe, prova que o leitor entende o formato
ATUAL da fonte — campo renomeado ou removido quebra aqui, não na tela.
"""
import json
from pathlib import Path

import pytest

from services.dados_publicos import br_compras as B
from services.dados_publicos import licitacoes as L
from services.dados_publicos import rs_licitacon as R

DIR = Path(__file__).parent / "fixtures" / "reais"


def _json(nome):
    p = DIR / nome
    if not p.exists():
        pytest.skip(f"amostra {nome} ainda não gravada (rode scripts/gravar_amostras_reais.py)")
    return json.loads(p.read_text(encoding="utf-8"))


def test_comprasgov_itens_tem_os_campos_que_o_leitor_usa():
    j = _json("comprasgov_itens.json")
    assert isinstance(j["resultado"], list) and "totalRegistros" in j and "totalPaginas" in j
    for x in j["resultado"]:
        for campo in ("idCompraItem", "temResultado", "codFornecedor", "nomeFornecedor", "quantidadeResultado",
                      "valorUnitarioResultado", "dataResultado", "descricaoResumida", "codigoClasse",
                      "numeroControlePNCPCompra", "nomePdm"):
            assert campo in x, campo
        it = B.item_br(x, "RN", "SESAP-RN", 2025)
        assert it["chave"].startswith("cg") and it["uf"] == "RN"


def test_comprasgov_resultados_declara_total():
    j = _json("comprasgov_resultados.json")
    assert isinstance(j["resultado"], list) and isinstance(j["totalRegistros"], int)


def test_pesquisa_preco_tem_marca_e_fornecedor():
    j = _json("pesquisa_preco_trastuzumabe.json")
    for x in j["resultado"]:
        for campo in ("niFornecedor", "nomeFornecedor", "marca", "precoUnitario", "quantidade", "estado",
                      "esfera", "dataResultado", "codigoPdm", "idCompraItem"):
            assert campo in x, campo


def test_pb_itens_tem_vencedor_e_preco():
    j = _json("pb_itens_contratacoes.json")
    lista = next(v for v in j.values() if isinstance(v, list))
    for x in lista:
        for campo in ("descricao", "quantidade", "valorUnitarioHomologado", "cpfCnpjFornecedor", "nuProcesso"):
            assert campo in x, campo
        assert L.item_pb(x, None)["fonte"] == "pb_compras"


def test_rs_licitacon_pacote_real_e_lido():
    p = DIR / "rs_licitacon_amostra.zip"
    if not p.exists():
        pytest.skip("amostra do LicitaCon ainda não gravada")
    itens = R.ler_pacote(p.read_bytes())
    assert all(i["valor_unit_homologado"] > 0 for i in itens)
