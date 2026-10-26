# Processos KPI — importação diária (fase 1) e ligação interna (fase 2)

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
   sozinha se reaparecer.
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

## Próximas fases
3. Telas: funil por modalidade/cliente/indústria, DL ganha sem venda, saldo a vencer, aviso de
   inadimplência.
4. PNCP: não captados, andamento da DL publicada só após homologação.
