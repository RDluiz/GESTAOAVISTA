"""Dados extras de contrato por órgão: chave (cnpj_orgao, contrato, descricao).

Item 10 da lista de riscos, Fase 1 da rodada de 07/12/2026.

O defeito: `contratos_info_extra` (CMM manual, prioridade, oportunidade,
estoque da secretaria, nº de pacientes) era chaveada só por (contrato,
descricao). O mesmo número de contrato existe em órgãos diferentes — no
`dados.db` de 07/12/2026, 2.185 números de contrato aparecem em mais de um
CNPJ e 647 pares (contrato, item) também. Então o CMM digitado para o
contrato "001/2025" de SP aparecia no "001/2025" de PE, e editar um
sobrescrevia o outro.

A correção, travada aqui:
- a chave passa a ter o CNPJ do órgão (só a parte que importa: sem espaço nas
  pontas e sem . / -, a mesma regra da junção em SQL);
- a migração preenche o CNPJ quando o (contrato, item) existe em UM só órgão.
  Com mais de um, não adivinha: a linha fica sem CNPJ (não aparece em tela
  nenhuma) e entra no relatório. Antes de mexer, faz backup do banco;
- o JSON de backup dos extras mora AO LADO do banco que ele protege. Antes
  morava na pasta do sistema: todo teste com `db_vazio` importava as linhas
  reais do arquivo de produção, e um teste que gravasse dado extra gravaria
  nele;
- a junção tolera espaço nas pontas do número do contrato (27 linhas reais
  em 07/12/2026), que antes perdiam o dado extra ao recarregar a tela.
"""
import json
import re
import sqlite3
import zipfile
from pathlib import Path

import pandas as pd
import pytest

import database


CNPJ_SP = "46.374.500/0038-86"
CNPJ_PE = "10.572.048/0001-28"
CNPJ_PB = "08.778.268/0001-60"

# O esquema de contratos_info_extra como está no dados.db de produção em
# 07/12/2026 (copiado do sqlite_master), com as colunas antigas
# consumo_medio_mes e previsao_compra que o código atual nem cria mais.
ESQUEMA_ANTIGO = """CREATE TABLE contratos_info_extra (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                contrato TEXT,
                descricao TEXT,
                qtd_pacientes INTEGER DEFAULT 0,
                estoque_manual REAL DEFAULT NULL,
                data_atualizacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            , estoque_secretaria REAL DEFAULT NULL, estoque_calculado REAL DEFAULT NULL, consumo_medio_mes REAL DEFAULT NULL, previsao_compra TEXT DEFAULT NULL, prioridade TEXT DEFAULT NULL, oportunidade TEXT DEFAULT NULL, estoque_secretaria_data TIMESTAMP DEFAULT NULL, cmm_override REAL DEFAULT NULL)"""
INDICE_ANTIGO = "CREATE UNIQUE INDEX idx_contratos_info ON contratos_info_extra(contrato, descricao)"


@pytest.fixture(autouse=True)
def _pasta_do_sistema_falsa(tmp_path, monkeypatch):
    """Nenhum teste deste arquivo lê ou grava a pasta real do sistema, nem
    com o código antigo (que buscava o JSON lá)."""
    falsa = tmp_path / "pasta_do_sistema"
    falsa.mkdir()
    monkeypatch.setattr(database, "_get_runtime_dir", lambda: falsa)
    monkeypatch.delenv("ONCOPROD_DB", raising=False)
    return falsa


def _contrato(db, cnpj, contrato, descricao, uf, orgao=None):
    with sqlite3.connect(db.db_path) as conn:
        conn.execute(
            "INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, descricao, laboratorio, vigencia) "
            "VALUES (?, ?, ?, ?, ?, 'NOVARTIS', '2027-12-31')",
            (contrato, cnpj, orgao or f"ORGAO {uf}", uf, descricao))
    conn.close()


def _por_uf(db):
    df = db.carregar_contratos_gerencial()
    return {r["uf_cliente"]: r for _, r in df.iterrows()}


def _linhas_extra(caminho):
    conn = sqlite3.connect(str(caminho))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM contratos_info_extra ORDER BY id")]
    finally:
        conn.close()


