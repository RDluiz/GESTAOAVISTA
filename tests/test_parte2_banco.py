"""Parte 2 da varredura de 10/11/2026 — banco: índices, DDL em leitura, cache comprimido.

Plano/relato: doc do projeto `claude/varredura_limpeza_20261110.md`, Parte 2.
"""


def _indices(conn, tabela):
    return {r[1] for r in conn.execute(f"PRAGMA index_list({tabela})")}


def test_banco_novo_ja_nasce_com_indices_de_contrato_e_empenho(db_vazio):
    """E4: os índices eram criados ANTES do ALTER que adiciona as colunas — num
    banco novo (servidor!) só apareciam no 2º boot, com um warning no 1º."""
    conn = db_vazio.get_connection()
    idx = _indices(conn, "vendas")
    assert {"idx_vendas_contrato", "idx_vendas_empenho"} <= idx


# --- E1/P2: garantir_tabela(s) roda uma vez por banco em cada processo ------

import importlib

import pytest

GARANTIDORES = [
    ("services.dados_publicos.repositorio", "garantir_tabelas"),
    ("services.dados_publicos.cruzamento", "garantir_tabelas"),
    ("services.kpi_processos", "garantir_tabelas"),
    ("services.kpi_produtos", "garantir_tabela"),
    ("services.kpi_nao_captados", "garantir_tabelas"),
    ("services.kpi_dl_andamento", "garantir_tabela"),
    ("services.kpi_painel", "garantir_tabelas"),
    ("services.kpi_ligacao", "garantir_tabela"),
    ("services.orgao_vinculos", "garantir_tabela"),
]


@pytest.mark.parametrize("modulo,nome", GARANTIDORES)
def test_garantir_tabelas_so_abre_o_banco_na_primeira_vez(db_vazio, monkeypatch, modulo, nome):
    """Visto no log de 08/11/2026: rota de LEITURA criava/alterava tabela a cada
    requisição e batia em `database is locked` durante a coleta. A leitura
    não pode abrir conexão de DDL toda vez."""
    fn = getattr(importlib.import_module(modulo), nome)
    fn(db_vazio)                                  # 1ª vez: cria
    abertas = []
    original = db_vazio.get_connection
    monkeypatch.setattr(db_vazio, "get_connection",
                        lambda *a, **k: abertas.append(1) or original(*a, **k))
    fn(db_vazio)                                  # 2ª vez: não toca no banco
    assert abertas == []
    fn(db_vazio, forcar=True)                     # coleta/migração pode forçar
    assert abertas, "forcar=True tem que executar de novo"


# --- S1: cache de itens comprimido ------------------------------------------
# Medido em 10/11/2026: pncp_itens_cache = 538 MB (46% do banco); zlib nível 6
# numa amostra levou 17,5 MB a 1,6 MB (9%) — o JSON repete o nome dos 15
# campos em cada um do 1 milhão de itens.

import json
import sqlite3

from services import pncp_service as svc

ITENS = [{"numeroItem": i, "descricao": f"RITUXIMABE 500MG FRASCO {i}", "quantidade": 10,
          "situacaoCompraItemNome": "Homologado"} for i in range(1, 41)]


def _bruto(db, chave):
    conn = db.get_connection()
    try:
        return conn.execute("SELECT itens FROM pncp_itens_cache WHERE chave=?", (chave,)).fetchone()[0]
    finally:
        conn.close()


def test_empacotar_e_desempacotar_sao_inversas():
    texto = json.dumps(ITENS, ensure_ascii=False)
    pacote = svc.empacotar_itens(texto)
    assert isinstance(pacote, bytes) and len(pacote) < len(texto) / 3
    assert svc.desempacotar_itens(pacote) == texto


def test_desempacotar_aceita_linha_antiga_em_texto_e_nulo():
    assert svc.desempacotar_itens('[{"a":1}]') == '[{"a":1}]'
    assert svc.desempacotar_itens(None) == ""
    assert svc.desempacotar_itens(memoryview(svc.empacotar_itens("[]"))) == "[]"


