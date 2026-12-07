"""Fase 2 da rodada de 07/12/2026 (item 6 dos riscos): importação e cache.

- gravação que falha no upload manual de vendas devolve erro e NÃO marca a
  data da importação;
- passo único depois de toda importação de vendas: data + reagregar o resumo
  + limpar os caches (o upload manual não reagregava);
- o cache com validade (`cache.set(…, ttl)`) vence de verdade;
- `cache_reservas` recriada com o mesmo número de linhas muda a assinatura;
- arquivo do Outlook que não pôde ser lido vira aviso (⚠), não silêncio;
- rotação do backup em 14, sem contar os `backup_antes_*`.
"""
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.deps import get_backend, require_admin
from app.main import app
from services import utils as svc_utils


# ---------------------------------------------------------------- vendas
class _FakeDB:
    def __init__(self, grava_ok=True):
        self.grava_ok = grava_ok
        self.meta = {}
        self.reagregou = 0

    def inserir_vendas(self, df):
        if not self.grava_ok:
            return False, "database is locked"
        return True, f"{len(df)} novos registros importados."

    def set_meta(self, chave, valor):
        self.meta[chave] = valor

    def reagregar_vendas(self):
        self.reagregou += 1
        return {"total": 7}


class _FakeBackend:
    def __init__(self, grava_ok=True):
        self.db = _FakeDB(grava_ok)


def _csv_vendas() -> bytes:
    p = svc_utils.PISTAS_COLUNAS_VENDAS
    nomes = [p[k][0] for k in ("data", "produto", "laboratorio", "quantidade", "valor", "cliente", "uf", "nf")]
    linha = ["01/12/2026", "KEYTRUDA 100MG", "MSD", "2", "1000,00", "SES PB", "PB", "123"]
    return (";".join(nomes) + "\n" + ";".join(linha) + "\n").encode("utf-8")


@pytest.fixture
def upload():
    def _enviar(grava_ok):
        fake = _FakeBackend(grava_ok)
        app.dependency_overrides[require_admin] = lambda: {"role": "admin", "username": "admin"}
        app.dependency_overrides[get_backend] = lambda: fake
        r = TestClient(app).post("/api/importar/vendas",
                                 files={"file": ("vendas.csv", _csv_vendas(), "text/csv")})
        return r, fake
    yield _enviar
    app.dependency_overrides.pop(require_admin, None)
    app.dependency_overrides.pop(get_backend, None)


def test_gravacao_que_falha_da_erro_e_nao_marca_a_data(upload):
    r, fake = upload(grava_ok=False)
    assert r.status_code >= 400, r.text
    assert "vendas_ultima_importacao" not in fake.db.meta
    assert fake.db.reagregou == 0


def test_upload_manual_reagrega_e_limpa_o_cache(upload):
    from app.cache import cache
    cache.set("dashboard:teste", {"total": 1}, 300)
    r, fake = upload(grava_ok=True)
    assert r.status_code == 200, r.text
    assert fake.db.meta.get("vendas_ultima_importacao")
    assert fake.db.reagregou == 1, "o upload manual precisa reagregar o resumo de vendas"
    assert cache.get("dashboard:teste") is None, "o cache do dashboard precisa ser limpo"


def test_todas_as_importacoes_de_vendas_usam_o_mesmo_passo():
    """Upload manual e as duas importações SSE (MobileLink e Onco+) chamam o mesmo passo."""
    from app.routers import importar, vendas
    raiz = Path(vendas.__file__).parent
    assert (raiz / "importar.py").read_text(encoding="utf-8").count("pos_importacao_vendas(") == 1
    assert (raiz / "vendas.py").read_text(encoding="utf-8").count("pos_importacao_vendas(backend, callback_status)") == 2
    assert callable(importar.pos_importacao_vendas)


def test_passo_unico_marca_data_reagrega_e_limpa(monkeypatch):
    from app.cache import cache
    from app.routers import vendas
    cache.set("x", 1, 300)
    fake = _FakeBackend()
    msgs = []
    res = vendas.pos_importacao_vendas(fake, msgs.append)
    assert fake.db.meta.get("vendas_ultima_importacao") == res["data_importacao"]
    assert fake.db.reagregou == 1 and res["agregado"] == {"total": 7}
    assert cache.get("x") is None
    assert msgs == ["Reconstruindo agregado de vendas...", "Agregado: 7 linhas"]


# ----------------------------------------------------------------- cache
def test_cache_com_validade_vence(monkeypatch):
    from app import cache as modulo
    c = modulo._TTLCache()
    agora = [1000.0]
    monkeypatch.setattr(modulo.time, "time", lambda: agora[0])
    c.set("k", "v", 300)
    agora[0] += 299
    assert c.get("k") == "v"
    agora[0] += 2
    assert c.get("k") is None, "passados 5 min, o valor tem de ser recalculado"


