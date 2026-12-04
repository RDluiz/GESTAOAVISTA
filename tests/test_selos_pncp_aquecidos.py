"""Selos do PNCP prontos antes de alguém abrir a aba Contratos (17/11/2026).

Log de rotas lentas: /api/pncp/flags com mediana de 7,5 s — a montagem de
~16 mil selos só acontecia na primeira abertura da tela (após cada reinício
e cada mudança de dados). Agora uma thread aquece em segundo plano e um
cálculo por vez evita montar duas vezes a mesma coisa.
"""
import threading
import time
from pathlib import Path

from services import apresentacao, pncp_service as p

RAIZ = Path(__file__).resolve().parent.parent


def _preparar(monkeypatch, versao=("v1",)):
    p.invalidar_cache_flags()
    chamadas = {"n": 0}

    # `clientes` (04/12/2026): carregar_flags passou a receber os clientes do
    # consultor — regra única de escopo, o [] do consultor sem UF.
    def _carregar(db, ufs=None, clientes=None):
        chamadas["n"] += 1
        time.sleep(0.2)
        return {}

    monkeypatch.setattr(p, "carregar_flags", _carregar)
    monkeypatch.setattr(p, "_versao_dados", lambda db: versao)
    return chamadas


def test_aquecer_monta_uma_vez_e_depois_so_confere(monkeypatch):
    chamadas = _preparar(monkeypatch)
    assert p.aquecer_flags(None, [None, ["CE", "PB"]]) == 2
    assert p.aquecer_flags(None, [None, ["PB", "CE"]]) == 0
    assert chamadas["n"] == 2
    p.invalidar_cache_flags()


def test_pedidos_simultaneos_montam_uma_vez(monkeypatch):
    chamadas = _preparar(monkeypatch)
    ts = [threading.Thread(target=p.flags_leves_json, args=(None, None)) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(5)
    assert chamadas["n"] == 1
    p.invalidar_cache_flags()


def test_limpar_memoizado_igual_ao_original():
    for txt in ["Pentasa sachê 1Gx30 unidades", None, 123, "  ácido   fólico 5mg "]:
        assert apresentacao._limpar(txt) == apresentacao._limpar(txt)
    assert apresentacao._limpar("Pentasa sachê 1Gx30") == "PENTASA SACHE 1G X 30"
    assert apresentacao._limpar(None) == ""


def test_api_aquece_no_boot_e_respeita_o_modulo():
    main = (RAIZ / "web" / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert "_iniciar_aquecimento_selos(b)" in main
    assert 'modulo_ativo("pncp")' in main
    assert "AQUECER_SELOS_S" in main
