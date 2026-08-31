# PNCP — diagnóstico da busca e plano de melhoria

Análise do caminho de busca do PNCP no RESERVA_WEB, feita em 28/08/2026 sobre o
código (`COMPRAS/monitor_pncp/pncp_api.py`, `services/pncp_service.py`,
`services/prospeccao_service.py`, `services/oportunidades_service.py`,
`services/pca_service.py`) e sobre os dados reais de `dados.db`.

O princípio da busca de hoje está certo e não é isso que se propõe mudar: a
`/api/search/` do portal indexa os **itens** do edital, então confiar na
relevância dela e conferir item a item depois é a decisão correta — e está
documentada com medição (99% dos achados não citam o princípio ativo no objeto).
O que este documento ataca é **cobertura**, **custo por achado** e **fragilidade
de contrato**, nessa ordem.

> **PRINCÍPIO — o índice de itens da `/api/search/` é o ativo central do
> sistema.** Ele faz o casamento por molécula do lado do PNCP, contra o
> conteúdo dos **itens** — que é onde o medicamento está (99% dos editais não
> citam a molécula no objeto; nota 7 do `pncp_api.py`). Todo desenho que tira a
> molécula do `q` transfere esse trabalho para o nosso lado e custa uma ordem
> de grandeza mais. Verificado três vezes em 31/08/2026: lote de moléculas
> (AND estrito, recall 0% — 2.2a), busca por órgão (200–800 editais/órgão, ~90%
> fora do ramo — 2.2b), ingestão nacional por data (mesmo custo, escala maior —
> 2.8). **Antes de propor qualquer mudança no eixo da busca, releia isto.**

---

## 1. Como a busca funciona hoje

| Tela | Eixo da consulta | Chamada |
|---|---|---|
| Contratos / Cruzamentos (`pncp_service.varrer`) | 1 busca por **(CNPJ do órgão × princípio ativo)** | `q = "<CNPJ> <MOLÉCULA>"`, uma requisição por `tipos_documento` |
| Prospecção (`prospeccao_service.varrer`) | 1 busca por **molécula**, com filtro de UF | idem, sem identificador |
| Prospecção "só em aberto" | 1 busca por molécula com `status=recebendo_proposta` | atalho barato, só editais vivos |
| PCA (`pca_service`) | por CNPJ vigiado, em `/api/pncp/v1/orgaos/{cnpj}/pca/...` | precisa da lista de órgãos vigiados |

Depois da busca, `_detalhar_itens` abre a lista de produtos de cada contratação
(`/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens`) e, com
`incluir_vencedor`, mais uma requisição por item para o resultado homologado.

Fontes usadas: **apenas `pncp.gov.br`** (`/api/search`, `/api/consulta/v1`,
`/api/pncp/v1`). Não há nenhuma chamada a `dadosabertos.compras.gov.br` no
projeto.

---

## 2. Diagnóstico

### 2.1 A varredura automática cobre 25% da carteira — e sempre a mesma parte
**Impacto: alto. Esforço: baixo.**

`listar_alvos` termina com `ORDER BY SUM(vl_total) DESC` + `.head(limite)`, e
`iniciar_varredura_automatica` chama com `limite=300`. Como a ordenação é
determinística, a rodada diária varre **exatamente os mesmos 300 alvos todo
dia**. O resto nunca entra.

Medido em `dados.db` (28/08/2026):

| | |
|---|---|
| Pares (CNPJ × princípio ativo) no escopo `recentes` | **4.793** |
| Órgãos distintos nesse escopo | **684** |
| Pares varridos pelo menos uma vez, em toda a história da tabela | **1.214 (25%)** |
| Pares varridos na rodada de 28/08 | 303 |

Ou seja: 3.579 combinações órgão × molécula da carteira nunca foram consultadas
no PNCP, e não serão — não é backlog, é ponto fixo.

**Correção imediata (baixo risco, custo de API zero):** trocar o `head(limite)`
por um **cursor rotativo** — ordenar por `data_varredura` mais antiga primeiro
(vinda de `pncp_cursor_varredura`) e só desempatar por `vl_total`. Com os mesmos
300/dia a carteira inteira passa a ser coberta em ~16 dias, sem uma requisição
a mais.

