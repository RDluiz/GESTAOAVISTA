"""No navegador, data também tem fuso — e o JS erra para o lado que esconde dado.

Duas armadilhas, as duas medidas em 11/09/2026 no sistema do Luiz:

1. `new Date().toISOString().slice(0,10)` devolve a data em **UTC**. No Brasil
   (UTC-3), das 21h à meia-noite isso é AMANHÃ. A Auditoria e a importação do
   Outlook usavam isso para calcular o limite da janela de busca: a janela
   encolhia um dia e o e-mail mais antigo ficava de fora sem nenhum aviso.

2. `new Date('2026-09-01')` é parseado como **meia-noite UTC** = 31/08 21h no
   Brasil. `getDate()` devolve 31. O filtro do Relatório por ano/mês/dia usava
   isso: filtrar por dia 01 não casava NUNCA, e as 202 linhas do dia 1 caíam no
   mês anterior. O jeito certo é `new Date('2026-09-01T00:00:00')` — que é o que
   `toDate()` em utils/format.js já fazia.

Mesma família do DATE('now') que o SQLite resolvia em UTC (ver
tests/test_pncp_fuso.py). Corrigido lá, sobrevivia aqui.
"""
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"

# toISOString virando string de DATA (slice(0,10) ou split('T')[0]).
# `slice(11,19)` (só a hora, para log) e nome de arquivo de download são isentos.
ISO_UTC = re.compile(r"toISOString\(\)\s*\.\s*(?:slice\(\s*0\s*,\s*10\s*\)|split\(\s*['\"]T['\"]\s*\)\s*\[\s*0\s*\])")

# new Date(`${a}-${b}-${c}`) ou new Date('2026-09-01') sem âncora T00:00:00
DATA_NUA = re.compile(
    r"new\s+Date\(\s*[`'\"][^`'\"]*\$?\{?[^`'\"]*\}?-[^`'\"]*-[^`'\"]*[`'\"]\s*\)")


def _arquivos():
    return sorted(list(SRC.rglob("*.jsx")) + list(SRC.rglob("*.js")))


def _linhas_uteis(arquivo):
    """Descarta comentário — o texto que EXPLICA a armadilha não é a armadilha."""
    for n, linha in enumerate(arquivo.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
        nu = linha.strip()
        if nu.startswith(("//", "*", "/*")):
            continue
        yield n, linha


@pytest.mark.parametrize("arquivo", _arquivos(), ids=lambda p: p.name)
def test_data_de_filtro_nao_sai_em_utc(arquivo):
    ruins = [f"{n}: {l.strip()}" for n, l in _linhas_uteis(arquivo)
             if ISO_UTC.search(l) and "download" not in l and ".csv" not in l and ".xlsx" not in l]
    assert not ruins, (
        f"{arquivo.name}: toISOString() devolve data em UTC — depois das 21h no Brasil "
        f"é AMANHÃ. Para data de filtro use isoLocal()/hojeISO() de utils/format.js.\n  "
        + "\n  ".join(ruins))


@pytest.mark.parametrize("arquivo", _arquivos(), ids=lambda p: p.name)
def test_string_de_data_e_ancorada_na_meia_noite_local(arquivo):
    ruins = []
    for n, l in _linhas_uteis(arquivo):
        for achado in DATA_NUA.findall(l):
            if "T00:00:00" in achado:
                continue
            ruins.append(f"{n}: {achado}")
    assert not ruins, (
        f"{arquivo.name}: new Date('YYYY-MM-DD') é parseado como meia-noite UTC e "
        f"getDate() devolve o dia ANTERIOR no Brasil. Use toDate() de utils/format.js.\n  "
        + "\n  ".join(ruins))


def test_o_proprio_guarda_pega_o_erro():
    """Sem isto, um regex quebrado passaria despercebido para sempre."""
    assert ISO_UTC.search("return d.toISOString().slice(0, 10)")
    assert ISO_UTC.search("const hoje = new Date().toISOString().split('T')[0]")
    assert not ISO_UTC.search("h: new Date().toISOString().slice(11, 19),")

    assert DATA_NUA.search("d = new Date(`${yyyy}-${mm}-${dd}`)")
    assert DATA_NUA.search("const d = new Date('2026-09-01')")
    achado = DATA_NUA.findall("return new Date(`${d}T00:00:00`)")
    assert all("T00:00:00" in a for a in achado), achado
    assert not DATA_NUA.search("const d = new Date()")
