"""O separador do CSV é ';' — então ';' PRECISA ser escapado.

Bug relatado pelo Luiz em 11/09/2026: ao exportar as reservas, um item cujo
princípio ativo tem mais de uma molécula — "BUDESONIDA;FUMARATO DE FORMOTEROL
DI-HIDRATADO" — saía sem aspas. O Excel quebrava o campo em duas colunas e
TODAS as colunas seguintes daquela linha andavam para a direita. Nas palavras
dele: "bagunça todo relatório".

Medido no banco: 676 linhas do Relatório (PRINC. ATIVO) e 3.626 de Contratos
(principio_ativo 2.045, validade_exigida 1.692, processo 4).

A causa de fundo foi o escape COPIADO em quatro arquivos: dois listavam o ';'
e dois não. Agora existe um só — `escaparCSV`/`linhaCSV` em utils/format.js — e
este teste impede que alguém escreva outro por cima.
"""
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"
FORMAT_JS = SRC / "utils" / "format.js"

# Um escape de CSV caseiro: testa um conjunto de caracteres e dobra aspas.
ESCAPE_LOCAL = re.compile(r"/\[([^\]]*)\]/\s*\.test\([^)]*\)\s*\?\s*`\"")


def _arquivos():
    return sorted(list(SRC.rglob("*.jsx")) + list(SRC.rglob("*.js")))


def test_existe_um_unico_escape_e_ele_protege_o_ponto_e_virgula():
    texto = FORMAT_JS.read_text(encoding="utf-8")
    m = re.search(r"export function escaparCSV[\s\S]{0,400}?/\[([^\]]*)\]/", texto)
    assert m, "escaparCSV sumiu de utils/format.js"
    classe = m.group(1)
    for ch, nome in ((";", "ponto e vírgula"), ('"', "aspas"), (r"\n", "quebra de linha"), (r"\r", "retorno de carro")):
        assert ch in classe, f"escaparCSV não protege {nome}: classe atual [{classe}]"


@pytest.mark.parametrize("arquivo", _arquivos(), ids=lambda p: p.name)
def test_ninguem_escreve_um_escape_de_csv_proprio(arquivo):
    if arquivo.name == "format.js":
        return  # a casa do escape oficial
    texto = arquivo.read_text(encoding="utf-8", errors="ignore")
    ruins = []
    for n, linha in enumerate(texto.splitlines(), 1):
        nu = linha.strip()
        if nu.startswith(("//", "*", "/*")):
            continue
        if ESCAPE_LOCAL.search(linha):
            ruins.append(f"{n}: {nu}")
    assert not ruins, (
        f"{arquivo.name}: escape de CSV escrito na mão. Use escaparCSV/linhaCSV de "
        f"utils/format.js — foi a cópia divergente que deixou o ';' sem aspas.\n  "
        + "\n  ".join(ruins))


@pytest.mark.parametrize("arquivo", _arquivos(), ids=lambda p: p.name)
def test_linha_de_csv_nao_e_montada_com_join_cru(arquivo):
    """`.join(';')` sobre valores não escapados é o mesmo bug de volta."""
    texto = arquivo.read_text(encoding="utf-8", errors="ignore")
    ruins = []
    for n, linha in enumerate(texto.splitlines(), 1):
        nu = linha.strip()
        if nu.startswith(("//", "*", "/*")) or ".join(';')" not in nu:
            continue
        # join(';') em parâmetro de consulta (uf=SP;BA) é outro assunto
        if re.search(r"\b(uf|ufs|ufsCons|params|q)\b", nu):
            continue
        if "escaparCSV" in nu or "linhaCSV" in nu:
            continue
        ruins.append(f"{n}: {nu}")
    assert not ruins, (
        f"{arquivo.name}: linha de CSV montada com join(';') sem escape. Use linhaCSV().\n  "
        + "\n  ".join(ruins))


def test_o_proprio_guarda_pega_o_erro():
    assert ESCAPE_LOCAL.search("""const esc = v => { const s = String(v ?? ''); return /[",\\n\\r]/.test(s) ? `"${s}"` : s }""")
    assert not ESCAPE_LOCAL.search("const esc = escaparCSV")
    assert not ESCAPE_LOCAL.search("const d = toDate(v)")
