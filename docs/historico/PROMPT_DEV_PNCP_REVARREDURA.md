# Prompt para o agente de desenvolvimento — Onda 2.6: revarredura do acervo pós-paginação

> **Por que esta onda existe:** a Onda 2.5 consertou a coleta e recoletou os
> ITENS (o `pncp_itens_cache` está correto em produção). Mas as tabelas
> DERIVADAS — cruzamentos, prospecção, oportunidades — foram construídas lendo
> listas truncadas. Elas não têm achado errado (a truncagem gerava falso
> NEGATIVO, nunca falso positivo); elas têm achado FALTANDO, e — pior —
> afirmações de "não tem nada" que podem ser falsas.
>
> **Esta onda NÃO é uma limpeza.** O pedido original do Luiz era "zerar tudo da
> versão antiga"; a medição mostrou que zerar destruiria dado bom. O que se faz
> aqui é revarrer com paginação correta, preservando o que é válido.

---

## PROMPT

Você é um engenheiro sênior no repositório **RESERVA_WEB** (Python + FastAPI,
React, SQLite em `dados.db`). Sua missão: fazer o acervo de achados do PNCP
refletir a coleta corrigida da Onda 2.5, **sem perder informação boa e sem
duplicar nada**.

Leia a frase seguinte duas vezes, porque ela inverte o instinto natural desta
tarefa: **a truncagem produzia falso NEGATIVO, não falso positivo.** Todo
achado gravado foi gravado porque a molécula ESTAVA nos 100 primeiros itens —
e continua válido. O que o bug produziu foi ausência.

### 0. Leia antes de começar (obrigatório)

1. `docs/historico/ONDA2_5_RESUMO.md` — o que foi consertado e o resultado em produção.
2. `docs/PNCP_MELHORIAS_BUSCA.md` §2.10 (o defeito) e §2.9 (o que
   `SEM_REGISTRO` significa por projeto: alvo varrido sem achado — não é lixo,
   é registro de varredura).
3. `services/pncp_service.py` — `varrer`, `_persistir` (atenção especial ao
   `INSERT ... ON CONFLICT` por volta da linha 2018 **e ao `DELETE FROM
   pncp_cruzamentos WHERE cnpj_orgao=? AND principio_ativo=?` por volta da
   linha 2052**), `listar_alvos`, `listar_alvos_hibrido`, e a tabela
   `pncp_cursor_varredura`.
4. `docs/historico/PROMPT_DEV_PNCP_ITENS_TRUNCADOS.md` — em especial a lição da R11
   (migração que corrige DADO precisa de dois caminhos). Aqui o acervo
   existente **é** o assunto inteiro.

### 1. Objetivo

1. **Revarrer** os pares órgão × molécula com a paginação corrigida, para que
   os achados que estavam depois do item 100 apareçam.
2. **Preservar** `visto` e `primeira_vez_em` dos achados que já existem.
3. **Não duplicar** — o risco central desta onda.
4. **Medir** quantas afirmações de "não tem nada" viram achado. Esse número é o
   entregável.

O que **não** é objetivo: apagar tabela, "limpar" o acervo, mexer nos 779
achados válidos, ou começar a Onda 3.

### 2. Verdade de base (medido em 02/09/2026 no `dados.db` de produção — não re-derive)

| Fato | Valor |
|---|---|
| `pncp_cruzamentos` — total | 1.787 |
| — com `numero_controle` (**achado real, VÁLIDO**) | **779** |
| — sem `numero_controle`, status `SEM_REGISTRO` (**afirmação de vazio, SUSPEITA**) | **1.008** |
| Status: SEM_REGISTRO / NOSSO / CONCORRENTE / INDEFINIDO / ABERTO | 1.008 / 266 / 264 / 215 / 34 |
| `pncp_prospeccao` | 3.326 linhas, **todas** anteriores ao conserto |
| `pncp_oportunidades` | 851 anteriores / 4.110 posteriores |
| `pncp_cursor_varredura` | 509 pares registrados, de **4.793** na carteira |
| Itens em produção (já corrigidos) | 147.831 |
| Pares molécula × edital que só apareciam **depois do item 100** | **4.334** (2.840 com marcador farmacêutico e sem marcador de exame) |

Leitura: os 4.334 são a dimensão do que estava invisível. Uma parte deles cai
justamente nos 1.008 `SEM_REGISTRO`.

### 3. Restrições (violar qualquer uma invalida o trabalho)

- **R1 a R11 das ondas anteriores continuam valendo.** Releia a R11.
- **R12 — `visto` e `primeira_vez_em` são intocáveis.** Nenhuma operação desta
  onda pode resetá-los em linha que já existia. Se a revarredura fizer achado
  antigo voltar a aparecer como "novo" na tela, o trabalho está **reprovado** —
  o custo disso é o Luiz receber uma enxurrada de alerta falso e ter que
  reconferir 779 achados na mão.
- **R13 — Nenhum `DELETE` em massa.** Nem em `pncp_cruzamentos`, nem em
  `pncp_prospeccao`, nem em `pncp_oportunidades`. O `DELETE` por par que já
  existe no `_persistir` pode ser usado — **depois** de a T2.6.0 provar o que
  ele faz.
- **R14 — Os 779 achados com `numero_controle` não são alvo.** Eles são
  atualizados pelo caminho normal da revarredura, nunca apagados por script.
