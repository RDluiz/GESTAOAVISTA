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


def test_caminho_padrao_aborta_derivando_sonda(db_vazio, monkeypatch):
    """O `abortar_apos` NÃO é válvula morta no CAMINHO PADRÃO: sem passar
    `com_historico`, o varrer deriva a sonda do próprio banco (moléculas com
    linha em pncp_prospeccao) — chamado como o script o chama, com a API
    devolvendo vazio, tem que abortar."""
    _mock_canario_ok(monkeypatch)
    _mock_buscar_vazio(monkeypatch)
    # A tabela tem histórico (2 moléculas) — a sonda é derivada daí.
    _semear_historico(db_vazio, ["ABATACEPTE", "ABEMACICLIBE"])

    # SEM com_historico (default None → deriva do banco).
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "ABEMACICLIBE"],
                     ufs=["SP"], fonte="digitada", abortar_apos=2)
    assert r.get("abortado") is True, \
        "o default tem que derivar a sonda e abortar — sem isso é válvula morta"
    assert "histórico" in r.get("motivo_aborto", "").lower()

    conn = db_vazio.get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0]
    finally:
        conn.close()
    assert total == 2, "aborto não pode ter apagado nada"


# ═════════════════════════════════════════════════════════════════════════════
# Correção (1) — regra da janela no limpar_orfas_molecula
# ═════════════════════════════════════════════════════════════════════════════

def _linha_prosp(db, molecula, data_publicacao, numero_controle="X-1-1/2026"):
    """Grava uma linha de prospecção com data_publicacao específica."""
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, "
            "uf, data_publicacao, data_varredura) VALUES (?,?,?,?,?)",
            (numero_controle, molecula, "SP", data_publicacao,
             "2026-01-01 00:00:00"))
        conn.commit()
    finally:
        conn.close()


def _dias_atras(n: int) -> str:
    from datetime import date, timedelta
    return (date.today() - timedelta(days=n)).isoformat()


def test_limpar_orfas_fora_da_janela_permanece(db_vazio):
    """Regra da janela (1): linha publicada há 800 dias + varredura de 730
    dias → a linha PERMANECE (a busca não olhou lá — não é órfã)."""
    _linha_prosp(db_vazio, "ABATACEPTE", _dias_atras(800))
    removidas = prosp.limpar_orfas_molecula(db_vazio, "ABATACEPTE", dias=730)
    assert removidas == 0
    conn = db_vazio.get_connection()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM pncp_prospeccao "
            "WHERE principio_ativo='ABATACEPTE'").fetchone()[0]
    finally:
        conn.close()
    assert total == 1, "fora da janela permanece"


def test_limpar_orfas_dentro_da_janela_remove(db_vazio):
    """Regra da janela (2): linha publicada há 30 dias + varredura de 730
    dias → a linha é REMOVIDA (a busca olhou e ela não voltou — órfã de
    verdade)."""
    _linha_prosp(db_vazio, "ABATACEPTE", _dias_atras(30))
    removidas = prosp.limpar_orfas_molecula(db_vazio, "ABATACEPTE", dias=730)
    assert removidas == 1
    conn = db_vazio.get_connection()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM pncp_prospeccao "
            "WHERE principio_ativo='ABATACEPTE'").fetchone()[0]
    finally:
        conn.close()
    assert total == 0, "dentro da janela que não voltou é órfã — remove"


def test_limpar_orfas_desde_protege_linhas_da_rodada(db_vazio):
    """`desde` (marco da rodada): linha com data_varredura >= desde voltou
    agora — nunca é apagada, mesmo dentro da janela."""
    _linha_prosp(db_vazio, "ABATACEPTE", _dias_atras(30))
    # simula que a linha acabou de ser gravada na rodada (data_varredura=agora)
    conn = db_vazio.get_connection()
    try:
        conn.execute(
            "UPDATE pncp_prospeccao SET data_varredura=CURRENT_TIMESTAMP "
            "WHERE principio_ativo='ABATACEPTE'")
        conn.commit()
    finally:
        conn.close()
    removidas = prosp.limpar_orfas_molecula(
        db_vazio, "ABATACEPTE", dias=730, desde="2026-09-02 00:00:00")
    assert removidas == 0
    conn = db_vazio.get_connection()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM pncp_prospeccao "
            "WHERE principio_ativo='ABATACEPTE'").fetchone()[0]
    finally:
        conn.close()
    assert total == 1, "linha da rodada atual não é órfã"


# ═════════════════════════════════════════════════════════════════════════════
# CONSERTO 1 — buscar não pode engolir falha de rede
# ═════════════════════════════════════════════════════════════════════════════

