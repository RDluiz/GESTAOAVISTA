"""Cobertura nacional das buscas (plano 2026-11-18-cobertura-nacional.md).

Decisão do Luiz (18/11/2026): a COLETA cobre as 27 UFs sozinha, pelo
agendador; a TELA mostra a região de quem está logado. Nenhum teste chega à
rede nem ao dados.db."""
from __future__ import annotations

from datetime import date

import pytest

from services.dados_publicos import coleta, licitacoes, pca
from services.dados_publicos import transparencia_contratos as TC

HOJE = date(2026, 11, 18)


class _B:
    def __init__(self, db):
        self.db = db


# ── itens licitados + contratos federais, 27 UFs, todo dia ───────────────

@pytest.fixture
def fontes_falsas(monkeypatch):
    chamadas = {"uf": [], "tc": 0}
    falhar = set()

    def atualizar(db, uf, sessao=None, hoje=None, progresso=None):
        chamadas["uf"].append(uf)
        if uf in falhar:
            raise RuntimeError("fonte fora do ar")
        db.set_meta(licitacoes.META.format(uf=uf), (hoje or HOJE).isoformat())
        return {"completo": True, "gravados": 1}

    def tc(db, progresso=None, **kw):
        chamadas["tc"] += 1
        return {"completo": True}
    monkeypatch.setattr(licitacoes, "atualizar", atualizar)
    monkeypatch.setattr(TC, "atualizar", tc)
    # 23/11/2026: a busca por molécula virou etapa própria da rotina (2×/semana)
    chamadas["busca"] = []

    def busca(db, hoje=None, forcar=False):
        chamadas["busca"].append(coleta.estado()["rodando"])
        db.set_meta("dados_publicos_busca_molecula", (hoje or HOJE).isoformat())
        return {"completo": True}
    monkeypatch.setattr(coleta, "busca_molecula_nacional", busca)
    from services.dados_publicos import rn_atas, rs_saude
    for m in (rn_atas, rs_saude):
        monkeypatch.setattr(m, "atualizar", lambda db, m=m, **kw: chamadas.setdefault("extras", []).append(m.FONTE)
                            or db.set_meta(m.META_DIA, HOJE.isoformat()) or {"completo": True})
    return chamadas, falhar


def test_le_as_27_ufs_e_os_contratos_federais(db_vazio, fontes_falsas):
    chamadas, _ = fontes_falsas
    assert len(licitacoes.FONTES) == 27
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is True
    esperadas = [u for u in licitacoes.FONTES if not coleta._sem_orgao_mapeado(u)]
    assert sorted(chamadas["uf"]) == sorted(esperadas) and len(esperadas) >= 26
    assert chamadas["tc"] == 1
    assert chamadas["extras"] == ["rn_atas", "rs_ses_contratos"]


def test_uf_com_falha_nao_para_as_outras(db_vazio, fontes_falsas):
    chamadas, falhar = fontes_falsas
    falhar.add("BA")
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is False
    assert "BA" in chamadas["uf"] and len(chamadas["uf"]) >= 26 and chamadas["tc"] == 1


def test_no_mesmo_dia_so_refaz_o_que_faltou(db_vazio, fontes_falsas):
    chamadas, falhar = fontes_falsas
    falhar.add("BA")
    coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE)
    chamadas["uf"].clear()
    falhar.clear()
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is True
    assert chamadas["uf"] == ["BA"]


def test_todas_as_ufs_tem_orgao_publicador_mapeado():
    from services.dados_publicos import br_compras
    assert [uf for uf in licitacoes.FONTES if coleta._sem_orgao_mapeado(uf)] == []


def test_uf_sem_orgao_mapeado_nao_prende_a_rotina(db_vazio, fontes_falsas, monkeypatch):
    """PR não tem órgão publicador mapeado: reportado, mas não repete a cada hora."""
    chamadas, _ = fontes_falsas

    def atualizar(db, uf, sessao=None, hoje=None, progresso=None):
        chamadas["uf"].append(uf)
        if uf == "PR":
            return {"completo": False, "sem_orgao": True}
        db.set_meta(licitacoes.META.format(uf=uf), HOJE.isoformat())
        return {"completo": True}
    monkeypatch.setattr(licitacoes, "atualizar", atualizar)
    monkeypatch.setattr(coleta, "_sem_orgao_mapeado", lambda uf: uf == "PR")
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is True
    assert "PR" not in chamadas["uf"]


