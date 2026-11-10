# Classificação dos itens do Plano de Compras — correções das pré-conferências (28/10/2026)

Continuação do Ponto 7. Foram três rodadas de pré-conferência do Luiz:

1. **1ª** — aprovou `amostra_excluidos_100`; reprovou `amostra_medicamento_200`
   (46 não-remédios como remédio + 7 moléculas erradas) e
   `amostra_cobertura_2026` (22 linhas).
2. **2ª** — aprovou `excluidos_100` com 1 erro (INDOCIANINA VERDE é remédio);
   reprovou `medicamento_200` (18 não-remédios), `outros_5` (equipo PVC) e
   `cobertura_2026` (~12 status).
3. **3ª** — **aprovou a classificação** (`excluidos_100` sem erros;
   `medicamento_200` com 3 não-remédios = 1,5%) e pediu o ajuste fino:
   whitelist das extras, conflito PDM × descrição, saldo compartilhado em
   todos os status e forma pela unidade de fornecimento.

Este documento registra as correções das três rodadas, os números antes ×
depois e as amostras. **Nada foi commitado e a etapa 3 não foi iniciada.**

## 3ª pré-conferência (28/10/2026) — ajuste fino

### Extras por whitelist (fim da stoplist)

- `moleculas_extras` só aceita termo do **whitelist**: carteira + nomes de
  PDM/descrição de item do CATMAT local (classes 6505/64) + lista curada das
  extras aceitas nas rodadas anteriores (IOXAGLATO, EZETIMIBE, CLOBETASOL,
  CROMOGLICATO, INDOCIANINA, RINGER). Palavra inteira, ≥ 5 letras; sal/ânion
  nunca.
- A stoplist antiga (`PROTECAO`, `GRANULADO`, `SUBCUTANEA`, `INFANTIL`,
  `ADMINISTRACAO`...) virou filtro **da construção** do whitelist, não da
  extra: um adjetivo novo que não exista no catálogo não entra.
- `GENERICOS` += `BOVINO`, `PAPOULA`, `PARCIALMENTE`, `SESQUI`, `HEPATITE`;
  `SAL_RADICAIS` += `HEMIFUMARATO`, `LEVOMALATO`, `TOSILATO`, `MONONITRATO`,
  `DINITRATO`, `DIASPARTATO`.
- **Resultado:** 6.475 → **5.356** itens com extras; whitelist com **1.716**
  termos; **zero** extras fora do whitelist na base inteira. As linhas 115,
  122 e 200 não têm mais `PROTECAO`, `ADMINISTRACAO|CONTEM` e `SUBCUTANEA`;
  41, 80, 88, 91, 92 e 106 perderam `BOVINO`, `CONTRASTE|PAPOULA`,
  `GRANULADO`, `MONONITRATO`, `ISENTO` e `INFANTIL`.

### Conflito PDM × descrição

- Quando a descrição nomeia o produto (começa pelo nome, não por rótulo
  `COMPOSICAO/CARACTERISTICA/FORMA...`) e o PDM aponta outra molécula que não
  aparece no texto: mantém a do texto, descarta a do PDM, com
  `regra="conflito:pdm_descricao"`.
- **21 itens** na base. Casos reais: METILPREDNISOLONA × PDM LACTULOSE,
  ENOXAPARINA × MEROPENEM, PIPERACILINA × ENALAPRIL, VANCOMICINA ×
  FLUDROCORTISONA, MICOFENOLATO × LEVANLODIPINO. Fragmentos de composição
  (TRASTUZUMABE + ENTANSINA, SELANTE cirúrgico, COMPLEXO PROTROMBÍNICO
  parcialmente ativado) **não** disparam o conflito — o PDM é o produto.

### Sobras de classificação

- `SORO FETAL (BOVINO/EQUINO)` → reagente, não remédio (linha 41).
- `GEL` + `FLUORETO` (texto ou PDM) → odontológico, não remédio (linha 132).
- `SUPLEMENTOS`/`FITOESTEROIS` → `outros` (linha 181).
- `outros` só com sinal de alimento; `EQUIPO/BOMBA/CONECTOR/CÂMARA` e
  `FRASCO PARA NUTRIÇÃO` → material (linha 3). `HEMODIALISE/DIALISE` como
  serviço → `nao_medicamento` (linha 5).
- `GOSERELINA` (grafia do plano) encontra `GOSSERRELINA` da carteira.
- AC 2026/2027 (ENCORAFENIBE, 1 UN, R$ 15 mi): **não é linha agregada**. O
  JSON bruto traz `classificacaoSuperiorCodigo=9311` (SERVIÇOS HOSPITALARES),
  `categoriaItemPcaNome=Serviço` e `pdmDescricao="CONSULTA MÉDICA
  ESPECIALIZADA EM OFTALMOLOGIA"` — o PDM 30089 do CatMAT é ENCORAFENIBE, ou
  seja, **a fonte se contradiz**. Descrição vazia + serviço → `a_revisar`
  (`sem_descricao:servico`), fora da cobertura (2.466 itens ganharam o rótulo
  de serviço; só 3 eram `medicamento` antes).

### Cobertura — saldo compartilhado e apresentação

- **Dois status novos:** `apresentacao_nao_conferida` (um lado tem forma, o
  outro não) e `saldo_nao_conferido` (contrato sem unidade comparável; não é
  "coberto").
- **Saldo por ITEM do contrato**, em todos os anos e em todos os status que
  usam o contrato (coberto, estado, apresentação divergente/não conferida,
  saldo não conferido). Item que não cabe não consome o restante; o saldo
  disponível fica em `saldo_disponivel`, sempre ≤ `saldo`.
