# Contratos federais vigentes (Portal da Transparência) — Plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: superpowers:executing-plans (ou subagent-driven-development). Passos em checkbox.

**Objetivo:** trazer para o RESERVA_WEB os itens de medicamento dos contratos federais VIGENTES (MS, EBSERH, Exército, Marinha, Aeronáutica) das 27 UFs — fornecedor, preço unitário, quantidade e fim da vigência — com carga inicial única e atualização diária incremental.

**Arquitetura:** módulo novo `services/dados_publicos/transparencia_contratos.py`. Tabela de controle própria `dp_tf_contratos` (um registro por contrato: o que já foi lido). Os itens vão para `dp_licitacao_itens` (fonte `transparencia_contrato`, esfera `F`), que Mercado, olho da aba Contratos e ficha da molécula já leem — sem tela nova. Coluna nova `vigencia_fim` em `dp_licitacao_itens`.

**Base de evidência:** `claude/sondagem_transparencia_20261118.md` (projeto) e `scripts/medicoes/amostras/sondagem2_transparencia_20261118_1214.*`.

## Regras globais
- **Decisão do Luiz (18/11/2026):** para esta fonte vale a VIGÊNCIA, não a data da compra — entra todo contrato com vigência a partir de 01/01/2025, mesmo que a compra de origem seja anterior. Comentário datado no código.
- 27 UFs. Coleta nacional; a tela filtra pela região do consultor (como hoje).
- Chave em `.env` `TRANSPARENCIA_CHAVE`; nunca em log, relatório ou mensagem de erro. Sem chave → resultado "sem chave", nunca "zero contratos".
- Limite da API: 400 req/min (6h–24h), 700 (0h–6h). Ritmo padrão 0,2 s entre chamadas; 429/5xx com nova tentativa.
- Silêncio da fonte: listagem de um órgão que não terminou NÃO marca contratos como encerrados nem apaga nada; registra `completo=0`.
- `molecula_norm.py` não muda. O classificador compartilhado (`licitacoes.classificar`) não muda neste plano.
- Testes nunca tocam `dados.db` (fixture `db_vazio`, sessão HTTP falsa).
- Commits `tipo(escopo): descrição` em português, feitos pelo Luiz no Windows.

## Foco de revisão (riscos sem teste óbvio)
1. Reagente/disco de antibiograma/exame com nome de molécula (ESTRADIOL, AMICACINA) entrando como medicamento.
2. Item que já existe pela Pesquisa de Preço (`pp{idCompraItem}-{raiz}`) sendo gravado duas vezes.
3. Carga inicial interrompida (PC desligado) recomeçando do zero em vez de continuar.
4. Aditivo que muda só o fim da vigência não chegando aos itens já gravados.
5. Paginação do Exército (>6.000 contratos) parando num teto fixo e o sistema achando que terminou.

---

### Tarefa 1 — Tabelas e coluna
- Criar `dp_tf_contratos(id INTEGER PK, orgao TEXT, ug TEXT, uf TEXT, numero TEXT, objeto TEXT, fornecedor_nome TEXT, fornecedor_cnpj TEXT, data_assinatura TEXT, vigencia_fim TEXT, valor REAL, itens_estado TEXT, itens_valor_lido REAL, itens_lidos_em TEXT, visto_em TEXT)` — `itens_estado` ∈ {`pendente`, `lido`, `pulado_objeto`, `erro`}.
- Criar `dp_tf_coletas(orgao TEXT PK, completo INT, lidos INT, paginas INT, detalhe TEXT, coletado_em TEXT)`.
- `ALTER TABLE dp_licitacao_itens ADD COLUMN vigencia_fim TEXT` dentro de `licitacoes.garantir_tabela` (mesmo padrão de `marca`/`esfera`).
- Teste: `tests/test_transparencia_tabelas.py` — em `db_vazio`, `garantir_tabela` cria as três estruturas; rodar duas vezes não falha.

### Tarefa 2 — Cliente HTTP e listagem incremental
- `ler_chave()`, `class Cliente` (reaproveitar o de `scripts/medicoes/sondar_transparencia.py`, sem `print` da chave).
- `ORGAOS = {"36000": "Ministério da Saúde", "26443": "EBSERH", "52121": "Comando do Exército", "52131": "Comando da Marinha", "52111": "Comando da Aeronáutica"}`.
- `listar_contratos(cli, orgao, hoje) -> (lista, completo)`: `/contratos?codigoOrgao=&dataInicial=01/01/2025&dataFinal=<hoje>&pagina=N` até página vazia; SEM teto de páginas; falha de rede após novas tentativas → `completo=False`.
- `sincronizar_lista(db, orgao, contratos, completo, agora)`: upsert em `dp_tf_contratos`; UF via `dp_uasg` (código da UG = UASG). Contrato novo → `pendente`. Contrato existente com `valor` diferente de `itens_valor_lido` → volta a `pendente`. Mudou só `vigencia_fim` → atualiza a linha e faz `UPDATE dp_licitacao_itens SET vigencia_fim=? WHERE fonte='transparencia_contrato' AND processo=?` (processo = id do contrato) e também nas linhas `pp` casadas (Tarefa 4).
- Objeto claramente não medicamento → `pulado_objeto` (regex: CARRO-PIPA|PIPA|OBRA|REFORMA|LOCA[CÇ][AÃ]O DE VE[IÍ]CULO|VIGIL[AÂ]NCIA|LIMPEZA|COMBUST[IÍ]VEL|PASSAGE|ENGENHARIA|MANUTEN[CÇ][AÃ]O PREDIAL). Só o óbvio — na dúvida, lê os itens.
- Testes (`tests/test_transparencia_lista.py`, sessão falsa): pagina até vazia (3 páginas → 45 contratos); falha na página 2 → `completo=False` e nenhum contrato existente alterado para encerrado; contrato com valor alterado volta a `pendente`; aditivo só de vigência propaga para os itens; objeto "OPERAÇÃO CARRO-PIPA" → `pulado_objeto`; UF vem de `dp_uasg`.

