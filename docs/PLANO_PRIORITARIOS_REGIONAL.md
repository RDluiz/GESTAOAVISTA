# Plano — Produtos prioritários: edição pontual + regionalização (UF × laboratório)

> **Status:** proposta para aprovação. Nada foi implementado.
> **Data:** 03/09/2026. **Revisão 2** (03/09/2026) — conferida contra o código
> e o `dados.db` reais.
> **Documento de decisão:** este arquivo + `docs/PNCP_MELHORIAS_BUSCA.md` (§2.1, §2.5).

> ### O que mudou na revisão 2
> A v1 estava tecnicamente correta no encaixe — os arquivos, funções e
> dependências que ela cita existem e fazem o que ela diz. A revisão corrigiu
> quatro coisas que a conferência contra o código e o banco derrubaram:
>
> 1. **Os dois recursos do plano se destruíam.** Manter a importação como
>    substituição total e introduzir edição pontual por `id` não coexiste: o
>    `id` é recriado a cada importação, e toda edição feita na tela — inclusive
>    as UFs digitadas à mão — some na importação seguinte. Virou a **T0**,
>    bloqueante.
> 2. **"Não existe edição pontual" era falso.** `alternar_monitoramento` existe
>    e tem rota desde antes deste plano.
> 3. **Duas das quatro linhas da tabela de regras não ocorrem** — 100% das
>    1.483 linhas têm laboratório preenchido.
> 4. **`monitorar` não é campo independente**: o import o DERIVA de `status`.

---

## 0. Verdade de base (medido em 03/09/2026 — não re-derive)

Contra `services/produtos_serv.py`, `services/oportunidades_service.py`,
`services/prospeccao_service.py`, `web/backend/app/routers/oportunidades.py` e
uma cópia consistente do `dados.db`.

| Fato | Valor | Onde |
|---|---|---|
| Importação é destrutiva | `DELETE FROM produtos_prioritarios` + `INSERT` | `produtos_serv.py:102` |
| `id` é `AUTOINCREMENT` | ids 1..1493 para 1.483 linhas; **a próxima importação gera 1494+** | `database.py` |
| Chave natural existente | `UNIQUE(nome, apresentacao)` | `database.py` |
| Edição pontual **já existe** | `alternar_monitoramento(db, molecula, monitorar)` + `POST /api/produtos/monitorar` | `produtos_serv.py:181`, `oportunidades.py:320` |
| `monitorar` é **derivado** de `status` no import | `ativo = status == "ATIVO"`; `monitorar = 1 if (ativo or monitorar_inativos) else 0` | `produtos_serv.py` |
| A varredura filtra `monitorar = 1` | confirmado nos DOIS leitores | `oportunidades_service.py:127`, `prospeccao_service.py:71` |
| `carregar()` usa `SELECT *` | `ufs_atuacao` aparece na API sem tocar no router | `produtos_serv.py` |
| Dependências citadas existem | `require_admin_ou_supervisor` (`deps.py:66`), `molecula_base` (`reme.py:112`), `analisar_apresentacao` (alias de `apresentacao.analisar`, `produtos_serv.py:21`) | — |
| Outro caminho de destruição | `produtos_prioritarios` está em `TABELAS_CONFIG`/`TABELAS_LIMPAVEIS` — a tela de limpeza apaga a tabela | `pncp_service.py:2735` |

**População (1.483 linhas):**

| | |
|---|---|
| moléculas distintas | 630 |
| `monitorar = 1` | 984 (todas com `status = Ativo`) |
| `monitorar = 0` | 499 (todas com `status = Inativo`) |
| **com `laboratorio` preenchido** | **1.483 — 100%** |
| laboratórios distintos | 113 |
| **moléculas com mais de um laboratório** | **100** (BEVACIZUMABE 6, ADALIMUMABE 5, ABIRATERONA 4, ENOXAPARINA SODICA 4, INFLIXIMABE 4) |

Duas leituras que decidem o desenho:

- **A regionalização tem população real.** O caso "mesma molécula, laboratórios
  diferentes por UF" não é hipotético: são 100 moléculas.
- **`status` e `monitorar` estão perfeitamente correlacionados hoje** (984/499,
  sem uma única divergência). Ou o toggle nunca foi usado, ou o efeito dele já
  foi apagado por uma reimportação. As duas explicações levam à mesma
  conclusão da T0.

