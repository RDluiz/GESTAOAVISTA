"""O sistema roda no Python do .venv da raiz (Fase 4A-3, 08/12/2026).

O Python global desta máquina é compartilhado com outros programas (selenium,
streamlit, ttkbootstrap), que exigem outras versões das mesmas bibliotecas: a
correção das vulnerabilidades (urllib3 2.8.0) quebrava a faixa do selenium. O
.venv da raiz é só do sistema:

- todo .bat roda o Python dele ("%PY%"); sem ele, para e manda rodar o
  install.bat da pasta web — nunca cai no Python compartilhado;
- o install.bat cria o .venv quando falta e instala o lock nele;
- o atualizador instala nele (tests/test_atualizar_codigo.py);
- as varreduras de pasta (audit_gate, cópia limpa) o pulam: são bibliotecas
  de terceiros, refeitas pelo lock;
- o lock leva o httpx (o TestClient exige) e nunca volta para as versões com
  vulnerabilidade da auditoria de 08/12/2026.

Os testes que rodam .bat de verdade usam uma cópia numa pasta temporária, com
scripts falsos que só anotam qual Python os rodou.
"""
import importlib.util
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from packaging.version import Version

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "web"
SET_PY = {RAIZ: r'set "PY=%~dp0.venv\Scripts\python.exe"',
          WEB: r'set "PY=%~dp0..\.venv\Scripts\python.exe"'}
# Os .bat que rodam Python. Os outros delegam: iniciar_rapido_consulta.bat
# chama o iniciar_rapido.bat e o start_dev.bat chama o start_local.bat.
RODAM_PYTHON = {
    RAIZ: {"ATUALIZAR_COPIA_LIMPA.bat", "ATUALIZAR_TUDO.bat", "ATUALIZAR_TUDO_E_DESLIGAR.bat",
           "COLETAR_CONTRATOS_FEDERAIS.bat", "DIAGNOSTICO_ATUALIZAR.bat", "EMAGRECER_BANCO.bat"},
    WEB: {"iniciar_agendador.bat", "iniciar_rapido.bat", "install.bat", "start_local.bat"},
}
# python/py/pip como COMANDO — não como parte de nome (sem_python,
# precisa_build.py), de caminho (Scripts\python.exe) ou do %PY%.
_SOLTO = re.compile(r'(?i)(?<![\w%\\.\-"])(?:python3?|pythonw|py|pip3?)(?:\.exe)?(?=[\s"]|$)')
_WINDOWS = pytest.mark.skipif(os.name != "nt", reason=".bat só roda no Windows")


def _linhas_que_rodam(bat: Path):
    for linha in bat.read_text(encoding="utf-8").splitlines():
        s = linha.strip()
        b = s.lower()
        if s and not b.startswith(("rem ", "::", "echo ", "echo.")) and b != "rem":
            yield s


def _python_solto(linha: str) -> list[str]:
    # "-m pip" é o pip do Python que vem antes ("%PY%" -m pip). O único uso
    # legítimo do Python da máquina: o install.bat criando o .venv.
    if linha == r'python -m venv "%~dp0..\.venv"':
        return []
    return _SOLTO.findall(re.sub(r"(?i)-m\s+pip\b", "", linha))


def test_nenhum_bat_roda_o_python_compartilhado():
    soltos = [(bat.name, linha) for pasta in (RAIZ, WEB) for bat in sorted(pasta.glob("*.bat"))
              for linha in _linhas_que_rodam(bat) if _python_solto(linha)]
    assert soltos == []


def test_todo_bat_que_roda_python_usa_o_do_venv_da_raiz():
    for pasta, esperados in RODAM_PYTHON.items():
        rodam = {bat.name for bat in pasta.glob("*.bat")
                 if any('"%PY%"' in linha for linha in _linhas_que_rodam(bat))}
        assert rodam == esperados
        for nome in sorted(esperados):
            linhas = list(_linhas_que_rodam(pasta / nome))
            assert linhas.count(SET_PY[pasta]) == 1, nome
            primeiro_uso = min(i for i, linha in enumerate(linhas)
                               if '"%PY%"' in linha and not linha.startswith("if "))
            assert linhas.index(SET_PY[pasta]) < primeiro_uso, nome
            assert any(linha.startswith('if not exist "%PY%"') for linha in linhas), nome


