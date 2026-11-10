# Regra da casa — toda mudança na régua de casamento reporta o PRÓPRIO delta

> Vigor: 09/09/2026. Motivo: a T4.1 custou ≈720 pares 'nova' sem ninguém
> notar durante cinco dias — um total sem amostra julgada não é medição, é
> contagem.

## A regra

Toda mudança na régua de casamento (matcher da §2.5, `matcher_25.py`,
`molecula_norm.py` ou o estrito de produção) **no mesmo commit** deve
reportar:

1. **Quantos pares ganhou** (vs a régua anterior, no MESMO corpus);
2. **Quantos pares perdeu**;
3. **Uma amostra julgada dos perdidos** — cada par com veredito
   (correto / falso negativo) e o porquê, como foi feito com os 13 da regra
   de irmã e os 30 da T4.1 (ver `docs/T42_RELATORIO_MEDICAO.md`).

Sem isso, um custo de recall entra em produção invisível — o exato acidente
da T4.1 (adicionada em 03/09, custou ≈720 pares, ninguém olhou um par até
09/09).

## Como medir

- Corpus canônico: `C:\Users\PICHAU\t25.db` (55.048 itens / 1.210 docs —
  o mesmo dos números publicados da §2.5).
- Scripts: `scripts/medicoes/medir_r4_irma.py` (régua anterior × atual) e
  `scripts/medicoes/medir_t41_analise.py` (sobreposição de conjuntos entre
  configurações de régua).
- O pré-filtro `matcher_25.chaves_de_prefiltro` é EXATO para
  'nova'/'relacionada' (não preserva só 'atual').
- Cruzar CONJUNTOS de pares (doc × molécula), nunca só os totais.
