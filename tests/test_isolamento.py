"""Testes de isolamento entre setores (tenancy real do sistema) e RBAC.

Pilares 3/4/5 do plano de produção — cobrem:
- fail-closed dos filtros (coluna ausente ou escopo vazio → VAZIO, nunca tudo);
- escopo derivado do token (consultor não amplia escopo pelo ?consultor=);
- expansão de UF com interseção (restrito pedindo UF de outro setor → zero);
- marcar_lidas/marcar_lidos restritos por UF;
- seed de usuários sem senha pública (troca obrigatória, sem reset).

Como rodar (da raiz do projeto):
    python -m pytest tests/test_isolamento.py -v
"""
import os
import sys
import sqlite3
import importlib
from pathlib import Path

import pandas as pd
import pytest

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# ── Módulos do app (importados dentro dos testes para não quebrar o pytest
#    quando o .env não existe — os módulos exigem SECRET_KEY no import). ──
_APP_OK = True
try:
    from app import filtros as app_filtros
    from app import deps as app_deps
    from app.routers.vendas import _expandir_uf
except Exception:  # pragma: no cover — falha de ambiente não é falha de teste
    _APP_OK = False


pytestmark = pytest.mark.skipif(
    not _APP_OK, reason="módulos do app indisponíveis (SECRET_KEY/.env ausente)")


# ──────────────────────────────────────────────────────────────────────────
# 1. Fail-closed dos filtros
# ──────────────────────────────────────────────────────────────────────────

def test_filtro_consultor_df_sem_colunas_devolve_vazio(mapa_isolado):
    """Consultor com escopo mas DataFrame sem as colunas → VAZIO (não tudo)."""
    df = pd.DataFrame({"produto": ["A", "B"], "valor": [1, 2]})
    out = app_filtros.aplicar_filtro_consultor(df, "LUIZ")
    assert out.empty


def test_filtro_consultor_uf_ok_filtra(mapa_isolado):
    """Sanidade: com coluna de UF presente, filtra direitinho."""
    df = pd.DataFrame({"UF": ["PB", "SP", "RN", "CE"], "ORGAO": ["H1", "H2", "H3", "H4"]})
    out = app_filtros.aplicar_filtro_consultor(df, "LUIZ")  # LUIZ: PB/RN/CE/PI/MA
    assert set(out["UF"]) <= {"PB", "RN", "CE", "PI", "MA"}
    assert not out.empty


def test_filtro_consultor_sem_escopo_devolve_vazio(mapa_isolado):
    """Consultor sem UFs nem clientes no mapa → vazio (não o país inteiro)."""
    df = pd.DataFrame({"UF": ["PB", "SP"]})
    out = app_filtros.aplicar_filtro_consultor(df, "CONSULTOR_QUE_NAO_EXISTE")
    assert out.empty


def test_filtro_setor_coluna_ausente_devolve_vazio():
    """aplicar_filtro_setor com UFs restritas e coluna ausente → vazio."""
    df = pd.DataFrame({"produto": ["A"]})
    out = app_deps.aplicar_filtro_setor(df, "uf", ["PB", "RN"])
    assert out.empty


def test_filtro_consultor_prefixo_coluna_ausente_devolve_vazio():
    """Filtro por prefixo (títulos) com coluna ausente → vazio."""
    df = pd.DataFrame({"montante": [10]})
    out = app_deps.aplicar_filtro_consultor(df, "consultor", "LUIZ")
    assert out.empty


def test_filtro_consultor_titulos_casa_nome_completo_pela_primeira_palavra():
    """Caso real: título guarda o nome completo do vendedor, setor é só o
    primeiro nome. 'LUIZ' precisa casar com 'LUIZ VERGILIO RAMOS DINIZ'."""
    df = pd.DataFrame({"consultor": ["LUIZ VERGILIO RAMOS DINIZ", "ANA PAULA SILVA"]})
    out = app_deps.aplicar_filtro_consultor(df, "consultor", "LUIZ")
    assert list(out["consultor"]) == ["LUIZ VERGILIO RAMOS DINIZ"]


def test_filtro_consultor_titulos_nao_vaza_por_prefixo_parcial():
    """P1-2 (auditoria 11/08/2026): setor 'ANA' NÃO pode enxergar título de
    um vendedor 'ANADIR MOREIRA' só porque o nome começa com as mesmas
    letras. Antes (comparação por `startswith`) isso vazava."""
    df = pd.DataFrame({"consultor": ["ANADIR MOREIRA", "ANA PAULA SILVA", "ANA"]})
    out = app_deps.aplicar_filtro_consultor(df, "consultor", "ANA")
    # Só as linhas cuja PRIMEIRA PALAVRA é exatamente "ANA" — não "ANADIR".
    assert set(out["consultor"]) == {"ANA PAULA SILVA", "ANA"}
    assert "ANADIR MOREIRA" not in set(out["consultor"])


