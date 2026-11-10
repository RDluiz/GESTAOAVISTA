# Prompt para o agente de desenvolvimento — Onda 3 (parte 1): catálogo CATMAT e mapeamento para PDM

> **Escopo desta parte:** T3.1 e T3.2 do plano (§3 do `PNCP_MELHORIAS_BUSCA.md`).
> As demais tarefas da Onda 3 — T3.3 (segundo eixo por código), T3.4 (vencedor
> em lote), T3.5 (PCA por catálogo) e T3.6 (monitor de concorrente) — têm
> prompt próprio e **não entram aqui**.
>
> Mesmas regras de construção dos prompts anteriores: papel antes de tarefa,
> fato medido separado de opinião, restrição antes de tarefa, uma tarefa =
> problema + evidência + entrega + critério de aceite, anti-padrões nomeados, e
> nada sobre a API entra no código sem validação ao vivo datada.

---

## PROMPT

Você é um engenheiro sênior no repositório **RESERVA_WEB** (Python + FastAPI,
React, SQLite em `dados.db`). Sua missão nesta onda é trazer o **catálogo
CATMAT de medicamentos** para dentro do projeto e **medir** se ele serve como
fonte de sinônimos de princípio ativo.

Repare no verbo: **medir**. Esta onda pode terminar com um achado negativo e
nenhuma tabela nova — e isso seria um bom resultado, não um fracasso. Já
aconteceu três vezes neste projeto (§2.2, §2.8 e a faixa COMPONENTE da §2.5).

### 0. Leia antes de começar (obrigatório)

1. `docs/PNCP_MELHORIAS_BUSCA.md` — o **PRINCÍPIO** no topo (inclusive o
   parágrafo "o que este PRINCÍPIO NÃO proíbe"), a **§2.5** (recall, desenho
   adotado, o que foi rejeitado e por quê) e a **§2.11** (o que a Swagger do
   Compras.gov.br oferece e a ressalva de completude do CATMAT).
2. `docs/historico/ONDA2_5_RESUMO.md` — o estado em que o corpus de itens ficou e o
   padrão de medição antes/depois que você vai repetir aqui.
3. `services/pncp_service.py` — `grupos_de_termos`, `bate_algum_grupo`,
   `moleculas_de`, `VOCABULARIO_EXCLUIDOS`; e os scripts
   `scripts/medicoes/medir_recall_25.py`, `scripts/medicoes/medir_ganho_25.py`,
   `scripts/medicoes/medir_removidos_q2b.py` (o critério de normalização de
   SAL/ÉSTER/pontuação que a §2.5 adotou vive neles — **reutilize, não
   reescreva**).

### 1. Objetivo

1. **Ter o catálogo localmente** — CATMAT classe 6505, itens e PDMs, numa
   tabela própria, atualizável.
2. **Medir se o PDM serve de sinônimo** — qual fração do nosso vocabulário
   curado casa com um PDM, e quanto de achado novo isso projetaria.
3. **Decidir com número, não com expectativa** — adotar só o que passar nos
   portões da seção 5.

O que **não** é objetivo: mudar o eixo da busca, consumir o Compras.gov.br como
fonte de contratações, tocar no matcher de produção, ou construir a tabela de
sinônimos antes dos portões passarem.

### 2. Verdade de base (não re-derive; confirme só o que a seção 4 mandar)

