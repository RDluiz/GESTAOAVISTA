"""
Testes dos FUROS 1/2/3 da reconstrução da prospecção (Onda 2.6, 02/09/2026).

FURO 1 — o canário ficava cego por desenho: ok=True cacheado 30 min
(CANARIO_CACHE_MINUTOS, correção do B5) e a prospecção checava UMA vez no
início. Numa rodada longa, um host que cai no meio passaria despercebido.
Conserto: re-verificar o canário a cada N moléculas SEM cache.

FURO 2 — critério de aborto: NÃO é "K zeros consecutivos" (a maior sequência
natural de moléculas sem achado é 69 — K pequeno daria falso alarme). É o
canário por molécula: molécula COM achado histórico que volta VAZIA
(abortar_apos=2 seguidas) aborta a rodada ruidosamente.

ACEITE (sem rede): API que devolve vazio para tudo → a rodada ABORTA, a
tabela permanece intacta, e o erro é reportado ruidosamente.

Aqui o `varrer` da prospecção roda com `PNCPClient` fake: o canário
(`verificar_saude_busca`) e o `buscar` são mockados para devolver vazio, sem
tocar a rede.
"""
import services.prospeccao_service as prosp


def _semear_historico(db, moleculas):
    """Grava linhas de prospecção antigas (histórico) para as moléculas."""
    conn = db.get_connection()
    try:
        for m in moleculas:
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, "
                "uf, data_varredura) VALUES (?,?,?,?)",
                (f"12345678000199-1-000001/2026", m, "SP", "2026-01-01 00:00:00"))
        conn.commit()
    finally:
        conn.close()


def _mock_canario_ok(monkeypatch):
    """Canário responde ok (a API 'está de pé' estruturalmente)."""
    monkeypatch.setattr(
        prosp, "verificar_saude_busca",
        lambda db, sem_cache=False: {"ok": True, "total": 1,
                                     "verificada_em": "2026-09-02T00:00:00"})


def _mock_buscar_vazio(monkeypatch):
    """A busca devolve VAZIO para qualquer molécula (API devolvendo zero)."""
    monkeypatch.setattr(
        prosp, "buscar",
        lambda client, molecula, ufs, categorias, dias, incluir_vencedor=True,
               estrito=False: [])


def test_aborta_com_2_historico_vazio_e_tabela_intacta(db_vazio, monkeypatch):
    """FURO 2 (aceite): molécula com histórico que volta vazia (2 seguidas)
    → a rodada ABORTA ruidosamente e a tabela permanece intacta."""
    _mock_canario_ok(monkeypatch)
    _mock_buscar_vazio(monkeypatch)
    _semear_historico(db_vazio, ["ABATACEPTE", "ABEMACICLIBE"])

    # 2 moléculas com histórico no lote, ambas voltam vazias.
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "ABEMACICLIBE"],
                     ufs=["SP"], fonte="digitada",
                     com_historico={"ABATACEPTE", "ABEMACICLIBE"},
                     abortar_apos=2)

    assert r.get("abortado") is True
    assert "histórico" in r.get("motivo_aborto", "").lower()
    # Tabela intacta: as linhas semeadas continuam lá (nada foi apagado).
    conn = db_vazio.get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0]
    finally:
        conn.close()
    assert total == 2, "aborto não pode ter apagado nada"


def test_nao_aborta_com_1_historico_vazio(db_vazio, monkeypatch):
    """FURO 2: UMA molécula com histórico vazia NÃO aborta (precisa de 2)."""
    _mock_canario_ok(monkeypatch)
    _mock_buscar_vazio(monkeypatch)
    _semear_historico(db_vazio, ["ABATACEPTE"])

    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE"],
                     ufs=["SP"], fonte="digitada",
                     com_historico={"ABATACEPTE"}, abortar_apos=2)
    assert r.get("abortado") is None or r.get("abortado") is False
    assert r.get("motivo_aborto", "") == ""


def test_aborta_quando_canario_periodico_falha(db_vazio, monkeypatch):
    """FURO 1: o canário re-verificado (sem cache) a cada N moléculas falha
    no meio → a rodada ABORTA (o ok=True cacheado não cega a rodada longa)."""
    chamadas = {"n": 0}

    def _canario(db, sem_cache=False):
        chamadas["n"] += 1
        # A primeira (início) ok; as re-verificações (sem_cache) falham.
        if sem_cache:
            return {"ok": False, "erro": "host recusou conexão",
                    "verificada_em": "2026-09-02T00:00:00"}
        return {"ok": True, "total": 1, "verificada_em": "2026-09-02T00:00:00"}

    monkeypatch.setattr(prosp, "verificar_saude_busca", _canario)
    _mock_buscar_vazio(monkeypatch)

    # reverificar_canario_a_cada=1 → a 2ª molécula re-verifica e falha.
    r = prosp.varrer(db_vazio, moleculas=["A", "B", "C"],
                     ufs=["SP"], fonte="digitada",
                     reverificar_canario_a_cada=1)
    assert r.get("abortado") is True
    assert "canário" in r.get("motivo_aborto", "").lower()
    assert chamadas["n"] >= 2, "o canário foi re-verificado (não só no início)"


def test_sem_historico_vazio_nao_aborta(db_vazio, monkeypatch):
    """Molécula SEM histórico que volta vazia é normal (não aborta) — a
    maior sequência natural de vazios é 69, então só a sonda decide."""
    _mock_canario_ok(monkeypatch)
    _mock_buscar_vazio(monkeypatch)

    r = prosp.varrer(db_vazio, moleculas=["SEM HISTORICO 1", "SEM HISTORICO 2"],
                     ufs=["SP"], fonte="digitada",
                     com_historico=set(), abortar_apos=2)
    assert r.get("abortado") is None or r.get("abortado") is False
    assert r.get("achados", 0) == 0
