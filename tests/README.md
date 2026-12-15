# Testes — GESTÃO A VISTA

## Rodar

```bat
web\install.bat                          :: 1a vez: cria o .venv da raiz e instala o lock
.venv\Scripts\python.exe -m pytest
```

Da raiz do projeto (`RESERVA_WEB`). São cerca de 2.790 testes em 134 arquivos, e a
suíte leva cerca de 2,5 minutos (medido em 08/12/2026). As versões vêm do lock,
instaladas no `.venv` da raiz (Fase 4A-3): o Python global da máquina é
compartilhado com outros programas e não serve de referência — lá a suíte
passava por causa de pacote que o lock não trazia (httpx). Os comandos abaixo
valem com o `.venv` ativado. Nenhum teste grava em dado real:
todo teste usa banco temporário que o pytest apaga no fim, e o `conftest.py`
desvia os logs para uma pasta temporária. A única leitura de dado real é a de
`test_ficha_lab.py`, que confere até 50 linhas do `dados.db` quando ele existe
(só leitura).

Comandos úteis:

```bat
python -m pytest -v                                :: nome de cada teste
python -m pytest tests/test_reservas.py            :: só um arquivo
python -m pytest tests/test_reservas.py::nome -v   :: só um teste
python -m pytest -k hash                           :: só testes com "hash" no nome
python -m pytest --lf                              :: só os que falharam da última vez
```

Testes pulados não aparecem como falha — confira se rodaram, não só se passaram:

- `test_rbac_rotas.py` é pulado inteiro se o app não importar (ex.: `.env` sem
  `SECRET_KEY`).
- `test_ficha_lab.py` precisa de `node` no PATH; sem ele, é pulado.

## O que estes testes são — e o que não são

São **testes de caracterização**: travam o comportamento *atual* do sistema, que
está em produção e funciona. Não afirmam qual seria o comportamento *ideal*.

A diferença importa na hora que um quebra. Quebrou significa **"você mudou um
comportamento — foi de propósito?"**, não necessariamente "você errou".

- Foi de propósito? Atualize o teste no mesmo commit e escreva no comentário
  por quê. O teste vira o registro da decisão.
- Não foi? Você acabou de evitar um bug que iria para produção em silêncio.

Os valores esperados foram obtidos **executando** as funções contra o código
atual, nunca escritos de cabeça. Se adicionar casos, faça igual: rode a função,
veja o que ela devolve, e só então escreva a asserção. Teste escrito de memória
codifica o seu palpite, não o sistema.

## Mapa da suíte (03/11/2026; segurança e atualização acrescentadas em 08/12/2026)

| Área | Arquivos |
|:--|:--|
| Chaves, parsers e banco | `test_chaves.py`, `test_parsers.py`, `test_database.py`, `test_hash_recalculo.py`, `test_importacao_vendas.py` |
| Reservas e relatório | `test_reservas.py`, `test_serial_excel_reserva.py`, `test_cache_sem_duplicar.py`, `test_badges.py` |
| Títulos e inadimplência | `test_inadimplencia_*.py` (4), `test_baixa_automatica.py`, `test_painel_risco.py`, `test_titulos_desempenho.py` |
| Contratos | `test_importar_contratos_rebuild.py` |
| PNCP — cliente, busca e conferência | `test_pncp_*.py` (4), `test_paginacao.py`, `test_matcher_25.py`, `test_molecula_norm.py`, `test_catmat.py`, `test_numeros_do_item.py`, `test_item_mudo_objeto.py`, `test_apresentacao_divergente.py`, `test_status_sem_vencedor.py` (status SEM_VENCEDOR, olho, resumo e backfill), `test_historico_do_orgao.py`, `test_esfera_orgao.py`, `test_busca_por_orgao.py` |
| Vínculo órgão comprador ↔ publicador | `test_orgao_vinculos.py`, `test_vinculo_ponta_a_ponta.py` |
| Prospecção e Oportunidades | `test_prospeccao_*.py` (2), `test_teto_segue_a_origem.py`, `test_oportunidades_*.py` (2) |
| Mercado, PCA e dados abertos | `test_dados_publicos.py`, `test_mercado_cobertura.py`, `test_rateio_compras.py`, `test_classificacao_pca.py`, `test_classificacao_print.py` |
| KPI de processos | `test_kpi_*.py` (5) |
| Segurança e escopo | `test_rbac_rotas.py`, `test_isolamento.py`, `test_escopo_usuarios.py`, `test_escopo_antes_da_copia.py`, `test_sessao_e_rede.py` (sessão, Sair, health, token de teste), `test_rg_cpf_so_admin.py`, `test_padroes_neutros.py` |
| Infraestrutura e robustez | `test_agendador.py`, `test_versao_dados.py`, `test_pasta_do_sistema.py`, `test_backup_codigo.py`, `test_log_nao_cego.py`, `test_modo_rapido_telas.py`, `test_robustez_pacote3.py`, `test_varredura_30_10.py`, `test_kwargs_das_chamadas.py`, `test_atualizar_codigo.py`, `test_config_fora_do_git.py`, `test_dependencias_lock.py`, `test_python_do_sistema.py` (.venv, .bat e lock) |
| Fidelidade dos valores (15/12/2026) | `test_auditoria_valores.py` (auditor, rotina diária e alerta no health), `test_identidade_compra.py` (mesma compra em duas fontes, na ficha), `test_identidade_sql.py` (filtro SQL, paridade com a ficha), `test_leitores_sem_repetidas.py` (Mercado, Vencedores e Preços e PNCP contam uma vez), `test_rotulos_ficha.py` (pago acima do empenhado e selo de confiança), `test_contratado_total_item.py` |
| Telas (código do front) | `test_frontend_*.py` (5, inclui `test_frontend_status_sem_vencedor.py`), `test_chips_reservas_autocorrecao.py`, `test_ordenacao_e_filtros.py`, `test_ficha_lab.py` |

