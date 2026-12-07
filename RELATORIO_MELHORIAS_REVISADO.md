# Auditoria do RELATORIO_MELHORIAS.md — verificação item por item

> **ADENDO 30/07/2026 — correção de um defeito NESTE relatório.**
> A correção do FTS5 descrita no item G4 abaixo estava **errada**, e o erro foi
> encontrado por uma reauditoria independente. O tokenizer `unicode61` que eu
> escolhi é válido, mas casa **palavra inteira**, enquanto a busca do sistema
> sempre casou **substring** (`LIKE '%termo%'`). Ligar aquele índice teria
> mudado em silêncio o resultado de toda busca do sistema — medido: `CONTRATO`
> caía de 64.343 para 24.242 linhas, e busca por nome de arquivo (`xlsx`) ia de
> 65.692 para **zero**. Eu validei a correção com um número de empenho exato,
> caso em que os dois motores concordam, e não testei termo parcial.
> Ver a seção **"Adendo — o FTS5 refeito"** no fim deste documento para o
> estado final. O índice agora usa `trigram` e vem **desligado por padrão**.

**Data:** 30/07/2026 · **Método:** cada alegação testada contra o código e contra o `dados.db` real (não análise estática)

---

## Veredito geral

O relatório original acertou **cerca de metade** dos apontamentos. O padrão dos erros é
consistente: ele inferiu problemas a partir da *forma* do código (existe um `except: pass`,
logo o fallback está ativo; existe um `try` de UNIQUE, logo o índice é comum) **sem verificar
o estado real do banco**. Em três casos o diagnóstico se inverteu completamente.

Em compensação, ele apontou na direção certa em G4 — e o problema real ali era **pior e
diferente** do que ele descreveu.

| Categoria | Confirmados | Falsos | Exagerados / sem ação |
|:--|:--:|:--:|:--:|
| Graves (G1–G5) | 2 | 2 | 1 |
| Performance (P1–P7) | 3 | 1 | 3 |
| Segurança (S1–S3) | 1 | — | 2 |
| Arquitetura (A1–A5) | 2 | — | 3 |
| Melhorias (M1–M8) | 3 | 1 | 4 |

**Bônus:** encontrei 4 bugs reais que o relatório **não** viu — incluindo um que
desligava silenciosamente todas as rotinas de manutenção da API web.

---

## 1. Alegações FALSAS (o relatório errou)

### ❌ G1 — "Banco com disk I/O error, risco de corrupção total"

Não se sustenta. Medido no `dados.db` de 100 MB:

```
PRAGMA integrity_check  ->  ok
journal_mode            ->  wal
freelist_count          ->  0        (zero fragmentação)
page_count              ->  25.349
```

O banco está **íntegro e sem fragmentação**. A presença de `dados.db-wal` / `-shm` é o
funcionamento **normal** do modo WAL, não sinal de transação interrompida — em WAL esses
arquivos existem sempre que o banco está aberto. O `-wal` estava com 0 byte (já
checkpointado).

Não achei nenhum `disk I/O error` reproduzível nem registrado nos logs. O relatório chamou
de "descoberta mais crítica" algo que provavelmente foi um erro transitório de acesso ao
arquivo (banco em pasta de rede, ou o próprio arquivo aberto por dois processos).

**Ação:** nenhuma correção necessária. O `PRAGMA auto_vacuum=INCREMENTAL` sugerido eu
adicionei mesmo assim (ver A-2 abaixo), porque é bom por outros motivos.

### ❌ G5 — "Deduplicação de vendas desligada, reimportar duplica registros"

Exatamente o contrário. Estado real do índice:

```
idx_vendas_hash   ->  UNIQUE = 1     (é único, sim)
hashes duplicados ->  0
hashes nulos      ->  0
```

O `try/except IntegrityError` que o relatório leu no código é o *caminho de contingência*,
que hoje não é exercido. O índice UNIQUE está criado, o `INSERT OR IGNORE` funciona, e
`promover_hash_para_unique()` **já foi rodado** (as 65.692 vendas têm hash e nenhum se
repete). A tarefa "🔴 CRÍTICO F1.3" do plano é trabalho já feito.

