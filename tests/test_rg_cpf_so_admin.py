"""RG e CPF do signatário só para o admin (Fase 4A-2, item c, 07/12/2026).

O RG e o CPF de quem assina o Ofício de Suspensão ficam no config.json
("notificante" → "suspensao", tela Configurações → Template Notificação).
Duas rotas os leem:

- GET /api/config/ (a tela de Configurações): já era só do admin
  (`require_admin`); estes testes travam isso.
- POST /api/titulos/notificacao-extrajudicial/gerar: qualquer usuário logado
  gera o .docx para os clientes do seu setor, e o ofício de suspensão saía com
  "RG … / CPF …" na assinatura. Agora, para consultor e supervisor, sai com
  nome e cargo, sem os documentos; o do admin sai completo.
"""
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.deps import get_backend, get_current_user
from app.main import app

RG = "11.222.333-4"
CPF = "555.666.777-88"
NOME = "FULANA SIGNATARIA"

ADMIN = {"username": "CHEFE", "role": "admin", "setor": None}
SUPERVISOR = {"username": "Edir", "role": "supervisor", "setor": None}
CONSULTOR = {"username": "teste", "role": "consultor", "setor": "CONSULTOR_TESTE"}


def _notificante():
    return {
        "razao_social": "EMPRESA TESTE LTDA", "cnpj": "00.000.000/0001-00", "endereco": "Rua Teste, 1",
        "cidade_origem": "São Paulo", "uf_origem": "SP", "prazo_dias_uteis": 5, "textos": {},
        "suspensao": {"textos": {}, "telefone": "", "email": "", "signatario_nome": NOME,
                      "signatario_cargo": "Diretora", "signatario_rg": RG, "signatario_cpf": CPF,
                      "dias_14133": 60, "dias_8666": 90, "prazo_horas": 72},
    }


@pytest.fixture
def cliente_http(mapa_isolado, monkeypatch, tmp_path):
    import config
    from app import mapa
    from app.routers import config as rota_config
    from config import settings
    monkeypatch.setattr(config, "get_config_notificante", _notificante)    # a rota de títulos
    monkeypatch.setattr(settings, "get_config_notificante", _notificante)  # a de Configurações
    arquivo = tmp_path / "config.json"
    arquivo.write_text(json.dumps({"email": {"alvo": "conta@exemplo.com.br"}}), encoding="utf-8")
    monkeypatch.setattr(rota_config, "_CONFIG_PATH", arquivo)
    monkeypatch.setattr(mapa, "_mapacache", None)
    # nome que o config.json não tem: o banco novo já nasce com os consultores dele
    assert mapa_isolado.criar_consultor("CONSULTOR_TESTE", ufs=["SP"], clientes=[])["ok"]
    app.dependency_overrides[get_backend] = lambda: SimpleNamespace(db=mapa_isolado)
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_backend, None)
        app.dependency_overrides.pop(get_current_user, None)


def _como(usuario):
    app.dependency_overrides[get_current_user] = lambda: dict(usuario)


@pytest.mark.parametrize("usuario", [CONSULTOR, SUPERVISOR], ids=["consultor", "supervisor"])
def test_configuracoes_negadas_a_consultor_e_supervisor(cliente_http, usuario):
    _como(usuario)
    r = cliente_http.get("/api/config/")
    assert r.status_code == 403
    assert RG not in r.text and CPF not in r.text


def test_configuracoes_completas_para_o_admin(cliente_http):
    _como(ADMIN)
    r = cliente_http.get("/api/config/")
    assert r.status_code == 200
    susp = r.json()["notificante"]["suspensao"]
    assert (susp["signatario_rg"], susp["signatario_cpf"]) == (RG, CPF)


def _oficio_de_suspensao(cliente_http):
    corpo = {"tipo": "suspensao", "cliente": "PREFEITURA TESTE", "uf": "SP",
             "titulos": [{"titulo": "123", "valor": 100.0}]}
    r = cliente_http.post("/api/titulos/notificacao-extrajudicial/gerar", json=corpo)
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:   # corpo, cabeçalho e rodapé do .docx
        return "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml"))


@pytest.mark.parametrize("usuario", [CONSULTOR, SUPERVISOR], ids=["consultor", "supervisor"])
def test_oficio_de_consultor_e_supervisor_sai_sem_rg_e_cpf(cliente_http, usuario):
    _como(usuario)
    xml = _oficio_de_suspensao(cliente_http)
    assert NOME in xml and "Diretora" in xml   # a assinatura continua: nome e cargo
    assert RG not in xml and CPF not in xml


def test_oficio_do_admin_sai_com_rg_e_cpf(cliente_http):
    _como(ADMIN)
    assert f"RG {RG} / CPF {CPF}" in _oficio_de_suspensao(cliente_http)
