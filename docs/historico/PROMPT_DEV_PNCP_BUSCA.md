# Prompt para o agente de desenvolvimento — melhoria da busca PNCP

> **Como usar:** cole o bloco inteiro da seção "PROMPT" abaixo na primeira mensagem
> do agente (Claude Code, Cursor etc.), com o repositório RESERVA_WEB aberto.
> O diagnóstico que embasa tudo está em `docs/PNCP_MELHORIAS_BUSCA.md` e o agente
> é instruído a lê-lo antes de escrever qualquer linha.
>
> **Regras de construção aplicadas neste prompt** (para você saber por que ele é
> assim, e conseguir editá-lo sem quebrá-lo):
> 1. **Papel e objetivo antes de tarefa** — o agente precisa saber o que otimizar
>    antes de saber o que fazer, senão ele otimiza a coisa errada.
> 2. **Fatos medidos separados de opinião** — a seção "Verdade de base" traz só
>    número verificável. Isso impede o agente de inventar justificativa.
> 3. **Restrições antes de tarefas** — regra que ele tem que respeitar vem antes
>    da lista de trabalho; se vier depois, ele já decidiu.
> 4. **Uma tarefa = problema + evidência + entrega + critério de aceite** — sem
>    critério de aceite verificável, "pronto" vira opinião.
> 5. **Ordem de execução explícita e parada obrigatória entre ondas** — evita que
>    ele faça as três ondas num commit gigante impossível de revisar.
> 6. **Anti-padrões nomeados** — mais barato proibir o erro do que corrigir.
> 7. **Nada inventado sobre a API** — tudo que não foi validado ao vivo está
>    marcado como hipótese com instrução de validar primeiro.

---

## PROMPT

Você é um engenheiro sênior trabalhando no repositório **RESERVA_WEB** (Python +
FastAPI no backend, React no frontend, SQLite em `dados.db`). Sua missão é
melhorar o **sistema de busca do PNCP**, sem quebrar o comportamento que já foi
medido e validado.

### 0. Leia antes de começar (obrigatório)

1. `docs/PNCP_MELHORIAS_BUSCA.md` — o diagnóstico completo que originou este
   trabalho. Cada tarefa abaixo referencia uma seção dele.
2. O cabeçalho de `COMPRAS/monitor_pncp/pncp_api.py` (linhas 1-62). São 9 notas
   de comportamento **verificado ao vivo** da API, com data. Elas não são
   comentário decorativo: cada uma corrige um bug real. Trate-as como
   especificação.
3. `services/pncp_service.py` (`listar_alvos`, `varrer`, `_detalhar_itens`,
   `_persistir`), `services/prospeccao_service.py` (`buscar`, `buscar_em_aberto`,
   `varrer`) e `services/oportunidades_service.py`
   (`confirmar_moleculas_nos_itens`).

### 1. Objetivo

Nesta ordem de prioridade:

1. **Cobertura** — hoje a varredura automática enxerga 25% da carteira e sempre
   a mesma parte. Isso é o buraco funcional principal.
2. **Resiliência** — a busca depende de um endpoint não documentado e não há
   nenhum teste nem alarme. Uma mudança silenciosa de contrato zera o sistema
   sem ninguém perceber.
3. **Custo por achado** — a mesma lista de itens é baixada várias vezes; a
   consulta é feita num eixo que multiplica requisições.
4. **Recall** — molécula escrita com outro nome (sal, sinônimo, marca) é perdida.

O que **não** é objetivo: reescrever o cliente PNCP, mudar o modelo de dados das
telas, ou trocar a estratégia de casamento por relevância (ver Restrição R2).

### 2. Verdade de base (medido em 28/08/2026 sobre `dados.db` — não re-derive, confie)

| Fato | Valor |
|---|---|
| Pares (CNPJ do órgão × princípio ativo) no escopo `recentes` | 4.793 |
| Órgãos distintos nesse escopo | 684 |
| Pares varridos ao menos uma vez em toda a história de `pncp_cruzamentos` | 1.214 (**25%**) |
| Limite da varredura automática (`routers/pncp.py::iniciar_varredura_automatica`) | `limite=300`, `dias=365` |
| Ordenação de `listar_alvos` | `ORDER BY SUM(vl_total) DESC` + `.head(limite)` → **conjunto fixo** |
| Rodada de 28/08: linhas gravadas × contratações distintas | 571 × 264 |
| Pior caso de reprocessamento de itens (edital `05461142000170-1-000039/2026`) | 7 downloads da mesma lista |
| Linhas gravadas sem `numero_controle` na mesma rodada | 81 de 571 |
| Princípios ativos distintos em `contratos` | 617 |
| `reme_itens` / `produtos_prioritarios` | 1.420 / 1.483 |
| `pncp_vigilancia` / `pncp_pca` | 5 / 2 linhas (PCA morto na prática) |
| Arquivos em `tests/` que cobrem PNCP | **0 de 15** |