def test_get_user_ufs_setor_nao_mapeado_bloqueia(monkeypatch):
    """P0-1 (auditoria 11/08/2026): consultor com setor cadastrado no
    usuário, mas AUSENTE do mapa de consultores (config.json) — caso real
    de DEBORAH/JAMILLE. Antes devolvia None (= irrestrito, igual admin);
    agora devolve um filtro impossível, nunca None."""
    monkeypatch.setattr(
        "app.mapa.get_mapa_consultores",
        lambda: {"LUIZ": ["PB", "RN", "CE", "PI", "MA"]},
    )
    user = {"role": "consultor", "setor": "DEBORAH"}
    ufs = app_deps.get_user_ufs(user)
    assert ufs is not None, "None significa irrestrito — não pode acontecer para consultor"
    assert ufs == [app_deps.SEM_ESCOPO_SENTINEL]
    # E o filtro downstream realmente zera o resultado, não vaza nada:
    df = pd.DataFrame({"uf": ["SP", "RJ", "PB"]})
    out = app_deps.aplicar_filtro_setor(df, "uf", ufs)
    assert out.empty


def test_get_user_ufs_setor_mapeado_com_lista_vazia_nao_e_bloqueado_igual(monkeypatch):
    """Consultor tipo ROBERTA — está no mapa, mas com UFs vazias de
    propósito (só enxerga por cliente específico, em app/filtros.py). Isso
    é diferente de "não está no mapa" e não deve logar aviso de bloqueio."""
    monkeypatch.setattr(
        "app.mapa.get_mapa_consultores",
        lambda: {"ROBERTA": []},
    )
    user = {"role": "consultor", "setor": "ROBERTA"}
    ufs = app_deps.get_user_ufs(user)
    assert ufs == []  # vazio "de verdade": o setor existe, só não tem UF


def test_get_user_ufs_admin_supervisor_irrestrito(monkeypatch):
    """admin/supervisor continuam None (irrestrito) — não regride."""
    monkeypatch.setattr("app.mapa.get_mapa_consultores", lambda: {})
    assert app_deps.get_user_ufs({"role": "admin", "setor": None}) is None
    assert app_deps.get_user_ufs({"role": "supervisor", "setor": None}) is None


# ──────────────────────────────────────────────────────────────────────────
# 2. Escopo derivado do token
# ──────────────────────────────────────────────────────────────────────────

def test_escopo_usuario_consultor_ignora_param_forjado(mapa_isolado):
    """LUIZ (consultor) pedindo ?consultor=ANA → continua LUIZ."""
    user = {"role": "consultor", "setor": "LUIZ"}
    setor, _ = app_deps.escopo_usuario(user, "ANA")
    assert setor == "LUIZ"


def test_escopo_usuario_admin_usa_param():
    """Admin pedindo ?consultor=ANA → ANA (admin escolhe o escopo)."""
    user = {"role": "admin", "setor": None}
    setor, _ = app_deps.escopo_usuario(user, "ANA")
    assert setor == "ANA"


def test_escopo_usuario_consultor_sem_setor_nao_ganha_escopo():
    """Consultor sem setor (dado corrompido) → não recebe escopo algum.

    Atualizado em 06/10/2026 (PLANO_ESCALA_100, 5.1): a versão anterior
    aceitava (None, None) — e (None, None) é exatamente o escopo de ADMIN.
    O teste conferia só o setor e deixava passar UFs = None (irrestrito).
    O contrato agora é o sentinela nos dois: não enxerga nada.
    """
    user = {"role": "consultor", "setor": None}
    setor, ufs = app_deps.escopo_usuario(user, "ANA")
    assert setor == app_deps.SEM_ESCOPO_SENTINEL
    assert ufs == [app_deps.SEM_ESCOPO_SENTINEL]


# ──────────────────────────────────────────────────────────────────────────
# 3. Expansão de UF com interseção fail-closed (vendas)
# ──────────────────────────────────────────────────────────────────────────

MAPA = {
    "LUIZ": ["PB", "RN", "CE", "PI", "MA"],
    "ANA":  ["AM", "RO", "AC", "RR", "PA", "AP"],
}


