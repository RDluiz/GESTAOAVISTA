# Limpeza, truncamentos e dados subaproveitados — plano de implementação

> **Para agentes:** SUB-SKILL OBRIGATÓRIA: superpowers:subagent-driven-development (recomendado) ou superpowers:executing-plans, tarefa por tarefa. Passos com `- [ ]`.

**Objetivo:** fechar os cortes silenciosos, tirar do esquema e do código o que está morto, organizar a pasta e aproveitar dados que já estão no banco — tudo medido, sem apagar dado por ausência.

**Arquitetura:** quatro fases independentes, cada uma entregável sozinha: **A** silêncios (aviso de corte, recoleta, ponte do cache, Compras.gov), **B** esquema (tabelas mortas e cópias do KPI), **C** organização (scripts, planilhas, docs, rotas e código sem uso), **D** dados parados (KPI × PNCP, novidades em Oportunidades, CAPAG em Títulos, situação terminal no KPI, marca no olho). A ordem dentro de cada fase é a ordem de valor; as fases podem intercalar.

**Stack:** FastAPI + sqlite3 puro + pandas; React/Vite; pytest com fixture `db_vazio`; testes de tela em Python lendo `.jsx`.

**Spec:** `claude/varredura_limpeza_20261110.md` (doc do projeto) **com a errata abaixo**, que vale sobre o doc.

**Errata da varredura (conferida em 10/11/2026 à tarde, antes deste plano):** a contagem de referências por tabela usou fronteira de palavra e não enxergou nomes dentro de `snake_case`. Correções: `pacientes_vendas` e `arquivos_importados` **estão em uso** (`routers/ajustes.py`, `routers/vendas.py`) — não entram; `kpi_motivos`, `kpi_nc_decisoes`, `dp_pca_correcao` estão vazias porque **ninguém usou a tela ainda**, não porque estejam mortas — não entram; `pncp_vigilancia` tem tela viva (`RemeTab`, rotas `/reme/vigilancia`) e zero cadastro — vira **decisão** (B4); `pncp_pca` é alimentada pela aba PCA antiga do módulo REME (`/pca/importar`), duplicada pelo PCA da aba Mercado (`dp_pca_*`) — vira **decisão** (B3); a ficha da molécula **já mostra "N de M"** (`MoleculasPage.jsx:383,431,581`) — T3 cai. Mortas de verdade: `catmat_itens`, `catmat_pdm` (`carregar_catmat` nunca é chamada pelo sistema) e `pncp_uasg` (0 linhas em meses; o fallback por UASG nunca gravou — confirmar em B2).

## Decisões que são do Luiz (o plano para e pergunta)
- **B3** — desligar a aba PCA antiga (módulo REME, tabela `pncp_pca`) em favor do PCA da aba Mercado?
- **B4** — manter a "vigilância" do REME (cadastro manual de órgãos a vigiar, 0 cadastros) ou remover tela + tabela + rotas?
- **C4** — remover as 6 rotas de features abandonadas (`/reme/mapa`, `/prospeccao/marcar_lidos`, `/auditoria/exportar`, `/contratos/chips`, `/contratos/stats`, `/reme/vigilancia/alvos`) ou só documentar?
- **D1** — só depois da medição: qual regra de casamento KPI × PNCP vale a pena construir.

## Restrições globais
- Português em código, comentários, docs e commits; comentário de decisão datado em cada trecho alterado (padrão da casa).
- Silêncio da fonte: carga parcial nunca vira "não existe"; nenhum DELETE de achado; `ausente_em` só com carga íntegra.
- Histórico externo só a partir de 01/01/2025.
- `services/molecula_norm.py` não é tocado.
- Esquema só por `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE` condicional / `DROP TABLE IF EXISTS` no `DatabaseManager`; nunca recriar tabela com dado.
- Testes de caracterização na fixture `db_vazio`; valor esperado vem de executar; quebrar o código uma vez para ver o teste acusar; `dados.db` nunca em teste.
- Commits `tipo(escopo): descrição`, arquivo por arquivo, feitos pelo Luiz no Windows (git pelo mount deixa locks).
- Sem caminho fixo; nada de rotina pesada nova em segundo plano (diretriz de 29/10).
- Nada de novo é apagado da pasta: planilhas, CSVs, scripts e docs são **movidos**, com um README dizendo o que são.

