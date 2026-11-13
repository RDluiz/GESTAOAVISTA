# Relatório Fase 0 + Complemento Fase 0.9: Fontes Externas e Medições Locais
**Projeto:** RESERVA_WEB / GESTÃO À VISTA (Oncoprod)  
**Data da Medição:** 12/11/2026  
**Ambiente de Execução:** Conexão direta em modo estrito somente-leitura (`file:dados.db?mode=ro&immutable=1`, `pragma temp_store=MEMORY`), sem `DatabaseManager` nem criação de arquivos `-wal`/`-shm`. O `mtime` de `dados.db` permaneceu inalterado (`1794510663.9849038`). Todos os downloads e scripts foram executados em `%LOCALAPPDATA%\Temp\`. A importação de `services.molecula_norm` gravou linha de inicialização de log em `logs/`.

---

## Tabela de Viabilidade Final (Etapas 1 a 6)

| Etapa | Escopo Real | Parecer | Justificativa / Ressalva Técnica |
|---|---|---|---|
| **Etapa 1** | **CMED por EAN** (régua de preço e alerta de PMVG) | **Viável** | CSV da Anvisa (`TA_PRECO_MEDICAMENTO_GOV.csv`, 17,8 MB, 74 colunas, 26.635 linhas) baixado em 12,3s. Cobertura combinada (EAN ou RMS) de **98,0%** (15.345 de 15.663 itens ativos). Regra caixa × unidade comprovada em escala (`N = 15.404`), porém exige atenção ao fato de que **28,85%** dos `preco_fabrica` no checklist já vêm com CAP/desoneração (~0,78× PF) e **67,7%** das sessões são anteriores a 31/03/2026. |
| **Etapa 2** | **Ganhos × Perdas** (margens e concorrentes) | **Viável** | Totalmente interna sobre `kpi_proposta`, `kpi_vinculos` e `kpi_checklist`. Com a regra unitária correta (`preco_fabrica / qtde_caixa`), a mediana de desconto sobre PF nos perdidos (`N = 2.785`) passa de `26% × 53%` para **21,70% (nós) × 61,92% (concorrente)**. |
| **Etapa 3** | **Revanche / Próximo Edital** | **Viável com ressalva** | O cruzamento com `pncp_oportunidades` abertas hoje encontra **216 perdidos** e **62 fracassados** distintos usando `orgao_vinculos` e `molecula_norm`. *Ressalva:* endpoints ARP `3_` e `5_` (~54s), `4_` (timeout) e PNCP `/v1/atas` (timeout estadual e sem fornecedor) são inviáveis para tela; a Etapa 3 segue sem consulta de saldo de ata. |
| **Etapa 4** | **Ficha do Concorrente** | **Viável com ressalva** | O endpoint `3_consultarResultadoItensContratacoes_PNCP_14133` responde rápido por filial (Oncoprod: **1.278** itens em 7 filiais; Oncoexo: **660** itens em 5 filiais), mas **não aceita raiz de 8 dígitos** (retorna 0). Para obter a descrição/molécula do item, `2_consultarItensContratacoes_PNCP_14133` é inviável (timeout de 45s por órgão); a alternativa viável é consultar o **PNCP oficial** por item (**0,18s/chamada**, 100% com descrição, 60% com molécula via `molecula_norm`, 0% CATMAT). Segue sem CEIS/CNEP aguardando decisão sobre a chave de API. |
| **Etapa 5** | **Marca Judicial (`acao_judic`) em Contratos e CMM** | **Viável** | Escopo interno: levar `acao_judic = 's'` do `kpi_checklist` para os contratos ligados em `kpi_vinculos` e marcar "Judicial" em Contratos e na aba CMM. Existem **8.282** itens ativos com `acao_judic = 's'`, dos quais **3.341** têm contrato ligado, cobrindo **1.869 contratos distintos** (**563 vigentes** em 12/11/2026). |
| **Etapa 6** | **Completar Resultados Pendentes** | **Viável com ressalva** | A comparação controlada dos mesmos 50 itens mostrou que o aparente ganho de 17 itens do Medicamentos Transparentes vinha de um **falso positivo** (o endpoint `/item-homologado/{pncp}` não filtra por `numero_item` e devolvia outro item da compra, ex: item 2 em vez de item 28). Para o item exato, o **PNCP oficial** (`/orgaos/{cnpj}/compras/{ano}/{seq}/itens/{n}/resultados`) é a fonte autoritativa; nos 50 itens sem fornecedor da amostra, o PNCP retornou `HTTP 204` porque aqueles itens específicos não têm resultado homologado publicado. **Decisão:** Etapa 6 passa a ser **reconsultar o PNCP oficial** por item; Medicamentos Transparentes fica apenas como reserva. |

---

## 1. Regra Caixa × Unidade Provada em Escala (`N` completo)

Ligação sem produto cartesiano via `kpi_vinculos` (`v.chave = kpi_checklist.chave` e `v.chave_proposta = kpi_proposta.chave`), resultando em **15.724** pares ativos vinculados.

### 1a) `checklist.preco_fabrica ÷ PF CMED` (N = 15.404 com EAN/RMS casado e PF > 0)
- **Na alíquota de ICMS do próprio item (`checklist.icms`):**
  - **Entre 0,85 e 1,15 (CAIXA):** **10.948 itens (71,07%)**
  - **Perto de `1 / qtde_caixa` (UNIDADE):** **12 itens (0,08%)**
  - **Nenhum dos dois:** **4.444 itens (28,85%)**
- **Contra `PF Sem Impostos` (N = 15.404):**
  - Entre 0,85 e 1,15: **4.374 (28,40%)** | Perto de `1/qtde_caixa`: **8 (0,05%)** | Nenhum dos dois: **11.022 (71,55%)**.
  - *Conclusão:* `preco_fabrica` do checklist está **em caixa comercial com ICMS da UF** (não Sem Impostos). Nos 28,85% fora da faixa 0,85–1,15, o motivo predominante (visível nos exemplos abaixo) é o `preco_fabrica` do checklist já trazer desconto **CAP (~0,78× PF)** ou divergência de embalagem/apresentação.

**15 Exemplos reais de "nenhum dos dois" (1a):**
1. `24675|1|4147` — `SELOPRESS 100 12,5MG C 30 COMP` | ICMS 20% | `qtde_caixa=30` | `pf_chk=42,01` ÷ `pf_cmed=108,59` = **0,3869** (`RMS_FULL`)
2. `24687|57|4445` — `REMSIMA 10MG ML C 1AMP 10ML` | ICMS 18% | `qtde_caixa=1` | `pf_chk=5.494,93` ÷ `pf_cmed=3.370,94` = **1,6301** (`EAN`)
3. `24687|58|4445` — `REMSIMA 10MG ML C 1AMP 10ML` | ICMS 18% | `qtde_caixa=1` | `pf_chk=5.494,93` ÷ `pf_cmed=3.370,94` = **1,6301** (`EAN`)
4. `24732|26|1530` — `ZOLADEX 10.8MG - INT` | ICMS 19% | `qtde_caixa=1` | `pf_chk=1.777,89` ÷ `pf_cmed=2.683,48` = **0,6625** (`RMS_FULL`)
5. `24765|3|3604` — `METALYSE 50MG PO LIOF INJFA` | ICMS 20% | `qtde_caixa=1` | `pf_chk=8.067,93` ÷ `pf_cmed=10.591,15` = **0,7618** (`EAN`, fator CAP)
6. `24765|4|3604` — `METALYSE 50MG PO LIOF INJFA` | ICMS 20% | `qtde_caixa=1` | `pf_chk=8.067,93` ÷ `pf_cmed=10.591,15` = **0,7618** (`EAN`, fator CAP)
7. `24765|1|634` — `METALYSE 40MG AMP+SER 8ML` | ICMS 20% | `qtde_caixa=1` | `pf_chk=6.528,13` ÷ `pf_cmed=8.569,78` = **0,7618** (`EAN`, fator CAP)
8. `24765|5|634` — `METALYSE 40MG AMP+SER 8ML` | ICMS 20% | `qtde_caixa=1` | `pf_chk=6.528,13` ÷ `pf_cmed=8.569,78` = **0,7618** (`EAN`, fator CAP)
9. `24801|1|115220` — `ICLUSIG 45MG C 30 COMP` | ICMS 17% | `qtde_caixa=30` | `pf_chk=2.842,65` ÷ `pf_cmed=33.741,45` = **0,0842** (`EAN`)
10. `24813|5|114117` — `IMBRUVICA 140MG C 30 COMP REV` | ICMS 17% | `qtde_caixa=30` | `pf_chk=13.992,17` ÷ `pf_cmed=17.747,35` = **0,7884** (`EAN`, fator CAP)
11. `24816|1|3604` — `METALYSE 50MG PO LIOF INJFA` | ICMS 20% | `qtde_caixa=1` | `pf_chk=8.067,93` ÷ `pf_cmed=10.591,15` = **0,7618** (`EAN`, fator CAP)
12. `24818|50|879` — `NAVELBINE 30 MG CX C 1 CAPS.` | ICMS 19% | `qtde_caixa=1` | `pf_chk=2.890,23` ÷ `pf_cmed=303,75` = **9,5152** (`EAN`, caixa c/ 10 vs 1)
13. `24818|51|879` — `NAVELBINE 30 MG CX C 1 CAPS.` | ICMS 19% | `qtde_caixa=1` | `pf_chk=2.890,23` ÷ `pf_cmed=303,75` = **9,5152** (`EAN`, caixa c/ 10 vs 1)
14. `24868|1|111611` — `TRUXIMA 500MG SOL DIL 1FR 50ML` | ICMS 17% | `qtde_caixa=1` | `pf_chk=9.215,33` ÷ `pf_cmed=11.660,13` = **0,7903** (`EAN`, fator CAP)
15. `24868|2|111610` — `TRUXIMA 100MG SOL DIL 2FR 10ML` | ICMS 17% | `qtde_caixa=2` | `pf_chk=3.691,71` ÷ `pf_cmed=4.671,11` = **0,7903** (`EAN`, fator CAP)

### 1b) `(proposta.valor_unit × qtde_caixa) ÷ PMVG CMED` (N = 15.406)
- **Entre 0,85 e 1,15 (proposta em unidade × caixa ~ PMVG caixa):** **7.260 itens (47,12%)**
- **Perto de `qtde_caixa` (proposta digitada em caixa em vez de unidade):** **16 itens (0,10%)**
- **Nenhum dos dois (propostas com desconto >15% abaixo do PMVG):** **8.130 itens (52,77%)**
- **Acima do teto (`razão > 1,00` contra PMVG):** **2.833 itens (18,39%)** *(nota: inclui itens sem obrigatoriedade de CAP onde o teto legal é o PF e não o PMVG, além de sessões anteriores ao reajuste CMED de 31/03/2026).*

### 1c) `valor_final ≡ valor_unit` em `kpi_proposta` (N = 15.663 linhas ativas)
- **Iguais (`|valor_final - valor_unit| < 0,01`):** **499 linhas (3,19%)**
- **Diferem com `valor_final == 0 / NULL`:** **10.111 linhas (64,55%)** (itens onde não houve registro de lance final em `valor_final`)
- **Diferem com `valor_final > 0`:** **5.053 linhas (32,26%)** (houve redução/ajuste entre o preço unitário inicial e o lance final)

**10 Exemplos reais que diferem (`valor_final > 0`):**
1. `8272|18|318` (`GLYPRESSIN 1 MG`, Perdido): `valor_unit=393,90` | `valor_final=365,00`
2. `8318|1|33` (`SUTENT 50 MG C 28 CAP`, Perdido): `valor_unit=890,23` | `valor_final=71,22`
3. `8322|10|4128` (`SANDOSTATIN LAR 20MG`, Ganho): `valor_unit=5.272,99` | `valor_final=5.273,00`
4. `8322|11|4129` (`SANDOSTATIN LAR 30MG`, Ganho): `valor_unit=7.118,49` | `valor_final=7.118,50`
5. `8329|4|1990` (`SYMBICORT TURB 6 200MCG`, Fracassado): `valor_unit=112,15` | `valor_final=100,77`
6. `8381|62|1264` (`VENVANSE 30MG C 28`, Ganho): `valor_unit=286,44` | `valor_final=286,71`
7. `8381|63|1265` (`VENVANSE 50MG C 28`, Ganho): `valor_unit=347,48` | `valor_final=347,68`
8. `8381|64|1274` (`VENVANSE 70MG C 28`, Ganho): `valor_unit=347,48` | `valor_final=347,68`
9. `8451|3|111731` (`MENOPUR 75UI C 5 AMP`, Perdido): `valor_unit=157,00` | `valor_final=153,20`
10. `8453|93|566` (`DYSPORT 500 UI`, Perdido): `valor_unit=1.551,25` | `valor_final=1.515,82`

### 1d) Medida Refeita: Desconto sobre Preço de Fábrica Unitário (Perdidos com `valor_final_conc > 0`)
- **Regra aplicada:** `pf_unit = checklist.preco_fabrica / checklist.qtde_caixa`; `nosso_preco = valor_final` (se `> 0`, senão `valor_unit`); `conc_preco = valor_final_conc`.
- **Antes (11/11):** Nós **26%** × Vencedor **53%** (mediana).
- **Agora (itens com CMED casado, N = 2.680):** Nós **21,65%** × Vencedor **61,38%** (mediana).
- **Agora (todos os perdidos vinculados com `valor_final_conc > 0`, N = 2.785):** Nós **21,70%** × Vencedor **61,92%** (mediana).

---

## 2. CNPJ de Fornecedor: Todas as Filiais (`3_consultarResultadoItensContratacoes_PNCP_14133`)

Período consultado: `2026-01-01` a `2026-11-12` (`tamanhoPagina=500`).
- **Teste com raiz de 8 dígitos (`niFornecedor=04307650` e `08958628`):** HTTP 200, **`totalRegistros = 0`**. A API **não aceita raiz de 8 dígitos**; exige consulta por CNPJ completo de 14 dígitos.

### Oncoprod (`04307650`) — 7 CNPJs encontrados em `dp_licitacao_itens` e `pncp_cruzamentos`
| Filial CNPJ | HTTP | Tempo | `totalRegistros` |
|---|---|---|---|
| `04307650001298` | 200 | 21,77s | 449 |
| `04307650001530` | 200 | 1,69s | 0 |
| `04307650002260` | 200 | 3,05s | 58 |
| `04307650002502` | 200 | 8,39s | 424 |
| `04307650002693` | 200 | 3,00s | 133 |
| `04307650002855` | 200 | 2,90s | 168 |
| `04307650003312` | 200 | 0,65s | 46 |
| **Total da raiz Oncoprod** | — | — | **1.278** |

### Oncoexo (`08958628`) — 5 CNPJs encontrados em `dp_licitacao_itens` e `pncp_cruzamentos`
| Filial CNPJ | HTTP | Tempo | `totalRegistros` |
|---|---|---|---|
| `08958628000106` | 200 | 0,92s | 123 |
| `08958628000297` | 200 | 3,45s | 367 |
| `08958628000378` | 200 | 3,15s | 157 |
| `08958628000459` | 200 | 0,74s | 9 |
| `08958628000610` | 200 | 0,30s | 4 |
| **Total da raiz Oncoexo** | — | — | **660** |

---

## 3. Ficha do Concorrente: Órgão, Molécula e CATMAT (Itens da Oncoexo)

Nos **660** itens retornados para a raiz Oncoexo no `3_consultarResultadoItensContratacoes_PNCP_14133`:
- **(a) CNPJ do órgão (14 primeiros dígitos de `numeroControlePNCPCompra`):** **660/660 (100,0%)** válidos.
- **(c1) Tentativa com `2_consultarItensContratacoes_PNCP_14133` (Compras.gov.br):** O endpoint não aceita filtro por `numeroControlePNCPCompra` nem `idCompra`; exige janela de `dataInclusaoPncp` + `orgaoEntidadeCnpj`. Em 8 grupos consultados (janela 180 dias), **6 deram timeout em 45s** e 2 responderam em 32,8s e 40,0s (**média 42,99s/chamada**, retornando 9.534 e 1.609 itens), resultando em **0/19 (0,0%)** casado na página 1. *Inviável para uso interativo.*
- **(b e c2) Alternativa medida — PNCP Oficial por item** (`/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens/{numeroItemPncp}`, amostra de 25 itens da Oncoexo):
  - **Tempo médio por chamada:** **0,18s/chamada** (25/25 HTTP 200).
  - **Descrição do item retornada (`descricao`):** **25/25 (100,0%)**.
  - **Molécula identificada via `services/molecula_norm.py`:** **15/25 (60,0%)** (os 40% restantes possuem descrição genérica no PNCP como *"Insulina"* sem subtipo ou nome comercial sem princípio ativo).
  - **CATMAT (`catalogoCodigoItem` no PNCP):** **0/25 (0,0%)** (campo veio `null` na amostra do PNCP).

---

## 4. Etapa 6: PNCP Oficial vs Medicamentos Transparentes (Mesmos 50 Itens)

Foram consultados exatamente os mesmos 50 itens distintos de `pncp_cruzamentos` (`cnpj_fornecedor` vazio, `data_referencia >= 2025-01-01`) nas duas APIs:
- **PNCP Oficial:** `https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}/itens/{numero_item}/resultados`
- **Medicamentos Transparentes (MT):** `https://medicamentos-api.transparencia.org.br/item-homologado/{numero_controle_pncp}`

