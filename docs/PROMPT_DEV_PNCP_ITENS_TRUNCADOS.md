# Prompt para o agente de desenvolvimento — Onda 2.5: teto de 100 itens

> **Como usar:** cole o bloco inteiro da seção "PROMPT" abaixo na primeira
> mensagem do agente (Claude Code, Cursor etc.), com o repositório RESERVA_WEB
> aberto. O diagnóstico está em `docs/PNCP_MELHORIAS_BUSCA.md` §2.10 e a
> evidência é reproduzível por `scripts/medicoes/medir_itens_truncados.py`.
>
> Mesmas regras de construção do `PROMPT_DEV_PNCP_BUSCA.md`: papel antes de
> tarefa, fato medido separado de opinião, restrição antes de tarefa, uma tarefa
> = problema + evidência + entrega + critério de aceite, anti-padrões nomeados,
> e nada sobre a API entra no código sem validação ao vivo datada.

---

## PROMPT

Você é um engenheiro sênior no repositório **RESERVA_WEB** (Python + FastAPI,
React, SQLite em `dados.db`). Sua missão nesta onda é **uma só**: consertar uma
perda silenciosa de dados no download de itens do PNCP, e impedir que a mesma
classe de defeito volte.

Esta é uma onda pequena e cirúrgica. Não é hora de melhorar outras coisas.

### 0. Leia antes de começar (obrigatório)

1. `docs/PNCP_MELHORIAS_BUSCA.md` — **§2.10** (o defeito), **§2.3** (o cache que
   o congelou), **§2.7** (o canário que não pega este caso) e o **PRINCÍPIO** no
   topo.
2. O cabeçalho de `COMPRAS/monitor_pncp/pncp_api.py` (linhas 1–62): 9 notas de
   comportamento verificado ao vivo, com data. É especificação, não comentário.
3. `COMPRAS/monitor_pncp/pncp_api.py::listar_itens`, `::_listar_itens_http`,
   `::listar_atas`.
4. `services/pncp_service.py::_provedor_itens`, `::_ler_cache_itens`,
   `::_gravar_cache_itens`, `::chave_cache_itens`, `::proposta_aberta`.
5. `scripts/medicoes/medir_itens_truncados.py` — rode-o antes de mexer em qualquer coisa
   e cole a saída no PR como estado inicial.

### 1. Objetivo

Em ordem:

1. **Parar a perda** — nenhuma lista de itens ou atas pode voltar truncada sem
   que o sistema saiba.
2. **Desfazer o estrago** — o cache guardou listas truncadas como imutáveis;
   elas nunca revalidam sozinhas.
3. **Impedir a reincidência** — a mesma classe de bug já apareceu duas vezes
   (T1.4 na `buscar_em_aberto`, agora nos itens). Da terceira não pode passar em
   silêncio.

O que **não** é objetivo: mexer no eixo da busca, no casamento por texto, na
§2.5, ou começar a Onda 3. Nada disso entra neste PR.

### 2. Verdade de base (medido em 01/09/2026 sobre `pncp_itens_cache` — não re-derive, confie)

| Fato | Valor |
|---|---|
| Contratações no cache de itens | 1.413 |
| Listas com **mais** de 100 itens | **0** |
| Listas com **exatamente** 100 itens | **403 (28,5%)** |
| Órgãos distintos afetados | 331 |
| Itens no corpus | 63.288 |
| Itens vindos de lista truncada | **40.300 (63,7% do corpus)** |
| Truncadas com `encerramento_proposta` vazio (⇒ imutáveis pelo TTL) | **403 (todas)** |
| Parâmetro pedido hoje em `_listar_itens_http` e `listar_atas` | `pagina=1, tamanhoPagina=100`, **sem laço de paginação** |

Leitura: distribuição natural de tamanho de lista não tem teto exato. Zero
acima de 100 e 403 exatamente em 100 significa que **100 é o limite do
parâmetro, não o tamanho do dado**.

### 3. Restrições (violar qualquer uma invalida o trabalho)

- **R1 — Nada sobre a API entra no código sem validação ao vivo, com data.**
  Vale especialmente para as três perguntas da seção 4. Se a API contrariar
  este prompt, **a API ganha**: registre a divergência no PR e siga o
  comportamento real.
- **R2 — Não reescreva `pncp_api.py`.** Ele carrega 9 comportamentos validados
  ao vivo que você não vai redescobrir de graça. Altere só o necessário.
- **R3 — O gancho `itens_provider` continua sendo o único ponto de mudança.**
  Ele cobre os quatro caminhos que baixam itens (`enrich_with_itens`,
  `confirmar_moleculas_nos_itens`, `_detalhar_itens`, `buscar_item_origem`). Não
  crie um segundo caminho de download.
- **R4 — O `PNCPClient` continua sem banco.** Ele só chama o callable. Toda
  decisão de cache vive em `services/pncp_service.py`.
- **R5 — Migração de schema pela convenção existente:** `database.py::init_db`,
  `CREATE TABLE IF NOT EXISTS` e `ALTER TABLE` idempotentes. Nunca `DROP`, nunca
  migração destrutiva, nunca script manual fora do `init_db`.