| Fato | Valor | Fonte |
|---|---|---|
| Base da API | `https://dadosabertos.compras.gov.br` | §2.11 |
| Spec | `/v3/api-docs` (OpenAPI) | §2.11 |
| Itens do catálogo | `/modulo-material/4_consultarItemMaterial` — `pagina`, `tamanhoPagina`, `codigoItem`, `codigoGrupo`, `codigoClasse`, `codigoPdm`, `descricaoItem`, `statusItem`, `bps`, `codigo_ncm` (todos opcionais) | §2.11 |
| PDMs | `/modulo-material/3_consultarPdmMaterial` — `pagina`, `tamanhoPagina`, `statusPdm`, `codigoPdm`, `codigoGrupo`, `codigoClasse`, `bps` | §2.11 |
| Medicamento no CATMAT | **grupo 65, classe 6505** ("Drogas e medicamentos") | literatura oficial |
| Volume esperado na 6505 | ~**5.788 itens**, ~**1.430 PDMs** | literatura oficial |
| `tamanhoPagina` máximo | 500 (documentado) | manual da API |
| Incompletude conhecida do CATMAT | 61% têm forma farmacêutica; 5% têm características opcionais; 29% das combinações sem composição | literatura |
| `catalogoCodigoItem` nos itens do PNCP | preenchido em **0,4%** | §2.5, medido 31/08 |
| Vocabulário curado | **1.323 entradas** (624 contratos + 628 REME + 647 prioritários, com sobreposição) | §2.5 |
| Esquemas | `reme_itens` usa `dcb_base`/`dcb` (NÃO existe `descricao`); `produtos_prioritarios` usa `principio_ativo`/`molecula`/`nome` | §2.5 |
| Corpus de itens hoje | 147.968 por item (117.964 pós-exclusão D2) | Onda 2.5 |

### 3. Restrições (violar qualquer uma invalida o trabalho)

- **R1 — Nada sobre a API entra no código sem validação ao vivo, com data.**
  A seção 4 lista o que validar. Se a API contrariar este prompt, **a API
  ganha**: registre a divergência e siga o comportamento real. A máquina tem
  rede (provado em 01/09/2026); use-a.
- **R2 — O CATMAT NÃO substitui o casamento por texto.** Ele é ganho de
  precisão e um segundo caminho de descoberta. Com 0,4% de preenchimento do
  código no lado do PNCP e a incompletude do próprio catálogo (61%/5%/29%),
  qualquer desenho que troque texto por código repete a §2.2 com outra roupa.
- **R3 — O PRINCÍPIO continua valendo.** Esta onda não muda o eixo da busca. O
  catálogo é dado de apoio; a `/api/search/` segue sendo a fonte de
  contratações.
- **R4 — Reutilize a normalização da §2.5.** SAL/ÉSTER/contraíon nos dois
  lados, insensível à ordem, sal nunca decide; pontuação/hífen. Se você
  escrever uma normalização nova, os números não são comparáveis com as
  medições anteriores e a medição perde o valor. Extraia para função
  compartilhada se hoje estiver duplicada nos scripts.
- **R5 — Migração pela convenção:** `database.py::init_db`, `CREATE TABLE IF
  NOT EXISTS` e `ALTER TABLE` idempotentes. Nunca `DROP`, nunca destrutiva.
- **R6 — Fonte nova nasce atrás de kill-switch** (flag em `app_meta` ou
  config), desligável sem deploy; falha da fonte não derruba nada.
- **R7 — Custo sob controle.** ~5.788 itens com `tamanhoPagina=500` são ~12
  requisições. Se sua implementação passar de ~50 requisições para carregar a
  classe 6505, o desenho está errado — pare e reveja.
- **R8 — A guarda de paginação da Onda 2.5 vale aqui.** Use `coletar_paginado`
  (ou o mesmo princípio): coleção com tamanho igual ao `tamanhoPagina` pedido
  nunca é tratada como completa. **Este é o segundo lugar onde esse bug pode
  nascer — não deixe.**
- **R9 — `git add` arquivo por arquivo.** Nunca `git add -A`.
- **R10 — Uma onda por merge.** Pare no fim e peça revisão.
- **R11 — Toda migração que cria ou corrige DADO precisa de DOIS caminhos.**
  O do **fluxo novo** (o que a carga grava daqui pra frente) e o do **acervo
  existente** (o que já está no banco). Isto não é teoria: a T2.5.2 da Onda 2.5
  entregou só o primeiro — marcava as linhas que o provider baixasse dali pra
  frente e deixava as 403 já existentes com `suspeita_truncagem = 0`, de modo
  que a recoleta encontraria **zero** linhas. O defeito só apareceu quando
  encostou em produção, porque na cópia o backfill tinha sido feito **à mão,
  fora do código**. **Testar só em cópia ou em banco limpo esconde exatamente
  esse caso.** Todo critério de aceite desta onda responde à pergunta: *e o que
  já estava no banco?*

