"""DATE('now') do SQLite é UTC. Entre 21h e 00h BRT, já é AMANHÃ.

A Frente 2 corrigiu isso em `oportunidades_service` em 08/09/2026, mas
`listar_alvos` do `pncp_service` continuava usando DATE('now') em três pontos —
achado na varredura de 10/09/2026.

O dano não é sumir da lista: é o MARCO. `data_referencia` é `data_contrato`
quando o contrato está vigente e `vigencia` quando venceu. Um contrato que vence
HOJE troca de lado às 21h, e com ele o marco que decide o que é "contrato novo".
Medido na base real: o alvo ENZALUTAMIDA/SEFAZ-AM tinha o marco saltando de
2025-09-09 para 2026-09-10 — um ano de sucessores escondido.
"""
from datetime import date, timedelta

import pytest

from services.pncp_service import listar_alvos


@pytest.fixture
def contrato_que_vence_hoje(db_vazio):
    hoje = date.today().isoformat()
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, vigencia, data_contrato, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("1", "07.954.571/0001-04", "SESA CE", "CE", "PEMBROLIZUMABE",
                  "KEYTRUDA", hoje, "2025-01-15", 1000.0))
    conn.commit(); conn.close()
    return db_vazio


def test_contrato_que_vence_hoje_ainda_e_vigente(contrato_que_vence_hoje):
    hoje = date.today().isoformat()
    df = listar_alvos(contrato_que_vence_hoje, escopo="vigentes", hoje=hoje)
    assert len(df) == 1
    assert int(df.iloc[0]["vigente"]) == 1


def test_o_marco_nao_muda_por_causa_do_fuso(contrato_que_vence_hoje):
    """Com a data de AMANHÃ — o que DATE('now') devolvia entre 21h e 00h — o
    contrato viraria vencido e o marco pularia para a data de vencimento."""
    hoje = date.today().isoformat()
    amanha = (date.today() + timedelta(days=1)).isoformat()
    certo = listar_alvos(contrato_que_vence_hoje, escopo="recentes", hoje=hoje)
    errado = listar_alvos(contrato_que_vence_hoje, escopo="recentes", hoje=amanha)
    assert certo.iloc[0]["data_referencia"] == "2025-01-15"      # data do contrato
    assert errado.iloc[0]["data_referencia"] == hoje             # o defeito
    assert certo.iloc[0]["data_referencia"] != errado.iloc[0]["data_referencia"]


def test_nao_sobrou_date_now_em_listar_alvos():
    """Guarda de regressão. Ignora comentários — o próprio aviso contra
    DATE('now') contém a expressão."""
    import inspect
    import re
    from services import pncp_service
    fonte = inspect.getsource(pncp_service.listar_alvos)
    codigo = []
    for linha in fonte.splitlines():
        sem_py = re.sub(r"#.*$", "", linha)          # comentário Python
        sem_sql = re.sub(r"--.*$", "", sem_py)       # comentário SQL
        codigo.append(sem_sql)
    assert "DATE('now')" not in "\n".join(codigo), \
        "DATE('now') voltou ao código — o SQLite resolve em UTC"


def test_limpar_orfas_so_roda_apos_achado():
    """A limpeza de órfãs só pode acontecer quando a molécula ACHOU algo naquela
    rodada. Sem essa guarda, uma molécula que volta vazia por instabilidade da
    API teria o histórico apagado como se tivesse sumido da fonte.

    A proteção vive no chamador (`scripts/revarrer_prospeccao.py`), não na
    função — então é o chamador que este teste vigia.
    """
    import re
    from pathlib import Path
    raiz = Path(__file__).resolve().parent.parent
    alvos = []
    for py in raiz.rglob("*.py"):
        if "tests" in py.parts or py.name == "prospeccao_service.py":
            continue
        texto = py.read_text(encoding="utf-8", errors="ignore")
        if "limpar_orfas_molecula(" not in texto:
            continue
        alvos.append(py)
        linhas = texto.splitlines()
        for n, linha in enumerate(linhas):
            if "limpar_orfas_molecula(" not in linha:
                continue
            # a guarda tem que estar nas linhas ANTERIORES do mesmo bloco
            anteriores = "\n".join(linhas[max(0, n - 12):n])
            assert re.search(r'achados["\']?\s*,\s*0\)\s*>\s*0|achados.*>\s*0',
                             anteriores), (
                f"{py.name}:{n+1} chama limpar_orfas_molecula sem conferir "
                "'achados > 0' antes — leia o comentário em prospeccao_service.")
    assert alvos, "ninguém mais chama limpar_orfas_molecula — teste desatualizado"


def test_varredura_registra_quem_iniciou():
    """O estado é global do PROCESSO: sem isto, o usuário B via a barra de
    progresso do A e achava que era dele."""
    from pathlib import Path
    base = Path(__file__).resolve().parent.parent / "web" / "backend" / "app" / "routers"
    for nome in ("pncp.py", "prospeccao.py", "oportunidades.py"):
        texto = (base / nome).read_text(encoding="utf-8")
        assert '"iniciado_por"' in texto, f"{nome} não registra quem iniciou"


# ── Data impossível vinda da planilha ────────────────────────────────────────

def test_vigencia_anterior_a_assinatura_nao_corrompe_o_marco(db_vazio):
    """MEDIDO 11/09/2026: 60 contratos têm vigência ANTERIOR à assinatura, e
    somando exatamente 1 ano à vigência 59 deles ficam coerentes — a planilha de
    origem perde a virada do ano quando o prazo atravessa dezembro. 12 casos são
    de 2026, então ainda acontece.

    O campo é LIDO da planilha, não calculado: não dá para consertar aqui. O que
    não pode acontecer é a data falsa virar o MARCO da sucessão e esconder um
    ano de sucessores.
    """
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, data_contrato, vigencia, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("103/2020", "07.954.571/0001-04", "HOSP X", "CE", "SUNITINIBE",
                  "X", "2020-10-23", "2020-01-23", 100.0))   # vence ANTES de assinar
    conn.commit(); conn.close()

    df = listar_alvos(db_vazio, escopo="recentes", meses_retroativos=999)
    assert len(df) == 1
    linha = df.iloc[0]
    assert int(linha["data_suspeita"]) == 1, "a data impossível não foi sinalizada"
    # o marco cai para a data do contrato, nunca para a vigência falsa
    assert linha["data_referencia"] == "2020-10-23"


def test_contrato_normal_nao_e_marcado_como_suspeito(db_vazio):
    conn = db_vazio.get_connection()
    conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                    principio_ativo, descricao, data_contrato, vigencia, vl_total)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 ("1", "07.954.571/0001-04", "HOSP X", "CE", "SUNITINIBE",
                  "X", "2026-01-10", "2026-12-31", 100.0))
    conn.commit(); conn.close()
    df = listar_alvos(db_vazio, escopo="recentes", meses_retroativos=999)
    assert int(df.iloc[0]["data_suspeita"]) == 0
