# PNCP — diagnóstico da busca e plano de melhoria

Análise do caminho de busca do PNCP no RESERVA_WEB, iniciada em 28/08/2026 e
atualizada em 31/08 (achados negativos §2.2 e §2.8) e em 01/09/2026 (§2.10 teto
de itens, §2.11 segunda fonte por código), sobre o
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
>
> **O que este PRINCÍPIO NÃO proíbe (esclarecido em 01/09/2026):** ele proíbe
> tirar a molécula do `q` e trazer a filtragem para o nosso lado. Ele **não**
> proíbe uma segunda fonte que filtre **no servidor, por código exato** — é o
> caso do `codigoClasse`/`codItemCatalogo` do Compras.gov.br (§2.11), que soma
> um eixo em vez de substituir o existente. O teste que separa os dois casos é
> único: *quem faz a filtragem, o servidor deles ou o nosso laço?*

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

**Atualização 15/10/2026 — o que esta decisão NÃO cobre:** a busca por órgão
SOB DEMANDA, um órgão por vez, só editais com `status=recebendo_proposta`
(filtro no servidor), foi implementada na aba Prospecção a pedido do Luiz —
ver `docs/BUSCA_POR_ORGAO.md`. O achado negativo continua valendo para a
varredura automática em massa.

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
   `catalogoCodigoItem` vem preenchido em apenas **0,4%** dos itens — casar
   por código de catálogo pelo caminho do PNCP é **inviável**. O CATMAT
   continua valendo, mas só via **§2.6** (módulo ARP do Compras.gov.br, que traz
   o código no item) — dependência registrada.
   **Esquemas confirmados na medição:** `reme_itens` usa `dcb_base`/`dcb`
   (não existe `descricao`); `produtos_prioritarios` usa
   `principio_ativo`/`molecula`/`nome` (não `descricao`).
3. **Substring sem fronteira de palavra** — token curto casa dentro de outra
   palavra. Ruído baixo, mas real.

**Medição de recall (31/08/2026) — aprovada.** Comparação entre o matcher de
hoje (`bate_algum_grupo`, estrito) e um gerador RELAXADO de candidatos, sobre
o corpus de itens reais do cache da T2.1 (**55.048 descrições não-vazias, de
1.210 documentos** — critério "uma entrada por item") e o vocabulário curado
(1.323: 624 contratos + 628 REME + 647 prioritários). Evolução do gerador —
cada correção derrubou o ruído:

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

**RE-MEDIÇÃO sobre o corpus corrigido (01/09/2026, T2.5.4):** depois da
recoleta das truncadas (§2.10), o corpus de itens não-vazios passou de
63.288 → **147.968** (por item; 117.964 pós-exclusão D2, 30.004 excluídas).
Com o mesmo gerador relaxado:

| Métrica | Mediçao 31/08 (corpus truncado) | Mediçao 01/09 (corpus corrigido) |
|---|---|---|
| Descrições no corpus (por item, não-vazias) | 55.048* | **147.968** |
| Excluídas por D2 (diagnóstico) | 12.465 | 30.004 (25,4%) |

\* O "55.048" é o corpus de 31/08, de **1.210 documentos** (o cache ainda
não tinha as contratações que cresceram para 1.413 em 01/09). Medindo o
mesmo critério "por item" no banco de 01/09 ANTES da recoleta, o valor é
63.288 (com 49.581 pós-D2) — o 55.048 não é reproduzível com o script
atual e não é usado como denominador de razão; só o 63.288 → 147.968 e o
49.581 → 117.964 entram nas contas.
| CANDIDATOS (relaxado casa, estrito não) | 65.389 | **142.541** (×2,18) |
| Moleculas distintas envolvidas | — | 706 |
| SAL | 6.223 | 12.532 (8,8%) |
| PARCIAL | — | 58.248 (40,9%) |
| COMBINACAO | — | 46.739 (32,8%) |
| RAIZ8 | — | 25.022 (17,6%) |

