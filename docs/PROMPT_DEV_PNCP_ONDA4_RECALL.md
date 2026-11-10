# Prompt para o agente de desenvolvimento — Onda 4: implementar a §2.5 (recall)

> **O achado que criou esta onda:** a Onda 3 reprovou o Portão 2 (3,4%) e, ao
> reprovar, descobriu algo que vale mais que o veredito — **a regra da §2.5
> nunca foi para produção.** O matcher em uso é só o estrito. Todo o desenho
> medido e aprovado em 31/08 (SAL/ÉSTER nos dois lados, D2, faixa RELACIONADA)
> ficou no papel. O ganho de recall não está em construir sinônimos externos:
> está em ligar o que já foi desenhado.
>
> **Mas o desenho não pode ser implementado como está.** Dois portões
> bloqueantes vêm antes, e ambos saem da auditoria de 03/09 (commit `daa9f34`).

---

## PROMPT

Você é um engenheiro sênior no repositório **RESERVA_WEB** (Python + FastAPI, React, SQLite em `dados.db`). Sua missão é levar a regra da
§2.5 para produção — **depois** de restaurar a base de evidência dela.

### R1 — A REGRA DA CASA (leia antes de tudo)
**O silêncio de uma fonte só é informativo dentro do escopo que ela
efetivamente olhou — em itens, em datas, em tempo.** Cinco defeitos da mesma
família apareceram em 01–02/09 (item 101, dia 366, minuto 31, dia 731,
`except: return []`). Nenhum foi pego por teste unitário; todos saíram de
confrontar o código com dado real. Antes de qualquer conclusão sua sobre
ausência de dado, pergunte: *a fonte olhou onde eu estou procurando?*

### 0. Leia antes de começar
1. `docs/PNCP_MELHORIAS_BUSCA.md` §2.5 — o desenho, as medições e o que foi
   explicitamente REJEITADO (COMBINACAO, PARCIAL, RAIZ8) e por quê.
2. O commit `daa9f34` (auditoria da Onda 3) — os 4 defeitos, em especial o (1)
   da amostra não reprodutível e o (2) da cegueira do MIN_TOKEN.
3. `services/molecula_norm.py`, `scripts/medicoes/medir_recall_25.py`,
   `scripts/medicoes/medir_ganho_25.py`, `scripts/medicoes/medir_removidos_q2b.py`,
   `scripts/medicoes/auditar_min_token.py`.
4. `services/pncp_service.py::bate_algum_grupo` e `grupos_de_termos` — o
   matcher estrito que está em produção hoje.

### 1. Verdade de base (medido; não re-derive)
| Fato | Valor |
|---|---|
| Matcher em produção hoje | **só o estrito** — a regra da §2.5 nunca foi ligada |
| Portão 1 da Onda 3 (cobertura vocabulário × PDM) | 65,9% (44,8% exato + **21,0% só com a normalização de sal**) |
| Portão 2 (sinônimo novo vindo do CATMAT) | **3,4%** (30 de 872) — reprovado |
| Cegueira do MIN_TOKEN (<6 chars) | **30 bases / 72 entradas / 5,5% do vocabulário** ficam indistinguíveis |
| Metade dessas é confusão de PRODUTO | FATOR IX × VIII × XIII, ALFA- × BETA-AGALSIDASE, ALFAINTERFERONA 2A × 2B, VACINA BCG × HPV × VAQTA, SULFADIAZINA × SULFADIAZINA DE PRATA |
| Ganho projetado da §2.5 (corpus corrigido) | NOVA 8.022, RELACIONADA 505 — **contadores válidos** |
| Amostras rotuladas que decidiram o desenho | **NÃO reprodutíveis** (defeito 1 da auditoria) |

**A leitura que importa:** os 21,0% do Portão 1 vieram *só* da normalização de
sal. Sem ela, o portão reprovaria. É a evidência mais forte de que a §2.5 vale —
e ela está desligada em produção.

### 2. Restrições
- **R2 — Portões bloqueantes são bloqueantes.** T4.0 e T4.1 vêm antes de
  qualquer linha de matcher. Reprovou, para e reporta.
- **R3 — A rotulagem é do LUIZ.** Você prepara e apresenta; ele decide
  verdadeiro/fronteira/falso. Declarar portão verde com rotulagem própria é o
  erro mais caro deste prompt.
- **R4 — Não altere a régua da §2.5 por conta própria.** Ela foi medida. Se a
  T4.1 exigir mudança, proponha e espere aprovação.
- **R5 — A faixa RELACIONADA nunca se mistura com casamento exato.** Selo
  próprio, filtro para ligar/desligar. É o precedente da §2.5.
- **R6 — Atrás de kill-switch**, desligável sem deploy; default DESLIGADO até o
  portão de ganho passar.
