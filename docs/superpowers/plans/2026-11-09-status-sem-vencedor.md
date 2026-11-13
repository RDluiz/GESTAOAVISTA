# Status SEM_VENCEDOR (fracassado / deserto / anulado) — plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans, tarefa por tarefa. Passos com `- [ ]`.

**Objetivo:** fazer o cruzamento PNCP × Contratos distinguir "o PNCP ainda não divulgou quem venceu" (INDEFINIDO) de "ninguém venceu: item fracassado, deserto ou anulado" (SEM_VENCEDOR), usando a situação do item que já está gravada em `pncp_itens_cache`, sem nenhuma chamada nova ao PNCP.

**Arquitetura:** (1) a situação do item (`situacaoCompraItemNome`) passa a viajar do item do PNCP até `pncp_cruzamentos.situacao_item` (coluna nova, `ALTER TABLE` condicional); (2) uma função pura `status_do_item` decide ABERTO / SEM_VENCEDOR / NOSSO / CONCORRENTE / INDEFINIDO e substitui a expressão inline de `_linha_cruzamento`; (3) `carregar_flags` propaga SEM_VENCEDOR para o olho só quando nenhum achado posterior está pendente; (4) um backfill offline (`scripts/backfill_situacao_item.py`, dry-run por padrão) corrige as 4.443 linhas INDEFINIDO já gravadas; (5) a tela ganha a cor laranja, chip e legenda, e o rótulo falso "Sem vencedor" do INDEFINIDO vira "Resultado não divulgado".

**Stack:** Python 3 / sqlite3 puro (sem ORM) em `services/pncp_service.py` e `database.py`; React em `web/frontend/src/utils/pncp.js`, `components/DataTable.jsx`, `components/PncpTab.jsx`; pytest com fixture `db_vazio`.

**Medição que motiva (09/11/2026, `dados.db`, só leitura):** 4.443 linhas INDEFINIDO com proposta encerrada; no cache de itens, 1.136 Fracassado + 727 Deserto + 96 Anulado/Revogado/Cancelado = **1.959 (44%) sem vencedor por natureza**; 2.459 "Em andamento"; 24 "Homologado" sem resultado publicado; 1 sem item no cache. Itens coletados em set–out/2026.

## Restrições globais

- Código, comentários, docstrings, commits em português; comentário de decisão com data ("ADICIONADO em 09/11/2026: …") em cada trecho alterado.
- **`services/molecula_norm.py` não é tocado.** Nada aqui mexe em régua de molécula nem na busca do PNCP.
- Testes são de caracterização: valor esperado vem de EXECUTAR; quebre o código uma vez para ver o teste acusar. Banco de teste é sempre `db_vazio`; `dados.db` só é escrito pelo backfill, rodado pelo Luiz, com "banco ocupado" antes e "banco livre" depois.
- Esquema: coluna nova entra por `ALTER TABLE ... ADD COLUMN` condicionado à ausência da coluna (padrão de `database.py:1276-1282`), nunca por recriar a tabela.
- Commits `tipo(escopo): descrição`, arquivo por arquivo (`git add <arquivo>`), nunca `git add -A`. Git pelo `device_bash` só com a receita de mover `.lock` antes (memória `repo_git_crlf`); de preferência o Luiz commita no Windows.
- `encerramento_proposta` futuro continua vencendo tudo (ABERTO) — regra existente.
- Regra do acervo: nenhum DELETE em `pncp_cruzamentos`; o backfill só faz UPDATE de `situacao_item` e, condicionalmente, `status`.

## Foco de revisão