**A troca (decidida em 28/08/2026, A1):** o rodízio PURO foi uma regressão
para os alvos de maior valor — o nº 1 da carteira passaria a ser varrido uma
vez a cada ~16 dias, e o `STATUS_ABERTO` (o único acionável, com prazo de
proposta) custaria caro: uma disputa pode abrir e encerrar dentro da janela em
que ninguém olhou. A varredura automática usa agora um **orçamento HÍBRIDO**
configurável (default explícito 100 + 200 de 300):

- **fatia de VALOR** (100/dia, `ordem="valor"`) — os alvos que mais faturam,
  vigilância DIÁRIA;
- **fatia de RODÍZIO** (200/dia, `ordem="rodizio"`) — a cauda que a ordem por
  valor nunca alcançava, fechando em ~24 dias (vs 16 do rodízio puro).

A troca é 8 dias a mais para a cauda em troca de vigilância diária do que
fatura. Implementado como DUAS chamadas a `listar_alvos` com deduplicação
(`listar_alvos_hibrido`), não como um terceiro modo de ordenação.

**Correção estrutural:** ver 2.2 — testada ao vivo em 31/08/2026 e
**rejeitada** (achado negativo: o modo por órgão é mais caro, não menos). O
rodízio híbrido acima é a correção definitiva da cobertura.

### 2.2 Inverter o eixo da consulta (por órgão em vez de por par) — TESTADO E REJEITADO
**ACHADO NEGATIVO (31/08/2026). Premissa original: impacto alto, esforço médio.**

A premissa deste item era: o gargalo são as ~14.400 buscas (4.793 pares × 3
tipos) e uma busca por órgão (684 × 3 ≈ 2.052) reduziria ~7×. **A premissa
estava errada** — o gargalo real é o download de itens, já resolvido pela T2.1
(2.3). O que os dois spikes provaram ao vivo, com evidência versionada em
`scripts/`:

**(a) `q` com várias moléculas é AND estrito — lote de moléculas inviável.**
`scripts/teste_semantica_q.py` (31/08/2026, API real, janela 365d,
`tipos_documento=edital`, 2 órgãos da carteira com ≥4 moléculas, ~16 chamadas):

| Busca | Órgão 1 (Paraíba) | Órgão 2 (Bahia) |
|---|---|---|
| individuais `a`–`d` (`q = "<CNPJ> <molécula>"`) | 0, 1, 0, 0 controles | 5, 4, 1, 2 controles |
| **lote 4** (`q` com as 4 moléculas juntas) | **0** | **0** |
| lote 10 / 20 / 30 | 0 / 0 / 0 | 0 / 0 / 0 |

Recall médio do lote: **0%**. O casamento fuzzy (nota 6 do cabeçalho do
`pncp_api.py`) vale por termo; termos múltiplos viram **AND estrito** — nada
que não contenha TODAS as moléculas passa. Lote de moléculas como desenho:
inviável.

**(b) `q` só-CNPJ: volume inviável para o casamento local.**
`scripts/spike_t22.py` (31/08/2026, API real, 5 órgãos da carteira por porte,
~33 chamadas). "Editais na janela" conta os publicados nos últimos 365 dias
(parada antecipada por data); "Contratos (total)" e "Soma" são totais sem
filtro de janela:

| Órgão | Editais na janela 365d | Contratos (total) | Soma (3 tipos) | Teto de offset |
|---|---|---|---|---|
| Sec. Planej. (SE) | 197 | 15.042 | 15.501 | **estourado** |
| Sec. Adm. (SP) | 755 | 144 | 2.405 | — |
| Sec. Saúde (PE) | 268 | 0 | 760 | — |
| Fundo Mun. Mineiros (GO) | 810 | 7.053 | 9.654 | perto |
| Mun. Caxias do Sul (RS) | 792 | 14.196 | 16.987 | **estourado** |

A busca só-CNPJ devolve 197–810 **editais** por órgão na janela — na maioria
asfalto, merenda, combustível e material de escritório, não medicamento — e
**14.196–15.042 contratos** nos grandes, estourando o teto de offset
(~10.000) e perdendo resultado exatamente onde mais há. Como cada edital
precisaria ser aberto uma vez para se descobrir que não serve, o custo seria
~684 órgãos × ~400 editais/ano ≈ **270 mil downloads de itens por ano só para
descobrir irrelevância**, contra ~24 mil hoje. A inversão de eixo é **MAIS
cara, não menos**: tirar a molécula do `q` transfere para o nosso lado, a ~10×
o custo, o trabalho que o índice de itens do PNCP faz de graça. A molécula no
`q` não é ineficiência a corrigir — é a alavanca do sistema.

