"""Padrões neutros no código (Fase 4A-2, item d, 07/12/2026).

Os e-mails e domínios da empresa saíram dos valores padrão do código: os reais
ficam só no config.json local (fora do git desde a Fase 4 A). Sem esses campos
no config.json, o sistema continua de pé:
- as configurações vêm em branco (a tela abre com os campos vazios);
- o ofício de suspensão sai sem a linha "E-mail:" vazia;
- as importações do Outlook param e avisam que a conta não está configurada.
  Antes, com o e-mail vazio, o `nome.endswith("")` da busca da conta casava
  com QUALQUER pasta, e a importação seguiria na primeira conta do Outlook,
  em silêncio.
"""
import io
import re
import sys
import types
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[1]
DA_EMPRESA = re.compile(r"@(oncoprod|gruposc)\.com", re.IGNORECASE)
ARQUIVOS = ["config/settings.py", "web/backend/app/routers/config.py", "services/outlook_service.py",
            "web/frontend/src/pages/ConfiguracoesPage.jsx"]


def test_padroes_do_codigo_sem_email_nem_dominio_da_empresa():
    achados = [f"{rel}:{n}" for rel in ARQUIVOS
               for n, linha in enumerate((RAIZ / rel).read_text(encoding="utf-8").splitlines(), 1)
               if DA_EMPRESA.search(linha)]
    assert achados == []


@pytest.fixture
def config_sem_os_campos(monkeypatch):
    from config import settings
    for var in ("EMAIL_ALVO", "EMAIL_COBRANCA", "SUSP_EMAIL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(settings, "CONFIG", {})
    monkeypatch.setattr(settings, "carregar_config", lambda: {})
    return settings


def test_sem_os_campos_no_config_os_emails_ficam_vazios(config_sem_os_campos):
    email = config_sem_os_campos.get_config_email()
    assert (email["alvo"], email["email_cobranca"]) == ("", "")
    assert config_sem_os_campos.get_config_suspensao()["email"] == ""


def test_tela_de_configuracoes_abre_sem_os_campos(config_sem_os_campos, mapa_isolado, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.deps import get_backend, get_current_user
    from app.main import app
    from app.routers import config as rota_config
    arquivo = tmp_path / "config.json"
    arquivo.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(rota_config, "_CONFIG_PATH", arquivo)
    app.dependency_overrides[get_backend] = lambda: SimpleNamespace(db=mapa_isolado)
    app.dependency_overrides[get_current_user] = lambda: {"username": "CHEFE", "role": "admin"}
    try:
        r = TestClient(app).get("/api/config/")
    finally:
        app.dependency_overrides.pop(get_backend, None)
        app.dependency_overrides.pop(get_current_user, None)
    assert r.status_code == 200
    d = r.json()
    assert (d["email"]["alvo"], d["email"]["email_cobranca"]) == ("", "")
    assert d["bloquear_dominios"] == []
    assert d["notificante"]["suspensao"]["email"] == ""


def _xml_do_oficio(email):
    from services.notificacao_service import gerar_docx_suspensao
    dados = {"cliente": "PREFEITURA TESTE", "uf": "SP", "titulos": [], "produtos_retidos": [],
             "valor_total": 0, "notificante": {"razao_social": "EMPRESA TESTE"},
             "suspensao": {"telefone": "(11) 0000-0000", "email": email, "textos": {}}}
    with zipfile.ZipFile(io.BytesIO(gerar_docx_suspensao(dados))) as z:   # corpo, cabeçalho e rodapé
        return "".join(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xml"))


def test_oficio_sem_email_configurado_nao_imprime_linha_vazia():
    assert "E-mail:" not in _xml_do_oficio("")
    assert "E-mail: licitacoes@exemplo.com.br" in _xml_do_oficio("licitacoes@exemplo.com.br")


class _Pasta:
    def __init__(self, nome, filhas=()):
        self.Name = nome
        self.Folders = list(filhas)


@pytest.fixture
def outlook_com_outra_conta(monkeypatch, tmp_path):
    """Outlook falso com UMA conta, que não é a configurada (o e-mail ficou vazio)."""
    mapi = SimpleNamespace(Folders=[_Pasta("outra.conta@empresa.com.br", [_Pasta("Job Diário")])])
    cliente = types.ModuleType("win32com.client")
    cliente.Dispatch = lambda nome: SimpleNamespace(GetNamespace=lambda _: mapi)
    pacote = types.ModuleType("win32com")
    pacote.client = cliente
    monkeypatch.setitem(sys.modules, "win32com", pacote)
    monkeypatch.setitem(sys.modules, "win32com.client", cliente)
    from services import outlook_service
    monkeypatch.setattr(outlook_service, "EMAIL_ALVO", "")
    monkeypatch.setitem(outlook_service.CAMINHOS, "TEMP", tmp_path)
    return outlook_service.OutlookService(None, None)


def test_titulos_do_outlook_sem_conta_configurada_avisam(outlook_com_outra_conta):
    caminho, data, erro = outlook_com_outra_conta.buscar_titulos_csv_outlook()
    assert caminho is None and "não configurado" in erro


def test_todos_os_titulos_do_outlook_sem_conta_configurada_avisam(outlook_com_outra_conta):
    lista, erro = outlook_com_outra_conta.buscar_todos_titulos_csv_outlook()
    assert lista == [] and "não configurado" in erro


def test_reservas_do_outlook_sem_conta_configurada_avisam(outlook_com_outra_conta):
    msg = outlook_com_outra_conta.processar_outlook(lambda m: None, "01/12/2026", substituir=True)
    assert "não configurado" in msg
