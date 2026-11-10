# PNCP — Onda 3 (parte 1): catálogo CATMAT e a régua para medir o PDM

Título do merge: `PNCP — Onda 3: catálogo CATMAT local (T3.1) + portões de decisão (T3.2)`

> **ESTADO: T3.1 ENTREGUE E VALIDADA EM CAMPO. T3.2 RODADA — ACHADO NEGATIVO.**
> A carga rodou no dia 02/09/2026 contra a API real: 12.372 itens e 1.892
> PDMs, íntegra, 0% de desvio. O Portão 1 passou com folga (65,9%). **O
> Portão 2 reprovou (3,4%) e a onda parou ali**, como projetado. Não existe
> tabela de sinônimos, e não deve existir. O Portão 3 não rodou — seguir com
> o portão anterior em vermelho é o anti-padrão nomeado na §6 do prompt.
> O veredito e o que ele redireciona estão na seção "Resultado" abaixo.

---

## O que mudou

| Arquivo | O quê |
|---|---|
| `database.py` | tabelas `catmat_itens` e `catmat_pdm` no `init_db` (R5), com `visto_em`/`ausente_em` e índices |
| `services/catmat_service.py` | **novo** — cliente do Compras.gov.br, carga idempotente, kill-switch, regra da ausência, lista de exclusão do lixo de catálogo |
| `services/molecula_norm.py` | **novo** — a normalização da §2.5 extraída para definição única (R4) |
| `scripts/medicoes/carregar_catmat.py` | **novo** — CLI da carga, no padrão do `recoletar_truncados.py` |
| `scripts/medicoes/medir_catmat_pdm.py` | **novo** — os três portões, com parada em cada um |
| `scripts/medicoes/medir_ganho_25.py`, `scripts/medicoes/medir_recall_25.py` | passam a importar a normalização em vez de redefini-la; **saída idêntica, provada** |
| `tests/test_catmat.py`, `tests/test_molecula_norm.py`, `tests/fixtures/catmat/` | **novos** — 26 testes, nenhum com rede |

Nenhum arquivo da Onda 2.6 foi tocado (`services/pncp_service.py`,
`services/prospeccao_service.py`, `scripts/revarrer_prospeccao.py`,
`tests/test_prospeccao_aborto.py`, `tests/test_pncp_revarredura.py`).

**Suíte: 299 passando, 25 puladas, 0 falhas.**

---

## Validação ao vivo (§4 do prompt) — 02/09/2026

Contra `https://dadosabertos.compras.gov.br`. **Cinco divergências em relação
ao que o prompt supunha — em três delas a API contraria a documentação
oficial** (R1: a API ganha).

| # | O que se supunha | O que a API faz |
|---|---|---|
| 1 | `tamanhoPagina` até 500, mínimo livre | **mínimo não documentado**: 5 → HTTP 400, 10 funciona. **1000 → HTTP 400**: o teto de 500 é real |
| 2 | fim de coleção como no `/atas` (HTTP 400) | **HTTP 200 com `resultado` vazio** e `paginasRestantes = 0`. É o oposto |
| 3 | ~5.788 itens e ~1.430 PDMs (literatura) | **12.372 itens** e **1.892 PDMs** — a literatura está desatualizada, e o custo dobra: 25 requisições, não 12 |
| 4 | contagem estável | **oscila** entre chamadas (12.372 e 12.359 com segundos de diferença) |
| 5 | envelope `data`/`items` | `resultado` + `totalRegistros` + `totalPaginas` + `paginasRestantes` |

Achados novos que mudam o desenho:

- **`statusItem=true` devolve 6.736 dos 12.372** — há ~5,6 mil itens inativos
  na classe. E `statusPdm=true` devolve 1.582 dos 1.892 (310 PDMs inativos).
  A carga traz ATIVOS E INATIVOS: item inativo hoje ainda aparece em edital
  antigo, e é entre os inativos que mora o lixo de catálogo que o Portão 1
  precisa **contar** antes de calcular qualquer percentual.