**Anomalia aberta:** `tipos_documento=ata` com `q` só-CNPJ devolveu **0** nos
5 órgãos, com `q` validado (edital e contrato retornam milhares). Pode ser
mudança de contrato da API ou interação do tipo com o filtro — investigar com
chamada manual antes de confiar em leitura de ata via `q` puro.

**Consequência:** T2.2 **CANCELADA** (decisão de 31/08/2026). A varredura
segue no eixo par órgão × molécula — o cache da T2.1 já elimina a repetição do
mesmo edital (2.3). O ganho de escala da Onda 2 já está entregue: a T2.1
(2.3). (A T2.3, candidata a "segundo eixo", também foi medida e rejeitada —
ver 2.8.)

### 2.3 A mesma lista de itens é baixada várias vezes
**Impacto: alto. Esforço: médio.**

Não existe nenhuma tabela de cache de itens (`TABELAS_CACHE` tem cruzamentos,
oportunidades, prospecção, pca e uasg — não itens). Em `varrer`, cada alvo faz
seu próprio `_detalhar_itens`, então um edital que interessa a 7 moléculas do
mesmo órgão tem a lista de produtos baixada 7 vezes.

Medido na rodada de 28/08: 571 linhas gravadas para **264 contratações
distintas**; o edital `05461142000170-1-000039/2026` apareceu para 7 moléculas.

`oportunidades_service.confirmar_moleculas_nos_itens` **já faz a coisa certa** —
agrupa por edital e baixa os itens uma vez só (documentado: 1.838 requisições
para 12.326 pares). O problema é que essa economia só existe naquele caminho e
só dentro de uma rodada.

**Correção:** tabela `pncp_itens_cache` (chave canônica `{cnpj dígito puro}-{ano}-{seq}`
— nunca o nº de controle, que não existe em todos os caminhos), com TTL por
estado do documento — edital com proposta em aberto revalida em 6h; ata,
contrato e edital encerrado são imutáveis e nunca revalidam (TTL avaliado NA
LEITURA por `proposta_aberta(encerramento_proposta)`, sem campo de estado
gravado). Lista vazia NÃO é imutável (falha transitória da API pode marcar
SEM_ITENS para sempre). Implementado como **gancho injetável** `itens_provider`
no `PNCPClient` (o cliente continua sem banco — só chama um callable): um ponto
de mudança cobre os 4 caminhos que baixam itens (`enrich_with_itens`,
`confirmar_moleculas_nos_itens`, `_detalhar_itens`, `buscar_item_origem`).
**Verificado R11** (28/08/2026, cópia do banco real, limite=30): rodada 1
`rede_imutaveis=20`; rodada 2 `rede_imutaveis=0`, `hits=28` → `RESUMO: OK`.
O custo de item vira função de contratações **novas**, não de alvos. (A
inversão de eixo do 2.2, que este cache tornaria barata, foi testada ao vivo e
**rejeitada** em 31/08/2026 — ver achado negativo em 2.2.)

### 2.4 Filtros que o servidor sabe fazer estão sendo feitos no cliente
**Impacto: médio. Esforço: muito baixo.**

- `SEARCH_PAGE_SIZE = 500`, com o comentário do próprio arquivo dizendo que
  1000 foi testado e funciona. Subir para 1000 corta metade das requisições de
  paginação.
- `search_page` manda só `q`, `tipos_documento`, `ordenacao`, `pagina`,
  `tam_pagina` e `ufs`. A modalidade é filtrada **depois** de baixar
  (`config.modalidades` no laço de `_run_query`) — vale testar `modalidades` /
  `status` como parâmetro de servidor e, se responder, aplicar lá.
- `status=recebendo_proposta` está provado que funciona (é o que
  `buscar_em_aberto` usa), mas só é usado no atalho "só em aberto". Para
  qualquer pergunta do tipo "o que dá para disputar", esse filtro deveria ser o
  padrão, não uma caixinha.