## Foco de revisão
1. Usuário com filtro que devolve exatamente 5.000 achados → o aviso de corte NÃO deve aparecer (teste em A1: `total == limite` sem `truncado`).
2. Recoleta de truncados com PNCP fora do ar → a rotina do dia termina normal e as 3 chaves continuam marcadas (teste em A2).
3. Linha do cache cuja chave não tem o formato `cnpj-ano-seq` (ou já tem nº de controle) → a ponte não a toca (teste em A3).
4. Reconstrução do histórico do KPI rodada duas vezes no mesmo dia → fica UMA cópia de segurança, a mais recente, nunca zero (teste em B5).
5. Processo do KPI casado por órgão+molécula+data com DOIS editais candidatos → fica `sem_publicacao` com `casou_por='ambiguo'`, nunca escolhe um (teste em D1b).

---

## FASE A — silêncios e truncamentos

### Tarefa A1: aba PNCP avisa que a lista foi cortada

**Arquivos:**
- Modificar: `services/pncp_service.py:2996-3090` (`carregar_cruzamentos`)
- Modificar: `web/backend/app/routers/pncp.py:150-181` (`listar_cruzamentos`)
- Modificar: `web/frontend/src/components/PncpTab.jsx:157-166` (callback de `getCruzamentos`) e o bloco de avisos (`:589-595`, onde já existe o aviso `varredura.truncado`)
- Teste: `tests/test_pncp_listagem_cortada.py` (criar), `tests/test_frontend_pncp_listagem_cortada.py` (criar)

**Interfaces:**
- Produz: `carregar_cruzamentos(...)` devolve o DataFrame com `df.attrs["total_sem_limite"]: int`; a rota devolve `{"total": len(df), "total_sem_limite": int, "truncado": bool, ...}` com `truncado = total_sem_limite > len(df)`.

- [ ] **Passo 1: teste do serviço** — em `db_vazio`, gravar 7 linhas em `pncp_cruzamentos` (via `_persistir`, modelo `tests/test_pncp_revarredura.py::_linha_achado`, variando `numero_item`) e chamar `carregar_cruzamentos(db, limite=5)`: `len(df) == 5` e `df.attrs["total_sem_limite"] == 7`; com `limite=7`: `attrs == 7` e `len == 7`; com filtro `empresa` (caminho pandas): o mesmo.
- [ ] **Passo 2: rodar e ver falhar** (`KeyError: 'total_sem_limite'`).
- [ ] **Passo 3: implementar** — um `SELECT COUNT(*)` com o MESMO `WHERE`/params antes do `SELECT` principal (no caminho `empresa`, contar depois do filtro pandas, antes do `head`); gravar em `df.attrs`.
- [ ] **Passo 4: teste da rota** — `TestClient(app)` sem `with`, `dependency_overrides` para `get_backend` e usuário admin (modelo `tests/test_importar_contratos_rebuild.py`): resposta tem `truncado is True` quando `total_sem_limite > total`, `False` quando iguais (Foco 1).
- [ ] **Passo 5: implementar na rota** (ler `df.attrs`).
- [ ] **Passo 6: teste de tela** — `PncpTab.jsx` contém `cruz.truncado` e um texto com `total_sem_limite`.
- [ ] **Passo 7: implementar na tela** — estado `corte = {truncado, total, total_sem_limite}`; banner âmbar no mesmo lugar do aviso de varredura: "Mostrando {total} de {total_sem_limite} achados — a lista e a exportação estão cortadas; filtre por UF, molécula ou cliente para ver o resto."
- [ ] **Passo 8:** `python -m pytest tests/test_pncp_listagem_cortada.py tests/test_frontend_pncp_listagem_cortada.py tests/test_pncp_revarredura.py -q` → passa; `npm run build` no Windows.
- [ ] **Passo 9: commit** — `fix(pncp): listagem avisa quando o teto de 5000 corta os achados`.