**Portão de ganho (medir_ganho_25.py, critério ESTRITO):**

| Faixa | 31/08 (truncado) | 01/09 (corrigido) | Δ |
|---|---|---|---|
| atual | 46.125 | 41.096 | −11% |
| **NOVA** | 4.451 | **8.022** | **+80%** |
| **RELACIONADA** | 339 | **505** | **+49%** |
| COMPONENTE | 7.829 | 12.419 | +59% (1º ativo 4.158) |

**Veredito:** a hipótese da §2.10 se confirma — os números de 31/08 estavam
subestimados. **O corpus de itens não-vazios cresceu de 63.288 → 147.968
(×2,34), e o pós-exclusão D2 de 49.581 → 117.964 (×2,38)** — itens por
item, mesmo critério no antes e no depois (o "×2,68" e o "×2,14" das
versões anteriores misturavam denominadores de unidades/critérios
diferentes e estão descartados). O desenho adotado (SAL/ÉSTER
nos dois lados + D2 + faixa RELACIONADA) **continua sustentado** pela
evidência nova: **NOVA e RELACIONADA CRESCERAM (+80% e +49%)** — o desenho
entregaria mais, não menos. A queda de "atual" (−11%) vem da mudança de
distribuição do corpus (antes: muitos itens repetidos de 100-truncadas;
agora: listas reais, mais diversas) — o matcher atual acha MENOS do que se
achava, o que reforça o valor do gerador. Os números de 31/08 ficam como
"medição sobre corpus truncado"; **os valores finais do portão de ganho são
os de 01/09**.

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

**Q2b re-medida sobre o corpus corrigido (01/09/2026, T2.5.4):** 21.391
removidas (14,5% dos 147.968 — volume absoluto maior, proporção menor).
Amostra 20: **todas exames legítimos (DOSAGEM DE..., PESQUISA DE ANTICORPOS,
EXAME...), nenhum medicamento derrubado**. `pncp_cruzamentos` (não-vazias):
0 removidas; `pncp_prospeccao`: 34 (3,3% — só itens "sem itens"). A regra de
exclusão **segue segura** — o padrão da amostra do removido foi mantido.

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

### 2.10 Teto de 100 itens: a lista de produtos vem truncada em silêncio
**Impacto: CRÍTICO. Esforço: baixo. Descoberto em 01/09/2026. CORRIGIDO na Onda 2.5.**

`PNCPClient._listar_itens_http` — e também `listar_atas` — pedem
`params={"pagina": 1, "tamanhoPagina": 100}` e **nunca paginam**. Toda
contratação com mais de 100 itens é cortada no centésimo, sem erro, sem log e
sem flag de truncamento. É o mesmo modo de falha do `data` vs
`contratacoesPublicacao` do Captur, e o **mesmo defeito que a T1.4 já corrigiu
uma vez** na `buscar_em_aberto` (teto de 200 por molécula) — só que aqui ele
sobreviveu, num caminho diferente.

A assinatura da truncagem é estatística: distribuição natural de tamanho de
lista não tem teto exato. Medido em `pncp_itens_cache`
(`scripts/medicoes/medir_itens_truncados.py`, 01/09/2026):

| | |
|---|---|
| Contratações no cache | 1.413 |
| Listas **acima** de 100 itens | **0** |
| Listas com **exatamente** 100 itens | **403 (28,5%)** |
| Órgãos distintos afetados | 331 |
| Itens no corpus | 63.288 |
| Itens vindos de lista truncada | **40.300 (63,7% do corpus)** |
| Truncadas tratadas como imutáveis pelo TTL | **403 (todas)** |

Nenhuma lista passa de 100 e 403 param exatamente ali: 100 não é dado, é o
limite do parâmetro.

**Por que é pior do que parece:**

1. **Atinge exatamente o alvo mais valioso.** Quem tem mais de 100 itens é o
   edital grande de registro de preços de medicamento. Item 101 em diante é
   invisível para o casamento — e a molécula que interessa pode estar lá.