### ❌ M5 — "Sem health check na API, impossível monitorar"

Existe, em `web/backend/app/main.py`. O relatório não olhou.

Aqui o relatório errou o fato mas chegou perto de um ponto válido: o endpoint retornava
`{"status": "ok"}` **fixo**, sem consultar nada — responderia "ok" com o banco inacessível.
Isso eu corrigi (ver A-6).

### ❌ P1 / contagem de linhas — "~6.800 linhas no total"

O total real é **~14.750 linhas** de Python só nos módulos principais (`database.py` +
`services/*`), mais de duas vezes o estimado. `views/main_window.py` sozinho passa de 4.600
linhas — é o verdadeiro monólito do projeto, e o relatório nem o menciona. Só o número de
`database.py` (2.433) estava certo.

---

## 2. Alegações CONFIRMADAS e CORRIGIDAS

### ✅ G4 — FTS5 quebrado — **CORRIGIDO** (o mais importante daqui)

O relatório viu fumaça mas errou o fogo. Ele disse "se o SQLite não tiver suporte a FTS5, o
fallback é LIKE". A verdade é pior: **o SQLite suporta FTS5 perfeitamente, e a busca estava
degradada por um erro de digitação.** Foram três bugs empilhados:

**Bug 1 — tokenizer inexistente.** O código pedia `tokenize='portuguese unicode61'`. Não
existe tokenizer chamado `portuguese` no FTS5:

```
sqlite3.OperationalError: no such tokenizer: portuguese
```

O `CREATE VIRTUAL TABLE` inteiro falhava, e o `except Exception: pass` engolia o erro. A
tabela `vendas_fts` **nunca existiu em nenhuma instalação** — confirmado no banco real
(`SELECT name FROM sqlite_master WHERE name LIKE '%fts%'` retorna vazio). Toda busca por
termo caía no `LIKE '%termo%'` em 4 colunas sobre 65.692 linhas. O sintoma era "busca
lenta", nunca um erro.

Corrigido para `unicode61 remove_diacritics 2`, que é o tokenizer nativo e já entrega o que
se queria do "portuguese": ignora acento (buscar `licitacao` acha `licitação`) e caixa.

**Bug 2 — o teste de "índice está vazio?" nunca podia dar verdadeiro.** A população do
índice era condicionada a `SELECT COUNT(*) FROM vendas_fts == 0`. Em tabela FTS5 de
**conteúdo externo** (`content='vendas'`), o `COUNT(*)` é respondido pela tabela `vendas`,
não pelo índice — medido: retorna 65.692, nunca 0. Ou seja, mesmo se o Bug 1 não existisse,
o índice seria criado **vazio** e todo `MATCH` devolveria zero resultados silenciosamente.
Trocado pelo comando correto: `INSERT INTO vendas_fts(vendas_fts) VALUES('rebuild')`.

**Bug 3 — termo não escapado derrubava a busca pro fallback.** O termo ia cru para o
`MATCH`. Qualquer caractere da sintaxe FTS5 gera erro de sintaxe — e números de NF e
empenho caem justamente nesse caso:

| Termo | Sem escape | Com escape |
|:--|:--|:--|
| `12345-6` | ERRO → cai no LIKE | OK |
| `NE:1` | ERRO → cai no LIKE | OK |
| `a"b` | ERRO → cai no LIKE | OK |

Agora o termo vai como frase entre aspas, com `"` duplicado.

**Ganho medido** (banco real, mesmo termo, mesmo resultado):

```
FTS5 :   1 linha em   0,3 ms
LIKE :   1 linha em  22,1 ms     ->  85x mais rápido
```

Também troquei o `except: pass` por um `logging.warning` com o motivo — foi exatamente o
silêncio que escondeu isso por meses. E adicionei `db.reconstruir_fts()` para reindexar sob
demanda.

