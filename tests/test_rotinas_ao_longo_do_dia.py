"""Item 5 dos riscos (05/12/2026): as rotinas diárias só rodavam quando a API subia.

No modo padrão (sem AGENDADOR_EXTERNO), `iniciar_no_boot` disparava cada
rotina uma vez, e só o KPI se repetia. Com a API de pé por dias, nada mais
rodava: de pé desde 03/12 17:34, ela não registrou rotina, backup nem VACUUM
em 04/12. O "nova tentativa em 60 min" da falha também não tinha laço que o
cumprisse.

Agora a API refaz a cada 10 min a mesma rodada do agendador
(`rodar_rotinas_do_dia`), e a mesma rotina não roda duas vezes ao mesmo tempo
no mesmo processo. A trava do banco é por processo e reentra.
"""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

BASE = Path(__file__).resolve().parents[1]
BACKEND = BASE / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

_APP_OK = True
try:
    from app import rotinas as R
    from app import trava_rotina as T
except Exception:  # pragma: no cover
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app indisponível (SECRET_KEY/.env)")


class _B:
    def __init__(self, db):
        self.db = db


# ── a vigia diária ───────────────────────────────────────────────────────

def test_vigia_diaria_repete_a_rodada_do_agendador(monkeypatch):
    eventos = []

    def rodada(b, agora=None, excluir=(), origem="agendador"):
        eventos.append(("rodada", b, set(excluir), origem))
        return {}

    monkeypatch.setattr(R, "rodar_rotinas_do_dia", rodada)
    R._vigia_diaria("b", intervalo=600, _dormir=lambda s: eventos.append(("dormiu", s)), _voltas=3)
    # Dorme ANTES de cada volta: o boot acabou de disparar tudo. As rotinas
    # que já têm vigia própria (KPI) ficam de fora.
    assert eventos == [("dormiu", 600),
                       ("rodada", "b", set(R.REPETIR_NO_BOOT), "api-vigia-diaria")] * 3
    assert set(R.REPETIR_NO_BOOT) == {"kpi_processos"}
    assert R.INTERVALO_VIGIA_S == 600  # o mesmo do agendador externo


def test_vigia_diaria_se_identifica_na_trava(db_vazio, monkeypatch):
    # Outro processo (agendador, atualizador) vê na trava quem está rodando.
    b = _B(db_vazio)
    vista = []

    def anota(nome):
        def f(b, **kw):
            vista.append((nome, T.ocupada_por_outro(db_vazio, nome, dono="outro-processo")["origem"]))
            return True
        return f

    manut = anota("manutencao")  # roda à parte, antes das outras
    monkeypatch.setattr(R, "manutencao", manut)
    monkeypatch.setattr(R, "ROTINAS", [("manutencao", manut, 60, None),
                                       ("backup", anota("backup"), 60, None)])
    monkeypatch.setenv("HORA_ROTINAS", "0")
    R._vigia_diaria(b, intervalo=600, _dormir=lambda s: None, _voltas=1)
    # o agendador segue se identificando como "agendador"
    assert R.rodar_rotinas_do_dia(b) == {"manutencao": "ok", "backup": "ok"}
    assert vista == [("manutencao", "api-vigia-diaria"), ("backup", "api-vigia-diaria"),
                     ("manutencao", "agendador"), ("backup", "agendador")]


def test_vigia_diaria_sobrevive_a_excecao(monkeypatch):
    voltas = []

    def explode(b, agora=None, excluir=(), origem="agendador"):
        voltas.append(1)
        raise RuntimeError("database is locked")

    monkeypatch.setattr(R, "rodar_rotinas_do_dia", explode)
    R._vigia_diaria("b", intervalo=1, _dormir=lambda s: None, _voltas=2)
    assert len(voltas) == 2


def test_boot_sobe_a_vigia_diaria(monkeypatch):
    iniciadas = []

    class _Thread:
        def __init__(self, target=None, args=(), daemon=None, name=None, **kw):
            self.target, self.args, self.daemon, self.name = target, args, daemon, name

        def start(self):
            iniciadas.append(self)

    monkeypatch.setattr(R, "threading", SimpleNamespace(Thread=_Thread))
    monkeypatch.setattr(R, "ROTINAS", [("backup", lambda b: True, 60, None),
                                       ("kpi_processos", lambda b: None, 60, None)])
    assert R.iniciar_no_boot("b") == ["backup", "kpi_processos"]
    por_nome = {t.name: t for t in iniciadas}
    assert set(por_nome) == {"rotina-backup", "rotina-kpi_processos", "rotinas-vigia-diaria"}
    assert por_nome["rotina-backup"].target is R.executar_com_trava
    assert por_nome["rotina-kpi_processos"].target is R._vigia
    assert por_nome["rotinas-vigia-diaria"].target is R._vigia_diaria
    assert por_nome["rotinas-vigia-diaria"].args == ("b",)
    # daemon: não segura o encerramento da API (o --reload espera o processo sair)
    assert all(t.daemon for t in iniciadas)