2. **O cache congelou o defeito.** As 403 estão com `encerramento_proposta`
   vazio, então `_provedor_itens` as trata como **imutáveis e nunca revalida**
   (§2.3). A T2.1, que é um ganho real, virou o freezer da truncagem: corrigir
   o cliente não conserta o passado sem invalidação explícita.
3. **Contamina a medição da §2.5.** As 55.048 descrições do corpus de recall
   vieram deste cache. Os números de NOVA (4.451) e RELACIONADA (339) estão
   subestimados por um fator desconhecido, e o portão de ganho não pode ser
   fechado antes de re-medir.
4. **O canário da §2.7 não pega.** Ele prova que a BUSCA devolve resultado, não
   que a LISTA DE ITENS está completa. São dois contratos diferentes; só um
   está vigiado.

**Correção:** ver Onda 2.5 na seção 3. A regra de método que fica é maior que o
bug: **nunca aceitar como completa uma coleção cujo tamanho é exatamente igual
ao `tamanhoPagina` pedido** — vale para itens, atas, resultados e qualquer
coleção futura.

**Validado ao vivo em 01/09/2026 (chave truncada `05461142000170-2026-52`):**

| Pergunta | `/itens` | `/atas` |
|---|---|---|
| `pagina=2` devolve itens? | **SIM** (p1=100 → p2=45) | **400** fora do total (sinal de fim) |
| `tamanhoPagina` > 100? | **SIM** — aceita até 5000; devolve no máx. o total real (145 idênticos em 200/500/1000/2000/5000) | SIM — aceita 1000; devolve 1 (total real) |
| Total na resposta? | **NÃO** — lista pura (parada por página menor que a pedida) | **SIM** — `totalRegistros`/`totalPaginas` (parada por total) |

**Correção (Onda 2.5):** `coletar_paginado` — laço de páginas com
`tamanhoPagina=500` (5000 aceito; 500 conservador) + teto de páginas
configurável (`ITENS_MAX_PAGINAS=10`) + flag de truncamento. A guarda de
método vale para toda coleção futura: **lista com tamanho igual ao
`tamanhoPagina` pedido nunca é tratada como completa**. Cache: marcação
`suspeita_truncagem` (nunca DELETE) — linha marcada deixa de ser imutável
até a recoleta com sucesso (`scripts/recoletar_truncados.py`). Canário de
completude por rodada (>5% no teto → `logger.error` + `app_meta` + badge).

**Medido antes × depois** (`medir_itens_truncados.py`, cópia do banco real,
01/09/2026 — recoleta real das 403 chaves, 0 falhas):

| Métrica | ANTES | DEPOIS |
|---|---|---|
| Listas acima de 100 | 0 | **400** |
| Listas exatamente em 100 | 403 (28,5%) | 3 (0,2% — tamanho real) |
| Maior lista | 100 | **3.704** |
| Itens no corpus | 63.288 | **147.968** (×2,34) |
| Itens de lista truncada | 40.300 (63,7%) | 300 (0,2%) |
| Veredito | TRUNCAGEM CONFIRMADA | **SEM TRUNCAGEM** |

A ordem de grandeza do vazamento: 40 mil itens invisíveis (2,3× o que se
achava que existia). Com o teto real (500), 55 listas passam de 500 (maior
3.704) e **0** ficam exatamente nele.

