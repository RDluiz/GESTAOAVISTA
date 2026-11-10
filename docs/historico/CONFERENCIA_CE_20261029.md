# Conferência pós-coleta — PCA do Ceará (29/10/2026)

Coleta do plano pela CLI (somente plano), backend ocioso. O relatório automático da CLI caiu depois, num alias SQL; a coleta não foi afetada.

## Plano

- **CE 2026**: completo=0; itens_lidos=11488 de 208188 declarados; medicamento=1143 itens / R$ 826.616,55; fonte atualizada em 2025-09-05T15:47:05.
- **CE 2027**: completo=1; itens_lidos=13263 de 227221 declarados; medicamento=1669 itens / R$ 641.870.700,29; fonte atualizada em 2026-08-06T14:31:49.
- Plano inteiro: **82 planos**, **262.193 itens**, **390 unidades**; 79 completos, **3 incompletos**; `dados_publicos_pca_ultima=2026-10-29`.
- Incompletos: 07954480000179/2026 — unidade 66 — CENTRO DE HEMATOLOGIA E HEMOTERAPIA DO CEARA: 1.000 itens — possível corte na publicação; unidade 249 — HOSPITAL SAO JOSE DE DO; 10564953000136/2026 — unidade 1 — [P]-FUNDAÇÃO DE HEMATOLOGIA E HEMOTERAPIA DE PERNA: 1.000 itens — possível corte na publicação; 10572048000390/2026 — unidade 1 — [P]-HOSPITAL AGAMENON MAGALHAES: 1.000 itens — possível corte na publicação.

## Unidades e corte

- CE 2026: 14 unidades lidas, 11488 itens, **9 com 1.000 itens**.
- CE 2027: 13 unidades lidas, 13263 itens, **0 com 1.000 itens**.
- CE 2026: HEMOCE, H. São José, SESA, H. Albert Sabin, H. César Cals, H. Saúde Mental de Messejana, H. de Messejana, HGF e HOSP. GERAL POLÍCIA MILITAR.
- CE 2027: nenhuma unidade com 1.000 itens.

## Grupos do CE

| ano | medicamento | sem molécula | não medicamento | a revisar | outros |
|---:|---:|---:|---:|---:|---:|
| 2026 | 1068 | 75 | 8904 | 1373 | 68 |
| 2027 | 1567 | 102 | 9949 | 1540 | 105 |

## Descrição, origem e RITUXIMABE

- Itens do CE com `descricao` vazia: **0**.
- Itens com origem `descricao_de_classificacao_superior`: **24751**; com `classificacao_nome` preenchido apesar da origem: **0**.
- RITUXIMABE CE 2026: unidade seq 252, grupo `medicamento`, molécula `RITUXIMABE` — 1 item(ns).
- RITUXIMABE CE 2027: unidade seq 196, grupo `medicamento`, molécula `RITUXIMABE` — 1 item(ns).

## Top 20 — NÃO MEDICAMENTO (CE, por valor)