1. Item com situação "Fracassado" MAS com fornecedor declarado (lote parcial, dado inconsistente da fonte) → o fornecedor manda: CONCORRENTE/NOSSO, nunca SEM_VENCEDOR (teste em T2).
2. Grafia da situação varia ("FRACASSADO", "Fracassado ", "Anulado/Revogado/Cancelado") → comparar normalizado (maiúsculas, sem acento, sem espaços nas pontas), e qualquer valor fora do conjunto → INDEFINIDO (teste em T2).
3. Par com um achado posterior "Deserto" e outro "Em andamento" → o olho fica INDEFINIDO (pendente prevalece: ainda pode sair vencedor); só SEM_VENCEDOR quando TODOS os posteriores são SEM_VENCEDOR (teste em T3).
4. Backfill nunca rebaixa NOSSO/CONCORRENTE/ABERTO/SEM_ITENS/SEM_REGISTRO: só troca `status` quando a linha está INDEFINIDO; `situacao_item` é gravado em qualquer linha que tenha item no cache (teste em T4).
5. Linha INDEFINIDO cujo `numero_item` não existe no cache ou cujo JSON não é lista → fica como está e entra na contagem "sem item no cache" do relatório do script (teste em T4).

---

### Tarefa 1: coluna `situacao_item` e transporte do campo até a linha

**Arquivos:**
- Modificar: `database.py:1276-1282` (tupla de colunas do `ALTER TABLE pncp_cruzamentos`)
- Modificar: `services/pncp_service.py:1452-1467` (`_detalhar_itens`, dict de saída) e `:1347-1356`, `:1431-1437` (os dois dicts de registro solto)
- Modificar: `services/pncp_service.py:2225-2298` (`_linha_cruzamento`) e `:2691-2705` (`_persistir`, lista `colunas`)
- Teste: `tests/test_status_sem_vencedor.py` (criar)

**Interfaces:**
- Produz: coluna `pncp_cruzamentos.situacao_item TEXT DEFAULT ''`; chave `"situacao_item"` no dict de item devolvido por `_detalhar_itens` e na linha de `_linha_cruzamento`, gravada por `_persistir`.

- [ ] **Passo 1: teste da coluna**

```python
# tests/test_status_sem_vencedor.py
def test_pncp_cruzamentos_tem_situacao_item(db_vazio):
    with db_vazio.get_connection() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(pncp_cruzamentos)")]
    assert "situacao_item" in cols
```
(Confirme o nome do método que abre conexão em `DatabaseManager` — é o mesmo que `tests/test_item_mudo_objeto.py` usa.)

- [ ] **Passo 2: rodar e ver falhar** — `python -m pytest tests/test_status_sem_vencedor.py -v` → FAIL (`'situacao_item' not in cols`).

- [ ] **Passo 3: acrescentar `("situacao_item", "TEXT DEFAULT ''")` à tupla do `ALTER TABLE` em `database.py:1276-1282`, com comentário datado.** Também na `CREATE TABLE` (`database.py:~1140-1205`), ao lado de `faixa`.

- [ ] **Passo 4: rodar e ver passar.**

- [ ] **Passo 5: teste do transporte** — `_linha_cruzamento` com `item={"situacao_item": "Fracassado", ...}` devolve `linha["situacao_item"] == "Fracassado"`; e `_persistir` grava a coluna (ler de volta com `SELECT situacao_item FROM pncp_cruzamentos`). Monte `alvo`/`reg`/`item` mínimos copiando o formato de `tests/test_item_mudo_objeto.py`.

- [ ] **Passo 6: rodar e ver falhar** (KeyError / coluna vazia).

- [ ] **Passo 7: implementar** — em `_detalhar_itens` (`:1452`) acrescentar `"situacao_item": str(p.get("situacaoCompraItemNome") or "").strip()`; nos dois dicts de registro solto, `"situacao_item": ""`; em `_linha_cruzamento` acrescentar `"situacao_item": str(item.get("situacao_item") or "")[:60]`; em `_persistir`, `"situacao_item"` na lista `colunas` (fora da chave → entra no `UPDATE SET`).

- [ ] **Passo 8: rodar o arquivo e a suíte PNCP** — `python -m pytest tests/test_status_sem_vencedor.py tests/test_item_mudo_objeto.py tests/test_apresentacao_divergente.py -q` → tudo passa.

- [ ] **Passo 9: commit** — `feat(pncp): coluna situacao_item no cruzamento, vinda do item do PNCP`.

---

### Tarefa 2: `status_do_item` — a decisão pura