### 4. Validação ao vivo obrigatória — ANTES de escrever código de produção

> **PARTE JÁ VALIDADA AO VIVO EM 02/09/2026** (contra a API real; use como
> especificação e NÃO refaça — mas confirme qualquer uma que contrarie o que
> você observar, e nesse caso a API ganha):
>
> | Achado | Valor |
> |---|---|
> | `codigoClasse=6505` em `3_consultarPdmMaterial` | **funciona** |
> | `codigoClasse=6505` em `4_consultarItemMaterial` | **funciona** |
> | Envelope da resposta | dict com **`resultado`** (array) + `totalRegistros` + `totalPaginas` + `paginasRestantes`. **NÃO é `data` nem `items`** |
> | **`tamanhoPagina` tem MÍNIMO não documentado** | `tamanhoPagina=5` devolve **HTTP 400**; `10` funciona; omitir também funciona (default 10). A Swagger diz que o parâmetro é opcional e não menciona mínimo — **divergência real** |
> | PDMs na classe 6505 | **1.892** (a literatura dizia ~1.430 — desatualizada) |
> | Itens na classe 6505 | **12.372** (a literatura dizia ~5.788 — **mais que o dobro**) |
> | Contagem é estável? | **Não exatamente**: duas chamadas com segundos de diferença deram 12.372 e 12.359. **Não asserte igualdade exata** no aceite da carga; use tolerância |
> | `nomePdm` vem no próprio item? | **Sim** — `4_consultarItemMaterial` traz `codigoPdm` E `nomePdm`, além de `descricaoItem`, `codigo_ncm`, `statusItem`, `dataHoraAtualizacao` |
> | Formato de `descricaoItem` | rico e estruturado, ex.: `"BETANECOL, APRESENTAÇÃO: COMPRIMIDO , COMPOSIÇÃO: BETANECOL , DOSAGEM: 5 MG , UTILIZAÇÃO: ADULTO , APLICAÇÃO: RETENÇÃO URINÁRIA"` |
> | Formato de `nomePdm` | é o princípio ativo em estilo DCB, **com o sal DEPOIS do nome**: `ATROPINA SULFATO`, `SELEGILINA CLORIDRATO`, `DOXAZOSINA MESILATO`. Isto é exatamente o caso que a §2.5 tratou (`MESILATO DE DOXAZOSINA` × `DOXAZOSINA MESILATO`) — **a normalização de SAL insensível à ordem da R4 é obrigatória aqui, não opcional** |
>
> **Sujeira já observada no `nomePdm`** (relevante para o Portão 1 — não conte
> como "sem casamento" o que na verdade é lixo do catálogo): existem entradas
> como `BEZAFIBRATO INATIVO TEM OUTRO`, `ANLODIPINA BESILATO INATIVADO TEM
> OUTRO`, `MATERIAL FARMACOLOGICO`, `MATERIAL PARA DESINFECCAO`, `MASSA
> SUPOSITORIO`, `ENTORPECENTE`, `MEDICAMENTO HOMEOPÁTICO`, `LYSOFORM`,
> `Diluente De Vacina`, `SORO`. Trate-as como a §2.5 tratou o D3 (lista de
> exclusão), e **meça quantas são** antes de calcular cobertura.
>
> **Impacto no dimensionamento da T3.1:** 12.372 itens a 500/página são ~25
> requisições, não ~12. A R7 (teto de ~50 requisições) continua válida.

