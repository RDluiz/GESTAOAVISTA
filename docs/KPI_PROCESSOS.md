# Processos KPI — importação (fase 1), ligação (fase 2) e painel (fases 3 e 4)

Estudo e plano completos: doc "KPI de Processos × PNCP" (23/10/2026).

## O que entra
Todo dia chega o e-mail **"KPI DE PROCESSOS DIÁRIO"** (Lucca Assis, licitações) com o anexo
**`KPI PROCESSOS dd.mm.aaaa.xlsx`** (~24 MB). A planilha é ACUMULADA (desde set/2024): cada
arquivo é o retrato completo, então a carga atualiza pela chave e nunca soma.

| Aba | Tabela | Chave |
|---|---|---|
| `1 - BASE CL` | `kpi_checklist` | Código + Seq. + ID Item (sem zeros à esquerda) |
| `2 - BASE PROPOSTAS` | `kpi_proposta` | Cod. Proposta + Sequenc. Edital + Id Item |
| — | `kpi_cargas` | uma linha por tentativa, com o resumo em JSON |

## Como chega no banco
- **Rotina `kpi_processos`** (`web/backend/app/rotinas.py`): procura o e-mail do dia na Caixa de
  Entrada (e subpastas de 1º nível). E-mail ainda não chegou = rotina pulada, tenta de novo na
  próxima rodada (10 min). Já importou a planilha de hoje = pulada. **No modo padrão** (sem
  `AGENDADOR_EXTERNO`) a API roda as rotinas só no boot; para o KPI há uma vigia
  (`REPETIR_NO_BOOT` em `rotinas.py`) que repete a cada 10 min enquanto a API estiver de pé.
  **Só aceita a planilha de HOJE** (data no nome do anexo): e-mail de hoje com anexo de outro
  dia também conta como "ainda não chegou" — pulada, sem registrar falha e sem a espera de 1 h.
- **Botão "Buscar no Outlook"** na tela Processos KPI (admin): pega o e-mail mais recente.
- **Botão "Enviar planilha"** (admin): upload manual do .xlsx.
- Desliga com `MODULO_KPI=0` no `.env`.

## Regras (cada uma tem teste em `tests/test_kpi_processos.py`)
1. Falta coluna esperada → carga inteira recusada, nada gravado. Coluna nova → ignorada com aviso.
2. Números convertidos coluna a coluna (a planilha mistura `516.548,43` e `1573351.64`).
3. Linha que some do arquivo fica `ativo=0` com `ausente_desde_carga`; nunca é apagada; volta
   sozinha se reaparecer. Toda entrada, saída, volta e mudança de campo monitorado vai para o
   histórico `kpi_mudancas` (seção "Histórico de mudanças").
4. Arquivo com menos da metade dos registros da última carga boa não marca ausência.
5. Planilha mais antiga que a última importada é recusada (marcaria as linhas novas como
   ausentes). Só entra com `forcar=True`.
6. O mesmo arquivo da última carga boa não é reprocessado (sha256). Um arquivo igual a um mais
   antigo, depois de outro diferente, é reprocessado — é ele que reativa linhas.
7. Conferência automática com a dinâmica `1 - AGENDA CL` (itens e editais por status).
8. Busca no Outlook NÃO usa `Restrict` com data: o formato depende do idioma do Windows e, em
   26/10/2026, a falha silenciosa fez a rotina pegar um e-mail de 17/11/2025.
9. Rotina automática só importa anexo cuja data do nome é hoje (`data_exigida`). O botão manual
   não tem essa trava — quem clica decide (a regra 5 continua valendo).

## Ocorrência de 26/10/2026 (corrigida)
**O que houve:** às 08:38 a rotina pegou o e-mail de 17/11/2025 (layout antigo, sem 7 colunas),
a carga foi recusada (correto) e a rotina entrou na espera de 1 h — atrasando a planilha do dia.
**Correções:** (a) busca no Outlook trocada por `Sort` + corte por data (regra 8);
(b) recusa de planilha mais antiga (regra 5); (c) rotina só aceita a planilha de hoje e trata
anexo de outro dia como "não chegou" (regra 9); (d) no modo padrão a API só tentava no boot
(08:24, antes do e-mail) — criada a vigia de 10 em 10 min. Testes:
`test_outlook_pega_o_mais_recente_mesmo_com_caixa_desordenada`,
`test_outlook_respeita_o_corte_de_data`, `test_planilha_mais_antiga_que_a_ultima_e_recusada`,
`test_rotina_ignora_anexo_que_nao_e_de_hoje`, `test_botao_manual_aceita_anexo_de_outro_dia`,
`test_vigia_repete_a_rotina_no_modo_padrao`, `test_vigia_sobrevive_a_excecao`.

**Achado colateral:** `tests/test_item_mudo_objeto.py` "quebrou" no mesmo dia sem mudança de
código — usava vigência fixa 08/10/2026; vencido o contrato, a referência de sucessão vira o fim
da vigência e o achado de 21/08 passa a ser anterior (amarelo, como a regra manda). Datas do
teste agora são relativas a hoje. O código de produção estava certo.

## Validação com a planilha real de 22/10/2026
25.258 linhas de checklist → 25.254 registros (4 duplicadas no arquivo); 15.268 de proposta →
15.258. Conferência com a dinâmica: 7 de 7 status batem em itens, editais e valor
(Proposta: 19.837 itens, 7.806 editais, R$ 48,55 bi). Leitura + gravação: 16 s.
Reimportação forçada: 0 novos, 0 alterados.

## Fase 2 — ligação interna (`services/kpi_ligacao.py`, 26/10/2026)
Cada item ATIVO do checklist ganha uma linha em `kpi_vinculos` (tabela DERIVADA, refeita
inteira a cada recálculo — a regra "silêncio não apaga" vale para as tabelas de origem):