**Arquivos:**
- Modificar: `services/pncp_service.py:227-243` (constantes e `PESO_STATUS`), `:3072` (`_ORDEM_STATUS`), `:2283-2287` (expressão inline do status em `_linha_cruzamento`)
- Teste: `tests/test_status_sem_vencedor.py`

**Interfaces:**
- Produz: `STATUS_SEM_VENCEDOR = "SEM_VENCEDOR"`; `SITUACOES_SEM_VENCEDOR: frozenset[str]` (normalizadas: `{"FRACASSADO", "DESERTO", "ANULADO/REVOGADO/CANCELADO"}`); `status_do_item(encerramento: str, fornecedor: str, cnpj_fornecedor: str, situacao_item: str, tokens=None, raizes=None) -> str`.
- `PESO_STATUS` passa a `{ABERTO: 0, CONCORRENTE: 1, SEM_VENCEDOR: 2, INDEFINIDO: 3, NOSSO: 4, SEM_REGISTRO: 5, SEM_ITENS: 6}`; `_ORDEM_STATUS` ganha `SEM_VENCEDOR: 2` e INDEFINIDO vira 3, NOSSO 4 (o `.get(…, 4)` em `:3104` vira `5`).

- [ ] **Passo 1: testes**

```python
import pytest
from services.pncp_service import status_do_item, STATUS_SEM_VENCEDOR, STATUS_INDEFINIDO, STATUS_ABERTO, STATUS_CONCORRENTE
from datetime import date, timedelta
ONTEM = (date.today() - timedelta(days=1)).isoformat()
AMANHA = (date.today() + timedelta(days=1)).isoformat()

@pytest.mark.parametrize("sit", ["Fracassado", "DESERTO", " deserto ", "Anulado/Revogado/Cancelado"])
def test_encerrado_sem_fornecedor_com_situacao_terminal_e_sem_vencedor(sit):
    assert status_do_item(ONTEM, "", "", sit, tokens=(), raizes=()) == STATUS_SEM_VENCEDOR

@pytest.mark.parametrize("sit", ["Em andamento", "Homologado", "", None, "Suspenso"])
def test_encerrado_sem_fornecedor_e_sem_situacao_terminal_fica_indefinido(sit):
    assert status_do_item(ONTEM, "", "", sit, tokens=(), raizes=()) == STATUS_INDEFINIDO

def test_fornecedor_declarado_manda_mesmo_com_situacao_fracassado():
    assert status_do_item(ONTEM, "CM HOSPITALAR", "12345678000199", "Fracassado", tokens=(), raizes=()) == STATUS_CONCORRENTE

def test_proposta_aberta_vence_tudo():
    assert status_do_item(AMANHA, "", "", "Deserto", tokens=(), raizes=()) == STATUS_ABERTO
```

- [ ] **Passo 2: rodar e ver falhar** (ImportError).

- [ ] **Passo 3: implementar em `services/pncp_service.py`**, logo após `classificar_fornecedor`: a constante (comentário `# 🟠 proposta encerrada e item fracassado/deserto/anulado — ninguém venceu; relançamento provável`), o conjunto `SITUACOES_SEM_VENCEDOR`, e a função: ABERTO se `proposta_aberta(encerramento)`; senão, se `not fornecedor.strip() and not _so_digitos(cnpj_fornecedor)` e `_norm(situacao_item) in SITUACOES_SEM_VENCEDOR` → SEM_VENCEDOR; senão `classificar_fornecedor(fornecedor, tokens, cnpj_fornecedor, raizes)`. Atualizar `PESO_STATUS` e `_ORDEM_STATUS` conforme Interfaces. Trocar a expressão inline em `_linha_cruzamento` (`:2284-2287`) por `status_do_item(item.get("encerramento_proposta"), fornecedor, item.get("cnpj_fornecedor"), item.get("situacao_item"), tokens, raizes)` mantendo o `STATUS_SEM_ITENS if sem_itens else …`.