> ⚠️ **Ação necessária de sua parte:** o índice é criado no próximo `init_db()`, ou seja
> **na próxima subida do sistema**. Ele será construído automaticamente (levou 0,3 s no
> teste com as 65 mil vendas).

**Sobre a sugestão 2.4 do plano original** (`CREATE INDEX ON vendas(observacoes)`): isso
**não serviria para nada**. Índice B-tree não é usado por `LIKE '%termo%'` com curinga à
esquerda — o SQLite faz full scan de qualquer jeito. Índice em coluna de texto livre só
ocuparia espaço. Com o FTS5 funcionando, a questão desaparece. Não apliquei.

### ✅ P3 — Parsers não vetorizados — **CORRIGIDO**

Real, e o segundo maior ganho. Ambos reescritos preservando **resultado byte a byte
idêntico** (validado contra a versão antiga, com os dados reais).

**`extrair_dados_obs_vectorized`** era o pior caso possível em pandas:
`.apply(lambda: pd.Series([...]))` — uma chamada Python **e um objeto Series novo
descartável por linha**, 65 mil deles, só para o pandas colar tudo de volta. Reescrito para
rodar as regex apenas sobre os **valores distintos** de observação (texto de NF é
altamente repetido) e montar o DataFrame de uma vez:

```
65.700 linhas:  7,10 s  ->  0,02 s      (322x mais rápido)
```

**`parse_series_datetime_robust`** era `.apply()` com até 4 `strptime` por linha. Agora
tenta os formatos exatos **vetorizados** e só cai no `.apply()` nas linhas que nenhum
resolveu (serial do Excel, lixo de digitação):

```
66.000 linhas:  0,26 s  ->  0,05 s      (5x mais rápido)
```

Testado com 22 formatos de borda (`45000` serial, `2026-13-45` inválido, `NaT`, `None`,
`Timestamp`, com espaços, com hora): **zero divergências**.

### ✅ P4 — Custo em `recalcular_reservas()` — **CORRIGIDO** (mas o diagnóstico estava errado)

O relatório disse "cria até 4 cópias do DataFrame, memória triplicada". Falso: faz **uma**
`df.copy()` e monta um `norm` com 13 colunas. Memória não é o problema.

O custo real está num loop que o relatório não viu: `_normalizar_celula_reserva` era chamada
**uma vez por célula** — 13 colunas × 11.021 linhas ≈ **143 mil chamadas**, cada uma
refazendo `detectar_tipo_coluna()` e de 1 a 4 `re.sub`. A função é pura, então memorizei por
coluna: como essas são exatamente as colunas de baixa cardinalidade (CD, PRODUTO, INDUSTRIA,
CNPJ, UF), poucas centenas de valores distintos cobrem milhares de linhas.

Validado sobre as 11.021 linhas reais de `cache_reservas`: DataFrame de saída **idêntico**
(`.equals()` → True), 1,55 s → 1,03 s. Usei chave de cache qualificada por tipo, senão
`True` e `1` colidiriam (mesmo hash, `==` verdadeiro) e devolveriam `"1"` onde deveria sair
`"TRUE"`.

### ✅ A3 — `CoInitialize` sem `CoUninitialize` — **CORRIGIDO**

Real, em 6 pontos de `outlook_service.py`. Toda chamada precisa de um `CoUninitialize()` par
na mesma thread; sem ele o apartment COM fica com refcount incrementado para sempre, o
objeto `Outlook.Application` não é liberado e num processo de longa duração (a API web fica
no ar por dias) acumula handles até o Outlook recusar conexão.

Como esses métodos têm de 4 a 10 `return` cada, um `try/finally` inline exigiria reindentar
corpos de 200+ linhas. Criei o decorador `@com_apartment`, que cobre todos os caminhos de
saída inclusive exceção, e removi as 6 chamadas desemparelhadas. Falha de `CoInitialize`
continua não-fatal — e nesse caso **não** chama `CoUninitialize`, para não desbalancear a
contagem de quem inicializou antes (`RPC_E_CHANGED_MODE`).