| De | Para | Chave |
|---|---|---|
| checklist | proposta (resultado da sessão) | `codigo` = `Checklist Origem` + sequência sem zeros (1ª linha da proposta) |
| checklist | contratos | CNPJ só dígitos + processo só dígitos **sem zeros à esquerda** + item sem zeros |
| contrato | vendas | contrato só dígitos + UF + produto (maiúsculo, sem acento, espaço único) |

- **Vendeu** = soma de `contratos.faturado` > 0 no trio. Valor vendido e 1ª NF vêm de `vendas`.
- `processo_tem_contrato` marca o item cujo processo tem contrato, mas não aquele item.
- **Quando recalcula:** ao fim de cada carga boa do KPI (falha aqui não desfaz a carga); na
  rotina diária, se a planilha do dia já entrou mas a ligação é de outro dia; no 1º acesso do dia
  às rotas; e sob demanda em `POST /api/kpi/religar` (admin). Leva ~2 s.
- **Rotas:** `GET /api/kpi/ligacao` (aceitação), `GET /api/kpi/funil?grupo=Dispensa&por=regional&de=&ate=`
  (respeita o setor do usuário: consultor só vê as UFs dele; setor não cadastrado vê nada).
- **Tela:** Processos KPI mostra o funil da dispensa por regional e o % de ligação com a meta.
- Testes: `tests/test_kpi_ligacao.py` (trio com zeros/pontuação diferentes, mesmo processo em
  outro órgão não liga, contrato sem faturamento não é venda, banco sem contratos não quebra a
  carga, percentuais do funil, filtro de setor, corte da aceitação, recálculo 1×/dia, rotas).

**Armadilha encontrada no 1º cálculo:** `kpi_checklist.processo_dig` tira os zeros à esquerda
e o lado dos contratos não tirava — a ligação caiu para 64,2%. Normalizados os dois lados: 92,2%.

### Aceitação (planilha de 22/10/2026 × banco de 26/10/2026)
- **92,2%** dos 7.710 itens ganhos com abertura até 30/06/2026 ligados a contrato (7.107). Meta: 92%. ✔
- Dispensa, abertura jan/25–jul/26: 3.569 itens, 2.391 cotados, 1.714 ganhos, 857 venderam →
  **24,0% / 34,0% / 46,2%** — idêntico ao estudo de 23/10, regional por regional. ✔
- Faturado R$ 255,8 mi (estudo: 255,5 — vendas novas desde sexta); 1ª NF: mediana 63 dias. ✔
- Outras modalidades (% ganho→venda / % checklist→venda): Pregão 62,1 / 17,7; Bloqueio judicial
  36,2 / 34,4; Adesão de ata 66,2 / 46,7 — iguais ao estudo.

## Fases 3 e 4 — abas do painel (26/10/2026)
A tela **Processos KPI** virou o painel simulado de 23/10, com dados reais. Abas:

| Aba | O que mostra | Serviço / rota |
|---|---|---|
| Visão geral | 4 cards (dispensa→venda, DL ganha sem venda, não captados, saldo 90 dias), aviso de títulos vencidos, funil da dispensa, ganho→venda por modalidade, abertos hoje e não captados | `GET /api/kpi/painel` |
| Dispensas | funil por UF + lista "DL ganha, com contrato, sem nenhuma nota" com **Registrar motivo** | `GET /api/kpi/dispensas`, `POST/DELETE /api/kpi/motivo` (`services/kpi_painel.py`) |
| Não captados | contratações do PNCP × checklist, em 4 classes, com decisão **Já captado / Não é nosso** | `GET /api/kpi/nao_captados`, `POST /api/kpi/nao_captados/decisao` (`services/kpi_nao_captados.py`) |
| Saldo a vencer | itens de contrato vigentes (assinados desde 2025) com saldo e vigência em 30/60/90/180 dias | `GET /api/kpi/saldo_a_vencer` |
| Importação | o que era a tela da fase 1 (cargas, conferência com a dinâmica) | fase 1 |

Todas as abas exportam CSV (`;`, com `linhaCSV` do sistema). Seletor de **regional** no topo
(lembrado no navegador).

### Regras
- **Período do funil:** abertura de 01/01/2025 até hoje − 90 dias (folga para o item virar nota;
  o estudo usou jul/26 pelo mesmo motivo). Ganho→venda por modalidade é sempre de todas as regionais.
- **Setor:** toda rota passa pelas UFs do usuário (`get_user_ufs`; setor não cadastrado vê nada).
  A regional vale direto para o que vem do checklist; para contratos e PNCP, vira as UFs em que
  ela tem a maioria dos itens (NE - LUIZ = CE, MA, PB, PI, RN).
- **DL ganha sem venda:** dispensa ganha, com contrato pelo trio, faturado zero. Motivos fixos
  (`MOTIVOS` em `kpi_painel.py`); "Outro" exige texto. Fica em `kpi_motivos` (decisão do usuário,
  nunca apagada por recálculo).
- **Saldo a vencer:** saldo em R$ = saldo × valor unitário; menos dias primeiro.
- **Títulos vencidos:** checklist aberto nos últimos ~3 meses de cliente com título vencido há
  mais de 30 dias (ativo, não baixado). Liga pelo **código do cliente no ERP**
  (`kpi_checklist.id_erp` = `inadimplencia.cod`, 257 de 411 devedores); o nome só entra quando
  não há código.