### Matriz de Resolução (N = 50)
| | Resolvido no PNCP Oficial | Não resolvido no PNCP Oficial |
|---|---|---|
| **Resolvido no MT** | **0** | **17** *(falso positivo — ver abaixo)* |
| **Não resolvido no MT** | **0** | **33** |

- **O que cada fonte respondeu nos vazios:**
  - **PNCP Oficial (50/50):** `HTTP 204 No Content` (corpo vazio) para todos os 50 itens específicos (`numero_item`).
  - **MT (33/50):** `HTTP 200` com `{"response": null}`.
- **Por que o MT deu 17 positivos onde o PNCP deu 204?** O endpoint `/item-homologado/{numero_controle_pncp}` do MT **não aceita `numero_item`** e devolve um outro item homologado da mesma licitação. Exemplo real verificado: para `05461142000170-1-000106/2026` (cujo item em `pncp_cruzamentos` é o **item 28**), o MT devolveu o **item 2** (`ni_fornecedor = 21681325000157`). Ao consultar o **item 2** no PNCP oficial (`/itens/2/resultados`), o PNCP oficial também retornou **`HTTP 200`** com o mesmo fornecedor (`21681325000157`) e `dataInclusao = 2026-09-25`.
- **Origem da data da base do MT:** Na amostra real (`mt_amostra_50.json`), o campo `data_insercao` dos registros varia de `2026-01-16` até **`2026-11-04`** (e `available-values` lista os meses `1` a `12` de `2026`). A referência anterior `08/11/2026` foi corrigida para **`04/11/2026`**, que é a `data_insercao` máxima observada nos dados.
- **Conclusão para a Etapa 6:** O PNCP oficial tem o resultado exato por `numero_item`; quando retorna `204` é porque aquele item específico não tem resultado homologado publicado. A Etapa 6 passa a ser **reconsultar o PNCP oficial**, mantendo o Medicamentos Transparentes apenas como reserva.

