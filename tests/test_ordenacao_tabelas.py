"""Ordenação pelo cabeçalho em Títulos + ordem da tela no e-mail (23/11/2026).

Pedido do Luiz: na Inadimplência (e nas outras visões de Títulos) classificar
por valor, data e A–Z clicando no cabeçalho, e o e-mail sair na mesma ordem.

Três guardas:
  1. `utils/ordenacao.js` de verdade, via Node (scripts/ordenacao_cli.mjs);
  2. o servidor monta o rascunho do Outlook na ordem dos `ndocs` recebidos —
     antes o `IN (...)` do SQLite devolvia na ordem do banco;
  3. TitulosPage: as 3 tabelas têm cabeçalho clicável e nada que sai da tela
     lê `rows` cru (Copiar, Email Outlook, Notificação, Selecionar todos).
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
CLI = RAIZ / "scripts" / "ordenacao_cli.mjs"
PAGINA = RAIZ / "web/frontend/src/pages/TitulosPage.jsx"


def _ordenar(rows, col, dir="asc", tipo="texto"):
    node = shutil.which("node")
    if not node:
        pytest.skip("node não instalado")
    r = subprocess.run(
        [node, str(CLI)], input=json.dumps({"rows": rows, "col": col, "dir": dir, "tipo": tipo}),
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _ids(rows):
    return [r["id"] for r in rows]


# ---------------------------------------------------------------- 1. régua JS
def test_valor_numerico_e_vazio_no_fim_nas_duas_direcoes():
    rows = [
        {"id": "a", "v": 4520.82}, {"id": "b", "v": "R$ 36.326,64"},
        {"id": "c", "v": ""}, {"id": "d", "v": 167.4}, {"id": "e", "v": "—"},
    ]
    assert _ids(_ordenar(rows, "v", "asc", "num")) == ["d", "a", "b", "c", "e"]
    assert _ids(_ordenar(rows, "v", "desc", "num")) == ["b", "a", "d", "c", "e"]


def test_datas_nos_tres_formatos_do_sistema():
    rows = [
        {"id": "br", "d": "29/05/2026"},          # tela da Inadimplência
        {"id": "sap", "d": "03.10.2025"},         # venc_liq dos Títulos (SAP)
        {"id": "iso", "d": "2026-06-10 00:00:00"},  # data_pagamento
        {"id": "sem", "d": None},
    ]
    assert _ids(_ordenar(rows, "d", "desc", "data")) == ["iso", "br", "sap", "sem"]
    assert _ids(_ordenar(rows, "d", "asc", "data")) == ["sap", "br", "iso", "sem"]


def test_mes_por_calendario_e_nao_por_alfabeto():
    rows = [
        {"id": "nov", "m": "NOVEMBRO/2026"}, {"id": "perda", "m": "PERDA"},
        {"id": "ago", "m": "AGOSTO/2026"}, {"id": "out25", "m": "OUTUBRO/2025"},
    ]
    assert _ids(_ordenar(rows, "m", "asc", "mes")) == ["out25", "ago", "nov", "perda"]


def test_a_z_em_portugues_ignora_acento_e_caixa_e_mantem_empate():
    rows = [
        {"id": 1, "c": "estado do piaui"}, {"id": 2, "c": "ÁGUA BRANCA"},
        {"id": 3, "c": "Estado da Paraiba"}, {"id": 4, "c": "ESTADO DO PIAUI"},
    ]
    # empate (1 e 4) mantém a ordem do servidor
    assert _ids(_ordenar(rows, "c", "asc")) == [2, 3, 1, 4]
    assert _ids(_ordenar(rows, "c", "desc")) == [1, 4, 3, 2]


def test_dias_negativos_ordenam_como_numero():
    rows = [{"id": "x", "d": 129}, {"id": "y", "d": "-22"}, {"id": "z", "d": "18"}]
    assert _ids(_ordenar(rows, "d", "asc", "num")) == ["y", "z", "x"]


def test_sem_coluna_devolve_ordem_original():
    rows = [{"id": 2}, {"id": 1}]
    assert _ids(_ordenar(rows, None)) == [2, 1]


# ------------------------------------------------- 2. e-mail na ordem da tela
def test_rascunho_outlook_segue_a_ordem_dos_ndocs(db_vazio):
    from services.titulos_service import TitulosService

    conn = db_vazio.get_connection()
    for ndoc, montante in [("100", 10.0), ("200", 20.0), ("300", 30.0)]:
        conn.execute(
            "INSERT INTO titulos (ndoc, nome, montante, venc_liq, referencia, texto) VALUES (?,?,?,?,?,?)",
            (ndoc, "ESTADO X", montante, "01.01.2026", f"T{ndoc}", "NF"),
        )
    conn.commit()
    conn.close()

    svc = TitulosService(db_vazio)
    for ordem in (["300", "100", "200"], ["200", "300", "100"]):
        corpo = svc.preparar_email_cobranca(ordem)["corpo"]
        posicoes = [corpo.index(f"Título T{n}") for n in ordem]
        assert posicoes == sorted(posicoes), ordem


# ------------------------------------------------------- 3. guarda da tela
def test_titulos_tem_cabecalho_ordenavel_e_saidas_usam_a_ordem_da_tela():
    src = PAGINA.read_text(encoding="utf-8")
    # as 3 visões ordenam e guardam a ordem escolhida
    for chave in ("titulos_abertos_ordem", "titulos_inad_ordem", "titulos_risco_ordem"):
        assert f"'{chave}'" in src, chave
    assert src.count("<ThOrdenavel") == 3
    # nada que sai da tela lê a lista crua
    assert "rows.filter(r => selecionados.includes(" not in src
    assert "rows.map(r => r.cliente + r.titulo)" not in src.replace("rowsOrd.map", "")
    assert "{ ndocs: selecionados }" not in src.replace("'/titulos/pago-batch', { ndocs: selecionados }", "")
    assert "naOrdemDaTela(selecionados, rowsOrdenadas" in src