def _vazio(v):
    return v is None or (isinstance(v, float) and pd.isna(v))


# ── A chave por órgão ────────────────────────────────────────────────────


def test_mesmo_contrato_em_sp_e_pe_guarda_cmm_e_prioridade_separados(db_vazio):
    _contrato(db_vazio, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    _contrato(db_vazio, CNPJ_PE, "001/2025", "XOLAIR 150MG", "PE")

    assert db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "10",
                                         cnpj_orgao=CNPJ_SP)[0]
    assert db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "prioridade", "P0",
                                         cnpj_orgao=CNPJ_PE)[0]

    linhas = _por_uf(db_vazio)
    assert linhas["SP"]["cmm_override"] == 10.0
    assert _vazio(linhas["SP"]["prioridade"])
    assert linhas["PE"]["prioridade"] == "P0"
    assert _vazio(linhas["PE"]["cmm_override"])


def test_editar_um_orgao_nao_altera_o_outro(db_vazio):
    _contrato(db_vazio, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    _contrato(db_vazio, CNPJ_PE, "001/2025", "XOLAIR 150MG", "PE")
    db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "10", cnpj_orgao=CNPJ_SP)
    db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "20", cnpj_orgao=CNPJ_PE)

    db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "15", cnpj_orgao=CNPJ_SP)

    linhas = _por_uf(db_vazio)
    assert linhas["SP"]["cmm_override"] == 15.0
    assert linhas["PE"]["cmm_override"] == 20.0
    assert len(_linhas_extra(db_vazio.db_path)) == 2


def test_cnpj_com_ou_sem_pontuacao_e_a_mesma_chave(db_vazio):
    _contrato(db_vazio, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "prioridade", "P1", cnpj_orgao=CNPJ_SP)
    db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "prioridade", "P2",
                                  cnpj_orgao=" 46374500003886 ")

    linhas = _linhas_extra(db_vazio.db_path)
    assert len(linhas) == 1
    assert linhas[0]["cnpj_orgao"] == "46374500003886"
    assert _por_uf(db_vazio)["SP"]["prioridade"] == "P2"


