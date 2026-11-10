# Cruzamento do Plano de Compras (PCA) com os nossos contratos

Implementado em 28/10/2026. Responde, por item do PCA: temos contrato vigente
com aquele órgão/estado para a molécula? O contrato vence antes da data
desejada? O saldo cobre a quantidade? Qual contrato, modalidade, vigência,
saldo, preço e laboratório? E o contrário: temos contrato para molécula que o
plano completo do órgão não cita (risco de não comprar).

A tela é a terceira aba de **Plano de compras → Cobertura por contrato**.
A consulta lê somente as tabelas pré-agregadas `dp_pca_cobertura` e
`dp_pca_sem_plano`; a reconstrução roda na gravação (coleta do PCA ou
importação de contratos), no botão admin ou no CLI.

## Regras

### Molécula — nome inteiro, não termo solto

O catálogo da aba (`dp_compras.moleculas`) tem falsos positivos em descrições
de vacina/biológico: “SUPERFICIE”, “EXTERNA”, “HUMANO”, “MEMBRANA” e “PLASMA”
vieram de nomes longos como “ANTÍGENO DE SUPERFÍCIE DA HEPATITE B”. No
cruzamento a molécula é o nome canônico de `produtos_prioritarios` e
`contratos.principio_ativo`, comparado por `services.molecula_norm.base_lista`
+ `contiguo`:

- a sequência inteira da base precisa aparecer na descrição, na ordem;
- marcadores de irmã precisam existir (FATOR VIII ≠ IX, IMUNOGLOBULINA G ≠ A,
  ALFAINTERFERONA 2A ≠ 2B, VITAMINA A ≠ D);
- combinações são separadas por `;`, `+` e `/`, nunca pela palavra “E”;
- um contrato de combinação (ex.: METFORMINA;DAPAGLIFLOZINA) só casa com item
  que contenha todos os componentes do contrato; um contrato de um componente
  pode casar com uma combinação que o contenha, marcado `cobertura_parcial`.

Medido em 28/10/2026: o PCA 2026 caiu de **4.665** itens “com molécula” pelo
catálogo cru para **2.540** com molécula da carteira pelo matcher estrito.
Somando 2026 e 2027, 2.704 itens têm molécula; **49 são dispositivos** (stent,
balão, cateter, tubo de coleta, motor de bancada) e **5.739 são exames/serviços**
que apenas citam uma molécula e ficam fora do cruzamento; **2.531 entram na
cobertura**. Outros 11.108 itens de medicamento não citam molécula da carteira
e ficam fora.

O guarda de dispositivo foi medido com as descrições reais do plano do
Ministério da Saúde 2026: “COMPATIBILIDADE: P/ FIO GUIA… REVESTIMENTO:
PACLITAXEL” (balão) e “TIPO: STENT FARMACOLÓGICO” não são remédio. O mesmo
guarda não exclui ETANERCEPTE em cartucho com agulha, LEUPRORRELINA com seringa
e agulha nem DEXAMETASONA em implante oftálmico — testado em
`tests/test_mercado_cobertura.py`.

### Órgão — nunca por nome

Só entra:

1. **`orgao`** — CNPJ do contrato igual ao CNPJ publicador do PCA;
2. **`orgao_vinculado`** — vínculo `cnpj` aprovado em `orgao_vinculos`;
3. **`estado`** — vínculo `uasg` aprovado cujo `ancora_cnpj` é o publicador do
   PCA. O PCA não traz o código da unidade, então a unidade NÃO é confirmada:
   o item fica `coberto_estado`, fora da contagem de cobertura plena, e o saldo
   não é comparado.

Nome igual sem CNPJ/vínculo não casa. Há teste específico para isso.

### Apresentação — dose/forma quando existirem

`services.apresentacao.analisar` lê dose em mg, forma e liberação prolongada
dos dois lados.

| Situação | Classificação |
| --- | --- |
| dose, forma e liberação iguais | `exato` |
| dose e liberação iguais, forma ausente em um lado | `inferido` |
| dose ou forma declaradas e diferentes | `divergente` → `coberto_apresentacao_diferente` |
| dose ausente em um dos lados, sem contradição | `nao_identificada` → coberto com aviso |