- `buscar_em_aberto` usa `tam_pagina=50, max_paginas=4` → teto de **200
  resultados por molécula, truncado em silêncio**. Com `tam_pagina=500` o teto
  vira 2.000 pelo mesmo número de requisições.

### 2.5 Recall: o casamento por texto perde molécula com outro nome
**Impacto: alto (é receita perdida, não custo). Esforço: médio.**

O casamento é `all(token in descricao)` — substring, todos os tokens. Isso erra
em três frentes:

1. **Sinônimos e sais.** "ÁCIDO ZOLEDRÔNICO" não casa com "ZOLEDRONATO";
   "SACUBITRIL;VALSARTANA" não casa com o nome comercial que o órgão digitou.
   Não há nenhuma tabela de sinônimos no projeto (`grep sinonim` = 0 resultados).
2. **CATMAT ignorado.** O item do PNCP traz código de catálogo e o módulo ARP do
   Compras.gov.br devolve CATMAT direto. Casar por código é exato e imune a
   grafia; hoje o projeto não lê esse campo em lugar nenhum
   (`grep -i catmat` = 0 resultados).
   **Validado em 31/08/2026** sobre os itens reais do cache (T2.1): o campo
   `catalogoCodigoItem` vem preenchido em apenas **0,4%** dos 55.048 itens —
   casar por código de catálogo pelo caminho do PNCP é **inviável**. O CATMAT
   continua valendo, mas só via **§2.6** (módulo ARP do Compras.gov.br, que traz
   o código no item) — dependência registrada.
   **Esquemas confirmados na medição:** `reme_itens` usa `dcb_base`/`dcb`
   (não existe `descricao`); `produtos_prioritarios` usa
   `principio_ativo`/`molecula`/`nome` (não `descricao`).
3. **Substring sem fronteira de palavra** — token curto casa dentro de outra
   palavra. Ruído baixo, mas real.

**Medição de recall (31/08/2026) — aprovada.** Comparação entre o matcher de
hoje (`bate_algum_grupo`, estrito) e um gerador RELAXADO de candidatos, sobre
o corpus de itens reais do cache da T2.1 (55.048 descrições) e o vocabulário
curado (1.323: 624 contratos + 628 REME + 647 prioritários). Evolução do
gerador — cada correção derrubou o ruído:

- v0 (palavra exata): 197.065 candidatos.
- v1 (sal removido nos DOIS lados; sal nunca decide — D1): 103.986. O ruído do
  "SODICA liga tudo" (clavulanato×fenitoína, tazobactam×levotiroxina) sumiu.
- v2 (D1 + exclusão de diagnóstico, D2): **65.389** (−2/3 vs v0), com 12.465
  descrições de exame/diagnóstico excluídas do corpus. SAL subiu de 4.589 →
  6.223 (casos agora classificados onde pertencem).

Rotulagem humana da 1ª amostra: 3 verdadeiros (LEVOTIROXINA SÓDICA×LEVOTIROXINA,
CLORIDRATO DE SERTRALINA×SERTRALINA, ISOFLAVONA-DE-SOJA×ISOFLAVONA DE SOJA), 3
fronteira, 24 falsos. 2ª amostra: 4 acertos limpos de sal (MESILATO DE
DOXAZOSINA×DOXAZOSINA MESILATO — ordem trocada; SULFATO DE SALBUTAMOL×salbutamol;
OMEPRAZOL SÓDICO×OMEPRAZOL; CLORIDRATO DE DONEPEZILA×DONEPEZILA CLORIDRATO) sem
o ruído do sal comum.

**Desenho decidido (Luiz, 31/08/2026) — adotar SÓ o que a evidência sustenta:**

- **ADOTAR** como regra de produção: normalização de SAL/ÉSTER/CONTRAÍON nos
  DOIS lados, insensível à ordem (MESILATO DE DOXAZOSINA = DOXAZOSINA MESILATO),
  com o sal NUNCA decidindo o casamento; normalização de pontuação/grafia
  (hífen/espaço; variação de terminação VALSARTAN/VALSARTANA é família própria,
  a medir separado); exclusão de diagnóstico (D2).
- **NÃO ADOTAR** como regra de produção: COMBINACAO (0 acertos em 8), PARCIAL,
  RAIZ8 — ficam só no gerador de candidatos. Deixar escrito no código, senão
  alguém promove uma delas depois.