def test_quem_delega_herda_o_python_do_venv():
    assert list(_linhas_que_rodam(WEB / "iniciar_rapido_consulta.bat"))[-1] == \
        'call "%~dp0iniciar_rapido.bat"'
    assert 'call "%~dp0start_local.bat" dev' in list(_linhas_que_rodam(WEB / "start_dev.bat"))


# ── os .bat de verdade, numa cópia com scripts falsos ──────────────────────

_FALSO = ("import os, pathlib, sys\n"
          "with open(pathlib.Path(r'{marca}'), 'a', encoding='utf-8') as f:\n"
          "    f.write('{nome}|' + sys.prefix + '|' + os.environ.get('AGENDADOR_EXTERNO', '') + chr(10))\n")
_SCRIPTS = ("scripts/atualizar_tudo.py", "scripts/coletar_transparencia.py",
            "scripts/emagrecer_banco.py", "scripts/atualizar_copia_limpa.py",
            "scripts/atualizar_codigo.py", "web/precisa_build.py", "web/abrir_navegador.py",
            "web/backend/agendador.py", "web/backend/uvicorn.py")


def _sistema_falso(tmp_path: Path) -> Path:
    s = tmp_path / "sistema"
    for rel in ("logs", "web/backend", "web/frontend"):
        (s / rel).mkdir(parents=True)
    for pasta, destino in ((RAIZ, s), (WEB, s / "web")):
        for bat in pasta.glob("*.bat"):
            (destino / bat.name).write_bytes(bat.read_bytes())
    for rel in _SCRIPTS:
        (s / rel).parent.mkdir(parents=True, exist_ok=True)
        (s / rel).write_text(_FALSO.format(marca=s / "rodou.txt", nome=Path(rel).stem),
                             encoding="utf-8")
    return s


def _rodar(bat: Path, *args: str, env_extra: dict | None = None):
    env = {k: v for k, v in os.environ.items() if k != "AGENDADOR_EXTERNO"}
    env.update(env_extra or {})
    r = subprocess.run(["cmd", "/c", str(bat), *args], cwd=bat.parent, env=env,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def _rodou(s: Path, esperados: set[str]) -> list[list[str]]:
    marca = s / "rodou.txt"
    for _ in range(50):  # o abrir_navegador roda em segundo plano (start /b)
        linhas = [l.split("|") for l in marca.read_text(encoding="utf-8").splitlines()] \
            if marca.exists() else []
        if esperados <= {l[0] for l in linhas}:
            break
        time.sleep(0.2)
    marca.unlink(missing_ok=True)
    return linhas


@_WINDOWS
def test_bats_rodam_mesmo_o_python_do_venv(tmp_path):
    s = _sistema_falso(tmp_path)
    venv = s / ".venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)],
                   check=True, timeout=300)
    casos = [
        ("ATUALIZAR_TUDO.bat", ["--so", "teste"], {"atualizar_tudo"}, ""),
        ("ATUALIZAR_TUDO_E_DESLIGAR.bat", [], {"atualizar_tudo"}, ""),
        ("COLETAR_CONTRATOS_FEDERAIS.bat", [], {"coletar_transparencia"}, ""),
        ("EMAGRECER_BANCO.bat", [], {"emagrecer_banco"}, ""),
        ("ATUALIZAR_COPIA_LIMPA.bat", [], {"atualizar_copia_limpa"}, ""),
        ("DIAGNOSTICO_ATUALIZAR.bat", [], {"atualizar_tudo"}, ""),
        ("web/iniciar_agendador.bat", [], {"agendador"}, ""),
        ("web/iniciar_rapido.bat", [],
         {"atualizar_codigo", "precisa_build", "abrir_navegador", "uvicorn"}, ""),
        ("web/iniciar_rapido_consulta.bat", [],
         {"atualizar_codigo", "precisa_build", "abrir_navegador", "uvicorn"}, "1"),
    ]
    for rel, args, esperados, agendador_externo in casos:
        rc, saida = _rodar(s / rel, *args)
        linhas = _rodou(s, esperados)
        assert {l[0] for l in linhas} == esperados, (rel, rc, saida[-800:])
        for nome, prefixo, externo in linhas:
            assert os.path.samefile(prefixo, venv), (rel, nome, prefixo)
            assert externo == agendador_externo, (rel, nome)