- **Não captados:** universo = radar do PNCP do sistema (Prospecção tipo Edital, Oportunidades,
  Cruzamentos tipo Edital), publicadas desde 2025, com molécula que já cotamos alguma vez;
  credenciamento/pré-qualificação/manifestação de interesse ficam fora. Casa com checklist na
  mesma UF quando o órgão bate (CNPJ, raiz, vínculo aprovado, UASG nas observações, ou 2+ palavras
  do nome), a abertura está a até 7 dias do fim da proposta e há molécula em comum. Classes:
  captado / data remarcada (até 60 dias) / edital captado sem o item / não captado. Resultado em
  `kpi_nao_captados` (derivada); decisões em `kpi_nc_decisoes` (nunca apagadas).
  A conferência ao vivo pelo nº do processo no PNCP (feita no estudo) NÃO está no sistema: a
  coluna "Conferência" diz se o órgão já foi cotado por nós, não que o PNCP confirmou.
- **Recálculo:** ligação e não captados são refeitos após cada carga e 1×/dia (rotina e 1º
  acesso do dia). Não captados leva ~3 s (era 98 s na primeira versão; a lentidão vinha de
  `iloc` linha a linha — hoje são listas e conjuntos por UF).

### Aceitação (planilha de 22/10/2026 × banco de 26/10/2026, NE - LUIZ)
| Medida | Sistema | Estudo / painel simulado |
|---|---|---|
| Dispensa checklist→venda / ganho→venda | 23,8% / 46,0% (404 itens) | 23,8% / 46,0% (404) ✔ |
| Dispensa por UF (PB) | 317 itens, 26,2% | 317, 26,2% ✔ |
| DL ganha sem venda | 108 itens, R$ 92,2 mi | 108, R$ 91,9 mi ✔ |
| Não captados (CE, PB, RN, PI, MA) | 284 | 284 ✔ |
| Títulos vencidos | 13 checklists; SESAP-RN 5, R$ 5,67 mi, 512 dias | idem ✔ |
| Saldo a vencer em 90 dias | R$ 5,37 mi (com a data de 23/10) | R$ 5,4 mi ✔ |

Com a data de hoje o saldo em 90 dias vai a **R$ 26,0 mi**: o AmBisome da SESA-CE (contrato
91182/2024, R$ 20,9 mi de saldo) entrou na janela — vence em 88 dias. "Abertos hoje" mudou de 18
para 50 porque o radar do PNCP foi varrido de novo desde o estudo.

Testes: `tests/test_kpi_painel.py` (lista e ordem da DL sem venda, motivo, janela do saldo,
títulos por código e por nome, classes do casamento, órgão por nome/UASG/vínculo, decisão e
desfazer, banco sem PNCP, rotas). Tela conferida renderizada (1440 px e 390 px) com as respostas
reais das rotas.

## Filtros (26/10/2026)
Pedido do Luiz: "consultores, UFs, clientes — preciso para ter controle". Barra única acima das
abas, vale para todas (e para a exportação):

| Filtro | Como aplica |
|---|---|
| Consultor | `app.filtros.aplicar_filtro_consultor` — a MESMA regra das outras telas: UFs do consultor, sem os clientes exclusivos de outro consultor, mais os clientes exclusivos dele em qualquer UF. Começa no consultor do menu lateral; quem tem setor fixo não troca. |
| Regional da planilha | direto no checklist; em contratos e PNCP vira as UFs da regional |
| UF | várias de uma vez |
| Cliente / órgão | parte do nome, sem acento nem caixa ("paraiba", "ebserh"); sugestões dos clientes do checklist |
| Abertura do checklist | período do funil e da DL sem venda (padrão: 2025 até hoje − 90 dias) |

Na aba Dispensas a tabela agrupa por UF, regional, cliente (300 maiores) ou modalidade.
O setor do usuário é aplicado sempre e antes: filtro de tela só estreita. Implementação:
`routers/kpi.py::_filtro` monta `filtrar(df, col_uf, col_cliente, col_reg)` e os serviços o
recebem; `GET /api/kpi/opcoes` dá os valores dos seletores.

Conferência: consultor LUIZ = regional NE - LUIZ (404 itens, 23,8%); ROBERTA (só clientes
exclusivos, sem UF) = DLOG do estudo (389 itens, 25,4%) — os 577 itens do checklist e 762
contratos casam pelo nome exato do cliente. (O limite do PNCP — órgão publica com outro nome —
foi resolvido pelo cliente via CNPJ, seção abaixo.)
Testes: `test_filtro_consultor_usa_a_regra_do_sistema`, `test_filtro_regional_uf_cliente_e_setor`,
`test_filtro_regional_sem_coluna_vira_ufs`, `test_rota_opcoes_registrada`.

## Cliente pelo CNPJ (26/10/2026)
Pedido do Luiz depois do caso ROBERTA: "precisamos ter filtro por cliente". O nome do mesmo
cliente muda entre fontes — ERP "DEPART DE LOGIS ESPLANADA DO MINIST", PNCP "MINISTERIO DA
SAUDE" — então o filtro de cliente é pelo **CNPJ** (`clientes=` na API, vários de uma vez):

- checklist e contratos: CNPJ do cliente;
- PNCP: CNPJ do órgão publicador **ou** vínculo aprovado em `orgao_vinculos` (tipo `cnpj`, ou
  tipo `uasg` com o CNPJ âncora). O DLOG (00.394.544/0008-51) chega ao PNCP pela UASG 250005 do
  Ministério (00.394.544/0001-85). Vínculo rejeitado ou sugerido não conta;
- sem coluna de CNPJ na fonte → vazio (fail-closed), nunca "tudo".

O **consultor** de clientes exclusivos também passou a usar o CNPJ: os nomes do cadastro viram
CNPJs (pelos nomes do checklist e dos contratos) e daí seguem a mesma regra no PNCP — o cliente
exclusivo entra para o dono e sai dos outros, mesmo com outro nome.

