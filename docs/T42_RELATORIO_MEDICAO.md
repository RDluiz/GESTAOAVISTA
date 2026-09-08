# T4.2 — Relatório de medição do matcher da §2.5 (08/09/2026)

Implementação da §2.5 no matcher de PRODUÇÃO, atrás do kill-switch
`pncp_matcher_25` (app_meta, default DESLIGADO).

## O que foi implementado
- **Fase A** — regra do marcador de irmã (T4.1 estendida): quando a molécula
  tem marcador de irmã (numeral romano IX/VIII, sufixo 2A/2B, prefixo grego
  ALFA/BETA, letra isolada C/D, sigla de vacina), o casamento exige que ele
  apareça como PALAVRA na descrição — haja ou não colisão no vocabulário.
- **Fase B** — produção: coluna `faixa` em `pncp_cruzamentos` (ALTER
  idempotente, DEFAULT ''), kill-switch `pncp_matcher_25`, `_detalhar_itens`
  admite itens 'nova'/'relacionada' que o estrito não casa. Kill-switch
  DESLIGADO → comportamento byte a byte o de antes.
- **Fase D** — UI: coluna FAIXA visível na aba PNCP + chips de filtro
  (atual / §2.5 nova / §2.5 relacionada / sem classificação).

## Medição (Fase C) — sobre o pncp_itens_cache real (5.815 editais)
Amostra de 150 moléculas do vocabulário monitorado, TODO o cache:

| Faixa | Pares novos |
|---|---|
| nova | **467** |
| relacionada | **6** |

Projeção p/ vocabulário completo (~472): ~1.400 'nova' + ~18 'relacionada'
(consistente com a ordem dos 8.022 medidos em 31/08 no corpus maior).

### Famílias de risco (marcador de irmã)
- 21 moléculas do vocabulário têm marcador de irmã.
- Por família: FATOR 5 · IMUNOGLOBULINA 1 · AGALSIDASE 1 (demais = outros).

### Falso negativo do marcador de irmã (medido no cache)
A regra exige o marcador na descrição; o risco é o edital escrever a irmã de
outra forma ("FATOR 8", "FVIII"). Medido no acervo real:
- FATOR VIII por extenso: **91** ocorrências · FATOR IX: 42 · FATOR XIII: 55
- "FATOR 8": **0** · "FATOR 13": **0** · "FXIII": **0** — grafias alternativas
  que a regra perderia NÃO existem.
- "FVIII": 2 (sempre junto de "FATOR VIII" por extenso).
- "FIX" (1.953): ruído de "cateter FIX" — não é FATOR IX. A regra de irmã é o
  que impede esse falso positivo.
=> Custo de falso negativo da regra ≈ **zero no acervo atual**.

## Aceites
- 6 pares do enunciado casam 'nova' (testes).
- Regressões de irmã (FATOR VIII×IX, ALFA×BETA, BCG×HPV, PROTEINA C sem
  marcador) NÃO casam (testes).
- Nenhum achado pré-existente muda/some; kill-switch off → idêntico.
- Suíte completa: **380 testes verdes**.

## Pendências
- Kill-switch nasce DESLIGADO — decisão do Luiz de quando ligar (após
  validar na tela as 'nova' das primeiras semanas).
- SULFADIAZINA × SULFADIAZINA DE PRATA segue casando 'atual' por substring
  (pré-existente, não piorado) — separar exigiria semântica de 2º ativo.
