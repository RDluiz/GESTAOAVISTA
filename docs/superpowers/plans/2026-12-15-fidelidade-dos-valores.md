# Fidelidade dos valores — plano de execução

> **Para quem executa:** use superpowers:subagent-driven-development ou superpowers:executing-plans, tarefa por tarefa. Os passos usam caixas `- [ ]`.

**Objetivo:** nenhuma tela do RESERVA_WEB soma a mesma compra duas vezes ou mostra valor inconsistente sem rótulo, e um auditor diário avisa quando surgir erro novo.

**Arquitetura:** a regra de identidade da compra (`services/identidade_compra.py`, já existente) ganha uma versão em SQL e passa a valer em todos os leitores de `dp_licitacao_itens`; a ficha de molécula ganha rótulos de confiança; um módulo de auditoria só de leitura (`services/auditoria_valores.py`) roda como rotina diária. Tudo corrige na leitura; nada grava no `dados.db`.

**Tecnologia:** Python/FastAPI, SQLite puro (sem ORM), React/Vite, pytest (testes de caracterização).

**Spec:** `docs/superpowers/specs/2026-12-15-fidelidade-dos-valores-design.md`

## Restrições globais (valem para toda tarefa)
- Nenhuma correção grava no `dados.db`; teste nunca aponta para ele (fixture `db_vazio`); medir nele só em leitura (`file:dados.db?mode=ro&immutable=1`).
- Preço por unidade não é convertido, descartado nem sinalizado.
- Não alterar `services/molecula_norm.py`.
- Só a chave exata junta duas linhas de fontes diferentes: (idCompra de 17 dígitos, item, raiz do fornecedor). Nunca por quantidade ou preço parecidos. Acalabrutinibe/PB (79/2026 × 103/2026) continua com as duas compras.
- Escopo por consultor em toda rota (`get_user_ufs`); filtros fail-closed.
- Teste de caracterização: valor esperado obtido executando a função; quebrar o código uma vez para ver o teste falhar. Comentários com data e motivo. LF em tudo.
- Commit `tipo(escopo): descrição` em português. **O Luiz faz o commit no PowerShell**, arquivo por arquivo (`git add <arquivo>`, nunca `git add -A`), com os trailers `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` e `Claude-Session: https://claude.ai/code/session_01DmtgMnNezo5xgoWaa9fcxz`. Cada tarefa termina preparando a mensagem em `_to_delete/` e pedindo o commit.
- Ambiente: arquivos do projeto via `device_bash` (Python lendo e gravando com troca exata `count==1`) ou `device_commit_files`; máx. 180 s por chamada; testes na VM com `cd $HOME/mnt/RESERVA_WEB && PYTHONPATH=/tmp/pt SECRET_KEY=x python3 -m pytest <arquivos> -q -p no:cacheprovider`.

## Foco da revisão (casos que o spec implica e nenhuma tarefa trava sozinha)
1. Banco novo, sem `dp_licitacao_itens` ou `dp_compras`: auditor e filtro devolvem zero, sem erro (Tarefas 1 e 5).
2. Linha com `fornecedor_raiz` vazio: a chave não casa e a linha NUNCA é removida (Tarefa 5).
3. Consultor de uma UF não enxerga linha de outra UF por causa do filtro de repetidas (Tarefa 6).
4. Pago igual ao líquido (tolerância R$ 0,01) não recebe o rótulo de "pago acima" (Tarefa 3).
5. Empenho totalmente anulado (líquido ≤ 0) com pago > 0: rótulo sem divisão por zero (Tarefa 3).

## Estrutura de arquivos
- Criar `services/auditoria_valores.py`: checagens de integridade, só leitura.
- Criar `docs/historico/auditoria_valores_linha_de_base.json`: contagens de 15/12/2026.
- Criar `scripts/investigar_empenhos.py`: Fase 1, só leitura.
- Modificar `services/identidade_compra.py`: filtro SQL.
- Modificar `services/dados_publicos/contratos_mercado.py`, `services/dados_publicos/licitacoes.py`: usar o filtro.
- Modificar `services/molecula_ficha.py`, `web/frontend/src/pages/MoleculasPage.jsx`, `web/frontend/src/utils/moleculaPdf.js`: rótulos.
- Modificar `web/backend/app/rotinas.py`, `web/backend/app/routers/meta.py`: rotina e `/api/health`.
- Testes novos: `tests/test_auditoria_valores.py`, `tests/test_identidade_sql.py`, `tests/test_leitores_sem_repetidas.py`, `tests/test_rotulos_ficha.py`.