def test_falha_no_buscar_reporta_erro_e_nao_0_achados(db_vazio, monkeypatch):
    """CONSERTO 1 (aceite): a busca levanta exceção (rede caindo) → a rodada
    reporta ERRO (nunca "0 achados"), a tabela fica intacta e o erro aparece
    no retorno."""
    _mock_canario_ok(monkeypatch)
    _semear_historico(db_vazio, ["ABATACEPTE"])

    def _buscar_que_falha(client, molecula, ufs, categorias, dias,
                          incluir_vencedor=True, estrito=False):
        raise ConnectionError("Connection aborted. ConnectionResetError(10054)")

    monkeypatch.setattr(prosp, "buscar", _buscar_que_falha)

    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE"],
                     ufs=["SP"], fonte="digitada")
    # O que o aceite exige: a falha NUNCA vira "0 achados" como sucesso — a
    # rodada ABORTA, com o erro no retorno (r[abortado]=True, motivo com a
    # exceção). O r[achados]=0 que existe é o do _persistir vazio, junto do
    # abortado — não é um "completou e não tinha nada".
    assert r.get("abortado") is True
    assert "falha" in r.get("motivo_aborto", "").lower() or \
           "connection" in r.get("motivo_aborto", "").lower()
    conn = db_vazio.get_connection()
    try:
        total = conn.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0]
    finally:
        conn.close()
    assert total == 1, "tabela intacta — nada gravado por cima da falha"


# ═════════════════════════════════════════════════════════════════════════════
# CONSERTO 2 — canário com a forma da carga (tipos da carga, exige todos)
# ═════════════════════════════════════════════════════════════════════════════

def test_canario_forma_da_carga_falha_seletiva(db_vazio, monkeypatch):
    """CONSERTO 2 (aceite): a consulta leve responderia, mas a carga pesada
    (com UFs + tipos) falha seletivamente → o canário FALHA.

    O canário novo consulta TODOS os tipos da carga (edital, ata, contrato,
    empenho) com UFs — se algum tipo falhar (a API falha seletivamente:
    edital/ata 200 e contrato/empenho ConnectionError, medido em 02/09), o
    canário derruba. Um canário que testa 1 tipo ficaria verde enquanto a
    rodada perde metade dos tipos.
    """
    import requests
    from pncp_api import PNCPClient
    import services.pncp_service as svc

    def _search_page_que_falha_seletivo(self, q, tipo_documento, pagina=1,
                                        tam_pagina=1000, ufs=None):
        # A forma da carga: alguns tipos respondem, outros caem.
        if tipo_documento in ("contrato", "empenho"):
            raise requests.ConnectionError("Connection aborted. "
                                           "ConnectionResetError(10054)")
        return {"items": [{"numero_controle_pncp": "X-1-1/2026",
                           "data_publicacao_pncp": "2026-09-01T00:00:00",
                           "orgao_cnpj": "00394429000100"}],
                "total": 90}

    monkeypatch.setattr(PNCPClient, "search_page", _search_page_que_falha_seletivo)
    estado = svc.verificar_saude_busca(db_vazio)
    assert estado.get("ok") is False, \
        "canário com a forma da carga tem que falhar quando um tipo cai"
    assert "http" in estado.get("erro", "").lower() or \
           "sem resposta" in estado.get("erro", "").lower()


# ═════════════════════════════════════════════════════════════════════════════
# CONSERTO 3 — sonda acumulada no script (modo 1x1)
# ═════════════════════════════════════════════════════════════════════════════

def test_modo_1x1_acumula_e_aborta_entre_chamadas():
    """CONSERTO 3 (aceite): no modo 1×1 do script, 2 moléculas com histórico
    voltam vazias em chamadas SEPARADAS → o script aborta (a sonda interna do
    varrer nunca dispara com 1 molécula por chamada — o script acumula)."""
    import sys
    from pathlib import Path
    RAIZ = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(RAIZ / "scripts"))
    import revarrer_prospeccao as rev

    # Simula o laço do script: duas chamadas 1×1 vazias, com histórico.
    historico = {"ABATACEPTE", "ABEMACICLIBE"}
    seguidas = 0
    for mol in ("ABATACEPTE", "ABEMACICLIBE"):
        seguidas, abortou, motivo = rev.acumular_vazia_com_historico(
            mol, mol in historico, seguidas, rev._ABORTAR_APOS)
        if abortou:
            break
    assert abortou is True, "2 vazias-com-histórico em chamadas separadas abortam"
    assert "ABEMACICLIBE" in motivo

    # E 1 só NÃO aborta (precisa de 2).
    seguidas, abortou, _ = rev.acumular_vazia_com_historico(
        "ABATACEPTE", True, 0, rev._ABORTAR_APOS)
    assert abortou is False and seguidas == 1

    # Sem histórico não incrementa nem aborta.
    seguidas, abortou, _ = rev.acumular_vazia_com_historico(
        "SEM HIST", False, 0, rev._ABORTAR_APOS)
    assert abortou is False and seguidas == 0