### Tarefa A2: recoleta dos itens truncados dentro da rotina diária

**Arquivos:**
- Modificar: `web/backend/app/rotinas.py:109-114` (`varredura_pncp`)
- Teste: `tests/test_rotina_recoleta_truncados.py` (criar)

**Interfaces:**
- Consome: `pncp_service.recoletar_itens_truncados(db, limite=100, ativo=None) -> dict` (já existe, `:1990`).
- Produz: `varredura_pncp(b)` chama `recoletar_itens_truncados(b.db, limite=50)` DEPOIS da varredura, dentro de `try/except` que só loga; o resultado entra no log da rotina.

- [ ] **Passo 1: teste** — com `monkeypatch` em `rotinas.pncp_service.varrer_*` (o que a função chama hoje) e em `recoletar_itens_truncados` gravando os args: `varredura_pncp(b)` chama a recoleta com `limite=50`; se a recoleta levanta `RuntimeError`, `varredura_pncp` ainda devolve `True` (Foco 2).
- [ ] **Passo 2: rodar e ver falhar.**
- [ ] **Passo 3: implementar** (chamada + try/except + log).
- [ ] **Passo 4: rodar** `python -m pytest tests/test_rotina_recoleta_truncados.py tests/test_rotinas*.py -q` → passa.
- [ ] **Passo 5: commit** — `fix(pncp): rotina diária recoleta os itens marcados como truncados`.

### Tarefa A3: ponte do cache antigo — `numero_controle_pncp` derivado da chave

**Arquivos:**
- Criar: função `preencher_numero_controle_do_cache(conn) -> dict` em `services/pncp_service.py`, ao lado de `chave_cache_itens` (`:1678`)
- Criar: `scripts/backfill_ncp_cache.py` (casca de CLI, modelo `scripts/backfill_situacao_item.py`: dry-run padrão, `--aplicar`)
- Teste: `tests/test_ponte_cache_ncp.py` (criar)

**Interfaces:**
- Chave `'{cnpj14}-{ano}-{seq}'` → nº de controle `'{cnpj14}-1-{seq:06d}/{ano}'` (formato do PNCP para contratações; conferir contra 3 linhas reais que têm os dois campos antes de implementar — passo 0).
- Produz: `{"lidas", "derivadas", "ja_tinham", "chave_fora_do_padrao"}`; só UPDATE de `numero_controle_pncp` onde está vazio.

- [ ] **Passo 0: medir** — `SELECT chave, numero_controle_pncp FROM pncp_itens_cache WHERE numero_controle_pncp<>'' LIMIT 20` (só leitura) e confirmar que a regra reproduz os 20. Anotar no docstring. Se não reproduzir, parar e relatar.
- [ ] **Passo 1: testes** — chave `'07954571000104-2026-244'` sem nº → recebe `'07954571000104-1-000244/2026'`; linha que já tem nº → intocada (`ja_tinham == 1`); chave `'lixo'` → intocada (`chave_fora_do_padrao == 1`) (Foco 3); `aplicar=False` não grava.
- [ ] **Passo 2: ver falhar. Passo 3: implementar. Passo 4: rodar o arquivo + `tests/test_status_sem_vencedor.py`** (o backfill de ontem passa a alcançar essas linhas).
- [ ] **Passo 5:** dry-run do script no `dados.db` (só leitura) → esperado ≈ 7.183 derivadas. Luiz roda `--aplicar` com o sistema fechado e depois `scripts/backfill_situacao_item.py --aplicar` de novo.
- [ ] **Passo 6: commit** — `fix(pncp): cache antigo ganha nº de controle derivado da chave`.

### Tarefa A4: Compras.gov — por que a SES-SP 2026 estourou 40 páginas se o mês é dividido

**Arquivos:**
- Modificar: `services/dados_publicos/br_compras.py:270-300` (`_ler_periodo`) conforme a medição
- Teste: `tests/test_br_compras_janela.py` (criar ou estender o existente para Compras.gov)

