# Scripts de Medição e Diagnóstico (`scripts/medicoes/`)

Scripts de medição, amostragem e auditoria pontual (somente leitura sobre cópias do banco).

| Arquivo | Data e o que mediu |
|---|---|
| `amostra_classificacao_pca.py` | 28/10/2026 — Amostras para conferência da classificação do item planejado (Ponto 7). |
| `amostra_cobertura_pca.py` | 28/10/2026 — Gera uma amostra estratificada do cruzamento PCA × contratos para conferência. |
| `amostra_excluidos_exame.py` | 28/10/2026 — Amostra de itens excluídos como exame/serviço (Erro 1) para conferência. |
| `amostras_25.py` | 04/09/2026 (Onda 4, T4.0) — Reconstruir as amostras que sustentam o desenho da §2.5. |
| `amostras_pca.py` | 28/10/2026 — Gera todas as amostras da etapa 3 a partir de uma cópia do dados.db. |
| `auditar_cobertura_saldo.py` | 28/10/2026 — Audita as invariantes do saldo compartilhado na cobertura PCA × contratos. |
| `auditar_min_token.py` | 03/09/2026 (Onda 3) — A cegueira do MIN_TOKEN: o que a régua da §2.5 não consegue distinguir. |
| `carregar_catmat.py` | 02/09/2026 (Onda 3, T3.1) — CLI histórica da carga do catálogo CATMAT (classe 6505). |
| `comparar_coberto_2026.py` | 28/10/2026 — Tabela dos 11 'coberto' de 2026 da 1ª rodada × status atual. |
| `conferir_pca_ce.py` | 29/10/2026 — Relatório do PCA do Ceará (somente leitura). |
| `corte_rotulagem_t40.py` | 04/09/2026 (Onda 4, T4.0) — Corte de rotulagem das decisões adotadas do desenho §2.5. |
| `diagnostico_cobertura_planos.py` | 28/10/2026 — Diagnóstico do cruzamento PCA × contratos, por plano carregado. |
| `dimensionar_ponte_cache.py` | 02/09/2026 (T2.6.0b) — Dimensionamento da ponte pncp_itens_cache.numero_controle_pncp. |
| `ganho25_output.txt` | 31/08/2026 (Onda 2.5) — Saída textual da medição de ganho da §2.5. |
| `levantar_lixo_vocab.py` | 31/08/2026 (D3) — Levantamento de entradas do vocabulário curado que não são princípio ativo. |
| `localizar_itens_print.py` | 28/10/2026 — Localiza no PCA bruto do PNCP os itens do print de 28/10/2026. |
| `medir_busca_por_orgao.py` | 15/10/2026 — Portão 0 da busca por órgão (mede ao vivo na máquina do Luiz). |
| `medir_catmat_pdm.py` | 02/09/2026 (Onda 3, T3.2) — Medição dos três portões do catálogo CATMAT/PDM. |
| `medir_conferencia_onda.py` | 04/09/2026 — Medição da não-regressão da conferência nos itens (critério 5). |
| `medir_ganho_25.py` | 31/08/2026 (§2.5 v2) — Portão final da §2.5 (critério estrito após decisão do Luiz). |
| `medir_itens_truncados.py` | 01/09/2026 (T2.5) — Medição do teto de 100 itens por contratação no cache PNCP. |
| `medir_nao_medicamentos.py` | 31/08/2026 (D2) — Medição do acréscimo de termos de diagnóstico ao filtro de exclusão. |
| `medir_pca_catalogo.py` | 28/10/2026 — Medição leve e read-only do JSON bruto do PCA (PNCP) e do catálogo Compras. |
| `medir_r4_irma.py` | 08/09/2026 (R4) — Re-medição canônica da §2.5 após a regra do marcador de molécula irmã. |
| `medir_recall_25.py` | 31/08/2026 (§2.5 v2) — Medição de recall do casamento por texto (§2.5). |
| `medir_removidos_q2b.py` | 31/08/2026 (Q2b) — Medição do conjunto que a regra de exclusão realmente remove. |
| `medir_sinal_positivo.py` | 31/08/2026 (D2 v3) — Medição de sinal positivo de medicamento nas tabelas reais. |
| `medir_t41_analise.py` | 09/09/2026 (T4.1) — Análise dos ~720 pares que a regra de irmã custou. |
| `medir_todos_sql.py` | 10/11/2026 — Mede o 'Todos os estados' em SQL puro contra o painel atual (pandas). |

> **10/11/2026:** `pncp_itens_cache.itens` passou a ser guardado comprimido (zlib). Script daqui que leia essa coluna direto precisa passar o valor por `services.pncp_service.desempacotar_itens` antes do `json.loads`.