**Regra de método que a Onda 2.5 deixou para trás (02/09/2026, Onda 2.6):**
a truncagem ensinou que **"não vi" ≠ "não existe"** (lá era o item 101). O
`_persistir` tinha um segundo lugar com o mesmo defeito: o `DELETE` por par
apagava **qualquer** linha que não voltasse numa varredura — inclusive as que
a busca nem olhou. A varredura cobre a janela `[hoje−365, hoje]` (pedida com
`dataInclusao` de `inicio` **inclusive**, mas a linha com `data = inicio` já
saiu da janela na rodada seguinte). Medido no banco real: **107 achados**
(1 ABERTO, 41 CONCORRENTE, 50 INDEFINIDO, 15 NOSSO — todos com `visto=1`, o
mais antigo de 2024-08-22) têm `data_publicacao` fora dessa janela. Numa
revarredura legítima a busca volta vazia para eles e o DELETE por par os
apagaria — os 41 de CONCORRENTE são **irrecuperáveis** (o edital saiu da
janela; revarrer não os traz de volta). Regra corrigida: **uma linha só pode
ser apagada por uma varredura cuja janela a cobriu** — `data_publicacao`
estritamente depois do `inicio` da varredura. Fora da janela (ou sem data),
a linha permanece, e o par não ganha sentinela `SEM_REGISTRO` ao lado dela.
A linha-sentinela (`numero_controle=''`, "varrido e nada" da varredura
anterior) continua substituível — ela registra uma varredura antiga, não um
achado. Achado dentro da janela que não volta continua sendo removido
(caducou de verdade). Conserto com teste (Onda 2.6, T2.6.0 caso 3) e
verificação na cópia do banco real: os 107 permanecem intactos com
`visto`/`primeira_vez_em`, sem sentinela nova ao lado.

### 2.11 Segunda fonte: existe um eixo de CÓDIGO que não viola o PRINCÍPIO
**Impacto: alto. Esforço: médio. Levantado em 01/09/2026 sobre a Swagger real.**

A §2.6 propôs o Compras.gov.br como failover. A leitura da especificação
(`https://dadosabertos.compras.gov.br/v3/api-docs`) mostra que ele é mais do
que isso — e, importante, **sem repetir o erro da §2.2 e da §2.8**. Naqueles
dois, o defeito era tirar a molécula do `q` e trazer o trabalho de filtragem
para o nosso lado. Aqui o filtro é **do servidor, por código exato**:

| Endpoint | Parâmetros que importam | Para que serve aqui |
|---|---|---|
| `/modulo-contratacoes/2_consultarItensContratacoes_PNCP_14133` | `codItemCatalogo`, `codigoPdm`, `codigoClasse`, `codigoGrupo`, `materialOuServico`, `temResultado`, `orgaoEntidadeCnpj`; obrigatórios `dataInclusaoPncpInicial`/`Final` | devolve **itens**, já filtrados no servidor. `codigoClasse=6505` = todos os itens de medicamento do país na janela |
| `/modulo-contratacoes/3_consultarResultadoItensContratacoes_PNCP_14133` | `niFornecedor`, faixas de valor homologado, janela de `dataResultadoPncp` | vencedor e preço em LOTE (hoje custa 1–2 requisições por item) e monitoramento de concorrente |
| `/modulo-material/4_consultarItemMaterial` e `3_consultarPdmMaterial` | `descricaoItem`, `codigoClasse`, `codigoPdm` | o catálogo CATMAT baixável |
| `/modulo-arp/2_consultarARPItem` | `codigoItem` (CATMAT), `codigoPdm` | ARP por código |
| `/modulo-pgc/2_consultarPgcDetalheCatalogo` | `anoPcaProjetoCompra`, `tipo`, `codigo` — **sem CNPJ** | PCA por código de catálogo; ressuscita o `pca_service` |

**O número que muda o desenho da §2.5:** medicamento no CATMAT é **grupo 65,
classe 6505 ("Drogas e medicamentos")**. O PDM (Padrão Descritivo de
Material) **é o princípio ativo canônico do governo** — candidato a tabela de
sinônimos da §2.5 já curada por terceiro, pequena o bastante para caber
inteira no banco e atualizável mensalmente.

