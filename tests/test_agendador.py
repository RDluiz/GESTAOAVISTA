"""Etapa 2 do PLANO_ESCALA_100 (06/10/2026) — agendador separado e trava.

Duas cópias da API (ou API + agendador) não podem rodar a mesma varredura ao
mesmo tempo. A trava mora no banco; estes testes usam um banco temporário.
"""
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

_APP_OK = True
try:
    from app import trava_rotina as T
    from app import rotinas as R
except Exception:  # pragma: no cover
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app indisponível (SECRET_KEY/.env)")


class _B:
    def __init__(self, db):
        self.db = db


# ── trava ────────────────────────────────────────────────────────────────

def test_so_um_processo_pega_a_trava(db_vazio):
    assert T.reivindicar(db_vazio, "pncp", 60, dono="api-1") is True
    assert T.reivindicar(db_vazio, "pncp", 60, dono="agendador") is False
    assert T.reivindicar(db_vazio, "pncp", 60, dono="api-1") is True  # reentrada do dono
    assert T.ocupada_por_outro(db_vazio, "pncp", dono="agendador")["dono"] == "api-1"
    assert T.ocupada_por_outro(db_vazio, "pncp", dono="api-1") is None


def test_so_o_dono_solta(db_vazio):
    T.reivindicar(db_vazio, "backup", 60, dono="A")
    T.liberar(db_vazio, "backup", dono="B")
    assert T.reivindicar(db_vazio, "backup", 60, dono="B") is False
    T.liberar(db_vazio, "backup", dono="A")
    assert T.reivindicar(db_vazio, "backup", 60, dono="B") is True


def test_trava_expira_se_o_dono_morrer(db_vazio):
    assert T.reivindicar(db_vazio, "capag", 1, dono="morto")
    time.sleep(1.2)
    assert T.ocupada_por_outro(db_vazio, "capag", dono="vivo") is None
    assert T.reivindicar(db_vazio, "capag", 60, dono="vivo") is True