### 3. Restrições (violar qualquer uma invalida o trabalho)

- **R1 — Nada sobre a API entra no código sem validação ao vivo.** O diagnóstico
  foi feito sem acesso de rede. Toda hipótese sobre parâmetro, campo ou limite
  precisa de uma chamada real antes de virar código, e o resultado vai como
  comentário **com a data da validação**, no mesmo estilo do cabeçalho do
  `pncp_api.py` ("verificado em AAAA-MM-DD"). Se a validação contrariar este
  prompt, **a API ganha** — registre a divergência no PR e siga o que a API faz.
- **R2 — `MatchMode.AMPLO` continua sendo o padrão.** Existe medição: 99% dos
  achados reais não citam o princípio ativo no título nem no objeto, porque a
  `/api/search/` indexa os itens. Estreitar o casamento para o texto descartaria
  a maior parte das oportunidades. Não "conserte" isso.
- **R3 — `tipos_documento` repetido na querystring não faz OR** (a API honra só a
  última ocorrência). Continua sendo uma requisição por tipo.
- **R4 — A `/api/search/` não tem filtro de data no servidor.** A parada
  antecipada por `ordenacao=-data` é o que torna a busca viável. Não remova.
- **R5 — Contratos das APIs oficiais**, quando usadas:
  - `/consulta/v1/contratacoes/publicacao`: parâmetros em camelCase
    (`dataInicial`, `dataFinal`, `pagina`, `tamanhoPagina`), datas **sem
    separador** (`20260813`), `codigoModalidadeContratacao` **obrigatório**
    (sem ele = HTTP 400), e a resposta vem no campo **`data`** — não em
    `contratacoesPublicacao`, que é o que a doc antiga diz e que já causou meses
    de "0 resultados" em silêncio noutro projeto.
  - `dadosabertos.compras.gov.br`: tabela de modalidade **diferente** do PNCP —
    lá **5 = Pregão Eletrônico e 6 = Dispensa** (no PNCP 6 = Pregão) — e data em
    `YYYY-MM-DD` **com hífen**.
- **R6 — Migração de schema segue a convenção existente:** `database.py::init_db`,
  com `CREATE TABLE IF NOT EXISTS` e a lista de `(coluna, "ALTER TABLE ...")`
  idempotentes. Nunca `DROP`, nunca migração destrutiva, nunca script manual
  fora do `init_db`.
- **R7 — Escopo de usuário nunca é ampliado.** Todo caminho novo que devolve dado
  respeita `ufs_permitidas` / `escopo_usuario` como o código já faz. Consultor
  não vê fora do escopo dele nem passando parâmetro.
- **R8 — Cancelamento cooperativo se mantém:** conferido *entre* alvos, nunca no
  meio de uma requisição, e o que já foi baixado é sempre gravado.
- **R9 — Toda fonte nova nasce atrás de kill-switch** (flag em `app_meta` ou
  config), desligável sem deploy, e falha de fonte não derruba a rodada.
- **R10 — Uma onda por PR.** Pare e peça revisão ao fim de cada onda.

### 4. Tarefas

#### ONDA 1 — cobertura e alarme (custo de API zero; faça primeiro)

**T1.1 — Cursor rotativo em `listar_alvos`** *(diagnóstico §2.1)*
- **Problema:** `ORDER BY SUM(vl_total) DESC` + `.head(limite)` faz a rodada
  diária varrer sempre os mesmos 300 alvos; 3.579 pares nunca serão consultados.
- **Entrega:** ordenar prioritariamente pela varredura mais antiga (alvo nunca
  varrido primeiro), desempatando por `vl_total DESC`. A data vem do que já
  existe em `pncp_cruzamentos` (`data_varredura`, incluindo as linhas com status
  `SEM_REGISTRO`, que também são registro de varredura). Mantenha o
  comportamento atual disponível por parâmetro (`ordem="valor"` vs
  `ordem="rodizio"`), com `rodizio` como padrão **apenas** na varredura
  automática — a busca manual da tela continua priorizando valor.