---

## 5. Tabela do `0.4` em Unidade Única (Itens Distintos do KPI por `chave`)

Para eliminar mistura de unidades, todas as contagens abaixo usam **itens distintos do KPI (`kpi_proposta.chave`)**:
- **Base atual (`dados.db`):** Total = **15.663** | Cotadas = **14.085** | Perdidos = **3.279** | Fracassados = **1.222** | Perdidos sem concorrente = **494**.
- **Normalização canônica:** `base_lista(norm(m))` de `services/molecula_norm.py` (chamando `norm()` antes para remover acentos antes da tokenização).

| Indicador (sempre em itens distintos `chave`) | Antes (11/11) | Base Atual — 1ª Palavra | Base Atual — `molecula_norm` (Só CNPJ) | Base Atual — `molecula_norm` (Com `orgao_vinculos`) |
|---|---|---|---|---|
| **Revanche: Perdidos c/ disputa aberta hoje** (`3.279`) | *116 (não comparável)* | 77 | 112 | **216** |
| **Revanche: Fracassados c/ disputa aberta hoje** (`1.222`) | *39 (não comparável)* | 22 | 34 | **62** |
| **Mercado: Perdidos por UF + Molécula** (`3.279`) *(sem vínculos)* | 2.616 de 3.265 (80,1%) | 1.687 (51,4%) | **2.472 (75,4%)** | *(não usa vínculos)* |
| **Mercado: Perdidos por Órgão + Molécula** (`3.279`) | — | — | 339 (10,3%) | **551 (16,8%)** |
| **Mercado: Cotadas por Órgão + Molécula** (`14.085`) | 1.299 de 13.932 (9,3%) | — | 1.215 (8,6%) | **2.049 (14,5%)** |
| **Perdidos s/ Concorrente identificados no Órgão** (`494`) | 48 de 457 (10,5%) | — | 43 (8,7%) | **79 (16,0%)** |
| **Perdidos s/ Concorrente identificados na UF** (`494`) | — | — | **348 (70,4%)** | *(não usa vínculos)* |
| **Fracassados c/ compra posterior de concorrente** (`1.222`) | 104 de 1.221 (8,5%) | — | — | **249 (20,4%)** *(137 PNCP + 157 Mercado, combinados)* |