---

### Tarefa 1: Auditor de integridade (só leitura)

**Arquivos:** Criar `services/auditoria_valores.py`, `docs/historico/auditoria_valores_linha_de_base.json`; Teste `tests/test_auditoria_valores.py`.

**Interfaces:**
- Produz `CHECAGENS: dict[str, Callable[[sqlite3.Connection], dict]]` e `verificar(conn) -> list[dict]`. Cada resultado: `{"id": str, "descricao": str, "n": int, "valor": float, "por_uf": dict[str, int]}`.
- Produz `comparar(resultados: list[dict], base: dict[str, int]) -> list[dict]` (os que têm `n` maior que `base[id]`) e `relatorio_texto(resultados, alertas) -> str`.
- Ids e regra (SQL de leitura sobre as tabelas indicadas; tabela ausente = `n 0`):
  - `repetida_entre_fontes`: linhas `comprasgov_preco` de `dp_licitacao_itens` cuja chave `'pp'||substr(chave,3,22)||'-'||fornecedor_raiz` existe entre as `chave` de `compras_gov` com `'pp'||substr(chave,3,22)||'-'||fornecedor_raiz`.
  - `anulacao_sem_origem`: `dp_compras` `tipo='anulacao'` sem `tipo='empenho'` com mesmo `uf`, `num_empenho` e `orgao`.
  - `pago_acima_do_empenhado`: `tipo='empenho'`, `valor>0` e `valor_pago > valor + 0.01`.
  - `empenho_repetido_mesma_fonte`: grupos de `fonte, uf, num_empenho, orgao, round(valor,2)` com mais de uma linha (`n` = linhas além da primeira).
  - `medicamento_sem_molecula`: `dp_compras` com `medicamento=1` e `moleculas=''`.
  - `item_sem_preco`: `dp_licitacao_itens` com `moleculas<>''`, `quantidade>0` e preço homologado ≤ 0 ou nulo.
  - `item_sem_fornecedor`: `fornecedor_raiz=''`.

- [ ] **Passo 1: teste falhando** em `tests/test_auditoria_valores.py` com a fixture `db_vazio` + `repositorio.garantir_tabelas` + `licitacoes.garantir_tabela`: planta UM caso por checagem e afirma `n == 1` para cada id (`test_cada_checagem_acusa_o_caso_plantado`, parametrizado pelos 7 ids); `test_banco_sem_tabelas_devolve_zero` (conexão `sqlite3.connect(":memory:")`: todos `n == 0`, sem exceção); `test_verificar_nao_grava` (`conn.total_changes == 0` após `verificar`); `test_comparar_so_acusa_aumento` (`n` igual ou menor que a base não alerta; maior alerta).
- [ ] **Passo 2:** rodar `pytest tests/test_auditoria_valores.py -q`; esperado: falha por `ModuleNotFoundError`.
- [ ] **Passo 3:** implementar as funções acima; cada checagem é uma função pequena registrada em `CHECAGENS`; `valor` soma `valor` (empenhos) ou `quantidade*valor_unit_homologado` (itens).
- [ ] **Passo 4:** gerar a linha de base executando `verificar` na cópia só de leitura do `dados.db` (`mode=ro&immutable=1`) e gravar `{"id": n}` em `docs/historico/auditoria_valores_linha_de_base.json` com a data no campo `"gerado_em"`. Conferir que bate com 15/12/2026: `anulacao_sem_origem` 2.022, `pago_acima_do_empenhado` 7.136, `medicamento_sem_molecula` 69.816, `item_sem_fornecedor` 182 (diferenças pequenas por coleta nova são aceitas; registrar).
- [ ] **Passo 5:** rodar os testes; esperado: passam. Quebrar uma checagem (ex.: trocar `+ 0.01` por `- 0.01`) e ver o teste do caso plantado falhar; restaurar.
- [ ] **Passo 6:** preparar a mensagem `feat(auditoria): checagens de integridade dos valores (só leitura)` e pedir o commit.

---

### Tarefa 2: Investigação dos empenhos (Fase 1) — só leitura

**Arquivos:** Criar `scripts/investigar_empenhos.py`, `docs/historico/fidelidade_empenhos_2026-12.md`.

**Interfaces:** consome `auditoria_valores`; produz o relatório que classifica cada achado como "corrigido com prova", "rotulado na tela" ou "dado da fonte".

