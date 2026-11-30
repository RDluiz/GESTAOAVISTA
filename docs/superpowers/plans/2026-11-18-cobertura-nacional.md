# Cobertura nacional das buscas — Plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: superpowers:executing-plans (ou subagent-driven-development). Passos em checkbox.

**Objetivo:** toda busca de fonte externa passa a cobrir as 27 UFs; cada consultor continua VENDO só a sua região.

**Regra (decisão do Luiz, 18/11/2026) — vale para o sistema inteiro:** a COLETA é nacional (27 UFs); a EXIBIÇÃO filtra pelas UFs de quem está logado (`get_user_ufs`). Nenhuma coleta pode depender de um consultor da região ter entrado e clicado. Comentário datado onde a regra muda comportamento.

**Diagnóstico (banco de produção, lido em 18/11/2026):**
| Frente | Cobertura hoje | Causa |
|---|---|---|
| Pesquisa de Preço Compras.gov (`comprasgov_preco`) | 27 UFs | já nacional |
| Oportunidades PNCP | 27 UFs | já nacional |
| Cruzamento PNCP × contratos | 26 UFs (segue nossos contratos) | já correto |
| Itens licitados por estado (`licitacoes.atualizar`) | 7 UFs coletadas (AC,CE,GO,MA,PI,RN,SP); SE nunca rodou | só por botão, UF a UF; fora do agendador |
| Portais estaduais (`dp_compras`, `coleta.FONTES`) | 11 UFs; rotina automática só nas "em uso" | 16 UFs sem leitor; `rotina_automatica` filtra `em_uso` |
| Plano de compras (`pca.ORGAOS`) | 41 órgãos em 18 UFs | faltam BA, DF, ES, MG, PI, PR, RR, RS, SE |
| Prospecção PNCP (`pncp_prospeccao`) | 5 UFs | varre as UFs de quem está logado; fora do agendador |
| Contratos federais (Portal da Transparência) | — | plano próprio `2026-11-18-transparencia-contratos.md`, já nacional |

## Regras globais
- Coletas incrementais: cada frente guarda até onde leu e só complementa (as metas por UF já existentes continuam valendo).
- Silêncio da fonte: UF que falhou fica incompleta e é retomada; nunca vira "zero".
- Dado externo desde 01/01/2025 (contratos federais: pela vigência — decisão de 18/11).
- Agendador = `web/backend/app/rotinas.py` (`ROTINAS`, trava + espera de 1 h após falha). Rotina nova = uma entrada ali.
- Testes nunca tocam `dados.db` (`db_vazio`, sessão HTTP falsa). Commits pelo Luiz no Windows.

## Foco de revisão
1. Rotina nacional que dura mais que o prazo da trava e roda duas vezes em paralelo.
2. Uma UF com fonte fora do ar travando as outras 26 (tem que seguir e marcar só ela incompleta).
3. Tela de um consultor passando a mostrar UF de outro após a coleta nacional.
4. Primeira carga nacional pesando no banco no horário de uso (lock na tela Mercado).
5. Prospecção nacional multiplicando a conferência de itens (custo de rede) sem limite por rodada.

---

### Tarefa 1 — Guarda da exibição por região
- Teste-guarda: para cada rota que lê dado externo (Mercado/licitações, Prospecção, Oportunidades, Contratos/olho, PCA), usuário com UFs {PB} não recebe linha de SP mesmo com SP no banco.
- Só corrige se algum teste falhar. Arquivo: `tests/test_exibicao_por_regiao.py`.

### Tarefa 2 — Itens licitados nas 27 UFs, automático
- Rotina nova `licitacoes_nacional` em `ROTINAS` (módulo "mercado", trava 6 h): percorre `licitacoes.FONTES` (27 UFs), chama `licitacoes.atualizar(db, uf)` só onde a meta da UF venceu (1×/dia); UF que falha → incompleta, segue para a próxima; retorno False se alguma ficou incompleta.
- Investigar por que SE (`se_comprasnet`) nunca gravou coleta: rodar `atualizar(db,"SE")` com sessão falsa e com a real no Windows; corrigir ou registrar a fonte como indisponível com motivo.
- Testes: rotina com 3 UFs falsas, a 2ª levanta erro → 1ª e 3ª gravadas, 2ª incompleta, retorno False; segunda chamada no mesmo dia não refaz as completas.

### Tarefa 3 — Portais estaduais: rotina para todas as UFs com leitor
- `coleta.rotina_automatica`: trocar `em_uso(db, uf)` por "toda UF de `ufs_ativas()`"; UF nunca coletada começa em `INICIO_PADRAO` (2025-01). Comentário datado.
- Primeira carga das UFs novas fatiada: no máximo N meses por UF por rodada (`DADOS_PUBLICOS_MESES_POR_RODADA`, padrão 6) para não segurar o banco horas.
- Testes: UF com leitor e nunca coletada entra na rotina; fatia respeitada; UF que falha não para as outras.

### Tarefa 4 — Plano de compras: completar as 9 UFs
- Para BA, DF, ES, MG, PI, PR, RR, RS, SE: achar o CNPJ da Secretaria Estadual de Saúde (e Fundo Estadual, se publicar o PCA) no PNCP; conferir que o órgão publica PCA em 2025/2026; acrescentar em `pca.ORGAOS` no mesmo formato.
- Órgão que não publica PCA: não entra; registrar no docstring de `ORGAOS` ("conferido em DD/MM, sem PCA no PNCP").
- Verificação: rodar `coletar_pca` só para os órgãos novos no Windows e conferir itens gravados por UF.

### Tarefa 5 — Prospecção nacional pelo agendador
- Rotina nova `prospeccao_nacional` em `ROTINAS` (módulo "prospeccao"): `prospeccao_service.varrer(db, ufs=None→27 UFs)` reaproveitando o cursor (`pncp_cursor_varredura`) para continuar de onde parou; limite de moléculas por rodada (`PROSPECCAO_MOLECULAS_POR_RODADA`) para caber na trava.
- Antes de ligar: MEDIR uma rodada nacional com 20 moléculas (tempo, chamadas, itens conferidos) e registrar no plano; ajustar o limite pela medida.
- O botão manual continua varrendo a região de quem clicou.
- Testes: rotina chama `varrer` sem filtro de UF; cursor avança entre rodadas; botão manual mantém `get_user_ufs`.

### Tarefa 6 — Portais estaduais que faltam (onda separada, planejada aqui só a fila)
- Fila por volume de contratos nossos: SP, RS, DF, PR, MS, AM, PA, MT, AC, RO, SE, AL, TO, AP, RR, RN.
- Para cada UF: sondagem só-leitura (padrão `scripts/medicoes/sondar_*.py`) → decisão do Luiz → leitor em `services/dados_publicos/<uf>.py` + entrada em `coleta.FONTES`. Base: `claude/inventario_portais_estaduais.md`.
- Nada disto é executado neste plano sem nova aprovação por UF.

### Tarefa 7 — Documentação e verificação
- CLAUDE.md: a regra "coleta nacional, exibição por região".
- Suíte inteira verde.
- No Windows: após 1 dia de agendador, consulta de cobertura por UF (licitações, dp_compras, PCA, prospecção) mostrando as 27 (ou o motivo da que faltar).

## Ordem sugerida
1 → 2 → 3 → 4 → 5 (com medida antes de ligar) → 7. Tarefa 6 em ondas, UF a UF. O plano de contratos federais roda em paralelo (independente).
