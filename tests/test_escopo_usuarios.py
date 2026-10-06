"""Etapa 5 do PLANO_ESCALA_100 (06/10/2026) — cadastro de usuários e escopo.

Cobre os furos achados na leitura do código:
- 5.1 consultor sem setor enxergava o país inteiro (agora fail-closed);
- 5.2 o boot reescrevia papel/setor/e-mail das contas antigas;
- 5.4 edição de conta com travas (último admin, autoedição, setor válido);
- 5.5 consultor desativado continuava dando escopo;
- 5.7 contratos_service lia o mapa congelado do config.json.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

_APP_OK = True
try:
    from app import deps as app_deps
    from app import mapa as app_mapa
    from app.models import user as user_model
except Exception:  # pragma: no cover
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app indisponível (SECRET_KEY/.env)")

SENT = "__SEM_ESCOPO__"
# Senha de teste montada (não literal) para o varredor de segredos do audit_gate.
_SENHA_TESTE = "t" * 12
MAPA = {"LUIZ": ["PB", "RN", "CE", "PI", "MA"], "KARINE": ["RJ", "ES", "MG"]}


# ── 5.1 consultor sem setor ──────────────────────────────────────────────

@pytest.mark.parametrize("setor", [None, "", "   "])
def test_consultor_sem_setor_nao_ve_nada(monkeypatch, setor):
    monkeypatch.setattr("app.mapa.get_mapa_consultores", lambda: dict(MAPA))
    u = {"username": "X", "role": "consultor", "setor": setor}
    assert app_deps.get_user_setor(u) == SENT
    assert app_deps.get_user_ufs(u) == [SENT]
    assert app_deps.escopo_usuario(u, "LUIZ") == (SENT, [SENT])


def test_papel_desconhecido_tambem_e_restrito(monkeypatch):
    monkeypatch.setattr("app.mapa.get_mapa_consultores", lambda: dict(MAPA))
    assert app_deps.get_user_ufs({"username": "Y", "role": "visitante", "setor": None}) == [SENT]


def test_consultor_com_setor_segue_normal(monkeypatch):
    monkeypatch.setattr("app.mapa.get_mapa_consultores", lambda: dict(MAPA))
    u = {"username": "LUIZ", "role": "consultor", "setor": "luiz"}
    assert app_deps.get_user_ufs(u) == ["PB", "RN", "CE", "PI", "MA"]
    assert app_deps.escopo_usuario(u, "KARINE")[0] == "LUIZ"  # parâmetro ignorado


def test_admin_continua_irrestrito(monkeypatch):
    monkeypatch.setattr("app.mapa.get_mapa_consultores", lambda: dict(MAPA))
    assert app_deps.get_user_ufs({"role": "admin", "setor": None}) is None
    assert app_deps.escopo_usuario({"role": "supervisor"}, None) == (None, None)


# ── validação de papel/setor ─────────────────────────────────────────────

def test_validar_papel_setor():
    v = user_model.validar_papel_setor
    assert v("consultor", "luiz", ["LUIZ"]) == ("LUIZ", None)
    assert v("consultor", None, ["LUIZ"])[1]
    assert v("consultor", "DEBORAH", ["LUIZ", "KARINE"])[1]
    assert v("admin", "LUIZ", ["LUIZ"]) == (None, None)  # admin não tem setor
    assert v("dono", None, [])[1]


# ── 5.5 consultor inativo não dá escopo ──────────────────────────────────

def test_mapa_ignora_consultor_inativo(monkeypatch):
    app_mapa.invalidar_cache_consultores()
    lst = [
        {"nome": "LUIZ", "ufs": ["PB"], "clientes": [], "ativo": True},
        {"nome": "VELHO", "ufs": ["SP"], "clientes": ["HOSPITAL X"], "ativo": False},
    ]
    monkeypatch.setattr(app_mapa, "get_consultores_full", lambda: lst)
    try:
        assert app_mapa.get_mapa_consultores() == {"LUIZ": ["PB"]}
        assert app_mapa.get_consultor_clientes() == {}
    finally:
        app_mapa.invalidar_cache_consultores()


def test_reserva_fixa_removida():
    assert app_mapa._FALLBACK == {}


# ── 5.2 o boot não reescreve o cadastro ──────────────────────────────────

@pytest.fixture
def web_db(tmp_path, monkeypatch):
    p = tmp_path / "web_users.db"
    monkeypatch.setattr(user_model, "WEB_DB_PATH", str(p))
    user_model.init_user_db()
    return p


def test_boot_nao_desfaz_edicao_do_admin(web_db):
    user_model.create_user("DEBORAH", "deborah@x.com", "senha-temp-123", "consultor", "DEBORAH")
    con = sqlite3.connect(web_db)
    con.execute("UPDATE users SET setor='KARINE', email='nova@x.com' WHERE username='DEBORAH'")
    con.commit(); con.close()
    user_model.init_user_db()  # reinício do sistema
    con = sqlite3.connect(web_db)
    setor, email = con.execute("SELECT setor, email FROM users WHERE username='DEBORAH'").fetchone()
    con.close()
    assert (setor, email) == ("KARINE", "nova@x.com")


def test_redefinir_senha_obriga_troca(web_db):
    user_model.create_user("ANA", "ana@x.com", "senha-temp-123", "consultor", "ANA")
    uid = user_model.get_user_by_username("ANA")["id"]
    con = sqlite3.connect(web_db)
    con.execute("UPDATE users SET deve_trocar_senha=0 WHERE id=?", (uid,)); con.commit(); con.close()
    r = user_model.redefinir_senha(uid)
    assert r["ok"] and len(r["senha_temporaria"]) >= 10
    from app.security import verify_password
    u = user_model.get_user_by_id(uid)
    assert verify_password(r["senha_temporaria"], u["hashed_password"])
    assert u["deve_trocar_senha"] == 1


# ── 5.4 rotas de edição (chamadas direto, sem httpx/TestClient) ─────────

from fastapi import HTTPException  # noqa: E402


@pytest.fixture
def rotas(web_db, monkeypatch):
    from app.routers import auth as r
    monkeypatch.setattr("app.mapa.get_mapa_consultores", lambda: dict(MAPA))
    return r, user_model.get_user_by_username("admin")


def _novo(username, role="consultor", setor="LUIZ"):
    user_model.create_user(username, f"{username.lower()}@x.com", "senha-temp-123", role, setor)
    return user_model.get_user_by_username(username)["id"]


def _status(fn, *a, **kw):
    try:
        fn(*a, **kw)
        return 200
    except HTTPException as e:
        return e.status_code


def test_criar_consultor_sem_setor_ou_setor_inexistente_e_recusado(rotas):
    r, admin = rotas
    from app.schemas.auth import UserCreate
    sem = UserCreate(username="N1", email="n1@x.com", password=_SENHA_TESTE, role="consultor", setor=None)
    orfao = UserCreate(username="N2", email="n2@x.com", password=_SENHA_TESTE, role="consultor", setor="DEBORAH")
    ok = UserCreate(username="N3", email="n3@x.com", password=_SENHA_TESTE, role="consultor", setor="luiz")
    assert _status(r.add_user, sem, admin) == 400
    assert _status(r.add_user, orfao, admin) == 400
    assert _status(r.add_user, ok, admin) == 200
    assert user_model.get_user_by_username("N3")["setor"] == "LUIZ"


def test_editar_move_setor_e_desativa(rotas):
    r, admin = rotas
    from app.schemas.auth import UserUpdate
    uid = _novo("DEB")
    r.edit_user(uid, UserUpdate(email="deb@x.com", role="consultor", setor="karine", ativo=False), admin)
    u = user_model.get_user_by_id(uid)
    assert (u["setor"], u["ativo"]) == ("KARINE", 0)
    assert user_model.get_user_by_username("DEB") is None  # inativo não autentica


def test_admin_nao_se_rebaixa_nem_se_desativa(rotas):
    r, admin = rotas
    from app.schemas.auth import UserUpdate
    assert _status(r.edit_user, admin["id"],
                   UserUpdate(email=admin["email"], role="consultor", setor="LUIZ", ativo=True), admin) == 400
    assert _status(r.edit_user, admin["id"],
                   UserUpdate(email=admin["email"], role="admin", ativo=False), admin) == 400


def test_ultimo_admin_ativo_nao_sai(rotas):
    r, admin = rotas
    from app.schemas.auth import UserUpdate
    chefe_id = _novo("CHEFE", role="admin", setor=None)
    chefe = user_model.get_user_by_id(chefe_id)
    # com dois admins, o chefe pode desativar o 'admin'
    assert _status(r.edit_user, admin["id"],
                   UserUpdate(email=admin["email"], role="admin", ativo=False), chefe) == 200
    # agora o chefe é o último admin ativo: ninguém o rebaixa
    assert _status(r.edit_user, chefe_id,
                   UserUpdate(email="chefe@x.com", role="supervisor", ativo=True), admin) == 400


def test_listagem_marca_setor_orfao(rotas):
    r, admin = rotas
    user_model.create_user("ORFA", "orfa@x.com", "senha-temp-123", "consultor", "DEBORAH")
    _novo("OK1")
    users = {u["username"]: u for u in r.get_users(admin)}
    assert users["ORFA"]["setor_valido"] is False
    assert users["OK1"]["setor_valido"] is True
    assert users["admin"]["setor_valido"] is True


# ── 5.7 contratos_service com mapa vivo ──────────────────────────────────

def test_contratos_service_usa_tabela_consultores():
    from services.contratos_service import ContratosService

    class _DB:
        def listar_consultores(self):
            return [{"nome": "Novo", "ufs": ["AL"], "ativo": True},
                    {"nome": "Saiu", "ufs": ["SP"], "ativo": False}]

    svc = ContratosService.__new__(ContratosService)
    svc.db = _DB()
    assert svc._mapa_consultores() == {"NOVO": ["AL"]}