> Achado lateral: existe uma molécula chamada **`NAN`** com 5 laboratórios — um
> "NaN" vazou para a coluna `molecula` na importação. Não é escopo deste plano,
> mas vale uma linha no backlog: ela entra no vocabulário da varredura.

---

## 1. Problema

A lista de **produtos prioritários** (o catálogo que dirige a varredura de
oportunidades) tem hoje **um** caminho de alteração em massa e **um** ponto de
edição individual:

1. **Importar planilha `.xlsx`** — substituição total (`DELETE` + `INSERT`).
2. **Alternar monitoramento** de uma molécula — já existe, por rota, mas cobre
   só o campo `monitorar` e opera **por molécula**, não por linha.

Consequências:

- **Não há edição pontual dos demais campos.** Para mudar o *status* de UM
  produto, ou o laboratório, é preciso reexportar a lista inteira e reimportar.
- **A reimportação é destrutiva.** Item que fique de fora da planilha nova é
  apagado. Um erro de célula custa itens.
- **A reimportação também apaga o que foi editado na tela.** O toggle de
  monitoramento sobrevive só até a próxima importação, porque o import
  **re-deriva `monitorar` de `status`**. Hoje isso é invisível porque o
  toggle aparentemente nunca divergiu; passa a ser visível — e caro — assim que
  a tela de edição existir.
- **Não existe regionalização.** O mesmo princípio ativo pode ser atendido com
  laboratórios diferentes por UF (Omalizumabe da **Novartis** na PB/CE, da
  **Celltrion** em SP/RJ) — a tabela não guarda UF de atuação.

A varredura busca **por molécula** (`WHERE monitorar = 1`), sem olhar
laboratório nem UF — e **isso não muda** (decisão: regionalização só enriquece,
nunca restringe a busca).

## 2. Objetivo

1. **Editar pontualmente** cada item (status, laboratório, marca, monitorar)
   sem reimportar a planilha.
2. **Adicionar / remover** itens individualmente.
3. **Regionalizar**: cada item declara as UFs onde atua com aquele laboratório
   (`ufs_atuacao`).
4. **Manter a importação por planilha**, agora aceitando a coluna opcional
   `ufs_atuacao` — **e sem destruir o que foi editado na tela**.

---

## 3. Modelo de dados

Adicionar **uma coluna** em `produtos_prioritarios`:

| Coluna | Tipo | Exemplo | Semântica |
|---|---|---|---|
| `ufs_atuacao` | `TEXT DEFAULT ''` | `'PB,CE'` | UFs onde o item atua com aquele laboratório. Vazio = sem restrição declarada. |

- Migração idempotente no `database.py` (`ALTER TABLE ... ADD COLUMN` em
  `try/except`, padrão R5/R7 do projeto).
- Índices existentes continuam valendo.

### 3.1 De quem é cada coluna (decidir ANTES de codar)

A T0 depende desta tabela. Sem ela, "preservar edições" não tem definição.

| Coluna | Dono | Na reimportação |
|---|---|---|
| `nome`, `apresentacao` | planilha | são a **chave**; identificam a linha |
| `descricao`, `principio_ativo`, `marca` | planilha | sobrescreve |
| `molecula`, `dose_mg`, `forma` | **derivadas** | recalculadas sempre |
| `laboratorio` | planilha | sobrescreve |
| `status` | planilha | sobrescreve |
| **`monitorar`** | **tela**, se divergiu de `status` | **preservado** |
| **`ufs_atuacao`** | **tela** | **preservado** |

Proposta acima; se o Luiz decidir diferente, a T0 muda junto.

---

## 4. Tarefas

### T0 — PRESERVAR A EDIÇÃO NA REIMPORTAÇÃO (bloqueante)

**Problema.** `importar` faz `DELETE` + `INSERT`. O `id` é `AUTOINCREMENT`:
depois do `DELETE` a tabela fica vazia e os `INSERT` recebem ids **novos**
(hoje 1..1493; a próxima importação gera 1494..2976). Portanto:

- `PATCH /api/produtos/{id}` só é estável **dentro de uma sessão** — o `id` não
  sobrevive a uma importação;
- toda edição feita na tela é **silenciosamente apagada** na importação
  seguinte, inclusive as UFs digitadas à mão;
- e a planilha não devolve o valor, porque `ufs_atuacao` só volta se alguém
  mantiver a coluna atualizada à mão — que é exatamente o trabalho que este
  plano quer eliminar.