### Tarefa 3 — Itens e filtro de medicamento
- `ler_itens(cli, id_contrato) -> list`: só a página 1 (a página 2 repete), dedup por `(numero, descricao)`.
- `_NAO_MEDICAMENTO_TF` aplicado ANTES de `classificar`, valendo mesmo com molécula achada: REAGENTE|DIAGN[OÓ]STICO|ANTIBIOGRAMA|DISCO|EXAME|DESINFETANTE|AMACIANTE|SANEANTE|INDICADOR BIOL[OÓ]GICO|AGENTE EMB[OÓ]LICO|APARELHO|VENTILADOR|EQUIPAMENTO|CONTROLE (DE )?QUALIDADE.
- Item → dict no formato de `dp_licitacao_itens`: `chave = f"tc{numero}-{raiz8}"`, `fonte='transparencia_contrato'`, `esfera='F'`, `orgao=ug_nome`, `orgao_cnpj` (de `dp_uasg`), `processo=str(id_contrato)`, `numero_licitacao=numero[8:13]+'/'+numero[13:17]`, `data=data_assinatura`, `quantidade`, `valor_unit_homologado`, `fornecedor_*`, `descricao = descricao + ' ' + descComplementar`, `vigencia_fim`. Depois `licitacoes.classificar`.
- Testes (`tests/test_transparencia_itens.py`) com descrições REAIS da sondagem: "Reagente Para Diagnóstico Clínico ... Quantitativo De Estradiol" → fora; "Antibiograma ... DISCO AMICACINA 30 mcg" → fora; "Amaciante ... Dialquildimetilamônio" → fora; "DOXORRUBICINA CLORIDRATO" → dentro com molécula; "Imunoglobulina Humana Tipo: Normal, 50MG/ML, Solução Injetável" → dentro; página 2 repetida não duplica.

### Tarefa 4 — Gravação sem duplicar a Pesquisa de Preço
- `gravar_itens(db, contrato, itens, agora)`: para cada item, se existe linha `chave LIKE 'pp{numero}-%'` → só `UPDATE ... SET vigencia_fim=?` nela (não insere). Senão insere via `licitacoes._SQL` (+ coluna `vigencia_fim`). Marca o contrato `lido`, `itens_valor_lido=valor`, `itens_lidos_em=agora` — commit POR CONTRATO (retomada).
- **Não passa por `_dentro_do_periodo`** (regra da vigência, decisão de 18/11).
- Testes: item com `pp` igual no banco → 0 linhas novas e `vigencia_fim` preenchida na linha `pp`; item novo → 1 linha `tc`; regravar o mesmo contrato não duplica.

### Tarefa 5 — Orquestração: carga inicial e diária
- `atualizar(db, sessao=None, hoje=None, progresso=None, limite_itens=None) -> dict`: para cada órgão lista + sincroniza; depois lê itens de todos os `pendente`/`erro` (ordem: mais recente primeiro). `limite_itens` permite fatiar. Retorno: por órgão `{contratos, completo, novos, alterados}` + `{itens_lidos, gravados, pulados, erros}`.
- 1×/dia: meta `transparencia_contratos_dia`; marcada só se TODOS os órgãos completos e nenhum `pendente`.
- Ligação: no fim de `coleta.coletar_licitacoes_em_segundo_plano` (botão "Atualizar vencedores e preços"), chamar `transparencia_contratos.atualizar` dentro de try/except — nunca derruba a coleta dos estados.
- Script `scripts/coletar_transparencia.py` (+ `.bat`) para a CARGA INICIAL no Windows: roda até acabar, mostra progresso, pode ser interrompido e retomado (continua dos `pendente`).
- Testes: segunda execução no mesmo dia → `ja_feita_hoje`; execução interrompida (sessão falsa que levanta exceção no 3º contrato) → 2 `lido`, resto `pendente`; nova execução lê só os pendentes.

### Tarefa 6 — Mostrar na tela
- `contratos_mercado.ROTULO_FONTE["transparencia_contrato"] = "Portal da Transparência (contrato vigente)"`.
- Onde as linhas de `dp_licitacao_itens` são servidas (`licitacoes.listar`, `contratos_mercado.achado`, `mercado_do_estado`): incluir `vigencia_fim`.
- Frontend (`LicitacoesVencedores.jsx` e o olho em `ContratosPage.jsx`): selo "vigente até DD/MM/AAAA" (cinza se já venceu: "encerrado em DD/MM/AAAA").
- Teste de backend: `listar` devolve `vigencia_fim`; checagem de sintaxe do JSX com esbuild.

### Tarefa 7 — Documentação e verificação
- CLAUDE.md (fontes), `.env.example` (`TRANSPARENCIA_CHAVE`), `docs/PRD.md`.
- Suíte inteira verde (`pytest`).
- Verificação real pelo Luiz: carga inicial no Windows; conferir 5 itens da sondagem (doxorrubicina HU-CE, imunoglobulinas Grifols, icatibanto MS/DLOG, infliximabe Aeronáutica, alteplase HMA Manaus) aparecendo no Mercado com fornecedor, preço e vigência.

## Fora deste plano (depois)
- Outros órgãos federais de saúde (GHC, HCPA, INCA se não estiver no 36000, Hospital das Forças Armadas) — achar códigos via `/orgaos-siafi`.
- Levar o filtro `_NAO_MEDICAMENTO_TF` para o classificador compartilhado (afeta as outras fontes — medir antes).
- Sinal de prospecção "contrato vence em N dias".
