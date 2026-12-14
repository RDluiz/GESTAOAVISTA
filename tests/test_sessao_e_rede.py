"""Segurança de sessão e rede (Fase 3, 07/12/2026).

Pedido do Luiz antes de abrir o acesso dos consultores pela internet — pelo
Cloudflare Tunnel + Access ou pelo Tailscale, nunca por porta aberta no
roteador:
1. API e Vite escutam só em 127.0.0.1; o --reload sai da produção.
2. O token leva a versão da senha (`sv`): trocar ou redefinir a senha derruba
   os tokens antigos. Coluna nova `senha_versao` no web_users.db, com zip antes.
3. A renovação tem teto absoluto desde o login (SESSAO_MAX_HORAS, padrão 12 h).
4. Quem ainda deve trocar a senha leva 403 em tudo, menos troca de senha, /me
   e o Sair. Fase 3B (item d): POST /api/auth/logout incrementa
   `sessao_versao` e derruba os tokens do usuário em todos os aparelhos.
5. O limite de login conta pelo IP real. Fase 3B (item c): PROXY_CONFIAVEL no
   .env — "nenhum" (padrão) não lê cabeçalho nenhum; "cloudflare" lê só o
   CF-Connecting-IP, e só da conexão local (o cloudflared). X-Forwarded-For
   nunca é lido, e o uvicorn sobe com --no-proxy-headers.
6. /api/health anônimo devolve só {"status"}; contagens e backup, só ao admin.
   Fase 4 (07/12/2026): a situação da atualização automática pelo GitHub
   (inclusive o arquivo alterado que a travou) também só ao admin.
8. Token de teste: scripts/token_teste.py (confirmação, até 15 min, só na tela).
O item 7 (erro sem texto cru) está em test_erro_sem_texto_cru.py.

Fase 3B a+b (07/12/2026): os scripts de subida antigos (--reload, túnel de
terceiro, TLS local) foram apagados; nenhum .bat nem doc cita .bat inexistente.
"""
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "web"
BACKEND = WEB / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

_APP_OK = True
try:
    from app.main import app
    from app.deps import get_backend
except Exception:  # pragma: no cover
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app não importa (SECRET_KEY/.env ausente)")

# Gerada na hora: senha fixa no código reprova o audit_gate (e não precisa).
SENHA = secrets.token_urlsafe(16)
TROCA_PENDENTE = "Troque a sua senha para continuar."
#            nome      papel        setor  deve_trocar_senha
USUARIOS = (("CHEFE", "admin", None, 0),
            ("ANA", "consultor", "ANA", 0),
            ("NOVO", "consultor", "ANA", 1),
            ("CHEFE2", "admin", None, 1))


# ── banco de usuários temporário ────────────────────────────────────────────

@pytest.fixture(scope="module")
def _modelo_usuarios(tmp_path_factory):
    """web_users.db com o esquema real (init_user_db) e os USUARIOS, feito uma
    vez por módulo: o bcrypt custa ~0,3 s por hash."""
    from app.models import user as user_mod
    from app.senhas import pwd_ctx
    banco = tmp_path_factory.mktemp("usuarios") / "web_users.db"
    original = user_mod.WEB_DB_PATH
    user_mod.WEB_DB_PATH = str(banco)
    try:
        user_mod.init_user_db()  # sem admin: cria "admin" com senha aleatória
    finally:
        user_mod.WEB_DB_PATH = original
    hash_ = pwd_ctx.hash(SENHA)
    conn = sqlite3.connect(banco)
    conn.executemany(
        "INSERT INTO users (username, email, hashed_password, role, setor, deve_trocar_senha) "
        "VALUES (?,?,?,?,?,?)",
        [(n, f"{n.lower()}@teste.local", hash_, p, s, t) for n, p, s, t in USUARIOS])
    conn.commit()
    conn.close()
    return banco


@pytest.fixture
def usuarios(_modelo_usuarios, tmp_path, monkeypatch):
    from app.models import user as user_mod
    banco = tmp_path / "web_users.db"
    shutil.copy(_modelo_usuarios, banco)
    monkeypatch.setattr(user_mod, "WEB_DB_PATH", str(banco))
    return banco


@pytest.fixture
def cliente(usuarios, mapa_isolado):
    from fastapi.testclient import TestClient
    from app.limiter import limiter
    limiter.reset()
    app.dependency_overrides[get_backend] = lambda: SimpleNamespace(db=mapa_isolado)
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_backend, None)
        limiter.reset()


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _token(nome, **kw):
    from app.security import token_da_sessao
    return token_da_sessao({"username": nome, "senha_versao": 0}, **kw)


def _login(cliente, nome, senha=SENHA, headers=None):
    return cliente.post("/api/auth/login", data={"username": nome, "password": senha}, headers=headers or {})


def _id_de(banco, nome):
    conn = sqlite3.connect(banco)
    try:
        return conn.execute("SELECT id FROM users WHERE username=?", (nome,)).fetchone()[0]
    finally:
        conn.close()


# ── 1. rede: só 127.0.0.1, sem --reload na produção ─────────────────────────

def _linhas_que_rodam(bat: Path):
    for linha in bat.read_text(encoding="utf-8").splitlines():
        s = linha.strip().lower()
        if s and not s.startswith(("rem ", "::", "echo ", "echo.")) and s != "rem":
            yield linha