@_WINDOWS
@pytest.mark.parametrize("rel", ["ATUALIZAR_TUDO.bat", "ATUALIZAR_TUDO_E_DESLIGAR.bat",
                                 "COLETAR_CONTRATOS_FEDERAIS.bat", "EMAGRECER_BANCO.bat",
                                 "ATUALIZAR_COPIA_LIMPA.bat", "web/iniciar_agendador.bat",
                                 "web/iniciar_rapido.bat", "web/iniciar_rapido_consulta.bat"])
def test_sem_venv_o_bat_para_e_nao_cai_no_python_compartilhado(tmp_path, rel):
    s = _sistema_falso(tmp_path)
    rc, saida = _rodar(s / rel)
    assert rc == 1, saida[-800:]
    assert "install.bat" in saida
    assert not (s / "rodou.txt").exists()


@_WINDOWS
def test_diagnostico_sem_venv_registra_o_erro(tmp_path):
    s = _sistema_falso(tmp_path)
    _rodar(s / "DIAGNOSTICO_ATUALIZAR.bat")
    assert not (s / "rodou.txt").exists()
    assert ".venv nao encontrado" in (s / "logs" / "diagnostico_atualizar.txt").read_text(
        encoding="utf-8", errors="replace")


@_WINDOWS
def test_install_bat_cria_o_venv_e_instala_o_lock_nele(tmp_path):
    s = _sistema_falso(tmp_path)
    # "pip" já vem no .venv novo: o pip do .venv confere o lock sem baixar nada
    (s / "requirements-lock.txt").write_text("pip\n", encoding="utf-8")
    falsos = tmp_path / "bin"
    falsos.mkdir()
    (falsos / "npm.cmd").write_bytes(b"@echo npm falso %*\r\n")
    rc, saida = _rodar(s / "web" / "install.bat",
                       env_extra={"PATH": str(falsos) + os.pathsep + os.environ["PATH"]})
    venv = s / ".venv"
    assert rc == 0, saida[-1500:]
    assert (venv / "Scripts" / "python.exe").is_file() and (venv / "pyvenv.cfg").is_file()
    satisfeito = [l for l in saida.splitlines() if "Requirement already satisfied: pip" in l]
    assert satisfeito and str(venv).lower() in satisfeito[0].lower(), saida[-1500:]
    assert "npm falso install" in saida


# ── varreduras de pasta pulam o .venv da raiz ──────────────────────────────

