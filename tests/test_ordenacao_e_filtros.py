"""Ordenação por data e filtros "um clique atrasado" — 30/10/2026.

1) Ordenação: colunas PUBLICADO/PUBLICACAO/ENCERRA/ULTIMA_COMPRA/DETECTADO_EM
   chegavam à DataTable como texto "29/10/2026"; a ordenação de texto passava
   por parseBRL e virava o número 29 — ordenava pelo DIA. Agora a DataTable
   reconhece data pelo conteúdo, põe vazio no fim, o 1º clique numa coluna de
   data é "mais novo primeiro", e as tabelas com publicação abrem assim (regra
   do Luiz), menos os Cruzamentos (concorrentes no topo).
2) Cartões da aba PNCP (Contratos): setF(...) seguido de setTimeout(carregar)
   — o carregar era o do render anterior e buscava com o filtro velho.
   Clicar "Novo ficou conosco" depois de "Perdemos o novo" trazia os perdidos.
   Mesmo defeito: chips Documentos/Casamento e o clique em órgão das Novidades.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"


def _ler(rel):
    return (SRC / rel).read_text(encoding="utf-8")


def test_nenhum_filtro_busca_com_estado_velho():
    """setState(...) seguido de setTimeout(carregar…) no mesmo handler é
    sempre um clique atrasado. Filtro é estado; a busca é efeito dele."""
    ruins = []
    for p in SRC.rglob("*.jsx"):
        for n, linha in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if linha.strip().startswith(("//", "{/*", "*")):
                continue
            if re.search(r"set[A-Z]\w*\(.*\).*setTimeout\(\s*carregar", linha):
                ruins.append(f"{p.name}:{n}: {linha.strip()[:100]}")
    assert not ruins, "\n".join(ruins)


def test_cartoes_do_pncp_buscam_por_efeito():
    js = _ler("components/PncpTab.jsx")
    assert re.search(r"useEffect\(\(\) => \{ carregar\(\) \}, \[filtros\.status, filtros\.tipo, filtros\.faixa", js)


def test_novidades_passa_o_orgao_clicado():
    js = _ler("components/PncpNovidades.jsx")
    assert "carregar(o.cnpj_orgao)" in js


@pytest.mark.parametrize("arquivo,coluna", [
    ("components/ProspeccaoTab.jsx", "PUBLICADO"),
    ("components/OportunidadesTab.jsx", "PUBLICADO"),
    ("components/BuscaPorOrgao.jsx", "PUBLICADO"),
    ("components/PncpNovidades.jsx", "PUBLICACAO"),
])
def test_tabelas_com_publicacao_abrem_do_mais_novo(arquivo, coluna):
    assert f"ordemInicial={{{{ col: '{coluna}', dir: 'desc' }}}}" in _ler(arquivo)


def test_cruzamentos_mantem_concorrentes_no_topo():
    """Decisão do Luiz (30/10/2026): a aba PNCP NÃO abre por data."""
    assert "ordemInicial" not in _ler("components/PncpTab.jsx")


def test_datatable_reconhece_data_pelo_conteudo_e_clica_mais_novo_primeiro():
    js = _ler("components/DataTable.jsx")
    assert "chaveData(" in js and "ehData" in js
    assert "dir: ehData[col] ? 'desc' : 'asc'" in js
    assert "filtered.indexOf(" not in js, "indexOf dentro do sort = O(n²), trava com 5.000 linhas"


@pytest.mark.skipif(shutil.which("node") is None, reason="node não instalado")
def test_chave_de_data_ordena_por_data_e_nao_pelo_dia(tmp_path):
    fmt = tmp_path / "format.mjs"
    fmt.write_text(_ler("utils/format.js"), encoding="utf-8")
    script = f"""
import {{ chaveData as d, chavePrazo as p }} from {str(fmt.as_uri())!r}
const casos = [
  d('29/10/2026') > d('30/09/2026'),
  d('01/11/2026') > d('29/10/2026'),
  d('2026-10-29') === d('29/10/2026'),
  d('2026-10-29 14:05') > d('2026-10-29 09:00'),
  d('—') === null && d('ACETATO') === null && d('29') === null,
  p('HOJE') === 0 && p('12 dia(s)') === 12 && p('encerrado') === -1 && p('X') === null,
]
if (casos.some(c => !c)) {{ console.error(JSON.stringify(casos)); process.exit(1) }}
"""
    r = subprocess.run(["node", "--input-type=module", "-e", script],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