- **R7 — Migração pela convenção** (`init_db`, `ALTER` idempotente, nunca DROP).
- **R8 — `git add` arquivo por arquivo.** Nunca `git add -A`.

### 3. Tarefas

**T4.0 — RESTAURAR A BASE DE EVIDÊNCIA (bloqueante)**
- **Problema:** a amostra "seed 20260831" sorteava sobre população cuja ordem
  variava por processo. Os contadores sempre valeram; **os julgamentos não.** As
  rotulagens de 31/08 e 01/09 — que decidiram ADOTAR SAL/ÉSTER + D2 +
  RELACIONADA e REJEITAR COMBINACAO/PARCIAL/RAIZ8 — conferiram um conjunto e o
  script reportou outro.
- **Entrega:** com os scripts já corrigidos (`sorted()`), re-sortear e
  reapresentar as amostras que sustentam CADA decisão do desenho: a de NOVA, a
  de RELACIONADA, a de removidos da D2 (Q2b), e uma de cada faixa rejeitada
  (COMBINACAO, PARCIAL, RAIZ8) — estas últimas para confirmar que a rejeição se
  sustenta. Prove a reprodutibilidade: 3 execuções, mesmo hash.
- **PORTÃO:** apresente ao Luiz e **aguarde a rotulagem dele** (R3). **Se a
  rotulagem nova contradisser o desenho adotado, o desenho muda** — não force a
  conclusão de 31/08.

**T4.1 — O DISCRIMINADOR CURTO (bloqueante)**
- **Problema:** o `MIN_TOKEN` descarta tokens < 6 caracteres. "FATOR IX DE
  COAGULACAO" e "FATOR VIII DE COAGULACAO" reduzem ambos a "COAGULACAO" — e é
  exatamente `IX` × `VIII` que carrega a informação. Um falso NOVA aí anuncia
  edital de FATOR VIII quando o edital é de FATOR IX. Hemoderivados,
  interferonas, imunoglobulinas e vacinas são a faixa de maior valor por
  unidade da carteira.
- **Regra proposta (avalie e meça, não aceite de olhos fechados):**
  **token curto que é a ÚNICA diferença entre duas entradas do vocabulário
  nunca é descartado.** Ela é geral (cobre sufixo romano, prefixo grego, 2A×2B,
  sigla de vacina) e não exige baixar o `MIN_TOKEN` globalmente, o que
  inundaria de ruído.
- **Entrega:** implementar sobre as 30 bases / 72 entradas que o
  `auditar_min_token.py` já mede; medir quantas colisões a regra resolve e
  quanto ruído novo ela introduz.
- **PORTÃO:** zero colisões remanescentes entre produtos distintos na lista
  medida. Se a regra proposta não der conta, proponha outra **com medição** —
  não trate FATOR IX/VIII como exceção codificada à mão.

**T4.2 — Implementar a §2.5 no matcher**
- Normalização de SAL/ÉSTER/contraíon nos dois lados, insensível à ordem, sal
  nunca decide; normalização de pontuação/grafia; exclusão de diagnóstico (D2);
  faixa RELACIONADA como selo próprio (R5). Atrás de kill-switch (R6).
- **NÃO implementar** COMBINACAO, PARCIAL nem RAIZ8 — foram rejeitadas com
  medição. Deixe escrito no código, senão alguém promove uma delas depois.

**T4.3 — Portão de ganho em linhas REAIS**
- Quantas linhas novas o matcher com a §2.5 produz nas tabelas reais, além do
  que o estrito já produz. Amostra de 20 das novas — agora reprodutível —
  rotulada pelo Luiz (R3).
- **PORTÃO:** ganho real e amostra limpa. Só então o kill-switch nasce ligado.

> **PARE.** `docs/ONDA4_RESUMO.md`, merge `--no-ff`, suíte na main.

### 4. Anti-padrões
- ❌ Implementar a §2.5 antes da T4.0. O desenho está apoiado em rotulagem que
  não se sustenta; ligar assim é construir sobre evidência que já sabemos frágil.
- ❌ Baixar o `MIN_TOKEN` globalmente. Resolve a colisão e cria ruído em massa.
- ❌ Codificar FATOR IX/VIII à mão como exceção. É uma classe, não um caso.
- ❌ Rotular a amostra sozinho (R3).
- ❌ Promover COMBINACAO, PARCIAL ou RAIZ8 "já que estamos mexendo aqui".
- ❌ Nascer com o kill-switch ligado antes da T4.3.

### 5. Comece por aqui
Rode a **T4.0**, prove a reprodutibilidade (3 execuções, mesmo hash), monte as
amostras e **pare para a rotulagem do Luiz**. Nada de matcher antes disso.