- **Forma pela unidade:** AMPOLA/FRASCO-AMPOLA/SERINGA → injetável;
  BISNAGA/SACHÊ → tópico; ≥2 ésteres de injetável (propionato, isocaproato,
  decanoato, fempropionato, enantato, cipionato, undecilato) → injetável.
  Um lado com forma e o outro sem → `apresentacao_nao_conferida`, nunca
  "coberto" puro.
- **Aceite:** 90081/2025 linha 33 (9.000) → `saldo_insuficiente`
  (`saldo_disponivel` 44); 887/2025 linha 50 (2.041 frascos, depois dos 72
  refis) → `saldo_insuficiente` (570); 358/2026 linha 47 → divergente
  (AMPOLA/ésteres × gel tópico); 183/2025 linha 43 com
  `saldo_disponivel=1.011 ≤ saldo`.
- **Invariante na base inteira** (`scripts/medicoes/auditar_cobertura_saldo.py`):
  `0 ≤ saldo_disponivel ≤ saldo` em 882 linhas com contrato e
  `Σ consumo por item ≤ saldo` — **zero violações**; 5 linhas cobertas por
  mais de um contrato são conferidas contra a soma (`quantidade ≤
  saldo_total`).

### Grupos e cobertura — números finais

| Grupo | 2ª (antes) | 3ª (depois) |
|---|---:|---:|
| Medicamento identificado | 15.231 | **14.875** (R$ 40,31 bi) |
| Medicamento sem identificação | 706 | **956** (R$ 7,36 bi) |
| Não medicamento | 68.738 | **68.824** (R$ 40,47 bi) |
| A revisar | 8.072 | **8.070** (R$ 12,27 bi) |
| Outros (nutrição/suplemento) | 261 | **283** (R$ 0,22 bi) |

| Status (2026) | 2ª (antes) | 3ª (depois) |
|---|---:|---:|
| coberto | 4 | **0** |
| coberto_apresentacao_diferente | 38 | **16** |
| apresentacao_nao_conferida | — | **9** |
| coberto_estado | 26 | **3** |
| saldo_nao_conferido | — | **2** |
| saldo_insuficiente | 94 | **133** |
| contrato_encerrado | 383 | **412** |
| vence_antes | 84 | **84** |
| sem_contrato | 5.265 | **5.236** |

| Status (2027) | 2ª (antes) | 3ª (depois) |
|---|---:|---:|
| coberto | 5 | **2** |
| apresentacao_nao_conferida | — | **2** |
| saldo_insuficiente | 17 | **32** |
| contrato_encerrado | 161 | **169** |
| vence_antes | 18 | **18** |
| sem_contrato | 2.411 | **2.406** |

- Linhas de cobertura: 8.524 (idênticas). Risco segue **6** (2 em 2026 + 4
  em 2027); planos agregados 101; não coletados 3.981.
- O deslocamento para `saldo_insuficiente`/`apresentacao_nao_conferida` é a
  regra nova: a forma ausente não afirma cobertura e o saldo é rateado entre
  todos os itens do mesmo item de contrato.

### Amostras da 3ª conferência

- `amostra_outros_10.csv`: 10 itens do grupo `outros` (AM 3, SC 4, BR/MA/RN 1).
- `amostra_cobertura_2026.csv`: 50 linhas; ≥5 por status (o que existe em
  2026; `coberto` não tem nenhuma linha em 2026), **7 com bloqueio judicial**
  e **14 com saldo compartilhado** (`n_itens_item ≥ 2`), com
  `saldo_disponivel`, `item_contrato` e `n_itens_item`.
- `amostra_medicamento_200.csv` e `amostra_excluidos_100.csv` foram
  atualizadas pela mesma execução; as linhas citadas foram conferidas no
  banco, sem necessidade de nova conferência manual (classificação aprovada).

## 4ª pré-conferência (28/10/2026) — saldo aprovado; 3 ajustes

### `coberto` de volta em 2026

- **Unidade:** `4SERX0,5ML` passou a ser lido como SERINGA (o `SER` seguido de
  `X` não casava), e SERINGA/SERINGA PRONTA/SERINGA PREENCHIDA/SER são a
  mesma unidade; FR/F/FA/FRASCO-AMPOLA/FR-AM já eram equivalentes.
- **Apresentação exata libera o saldo:** quando dose e forma são iguais dos
  dois lados, o saldo é comparável mesmo sem unidade reconhecida no contrato
  (a unidade é a apresentação).
- **49 TIRZEPATIDA** ("Seringa Pronta" 2,5 mg × 4SERX0,5ML, saldo 54) e
  **50 CEMIPLIMABE** (350 mg/7 mL, saldo 216) → **`coberto`**.
- `saldo_nao_conferido` é variante de cobertura: entrou no card **Coberto**
  (com a linha "inclui N com saldo não conferido"), não em card separado.
  A decisão de 29/10 (abaixo) moveu a variante para o card **Com contrato
  nosso** e deixou o **Coberto** puro.
- **Tabela dos 11 `coberto` de 2026 da 1ª rodada** (reconstrução com a lógica
  da 1ª rodada; a lista fecha em 11):

