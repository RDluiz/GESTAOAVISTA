"""Tarefa C3 (10/11/2026): histórico de ondas e medições movido para `docs/historico/` com índice."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

ARQUIVOS_HISTORICO = (
    "CLASSIFICACAO_ITENS_PCA_2026.md",
    "CONFERENCIA_CE_20261029.md",
    "CRUZAMENTO_PCA_CONTRATOS.md",
    "DIAGNOSTICO_COBERTURA_PLANOS.md",
    "MEDICAO_PCA_CATALOGO_2026.md",
    "MEDICAO_VINCULO_ORGAO.md",
    "ONDA1_RESUMO.md",
    "ONDA2_5_RESUMO.md",
    "ONDA2_RESUMO.md",
    "ONDA3_RESUMO.md",
    "PROMPT_DEV_PNCP_BUSCA.md",
    "PROMPT_DEV_PNCP_CONFERENCIA.md",
    "PROMPT_DEV_PNCP_CONFERENCIA_PERF.md",
    "PROMPT_DEV_PNCP_CONFERENCIA_REVISAO.md",
    "PROMPT_DEV_PNCP_EXECUCAO_2_6.md",
    "PROMPT_DEV_PNCP_ITENS_TRUNCADOS.md",
    "PROMPT_DEV_PNCP_ONDA3.md",
    "PROMPT_DEV_PNCP_ONDA4_RECALL.md",
    "PROMPT_DEV_PNCP_REVARREDURA.md",
)


def test_docs_historico_movidos_e_indexados():
    pasta_docs = RAIZ / "docs"
    pasta_hist = pasta_docs / "historico"
    assert pasta_hist.is_dir(), "docs/historico/ deve existir"
    readme = pasta_hist / "README.md"
    assert readme.is_file(), "docs/historico/README.md deve existir"
    txt_readme = readme.read_text(encoding="utf-8")

    for nome in ARQUIVOS_HISTORICO:
        assert not (pasta_docs / nome).exists(), f"{nome} ainda está em docs/"
        assert (pasta_hist / nome).is_file(), f"{nome} não encontrado em docs/historico/"
        assert nome in txt_readme, f"{nome} não listado em docs/historico/README.md"


def test_nenhum_caminho_antigo_docs_historico_sobrou():
    alvos = [RAIZ / "CLAUDE.md", RAIZ / "docs", RAIZ / "services", RAIZ / "tests", RAIZ / "scripts"]
    for t in alvos:
        arquivos = [t] if t.is_file() else sorted(t.rglob("*"))
        for f in arquivos:
            if not f.is_file() or "__pycache__" in f.parts or f.suffix in (".pyc", ".db"):
                continue
            if "superpowers" in f.parts or f.name == "test_docs_historico.py":
                continue
            txt = f.read_text(encoding="utf-8", errors="replace")
            for nome in ARQUIVOS_HISTORICO:
                assert f"docs/{nome}" not in txt, f"{f.as_posix()} ainda cita docs/{nome}"
                assert f"docs\\{nome}" not in txt, f"{f.as_posix()} ainda cita docs\\{nome}"