def test_start_local_escuta_so_neste_computador():
    linhas = list(_linhas_que_rodam(WEB / "start_local.bat"))
    api = [l for l in linhas if "uvicorn app.main:app" in l]
    vite = [l for l in linhas if "npm run dev" in l]
    assert len(api) == 1 and len(vite) == 1
    assert "--host 127.0.0.1" in api[0] and "--reload" not in api[0]
    assert "-- --host 127.0.0.1" in vite[0]
    assert not [l for l in linhas if "0.0.0.0" in l]
    # o --reload só entra pelo parâmetro "dev", que o start_dev.bat passa
    assert [l for l in linhas if "--reload" in l] == ['if /i "%~1"=="dev" set "RELOAD=--reload"']
    # o navegador abre em localhost: 127.0.0.1 seria outra origem (CORS_ORIGINS
    # e o ReservasPage.jsx usam localhost; token e preferências ficam por origem)
    assert "start http://localhost:5174" in linhas


def test_start_dev_avisa_que_nao_e_producao():
    linhas = (WEB / "start_dev.bat").read_text(encoding="utf-8").splitlines()
    # o aviso tem de aparecer na janela (echo), não só no comentário
    assert [l for l in linhas if l.lower().startswith("echo") and "NAO USAR EM PRODUCAO" in l]
    assert 'call "%~dp0start_local.bat" dev' in linhas


def test_nenhum_bat_abre_para_a_rede():
    # uvicorn sem --host já é 127.0.0.1 e o Vite sem --host é localhost; o
    # que abria para a rede era o 0.0.0.0 (ou --host sem valor, no Vite).
    for bat in sorted(WEB.glob("*.bat")) + sorted(RAIZ.glob("*.bat")):
        for linha in _linhas_que_rodam(bat):
            assert "0.0.0.0" not in linha, (bat.name, linha)
            if "npm run dev" in linha and "--host" in linha:
                assert "--host 127.0.0.1" in linha, (bat.name, linha)


def test_iniciar_rapido_continua_sem_reload_e_sem_host_aberto():
    api = [l for l in _linhas_que_rodam(WEB / "iniciar_rapido.bat") if "uvicorn app.main:app" in l]
    # Fase 3B (item c): --no-proxy-headers de propósito — ver o teste do uvicorn
    # na seção 5. Fase 4A-3 (08/12/2026): pelo Python do .venv da raiz ("%PY%"),
    # não mais o Python compartilhado (tests/test_python_do_sistema.py).
    assert api == ['"%PY%" -m uvicorn app.main:app --port 8000 --no-proxy-headers']


# Fase 3B a+b (07/12/2026): o Luiz apagou à mão os scripts de subida antigos —
# start_web.bat e start-loop.bat (com --reload), start_https.bat (TLS local,
# roteiro abandonado) e start_ngrok.bat (túnel de terceiro). Quem segue um doc
# ou um .bat até um script que não existe acaba improvisando a subida.
SCRIPTS_APAGADOS = ("start_web.bat", "start-loop.bat", "start_https.bat", "start_ngrok.bat")


def test_scripts_de_subida_antigos_nao_voltam():
    for nome in SCRIPTS_APAGADOS:
        assert not (WEB / nome).exists(), f"web/{nome} voltou"