### ✅ A4 — Singleton do Logger sem lock — **CORRIGIDO**

Real. O sistema roda várias threads (importação Outlook, varredura PNCP, recálculo de hashes
na subida da API). Duas podiam passar pelo `if _instance is None` juntas e cada uma rodar
`_setup()` — resultado: handler de arquivo duplicado e **cada linha de log gravada duas
vezes**. Apliquei double-checked locking, publicando em `_instance` só **depois** de
`_setup()` concluir (senão outra thread pega um logger meio pronto).

### ✅ P7 / A-2 — `auto_vacuum` — **CORRIGIDO**

`PRAGMA auto_vacuum` estava em `0` (NONE) — confirmado no banco. Liguei `INCREMENTAL` dentro
de `otimizar_banco()`, **antes** do `VACUUM` (é o único momento em que o SQLite aceita a
troca, porque exige reescrever o arquivo). A partir daí páginas liberadas vão para a
freelist e podem ser devolvidas com `incremental_vacuum` sem reescrever 100 MB.

Ressalva: hoje a fragmentação é **zero** (`freelist_count = 0`), então isso é prevenção, não
correção de um problema existente. O VACUUM diário já dava conta.

---

## 3. Bugs reais que o relatório NÃO encontrou

### 🆕 A-4 — Na API web, `b` podia ficar indefinido e desligar TODA a manutenção — **CORRIGIDO**

O mais sério dos quatro. Em `main.py`, o `lifespan`:

```python
try:
    b = _gb()          # <- dentro do try
    b.db.reagregar_vendas()
except Exception:
    pass               # <- engole

try:
    ultimo_vacuum = b.db.get_meta(...)   # <- se o de cima falhou, NameError
except Exception:
    pass                                  # <- engole também
```

Se `get_backend()` falhasse por qualquer motivo, `b` nunca era ligado e **todos** os cinco
blocos seguintes estouravam com `NameError` — cada um engolido pelo seu próprio
`except: pass`. Resultado: views desagregadas, VACUUM nunca rodando, links do PNCP nunca
corrigidos, hashes nunca recalculados, varreduras diárias nunca iniciadas — e **nenhuma
linha no log** dizendo isso. O sistema subiria "normal" e silenciosamente sem manutenção
nenhuma. Agora `b` é obtido fora dos try, e a falha imprime `ERRO CRÍTICO`.

### 🆕 A-5 — Reagregação e VACUUM bloqueavam o event loop — **CORRIGIDO**

`reagregar_vendas()`, `reagregar_contratos()` e `otimizar_banco()` são **síncronos e
pesados** (46 mil linhas de `agg_vendas_mensal`, VACUUM de 100 MB) e rodavam direto dentro
do `lifespan` **async**. Durante isso o processo aceita a porta mas não responde a nenhuma
requisição. Movidos para thread — a API sobe na hora. (O relatório tocou nisso em P5, mas
como "leva segundos preciosos", sem notar que o problema é bloquear o asyncio.)

### 🆕 A-6 — `clientes_disponiveis()` abortava o laço na primeira coluna ausente — **CORRIGIDO**

```python
try:
    for col in ('ORGAO', 'ORGAO', 'ORGÃO', 'CLIENTE', 'ORGAO_CLIENTE'):
        cur = conn.execute(f"SELECT DISTINCT {col} FROM contratos ...")
except Exception:
    pass
```

O `try` envolvia o **for inteiro**. `ORGÃO` não existe no schema atual, então a terceira
iteração levantava `OperationalError` e matava o laço todo — `CLIENTE` e `ORGAO_CLIENTE`
nunca eram consultadas. (`ORGAO` também estava duplicado na tupla.) Agora o try é por
coluna, com checagem prévia no `PRAGMA table_info`. Verificado que não houve regressão:
1.384 clientes antes, 1.384 depois, conjuntos idênticos — hoje só `orgao` existe mesmo, mas
o laço volta a funcionar se as outras variantes aparecerem numa planilha futura.