def test_decorator_ttl_continua_vencendo(monkeypatch):
    from app import cache as modulo
    c = modulo._TTLCache()
    agora = [1000.0]
    monkeypatch.setattr(modulo.time, "time", lambda: agora[0])
    chamadas = []

    class S:
        @c.ttl(seconds=10)
        def f(self, a):
            chamadas.append(a)
            return a * 2

    s = S()
    assert s.f(2) == 4 and s.f(2) == 4 and chamadas == [2]
    agora[0] += 11
    assert s.f(2) == 4 and chamadas == [2, 2]


# -------------------------------------------------------------- reservas
def test_reservas_recriadas_com_o_mesmo_numero_de_linhas_mostram_o_novo(db_vazio):
    from app.routers import reservas

    class _B:
        class contratos:
            db = db_vazio

    def base(status, qtd):
        return pd.DataFrame({"EMPENHO": ["1", "2"], "STATUS": [status, status], "QTD": [qtd, qtd]})

    assert db_vazio.salvar_dataframe(base("RESERVADO", "10"), "cache_reservas")[0]
    df = reservas._carregar_reservas(_B)
    assert list(df["STATUS"]) == ["RESERVADO", "RESERVADO"]
    assert db_vazio.salvar_dataframe(base("FATURADO", "3"), "cache_reservas")[0]
    df = reservas._carregar_reservas(_B)
    assert list(df["STATUS"]) == ["FATURADO", "FATURADO"]
    assert list(df["QTD"]) == ["3", "3"]


# --------------------------------------------------------------- Outlook
def test_arquivo_do_outlook_ilegivel_vira_aviso(tmp_path):
    from services.backend import BackendLogica

    arquivos = []
    for nome in ("a.csv", "b.csv"):
        p = tmp_path / nome
        p.write_text("x", encoding="utf-8")
        arquivos.append(str(p))
    lista = [(arquivos[0], datetime(2026, 12, 5, 8, 0)), (arquivos[1], datetime(2026, 12, 6, 8, 0))]

    class _Outlook:
        def buscar_todos_titulos_csv_outlook(self, callback_status=None, data_limite=None):
            return lista, None

    class _Titulos:
        meta = {}

        def get_meta(self, k):
            return self.meta.get(k)

        def set_meta(self, k, v):
            self.meta[k] = v

        def importar_csv(self, caminho, data_arquivo=None):
            if caminho.endswith("a.csv"):
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "byte inválido")
            return {"novos": 1, "atualizados": 0, "total_csv": 1}

    class _Self:
        outlook = _Outlook()
        titulos = _Titulos()

    msgs = []
    res = BackendLogica.importar_titulos_outlook(_Self(), callback_status=msgs.append, data_base_str="01/12/2026")
    avisos = [m for m in msgs if m.startswith("⚠")]
    assert avisos and "05/12/2026" in avisos[0] and "não lido" in avisos[0], msgs
    assert any("05/12/2026" in a and "não lido" in a for a in res.get("avisos", [])), res


# ---------------------------------------------------------------- backup
def test_rotacao_guarda_14_e_nao_conta_os_backup_antes(tmp_path, monkeypatch):
    import backup_auto
    assert backup_auto.MANTER_PADRAO == 14
    monkeypatch.setattr(backup_auto, "PASTA_BACKUP", tmp_path)
    datados = [tmp_path / f"backup_202612{d:02d}_080000.zip" for d in range(1, 17)]
    antes = [tmp_path / "backup_antes_melhorias_pncp_20261123_1606.zip",
             tmp_path / "backup_antes_info_extra_cnpj_20261207_103304.zip"]
    for p in datados + antes:
        p.write_bytes(b"zip")
    backup_auto.rotacionar(backup_auto.MANTER_PADRAO)
    restantes = sorted(p.name for p in tmp_path.glob("*.zip"))
    assert [p.name for p in datados[2:]] == [n for n in restantes if not n.startswith("backup_antes_")]
    assert all(p.exists() for p in antes), "backup_antes_* fica fora da rotação"


def test_planilha_de_reservas_do_outlook_nao_lida_vira_aviso():
    from services import outlook_service as o
    msgs, lista = [], []
    aviso = o.aviso_planilha_nao_lida(msgs.append, "05/12/2026", "reservas.xlsx",
                                      ValueError("arquivo corrompido"), lista)
    assert msgs == [f"⚠ {aviso}"] and lista == [aviso]
    for trecho in ("05/12/2026", "reservas.xlsx", "não lida", "corrompido"):
        assert trecho in aviso
    # os 3 jeitos de a planilha sumir em silêncio passam pelo aviso:
    # anexo não salvo, planilha ilegível e planilha sem cabeçalho EMPENHO
    fonte = Path(o.__file__).read_text(encoding="utf-8")
    import re
    assert len(re.findall(r"^\s+aviso_planilha_nao_lida\(callback_status, dt, fname", fonte, re.M)) == 3