Apresentação divergente NÃO volta para o balde de oportunidade: vira
**`coberto_apresentacao_diferente`** (“~ outra apresentação”, regra de
11/09/2026), com as duas apresentações lado a lado. Contrato vencido continua
`vence_antes`; contrato vigente sem saldo continua `saldo_insuficiente`.

### Data e vigência

- `data_referencia = max(data_desejada, hoje)`. Se a data desejada já passou,
  o contrato precisa estar vigente HOJE; o item carrega `data_passada=1`.
- Sem data desejada, usa hoje e marca `data_nao_confiavel=1`.
- Contrato válido = `vigencia >= data_referencia`. Se só existem contratos que
  vencem antes, o status é `vence_antes`.

### Saldo — a limitação medida

**`contratos.unidade_tratamento` é área terapêutica** (HOSPITALAR, ONCOLOGIA,
ENDOCRINOLOGIA, DOENÇAS RARAS), não unidade de medida. A tabela `contratos`
não tem coluna de unidade. O `saldo` é a quantidade do item como vendido e a
descrição frequentemente declara a embalagem: “C 30 COMP”, “5 AMP”, “7 ENV”,
“60 CAPS”. Comparar esse saldo com a `quantidade` do PCA (COMPR, FR, AM, CAPS,
Peça) sem saber a unidade é chutar.

Regra adotada:

- `saldo_conferido=1` somente quando a unidade do PCA e a unidade lida da
  descrição do contrato são a mesma **e** a descrição não declara embalagem > 1;
- nos demais casos, a tela mostra saldo e quantidade lado a lado e marca
  “saldo não conferido (unidade)”;
- `saldo_insuficiente` só é afirmado com `saldo_conferido=1` e saldo total <
  quantidade; saldo zero vira `saldo_insuficiente` mesmo sem unidade, porque
  zero é zero;
- o mesmo contrato pode cobrir vários itens do plano: o saldo é um só. A tela
  mostra `n_itens_contrato` (“saldo compartilhado com N itens”) para o usuário
  não somar o mesmo saldo várias vezes.

Na base de 28/10/2026 não há nenhum caso real com unidade comprovável; por isso
a distribuição real tem `coberto` e `vence_antes`, mas nenhum
`saldo_insuficiente`. O status existe e é testado com a amostra real de
METFORMINA (comprimido) em `tests/test_mercado_cobertura.py`.

## Status

| Status | Significado |
| --- | --- |
| `coberto` | contrato nosso vigente na data, apresentação compatível; saldo conferido quando possível |
| `coberto_apresentacao_diferente` | mesma molécula, outra dose/forma: cobertura com a ressalva “~ outra apresentação” |
| `coberto_estado` | vínculo só por UASG: estado coberto, unidade do plano não confirmada |
| `saldo_insuficiente` | contrato vigente sem saldo, ou saldo conferido < quantidade |
| `vence_antes` | contratos existem, mas vencem antes da data de referência |
| `sem_contrato` | nenhum contrato nosso para o órgão + molécula |

Motivos: `coberto`, `estado_nao_confirmado`, `apresentacao_diferente`,
`sem_saldo`, `quantidade`, `vigencia`, `sem_contrato`.

## Lista inversa: risco só com plano completo

`dp_pca_sem_plano.status_risco` separa:

| status_risco | Conta como risco? | Quando |
| --- | --- | --- |
| `sem_plano_completo` | **sim** | plano detalhado, leitura completa e com itens; a molécula não aparece |
| `plano_agregado` | não | plano sem detalhe de molécula (PB 2026: 0 itens com molécula, 147 exames, 100% do valor sem molécula; um item > 50% do valor ou < 20 descrições) |
| `plano_nao_coletado` | não | órgão sem plano no ano (ou plano com 0 itens, caso do 2027 ainda publicando) |
| `plano_incompleto` | não | `dp_pca_planos.completo=0` |

Só entra contrato com `vigencia >= max(hoje, 01/01/ano)` — contrato que termina
antes do ano é renovação, não risco daquele ano. A linha mostra `plano_lido_em`
e `plano_agregado_pct`/`plano_agregado_valor`.

## Exames e dispositivos

