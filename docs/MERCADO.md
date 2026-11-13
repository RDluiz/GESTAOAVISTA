# Aba Mercado — dados abertos dos estados

Entregue em 27/10/2026. Mostra quem vende medicamentos à Saúde de cada estado,
quanto vendeu, quanto já recebeu e quais moléculas da nossa carteira foram para
concorrentes. Fontes: portais de dados abertos de 11 estados — PB, CE, MA, ES,
SC, PE, MG, RJ, PI, GO e BA (inventário dos 27 no documento do projeto
"inventario_portais_estaduais"; os outros 16 não têm fonte aproveitável).

A visão **Plano de compras** mostra o que os órgãos AINDA vão comprar: o Plano
de Contratações Anual (PCA) publicado no PNCP, com quantidade, valor estimado e
data em que pretendem comprar.

## Onde está o código

| Parte | Arquivo |
| --- | --- |
| Adaptador PB (empenhos e pagamentos da SES-PB) | `services/dados_publicos/pb.py` |
| Adaptador CE (contratos da Saúde do Ceará) | `services/dados_publicos/ce.py` |
| Adaptador MA (API consulta-despesas, FES 210901 e SES 210101) | `services/dados_publicos/ma.py` |
| Adaptador ES (CKAN DataStore, Despesas-AAAA filtrado por Saúde) | `services/dados_publicos/es.py` |
| SC (empenhos-AAAA.csv, aspas simples) | `services/dados_publicos/sc.py` |
| PE (despesas detalhadas do ano; sem data — ano em janeiro) | `services/dados_publicos/pe.py` |
| MG (Empenho AAAA; sem descrição do produto) | `services/dados_publicos/mg.py` |
| RJ (TCE-RJ empenho_estado; sem nome nem descrição) | `services/dados_publicos/rj.py` |
| PI (API do portal, órgão 17; sem descrição) | `services/dados_publicos/pi.py` |
| GO (CSV mensal / ZIP anual) | `services/dados_publicos/go.py` |
| BA (Empenhos.zip 341 MB lido em fluxo) | `services/dados_publicos/ba.py` |
| Normalização, classificação, catálogo da carteira | `services/dados_publicos/comum.py` |
| Tabelas `dp_*`, gravação por chave, coletas por mês | `services/dados_publicos/repositorio.py` |
| Rotina diária e carga de período | `services/dados_publicos/coleta.py` |
| Plano de compras (PCA no PNCP) | `services/dados_publicos/pca.py` |
| Cruzamento do PCA com os nossos contratos | `services/dados_publicos/cruzamento.py` |
| Consultas da tela (só banco local) | `services/dados_publicos/consultas.py` |
| API `/api/mercado/*` | `web/backend/app/routers/mercado.py` |
| Tela | `web/frontend/src/pages/MercadoPage.jsx` (rota `/mercado`) e `components/PlanoCompras.jsx` |
| Testes | `tests/test_dados_publicos.py` e `tests/test_mercado_cobertura.py` |
| Rebuild manual (backend parado) | `scripts/reconstruir_cobertura_pca.py` |
| Amostra de conferência | `scripts/medicoes/amostra_cobertura_pca.py` |

## Como os dados entram — por demanda

Decisão de 27/10/2026: nada de busca diária, para não pesar a máquina.

- **Botões na tela** (admin), em "Atualização dos dados": um por estado e um
  para o plano de compras. A primeira busca de um estado vai desde jan/2025;
  as seguintes buscam só o que falta (do mês da última atualização até hoje) e
  relêem os últimos meses, porque o valor pago muda (PB 3 meses, CE 12).
- **Automático só quando fica velho**: a rotina `dados_publicos` confere a cada
  10 minutos, mas só age num estado JÁ EM USO (buscado alguma vez) que passou de
  `DADOS_PUBLICOS_AUTO_DIAS` dias (padrão 7) sem atualização completa — o caso do
  sistema que ficou parado. Estado nunca buscado nunca é buscado sozinho. O
  plano de compras segue a mesma regra.