### Análise da diferença (UF + Molécula: 1ª palavra vs `molecula_norm`)
Apenas **50** itens perdidos casavam por `UF + 1ª palavra` e deixaram de casar com `base_lista(norm(m))` (a cobertura global com `base_lista(norm(m))` subiu para **75,4%** porque remove sais iniciais em `dp_licitacao_itens` e separa associações com `|`):
- **Perda da régua por grafia/sal/hidratado não coberto:** **29 de 50 (58,0%)** (ex.: `PANTOPRAZOL SODICO SESQUI-HIDR` vira `PANTOPRAZOL SESQUI` porque `SESQUI` não está em `SAL_RADICAIS`, além de `TRASTUZUMABE DERUXTECANA` vs `TRASTUZUMABE` — este último na verdade é outro fármaco: Enhertu ≠ Herceptin).
- **Associação vs monoterapia (falso positivo da 1ª palavra):** **18 de 50 (36,0%)** (ex.: `LIRAGLUTIDA + DEGLUDECA, INSUL` casava com `LIRAGLUTIDA` na 1ª palavra — são produtos distintos).
- **Falso positivo de prefixo genérico:** **3 de 50 (6,0%)** (ex.: `INSULINA ASPARTE` casando com `INSULINA LISPRO` / `INSULINA GLARGINA`).