def test_nao_roda_junto_com_outra_coleta(db_vazio, fontes_falsas):
    chamadas, _ = fontes_falsas
    coleta._set(rodando=True)
    try:
        assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is None
    finally:
        coleta._set(rodando=False)
    assert chamadas["uf"] == []


# ── portais estaduais: todas as UFs com leitor, em fatias ────────────────

def _fonte_fake(monkeypatch, uf="ES"):
    from services.dados_publicos import comum
    pedidos = []

    def fake_mes(sessao, ano, mes):
        pedidos.append(f"{ano}-{mes:02d}")
        return [], [], [comum.RelatorioMes(uf, f"{ano}-{mes:02d}", "fake", completo=True)]
    monkeypatch.setitem(coleta.FONTES, uf, fake_mes)
    monkeypatch.setattr(coleta, "nova_sessao", lambda: None)
    monkeypatch.setenv("DADOS_PUBLICOS_UFS", uf)
    monkeypatch.setenv("DADOS_PUBLICOS_AUTO_DIAS", "7")      # o .env de produção pode estar com 0
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: {})
    return pedidos


def test_uf_nunca_coletada_entra_sozinha_em_fatias(db_vazio, monkeypatch):
    pedidos = _fonte_fake(monkeypatch)
    monkeypatch.setenv("DADOS_PUBLICOS_MESES_POR_RODADA", "6")
    assert coleta.rotina_automatica(_B(db_vazio), HOJE) is False     # fatia: ainda falta
    assert pedidos == ["2025-01", "2025-02", "2025-03", "2025-04", "2025-05", "2025-06"]
    assert coleta.ultima_atualizacao(db_vazio, "ES") is None
    pedidos.clear()
    coleta.rotina_automatica(_B(db_vazio), HOJE)
    assert pedidos[0] == "2025-05" and len(pedidos) == 6                 # continua do último mês completo (relê 1)
    for _ in range(6):
        if coleta.rotina_automatica(_B(db_vazio), HOJE) is not False:
            break
    assert coleta.ultima_atualizacao(db_vazio, "ES") == HOJE


def test_plano_de_compras_roda_mesmo_sem_uso_anterior(db_vazio, monkeypatch):
    _fonte_fake(monkeypatch)
    db_vazio.set_meta(coleta.META_UF.format(uf="ES"), HOJE.isoformat())
    chamadas = []
    monkeypatch.setattr(coleta, "coletar_pca", lambda *a, **k: chamadas.append(1) or {})
    assert coleta.rotina_automatica(_B(db_vazio), HOJE) is True
    assert chamadas == [1]


# ── plano de compras: as 9 UFs que faltavam ──────────────────────────────

def test_plano_de_compras_cobre_27_ufs_e_o_ms():
    ufs = {o["uf"] for o in pca.ORGAOS}
    faltam = {"AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE",
              "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"} - ufs
    assert faltam == set()
    assert "BR" in ufs
    assert len({o["cnpj"] for o in pca.ORGAOS}) == len(pca.ORGAOS)


# ── prospecção nacional pelo agendador ───────────────────────────────────

def test_prospeccao_nacional_rodizio_sem_filtro_de_uf(db_vazio, monkeypatch):
    from services import prospeccao_service as PS
    chamadas = []
    monkeypatch.setattr(PS, "moleculas_de", lambda db, fonte, ufs=None, limite=0:
                        {"contratos": ["B", "A", "C"], "prioritarios": ["C", "D", "E"]}.get(fonte, []))
    monkeypatch.setattr(PS, "varrer", lambda db, moleculas=None, ufs=None, **kw:
                        chamadas.append((list(moleculas), ufs)) or {"ok": True, "achados": 0})
    monkeypatch.setenv("PROSPECCAO_NACIONAL_POR_RODADA", "2")
    assert PS.rodada_nacional(db_vazio)["ok"] is True
    assert PS.rodada_nacional(db_vazio)["ok"] is True
    assert PS.rodada_nacional(db_vazio)["ok"] is True
    assert chamadas == [(["A", "B"], None), (["C", "D"], None), (["E", "A"], None)]