- **Arquivos:** `services/pncp_service.py::listar_alvos`,
  `web/backend/app/routers/pncp.py::iniciar_varredura_automatica`.
- **Aceite:** teste que, com um `dados.db` de fixture, roda `listar_alvos` três
  vezes simulando três dias de varredura e prova que a união dos alvos
  retornados é estritamente crescente (nenhum alvo repetido enquanto houver alvo
  não varrido). Documente no docstring quantos dias levam para cobrir 4.793
  alvos no limite vigente.

**T1.2 — Canário de contrato por rodada** *(diagnóstico §2.7)*
- **Problema:** todo o cliente lê `payload.get("items")` de um endpoint não
  documentado. Se o campo mudar de nome, a varredura devolve zero para sempre,
  sem erro e sem log.
- **Entrega:** função `verificar_saude_busca()` que executa uma consulta ampla e
  estável (ex.: `q=medicamento`, `tipos_documento=edital`, últimos 7 dias) e
  **exige** `total > 0` e a presença dos campos `items`, `total`,
  `numero_controle_pncp`, `data_publicacao_pncp`, `orgao_cnpj`. Roda no início de
  cada varredura. Falhou: `logger.error` explícito com o payload truncado,
  gravação do estado em `app_meta` e sinalização na tela — **nunca** rodada
  silenciosa devolvendo zero.
- **Arquivos:** `COMPRAS/monitor_pncp/pncp_api.py` (a checagem),
  `services/pncp_service.py` + `services/prospeccao_service.py` (a chamada),
  `web/backend/app/routers/pncp.py` (exposição do estado).
- **Aceite:** teste com resposta mockada em que `items` foi renomeado para
  `data` — o canário tem que falhar de forma ruidosa, e a varredura tem que
  reportar erro estrutural em vez de "0 achados".

**T1.3 — Testes de contrato com payload gravado** *(diagnóstico §2.7)*
- **Entrega:** `tests/test_pncp_api.py` com payloads reais salvos em
  `tests/fixtures/pncp/` (um de `/api/search/` por tipo de documento, um de
  `/itens`, um de `/itens/{n}/resultados`, um de `/contratos/{ano}/{seq}`).
  Cobrir: parsing (`parse_item`), deduplicação (`build_item_id`), parada
  antecipada por data em `_run_query`, distinção Empenho × Contrato
  (`categoria_do_item`) e o pós-filtro estrito de `OrgIdentifier.matches`.
- **Aceite:** `pytest tests/test_pncp_api.py` verde, **sem rede**. Nenhum teste
  novo pode fazer chamada HTTP real.

**T1.4 — Ganhos de paginação já provados** *(diagnóstico §2.4)*
- **Entrega:** (a) `SEARCH_PAGE_SIZE` de 500 → 1000 **após validar ao vivo**
  (R1); (b) `prospeccao_service.buscar_em_aberto` com `tam_pagina=500` — hoje
  `50 × 4 páginas` trunca em 200 resultados por molécula **em silêncio**; (c)
  quando o teto de páginas for atingido, logar e devolver a flag de truncamento
  para a tela, em vez de fingir que acabou.
- **Aceite:** teste provando que o truncamento é reportado; comentário com a data
  da validação do `tam_pagina`.

**T1.5 — Status próprio para achado sem itens legíveis** *(diagnóstico §2.9)*
- **Problema:** 81 de 571 linhas da última rodada foram gravadas sem
  `numero_controle` — vêm do caminho "sem itens legíveis" de `_detalhar_itens` e
  não linkam, não deduplicam e não casam com outras fontes.
- **Entrega:** novo status `SEM_ITENS` (constante ao lado de `STATUS_SEM_REGISTRO`,
  com peso próprio em `PESO_STATUS`), aplicado a essas linhas, e filtro na tela
  para separá-las de achado real.
- **Aceite:** consulta de verificação mostrando 0 linhas com
  `numero_controle = ''` e status diferente de `SEM_ITENS` / `SEM_REGISTRO` após
  uma varredura.

> **PARE.** Abra o PR da Onda 1 e peça revisão antes de seguir.

#### ONDA 2 — escala (é onde está o ganho grande)