- [ ] **Passo 4: rodar `tests/test_status_sem_vencedor.py` e a suíte inteira** — `python -m pytest -q`. Se algum teste de caracterização quebrar por causa de `PESO_STATUS`/`_ORDEM_STATUS`, confirmar que a mudança de ordem é a intenção (SEM_VENCEDOR antes de INDEFINIDO) e atualizar o teste no mesmo commit, dizendo por quê.

- [ ] **Passo 5: commit** — `feat(pncp): status SEM_VENCEDOR para item fracassado, deserto ou anulado`.

---

### Tarefa 3: o olho (`carregar_flags`) e o resumo

**Arquivos:**
- Modificar: `services/pncp_service.py:3255-3340` (ramo `else: status = STATUS_INDEFINIDO`, e o dict da flag em `:3318-3360`), `:3738-3748` (`resumo`)
- Teste: `tests/test_status_sem_vencedor.py`

**Interfaces:**
- Produz: flag com `"status": "SEM_VENCEDOR"` e campo novo `"situacao_item"` (string); `resumo()["sem_vencedor"]` (int).

- [ ] **Passo 1: testes** — modelo `tests/test_item_mudo_objeto.py` (contrato nosso vigente + achados posteriores gravados em `pncp_cruzamentos` via `_persistir`, depois `carregar_flags(db)`):
  - `test_olho_fica_sem_vencedor_quando_todo_achado_posterior_e_sem_vencedor`: dois achados posteriores, ambos `status=SEM_VENCEDOR` (`situacao_item` "Deserto" e "Fracassado") → `flag["status"] == "SEM_VENCEDOR"` e `flag["situacao_item"]` é a do mais recente por `data_publicacao`.
  - `test_olho_fica_indefinido_se_algum_posterior_ainda_esta_em_andamento`: um SEM_VENCEDOR + um INDEFINIDO → `"INDEFINIDO"`.
  - `test_resumo_conta_sem_vencedor`: `resumo(db)["sem_vencedor"] == 1` no cenário do primeiro teste (confira a assinatura real de `resumo`, `:3700+`).

- [ ] **Passo 2: rodar e ver falhar.**

- [ ] **Passo 3: implementar** — no ramo final de `carregar_flags` (`:3306`): `sem_venc = [i for i in posteriores if i.get("status") == STATUS_SEM_VENCEDOR]`; se `sem_venc` e nenhum posterior com `status == STATUS_INDEFINIDO` → `status = STATUS_SEM_VENCEDOR; venc = max(sem_venc, key=data_publicacao)`; senão o INDEFINIDO atual. No dict da flag acrescentar `"situacao_item": venc.get("situacao_item") or ""`. No `resumo`, linha `"sem_vencedor": por_status.get(STATUS_SEM_VENCEDOR, 0)`.

- [ ] **Passo 4: `python -m pytest -q`** → tudo passa.

- [ ] **Passo 5: commit** — `feat(pncp): olho e resumo reconhecem SEM_VENCEDOR`.

---

### Tarefa 4: backfill offline das linhas já gravadas

**Arquivos:**
- Criar: `scripts/backfill_situacao_item.py` (modelo: `scripts/backfill_qtd_preco.py` — mesma estrutura, `--dry-run` padrão, `--aplicar` grava, `--banco`)
- Criar: função `backfill_situacao_item(conn, aplicar: bool) -> dict` em `services/pncp_service.py` (o script é só a casca de CLI; a lógica fica testável)
- Teste: `tests/test_status_sem_vencedor.py`

**Interfaces:**
- Produz: `backfill_situacao_item(conn, aplicar) -> {"linhas_lidas", "com_item_no_cache", "sem_item_no_cache", "situacao_gravada", "status_para_sem_vencedor", "por_situacao": {situação: n}}`.
- Consome: `pncp_itens_cache(numero_controle_pncp, itens)` com itens `[{numeroItem, situacaoCompraItemNome, …}]`; `pncp_cruzamentos(numero_controle_pncp, numero_item, status, cnpj_fornecedor, fornecedor, encerramento_proposta)`; `status_do_item` da Tarefa 2.