| ano | item | descrição | valor | regra | motivo |
|---:|---:|---|---:|---|---|
| 2027 | 324234039 | SERINGA, 5ML, AGULHA DE 25X7, DESCARTAVEL, DISPOSITIVO DE SEGURANCA DO TIPO ATIVO NR 32, GRADUADA DE 0,1 EM 0,1ML, NUMERADAS DE 0,5 EM 0,5ML, BICO LUER COM TRA… | 372.000.000,00 | texto:nao_medicamento | descricao_de_classificacao_superior; linha orçamentária/serviço no texto: SEGURANCA |
| 2027 | 323764894 | TERCEIRIZADA - SERVICO DE MAO DE OBRA | 46.406.234,55 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 323764894 | TERCEIRIZADA - SERVICO DE MAO DE OBRA | 43.596.494,51 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 323778097 | TIRA, FITA REATIVAS PARA GLICEMIA CAPILAR, SISTEMA PARA EVITAR INTERFERENCIA DE SUBSTANCIAS ENDOGENAS E EXOGENAS, TIRAS COM CAPTACAO DA AMOSTRA POR ABSORCAO OU… | 40.762.833,42 | texto:servico_diagnostico | descricao_de_classificacao_superior; serviço/diagnóstico no texto: REAGENTE |
| 2027 | 323764894 | TERCEIRIZADA - SERVICO DE MAO DE OBRA | 30.096.771,61 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 323769207 | SERVICO MEDICO HOSPITALAR - SESSOES DE TRATAMENTO, QUIMIOTERAPIA | 30.000.000,00 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2026 | 316542203 | SERVICO DE NUTRICAO E ALIMENTACAO - FORNECIMENTO DE REFEICOES, CAFE, ALMOCO, LANCHE, JANTAR, CEIA | 26.926.828,55 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 323764083 | REAGENTE, CONJUNTOS DE OLIGONUCLEOTIDEOS INCIADORES PARA CADA UM DOS GENES LISTADOS EM TUBOS JUNTOS, TIPIFICACAO DE ALTA RESOLUCAO MINIMO DOS LOCIS DO GENE HLA… | 25.734.400,00 | texto:servico_diagnostico | descricao_de_classificacao_superior; serviço/diagnóstico no texto: REAGENTE |
| 2027 | 324201624 | TESTE, TIPAGEM HLA POR SSO CWD CLASSE II LOCUS DRB1, SISTEMA 500 BEADS, REALIZADA EM CITOMETRO DE FLUXO UTILIZANDO O ANALISADOR LABSCAN 3D, ARMAZENAMENTO -20°C… | 23.068.476,00 | texto:servico_diagnostico | descricao_de_classificacao_superior; serviço/diagnóstico no texto: KIT |
| 2027 | 324201623 | TESTE, TIPAGEM HLA POR SSO CWD CLASSE I LOCUS B, SISTEMA 500 BEADS, REALIZADA EM CITOMETRO DE FLUXO UTILIZANDO O ANALISADOR LABSCAN 3D, ARMAZENAMENTO -20°C A -… | 22.520.868,00 | texto:servico_diagnostico | descricao_de_classificacao_superior; serviço/diagnóstico no texto: KIT |
| 2026 | 316542462 | SERVICO MEDICO-HOSPITALAR - SERVICO DE CIRURGIA | 20.600.550,00 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 323766275 | MANUTENCAO PREDIAL - SERVICO COMUM DE ENGENHARIA PARA MANUTENCAO PREVENTIVA E CORRETIVA DAS INSTALACOES FISICAS PREDIAIS EM IMOVEIS, COM O FORNECIMENTO DA MAO … | 20.000.000,00 | texto:servico:MANUTENCAO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 324201595 | REAGENTE, CONJUNTOS DE OLIGONUCLEOTIDEOS INCIADORES PARA CADA UM DOS GENES LISTADOS EM TUBOS SEPARADOS OU JUNTOS, PARA TIPIFICACAO DE ALTA RESOLUCAO DOS LOCIS … | 19.437.200,00 | texto:servico_diagnostico | descricao_de_classificacao_superior; serviço/diagnóstico no texto: REAGENTE |
| 2027 | 323779172 | SOLUCAO ANTISSEPTICA, ALCOOL ETILICO A 70% GEL, FRASCO PLASTICO COM DISPOSITIVO VALVULA PUMP 400 - 500 GRAMAS, UNIDADE 1.0 GRAMA | 19.306.138,80 | texto:saneante | descricao_de_classificacao_superior; saneante/antisséptico no texto: ANTISSEPTICA |
| 2027 | 324129027 | ALIMENTO, EM PO, A BASE DE PROTEINA ISOLADA DE SOJA, 81G DE PROTEINAS, VITAMINAS E MINERAIS, MALTODEXTRINA, SEM LACTOSE, SEM GLUTEN, COM ODOR E SABOR CARACTERI… | 18.589.500,00 | texto:nao_medicamento | descricao_de_classificacao_superior; linha orçamentária/serviço no texto: ALIMENTO |
| 2027 | 324166099 | GLICERINA, 120MG/ML (12%), SOLUCAO RETAL, FRASCO OU BOLSA 500ML, EMBALAGEM 1.0 UNIDADE | 18.302.363,20 | texto:material | descricao_de_classificacao_superior; sinal de material no texto: EMBALAGEM |
| 2027 | 323780431 | ALIMENTO, PO, A BASE DE PROTEINA ISOLADA DE SOJA, ENRIQUECIDO VITAMINAS E MINERAIS, SEM LACTOSE, SEM ADULTERACOES, COR BRANCA, ODOR E SABOR CARACTERISTICOS, EM… | 18.160.380,00 | texto:nao_medicamento | descricao_de_classificacao_superior; linha orçamentária/serviço no texto: ALIMENTO |
| 2026 | 316542203 | SERVICO DE NUTRICAO E ALIMENTACAO - FORNECIMENTO DE REFEICOES, CAFE, ALMOCO, LANCHE, JANTAR, CEIA | 17.500.403,88 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 323765234 | SERVICO DE NUTRICAO E ALIMENTACAO - FORNECIMENTO DE REFEICOES, CAFE, ALMOCO, LANCHE, JANTAR, CEIA | 17.500.403,88 | texto:servico:SERVICO | descricao_de_classificacao_superior; exame/serviço |
| 2027 | 323765741 | DIETA, ENTERAL, LIQUIDA, SISTEMA ABERTO, NUTRICIONALMENTE COMPLETA E BALANCEADA, NORMO OU HIPERCALORICA, NORMOPROTEICA, A BASE DE PROTEINA DE SOJA MINIMO 70%, … | 17.124.000,00 | texto:material | descricao_de_classificacao_superior; sinal de material no texto: EMBALAGEM |