- [ ] **Passo 0: medir** — com uma sessão falsa que devolve `paginas=103` para a janela do mês e metades que ainda passam de 40, reproduzir o detalhe gravado em `dp_licitacao_coletas` ("103 páginas (limite 40)") e descobrir em que ponto a divisão para (hipótese: `_ler_periodo` só divide quando `ini != fim`, e a janela de um único dia ou de "mês corrente até hoje" não divide).
- [ ] **Passo 1: teste** que reproduz o caso medido e espera `completo=1` com todas as páginas lidas (dividindo até 1 dia; se 1 dia ainda estoura, `completo=0` com o detalhe dizendo o dia).
- [ ] **Passo 2-4:** falhar → implementar → passar (`python -m pytest tests/test_br_compras_janela.py tests/test_dados_publicos*.py -q`).
- [ ] **Passo 5: commit** — `fix(compras-gov): janela que estoura o teto divide até o dia`.

---

## FASE B — esquema

### Tarefa B1: DROP `catmat_itens` / `catmat_pdm` e o código que só existe para elas

**Arquivos:**
- Modificar: `database.py:1643-1683` (CREATE/índices → `DROP TABLE IF EXISTS` com comentário datado), `:91-95` (lista de tabelas)
- Modificar: `services/catmat_service.py` (remover `carregar_catmat`, `_gravar_*` das duas tabelas, `nomes_pdm`, `e_lixo_pdm`; manter só o que `dp_catalogo_*` usa — conferir com `grep -n "catmat_service" services web/backend`)
- Modificar: `services/matcher_25.py` e `services/pncp_service.py` (referências a `catmat_pdm` passam a `dp_catalogo_pdm`, se forem lidas; se forem só comentário, atualizar o comentário)
- Mover: `scripts/carregar_catmat.py` → `scripts/medicoes/` (C1)
- Teste: `tests/test_catmat.py` (atualizar: o que testava as tabelas mortas sai; o que testa `dp_catalogo_*` fica)

- [ ] **Passo 1: teste** — `db_vazio`: `catmat_itens` e `catmat_pdm` NÃO existem em `sqlite_master`; um banco com as duas tabelas vazias, ao passar pelo `DatabaseManager`, fica sem elas.
- [ ] **Passo 2-4:** falhar → implementar → `python -m pytest tests/test_catmat.py tests/test_matcher_25.py tests/test_pncp_*.py -q` passa; `python -c "from app.main import app"` importa.
- [ ] **Passo 5: commit** — `chore(banco): remove catmat_itens/catmat_pdm (substituídas por dp_catalogo_*)`.

### Tarefa B2: `pncp_uasg` — confirmar e remover

- [ ] **Passo 0: medir** — `grep -n "_gravar_uasg\|cnpj_por_uasg" services/` e `SELECT COUNT(*) FROM pncp_uasg`: se a função que grava é alcançável pela varredura e a tabela segue vazia, o caminho nunca executa. Relatar em uma linha.
- [ ] **Passo 1:** se morto — teste de ausência da tabela; remover CREATE (`database.py:1308-1317`), `_gravar_uasg` e a consulta (`pncp_service.py:736-760`), entrada `"uasg"` em `:3744`; trocar pela consulta em `dp_uasg` se o fallback for usado.
- [ ] **Passo 2:** suíte PNCP verde; commit `chore(banco): remove pncp_uasg`.

### Tarefa B3 (decisão): aba PCA antiga (REME) × PCA da aba Mercado
- [ ] **Passo 0:** apresentar ao Luiz: `pncp_pca` 0 linhas; `dp_pca_itens` 265.491; rotas `/pca/importar` e `/pca/resumo` usadas pela `PcaTab.jsx`. Pergunta: desligar a aba antiga?
- [ ] **Se sim:** remover `PcaTab.jsx` da `RemeTab`/rotas, `routers/reme.py` (rotas `/pca/*`), `services/pca_service.py`, CREATE de `pncp_pca` (`database.py:1390-1615`), flag em `docs/MODULOS.md`; testes que cobriam a aba saem no mesmo commit com justificativa. Commit `chore(reme): remove a aba PCA antiga (substituída pelo PCA da aba Mercado)`.