- A data de atualização só é gravada quando todos os meses vieram completos; se
  faltou algum, a próxima atualização refaz o período.
- **Linha de comando**, com o backend parado: `python scripts/coletar_dados_publicos.py`.

Chaves no `.env`: `MODULO_MERCADO=0` desliga a aba e a rotina;
`DADOS_PUBLICOS_AUTO_DIAS=7` (0 desliga a atualização automática);
`DADOS_PUBLICOS_UFS=PB` limita os estados coletados (máquina mais fraca);
`PCA_UFS=MA,AM` limita os órgãos do plano de compras (`BR` = Ministério).

## Regras que o código garante

1. A tela nunca chama as APIs dos estados.
2. Nada é apagado por ausência; cada mês tem registro de completude em `dp_coletas`
   e a tela avisa os meses incompletos.
3. PB: "nada encontrado" vem como 404 (texto em `detail` ou `message`); qualquer outra
   resposta é erro, nunca zero. CNPJ normalizado para 14 dígitos (a fonte alterna com e
   sem o zero da frente). Anulação de empenho é outro documento: entra com sinal
   negativo e herda a molécula do empenho original (mesmo fornecedor e processo).
4. CE: a fonte ignora filtro de fornecedor; o mês é baixado inteiro com no máximo 3
   pedidos simultâneos e repetição quando volta página HTML de erro. Rescindidos ficam
   fora do mercado.
5. PB, MA e ES são valor empenhado; CE é valor contratado. Os estados não se somam.
   MA: uma linha por ordem bancária (empenho contado uma vez); CPF vem completado
   com zeros e é separado do CNPJ pelo dígito verificador. ES: cada linha é um
   documento (NE, NL, OB…); anulação é NE negativa ligada ao empenho original;
   o ano é baixado uma vez por coleta (3 páginas de 32 mil).
6. Plano de compras: unidades vêm de 10 em 10 (o `pca_service` antigo parava na
   primeira página e perdia o plano central); a leitura só é completa quando os
   itens lidos batem com o total que o próprio plano declara. Nada é apagado:
   item que some numa releitura COMPLETA deixa de ser vigente; numa releitura
   incompleta, tudo continua valendo. Só itens de medicamento são guardados.
   Item com valor absurdo (R$ 1 bi ou mais, ou quantidade igual ao preço) fica
   fora das somas e aparece num aviso.

## Plano de compras: quem publica o quê (medido em 27/10/2026)

| Órgão | Medicamento no plano |
| --- | --- |
| AM — Central de Medicamentos | por molécula (~900 itens, R$ 1,07 bi) |
| MA — SES | por molécula (eltrombopague, omalizumabe, adalimumabe…) |
| SC — Fundo Estadual de Saúde | por molécula (~2.260 itens) |
| RN — SESAP | por molécula (~500 itens) |
| PE — Fundo Estadual de Saúde | por molécula, só 2025 publicado |
| PB — SES | uma linha "MATERIAL FARMACOLOGICO" (R$ 757 mi): só orçamento |
| MT, RO | poucas linhas agregadas |
| AC | sem medicamento |
| Ministério da Saúde | ~47 mil itens no plano 2026 |

Órgão novo: acrescente `{"cnpj", "uf", "sigla"}` em `pca.ORGAOS` (CNPJ da
matriz, onde o plano é publicado).

## Cobertura por contrato (PCA × nossos contratos)

A terceira aba de **Plano de compras** cruza cada item planejado com os nossos
contratos: mostra se temos contrato vigente com aquele órgão/estado para a
molécula, se vence antes da data desejada, se o saldo cobre a quantidade, o
número/modalidade/vigência/saldo/preço/laboratório e a lista inversa de
contrato nosso que o plano completo não cita (risco de não comprar).

Regras em resumo: molécula pelo nome canônico inteiro (`molecula_norm`), órgão
só por CNPJ exato ou vínculo aprovado (UASG entra como estado, sem confirmar a
unidade), apresentação divergente fica **“coberto ~ outra apresentação”**
(não é oportunidade) e saldo só é comparado quando a unidade é comprovável.
A tabela de contratos não tem coluna de unidade de medida
(`unidade_tratamento` é área terapêutica), então a maior parte dos itens fica
“saldo não conferido” — a tela mostra saldo e quantidade lado a lado.