- **R6 — Invalidação de cache é por marcação, nunca por `DELETE`.** O mesmo
  princípio que a lista de exclusão do vocabulário adotou: dado sai de uso por
  regra, não some do banco. Você precisa poder auditar o que foi invalidado.
- **R7 — Custo de API sob controle.** Recoletar 403 contratações com paginação
  vai multiplicar requisições. Faça a recoleta em lotes, com limite
  configurável, atrás de flag, e reaproveitando o `Retry`/backoff que já existe
  na sessão. Não aumente `max_workers` sem medir 429/500.
- **R8 — Cancelamento cooperativo se mantém:** conferido entre alvos, nunca no
  meio de uma requisição; o que já foi baixado é sempre gravado.
- **R9 — Um PR só, e ele fecha nesta onda.** Não emende a Onda 3.

### 4. Validação ao vivo obrigatória — faça ANTES de escrever código

Três perguntas, um script descartável em `scripts/`, resultado colado no PR e
resumido em comentário datado no código:

1. `/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens` aceita `pagina=2`?
   Use uma das chaves truncadas conhecidas, ex.: `05461142000170` / `2026` / `52`.
   Se a página 2 vier com itens, **a paginação existe e nós não usamos**.
2. `tamanhoPagina` aceita mais de 100 nesse endpoint (tente 200, 500, 1000)?
   Se aceitar, isso reduz o número de páginas — mas **não substitui o laço**:
   qualquer teto novo vira o próximo bug silencioso.
3. A resposta traz total de registros/páginas (`totalRegistros`, `totalPaginas`
   ou equivalente), ou só a lista? Isso decide se a condição de parada é por
   total ou por "página menor que o tamanho pedido".

Repita as três para `/atas`, que tem o mesmo defeito.

**Cenários e o que fazer em cada um:**
- Pagina e/ou aceita página maior → implemente o laço (T2.5.1) normalmente.
- **Não pagina e trava em 100** → o endpoint do PNCP não entrega listas grandes;
  registre isso como nota datada no cabeçalho do `pncp_api.py`, implemente a
  detecção e a flag mesmo assim (T2.5.1b), e escreva no PR que a fonte
  alternativa para itens completos passa a ser a §2.11
  (`2_consultarItensContratacoes_PNCP_14133` do Compras.gov.br) — **sem
  implementá-la nesta onda**.

### 5. Tarefas

**T2.5.1 — Paginação real de itens e atas** *(diagnóstico §2.10)*
- **Problema:** `_listar_itens_http` e `listar_atas` pedem
  `{"pagina": 1, "tamanhoPagina": 100}` e devolvem a página 1 como se fosse a
  lista inteira. 28,5% do cache está truncado.
- **Entrega:** laço de paginação nos dois métodos, com:
  - condição de parada conforme o resultado da seção 4 (por total, ou por página
    menor que o tamanho pedido);
  - **teto de páginas configurável** (não faça laço infinito contra fonte de
    terceiro) e, ao bater no teto, `logger.warning` + flag de truncamento
    propagada — nunca parada silenciosa;
  - a **guarda de método**, que é o entregável mais importante desta onda:
    uma função pequena e reutilizável (ex.: `coletar_paginado(...)`) por onde
    toda coleção paginada passa, e que **jamais trata como completa uma lista
    cujo tamanho é exatamente igual ao `tamanhoPagina` pedido**.
- **Arquivos:** `COMPRAS/monitor_pncp/pncp_api.py`.
- **Aceite:** teste, sem rede, com respostas mockadas em três formas —
  (a) 250 itens em 3 páginas → devolve 250; (b) exatamente 100 itens em 1 página
  e página 2 vazia → devolve 100 **sem** marcar truncamento; (c) teto de páginas
  atingido → devolve o que tem **e** marca truncamento. Comentário com a data da
  validação ao vivo.

**T2.5.1b — Se a API não paginar** *(só neste cenário)*
- **Entrega:** detecção do teto (`len(lista) == tamanhoPagina` pedido), flag de
  truncamento gravada junto ao registro e visível na tela, nota datada no
  cabeçalho do `pncp_api.py`. O sistema pode não conseguir o dado completo, mas
  **não pode achar que conseguiu**.
- **Aceite:** consulta mostrando que toda contratação no teto está marcada.

**T2.5.2 — Invalidar e recoletar as 403 chaves truncadas** *(§2.10 + §2.3)*
- **Problema:** as truncadas têm `encerramento_proposta` vazio, então
  `_provedor_itens` as considera imutáveis e **nunca revalida**. Corrigir o
  cliente não conserta o passado.
- **Entrega:** (a) coluna nova em `pncp_itens_cache` marcando a linha como
  suspeita de truncagem (R5, R6 — marcação, não `DELETE`); (b) rotina de
  recoleta em lote, com limite configurável e atrás de flag (R7), que refaz o
  download com paginação e regrava; (c) o provider passa a **ignorar a
  imutabilidade** de linha marcada, até ela ser recoletada com sucesso.
