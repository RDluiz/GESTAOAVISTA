# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## O sistema

GESTÃO A VISTA — ferramenta interna da Oncoprod (distribuidora de medicamentos oncológicos) para a venda a órgãos públicos: vendas, contratos, reservas, títulos/inadimplência e inteligência de mercado (PNCP, prospecção, oportunidades, PCA, REME, CAPAG, dados abertos estaduais, KPI de processos). Não é ERP. FastAPI + SQLite no backend, React/Vite no front, rodando numa máquina Windows **a partir desta própria pasta**. Código, comentários, docs e commits são em português.

Referências em `docs/`: `PRD.md` (regras de negócio e papéis), `arquitetura.md` (fluxos em Mermaid — números de agosto, desatualizados), `MODULOS.md`, `RODAR.md`, `SEGURANCA.md`, `RBAC.md`, `PNCP_MELHORIAS_BUSCA.md` (linha de base das medições da busca no PNCP), e `docs/historico/` (histórico de ondas e medições).

## `dados.db` na raiz é o banco de produção

- O `.env` não define `ONCOPROD_DB`; `caminhos.py` resolve bancos, `config.json`, `Backups/` e `logs/` a partir da pasta do código. Portanto `dados.db` (~1 GB) e `web_users.db` daqui **são os dados reais**, em uso pelo sistema aberto.
- Antes de qualquer operação que grave no `dados.db` (scripts de `scripts/`, importação, backfill), avise "banco ocupado"; ao terminar, "banco livre". Um clique na tela durante a escrita causa `database is locked`.
- Teste e experimento nunca apontam para o `dados.db` (use a fixture `db_vazio`). Ler dado real para medir ou conferir é aceitável; escrever, só com pedido explícito.
- `dados_antes_emagrecer.db` e `Backups/*.zip` são cópias, não o banco ativo.
- `config.json` também é dado local: fora do git desde 07/12/2026 (a tela de Configurações o regrava); o modelo versionado é `config.example.json`. Se faltar, o boot recria a última versão que esteve no git (`config/settings.py::garantir_config_json`). Os e-mails e domínios reais da empresa só existem nele: desde 08/12/2026 os padrões do código são vazios, e sem a conta do Outlook ("Email Alvo") as importações param e avisam.

## Comandos

```bash
# Dependências: o sistema roda no .venv da raiz (Fase 4A-3, 08/12/2026), nunca no Python global,
# que é compartilhado com outros programas. O web/install.bat cria o .venv e instala o lock; o
# atualizador também instala nele. Os comandos Python daqui em diante valem com o .venv ativado
# (.venv\Scripts\activate) ou com .venv/Scripts/python.exe no lugar de python.
python -m venv .venv                      # só se ainda não existir (o install.bat faz isto)
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
python scripts/gerar_lock.py              # depois de mudar uma versão: pytest + audit_gate limpos, e regera o lock (no .venv)
playwright install chromium               # só para a importação do MobileLink
cd web/frontend && npm install

# Testes — sempre da raiz (pytest.ini: testpaths=tests, -q --tb=short). ~2.790 testes, ~2,5 min (08/12/2026).
python -m pytest
python -m pytest tests/test_reservas.py
python -m pytest tests/test_reservas.py::nome_do_teste -v
python -m pytest -k hash
MODULO_PNCP=0 python -m pytest            # desligar um módulo não pode derrubar o resto

# Gate local (substitui CI): segredos, rotas sem auth, .env, pip-audit, pytest
python audit_gate.py
python audit_gate.py --only segredos,rotas

# Desenvolvimento
cd web/backend && python -m uvicorn app.main:app --reload --port 8000 --no-proxy-headers
cd web/frontend && npm run dev            # http://localhost:5174, proxy /api -> 8000
cd web/frontend && npm run build          # gera dist/, servido na porta 8000 quando SERVIR_TELAS=1
```