def test_sem_cnpj_nao_grava(db_vazio):
    _contrato(db_vazio, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    for sem in (None, "", "   "):
        ok, msg = db_vazio.salvar_info_contrato("001/2025", "XOLAIR 150MG", "prioridade", "P0",
                                                cnpj_orgao=sem)
        assert ok is False
        assert "CNPJ" in msg
    assert _linhas_extra(db_vazio.db_path) == []


def test_contrato_com_espaco_nas_pontas_recebe_o_dado_extra(db_vazio):
    # 27 linhas reais de `contratos` têm espaço nas pontas do número
    # ("395/2019 "); a rota grava o número sem espaço e a junção antiga
    # (igualdade exata) nunca achava o dado de volta.
    _contrato(db_vazio, CNPJ_SP, "395/2019 ", "XOLAIR 150MG", "SP")
    db_vazio.salvar_info_contrato("395/2019", "XOLAIR 150MG", "prioridade", "P0", cnpj_orgao=CNPJ_SP)

    assert _por_uf(db_vazio)["SP"]["prioridade"] == "P0"


def test_linha_sem_cnpj_nao_aparece_em_orgao_nenhum(db_vazio):
    # A linha ambígua que a migração não resolveu fica sem CNPJ e não pode
    # voltar a aparecer nos dois órgãos — era justamente o defeito.
    _contrato(db_vazio, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    _contrato(db_vazio, CNPJ_PE, "001/2025", "XOLAIR 150MG", "PE")
    # nem num contrato importado sem CNPJ (vazio ou nulo), que daria '' também
    _contrato(db_vazio, "", "001/2025", "XOLAIR 150MG", "RJ")
    _contrato(db_vazio, None, "001/2025", "XOLAIR 150MG", "ES")
    with sqlite3.connect(db_vazio.db_path) as conn:
        conn.execute("INSERT INTO contratos_info_extra (cnpj_orgao, contrato, descricao, prioridade) "
                     "VALUES ('', '001/2025', 'XOLAIR 150MG', 'P3')")
    conn.close()

    linhas = _por_uf(db_vazio)
    for uf in ("SP", "PE", "RJ", "ES"):
        assert _vazio(linhas[uf]["prioridade"]), uf


@pytest.mark.parametrize("valor", [
    "08.778.268/0001-60", " 08.778.268/0001-60 ", "08778268000160", "08 778.268/0001-60",
    "", "   ", None, "\t08.778.268/0001-60",
])
def test_chave_do_cnpj_igual_no_python_e_no_sql(valor):
    """A junção compara o que o Python gravou com o que o SQL calcula: as
    duas regras precisam dar o mesmo texto, senão o dado some da tela sem
    erro nenhum."""
    conn = sqlite3.connect(":memory:")
    try:
        sql = conn.execute("SELECT " + database.SQL_CHAVE_CNPJ.format("?"), (valor,)).fetchone()[0]
    finally:
        conn.close()
    assert database.chave_cnpj(valor) == sql


# ── JSON de backup dos extras ────────────────────────────────────────────


def test_json_de_backup_fica_ao_lado_do_banco(tmp_path, _pasta_do_sistema_falsa):
    # Um JSON na "pasta do sistema" (lá ficava o de produção) não pode ser
    # importado por um banco de outra pasta, nem receber o que ele grava.
    json_sistema = _pasta_do_sistema_falsa / "contratos_info_extra_backup.json"
    json_sistema.write_text(json.dumps({"9|X": {"contrato": "9", "descricao": "X", "prioridade": "P0"}}),
                            encoding="utf-8")
    antes = json_sistema.read_bytes()
    pasta = tmp_path / "banco"
    pasta.mkdir()

    db = database.DatabaseManager(str(pasta / "teste.db"))
    assert _linhas_extra(db.db_path) == []

    _contrato(db, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    assert db.salvar_info_contrato("001/2025", "XOLAIR 150MG", "prioridade", "P0", cnpj_orgao=CNPJ_SP)[0]
    assert json_sistema.read_bytes() == antes
    ao_lado = json.loads((pasta / "contratos_info_extra_backup.json").read_text(encoding="utf-8"))
    assert list(ao_lado.values()) == [{"cnpj_orgao": "46374500003886", "contrato": "001/2025",
                                       "descricao": "XOLAIR 150MG", "prioridade": "P0"}]


def test_restauracao_do_json_respeita_o_orgao(tmp_path):
    caminho = tmp_path / "dados.db"
    db = database.DatabaseManager(str(caminho))
    _contrato(db, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    _contrato(db, CNPJ_PE, "001/2025", "XOLAIR 150MG", "PE")
    db.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "10", cnpj_orgao=CNPJ_SP)
    db.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "20", cnpj_orgao=CNPJ_PE)
    with sqlite3.connect(str(caminho)) as conn:
        conn.execute("DELETE FROM contratos_info_extra")  # banco perdeu os extras
    conn.close()

    db2 = database.DatabaseManager(str(caminho))  # a subida restaura do JSON

    linhas = _por_uf(db2)
    assert linhas["SP"]["cmm_override"] == 10.0
    assert linhas["PE"]["cmm_override"] == 20.0
    assert len(_linhas_extra(caminho)) == 2


def test_restauracao_so_regrava_a_linha_que_difere_do_json(tmp_path):
    # 07/12/2026 (Fase 4A-2): a restauração roda em toda subida. Linha igual
    # ao JSON fica como está (data inclusive); linha que difere (o banco
    # voltou de um backup mais velho que o JSON) recebe o valor e data nova.
    caminho = tmp_path / "dados.db"
    db = database.DatabaseManager(str(caminho))
    _contrato(db, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    _contrato(db, CNPJ_PE, "001/2025", "XOLAIR 150MG", "PE")
    db.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "10", cnpj_orgao=CNPJ_SP)
    db.salvar_info_contrato("001/2025", "XOLAIR 150MG", "cmm_override", "20", cnpj_orgao=CNPJ_PE)
    with sqlite3.connect(str(caminho)) as conn:
        conn.execute("UPDATE contratos_info_extra SET data_atualizacao = '2000-01-01 00:00:00'")
        conn.execute("UPDATE contratos_info_extra SET cmm_override = 99 WHERE cnpj_orgao = ?",
                     (database.chave_cnpj(CNPJ_SP),))
    conn.close()

    database.DatabaseManager(str(caminho))          # a subida restaura do JSON

    sp, pe = (next(r for r in _linhas_extra(caminho) if r["cnpj_orgao"] == database.chave_cnpj(c))
              for c in (CNPJ_SP, CNPJ_PE))
    assert sp["cmm_override"] == 10.0
    assert sp["data_atualizacao"] != "2000-01-01 00:00:00"
    assert pe["cmm_override"] == 20.0
    assert pe["data_atualizacao"] == "2000-01-01 00:00:00"


# ── Migração do esquema antigo ───────────────────────────────────────────


def _banco_antigo(pasta, contratos, extras, json_legado=None):
    """Um dados.db como o de produção em 07/12/2026: tabela antiga, chave
    (contrato, descricao), e opcionalmente o JSON de backup antigo."""
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / "dados.db"
    database.DatabaseManager(str(caminho))  # esquema completo das outras tabelas
    conn = sqlite3.connect(str(caminho))
    try:
        conn.execute("DROP TABLE contratos_info_extra")
        conn.execute(ESQUEMA_ANTIGO)
        conn.execute(INDICE_ANTIGO)
        conn.execute("DELETE FROM app_meta WHERE chave LIKE 'info_extra%'")
        for cnpj, ct, ds, uf, orgao in contratos:
            conn.execute(
                "INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, descricao) VALUES (?, ?, ?, ?, ?)",
                (ct, cnpj, orgao, uf, ds))
        for linha in extras:
            cols = list(linha)
            conn.execute(f"INSERT INTO contratos_info_extra ({', '.join(cols)}) "
                         f"VALUES ({', '.join('?' * len(cols))})", [linha[c] for c in cols])
        conn.commit()
    finally:
        conn.close()
    json_path = pasta / "contratos_info_extra_backup.json"
    if json_legado is not None:
        json_path.write_text(json.dumps(json_legado, ensure_ascii=False), encoding="utf-8")
    elif json_path.exists():
        json_path.unlink()
    return caminho


CONTRATOS_REAIS = [
    # Casos tirados do dados.db de 07/12/2026.
    (CNPJ_PB, "12398-11-2025", "JAKAVI 10MG C 60 COMP", "PB", "SECRDE ESTADO DA SAUDE DA PARAIBA"),
    # 90201/2025 TAFINLAR existe em SP e na PB: ambígua.
    (CNPJ_SP, "90201/2025", "TAFINLAR 75 MG C 120 CAPS", "SP", "SAO PAULO SECRETARIA DA SAUDE  ARAC"),
    (CNPJ_PB, "90201/2025", "TAFINLAR 75 MG C 120 CAPS", "PB", "SECRDE ESTADO DA SAUDE DA PARAIBA"),
    # 90201/2025 MEKINIST só na PB: preenche.
    (CNPJ_PB, "90201/2025", "MEKINIST 2MG C 30 COMP REV", "PB", "SECRDE ESTADO DA SAUDE DA PARAIBA"),
    # Mesmo órgão, o item aparece em 2 linhas do contrato: continua um CNPJ só.
    (CNPJ_PB, "12840-01-2026", "REVOLADE 25 MG C  14 COMPR. REV.", "PB", "SECRDE ESTADO DA SAUDE DA PARAIBA"),
    (CNPJ_PB, "12840-01-2026", "REVOLADE 25 MG C  14 COMPR. REV.", "PB", "SECRDE ESTADO DA SAUDE DA PARAIBA"),
]
EXTRAS_REAIS = [
    {"id": 8, "contrato": "12398-11-2025", "descricao": "JAKAVI 10MG C 60 COMP", "estoque_secretaria": 9.0,
     "estoque_secretaria_data": "2026-10-05", "cmm_override": 5.0, "prioridade": "P0",
     "oportunidade": "ESTIMATIVA", "consumo_medio_mes": 4.5, "previsao_compra": "2026-12"},
    {"id": 18, "contrato": "12840-01-2026", "descricao": "REVOLADE 25 MG C  14 COMPR. REV.",
     "estoque_secretaria": 265.0, "estoque_secretaria_data": "2026-11-11", "cmm_override": 283.0,
     "prioridade": "P0", "oportunidade": "ESTIMATIVA"},
    {"id": 26, "contrato": "90201/2025", "descricao": "MEKINIST 2MG C 30 COMP REV", "prioridade": "P1"},
    {"id": 27, "contrato": "90201/2025", "descricao": "TAFINLAR 75 MG C 120 CAPS", "prioridade": "P1"},
    # o contrato saiu da planilha: sem correspondência
    {"id": 2, "contrato": "02-11-2016/J", "descricao": "KEPPRA 250 MG C 30 COMP REV C1", "prioridade": ""},
]
JSON_LEGADO = {
    "12398-11-2025||JAKAVI 10MG C 60 COMP": {
        "contrato": "12398-11-2025", "descricao": "JAKAVI 10MG C 60 COMP", "oportunidade": "ESTIMATIVA",
        "cmm_override": "5", "estoque_secretaria": "9", "estoque_secretaria_data": "2026-10-05"},
    "90201/2025||TAFINLAR 75 MG C 120 CAPS": {
        "contrato": "90201/2025", "descricao": "TAFINLAR 75 MG C 120 CAPS", "prioridade": "P1"},
}


def _por_id(caminho):
    return {r["id"]: r for r in _linhas_extra(caminho)}


def test_migracao_preenche_o_cnpj_quando_ha_um_orgao_so(tmp_path):
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS)

    db = database.DatabaseManager(str(caminho))

    linhas = _por_id(caminho)
    assert linhas[8]["cnpj_orgao"] == "08778268000160"
    assert linhas[18]["cnpj_orgao"] == "08778268000160"
    assert linhas[26]["cnpj_orgao"] == "08778268000160"
    # Valores intactos, inclusive as colunas antigas que o código não usa
    assert (linhas[8]["cmm_override"], linhas[8]["prioridade"], linhas[8]["estoque_secretaria_data"],
            linhas[8]["consumo_medio_mes"], linhas[8]["previsao_compra"]) == \
        (5.0, "P0", "2026-10-05", 4.5, "2026-12")
    # E a tela do órgão certo enxerga o dado
    df = db.carregar_contratos_gerencial()
    jakavi = df[df["descricao"] == "JAKAVI 10MG C 60 COMP"].iloc[0]
    assert (jakavi["cmm_override"], jakavi["prioridade"]) == (5.0, "P0")
    revolade = df[df["descricao"] == "REVOLADE 25 MG C  14 COMPR. REV."]
    assert list(revolade["estoque_secretaria"]) == [265.0, 265.0]


def test_migracao_nao_adivinha_e_relata_ambigua_e_sem_correspondencia(tmp_path):
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS)

    db = database.DatabaseManager(str(caminho))

    linhas = _por_id(caminho)
    assert linhas[27]["cnpj_orgao"] == ""          # TAFINLAR: SP e PB
    assert linhas[27]["prioridade"] == "P1"        # a linha fica, com o valor
    assert linhas[2]["cnpj_orgao"] == ""           # KEPPRA: contrato sumiu
    assert len(linhas) == len(EXTRAS_REAIS)
    # A TAFINLAR não aparece em nenhum dos dois órgãos
    df = db.carregar_contratos_gerencial()
    tafinlar = df[df["descricao"] == "TAFINLAR 75 MG C 120 CAPS"]
    assert len(tafinlar) == 2
    assert tafinlar["prioridade"].isna().all()

    relatorios = sorted((tmp_path / "prod" / "logs").glob("migracao_info_extra_cnpj_*.txt"))
    assert len(relatorios) == 1
    texto = relatorios[0].read_text(encoding="utf-8")
    assert "CNPJ preenchido: 3" in texto
    assert "Ambíguas (mais de um órgão): 1" in texto
    assert "Sem contrato correspondente: 1" in texto
    bloco_tafinlar = texto[texto.index("id 27"):]
    assert "90201/2025" in bloco_tafinlar and "TAFINLAR 75 MG C 120 CAPS" in bloco_tafinlar
    assert "prioridade=P1" in bloco_tafinlar
    assert CNPJ_SP in bloco_tafinlar and CNPJ_PB in bloco_tafinlar
    assert "id 2 " in texto and "02-11-2016/J" in texto