- **`3_consultarPdmMaterial` não tem `descricaoPdm`.** O nome do padrão
  descritivo é o próprio `nomePdm` — o mesmo campo que já vem no item. As
  duas cargas se justificam mesmo assim: só o endpoint de PDM traz
  `statusPdm`, e ele lista PDMs que não têm item.
- **`nomePdm` escreve o sal DEPOIS do nome** (`METFORMINA CLORIDRATO`,
  `DOXAZOSINA MESILATO`) enquanto o nosso vocabulário escreve antes
  (`CLORIDRATO DE METFORMINA`). É exatamente o caso que a §2.5 tratou — daí
  a R4 ser obrigatória, não opcional.
- **Rate limit: NÃO medido.** O canal disponível na sessão tinha cache de 15
  minutos e não permitia medir cadência. A sessão HTTP nasce com
  retry/backoff por precaução, e isto está escrito como precaução, não como
  medição.

### Nota de método sobre o canal
A validação foi feita por um canal cuja fidelidade **quebra com volume**: a
200 registros a resposta declara um tamanho e entrega outro. A saída foi
pedir só os **escalares do envelope** (`totalRegistros`, `totalPaginas`,
`paginasRestantes`) e consultar a **última** página, que é pequena — nunca
contar linhas. Um checksum que mente é pior que checksum nenhum, e é
justamente esse o motivo de a carga real não passar por esse canal.

---

## T3.1 — a carga

**Custo:** 25 requisições (itens) + 4 (PDMs) = **29**. Teto da R7: ~50.

**Paginação (R8):** reutiliza `coletar_paginado` do
`COMPRAS/monitor_pncp/pncp_api.py` — a mesma guarda da Onda 2.5, sem cópia e
sem alteração. Se o import falhar, **a carga recusa rodar**: paginar sem a
guarda é o que produziu o item 101, e este era o segundo lugar do projeto
onde o bug podia nascer.

**Kill-switch (R6):** `app_meta.catmat_carga_ativa` ou a variável
`CATMAT_CARGA_ATIVA`. Sem ela a carga recusa — verificado por teste.

### A regra da ausência (R11 + silêncio da fonte)

Nenhum caminho executa DELETE. Toda carga carimba `visto_em` no que
enxergou. **Só uma carga íntegra** — classe inteira, sem `--limite`, sem
`--ativo`, sem truncar, e com resultado não-vazio — pode carimbar
`ausente_em` no que não viu. Item que reaparece tem a marca zerada.

Os quatro casos que a R11 exige estão em teste, cada um carregando **duas
vezes** sobre catálogo já populado:

| Caso | Comportamento provado |
|---|---|
| linha alterada à mão | a segunda carga sobrescreve — a API ganha (R1) |
| item some do payload, carga **íntegra** | `ausente_em` marcado, linha **permanece** no banco |
| item some do payload, carga **parcial** (`--limite`) | **nada é marcado** |
| item some, carga com `--ativo` | **nada é marcado** — o filtro de status é a outra forma de olhar só um pedaço |
| item reaparece | `ausente_em` volta a NULL |
| a fonte devolve **vazio** (rede fora) | `ok=False`, nada gravado, **nenhuma ausência marcada** |

Os três últimos são o ponto. Uma carga que marcasse ausência sem ter olhado
a classe inteira seria o **dia 366** com outra roupa; e a que tratasse uma
coleta vazia como "íntegra" marcaria as 12 mil linhas de uma vez — a mesma
família do canário do **minuto 31**.

### Dois defeitos achados pela própria suíte (02/09/2026)

1. **Carimbo com precisão de segundo.** `visto_em` é a *identidade* da
   carga, não só a hora dela: `marcar_ausentes` marca o que não tem este
   carimbo. Com precisão de segundo, duas cargas seguidas compartilhavam o
   carimbo e a segunda concluía que já vira tudo — marcando **zero**
   ausência e escondendo a regra que o módulo existe para cumprir. Corrigido
   com microssegundos e comparação por identidade (`<>`), não por ordem.
2. **Página vazia no meio da coleção.** Vazio com `paginasRestantes > 0` não
   é fim, é buraco — hoje trunca e, portanto, não marca ausência. Sem essa
   distinção um soluço da API viraria uma "carga íntegra" com metade dos
   itens.