Tela: o campo **Cliente** busca por nome ou CNPJ; escolher vira etiqueta (CNPJ); Enter sem
escolher = "nome contém" (o filtro de texto continua). `GET /api/kpi/opcoes` lista os 970
clientes do checklist por CNPJ (nome mais usado, UFs, itens).

Conferência (dados de 26/10): DLOG tem 65 contratações no PNCP pelo CNPJ/vínculo — 34
captadas, 1 com data remarcada, **30 editais captados sem o item**, 0 não captadas. O zero é
real; o sinal útil para a ROBERTA é o "sem o item", que agora aparece no card da Visão geral.
Testes: `test_cliente_por_cnpj_chega_ao_pncp_pelo_vinculo`,
`test_consultor_de_clientes_exclusivos_chega_ao_pncp`, `test_opcoes_lista_clientes_por_cnpj`.

## Nome comercial → molécula (26/10/2026)
Pergunta do Luiz: o checklist traz o nome comercial, que muda no contrato e não aparece no PNCP —
qual o impacto? Medido antes de mexer:

| Ponto | Impacto medido | Decisão |
|---|---|---|
| Checklist → contrato | nenhum: liga pelo código do item (92,2%) | — |
| Contrato → venda com nome diferente (marca+dose) | 3 itens saem da DL sem venda (R$ 0,1 mi de 349,8 mi); funil 24,0% → 24,1% | **não fazer** |
| Apresentação (dose/forma) no PNCP | 6 dos 284 não captados do NE; 63% do PNCP sem descrição de item | **não fazer** |
| Itens do checklist sem molécula | 385 itens / 166 produtos fora do cruzamento com o PNCP | **feito** |

`services/kpi_produtos.py` completa a molécula de quem não resolve pelo código do item:
1. **manual** (tela Não captados → "Produtos do checklist sem molécula") — vence sempre, nunca
   apagado pelo recálculo; registra quem e quando; desfazer volta ao automático;
2. **catálogo**: a marca (1ª palavra do nome) em `produtos_prioritarios` com uma molécula só —
   conferidas uma a uma: 94 de 94 certas;
3. **genérico no nome**: o nome já traz uma molécula conhecida (CL VANCOMICINA, ABIRATERONA…),
   só com um candidato.

Tabela `kpi_produto_molecula` (chave = código do item sem zeros, ou "N:<nome>" sem código).
O cruzamento com o PNCP (`kpi_nao_captados._ler`) usa o de-para com a prioridade
proposta > contratos > de-para. Salvar na tela refaz os não captados na hora (~3 s).

Resultado com os dados de 26/10: 167 produtos (395 itens) resolvidos sozinhos (136 catálogo, 31
genérico); **115 produtos (171 itens) pendentes** para preencher (LEVOID, NOXX, BENICAR, BOTOX,
CIMZIA…). Universo do PNCP +83 contratações (4.959 → 5.042); no NE: não captados 284 → 285,
editais captados sem o item 295 → 303. O ganho foi menor que a estimativa (até 53 no NE): a
maioria desses editais já tinha checklist do mesmo órgão e data.
Testes: `test_de_para_catalogo_generico_e_pendente`, `test_de_para_manual_vence_e_sobrevive_ao_recalculo`,
`test_nao_captados_usa_o_de_para`, `test_rotas_de_para_registradas`.

## Andamento das DL no PNCP (26/10/2026)
Objetivo original do Luiz: "das DL um status de como está o andamento" — a dispensa muitas
vezes só é publicada depois da homologação. `services/kpi_dl_andamento.py`, aba **Andamento DL**.

Para cada checklist de dispensa (desde 2025) procura a publicação no **radar do PNCP do
sistema** (Prospecção, Cruzamentos, Oportunidades — modalidade Dispensa): mesmo órgão (regra dos
não captados), molécula em comum, publicação de 30 dias antes a **240 dias** depois da abertura.
Contrato/empenho sobem para a contratação pela `contratacao_origem`. Etapa = a mais avançada:
contrato › resultado (fornecedor declarado) › aviso › revogada › sem publicação. Vencedor =
`status` do radar (NOSSO/CONCORRENTE) **só nas linhas da molécula que cotamos** (numa DL de
vários itens podemos ganhar um e perder outro).

Regras que vieram da medição:
- **Atribuição única:** cada publicação vai para um checklist só, o mais próximo em data (nº do
  edital conferindo vem antes). Sem isso, duas DLs de Andradina de ago/25 casavam com a mesma
  publicação de abr/26.
- **Janela 240 dias** (era 365): mediana do atraso 4 dias, 90% até 130.
- **Título não confirma:** 88% das publicações do radar vêm sem título, e a numeração difere
  ("1889/2025" × "202501889/2025"). Quem confirma é o **nº do processo** — botão **Conferir no
  PNCP** (`PNCPClient.detalhar_compra`): compara processo (só dígitos, sem zeros) e nº da compra;
  grava em `kpi_dl_conferencias` (não derivada). "Não confere" veta aquele par para sempre;
  "confere" fixa o casamento.
- "Sem publicação no radar" ≠ "não publicada" (silêncio da fonte): até 60 dias é o esperado.

Resultado (planilha de 22/10, banco de 26/10): 2.877 DLs; **454 (15,8%) com publicação no
radar** — 48 contrato/empenho, 199 resultado, 200 só aviso, 7 revogadas; vencedor na molécula
cotada: nós 131 × concorrente 107; **71 "ganhamos × PNCP diz outro"** para conferir. NE-Luiz:
318 DLs, 44 publicadas (13,8%), 12 × 13, 5 divergências.
**Limite principal:** a cobertura do radar (16%). As DLs vêm de 350 órgãos (26 no NE); uma
varredura dedicada de dispensas por órgão, na API de consulta do PNCP, é o próximo passo para
subir a cobertura.
Testes: `test_etapas_e_vencedor_por_molecula`, `test_uma_publicacao_vai_para_um_checklist_so_o_mais_proximo`,
`test_conferencia_nao_confere_veta_o_par_e_confere_marca`, `test_conferir_pelo_processo_no_pncp`,
`test_listar_resumo_e_divergencia`, `test_rotas_andamento_registradas`.