def test_prospeccao_nacional_desligada_por_padrao(db_vazio, monkeypatch):
    from services import prospeccao_service as PS
    monkeypatch.delenv("PROSPECCAO_NACIONAL_POR_RODADA", raising=False)
    monkeypatch.setattr(PS, "varrer", lambda *a, **k: pytest.fail("não devia varrer"))
    assert PS.rodada_nacional(db_vazio) is None


def test_prospeccao_que_falhou_nao_avanca_o_cursor(db_vazio, monkeypatch):
    from services import prospeccao_service as PS
    monkeypatch.setattr(PS, "moleculas_de", lambda db, fonte, ufs=None, limite=0: ["A", "B", "C"])
    resp = {"ok": False, "erro": "PNCP fora"}
    chamadas = []
    monkeypatch.setattr(PS, "varrer", lambda db, moleculas=None, ufs=None, **kw:
                        chamadas.append(list(moleculas)) or resp)
    monkeypatch.setenv("PROSPECCAO_NACIONAL_POR_RODADA", "2")
    assert PS.rodada_nacional(db_vazio)["ok"] is False
    resp.update(ok=True)
    PS.rodada_nacional(db_vazio)
    assert chamadas == [["A", "B"], ["A", "B"]]


def test_rotinas_registradas_no_agendador():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web" / "backend"))
    from app import rotinas
    nomes = {r[0] for r in rotinas.ROTINAS}
    assert {"licitacoes_nacional", "prospeccao_nacional"} <= nomes


# ── 23/11/2026: busca por molécula uma vez, depois dos estados, fora da trava ─

def test_busca_por_molecula_roda_uma_vez_fora_da_trava(db_vazio, fontes_falsas):
    chamadas, _ = fontes_falsas
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is True
    assert chamadas["busca"] == [False]          # uma vez, com a trava das coletas livre


def test_busca_incompleta_conta_como_falha_e_volta_sozinha(db_vazio, fontes_falsas, monkeypatch):
    chamadas, _ = fontes_falsas
    vezes = []
    monkeypatch.setattr(coleta, "busca_molecula_nacional",
                        lambda db, hoje=None, forcar=False: vezes.append(1) or {"completo": len(vezes) > 1})
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is False
    chamadas["uf"].clear()
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is True     # 1 h depois: só a busca
    assert chamadas["uf"] == [] and len(vezes) == 2


def test_busca_em_dia_nao_roda(db_vazio, fontes_falsas):
    chamadas, _ = fontes_falsas
    db_vazio.set_meta("dados_publicos_busca_molecula", "2026-11-17")
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is True
    assert chamadas["busca"] == []
    db_vazio.set_meta(TC.META_DIA, HOJE.isoformat())        # o falso dos federais não marca o dia
    assert coleta.rotina_licitacoes_nacional(_B(db_vazio), HOJE) is None      # nada a fazer


def test_gravacao_espera_a_trava_e_desiste_sem_perder_o_progresso(monkeypatch):
    coleta._set(rodando=True)
    try:
        with pytest.raises(TimeoutError):
            with coleta._trava_para_gravar("x", espera=0, passo=0):
                pass
        assert coleta.estado()["rodando"] is True           # não mexeu na coleta dos outros
    finally:
        coleta._set(rodando=False)
    with coleta._trava_para_gravar("gravando", espera=0, passo=0):
        assert coleta.estado()["rodando"] and coleta.estado()["mensagem"] == "gravando"
    assert coleta.estado()["rodando"] is False


def test_busca_nacional_nao_roda_em_dobro_e_expoe_estado(db_vazio, monkeypatch):
    visto = {}

    def busca(db, sessao, hoje, progresso, forcar=False, trava=None):
        progresso("vencedores por molécula (Brasil) · 75 de 1350")
        visto["estado"] = coleta.estado_busca()
        visto["dobro"] = coleta.busca_molecula_nacional(db, hoje)
        return {"completo": True}
    monkeypatch.setattr(licitacoes, "_busca_segura", busca)
    assert coleta.busca_molecula_nacional(db_vazio, HOJE) == {"completo": True}
    assert visto["estado"]["rodando"] and visto["estado"]["mensagem"].endswith("75 de 1350")
    assert visto["dobro"] == {"ja_rodando": True}
    assert coleta.estado_busca()["rodando"] is False
