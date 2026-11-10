# T4.2 — Relatório de medição do matcher da §2.5 (08/09/2026)

Implementação da §2.5 no matcher de PRODUÇÃO, atrás do kill-switch
`pncp_matcher_25` (app_meta, default DESLIGADO).

## R4 — Re-medição canônica (obrigatória após alterar a classificação)

A Fase A alterou a classificação (marcador de irmã exigido). Re-medição sobre
o **MESMO corpus canônico** (`C:\Users\PICHAU\t25.db`, 55.048 itens / 1.210
documentos / 1.307 moléculas), via `scripts/medicoes/medir_r4_irma.py` (usa
`chaves_de_prefiltro`, ~4 min).

### R4-BASELINE — por que a 1ª coluna "ANTERIOR" não reproduziu 31/08

**Diagnóstico (08/09/2026):** a 1ª versão do `medir_r4_irma` chamou de
"ANTERIOR" uma régua que **incluía a T4.1** (`_disc_impede`, discriminador
curto de DOIS lados) — mas a T4.1 foi adicionada ao matcher em **03/09,
DEPOIS** da medição de 31/08. O baseline de 31/08 (`medir_ganho_25.py`, que
tem cópia local da régua e NÃO importa o matcher_25) **não tem** a T4.1.
A diferença de ~608 pares é o **custo da T4.1**, não da regra de irmã.

Medido com as 3 réguas no mesmo corpus (prefiltro exato):

| Régua | nova | relacionada |
|---|---|---|
| **Baseline 31/08** (medir_ganho_25: sem T4.1, sem irmã) | 4.451* | 339* |
| +T4.1 (discriminador 2 lados, 03/09) | 3.839 | 276 |
| **Atual** (T4.1 + irmã) | 3.826 | 276 |
| Custo da T4.1 | **-~720 nova / -~69 rel** | |
| Custo da regra de irmã (sobre a +T4.1) | **-13** | 0 |

*Valores do `medir_ganho_25.py` original (baseline publicado). A contagem
separada por faixa dá 4.561/345; a diferença de ~110 é o `vistos`
compartilhado entre faixas daquele script (um par 'atual' não é recontado).

**Consequência (dita com todas as letras):** a régua que está em PRODUÇÃO
hoje (matcher_25 com T4.1) é **~720 pares 'nova' mais pobre** que a medida
em agosto — a T4.1 custou isso, e o custo nunca foi reportado como número
próprio. Não é um bug da T4.1 (ela separa FATOR VIII×IX de verdade), mas é
um custo real de recall que estava implícito. Decisão sobre aceitá-lo ou
mitigá-lo é do Luiz.

## T4.1 — análise dos ~720 (09/09/2026): a T4.1 paga o próprio preço?

`scripts/medicoes/medir_t41_analise.py` roda 4 configurações sobre o t25.db canônico
e cruza os CONJUNTOS de pares (não os totais):

| Config | nova | relacionada |
|---|---|---|
| base (31/08) | 6.382* | 623* |
| base + T4.1 | 5.112 | 430 |
| base + irmã | 6.053 | 623 |
| **atual** (T4.1+irmã) | 5.096 | 430 |

*contagem por par-descrição (inflada vs o baseline por documento 4.451); o
que importa são os CONJUNTOS cruzados abaixo.

### Sobreposição (removidos vs base, por documento×molécula)
| Conjunto | Tamanho |
|---|---|
| removidos **só pela T4.1** | **607** |
| removidos só pela irmã | 11 |
| removidos pelas duas | 184 |
| removidos na produção (T4.1+irmã) | 804 |

### Julgamento (amostra aleatória, seed 20260909 — `t41_amostra30.json`)
**15 de "só T4.1"** (a irmã não pega): **12 falso negativos / 3 fronteira /
0 corretos**. Padrão: molécula comum cujo token curto é lixo ou quantidade
(DI/TRI de hidratado, SUINA, L/MERR de autor botânico) × descrição com token
curto de FORMA/APRESENTAÇÃO (ORAL, PO, IV) — a T4.1 bloqueia produtos
IDÊNTICOS: AZITROMICINA DI-HIDRATADA × "AZITROMICINA 500 MG", MEROPENEM
TRI-HIDRATADO × "MEROPENEM 500MG PÓ SOL INJ", HEPARINA SUINA × "HEPARINA 5ML
IV", ISOFLAVONA × "ISOFLAVONA GLYCINE MAX" (perdeu o "(L.) MERR.").
Os 3 fronteira são combinações AMOXICILINA+CLAVULONATO (perder é defensável).
**~80% de falso negativo.**