## Histórico de mudanças (26/10/2026)
Pergunta do Luiz: "um dia pode estar como solicitado, e no outro aparecer como negado, como isso
é feito?". Antes, a carga ATUALIZAVA a linha (a chave — Código+Seq+ID Item / Cod. Proposta+
Sequência+Id Item — não muda quando o conteúdo muda) e só marcava `alterado_na_carga`: o valor
anterior se perdia.

Agora `_gravar_aba` grava em `kpi_mudancas`, **na mesma transação da carga**:
- `novo` (entrou), `saiu` (sumiu da planilha — só quando a trava dos 50% permite marcar
  ausência), `voltou`, e `alterado` com `campo`, `de`, `para` para os campos de
  `CAMPOS_HISTORICO` (status do checklist e da proposta, resultado do item, datas de abertura,
  limite, sessão, adjudicação, homologação, liberação, valores, quantidade, concorrente,
  retorno do laboratório, responsável). Observações e afins não entram (mudariam todo dia).
- A primeira carga de uma tabela vazia não grava "novo" (seriam 25 mil linhas sem informação).
- Nunca é apagado.

Tela: aba **O que mudou** — planilha × anterior, cards (entraram, mudaram, saíram), transições de
status clicáveis ("Solicitado → Negado: 8"), lista com exportação e **linha do tempo** de cada
item. Filtros da barra valem. Rotas `/api/kpi/mudancas`, `/mudancas/cargas`, `/mudancas/item`
(`services/kpi_mudancas.py`).

Prova com os dados reais (base de 22/10 + planilha de 26/10): 705 mudanças — checklist 85
entraram, 6 saíram, 145 campos mudaram; proposta 66 entraram, 403 campos mudaram. Exemplos:
Pendente de Resultado → Homologado 40, Em Sessão → Adjudicado 38, Liberado → Proposta 30,
Solicitado → Liberado 21, Solicitado → Negado 8, Perdido → Ganho 5, Homologado → Em Sessão 13.
**Em produção o histórico começa na carga de 27/10/2026** (a de 26/10 foi a primeira do sistema).
Testes: `tests/test_kpi_mudancas.py` (três dias de planilha, transições e filtro, arquivo cortado
não grava "saiu", rotas).

## Análise de out/2026 — 17 planilhas (01/10 a 26/10) e correções
Pedido do Luiz (26/10/2026): importar desde 01/10 e analisar a fundo para mitigar erros. As
planilhas vieram do Outlook pelo pedido por arquivo (`services/kpi_historico.py`) — 17, todos os
dias úteis (12/10 feriado) — e foram importadas em ordem numa cópia do banco antes da produção.

**Carga:** 17 de 17 ok; nenhuma coluna faltando ou sobrando; nenhuma falha de conversão de
número/data; ~15 s cada. A planilha é acumulada: 24.779 → 25.337 linhas de checklist.

**Erros de tratamento NOSSOS, corrigidos:**
| Achado | Antes | Agora |
|---|---|---|
| "Duplicadas" do checklist eram **cota ampla × reservada ME/EPP** (ex.: JUNEVE 45.000 + 5.000) | uma cota apagava a outra | a reservada vira linha própria, chave + `|ME` (3 casos; 1 duplicada real) |
| "Duplicadas" da proposta eram **uma linha por concorrente** (1º, 2º, 3º colocado) | ficava a última — podia ser o 4º | fica o 1º colocado; lista completa em `concorrentes` (JSON) |
| **Troca do código do item** no mesmo checklist + sequência (ELTROMBOPAGUE 309818 → 309881) | "saiu" + "novo", linha do tempo quebrada | evento `trocou_item`; linha do tempo segue a chave antiga; motivo acompanha (16 casos) |
| **Oscilação da planilha**: propostas 14117, 14164, 16588 somem e voltam | cada sumiço virava "saiu"/"voltou" | sumiço de UMA carga não entra no histórico (o "saiu" é apagado); os mais longos sim |
| "Status da proposta" é do cabeçalho e se repete em cada item | contava itens (proposta de 12 itens = 12) | a tela mostra propostas e itens |

Não dá para tirar o código do item da chave: a mesma sequência tem mais de um produto em 128
casos (REMSIMA × REMICADE, biossimilares).

**Da PLANILHA — relatório "Qualidade dos dados" na aba Importação (recalculado a cada carga):**
- 4.749 de 19.917 itens "Proposta" (24%) sem linha na base de propostas — quase todo pregão,
  em checklists que têm proposta para outras sequências; ~25% todo mês (estrutural). Ficam sem
  resultado e contam como "cotados" no funil. **Regra a confirmar com a equipe.**
- 218 itens com proposta, mas checklist como Liberado/Não Participamos/Suspenso (descompasso).
- 9 propostas com checklist de origem inexistente.
- **Valores:** a conta da planilha fecha em 100% — valor total = (qtde ÷ qtde/caixa) × valor da
  caixa. Mas 274 linhas têm quantidade > 100× a mediana do mesmo produto (R$ 36,8 bi de R$ 70,6 bi
  — 52% do total; ex.: 899 mil EYLIA para Sergipe, 1 mi HERZUMA para o DLOG). **Não somar "valor
  cotado" sem tirá-las** — o "R$ 2,0 bi de DL cotada" citado em 26/10 estava inflado por elas.