A maioria dos arquivos abre com uma docstring que conta o bug ou o pedido que o
originou, com data — é o melhor lugar para entender o que cada um protege.

## Estes testes pegam bugs de verdade?

Sim — verificado na criação da suíte, reintroduzindo cada bug real numa cópia
do projeto e confirmando que a suíte fica vermelha:

| Bug reintroduzido | Resultado |
|:--|:--|
| Tokenizer FTS `unicode61` (semântica de palavra, não substring) | 6 testes falham |
| Índice `idx_vendas_hash` deixa de ser UNIQUE | 1 teste falha |
| `QTD` e `STATUS` entram na identidade da reserva | 3 testes falham |
| `EMPENHO` sai da identidade da reserva | 1 teste falha |
| Parser de observação com semântica trocada | 1 teste falha |

Um teste que passa não prova nada — prova é ele **falhar** quando devia.
Ao escrever teste novo, quebre o código de propósito uma vez e confirme que ele
acusa. Se não acusar, o teste não protege nada.

## O que ainda NÃO tem teste

Registrado para ninguém confundir "suíte verde" com "sistema testado":

- **Rotas da API, de ponta a ponta** — cobertura parcial. `test_rbac_rotas.py`
  inspeciona a autenticação e o papel exigidos por cada rota, sem fazer
  requisição; `test_isolamento.py` e `test_escopo_usuarios.py` testam os
  filtros de escopo e chamam rotas de edição direto, como função. Só
  `test_importar_contratos_rebuild.py` e `test_modo_rapido_telas.py` fazem
  requisição com `TestClient`. A maioria das rotas não tem teste de requisição.
- **Telas React** — não há runner de JavaScript. Parte do comportamento é
  travada por testes Python que leem o código do front ou rodam a função real
  via Node (ver o mapa acima); clique, renderização e estado das telas não são
  testados.
- **Importação de planilha ponta a ponta** — parcial. KPI de processos e
  inadimplência montam o `.xlsx` no próprio teste e importam em banco
  temporário; vendas e reservas são testadas a partir de DataFrame montado no
  teste, não de arquivo.
- **Integrações externas** — nenhum teste usa a rede. O cliente do PNCP e o
  CATMAT rodam contra payloads reais gravados em `tests/fixtures/`; os portais
  estaduais, contra sessão HTTP falsa; o Outlook, só na busca do e-mail do KPI,
  com `win32com` falso. Sem teste: o Outlook de reservas e títulos
  (`services/outlook_service.py`) e o MobileLink (`script_mobilelink.py`).

## Onde colocar teste novo

- Função pura em `services/utils.py` → o arquivo correspondente aqui.
- Comportamento de banco → sempre com a fixture `db_vazio` (banco temporário,
  com o schema criado).
- Rota da API → `TestClient(app)` **sem** `with`, com `app.dependency_overrides`
  para `get_backend` e para o papel exigido (modelo:
  `test_importar_contratos_rebuild.py`). Com `with TestClient(app)` o lifespan
  roda: abre o `dados.db` real e dispara as rotinas diárias.
- Integração externa → nunca rede: payload real gravado em `tests/fixtures/` ou
  sessão HTTP falsa.
- Tela → teste Python que lê o `.jsx`/`.js`, ou a função real via Node (modelo:
  `test_ficha_lab.py` + `scripts/ficha_lab_cli.mjs`).

Nunca aponte teste para `dados.db`: além do risco de escrita, o resultado
passaria a depender do estado da produção e falharia de forma aleatória.
