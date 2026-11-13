"""Itens reais do print de 28/10/2026 (fixture gerada do PCA bruto do PNCP).

O print mostrava material no plano como se fosse medicamento e remédio sem o
nome do produto. Estes são os casos de aceite do Ponto 7.
"""
import json
from pathlib import Path

import pytest

from services.dados_publicos import classificacao

FIXTURE = Path(__file__).parent / "fixtures" / "pca_itens_print.json"


def _casos():
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [(c["termo"], c["item"], c["grupo_esperado"]) for c in d["itens"]]


#: Moléculas do whitelist que o fixture cita no texto (o catálogo real as
#: conhece; aqui o teste não abre o banco).
CONHECIDOS = {"CLOTRIMAZOL", "CODEINA", "AVIBACTAM", "CLAVULANATO", "EPINEFRINA"}


@pytest.mark.parametrize("nome,item,esperado", _casos())
def test_item_do_print_no_grupo_certo(nome, item, esperado):
    r = classificacao.classificar_item(
        descricao=item.get("descricao") or "",
        categoria=item.get("categoriaItemPcaNome") or "",
        classificacao_cod=str(item.get("classificacaoSuperiorCodigo") or "").strip(),
        classificacao_nome=item.get("classificacaoSuperiorNome") or "",
        codigo_item=str(item.get("codigoItem") or "").strip(),
        pdm_codigo=str(item.get("pdmCodigo") or "").strip(),
        conhecidos=CONHECIDOS,
    )
    assert r["grupo"] == esperado, f"{nome}: {r}"