def test_gravar_guarda_comprimido_e_ler_devolve_o_json(db_vazio):
    svc._gravar_cache_itens(db_vazio, "07954571000104-2026-9", ITENS)
    assert isinstance(_bruto(db_vazio, "07954571000104-2026-9"), bytes)
    lido = svc._ler_cache_itens(db_vazio, "07954571000104-2026-9")
    assert [i["numeroItem"] for i in json.loads(lido["itens"])] == list(range(1, 41))


def test_ler_linha_antiga_em_texto_continua_funcionando(db_vazio):
    conn = db_vazio.get_connection()
    conn.execute("INSERT INTO pncp_itens_cache (chave, itens) VALUES (?,?)",
                 ("07954571000104-2025-1", json.dumps(ITENS)))
    conn.commit(); conn.close()
    lido = svc._ler_cache_itens(db_vazio, "07954571000104-2025-1")
    assert len(json.loads(lido["itens"])) == 40


def test_marcar_suspeitas_no_teto_conta_itens_comprimidos_e_em_texto(db_vazio):
    svc._gravar_cache_itens(db_vazio, "07954571000104-2026-9", ITENS)            # comprimido, 40
    conn = db_vazio.get_connection()
    conn.execute("INSERT INTO pncp_itens_cache (chave, itens) VALUES (?,?)",
                 ("07954571000104-2025-1", json.dumps(ITENS)))                   # texto, 40
    conn.execute("INSERT INTO pncp_itens_cache (chave, itens) VALUES (?,?)",
                 ("07954571000104-2025-2", json.dumps(ITENS[:7])))               # texto, 7
    conn.commit(); conn.close()
    assert svc.marcar_suspeitas_no_teto(db_vazio, 40) == 2
    assert svc.marcar_suspeitas_no_teto(db_vazio, 40) == 0, "idempotente"


def test_comprimir_cache_converte_o_acervo_sem_mudar_os_itens(db_vazio):
    conn = db_vazio.get_connection()
    conn.execute("INSERT INTO pncp_itens_cache (chave, itens) VALUES (?,?)", ("a-2025-1", json.dumps(ITENS)))
    conn.execute("INSERT INTO pncp_itens_cache (chave, itens) VALUES (?,?)", ("a-2025-2", "isto nao e json"))
    conn.commit()
    rel = svc.comprimir_cache_itens(conn, aplicar=False)
    assert rel["a_comprimir"] == 2 and isinstance(_bruto(db_vazio, "a-2025-1"), str), "simulação não grava"
    rel = svc.comprimir_cache_itens(conn, aplicar=True)
    assert rel["comprimidas"] == 2 and rel["itens_antes"] == rel["itens_depois"] == 40
    assert isinstance(_bruto(db_vazio, "a-2025-1"), bytes)
    assert svc.desempacotar_itens(_bruto(db_vazio, "a-2025-2")) == "isto nao e json", "lixo é preservado byte a byte"
    assert svc.comprimir_cache_itens(conn, aplicar=True)["comprimidas"] == 0, "rodar de novo não faz nada"
    conn.close()


def test_backfill_de_situacao_le_cache_comprimido(db_vazio):
    ncp = "07954571000104-1-000009/2026"
    svc._gravar_cache_itens(db_vazio, "07954571000104-2026-9",
                            [{"numeroItem": 2, "situacaoCompraItemNome": "Deserto"}], numero_controle=ncp)
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, numero_controle,
                    numero_controle_pncp, numero_item, status, encerramento_proposta)
                    VALUES ('07954571000104','X',?,?, '2','INDEFINIDO','2026-01-01')""", (ncp, ncp))
    conn.commit()
    assert svc.backfill_situacao_item(conn, aplicar=True)["status_para_sem_vencedor"] == 1
    conn.close()


def test_guarda_nao_memoriza_objeto_sem_caminho():
    """`id(db)` é reaproveitado pelo Python depois que o objeto morre: memorizar
    por ele fazia um banco NOVO parecer "já garantido" (visto na suíte:
    `no such table: kpi_cargas`). Sem caminho conhecido, executa sempre."""
    from services.ddl_unico import uma_vez_por_banco
    chamadas = []

    @uma_vez_por_banco
    def garantir(db):
        chamadas.append(1)

    class SemCaminho:
        pass
    garantir(SemCaminho()); garantir(SemCaminho())
    obj = SemCaminho(); garantir(obj); garantir(obj)
    assert len(chamadas) == 4