def test_corrida_entre_processos_tem_um_vencedor(db_vazio):
    import database
    vencedores = []
    barreira = threading.Barrier(8)

    def tenta(i):
        db = database.DatabaseManager(db_vazio.db_path)  # conexão própria, como outro processo
        barreira.wait()
        if T.reivindicar(db, "oportunidades", 60, dono=f"proc-{i}"):
            vencedores.append(i)

    ths = [threading.Thread(target=tenta, args=(i,)) for i in range(8)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert len(vencedores) == 1


# ── executar_com_trava ───────────────────────────────────────────────────

def test_sucesso_solta_falha_espera(db_vazio):
    b = _B(db_vazio)
    assert R.executar_com_trava("x", lambda b: True, b, 60) == "ok"
    assert T.ocupada_por_outro(db_vazio, "x", dono="outro") is None
    assert R.executar_com_trava("y", lambda b: False, b, 60) == "falhou"
    # a trava é solta (varredura manual continua possível)...
    assert T.ocupada_por_outro(db_vazio, "y", dono="outro") is None
    # ...mas a automática espera antes de tentar de novo, MESMO no mesmo processo
    rodou = []
    assert R.executar_com_trava("y", lambda b: rodou.append(1), b, 60) == "espera"
    assert rodou == []

    def explode(b):
        raise RuntimeError("boom")
    assert R.executar_com_trava("z", explode, b, 60) == "falhou"
    assert R.executar_com_trava("w", lambda b: None, b, 60) == "pulada"


def test_rotina_ocupada_por_outro_nao_roda(db_vazio):
    b = _B(db_vazio)
    T.reivindicar(db_vazio, "pncp", 60, dono="agendador-em-outra-maquina")
    rodou = []
    assert R.executar_com_trava("pncp", lambda b: rodou.append(1), b, 60) == "ocupada"
    assert rodou == []


# ── rodada do agendador ──────────────────────────────────────────────────

def test_rodada_respeita_a_hora_e_roda_tudo(db_vazio, monkeypatch):
    b = _B(db_vazio)
    chamadas = []

    def fake(nome):
        def f(b, **kw):
            chamadas.append((nome, kw))
            return True
        return f
    manut = fake("manutencao")
    monkeypatch.setattr(R, "manutencao", manut)
    monkeypatch.setattr(R, "ROTINAS", [("manutencao", manut, 60, None),
                                       ("backup", fake("backup"), 60, None),
                                       ("pncp", fake("pncp"), 60, "pncp")])
    monkeypatch.setattr(R, "modulo_ativo", lambda m: True)
    monkeypatch.setenv("HORA_ROTINAS", "6")
    assert R.rodar_rotinas_do_dia(b, datetime(2026, 10, 6, 5, 59)) == {}
    assert chamadas == []
    r = R.rodar_rotinas_do_dia(b, datetime(2026, 10, 6, 6, 0))
    assert r == {"manutencao": "ok", "backup": "ok", "pncp": "ok"}
    assert chamadas[0] == ("manutencao", {"diaria": True})  # manutenção antes das outras


def test_hora_invalida_cai_no_padrao(monkeypatch):
    monkeypatch.setenv("HORA_ROTINAS", "25")
    assert R.hora_rotinas() == R.HORA_PADRAO
    monkeypatch.setenv("HORA_ROTINAS", "abc")
    assert R.hora_rotinas() == R.HORA_PADRAO


def test_modo_externo_le_a_variavel(monkeypatch):
    monkeypatch.delenv("AGENDADOR_EXTERNO", raising=False)
    assert R.agendador_externo() is False
    monkeypatch.setenv("AGENDADOR_EXTERNO", "1")
    assert R.agendador_externo() is True


def test_boot_da_api_nao_dispara_com_agendador_externo():
    main = (BACKEND / "app" / "main.py").read_text(encoding="utf-8")
    i_ext = main.index("_rotinas.agendador_externo()")
    i_boot = main.index("_rotinas.iniciar_no_boot(b)")
    assert i_ext < i_boot
    # e nenhuma rotina é mais disparada direto pelo lifespan
    for antigo in ("iniciar_varredura_automatica", "iniciar_backup_diario(", "_capag_diario"):
        assert antigo not in main


# ── varredura manual respeita a trava de outro processo ──────────────────

def test_varredura_manual_recusa_se_agendador_esta_rodando(db_vazio, monkeypatch):
    from fastapi import HTTPException
    from app.routers import oportunidades as op

    class _Svc:
        PNCP_DISPONIVEL = True
    monkeypatch.setattr(op, "_svc", lambda: _Svc())
    T.reivindicar(db_vazio, "oportunidades", 60, dono="agendador")
    with pytest.raises(HTTPException) as e:
        op.varrer(op.VarrerRequest(), current_user={"role": "admin"}, backend=_B(db_vazio))
    assert e.value.status_code == 409
    with op._lock:
        assert op._estado["rodando"] is False  # não deixou o estado preso


# 18/11/2026 — reinício do sistema deixava a trava do processo morto por até 6 h
# (log de 18/11: 'licitacoes_nacional'/'oportunidades' "outro processo está rodando"
# a cada reinício, sendo o "outro" o processo fechado).

def test_trava_de_processo_morto_na_mesma_maquina_e_liberada(db_vazio, monkeypatch):
    import socket
    host = socket.gethostname()
    assert T.reivindicar(db_vazio, "oportunidades", 6 * 3600, dono=f"{host}:999999")
    monkeypatch.setattr(T, "_processo_vivo", lambda pid: pid != 999999)
    assert T.reivindicar(db_vazio, "oportunidades", 6 * 3600) is True


def test_trava_de_processo_vivo_continua_valendo(db_vazio, monkeypatch):
    import socket
    host = socket.gethostname()
    assert T.reivindicar(db_vazio, "oportunidades", 6 * 3600, dono=f"{host}:12345")
    monkeypatch.setattr(T, "_processo_vivo", lambda pid: True)
    assert T.reivindicar(db_vazio, "oportunidades", 6 * 3600) is False


def test_trava_de_outra_maquina_nao_e_julgada_pelo_pid(db_vazio, monkeypatch):
    assert T.reivindicar(db_vazio, "pncp", 6 * 3600, dono="OUTRA-MAQUINA:1")
    monkeypatch.setattr(T, "_processo_vivo", lambda pid: False)
    assert T.reivindicar(db_vazio, "pncp", 6 * 3600) is False


def test_processo_atual_esta_vivo():
    import os
    assert T._processo_vivo(os.getpid()) is True