## Top 20 — A REVISAR (CE, por valor)

| ano | item | descrição | valor | regra | motivo |
|---:|---:|---|---:|---|---|
| 2027 | 323770783 | MEDICO - ESPECIALISTA - SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 29.907.588,15 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323778587 | BOLSA, QUADRUPLA, CPD/SAG-M TOP AND BOTTOM, COM FILTRO IN LINE, PARA CONCENTRADO DE HEMACIAS (RCC) E COLETOR DE AMOSTRAS LABORATORIAIS, 450 +/- 45ML DE SANGUE,… | 18.111.600,00 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323770783 | MEDICO - ESPECIALISTA - SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 10.743.804,24 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323777571 | CANULA, FLEXIVEL DE INFUSAO, 6MM, TUBO 60CM, QUICK SET MMT 399, ORIGINAL OU COMPATIVEL, CAIXA 10.0 UNIDADES | 8.185.756,80 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323770625 | MEDICO - ESPECIALISTA CIRURGIAO GERAL - HORAS - SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 7.789.578,84 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323766799 | MEDICO - GENERALISTA - FINAL DE SEMANA E FERIADOS NOTURNO , UNIDADE 1.0 MEDIDA | 7.788.346,06 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323774149 | TESOURA, COAGULADORA ULTRASSONICA PARA VASOS DE ATE 7MM DESCARTAVEL, PARA CIRURGIA CONVENCIONAL, DIAMETRO 5MM, HASTE 9CM A 19CM, ACIONAMENTO MANUAL, PARTE ATIV… | 7.141.600,00 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323776800 | MEDICO - ESPECIALISTA - SEMANA NOTURNO , UNIDADE 1.0 MEDIDA | 6.967.857,60 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323764737 | MEDICO - ESPECIALISTA - FINAL DE SEMANA E FERIADOS DIURNO , UNIDADE 1.0 MEDIDA | 6.402.855,60 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2026 | 316664104 | MEDICO - ESPECIALISTA - SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 6.248.138,00 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323764738 | MEDICO - ESPECIALISTA, AREA CRITICA, SEMANA DIURNO | 6.023.487,60 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323770783 | MEDICO - ESPECIALISTA - SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 5.411.935,10 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323770783 | MEDICO - ESPECIALISTA - SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 5.279.863,68 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323782605 | MEDICO - MEDICO PEDIATRA E NEONATOLOGISTA SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 4.866.064,84 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2026 | 316662540 | MEDICO - ESPECIALISTA PSIQUIATRA - HORAS - SEMANA DIURNO , UNIDADE 1.0 MEDIDA | 4.744.562,88 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323767210 | PAO, TIPO CARIOQUINHA, CREME VEGETAL NA PARTE INTERNA, 50 GRAMAS, ACONDICIONADO EM SACO PLASTICO TRANSPARENTE, DATA DE VALIDADE, PACOTE 15.0 UNIDADE | 4.590.000,00 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323772098 | CARDIOVERSOR, DESFIBRILADOR IMPLANTÁVEL SUBCUTANEO, COM TERAPIA DE CHOQUE PARA TRATAMENTO DE ARRITMIAS VENTRICULARES, DISPENSA USO DE ELETRODO TRANSVENOSO, 2 Z… | 4.456.677,75 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323770364 | ENFERMEIRO - SEMANA - DIURNO | 4.160.056,16 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2026 | 316548702 | ENFERMEIRO - SEMANA - DIURNO | 4.005.120,00 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |
| 2027 | 323777870 | FARMACEUTICO BIOQUIMICO - SEMANA - DIURNO | 3.610.800,00 | sem_codigo:sem_sinal | descricao_de_classificacao_superior; sem código de catálogo e sem sinal de remédio/material |