O cruzamento aplica `pca.veto_servico` e um veto de exame
(`EXAME`, `REALIZACAO`, `DOSAGEM`, `PESQUISA`, `DETERMINACAO`, `COLETA`, `TESTE`,
`ANALISE`, `AVALIACAO`). No plano da PB 2026 isso removeu **147 exames** que
citavam ESTRADIOL/TESTOSTERONA/ANTÍGENO; o PB ficou com 0 itens de medicina com
molécula da carteira (plano agregado). Dispositivos (stent, balão, cateter,
tubo de coleta, motor de bancada) citando PACLITAXEL/HEPARINA/BICARBONATO também
ficam fora: 49 itens. O diagnóstico por plano está em
`docs/historico/DIAGNOSTICO_COBERTURA_PLANOS.md`.

## Tabelas e índices

- `dp_pca_cobertura` — uma linha por item do PCA com molécula da carteira.
  Guarda status/motivo, molécula, dose/forma, data, quantidade, valor estimado,
  melhor contrato, modalidade, vigência, saldo, saldo conferido, preço,
  laboratório, nível do vínculo, `cobertura_parcial`, `n_itens_contrato` e um
  JSON `detalhe` com até 10 contratos candidatos.
- `dp_pca_sem_plano` — contrato nosso vigente e com saldo para molécula que
  não aparece em plano **completo** do mesmo órgão. Plano incompleto não entra
  (silêncio da fonte não prova ausência); vínculo por UASG também não, para não
  acusar a unidade errada.
- `dp_pca_cobertura_meta` — `build_em`, duração, contagens e impressão digital
  de `contratos`/`dp_pca_itens`. Se a fonte mudar depois do build, a tela avisa
  “cruzamento desatualizado”.

Índices: `(ano, uf, data_desejada)`, `(ano, status)`, `(ano, molecula_chave)`,
`(cnpj)`, `(ano, nivel)`, `(ano, cnpj_contrato, contrato)` e os equivalentes em
`dp_pca_sem_plano`.

## Reconstrução

- **Automática** depois de `coleta.coletar_pca` (plano mudou) e depois da
  importação de contratos (web `POST /api/importar/contratos` e desktop).
- **Manual admin**: `POST /api/mercado/reconstruir-cobertura` (botão
  “Recalcular cruzamento” na aba).
- **CLI com o backend parado**:
  `python scripts/reconstruir_cobertura_pca.py [--db dados.db]`.
- Falha na reconstrução não invalida a coleta/importação: o meta fica velho e
  a tela avisa.

## Medições de 28/10/2026 (banco real, revisão A–D)

Fonte: `dados.db` com 32.543 linhas de contrato, 1.483 produtos prioritários,
19.427 itens de PCA (2026: 13.656; 2027: 5.771), 10 planos por ano.

- **Rebuild**: 3,15 s (inclui perfis de plano/agregado).
- **Itens do PCA**: 19.427; exames/serviços excluídos: 5.739; dispositivos:
  49; linhas de cobertura: 2.531; sem molécula da carteira: 11.108.
- **2026**: 12 cobertos (R$ 1.305.498,45), 4 “coberto ~ outra apresentação”
  (R$ 90.103,98), 226 vencem antes (R$ 392.331.237,81), 2.061 sem contrato
  (R$ 1.261.939.048,27). Nenhum `saldo_insuficiente` com unidade comprovável;
  nenhum `coberto_estado` após excluir os dispositivos.
- **2027**: 226 sem contrato (R$ 113.836.137,34), 2 vencem antes
  (R$ 228.643,50); nenhum coberto na base atual.
- **Apresentação divergente**: os 101 itens que estavam em `sem_contrato` por
  `apresentacao_diferente` passaram a **4 `coberto_apresentacao_diferente`**
  (contrato vigente) e **97 `vence_antes`** (contrato vencido); nenhum ficou
  em oportunidade.
- **Risco inverso**: **11** contratos `sem_plano_completo` (2026: 7 — MS 4 +
  RN 3, R$ 370.237,36; 2027: 4 — MS 2 + RN 2, R$ 166.374,76). Fora do risco:
  116 `plano_agregado` (2026: 90, R$ 68.829.901,82; 2027: 26,
  R$ 16.969.456,18) e 3.981 `plano_nao_coletado` (2026: 2.265; 2027: 1.716);
  nenhum `plano_incompleto`; 4.108 linhas na tabela. **Zero** linhas com
  vigência anterior ao ano.