- **FAIXA SEPARADA:** variante de produto (sal/éster diferente, combinação ×
  isolada) entra como **"MOLÉCULA RELACIONADA"** — selo visual próprio, filtro
  para ligar/desligar, nunca misturada com casamento exato.

**Pendências:** (a) D3 — limpeza de cadastro do vocabulário (entradas que não
são princípio ativo; "SOLUCAO RINGER + LACTATO" → categoria própria); (b) o
portão final de ganho em linhas novas nas tabelas reais (a medir).

**Boa notícia sobre a descrição vazia (31/08/2026):** as 1.166 linhas de
`pncp_cruzamentos` sem `descricao_item` NÃO são bug — são 1.000 `SEM_REGISTRO`
(alvo varrido sem achado, não tem item por definição) + 166 Empenho/Contrato
(item-less por definição). **Editais com descrição vazia: ZERO, de 588.** Não
existe "caminho que não preenche o campo" — não há fantasma a caçar.

**Sinal positivo como DESEMPATE, não como exigência dura (31/08/2026):** o
sinal positivo como filtro único trocaria o lugar do falso negativo, não o
eliminaria ("Clobazam dosagem: 10", "SOLUCAO P/ INFUSAO"). O desenho é o
desempate com a blocklist, que se corrigem mutuamente:
- molécula casa + **marcador farmacêutico** → **ACHADO**;
- molécula casa + marcador de DIAGNÓSTICO e NÃO farmacêutico → **EXCLUÍDO**
  (exame — "Antibiograma", "IGE - DOSAGEM");
