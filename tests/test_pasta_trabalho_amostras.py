"""Tarefa C2 (10/11/2026): planilhas e CSVs de trabalho saem da raiz para
`trabalho/` e `scripts/medicoes/amostras/`, com `README.md` em cada pasta.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

PLANILHAS_TRABALHO = (
    "bevacizumabe CE.xlsx",
    "Cópia de INADIMPLENCIA JUNHO.xlsx",
    "INADIMPLENCIA AGOSTO.xlsx",
    "INADIMPLENCIA JULHO.xlsx",
    "INADIMPLENCIA NOVEMBRO.xlsx",
    "INADIMPLENCIA OUTUBRO.xlsx",
    "INADIMPLENCIA SETEMBRO.xlsx",
    "prospeccao_por_contrato_2026-08-06 (11).xlsx",
    "prospeccao_por_contrato_2026-08-06.xlsx",
    "RELATÓRIO CONTRATOS 01.10.2026.xlsx",
    "RELATÓRIO CONTRATOS 03.08.2026.xlsx",
    "RELATÓRIO CONTRATOS 03.09.2026.xlsx",
    "RELATÓRIO CONTRATOS 06.08.2026.xlsx",
    "RELATÓRIO CONTRATOS 08.09.2026.xlsx",
    "RELATÓRIO CONTRATOS 08.10.2026.xlsx",
    "RELATÓRIO CONTRATOS 09.11.2026.xlsx",
    "RELATÓRIO CONTRATOS 13.10.2026.xlsx",
    "RELATÓRIO CONTRATOS 19.10.2026.xlsx",
    "RELATÓRIO CONTRATOS 20.08.2026.xlsx",
    "RELATÓRIO CONTRATOS 26.10.2026.xlsx",
    "RELATÓRIO CONTRATOS 27.08.2026.xlsx",
    "RELATÓRIO CONTRATOS 30.07.2026.xlsx",
    "RELATÓRIO CONTRATOS 31.08.2026.xlsx",
)

ARQUIVOS_AMOSTRAS = (
    "amostra_cobertura_2026.csv",
    "amostra_cobertura_2026_PRECONFERIDA.csv",
    "amostra_cobertura_2027.csv",
    "amostra_excluidos_100.csv",
    "amostra_excluidos_100_PRECONFERIDA.csv",
    "amostra_excluidos_exame_100.csv",
    "amostra_medicamento_200.csv",
    "amostra_medicamento_200_PRECONFERIDA.csv",
    "amostra_outros_10.csv",
    "amostra_outros_10_PRECONFERIDA.csv",
    "amostra_outros_5_PRECONFERIDA.csv",
    "BEVACIZUMABE PB.csv",
    "diagnostico_cobertura_planos.csv",
    "lista.txt",
)


def test_planilhas_saem_da_raiz_para_trabalho():
    pasta_trab = RAIZ / "trabalho"
    assert pasta_trab.is_dir(), "trabalho/ deve existir"
    readme = pasta_trab / "README.md"
    assert readme.is_file(), "trabalho/README.md deve existir"
    txt = readme.read_text(encoding="utf-8")

    for nome in PLANILHAS_TRABALHO:
        assert not (RAIZ / nome).exists(), f"{nome} ainda está na raiz"
        assert nome in txt, f"{nome} não documentado em trabalho/README.md"


def test_amostras_saem_da_raiz_para_scripts_medicoes_amostras():
    pasta_am = RAIZ / "scripts" / "medicoes" / "amostras"
    assert pasta_am.is_dir(), "scripts/medicoes/amostras/ deve existir"
    readme = pasta_am / "README.md"
    assert readme.is_file(), "scripts/medicoes/amostras/README.md deve existir"
    txt = readme.read_text(encoding="utf-8")

    for nome in ARQUIVOS_AMOSTRAS:
        assert not (RAIZ / nome).exists(), f"{nome} ainda está na raiz"
        assert nome in txt, f"{nome} não documentado em scripts/medicoes/amostras/README.md"
        # CORRIGIDO em 10/11/2026: os CSVs de amostra NÃO estão no git. Exigir
        # que existam quebrava o teste numa cópia limpa ou depois de apagar
        # uma amostra velha — sem nada ter mudado no sistema. O que se trava
        # é que saíram da raiz e estão documentados; a presença física não.
