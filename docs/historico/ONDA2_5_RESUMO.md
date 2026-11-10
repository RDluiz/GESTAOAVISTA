# PNCP — Onda 2.5: paginação de itens (teto de 100) e recoleta

Título do PR: `PNCP — Onda 2.5: paginação de itens (teto de 100) e recoleta`

---

## Recoleta em produção (01/09/2026)

Executada no `dados.db` real com `--limite 403 --ativo --producao --marcar-teto 100`
(backup prévio em `C:\Users\PICHAU\dados_antes_recoleta.db`, 161,1 MB; varredura
automática parada durante a operação; nenhuma falha; nenhuma re-rota).

**PASSO 2 — estado inicial** (`dados_antes_recoleta.db`):
```
listas EXATAMENTE no teto (500) ........ 0    <- banco real ainda no teto antigo (100)
listas de exatamente 100 itens ......... 403  <- as truncadas (teto antigo)
maior lista observada .................. 100
itens no corpus ........................ 63288
VEREDITO: INCONCLUSIVO   (o script procura teto 500; a premissa = 403 listas de 100)
```

**PASSO 3 — recoleta:** `recoletadas=403 | falhas=0 | truncado=True=0` (403 marcadas
por `--marcar-teto 100`; todas recoletadas com sucesso; nenhuma encostou no teto novo).

**PASSO 4 — verificação** (`dados_depois_recoleta.db`, 258 MB):
```
contratacoes no cache .................. 1413
maior lista observada .................. 3704
listas ACIMA do teto (500) ............. 55
listas EXATAMENTE no teto .............. 0  (0.0%)
itens no corpus ........................ 147831
itens vindos de lista truncada ......... 0  (0.0% do corpus)
VEREDITO: SEM TRUNCAGEM
```

Corpus de produção: 63.288 → **147.831** (×2,34). Os ganhos da §2.5 (NOVA
+80%) agora valem em produção.

---

## O que mudou

> **CORREÇÃO (01/09/2026):** a T2.5.2, como entregue na main, marcava só o que
> o provider baixa DAQUI PRA FRENTE — as linhas que JÁ estavam no cache
> (as 403 do teto antigo de 100) ficaram de fora, e a recoleta acharia ZERO
> linhas. Corrigido por `marcar_suspeitas_no_teto` + `--marcar-teto <N>` no
> `recoletar_truncados.py` (commit `fix(pncp)`).

1. **Paginação real de itens e atas** (`COMPRAS/monitor_pncp/pncp_api.py`):
   `coletar_paginado(...)` — a **guarda de método** (T2.5.1): **uma lista com
   tamanho exatamente igual ao `tamanhoPagina` pedido JAMAIS é tratada como
   completa**. `tamanhoPagina=500` (5000 validado ao vivo; 500 conservador),
   teto de páginas configurável (`ITENS_MAX_PAGINAS=10` = 5.000 itens) com
   `logger.warning` + flag `truncado` (nunca parada silenciosa). Parada por
   total (`/atas`, `totalRegistros`) ou por página menor que a pedida (`/itens`,
   lista pura). `listar_atas`: **HTTP 400 fora do total = fim de coleção, não
   erro** — o acumulado é devolvido.
2. **Invalidação e recoleta das 403 truncadas** (`database.py`,
   `services/pncp_service.py`, `scripts/recoletar_truncados.py`): coluna
   `suspeita_truncagem` (marcação, nunca DELETE — R6); linha marcada **perde a
   imutabilidade** no provider até a recoleta com sucesso; rotina com `limite`
   e atrás de flag (R7), usando a sessão com Retry do cliente. **Rota HTTP de
   recoleta fica de fora por decisão** (reparo de uma vez só; se virar
   recorrente, nasce ali).
3. **Canário de completude** (`services/pncp_service.py`, router, `PncpTab.jsx`):
   por rodada, >5% das listas baixadas da REDE no teto → `logger.error` +
   `app_meta` (`pncp_completude_estado`) + **badge na tela**. Falha transitória
   NÃO fica cacheada (lição do B5).
4. **Re-medição da §2.5 sobre o corpus corrigido** (T2.5.4) — ver abaixo.
5. **Testes**: `tests/test_paginacao.py` (novo, 7) + `tests/test_pncp_service.py`
   (+5) — todos **sem rede**. Suíte completa: **278 passed**.

## Medir ANTES × DEPOIS (`scripts/medicoes/medir_itens_truncados.py`, cópia do banco real, recoleta real das 403, 0 falhas)

**ANTES (estado inicial):**
```
contratacoes no cache .................. 1413
maior lista observada .................. 100
listas ACIMA do teto ................... 0
listas EXATAMENTE no teto .............. 403  (28.5%)
orgaos distintos afetados .............. 331
itens no corpus ........................ 63288
itens vindos de lista truncada ......... 40300  (63.7% do corpus)
truncadas tratadas como IMUTAVEIS ...... 403
VEREDITO: TRUNCAGEM CONFIRMADA
```

**DEPOIS (teto real 500, `TETO_PEDIDO` atualizado):**
```
contratacoes no cache .................. 1413
maior lista observada .................. 3704
listas ACIMA do teto ................... 55
listas EXATAMENTE no teto .............. 0  (0.0%)
itens no corpus ........................ 147968
itens vindos de lista truncada ......... 0  (0.0% do corpus)
VEREDITO: SEM TRUNCAGEM
```