- **Arquivos:** `database.py::init_db`, `services/pncp_service.py`
  (`_ler_cache_itens`, `_gravar_cache_itens`, `_provedor_itens`), rota/comando
  para disparar a recoleta.
- **Aceite:** rode `scripts/medicoes/medir_itens_truncados.py` antes e depois, numa
  **cópia** do banco (`scripts/copiar_banco.py`), e cole as duas saídas no PR. O
  esperado depois: listas acima de 100 passam a existir, e o veredito do script
  deixa de ser "TRUNCAGEM CONFIRMADA". Se a API não paginar (T2.5.1b), o aceite
  vira: 403 linhas marcadas, 0 linhas no teto sem marcação.

**T2.5.3 — Canário de completude** *(§2.7 estendido)*
- **Problema:** `verificar_saude_busca` prova que a BUSCA devolve resultado. Não
  prova que a LISTA DE ITENS está completa. São dois contratos; só um está
  vigiado — e o não vigiado é o que quebrou.
- **Entrega:** verificação por rodada: se mais de **5%** das listas de itens
  coletadas vierem com tamanho exatamente igual ao `tamanhoPagina` pedido,
  `logger.error` explícito, estado gravado em `app_meta` (ao lado de
  `canario_estado`) e badge na tela — no mesmo padrão da Onda 1. Falha
  transitória **não** fica cacheada (mesma lição do bug B5).
- **Aceite:** teste com rodada mockada em que 30% das listas vêm no teto → o
  canário tem que falhar ruidosamente; e outra em que 1% vem no teto (legítimo)
  → não pode falhar.

**T2.5.4 — Re-medir o recall da §2.5 sobre o corpus corrigido**
- **Problema:** as 55.048 descrições que embasaram a §2.5 vieram deste cache.
  63,7% do corpus veio de contratações truncadas, então NOVA (4.451) e
  RELACIONADA (339) estão subestimadas por um fator desconhecido.
- **Entrega:** depois da T2.5.2, re-rodar `scripts/medicoes/medir_recall_25.py` e
  `scripts/medicoes/medir_ganho_25.py` e **atualizar os números da §2.5** no
  `docs/PNCP_MELHORIAS_BUSCA.md`, mantendo os antigos visíveis como "medição
  sobre corpus truncado (31/08)" — não apague histórico de medição.
- **Aceite:** §2.5 com as duas medições lado a lado e uma frase dizendo se o
  desenho adotado (SAL/ÉSTER + D2 + faixa RELACIONADA) continua sustentado pela
  evidência nova. Se não continuar, **diga isso** em vez de forçar.

> **PARE.** Abra o PR da Onda 2.5 e peça revisão. A Onda 3 (catálogo CATMAT,
> segundo eixo por código, vencedor em lote, PCA por catálogo) tem prompt
> próprio e não entra aqui.

### 6. Anti-padrões (não faça)

- ❌ Subir `tamanhoPagina` de 100 para 500 e considerar resolvido. Isso troca o
  teto de lugar e recria o mesmo bug silencioso mais adiante. **O laço e a
  guarda são obrigatórios mesmo que o parâmetro maior funcione.**
- ❌ `DELETE FROM pncp_itens_cache` para "limpar" as truncadas (R6).
- ❌ Recoletar as 403 numa rajada só, sem limite nem flag (R7).
- ❌ Mudar o TTL do cache para "revalidar sempre" como solução. Isso joga fora o
  ganho medido da T2.1 (rede de imutáveis = 0 na 2ª rodada) para resolver um
  problema que é de paginação, não de TTL.
- ❌ Aproveitar o PR para começar a §2.11 ou a §2.5.
- ❌ Apagar comentário datado de validação. Se o comportamento mudou,
  **acrescente** a nova validação com a nova data.
- ❌ Teste que bate na API real. Todo teste roda sem rede.
- ❌ Fechar a T2.5.4 dizendo "os números não mudaram muito" sem colar a medição.

### 7. O que entregar no PR

1. Título: `PNCP — Onda 2.5: paginação de itens (teto de 100) e recoleta`.
2. Descrição com: o resultado das três validações ao vivo (com data), a saída do
   `medir_itens_truncados.py` **antes e depois**, e qual número da §2.10 isso
   move e para quanto.
3. Testes novos passando, sem rede.
4. `docs/PNCP_MELHORIAS_BUSCA.md` atualizado: §2.10 marcada, §2.5 com as duas
   medições, e qualquer divergência entre este prompt e a API real registrada.
5. Se alguma hipótese aqui for contrariada pela API: **não force** — reporte,
   ajuste o plano e siga o comportamento real.

### 8. Comece por aqui

Rode `scripts/medicoes/medir_itens_truncados.py` sobre uma cópia do banco, faça as três
validações ao vivo da seção 4, e então **apresente seu plano** (arquivos que vai
tocar, testes que vai criar, e qual dos dois cenários da seção 4 se
confirmou). **Aguarde aprovação antes de escrever código de produção.**