> **CORREÇÃO (02/09/2026, medido ao vivo na Onda 3 — a API ganha, R1).** Os
> volumes acima vinham da literatura e estão **desatualizados**: a classe
> 6505 tem **12.372 itens** (não ~5.788) e **1.892 PDMs** (não ~1.430). Mais
> do que dobrar o volume não muda a conclusão desta seção, mas muda o custo:
> **25 requisições** para os itens, não ~12. Outros quatro pontos do contrato
> divergiram do que se supunha — teto real de `tamanhoPagina` (1000 devolve
> HTTP 400), mínimo não documentado (5 devolve HTTP 400), fim de coleção como
> **HTTP 200 com lista vazia** (e não 400, como no `/atas`) e contagem que
> **oscila entre chamadas**. Detalhe em `docs/historico/ONDA3_RESUMO.md`.
>
> Dois números novos que o desenho passou a levar em conta: **`statusItem=true`
> devolve 6.736 dos 12.372** (há ~5,6 mil itens inativos) e `statusPdm=true`,
> **1.582 dos 1.892**. É entre os inativos que mora o lixo de catálogo
> (`BEZAFIBRATO INATIVO TEM OUTRO`, `MATERIAL FARMACOLOGICO`, `SORO`), que
> precisa ser **contado e descontado do denominador** antes de qualquer conta
> de cobertura — senão o catálogo parece pior do que é e o portão reprova por
> lixo, não por mérito.

**Ressalva que impede o entusiasmo virar erro.** A literatura sobre o CATMAT
para medicamentos é dura: só **61%** dos registros trazem forma farmacêutica,
**5%** trazem características opcionais e **29%** das combinações não trazem
composição. Somado ao nosso próprio dado (`catalogoCodigoItem` preenchido em
0,4% dos itens pelo caminho do PNCP, §2.5), a conclusão é firme: **o CATMAT é
ganho de precisão e um segundo caminho de descoberta, nunca substituto do
casamento por texto.** Quem propuser trocar texto por código está repetindo a
§2.2 com outra roupa — releia o PRINCÍPIO no topo.

**Prática de terceiros confirmada (01/09/2026):** coletores públicos do PNCP
(ex.: o ator Apify `joaosbp/licitacoes-pncp-br`) documentam a API como
"instável e lenta" — HTTP 500 e latências de 30–60s frequentes — e mitigam com
retry + backoff exponencial e degradação para resultado parcial. Nosso
`PNCPClient` já faz isso (`Retry(total=3, backoff_factor=0.8,
status_forcelist=(429,500,502,503,504), respect_retry_after_header=True)`).
**Este ponto está coberto e não precisa de trabalho.**

---

## 3. Plano em ondas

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

### Onda 2.5 — a correção do vazamento ✅ (concluída em 01/09/2026)
**T2.5.1** ✅ Paginação real de `listar_itens` e `listar_atas` (2.10), via
`coletar_paginado` (`tamanhoPagina=500`, teto de páginas, flag de truncamento).
A guarda de método: coleção com tamanho igual ao `tamanhoPagina` pedido nunca é
tratada como completa. Validado ao vivo em 01/09/2026.
**T2.5.2** ✅ Invalidação por marcação (`suspeita_truncagem`) e recoleta das
403 chaves truncadas do `pncp_itens_cache` (2.10) — `scripts/recoletar_truncados.py`
com `--limite` e flag. Medido antes × depois na cópia (2.10): 0 → 400 listas
acima de 100, corpus 63.288 → 147.968.
**T2.5.3** ✅ Canário de completude, irmão do canário da §2.7: >5% das listas
de uma rodada no teto → `logger.error` + `app_meta` (`pncp_completude_estado`)
+ badge na tela. Falha transitória NÃO fica cacheada (lição do B5).
**T2.5.4** ✅ Re-medição de recall da §2.5 sobre o corpus corrigido — ver a
tabela na §2.5 (CANDIDATOS 65.389 → 142.541). A rota HTTP de recoleta fica de
fora por decisão (CLI apenas); se a recoleta virar recorrente, nasce ali.