Não há linter configurado nem test runner JavaScript. O `.env` precisa de `SECRET_KEY` — sem ela o app não importa e `tests/test_rbac_rotas.py` é pulado inteiro. Swagger só com `ENABLE_DOCS=1`. Token para testar a API: `TOKEN=$(python scripts/token_teste.py admin)` (da raiz; pede o nome do usuário como confirmação, vale no máximo 15 min, não se renova e só sai na tela) — use direto na chamada, nunca em arquivo; `--invalidar` derruba antes da hora (junto com a sessão do navegador desse usuário). Regras no topo do script. Desde 07/12/2026 o token leva a versão da senha: o antigo `create_access_token({'sub': ...})` é recusado. Leva também a versão da sessão: um "Sair" do usuário derruba os tokens dele.

Atalhos em `web/`: `iniciar_rapido.bat` (uso diário: atualiza o código pelo GitHub com `scripts/atualizar_codigo.py` — só na `main`, só avanço limpo; o que travar vira AVISO no log e no `/api/health` do admin —, compila se preciso e serve tudo na 8000), `iniciar_rapido_consulta.bat` (sem rotinas diárias), `iniciar_agendador.bat`, `start_local.bat` (API + Vite, sem `--reload`) e `start_dev.bat` (com `--reload`, só para programar — nunca em produção). Tudo escuta só em 127.0.0.1; acesso de fora só pelo Cloudflare Tunnel + Access apontando para `http://127.0.0.1:8000` (decisão de 07/12/2026; com o túnel no ar, `PROXY_CONFIAVEL=cloudflare` no `.env`). O X-Forwarded-For nunca é lido: a API sobe com `--no-proxy-headers` (`app/limiter.py`). Todo `.bat` (raiz e `web/`) roda o Python do `.venv` da raiz e, sem ele, para e manda rodar o `web\install.bat` (Fase 4A-3, `tests/test_python_do_sistema.py`).

## Arquitetura

**Caminho da requisição:** `web/frontend/src` → `api/client.js` (axios, JWT do localStorage, retentativa de GET) → `web/backend/app/main.py` → `app/routers/*` → `Depends(get_backend)` devolve o singleton `BackendLogica` (`services/backend.py`) → serviços em `services/` → `DatabaseManager` (`database.py`: sqlite3 puro, sem ORM, WAL, `busy_timeout` de 30 s; pandas para transformar).

**Pacotes fora do lugar:** `database.py`, `caminhos.py`, `config/` e `services/` ficam na raiz; o backend roda de `web/backend` (pacote `app`) e `app/config.py` carrega o `.env` e põe a raiz no `sys.path`. O cliente da API do PNCP mora em `COMPRAS/monitor_pncp/pncp_api.py`, também importado via `sys.path` (`services/pncp_service.py`, `tests/conftest.py`). `database.py` e `services/backend.py` vêm da antiga versão desktop.

**Esquema:** não há ferramenta de migração. Tabelas nascem com `CREATE TABLE IF NOT EXISTS` e colunas novas com `ALTER TABLE` condicionado à existência da coluna, no `DatabaseManager` ou no próprio serviço dono (`services/dados_publicos/repositorio.py`, `services/kpi_*.py`…). `app_meta` é chave/valor (datas de importação, marcas de rotina, `versao_dados`).

**Escopo por consultor (regra de segurança central):** consultor só vê as UFs/clientes do seu setor; admin e supervisor veem tudo. O mapa vem da tabela `consultores` (editada em Configurações), com fallback em `config.json` (`app/mapa.py`). Em `app/deps.py`: `get_current_user`, `require_admin`, `require_admin_ou_supervisor`, `escopo_usuario` (o setor do consultor vem do token, nunca do parâmetro `?consultor=`), `get_user_ufs`, `aplicar_filtro_*`. Os filtros são fail-closed: na dúvida devolvem vazio e marcam `aviso_escopo` (`app/escopo_aviso.py` + `app/middleware_aviso_escopo.py` → banner no `Layout.jsx`). SQLite não tem RLS: **toda rota nova que devolve dado de UF/cliente precisa aplicar o escopo** — em pandas ou no WHERE (como `_where_prospeccao`/`_where_oportunidades`). `audit_gate.py` e `tests/test_rbac_rotas.py` inspecionam as rotas (autenticação obrigatória; destrutivas só admin); `tests/test_isolamento.py` cobre o filtro por UF.