> **AS CINCO VALIDAÇÕES DA LISTA ABAIXO FORAM FEITAS EM 02/09/2026.** Não
> refaça; o resultado está em `docs/historico/ONDA3_RESUMO.md`, seção "Validação ao
> vivo". Em resumo: (1) `4_consultarItemMaterial` com `codigoClasse=6505`
> responde, **12.372 itens** — não os ~5.788 da literatura; (2) o
> `tamanhoPagina` máximo real é **500** (1000 devolve HTTP 400) e a resposta
> **traz totais**, então a parada é por total — mas o fim de coleção aqui é
> **HTTP 200 com lista vazia**, e não o 400 do `/atas`; (3) o item traz
> `nomePdm` além de `codigoPdm`, mas só o endpoint de PDM traz `statusPdm`,
> então as duas cargas se justificam; (4) `3_consultarPdmMaterial` devolve
> **1.892 PDMs** (1.582 ativos) e o nome vem em `nomePdm` — **não existe
> `descricaoPdm`**; (5) rate limit **não foi medido** — o canal disponível
> não permitia, e o backoff está ligado por precaução, não por medição.

**O que foi validado (lista original, mantida para leitura):**

Script descartável em `scripts/`, resultado colado no resumo e resumido em
comentário datado no código:

1. `4_consultarItemMaterial` com `codigoClasse=6505` responde? Quantos
   registros no total? Bate com os ~5.788 esperados?
2. Qual o `tamanhoPagina` máximo real (teste 500 e 1000)? A resposta traz
   total de registros/páginas, ou é lista pura? (A Onda 2.5 ensinou que isso
   muda a condição de parada — não assuma.)
3. Quais campos vêm em cada item? Confirme se existe **nome do PDM** no
   próprio item ou se ele só vem do `3_consultarPdmMaterial`. Isso decide se
   você precisa das duas cargas.
4. `3_consultarPdmMaterial` com `codigoClasse=6505` devolve os ~1.430 PDMs?
   Qual campo carrega o nome do padrão descritivo?
5. Existe rate limit observável (429) ou latência que exija backoff?

Se qualquer resposta divergir, **ajuste o plano e reporte** — não force.

### 5. Tarefas

**T3.1 — Catálogo CATMAT classe 6505 local** *(§2.11)*
- **Entrega:** tabelas `catmat_itens` (código do item, código do PDM, classe,
  grupo, descrição, status, NCM, `coletado_em`) e `catmat_pdm` (código, nome,
  classe, status, `coletado_em`), carregadas pelos dois endpoints, com carga
  idempotente (re-rodar não duplica), atrás de kill-switch (R6) e paginação
  com a guarda da R8. Registre as tabelas onde as outras de cache estão
  registradas. CLI `scripts/medicoes/carregar_catmat.py` com `--limite` e `--ativo`, no
  padrão do `recoletar_truncados.py`.
- **Aceite:** contagem carregada batendo com o total que a API informa; re-rodar
  a carga não muda a contagem; teste sem rede com payload gravado em
  `tests/fixtures/catmat/`; comentário com a data da validação.
  **E o acervo (R11):** rode a carga DUAS vezes, com a segunda sobre um catálogo
  já populado em que você alterou uma linha à mão (descrição diferente) e
  removeu um item do payload. O teste tem que provar o que acontece com a linha
  antiga em cada caso — atualizada, marcada como inativa, ou mantida — e o
  comportamento escolhido tem que estar escrito, não ser acidente do
  `INSERT ... ON CONFLICT`. Carga que só sabe inserir novidade é meia carga.

**T3.2 — Portões de decisão (medição pura; NÃO construa a tabela ainda)**

Três medições, nesta ordem. **Cada uma tem um portão. Se um portão reprovar,
PARE, escreva o achado negativo e não siga para o próximo.**