Esta é a família de defeito que o projeto já pagou caro três vezes
(substituição destrutiva apagando trabalho humano: a decisão de NÃO zerar o
acervo, o "dia 366", a T2.5.2 que só tratou o fluxo novo). Vale a **R11**:
*toda migração que cria ou corrige dado precisa de DOIS caminhos — o do fluxo
novo e o do acervo existente.*

**Entrega.** Em `produtos_serv.importar`, antes do `DELETE`:

1. ler as colunas de propriedade da tela (§3.1) indexadas pela **chave natural
   `(nome, apresentacao)`** — que já é `UNIQUE`, não pelo `id`;
2. executar `DELETE` + `INSERT` como hoje;
3. reaplicar os valores preservados nas linhas cuja chave reapareceu;
4. devolver no resumo: `preservados`, e `perdidos` (linhas editadas cuja chave
   **não** veio na planilha nova) — nunca em silêncio.

**PORTÃO DE ACEITE.** Um teste que faz o ciclo inteiro: importa → edita
`ufs_atuacao` e `monitorar` pela função de serviço → **reimporta a mesma
planilha** → prova que os dois valores sobreviveram; e um segundo caso em que a
linha editada **não** vem na planilha nova → prova que ela é reportada em
`perdidos`. Sem este teste verde, a T1 não começa.

> **Não implemente a T1 antes da T0.** Uma tela que convida o usuário a editar
> e perde a edição na próxima importação é pior que não ter tela.

### T1 — Serviço: edição pontual

`services/produtos_serv.py`:

- `_COLUNAS`: aceitar `ufs_atuacao` (aliases `"UFS"`, `"UF ATUACAO"`,
  `"UF DE ATUACAO"`); `_COLS_BD`: incluir a coluna.
- `importar`: ler e normalizar `ufs_atuacao` (maiúsculas, sem espaços:
  `PB, CE` → `PB,CE`), validar contra a lista das 27 UFs, e **rejeitar** sigla
  inválida em vez de gravar.
- `atualizar_item(db, id, campos) -> dict` — `UPDATE` por `id`. Campos:
  `status`, `nome`, `descricao`, `laboratorio`, `marca`, `apresentacao`,
  `monitorar`, `ufs_atuacao`. Se `principio_ativo`/`apresentacao` mudar,
  **recalcula** `molecula`/`dose_mg`/`forma` (reusa `molecula_base` de
  `reme.py` e `analisar_apresentacao` de `apresentacao.py`).
- `adicionar_item(db, dados) -> dict` — `INSERT` com a mesma derivação do
  import.
- `remover_item(db, id) -> int` — `DELETE` por `id`.
- `resumo`: incluir `com_regionalizacao` (itens com `ufs_atuacao` não vazio).
- **Não muda** a leitura da varredura.

> **Atenção ao editar `principio_ativo`.** Ele alimenta `molecula`, que é o
> vocabulário da varredura do PNCP — os prioritários são 647 das 1.307 entradas
> do vocabulário curado. Não é campo cosmético: mexer nele desloca a linha de
> base que a Onda 4 está medindo. Se a Onda 4 estiver em andamento, alinhe
> antes.

### T2 — API

`web/backend/app/routers/oportunidades.py` (`produtos_router`):

- `PATCH /api/produtos/{id}` · `POST /api/produtos` · `DELETE /api/produtos/{id}`
- Todos com `Depends(require_admin_ou_supervisor)`.
- `GET /api/produtos/` já devolve `id` + `SELECT *` → ganha `ufs_atuacao` sem
  mudança.

### T3 — Frontend

`web/frontend/src/components/OportunidadesTab.jsx`:

- Botão **"Gerenciar"** no card "Produtos monitorados", ao lado de
  "Importar lista".
- **Modal custom** (padrão do projeto, sem lib) "Gerenciar produtos": tabela com
  busca, filtro de status e paginação; editar (status, laboratório, marca, UF de
  atuação, monitorar); adicionar; remover com confirmação; recarrega `resumo` e
  lista após cada ação.
- **Importar planilha**: mantido. O diálogo passa a **avisar** quais edições de
  tela serão preservadas e quais linhas editadas não vieram na planilha
  (`perdidos` da T0), antes de confirmar.

---

## 5. Regras de negócio (corrigidas contra o dado real)

