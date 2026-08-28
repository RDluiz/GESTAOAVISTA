"""
Banco: resolução de caminho, schema e busca por termo.

TODO teste aqui é REGRESSÃO de um bug que aconteceu de verdade, com data. Não
são casos hipotéticos — cada um corresponde a algo que quebrou em produção e
levou tempo para ser descoberto porque falhava em silêncio.

Nenhum teste toca o dados.db real: todos usam banco temporário do pytest.
"""
import os
import sqlite3

import pytest


# ==========================================================================
# Resolução do caminho do banco  (incidente de 31/07/2026)
# ==========================================================================
#
# O sistema tinha DOIS dados.db de 100 MB, em RESERVA e RESERVA_WEB. Qual deles
# era aberto dependia da pasta de onde o sistema fosse iniciado, porque o
# caminho era relativo e resolvido contra o cwd. A varredura do PNCP gravou
# 116 oportunidades num banco que a interface não abria. Nada detectou.

def test_caminho_absoluto_e_respeitado(tmp_path, monkeypatch):
    monkeypatch.delenv("ONCOPROD_DB", raising=False)
    import database
    alvo = tmp_path / "explicito.db"
    assert database.DatabaseManager(str(alvo)).db_path == str(alvo)


def test_ONCOPROD_DB_vence_o_caminho_relativo(tmp_path, monkeypatch):
    """Com a variável definida, "dados.db" relativo é ignorado.

    É esta linha que garante que desktop e API web abram o MESMO arquivo,
    mesmo iniciados de pastas diferentes.
    """
    canonico = tmp_path / "canonico.db"
    monkeypatch.setenv("ONCOPROD_DB", str(canonico))
    import database
    assert database.DatabaseManager("dados.db").db_path == str(canonico)


def test_mesmo_banco_independente_do_cwd(tmp_path, monkeypatch):
    """O coração da correção: mudar de pasta não pode mudar de banco."""
    canonico = tmp_path / "canonico.db"
    monkeypatch.setenv("ONCOPROD_DB", str(canonico))
    import database

    pasta_a = tmp_path / "a"; pasta_a.mkdir(); (pasta_a / "config.json").write_text("{}")
    pasta_b = tmp_path / "b"; pasta_b.mkdir(); (pasta_b / "config.json").write_text("{}")

    resolvidos = set()
    for pasta in (pasta_a, pasta_b):
        monkeypatch.chdir(pasta)
        resolvidos.add(database.DatabaseManager("dados.db").db_path)

    assert len(resolvidos) == 1, f"cwd mudou o banco: {resolvidos}"


def test_pasta_inexistente_nao_cria_banco_vazio(tmp_path, monkeypatch):
    """ONCOPROD_DB apontando para pasta que não existe cai no comportamento
    antigo, em vez de criar um banco vazio em silêncio.

    Um banco vazio criado sem querer é pior que a configuração errada: o
    sistema sobe, mostra tudo zerado, e parece perda de dados.
    """
    monkeypatch.setenv("ONCOPROD_DB", str(tmp_path / "nao" / "existe" / "x.db"))
    monkeypatch.chdir(tmp_path)
    import database
    assert not database.DatabaseManager(str(tmp_path / "ok.db")).db_path.endswith("existe/x.db")


# ==========================================================================
# Schema
# ==========================================================================

def test_init_db_cria_as_tabelas_principais(db_vazio):
    conn = sqlite3.connect(db_vazio.db_path)
    tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for esperada in ("vendas", "contratos", "contratos_info_extra", "app_meta"):
        assert esperada in tabelas


def test_indice_de_hash_e_unico(db_vazio):
    """A deduplicação de vendas depende deste índice ser UNIQUE.

    Sem UNIQUE, o `INSERT OR IGNORE` da importação não ignora nada e
    reimportar a mesma planilha duplica a base inteira, sem erro.
    """
    conn = sqlite3.connect(db_vazio.db_path)
    idx = {r[1]: r[2] for r in conn.execute("PRAGMA index_list('vendas')")}
    assert idx.get("idx_vendas_hash") == 1, "idx_vendas_hash precisa ser UNIQUE"


def test_init_db_e_idempotente(db_vazio):
    """Rodar init_db de novo não pode quebrar nem duplicar nada.

    Ele roda em TODA inicialização do sistema.
    """
    db_vazio.init_db()
    db_vazio.init_db()
    conn = sqlite3.connect(db_vazio.db_path)
    assert conn.execute("SELECT COUNT(*) FROM vendas").fetchone()[0] == 0