**Módulos com flag:** o núcleo está sempre ligado; `pncp`, `oportunidades`, `prospeccao` (+capag), `reme` (+pca), `auditoria`, `kpi` e `mercado` desligam com `MODULO_<NOME>=0`. Módulo novo = router + entrada em `app/flags.py` + `include_router` condicional em `main.py` + linha em `docs/MODULOS.md`. O núcleo não importa módulo desligável no topo.

**Atualizador geral** (18/11/2026): `ATUALIZAR_TUDO.bat` → `scripts/atualizar_tudo.py` → `app/atualizador.py` roda em sequência todas as rotinas de fonte externa (backup, pncp, atualizacoes, esferas, oportunidades, vencedores, portais, capag, prospeccao) com a mesma trava das rotinas; opções `--forcar`, `--so`, `--hibernar`, `--desligar`; relatório em `logs/atualizacao_*.txt`.

**Rotinas diárias** (`app/rotinas.py`, lista `ROTINAS`): manutencao, backup, pncp, pncp_atualizacoes (o que mudou desde ontem no PNCP: relê vencedor/preço/situação só das compras já acompanhadas — `services/pncp_atualizacoes.py`, 23/11/2026), esferas_pncp, oportunidades, capag, kpi_processos, dados_publicos, licitacoes_nacional (vencedores e preços das 27 UFs + contratos federais), prospeccao_nacional (desligada até `PROSPECCAO_NACIONAL_POR_RODADA`>0). Sobem em thread no boot da API ou, com `AGENDADOR_EXTERNO=1`, no processo `web/backend/agendador.py` (a partir de `HORA_ROTINAS`, padrão 6h). Cada uma roda sob trava no banco (`app/trava_rotina.py`) e, se falhar, espera 1 h antes da próxima tentativa automática.

**Cache entre processos:** `app/cache.py` (TTL em memória), os caches do CMM e o do mapa de consultores não têm assinatura no banco. Quem invalida chama `app.versao_dados.avisar()` (incrementa `versao_dados` no `app_meta`); um middleware chama `conferir()` a cada requisição `/api/` e limpa os caches locais se a versão mudou. Cache novo desse tipo entra em `INVALIDADORES`.

**Importações longas** (vendas, títulos, reservas, KPI, auditoria) respondem em SSE (`text/event-stream`). O front lê com `fetch` direto, sem passar pelo interceptor do axios — token e 401 são tratados na própria página (ver `VendasPage.jsx`).

**Integrações:** API pública do PNCP; API do Portal da Transparência federal (contratos vigentes de MS, EBSERH e Forças Armadas — `services/dados_publicos/transparencia_contratos.py`, chave `TRANSPARENCIA_CHAVE`); atas de medicamentos da SESAP-RN (planilha pública, `rn_atas.py`) e dados abertos da SES-RS (contratos com consumo e situação do estoque nos municípios, `rs_saude.py`, tabela `dp_rs_estoque`); portais de dados abertos de 11 estados (`services/dados_publicos/<uf>.py`, certificados via `truststore`); planilhas CAPAG do Tesouro; Outlook via COM (só Windows: e-mails de reservas, títulos e KPI); MobileLink/Onco+ via Playwright (`script_mobilelink.py`).

## Regras de domínio que atravessam vários arquivos