- **PB 2026**: plano agregado — 2.497 lidos, 171 itens de medicina, **147
  exames**, 0 itens com molécula da carteira, 100% do valor sem molécula, item
  maior 99,3% do valor. Os 47 contratos da PB saíram do risco e ficaram como
  `plano_agregado`; leitura do plano em 27/10/2026 20:41.
- **CE**: não está entre os 10 planos; 667 linhas de contrato na UF (70
  ativas) e o vínculo SESA-CE → Estado do Ceará (UASG 240001) já aprovado.
  Falta coletar o plano, não criar vínculo. GO/RJ idem (GO tem vínculo da SES;
  RJ não tem vínculo aprovado). Tabela por plano em
  `docs/historico/DIAGNOSTICO_COBERTURA_PLANOS.md`.
- **Rateio (ajuste C)**: a NE real de 20/01/2025 (TOCILIZUMABE 400MG/20ML +
  OCRELIZUMABE 300MG/10ML, 1 vial cada) ficou **9,4965% / 90,5035%** com os
  preços de referência: TOCILIZUMABE R$ 3.607,47 (contrato 14469-05-2026, RS,
  11/05/2026) e OCRELIZUMABE R$ 34.380,01 (contrato 6854-09-2024, PB,
  16/09/2024). A anulação parcial herdou as mesmas frações. `dp_preco_referencia`
  tem 33.194 referências, 711 moléculas e 2.095 outliers descartados; o PB tem
  339 NEs com rateio estimado (R$ 42,8 mi). `pago_calc` foi gravado para as
  67.690 compras.
- **Consulta da tela (banco real, disco)**: cobertura 2026 p50 23,2 ms / p95
  23,9 ms; 2027 p50 20,7 ms / p95 22,1 ms; risco p50 20,1 ms / p95 20,9 ms.
- **Todos os estados (ajuste D)**: com 186 mil compras simuladas (11 UFs) o
  caminho SQL puro ficou **p50 172 ms / p95 172 ms** sem filtro e **p50 101 ms
  / p95 101 ms** com molécula; o caminho pandas antigo ficou p50 1.968 ms /
  p95 2.010 ms. **Não foi criada a tabela `dp_agg_mercado`**; entrou só o
  índice composto `idx_dp_compras_resumo` e a coluna `pago_calc`. O banco
  cresceu de ~1.170 MB para 1.189,8 MB (preços + rateio + `pago_calc` +
  índice), abaixo dos 40 MB que a tabela agregada custaria.
- **Cobertura real baixa**: os contratos vigentes por CNPJ dos planos são
  poucos (MA 0, AM 1, RN 3, MS 7, SC 7, AC 20, MT 35, PB 55 linhas) e a maior
  parte das moléculas do PCA não tem contrato nosso com aquele órgão. Isso é
  resultado, não defeito: é a lista de oportunidade.

## Amostra para conferência

`python scripts/medicoes/amostra_cobertura_pca.py --ano 2026 --n 50 --saida amostra_cobertura_2026.csv`
gera uma amostra estratificada **sem escrever no banco de produção** (copia as
tabelas de origem para um banco temporário). A amostra final tem 50 linhas:
**5 `coberto`, 4 `coberto_apresentacao_diferente`, 8 `vence_antes`, 33
`sem_contrato`**. `coberto_estado` e `saldo_insuficiente` não têm casos reais
na base atual (o teste cobre os dois com amostras sintéticas). Colunas: item do
PCA (órgão, CNPJ, descrição, quantidade, unidade, valor, data desejada),
contrato (número, modalidade, CNPJ signatário, vínculo usado, vigência, saldo,
preço, laboratório), status, motivo, molécula, apresentações, cobertura
parcial, itens que compartilham o contrato e `conferido_luiz` em branco.

## O que ainda não está coberto

- O PCA do banco tem 10 planos; a lista de `pca.ORGAOS` tem 42. A coleta
  completa é um passo separado (rede) e, quando rodar, o rebuild cobre os
  planos novos sem mudar código.
- A tela de compras tem 4 UFs coletadas (CE, MA, MG, PB); o cruzamento usa o
  PCA, não as compras.
- Unidade de medida do contrato: enquanto a planilha não trouxer uma coluna de
  unidade, a comparação de saldo fica limitada à descrição. Proposta futura:
  importar essa coluna ou medir a embalagem com amostra conferida.