| # | Item | Contrato | Qtd | Status atual | Motivo | Consumo anterior |
|---:|---|---|---:|---|---|---|
| 6349 | CEMIPLIMABE | 172/2025 | 216 | coberto | coberto | — |
| 3601 | TERIPARATIDA | 585/2024 | 361 | saldo_insuficiente | quantidade | — |
| 4324 | INSULINA LISPRO 50/50 | 887/2025 | 72 | coberto_apresentacao_diferente | apresentação (protamina) | — |
| 4335 | INSULINA LISPRO 100 | 887/2025 | 15.076 | saldo_insuficiente | quantidade | #4324 72 |
| 6523 | INSULINA LISPRO REFIL | 887/2025 | 8.293 | saldo_insuficiente | quantidade | #4324 72 |
| 8399 | INSULINA LISPRO 25/75 | 887/2025 | 504 | coberto_apresentacao_diferente | apresentação (protamina) | #4324 72 |
| 11280 | INSULINA LISPRO FRASCO | 887/2025 | 2.041 | saldo_insuficiente | quantidade | #4324 72 · #8399 504 · #13086 108 · #13095 130 |
| 13086 | INSULINA 50/50 CANETA | 887/2025 | 108 | coberto_apresentacao_diferente | apresentação (protamina) | #4324 72 · #8399 504 |
| 13095 | INSULINA 25/75 CANETA | 887/2025 | 130 | coberto_apresentacao_diferente | apresentação (protamina) | #4324 72 · #8399 504 · #13086 108 |
| 4000 | ROTIGOTINA | 891/2025 | 336 | saldo_insuficiente | quantidade | — |
| 11602 | TIRZEPATIDA | 891/2025 | 48 | coberto | coberto | — |

- Só 3 dos 11 voltam a `coberto`: os outros 8 são insuficiente/apresentação
  pelas decisões já aprovadas nas rodadas anteriores (protamina, quantidade
  acima do saldo). A base 2026 tem **3 `coberto`**; a amostra inclui os 3.

### Concentração (mg/mL) × dose total (mg)

- `Apresentacao` ganhou `concentracao_mg_ml` e `volume_ml`.
  `X MG/ML` é concentração explícita; `CONCENTRAÇÃO: X` sem unidade só é
  concentração em **solução/suspensão injetável** (em pó liófilo, X é a dose
  total do frasco).
- **37 PACLITAXEL** (6 mg/mL × 100 mg sem volume) → `apresentacao_nao_conferida`
  (motivo `concentracao`), nunca divergente.
- **38 NIVOLUMABE** (10 mg/mL × 40 mg/4 mL) → mesma apresentação
  (`exato`; 40 ÷ 4 = 10) e `coberto`.
- **28 DURVALUMABE** (50 mg/mL × 500 mg/10 mL) → mesma apresentação (o status
  segue `vence_antes` pela vigência).

### Meio de cultura e serviço de nutrição

- `ÁGAR, PLACA, MEIO DE CULTURA, CALDO, SELETIVO, LISTERIA, SALMONELLA` →
  `nao_medicamento` (`texto:meio_cultura`), antes da nutrição.
- "NUTRIÇÃO PARENTERAL - PROCEDIMENTOS CLÍNICOS" → serviço
  (`texto:servico:PROCEDIMENTO`); não entra em `outros`.
- `amostra_outros_10.csv` regerada: 10 itens, sem as linhas de ágar/Listeria.

### Nome canônico no display

- `_universo` remove o sal do display: `SUCCINATO SODICO DE HIDROCORTISONA` →
  **HIDROCORTISONA** (cobertura 6). Nomes sem sal ficam como estão.

### Números da 4ª rodada

| Grupo | 3ª (antes) | 4ª (depois) |
|---|---:|---:|
| Medicamento identificado | 14.875 | **14.867** |
| Medicamento sem identificação | 956 | **956** |
| Não medicamento | 68.824 | **69.002** |
| A revisar | 8.070 | **7.919** |
| Outros (nutrição/suplemento) | 283 | **264** |

| Status (2026) | 3ª (antes) | 4ª (depois) |
|---|---:|---:|
| coberto | 0 | **3** |
| coberto_apresentacao_diferente | 16 | **13** |
| apresentacao_nao_conferida | 9 | **11** |
| coberto_estado | 3 | **3** |
| saldo_nao_conferido | 2 | **0** |
| saldo_insuficiente | 133 | **131** |
| contrato_encerrado | 412 | **414** |
| vence_antes | 84 | **84** |
| sem_contrato | 5.236 | **5.232** |

| Status (2027) | 3ª (antes) | 4ª (depois) |
|---|---:|---:|
| coberto | 2 | **2** |
| apresentacao_nao_conferida | 2 | **2** |
| saldo_insuficiente | 32 | **32** |
| contrato_encerrado | 169 | **169** |
| vence_antes | 18 | **18** |
| sem_contrato | 2.406 | **2.403** |

- Linhas de cobertura: 8.524 → **8.517**. Risco segue **6**; extras 5.356;
  conflitos PDM 21.
- `scripts/medicoes/auditar_cobertura_saldo.py`: **zero violações** (882 linhas com
  contrato; 5 multi-contrato conferidas pela soma).
- **Amostra `amostra_cobertura_2026.csv`**: 50 linhas, 3 `coberto` (todos os
  que existem em 2026), 5 por status disponível, 7 com bloqueio judicial e 15
  com saldo compartilhado. O mínimo de 5 `coberto` não existe na base de 2026
  sob as regras aprovadas; a decisão de 29/10 (abaixo) fixou a cota em
  `min(5, população)`.

## Decisão do Luiz (29/10/2026) — amostra e card "Com contrato nosso"

### Amostra sem forçar cobertura

- A cota de cada status é `min(5, população)`: em 2026 existem **3 `coberto`**
  e a amostra leva os **3**; nenhuma regra aprovada é afrouxada para encher
  amostra.
- Os 8 itens da 1ª rodada que não voltaram a `coberto` continuam como estão
  (protamina = outra apresentação; quantidade > saldo = insuficiente).
- `amostra_cobertura_2026.csv` regerada (50 linhas): `coberto` 3 de 3,
  `coberto_estado` 3 de 3, `coberto_apresentacao_diferente` 5 de 13,
  `apresentacao_nao_conferida` 5 de 11, `saldo_insuficiente` 5 de 131,
  `vence_antes` 5 de 84, `contrato_encerrado` 6 de 414 e `sem_contrato` 18 de
  5.232; **5 com bloqueio judicial** e **15 com saldo compartilhado**.