def test_migracao_faz_backup_do_banco_antes(tmp_path):
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS)

    database.DatabaseManager(str(caminho))

    zips = sorted((tmp_path / "prod" / "Backups").glob("backup_antes_info_extra_cnpj_*.zip"))
    assert len(zips) == 1
    restaurado = tmp_path / "restaurado"
    restaurado.mkdir()
    with zipfile.ZipFile(zips[0]) as zf:
        assert zf.namelist() == ["dados.db"]
        zf.extract("dados.db", restaurado)
    # O zip guarda o banco de ANTES: tabela antiga, sem o CNPJ, com as 5 linhas
    conn = sqlite3.connect(str(restaurado / "dados.db"))
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(contratos_info_extra)")]
        n = conn.execute("SELECT COUNT(*) FROM contratos_info_extra").fetchone()[0]
    finally:
        conn.close()
    assert "cnpj_orgao" not in cols
    assert n == len(EXTRAS_REAIS)
    # Nada de temporário esquecido na pasta
    assert sorted(p.name for p in (tmp_path / "prod" / "Backups").iterdir()) == [zips[0].name]
    texto = next((tmp_path / "prod" / "logs").glob("migracao_info_extra_cnpj_*.txt")).read_text(encoding="utf-8")
    assert zips[0].name in texto


