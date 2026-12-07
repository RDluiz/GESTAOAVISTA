"""Horário de Brasília na tela (Fase 2 da rodada de 07/12/2026, item extra).

O SQLite grava `CURRENT_TIMESTAMP` / `datetime('now')` em UTC e sem fuso no
texto: uma atualização feita às 10:43 em Brasília fica '2026-12-07 13:43:00'
no banco, e era isso que a tela mostrava. Os campos gravados pelo Python
(`datetime.now()`) já estão em Brasília e não passam pela conversão.

ACEITE (pedido do Luiz): uma atualização feita às 10:43 (horário de Brasília)
aparece como 10:43 na tela.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.deps import get_backend, get_current_user, require_admin
from app.main import app

BRASILIA = ZoneInfo("America/Sao_Paulo")
UTC_10H43 = "2026-12-07 13:43:00"   # o que o SQLite grava às 10:43 de Brasília


def _tela(valor) -> str:
    """Como a tela mostra data e hora: `String(v).slice(0, 16).replace('T', ' ')`
    (PncpTab, PncpNovidades, ConfiguracoesPage)."""
    return str(valor)[:16].replace("T", " ")


def _gravar(db, sql, params=()):
    conn = db.get_connection()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def fuso():
    from services import fuso as modulo
    return modulo


@pytest.fixture
def api(mapa_isolado):
    """Cliente da API com admin logado e o backend escolhido pelo teste."""
    admin = {"role": "admin", "username": "admin", "setor": None}

    def _cliente(backend):
        app.dependency_overrides[get_current_user] = lambda: admin
        app.dependency_overrides[require_admin] = lambda: admin
        app.dependency_overrides[get_backend] = lambda: backend
        return TestClient(app)
    yield _cliente
    for dep in (get_current_user, require_admin, get_backend):
        app.dependency_overrides.pop(dep, None)


# ------------------------------------------------------ a função única
@pytest.mark.parametrize("gravado, tela", [
    (UTC_10H43, "2026-12-07 10:43:00"),                        # CURRENT_TIMESTAMP
    ("2026-12-07T13:43:00", "2026-12-07T10:43:00"),            # mantém o separador
    ("2026-12-07 13:43", "2026-12-07 10:43"),                  # mantém a precisão
    ("2026-12-07 13:43:00.250000", "2026-12-07 10:43:00.250000"),
    ("2026-12-08 01:30:00", "2026-12-07 22:30:00"),            # 22:30 de Brasília ainda é dia 7
    ("2026-12-07T13:43:00Z", "2026-12-07T10:43:00"),           # fuso explícito: respeita
    ("2026-12-07T13:43:00+00:00", "2026-12-07T10:43:00"),
    ("2026-12-07T10:43:00-03:00", "2026-12-07T10:43:00"),
])
def test_utc_vira_horario_de_brasilia(fuso, gravado, tela):
    assert fuso.utc_para_brasilia(gravado) == tela


@pytest.mark.parametrize("valor", ["2026-12-07", "", None, "—", "nunca", "07/12/2026 13:43"])
def test_o_que_nao_e_data_e_hora_fica_igual(fuso, valor):
    assert fuso.utc_para_brasilia(valor) == valor


def test_datetime_e_coluna_do_pandas(fuso):
    assert fuso.utc_para_brasilia(datetime(2026, 12, 7, 13, 43)) == datetime(2026, 12, 7, 10, 43)
    assert pd.isna(fuso.utc_para_brasilia(float("nan")))
    datas = pd.to_datetime(pd.Series([UTC_10H43, None]))
    saida = fuso.serie_utc_para_brasilia(datas)
    assert str(saida.iloc[0]) == "2026-12-07 10:43:00" and pd.isna(saida.iloc[1])
    textos = list(fuso.serie_utc_para_brasilia(pd.Series([UTC_10H43, "2026-12-07", "", None])))
    assert textos[:3] == ["2026-12-07 10:43:00", "2026-12-07", ""] and textos[3] is None


def test_sem_tzdata_usa_menos_3_horas(fuso, monkeypatch):
    """Sem a base de fusos (Windows sem o pacote tzdata), -03:00 fixo: o Brasil
    não tem horário de verão desde 2019."""
    import zoneinfo

    def sem_base(nome):
        raise zoneinfo.ZoneInfoNotFoundError(nome)
    monkeypatch.setattr(zoneinfo, "ZoneInfo", sem_base)
    monkeypatch.setattr(fuso, "FUSO_BRASILIA", fuso._carregar_fuso())
    assert fuso.FUSO_BRASILIA.utcoffset(None) == timedelta(hours=-3)
    assert fuso.utc_para_brasilia(UTC_10H43) == "2026-12-07 10:43:00"


# ------------------------------------------------------------------ PNCP
@pytest.fixture
def pncp_varrido_as_10h43(mapa_isolado):
    """Um achado gravado como a varredura grava: data_varredura e
    primeira_vez_em por CURRENT_TIMESTAMP (UTC), às 10:43 de Brasília."""
    _gravar(mapa_isolado,
            "INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, numero_controle, "
            "numero_item, uf_cliente, data_varredura, primeira_vez_em, visto) "
            "VALUES ('08778268000160', 'PEMBROLIZUMABE', 'X-1', 1, 'PB', ?, ?, 0)",
            (UTC_10H43, UTC_10H43))

    class _Backend:
        db = mapa_isolado
    return _Backend()


def test_aceite_varredura_das_10h43_aparece_10h43_na_tela(api, pncp_varrido_as_10h43):
    """ACEITE: 'Última varredura' da aba PNCP (/resumo) e de Configurações (/dados)."""
    c = api(pncp_varrido_as_10h43)
    for rota in ("/api/pncp/resumo", "/api/pncp/dados"):
        r = c.get(rota)
        assert r.status_code == 200, r.text
        assert _tela(r.json()["ultima_varredura"]) == "2026-12-07 10:43", (rota, r.json())


def test_novidades_e_orgaos_monitorados_na_hora_de_brasilia(api, pncp_varrido_as_10h43):
    c = api(pncp_varrido_as_10h43)
    novidades = c.get("/api/pncp/novidades").json()["novidades"]
    assert _tela(novidades[0]["primeira_vez_em"]) == "2026-12-07 10:43"   # "Detectado em"
    orgaos = c.get("/api/pncp/monitor").json()["orgaos"]
    assert _tela(orgaos[0]["ultima_varredura"]) == "2026-12-07 10:43"


def test_flag_do_contrato_mostra_o_dia_de_brasilia():
    """Cartão do contrato: '(dd/mm/aaaa)' da última varredura, pela cópia leve
    das flags (`flags_leves`, guardada já pronta em memória)."""
    from services import pncp_service
    leve = pncp_service.flags_leves(
        {"k": {"status": "NOSSO", "data_varredura": "2026-12-08 01:30:00"}})
    assert leve["k"]["data_varredura"] == "2026-12-07 22:30:00"


# ---------------------------------------------------- ajustes de estoque
def _backend_ajustes(db):
    class _B:
        carregar_ajustes_estoque = staticmethod(db.carregar_ajustes_estoque)
    return _B()


def test_aceite_ajuste_feito_agora_aparece_com_a_hora_de_brasilia(api, mapa_isolado):
    """ACEITE com o relógio de verdade: o ajuste é gravado pelo DEFAULT
    CURRENT_TIMESTAMP do SQLite (UTC) e a tela mostra a hora de Brasília."""
    assert mapa_isolado.salvar_ajuste_estoque("KEYTRUDA 100MG", "MSD", "SES PB", 10)[0]
    r = api(_backend_ajustes(mapa_isolado)).get("/api/ajustes/estoque")
    assert r.status_code == 200, r.text
    tela = datetime.fromisoformat(r.json()["dados"][0]["data_ajuste"])
    agora = datetime.now(BRASILIA).replace(tzinfo=None)
    assert abs(tela - agora) < timedelta(minutes=2), (tela, agora)


def test_ajuste_das_10h43_aparece_10h43(api, mapa_isolado):
    _gravar(mapa_isolado,
            "INSERT INTO ajustes_estoque (produto, laboratorio, cliente, quantidade_real, data_ajuste) "
            "VALUES ('KEYTRUDA 100MG', 'MSD', 'SES PB', 10, ?)", (UTC_10H43,))
    r = api(_backend_ajustes(mapa_isolado)).get("/api/ajustes/estoque")
    assert r.json()["dados"][0]["data_ajuste"] == "2026-12-07 10:43:00"


# ---------------------------------------------------- clientes unificados
def test_unificacao_de_clientes_na_hora_de_brasilia(api, mapa_isolado):
    _gravar(mapa_isolado,
            "INSERT INTO clientes_unificados (uf, cliente_a, cliente_b, data_criacao) "
            "VALUES ('PB', 'SES PB', 'SECRETARIA DE SAUDE PB', ?)", (UTC_10H43,))

    class _B:
        class contratos:
            db = mapa_isolado
    r = api(_B()).get("/api/clientes_unificados/")
    assert r.status_code == 200, r.text
    assert r.json()["dados"][0]["data_criacao"] == "2026-12-07 10:43:00"


# --------------------------------------------------------------- usuários
def test_cadastro_do_usuario_mostra_o_dia_de_brasilia(api, monkeypatch):
    """`created_at` nasce do DEFAULT datetime('now') (UTC) do web_users.db; a
    tela mostra só o dia, e às 22:30 de Brasília ainda é dia 7."""
    from app.routers import auth
    monkeypatch.setattr(auth, "list_users", lambda: [{
        "id": 1, "username": "teste", "email": "t@t", "role": "admin", "setor": None,
        "ativo": 1, "created_at": "2026-12-08 01:30:00", "deve_trocar_senha": 0}])
    r = api(None).get("/api/auth/users")
    assert r.status_code == 200, r.text
    assert r.json()[0]["created_at"] == "2026-12-07 22:30:00"


# -------------------------------------------------------------------- CMM
def test_cmm_data_do_estoque_da_secretaria_no_dia_de_brasilia(monkeypatch):
    """Salvo sem data, o estoque da secretaria leva CURRENT_TIMESTAMP (UTC); a
    conta da tela usa o DIA (`utils/cmm.js`). A data digitada fica igual."""
    from app.routers import cmm
    monkeypatch.setitem(cmm._cmm_base_cache, "df", None)
    monkeypatch.setattr(cmm, "_carregar_vendas_cmm", lambda backend, user_ufs=None: pd.DataFrame())
    base = pd.DataFrame({"contrato": ["1/2026", "2/2026"], "uf_cliente": ["PB", "PB"],
                         "estoque_secretaria_data": ["2026-12-08 01:30:00", "2026-12-07"]})

    class _B:
        class contratos:
            class db:
                @staticmethod
                def carregar_contratos_gerencial():
                    return base.copy()
    df = cmm._get_cmm_base(_B())
    assert list(df["estoque_secretaria_data"]) == ["2026-12-07 22:30:00", "2026-12-07"]