**20 Exemplos reais dos 50 casos:**
1. `[MG]` KPI=`PANTOPRAZOL SODICO SESQUI-HIDR` (`PANTOPRAZOL SESQUI`) | Mercado=`['PANTOPRAZOL']` → *Perda da régua (`SESQUI`)*
2. `[GO]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` (`LIRAGLUTIDA DEGLUDECA`) | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
3. `[MG]` KPI=`PANTOPRAZOL SODICO SESQUI-HIDR` (`PANTOPRAZOL SESQUI`) | Mercado=`['PANTOPRAZOL']` → *Perda da régua (`SESQUI`)*
4. `[SP]` KPI=`TRASTUZUMABE DERUXTECANA` (`TRASTUZUMABE DERUXTECANA`) | Mercado=`['TRASTUZUMABE']` → *Falso positivo 1ª palavra (fármacos distintos)*
5. `[SP]` KPI=`INSULINA ASPARTE` (`INSULINA ASPARTE`) | Mercado=`['INSULINA LISPRO', 'INSULINA GLARGINA']` → *Falso positivo 1ª palavra (prefixo `INSULINA`)*
6. `[SP]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
7. `[PR]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
8. `[RN]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
9. `[MG]` KPI=`PANTOPRAZOL SODICO SESQUI-HIDR` | Mercado=`['PANTOPRAZOL']` → *Perda da régua (`SESQUI`)*
10. `[SP]` KPI=`TRASTUZUMABE DERUXTECANA` | Mercado=`['TRASTUZUMABE']` → *Falso positivo 1ª palavra (fármacos distintos)*
11. `[MG]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
12. `[RN]` KPI=`PANTOPRAZOL SODICO SESQUI-HIDR` | Mercado=`['PANTOPRAZOL']` → *Perda da régua (`SESQUI`)*
13. `[GO]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
14. `[RJ]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
15. `[GO]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
16. `[MG]` KPI=`PANTOPRAZOL SODICO SESQUI-HIDR` | Mercado=`['PANTOPRAZOL']` → *Perda da régua (`SESQUI`)*
17. `[CE]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
18. `[SP]` KPI=`TRASTUZUMABE DERUXTECANA` | Mercado=`['TRASTUZUMABE']` → *Falso positivo 1ª palavra (fármacos distintos)*
19. `[BA]` KPI=`LIRAGLUTIDA + DEGLUDECA, INSUL` | Mercado=`['LIRAGLUTIDA']` → *Falso positivo 1ª palavra (associação)*
20. `[SP]` KPI=`TRASTUZUMABE DERUXTECANA` | Mercado=`['TRASTUZUMABE']` → *Falso positivo 1ª palavra (fármacos distintos)*