def test_migracao_roda_duas_vezes_sem_duplicar(tmp_path):
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS, json_legado=JSON_LEGADO)
    database.DatabaseManager(str(caminho))
    # 07/12/2026 (Fase 4A-2): data antiga fixa = a 2ª subida em outro segundo,
    # sempre. Antes o teste dependia do relógio: cada subida regravava
    # data_atualizacao, e ele falhava quando as duas subidas caíam em segundos
    # diferentes (~1 vez em 3 na suíte completa).
    with sqlite3.connect(str(caminho)) as conn:
        conn.execute("UPDATE contratos_info_extra SET data_atualizacao = '2000-01-01 00:00:00'")
    conn.close()
    depois_da_1a = _linhas_extra(caminho)
    json_1a = (tmp_path / "prod" / "contratos_info_extra_backup.json").read_text(encoding="utf-8")

    db = database.DatabaseManager(str(caminho))          # 2ª subida
    assert _linhas_extra(caminho) == depois_da_1a
    # 2ª rodada forçada da migração (sem a marca de "já migrado"): nada muda
    with sqlite3.connect(str(caminho)) as conn:
        conn.execute("DELETE FROM app_meta WHERE chave = ?", (database.MARCA_MIGRACAO_INFO_EXTRA,))
    conn.close()
    db._preencher_cnpj_info_extra()
    assert _linhas_extra(caminho) == depois_da_1a
    assert (tmp_path / "prod" / "contratos_info_extra_backup.json").read_text(encoding="utf-8") == json_1a
    assert len(depois_da_1a) == len(EXTRAS_REAIS)