## O que a §2.10 moveu (e para quanto)

| Faixa | 31/08 (truncado) | 01/09 (corrigido) | Δ |
|---|---|---|---|
| **itens não-vazios (por item)** | 63.288 | 147.968 | **×2,34** |
| **itens não-vazios pós-exclusão D2** | 49.581 | 117.964 | **×2,38** |
| CANDIDATOS (gerador relaxado) | 65.389 | 142.541 | ×2,18 |
| **NOVA** | 4.451 | **8.022** | **+80%** |
| **RELACIONADA** | 339 | **505** | **+49%** |
| atual (matcher de hoje) | 46.125 | 41.096 | −11% |

(As razões usam o mesmo critério — por item — no antes e no depois. O
"55.048" da medição de 31/08 era o corpus de 1.210 documentos e não é
reproduzível com o script atual; os "×2,68" e "×2,14" de versões iniciais
misturavam denominadores de unidades diferentes e estão descartados.)

**Veredito:** o desenho da §2.5 (SAL/ÉSTER + D2 + faixa RELACIONADA) **continua
sustentado** — NOVA e RELACIONADA cresceram; o corpus real era 2,34× maior.

## truncado=True na recoleta — **0 de 403**

Nenhuma das 403 contratações recoletadas encostou no teto novo
(`ITENS_MAX_PAGINAS=10` × `tamanhoPagina=500` = 5.000 itens; a maior lista é
3.704). Log da recoleta sem nenhum aviso `AINDA truncada`, 0 linhas marcadas,
0 listas em 500. **Linha de base do canário de completude: 0/403.** Não foi
necessário subir o teto de páginas — e se um dia aparecer, o canário apita em
vez de ficar silencioso.

## Q2b re-amostrada (regra de exclusão da §2.5)

Sobre o corpus corrigido: 21.391 removidas (14,5% — volume maior, proporção
menor que os 16,8% de 31/08). Amostra 20: **todas exames legítimos
(DOSAGEM DE..., PESQUISA DE ANTICORPOS, EXAME...), nenhum medicamento
derrubado**. `pncp_cruzamentos`: 0 removidas; `pncp_prospeccao`: 34 (3,3%).
A regra segue segura — o padrão da amostra do removido foi mantido.

## Validações ao vivo (2026-09-01, chave truncada `05461142000170-2026-52`)

| Pergunta | `/itens` | `/atas` |
|---|---|---|
| `pagina=2` devolve itens? | **SIM** (p1=100 → p2=45) | **HTTP 400** fora do total (fim de coleção) |
| `tamanhoPagina` > 100? | **SIM** — aceita 200/500/1000/2000/5000; devolve no máx. o total real (145 idênticos em 200+) | SIM — aceita 1000; devolve 1 (total real) |
| Total na resposta? | **NÃO** — lista pura (parada por página menor que a pedida) | **SIM** — `totalRegistros`/`totalPaginas` (parada por total) |

**Cenário confirmado:** a paginação EXISTE e nós não usávamos → implementado o
laço (T2.5.1 normal). Evidência descartável em `scripts/validar_paginacao_pncp.py`.

## Divergências entre o diagnóstico e a API real (R1)

- `/itens` devolve **lista pura sem totais** (o código atual já tratava `dict`
  com `data`, mas na prática vem lista) → parada por página menor que a pedida.
- `/atas` devolve **dict com `totalRegistros`/`totalPaginas`** → parada por
  total; **HTTP 400 fora do total é condição de parada, não erro** (o acumulado
  é preservado).
- Nenhum teto de servidor observável em `tamanhoPagina` (5000 aceito) → o laço
  é obrigatório e a guarda é o entregável central.
- Registrado como **nota datada no cabeçalho do `pncp_api.py`** (nota 10,
  01/09/2026). O `medir_itens_truncados.py` foi atualizado (`TETO_PEDIDO=500`).

## Testes (todos sem rede)

- `tests/test_paginacao.py` (7): 250 itens em 3 páginas → 250; 100 exatos + p2
  vazia → 100 SEM flag; teto de páginas atingido → devolve COM flag; atas por
  total sem 400; 400 na página seguinte → acumulado preservado; default
  `ITENS_PAGE_SIZE=500`; falha na p1 → [].
- `tests/test_pncp_service.py` (+5): linha marcada revalida mesmo imutável;
  linha sem marca segue imutável; lote respeita limite e flag; canário 30% no
  teto falha ruidoso; 1% no teto não falha.
- Suíte completa: **278 passed**.

## Notas de operação

- A recoleta é um reparo de uma vez só — a **rota HTTP fica de fora por
  decisão** (CLI apenas); se um dia virar recorrente, nasce ali.
- Os backups das cópias usadas na verificação: `C:\Users\PICHAU\t25_antes.db`
  e `C:\Users\PICHAU\t25_depois.db` (pode apagar quando quiser).
- A Onda 3 (catálogo CATMAT, segundo eixo por código, vencedor em lote, PCA
  por catálogo) tem prompt próprio e **não** entrou aqui.