---

## R4 — a normalização passou a ter uma definição só

O critério da §2.5 (radicais de sal, base contígua, genéricos, sinal
positivo) vivia **duplicado** em `medir_ganho_25.py` e `medir_recall_25.py`.
A Onda 3 precisava do mesmo critério para medir o CATMAT: seriam três
cópias, e a próxima onda que editasse uma delas quebraria a comparabilidade
dos números **sem que nada avisasse**.

Extraído para `services/molecula_norm.py`. A refatoração foi provada em dois
níveis, porque "eu conferi" não é prova:

1. **Função a função**, confrontando a implementação original (carregada das
   cópias pristinas dos scripts) com a nova, sobre **1.316 entradas do
   vocabulário e 56.024 descrições reais** do cache: **~1,08 milhão de
   comparações, ZERO divergência**.
2. **Ponta a ponta**, rodando os dois scripts antes e depois sobre o mesmo
   banco: **todos os contadores idênticos**.

> **CORREÇÃO (03/09/2026).** A primeira versão deste documento dizia "saída
> byte a byte idêntica". Era verdade naquela execução e **não era uma
> propriedade do script** — a varredura descobriu que o
> `medir_recall_25.py` nunca foi reprodutível entre processos (ver a seção
> "Varredura" abaixo). Os contadores sempre bateram; a amostra impressa,
> não. A afirmação forte foi substituída pela que se sustenta.

A extração também revelou algo que a duplicação escondia: os dois scripts
tinham **duas noções diferentes de "diagnóstico"** — a do recall é curta e
casa por `ident` (exclui a descrição do corpus); a do ganho é longa e casa
por fronteira de palavra (é desempate, onde um falso positivo apagaria
achado real). No módulo elas ficam lado a lado, com nomes distintos e o
motivo escrito.

---

## T3.2 — os três portões

`scripts/medicoes/medir_catmat_pdm.py`. **Medição pura**: não cria tabela, não toca no
matcher, não grava nada. Rodado em 02/09/2026 sobre o catálogo real.

### A carga, verificada em campo

```
itens: recebidos=12372 novos=12372 truncado=False integra=True marcados_ausentes=0
pdms : recebidos=1892  novos=1892  truncado=False integra=True marcados_ausentes=0
integridade: 12372 itens (0.0% de desvio dos 12.372 medidos em 02/09/2026)
```

A contagem bateu exatamente com a validação de contrato feita horas antes,
por outro canal e outra máquina. As 25+4 requisições previstas se
confirmaram.

### Portão 1 — COBERTURA: **APROVADO, 65,9%**

| Faixa | Entradas | % |
|---|---|---|
| casamento EXATO | 586 | 44,8% |
| casamento PÓS-NORMALIZAÇÃO (§2.5) | 275 | 21,0% |
| SEM casamento | 446 | 34,1% |
| **cobertura** | **861 / 1.307** | **65,9%** |

**A R4 pagou sozinha o preço de ter sido escrita.** Os 275 casamentos da
segunda faixa só existem porque a normalização remove o sal dos dois lados:
`FENITOINA` × `FENITOÍNA SÓDICA`, `MESILATO DE DESFERROXAMINA` ×
`DESFERROXAMINA MESILATO`, `ACETATO DE GANIRRELIX` × `GANIRRELIX`. Sem ela a
cobertura teria sido 44,8% — **abaixo do piso de 50%, e o Portão 1 teria
reprovado**. A onda teria terminado com o veredito errado: "o CATMAT não
casa com o nosso vocabulário", quando o que não casava era a grafia do sal.

**Lixo de catálogo: 12 PDMs (0,6%)**, descontados do denominador antes da
conta. Além dos já conhecidos, a carga revelou dois que ninguém tinha visto:
`FITOTERÁPICO ( NÃO USAR)` e `LUMIRACOXIBE -REGISTRO ANVISA CANCELADO POR
PERIGO`. O catálogo federal escreve o motivo da desativação dentro do nome
do princípio ativo.