- Fluxo real (não erro): Perdido → Ganho 25, Ganho → Fracassado 13, Liberado → Solicitado 67,
  Homologado → Em Sessão 14; 21 status A → B → A; abertura remarcada 93 vezes (mediana +7 dias).
- Datas: nenhuma fora de 2015–2028; datas de sessão posteriores à adjudicação são retomadas.

**Histórico de out/2026 (com as correções):** checklist 599 entraram, 41 saíram, 16 trocas de
item, 1.906 mudanças de campo; proposta 488 entraram, 27 saíram, 13 voltaram, 3.593 mudanças.
Testes: `tests/test_kpi_mudancas.py` (cota ME/EPP, concorrentes, troca de item, oscilação de um
dia, sumiço longo, relatório de qualidade), `tests/test_kpi_historico.py`.

## Filtro produto / molécula (26/10/2026)
Pedido do Luiz: buscar por nome de molécula e/ou marca. Campo **Produto / molécula** na barra
(parâmetro `produto=`), com sugestões das moléculas e marcas do checklist (`/api/kpi/opcoes`).

- Casa pelo **nome comercial** (checklist, proposta, contrato) **ou pela molécula** (base sem sal).
- A marca digitada vira a(s) molécula(s) dos itens que a têm — "keytruda" → PEMBROLIZUMABE — e é
  assim que chega ao **PNCP** (não captados, andamento das DL), que só tem molécula.
- `kpi_vinculos.moleculas`: molécula de cada item (proposta > contratos > de-para), 99% dos
  itens. Saldo a vencer usa o `principio_ativo` do contrato.
- O aviso de títulos vencidos (por cliente) não usa o filtro.

Ex. real (NE-Luiz, "keytruda"): 7 itens de DL, 42,9% viraram venda; 2 DL ganhas sem venda
(R$ 17,8 mi); 4 não captados de pembrolizumabe (SES-MA, SESAP-RN…); 1 saldo a vencer (R$ 1,64 mi).
Testes: `test_filtro_produto_*` em `tests/test_kpi_painel.py`.

## Dias sem planilha — recuperação automática (09/11/2026)

**Ocorrência.** O item 36182 (SES-PB, CABOMETYX 60MG, dispensa 2026/40294,
lançado em 04/11/2026 14:18, abertura 06/11) aparecia em "O que mudou" como
"Entrou 09/11/2026", comparado com 03/11. Causa: o backend não rodou em 31/10,
04/11, 05/11 e 06/11 (não há log desses dias), então essas planilhas nunca
foram importadas. A de 09/11 foi comparada direto com a de 03/11 — tudo o que
aconteceu entre elas apareceu junto, e as etapas intermediárias se perderam.
"Entrou" significa "primeira planilha importada em que o item aparece", não
data de lançamento.

**Correções.**
1. `kpi_processos.recuperar_lacunas` — chamada por `importar_do_outlook`
   (rotina e botão) ANTES de importar a planilha nova: se há dias úteis sem
   carga entre a última carga ok e a data do anexo, baixa esses anexos do
   Outlook para `Temp/KPI/historico` e importa em ordem (origem
   `outlook-lacuna`, sem recalcular derivadas; a carga do dia recalcula).
   Tem de ser antes porque, depois que a planilha mais nova entra, as mais
   velhas são recusadas. Dia sem e-mail (feriado) é só registrado no log.
   O retorno traz `lacunas_recuperadas`.
2. "O que mudou": aviso amarelo listando os dias úteis sem planilha entre as
   duas comparadas (`kpi_mudancas.dias_sem_planilha`; feriado também aparece,
   não há calendário) e, em cada item que entrou/saiu, a data de lançamento e
   de abertura (proposta: sessão). CSV ganhou as duas colunas.
3. Produção: pedido de baixa 31/10→06/11 + reconstrução desde 01/10 (fluxo
   "pedido por arquivo" em `Temp/KPI/historico`).

**Limite.** A recuperação depende do PC/backend e do Outlook abertos no dia
seguinte; se o e-mail daquele dia foi apagado, o dia continua sem planilha e o
aviso na tela continua aparecendo.

Testes: `test_importar_do_outlook_recupera_os_dias_que_faltaram`,
`test_sem_lacuna_nao_procura_nada`, `test_dias_sem_planilha_entre_as_comparadas`.

## Data do fato e aviso de cadeia (09/11/2026)

Pedido do Luiz: se o sistema ficar dias sem importar, avisar que vai importar
a cadeia inteira; e usar as datas que a própria planilha traz (lançamento,
solicitação, retorno do laboratório...) como data do acontecimento.