### Tarefa B4 (decisão): vigilância do REME
- [ ] **Passo 0:** apresentar: tela viva, 0 cadastros, rota `/reme/vigilancia/alvos` sem uso. Manter ou remover?
- [ ] **Se remover:** `RemeTab.jsx` (bloco de vigilância), `routers/reme.py:158-195,295`, `services/reme.py:615-660`, CREATE `database.py:1374-1383`, `pncp_service.py:3750`. Commit `chore(reme): remove vigilância (nunca usada)`.

### Tarefa B5: reconstrução do KPI mantém só a última cópia de segurança

**Arquivos:**
- Modificar: `services/kpi_historico.py:80-115` (cria `kpi_*_bak_<carimbo>`)
- Teste: `tests/test_kpi_historico_backup.py` (criar)

- [ ] **Passo 1: teste** — rodar a reconstrução duas vezes em `db_vazio` com tabelas KPI mínimas: ficam exatamente 4 tabelas `_bak_` (uma por tabela refeita), com o carimbo mais recente; a cópia anterior some (Foco 4). Com uma só rodada, as 4 existem.
- [ ] **Passo 2-4:** falhar → implementar (`DROP TABLE IF EXISTS` das `_bak_` anteriores ANTES de criar as novas, dentro da mesma transação) → `python -m pytest tests/test_kpi_*.py -q`.
- [ ] **Passo 5: commit** — `fix(kpi): reconstrução guarda uma cópia de segurança, não uma por rodada`.

---

## FASE C — organização (sem mudança de comportamento)

### Tarefa C1: `scripts/medicoes/`
- [ ] Mover os 28 scripts de medição (`medir_*`, `amostra*`, `auditar_*`, `diagnostico_*`, `comparar_*`, `conferir_*`, `dimensionar_*`, `levantar_*`, `localizar_*`, `corte_*`, `ganho25_output.txt`, `carregar_catmat.py`) para `scripts/medicoes/` com `README.md` (uma linha por arquivo: data e o que mediu, tirada do docstring).
- [ ] Ajustar `sys.path.insert` de cada um (sobe DOIS níveis agora) e os docs que citam o caminho (`grep -rn "scripts/medir_\|scripts/amostra" docs services tests`).
- [ ] `python -m pytest -q` verde (`test_ficha_lab.py` usa `scripts/ficha_lab_cli.mjs`, que fica). Commit `chore(scripts): medições de uma vez vão para scripts/medicoes`.

### Tarefa C2: planilhas e CSVs da raiz
- [ ] Criar `trabalho/` (planilhas: `RELATÓRIO CONTRATOS *.xlsx`, `INADIMPLENCIA *.xlsx`, `prospeccao_por_contrato_*.xlsx`, `bevacizumabe CE.xlsx`, `Cópia de INADIMPLENCIA JUNHO.xlsx`) e `scripts/medicoes/amostras/` (`amostra_*.csv`, `diagnostico_cobertura_planos.csv`, `BEVACIZUMABE PB.csv`, `lista.txt`), com README em cada uma.
- [ ] Conferir `grep -rn "amostra_\|RELATÓRIO CONTRATOS" scripts tests` e ajustar caminhos; `.gitignore` continua cobrindo. Commit `chore(pasta): material de trabalho sai da raiz`.

### Tarefa C3: `docs/historico/`
- [ ] Mover `ONDA*_RESUMO.md`, `PROMPT_DEV_*.md`, `MEDICAO_*.md`, `CONFERENCIA_*.md`, `DIAGNOSTICO_*.md`, `CLASSIFICACAO_ITENS_PCA_2026.md`, `CRUZAMENTO_PCA_CONTRATOS.md` para `docs/historico/` com índice; atualizar links em `CLAUDE.md`, `docs/PRD.md` e `docs/PNCP_MELHORIAS_BUSCA.md`. Commit `docs: histórico de ondas e medições em docs/historico`.

