# Onda 2 do PNCP — resumo e encerramento (31/08/2026)

A Onda 2 era "escala": reduzir o custo por achado da varredura PNCP. O
resultado final: **uma das três tarefas foi entregue; as outras duas foram
medidas ao vivo e rejeitadas antes de custar uma linha de código errada.**

> **Uma onda cujo resultado é "duas das três tarefas não deviam ser feitas" é
> um resultado bom.** As medições abaixo impediram semanas de implementação
> que teria sido descartada em produção. O valor da onda está tanto na T2.1
> quanto nos dois achados negativos.

---

## T2.1 — Cache persistente de itens (2.3) ✅ entregue e verificada

**O ganho real da onda.** Elimina a repetição do download de itens entre
moléculas do mesmo órgão e entre rodadas.

- Tabela `pncp_itens_cache` (chave canônica `{cnpj dígito}-{ano}-{seq}` — nunca
  o nº de controle, que não existe em todos os caminhos).
- **TTL por estado do documento** avaliado NA LEITURA: edital com proposta em
  aberto revalida em 6h; ata, contrato e edital encerrado são imutáveis e nunca
  revalidam. Lista vazia NÃO é imutável (falha transitória não fica cacheada).
- **Gancho injetável** `itens_provider` no `PNCPClient` (o cliente continua sem
  banco): um ponto de mudança cobre os 4 caminhos que baixam itens.
- **Verificação R11** (28/08/2026, cópia do banco real, limite=30): rodada 1
  `rede_imutaveis=20`; rodada 2 `rede_imutaveis=0`, `hits=28` → `RESUMO: OK`.
  Registrada também em `docs/PNCP_MELHORIAS_BUSCA.md` §2.3.

## T2.2 — Inverter o eixo da varredura (2.2) ❌ medida e rejeitada

A premissa era: o gargalo são as ~14.400 buscas; uma busca por órgão (~2.052)
reduziria ~7×. **Medição ao vivo (31/08/2026) derrubou a premissa** — o gargalo
real é o download de itens, já resolvido pela T2.1. Evidência em `scripts/`:

1. **`scripts/teste_semantica_q.py`** — `q` multi-termo é **AND estrito**:
   recall **0%** do lote em 2 órgãos (4, 10, 20, 30 moléculas → 0 controles),
   contra 1 e 11 achados dos individuais. Lote de moléculas: inviável.
2. **`scripts/spike_t22.py`** — `q` só-CNPJ: **197–810 editais/órgão** na janela
   365d, maioria fora do ramo (asfalto, merenda, combustível), e **14–15 mil
   contratos** nos grandes, **estourando o teto de offset** (~10.000). Custo
   projetado: ~270 mil downloads de itens/ano para descobrir irrelevância,
   contra ~24 mil hoje. A inversão de eixo é **mais cara, não menos**.

**Anomalia aberta registrada:** `ata=0` com `q` só-CNPJ nos 5 órgãos (investigar
com chamada manual antes de confiar em leitura de ata via `q` puro).

**Consequência:** T2.2 **CANCELADA**. A varredura segue no eixo par órgão ×
molécula. A molécula no `q` não é ineficiência a corrigir — é a alavanca do
sistema.

## T2.3 — Ingestão incremental pela `/consulta/v1` (2.8) ❌ medida e rejeitada

A premissa era: a `/search/` "desperdiça" em janela histórica; a `/consulta/v1`
(filtro real de data) alimentaria um índice local. **Medição (31/08/2026)
derrubou a premissa:**

- **Q3 — o problema não existe.** Toda janela do sistema termina **hoje**
  (`pncp_service.varrer` e `prospeccao_service.varrer` usam `date_end = hoje`;
  `_run_query` + `ordenacao=-data` + parada antecipada já resolve). O
  desperdício só ocorreria com `date_end` no passado — o sistema nunca faz
  isso. **Q1** — "índice via cache T2.1" seria a T2.2 em escala nacional
  (milhares de downloads/dia de órgãos do país inteiro). **Q2** — uma tabela
  de metadados de publicação não responderia pergunta nenhuma.

A `/consulta/v1` continua documentada como contrato válido (R5) e pode servir
de **failover** no futuro — mas hoje não resolve problema nenhum existente.
**Consequência:** T2.3 **CANCELADA**.

---

## Princípio extraído da onda

> O índice de itens da `/api/search/` é o ativo central do sistema. Todo
> desenho que tira a molécula do `q` transfere o casamento para o nosso lado e
> custa uma ordem de grandeza mais — verificado três vezes em 31/08/2026.
> (Registrado no topo de `docs/PNCP_MELHORIAS_BUSCA.md`.)

## Estado da branch `pncp/onda-2`

| Commit | Conteúdo |
|---|---|
| `1acebcd` | T2.1 — cache persistente de itens (gancho `itens_provider`) |
| `7c9a311` | §2.3 marcada com verificação R11 |
| `852f53f` | §2.2 reescrito como achado negativo (T2.2 cancelada) |
| `08b348b` | Spikes da T2.2 versionados (`scripts/`) |
| *(este)* | §2.8 achado negativo (T2.3 cancelada), PRINCÍPIO no topo, Onda 2 encerrada |

**Próximo:** Onda 3 — começando por **§2.5 (sinônimos + CATMAT)**, a única
frente restante que **adiciona achados** em vez de economizar requisições.
Começa por medição (30 casos reais), não por implementação.