Exames/serviços (147 no PB 2026) e dispositivos que apenas citam molécula
(stent/balão/cateter/tubo) ficam fora do cruzamento. A lista inversa só conta
como risco `sem_plano_completo`; `plano_agregado`, `plano_nao_coletado` e
`plano_incompleto` aparecem na tabela com o motivo e não no cartão de risco.
O diagnóstico por plano está em `docs/historico/DIAGNOSTICO_COBERTURA_PLANOS.md`.

As consultas leem `dp_pca_cobertura` e `dp_pca_sem_plano`, reconstruídas
depois da coleta do PCA e da importação de contratos. Admin tem o botão
**Recalcular cruzamento**; com o backend parado,
`python scripts/reconstruir_cobertura_pca.py`. Regras completas, medições e
limitações: `docs/historico/CRUZAMENTO_PCA_CONTRATOS.md`.

## Rateio quando a compra tem mais de uma molécula

O valor de uma NE que cita várias moléculas é dividido nesta ordem:

1. **valor por item** declarado na descrição → não estimado;
2. **quantidade × preço unitário de referência** da molécula, usando nossos
   contratos/PCA da mesma UF ou nacional, com data → estimado;
3. **divisão igual** → estimado.

Não existe “rateio por quantidade” sozinho. A tela mostra o cartão
**Valor rateado (estimado)** com o número de NEs afetadas, o valor delas e a
base (`preco_referencia`/`igual`). `dp_preco_referencia` guarda as referências
e `dp_compras.rateio_json` guarda as frações. A NE real de TOCILIZUMABE +
OCRELIZUMABE ficou ~9,50% / ~90,50%, não 50/50.

## Estados sem descrição (MG, RJ, PI)

Sem descrição não há molécula. Nesses estados "é medicamento" vem do elemento
(32/91) ou da descrição do item (MG: "MEDICAMENTOS"); em RJ e PI, também do
fornecedor que vende remédio em outro estado com descrição
(`repositorio.marcar_sem_descricao`, rodado ao fim de cada coleta). O nome do
fornecedor no RJ vem dos outros estados (`consultas._nomes_globais`).

## Filtros da tela

Estado, período (de/até), produto (molécula da carteira; aceita várias), laboratório
(da nossa carteira: mostra as moléculas que esse laboratório nos fornece), marca ou
fabricante (lida da descrição da compra), empresa (nome ou raiz do CNPJ) e
"só moléculas da carteira".

- **Todos os estados**: mostra uma linha por estado (base, mercado, Oncoprod,
  participação, pago, posição). Não soma os estados, porque as bases são
  diferentes (empenhado x contratado); clicar num estado abre o detalhe dele.
  O endpoint recebe `resumo_apenas=1` e usa uma consulta SQL pura com o índice
  `idx_dp_compras_resumo` e o `pago_calc` pré-gravado; medido em 11 UFs
  simuladas (~186 mil compras): p95 172 ms sem filtro e 101 ms com molécula.
  O caminho pandas antigo levava ~2,0 s.
- **Filtro de molécula**: quando a compra cita mais de uma molécula, o valor é
  dividido pelas frações gravadas no `rateio_json` (valor por item, preço de
  referência ou igual). Os cartões, o ranking e o gráfico mostram a parte da
  molécula selecionada, não a nota inteira; o cartão “Valor rateado (estimado)”
  avisa quando a fração não veio de valor por item. O botão "Aplicar" também
  aproveita a molécula digitada sem exigir Enter.

## Próximo estado

Um adaptador novo em `services/dados_publicos/<uf>.py` com `coletar_mes(sessao, ano, mes)`
devolvendo `(compras, pagamentos, relatórios)` no modelo de `comum.py`, registrado em
`coleta.FONTES`. Consultas e tela não mudam.
