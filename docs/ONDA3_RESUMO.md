# PNCP — Onda 3 (parte 1): catálogo CATMAT e a régua para medir o PDM

Título do merge: `PNCP — Onda 3: catálogo CATMAT local (T3.1) + portões de decisão (T3.2)`

> **ESTADO: T3.1 ENTREGUE. T3.2 ESCRITA E BLOQUEADA NA CARGA.**
> O script dos três portões está pronto e exercitado ponta a ponta, mas
> **ainda não produziu medição** — ele precisa do catálogo carregado, e a
> carga precisa de rede para `dadosabertos.compras.gov.br`, que só a máquina
> do Luiz tem. Nenhum portão foi avaliado. Nenhum número de cobertura,
> sinônimo ou ganho aparece neste documento, porque não existe ainda.
> O passo seguinte está em "Como destravar", no fim.

---

## O que mudou

| Arquivo | O quê |
|---|---|
| `database.py` | tabelas `catmat_itens` e `catmat_pdm` no `init_db` (R5), com `visto_em`/`ausente_em` e índices |
| `services/catmat_service.py` | **novo** — cliente do Compras.gov.br, carga idempotente, kill-switch, regra da ausência, lista de exclusão do lixo de catálogo |
| `services/molecula_norm.py` | **novo** — a normalização da §2.5 extraída para definição única (R4) |
| `scripts/carregar_catmat.py` | **novo** — CLI da carga, no padrão do `recoletar_truncados.py` |
| `scripts/medir_catmat_pdm.py` | **novo** — os três portões, com parada em cada um |
| `scripts/medir_ganho_25.py`, `scripts/medir_recall_25.py` | passam a importar a normalização em vez de redefini-la; **saída idêntica, provada** |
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
   banco: **saída byte a byte idêntica** (só o timestamp do log difere).

A extração também revelou algo que a duplicação escondia: os dois scripts
tinham **duas noções diferentes de "diagnóstico"** — a do recall é curta e
casa por `ident` (exclui a descrição do corpus); a do ganho é longa e casa
por fronteira de palavra (é desempate, onde um falso positivo apagaria
achado real). No módulo elas ficam lado a lado, com nomes distintos e o
motivo escrito.

---

## T3.2 — os três portões (escritos, não rodados)

`scripts/medir_catmat_pdm.py`. **Medição pura**: não cria tabela, não toca no
matcher, não grava nada.

- **Portão 1 — cobertura.** Vocabulário curado × `nomePdm` da 6505, em três
  faixas (exato / pós-normalização / sem casamento), com o **lixo de catálogo
  descontado do denominador antes da conta** — um portão reprovado por lixo
  de catálogo é um achado negativo falso. Amostra de 20 sem-casamento para
  rotular à mão. Piso: 50%.
- **Portão 2 — sinônimo de verdade.** Um `nomePdm` só conta como grafia nova
  se o matcher ESTRITO de hoje não o reconheceria a partir de **nenhuma**
  entrada do vocabulário. Casar não é acrescentar: Portão 1 alto com Portão 2
  baixo significa que o CATMAT concorda conosco, e concordância não move
  número.
- **Portão 3 — ganho projetado.** Linha de base e acréscimo na **mesma
  passada** sobre o corpus, com amostra de 20 dos adicionados (padrão da
  Q2b: toda regra que ADICIONA exige amostra do adicionado).

O classificador do Portão 3 repete a régua do `medir_ganho_25.py` (não dá
para importá-lo: aquele script executa a CLI no topo do módulo). A
equivalência foi provada por número, sobre o mesmo banco de 25 documentos:
`atual=1485 nova=301 relacionada=24 componente=348` nos dois. Comparar
"ganho além da base" com duas réguas diferentes é a forma mais silenciosa de
fabricar um ganho que não existe.

**Custo do Portão 3:** o corpus inteiro (147.968 itens × ~1.300 moléculas)
leva da ordem de **35-40 minutos** numa passada — medido extrapolando uma
fatia de 3.531 itens em 52 s. Não é travamento; é o tamanho do problema.

---

## Como destravar (na máquina com rede)

```bat
REM 1) cópia, para experimentar sem risco
python scripts\copiar_banco.py "C:\Users\PICHAU\t3.db"

REM 2) carga do catálogo (29 requisições)
python scripts\carregar_catmat.py "C:\Users\PICHAU\t3.db" --ativar

REM 3) portões 1 e 2 — segundos
python scripts\medir_catmat_pdm.py "C:\Users\PICHAU\t3.db" --ate 2

REM 4) portão 3 — 35-40 min
python scripts\medir_catmat_pdm.py "C:\Users\PICHAU\t3.db"
```

Confira no passo 2 se a carga saiu **íntegra** (`integra=True`, `truncado=False`)
e se a contagem ficou perto de 12.372 — o script avisa se o desvio passar de
10%. Uma carga truncada não invalida a medição sozinha, mas o Portão 1 passa
a medir cobertura contra um catálogo incompleto, e aí o número não vale.

Depois, os portões 1 e 2 pedem **rotulagem à mão** das duas amostras de 20.
Sem elas o veredito não fecha: foi a amostra rotulada que derrubou a faixa
COMPONENTE da §2.5, com o número grande na mão.

---

## O que esta onda deliberadamente NÃO fez

- Não criou tabela de sinônimos. Ela só existe se os três portões passarem,
  e é onda separada, com parada para aprovação antes de implementar.
- Não mexeu no eixo da busca nem no matcher de produção (R2/R3).
- Não começou T3.3, T3.4, T3.5 nem T3.6.
- Não carregou outras classes do catálogo — só a 6505.
- Não afirmou nada sobre cobertura, sinônimo ou ganho. Esses números não
  existem ainda, e inventar expectativa aqui seria exatamente o anti-padrão
  que a §6 do prompt nomeia.