def test_segunda_subida_nao_refaz_backup_nem_relatorio(tmp_path, monkeypatch):
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS)
    database.DatabaseManager(str(caminho))
    # Conta as chamadas: dois zips no mesmo segundo teriam o mesmo nome.
    backups = []
    original = database.DatabaseManager._backup_antes_de_migrar
    monkeypatch.setattr(database.DatabaseManager, "_backup_antes_de_migrar",
                        lambda self, rotulo: backups.append(rotulo) or original(self, rotulo))
    database.DatabaseManager(str(caminho))
    assert backups == []          # 3 linhas seguem sem CNPJ, e mesmo assim não refaz (1 min no real)
    assert len(list((tmp_path / "prod" / "Backups").glob("*.zip"))) == 1
    assert len(list((tmp_path / "prod" / "logs").glob("migracao_info_extra_cnpj_*.txt"))) == 1


def test_ambigua_nao_e_resolvida_depois_quando_um_orgao_some(tmp_path):
    # A TAFINLAR ficou sem CNPJ porque existia em SP e na PB. Se o contrato
    # de SP sair da planilha, a linha NÃO pode ir sozinha para a PB: o valor
    # pode ter sido digitado para SP.
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS)
    database.DatabaseManager(str(caminho))
    with sqlite3.connect(str(caminho)) as conn:
        conn.execute("DELETE FROM contratos WHERE uf_cliente = 'SP'")
    conn.close()

    database.DatabaseManager(str(caminho))

    assert _por_id(caminho)[27]["cnpj_orgao"] == ""


