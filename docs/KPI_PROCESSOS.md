# Processos KPI — fase 1: importação diária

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
  próxima rodada do agendador (10 min). Já importou a planilha de hoje = pulada.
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
anexo de outro dia como "não chegou" (regra 9). Testes:
`test_outlook_pega_o_mais_recente_mesmo_com_caixa_desordenada`,
`test_outlook_respeita_o_corte_de_data`, `test_planilha_mais_antiga_que_a_ultima_e_recusada`,
`test_rotina_ignora_anexo_que_nao_e_de_hoje`, `test_botao_manual_aceita_anexo_de_outro_dia`.

**Achado colateral:** `tests/test_item_mudo_objeto.py` "quebrou" no mesmo dia sem mudança de
código — usava vigência fixa 08/10/2026; vencido o contrato, a referência de sucessão vira o fim
da vigência e o achado de 21/08 passa a ser anterior (amarelo, como a regra manda). Datas do
teste agora são relativas a hoje. O código de produção estava certo.

## Validação com a planilha real de 22/10/2026
25.258 linhas de checklist → 25.254 registros (4 duplicadas no arquivo); 15.268 de proposta →
15.258. Conferência com a dinâmica: 7 de 7 status batem em itens, editais e valor
(Proposta: 19.837 itens, 7.806 editais, R$ 48,55 bi). Leitura + gravação: 16 s.
Reimportação forçada: 0 novos, 0 alterados.

## Próximas fases
2. Ligação interna: checklist ↔ contratos (CNPJ + processo + item) ↔ vendas.
3. Telas: funil, DL ganha sem venda, saldo a vencer, aviso de inadimplência.