---

## 6. Etapa 5: Ação Judicial (`acao_judic = 's'`) em Contratos e CMM

Medição real em `kpi_checklist`, `kpi_vinculos` e `contratos`:
- **Itens ativos no checklist com `acao_judic = 's'`:** **8.282**
- **Dessas linhas, itens com contrato ligado (`kpi_vinculos.tem_contrato = 1`):** **3.341**
- **Contratos distintos ligados a itens judiciais:** **1.869**
  - **Vigentes (`vigencia >= 2026-11-12`):** **563 contratos**
  - **Vencidos (`vigencia < 2026-11-12`):** **1.156 contratos**
  - **Sem data / não localizados na tabela `contratos`:** **150 contratos**

---

## 7. Resíduo de 318 Itens sem EAN/RMS Casado na CMED

Dos **15.663** itens ativos em `kpi_proposta`, **318 (2,0%)** não casaram por EAN (1/2/3) nem por RMS (13 ou 9 dígitos). A categorização real mostrou **0 fórmulas nutricionais** e **0 manipulados**:

1. **Insumos / Materiais médico-hospitalares:** **12 itens**
   - Exemplos: `TEGADERM IV 1635 CUR TRANSP` (`EAN=7891040151448`), `3522B IV FIX - FIXADOR ESTERIL` (`EAN=7891040118168`), `NOVOFINE 32G TIP ETX 4MM C 100` (`EAN=7897705202500`, `RMS=80151219002`), `CATETER INTRAVENOSO 22G CX C 1` (`EAN=2000000004440`), `EQUIPO MACRO FLEX INJ 200UN` (`EAN=2000000004457`), `AGULHA DESC 30X08 21G CX.C 100` (`EAN=2000000004433`), e 4 linhas de `HUMIRA`/`AVONEX` com menção a seringa/agulha cujo EAN interno (`2000000002118`) ou antigo + `RMS=1` falhou.