## Peso real

- Plano pela CLI: `coletado_em` de **16:08:43 a 16:16:22** (7 min 39 s); o início do processo foi 16:08:40.
- Banco: `dados.db` **1.548 MB + 27,4 MB de WAL**; antes ~1.415 MB (main+WAL); crescimento **~+160 MB**, +169.185 itens, +193 unidades, +62 planos.
- CE: 24.751 itens (~14,6% do acréscimo), ~253 requisições / ~6 min / ~25 MB (da verificação real de 29/10; o contador total da CLI se perdeu no erro do relatório).
- Um passe só de leitura está medindo as requisições totais; o resultado vai em `logs/plano_requests_20261029.json`.

## Tela / consultas

- CE 2026: `possivel_corte=True`, `completo=False`, `detalhado=False`; a linha mostra **“possível corte na publicação”** e o aviso do corte com as 9 unidades.
- CE 2027: `completo=True`, `possivel_corte=False`, `detalhado=True`; sem aviso de corte.
- Cobertura após a coleta: 2026 **50 itens** no card / R$ 569.832.498,81; 2027 **5** / R$ 3.865.142,00; `desatualizado=False`.

## Casos para o seu olho (possíveis divergências)

- **GLICERINA 2027** (120 mg/mL, solução retal) → `nao_medicamento` por `texto:material` pegando a palavra **EMBALAGEM**; é medicamento.
- **DIETA ENTERAL 2027** → `nao_medicamento` pelo mesmo `EMBALAGEM`; deveria ser `outros` (nutrição).
- **SERINGA 2027** valor **R$ 372.000.000,00** (744 unidades) — material correto, valor suspeito; não pega o corte de `item_suspeito` (≥ R$ 1 bi).
- Vários **MEDICO/ENFERMEIRO - ...** em `a_revisar` (serviços); o grupo é seguro, mas não é medicamento.
- **CE 2026** está `detalhado=False` e recebe o aviso de “linha agregada”, embora tenha 1.143 itens de medicamento com molécula; o valor de medicamento da fonte é ≈0 e distorce o critério por valor.

**Etapa 3 não iniciada**: aguardo sua decisão sobre esses casos (corrigir ou seguir com as amostras). Sem commit.