**Medição (26 planilhas, 01/10–09/11), data da coluna × janela entre a planilha
anterior e a atual:** Data Lançamento 83% dos itens novos (o resto ~7 dias
antes: lançado com atraso); Data Solicitação 87%; Data Retorno Lab 77% em
"Solicitado → Negado", 37–40% em "→ Liberado/Proposta" (resto, antes); Data
Sessão 80% em "→ Em Sessão" e 90%+ em Ganho/Perdido/Fracassado do item.
Mudanças sem coluna correspondente ("Liberado → Proposta", "Adjudicado →
Pendente de Resultado") não ganham data.

**Regra** (`kpi_processos.data_do_fato` / `_colunas_do_fato`):

| Mudança | Coluna |
|---|---|
| Checklist: entrou | Data Lançamento, senão Data Solicitação |
| Checklist: → Solicitado | Data Solicitação |
| Checklist: Solicitado → qualquer | Data Retorno Lab |
| Checklist: mudou Data Retorno Lab / Solicitação | o próprio valor novo |
| Proposta: entrou | Data Proposta |
| Proposta: → Em Sessão / Aguardando Adjudicação | Data Sessão |
| Proposta: → Adjudicado (Parcial) | Data Adjudicação |
| Proposta: → Homologado | Data Homologação |
| Item: → Ganho / Perdido / Fracassado | Data Sessão |
| Proposta: mudou Data Adjudicação / Homologação / Liberação | o próprio valor novo |

A data só vale se estiver entre (planilha anterior − 30 dias) e a planilha
atual; futura ou velha demais é descartada. Sem data: a tela mostra "entre
DD/MM e DD/MM" (planilha anterior e atual) — nunca se inventa. Gravada em
`kpi_mudancas.data_fato` / `fonte_fato` no momento da carga, com os valores
daquela planilha.

**Tela "O que mudou":** cada mudança mostra "em DD/MM HH:MM (coluna)" ou o
intervalo; novo modo "Ver por: Data do acontecimento (período)" filtra todas
as cargas por `COALESCE(data_fato, data_planilha)`; linha do tempo e CSV
trazem as duas datas.

**Cadeia** (`kpi_processos.cadeia`, em `/api/kpi/status`): `faltando` = dias
úteis entre a última planilha e ontem → aviso amarelo no topo do KPI ("faltam
N dias; na próxima importação pelo Outlook entram todas em sequência; não envie
só a mais nova pelo botão"). `buracos` = dias úteis sem planilha no meio do
histórico → listados na aba Importação. O resultado da importação mostra cada
planilha recuperada ou não achada no Outlook.

Produção: o histórico antigo não tem data do fato. Na primeira rotina com o
código novo, `kpi_historico.precisa_preencher_data_do_fato` cria sozinho um
pedido de reconstrução desde a 1ª planilha (uma vez só; marca
`kpi_data_fato_preenchida` no app_meta). Observação de 09/11: o backend em
produção roda SEM `--reload` (iniciado 10:10) — código novo só vale depois de
reiniciá-lo.

## Nova capa e abas reorganizadas (09/11/2026)

Pedido do Luiz: a página estava difícil para quem conhece a planilha. A capa
passa a ser um painel na linguagem da dinâmica "ACOMPANHAMENTO CHECKLIST".

**Backend** — `services/kpi_dashboard.py`:
- `painel()` → números, status, autorização (s/n/ag), modalidade, equipe,
  indústria (% sim/não/aguardando, LD TIME LAB e ABERTURA X RET LAB),
  analista (= Responsável Captação, LD TIME LANÇ), ano de abertura, funil
  captado → proposta → ganho → vendeu, "solicitados há mais de 7 dias" e as
  opções das segmentações.
- `itens()` → lista da aba Checklist (busca por cliente/produto/molécula/código).
- `proposta()` → aba Proposta: status da proposta (por proposta), resultado do
  item, fabricante com % de ganho, concorrentes nos itens perdidos, lista.
- Regras conferidas contra a dinâmica (NE - LUIZ, PB, 2025–2026): 611 itens,
  320 editais, R$ 753,09 mi; status, autorização (58,8/38,8/2,5%), anos
  (376/235) e LD por indústria idênticos. "Editais" = checklists distintos;
  LD = média.
- Rotas: `/api/kpi/dashboard`, `/api/kpi/checklist_itens`,
  `/api/kpi/proposta_resumo`. Segmentações em listas separadas por `|`
  (`_valores`; atenção: `_lista`, com vírgula, já existia no router para UFs —
  redefinir quebrou o filtro de UF, pego pelo teste).

**Frontend** — `components/KpiPainel.jsx`; abas: Painel · Checklist · Proposta ·
Dispensas (ganhas sem venda | andamento no PNCP) · Não captados · Contratos e
vendas (indicadores de venda + saldo a vencer) · Histórico · Importação (só
admin). Filtros gerais recolhidos num botão; segmentações (ano, equipe,
analista, indústria, modalidade, status, autorização) no topo do Painel e do
Checklist; clicar em qualquer linha do painel abre o Checklist filtrado.

## Contrato do ciclo certo (16/11/2026)

**Ocorrência.** Linha do tempo do checklist 36215 (TASIGNA 200MG, SES-PB,
dispensa aberta em 10/11/2026) mostrava "já vendeu", contrato 12338-11-2025 e
1ª nota em 17/03/2026 — antes do próprio checklist. Causa: a ligação era só
pelo trio CNPJ + processo + item, e o "processo" desse caso é JUDICIAL
(0807338-66.2021.8.15.0000), repetido a cada nova dispensa para o paciente.
O checklist novo herdava o contrato de fev/2026 (ciclo anterior) e as notas
dele. Medido: 758 pares checklist × contrato com o contrato mais de 30 dias
antes da abertura; 596 itens sem resultado "Ganho" com contrato ligado.

**Regra nova** (`kpi_ligacao.calcular`, VERSAO_REGRA "2026-11-16"):
1. Contrato só vale para checklist aberto até 30 dias depois dele.
2. Havendo checklist "Ganho" no trio, aberto até 90 dias antes do contrato,
   só eles concorrem (contrato nasce de item ganho; a cota ME "não
   participada" deixa de herdar o contrato da cota principal).
3. O contrato fica com o último checklist aberto até a data dele; se nenhum,
   com o primeiro aberto depois.
4. Processo vazio dos dois lados: só contrato até 180 dias após a abertura.
5. Equipe PRORROGAÇÕES liga a qualquer contrato do trio.

**Efeito (banco de 16/11):** 36215 passa a ligar no contrato dele
(16835-11-2026), sem venda. Itens com contrato 8.990 → 8.543; "vendeu"
5.042 → 4.711; não-ganhos com contrato 596 → 137; ganhos com contrato
estáveis (71 perderam — o contrato era de outro ciclo —, 83 ganharam). DL
ganho→venda 46,5% → 43,3%; checklist→venda 24,3% → 21,7%; ganhos ligados
até jun/26 92,3% → 91,6%. Os números antigos estavam inflados pelos ciclos
anteriores.

## Busca do Checklist e planilha sem ano (23/11/2026)

**Ocorrência.** O Luiz não achou os checklists 35236 e 36321 (HOSP GERAL DE
FORTALEZA, adesão de ata, INVEGA TRINZA). Os dois estavam no banco, ativos,
e passavam em todos os filtros (consultor LUIZ, regional, UF CE). A busca da
aba Checklist era um trecho exato e só olhava cliente, produto, código e
molécula: edital, processo, CNPJ, ID ERP e indústria não entravam, e
"HOSPITAL GERAL" não acha "HOSP GERAL".

**Busca nova** (`kpi_dashboard._casa_busca`, também na aba Proposta):
palavras em qualquer ordem, sem acento; campos cliente, produto, código,
molécula, edital, processo, indústria, ID ERP; palavra com 5+ dígitos casa
também com CNPJ/processo/ID ERP só em dígitos; palavra de 5+ letras casa com
palavra que começa pelas mesmas 4 letras (abreviações: HOSPITAL → HOSP,
SECRETARIA → SECRDE); código ou edital digitado exatamente vem primeiro.

**Planilha sem ano.** O anexo de 23/11 veio "KPI PROCESSOS 23.11.xlsx" e a
carga 127 ficou sem data (some da cadeia, da data do fato e da trava de
planilha mais antiga; a rotina automática recusaria o arquivo por não ser
"de hoje"). `data_do_arquivo(nome, referencia)` agora aceita dd.mm sem ano
(ano do e-mail; se cair > 7 dias no futuro, ano anterior) e
`garantir_tabelas` conserta cargas antigas sem data.

## Procurar nas duas agendas (23/11/2026)

Pedido do Luiz: achar qualquer processo da planilha, esteja na agenda
checklist ou já na agenda proposta. Caixa "Procurar processo" no topo da
página (sempre à vista) → aba "Busca".

`kpi_dashboard.procurar()` / `GET /api/kpi/procurar?q=`: mesma busca por
palavras (`_casa_busca`) nos dois lados — checklist (cliente, produto, nº,
edital, processo, CNPJ, ID ERP, indústria) e proposta (nº da proposta,
checklist de origem, edital, processo, produto, fabricante, concorrente).
Resultado: um grupo por checklist, com todos os itens do checklist e todas
as propostas que saíram dele (itens e resultado), marcado "Agenda checklist"
(sem proposta) ou "Agenda proposta". Proposta cujo checklist não está na
planilha vira grupo próprio (8 propostas em 23/11). Valem os filtros gerais
de setor (consultor, regional, UF, cliente), não o período; opção "incluir
os que saíram da planilha"; nº exato primeiro, depois abertura mais recente.
Clicar no grupo abre a linha do tempo do checklist.

Ajuste (mesmo dia): cada item traz `casou` (bateu com a busca). Num processo
grande (pregão do HGF 33331, 26 itens no checklist e 20 nas propostas, só os
INVEGA batem com "invega") a tela mostra só os itens que bateram, destacados,
e recolhe o resto em "ver os outros N itens do processo". Quando a busca casa
pelo processo inteiro (nº, edital, cliente), todos os itens casam e nada é
recolhido.

### Molécula do item — acento e valor lixo (25/11/2026)

Medido no `dados.db` de 25/11 (recálculo em memória, sem gravar): 469 itens
ativos do checklist sem molécula. Dois defeitos explicavam 303 deles:

- `kpi_nao_captados._moleculas` passava o texto cru para `base_lista`, que
  espera maiúsculas sem acento: "TIOTRÓPIO, BROM DE" virava vazio (Spiriva, 92
  itens), "ZIRCÔNIO SÓDICO… CIC" também (Lokelma, 77), e "ACETILCISTEÍNA"
  virava "ACETILCISTE" (47 códigos com molécula cortada). Agora normaliza com
  `MN.norm` antes.
- `kpi_produtos._mapa_origem` e o mapa do cruzamento deixavam um princípio
  ativo lixo da proposta ("1", "MAT MED") sobrescrever o do contrato: OZURDEX
  (item 3725) é DEXAMETASONA no contrato e "1" na proposta — 46 itens.
  Agora valor que não vira molécula é ignorado.

| | antes | depois |
|---|---:|---:|
| itens sem molécula | 469 | 165 |
| editais no cruzamento | 8.659 | 8.714 (+55 que nem entravam) |
| captado | 1.937 | 1.966 |
| data remarcada | 701 | 714 |
| edital sem o item | 1.886 | 1.892 |
| não captado | 4.135 | 4.142 |

Edital a edital: nenhum piorou; 17 melhoraram (edital sem o item → captado 8,
→ data remarcada 7; não captado → data remarcada 2). `VERSAO_REGRA` de
`kpi_nao_captados` e `kpi_ligacao` foram para 2026-11-25: o próximo acesso
ao KPI recalcula.

Os 165 que sobram são marcas que o sistema não conhece (NOXX, EYDENZELT,
AVTOZMA…). A aba Moléculas casa esses itens pela marca conhecida DA MOLÉCULA
consultada (catálogo, nossos contratos/empenhos, marcas dos vencedores) —
`molecula_ficha.checklist_dos_editais`, item marcado "pela marca". O de-para
manual (Processos KPI → Não captados) continua sendo o jeito de resolver
de vez.

## Próximas fases
5. Varredura dedicada de dispensas por órgão (350 órgãos com DL no checklist) para subir a
   cobertura do andamento das DL acima dos 16% do radar.
