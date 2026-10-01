"""O teto de moléculas tem de seguir a ORIGEM escolhida na varredura.

Bug de 11/09/2026, relatado pelo Luiz com a tela na mão. Ele marcou CE e PB,
escolheu REME/RENAME (620 moléculas), e a tela dizia duas coisas contraditórias:

    "Vai varrer 620 molécula(s) em CE, PB."
    "⚠ Consultou 472 de 620 substâncias — 148 ficaram de fora pelo limite.
      O corte é alfabético, a partir de RIFABUTINA."

A causa: o teto era calculado de `moleculas`, a contagem da origem AUTOMÁTICA
(472, os prioritários). Ao acrescentar o seletor de origem, o teto ficou para
trás — então qualquer origem MAIOR que a automática era cortada, sempre no
mesmo ponto da lista alfabética.

Este arquivo guarda os dois lados:
  · backend — o teto que chega é respeitado, e o corte, quando existe, é
    relatado (a régua de `silencio_nas_abas`);
  · frontend — o cálculo do teto não pode voltar a ignorar a origem.
"""
import re
from pathlib import Path

import pytest

from services.oportunidades_service import contagens_por_fonte, moleculas_alvo

TAB = (Path(__file__).resolve().parent.parent
       / "web" / "frontend" / "src" / "components" / "OportunidadesTab.jsx")


@pytest.fixture
def base(db_vazio):
    """Carteira pequena (2) e REME grande (5) — REME é a origem MAIOR."""
    conn = db_vazio.get_connection()
    for pa in ("ABIRATERONA", "BORTEZOMIBE"):
        conn.execute("""INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente,
                        principio_ativo, descricao, vigencia, data_contrato, vl_total)
                        VALUES (?,?,?,?,?,?,?,?,?)""",
                     (f"K-{pa}", "1", "ORGAO", "CE", pa, pa, "2026-12-31",
                      "2026-01-01", 1.0))
    for pa in ("AMOXICILINA", "CEFTRIAXONA", "DIPIRONA", "RIFABUTINA", "ZIDOVUDINA"):
        conn.execute("INSERT INTO reme_itens (dcb_base, dcb) VALUES (?,?)", (pa, pa))
    conn.commit(); conn.close()
    return db_vazio


def test_a_origem_maior_e_maior_mesmo(base):
    c = contagens_por_fonte(base)
    assert c["carteira"] == 2
    assert c["reme"] == 5, "é o caso que quebrava: REME > automática"


def test_o_teto_da_origem_escolhida_cobre_tudo(base):
    """Teto = tamanho da origem escolhida ⇒ nenhuma molécula fica de fora."""
    total = contagens_por_fonte(base)["reme"]
    assert len(moleculas_alvo(base, fonte="reme", limite=total)) == total


def test_teto_da_origem_ERRADA_corta_o_fim_alfabetico(base):
    """Reproduz o defeito: teto vindo da carteira (2) sobre a REME (5)."""
    teto_errado = contagens_por_fonte(base)["carteira"]
    cortada = moleculas_alvo(base, fonte="reme", limite=teto_errado)
    assert len(cortada) == 2
    assert "RIFABUTINA" not in cortada and "ZIDOVUDINA" not in cortada, \
        "some sempre o mesmo fim da lista — a lista é alfabética e não gira"


# ── Guarda do frontend ──────────────────────────────────────────────────────
# O cálculo do teto vive no JSX e o pytest não o executa; então vigiamos o
# texto. Um grep aqui vale mais do que descobrir de novo pela tela do Luiz.

def _linhas_do_teto():
    texto = TAB.read_text(encoding="utf-8")
    m = re.search(r"const\s+teto\s*=\s*[^\n]+", texto)
    assert m, "sumiu o cálculo do teto em OportunidadesTab.jsx"
    # pega também as ~8 linhas anteriores, onde o total da origem é montado
    ini = max(0, texto[:m.start()].count("\n") - 8)
    return "\n".join(texto.splitlines()[ini:m.end()])


def test_o_teto_do_frontend_considera_a_origem_escolhida():
    trecho = _linhas_do_teto()
    assert "fonteVarredura" in trecho and "contagensFonte" in trecho, (
        "o teto voltou a ignorar a origem escolhida. Com uma origem maior que a "
        "automática (REME tem 620 contra 472 dos prioritários), a varredura corta "
        "o fim da lista alfabética e sempre as mesmas substâncias ficam de fora.\n"
        f"Trecho atual:\n{trecho}")


def test_o_cabecalho_nao_fixa_uma_origem():
    """Dizia "Cobrindo 473 moléculas da lista de prioritários" com REME marcada.

    Só o código conta — o comentário que EXPLICA o defeito cita o texto antigo
    de propósito, e não pode disparar o guarda (mesma disciplina de
    test_pncp_fuso e test_frontend_fuso).
    """
    codigo = []
    for linha in TAB.read_text(encoding="utf-8").splitlines():
        nu = linha.strip()
        if nu.startswith(("//", "*", "/*")):
            continue
        codigo.append(linha)
    texto = "\n".join(codigo)
    assert "fonte.moleculas" not in texto, (
        "o cabeçalho voltou a anunciar a contagem da origem AUTOMÁTICA como se "
        "fosse a escolhida; ele tem de acompanhar o seletor")
