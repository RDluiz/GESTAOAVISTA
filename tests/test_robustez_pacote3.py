"""Pacote 3 da varredura de 30/10/2026 — robustez.

B4: a coleta de dados abertos falhava com "database is locked" (29/10 16:42 e
17:35) e as rotinas kpi_processos/capag eram puladas. Causa: repositorio.gravar
abria UMA transação e, dentro dela, classificava e rateava cada compra (CPU) —
o banco ficava travado para escrita durante toda a classificação; quem mais
quisesse gravar esperava só 10 s (busy_timeout) e desistia.
"""
import sqlite3

import pytest

from services.dados_publicos import comum, pb, repositorio
from tests.test_dados_publicos import ne


@pytest.fixture
def db(db_vazio):
    repositorio.garantir_tabelas(db_vazio)
    return db_vazio


def _compras(n):
    return [pb.compra_de_empenho(ne(str(i), "2026-09-01", "4307650002502", "ONCO PROD", 100 + i,
                                    "AQUISICAO DE KEYTRUDA. PRINCIPIO ATIVO: PEMBROLIZUMABE"), 91, "SES-PB")
            for i in range(n)]


def test_classificacao_nao_segura_o_banco_travado(db, monkeypatch):
    """Durante a classificação de CADA compra, outro processo tem de conseguir
    gravar na hora (sem esperar)."""
    original = repositorio.classificar
    bloqueios = []

    def classificar_espiao(*a, **k):
        outro = sqlite3.connect(str(db.db_path), timeout=0)
        try:
            outro.execute("BEGIN IMMEDIATE")
            outro.execute("ROLLBACK")
        except sqlite3.OperationalError as e:
            bloqueios.append(str(e))
        finally:
            outro.close()
        return original(*a, **k)

    monkeypatch.setattr(repositorio, "classificar", classificar_espiao)
    cat = repositorio.carregar_catalogo(db)
    rel = comum.RelatorioMes("PB", "2026-09", "pb_empenhos", registros=5, total_fonte=5)
    res = repositorio.gravar(db, _compras(5), [], [rel], cat)
    assert res["compras"] == 5
    assert not bloqueios, f"banco travado durante a classificação: {bloqueios[:1]}"


def test_grava_em_lotes_e_marca_mes_completo_so_no_fim(db, monkeypatch):
    monkeypatch.setattr(repositorio, "LOTE_GRAVACAO", 2)
    cat = repositorio.carregar_catalogo(db)
    rel = comum.RelatorioMes("PB", "2026-09", "pb_empenhos", registros=5, total_fonte=5)
    repositorio.gravar(db, _compras(5), [], [rel], cat)
    conn = db.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM dp_compras WHERE uf='PB'").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM dp_coletas WHERE uf='PB'").fetchone()[0] == 1
    finally:
        conn.close()


def test_falha_no_meio_nao_marca_mes_como_coletado(db, monkeypatch):
    """Se a gravação quebrar no meio, o mês NÃO pode ficar marcado em
    dp_coletas — senão a próxima coleta acharia que já está completo
    (silêncio da fonte)."""
    monkeypatch.setattr(repositorio, "LOTE_GRAVACAO", 2)
    original = repositorio.classificar
    chamadas = {"n": 0}

    def quebra(*a, **k):
        chamadas["n"] += 1
        if chamadas["n"] == 4:   # depois do 1º lote (2 linhas) já gravado
            raise RuntimeError("falha simulada")
        return original(*a, **k)

    monkeypatch.setattr(repositorio, "classificar", quebra)
    cat = repositorio.carregar_catalogo(db)
    rel = comum.RelatorioMes("PB", "2026-09", "pb_empenhos", registros=5, total_fonte=5)
    with pytest.raises(RuntimeError):
        repositorio.gravar(db, _compras(5), [], [rel], cat)
    conn = db.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM dp_compras WHERE uf='PB'").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM dp_coletas WHERE uf='PB'").fetchone()[0] == 0
    finally:
        conn.close()


def test_espera_pelo_banco_e_de_30_segundos(db_vazio):
    conn = db_vazio.get_connection()
    try:
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 30000
    finally:
        conn.close()