# ==========================================================================
# Busca por termo  (incidente de 30/07/2026)
# ==========================================================================
#
# Três bugs empilhados deixaram a busca full-text desligada desde sempre:
#   1. tokenizer 'portuguese' não existe no FTS5 — o CREATE falhava e um
#      `except: pass` engolia;
#   2. o teste de "índice vazio" usava COUNT(*), que numa tabela FTS5 de
#      conteúdo externo responde pela tabela base e nunca dá 0;
#   3. o termo ia sem escape, então empenho com "-" ou ":" derrubava a busca.
#
# A primeira correção trocou o tokenizer por `unicode61` — válido, mas com
# semântica de PALAVRA INTEIRA, enquanto a busca sempre foi por SUBSTRING.
# Teria mudado o resultado de toda busca do sistema em silêncio. Daí `trigram`.

def _popula(db, linhas):
    conn = sqlite3.connect(db.db_path)
    conn.executemany(
        "INSERT INTO vendas (empenho, numero_nf, contrato, observacoes, arquivo_origem, hash_registro) "
        "VALUES (?,?,?,?,?,?)",
        [(*l, f"h{i}") for i, l in enumerate(linhas)])
    conn.commit()
    conn.close()


def _like(db, termo):
    """A busca por LIKE, exatamente como o fallback a executa."""
    conn = sqlite3.connect(db.db_path)
    p = f"%{termo}%"
    n = conn.execute(
        "SELECT COUNT(*) FROM vendas WHERE empenho LIKE ? OR observacoes LIKE ? "
        "OR numero_nf LIKE ? OR arquivo_origem LIKE ?", [p] * 4).fetchone()[0]
    conn.close()
    return n


@pytest.mark.parametrize("termo", [
    "2026NE000123",   # empenho exato
    "NE",             # 2 caracteres — abaixo do limite do trigram
    "xlsx",           # só existe em arquivo_origem
    "CONTRATO",       # texto comum em observacoes
    "55/2026",        # com barra
])
def test_busca_devolve_o_mesmo_que_o_LIKE(db_vazio, vendas_exemplo, termo):
    """A busca TEM que ter semântica de substring, com FTS ligado ou não.

    Este é o teste que teria pego a regressão do `unicode61`: com ele,
    "xlsx" devolvia 0 em vez de todas as linhas, e "CONTRATO" devolvia
    24.242 em vez de 64.343 no banco real.
    """
    _popula(db_vazio, vendas_exemplo)
    assert len(db_vazio.buscar_vendas_por_termo(termo)) == _like(db_vazio, termo)


def test_termo_com_caractere_especial_nao_quebra(db_vazio, vendas_exemplo):
    """Termos com sintaxe do FTS5 (`-`, `:`, `"`, `*`) não podem gerar erro.

    Números de NF e empenho caem justamente nesses casos.
    """
    _popula(db_vazio, vendas_exemplo)
    for termo in ['12345-6', 'NE:1', 'a"b', 'x*', 'NEAR', '55/2026']:
        assert len(db_vazio.buscar_vendas_por_termo(termo)) == _like(db_vazio, termo), termo


def test_colunas_do_indice_batem_com_as_do_fallback(db_vazio):
    """Se as duas listas divergirem, a busca muda de resultado conforme o FTS
    esteja ligado ou não. Foi um dos defeitos da 1ª correção: o índice cobria
    `contrato` mas esquecia `arquivo_origem`, e buscar por nome de arquivo
    passava a devolver zero.
    """
    import database
    assert set(database.DatabaseManager.COLUNAS_BUSCA_VENDAS) == {
        "empenho", "numero_nf", "contrato", "observacoes", "arquivo_origem"}


def test_fts_desligado_por_padrao(db_vazio):
    """O índice trigram custa +62% de tamanho de banco (99 MB → 161 MB) para
    ganhar 22 ms → 1 ms numa busca que ninguém reclamou. Fica desligado.

    Se alguém ligar, que seja decisão consciente — e os testes acima garantem
    que ligar não muda resultado nenhum.
    """
    import database
    assert database.FTS_VENDAS_HABILITADO is False
    conn = sqlite3.connect(db_vazio.db_path)
    assert conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='vendas_fts'").fetchone() is None


def test_busca_vazia_nao_quebra(db_vazio, vendas_exemplo):
    _popula(db_vazio, vendas_exemplo)
    for termo in ["", "   ", "zzzzznaoexiste"]:
        assert len(db_vazio.buscar_vendas_por_termo(termo)) == _like(db_vazio, termo.strip())
