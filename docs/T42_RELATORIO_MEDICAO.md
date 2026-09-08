# T4.2 — Relatório de medição do matcher da §2.5 (08/09/2026)

Implementação da §2.5 no matcher de PRODUÇÃO, atrás do kill-switch
`pncp_matcher_25` (app_meta, default DESLIGADO).

## R4 — Re-medição canônica (obrigatória após alterar a classificação)

A Fase A alterou a classificação (marcador de irmã exigido). Re-medição sobre
o **MESMO corpus canônico** (`C:\Users\PICHAU\t25.db`, 55.048 itens / 1.210
documentos / 1.307 moléculas), via `scripts/medir_r4_irma.py` (usa
`chaves_de_prefiltro`, ~4 min):

| Régua | nova | relacionada |
|---|---|---|
| **ANTERIOR** (sem marcador de irmã) | 3.843 | 272 |
| **ATUAL** (com marcador de irmã) | 3.830 | 272 |
| **Delta (removidos pela regra)** | **-13** | 0 |

*(Nota: o número absoluto difere dos 8.022/505 publicados em 31/08 porque a
contagem aqui é por PAR (documento×molécula) com o `chaves_de_prefiltro`
(exato p/ nova/relacionada) — o 8.022 era a projeção do ganho no corpus
maior. O que importa para o R4 é o DELTA entre as duas réguas no mesmo
corpus.)*

### Veredito dos 13 removidos (amostra de 12 + 1)
| Par removido | Veredito |
|---|---|
| FATOR IX/VIII/XIII × "COAGULACAO FIBRINOGENIO 100 TESTES" | ✅ **correto** (reagente de lab, não o fator) |
| IMUNOGLOBULINA ANTI-RHO (D) × "IMUNOGLOBULINA" / "E" / "HUMANA 2,5g" | ✅ **correto** (a molécula é a anti-D específica) |
| PROTEINA C × "ELETROFORESE DE PROTEINA" | ✅ **correto** (exame) |
| HILANO G-F 20 × "Hilano" | ❌ **falso negativo** (mesmo produto sem o sufixo) |

A regra de irmã custou **~12 acertos e 1 falso negativo** no corpus canônico.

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
