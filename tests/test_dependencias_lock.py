"""requirements-lock.txt — as versões exatas que se instalam (Fase 4, Parte A — 07/12/2026).

O atualizador automático (scripts/atualizar_codigo.py) e o web/install.bat
passaram a instalar pelo lock, nunca pelas faixas do requirements.txt.

O lock de 11/08/2026 tinha vindo de OUTRO ambiente (Linux, `pip freeze |
findstr`): listava python-jose e passlib (trocados por PyJWT e bcrypt em
30/10/2026), bcrypt 3.2 (o requirements pede >=4), starlette 1.6 e uvicorn 0.52
(aqui rodam 0.50 e 0.40). Instalar por ele trocaria versões que nunca rodaram
nesta máquina. Agora ele sai de scripts/gerar_lock.py: o fecho das dependências
INSTALADAS onde a suíte passou (transitivas e extras incluídos).
"""
import importlib.util
import re
from importlib import metadata
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("gerar_lock", RAIZ / "scripts" / "gerar_lock.py")
gl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gl)


def _pins():
    pins = {}
    for linha in (RAIZ / "requirements-lock.txt").read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*==[^=\s;]+", linha), linha
        nome, versao = linha.split("==")
        assert canonicalize_name(nome) not in pins, f"repetido no lock: {nome}"
        pins[canonicalize_name(nome)] = versao
    return pins


def test_lock_so_tem_versao_exata_sem_repeticao():
    assert len(_pins()) >= 30  # o fecho, não só os pacotes de topo


def test_lock_atende_o_que_os_requirements_pedem():
    pins = _pins()
    for arq in ("web/backend/requirements.txt", "requirements-dev.txt"):
        for req in gl.ler_requisitos(RAIZ / arq):
            nome = canonicalize_name(req.name)
            assert nome in pins, f"{req.name} ({arq}) fora do lock"
            assert req.specifier.contains(pins[nome], prereleases=True), (arq, str(req), pins[nome])


def test_fecho_leva_as_transitivas_com_a_versao_instalada():
    achados = gl.fecho([Requirement("pytest")])
    assert {"pytest", "pluggy", "iniconfig", "packaging"} <= set(achados)
    assert achados["pluggy"] == ("pluggy", metadata.version("pluggy"))


def test_fecho_respeita_os_extras():
    pytest.importorskip("uvicorn")
    sem = gl.fecho([Requirement("uvicorn")])
    com = gl.fecho([Requirement("uvicorn[standard]")])
    assert {"uvicorn", "h11", "click"} <= set(sem) and "websockets" not in sem
    assert {"websockets", "watchfiles", "httptools"} <= set(com)


def test_fecho_recusa_ambiente_que_nao_bate():
    with pytest.raises(gl.ErroLock):
        gl.fecho([Requirement("pacote-que-nao-existe-oncoprod")])
    with pytest.raises(gl.ErroLock):
        gl.fecho([Requirement("pytest<1")])


def test_install_bat_instala_pelo_lock():
    linhas = [l.strip() for l in (RAIZ / "web" / "install.bat").read_text(encoding="utf-8").splitlines()
              if "pip install" in l and not l.strip().upper().startswith(("REM", "ECHO"))]
    assert linhas and all(l.endswith(r"-r ..\requirements-lock.txt") for l in linhas), linhas
