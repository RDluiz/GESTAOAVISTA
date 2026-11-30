"""Atualizador geral das fontes externas (18/11/2026). Etapas falsas — nada sai para a rede."""
from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "web" / "backend"))

from app import atualizador as A  # noqa: E402


class _B:
    def __init__(self, db):
        self.db = db


def _etapa(nome, resultado, chamadas, metas=()):
    def fn(b, f):
        chamadas.append((nome, f))
        if isinstance(resultado, Exception):
            raise resultado
        return resultado
    return A.Etapa(nome, f"Etapa {nome}", f"trava_{nome}", 60, None, fn, metas)


def test_roda_em_ordem_e_falha_nao_para_as_outras(db_vazio):
    ch = []
    etapas = [_etapa("a", True, ch), _etapa("b", RuntimeError("fora do ar"), ch), _etapa("c", None, ch)]
    linhas = A.rodar(_B(db_vazio), etapas)
    assert [c[0] for c in ch] == ["a", "b", "c"]
    assert [l["status"] for l in linhas] == ["ok", "falhou", "pulada"]


def test_so_roda_as_escolhidas(db_vazio):
    ch = []
    A.rodar(_B(db_vazio), [_etapa("a", True, ch), _etapa("b", True, ch)], so={"b"})
    assert ch == [("b", False)]


def test_falha_recente_fica_em_espera_e_forcar_libera(db_vazio):
    ch = []
    b = _B(db_vazio)
    A.rodar(b, [_etapa("a", False, ch)])
    assert A.rodar(b, [_etapa("a", True, ch)])[0]["status"] == "espera"
    linhas = A.rodar(b, [_etapa("a", True, ch, metas=("a_feita_hoje",))], forcar=True)
    assert linhas[0]["status"] == "ok" and ch[-1] == ("a", True)


def test_forcar_apaga_a_marca_de_feito_hoje(db_vazio):
    db_vazio.set_meta("a_feita_hoje", "2026-11-18")
    A.rodar(_B(db_vazio), [_etapa("a", True, [], metas=("a_feita_hoje",))], forcar=True)
    assert db_vazio.get_meta("a_feita_hoje", "") == ""


def test_etapa_ocupada_por_outro_processo(db_vazio):
    from app import trava_rotina
    assert trava_rotina.reivindicar(db_vazio, "trava_a", 600, dono="outra-maquina:1", origem="api")
    ch = []
    assert A.rodar(_B(db_vazio), [_etapa("a", True, ch)])[0]["status"] == "ocupada" and ch == []


def test_modulo_desligado_nao_roda(db_vazio):
    ch = []
    e = _etapa("a", True, ch)
    e.modulo = "pncp"
    assert A.rodar(_B(db_vazio), [e], ativo=lambda m: False)[0]["status"] == "desligada" and ch == []


def test_relatorio_aponta_o_que_olhar(tmp_path):
    linhas = [{"etapa": "pncp", "titulo": "PNCP", "status": "ok", "segundos": 125},
              {"etapa": "vencedores", "titulo": "Vencedores", "status": "falhou", "segundos": 3,
               "detalhe": {"BA": {"erro": "timeout"}, "contratos_federais": {"completo": True, "gravados": 10}}}]
    t = A.relatorio(linhas, datetime(2026, 11, 18, 23, 0), datetime(2026, 11, 18, 23, 40))
    assert "PNCP: atualizou (2 min 5 s)" in t and "BA: ERRO timeout" in t and "1 etapa(s) para olhar: vencedores" in t
    p = A.gravar_relatorio(tmp_path, t, datetime(2026, 11, 18, 23, 0))
    assert p.name == "atualizacao_20261118_2300.txt" and p.read_text(encoding="utf-8") == t