- [ ] **Passo 1: testes** (em `db_vazio`, inserindo direto nas duas tabelas):
  - `test_backfill_grava_situacao_e_promove_indefinido_terminal`: linha INDEFINIDO + cache com `situacaoCompraItemNome="Deserto"` → depois de `aplicar=True`: `situacao_item="Deserto"`, `status="SEM_VENCEDOR"`; `visto`, `primeira_vez_em`, `data_varredura` inalterados.
  - `test_backfill_nao_rebaixa_concorrente`: linha CONCORRENTE com cache "Fracassado" → `situacao_item` gravado, `status` continua CONCORRENTE.
  - `test_backfill_em_andamento_fica_indefinido`: cache "Em andamento" → `situacao_item="Em andamento"`, `status` INDEFINIDO.
  - `test_backfill_sem_item_no_cache_nao_toca_a_linha`: `numero_item` inexistente no JSON → linha igual; relatório `sem_item_no_cache == 1`.
  - `test_backfill_dry_run_nao_grava`: `aplicar=False` → nada muda, relatório igual ao do modo real.

- [ ] **Passo 2: rodar e ver falhar.**

- [ ] **Passo 3: implementar `backfill_situacao_item`** — percorrer `pncp_cruzamentos` com `numero_controle_pncp <> ''` em lotes por contratação; para cada contratação ler o JSON do cache uma vez, indexar por `str(numeroItem)`; para cada linha: `sit = situacaoCompraItemNome`; `novo_status = status_do_item(encerramento, fornecedor, cnpj, sit)` **somente se `status == INDEFINIDO`**, senão mantém; `UPDATE pncp_cruzamentos SET situacao_item=?, status=? WHERE id=?` apenas quando `aplicar`. Commit por lote de 500 linhas. O script imprime o relatório e os 10 primeiros exemplos de promoção, com a regra "banco ocupado / banco livre" no docstring.

- [ ] **Passo 4: `python -m pytest tests/test_status_sem_vencedor.py -q`** → passa; `python scripts/backfill_situacao_item.py --banco <cópia>` em dry-run contra `dados_antes_emagrecer.db` (cópia, não produção) deve reportar ≈1.959 promoções — número que confirma a medição de 09/11.

- [ ] **Passo 5: commit** — `feat(pncp): backfill offline de situacao_item e SEM_VENCEDOR a partir do cache de itens`.

- [ ] **Passo 6 (Luiz, Windows):** avisar "banco ocupado"; `python scripts/backfill_situacao_item.py --aplicar`; "banco livre". Guardar a saída no fecho do plano.

---

### Tarefa 5: tela — cor laranja, chip, legenda e rótulos corretos

**Arquivos:**
- Modificar: `web/frontend/src/utils/pncp.js` (`PNCP_STATUS`, `PNCP_LEGENDA`, `PNCP_CHIPS`, `olhoPncp`, `PNCP_CHIPS_NOVIDADE`)
- Modificar: `web/frontend/src/components/DataTable.jsx:13` (`EYE_CORES`)
- Modificar: `web/frontend/src/components/PncpTab.jsx:274` (cards do resumo)
- Teste: `tests/test_frontend_status_sem_vencedor.py` (criar; lê os `.js/.jsx` como `test_frontend_*.py` fazem)

**Interfaces:**
- Consome: `flag.status === 'SEM_VENCEDOR'`, `flag.situacao_item`, `resumo.sem_vencedor` (Tarefa 3).

- [ ] **Passo 1: teste de leitura dos arquivos** — assegura que `pncp.js` contém `SEM_VENCEDOR:` em `PNCP_STATUS` com `olho: 'laranja'`, que `EYE_CORES` em `DataTable.jsx` tem a chave `laranja`, que `PNCP_CHIPS` tem `key: 'laranja'`, que `INDEFINIDO` não tem mais `label: 'Sem vencedor'`, e que `PncpTab.jsx` tem `key: 'sem_vencedor'`.

- [ ] **Passo 2: rodar e ver falhar.**