def test_expandir_uf_restrito_uf_fora_do_setor_devolve_sentinela():
    """LUIZ pedindo uf=SP → filtro impossível (zero linhas), nunca 'sem filtro'."""
    out = _expandir_uf("SP", None, MAPA, user_ufs=["PB", "RN", "CE", "PI", "MA"])
    assert out is not None          # não pode ser None (None = carrega tudo)
    assert out.startswith(";;")     # sentinela que não casa com nenhuma UF


def test_expandir_uf_restrito_consultor_de_outro_setor_devolve_sentinela():
    """LUIZ pedindo ?consultor=ANA → sentinela (interseção vazia)."""
    out = _expandir_uf(None, "ANA", MAPA, user_ufs=["PB", "RN", "CE", "PI", "MA"])
    assert out is not None
    assert out.startswith(";;")


def test_expandir_uf_restrito_consultor_do_proprio_setor_expande():
    """LUIZ pedindo ?consultor=LUIZ → UFs dele mesmo."""
    out = _expandir_uf(None, "LUIZ", MAPA, user_ufs=["PB", "RN", "CE", "PI", "MA"])
    assert out == "CE;MA;PB;PI;RN"


def test_expandir_uf_admin_sem_restricao_expande_livre():
    """Admin pedindo ?consultor=ANA → UFs da ANA."""
    out = _expandir_uf(None, "ANA", MAPA, user_ufs=None)
    assert out == "AC;AM;AP;PA;RO;RR"


# ──────────────────────────────────────────────────────────────────────────
# 4. marcar_lidas / marcar_lidos restritos por UF
# ──────────────────────────────────────────────────────────────────────────

def _db_com_oportunidades(tmp_path):
    from services.oportunidades_service import marcar_lidas
    from services.prospeccao_service import marcar_lidos
    db_path = str(tmp_path / "teste_pncp.db")
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE pncp_oportunidades (id INTEGER PRIMARY KEY, uf TEXT, visto INTEGER DEFAULT 0)")
    conn.execute("CREATE TABLE pncp_prospeccao (id INTEGER PRIMARY KEY, uf TEXT, visto INTEGER DEFAULT 0)")
    conn.execute("INSERT INTO pncp_oportunidades (id, uf) VALUES (1,'PB'),(2,'SP'),(3,'RN')")
    conn.execute("INSERT INTO pncp_prospeccao (id, uf) VALUES (1,'PB'),(2,'SP')")
    conn.commit()
    conn.close()
    return db_path


class _DbFake:
    """Fake mínimo de DatabaseManager: get_connection() + close()."""

    def __init__(self, path):
        self._path = path

    def get_connection(self):
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn


def test_marcar_lidas_oportunidades_respeita_ufs(tmp_path):
    """Consultor LUIZ (PB/RN) marca id 3, mas id 2 (SP, de outro setor) fica intocado."""
    from services.oportunidades_service import marcar_lidas
    db = _DbFake(_db_com_oportunidades(tmp_path))
    marcadas = marcar_lidas(db, ids=[2, 3], ufs_permitidas=["PB", "RN"])
    conn = db.get_connection()
    vistos = dict(conn.execute("SELECT id, visto FROM pncp_oportunidades").fetchall())
    conn.close()
    assert marcadas == 1
    assert vistos[1] == 0
    assert vistos[2] == 0  # SP — de outro setor — não foi marcado
    assert vistos[3] == 1


def test_marcar_lidos_prospeccao_sem_ids_marca_so_ufs_permitidas(tmp_path):
    from services.prospeccao_service import marcar_lidos
    db = _DbFake(_db_com_oportunidades(tmp_path))
    marcados = marcar_lidos(db, ids=None, ufs_permitidas=["PB"])
    conn = db.get_connection()
    vistos = dict(conn.execute("SELECT id, visto FROM pncp_prospeccao").fetchall())
    conn.close()
    assert marcados == 1
    assert vistos[1] == 1
    assert vistos[2] == 0  # SP — fora do escopo


# ──────────────────────────────────────────────────────────────────────────
# 5. Seed de usuários sem senha pública
# ──────────────────────────────────────────────────────────────────────────

def _user_model_com_db(tmp_path):
    """Recarrega app.config + app.models.user apontando para um
    web_users.db TEMPORÁRIO (sem o reload do config, o WEB_DB_PATH
    continuaria o do .env real e os testes escreveriam no banco vivo)."""
    os.environ["WEB_DB_PATH"] = str(tmp_path / "web_users_test.db")
    for mod in ("app.config", "app.models.user"):
        if mod in sys.modules:
            importlib.reload(sys.modules[mod])
        else:
            importlib.import_module(mod)
    return sys.modules["app.models.user"]