- [ ] **Passo 1:** o script abre o banco em `mode=ro&immutable=1`, aceita `--uf` e imprime, para cada hipótese do spec: (a) anulações sem origem da PB por mês da anulação e se existe empenho do mesmo `(fornecedor_raiz, processo)` anterior (a herança funcionaria) ou nenhum; (b) pago acima do empenhado: por UF e fonte, razão pago/valor, e na PB se o mesmo `(orgao, num_empenho)` aparece com datas em anos diferentes (colisão de número); (c) empenhos repetidos na mesma fonte: se diferem em `data`, `processo` ou `descricao` (lote legítimo) ou são idênticos.
- [ ] **Passo 2:** rodar `python scripts/investigar_empenhos.py --uf PB` e `--uf RJ` na VM (leitura) e colar a saída no documento histórico, com a conclusão de cada achado e a data.
- [ ] **Passo 3 (decisão):** se algum achado for erro nosso e não da fonte, abrir uma tarefa nova neste plano com teste e correção na leitura e avisar o Luiz; se for da fonte, registrar e seguir (o rótulo da Tarefa 3 já o cobre).
- [ ] **Passo 4:** preparar `docs(empenhos): investigação de anulação órfã, pago acima e repetição` e pedir o commit.

---

### Tarefa 3: Rótulo "pago acima do empenhado" na ficha

**Arquivos:** Modificar `services/molecula_ficha.py` (bloco 4c dos empenhos), `MoleculasPage.jsx`, `moleculaPdf.js`; Teste `tests/test_rotulos_ficha.py`.

**Interfaces:** cada grupo de `empenhos` da ficha ganha `pago_acima: bool` — verdadeiro quando `pago > valor_liquido + 0.01` e `pago > 0`. O número da fonte não muda.

- [ ] **Passo 1: testes falhando** (reaproveitar a fixture `db` de `tests/test_molecula_ficha.py`): `test_pago_acima_marca_o_grupo` (empenho líquido 1000,00 e pago 1000,02 → `pago_acima is True`); `test_pago_igual_nao_marca` (pago 1000,01 → `False`, tolerância); `test_empenho_totalmente_anulado_com_pago_nao_quebra` (líquido 0,00, pago 50,00 → `True`, sem exceção); `test_tela_e_pdf_mostram_o_rotulo` (os dois arquivos contêm `pago_acima` e o texto "pago acima do empenhado").
- [ ] **Passo 2:** rodar `pytest tests/test_rotulos_ficha.py -q`; esperado: falha.
- [ ] **Passo 3:** calcular `pago_acima` onde o grupo fecha `valor` e `pago`; na tela, ao lado do Pago, "⚠ pago acima do empenhado" em âmbar com `title` explicando que é o dado da fonte; mesma frase no PDF.
- [ ] **Passo 4:** rodar `tests/test_rotulos_ficha.py tests/test_molecula_ficha.py tests/test_empenhos_liquidos_e_colados.py -q` e a compilação do front com esbuild (`/tmp/esb/node_modules/.bin/esbuild --loader:.jsx=jsx <arquivo> --log-level=error --outfile=/dev/null`); esperado: tudo passa e compila.
- [ ] **Passo 5:** preparar `feat(telas): rótulo de pago acima do empenhado na ficha de molécula` e pedir o commit.

---

### Tarefa 4: Selo de confiança na ficha

**Arquivos:** Modificar `services/molecula_ficha.py`, `MoleculasPage.jsx`, `moleculaPdf.js`; Teste `tests/test_rotulos_ficha.py`.

**Interfaces:** consome o grupo de empenho da Tarefa 3. Produz `selo_do_grupo(estimado: bool, nao_atribuido: float) -> str` em `services/molecula_ficha.py`, com valores `"confirmado"`, `"estimado"` e `"nao_atribuido"`; cada grupo de `empenhos` ganha `selo`.
- Regra: `nao_atribuido` se `nao_atribuido > 0` e o `valor` líquido é 0; `estimado` se algum empenho do grupo tem rateio estimado ou herdou molécula por itens; senão `confirmado`.

- [ ] **Passo 1: testes falhando:** `test_selo_confirmado` (empenho de uma molécula, texto cita a molécula), `test_selo_estimado_rateio_igual` (empenho com duas moléculas sem partição na descrição), `test_selo_nao_atribuido` (só existe empenho do mesmo processo sem molécula), `test_tela_e_pdf_mostram_o_selo` (os arquivos contêm `selo` e os três rótulos em português).
- [ ] **Passo 2:** rodar; esperado: falha.
- [ ] **Passo 3:** implementar `selo_do_grupo` e o chip na coluna do fornecedor (cores do tema existente; formato visual é decisão do executor, texto fixo: "confirmado", "estimado", "não atribuído").
- [ ] **Passo 4:** rodar os testes da Tarefa 3 mais `tests/test_empenhos_itens_e_grafias.py` e a compilação do front; esperado: passam.
- [ ] **Passo 5:** preparar `feat(telas): selo de confiança nos empenhos da ficha de molécula` e pedir o commit.