def _modulo(rel: str):
    spec = importlib.util.spec_from_file_location(Path(rel).stem + "_4a3", RAIZ / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_copia_limpa_nao_leva_nem_apaga_o_venv(tmp_path, monkeypatch):
    m = _modulo("scripts/atualizar_copia_limpa.py")
    origem, destino = tmp_path / "origem", tmp_path / "destino"
    for pasta, arq in ((origem, "daqui.py"), (destino, "de_la.py")):
        (pasta / ".venv" / "Lib").mkdir(parents=True)
        (pasta / ".venv" / "Lib" / arq).write_text("x = 1\n", encoding="utf-8")
    (origem / "codigo.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(m, "ORIGEM", origem)
    m.espelhar(destino, simular=False)
    assert (destino / "codigo.py").is_file()                       # o código vai
    assert not (destino / ".venv" / "Lib" / "daqui.py").exists()   # o .venv daqui, não
    assert (destino / ".venv" / "Lib" / "de_la.py").is_file()      # e o de lá fica


def test_gate_nao_varre_o_venv_da_raiz(tmp_path, monkeypatch):
    m = _modulo("audit_gate.py")
    # montado em pedaços: o texto inteiro aqui reprovaria o próprio gate
    segredo = "pass" "word" + ' = "' + "y" * 8 + '"\n'
    (tmp_path / ".venv" / "Lib").mkdir(parents=True)
    (tmp_path / ".venv" / "Lib" / "biblioteca.py").write_text(segredo, encoding="utf-8")
    monkeypatch.setattr(m, "RAIZ", tmp_path)
    assert m.auditar_segredos() is True
    # o mesmo texto fora do .venv da raiz continua acusado
    (tmp_path / "web" / ".venv").mkdir(parents=True)
    (tmp_path / "web" / ".venv" / "codigo.py").write_text(segredo, encoding="utf-8")
    assert m.auditar_segredos() is False


# ── o lock ─────────────────────────────────────────────────────────────────

#: Versões mínimas da auditoria de 08/12/2026 (proposta A, Fase 4A-3). Um lock
#: regerado num Python com as versões antigas (o compartilhado, por exemplo)
#: voltaria com as vulnerabilidades — o gerar_lock.py lê o que está instalado.
MINIMOS = {"fastapi": "0.133.0", "starlette": "1.3.1", "python-multipart": "0.0.31",
           "anyio": "4.14.2", "pyjwt": "2.15.0", "urllib3": "2.8.0", "requests": "2.33.0",
           "certifi": "2026.10.18", "idna": "3.15", "cryptography": "50.0.0", "lxml": "6.1.0"}


def _lock() -> dict[str, Version]:
    pins = {}
    for linha in (RAIZ / "requirements-lock.txt").read_text(encoding="utf-8").splitlines():
        if "==" in linha and not linha.lstrip().startswith("#"):
            nome, versao = linha.split(";")[0].strip().split("==")
            pins[nome.strip().lower()] = Version(versao.strip())
    return pins


def test_lock_traz_o_httpx_que_o_testclient_exige():
    assert {"httpx", "httpcore"} <= set(_lock())


def test_lock_nunca_volta_para_as_versoes_com_vulnerabilidade():
    pins = _lock()
    abaixo = {n: str(pins.get(n)) for n, minimo in MINIMOS.items()
              if n not in pins or pins[n] < Version(minimo)}
    assert abaixo == {}


#: Fora do lock de propósito: o pip vem com todo .venv, e os outros são
#: importados com reserva no código (só se existirem).
OPCIONAIS = {
    "pip": "vem com todo .venv; o gerar_lock.py usa o packaging que vem nele",
    "jose": "reserva do PyJWT em app/security.py (o PyJWT está no lock)",
    "msal": "adaptador de e-mail pelo Graph, opcional (services/email_adapter.py)",
    "redis": "limitador distribuído, só com REDIS_URL (app/limiter.py)",
    "reportlab": "PDF do dashboard da versão desktop (vendas_service), sem rota na API",
}


def _imports_de_terceiros() -> dict[str, list[str]]:
    import ast
    pular = {".venv", "venv", "node_modules", ".claude", ".git", "__pycache__", "dist", ".omc"}
    arquivos = [p for p in RAIZ.rglob("*.py") if not (pular & set(p.relative_to(RAIZ).parts))]
    locais = {p.stem for p in arquivos} | {parte for p in arquivos
                                            for parte in p.relative_to(RAIZ).parts[:-1]}
    usos: dict[str, list[str]] = {}
    for arq in arquivos:
        try:
            arvore = ast.parse(arq.read_bytes().decode("utf-8", "replace"))
        except SyntaxError:
            continue
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                nomes = [a.name.split(".")[0] for a in no.names]
            elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
                nomes = [no.module.split(".")[0]]
            else:
                continue
            for n in nomes:
                if n not in sys.stdlib_module_names and n not in locais:
                    usos.setdefault(n, []).append(f"{arq.relative_to(RAIZ).as_posix()}:{no.lineno}")
    return usos


def test_todo_import_de_terceiros_vem_do_lock():
    # Fase 4A-3: o lock da Fase 4 não tinha o pywin32 (Outlook pelo COM e
    # credencial do MobileLink) nem o httpx; os dois vinham do Python
    # compartilhado, instalados por outros programas. No .venv do sistema só
    # existe o que o lock traz.
    import importlib.metadata as md
    from packaging.utils import canonicalize_name
    lock = {canonicalize_name(n) for n in _lock()}
    por_modulo = md.packages_distributions()
    por_arquivo: dict[str, set[str]] = {}
    for dist in md.distributions():
        for f in dist.files or []:
            chave = os.path.normcase(os.path.abspath(dist.locate_file(f)))
            por_arquivo.setdefault(chave, set()).add(canonicalize_name(dist.metadata["Name"]))
    fora = {}
    for modulo, usos in sorted(_imports_de_terceiros().items()):
        if modulo in OPCIONAIS:
            continue
        donos = {canonicalize_name(d) for d in por_modulo.get(modulo, [])}
        spec = importlib.util.find_spec(modulo)
        if spec is not None and spec.origin:
            donos |= por_arquivo.get(os.path.normcase(os.path.abspath(spec.origin)), set())
        if not donos & lock:
            fora[modulo] = usos[:3]
    assert fora == {}
