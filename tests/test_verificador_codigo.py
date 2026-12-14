"""Aviso de atualização com o sistema aberto (10/12/2026).

A thread só OLHA o GitHub e registra; nunca aplica. A rota é só do admin e nunca
devolve nome de arquivo. Ver app/verificador_codigo.py e scripts/atualizar_codigo.py.
"""
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
BACKEND = RAIZ / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

pytest.importorskip("fastapi")
try:
    from app import verificador_codigo as vc
except Exception:  # pragma: no cover - app não importa sem SECRET_KEY/.env
    pytest.skip("app não importa (SECRET_KEY/.env ausente)", allow_module_level=True)


# ── horas_configuradas ───────────────────────────────────────────────────────

@pytest.mark.parametrize("valor,esperado", [
    (None, 4.0), ("", 4.0), ("6", 6.0), ("0,5", 0.5), ("0", 0.0),
    ("-3", 0.0), ("abc", 4.0),
])
def test_horas_configuradas(monkeypatch, valor, esperado):
    if valor is None:
        monkeypatch.delenv("VERIFICAR_CODIGO_HORAS", raising=False)
    else:
        monkeypatch.setenv("VERIFICAR_CODIGO_HORAS", valor)
    assert vc.horas_configuradas() == esperado


def test_zero_desliga_e_nao_sobe_thread(monkeypatch):
    monkeypatch.setenv("VERIFICAR_CODIGO_HORAS", "0")
    assert vc.iniciar() is None


def test_pasta_sem_git_nao_sobe_thread(monkeypatch, tmp_path):
    monkeypatch.setenv("VERIFICAR_CODIGO_HORAS", "4")
    monkeypatch.setattr(vc, "RAIZ", tmp_path)
    assert vc.iniciar() is None


# ── ler_disponivel ───────────────────────────────────────────────────────────

def test_sem_arquivo_nao_ha_aviso(tmp_path):
    assert vc.ler_disponivel(tmp_path / "nao_existe.json") == {"disponivel": False}


def test_arquivo_ilegivel_nao_ha_aviso(tmp_path):
    f = tmp_path / "d.json"
    f.write_text("{quebrado", encoding="utf-8")
    assert vc.ler_disponivel(f) == {"disponivel": False}


def test_devolve_so_o_que_a_tela_precisa(tmp_path):
    f = tmp_path / "d.json"
    f.write_text(json.dumps({"disponivel": True, "commits": 3, "verificado_em": "2026-12-10T08:00:00",
                             "de": "abc1234", "para": "def5678", "motivo": "x"}), encoding="utf-8")
    assert vc.ler_disponivel(f) == {"disponivel": True, "commits": 3,
                                    "verificado_em": "2026-12-10T08:00:00"}


def test_verificar_uma_vez_nunca_levanta(monkeypatch):
    def _quebra():
        raise RuntimeError("git sumiu")
    monkeypatch.setattr(vc, "_carregar_script", _quebra)
    assert vc.verificar_uma_vez() == "erro"