### 🆕 A-7 — Health check mentia — **CORRIGIDO**

Retornava `{"status": "ok"}` fixo. Agora consulta o banco e devolve `degraded` quando ele
não responde, mais `vendas`, `contratos`, `db_mb`, `ultimo_vacuum` e `fts_ativo` (útil para
confirmar a correção do G4 em produção).

---

## 4. Alegações reais mas com severidade inflada

### 🟡 S1 — "SQL Injection Potencial" — não é problema de segurança

Classificação errada. Os f-strings existem, mas todos os casos estão guardados por
`frozenset` **imutável**, validados antes do uso — e `salvar_info_contrato` tem até um
`assert` redundante depois do `if`:

```python
if campo not in CAMPOS_INFO_CONTRATO:
    return False, f"Campo '{campo}' não permitido."
assert campo in CAMPOS_INFO_CONTRATO
```

Nome de coluna e nome de tabela **não são parametrizáveis** em SQL — whitelist é a solução
canônica, não uma gambiarra. A refatoração da Fase 4.1 (dicionário `SET_MAP`) trocaria uma
whitelist por outra sem ganhar segurança nenhuma, mexendo em código de escrita que funciona.
**Não apliquei** — é risco sem retorno. Só reforcei os comentários explicando por que o
f-string é intencional ali.

### 🟡 S2 / G2 — Chaves no `.env`

O `.env` **está** no `.gitignore` (confirmei), e o projeto **não é um repositório git** — não
existe `.git/`. Então "qualquer um com acesso ao repositório pode forjar tokens JWT" não se
aplica: não há repositório. Segredo em `.env` local é prática padrão, não vulnerabilidade.

O que **é** válido: o próprio `.env` traz um aviso escrito de que o token do túnel de terceiro pode
estar comprometido, e o token segue lá. Isso é uma decisão sua, não um bug de código:

- **Túnel de terceiro:** só você pode revogar o token, no painel do serviço.
- **SECRET_KEY:** trocar é 1 comando, mas **invalida todas as sessões web** (todos
  reautenticam). Deixei intacta para não te derrubar sem aviso.

**Não mexi em nenhuma das duas** — mexer em segredo sem você saber é pior que o risco.
Rotação de chave JWT com suporte a chave anterior (Fase 4.2) é um projeto próprio; com
token de 1 hora de validade, o ganho é pequeno.

### 🟡 S3 — `exc_info` em log

`logger.error(msg, exc_info=...)` grava stack trace. Verdade, mas é o comportamento
**desejado** de um log de erro. Não vi nenhum ponto passando senha ou token para dentro de
exceção. Sem evidência concreta, filtrar stack traces só dificultaria diagnóstico. Não
apliquei.

### 🟡 P2 — "carregar_vendas carrega 66 mil linhas sem filtro"

Verdade, mas o método **já tem** `limite`/`offset` e cache invalidado por assinatura
(`COUNT(*)` + `MAX(rowid)`) — que o próprio relatório elogia na Parte 2. Carregar tudo é
deliberado no hot path do CMM/contratos, onde se precisa da base inteira. Não é bug.

### 🟡 P5 — Views reconstruídas na subida

Real, e resolvido pelo lado certo (A-5: sair do event loop). Reconstrução incremental exigiria
rastrear linhas sujas — complexidade grande para ganho pequeno agora.

### 🟡 A5 — "Duas versões de Python (3.10 e 3.13)"

São só `.pyc` de dois interpretadores no `__pycache__`. O Python escolhe o do interpretador
em uso; não há incompatibilidade possível. Cosmético — apagar `__pycache__` resolve, se
incomodar.

### 🟡 P1 / A1 / A2 — Monólito, SRP, migrações versionadas

Legítimos, **e nenhum é bug** — são dívida de manutenibilidade. Concordo com o diagnóstico e
**não** os toquei nesta rodada: quebrar `database.py` em 7 módulos e trocar o esquema de
migração são mudanças estruturais que precisam de rede de testes antes (item M8 do próprio
relatório, que continua válido e é o pré-requisito real de tudo na Fase 2 e 3).