def _inicializar(user_mod):
    user_mod.init_user_db()
    conn = sqlite3.connect(user_mod.WEB_DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = {r["username"]: dict(r) for r in conn.execute("SELECT * FROM users").fetchall()}
    conn.close()
    return rows


def test_init_user_db_marca_troca_para_senha_antiga(tmp_path):
    """Usuário existente com senha padrão antiga → deve_trocar_senha=1,
    e a senha NÃO é redefinida (o hash continua validando a antiga)."""
    from app.senhas import pwd_ctx
    user_mod = _user_model_com_db(tmp_path)

    # Pré-cria um LUIZ com a senha padrão antiga
    conn = sqlite3.connect(user_mod.WEB_DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
        email TEXT NOT NULL UNIQUE, hashed_password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'consultor', setor TEXT DEFAULT NULL,
        ativo INTEGER NOT NULL DEFAULT 1,
        created_at TEXT DEFAULT (datetime('now')))""")
    conn.execute(
        "INSERT INTO users (username, email, hashed_password, role, setor) "
        "VALUES (?,?,?,?,?)",
        ("LUIZ", "luiz@oncoprod.com.br", pwd_ctx.hash("onco123"), "consultor", "LUIZ"))
    conn.commit()
    conn.close()

    rows = _inicializar(user_mod)
    assert rows["LUIZ"]["deve_trocar_senha"] == 1
    # O hash não foi reescrito: a senha antiga ainda valida (o sistema não
    # pode ter trocado nada, só sinalizado).
    assert pwd_ctx.verify("onco123", rows["LUIZ"]["hashed_password"])


def test_init_user_db_nao_marca_quem_ja_trocou(tmp_path):
    """Usuário com senha própria (não-padrão) → sem flag de troca."""
    from app.senhas import pwd_ctx
    user_mod = _user_model_com_db(tmp_path)

    conn = sqlite3.connect(user_mod.WEB_DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
        email TEXT NOT NULL UNIQUE, hashed_password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'consultor', setor TEXT DEFAULT NULL,
        ativo INTEGER NOT NULL DEFAULT 1,
        created_at TEXT DEFAULT (datetime('now')))""")
    conn.execute(
        "INSERT INTO users (username, email, hashed_password, role, setor) "
        "VALUES (?,?,?,?,?)",
        ("LUIZ", "luiz@oncoprod.com.br", pwd_ctx.hash("SenhaForte@123"), "consultor", "LUIZ"))
    conn.commit()
    conn.close()

    rows = _inicializar(user_mod)
    assert rows["LUIZ"]["deve_trocar_senha"] == 0


def test_init_user_db_admin_criado_com_senha_aleatoria(tmp_path):
    """Sem admin → cria um com senha ALEATÓRIA (não pública) e flag de troca."""
    user_mod = _user_model_com_db(tmp_path)
    rows = _inicializar(user_mod)
    assert rows["admin"]["deve_trocar_senha"] == 1
    # A senha não pode ser nenhuma das públicas antigas
    from app.senhas import pwd_ctx
    for senha in ("Gestao@2026", "onco123", "admin123", "admin"):
        assert not pwd_ctx.verify(senha, rows["admin"]["hashed_password"])