**Os 34,1% sem casamento não são "o CATMAT não tem".** A amostra de 20
mostra três famílias distintas, e nenhuma delas é ausência simples:
- **combinações com `;` ou `+`** (`SULFAMETOXAZOL + TRIMETOPRIMA`,
  `CLORIDRATO DE METFORMINA;SAXAGLIPTINA`, `TENOFOVIR DESOPROXILA +
  ENTRICITABINA`) — o CATMAT quase certamente tem esses produtos, com outra
  sintaxe de combinação. É incompatibilidade de notação, não ausência;
- **vacinas e hemoderivados** (`VARIVAX - VACINA`, `VACINA PAPILOMAVIRUS
  HUMANO 6, 11, 16 E 18`, os rearranjos de rotavírus, os fatores de
  coagulação) — nome longo e descritivo dos dois lados, que nenhuma
  normalização de sal aproxima;
- **fitoterápicos** (`AROEIRA (SCHINUS TEREBINTHIFOLIA RADDI)`, `GUACO
  (MIKANIA GLOMERATA SPRENG.)`, `ISOFLAVONA-DE-SOJA`) — nome popular +
  binômio latino.

Isso é insumo para outra coisa, não para esta onda: **o denominador da §2.5
tem uma faixa de combinações que a régua atual não trata**, e é onde uma
medição futura tem chance de achar recall.

### Portão 2 — SINÔNIMO DE VERDADE: **REPROVADO, 3,4%**

| | Pares | % |
|---|---|---|
| grafia que JÁ tínhamos | 842 | 96,6% |
| grafia NOVA | 30 | 3,4% |

Piso do portão: 10%. **A onda parou aqui.**

O Portão 1 alto com o Portão 2 baixo é exatamente o caso que o portão foi
escrito para pegar: **o CATMAT concorda conosco, e concordância não move
número nenhum.** Em 96,6% dos pares o `nomePdm` é uma string que o matcher
estrito de hoje já reconheceria a partir do nosso próprio vocabulário.

E as 30 exceções têm todas a mesma forma — o PDM traz a **base nua** onde
nós carregamos a forma salina: `CLORIDRATO DE VENLAFAXINA` → `VENLAFAXINA`,
`MESILATO DE OSIMERTINIBE` → `OSIMERTINIBE`, `SULFATO DE POLIMIXINA B` →
`POLIMIXINA B`, `MEROPENEM TRI-HIDRATADO` → `MEROPENEM`. São sinônimos
legítimos. Mas são **o mesmo fenômeno que a §2.5 já mediu e já sabe
resolver sem catálogo nenhum**: remover o sal dos dois lados.

## Resultado: o que esta onda descobriu

**O CATMAT não serve como fonte de sinônimos de princípio ativo.** Não por
estar incompleto — ele cobre 65,9% do nosso vocabulário, mais do que o
esperado. Não serve porque **o que ele acrescenta, nós já temos**, e o
pouco que ele acrescenta de fato é um subconjunto de um conserto já medido.

E aqui está o achado que vale mais que o veredito:

> **A regra da §2.5 nunca foi para produção.** Buscando por
> `SAL_RADICAIS`, `base_lista`, `_contiguo` e `RELACIONADA` em `services/` e
> `web/backend/`, não há uma ocorrência. O matcher que roda hoje é só o
> `bate_algum_grupo` estrito (3 chamadas, em `pncp_service.py` e
> `prospeccao_service.py`). A §2.5 foi medida — 8.022 linhas NOVA e 505
> RELACIONADA sobre o corpus corrigido — e o desenho foi adotado no papel,
> mas o código continua o de antes.

Ou seja: a Onda 3 foi procurar num catálogo externo, a 29 requisições de
API e duas tabelas novas, um recall que **já está medido em 8.022 linhas,
custa zero requisição, e só depende de implementar o que a §2.5 decidiu.**
As 30 grafias que o CATMAT traria são um pedaço pequeno desse mesmo bolo.

**Recomendação:** a próxima onda de recall é implementar a §2.5 em
produção, não construir tabela de sinônimos. O portão 2 não disse "não há
recall a ganhar" — disse "não é aqui que ele está".