- **Portão 1 — cobertura.** Das 1.323 entradas do vocabulário curado, quantas
  casam com o nome de um PDM da classe 6505? Reporte em três faixas: casamento
  exato, casamento após a normalização da §2.5 (R4), e sem casamento.
  Amostre **20 dos sem-casamento** e classifique: é grafia nossa, é molécula
  que o CATMAT não tem, ou é entrada que nem deveria estar no vocabulário
  (candidata à `VOCABULARIO_EXCLUIDOS`)?
  **Portão:** se a cobertura pós-normalização ficar **abaixo de 50%**, o PDM
  não é a fonte de sinônimos que a §2.5 esperava. Escreva isso como achado
  negativo e pare — a T3.1 continua valendo por si (o catálogo serve à T3.3 e
  à T3.5 depois).

- **Portão 2 — sinônimo de verdade.** Para as entradas que casaram, o PDM
  agrega alguma grafia que hoje NÃO temos? Meça: quantos pares
  (nossa entrada × variante vinda do CATMAT) são **novos** em relação ao que
  `grupos_de_termos` já gera. Amostre 20 e rotule à mão.
  **Portão:** se a esmagadora maioria for grafia que já tínhamos, o catálogo
  não adiciona recall — achado negativo, pare.

- **Portão 3 — ganho projetado.** Sobre o corpus de itens corrigido (147.968),
  rode o mesmo gerador da §2.5 acrescido das variantes vindas do CATMAT e meça
  quantas linhas **NOVA** e **RELACIONADA** aparecem **além** das 8.022 e 505
  atuais. Aplique o padrão de método da Q2b: **toda regra que ADICIONA exige
  amostra do adicionado** — amostre 20 e rotule (verdadeiro / fronteira /
  falso).
  **Portão:** se o ganho for marginal ou a amostra mostrar ruído alto, escreva
  o achado negativo. Não adote.

- **Entrega da T3.2 (independente do resultado):** `scripts/medicoes/medir_catmat_pdm.py`
  versionado, com as três medições e as amostras; a §2.5 do
  `docs/PNCP_MELHORIAS_BUSCA.md` atualizada com os números e o veredito;
  `docs/historico/ONDA3_RESUMO.md` no formato dos anteriores.

**Se e somente se os três portões passarem:** proponha o desenho da tabela de
sinônimos (`moleculas_sinonimos` ou mapeamento `molecula ↔ codigo_pdm`,
permitindo 1:N — uma molécula pode ter vários PDMs, e combinações têm PDM
próprio) e **PARE para aprovação antes de implementar**. A adoção é onda
separada, com a faixa "MOLÉCULA RELACIONADA" da §2.5 como precedente de como
apresentar o que não é casamento exato.

> **PARE.** Fim da onda: `docs/historico/ONDA3_RESUMO.md`, merge `--no-ff` na main com o
> resumo executivo, suíte rodada na main depois do merge.

### 6. Anti-padrões (não faça)

- ❌ Construir a tabela de sinônimos antes dos três portões passarem. Tabela
  nova que não moveu número medido é exatamente o que a §2.8 foi rejeitada por
  propor.
- ❌ Escrever uma normalização nova em vez de reutilizar a da §2.5 (R4) — os
  números deixam de ser comparáveis e a medição perde sentido.
- ❌ Tratar o código CATMAT como chave de casamento no caminho do PNCP: ele vem
  preenchido em 0,4% dos itens (R2).
- ❌ Começar T3.3, T3.4, T3.5 ou T3.6. Cada uma tem prompt próprio.
- ❌ Carregar o catálogo inteiro (todas as classes). Só a 6505.
- ❌ Validar a carga apenas em banco vazio ou em cópia limpa (R11). O caso que
  quebra é sempre o segundo carregamento, sobre dado que já existe.
- ❌ Paginar sem a guarda da R8.
- ❌ `git add -A` (R9).
- ❌ Teste que bate na API real.
- ❌ Apresentar um portão reprovado como "resultado promissor, vale seguir". Se
  reprovou, o entregável é o achado negativo escrito — e ele tem valor.

### 7. Comece por aqui

Faça as cinco validações da seção 4, e então **apresente seu plano** (tabelas
que vai criar, como vai paginar, qual função de normalização vai reutilizar e
de onde, e como vai calcular cada portão). **Aguarde aprovação antes de
escrever código de produção.**