def test_change_password_limpa_flag(tmp_path):
    """Trocar a senha limpa deve_trocar_senha e aplica o mínimo de 8 chars."""
    from app.senhas import pwd_ctx
    user_mod = _user_model_com_db(tmp_path)

    conn = sqlite3.connect(user_mod.WEB_DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
        email TEXT NOT NULL UNIQUE, hashed_password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'consultor', setor TEXT DEFAULT NULL,
        ativo INTEGER NOT NULL DEFAULT 1,
        created_at TEXT DEFAULT (datetime('now')),
        deve_trocar_senha INTEGER NOT NULL DEFAULT 0,
        senha_versao INTEGER NOT NULL DEFAULT 0)""")
    # 07/12/2026 (Fase 3, item 8): o esquema ganhou senha_versao, que a troca
    # de senha incrementa (derruba os tokens antigos). Em produção a coluna
    # vem do init_user_db no boot; esta tabela montada à mão precisa dela.
    conn.execute(
        "INSERT INTO users (username, email, hashed_password, role, setor, deve_trocar_senha) "
        "VALUES (?,?,?,?,?,1)",
        ("LUIZ", "luiz@oncoprod.com.br", pwd_ctx.hash("onco123"), "consultor", "LUIZ"))
    conn.commit()
    conn.close()

    res = user_mod.change_password("LUIZ", "onco123", "NovaSenha@2026")
    assert res["ok"]
    res_curta = user_mod.change_password("LUIZ", "NovaSenha@2026", "curta")
    assert not res_curta["ok"]

    conn = sqlite3.connect(user_mod.WEB_DB_PATH)
    row = conn.execute("SELECT deve_trocar_senha FROM users WHERE username='LUIZ'").fetchone()
    conn.close()
    assert row[0] == 0


# ═════════════════════════════════════════════════════════════════════════════
# Isolamento por UF nos caminhos NOVOS da onda (estagio/por_orgao) — 08/09/2026
# ═════════════════════════════════════════════════════════════════════════════
# Lacuna 1: a onda reescreveu _where_prospeccao e criou /por_orgao, mas nenhum
# teste exercia o isolamento do consultor (só admin via smoke test). Risco:
# consultor de PE ver carteira de outro setor.

def _sembrar_isolamento(db):
    """Linhas em PE (permitida ao consultor) e PB (de outro setor), com
    estágios variados para exercitar carregar/resumo/por_orgao com estagio."""
    conn = db.get_connection()
    try:
        linhas = [
            # uf, cnpj, tipo, enc, fim, forn, controle
            ("PE", "00394429000100", "Edital", "2026-09-20", "", "", "pe-1/2026"),
            ("PE", "00394429000100", "Empenho", "", "", "F1", "pe-2/2026"),     # repres. Empenhado
            ("PE", "11297536000137", "Contrato", "", "2026-12-31", "F2", "pe-3/2026"),  # Contrato vigente
            ("PB", "09876543000111", "Edital", "2026-09-20", "", "", "pb-1/2026"),
            ("PB", "09876543000111", "Contrato", "", "2026-01-01", "F3", "pb-2/2026"),  # encerrado
        ]
        for uf, cnpj, tipo, enc, fim, forn, nc in linhas:
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, "
                "tipo, encerramento_proposta, fim_vigencia, fornecedor, orgao, "
                "cnpj_orgao, uf, data_publicacao, link) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (nc, "RITUXIMABE", tipo, enc, fim, forn,
                 f"ORGAO {uf}", cnpj, uf, "2026-09-01", "http://x"))
        conn.commit()
    finally:
        conn.close()


def test_isolamento_prospeccao_estagio_so_uf_permitida(db_vazio):
    """(a)+(d)+(f): com ufs_permitidas=['PE'] e estagio, a listagem devolve SÓ
    linhas de PE, o total é o de PE no estágio, e bate com resumo.por_estagio.
    Admin (sem ufs_permitidas) vê conjunto DIFERENTE (maior)."""
    from services import prospeccao_service as p
    _sembrar_isolamento(db_vazio)
    hoje = "2026-09-08"

    # Consultor restrito a PE.
    df, total = p.carregar(db_vazio, estagio="Empenhado", ufs_permitidas=["PE"],
                           hoje=hoje)
    assert total == 1 and len(df) == 1
    assert set(df["uf"]) == {"PE"}
    assert set(df["numero_controle"]) == {"pe-2/2026"}

    # Resumo restrito: por_estagio conta SÓ a UF permitida (clausula_sem
    # preserva ufs_permitidas) e a invariante vale.
    res = p.resumo(db_vazio, ufs_permitidas=["PE"], hoje=hoje)
    assert res["achados"] == 3   # PE tem 3 documentos
    assert sum(res["por_estagio"].values()) == 3
    assert res["por_estagio"]["Empenhado"] == 1
    assert res["por_estagio"].get("Contrato encerrado", 0) == 0  # é de PB

    # Invariante da onda sob isolamento: listagem(?estagio=E) == resumo[E].
    for estagio in res["por_estagio"]:
        df_e, total_e = p.carregar(db_vazio, estagio=estagio,
                                   ufs_permitidas=["PE"], hoje=hoje)
        assert total_e == res["por_estagio"][estagio], estagio

    # (f) Admin vê MAIS do que o consultor (conjuntos diferentes). O estágio
    # "Contrato encerrado" só existe em PB — o consultor de PE vê 0, o admin 1.
    df_admin, total_admin = p.carregar(db_vazio, estagio="Contrato encerrado",
                                       hoje=hoje)
    assert total_admin == 1
    assert set(df_admin["uf"]) == {"PB"}
    df_cons, total_cons = p.carregar(db_vazio, estagio="Contrato encerrado",
                                     ufs_permitidas=["PE"], hoje=hoje)
    assert total_cons == 0
    assert total_admin != total_cons  # se derem iguais, o filtro não aplicou


def test_isolamento_prospeccao_resumo_sem_filtro_estagio_conta_so_uf(db_vazio):
    """(b): o por_estagio é montado com clausula_sem (SEM o filtro de estágio),
    mas ufs_permitidas TEM que continuar dentro — senão o chip mostraria a
    contagem de outro setor."""
    from services import prospeccao_service as p
    _sembrar_isolamento(db_vazio)
    hoje = "2026-09-08"

    # Resumo com estágio ativo + restrito: por_estagio (clausula_sem) só de PE.
    res = p.resumo(db_vazio, estagio="Empenhado", ufs_permitidas=["PE"], hoje=hoje)
    assert res["achados"] == 1                      # com o filtro de estágio
    assert sum(res["por_estagio"].values()) == 3    # sem o filtro, mas SÓ PE
    assert "PB" not in str(res["por_estagio"])
    # Nenhum estágio pode ter contagem que exija as linhas de PB.
    assert res["por_estagio"].get("Contrato encerrado", 0) == 0


def test_isolamento_por_orgao_estagio_so_uf_permitida(db_vazio):
    """(c): por_orgao com estagio e ufs_permitidas — nenhum órgão de fora da UF,
    total/truncado calculados só sobre a UF permitida."""
    from services import prospeccao_service as p
    _sembrar_isolamento(db_vazio)
    hoje = "2026-09-08"

    # PE tem 2 órgãos (00394429000100 e 11297536000137); PB tem 1.
    df, total = p.por_orgao(db_vazio, "RITUXIMABE", ufs_permitidas=["PE"],
                            hoje=hoje)
    assert total == 2 and len(df) == 2
    assert set(df["uf"]) == {"PE"}

    # Com estagio='Empenhado' (só o órgão 00394429000100 de PE).
    df_e, total_e = p.por_orgao(db_vazio, "RITUXIMABE", ufs_permitidas=["PE"],
                                estagio="Empenhado", hoje=hoje)
    assert total_e == 1 and len(df_e) == 1
    assert set(df_e["cnpj_orgao"]) == {"00394429000100"}
    assert set(df_e["uf"]) == {"PE"}

    # Admin vê 3 órgãos; o consultor 2 — conjuntos diferentes.
    df_adm, total_adm = p.por_orgao(db_vazio, "RITUXIMABE", hoje=hoje)
    assert total_adm == 3
    assert set(df_adm["cnpj_orgao"]) == {"00394429000100", "11297536000137",
                                         "09876543000111"}


def test_isolamento_oportunidades_hoje_e_uf_permitida(db_vazio):
    """(e): Oportunidades sob isolamento com o `hoje` da Frente 2 injetado —
    ufs_permitidas restringe e o hoje local decide o que está aberto."""
    from services import oportunidades_service as o
    hoje = "2026-09-08"
    conn = db_vazio.get_connection()
    try:
        for i, (uf, prazo) in enumerate([("PE", "2026-09-09"), ("PE", ""),
                                         ("PB", "2026-09-09")], 1):
            conn.execute(
                "INSERT INTO pncp_oportunidades (numero_controle, principio_ativo, "
                "encerramento_proposta, orgao, uf, ja_cliente, ja_fornecemos, "
                "modalidade, objeto, link) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"iso-{i:04d}/2026", "RITUXIMABE", prazo, f"ORGAO {uf}", uf,
                 0, 0, "Pregão", "Obj", "http://x"))
        conn.commit()
    finally:
        conn.close()

    # Consultor de PE: vê as 2 de PE (com o hoje local), não a de PB.
    df, total = o.carregar(db_vazio, ufs_permitidas=["PE"], hoje=hoje)
    assert total == 2 and len(df) == 2
    assert set(df["uf"]) == {"PE"}

    # Admin vê 3.
    df_adm, total_adm = o.carregar(db_vazio, hoje=hoje)
    assert total_adm == 3
    assert set(df_adm["uf"]) == {"PE", "PB"}

    # Resumo restrito também respeita.
    res = o.resumo(db_vazio, ufs_permitidas=["PE"], hoje=hoje)
    assert res["total"] == 2
