"""Guardas do Pacote 1 da varredura de 30/10/2026 (bugs B1, B2, B3, B5 e a
definição duplicada em services/backend.py).

B1 — no erro 422 o FastAPI devolve `detail` como LISTA de objetos
     {type, loc, msg, input}; ~40 telas faziam setErro(detail) e o React
     derrubava a tela inteira (React error #31, 4x entre 28 e 30/10).
     O interceptor do api/client.js passa todo `detail` por textoDoDetail().
B2 — ContratosPage chamava refreshImportDate(), que o hook não devolvia.
B3 — tickets automáticos de erro saíam sem rota/versão/usuário/ações porque
     não passavam por montarTicket().
B5 — tests/test_matcher_25.py fazia os.environ.setdefault("ONCOPROD_DB",
     ":memory:") no import: vazava para o processo de teste inteiro e criava
     um ARQUIVO chamado ":memory:" na pasta do sistema (nome inválido no
     Windows).
"""
import ast
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SRC = RAIZ / "web" / "frontend" / "src"


def _ler(p: Path) -> str:
    return p.read_text(encoding="utf-8")


# ── B1 ──────────────────────────────────────────────────────────────────────
def test_interceptor_normaliza_detail():
    js = _ler(SRC / "api" / "client.js")
    assert "from '../utils/mensagemErro'" in js
    assert "corpo.detail = textoDoDetail(corpo.detail)" in js


@pytest.mark.skipif(shutil.which("node") is None, reason="node não instalado")
def test_texto_do_detail_nunca_devolve_objeto():
    script = (
        "import {textoDoDetail} from './utils/mensagemErro.js';"
        "const casos=[[{type:'x',loc:['query','dias'],msg:'Input should be a valid integer',input:'a'}],"
        "{msg:'m'},'texto',null,[], 42];"
        "for (const c of casos){const t=textoDoDetail(c); if(typeof t!=='string') throw new Error(JSON.stringify(c));}"
        "console.log(textoDoDetail(casos[0]));"
    )
    r = subprocess.run(["node", "--input-type=module", "-e", script], cwd=SRC,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert '"dias"' in r.stdout and "valid integer" in r.stdout


def test_fetch_direto_tambem_normaliza():
    """Chamadas com fetch() não passam pelo interceptor do axios."""
    for arq in SRC.rglob("*.jsx"):
        for linha in _ler(arq).splitlines():
            if re.search(r"msg\s*=\s*j\??\.detail\b", linha):
                pytest.fail(f"{arq.name}: use textoDoDetail(j.detail) — {linha.strip()}")


# ── B2 ──────────────────────────────────────────────────────────────────────
def test_use_import_date_devolve_refresh():
    js = _ler(SRC / "hooks" / "useImportDate.js")
    assert "return { data, refresh }" in js


# ── B3 ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("arquivo", ["utils/errorReporter.js", "components/ErrorBoundary.jsx"])
def test_ticket_automatico_passa_por_montar_ticket(arquivo):
    js = _ler(SRC / arquivo)
    cruas = re.findall(r"enviarTicket\(\s*\{", js)
    assert not cruas, f"{arquivo}: enviarTicket({{...}}) sem montarTicket() perde rota/versão/ações"


# ── B5 ──────────────────────────────────────────────────────────────────────
def test_nenhum_teste_vaza_banco_em_memoria_no_import():
    padrao = re.compile(r"^os\.environ(\.setdefault\(|\[)\s*[\"']ONCOPROD_DB", re.M)
    culpados = [p.name for p in (RAIZ / "tests").glob("test_*.py")
                if p.name != Path(__file__).name and padrao.search(_ler(p))]
    assert not culpados, f"ONCOPROD_DB alterado no import (vaza para todos os testes): {culpados}"


# ── Definição duplicada ─────────────────────────────────────────────────────
def test_backend_sem_metodo_definido_duas_vezes():
    arvore = ast.parse(_ler(RAIZ / "services" / "backend.py"))
    for cls in [n for n in arvore.body if isinstance(n, ast.ClassDef)]:
        nomes = [n.name for n in cls.body if isinstance(n, ast.FunctionDef)]
        dup = sorted({n for n in nomes if nomes.count(n) > 1})
        assert not dup, f"{cls.name}: métodos definidos duas vezes (o último apaga o primeiro): {dup}"


def test_rota_observacao_nao_desempacota_dict():
    py = _ler(RAIZ / "web" / "backend" / "app" / "routers" / "titulos.py")
    assert "ok, msg = backend.salvar_observacao_titulo" not in py