- `amostra_outros_10.csv` regerada (10 itens).

### Card "Com contrato nosso" (aba Cobertura)

- Soma das variantes: **coberto + coberto_apresentacao_diferente +
  coberto_estado (mesma raiz de CNPJ) + apresentacao_nao_conferida +
  saldo_nao_conferido**, sempre com contrato vigente na data desejada e
  `saldo_disponivel > 0`.
- **"Coberto" puro** continua sendo só `coberto` (mesma apresentação + saldo
  suficiente + órgão exato); não soma mais `saldo_nao_conferido`.
- `saldo_insuficiente`, `vence_antes` e `contrato_encerrado` ficam **fora**
  do card (têm card próprio).
- O filtro **"Só com contrato nosso"** usa o mesmo conjunto do card
  (`COM_CONTRATO` em `cruzamento.py`), não mais `status<>sem_contrato`.
- Quebra por variante exibida logo abaixo do card (contagem e valor).
- Contagens no `dados.db` (29/10/2026):

| Ano | Coberto | ~ outra apresentação | Estado (mesma raiz) | Apresentação não conferida | Saldo não conferido | **Card** |
|---|---:|---:|---:|---:|---:|---:|
| 2026 | 3 | 13 | 3 | 11 | 0 | **30 itens · R$ 555.139.944,21** |
| 2027 | 2 | 0 | 0 | 3 | 0 | **5 itens · R$ 3.865.142,00** |

- As 3 linhas `coberto_estado` de 2026 são todas `mesma_raiz_cnpj` (0
  `estado_nao_confirmado`).
- Recontagem após a reconstrução de 29/10 (coleta nova):

| Status | 2026 | 2027 |
|---|---:|---:|
| coberto | 3 | 2 |
| coberto_apresentacao_diferente | 13 | 0 |
| coberto_estado | 3 | 0 |
| apresentacao_nao_conferida | 11 | 3 |
| saldo_nao_conferido | 0 | 0 |
| saldo_insuficiente | 137 | 32 |
| vence_antes | 81 | 18 |
| contrato_encerrado | 413 | 168 |
| sem_contrato | 5.230 | 2.403 |

- Linhas de cobertura **8.517**; risco (contrato sem plano completo) **6**;
  plano agregado **106**; plano não coletado **4.053**.

### Correção encontrada na regeração

- A reconstrução falhava na PK de `dp_pca_sem_plano`: duas linhas do mesmo
  contrato/item/CNPJ/molécula com descrição diferente (lojas/regionais)
  colidiam. `_deduplicar_risco` mantém a de **maior saldo** — mesmo critério
  da dedup de contratos. A coleta nova (29/10) trouxe o caso.

### Validação

- Card = soma das variantes (teste
  `test_card_com_contrato_nosso_soma_variantes_e_filtro_usa_o_mesmo_conjunto`);
  o filtro devolve o mesmo conjunto; regressão da PK do risco. Suíte completa
  verde e `npm run build` verde.

## 5ª pré-conferência (29/10/2026) — saldo disponível e 4 menores

Os números desta seção substituem a recontagem da seção anterior (feita antes
destas correções).

### Erro bloqueante: quantidade > saldo_disponivel

- **Linha 37** (NIVOLUMABE "CONCENTRAÇÃO: 10", 30 FR, contrato 16504-10-2026,
  saldo 2): o total dos contratos comparáveis do órgão cobria (42), mas o item
  escolhido tinha só 2 → **`saldo_insuficiente`** (motivo `quantidade`).
- A checagem `quantidade <= saldo_disponivel` vale depois de QUALQUER decisão
  de apresentação e do rateio: `_rebaixar_saldo_indisponivel` rebaixa toda
  linha em `COM_CONTRATO` com unidade comparável (`saldo_conferido=1`).
- **Invariante novo** em `scripts/medicoes/auditar_cobertura_saldo.py`: nenhuma linha
  em COM_CONTRATO acima do `saldo_disponivel` do item — hoje **0**. Teste de
  regressão com o cenário 2 + 40 = 42 e quantidade 30.

### Menores

- **Linha 45** (ABEMACICLIBE "CONCENTRAÇÃO: 50" em COMPR × comprimido 50 mg):
  COMPRIMIDO/CAPSULA na unidade de fornecimento definem a forma → mesma
  apresentação. No banco, a linha 7273 (720, saldo 1011) → `coberto_estado`
  (mesma raiz), `apresentacao="exato"`; as outras ABEMACICLIBE também ficaram
  `exato` e caíram em `saldo_insuficiente` quando a quantidade passava do saldo
  do item.
- **Linha 3** (CEFTAZIDIMA/AVIBACTAM): o item já tinha as duas moléculas; o
  universo só conhecia AVIBACTAM (não há contrato de CEFTAZIDIMA). O display
  agora mantém a molécula do PDM/associação fora do universo →
  `CEFTAZIDIMA|AVIBACTAM`.
- **Linha 4** (MEROPENEM TRI-HIDRATADO): hidratos saem do display →
  **MEROPENEM**.
- **Outros linha 9** (reposição hidroeletrolítica): `ALIMENTACAO E REPOSICAO
  HIDROELETROLITICA` é medicamento (sem molécula); só nutrição parenteral
  completa (aminoácidos/lipídios) fica em `outros`. Item 11194 →
  `texto:reposicao_hidroeletrolitica`.

### Recontagem do card "Com contrato nosso"

| Ano | Coberto | ~ outra apresentação | Estado (mesma raiz) | Apresentação não conferida | Saldo não conferido | **Card** |
|---|---:|---:|---:|---:|---:|---:|
| 2026 | 2 | 13 | 4 | 10 | 0 | **29 itens · R$ 555.053.931,51** |
| 2027 | 2 | 0 | 0 | 3 | 0 | **5 itens · R$ 3.865.142,00** |