def test_migracao_converte_o_json_antigo_sem_duplicar_na_restauracao(tmp_path):
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS, json_legado=JSON_LEGADO)

    database.DatabaseManager(str(caminho))

    dados = json.loads((tmp_path / "prod" / "contratos_info_extra_backup.json").read_text(encoding="utf-8"))
    assert set(dados) == {"08778268000160||12398-11-2025||JAKAVI 10MG C 60 COMP",
                          "90201/2025||TAFINLAR 75 MG C 120 CAPS"}
    assert dados["08778268000160||12398-11-2025||JAKAVI 10MG C 60 COMP"]["cnpj_orgao"] == "08778268000160"
    assert "cnpj_orgao" not in dados["90201/2025||TAFINLAR 75 MG C 120 CAPS"]
    # A restauração (que roda em toda subida) não cria linha nova
    linhas = _linhas_extra(caminho)
    assert len(linhas) == len(EXTRAS_REAIS)
    assert sum(1 for r in linhas if r["contrato"] == "12398-11-2025") == 1
    texto = next((tmp_path / "prod" / "logs").glob("migracao_info_extra_cnpj_*.txt")).read_text(encoding="utf-8")
    assert "JSON de backup: 2 entradas, 1 convertida(s), 1 mantida(s) sem CNPJ" in texto


def test_falha_no_meio_da_migracao_nao_deixa_metade_gravada(tmp_path, monkeypatch):
    caminho = _banco_antigo(tmp_path / "prod", CONTRATOS_REAIS, EXTRAS_REAIS)
    chamadas = {"n": 0}
    original = database._decidir_cnpj

    def quebra_na_segunda(candidatos):
        chamadas["n"] += 1
        if chamadas["n"] == 3:   # depois de a JAKAVI (id 8, a 2ª) já ter recebido o CNPJ
            raise RuntimeError("falha proposital no meio da migração")
        return original(candidatos)

    monkeypatch.setattr(database, "_decidir_cnpj", quebra_na_segunda)
    database.DatabaseManager(str(caminho))          # a subida não pode cair
    assert all(r["cnpj_orgao"] == "" for r in _linhas_extra(caminho))

    monkeypatch.setattr(database, "_decidir_cnpj", original)
    database.DatabaseManager(str(caminho))          # a subida seguinte completa
    assert _por_id(caminho)[8]["cnpj_orgao"] == "08778268000160"


def test_banco_novo_nao_faz_backup_nem_relatorio(tmp_path):
    database.DatabaseManager(str(tmp_path / "novo.db"))
    assert not (tmp_path / "Backups").exists()
    assert not (tmp_path / "logs").exists()


# ── Importação de contratos (nº de pacientes da planilha) ────────────────


def test_importar_contratos_grava_pacientes_por_orgao(db_vazio):
    df = pd.DataFrame({
        "CONTRATO": ["001/2025", "001/2025"],
        "CNPJ": [CNPJ_SP, CNPJ_PE],
        "ÓRGÃO": ["ORGAO SP", "ORGAO PE"],
        "UF CLIENTE": ["SP", "PE"],
        "DESCRIÇÃO": ["XOLAIR 150MG", "XOLAIR 150MG"],
        "DATA DO CONTRATO": ["2025-01-10", "2025-02-10"],
        "VIGÊNCIA": ["2027-01-10", "2027-02-10"],
        "PACIENTES": [3, 7],
    })
    ok, _ = db_vazio.inserir_contratos(df)
    assert ok

    linhas = _por_uf(db_vazio)
    assert linhas["SP"]["qtd_pacientes"] == 3
    assert linhas["PE"]["qtd_pacientes"] == 7


# ── Rotas ────────────────────────────────────────────────────────────────