**15 de "ambas"** (T4.1 e irmã): **15/15 corretos** — FATOR VIII×genérico,
IMUNOGLOBULINA ANTI-RHO(D)×IgA/IgM/exames, VAQTA×band-aid, FATOR XIII×FATOR
IX/VIII/I, ALFA×BETA-agalsidase. São exatamente os bloqueios que a **regra de
irmã já cobre sozinha**.

### Famílias dos 791 removidos pela T4.1
| Família | N |
|---|---|
| outra (molécula comum) | 619 (78%) |
| hemoderivado | 133 |
| vacina | 36 |
| interferona | 3 |

A T4.1 cobra ~78% do preço FORA da faixa de risco que ela existe para
proteger — e, dentro da faixa, é redundante com a regra de irmã.

### Recomendação (uma frase)
**Afrouxar: a T4.1 remove ~607 pares que a irmã não remove, com ~80% de
falso negativo na amostra (AZITROMICINA DI-HIDRATADA × "AZITROMICINA 500 MG"
etc.), enquanto a regra de irmã já cobre sozinha os bloqueios corretos
(15/15 na amostra de 'ambas') — remover a T4.1 recuperaria ~485 casamentos
legítimos sem perder nenhum bloqueio real de irmã.** A decisão é do Luiz.

### Veredito dos 13 removidos pela regra de irmã (sobre a +T4.1)
| Par removido | Veredito |
|---|---|
| FATOR IX/VIII/XIII × "COAGULACAO FIBRINOGENIO 100 TESTES" | ✅ **correto** (reagente de lab, não o fator) |
| IMUNOGLOBULINA ANTI-RHO (D) × "IMUNOGLOBULINA" / "E" / "HUMANA 2,5g" | ✅ **correto** (a molécula é a anti-D específica) |
| PROTEINA C × "ELETROFORESE DE PROTEINA" | ✅ **correto** (exame) |
| HILANO G-F 20 × "Hilano" | ❌ **falso negativo** (mesmo produto sem o sufixo) |

A regra de irmã custou **~12 acertos e 1 falso negativo** no corpus canônico
(sobre a régua +T4.1).

### Correção durante a medição (DI/TRI)
A 1ª rodada mostrou 55 removidos, todos AZITROMICINA DI-HIDRATADA ×
"AZITROMICINA 500 MG" — falso negativo em massa: o "DI" de DI-HIDRATADA
(D/I são símbolos romanos) era pego como numeral. Corrigido:
`PREFIXOS_QUANTIDADE` (DI/TRI/TETRA/MONO/HEMI/SESQUI) não são marcador de
irmã. Após a correção: 13 removidos legítimos.

## O que foi implementado
- **Fase A** — regra do marcador de irmã (T4.1 estendida): quando a molécula
  tem marcador de irmã (numeral romano IX/VIII, sufixo 2A/2B, prefixo grego
  ALFA/BETA, letra isolada C/D, sigla de vacina), o casamento exige que ele
  apareça como PALAVRA na descrição — haja ou não colisão no vocabulário.
- **Fase B** — produção: coluna `faixa` em `pncp_cruzamentos` (ALTER
  idempotente, DEFAULT ''), kill-switch `pncp_matcher_25`, `_detalhar_itens`
  admite itens 'nova'/'relacionada' que o estrito não casa. Kill-switch
  DESLIGADO → comportamento byte a byte o de antes.
- **Fase D** — UI: coluna FAIXA visível na aba PNCP + chips de filtro.

## Famílias de risco e falso negativo (medição no acervo real)
- FATOR VIII/IX/XIII escritos **por extenso** no cache (91/42/55 ocorrências);
  "FATOR 8" = 0, "FXIII" = 0, "FATOR 13" = 0 — as grafias alternativas que a
  regra perderia **não existem**.
- "FIX" (1.953 ocorrências) é ruído de "cateter FIX" — não é FATOR IX; a regra
  de irmã é o que impede esse falso positivo.

## Aceites
- 6 pares do enunciado casam 'nova'; regressões de irmã não casam (testes).
- Nenhum achado pré-existente muda/some; kill-switch off → idêntico.
- Suíte completa: **380+ testes verdes**.

## Pendências
- Kill-switch nasce DESLIGADO — decisão do Luiz de quando ligar (T4.3).
- SULFADIAZINA × SULFADIAZINA DE PRATA segue casando 'atual' por substring
  (pré-existente) — separar exigiria semântica de 2º ativo.
- BUILD: `web/frontend/dist/` é de 11/08 — reconstruir antes de outro aparelho
  usar o app.

## Decisão do Luiz (09/09/2026) — T4.1 estreitada, subordinada ao marcador_irma

