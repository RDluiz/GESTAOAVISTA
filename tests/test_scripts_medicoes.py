"""Tarefa C1 (10/11/2026): scripts de medição movidos para `scripts/medicoes/` com README."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

ARQUIVOS_MEDICOES = (
    "amostra_classificacao_pca.py",
    "amostra_cobertura_pca.py",
    "amostra_excluidos_exame.py",
    "amostras_25.py",
    "amostras_pca.py",
    "auditar_cobertura_saldo.py",
    "auditar_min_token.py",
    "carregar_catmat.py",
    "comparar_coberto_2026.py",
    "conferir_pca_ce.py",
    "corte_rotulagem_t40.py",
    "diagnostico_cobertura_planos.py",
    "dimensionar_ponte_cache.py",
    "ganho25_output.txt",
    "levantar_lixo_vocab.py",
    "localizar_itens_print.py",
    "medir_busca_por_orgao.py",
    "medir_catmat_pdm.py",
    "medir_conferencia_onda.py",
    "medir_ganho_25.py",
    "medir_itens_truncados.py",
    "medir_nao_medicamentos.py",
    "medir_pca_catalogo.py",
    "medir_r4_irma.py",
    "medir_recall_25.py",
    "medir_removidos_q2b.py",
    "medir_sinal_positivo.py",
    "medir_t41_analise.py",
    "medir_todos_sql.py",
)


def test_scripts_medicoes_movidos_e_documentados():
    pasta_scripts = RAIZ / "scripts"
    pasta_med = pasta_scripts / "medicoes"
    assert pasta_med.is_dir(), "scripts/medicoes/ deve existir"
    readme = pasta_med / "README.md"
    assert readme.is_file(), "scripts/medicoes/README.md deve existir"
    texto_readme = readme.read_text(encoding="utf-8")

    for nome in ARQUIVOS_MEDICOES:
        assert not (pasta_scripts / nome).exists(), f"{nome} ainda está em scripts/"
        assert (pasta_med / nome).is_file(), f"{nome} não encontrado em scripts/medicoes/"
        assert nome in texto_readme, f"{nome} não listado em scripts/medicoes/README.md"


def test_scripts_medicoes_sys_path_sobe_dois_niveis():
    pasta_med = RAIZ / "scripts" / "medicoes"
    assert pasta_med.is_dir()
    for arq in sorted(pasta_med.glob("*.py")):
        txt = arq.read_text(encoding="utf-8")
        assert "parents[1]" not in txt, f"{arq.name} ainda usa parents[1]"
        assert "Path(__file__).resolve().parent.parent\n" not in txt, (
            f"{arq.name} ainda usa .parent.parent"
        )
        assert "= os.path.dirname(os.path.dirname(os.path.abspath(__file__)))" not in txt, (
            f"{arq.name} ainda sobe apenas 1 nível com os.path.dirname"
        )