| Status | 2026 | 2027 |
|---|---:|---:|
| coberto | 2 | 2 |
| coberto_apresentacao_diferente | 13 | 0 |
| coberto_estado | 4 | 0 |
| apresentacao_nao_conferida | 10 | 3 |
| saldo_nao_conferido | 0 | 0 |
| saldo_insuficiente | 135 | 32 |
| vence_antes | 87 | 18 |
| contrato_encerrado | 411 | 169 |
| sem_contrato | 5.445 | 2.482 |

- Linhas de cobertura **8.813** (a reclassificação de soro/hidroeletrolítica
  trouxe itens que eram `outros` para o cruzamento); risco **6** (sem plano
  completo), agregado **106**, não coletado **4.053**; 4.165 linhas no risco.
- Auditoria de saldo: **zero violações** (8.813 linhas; 886 com contrato).
- Suíte completa verde.
- **Amostras não regeradas** (decisão do Luiz: menores sem regerar amostra);
  os arquivos em disco são os da 4ª rodada.

## Vínculo SC (29/10/2026)

- Gravado em `orgao_vinculos` (id 109): `cnpj_alvo=82951229000176` (Estado de
  SC, signatário dos bloqueios) → `tipo=uasg`, `valor=27` (UASG local do
  publicador), `ancora_cnpj=80673411000187` (Fundo Estadual de Saúde de SC),
  `status=aprovado`, `origem="decisão Luiz 29/10/2026"`, `uf=SC`, com a
  evidência dos 6 contratos (INVEGA 6MG, NEUPRO 8MG, OLUMIANT 2MG, BESREMI,
  IMBRUVICA, VERZENIOS).
- O contrato entra como nível **`estado`** (unidade não confirmada); vigência,
  apresentação e saldo seguem as regras normais.
- Antes × depois no PCA do Fundo SC (2026): **1.335 linhas, 11 mudaram** —
  todas `sem_contrato` → `vence_antes` (motivo `vigencia`): 9 PALIPERIDONA
  (contrato 12482-12-2025, vigência 04/03/2026 × data desejada 30/03/2026) e
  2 IBRUTINIBE (12678-12-2025, vigência 15/03/2026 × datas 30/03 e 17/12/2026).
- Nenhuma linha virou `coberto_estado`: nenhuma data desejada é anterior à
  vigência do respectivo bloqueio. ROTIGOTINA, ABEMACICLIBE e BARICITINIBE
  ficam nos status que já tinham (saldo/contrato encerrado).
- Card "Com contrato nosso" inalterado: 2026 **29 itens · R$ 555.053.931,51**;
  2027 **5 itens · R$ 3.865.142,00**. Risco 6, agregado 106, não coletado
  4.053 (4.165 linhas). Sem commit.

## Item E — PCA do Ceará no PNCP (29/10/2026)

- **Descrição do CE:** no PCA do Estado do Ceará o campo `descricao` vem
  nulo e o nome do item está em `classificacaoSuperiorNome`. `pca.item_de`
  passa a usar esse texto como **descrição** e deixa `classificacao_nome`
  **vazio** — ele é nome de item, não classe. Sem isso, regras de classe
  excluiriam, por exemplo, o anestésico odontológico (LIDOCAÍNA em tubete).
  A origem fica registrada no motivo: `descricao_de_classificacao_superior`.
- **Filtro de unidades:** `UNIDADE_SAUDE` passou a incluir `HOSP` (pega
  “HOSP. GERAL POLICIA MILITAR”) e `PENITENCI` (Secretaria da Administração
  Penitenciária).
- **Corte de 1.000:** unidade lida com `quantidade_fonte == 1000` gera
  `possivel_corte` e aviso "1.000 itens — possível corte na publicação". O
  aviso vale **só nas unidades efetivamente lidas** (depois do `so_saude`).
  `rel.completo` fica falso; `dp_pca_planos.completo=0`; a tela mostra
  “possível corte na publicação”. `atualizar_plano` ainda grava a data da
  atualização quando o único problema é corte (limitação da fonte, não falha
  da coleta).
- **Verificação real (29/10/2026, sem gravar):** 253 requisições, 375 s.
  CE 2026: 14 unidades de saúde lidas, 11.488 itens; **9 avisos de corte** —
  as 8 unidades que o Luiz citou (HEMOCE, H. São José, SESA, H. Albert Sabin,
  H. César Cals, H. Saúde Mental de Messejana, H. de Messejana, HGF) mais o
  **HOSP. GERAL POLÍCIA MILITAR** (1.000, incluído pelo `HOSP`); nenhuma
  unidade fora do filtro recebeu aviso. CE 2027: 13 unidades, 13.263 itens,
  **0 cortes**, plano completo. SESA: `codigoUnidade=240001`, `sequencialPca`
  **252**; item RITUXIMABE 1.400 mg → descrição pelo
  `classificacaoSuperiorNome`, classe vazia, molécula **RITUXIMABE**.
  LIDOCAÍNA odontológica: teste garante **medicamento**, nunca não-medicamento.
- **Ainda não há CE no `dados.db`:** a coleta real é o clique do Luiz depois
  desta entrega; a conferência pós-coleta é no banco/tela. Em 29/10, entre
  12:53 e 12:58, o banco recebeu uma coleta de **estado (PI)**
  (`dp_coletas`/`dp_compras`), não do plano: `dados_publicos_pca_ultima`
  segue **27/10**, `dp_pca_planos` tem os 20 planos antigos e nenhum CE. O
  botão do plano precisa ser executado de novo quando não houver coleta de
  estado rodando. Sem commit.
- `codigo_unidade` é campo de `UnidadePca` (memória), **não** coluna de
  `dp_pca_unidades`; não há migração. O teste
  `test_pca_unidades_banco_antigo_abre_sem_coluna_codigo_unidade` confirma
  banco antigo + `garantir_tabelas` idempotente.