- **Coleta nacional, tela por região (decisão do Luiz, 18/11/2026):** toda busca em fonte externa cobre as 27 UFs sozinha, pelo agendador — nunca depende de um consultor da região clicar. O que cada um VÊ é filtrado por `get_user_ufs` (na aba Mercado: `routers/mercado.py::restringir_ufs`, travado por `tests/test_exibicao_por_regiao.py`).
- **Silêncio da fonte (não vi ≠ não existe):** falha de rede, 403/404, timeout ou carga parcial nunca viram "não existe". Nada é apagado por ausência; só carga íntegra pode marcar ausência (`ausente_em`), e achado só é descartado com resposta válida da fonte. Ver `services/catmat_service.py`, `services/dados_publicos/repositorio.py`, `services/esfera_orgao.py`, `services/busca_por_orgao.py`.
- **API do PNCP:** o filtro `ufs` vai repetido (`ufs=PB&ufs=RN`); separado por vírgula a API devolve 0 em silêncio. A busca é sempre por princípio ativo (molécula sem sal), nunca por marca; a chave do cruzamento é (CNPJ do órgão, princípio ativo).
- **`services/molecula_norm.py` é a régua única de normalização de molécula.** Alterar uma constante invalida a comparação com as medições anteriores: re-meça a linha de base no mesmo commit e registre em `docs/PNCP_MELHORIAS_BUSCA.md`. A divergência com `pncp_service._norm` é deliberada — não unificar sem re-medir.
- **Identidade dos registros:** vendas deduplicam por `hash_venda` (`services/utils.py`, versão no `app_meta`, índice UNIQUE + `INSERT OR IGNORE`); reservas por `COLUNAS_ESTAVEIS_RESERVA` (QTD e STATUS ficam fora de propósito). Travadas por `tests/test_chaves.py` e `tests/test_reservas.py`.
- **Cache de itens comprimido (10/11/2026):** `pncp_itens_cache.itens` é BLOB zlib (linhas antigas ainda podem estar em texto). Toda leitura passa por `pncp_service.desempacotar_itens`; SQL com `json_each`/`json_array_length` sobre essa coluna não enxerga linha comprimida.
- **`garantir_tabela(s)(db)`** dos serviços leva `@uma_vez_por_banco` (`services/ddl_unico.py`): leitura não abre conexão de DDL a cada requisição; quem escreve esquema de propósito passa `forcar=True`.
- **RG e CPF do signatário** (config.json → `notificante` → `suspensao`): só o admin vê. `GET /api/config/` é `require_admin`, e o ofício de suspensão gerado por consultor ou supervisor sai sem os documentos (`routers/titulos.py::_sem_documentos_do_signatario`, `tests/test_rg_cpf_so_admin.py`). Rota nova que devolva o notificante faz o mesmo.
- **Fuso:** `DATE('now')` do SQLite é UTC; o sistema trabalha no horário local. Já causou bug (ver `tests/*fuso*.py`).

## Testes

- São **testes de caracterização**: travam o comportamento atual. Quebrou = "mudei um comportamento de propósito?". Se sim, atualize o teste no mesmo commit e explique por quê. Valor esperado vem de **executar** a função, nunca escrito de cabeça; ao criar teste, quebre o código uma vez para ver o teste acusar.
- Banco temporário: fixture `db_vazio`. O `conftest.py` desvia `logs/` para pasta temporária, desliga o contador `versao_dados` e põe raiz, `COMPRAS/monitor_pncp` e `web/backend` no `sys.path`.
- O front é coberto por testes Python que leem os `.jsx`/`.js` (`test_frontend_*.py`, `test_ordenacao_e_filtros.py`, …) ou executam a função real via Node (`test_ficha_lab.py` → `scripts/ficha_lab_cli.mjs`; pula sem `node`). Esse último também lê linhas reais do `dados.db`, só leitura.
- Teste de rota: `TestClient(app)` **sem** `with` + `app.dependency_overrides` para `get_backend` e o papel (modelo: `test_importar_contratos_rebuild.py`). Com `with`, o lifespan abre o `dados.db` real e dispara as rotinas diárias.
- Mapa da suíte por área, lacunas conhecidas e onde colocar teste novo: `tests/README.md`.

## Convenções

- Commits: `tipo(escopo): descrição` em português — `feat(pncp): …`, `fix(telas): …`, `perf(banco): …`.
- Comentários guardam o histórico da decisão com data ("CORRIGIDO em 30/07/2026: antes…, por isso…"). Leia antes de simplificar um trecho — muitos fecham bugs reais — e mantenha o padrão ao corrigir.
- `.gitattributes`: LF em tudo, CRLF nos `.bat`.
- Planilhas, CSVs de amostra, bancos e as pastas `Onco+/`, `Backups/`, `Temp/`, `logs/`, `LABORATORIOS - MOLECULAS/` na raiz são material de trabalho, não código.