---

### Tarefa 5: Filtro SQL de repetidas entre fontes

**Arquivos:** Modificar `services/identidade_compra.py`; Teste `tests/test_identidade_sql.py`.

**Interfaces:** produz `SQL_SEM_REPETIDAS: str` e `sem_repetidas(alias: str = "") -> str`, que devolve uma condição SQL a usar em `WHERE` e que exclui as linhas `comprasgov_preco` cuja `chave` está em `SELECT 'pp'||substr(chave,3,22)||'-'||fornecedor_raiz FROM dp_licitacao_itens WHERE fonte='compras_gov'`. Com `alias`, prefixa as colunas da consulta externa (`alias.fonte`, `alias.chave`).

- [ ] **Passo 1: testes falhando** (`db_vazio` + `licitacoes.garantir_tabela`): `test_filtro_tira_so_a_repetida_do_comprasgov_preco` (par com mesmo idCompra, item e raiz: sobra só a linha `compras_gov`); `test_mesmo_idcompra_item_com_fornecedor_diferente_fica` (duas linhas ficam); `test_linha_sem_fornecedor_nunca_sai` (`fornecedor_raiz=''`, as duas ficam); `test_paridade_com_deduplicar` (nas mesmas linhas, o conjunto que o SQL devolve tem o mesmo tamanho que `deduplicar` devolve, com 6 linhas de casos mistos); `test_tabela_sem_linhas_nao_quebra`.
- [ ] **Passo 2:** rodar `pytest tests/test_identidade_sql.py -q`; esperado: falha.
- [ ] **Passo 3:** implementar. Comentário com a data (15/12/2026), a medição (1.016 linhas, 0,46 s no banco real) e o motivo de não usar `EXISTS` correlacionado (a subconsulta sem correlação é materializada uma vez).
- [ ] **Passo 4:** rodar os testes e a leitura real: `SELECT COUNT(*) ... WHERE <filtro negado>` deve dar 1.016 linhas removidas em `mode=ro&immutable=1`; registrar o número no teste como comentário.
- [ ] **Passo 5:** preparar `feat(dados): filtro SQL de repetidas entre Compras.gov e PNCP` e pedir o commit.

---

### Tarefa 6: Todos os leitores usam a regra

**Arquivos:** Modificar `services/dados_publicos/contratos_mercado.py` (`_linhas`), `services/dados_publicos/licitacoes.py` (`listar`, `vencedores_por_chave`), e `services/pncp_service.py` somente se `_anexar_vencedores_e_precos` consultar a tabela por conta própria (verificar com `grep -n "dp_licitacao_itens" services/pncp_service.py`; se ela só chama `vencedores_por_chave`, não mexer); Teste `tests/test_leitores_sem_repetidas.py`.

**Interfaces:** consome `sem_repetidas(alias: str = "") -> str` da Tarefa 5.

- [ ] **Passo 1: testes falhando**, um por leitor, com o mesmo par (compras_gov + comprasgov_preco, mesma compra/item/fornecedor): `test_mercado_conta_a_compra_uma_vez` (`contratos_mercado._linhas(conn, None)` devolve uma compra para `(uf, molecula_chave)`), `test_listar_conta_uma_vez_e_o_total_bate` (`licitacoes.listar(db, {...})` com `total == 1` e uma linha), `test_vencedores_por_chave_uma_vez`, `test_escopo_de_uf_continua` (consultor de outra UF não recebe a linha: o filtro não afrouxa o escopo), `test_acalabrutinibe_pb_continua_com_as_duas_compras` (pregão 79/2026 do Compras.gov sem `compras_gov` correspondente e 103/2026 do `pb_compras`: as duas voltam).
- [ ] **Passo 2:** rodar; esperado: falha nos três primeiros.
- [ ] **Passo 3:** acrescentar `sem_repetidas()` ao `where` de cada leitor (em `listar` a contagem total e a página usam o mesmo `where`).
- [ ] **Passo 4:** rodar `tests/test_leitores_sem_repetidas.py tests/test_dados_publicos.py tests/test_isolamento.py tests/test_rbac_rotas.py -q`; esperado: passam. Quebra proposital: remover o filtro de um leitor e ver só o teste dele falhar; restaurar.
- [ ] **Passo 5:** preparar `fix(dados): Mercado, Vencedores e Preços e PNCP contam a mesma compra uma vez` e pedir o commit.