def test_rodada_deixa_de_fora_as_rotinas_com_vigia_propria(db_vazio, monkeypatch):
    chamadas = []

    def fake(nome):
        def f(b, **kw):
            chamadas.append(nome)
            return True
        return f

    manut = fake("manutencao")
    monkeypatch.setattr(R, "manutencao", manut)
    monkeypatch.setattr(R, "ROTINAS", [("manutencao", manut, 60, None),
                                       ("backup", fake("backup"), 60, None),
                                       ("kpi_processos", fake("kpi_processos"), 60, None)])
    monkeypatch.setattr(R, "modulo_ativo", lambda m: True)
    monkeypatch.setenv("HORA_ROTINAS", "0")
    assert R.rodar_rotinas_do_dia(_B(db_vazio), excluir={"kpi_processos"}) == {
        "manutencao": "ok", "backup": "ok"}
    assert sorted(chamadas) == ["backup", "manutencao"]


# ── a mesma rotina não roda duas vezes no mesmo processo ────────────────

def test_mesma_rotina_nao_roda_em_dobro_no_mesmo_processo(db_vazio):
    b = _B(db_vazio)
    entrou, soltar = threading.Event(), threading.Event()
    rodadas = []

    def lenta(b):
        rodadas.append("boot")
        entrou.set()
        soltar.wait(5)
        return True

    t = threading.Thread(target=R.executar_com_trava, args=("pncp", lenta, b, 60, "api-boot"))
    t.start()
    try:
        assert entrou.wait(5)
        # A trava do banco é por processo e reentra: sem o registro, a vigia
        # rodaria junto com o boot.
        assert R.executar_com_trava("pncp", lambda b: rodadas.append("vigia"), b, 60,
                                    "api-vigia") == "ocupada"
        assert rodadas == ["boot"]
        # ...e, ao terminar, soltaria a trava de quem ainda está rodando.
        assert T.ocupada_por_outro(db_vazio, "pncp", dono="outro-processo") is not None
    finally:
        soltar.set()
        t.join(5)
    assert R.executar_com_trava("pncp", lambda b: rodadas.append("depois") or True, b, 60) == "ok"
    assert rodadas == ["boot", "depois"]


def test_rotina_que_explode_nao_fica_marcada_como_rodando(db_vazio):
    b = _B(db_vazio)

    def explode(b):
        raise RuntimeError("boom")

    assert R.executar_com_trava("capag", explode, b, 60) == "falhou"
    b.db.set_meta("espera_capag", "0")  # a espera de 1 h já passou
    assert R.executar_com_trava("capag", lambda b: True, b, 60) == "ok"


# ── o que faltava: nova tentativa depois da falha, e o dia novo roda ─────

def test_falha_no_boot_tem_nova_tentativa_depois_da_espera(db_vazio, monkeypatch):
    b = _B(db_vazio)
    tentativas = []

    def capag_instavel(b):
        tentativas.append(1)
        return len(tentativas) > 1  # a 1ª falha, a 2ª dá certo

    monkeypatch.setattr(R, "ROTINAS", [("capag", capag_instavel, 60, None)])
    monkeypatch.setenv("HORA_ROTINAS", "0")
    assert R.executar_com_trava("capag", capag_instavel, b, 60, "api-boot") == "falhou"

    # Antes de vencer a espera de 1 h, a vigia não insiste.
    R._vigia_diaria(b, intervalo=600, _dormir=lambda s: None, _voltas=1)
    assert len(tentativas) == 1

    # O relógio anda durante o sono e a espera vence: a vigia tenta de novo.
    R._vigia_diaria(b, intervalo=600, _dormir=lambda s: b.db.set_meta("espera_capag", "0"),
                    _voltas=1)
    assert len(tentativas) == 2
    assert not R._em_espera(b, "capag")


def test_dia_novo_roda_de_novo_com_a_api_de_pe(db_vazio, monkeypatch):
    b = _B(db_vazio)
    hoje = {"v": "2026-12-03"}
    rodou_em = []

    def backup_diario(b):
        if b.db.get_meta("teste_ultimo_backup", "") == hoje["v"]:
            return None  # já rodou hoje
        b.db.set_meta("teste_ultimo_backup", hoje["v"])
        rodou_em.append(hoje["v"])
        return True

    monkeypatch.setattr(R, "ROTINAS", [("backup", backup_diario, 60, None)])
    monkeypatch.setenv("HORA_ROTINAS", "0")
    assert R.executar_com_trava("backup", backup_diario, b, 60, "api-boot") == "ok"  # boot em 03/12

    dias = iter(["2026-12-04", "2026-12-04", "2026-12-05"])

    def dormir(s):
        hoje["v"] = next(dias)

    # A API fica de pé: 04/12 roda uma vez só (a 2ª volta do dia se pula), 05/12 roda.
    R._vigia_diaria(b, intervalo=600, _dormir=dormir, _voltas=3)
    assert rodou_em == ["2026-12-03", "2026-12-04", "2026-12-05"]