### Tarefa C4: rotas sem uso
- [ ] Documentar em `docs/RODAR.md` as 6 administrativas (`otimizar_banco`, `reindexar_fts`, `reagregar`, `kpi/religar`, `capag/status`, `capag/atualizar`) — o que fazem e quando chamar (curl com token).
- [ ] **Decisão do Luiz** sobre as 6 abandonadas; se remover: rota + serviço + teste de caracterização que a cobria, um commit por router; `python audit_gate.py` verde. Commit `chore(api): remove rotas sem tela`.

### Tarefa C5: `useApiQuery.jsx` e `@tanstack/react-query`
- [ ] Remover `hooks/useApiQuery.jsx` e a dependência do `package.json`; `npm install` + `npm run build` no Windows; `grep -rn "react-query" web/frontend/src` vazio. Commit `chore(front): remove react-query sem uso`.

### Tarefa C6: funções sem chamada
- [ ] Para cada uma das 27 (apêndice da varredura): se só teste/script a chama e ela não é a régua de nada (`molecula_norm.*` FICA), remover função + teste; `recoletar_itens_truncados` e `marcar_suspeitas_no_teto` FICAM (A2 as usa). Commit `chore: remove funções sem chamada`.

---

## FASE D — dados que já estão no banco

### Tarefa D1a: medir o casamento alternativo KPI × PNCP (só leitura, decide D1b)

**Arquivos:**
- Criar: `scripts/medicoes/medir_casamento_kpi_pncp.py`

- [ ] Para os 2.472 processos `etapa='sem_publicacao'`: quantos casam por (a) `kpi_nao_captados.numero_controle` do mesmo `cnpj` + molécula no título, (b) (CNPJ do órgão via `orgao_vinculos`) + molécula + `data_publicacao` em ±30 dias de `data_abertura` em `pncp_cruzamentos`/`pncp_prospeccao`, (c) os dois. Contar únicos × ambíguos (2+ candidatos). Amostra de 20 casamentos únicos para o Luiz conferir à mão (planilha em `trabalho/`).
- [ ] Relatar; **o Luiz decide** se D1b vale.

### Tarefa D1b: regra nova de casamento no KPI (se aprovada)

**Arquivos:**
- Modificar: `services/kpi_dl_andamento.py` (função que atribui `casou_por`; `:200-290`)
- Teste: `tests/test_kpi_dl_andamento.py` (estender)

- [ ] **Passo 1: testes** — processo sem CNPJ casado mas com um único edital em `kpi_nao_captados` do mesmo órgão/molécula/janela → `casou_por='nao_captado'`, `etapa` deixa de ser `sem_publicacao`; com DOIS candidatos → `casou_por='ambiguo'`, `etapa='sem_publicacao'` (Foco 5).
- [ ] **Passo 2-4:** falhar → implementar → `python -m pytest tests/test_kpi_*.py -q`.
- [ ] **Passo 5: commit** — `feat(kpi): casa processo com edital já captado por órgão/molécula/data`.

### Tarefa D2: Oportunidades — "novas desde a última vez" e encerradas fora da lista padrão

**Arquivos:**
- Modificar: `services/oportunidades_service.py` (listagem) e `web/backend/app/routers/oportunidades.py` (param `somente_novas: bool`, `incluir_encerradas: bool`), `OportunidadesTab.jsx` (chips, mesmo padrão de `PNCP_CHIPS_NOVIDADE`)
- Teste: `tests/test_oportunidades_novidades.py` (criar)

- [ ] **Passo 1: testes** — `visto=0` entra em `somente_novas`; marcar vistas (`POST /oportunidades/marcar_vistas` com ids) zera o chip; encerradas (`encerramento_proposta < hoje`) ficam fora por padrão e entram com `incluir_encerradas=1`; **nenhum DELETE**.
- [ ] **Passo 2-4:** falhar → implementar → suíte de oportunidades verde.
- [ ] **Passo 5: commit** — `feat(oportunidades): chip de novidades e encerradas escondidas por padrão`.