**T2.1 — Cache persistente de itens** *(diagnóstico §2.3)*
- **Problema:** não existe cache de itens (`TABELAS_CACHE` tem cruzamentos,
  oportunidades, prospecção, pca e uasg — não itens). Um edital que interessa a
  7 moléculas do mesmo órgão tem a lista de produtos baixada 7 vezes.
- **Entrega:** tabela `pncp_itens_cache` com chave `numero_controle`, guardando a
  lista de itens, a data da coleta e o estado do documento. **TTL por estado:**
  edital com proposta em aberto revalida em horas; ata, contrato e edital
  encerrado são imutáveis e nunca revalidam. `listar_itens` passa a consultar o
  cache antes da rede. Registre a tabela em `TABELAS_CACHE` e em
  `contar_dados`/`limpar_dados` para que a tela de manutenção a enxergue.
- **Referência de implementação:** `oportunidades_service.confirmar_moleculas_nos_itens`
  já faz o agrupamento por edital do jeito certo (1.838 requisições para 12.326
  pares). Generalize esse comportamento, não duplique.
- **Aceite:** teste que roda duas varreduras seguidas sobre o mesmo conjunto e
  prova que a segunda faz **zero** requisição de itens para documentos
  encerrados; métrica de requisições economizadas no log da rodada.

**T2.2 — Inverter o eixo da varredura de cruzamentos: por órgão, não por par** *(diagnóstico §2.2)*
- **Problema:** 4.793 pares × 3 tipos ≈ 14.400 buscas para cobrir a carteira; os
  mesmos pares vivem em apenas **684 órgãos**.
- **Entrega:** modo de varredura em que a consulta é feita **por órgão** — `q`
  contendo só o identificador (o código já suporta: `keywords` vazio vira `[""]`
  em `PNCPClient.search`) — e o casamento com as moléculas da carteira daquele
  órgão acontece **localmente**, sobre os itens vindos do cache do T2.1. O
  pós-filtro estrito de `OrgIdentifier.matches` continua obrigatório (a busca é
  fuzzy).
- **Cuidado:** valide o volume de retorno por órgão grande em janela de 365 dias
  e se o teto de offset (~10.000 registros) é atingido. Se for, fatie a janela em
  trimestres em vez de perder resultado — e documente o achado.
- **Aceite:** relatório comparativo numa amostra de 50 órgãos: nº de requisições
  e nº de achados no modo atual vs no modo por órgão. O modo novo tem que achar
  **≥** o que o atual acha. Mantenha o modo antigo acessível por flag durante um
  ciclo, para comparação em produção.

**T2.3 — Ingestão incremental diária pela API oficial** *(diagnóstico §2.8)*
- **Problema:** a `/api/search/` não filtra data no servidor, então janela
  histórica baixa e descarta. A `/consulta/v1/contratacoes/publicacao` filtra de
  verdade. Ela foi removida deste projeto (nota 4 do cabeçalho do `pncp_api.py`)
  porque a implementação antiga lia **só a página 1 de ~1.985** — o defeito era a
  paginação, não o endpoint.
- **Entrega:** rotina diária que baixa a janela do dia por essa API, **com
  paginação completa**, e alimenta um índice local; a `/api/search/` fica para
  busca por palavra-chave sob demanda. Respeite R5 integralmente — em especial a
  resposta vir no campo `data`.
- **Aceite:** teste de paginação provando que a rotina percorre todas as páginas
  (mock com 3 páginas) e um teste de contrato que falha se a resposta vier num
  campo diferente de `data`.

> **PARE.** Abra o PR da Onda 2 e peça revisão antes de seguir.

#### ONDA 3 — recall e segunda fonte

**T3.1 — Segunda fonte: Compras.gov.br** *(diagnóstico §2.6)*
- **Entrega:** gateway novo para `dadosabertos.compras.gov.br`, em módulo
  separado (não misture com `pncp_api.py`), cobrindo:
  - `/modulo-contratacoes/1_consultarContratacoes_PNCP_14133` — **failover** do
    PNCP (infraestrutura independente) e cobertura real de Dispensa Eletrônica,
    usando `modoDisputaNomePncp` para separar disputa real de extrato de contrato
    já assinado;
  - `/modulo-arp/2_consultarARPItem` — itens de Ata de Registro de Preços, que já
    trazem `numeroControlePncpCompra` (a chave que casa com as outras fontes) e o
    **CATMAT** do item. Limitação conhecida a documentar no código: filtra só por
    início de vigência da ata e o item **não** traz CNPJ do órgão, então esses
    achados não conseguem alerta regional nem classificação de compliance até
    alguém vincular o órgão manualmente;
  - `/modulo-pgc/1_consultarPgcDetalhe` — Plano de Contratações Anual,
    consultável por **janela de data**, sem precisar enumerar CNPJ.