Na v1 esta tabela tinha quatro linhas, e **as duas de "laboratório vazio" não
ocorrem em nenhuma linha do banco** — 100% dos 1.483 itens têm laboratório
preenchido. A regra "lab vazio + UF preenchida → UF ignorada" era pior que
inútil: mandava o sistema **descartar em silêncio** um dado que o usuário
acabou de digitar.

| Situação | Ocorrências hoje | Significado |
|---|---|---|
| `laboratorio` preenchido, `ufs_atuacao` vazia | **1.483** | Atua com aquele lab, **sem restrição de UF declarada** |
| `laboratorio` preenchido, `ufs_atuacao = PB,CE` | 0 (novo) | Atua com aquele lab **em PB e CE** |
| `laboratorio` vazio, `ufs_atuacao` vazia | 0 | Sem lab declarado; sem restrição |
| `laboratorio` vazio, `ufs_atuacao` preenchida | 0 | **RECUSAR na gravação** — UF sem laboratório não tem significado. Erro na API e mensagem na tela; nunca gravar e ignorar |

A **varredura não muda**: continua procurando a molécula em todas as UFs. A
regionalização é **metadado de apoio**, não filtro de busca — decisão do Luiz
(evita perder oportunidade nova).

---

## 6. Testes

**`tests/test_produtos_serv.py`** (novo):

- **T0 (o que decide a onda):** importa → edita `ufs_atuacao` e `monitorar` →
  **reimporta a mesma planilha** → os dois valores sobreviveram;
- **T0, o outro lado:** linha editada que NÃO vem na planilha nova é reportada
  em `perdidos`;
- `atualizar_item` muda status/lab/ufs e **recalcula** `molecula`;
- `adicionar_item` insere e deriva `molecula`/`dose_mg`/`forma`;
- `remover_item` apaga por `id`;
- `importar` com coluna `ufs_atuacao` persiste o valor normalizado;
- `ufs_atuacao` com sigla inválida é **recusada**;
- `laboratorio` vazio + `ufs_atuacao` preenchida é **recusado**;
- editar `ufs_atuacao` **não** altera a varredura (molécula continua listada
  com `monitorar = 1`).

**`tests/test_rbac_rotas.py`**: adicionar as rotas novas à lista de
admin/supervisor.

## 7. Verificação (end-to-end)

1. Migração: suíte passa, `PRAGMA table_info` mostra `ufs_atuacao`.
2. **Ciclo de preservação** no banco real (cópia): importar a planilha atual,
   editar 3 itens pela API, reimportar a MESMA planilha, conferir que os 3
   sobreviveram e que `preservados = 3`.
3. Serviço: testes de `produtos_serv`.
4. API: com token admin, `PATCH/POST/DELETE /api/produtos*` → 200 e persistência.
5. Frontend: "Gerenciar" → editar lab+UF, adicionar, remover; card de resumo
   atualiza; varredura continua listando a molécula.
6. Regressão: suíte completa verde.

## 8. Fora de escopo (deliberado)

- **Não** mudar a varredura (continua por molécula, `monitorar = 1`).
- **Não** criar tela de consulta CATMAT (plano futuro).
- **Não** mudar o formato da planilha além da coluna opcional `ufs_atuacao`.
- **Não** usar a regionalização para filtrar/priorizar ainda (decisão do Luiz:
  só enriquecer, por ora).
- **Não** tratar a molécula `NAN` (5 laboratórios) — backlog separado.
- **Não** proteger a tabela contra a tela de limpeza
  (`TABELAS_LIMPAVEIS`). Fica registrado como risco conhecido: ela apaga
  `produtos_prioritarios` inteira, edições incluídas.

## 9. Nota sobre o valor entregue

Vale dizer com clareza, porque muda a prioridade: a §8 mantém a regionalização
sem filtrar e sem priorizar "por ora". Somando, a entrega imediata é **uma
coluna nova mais uma tela de CRUD**, e o campo UF ainda não muda comportamento
nenhum do sistema.

O valor concreto e imediato está na **edição pontual** — que resolve uma dor
real (reimportar a lista inteira para mudar um status) e, com a T0, passa a ser
confiável. A regionalização é **preparação**: os 100 casos de molécula com mais
de um laboratório dizem que o dado existe e vale capturar, mas o retorno só
aparece quando alguma tela usar a UF.

Se for preciso cortar escopo, o corte natural é a T3 (a modal completa, com
busca/filtro/paginação, é o maior item do plano) — não a T0.
