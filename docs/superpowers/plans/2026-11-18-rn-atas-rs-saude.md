# Atas da SESAP-RN e dados abertos da SES-RS — Plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: superpowers:executing-plans. Passos em checkbox.

**Objetivo:** trazer (1) as atas de registro de preço de medicamentos da SESAP-RN, (2) os contratos/atas da SES-RS com consumo, e (3) a situação do estoque do componente especializado nos municípios do RS, com uma peça nova na tela.

**Evidência:** `scripts/medicoes/amostras/sondagem_portais_20261118_1334.txt` e `sondagem_rs_rn_20261118_1340.txt`.

## Decisões do Luiz (18/11/2026)
- Atas entram pela VIGÊNCIA (como os contratos federais): toda ata com vigência a partir de 01/01/2025, mesmo com pregão anterior.
- O estoque da SES-RS vale a peça nova na tela.
- Coleta nacional, tela pela região de quem está logado (RS só para quem tem RS; admin vê tudo).

## Regras globais
- Silêncio da fonte: download incompleto, cabeçalho não reconhecido ou queda brusca de linhas (< 50% da leitura anterior) → coleta incompleta, nada apagado.
- Leitores acham o cabeçalho sozinhos (planilha mantida à mão; linha "Contagem de Atas =" antes do cabeçalho).
- `molecula_norm.py` não muda; molécula via `licitacoes.classificar` (régua da carteira).
- Rodam dentro da rotina diária `licitacoes_nacional` (1×/dia cada, meta própria), nunca derrubam a coleta do estado.
- Testes com amostras REAIS da sondagem em `tests/fixtures/`; nada toca o dados.db.

## Foco de revisão
1. Mesma ata nas várias abas do RN gravada mais de uma vez.
2. Ata com CNPJ vazio ficando sem fornecedor_raiz (some da aba Contratos) — tem que vir da aba de fornecedores.
3. Estoque: município que sumiu de um arquivo parcial virando "sem estoque".
4. Código GCE sem nome no estoque (contrato fica sem molécula → não aparece).
5. Valor "0,0300" / "R$ 4,18" / "12.600" mal convertido.

---

### Tarefa 1 — Leitor das atas do RN (`services/dados_publicos/rn_atas.py`)
- Baixa a aba principal (gid 299177704) e a de fornecedores (gid 1692561182) por exportação CSV da planilha `10iVItZa4gtNnYlb0uoXFD5MIae1REr2A`.
- Acha o cabeçalho (linha com DESCRIÇÃO e FORNECEDOR); colunas por nome, não por posição.
- CNPJ vazio → busca o nome do fornecedor (normalizado) na aba de fornecedores.
- Linha → `dp_licitacao_itens`: `fonte='rn_atas'`, uf RN, esfera E, orgao "SESAP-RN · <unidade detentora>", orgao_cnpj 08241754000145, chave `rn{processo}-{ata}-{item}-{raiz}`, `numero_licitacao` = registro de preços, `modalidade` = "Ata de registro de preços", `marca`, `valor_unit_homologado`, `quantidade`, `data` = início estimado (vigência − 1 ano), `vigencia_fim` = VIGÊNCIA.
- Entra só ata com vigência ≥ 2025-01-01 (decisão de 18/11).
- Testes com 30 linhas reais (incluindo a linha "Contagem de Atas =", CNPJ vazio, "0,0300", "12.600"): cabeçalho achado; CNPJ completado; ata de vigência 30/07/2025 entra e de 03/04/2012 não; mesma linha duas vezes grava uma; cabeçalho trocado → incompleto.

### Tarefa 2 — Contratos da SES-RS (`services/dados_publicos/rs_saude.py`)
- `contrato.csv` → `dp_licitacao_itens`: `fonte='rs_ses_contratos'`, uf RS, esfera E, orgao "SES-RS", orgao_cnpj 87958625000149, descrição = nome do medicamento pelo Código GCE (mapa tirado dos arquivos de estoque), `quantidade` = Qtd. Previsão, nova coluna `quantidade_consumida`, `vigencia_fim` = fim prorrogado ou fim.
- GCE sem nome → linha guardada com descrição "GCE <código>" e contada no relatório (não some em silêncio).
- Testes com as 3 linhas reais da sondagem + mapa de GCE.

### Tarefa 3 — Estoque da SES-RS
- Tabela `dp_rs_estoque(responsabilidade, municipio, dispensador, medicamento, codigo_gce, tipo, situacao, situacao_desde, molecula_chave, atualizado_em, PK(responsabilidade, municipio, dispensador, medicamento))`.
- Lê os dois zips (estadual e federal), todos os CSVs de município. Substitui o retrato só se a leitura for íntegra (todos os arquivos lidos e ≥ 50% das linhas da anterior). `situacao_desde` só muda quando a situação muda (quando ficou "Indisponível").
- `resumo_estoque(db, molecula_chave)` → por situação: municípios, dispensadores, desde quando.
- Testes: dois retratos seguidos (situação muda → `situacao_desde` muda; igual → mantém); arquivo truncado → nada substituído.

### Tarefa 4 — Na tela
- Rota `GET /api/mercado/estoque-rs?molecula=` (filtro por região: só quem vê RS).
- Ficha da molécula (`MoleculasPage.jsx`) e card "Vencedores e preços" do contrato do RS (`ContratosPage.jsx`): bloco "Estoque SES-RS: Indisponível em N municípios · Disponível em M" com a lista ao abrir e "desde DD/MM".
- Contratos da SES-RS e atas do RN: barra "consumido X de Y" quando houver `quantidade_consumida`; selo de vigência (já existe).

### Tarefa 5 — Agendador, documentação e verificação
- `coleta.rotina_licitacoes_nacional` chama `rn_atas.atualizar` e `rs_saude.atualizar` (1×/dia cada, meta própria, falha não derruba).
- CLAUDE.md (fontes), inventário do projeto.
- Suíte inteira verde; no Windows: rodar uma vez e conferir contagens (RN ~1.000 linhas, RS 158 contratos, estoque ~497 municípios).