- **Por que o PGC importa:** `pca_service` hoje só consulta os órgãos de
  `pncp_vigilancia`, que tem 5 linhas — e `pncp_pca` tem 2. O único dado com
  antecedência do sistema está desligado na prática porque exige cadastro CNPJ a
  CNPJ. O PGC resolve isso.
- **Atenção:** R5 (modalidade 5 vs 6, data com hífen) e R9 (kill-switch).
- **Aceite:** teste de contrato por módulo com payload gravado; teste do failover
  (PNCP fora do ar → a rodada continua pela segunda fonte e diz de onde veio cada
  achado); documentação da divergência de códigos de modalidade num comentário
  visível no gateway.

**T3.2 — Sinônimos e CATMAT** *(diagnóstico §2.5)*
- **Problema:** o casamento é `all(token in descricao)` — substring, todos os
  tokens. "ÁCIDO ZOLEDRÔNICO" não casa com "ZOLEDRONATO"; combinação não casa com
  nome comercial. Não existe tabela de sinônimos (`grep sinonim` = 0) nem leitura
  de CATMAT (`grep -i catmat` = 0) em lugar nenhum do projeto.
- **Entrega:** (a) tabela `moleculas_sinonimos` (DCB, sal, nome comercial, erros
  de grafia recorrentes), semeada a partir de `reme_itens` e
  `produtos_prioritarios`, com tela mínima de manutenção; (b) casamento por
  **CATMAT quando o código existir**, com o texto como fallback — valide antes se
  o payload de `/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens` traz o
  código de catálogo (R1); (c) casamento com fronteira de palavra em vez de
  substring pura, para token curto não casar dentro de outra palavra.
- **Preserve** a semântica de separadores que já existe em `grupos_de_termos`:
  vírgula e quebra de linha separam moléculas **diferentes** (OU); `;` e `+`
  juntam ativos da **mesma** combinação (E).
- **Aceite:** conjunto de 30 casos reais (molécula da carteira × descrição de item
  que o sistema hoje perde) virando teste. Meça o recall antes e depois e reporte
  no PR.

### 5. Anti-padrões (não faça)

- ❌ Reescrever `pncp_api.py` do zero. Ele carrega 9 comportamentos validados ao
  vivo que você não vai redescobrir sem custo.
- ❌ Apagar comentário datado de validação. Se um comportamento mudou, **acrescente**
  a nova validação com a nova data, mantendo o histórico.
- ❌ Trocar o padrão para `MatchMode.TEXTO`/`ITENS` "porque é mais preciso" (R2).
- ❌ Substituir a `/api/search/` pela `/consulta/v1`. Elas resolvem problemas
  diferentes: uma é busca por palavra-chave indexando itens, a outra é ingestão
  por janela de data. O T2.3 soma, não troca.
- ❌ Emitir as três ondas num único PR.
- ❌ Adicionar dependência nova sem justificar por que `requests` + `pandas`
  (já no projeto) não resolvem.
- ❌ Fazer teste que bate na API real. Todo teste roda sem rede.
- ❌ Aumentar `max_workers` para "ficar mais rápido" sem medir 429/500 — a fonte
  é pública e de terceiros.

### 6. O que entregar em cada PR

1. Título no formato `PNCP — Onda N: <resumo>`.
2. Descrição com: o que mudou, **qual número da seção 2 isso move e para quanto**,
   e o que foi validado ao vivo (com data).
3. Testes novos passando, sem rede.
4. `docs/PNCP_MELHORIAS_BUSCA.md` atualizado marcando as tarefas concluídas e
   registrando qualquer divergência encontrada entre o diagnóstico e a API real.
5. Se alguma hipótese deste prompt for contrariada pela API: **não force** —
   reporte no PR, ajuste o plano e siga o comportamento real.

### 7. Comece por aqui

Leia os arquivos da seção 0, depois **apresente seu plano para a Onda 1** (arquivos
que vai tocar, testes que vai criar, e qual validação ao vivo precisa fazer antes)
e **aguarde aprovação** antes de escrever código.