### O que sobrevive da onda

A **T3.1 continua valendo por si**, e o prompt já previa isso: o catálogo
local não depende do Portão 2 para servir à **T3.3** (segundo eixo por
código — `codigoClasse=6505` + `codItemCatalogo`) e à **T3.5** (PCA por
código de catálogo, que ressuscita o `pca_service` morto). Os 12.372 itens
com `codigoPdm`, NCM e status estão no banco, com carga idempotente e
atualizável.

E a `services/molecula_norm.py` deixou de ser detalhe de script: é a
definição única do critério, provada equivalente, pronta para quando a §2.5
for implementada.

## Como reproduzir (na máquina com rede)

```bat
python scripts\copiar_banco.py "C:\Users\PICHAU\t3.db"
python scripts\medicoes\carregar_catmat.py "C:\Users\PICHAU\t3.db" --ativar
python scripts\medicoes\medir_catmat_pdm.py "C:\Users\PICHAU\t3.db" --ate 2
```

Executado assim em 02/09/2026. A carga leva segundos; os portões 1 e 2
também. O Portão 3 (`sem --ate`) levaria 35-40 minutos e **não foi
executado**, porque o Portão 2 reprovou — a parada é o comportamento
correto, não uma pendência.

O container e a VM do Cowork não alcançam `dadosabertos.compras.gov.br`
(alcançam o PyPI — o egress é allowlist, não bloqueio). A carga só roda no
Windows; as medições rodam em qualquer lugar, offline, sobre a cópia.

## Varredura de revisão (03/09/2026)

Auditoria do que a própria onda entregou, pelo método da casa: confrontar o
código com o dado real em vez de reler. Quatro defeitos, sendo um deles
anterior à onda e mais grave que os outros três somados.

### 1. A amostra "seed 20260831" nunca foi reprodutível (PRÉ-EXISTENTE)

`scripts/medicoes/medir_recall_25.py` imprime 30 casos para rotulagem à mão e
anuncia a semente, o que promete reprodutibilidade. **Ele não a entrega.**
Três execuções do script *pristino*, sem nenhuma alteração, deram **duas
saídas distintas**; com `PYTHONHASHSEED=0`, estável.

A causa: a lista `candidatos` é montada iterando um `set` alimentado por
iteração sobre `set`s de **strings**, e a ordem de iteração de string
depende do hash seed, que muda a cada processo. A semente fixa do
`random.Random` sorteia sobre uma população cuja **ordem** varia.

Os contadores sempre estiveram certos — são independentes de ordem. O que
não se sustentava era a evidência: **rotular 30 casos à mão e re-rodar para
conferir devolvia outros 30.** Uma amostra que não se re-deriva não é
auditável, e a rotulagem à mão é o critério de aceite de metade dos portões
deste projeto.

Corrigido com `sorted()` no ponto em que o conjunto vira sequência.
Verificado: 3 execuções, 1 hash. Contadores inalterados.

**E o mesmo defeito estava no `medir_catmat_pdm.py`** — eu o repeti ao
escrever o Portão 2 em 02/09. Corrigido do mesmo modo e verificado igual.

### 2. A cegueira do MIN_TOKEN — e o que ela faz com a recomendação da onda

A régua da §2.5 descarta todo token com menos de 6 caracteres. O corte é
deliberado e está comentado no script: sem ele, "AGUA" e "VIRUS" casariam
meio mundo. **Ninguém tinha medido o que ele destrói junto.**

Medido sobre o vocabulário real (1.307 entradas): **30 bases, 72 entradas,
5,5% do vocabulário** ficam indistinguíveis para a régua. Metade é o mesmo
princípio ativo escrito de duas formas (`AMOXICILINA` ×
`AMOXICILINA TRI-HIDRATADA`) — colapsar ali é o comportamento desejado. A
outra metade é **confusão de produto**:

| Para a régua, é um produto só | Na prática |
|---|---|
| `FATOR IX` × `FATOR VIII` × `FATOR XIII DE COAGULACAO` | três hemoderivados distintos — e "FATOR" (5 letras) também cai no corte, a base é só `COAGULACAO` |
| `ALFA-AGALSIDASE` × `BETA-AGALSIDASE` | dois biológicos distintos para Fabry |
| `ALFAINTERFERONA 2A` × `2B` × `B` | interferonas diferentes |
| `VACINA BCG` × `HPV - VACINA` × `VAQTA - VACINA` | três vacinas sem parentesco |
| `IMUNOGLOBULINA ANTI-RHO (D)` × `IMUNOGLOBULINA G` | produtos diferentes |
| `SULFADIAZINA` × `SULFADIAZINA DE PRATA` | antibiótico oral × curativo de prata |

**Isto qualifica a recomendação desta onda.** Implementar a §2.5 continua
sendo o próximo passo certo — é o maior ganho de recall conhecido, medido
em 8.022 linhas, a custo zero de API. Mas implementá-la **como está**
produz casamento NOVA no produto errado, e as famílias afetadas são
hemoderivados, interferonas, imunoglobulinas e vacinas: justamente a faixa
de maior valor por unidade. Um falso NOVA aqui não é número levemente
inflado — é um alerta dizendo "apareceu edital do seu FATOR VIII" quando o
edital é de FATOR IX.

A régua **não foi alterada** (mudá-la quebraria a comparabilidade com tudo
o que a §2.5 publicou — R4). O que a varredura entrega é a medida e a
lista: `scripts/medicoes/auditar_min_token.py`, versionado, para a onda de
implementação começar com ela na mão. Baixar o MIN_TOKEN não serve —
traria de volta o problema que ele resolve. O caminho provável é uma regra
específica de discriminador curto (sufixo alfanumérico, prefixo grego, par
MAIOR/MENOR), exigindo igualdade quando os dois lados o tiverem.

O Portão 1 agora reporta a **exposição** do próprio número: quantas das
entradas cobertas estão numa base que outra entrada também ocupa.

### 3. `--limite 0` virava carga completa

`limite or CATMAT_MAX_PAGINAS` — zero é falsy, então caía no default. Pior
que baixar demais: a carga saía com `escopo_completo=True` e portanto **com
licença para marcar ausência**, a partir de um comando que pedia o
contrário. Agora recusa. Em teste.

### 4. Um padrão de lixo que nunca casava

`PDM_PADROES_LIXO` tinha `"NÃO USAR"` acentuado, comparado contra um nome já
normalizado (sem acento). Nunca casaria — cobertura aparente que não
existia. O caso real do catálogo, `FITOTERÁPICO ( NÃO USAR)`, era pego pela
entrada sem acento; a acentuada era código morto disfarçado de proteção.
Removida, e o caso real virou teste.

Também: um `import re` morto que a refatoração deixou em
`medir_recall_25.py` e um parâmetro nunca usado no Portão 3. Pyflakes limpo
nos arquivos da onda.

**Suíte: 306 passando, 25 puladas.**

## O que esta onda deliberadamente NÃO fez

- **Não criou a tabela de sinônimos.** O Portão 2 reprovou; construí-la
  assim mesmo seria o anti-padrão da §2.8 — tabela nova que não moveu
  número medido.
- **Não rodou o Portão 3.** Com o anterior em vermelho, medir o ganho
  projetado só serviria para procurar um número grande que justificasse
  seguir. É exatamente o "resultado promissor, vale seguir" que a §6 do
  prompt proíbe.
- Não mexeu no eixo da busca nem no matcher de produção (R2/R3).
- Não começou T3.3, T3.4, T3.5 nem T3.6.
- Não carregou outras classes do catálogo — só a 6505.
- **Não implementou a §2.5**, embora a medição aponte para lá. Isso é onda
  própria, com prompt próprio, e a decisão é do Luiz.

Este é o quarto achado negativo do projeto, depois da §2.2 (busca por
órgão), da §2.8 (ingestão nacional por data) e da faixa COMPONENTE da §2.5.
O padrão que se repete: a hipótese custava semanas de implementação e a
medição custou um dia.