- [ ] **Passo 3: implementar**
  - `PNCP_STATUS.SEM_VENCEDOR = { label: 'Sem vencedor (fracassado/deserto)', olho: 'laranja', celula: '🟠 Sem vencedor', cor: 'bg-orange-100 text-orange-700 border-orange-200' }`.
  - `PNCP_STATUS.INDEFINIDO.label` → `'Resultado não divulgado'`; `celula` → `'🟡 Resultado não divulgado'`.
  - `PNCP_LEGENDA`: `{ cor: 'bg-orange-500', texto: 'Órgão tentou comprar e não conseguiu (fracassado/deserto) — relançamento provável' }` entre o vermelho e o amarelo.
  - `PNCP_CHIPS`: `{ key: 'laranja', rot: 'Fracassado/deserto', cor: 'bg-orange-100 text-orange-800 border-orange-300', ponto: 'text-orange-500', dica: 'Ninguém venceu: o órgão vai precisar relançar.' }` na mesma posição.
  - `olhoPncp`: `case 'SEM_VENCEDOR': titulo = \`Ninguém venceu${ref}: item ${flag.situacao_item || 'sem vencedor'} no PNCP — relançamento provável${item}\``.
  - `PNCP_CHIPS_NOVIDADE`: o `.map` já herda o chip laranja; só o amarelo muda de rótulo (manter).
  - `DataTable.jsx` `EYE_CORES.laranja: 'text-orange-500 hover:text-orange-700 hover:bg-orange-50'`.
  - `PncpTab.jsx:274`: card `{ key: 'sem_vencedor', label: 'Fracassado/deserto', icon: <ícone lucide já importado no arquivo, ex. XCircle>, color: 'bg-orange-500', valor: resumo?.sem_vencedor }` antes do `indefinido`, e o label do `indefinido` → `'Resultado não divulgado'`.

- [ ] **Passo 4: `cd web/frontend && npm run build`** sem erro; `python -m pytest tests/test_frontend_status_sem_vencedor.py tests/test_frontend_*.py -q` → passa. Abrir a aba Contratos e conferir um olho laranja com o tooltip.

- [ ] **Passo 5: commit** — `feat(telas): olho laranja, chip e legenda para SEM_VENCEDOR; INDEFINIDO vira "Resultado não divulgado"`.

---

### Tarefa 6: documentação e fecho

**Arquivos:**
- Modificar: `docs/PRD.md` (seção dos status do cruzamento PNCP — acrescentar SEM_VENCEDOR e a regra "pendente prevalece")
- Modificar: `tests/README.md` (onde fica o teste novo)
- Modificar: doc do projeto `claude/levantamento_melhorias_20261109.md` (fora do repo — registrar resultado do backfill real)

- [ ] **Passo 1:** acrescentar ao PRD a tabela de status com a linha nova e a medição de 09/11; ao README dos testes, `test_status_sem_vencedor.py` e `test_frontend_status_sem_vencedor.py`.
- [ ] **Passo 2:** `python audit_gate.py` → passa (nenhuma rota nova; só confirma que nada quebrou).
- [ ] **Passo 3: commit** — `docs(pncp): status SEM_VENCEDOR no PRD e no mapa de testes`.
- [ ] **Passo 4:** com a saída do backfill real, anotar no doc do projeto: linhas promovidas, por situação, e o que sobrou INDEFINIDO (base para a próxima etapa: releitura dos itens pendentes).

---

## Autorrevisão

- **Cobertura:** coluna (T1), decisão (T2), olho/resumo (T3), passado (T4), tela (T5), docs (T6). A medição dos 2.459 "Em andamento" não entra — é a etapa seguinte (releitura), fora deste plano de propósito.
- **Tipos:** `status_do_item(encerramento, fornecedor, cnpj_fornecedor, situacao_item, tokens, raizes)` igual em T2, T4; `situacao_item` sempre string; `sem_vencedor` em `resumo` (T3) e `PncpTab` (T5).
- **Ordem do olho:** `PESO_STATUS` e `_ORDEM_STATUS` mudam numeração de INDEFINIDO/NOSSO — único ponto com chance real de quebrar caracterização; T2 passo 4 trata.
- **Proporção:** o plano é maior que o código de T2, mas T1/T4/T5 tocam 7 arquivos com nomes exatos que o executor não adivinharia.