- molécula casa + nenhum dos dois → **ACHADO** (mantém — "Clobazam dosagem:
  10", "SOLUCAO P/ INFUSAO" sobrevivem).
O marcador farmacêutico também RESGATA descrição que a blocklist pegaria
errado (DEXAMETASONA/"EXAME"). Marcadores a ampliar com o que a medição mostrou
faltando: formas (SOLUCAO P/ INFUSAO, SOL INJ, PO LIOFILIZADO, SUSPENSAO,
EMULSAO, COLIRIO, SERINGA PREENCHIDA, FRASCO-AMPOLA, BOLSA, GOTAS, SACHE) e
dose sem unidade quando precedida de "DOSAGEM:"/"CONCENTRACAO:" (a re-medir).

**Regra de exclusão medida (Q2b, 31/08/2026):** o conjunto que a regra
realmente remove é "diag E não-farm" — 9.230 descrições no corpus (16,8%),
**0** em `pncp_cruzamentos` (não-vazias) e 30 em `pncp_prospeccao` (5,1%).
Amostra 20 de cada: **todas exames legítimos, nenhum medicamento derrubado**.
Padrão de método adotado: toda regra que REMOVE exige amostra do removido, não
só do adicionado.

**Faixa COMPONENTE — TAREFA FUTURA (descartada da §2.5 em 31/08/2026):**
"componente de combinação" mediu **7.829 pares** (4.158 com o 1º ativo) —
quase o dobro de "nova", mas com ruído não homogêneo: FATOR/PROTEÍNA/
COAGULAÇÃO (moléculas de serviço) saem por exclusão, MAS o caso
CARBIDOPA;ENTACAPONA;LEVODOPA × "BENSERAZIDA 50MG + LEVODOPA 200MG" é
equivalência de PRODUTO (combinação legítima e diferente da nossa) — exige
desenho e validação próprios. **Hipótese já escrita:** excluir moléculas de
serviço + exigir que a descrição não declare outra combinação. A §2.5 entrega
**NOVA (4.451)** e **RELACIONADA (339)**, que estão limpas.

**Correção:** tabela `moleculas_sinonimos` (DCB + sal + nome comercial + erros
de grafia recorrentes), alimentada a partir do que a REME e o catálogo de
prioritários já têm (1.420 + 1.483 linhas), e casamento por CATMAT quando o
código existir, com o texto como fallback. `apresentacao.analisar` já extrai
dose e forma — dá para usar como desempate, não como filtro.

### 2.6 Uma fonte só, sem failover e sem cobertura de Dispensa/ARP
**Impacto: médio-alto. Esforço: médio.**

Todo o sistema depende de `pncp.gov.br`. Quando ele cai ou muda, a varredura
devolve zero e ninguém percebe (ver 2.7). O Compras.gov.br
(`dadosabertos.compras.gov.br`) publica a mesma Lei 14.133 em infraestrutura
independente e cobre coisas que hoje ficam de fora:

| Módulo | O que traz | Por que importa aqui |
|---|---|---|
| `/modulo-contratacoes/1_consultarContratacoes_PNCP_14133` | publicações por janela de data | failover do PNCP; **Dispensa Eletrônica de verdade**, com `modoDisputaNomePncp` separando disputa real de extrato de contrato assinado |
| `/modulo-arp/2_consultarARPItem` | itens de Ata de Registro de Preços, com `numeroControlePncpCompra` e **CATMAT** | é onde o concorrente já registrou preço; a chave casa com as outras fontes |
| `/modulo-pgc/1_consultarPgcDetalhe` | Plano de Contratações Anual | sinal antecipado, **sem precisar enumerar CNPJ** |

Atenção às duas pegadinhas: no Compras **5 = Pregão Eletrônico e 6 = Dispensa**
(no PNCP 6 = Pregão), e a data vai como `YYYY-MM-DD` com hífen.

O último ponto conserta um módulo hoje morto: `pca_service` só consulta os
órgãos de `pncp_vigilancia`, que tem **5 linhas** — e `pncp_pca` tem **2 linhas**.
O PCA é o único dado com antecedência que o sistema tem, e está desligado na
prática porque exige alguém cadastrar CNPJ a CNPJ. O PGC do Compras é
consultável por janela, sem essa lista.

Limitação conhecida do ARP: filtra só por início de vigência da ata e o item não
traz CNPJ do órgão — então esses achados não conseguem alerta regional nem
classificação de compliance até alguém vincular o órgão manualmente.

### 2.7 Não há canário nem teste de contrato — o mesmo risco que já custou caro
**Impacto: alto. Esforço: muito baixo.**

`tests/` tem 15 arquivos de teste e **nenhum** cobre `pncp_api` ou
`pncp_service`. Todo o cliente lê `payload.get("items")` de um endpoint **não
documentado**, mantido por engenharia reversa. Se o PNCP renomear esse campo, a
varredura passa a devolver zero para sempre, sem erro, sem log, sem alerta — é
exatamente o modo de falha do `data` vs `contratacoesPublicacao` no Captur, que
ficou meses invisível.

**Correção (uma tarde de trabalho):**

1. **Canário por rodada:** uma consulta conhecida e estável (ex.: `q=medicamento`,
   `tipos_documento=edital`, últimos 7 dias) que *tem* que devolver > 0. Zero
   resultados = erro estrutural no log e badge de alerta, não silêncio.
2. **Teste de contrato** com payload gravado: assegura `items`, `total`,
   `numero_controle_pncp`, `data_publicacao_pncp`, `orgao_cnpj`.
3. **Kill-switch por fonte**, no modelo do `BUSCA_COMPLEMENTAR_ATIVA` do Captur:
   fonte não documentada que começa a falhar é desligada por flag sem derrubar a
   rodada inteira.
4. Registrar no código a **data da última validação ao vivo** de cada contrato —
   o cabeçalho do `pncp_api.py` já faz isso (2026-07-27) e é o padrão a manter.

### 2.8 Ingestão incremental diária pela `/consulta/v1/contratacoes/publicacao` — TESTADO E REJEITADO
**ACHADO NEGATIVO (31/08/2026). Premissa original: impacto médio, esforço médio.**

A premissa deste item era: a `/api/search/` "desperdiça" em janela histórica
(`date_end` no passado), então a `/consulta/v1` — que tem filtro real de data —
seria a peça de uma ingestão incremental diária. **A premissa estava errada**;
é o terceiro erro da mesma família nesta onda (com o 2.2 e o "gargalo de
buscas").

**A constatação verificável:** toda janela do sistema termina **hoje**:

| Chamada | `date_start` | `date_end` |
|---|---|---|
| `pncp_service.varrer(dias=365)` | `hoje - 365d` | **`hoje`** |
| `prospeccao_service.varrer(dias=730)` | `hoje - 730d` | **`hoje`** |
| `varrer_item(dias=730)` | `hoje - 730d` | **`hoje`** |
| `buscar_em_aberto` | `hoje - 30d` | **`hoje`** |

(Únicos `date_end` no passado: exemplos e fixtures de teste.) Para janela que
termina hoje, `ordenacao=-data` + parada antecipada — exatamente o que
`_run_query` faz — já resolve sem baixar nada além da janela. O desperdício
descrito só ocorre com `date_end` no passado, e o sistema nunca faz isso. **A
T2.3 consertaria um problema inexistente.**

Há ainda duas objeções de desenho independentes:

- **Q1 — "índice local via cache T2.1" é a T2.2 em escala nacional.** Baixar as
  publicações de D-1 do Brasil inteiro e abrir `listar_itens` de cada
  contratação nova são milhares de downloads por dia, de todos os órgãos do
  país, quase todos fora do nosso ramo — o mesmo erro de contornar o índice de
  itens da API, agora sem nem o recorte de órgão.
- **Q2 — uma tabela de metadados de publicação não responde pergunta nenhuma.**
  Sem os itens, o índice não sabe quais contratações contêm nossas moléculas; a
  varredura continua dirigida pelas buscas órgão × molécula na `/search/`, que
  já trazem o que precisam. Schema novo + código de manutenção para zero ganho.

**Situação da `/consulta/v1`:** continua documentada como contrato válido (R5:
camelCase, datas sem separador, `codigoModalidadeContratacao` obrigatório,
resposta no campo `data`) e **pode ser útil no futuro como failover** da
`/search/`. Mas hoje não resolve problema nenhum que exista.

**Consequência:** T2.3 **CANCELADA** (31/08/2026). A `/api/search/` é o eixo —
ver o PRINCÍPIO no topo deste documento.

### 2.9 Qualidade de dado: achados sem número de controle
**Impacto: baixo. Esforço: baixo.**

**CORREÇÃO DA MEDIÇÃO (28/08/2026, revisada):** o "81 de 571 linhas" original
estava **equivocado** — era contagem de *princípios ativos distintos*, não de
linhas. Re-medindo o banco:

- **214** linhas sem `numero_controle` na rodada de 28/08, **todas**
  `SEM_REGISTRO` — são assim *por projeto* (alvo varrido, nada encontrado), não
  são defeito;
- **166** linhas com controle e sem `numero_item` no banco todo: **131 Empenho
  e 35 Contrato** — que não têm itens *por definição*;
- o caminho "sem itens legíveis" de `_detalhar_itens` produziu **zero** linhas.

Ou seja, a T1.5 não conserta 81 linhas ruins: ela **blinda um caminho que hoje
não dispara** (o registro solto de "sem itens legíveis"). A implementação marca
pelo flag `sem_itens` vindo de `_detalhar_itens` (não por `numero_controle`
vazio), então o critério de aceite correto é:

- Contrato e Empenho **nunca** recebem `STATUS_SEM_ITENS` (são item-less por
  definição — o fornecedor vem do detalhe do contrato);
- um **edital** cuja `listar_itens` devolve `[]` recebe `STATUS_SEM_ITENS`.

---

## 3. Plano em três ondas

### Onda 1 — dias, custo de API zero ou negativo ✅ (concluída em 28/08/2026)
1. ✅ Cursor rotativo em `listar_alvos` (2.1) → cobertura de 25% para 100% em
   ~16 dias. Tabela própria `pncp_cursor_varredura` (o histórico do rodízio
   sobrevive à limpeza dos cruzamentos). Chave canônica em DÍGITO PURO
   (contratos.cnpj é mascarado na produção). Ordem `rodizio` só na varredura
   automática; a busca manual segue `valor`. **Verificação end-to-end** na
   cópia de `dados.db` (28/08): rodada 1 = 5 alvos, rodada 2 = 5 alvos
   COMPLETAMENTE diferentes — o rodízio está vivo.
2. ✅ `SEARCH_PAGE_SIZE` 500 → 1000 (validado ao vivo 28/08, HTTP 200 com
   1000 itens); `buscar_em_aberto` com `tam_pagina=500` (teto 200 → 2.000
   por molécula) e flag `truncado` reportada à tela (2.4).
3. ✅ Canário de contrato por rodada (`verificar_saude_busca`) + testes de
   contrato com payloads reais gravados + estado do canário em `app_meta` com
   badge na tela (2.7). Falha transitória NÃO fica cacheada (revalida).
4. ✅ Status `SEM_ITENS` para os achados sem itens legíveis, com peso próprio
   e filtro na tela (2.9 — ver correção da medição na seção 2.9).

**Bugs encontrados em revisão da Onda 1 (todos corrigidos):**
- **B1** — `CAMPOS_CONTRATO_BUSCA` sem `self.` → NameError que derrubava 100%
  das varreduras (o canário que detectaria a quebra virou a quebra).
- **B2** — chave do cursor em string vs tupla na consulta → rodízio nunca casava.
- **B3** — `.get()` sem default devolvia None → `na_position="last"` mandava o
  nunca-varrido para o FIM (o oposto da intenção).
- **B4** — `automatica=True` faltava no `VarrerRequest` da varredura automática
  → o rodízio nunca era usado.
- **B5** — falha do canário ficava cacheada 30 min e bloqueava as três varreduras.
- **B6** — `/varredura/status` (polling) disparava verificação nova; virou
  leitura pura de `app_meta` (`canario_estado`).
- **B7** — `estrito` era parâmetro morto (a conferência item a item já era
  sempre feita); reativado para decidir só o destino de `listar_itens=[]`:
  amplo grava `SEM_ITENS`, estrito descarta. Docstring de `varrer` corrigida.
- **B8** — medição do §2.9 corrigida (214 linhas SEM_REGISTRO por projeto;
  Contrato/Empenho item-less por definição; o caminho "sem itens legíveis"
  não disparava — a T1.5 blindou um caminho latente).
- **B9** — máscara de CNPJ: cursor grava dígito puro e a consulta procurava
  mascarado → todo alvo parecia nunca-varrido. Normalizado nos dois lados.

### Onda 2 — semanas, é onde está o ganho de escala
5. ✅ `pncp_itens_cache` com TTL por estado do documento (2.3) — verificado
   R11 (28/08/2026).
6. ~~Inverter o eixo da varredura de cruzamentos para **por órgão** (2.2).~~
   **CANCELADA** (31/08/2026 — achado negativo, ver 2.2: o modo por órgão é
   mais caro, não menos, e a premissa do gargalo de buscas estava errada).
7. ~~Ingestão incremental diária pela `/consulta/v1/contratacoes/publicacao`,
   com paginação correta (2.8).~~ **CANCELADA** (31/08/2026 — achado negativo,
   ver 2.8: toda janela do sistema termina hoje; o problema descrito não
   existe).

### Onda 3 — recall e resiliência
8. Segunda fonte Compras.gov.br: contratações (failover + Dispensa real), ARP e
   PGC (2.6).
9. Tabela de sinônimos + casamento por CATMAT (2.5).

**Ordem de prioridade se só der para fazer três coisas:** 2.1 (cobertura),
2.7 (canário) e 2.3 (cache de itens). A primeira é o maior buraco funcional, a
segunda é a apólice mais barata do projeto, e a terceira é o que paga as demais.

---

## 4. O que precisa ser validado ao vivo antes de implementar

Esta análise foi feita sem acesso de rede às APIs. Confirmar contra a API real,
e anotar a data da validação no código, como o `pncp_api.py` já faz:

- `tam_pagina=1000` na `/api/search/` (o comentário diz que sim; reconfirmar).
- `modalidades` e `status` como parâmetros de servidor na `/api/search/`.
- ✅ Busca com `q` contendo **só** o CNPJ do órgão: volume de retorno e teto de
  offset (~10.000) — **validado em 31/08/2026**; resultado no achado negativo
  do 2.2 (evidência em `scripts/spike_t22.py`).
- Presença de código de catálogo (CATMAT) no payload de
  `/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens`.
- Contratos e limites de paginação dos módulos do Compras.gov.br (Swagger é
  interativo: `https://dadosabertos.compras.gov.br/swagger-ui/index.html`).

## 5. Referências

- Manual de Integração do PNCP — https://pncp.gov.br/manual/pt-br/latest/index.html
- Manuais no gov.br/pncp — https://www.gov.br/pncp/pt-br/central-de-conteudo/manuais
- Swagger do Compras.gov.br — https://dadosabertos.compras.gov.br/swagger-ui/index.html
- Coleção Postman do Compras.gov.br — https://documenter.getpostman.com/view/13166820/2sA3XJjPpR