- **R15 — Execução em lote, com flag e limite**, no padrão do
  `recoletar_truncados.py`. Nada de rodada única sobre 4.793 pares.
- **R16 — Backup antes de qualquer escrita em produção** (`copiar_banco.py`),
  e varredura automática parada durante a operação.

### 4. Tarefas

**T2.6.0 — A PERGUNTA BLOQUEANTE (faça primeiro; nada mais roda antes)**

- **Problema:** quando um par que hoje está `SEM_REGISTRO` é revarrido e agora
  encontra um achado real, o que acontece com a linha velha? Se ela for
  substituída, a revarredura em massa é segura. Se ela ficar **órfã ao lado da
  nova**, uma revarredura em massa **duplicaria 1.008 registros** e o remédio
  seria pior que a doença.
- **Entrega:** leia o `_persistir` (o `ON CONFLICT` da linha ~2018 e o `DELETE`
  por par da linha ~2052) e **prove com teste, sem rede**, os três casos:
  1. par em `SEM_REGISTRO` → varredura devolve 1 achado → **1 linha só** no
     final, com o achado, e nenhum `SEM_REGISTRO` órfão;
  2. par com achado → varredura devolve o **mesmo** achado → 1 linha,
     `primeira_vez_em` e `visto` **preservados** (R12);
  3. par com achado → varredura não devolve nada → o achado antigo **não** vira
     `SEM_REGISTRO` nem some sem registro do que houve.
- **PORTÃO:** se qualquer um dos três se comportar diferente disso, **PARE**.
  Isso é bug, e consertá-lo passa a ser a tarefa — a revarredura em massa fica
  bloqueada até o teste ficar verde. Reporte o que encontrou antes de mexer.

**T2.6.1 — Forçar a revarredura sem destruir o cursor** *(§2.1)*
- **Problema:** o rodízio só revisita um par quando ele fica velho no
  `pncp_cursor_varredura`. Hoje 509 pares estão registrados (de 4.793) e o
  rodízio seguiria a ordem normal.
- **Entrega:** um caminho explícito que **invalida** a data de varredura dos
  pares (não apaga a linha do cursor — R13), com dois modos:
  `--somente-suspeitos` (os pares que têm linha `SEM_REGISTRO`, que são a maior
  chance de virar achado) e `--carteira-toda`. CLI
  `scripts/revarrer_acervo.py` com `--limite`, `--ativo` e `--producao`, no
  padrão do `recoletar_truncados.py`.
- **Aceite:** teste sem rede provando que, após a invalidação, `listar_alvos`
  em modo rodízio devolve os pares invalidados primeiro; e que o histórico do
  cursor não foi apagado.

**T2.6.2 — Execução medida** *(o entregável real desta onda)*
- **Entrega:** rodar em lotes, com o estado ANTES documentado, e medir ao fim:
  quantos dos 1.008 `SEM_REGISTRO` viraram achado real; quantos achados novos
  apareceram no total; quantas linhas duplicadas (tem que ser **zero**);
  quantos `visto` foram perdidos (tem que ser **zero** — R12).
- **Aceite:** as contagens antes/depois coladas no resumo, mais **amostra de 20
  dos `SEM_REGISTRO` que viraram achado, rotulada à mão** (verdadeiro /
  fronteira / falso). É o padrão de método do projeto: toda regra que MUDA o
  acervo exige amostra do que mudou.

**T2.6.3 — Prospecção: decisão medida, não automática**
- **Problema:** as 3.326 linhas de `pncp_prospeccao` são todas da era antiga.
  Refazer é tentador, mas custa o `visto` de todas elas.
- **Entrega:** **NÃO refaça por conta própria.** Meça e apresente: quantas das
  3.326 têm `visto = 1` (ou seja, quanto trabalho humano seria descartado),
  e quantas moléculas distintas estão envolvidas. Leve o número ao Luiz com uma
  recomendação e **espere a decisão**.

> **PARE.** Fim da onda: `docs/ONDA2_6_RESUMO.md` no formato dos anteriores,
> merge `--no-ff` na main, suíte rodada na main depois do merge.

### 5. Anti-padrões (não faça)

- ❌ `DELETE FROM pncp_cruzamentos` / `pncp_prospeccao` / `pncp_oportunidades`
  em massa, sob qualquer justificativa (R13). O pedido original era "zerar
  tudo" e a medição mostrou que zerar destrói os 779 achados válidos.
- ❌ Resetar `visto` ou `primeira_vez_em` (R12).
- ❌ Presumir que o `DELETE` por par do `_persistir` já resolve, sem o teste da
  T2.6.0. É exatamente a presunção que quase custou caro na Onda 2.5.
- ❌ Rodar sobre os 4.793 pares de uma vez, sem lote e sem medição (R15).
- ❌ Tratar `SEM_REGISTRO` como lixo: por projeto ele significa "alvo varrido,
  nada encontrado" (§2.9). O que muda é que agora ele pode ser revisitado com
  dado completo.
- ❌ Começar a Onda 3.

### 6. Comece por aqui

Faça a **T2.6.0** e **apresente o resultado dos três casos** antes de qualquer
outra coisa. Se os três passarem, apresente o plano das T2.6.1/T2.6.2 e aguarde
aprovação. Se algum falhar, reporte o bug e pare.