### Tarefa D3: CAPAG na aba Títulos

**Arquivos:**
- Modificar: `services/titulos_service.py` (listagem recebe `capag_nota`/`capag_tipo` via `prospeccao_service._anexar_capag`-like: extrair essa função para `services/capag_service.py` como `anexar_capag(db, df, col_orgao, col_uf)` e usar nos dois lugares), `routers/titulos.py`, `TitulosPage.jsx` (coluna "CAPAG" com a nota e tooltip da referência)
- Teste: `tests/test_titulos_capag.py` (criar)

- [ ] **Passo 1: teste** — título de órgão municipal com nota "C" em `capag_municipios` → linha devolve `capag_nota == "C"`; órgão sem nota → `""`; nunca chama rede.
- [ ] **Passo 2-4:** falhar → implementar (extrair + reutilizar) → `python -m pytest tests/test_titulos*.py tests/test_prospeccao*.py -q`.
- [ ] **Passo 5: commit** — `feat(titulos): nota CAPAG do órgão ao lado da inadimplência`.

### Tarefa D4: situação terminal do item no KPI

**Arquivos:**
- Modificar: `services/kpi_dl_andamento.py` (etapa `fracassada` quando todos os itens da contratação casada estão em `SITUACOES_SEM_VENCEDOR`)
- Teste: `tests/test_kpi_dl_andamento.py` (estender)

**Interfaces:** consome `pncp_service.SITUACOES_SEM_VENCEDOR` e `pncp_itens_cache.itens[*].situacaoCompraItemNome`.

- [ ] **Passo 1: teste** — processo com `numero_controle` cujo cache só tem itens "Deserto"/"Fracassado" → `etapa == 'fracassada'`, `vencedor == ''`; com um item "Em andamento" → etapa inalterada.
- [ ] **Passo 2-4; Passo 5: commit** — `feat(kpi): processo cujo edital fracassou deixa de ser "sem vencedor"`.

### Tarefa D5: marca do concorrente no olho da aba Contratos

**Arquivos:**
- Modificar: `services/pncp_service.py:3180-3230` (`_anexar_vencedores_e_precos` — já traz `dp_licitacao_itens`; expor `marca` na flag), `web/frontend/src/utils/pncp.js` (`olhoPncp`: `CONCORRENTE`/`NOSSO` acrescentam ` (marca X)` quando `flag.marca`)
- Teste: `tests/test_status_sem_vencedor.py` (estender) e `tests/test_frontend_status_sem_vencedor.py`

- [ ] **Passo 1: testes** — flag de item vindo de `dp_licitacao_itens` com `marca='MABTHERA'` → `flag["marca"] == 'MABTHERA'`; `pncp.js` usa `flag.marca` no `case 'CONCORRENTE'`.
- [ ] **Passo 2-4; Passo 5: commit** — `feat(pncp): marca do concorrente no olho`.

---

## Ordem sugerida
A1 → A2 → A3 (+ rerodar o backfill de ontem) → B1 → B5 → C1/C2/C3 (um dia) → perguntar B3/B4/C4 → D1a (medição) → D4 → D2 → D3 → D5 → A4 → B2 → C5/C6 → D1b se aprovado.

## Autorrevisão
- Cobertura da spec (com errata): T1=A1, T2=A4, T4 fora (já decidido como etapa seguinte da Prospecção), T5=A2, T6=A3, T7/T8 sem ação (documentado), §2=B1-B5, §3=C1-C6, D1=D1a/b, D2=D2, D3=D3, D4=D4, D5 fora (mapa de fontes), D6=D5, D7=A3.
- Nomes: `total_sem_limite`/`truncado` (A1 serviço→rota→tela); `preencher_numero_controle_do_cache` (A3); `anexar_capag(db, df, col_orgao, col_uf)` (D3); `SITUACOES_SEM_VENCEDOR` (D4, existe desde 09/11).
- Pontos que param para decisão: B3, B4, C4, D1b — marcados.