# ── 403 do PNCP: "fonte recusou", nunca "nada encontrado" ──────────────────
# Log de 29/10/2026: 10 buscas recusadas com 403 (Infliximabe, Bevacizumabe,
# Lanreotida...). O _run_query engolia a exceção com `break` e devolvia lista
# vazia; o varrer dos Cruzamentos lia isso como "varrido e nada encontrado"
# e gravava a sentinela SEM_REGISTRO (regra do silêncio da fonte).
import requests  # noqa: E402

import pncp_api  # noqa: E402
from pncp_api import PNCPClient, SearchConfig  # noqa: E402


class _Resp:
    def __init__(self, status, corpo=None):
        self.status_code = status
        self._corpo = corpo or {"items": [], "total": 0}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error: Forbidden", response=self)

    def json(self):
        return self._corpo


def _cfg():
    return SearchConfig(keywords=["INFLIXIMABE"], identifiers=[], date_start="2026-01-01",
                        date_end="2026-10-30", tipos_documento=("edital",), max_workers=1)


def test_403_persistente_vira_busca_incompleta(monkeypatch):
    monkeypatch.setattr(pncp_api, "PAUSA_RECUSA_S", 0)
    c = PNCPClient()
    monkeypatch.setattr(c.session, "get", lambda *a, **k: _Resp(403))
    with pytest.raises(pncp_api.BuscaIncompleta) as exc:
        c.search(_cfg())
    assert "INFLIXIMABE" in str(exc.value) and "403" in str(exc.value)
    assert isinstance(exc.value, requests.RequestException), \
        "precisa cair nos except já existentes dos chamadores"


def test_403_isolado_tenta_de_novo_e_segue(monkeypatch):
    monkeypatch.setattr(pncp_api, "PAUSA_RECUSA_S", 0)
    c = PNCPClient()
    respostas = iter([_Resp(403), _Resp(200)])
    monkeypatch.setattr(c.session, "get", lambda *a, **k: next(respostas))
    assert c.search(_cfg()) == []


def test_vazio_de_verdade_continua_vazio(monkeypatch):
    c = PNCPClient()
    monkeypatch.setattr(c.session, "get", lambda *a, **k: _Resp(200))
    assert c.search(_cfg()) == []


# ── Certificado dos portais estaduais ──────────────────────────────────────
# 29/10/2026: 36 tentativas recusadas com CERTIFICATE_VERIFY_FAILED ("unable
# to get local issuer certificate") num portal CKAN estadual (conjunto
# "empenhos") — o servidor manda a cadeia incompleta. O Windows completa a
# cadeia sozinho; o pacote de certificados do Python (certifi), não. A sessão
# dos dados abertos passa a usar o repositório do sistema (truststore).
# Desligar a verificação NUNCA é aceitável.
def test_sessao_dados_abertos_usa_repositorio_do_sistema():
    pytest.importorskip("truststore")
    from services.dados_publicos import comum
    s = comum.nova_sessao()
    adaptador = s.get_adapter("https://dados.ba.gov.br/")
    ctx = getattr(adaptador, "_ssl_context", None)
    import truststore
    assert isinstance(ctx, truststore.SSLContext)
    assert s.verify is True