### Onda 3 — recall e resiliência (redesenhada em 01/09/2026 com a §2.11)
**T3.1** ✅ (02/09/2026) Catálogo CATMAT classe 6505 em tabela local
(`catmat_itens`, `catmat_pdm`): **12.372 itens e 1.892 PDMs**, não ~5.800 —
ver a correção na §2.11. Carga idempotente atrás de kill-switch, 29
requisições, guarda de paginação da Onda 2.5 reutilizada, e **ausência
marcada, nunca apagada**: só carga íntegra (classe inteira, sem filtro, sem
truncar) tem licença para marcar `ausente_em`. Detalhe em
`docs/historico/ONDA3_RESUMO.md`.
**T3.2** ❌ **ACHADO NEGATIVO** (02/09/2026) — o PDM **não serve** como fonte
de sinônimos. Medido com `scripts/medicoes/medir_catmat_pdm.py` sobre o catálogo real:
**Portão 1 (cobertura) passou** — 65,9% do vocabulário casa com um PDM (44,8%
exato + 21,0% só após a normalização de sal da §2.5; sem essa normalização a
cobertura seria 44,8% e o portão teria reprovado por grafia, não por mérito).
**Portão 2 (sinônimo de verdade) REPROVOU** — só 3,4% dos pares (30 de 872)
trazem grafia que o matcher estrito de hoje não reconheceria; 96,6% o
catálogo apenas confirma. Portão 1 alto com Portão 2 baixo = o CATMAT
concorda conosco, e concordância não move número. **Portão 3 não foi
executado**, de propósito. **Nenhuma tabela de sinônimos foi criada.**
As 30 exceções são todas do mesmo tipo (o PDM traz a base nua onde nós
carregamos o sal: `CLORIDRATO DE VENLAFAXINA` → `VENLAFAXINA`) — isto é, são
um subconjunto do que a regra desta §2.5 já resolve sozinha. Ver
`docs/historico/ONDA3_RESUMO.md`.

> **O achado que a medição revelou de lambuja, e que vale mais que o
> veredito: a regra desta §2.5 NUNCA FOI PARA PRODUÇÃO.** Não há uma
> ocorrência de `SAL_RADICAIS`, `base_lista`, `_contiguo` ou `RELACIONADA` em
> `services/` ou `web/backend/`; o matcher em uso é só o `bate_algum_grupo`
> estrito. As 8.022 linhas NOVA e 505 RELACIONADAS medidas aqui continuam
> sendo ganho **medido e não colhido** — a zero requisição de API e sem
> catálogo externo. A Onda 3 foi procurar fora um recall que já está
> quantificado dentro. **A próxima onda de recall é implementar esta seção,
> não construir tabela de sinônimos.**
>
> **MAS NÃO COMO ESTÁ (medido em 03/09/2026).** A régua descarta todo token
> com menos de 6 caracteres (`MIN_TOKEN`). O corte é deliberado — sem ele
> "AGUA" e "VIRUS" casariam meio mundo — mas apaga junto o que separa
> produtos de uma mesma família. Sobre o vocabulário real: **30 bases, 72
> entradas, 5,5%** ficam indistinguíveis, e cerca de metade é confusão de
> PRODUTO, não de grafia: `FATOR IX` × `FATOR VIII` × `FATOR XIII DE
> COAGULACAO` (e "FATOR", com 5 letras, também cai — a base é só
> `COAGULACAO`), `ALFA-AGALSIDASE` × `BETA-AGALSIDASE`, `ALFAINTERFERONA 2A`
> × `2B`, `VACINA BCG` × `HPV - VACINA` × `VAQTA - VACINA`, `SULFADIAZINA` ×
> `SULFADIAZINA DE PRATA`. São hemoderivados, interferonas, imunoglobulinas
> e vacinas — a faixa de maior valor por unidade. Um falso NOVA aí anuncia
> edital do FATOR VIII quando o edital é de FATOR IX.
> A lista completa sai de `scripts/medicoes/auditar_min_token.py`. Baixar o
> `MIN_TOKEN` não resolve (traz de volta o que ele impede): o caminho
> provável é uma regra de discriminador curto — sufixo alfanumérico, prefixo
> grego, par MAIOR/MENOR — exigindo igualdade quando os dois lados o tiverem.
> **Tratar isso é parte do escopo da onda de implementação, não um detalhe.**
**T3.3** — Segundo eixo por CÓDIGO (`2_consultarItensContratacoes`,
`codigoClasse=6505` + janela + `codItemCatalogo` dos nossos PDMs), como fonte
COMPLEMENTAR atrás de kill-switch (R9), nunca substituindo a `/api/search/`.
**Portão de aceite:** quantos achados este eixo traz que a `/search/` não
trouxe, no mesmo período? Perto de zero → mata-se a T3.3 e escreve-se mais um
achado negativo. Alto → ganhamos de quebra o failover que a §2.6 pedia.
**T3.4** — Vencedor e preço homologado em lote
(`3_consultarResultadoItensContratacoes`), no lugar de 1–2 requisições por item.
Ganho de custo puro, sem risco de recall.
**T3.5** — PCA por código de catálogo (`2_consultarPgcDetalheCatalogo`), usando
os códigos da T3.1: módulo morto (2 linhas) virando sinal antecipado, sem
enumerar CNPJ.
**T3.6** — Monitor de concorrente por `niFornecedor` sobre a T3.4. Capacidade
nova; depende só da T3.4 estar de pé.