def test_bat_e_docs_so_citam_bat_que_existe():
    pastas_de_bat = (WEB, RAIZ, RAIZ / "scripts")
    existentes = {p.name.lower() for pasta in pastas_de_bat for p in pasta.glob("*.bat")}
    alvos = [*sorted(WEB.glob("*.bat")), *sorted(RAIZ.glob("*.bat")), RAIZ / "CLAUDE.md",
             *sorted((RAIZ / "docs").glob("*.md"))]
    soltos = []
    for arq in alvos:
        for n, linha in enumerate(arq.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            # registro datado pode citar o script apagado, desde que diga quando
            if "apagad" in linha.lower():
                continue
            for nome in re.findall(r"(?:%~dp0)?([\w.-]+\.bat)\b", linha, flags=re.IGNORECASE):
                if nome.lower() not in existentes:
                    soltos.append(f"{arq.relative_to(RAIZ).as_posix()}:{n}: {nome}")
    assert not soltos, soltos


# ── 2. versão da senha no token ─────────────────────────────────────────────

def test_trocar_a_senha_derruba_o_token_antigo(cliente):
    antigo = _login(cliente, "ANA").json()["access_token"]
    assert cliente.get("/api/auth/me", headers=_auth(antigo)).status_code == 200
    r = cliente.post("/api/auth/change-password", headers=_auth(antigo),
                     json={"current_password": SENHA, "new_password": "OutraSenha#2026"})
    assert r.status_code == 200
    novo = r.json()["access_token"]
    assert cliente.get("/api/auth/me", headers=_auth(antigo)).status_code == 401
    assert cliente.get("/api/auth/me", headers=_auth(novo)).status_code == 200


def test_redefinir_a_senha_derruba_o_token_antigo(cliente, usuarios):
    antigo = _token("ANA")
    assert cliente.get("/api/auth/me", headers=_auth(antigo)).status_code == 200
    r = cliente.post(f"/api/auth/users/{_id_de(usuarios, 'ANA')}/redefinir-senha",
                     headers=_auth(_token("CHEFE")))
    assert r.status_code == 200
    assert cliente.get("/api/auth/me", headers=_auth(antigo)).status_code == 401


def test_token_sem_versao_da_senha_e_recusado(cliente):
    # Token emitido antes da Fase 3 (sem `sv`): todos entram de novo uma vez.
    from app.security import create_access_token
    velho = create_access_token({"sub": "CHEFE"})
    assert cliente.get("/api/auth/me", headers=_auth(velho)).status_code == 401


def test_migracao_faz_o_zip_antes_de_criar_a_coluna(tmp_path, monkeypatch):
    from app.models import user as user_mod
    banco = tmp_path / "web_users.db"
    conn = sqlite3.connect(banco)
    conn.execute("""CREATE TABLE users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
        email TEXT NOT NULL UNIQUE, hashed_password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'consultor', setor TEXT DEFAULT NULL,
        ativo INTEGER NOT NULL DEFAULT 1, created_at TEXT DEFAULT (datetime('now')),
        deve_trocar_senha INTEGER NOT NULL DEFAULT 0)""")  # esquema de antes da Fase 3
    conn.execute("INSERT INTO users (username, email, hashed_password, role) "
                 "VALUES ('CHEFE', 'chefe@teste.local', 'x', 'admin')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(user_mod, "WEB_DB_PATH", str(banco))

    user_mod.init_user_db()

    zips = sorted((tmp_path / "Backups").glob("backup_antes_senha_versao_*.zip"))
    assert len(zips) == 1
    with zipfile.ZipFile(zips[0]) as z:
        assert z.namelist() == ["web_users.db"]
        z.extract("web_users.db", tmp_path / "copia")
    conn = sqlite3.connect(tmp_path / "copia" / "web_users.db")
    assert "senha_versao" not in {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    conn.close()
    conn = sqlite3.connect(banco)
    assert conn.execute("SELECT senha_versao FROM users WHERE username='CHEFE'").fetchone() == (0,)
    conn.close()
    user_mod.init_user_db()  # 2ª subida: nada a migrar, nenhum zip novo
    assert len(list((tmp_path / "Backups").glob("*.zip"))) == 1


def test_sem_o_zip_nao_migra(tmp_path, monkeypatch):
    import backup_auto
    from app.models import user as user_mod
    banco = tmp_path / "web_users.db"
    conn = sqlite3.connect(banco)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, "
                 "email TEXT NOT NULL UNIQUE, hashed_password TEXT NOT NULL, "
                 "role TEXT NOT NULL DEFAULT 'consultor', setor TEXT, ativo INTEGER NOT NULL DEFAULT 1, "
                 "created_at TEXT, deve_trocar_senha INTEGER NOT NULL DEFAULT 0)")
    conn.execute("INSERT INTO users (username, email, hashed_password, role) VALUES ('CHEFE','c@t','x','admin')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(user_mod, "WEB_DB_PATH", str(banco))

    def _falha(*a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr(backup_auto, "backup_antes_de_migrar", _falha)
    with pytest.raises(OSError):
        user_mod.init_user_db()
    conn = sqlite3.connect(banco)
    assert "senha_versao" not in {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    conn.close()


# ── 3. teto da sessão na renovação ──────────────────────────────────────────

def test_renovacao_alem_do_teto_pede_login(cliente):
    from app.security import decode_token
    agora = int(time.time())
    passou = _token("ANA", login_em=agora - 12 * 3600 - 60)
    r = cliente.post("/api/auth/refresh", headers=_auth(passou))
    assert r.status_code == 401
    assert r.json()["detail"] == "Sessão expirada: faça login de novo."

    dentro = _token("ANA", login_em=agora - 11 * 3600)
    r = cliente.post("/api/auth/refresh", headers=_auth(dentro))
    assert r.status_code == 200
    # a renovação carrega o início da sessão: o teto não recomeça
    assert decode_token(r.json()["access_token"])["login_em"] == agora - 11 * 3600


def test_teto_da_sessao_e_configuravel(cliente, monkeypatch):
    monkeypatch.setattr("app.routers.auth.SESSAO_MAX_HORAS", 1)
    r = cliente.post("/api/auth/refresh", headers=_auth(_token("ANA", login_em=int(time.time()) - 2 * 3600)))
    assert r.status_code == 401


def test_teto_da_sessao_vem_do_env():
    env = {**os.environ, "SESSAO_MAX_HORAS": "3", "SECRET_KEY": "qualquer"}
    r = subprocess.run([sys.executable, "-c", "from app.config import SESSAO_MAX_HORAS as h; print(h)"],
                       cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "3.0", r.stderr


# ── 4. troca de senha pendente ──────────────────────────────────────────────

def _exige_login(dependant) -> bool:
    from app.deps import get_current_user
    return any(d.call is get_current_user or _exige_login(d) for d in dependant.dependencies)


def _rotas_com_login():
    out = []

    def rec(lista):
        for r in lista:
            sub = getattr(r, "original_router", None)
            if sub is not None:
                rec(sub.routes)
            elif getattr(r, "methods", None) and getattr(r, "dependant", None) and _exige_login(r.dependant):
                out.append(r)

    rec(app.routes)
    return out


def test_troca_pendente_barra_tudo_menos_troca_e_me(cliente):
    import re
    token = _token("NOVO")
    barradas, liberadas = 0, {}
    # Fase 3B (item d): o Sair derruba o próprio token — fica por último
    for rota in sorted(_rotas_com_login(), key=lambda r: r.path == "/api/auth/logout"):
        url = re.sub(r"\{[^}]+\}", "1", rota.path)
        for metodo in sorted(rota.methods - {"HEAD", "OPTIONS"}):
            r = cliente.request(metodo, url, headers=_auth(token))
            if r.status_code == 403 and r.json().get("detail") == TROCA_PENDENTE:
                barradas += 1
            else:
                liberadas[f"{metodo} {rota.path}"] = r.status_code
    # change-password sem corpo: passa da trava e para na validação (422)
    assert liberadas == {"GET /api/auth/me": 200, "POST /api/auth/change-password": 422,
                         "POST /api/auth/logout": 200}
    assert barradas > 200


def test_troca_pendente_trocando_a_senha_libera(cliente):
    token = _login(cliente, "NOVO").json()["access_token"]
    assert cliente.get("/api/auth/users", headers=_auth(token)).status_code == 403
    assert cliente.get("/api/auth/me", headers=_auth(token)).json()["trocar_senha"] is True
    r = cliente.post("/api/auth/change-password", headers=_auth(token),
                     json={"current_password": SENHA, "new_password": "NovaSenha#2026"})
    assert r.status_code == 200
    novo = r.json()["access_token"]
    assert cliente.get("/api/auth/me", headers=_auth(novo)).json()["trocar_senha"] is False
    assert cliente.post("/api/auth/refresh", headers=_auth(novo)).status_code == 200


# ── 4b. Sair derruba a sessão no servidor (Fase 3B, item d) ─────────────────
# Antes o Sair só apagava o token do navegador: quem tivesse copiado o token
# seguia entrando até ele vencer. Agora POST /api/auth/logout incrementa
# `sessao_versao` (web_users.db) e todo token com `ss` antigo deixa de valer.

def test_sair_derruba_o_token_e_o_login_seguinte_funciona(cliente):
    # ACEITE: token antigo → 401 depois do Sair; o login novo funciona
    token = _login(cliente, "ANA").json()["access_token"]
    assert cliente.get("/api/auth/me", headers=_auth(token)).status_code == 200
    assert cliente.post("/api/auth/logout", headers=_auth(token)).status_code == 200
    assert cliente.get("/api/auth/me", headers=_auth(token)).status_code == 401
    assert cliente.post("/api/auth/refresh", headers=_auth(token)).status_code == 401
    novo = _login(cliente, "ANA").json()["access_token"]
    assert cliente.get("/api/auth/me", headers=_auth(novo)).status_code == 200


def test_sair_derruba_os_outros_aparelhos_do_mesmo_usuario(cliente):
    # efeito documentado: o Sair de um aparelho derruba a sessão em TODOS os
    # aparelhos desse usuário — e não toca na sessão de outro usuário
    celular, escritorio = _token("ANA"), _token("ANA", login_em=1)
    chefe = _token("CHEFE")
    assert cliente.post("/api/auth/logout", headers=_auth(celular)).status_code == 200
    assert cliente.get("/api/auth/me", headers=_auth(escritorio)).status_code == 401
    assert cliente.get("/api/auth/me", headers=_auth(chefe)).status_code == 200


def test_sair_funciona_com_a_troca_de_senha_pendente(cliente):
    token = _token("NOVO")
    assert cliente.get("/api/auth/users", headers=_auth(token)).status_code == 403
    assert cliente.post("/api/auth/logout", headers=_auth(token)).status_code == 200
    assert cliente.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_sair_sem_token_valido_e_401(cliente):
    assert cliente.post("/api/auth/logout").status_code == 401
    assert cliente.post("/api/auth/logout", headers=_auth("lixo")).status_code == 401


def test_token_sem_versao_da_sessao_vale_ate_o_primeiro_sair(cliente):
    # token emitido antes da Fase 3B (sem `ss`): ninguém precisa logar de novo
    # por causa da atualização, mas o primeiro Sair também derruba esse token
    from app.security import create_access_token
    antigo = create_access_token({"sub": "ANA", "sv": 0})
    assert cliente.get("/api/auth/me", headers=_auth(antigo)).status_code == 200
    assert cliente.post("/api/auth/logout", headers=_auth(_token("ANA"))).status_code == 200
    assert cliente.get("/api/auth/me", headers=_auth(antigo)).status_code == 401


def _banco_da_fase3(tmp_path, senha_versao=3):
    """web_users.db com o esquema da Fase 3: já tem senha_versao, sem sessao_versao."""
    banco = tmp_path / "web_users.db"
    conn = sqlite3.connect(banco)
    conn.execute("""CREATE TABLE users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
        email TEXT NOT NULL UNIQUE, hashed_password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'consultor', setor TEXT DEFAULT NULL,
        ativo INTEGER NOT NULL DEFAULT 1, created_at TEXT DEFAULT (datetime('now')),
        deve_trocar_senha INTEGER NOT NULL DEFAULT 0,
        senha_versao INTEGER NOT NULL DEFAULT 0)""")
    conn.execute("INSERT INTO users (username, email, hashed_password, role, senha_versao) "
                 "VALUES ('CHEFE', 'chefe@teste.local', 'x', 'admin', ?)", (senha_versao,))
    conn.commit()
    conn.close()
    return banco


def test_migracao_da_sessao_faz_o_zip_antes_de_criar_a_coluna(tmp_path, monkeypatch):
    from app.models import user as user_mod
    banco = _banco_da_fase3(tmp_path)
    monkeypatch.setattr(user_mod, "WEB_DB_PATH", str(banco))

    user_mod.init_user_db()

    zips = sorted((tmp_path / "Backups").glob("*.zip"))
    assert [z.name.startswith("backup_antes_sessao_versao_") for z in zips] == [True]
    with zipfile.ZipFile(zips[0]) as z:
        z.extract("web_users.db", tmp_path / "copia")
    conn = sqlite3.connect(tmp_path / "copia" / "web_users.db")
    assert "sessao_versao" not in {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    conn.close()
    conn = sqlite3.connect(banco)
    assert conn.execute("SELECT senha_versao, sessao_versao FROM users WHERE username='CHEFE'").fetchone() == (3, 0)
    conn.close()
    user_mod.init_user_db()  # 2ª subida: nada a migrar, nenhum zip novo
    assert len(list((tmp_path / "Backups").glob("*.zip"))) == 1


def test_sem_o_zip_nao_migra_a_sessao(tmp_path, monkeypatch):
    import backup_auto
    from app.models import user as user_mod
    banco = _banco_da_fase3(tmp_path)
    monkeypatch.setattr(user_mod, "WEB_DB_PATH", str(banco))

    def _falha(*a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr(backup_auto, "backup_antes_de_migrar", _falha)
    with pytest.raises(OSError):
        user_mod.init_user_db()
    conn = sqlite3.connect(banco)
    assert "sessao_versao" not in {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    conn.close()


def test_tela_avisa_o_servidor_antes_de_apagar_o_token():
    auth = (WEB / "frontend" / "src" / "hooks" / "useAuth.jsx").read_text(encoding="utf-8")
    ini = auth.index("const logout = useCallback(")
    corpo = auth[ini:auth.index("}, [])", ini)]
    post = corpo.index("api.post('/auth/logout'")
    # um 401 aqui (token já vencido) não pode recarregar a página no meio da saída
    assert "semRedirect401: true" in corpo[post:corpo.index("\n", post)]
    # sem resposta do servidor, sai do mesmo jeito: a limpeza fica no finally
    assert post < corpo.index("} finally {") < corpo.index("localStorage.removeItem('oncoprod_token')")
    layout = (WEB / "frontend" / "src" / "components" / "Layout.jsx").read_text(encoding="utf-8")
    assert "await logout()" in layout[layout.index("function handleLogout"):]


def test_tela_guarda_o_token_novo_e_recarrega_depois_da_troca_obrigatoria():
    auth_js = (WEB / "frontend" / "src" / "api" / "auth.js").read_text(encoding="utf-8")
    assert "if (data?.access_token) localStorage.setItem('oncoprod_token', data.access_token)" in auth_js
    layout = (WEB / "frontend" / "src" / "components" / "Layout.jsx").read_text(encoding="utf-8")
    assert "setTimeout(obrigatorio ? () => window.location.reload() : onClose, 1500)" in layout


# ── 5. limite de login pelo IP real do túnel ────────────────────────────────

def _req(ip, cabecalhos):
    from starlette.requests import Request
    return Request({"type": "http", "method": "POST", "path": "/", "query_string": b"",
                    "client": (ip, 40000),
                    "headers": [(k.lower().encode(), v.encode()) for k, v in cabecalhos.items()]})


# Fase 3B (item c, 07/12/2026): na Fase 3 o código adivinhava o proxy (vinda
# de 127.0.0.1 = túnel) e lia CF-Connecting-IP e o último X-Forwarded-For. Mas
# de 127.0.0.1 também vem quem usa o navegador do próprio servidor, e nada
# nosso sobrescreve o X-Forwarded-For. Agora quem diz se há proxy é o .env.
@pytest.fixture
def proxy(monkeypatch):
    from app import config
    return lambda modo: monkeypatch.setattr(config, "PROXY_CONFIAVEL", modo)


@pytest.mark.parametrize("modo, ip, cabecalhos, esperado", [
    # nenhum (o padrão): o IP é o da conexão, venha o cabeçalho que vier
    ("nenhum", "127.0.0.1", {"CF-Connecting-IP": "200.10.0.1"}, "127.0.0.1"),
    ("nenhum", "127.0.0.1", {"X-Forwarded-For": "200.10.0.2"}, "127.0.0.1"),
    ("nenhum", "192.168.0.9", {"CF-Connecting-IP": "200.10.0.1"}, "192.168.0.9"),
    # cloudflare: só o CF-Connecting-IP (a borda da Cloudflare sobrescreve o
    # que o cliente mandar), e só da conexão local, que é a do cloudflared
    ("cloudflare", "127.0.0.1", {"CF-Connecting-IP": "200.10.0.1"}, "200.10.0.1"),
    ("cloudflare", "127.0.0.1", {"CF-Connecting-IP": "2804:14c::1"}, "2804:14c::1"),
    ("cloudflare", "127.0.0.1", {"X-Forwarded-For": "200.10.0.2"}, "127.0.0.1"),
    ("cloudflare", "127.0.0.1", {"CF-Connecting-IP": "lixo", "X-Forwarded-For": "200.10.0.3"}, "127.0.0.1"),
    ("cloudflare", "127.0.0.1", {}, "127.0.0.1"),
    ("cloudflare", "192.168.0.9", {"CF-Connecting-IP": "200.10.0.1"}, "192.168.0.9"),
])
def test_ip_do_cliente(proxy, modo, ip, cabecalhos, esperado):
    from app.limiter import ip_do_cliente
    proxy(modo)
    assert ip_do_cliente(_req(ip, cabecalhos)) == esperado


def _tentativas(cliente, n, cabecalhos):
    # usuário inexistente: 401 sem bcrypt, a suíte não fica lenta
    return [_login(cliente, "NINGUEM", "errada", cabecalhos).status_code for _ in range(n)]


def test_nenhum_cabecalho_forjado_de_127_nao_abre_conta_nova(usuarios, proxy):
    # ACEITE da Fase 3B (c): com "nenhum", cabeçalho forjado vindo de
    # 127.0.0.1 é ignorado — trocar o IP a cada tentativa não escapa do limite.
    from fastapi.testclient import TestClient
    from app.limiter import limiter
    proxy("nenhum")
    limiter.reset()
    try:
        local = TestClient(app, client=("127.0.0.1", 50000))
        codigos = [_login(local, "NINGUEM", "errada", {"CF-Connecting-IP": f"200.20.0.{i}",
                                                       "X-Forwarded-For": f"200.30.0.{i}"}).status_code
                   for i in range(6)]
        assert codigos == [401] * 5 + [429]
    finally:
        limiter.reset()


def test_cloudflare_dois_ips_reais_nao_se_bloqueiam(usuarios, proxy):
    # ACEITE da Fase 3B (c): com "cloudflare", dois CF-Connecting-IP
    # diferentes não se bloqueiam.
    from fastapi.testclient import TestClient
    from app.limiter import limiter
    proxy("cloudflare")
    limiter.reset()
    try:
        tunel = TestClient(app, client=("127.0.0.1", 50000))
        assert _tentativas(tunel, 6, {"CF-Connecting-IP": "200.10.0.1"}) == [401] * 5 + [429]
        assert _tentativas(tunel, 6, {"CF-Connecting-IP": "200.10.0.2"}) == [401] * 5 + [429]
        # X-Forwarded-For não abre conta nova: sem CF-Connecting-IP, tudo cai
        # na conta da conexão
        assert _tentativas(tunel, 6, {"X-Forwarded-For": "200.10.0.3"}) == [401] * 5 + [429]
        assert _tentativas(tunel, 1, {"X-Forwarded-For": "200.10.0.4"}) == [429]
    finally:
        limiter.reset()


def test_cloudflare_cabecalho_de_fora_do_127_e_ignorado(usuarios, proxy):
    from fastapi.testclient import TestClient
    from app.limiter import limiter
    proxy("cloudflare")
    limiter.reset()
    try:
        de_fora = TestClient(app, client=("192.168.0.50", 50000))
        codigos = [_login(de_fora, "NINGUEM", "errada", {"CF-Connecting-IP": f"200.20.0.{i}"}).status_code
                   for i in range(6)]
        assert codigos == [401] * 5 + [429]
    finally:
        limiter.reset()


@pytest.mark.parametrize("valor, esperado", [
    (None, "nenhum"), ("", "nenhum"), ("  nenhum ", "nenhum"),
    ("cloudflare", "cloudflare"), (" CloudFlare ", "cloudflare"),
])
def test_proxy_confiavel_padrao_e_nenhum(valor, esperado):
    from app.config import proxy_confiavel
    assert proxy_confiavel(valor) == esperado


@pytest.mark.parametrize("valor", ["cloudfare", "x-forwarded-for", "todos", "1"])
def test_proxy_confiavel_com_erro_de_digitacao_nao_sobe(valor):
    # erro de digitação não vira "nenhum" calado: pelo túnel, isso juntaria
    # todos os consultores numa conta só do limite de login
    from app.config import proxy_confiavel
    with pytest.raises(RuntimeError, match="PROXY_CONFIAVEL"):
        proxy_confiavel(valor)


def test_proxy_confiavel_vem_do_env():
    env = {**os.environ, "SECRET_KEY": "qualquer"}
    codigo = "from app.config import PROXY_CONFIAVEL as p; print(p)"
    r = subprocess.run([sys.executable, "-c", codigo], cwd=BACKEND, capture_output=True, text=True,
                       timeout=60, env={**env, "PROXY_CONFIAVEL": "cloudflare"})
    assert r.stdout.strip() == "cloudflare", r.stderr
    r = subprocess.run([sys.executable, "-c", codigo], cwd=BACKEND, capture_output=True, text=True,
                       timeout=60, env={**env, "PROXY_CONFIAVEL": "cloudfare"})
    assert r.returncode != 0 and "PROXY_CONFIAVEL" in r.stderr
    exemplo = (RAIZ / ".env.example").read_text(encoding="utf-8")
    assert "PROXY_CONFIAVEL=nenhum" in exemplo.splitlines()


def test_uvicorn_sobe_sem_ler_x_forwarded_for():
    # O uvicorn 0.40 vem com --proxy-headers ligado e confia em 127.0.0.1: de
    # lá (o túnel, o navegador do servidor) ele troca o IP da conexão pelo
    # X-Forwarded-For ANTES do app ver a requisição — e o modo "nenhum" leria
    # o cabeçalho sem saber. Toda subida da API desliga isso.
    subidas = [(bat.name, l) for bat in sorted(WEB.glob("*.bat")) + sorted(RAIZ.glob("*.bat"))
               for l in _linhas_que_rodam(bat) if "uvicorn app.main:app" in l]
    assert {nome for nome, _ in subidas} == {"iniciar_rapido.bat", "start_local.bat"}
    for nome, linha in subidas:
        assert "--no-proxy-headers" in linha, (nome, linha)
        assert "forwarded-allow-ips" not in linha, (nome, linha)


# ── 6. /api/health ──────────────────────────────────────────────────────────

def test_health_anonimo_so_status_e_admin_com_detalhes(cliente, mapa_isolado, monkeypatch):
    from app import main
    monkeypatch.setattr(main.app.state, "backend", SimpleNamespace(db=mapa_isolado), raising=False)
    monkeypatch.setattr(main, "_status_backup", lambda: {"status": "ok"})
    assert cliente.get("/api/health").json() == {"status": "ok"}
    assert cliente.get("/api/health", headers=_auth("lixo")).json() == {"status": "ok"}
    assert cliente.get("/api/health", headers=_auth(_token("ANA"))).json() == {"status": "ok"}
    assert cliente.get("/api/health", headers=_auth(_token("CHEFE2"))).json() == {"status": "ok"}  # troca pendente
    admin = cliente.get("/api/health", headers=_auth(_token("CHEFE"))).json()
    assert admin["status"] == "ok"
    assert {"vendas", "contratos", "db_mb", "backup", "version", "db"} <= set(admin)


def test_health_mostra_a_atualizacao_e_o_arquivo_que_travou_so_ao_admin(
        cliente, mapa_isolado, monkeypatch, tmp_path):
    from app import main
    monkeypatch.setattr(main.app.state, "backend", SimpleNamespace(db=mapa_isolado), raising=False)
    monkeypatch.setattr(main, "_status_backup", lambda: {"status": "ok"})
    status = tmp_path / "atualizacao_codigo.json"
    monkeypatch.setattr(main, "_STATUS_ATUALIZACAO", status)

    def admin():
        return cliente.get("/api/health", headers=_auth(_token("CHEFE"))).json()

    assert admin()["atualizacao"] == {"resultado": "sem_dados"}
    status.write_text(json.dumps({
        "quando": "2026-12-07T18:30:51", "resultado": "alterado", "arquivos": ["web/x.py"],
        "aviso": "atualizacao automatica PULADA: arquivo do codigo alterado nesta pasta: web/x.py"}),
        encoding="utf-8")
    a = admin()
    assert a["atualizacao"]["arquivos"] == ["web/x.py"] and "web/x.py" in a["atualizacao"]["aviso"]
    assert a["status"] == "ok"  # aviso da atualização não é banco nem backup fora do ar
    assert cliente.get("/api/health").json() == {"status": "ok"}
    assert cliente.get("/api/health", headers=_auth(_token("ANA"))).json() == {"status": "ok"}
    status.write_text("{quebrado", encoding="utf-8")
    assert admin()["atualizacao"]["resultado"] == "erro"


def test_aviso_de_atualizacao_pronta_so_para_admin_e_sem_nome_de_arquivo(
        cliente, mapa_isolado, monkeypatch, tmp_path):
    """10/12/2026: a thread de app/verificador_codigo.py registra se há versão nova no
    GitHub; a tela do admin lê em /api/meta/atualizacao e o health do admin repete.
    Consultor e anônimo não veem; nome de arquivo nunca sai."""
    from app import main, verificador_codigo
    monkeypatch.setattr(main.app.state, "backend", SimpleNamespace(db=mapa_isolado), raising=False)
    monkeypatch.setattr(main, "_status_backup", lambda: {"status": "ok"})
    arq = tmp_path / "atualizacao_disponivel.json"
    monkeypatch.setattr(verificador_codigo, "ARQUIVO", arq)

    def admin(rota="/api/meta/atualizacao"):
        return cliente.get(rota, headers=_auth(_token("CHEFE")))

    assert admin().json() == {"disponivel": False}            # sem arquivo: sem aviso
    arq.write_text(json.dumps({"disponivel": True, "commits": 2, "de": "abc1234",
                               "para": "def5678", "verificado_em": "2026-12-10T08:00:00"}),
                   encoding="utf-8")
    r = admin()
    assert r.status_code == 200
    assert r.json() == {"disponivel": True, "commits": 2, "verificado_em": "2026-12-10T08:00:00"}
    assert admin("/api/health").json()["atualizacao_disponivel"]["commits"] == 2
    # consultor e anônimo
    assert cliente.get("/api/meta/atualizacao", headers=_auth(_token("ANA"))).status_code == 403
    assert cliente.get("/api/meta/atualizacao").status_code in (401, 403)
    assert "atualizacao_disponivel" not in cliente.get("/api/health").json()
    assert "atualizacao_disponivel" not in cliente.get(
        "/api/health", headers=_auth(_token("ANA"))).json()


# ── 8. token de teste ───────────────────────────────────────────────────────

def test_token_de_teste_vale_ate_15_min_e_nao_se_renova(cliente):
    from app.security import decode_token, token_de_teste
    with pytest.raises(ValueError):
        token_de_teste({"username": "CHEFE", "senha_versao": 0}, 16)
    t = token_de_teste({"username": "CHEFE", "senha_versao": 0}, 15)
    p = decode_token(t)
    assert p["exp"] - p["login_em"] <= 15 * 60 and p["teste"] == 1
    assert cliente.get("/api/auth/me", headers=_auth(t)).status_code == 200
    r = cliente.post("/api/auth/refresh", headers=_auth(t))
    assert r.status_code == 403


def _script(banco, cwd, *args, entrada=""):
    from app import config
    env = {**os.environ, "SECRET_KEY": config.SECRET_KEY, "WEB_DB_PATH": str(banco),
           "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(RAIZ / "scripts" / "token_teste.py"), *args],
                          input=entrada, capture_output=True, text=True, encoding="utf-8",
                          env=env, cwd=cwd, timeout=120)


def test_script_sem_confirmacao_nao_gera_token(usuarios, tmp_path):
    r = _script(usuarios, tmp_path, "CHEFE", entrada="sim\n")
    assert r.returncode == 1 and r.stdout == ""
    assert _script(usuarios, tmp_path, "CHEFE", "--minutos", "16", entrada="CHEFE\n").returncode == 2


def test_script_gera_token_curto_sem_gravar_nada(usuarios, tmp_path):
    from app.deps import usuario_do_token
    from app.security import decode_token
    pasta = tmp_path / "cwd"
    pasta.mkdir()
    antes = usuarios.read_bytes()
    r = _script(usuarios, pasta, "CHEFE", entrada="CHEFE\n")
    assert r.returncode == 0, r.stderr
    token = r.stdout.strip()
    assert "\n" not in token and token.count(".") == 2  # só o token no stdout
    p = decode_token(token)
    assert p["sub"] == "CHEFE" and p["teste"] == 1 and p["exp"] - time.time() <= 15 * 60
    assert usuario_do_token(token)["username"] == "CHEFE"
    assert list(pasta.iterdir()) == [] and usuarios.read_bytes() == antes


def test_script_gera_token_que_vale_depois_de_um_sair(usuarios, tmp_path):
    # CORRIGIDO em 07/12/2026 (Fase 4A-2, item e): o script lia só a
    # senha_versao e punha ss=0 no token. Depois de um "Sair" do usuário
    # (sessao_versao=1), o token nascia recusado (401) — foi o que impediu
    # conferir o health de admin depois do push da Fase 4 A.
    from app.deps import usuario_do_token
    from app.models.user import encerrar_sessoes
    from app.security import decode_token
    encerrar_sessoes("CHEFE")
    r = _script(usuarios, tmp_path, "CHEFE", entrada="CHEFE\n")
    assert r.returncode == 0, r.stderr
    token = r.stdout.strip()
    assert decode_token(token)["ss"] == 1
    assert usuario_do_token(token)["username"] == "CHEFE"


def test_script_invalidar_derruba_os_tokens_do_usuario(usuarios, tmp_path):
    from app.deps import usuario_do_token
    t = _token("CHEFE")
    assert usuario_do_token(t)
    assert _script(usuarios, tmp_path, "CHEFE", "--invalidar", entrada="nao\n").returncode == 1
    assert usuario_do_token(t)
    r = _script(usuarios, tmp_path, "CHEFE", "--invalidar", entrada="CHEFE\n")
    assert r.returncode == 0, r.stderr
    assert usuario_do_token(t) is None


# ── 9. Fase 3B (item e): endereço relativo e Outlook só do admin ────────────
# Pelo túnel, "localhost" é o computador do consultor: um endereço fixo da API
# no código da tela só funcionava no próprio servidor.
FRONT = WEB / "frontend"


def test_tela_nao_tem_endereco_fixo_da_api():
    achados = [f"{arq.relative_to(FRONT).as_posix()}:{n}"
               for arq in sorted((FRONT / "src").rglob("*")) if arq.suffix in (".js", ".jsx")
               for n, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1)
               if re.search(r"localhost:8000|127\.0\.0\.1:8000", linha)]
    assert achados == []


def test_proxy_do_vite_aponta_para_onde_a_api_escuta():
    # a API escuta só em 127.0.0.1; "localhost" pode resolver para ::1 (IPv6)
    vite = (FRONT / "vite.config.js").read_text(encoding="utf-8")
    assert "target: 'http://127.0.0.1:8000'" in vite
    assert "localhost:8000" not in vite


def test_importacao_do_outlook_so_aparece_para_admin():
    reservas = (FRONT / "src" / "pages" / "ReservasPage.jsx").read_text(encoding="utf-8")
    assert "{isAdmin && outlookDisponivel === true && (" in reservas
    relatorio = (FRONT / "src" / "pages" / "RelatorioPage.jsx").read_text(encoding="utf-8")
    assert "{isAdmin && outlookDisp && (" in relatorio
    consulta = relatorio.index("api.get('/reservas/outlook_disponivel')")
    assert "if (isAdmin) {" in relatorio[consulta - 300:consulta]


@pytest.mark.parametrize("metodo, url", [("POST", "/api/reservas/importar_outlook"),
                                         ("GET", "/api/reservas/outlook_disponivel")])
def test_outlook_de_reservas_e_403_para_consultor(cliente, metodo, url):
    # ACEITE da Fase 3B (e). O 403 sai antes do corpo da rota: com admin,
    # este teste abriria o Outlook desta máquina (COM) — por isso só consultor.
    r = cliente.request(metodo, url, headers=_auth(_token("ANA")))
    assert r.status_code == 403
    assert r.json()["detail"] == "Acesso restrito a administradores."