def test_etapas_padrao_cobrem_as_fontes_externas():
    nomes = [e.nome for e in A.etapas_padrao()]
    # 23/11/2026: entra "atualizacoes" (PNCP — o que mudou desde ontem) logo depois da
    # varredura do PNCP, para reler no mesmo dia o resultado do que ela acabou de achar.
    assert nomes == ["backup", "pncp", "atualizacoes", "esferas", "oportunidades", "vencedores", "portais",
                     "capag", "prospeccao"]
    travas = {e.trava for e in A.etapas_padrao()}
    from app import rotinas
    assert travas <= {r[0] for r in rotinas.ROTINAS}          # mesma trava das rotinas: nunca em dobro


def test_vencedores_forcado_refaz_o_que_ja_rodou_hoje(db_vazio, monkeypatch):
    from services.dados_publicos import coleta, licitacoes, rn_atas, rs_saude
    from services.dados_publicos import transparencia_contratos as TC
    hoje = date(2026, 11, 18)
    for uf in licitacoes.FONTES:
        db_vazio.set_meta(licitacoes.META.format(uf=uf), hoje.isoformat())
    for m in (TC, rn_atas, rs_saude):
        db_vazio.set_meta(m.META_DIA, hoje.isoformat())
    db_vazio.set_meta("dados_publicos_busca_molecula", hoje.isoformat())     # 23/11/2026: etapa própria
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), hoje) is None
    chamadas = []
    monkeypatch.setattr(licitacoes, "atualizar", lambda db, uf, **kw: chamadas.append(uf) or {"completo": True})
    for m in (TC, rn_atas, rs_saude):
        monkeypatch.setattr(m, "atualizar", lambda db, m=m, **kw: chamadas.append((m.__name__, kw.get("forcar")))
                            or {"completo": True})
    monkeypatch.setattr(coleta, "busca_molecula_nacional",
                        lambda db, hoje=None, forcar=False: chamadas.append(("busca", forcar)) or {"completo": True})
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), hoje, forcar=True) is True
    assert len([c for c in chamadas if isinstance(c, str)]) >= 26
    assert ("busca", True) in chamadas
    assert all(c[1] is True for c in chamadas if isinstance(c, tuple))


def test_log_do_atualizador_sai_uma_vez_so_na_tela(tmp_path, monkeypatch):
    # 19/11/2026: cada linha saía duas vezes no console (basicConfig + LoggerService)
    import importlib.util
    import logging
    monkeypatch.setenv("ONCOPROD_LOG_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("atualizar_tudo", RAIZ / "scripts" / "atualizar_tudo.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    raiz = logging.getLogger()
    antes = list(raiz.handlers)
    try:
        m.configurar_log(tmp_path / "x.log")
        telas = [h for h in raiz.handlers if type(h) is logging.StreamHandler]
        assert len(telas) == 1
        logging.getLogger("oncoprod.teste").info("linha unica")
        for h in raiz.handlers:
            h.flush()
        assert (tmp_path / "x.log").read_text(encoding="utf-8").count("linha unica") == 1
    finally:
        for h in list(raiz.handlers):
            if h not in antes:
                raiz.removeHandler(h)
                h.close()


def test_relatorio_mostra_mes_aguardando_e_buraco_pendente():
    linhas = [{"etapa": "portais", "titulo": "Portais", "status": "ok", "segundos": 8,
               "detalhe": {"GO": {"incompletos": [], "aguardando": ["2026-09", "2026-10"],
                                  "buracos": {"relidos": [], "pendentes": []}},
                           "MA": {"incompletos": [], "aguardando": [],
                                  "buracos": {"relidos": ["2025-02"], "pendentes": ["2026-03"]}}}}]
    t = A.relatorio(linhas, datetime(2026, 11, 19, 23, 0), datetime(2026, 11, 19, 23, 5))
    assert "GO: aguardando a fonte publicar 2026-09, 2026-10" in t
    assert "MA: ok · buraco relido 2025-02 · ainda pendente 2026-03" in t
    assert "RESUMO: tudo certo." in t
