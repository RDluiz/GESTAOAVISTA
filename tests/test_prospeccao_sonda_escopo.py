"""A sonda do FURO 2 só vale dentro do escopo da busca (16/11/2026).

Relato do Luiz: "ABORTADA — varreu 31 de 469 moléculas (parou em
ANIDULAFUNGINA). 2 moléculas com histórico voltaram vazias seguidas".
Alarme falso: no modo "somente em aberto", vazio é a resposta normal (a
ANIDULAFUNGINA tinha 33 achados antigos no CE e nenhum edital aberto). E a
sonda contava como histórico achado de QUALQUER UF e de qualquer data.
"""
import services.prospeccao_service as prosp


def _semear(db, linhas):
    conn = db.get_connection()
    try:
        for i, (mol, uf, pub) in enumerate(linhas):
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, uf, "
                "data_publicacao, data_varredura) VALUES (?,?,?,?,?)",
                (f"12345678000199-1-{i:06d}/2026", mol, uf, pub, "2026-11-13 00:00:00"))
        conn.commit()
    finally:
        conn.close()


def _mocks(monkeypatch):
    monkeypatch.setattr(prosp, "verificar_saude_busca",
                        lambda db, sem_cache=False: {"ok": True})
    monkeypatch.setattr(prosp, "buscar", lambda *a, **k: [])
    monkeypatch.setattr(prosp, "buscar_em_aberto", lambda *a, **k: ([], False))


def test_somente_em_aberto_vai_ate_o_fim_com_historico(db_vazio, monkeypatch):
    _mocks(monkeypatch)
    _semear(db_vazio, [("ABATACEPTE", "CE", ""), ("ADALIMUMABE", "CE", ""),
                       ("ANIDULAFUNGINA", "CE", "")])
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "ADALIMUMABE", "ANIDULAFUNGINA"],
                     ufs=["CE"], fonte="digitada", apenas_abertos=True)
    assert not r.get("abortado"), r.get("motivo_aborto")
    assert r["moleculas_varridas"] == 3


def test_historico_de_outra_uf_nao_dispara(db_vazio, monkeypatch):
    _mocks(monkeypatch)
    _semear(db_vazio, [("ABATACEPTE", "PB", ""), ("ADALIMUMABE", "PB", "")])
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "ADALIMUMABE"],
                     ufs=["CE"], fonte="digitada")
    assert not r.get("abortado"), r.get("motivo_aborto")


def test_historico_fora_da_janela_nao_dispara(db_vazio, monkeypatch):
    _mocks(monkeypatch)
    _semear(db_vazio, [("ABATACEPTE", "CE", "2020-01-10"), ("ADALIMUMABE", "CE", "2020-02-10")])
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "ADALIMUMABE"],
                     ufs=["CE"], fonte="digitada", dias=730)
    assert not r.get("abortado"), r.get("motivo_aborto")


def test_historico_no_escopo_continua_abortando(db_vazio, monkeypatch):
    """A válvula continua viva na busca completa, dentro do escopo."""
    _mocks(monkeypatch)
    _semear(db_vazio, [("ABATACEPTE", "CE", "2026-10-01"), ("ADALIMUMABE", "CE", "2026-10-02")])
    r = prosp.varrer(db_vazio, moleculas=["ABATACEPTE", "ADALIMUMABE"],
                     ufs=["CE"], fonte="digitada", dias=730)
    assert r.get("abortado") is True
    assert "histórico" in r["motivo_aborto"]
