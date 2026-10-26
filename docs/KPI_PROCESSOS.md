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

## Validação com a planilha real de 22/10/2026
25.258 linhas de checklist → 25.254 registros (4 duplicadas no arquivo); 15.268 de proposta →
15.258. Conferência com a dinâmica: 7 de 7 status batem em itens, editais e valor
(Proposta: 19.837 itens, 7.806 editais, R$ 48,55 bi). Leitura + gravação: 16 s.
Reimportação forçada: 0 novos, 0 alterados.

## Próximas fases
2. Ligação interna: checklist ↔ contratos (CNPJ + processo + item) ↔ vendas.
3. Telas: funil, DL ganha sem venda, saldo a vencer, aviso de inadimplência.
