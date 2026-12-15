# Fidelidade dos valores no RESERVA_WEB — desenho

Data: 15/12/2026. Pedido do Luiz. Status: aguardando aprovação.

## Por que
Uma pessoa contestou o mercado de acalabrutinibe na PB. A tela mostrava R$ 4,47 mi de empenho, R$ 91 mil contratado e R$ 0 faturado. A investigação achou três causas (empenho somado bruto, anulação não abatida, molécula colada na dose) e uma quarta, mais geral: a mesma compra do Compras.gov entra por duas fontes e era somada em dobro. Luiz quer que **nenhuma tela** mostre valor errado: "valor errado não pode haver no sistema". O uso real é poder defender um número quando alguém o contestar, mostrando de onde ele vem.

## Já feito (15/12/2026, ainda sem commit)
Ficha de molécula: empenho líquido de anulações, rateio e pago; molécula colada na dose; grafias; herança por itens; total contratado do item com dispensa separada; deduplicação Compras.gov × PNCP por idCompra + item + fornecedor (`services/identidade_compra.py`). Medido: a deduplicação tira R$ 155 mi no CE, R$ 19 mi no RN, R$ 0,8 mi no MA, nada na PB.

## Objetivos
1. Nenhuma tela soma a mesma compra duas vezes, e a prova de que é a mesma compra é sempre uma chave, nunca semelhança.
2. Empenho: líquido de anulações, com a parte que o sistema não consegue atribuir mostrada à parte, nunca somada em silêncio nem descartada.
3. Cada valor diz o quanto é firme: **confirmado**, **estimado** (rateio igual, herança por itens) ou **não atribuído**.
4. Um auditor diário avisa quando aparecer erro novo, para o problema não voltar sem ninguém ver.

## Fora do escopo (decisão do Luiz)
- **Preço por unidade não é convertido, descartado nem sinalizado.** O preço fica como a fonte informou (comprimido, ml ou caixa). O total de uma linha é quantidade × preço na unidade da fonte, então não erra por isso.
- Nenhuma correção grava no `dados.db`: tudo é corrigido na hora de ler (como a ficha já faz). Exceção só com pedido explícito dele, com backup e anúncio de banco ocupado/livre.
- Não alterar `services/molecula_norm.py`.

## Anti-objetivos (seria fracasso mesmo funcionando)
- Juntar duas linhas por "parecer a mesma" (mesma quantidade, preço próximo). O pregão 79/2026 e o edital 103/2026 da SEAD-PB têm itens com a mesma quantidade e preço 2% diferente e são compras distintas no PNCP.
- Esconder valor para ficar "limpo". O que não se prova aparece como estimado ou não atribuído.
- Mudar um número de uma tela sem teste que trave o novo valor e sem medição antes e depois numa cópia do banco.

## Restrições
Regras do `CLAUDE.md`: testes de caracterização com valor esperado obtido executando a função e quebra proposital; escopo por consultor (UF) em toda rota; "silêncio da fonte" (falha de fonte nunca vira "não existe"); comentários com data e motivo; commits em português feitos pelo Luiz. Teste nunca aponta para o `dados.db`; medir nele só em leitura.

## Fatos medidos no `dados.db` (15/12/2026)
| Achado | Número | O que se sabe |
|---|---|---|
| Itens da mesma compra em `compras_gov` e `comprasgov_preco` | 532 compras, 1.082 itens, 1.008 repetidos no total | Chave (idCompra 17 dígitos + item + fornecedor) casa; quantidade idêntica em todos |
| Anulações sem empenho de origem | 2.021 na PB (R$ 183 mi) + 1 no MA | 1.587 são de 2025 e 434 de 2026, concentradas em janeiro/2025. Hipótese: anulam empenhos de 2024, fora do corte de 2025. **Não provado.** A herança de molécula não depende disso (casa por fornecedor + processo) |
| Pago maior que o empenhado | 7.000 no RJ, 136 na PB (R$ 3,5 mi de excesso) | RJ: datas sempre no dia 1, provável agregado mensal do TCE. PB: o número do empenho é curto e se repete (3.619 grupos de mesmo número e órgão); possível mistura de anos. **Não provado.** |
| Empenho de medicamento sem molécula | 69.816 | Somem das telas de molécula |
| Rateio estimado em partes iguais | 2.150 empenhos, R$ 297 mi | Já marcado como estimado no banco |
| Empenho repetido na mesma fonte | 107 grupos, 138 linhas | Pode ser legítimo (lotes) ou repetição. **Não investigado.** |
| Item sem preço, sem fornecedor | 56 e 182 | Pequeno |

## Abordagens consideradas
1. **Regra única em módulo compartilhado**, usada por todas as telas, corrigindo na leitura. Corrige uma vez; mexe em várias telas.
2. **Corrigir tela por tela.** Rápido de começar, mas duplica a lógica e uma tela nova pode errar de novo.
3. **Auditor diário com selo de confiança.** Deixa o erro visível, mas não conserta.

**Escolhida pelo Luiz (aprovação em 15/12/2026): 1 em fases, com 3 como trava.** O 2 foi descartado pelo risco de divergência entre telas.

## Fases
**Fase 1 — Empenhos (investigar, depois corrigir só o provado).**
Provar a causa de cada achado da tabela acima (anulação órfã, pago acima do empenhado, empenho repetido na mesma fonte) com dados reais e, quando preciso, com a fonte (API de dados abertos da PB, TCE-RJ). Regra de exibição: o número da fonte nunca é alterado; quando está inconsistente (pago acima do empenhado, anulação sem origem), aparece com rótulo e entra na contagem do auditor.

**Fase 2 — Identidade da compra em todas as telas.**
Inventariar cada leitor de `dp_licitacao_itens`/`dp_compras` que soma ou conta (`contratos_mercado.py`/Mercado, `pesquisa_preco.py`, `licitacoes.py` listar e vencedores, `pncp_service.py`, Prospecção, Oportunidades) e passar todos pela regra de `identidade_compra.py`. Para a PB, estudar se dá para provar a identidade entre `pb_compras` e Compras.gov pelo número de controle do PNCP, só se couber sem consulta pesada.

**Fase 3 — Selo e auditor.**
Selo nas telas de valor (confirmado / estimado / não atribuído). Auditor diário como rotina nova: roda as checagens da tabela acima, compara com a linha de base e grava o relatório em `logs/` e no `/api/health` do admin (mesmo padrão dos avisos do atualizador de código), sem escrever no banco.

## Critérios de aceite (verificáveis)
- Em cópia do banco, antes e depois: para cada tela alterada, o total muda só pelo valor repetido removido, e esse valor bate com a medição acima.
- Nenhuma tela soma duas linhas com o mesmo (idCompra, item, fornecedor) de fontes diferentes; um teste por leitor trava isso e falha se a regra for removida.
- Acalabrutinibe/PB continua com as duas compras (79/2026 e 103/2026) separadas.
- Cada achado da tabela termina como "corrigido (com prova)", "rotulado na tela" ou "dado da fonte, fora do nosso controle", sem ficar sem destino.
- O auditor roda sem escrever no `dados.db` e acusa um caso plantado no teste.
- `python -m pytest` e `python audit_gate.py --only rotas,segredos` limpos na máquina Windows.

## Fica para quem constrói
Ordem interna da Fase 2 entre as telas; formato visual do selo; limiares de alerta do auditor; nome das checagens.

## Riscos
- Corrigir na leitura custa processamento em telas com muitas linhas: medir tempo antes e depois.
- Uma regra de identidade larga demais junta compras diferentes: por isso só a chave exata é aceita.