Os 3 casos de fronteira dos 15 "só T4.1" foram resolvidos: nenhum tem
marcador de irmã (AMOXICILINA TRI-HIDRATADA × combinações com CLAVULONATO,
OLMESARTANA × ASSOCIAÇÕES) — não são bloqueio legítimo que só a T4.1 pega.
**Desenho confirmado: estreitar.**

`_disc_impede` agora SÓ bloqueia via `m_irma` (marcador de irmã); o
bloqueio de dois lados por qualquer token curto (DI, TRI, SUINA, ORAL, PO,
IV) foi removido. `PREFIXOS_QUANTIDADE` mantido como cinto de segurança.

### Delta medido (t25.db canônico, `medir_t41_analise.py`)
| Config | nova | relacionada |
|---|---|---|
| base (31/08) | 6.382 | 623 |
| T4.1 antiga (2 lados) | 5.112 | 430 |
| **atual (T4.1 estreitada + irmã)** | **6.053** | **623** |

- **Recuperados: +957** (5.096 → 6.053; contagem por par-descrição). Os 607
  "só T4.1" voltaram todos.
- Removidos na produção caíram de **804 → 195** (= 184 "ambas" + 11 "só
  irmã" — os bloqueios de irmã que devem permanecer).
- **Aceite crítico**: 50/50 dos pares "ambas" (FATOR VIII×IX etc.) continuam
  bloqueados pela regra de irmã.

### Julgamento de 20 recuperados (seed 20260909)
**10 legítimos / 4 fronteira / 6 ruído (~30% de ruído)**:
- Legítimos: LEVOFLOXACINO HEMI-HIDRATADO × "750mg", AZITROMICINA
  DI-HIDRATADA × "500mg cpr", MEROPENEM TRI-HIDRATADO × "1g PÓ SOL INJ",
  AMOXICILINA TRI-HIDRATADA × suspensões, HEPARINA SUINA × "5000UI/ML SOL
  INJ".
- Fronteira: AMOXICILINA+CLAVULANATO (combinação), ESTRADIOL HEMI-HIDRATADO
  × VALERATO, HEPARINA × "solução tópica".
- **Ruído: CARBONATO DE LITIO × CARBONATO DE CALCIO (4×), AGUA PARA
  INJETAVEIS × Atropina** — são termos genéricos/lixo de vocabulário que o
  matcher não filtra (LITIO/AGUA), NÃO efeito da T4.1. Sinal para uma
  limpeza futura de vocabulário, não para reverter o afrouxamento.

## BASE-VIRA-O-SAL (09/09/2026) — a base virava o ânion; correção

**Mecanismo (achado):** o descarte de ROCURÔNIO (9 letras, acima do MIN_TOKEN)
tem um SEGUNDO caminho além do MIN_TOKEN — `tokens_lista`/`base_lista` fazem
`re.split(r"[^A-Z0-9]+")` sobre o texto CRU (sem normalizar): "ROCURÔNIO"
parte no "Ô" em "ROCUR"(5) + "NIO"(3), ambos < MIN_TOKEN → o princípio some e
sobra o ânion. Em produção `preparar_mol` normaliza antes (então ROCURÔNIO
fica), mas o problema real era outro: **os ânions de sais neutros (BROMETO,
CARBONATO, CLORETO) não estavam na lista de remoção de sal** — "CARBONATO DE
LITIO" tinha base ['CARBONATO'] (LITIO cai no MIN_TOKEN, CALCIO é catião
removido) e lítio casava com cálcio.

**Correção (2 partes):**
1. `SAL_RADICAIS` += BROMET/CARBONAT/CLORET — o ânion é removido dos DOIS
   lados ("BROMETO DE ROCURÔNIO" ≡ "ROCURONIO BROMETO", a ordem do PNCP).
2. `CLASSES_BASE` (IMUNOGLOBULINA, VACINA, ALBUMINA) — quando a base final é
   SÓ classe e não há marcador de irmã, a entrada não produz nova/relacionada
   (como os genéricos). "IMUNOGLOBULINA G" (G é unidade) não casa com IgA/IgM.

**Delta (t25.db canônico, `medir_t41_analise.py`):**
| Config | nova |
|---|---|
| antes da correção (T4.1 estreitada) | 6.053 |
| depois (ânions/classes) | 6.022 |
| **removidos** | **-186** |

**Julgamento dos removidos:** 186/186 são **CARBONATO DE LITIO × CARBONATO
DE CALCIO** — 100% falso positivo de ânion, zero casamento legítimo perdido
(a lista não está larga). Os 6 pares originais (DIPIRONA, LEVOTIROXINA,
ROSUVASTATINA, ENALAPRIL, CIPROFLOXACINO, LEUPRORRELINA) continuam casando
'nova'. MEROPENEM × "diluente cloreto de sódio" continua casando
'relacionada' (não foi vítima da correção).