---

### Tarefa 7: Rotina diária e `/api/health`

**Arquivos:** Modificar `web/backend/app/rotinas.py` (função nova e linha em `ROTINAS`), `web/backend/app/routers/meta.py` (campo no health do admin); Teste `tests/test_auditoria_valores.py`.

**Interfaces:** consome `verificar`, `comparar`, `relatorio_texto` da Tarefa 1. Produz `auditoria_valores(b)` em `rotinas.py` (assinatura igual às outras rotinas, `b` = `BackendLogica`) e a entrada `("auditoria_valores", auditoria_valores, 1 * 3600, None)` em `ROTINAS`.

- [ ] **Passo 1: testes falhando:** `test_rotina_grava_relatorio_em_logs_e_nao_toca_o_banco` (`logs/` temporário do `conftest`; o arquivo `auditoria_valores_AAAAMMDD.txt` existe e `total_changes == 0`); `test_alerta_quando_passa_da_linha_de_base` (caso plantado acima da base aparece no texto e no retorno da função de health); `test_rota_health_nao_expoe_a_nao_admin` (modelo: `test_importar_contratos_rebuild.py`, `TestClient(app)` sem `with`).
- [ ] **Passo 2:** rodar; esperado: falha.
- [ ] **Passo 3:** implementar seguindo o padrão de `kpi_processos` (trava e espera já vêm de `executar_com_trava`); o health lê o último relatório de `logs/`, no mesmo padrão do aviso do `verificador_codigo`.
- [ ] **Passo 4:** rodar `tests/test_auditoria_valores.py tests/test_rbac_rotas.py -q` e `python audit_gate.py --only rotas,segredos` (na máquina Windows); esperado: limpos.
- [ ] **Passo 5:** preparar `feat(rotinas): auditoria diária dos valores com alerta no health` e pedir o commit.

---

### Tarefa 8: Medição antes e depois e fecho

**Arquivos:** Criar `docs/historico/fidelidade_valores_medicao_2026-12.md`; Modificar `docs/MODULOS.md` (linha da rotina) e `tests/README.md` (mapa dos testes novos).

- [ ] **Passo 1:** na cópia só de leitura, medir antes (código atual do `main`) e depois, por leitor alterado (Mercado, Vencedores e Preços, PNCP anexado, ficha), o total de linhas e o valor para cada UF dos cinco estados (PB, RN, PI, MA, CE). Esperado: a diferença bate com a medição do spec (CE 72 itens, RN 19, MA 3, PB 0); qualquer outra diferença é investigada antes de seguir.
- [ ] **Passo 2:** registrar a tabela no documento de medição, com o tempo de resposta antes e depois de cada leitor (risco de lentidão do spec).
- [ ] **Passo 3:** na máquina Windows: `python -m pytest` e `python audit_gate.py --only rotas,segredos`; esperado: limpos. Falhas que só existem na VM (`test_guarda_banco_producao`, `test_python_do_sistema`) não valem como evidência.
- [ ] **Passo 4:** preparar `docs(fidelidade): medição antes e depois e mapa de testes` e pedir o commit.

---

## Autorrevisão
- **Cobertura do spec:** objetivo 1 → Tarefas 5 e 6; objetivo 2 → Tarefas 2, 3 e 4; objetivo 3 → Tarefa 4; objetivo 4 → Tarefas 1 e 7; critérios de aceite → Tarefas 6 (acalabrutinibe, um teste por leitor) e 8 (antes e depois, suíte, audit_gate). Fica fora, por decisão do spec: nenhuma gravação no banco e nenhuma conversão de preço.
- **Consistência de tipos:** `sem_repetidas(alias: str = "") -> str` é produzida na Tarefa 5 e consumida na 6; `selo_do_grupo` e `pago_acima` só existem na ficha (Tarefas 3 e 4); `verificar/comparar/relatorio_texto` saem da 1 e entram na 7.
- **Pendências deliberadas:** o resultado da Tarefa 2 pode criar uma tarefa nova de correção (Passo 3 dela); selo nas demais telas além da ficha fica para depois de mapeadas, como diz o spec ("formato visual do selo" é do executor).