## O que foi corrigido

### Termos genéricos, fracos, marca e negação

- `GENERICOS` ganhou `SUPERFICIE, ATIVADO, PLASMA, HUMANO(S), CONJUGADO,
  ANTIGENO, DENGUE, COAGULACAO, TA`.
- `Catalogo.achados_em` devolve `(termo, molécula)`; o classificador aplica:
  - **termo fraco** (`BICARBONATO, FIBRINOGENIO, ARGININA, GLUTAMINA,
    CLORETO, LACTATO...`) só com contexto farmacêutico (dose, forma, classe
    6505/PDM);
  - **marca** (`FRONTAL` → ALPRAZOLAM) só com contexto e palavra isolada;
    `ABERTURA FRONTAL`/`PAINEL FRONTAL` não casam;
  - **negação** (`SEM alfatirotropina`) não conta;
  - **serviço/diagnóstico antes da molécula**: `PROCEDIMENTO, EXAME, LOCACAO,
    KIT, REAGENTE, SEQUENCIAMENTO, GENOTIPAGEM, FICOERITRINA, CALIBRACAO,
    CONJUNTO DE DIAGNOSTICO, TESTE PARA DETERMINACAO, CLORETO DE ALUMINIO`.
- Radicais de sal que faltavam (`MALAT, MEGLUMIN, LACTAT, ETEXILAT,
  TARTARAT`) entraram em `molecula_norm.SAL_RADICAIS`; sal/ânion nunca é a
  molécula.
- **PDM vence o texto**: a molécula do PDM é somada às do texto; produto
  identificado fora da carteira fica em `moleculas_extras` (exibido na tela).
- **Fallback de texto** (sem PDM): `PRINCIPIO ATIVO`/`COMPOSICAO` e
  `NOME 10MG + NOME 20MG` — pega IOXAGLATO e EZETIMIBE.

### COMPOSIÇÃO não é sinal forte; veto ampliado

- `_FORTE_CLASSIF` sem `COMPOSICAO`; `CONCENTRACAO` só com unidade;
  `PRINCIPIO ATIVO` só com dose.
- Vetos acrescentados: ALIMENTO, BISCOITO, CESTA, ÁGUA MINERAL, GÁS, GLP,
  ARGAMASSA, TINTA, SABONETE, ESPONJA, CONDUTOR, LUBRIFICANTE, LIMA, BROCA,
  PAPEL, POLIURETANO, ESTERILIZAÇÃO, POLÍMERO, EMBALAGEM, PINCA,
  MICROSSERRA, BASE DE ÁGUA, LC-MS, INDICADOR QUÍMICO.
- **Álcool/antisséptico** (decisão 3): `ALCOOL/TEOR ALCOOLICO/ALCOOLICO/
  ANTISSEPTICO` → `nao_medicamento` (saneante/antisséptico), mesmo com
  PDM/classe 6505, checado antes do sinal forte.

### Classe de 3 dígitos

- Grupo 64 só com classe de **4 dígitos**; `643` não confirma mais
  ("FORNECIMENTO PASSAGEM RODOVIÁRIA" → não medicamento).

### Moléculas certas (pré-conferência)

| Amostra | Antes | Depois |
|---:|---|---|
| 15 | MEGLUMINA | **IOXAGLATO** (`moleculas_extras`) |
| 73 | DABIGATRANA + ETEXILATO | **DABIGATRANA** |
| 82 | MALATO | **SUNITINIBE** |
| 116 | LACTATO | **RINGER** (`extras`) |
| 159 | TIMOLOL | **BRIMONIDINA + TIMOLOL** |
| 179 | SINVASTATINA | **SINVASTATINA + EZETIMIBE** (`extras`) |

### Grupo "outros" (decisão 2)

