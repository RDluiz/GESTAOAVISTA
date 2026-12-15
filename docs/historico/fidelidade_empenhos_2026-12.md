# Fidelidade dos valores — investigação dos empenhos (15/12/2026)

Só leitura (`scripts/investigar_empenhos.py --uf PB|RJ`, banco aberto em `mode=ro&immutable=1`).
Pergunta do Luiz: "valor errado não pode haver no sistema". Para cada anomalia medida: o erro é NOSSO
(corrige-se na leitura, com prova) ou é DA FONTE (rotula-se e segue)?

## (a) Anulações sem origem — PB (2.021) e MA (1)
- Pela chave do auditor (UF, nº, órgão) eram 2.022. Mas a herança do sistema (`_herdar_anulacoes`) casa
  por **(fornecedor_raiz, processo, data anterior)**: **1.565 das 2.021 da PB têm esse empenho anterior**.
  O auditor contava demais; passou a usar as duas chaves. Resultado real: **456 (todas PB, R$ 5,96 mi)**.
- Das 456: 184 em 2025-10 (R$ 2,09 mi, valores pequenos) e 2 em 2026-03 (R$ 2,89 mi). Nenhuma anterior a
  2025 (corte de `regra_historico_2025`), então a hipótese "origem de 2024 fora da base" não explica sozinha.
- **Conclusão: dado da fonte / origem não localizável. Não há prova de qual empenho cada uma abate;
  nada é abatido por palpite.** O auditor segue acusando se a contagem SUBIR (base 456).

## (b) Pago acima do empenhado
- **RJ (`rj_tce_empenhos`): 7.000 empenhos, TODOS no dia 01 do mês**, razão pago/valor de 1 a 23.684.
  É agregado mensal da fonte (o "empenho" do RJ não é um documento por nota). Excesso R$ 301 mi.
- **PB (`pb_empenhos`): 136**, razão até 15,9, excesso R$ 3,49 mi; 43 deles têm (órgão, nº) repetido em
  outro ano (colisão de número, números curtos reaproveitados) — a causa provável, não provada.
- **Conclusão: dado da fonte.** Não se "corrige" o pago; a Tarefa 3 rotula "⚠ pago acima do empenhado"
  na ficha e no PDF para ninguém tomar o número por conferido.

## (c) Empenho repetido na mesma fonte
- Chave do auditor sem data/processo: 138 linhas. **No RJ os 33 grupos diferem em data e processo**: são
  empenhos distintos com o mesmo número. Com data+processo na chave sobram **13 (ES 8, SC 5; R$ 674 mil)**.
- Os exemplos do ES têm `chave` diferente (NE 00873 × 00875; 00546 × 00548): **são notas de empenho
  distintas** (reforços/ajustes da mesma NE, mesmo valor). **Não é duplicata nossa.**
- **Conclusão: nada a corrigir.** A checagem fica como sentinela (base 13).

## Decisão do passo 3 do plano
Nenhum achado é erro nosso nos valores EXIBIDOS: nenhuma tarefa de correção nova. O que a investigação
corrigiu foi o próprio auditor (duas checagens contavam mais do que o sistema trata como erro), com
teste (RED→GREEN em `tests/test_auditoria_valores.py`). Linha de base: `auditoria_valores_linha_de_base.json`.
Custo conhecido: `anulacao_sem_origem` leva ~64 s no mount lento (subconsultas correlacionadas); aceitável
para a rotina noturna sob trava.