2. **Medicamentos com EAN/RMS preenchido mas ausente na CMED 2026 (EAN antigo/trocado, EAN interno `200...`, ou `RMS=1` placeholder):** **306 itens**
   - Exemplos:
     1. `8144|205|112221` — `JUNEVE 50MG C 28 CAPS (A3)` (`EAN=7896641813634`, `RMS=7896641816765`)
     2. `8146|1|110670` — `CALQUENCE 100MG C 60 CAPS DURA` (`EAN=5000456031998`, `RMS=1161802690010`)
     3. `8164|3|3092` — `EVOTAXEL 300MG FA C/ 50ML - 6MG/ML` (`EAN=7898916127217`, `RMS=1`)
     4. `8164|4|3092` — `EVOTAXEL 300MG FA C/ 50ML - 6MG/ML` (`EAN=7898916127217`, `RMS=1`)
     5. `8234|24|4451` — `EVORUBICIN 50MG INJ C 1 AMP` (`EAN=7898916127439`, `RMS=1`)
     6. `8258|13|114610` — `TRESIBA FLEXT 100U ML 5CAR X 3ML` (`EAN=7897705203484`, `RMS=1`)
     7. `8308|4|114610` — `TRESIBA FLEXT 100U ML 5CAR X 3ML` (`EAN=7897705203484`, `RMS=1`)
     8. `8314|1|1861` — `LOSEC MUPS 10MG CX. C/ 14 COMP. REVEST` (`EAN=7896206401351`, `RMS=1`)
     9. `8369|97|505` — `FORTEO 250 MCG CX C 1 CANETA INJETORA` (`EAN=7896382704697`, `RMS=1`)
     10. `8369|173|505` — `FORTEO 250 MCG CX C 1 CANETA INJETORA` (`EAN=7896382704697`, `RMS=1`)