- `NUTRICAO ENTERAL/PARENTERAL`, `SUPLEMENTO ALIMENTAR`, `PROBIOTICO` e
  combinações de nutrientes → grupo **`outros`** ("Outros
  (nutrição/suplemento)"). Nutrientes não são molécula; fora dos totais de
  medicamento e da cobertura, com total próprio no resumo e filtro na tela.

### Status da cobertura (decisão 1 e causa 5)

- **`contrato_encerrado`** (novo): vigência < 01/01 do ano do plano —
  histórico, não “vence antes”.
- **Data desejada no passado**: a referência de vigência é a data desejada
  (não `vence_antes`); o saldo continua valendo.
- **Equivalência de unidade** para a conta de saldo: `CAPS=CAPSULA=COMPR`,
  `PEÇA=ADESIVO`, `FRASCO/AMPOLA=FA`; a embalagem não bloqueia a conta.
  `coberto_estado` e bloqueio judicial aplicam as mesmas regras de
  apresentação e saldo.
- **Saldo 0 nunca é “coberto”**. (Na 1ª rodada a apresentação divergente
  vinha antes do saldo; a 2ª inverteu — ver “Cobertura — saldo, apresentação
  e unidades”.)
- **Bloqueio judicial conta como contrato** (modalidade visível/filtrável).

### Descrição vazia

- Sem descrição e sem PDM/código de catálogo → **`a_revisar`** (mesmo com
  classe 6505 informada pelo órgão).

## 2ª pré-conferência (28/10/2026)

### Grupo e molécula

- **Conflito catálogo × descrição** → `a_revisar` com
  `regra="conflito:catalogo_descricao"`: descrição de material/dispositivo
  (cânula, creme dental, sonda, cateter, luva, pinça, equipo, seringa) com
  código/classe de medicamento nunca vira remédio (linhas 23, 186 e 187).
  O item 114928 do CATMAT é inconsistente **na fonte**
  (`nomePdm=NORELGESTROMINA`, `descricaoItem="NORELGESTROMINA, NOME:
  NOREPINEFRINA"`); o loader gravou a resposta como veio. 5 itens na base.
- **Diagnóstico/laboratório** antes da molécula: `APRESENTACAO: TESTE`,
  `METODO:`, `TIPO DE ANALISE`, `IMUNOHISTOQUIMICA`, `MONOCLONAL DE
  CAMUNDONGO/COELHO`, `N DISCOS`, `FITA PARA LABORATORIO`, `ESTERILIZACAO`,
  `INDICADOR`; `GENERICOS` += `NEISSERIA, HAEMOPHILUS, COELHO, CAMUNDONGO,
  PEROXIDO, RESPIRATORIO, TENSOATIVOS, IONICO, VITAMINAS, FLUORETO`.
- **Antisséptico** checa descrição **e nome do PDM** (`CLOREXIDINA,
  IODOPOVIDONA, PVPI, DEGERMANTE, TINTURA, ALCOOLIC*`) antes do sinal forte.
- **Marca** (`FRONTAL`) só vale com contexto farmacêutico (MG/MCG/UI/ML);
  percentual de composição de tecido não conta.
- **Odontológico**: `ODONTOLOGIC\w*` (corrige o `\b` que não casava
  "ODONTOLÓGICO"), `ALGINATO`, `HEMOSTATICO`, `FLUORETO`, `CREME DENTAL`; o
  material só age depois da carteira (MEPIVACAÍNA continua remédio).
- **Decisões do Luiz**: fórmula infantil/nutrientes, L-CARNITINA e solução
  dialítica CPHD → **`outros`**; `USO VETERINARIO` → `nao_medicamento`
  (motivo `veterinario`); INDOCIANINA VERDE 5 MG AMPOLA é remédio.
- **`moleculas_extras` sem lixo**: stoplist de embalagem (FRASCO, AMPOLA,
  TUBETE, BISNAGA, CAIXA, ENVELOPE), rótulo (INDICAÇÃO, CONTENDO,
  APRESENTAÇÃO), seção (PRODUTOS, QUÍMICOS, PREPARAÇÕES, AMINOÁCIDOS,
  DIALÍTICAS...) e forma/material (SUSPENSÃO, INALAÇÃO, PLÁSTICO, DISCO,
  FORMATO, LIOFILO, FARMACEUTICA, AEROGADOR...). `COLESTIRAMINA` é resina em
  "DICLOFENACO DE COLESTIRAMINA" (a molécula é DICLOFENACO), mas continua
  medicamento quando aparece sozinha (`molecula_norm.MOLECULAS_SAL`).

### Cobertura — saldo, apresentação e unidades

- **Saldo 0 nunca é coberto**, em nenhuma variante: a conta de saldo vem
  **antes** da apresentação e do vínculo de estado; a apresentação divergente
  fica no campo `apresentacao`/motivo, não salva o status (30, 34, 43, 45).
- **Saldo 0 sem unidade comparável** também é `saldo_insuficiente/sem_saldo`:
  zero é zero em qualquer unidade.
- **Unidade**: `PEÇA = ADESIVO = CANETA = REFIL` e `KIT/PEN KIT` resolve a
  forma interna (PEN → caneta); `FRASCO/AMPOLA/FA` já eram equivalentes
  (46 TERIPARATIDA 290×361, 50 INSULINA 1.384×15.076, 32 NIVOLUMABE 2×39.239
  → `saldo_insuficiente/quantidade`).
- **Saldo compartilhado por contrato**: pós-passo em `reconstruir` agrupa as
  linhas por `(cnpj_contrato, contrato)`, consome na ordem da data desejada e
  grava `saldo_disponivel`; o item que não cabe vira `saldo_insuficiente` e
  **não** reserva o saldo dos menores (a tela não representa cobertura
  parcial). Contrato 887/2025: 47 (72) e 48 (130) ficam cobertos com a
  ressalva; 50 (15.076) vira insuficiente.
- **Protamina**: `A.Apresentacao` ganhou `protamina`; mistura 50/50 ou 25/75
  diverge da insulina lispro simples mesmo sem dose em MG dos dois lados
  (47 e 48).
- **Mesma raiz de CNPJ** (Ministério × filial): motivo `mesma_raiz_cnpj`
  ("mesma raiz de CNPJ, unidade não confirmada"); o status segue
  `coberto_estado`.

## Grupos — antes × depois (1ª e 2ª)

| Grupo | Antes | 1ª | 2ª (final) |
|---|---:|---:|---:|
| Medicamento identificado | 17.007 | 15.432 | **15.231** (R$ 46,76 bi) |
| Medicamento sem identificação | 4.361 | 1.176 | **706** (R$ 0,99 bi) |
| Não medicamento | 66.836 | 68.537 | **68.738** (R$ 40,45 bi) |
| A revisar | 4.804 | 7.670 | **8.072** (R$ 12,22 bi) |
| Outros (nutrição/suplemento) | — | 193 | **261** (R$ 0,21 bi) |

A 2ª rodada devolveu 201 itens de "medicamento" para não medicamento
(diagnóstico, antisséptico, odontológico, conflito) e identificou 470 itens
que estavam em "sem molécula" (extras e PDM). "A revisar" subiu 402: itens que
perderam o sinal forte de `COMPOSICAO`/`PRINCIPIO ATIVO` sem unidade
farmacêutica e não têm PDM/molécula; ficam visíveis, fora dos totais, com a
regra/motivo na linha.

## Cobertura e risco — 1ª e 2ª pré-conferências

| Medida | Antes | 1ª | 2ª (final) |
|---|---:|---:|---:|
| Linhas de cobertura | 3.973 | 8.636 | **8.524** |
| Risco (plano completo) | 13 | 6 | **6** (2 em 2026 + 4 em 2027) |
| Bloqueio judicial (2026) | — | 80 linhas | **80 linhas** |

Status 2026 — 1ª → **2ª**: sem_contrato 5.395 → **5.265** ·
contrato_encerrado 388 → **383** · vence_antes 85 → **84** ·
saldo_insuficiente 48 → **94** · coberto_apresentacao_diferente 46 → **38** ·
coberto_estado 10 → **26** · coberto 11 → **4**.

Status 2027 — 1ª → **2ª**: sem_contrato 2.457 → **2.411** ·
contrato_encerrado 162 → **161** · vence_antes 11 → **18** ·
saldo_insuficiente 9 → **17** · coberto 6 → **5** · apresentacao 6 → **8** ·
coberto_estado 2 → **10**.

O saldo insuficiente quase dobrou porque a conta de saldo passou a valer
antes da apresentação/estado e a ratear o saldo compartilhado; as linhas que
"sumiram" de coberto/apresentação viraram insuficiente, não oportunidade.

## Desempenho

- p50 da tela do plano: **0,67 s** (Todos 2026) e **0,50 s** (BR 2026) na
  medição final da 2ª rodada (antes 0,60/0,47 s; a diferença é ruído da
  máquina, o caminho de consulta não mudou).
- O cálculo das moléculas foi limitado às 200 maiores por valor (a tela mostra
  200); era o gargalo (~0,5 s).
- Reclassificação completa (93.008 itens): **24 s**. Reconstrução do
  cruzamento: **2,4 s**.

## Catálogo (carga concluída) e incremento

- 14.037 códigos relevantes medidos; **6.247 itens + 1.958 PDMs** gravados
  (1.197 chamadas, 166,59 MB, 38 min, HTTP 200).
- Carga só das classes de interesse; item com código ausente **nunca** é
  excluído por isso (cai no texto/a revisar) — `nao_medicamento` com regra de
  catálogo e código ausente = **0**.
- `dp_catalogo_classe` registra as 296 classes varridas; a próxima carga não
  rebaixa classe. Com ≤ 600 códigos novos consulta por código; ausência fica
  registrada (`consultado_em`). Teste: carga seguinte = **0 chamadas/0 MB**.
  Restam 7.580 códigos fora das classes (ex.: códigos internos da SC); para
  retentar: `--por-codigo --limite-codigos N`.

## Amostras regeradas (para a 2ª conferência)

- `amostra_medicamento_200.csv`: 200 itens (182 `medicamento`, 18
  `medicamento_sem_molecula`); UF: BR 88, AM 39, SC 34, RN 16, MA 12,
  **MT 5, AC 3, PB 3** (as três têm menos de 10 itens de medicamento na
  população após a classificação).
- `amostra_excluidos_100.csv`: 100 não medicamentos; mínimo de 10 por UF com
  itens (AC não tem itens `nao_medicamento`).
- `amostra_outros_5.csv`: 5 do grupo “outros” (AM 2, BR 1, MA 1, PB 1).
- `amostra_cobertura_2026.csv`: 50 linhas, **≥5 por status** e **5 com
  BLOQUEIO JUDICIAL**; inclui a coluna nova `saldo_disponivel` para conferir
  o saldo compartilhado.
- Todas têm `moleculas_extras` e `conferido_luiz` em branco.

## Testes

- Suíte completa verde; `npm run build` verde (28/10/2026).
- 1ª rodada: descrições reais de genéricos/marca/negação, serviço/diagnóstico,
  composição/vetos, classe 643, álcool, outros, descrição vazia e as 6
  moléculas corrigidas.
- 2ª rodada: cada linha citada — conflito catálogo×descrição (23, 186, 187),
  diagnóstico (30, 41, 42, 96, 179, 185), antisséptico (21, 79, 106), marca
  (56), odontológico (130–132), outras decisões (4, 87, 155, 156), extras
  limpos (7, 108, 112, 115, 133, 152, 153, 195), DICLOFENACO DE
  COLESTIRAMINA e COLESTIRAMINA sozinha.
- 3ª rodada: whitelist das extras (115, 122, 200, 41, 80, 88, 91, 92, 106),
  conflito PDM × descrição (linha 10), sais em moléculas (21, 70, 79),
  GOSERELINA → GOSSERRELINA, SORO FETAL, gel de flúor, fitoesteróis,
  equipo de nutrição e hemodiálise; cobertura: rateio por item, 90081/2025,
  887/2025, 183/2025, apresentação pela unidade, não conferida, saldo não
  conferido e invariante de saldo por item.
- Cobertura: saldo 0 antes de apresentação/estado, PEÇA=CANETA=REFIL,
  PEN KIT, protamina, saldo compartilhado com `saldo_disponivel`, mesma raiz
  de CNPJ, contrato encerrado, data passada sem `vence_antes`, CAPS/COMPR/
  PEÇA-ADESIVO, coberto_estado com unidade não comprovada e bloqueio judicial.

## Pendências

- **Conferência do Luiz nas amostras regeradas em 29/10**
  (`amostra_outros_10.csv` e `amostra_cobertura_2026.csv`) antes de qualquer
  etapa 3.
- Etapa 3 (cobertura/risco finais e amostras conferidas) só depois do “pode”.
- Itens em “a revisar” (7.919), a maioria com `COMPOSICAO` sem PDM/molécula e
  os serviços sem descrição (AC); aparecem na tela com filtro próprio para
  revisão manual.
- `moleculas_extras`: 5.356 itens com alguma extra; todas dentro do whitelist
  — a cauda longa agora é de moléculas conhecidas, não de adjetivo de
  descrição.
- PDM da fonte contraditório (AC): o campo `pdmDescricao` não é gravado hoje;
  a varredura completa fica para a próxima coleta.