@pytest.fixture
def cliente_cmm(mapa_isolado):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from app.deps import get_backend, get_current_user, require_admin_ou_supervisor
    from app.main import app

    backend = SimpleNamespace(db=mapa_isolado, contratos=SimpleNamespace(db=mapa_isolado))
    app.dependency_overrides[get_backend] = lambda: backend
    app.dependency_overrides[require_admin_ou_supervisor] = lambda: {"sub": "admin", "role": "admin"}
    app.dependency_overrides[get_current_user] = lambda: {"sub": "admin", "role": "admin"}
    try:
        yield TestClient(app), mapa_isolado
    finally:
        for dep in (get_backend, require_admin_ou_supervisor, get_current_user):
            app.dependency_overrides.pop(dep, None)


def test_rota_grava_no_orgao_informado(cliente_cmm):
    client, db = cliente_cmm
    _contrato(db, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")
    _contrato(db, CNPJ_PE, "001/2025", "XOLAIR 150MG", "PE")

    r = client.post("/api/cmm/info_contrato", json={
        "cnpj": CNPJ_PE, "contrato": "001/2025", "descricao": "XOLAIR 150MG",
        "campo": "cmm_override", "valor": "42"})

    assert r.status_code == 200, r.text
    linhas = _por_uf(db)
    assert linhas["PE"]["cmm_override"] == 42.0
    assert _vazio(linhas["SP"]["cmm_override"])


def test_rota_sem_cnpj_pede_para_recarregar_a_tela(cliente_cmm):
    # A tela aberta antes da atualização não manda o CNPJ: recusa, não chuta.
    client, db = cliente_cmm
    _contrato(db, CNPJ_SP, "001/2025", "XOLAIR 150MG", "SP")

    r = client.post("/api/cmm/info_contrato", json={
        "contrato": "001/2025", "descricao": "XOLAIR 150MG", "campo": "prioridade", "valor": "P0"})

    assert r.status_code == 409
    assert "recarregue" in r.json()["detail"].lower()
    assert _linhas_extra(db.db_path) == []


def test_rota_com_cnpj_vazio_explica_que_o_contrato_esta_sem_cnpj(cliente_cmm):
    client, db = cliente_cmm

    r = client.post("/api/cmm/info_contrato", json={
        "cnpj": "", "contrato": "001/2025", "descricao": "XOLAIR 150MG",
        "campo": "prioridade", "valor": "P0"})

    assert r.status_code == 400
    assert "sem CNPJ" in r.json()["detail"]
    assert _linhas_extra(db.db_path) == []


def test_cmm_por_contrato_devolve_o_cnpj_de_cada_linha(cliente_cmm, monkeypatch):
    from app.routers import cmm

    base = pd.DataFrame([
        {"contrato": "001/2025", "cnpj": CNPJ_SP, "orgao": "ORGAO SP", "uf_cliente": "SP",
         "descricao": "XOLAIR 150MG", "laboratorio": "NOVARTIS", "_tem_venda_item": True},
        {"contrato": "001/2025", "cnpj": CNPJ_PE, "orgao": "ORGAO PE", "uf_cliente": "PE",
         "descricao": "XOLAIR 150MG", "laboratorio": "NOVARTIS", "_tem_venda_item": True},
    ])
    monkeypatch.setattr(cmm, "_get_cmm_base", lambda backend, user_ufs=None: base.copy())
    client, _ = cliente_cmm

    r = client.get("/api/cmm/")

    assert r.status_code == 200, r.text
    assert sorted(d["CNPJ"] for d in r.json()["dados"]) == sorted([CNPJ_SP, CNPJ_PE])


# ── Tela ─────────────────────────────────────────────────────────────────


def test_tela_do_cmm_manda_e_compara_o_cnpj():
    jsx = (Path(__file__).resolve().parents[1] / "web" / "frontend" / "src" / "pages" / "CmmPage.jsx"
           ).read_text(encoding="utf-8")
    salvar = jsx[jsx.index("async function salvarCampo"):]
    salvar = salvar[:salvar.index("\n  }\n")]
    # manda o CNPJ da linha
    assert re.search(r"api\.post\('/cmm/info_contrato',\s*\{[^}]*\bcnpj\b", salvar)
    # a atualização local só mexe na linha do mesmo órgão
    assert re.search(r"r\.CNPJ[^\n]*===\s*cnpj", salvar)
    # o indicador de "salvando" também separa por órgão
    assert re.search(r"const editKey = row => \(row\.CNPJ \?\? ''\)", jsx)
