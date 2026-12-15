# Fidelidade dos valores — medição antes e depois (15/12/2026)

Medido em modo somente leitura (`mode=ro&immutable=1`) no `dados.db` real, chamando as funções reais dos
leitores com o filtro `sem_repetidas()` desligado (antes) e ligado (depois). Para `listar` e
`vencedores_por_chave` mede-se o mesmo `WHERE` que a função usa (as duas gravam a tabela ao abrir, o que o
banco de produção não admite em leitura). O PNCP anexado (`pncp_service._anexar_vencedores_e_precos`) lê pelo
Mercado (`contratos_mercado.achados_para_alvos` → `_linhas`): é a primeira linha da tabela. A ficha de molécula
já deduplicava em Python (`deduplicar`); o filtro SQL tem teste de paridade com ela
(`tests/test_identidade_sql.py::test_paridade_com_deduplicar`).

| Leitor | UF | Linhas antes | Linhas depois | Removidas | Valor antes (R$) | Valor depois (R$) | Diferença (R$) | Tempo antes | Tempo depois |
|:--|:--|--:|--:|--:|--:|--:|--:|--:|--:|
| Mercado e PNCP anexado (_linhas) | PB | 5754 | 5754 | 0 | 833,741,224.57 | 833,741,224.57 | 0.00 | 0.41 s | 0.44 s |
| Mercado e PNCP anexado (_linhas) | RN | 3821 | 3796 | 25 | 602,826,811.26 | 582,007,842.56 | 20,818,968.70 | 0.38 s | 0.41 s |
| Mercado e PNCP anexado (_linhas) | PI | 1189 | 1189 | 0 | 72,470,472.62 | 72,470,472.62 | 0.00 | 0.23 s | 0.29 s |
| Mercado e PNCP anexado (_linhas) | MA | 1705 | 1702 | 3 | 148,067,240.57 | 147,258,222.57 | 809,018.00 | 0.25 s | 0.31 s |
| Mercado e PNCP anexado (_linhas) | CE | 4729 | 4657 | 72 | 1,887,403,775.89 | 1,732,154,278.72 | 155,249,497.17 | 0.46 s | 0.47 s |
| Vencedores e Preços (listar) | PB | 6395 | 6395 | 0 | 889,000,480.59 | 889,000,480.59 | 0.00 | 0.35 s | 0.40 s |
| Vencedores e Preços (listar) | RN | 4234 | 4209 | 25 | 665,158,623.64 | 644,339,654.94 | 20,818,968.70 | 0.33 s | 0.38 s |
| Vencedores e Preços (listar) | PI | 1190 | 1190 | 0 | 72,474,423.08 | 72,474,423.08 | 0.00 | 0.22 s | 0.28 s |
| Vencedores e Preços (listar) | MA | 1739 | 1736 | 3 | 157,396,505.75 | 156,587,487.75 | 809,018.00 | 0.24 s | 0.30 s |
| Vencedores e Preços (listar) | CE | 5331 | 5259 | 72 | 2,144,897,992.58 | 1,989,648,495.41 | 155,249,497.17 | 0.39 s | 0.44 s |
| Vencedores e Preços (vencedores_por_chave) | PB | 5754 | 5754 | 0 | 833,741,224.57 | 833,741,224.57 | 0.00 | 0.36 s | 0.40 s |
| Vencedores e Preços (vencedores_por_chave) | RN | 3821 | 3796 | 25 | 602,826,811.26 | 582,007,842.56 | 20,818,968.70 | 0.35 s | 0.44 s |
| Vencedores e Preços (vencedores_por_chave) | PI | 1189 | 1189 | 0 | 72,470,472.62 | 72,470,472.62 | 0.00 | 0.24 s | 0.31 s |
| Vencedores e Preços (vencedores_por_chave) | MA | 1705 | 1702 | 3 | 148,067,240.57 | 147,258,222.57 | 809,018.00 | 0.25 s | 0.31 s |
| Vencedores e Preços (vencedores_por_chave) | CE | 4729 | 4657 | 72 | 1,887,403,775.89 | 1,732,154,278.72 | 155,249,497.17 | 0.43 s | 0.44 s |

## Leitura

- **CE 72 itens (R$ 155,2 mi), MA 3 (R$ 0,8 mi), PB 0**: batem com o spec. **PI 0.**
- **RN 25 linhas (R$ 20,8 mi)**, e não 19: investigado antes de seguir. As 25 têm preço > 0, data ≥ 2025 e um
  gêmeo `compras_gov` com o MESMO idCompra, item e fornecedor (25 itens distintos, 11 fornecedores): repetição
  provada pela chave. O total geral (1.016 linhas de 145.429, 0,24 s) bate com a medição do spec; o "19" era uma
  contagem aproximada por UF.
- **Tempo**: o filtro acrescenta de 0,03 s a 0,09 s por consulta (subconsulta sem correlação, materializada
  uma vez). Sem lentidão perceptível.
- Nada foi gravado no banco. Preço por unidade não foi convertido nem descartado (decisão do Luiz, 15/12/2026).

## O que continua sendo dado da fonte

Ver `fidelidade_empenhos_2026-12.md`: anulações sem origem (456, PB), pago acima do empenhado (RJ agregado
mensal; PB) e reforços de NE com o mesmo valor (13). Ficam rotulados na tela e acompanhados pelo auditor diário
(`auditoria_valores_linha_de_base.json`); nenhum número da fonte foi alterado.