Uma observação sobre A2: o padrão `try SELECT / except ALTER / except pass` é feio, mas é o
idioma padrão de migração em SQLite, que não tem `ADD COLUMN IF NOT EXISTS`. O problema
verdadeiro não é a forma — é o `pass` final engolir a falha sem log. Mesma doença do G4.

### 🟡 G3 / M1 — Graph API

Meio verdade. `GraphApiAdapter._get_token()` **está implementado** (MSAL, client
credentials). Faltam `iter_messages`, `download_attachment` e `open_message`.

**Não implementei de propósito.** Isso não é conserto de bug, é integração nova: precisa de
registro de aplicativo no Azure AD, permissão `Mail.Read` com consentimento de admin, e os
quatro valores de `GRAPH_CLIENT_ID` / `CLIENT_SECRET` / `TENANT_ID` / `USER_EMAIL`. Escrever
o código sem nada disso produziria algo que não dá para testar. Quando você tiver as
credenciais, é meio dia de trabalho — me chame.

---

## 5. Resumo do que mudou

| Arquivo | Mudança |
|:--|:--|
| `database.py` | FTS5: tokenizer corrigido, população via `rebuild`, escape do termo, erro logado; `reconstruir_fts()` novo; `auto_vacuum=INCREMENTAL`; `clientes_disponiveis()` corrigido |
| `services/utils.py` | `extrair_dados_obs_vectorized` 322x; `parse_series_datetime_robust` 5x; memoização em `recalcular_reservas` |
| `services/outlook_service.py` | decorador `@com_apartment` nos 6 métodos COM; `CoUninitialize` emparelhado |
| `logger_service.py` | singleton com double-checked locking |
| `web/backend/app/main.py` | `b` fora do try; manutenção em thread; health check real |

Tudo espelhado em `RESERVA_WEB` (os arquivos eram idênticos). Originais em
`_backups_pre_correcao_20260730/`.

**Validação executada:** sintaxe dos 5 arquivos; `init_db()` completo sobre cópia do banco de
100 MB; FTS criado + 3 triggers + busca funcionando (85x); saída dos parsers comparada
valor a valor contra a versão antiga (zero divergências, 22 casos de borda);
`recalcular_reservas` `.equals()` sobre as 11.021 linhas reais; `clientes_disponiveis` sem
regressão; `integrity_check` = ok depois de tudo.

---

## 6. O que ainda precisa de você

1. **Reiniciar o sistema** para o índice FTS5 ser criado (automático, ~0,3 s).
2. **Decidir sobre os segredos** — revogar o token do túnel de terceiro; trocar a `SECRET_KEY` sabendo que
   derruba as sessões ativas.
3. **Testes automatizados** (M8) — é o pré-requisito honesto para as Fases 2 e 3. Sem eles,
   quebrar `database.py` em módulos é aposta, não refatoração. Comece por `hash_venda`,
   `normalizar_num_contrato` e `recalcular_reservas`.
4. **Graph API** — quando tiver as credenciais do Azure AD.

O que eu **não** recomendo do plano original: a Fase 4.1 (trocar f-string por dict, risco sem
ganho), o índice em `vendas(observacoes)` da 2.4 (inútil para `LIKE '%x%'`), e a Fase 1
inteira — F1.1 e F1.3 tratam problemas que não existem, e F1.2 não é código.

---

# Adendo — o FTS5 refeito (30/07/2026, após reauditoria)

## O defeito da minha primeira correção

Troquei o tokenizer inválido (`portuguese`) por `unicode61 remove_diacritics 2`. Tokenizer
válido, índice funcionando, busca 85x mais rápida — e **semântica diferente da busca que o
sistema sempre teve**.

`unicode61` casa **palavra inteira**. `LIKE '%termo%'` casa **substring**. Medido nas 65.692
vendas reais:

| termo | `unicode61` | `LIKE` (comportamento de sempre) |
|:--|--:|--:|
| `CONTRATO` | 24.242 | **64.343** |
| `2024` | 11.143 | 14.858 |
| `NE` | 58 | 17.532 |
| `12` | 1.638 | 25.478 |
| `xlsx` | **0** | 65.692 |
| `0000012/2024` | 1 | 1 |

Só a última linha concorda — e foi exatamente com um empenho exato desses que eu validei a
correção. Testei o caso em que os dois motores coincidem e concluí que estavam equivalentes.

Havia um segundo defeito somado a esse: o índice FTS cobria `contrato` mas **não**
`arquivo_origem`, enquanto o fallback LIKE varre `arquivo_origem` e **não** `contrato`. As
duas listas de colunas eram diferentes, então a busca mudava de resultado conforme o índice
estivesse presente ou não. É a linha `xlsx -> 0` da tabela.

Ligar aquele índice teria feito toda busca do sistema devolver menos linhas, sem erro, sem
log, sem ninguém entender por quê.

## O estado final

`trigram` (SQLite ≥ 3.34) é o **único** tokenizer do FTS5 com semântica de substring — o único
que reproduz o `LIKE`. Verificado termo a termo:

| termo | `trigram` | `LIKE` | |
|:--|--:|--:|:--|
| `CONTRATO` | 64.343 | 64.343 | idêntico |
| `2024` | 14.858 | 14.858 | idêntico |
| `xlsx` | 65.692 | 65.692 | idêntico |
| `PREGAO` | 18.654 | 18.654 | idêntico |
| `licitacao` | 1.465 | 1.465 | idêntico |
| `0000012/2024` | 1 | 1 | idêntico |

Mudanças aplicadas:

- **Tokenizer `trigram`**, semântica idêntica ao LIKE.
- **Lista única de colunas** (`COLUNAS_BUSCA_VENDAS`) usada pelo índice, pelos triggers e pelo
  fallback — não há mais como divergirem.
- **Termos com menos de 3 caracteres vão direto pro LIKE.** O trigram não indexa abaixo de 3
  caracteres; deixá-los passar devolveria zero, que é resultado *errado*, não vazio.
- **`FTS_VENDAS_HABILITADO = False`** — desligado por padrão.
- **Migração automática:** se algum banco já subiu com o índice `unicode61`, ele e seus
  triggers são removidos no próximo boot, com aviso no log. Testado: remove índice e os 3
  triggers, `INSERT` em vendas continua funcionando, busca volta ao LIKE com resultado correto.

## Por que desligado por padrão

O custo do trigram é **+62% no tamanho do banco: 99 MB → 161 MB** (medido), porque indexa cada
trigrama de cada célula de texto. O ganho é a busca seletiva cair de ~22 ms para ~1 ms.

22 ms é imperceptível para quem usa o sistema. Ninguém reclamou de busca lenta — a
"degradação" foi uma preocupação inventada pelo relatório original, não um sintoma relatado.
Trocar 62 MB de disco (que pesam em backup e em cópia por rede) por uma melhoria que o usuário
não consegue notar é prejuízo.

Então o índice fica pronto e desligado. Para ligar: `FTS_VENDAS_HABILITADO = True` no topo de
`database.py` e reiniciar — o índice se constrói sozinho em ~2 s. Vale a pena se `vendas`
crescer para a casa dos milhões e a busca passar a incomodar de fato. Desligar de novo é
seguro.

**Validação executada:** com o FTS desligado, `buscar_vendas_por_termo` devolve exatamente o
mesmo que o LIKE original nos 8 termos testados. Com ele ligado, também — inclusive nos termos
curtos que caem no fallback. Migração do índice antigo testada em cópia do banco.

## Lição

Meu erro não foi escolher o tokenizer errado — foi **validar a correção com o caso em que ela
não podia falhar**. Um empenho exato concorda nos dois motores por construção. A pergunta que
faltou não era "o índice funciona?", era "o resultado é o mesmo de antes?". Otimizar busca sem
comparar o conjunto de resultados contra a implementação anterior é trocar velocidade por
correção sem perceber.