def test_sessao_dados_abertos_funciona_sem_truststore(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def sem_truststore(nome, *a, **k):
        if nome == "truststore":
            raise ImportError("simulado")
        return real_import(nome, *a, **k)

    monkeypatch.setattr(builtins, "__import__", sem_truststore)
    from services.dados_publicos import comum
    s = comum.nova_sessao()
    assert s.verify is True


# ── Login: PyJWT + bcrypt direto ───────────────────────────────────────────
# python-jose e passlib estão sem manutenção (CVE-2024-33663/33664 no jose;
# passlib quebra com bcrypt >= 4.1). Tokens e hashes existentes continuam
# válidos: mesmo HS256, mesmo formato $2b$.
def test_hash_novo_confere_e_hash_antigo_do_passlib_tambem():
    from app.senhas import pwd_ctx
    h = pwd_ctx.hash("Senha-Forte-123")
    assert h.startswith("$2b$12$")
    assert pwd_ctx.verify("Senha-Forte-123", h)
    assert not pwd_ctx.verify("errada", h)
    # Hash gerado pelo passlib (formato dos 10 usuários atuais) — senha "teste1234".
    import bcrypt
    antigo = bcrypt.hashpw(b"teste1234", bcrypt.gensalt(12)).decode()
    assert pwd_ctx.verify("teste1234", antigo)
    assert not pwd_ctx.verify("x", "lixo-que-nao-e-hash")


def test_senha_longa_continua_como_no_passlib():
    """passlib cortava em 72 bytes em silêncio; bcrypt 5 recusa. Mantém o corte
    para quem já tem senha longa conseguir entrar."""
    from app.senhas import pwd_ctx
    longa = "a" * 100
    h = pwd_ctx.hash(longa)
    assert pwd_ctx.verify(longa, h) and pwd_ctx.verify("a" * 72, h)


def test_token_ida_e_volta_e_rejeita_adulterado():
    from app import security
    tok = security.create_access_token({"sub": "luiz"})
    assert security.decode_token(tok)["sub"] == "luiz"
    # CORRIGIDO em 07/12/2026: a guarda olhava tok[-1], mas o caractere trocado
    # é o tok[-2]. Quando ele já era "A" (~1 em 64, a assinatura muda a cada
    # segundo pelo exp), o token "adulterado" saía igual e o teste falhava.
    assert security.decode_token(tok[:-2] + ("A" if tok[-2] != "A" else "B") + tok[-1]) is None
    assert security.decode_token("nao.e.token") is None


def test_sem_jose_nem_passlib_no_codigo():
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parent.parent / "web" / "backend" / "app"
    for p in raiz.rglob("*.py"):
        t = p.read_text(encoding="utf-8")
        assert "from passlib" not in t, p
        assert "from jose" not in t or "fallback" in t, p


# ── Dependências das telas e caminho fixo ──────────────────────────────────
def _montar_front(tmp_path, pkg_depois_do_install: bool):
    import os, shutil, time
    web = tmp_path / "web"
    (web / "frontend" / "node_modules").mkdir(parents=True)
    shutil.copy(RAIZ_WEB / "precisa_build.py", web / "precisa_build.py")
    marca = web / "frontend" / "node_modules" / ".package-lock.json"
    pkg = web / "frontend" / "package.json"
    marca.write_text("{}"); pkg.write_text("{}")
    agora = time.time()
    os.utime(marca, (agora - 100, agora - 100) if pkg_depois_do_install else (agora, agora))
    os.utime(pkg, (agora, agora) if pkg_depois_do_install else (agora - 100, agora - 100))
    return web


RAIZ_WEB = __import__("pathlib").Path(__file__).resolve().parent.parent / "web"


@pytest.mark.parametrize("mudou,esperado", [(True, 1), (False, 0)])
def test_precisa_instalar_quando_package_json_mudou(tmp_path, mudou, esperado):
    import subprocess, sys
    web = _montar_front(tmp_path, mudou)
    r = subprocess.run([sys.executable, str(web / "precisa_build.py"), "--deps"], capture_output=True, text=True)
    assert r.returncode == esperado, r.stdout + r.stderr


def test_iniciar_rapido_instala_dependencias_novas():
    # iniciar_rapido_consulta.bat chama o iniciar_rapido.bat — vale para os dois.
    t = (RAIZ_WEB / "iniciar_rapido.bat").read_text(encoding="utf-8")
    assert "precisa_build.py --deps" in t


def test_xlsx_atualizado():
    import json
    dep = json.loads((RAIZ_WEB / "frontend" / "package.json").read_text(encoding="utf-8"))["dependencies"]["xlsx"]
    assert "0.20." in dep, "xlsx 0.18.5 do npm tem CVE-2023-30533 e CVE-2024-22363"


def test_atualizar_copia_limpa_sem_caminho_fixo():
    t = (RAIZ_WEB.parent / "ATUALIZAR_COPIA_LIMPA.bat").read_text(encoding="utf-8")
    assert "PICHAU" not in t and "C:\\Users" not in t