**Ordem de prioridade se só der para fazer três coisas:** T2.5.1 + T2.5.2 (o
vazamento — 63,7% do corpus está comprometido), T3.1 + T3.2 (o catálogo, que é
barato e destrava o resto) e T3.4 (corte de custo sem risco de recall). A
prioridade anterior (2.1, 2.7, 2.3) foi **integralmente entregue** nas Ondas 1
e 2.

---

## 4. O que precisa ser validado ao vivo antes de implementar

Esta análise foi feita sem acesso de rede às APIs. Confirmar contra a API real,
e anotar a data da validação no código, como o `pncp_api.py` já faz:

- ✅ **PRIORIDADE 1 (§2.10)** — `/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens`
  e `/atas` — **validado em 01/09/2026** (chave `05461142000170-2026-52`);
  resultado na §2.10. `/itens`: lista pura sem totais, `pagina=2` funciona,
  `tamanhoPagina` aceita 5000; `/atas`: dict com `totalRegistros`/`totalPaginas`,
  400 fora do total = fim de coleção.
- 🔴 **PRIORIDADE 2 (§2.11)** — `dadosabertos.compras.gov.br`: confirmar
  `codigoClasse=6505` em `2_consultarItensContratacoes_PNCP_14133`, o
  `tamanhoPagina` máximo real (a Swagger diz 500) e o volume devolvido numa
  janela de 1 dia. Confirmar também que `2_consultarPgcDetalheCatalogo` aceita
  `tipo`+`codigo` sem CNPJ do órgão.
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
- **Especificação OpenAPI do Compras.gov.br** (fonte dos parâmetros da §2.11) —
  https://dadosabertos.compras.gov.br/v3/api-docs
- Manual do Usuário da API do Compras.gov.br (v2.0, fev/26) —
  https://www.gov.br/compras/pt-br/acesso-a-informacao/manuais/manual-dados-abertos/manual-api-compras.pdf
- Guia "Aquisição de medicamentos: padrões descritivos" (Transparência Brasil) —
  estrutura PDM, grupo 65 / classe 6505 —
  https://backend.transparencia.org.br/wp-content/uploads/2025/09/guia_aquisiodemedicamentosmedicamentostransparentes.pdf
- INAFF — "Aquisição de medicamentos: desafios da utilização do CATMAT nas
  compras públicas" (incompletude do catálogo: 61% / 5% / 29%) —
  https://www.inaff.org.br/noticias/o-artigo-aquisicao-de-medicamentos-desafios-da-utilizacao-do-catalogo-de-materiais-catmat-nas-compras-publicas-integra-a-edicao-de-abril-junho-de-2026/
- GestGov/NELCA — identificar contratações por CATMAT via dados abertos —
  https://gestgov.discourse.group/t/como-usar-a-api-de-dados-abertos-para-identificar-contratacoes-de-um-catmat-especifico/31856
