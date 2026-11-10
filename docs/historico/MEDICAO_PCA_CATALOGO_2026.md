# Medição leve — JSON bruto do PCA e catálogo Compras

Execução: 2026-10-28T11:29:20 · PNCP 53.3s · 438 chamadas · 8.1 MB · HTTP {200: 437, 204: 1}

Amostra: 1ª página (até 500 itens) da 1ª unidade de cada plano; as páginas dos itens do print são buscadas pelo `numeroItem`.

## PNCP — amostra por plano

| Ano | UF | CNPJ | Órgão | Amostra | Itens cod_item/PDM | Com classe |
|---|---|---|---|---:|---:|---:|
| 2026 | AC | 04034526000143 | SECRETARIA DE ESTADO DE SAUDE | 52 | 52 | 52 |
| 2026 | AM | 09472725000157 | CENTRAL DE MEDICAMENTOS DA SECRETARIA DE | 500 | 500 | 500 |
| 2026 | BR | 00394544000185 | MINISTERIO DA SAUDE | 22 | 16 | 22 |
| 2026 | MA | 02973240000106 | ESTADO DO MARANHAO - SECRETARIA DE ESTAD | 500 | 500 | 500 |
| 2026 | MT | 57252971000146 | SECRETARIA DE ESTADO DE SAUDE DE MATO GR | 136 | 136 | 136 |
| 2026 | PB | 08778268000160 | SECRETARIA DE ESTADO DA SAUDE - SES | 55 | 55 | 55 |
| 2026 | RN | 08241754000145 | RIO GRANDE DO NORTE SECRETARIA DA SAUDE  | 500 | 485 | 500 |
| 2026 | SC | 80673411000187 | FUNDO ESTADUAL DE SAUDE | 500 | 500 | 500 |
| 2027 | AC | 04034526000143 | SECRETARIA DE ESTADO DE SAUDE | 389 | 389 | 389 |
| 2027 | BR | 00394544000185 | MINISTERIO DA SAUDE | 60 | 60 | 60 |
| 2027 | MT | 57252971000146 | SECRETARIA DE ESTADO DE SAUDE DE MATO GR | 125 | 125 | 125 |
| 2027 | RN | 08241754000145 | RIO GRANDE DO NORTE SECRETARIA DA SAUDE  | 500 | 484 | 500 |

Amostra total: **3339**; com código item/PDM: **3302**; com classe: **3339**.

## População local (classe informada pelo órgão)

| Ano | UF | CNPJ | Itens | Com classe |
|---|---|---|---:|---:|
| 2026 | AC | 04034526000143 | 1 | 1 |
| 2026 | AM | 09472725000157 | 1084 | 1084 |
| 2026 | BR | 00394544000185 | 9102 | 9102 |
| 2026 | MA | 02973240000106 | 249 | 249 |
| 2026 | MT | 57252971000146 | 5 | 5 |
| 2026 | PB | 08778268000160 | 171 | 171 |
| 2026 | RN | 08241754000145 | 607 | 607 |
| 2026 | SC | 80673411000187 | 2437 | 2437 |
| 2027 | AC | 04034526000143 | 147 | 147 |
| 2027 | BR | 00394544000185 | 4636 | 4636 |
| 2027 | MT | 57252971000146 | 2 | 2 |
| 2027 | RN | 08241754000145 | 986 | 986 |

### Chaves do JSON bruto (não vazias/total)

- `cnpj`: 3339/3339
- `dataAtualizacao`: 3339/3339
- `codigoUnidade`: 3339/3339
- `dataInclusao`: 3339/3339
- `numeroItem`: 3339/3339
- `dataPublicacaoPncp`: 3339/3339
- `nomeUnidade`: 3339/3339
- `valorTotal`: 3339/3339
- `sequencialPca`: 3339/3339
- `anoPca`: 3339/3339
- `classificacaoSuperiorCodigo`: 3339/3339
- `classificacaoSuperiorNome`: 3339/3339
- `unidadeFornecimento`: 3339/3339
- `quantidade`: 3339/3339
- `valorUnitario`: 3339/3339
- `valorOrcamentoExercicio`: 3339/3339
- `dataDesejada`: 3339/3339
- `classificacaoCatalogoId`: 3339/3339
- `nomeCatalogo`: 3339/3339
- `categoriaItemPcaid`: 3339/3339
- `catalogoId`: 3339/3339
- `categoriaItemPcaNome`: 3339/3339
- `nomeClassificacao`: 3339/3339
- `descricao`: 2849/3339
- `codigoItem`: 2849/3339
- `pdmCodigo`: 1358/3339
- `pdmDescricao`: 1358/3339
- `unidadeRequisitante`: 1202/3339
- `grupoContratacaoCodigo`: 1082/3339
- `grupoContratacaoNome`: 1082/3339

### Exemplos crus

**ACO INOX**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 1, "classificacaoSuperiorCodigo": "181", "classificacaoSuperiorNome": "APARELHOS E UTENSÍLIOS DOMÉSTICOS", "cnpj": "09472725000157", "codigoItem": "11339", "codigoUnidade": "17130", "dataAtualizacao": "2026-01-26T13:06:37", "dataDesejada": "2026-06-30", "dataInclusao": "2026-01-26T13:06:37", "dataPublicacaoPncp": "2026-01-26T13:06:37", "descricao": "LIQUIDIFICADOR, MATERIAL: CORPO PVC, CAPACIDADE COPO: 1,5 L, TENSAO: 110/220 V, QUANTIDADE VELOCIDADE: MINIMO 3 , FUNCOES: PULSAR E AUTOLIMPANTE, CARACTERISTICAS ADICIONAIS: FACAS EM ACO INOXIDAVEL INTEGRADAS AO COPO, TAMPA E SOBRETAMPA COM TRAVAMENTO, SOBRETAMPA COM DOSADOR, PES EMBORRACHADO", "grupoContratacaoCodigo": "", "grupoContratacaoNome": "", "nomeCatalogo": "Outros", "nomeClassificacao": "Material", "nomeUnidade": "CENTRAL DE MEDICAMENTOS DA SECRETARIA DE ESTADO DA SAÃšDE DO AM", "numeroItem": 883946, "pdmCodigo": "", "pdmDescricao": "", "quantidade": 2.0, "sequencialPca": 37, "unidadeFornecimento": "unidade", "unidadeRequisitante": "", "valorOrcamentoExercicio": 323.8, "valorTotal": 323.8, "valorUnitario": 161.9}
```

**SILICONE**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 1, "classificacaoSuperiorCodigo": "176", "classificacaoSuperiorNome": "APARELHOS, EQUIPAMENTOS, UTENSÍLIOS MÉDICO-ODONTOLÓGICOS, LABORATORIAL E HOSPITALAR", "cnpj": "09472725000157", "codigoItem": "119935", "codigoUnidade": "17130", "dataAtualizacao": "2026-01-26T13:06:37", "dataDesejada": "2026-06-30", "dataInclusao": "2026-01-26T13:06:37", "dataPublicacaoPncp": "2026-01-26T13:06:37", "descricao": "CONE VAGINAL, APLICACAO: IDENTIFICAR E EXERCITAR GRUPOS MUSCULARES DO ASSOALHO PELVICO; MATERIAL: PLASTICO ABS; FORMATO: ANATOMICO; ACABAMENTO: CORDAO DE SILICONE; UNIDADE DE FORNECIMENTO: CONJUNTO COM CINCO UNIDADES; PESO E COR (QUANDO APLICAVEIS): A SEREM DEFINIDOS PELO ORGAO SOLICITANTE.", "grupoContratacaoCodigo": "", "grupoContratacaoNome": "", "nomeCatalogo": "Outros", "nomeClassificacao": "Material", "nomeUnidade": "CENTRAL DE MEDICAMENTOS DA SECRETARIA DE ESTADO DA SAÃšDE DO AM", "numeroItem": 883953, "pdmCodigo": "", "pdmDescricao": "", "quantidade": 445540.0, "sequencialPca": 37, "unidadeFornecimento": "unidade", "unidadeRequisitante": "", "valorOrcamentoExercicio": 1087117.6, "valorTotal": 1087117.6, "valorUnitario": 2.44}
```

**LATEX**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 1, "classificacaoSuperiorCodigo": "121", "classificacaoSuperiorNome": "MATERIAL DE EXPEDIENTE +", "cnpj": "09472725000157", "codigoItem": "136475", "codigoUnidade": "17130", "dataAtualizacao": "2026-01-26T13:06:37", "dataDesejada": "2026-06-30", "dataInclusao": "2026-01-26T13:06:37", "dataPublicacaoPncp": "2026-01-26T13:06:37", "descricao": "BORRACHA ESCOLAR, APLICACAO: APAGAR GRAFIA DE LAPIS E/OU GRAFITE; MATERIAL: LATEX; COR: BRANCA; COM CAPA PROTETORA; DIMENSOES: 40X20X10MM (±2%). ", "grupoContratacaoCodigo": "", "grupoContratacaoNome": "", "nomeCatalogo": "Outros", "nomeClassificacao": "Material", "nomeUnidade": "CENTRAL DE MEDICAMENTOS DA SECRETARIA DE ESTADO DA SAÃšDE DO AM", "numeroItem": 884144, "pdmCodigo": "", "pdmDescricao": "", "quantidade": 2.0, "sequencialPca": 37, "unidadeFornecimento": "unidade", "unidadeRequisitante": "", "valorOrcamentoExercicio": 46.8, "valorTotal": 46.8, "valorUnitario": 23.4}
```

**LUVA**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 1, "classificacaoSuperiorCodigo": "149", "classificacaoSuperiorNome": "MATERIAL DE LIMPEZA E PRODUTO DE HIGIENIZAÇÃO", "cnpj": "09472725000157", "codigoItem": "148568", "codigoUnidade": "17130", "dataAtualizacao": "2026-01-26T13:06:37", "dataDesejada": "2026-06-30", "dataInclusao": "2026-01-26T13:06:37", "dataPublicacaoPncp": "2026-01-26T13:06:37", "descricao": "LUVA PLASTICA DESCARTAVEL, APLICACAO: MANIPULACAO DE ALIMENTOS, APLICACAO DE TINTURAS CAPILARES, LIMPEZA DOMESTICA, ENTRE OUTROS; MATERIAL: POLIETILENO; TRANSPARENTE; TAMANHO: UNICO; UNIDADE DE FORNECIMENTO: EMBALAGEM COM 100 UNIDADES.", "grupoContratacaoCodigo": "", "grupoContratacaoNome": "", "nomeCatalogo": "Outros", "nomeClassificacao": "Material", "nomeUnidade": "CENTRAL DE MEDICAMENTOS DA SECRETARIA DE ESTADO DA SAÃšDE DO AM", "numeroItem": 884261, "pdmCodigo": "", "pdmDescricao": "", "quantidade": 100.0, "sequencialPca": 37, "unidadeFornecimento": "embalagem", "unidadeRequisitante": "", "valorOrcamentoExercicio": 180.0, "valorTotal": 180.0, "valorUnitario": 1.8}
```

**RESINA ACR**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 1, "classificacaoSuperiorCodigo": "33903009                                                                                            ", "classificacaoSuperiorNome": "MATERIAL FARMACOLOGICO                                                                                                                                                                                                                                         ", "cnpj": "08778268000160", "codigoItem": "87670                                                                                               ", "codigoUnidade": "25219", "dataAtualizacao": "2026-06-16T21:53:52", "dataDesejada": "2027-12-31", "dataInclusao": "2026-06-16T21:53:52", "dataPublicacaoPncp": "2026-06-16T21:53:52", "descricao": "RESINA ACRÍLICA para uso odontológico, autopolimerizável, incolor, aspecto físico pó (embalagem 1000 g).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        ", "grupoContratacaoCodigo": null, "grupoContratacaoNome": null, "nomeCatalogo": "Outros", "nomeClassificacao": "Material", "nomeUnidade": "CENTRO DE ODONTOLOGIA CRUZ DAS ARMAS - COCA", "numeroItem": 22, "pdmCodigo": null, "pdmDescricao": null, "quantidade": 60.0, "sequencialPca": 15, "unidadeFornecimento": "Emb                                                                                                                                                                                                                                                            ", "unidadeRequisitante": null, "valorOrcamentoExercicio": 11160.0, "valorTotal": 11160.0, "valorUnitario": 186.0}
```

**CLAVULANATO**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 2, "classificacaoSuperiorCodigo": "6504", "classificacaoSuperiorNome": "Medicamentos; Anti-infecçiosos", "cnpj": "80673411000187", "codigoItem": "000167014", "codigoUnidade": "27", "dataAtualizacao": "2025-12-19T13:31:00", "dataDesejada": "2026-01-28", "dataInclusao": "2025-12-19T13:31:00", "dataPublicacaoPncp": "2025-12-19T13:30:28", "descricao": "ANTIBACTERIANOS. ANTIBACTERIANOS - AMOXICILINA+POT?SSIO,CLAVULANATO500MG+100MG,Pì LIìFILO,FR/AM. AMOXICILINA+POTÁSSIO,CLAVULANATO 500MG+100MG,PÓ LIÓFILO,FR/AM", "grupoContratacaoCodigo": null, "grupoContratacaoNome": null, "nomeCatalogo": "Outros", "nomeClassificacao": "Serviço", "nomeUnidade": "Secretaria de Estado da Saúde", "numeroItem": 3173, "pdmCodigo": null, "pdmDescricao": null, "quantidade": 24435.0, "sequencialPca": 1, "unidadeFornecimento": "Frasco/Ampola", "unidadeRequisitante": null, "valorOrcamentoExercicio": 215304.1155, "valorTotal": 215304.1155, "valorUnitario": 8.8113}
```

**NIVOLUMABE**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 2, "classificacaoSuperiorCodigo": "6520", "classificacaoSuperiorNome": "Medicamentos; Medicamentos de atendimento ambulatorial", "cnpj": "80673411000187", "codigoItem": "121975388", "codigoUnidade": "27", "dataAtualizacao": "2025-12-19T13:31:28", "dataDesejada": "2026-10-29", "dataInclusao": "2025-12-19T13:31:28", "dataPublicacaoPncp": "2025-12-19T13:30:28", "descricao": "MEDICAMENTOS ACAO JUDICIAL(EXCLUSIVO DIAF.ALMOX.450)I. MEDICAMENTOS ACAO JUDICIAL(EXCLUSIVO DIAF.ALMOX.450)I - NIVOLUMABE 10MG/ML, SOL. INFUSÃO 4ML. NIVOLUMABE 10MG/ML, SOL. INFUSÃO 4ML.", "grupoContratacaoCodigo": null, "grupoContratacaoNome": null, "nomeCatalogo": "Outros", "nomeClassificacao": "Serviço", "nomeUnidade": "Secretaria de Estado da Saúde", "numeroItem": 5360, "pdmCodigo": null, "pdmDescricao": null, "quantidade": 1424.0, "sequencialPca": 1, "unidadeFornecimento": "Frasco", "unidadeRequisitante": null, "valorOrcamentoExercicio": 4045769.12, "valorTotal": 4045769.12, "valorUnitario": 2841.13}
```

**EDARAVONA**
```json
{"anoPca": 2026, "catalogoId": 2, "categoriaItemPcaNome": "Material", "categoriaItemPcaid": 1, "classificacaoCatalogoId": 2, "classificacaoSuperiorCodigo": "6520", "classificacaoSuperiorNome": "Medicamentos; Medicamentos de atendimento ambulatorial", "cnpj": "80673411000187", "codigoItem": "125407149", "codigoUnidade": "27", "dataAtualizacao": "2025-12-19T18:51:21", "dataDesejada": "2026-10-29", "dataInclusao": "2025-12-19T18:51:21", "dataPublicacaoPncp": "2025-12-19T13:30:28", "descricao": "MEDICAMENTOS ACAO JUDICIAL(EXCLUSIVO DIAF.ALMOX.450)II. MEDICAMENTOS ACAO JUDICIAL(EXCLUSIVO DIAF.ALMOX.450)II - EDARAVONA 30MG, SOL. INJ., 20ML. EDARAVONA 30MG, SOL. INJ., 20ML", "grupoContratacaoCodigo": null, "grupoContratacaoNome": null, "nomeCatalogo": "Outros", "nomeClassificacao": "Serviço", "nomeUnidade": "Secretaria de Estado da Saúde", "numeroItem": 10061, "pdmCodigo": null, "pdmDescricao": null, "quantidade": 576.0, "sequencialPca": 1, "unidadeFornecimento": "Ampola", "unidadeRequisitante": null, "valorOrcamentoExercicio": 61994.88, "valorTotal": 61994.88, "valorUnitario": 107.63}
```

## Compras.gov.br

Swagger: `/v3/api-docs`; classes: 01, 0101, 0102, 0103, 0104, 0105, 0106, 0108, 0114, 0115, 0116, 0124, 0202, 0203, 0206, 0210, 0211, 0212, 0213, 0214, 0218, 0219, 0222, 0224, 0225, 0226, 0230, 0236, 04, 05, 06, 07, 08, 09, 111, 121, 123, 1401, 141, 142, 148, 149, 152, 162, 167, 171, 172, 173, 176, 181, 182, 20, 204, 206, 207, 2101, 2102, 2106, 2108, 2109, 2110, 2112, 2114, 2115, 2116, 2118, 2119, 2120, 2123, 2130, 2136, 2138, 2139, 2140, 2141, 2142, 2144, 2153, 2156, 2157, 2161, 2162, 2164, 2165, 2167, 2169, 2170, 2174, 2175, 2180, 2182, 2184, 2185, 2194, 2197, 22, 2320, 2340, 239, 24729, 2530, 2610, 295, 297, 299, 3000, 3003, 3006, 3007, 3013, 3014, 3015, 3016, 3017, 3020, 3023, 3025, 3027, 3028, 3036, 3040, 3042, 3044, 3056, 3057, 3120, 3200, 3207, 3209, 3210, 3218, 3229, 3231, 3299, 3300, 3301, 3302, 3310, 33903901, 33903905, 33903912, 33903917, 33903963, 33903994, 33903999, 33913900, 3401, 3405, 3406, 3407, 3438, 3439, 3441, 3500, 3510, 3540, 3590, 3600, 36012, 3605, 3606, 3612, 3614, 3616, 3618, 3619, 3622, 3624, 3634, 3699, 3700, 3703, 3704, 3709, 3711, 3716, 3720, 3900, 39000, 39016, 3906, 39100, 39119, 39149, 3916, 3919, 3920, 3921, 3923, 3925, 3926, 3927, 3928, 3929, 3932, 3937, 3941, 3951, 3952, 3958, 3959, 3961, 3963, 3964, 3970, 3971, 3972, 3973, 3974, 3985, 3987, 3990, 3992, 4, 4000, 4001, 4008, 4012, 4020, 4110, 4120, 4140, 4150, 4160, 4210, 4240, 4310, 4730, 4970, 5100, 51000, 5105, 5110, 5120, 5130, 5180, 5200, 52000, 5210, 5214, 5218, 5234, 5235, 5237, 5250, 5261, 5269, 5270, 5440, 545, 546, 5471, 5510, 5820, 5835, 5836, 5915, 5920, 5935, 5965, 5970, 5975, 5999, 6110, 6114, 6115, 6130, 6135, 6140, 6260, 631, 6310, 632, 6321, 6350, 6411, 6413, 6414, 6429, 643, 6430, 6435, 6437, 6441, 6447, 6453, 6463, 6466, 6467, 6472, 6480, 6505, 6508, 6515, 6518, 6519, 6520, 6521, 6525, 6530, 6531, 6532, 6550, 661, 6625, 6640, 6641, 6650, 6670, 6695, 6730, 6810, 6840, 6850, 691, 692, 6940, 7010, 7030, 7035, 7050, 7060, 7080, 7099, 7105, 711, 7110, 7195, 721, 7210, 7240, 7290, 7310, 7312, 732, 7320, 7330, 7340, 7350, 7360, 7420, 7510, 7520, 7540, 7690, 7730, 7810, 7830, 7910, 7920, 7930, 8010, 8020, 8040, 8105, 8115, 8120, 8125, 8135, 8145, 8205, 8305, 831, 8310, 8315, 839, 8415, 8440, 8450, 8465, 851, 8510, 852, 8520, 8529, 853, 8530, 8534, 8540, 859, 871, 8715, 872, 8724, 873, 8739, 881, 8905, 891, 8910, 8915, 8920, 8925, 8935, 8940, 8945, 8950, 8955, 8960, 8990, 911, 929, 931, 9310, 9311, 9320, 9330, 9390, 941, 942, 943, 9450, 969, 979, 9799, 9905, 9920, 9930, 9999.

Endpoints vistos:
- `/modulo-material/1_consultarGrupoMaterial`
- `/modulo-material/2_consultarClasseMaterial`
- `/modulo-material/3_consultarPdmMaterial`
- `/modulo-material/4_consultarItemMaterial`
- `/modulo-material/5_consultarMaterialNaturezaDespesa`
- `/modulo-material/6_consultarMaterialUnidadeFornecimento`
- `/modulo-material/7_consultarMaterialCaracteristicas`
- `/modulo-pesquisa-preco/1.1_consultarMaterial_CSV`
- `/modulo-pesquisa-preco/1_consultarMaterial`
- `/modulo-pesquisa-preco/2.1_consultarMaterialDetalhe_CSV`
- `/modulo-pesquisa-preco/2_consultarMaterialDetalhe`
- `/modulo-pesquisa-preco/3.1_consultarServico_CSV`
- `/modulo-pesquisa-preco/3_consultarServico`
- `/modulo-pesquisa-preco/4.1_consultarServicoDetalhe_CSV`
- `/modulo-pesquisa-preco/4_consultarServicoDetalhe`

- PDM 01: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0101: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0102: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0103: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0104: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0105: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0106: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0108: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0114: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0115: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0116: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0124: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0202: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0203: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0206: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0210: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0211: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0212: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0213: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0214: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0218: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0219: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0222: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0224: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0225: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0226: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0230: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 0236: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 04: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 05: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 06: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 07: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 08: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 09: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 111: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 121: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 123: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 1401: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 141: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 142: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 148: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 149: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 152: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 162: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 167: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 171: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 172: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 173: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 176: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 181: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 182: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 20: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 204: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 206: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 207: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2101: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2102: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2106: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2108: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2109: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2110: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2112: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2114: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2115: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2116: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2118: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2119: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2120: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2123: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2130: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2136: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2138: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2139: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2140: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2141: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2142: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2144: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2153: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2156: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2157: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2161: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2162: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2164: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2165: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2167: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2169: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2170: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2174: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2175: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2180: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2182: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2184: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2185: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2194: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2197: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 22: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2320: HTTP 200, total 48, 48 nesta página; exemplo: [{"codigoGrupo": 23, "nomeGrupo": "VEíCULOS", "codigoClasse": 2320, "nomeClasse": "VEÍCULOS SOBRE RODAS", "codigoPdm": 685, "nomePdm": "VEÍCULO AUTOMOTIVO - PICAPE", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 2340: HTTP 200, total 6, 6 nesta página; exemplo: [{"codigoGrupo": 23, "nomeGrupo": "VEíCULOS", "codigoClasse": 2340, "nomeClasse": "MOTOCICLETAS, MOTONETAS E BICICLETAS", "codigoPdm": 654, "nomePdm": "TRICICLO", "statusPdm": true, "dataHoraAtualizacao": "2022-11-26T03:00:00.794145"}]
- PDM 239: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 24729: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 2530: HTTP 200, total 90, 90 nesta página; exemplo: [{"codigoGrupo": 25, "nomeGrupo": "COMPONENTES DE VEÍCULOS", "codigoClasse": 2530, "nomeClasse": "COMPONENTES DE FREIO, DIREÇÃO, EIXO, RODA E LAGARTA  DE  VEÍCULOS", "codigoPdm": 3026, "nomePdm": "ARO BICICLETA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 2610: HTTP 200, total 19, 19 nesta página; exemplo: [{"codigoGrupo": 26, "nomeGrupo": "PNEUS E CÂMARAS DE AR", "codigoClasse": 2610, "nomeClasse": "PNEUS E CÂMARAS DE AR, EXCETO OS DE AERONAVES", "codigoPdm": 592, "nomePdm": "PNEU TRATOR RODAS DIRECIONAIS", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 295: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 297: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 299: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3000: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3003: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3006: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3007: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3013: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3014: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3015: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3016: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3017: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3020: HTTP 200, total 8, 8 nesta página; exemplo: [{"codigoGrupo": 30, "nomeGrupo": "EQUIPAMENTOS DE TRANSMISSÃO DE FORÇA MECÂNICA", "codigoClasse": 3020, "nomeClasse": "ENGRENAGENS, POLIAS, COROAS DENTADAS E  CORRENTES  DE  TRANSMISSÃO", "codigoPdm": 6489, "nomePdm": "ELO DE CORRENTE DE TRANSMISSAO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3023: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3025: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3027: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3028: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3036: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3040: HTTP 200, total 15, 15 nesta página; exemplo: [{"codigoGrupo": 30, "nomeGrupo": "EQUIPAMENTOS DE TRANSMISSÃO DE FORÇA MECÂNICA", "codigoClasse": 3040, "nomeClasse": "EQUIPAMENTOS DIVERSOS DE TRANSMISSÃO DE FORÇA", "codigoPdm": 6428, "nomePdm": "EIXO COLAR DE TRANSMISSÃO FORÇA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3042: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3044: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3056: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3057: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3120: HTTP 200, total 17, 17 nesta página; exemplo: [{"codigoGrupo": 31, "nomeGrupo": "ROLAMENTOS E MANCAIS", "codigoClasse": 3120, "nomeClasse": "MANCAIS NÃO MONTADOS", "codigoPdm": 3935, "nomePdm": "BUCHA ( MANCAL NÃO MONTADO )", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3200: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3207: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3209: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3210: HTTP 200, total 9, 9 nesta página; exemplo: [{"codigoGrupo": 32, "nomeGrupo": "MÁQUINAS E EQUIPAMENTOS PARA TRABALHOS EM MADEIRA", "codigoClasse": 3210, "nomeClasse": "MÁQUINAS PARA SERRARIA E PREPARO DE MADEIRA", "codigoPdm": 6568, "nomePdm": "ENGENHO DE SERRARIA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3218: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3229: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3231: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3299: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3300: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3301: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3302: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3310: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33903901: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33903905: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33903912: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33903917: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33903963: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33903994: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33903999: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 33913900: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3401: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3405: HTTP 200, total 9, 9 nesta página; exemplo: [{"codigoGrupo": 34, "nomeGrupo": "MAQUINAS PARA TRABALHO EM METAIS", "codigoClasse": 3405, "nomeClasse": "MÁQUINAS DE SERRAR E LIMAR", "codigoPdm": 13588, "nomePdm": "MÁQUINA DE CORTAR METAL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3406: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3407: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3438: HTTP 200, total 13, 13 nesta página; exemplo: [{"codigoGrupo": 34, "nomeGrupo": "MAQUINAS PARA TRABALHO EM METAIS", "codigoClasse": 3438, "nomeClasse": "EQUIPAMENTOS DIVERSOS DE SOLDA", "codigoPdm": 4096, "nomePdm": "CADINHO SOLDAGEM", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3439: HTTP 200, total 21, 21 nesta página; exemplo: [{"codigoGrupo": 34, "nomeGrupo": "MAQUINAS PARA TRABALHO EM METAIS", "codigoClasse": 3439, "nomeClasse": "SUPRIMENTOS E ACESSÓRIOS PARA SOLDAS DIVERSAS, FRACAS E  FORTES", "codigoPdm": 6463, "nomePdm": "ELETRODUTO DE CARVAO E GRAFITE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3441: HTTP 200, total 10, 10 nesta página; exemplo: [{"codigoGrupo": 34, "nomeGrupo": "MAQUINAS PARA TRABALHO EM METAIS", "codigoClasse": 3441, "nomeClasse": "MÁQUINAS DE DOBRAR E DE MODELAR", "codigoPdm": 4188, "nomePdm": "CALANDRA MANUAL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3500: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3510: HTTP 200, total 23, 23 nesta página; exemplo: [{"codigoGrupo": 35, "nomeGrupo": "EQUIPAMENTOS COMERCIAIS E DE SERVIÇOS", "codigoClasse": 3510, "nomeClasse": "EQUIPAMENTOS DE LAVANDERIA E LAVAGEM A SECO", "codigoPdm": 3089, "nomePdm": "ASPERGIDOR DE LAVANDERIA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3540: HTTP 200, total 34, 34 nesta página; exemplo: [{"codigoGrupo": 35, "nomeGrupo": "EQUIPAMENTOS COMERCIAIS E DE SERVIÇOS", "codigoClasse": 3540, "nomeClasse": "MÁQUINAS DE EMBALAR E EMPACOTAR", "codigoPdm": 6782, "nomePdm": "EQUIPAMENTO EMBALAGEM PALETES", "statusPdm": true, "dataHoraAtualizacao": "2023-02-02T03:00:00.266129"}]
- PDM 3590: HTTP 200, total 23, 23 nesta página; exemplo: [{"codigoGrupo": 35, "nomeGrupo": "EQUIPAMENTOS COMERCIAIS E DE SERVIÇOS", "codigoClasse": 3590, "nomeClasse": "EQUIPAMENTOS DIVERSOS PARA SERVIÇOS PROFISSIONAIS E  COMERCIAIS", "codigoPdm": 4344, "nomePdm": "CÂMARA FRIGORÍFICA PEÇAS / ACESSÓRIOS", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3600: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 36012: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3605: HTTP 200, total 66, 66 nesta página; exemplo: [{"codigoGrupo": 36, "nomeGrupo": "MÁQUINAS PARA INDÚSTRIAS ESPECIALIZADAS", "codigoClasse": 3605, "nomeClasse": "MÁQUINAS E EQUIPAMENTOS PARA PRODUTOS ALIMENTÍCIOS", "codigoPdm": 3864, "nomePdm": "BRILHADOR DE ARROZ ( POLIDOR DE ARROZ )", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3606: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3612: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3614: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3616: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3618: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3619: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3622: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3624: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3634: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3699: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3700: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3703: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3704: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3709: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3711: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3716: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3720: HTTP 200, total 31, 31 nesta página; exemplo: [{"codigoGrupo": 37, "nomeGrupo": "MÁQUINAS E EQUIPAMENTOS AGRÍCOLAS", "codigoClasse": 3720, "nomeClasse": "EQUIPAMENTO DE COLHEITA", "codigoPdm": 10899, "nomePdm": "PLATAFORMA - COLHEITA CEREAIS", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3900: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 39000: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 39016: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3906: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 39100: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 39119: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 39149: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3916: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3919: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3920: HTTP 200, total 23, 23 nesta página; exemplo: [{"codigoGrupo": 39, "nomeGrupo": "EQUIPAMENTOS PARA MANUSEIO DE MATERIAL", "codigoClasse": 3920, "nomeClasse": "EQUIPAMENTOS NÃO AUTOPROPULSIONADO PARA MOVIMENTAÇÃO  DE  MATERIAIS", "codigoPdm": 10575, "nomePdm": "PEDAL DE CARRINHO HIDRAULICO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3921: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3923: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3925: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3926: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3927: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3928: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3929: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3932: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3937: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3941: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3951: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3952: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3958: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3959: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3961: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3963: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3964: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3970: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3971: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3972: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3973: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3974: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3985: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3987: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 3990: HTTP 200, total 23, 23 nesta página; exemplo: [{"codigoGrupo": 39, "nomeGrupo": "EQUIPAMENTOS PARA MANUSEIO DE MATERIAL", "codigoClasse": 3990, "nomeClasse": "EQUIPAMENTOS DIVERSOS PARA MOVIMENTAÇÃO DE MATERIAIS", "codigoPdm": 3232, "nomePdm": "BALANCIM INDIVIDUAL / CADEIRA SUSPENSA ( EPI )", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 3992: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 4: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 4000: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 4001: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 4008: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 4012: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 4020: HTTP 200, total 24, 24 nesta página; exemplo: [{"codigoGrupo": 40, "nomeGrupo": "CORDAS, CABOS, CORRENTES E SEUS ACESSÓRIOS", "codigoClasse": 4020, "nomeClasse": "CABOS DE FIBRA, CORDOALHAS E BARBANTES", "codigoPdm": 3324, "nomePdm": "BARBANTE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4110: HTTP 200, total 40, 40 nesta página; exemplo: [{"codigoGrupo": 41, "nomeGrupo": "EQUIPAMENTOS PARA REFRIGERAÇÃO, AR CONDICIONADO E CIRCULAÇÃODE AR", "codigoClasse": 4110, "nomeClasse": "EQUIPAMENTO PARA REFRIGERAÇÃO", "codigoPdm": 270, "nomePdm": "REFRIGERADOR ALIMENTOS", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4120: HTTP 200, total 9, 9 nesta página; exemplo: [{"codigoGrupo": 41, "nomeGrupo": "EQUIPAMENTOS PARA REFRIGERAÇÃO, AR CONDICIONADO E CIRCULAÇÃODE AR", "codigoClasse": 4120, "nomeClasse": "EQUIPAMENTO DE AR CONDICIONADO", "codigoPdm": 687, "nomePdm": "AR CONDICIONADO PORTÁTIL", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4140: HTTP 200, total 30, 30 nesta página; exemplo: [{"codigoGrupo": 41, "nomeGrupo": "EQUIPAMENTOS PARA REFRIGERAÇÃO, AR CONDICIONADO E CIRCULAÇÃODE AR", "codigoClasse": 4140, "nomeClasse": "VENTILADORES, CIRCULADORES DE AR E VENTOINHAS", "codigoPdm": 705, "nomePdm": "EXAUSTOR CENTRÍFUGO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4150: HTTP 200, total 1, 1 nesta página; exemplo: [{"codigoGrupo": 41, "nomeGrupo": "EQUIPAMENTOS PARA REFRIGERAÇÃO, AR CONDICIONADO E CIRCULAÇÃODE AR", "codigoClasse": 4150, "nomeClasse": "TUBOS DE TURBILHONAMENTO E OUTROS TUBOS  RELACIONADOS  À  REFRIGERAÇÃO", "codigoPdm": 16938, "nomePdm": "TUBOS DE TURBILHONAMENTO E OUTROS TUBOS RELACIONADOS  À  RE-FRIGERAÇÃO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4160: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 4210: HTTP 200, total 61, 61 nesta página; exemplo: [{"codigoGrupo": 42, "nomeGrupo": "EQUIPAMENTO PARA COMBATE A INCÊNDIO, RESGATE E SEGURANÇA", "codigoClasse": 4210, "nomeClasse": "EQUIPAMENTOS PARA COMBATE A INCÊNDIO", "codigoPdm": 3524, "nomePdm": "BICO ASPERSOR MANGUEIRA COMBATE A INCÊNDIO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4240: HTTP 200, total 125, 125 nesta página; exemplo: [{"codigoGrupo": 42, "nomeGrupo": "EQUIPAMENTO PARA COMBATE A INCÊNDIO, RESGATE E SEGURANÇA", "codigoClasse": 4240, "nomeClasse": "EQUIPAMENTO PARA SEGURANÇA E SALVAMENTO", "codigoPdm": 2740, "nomePdm": "MÁSCARA AUTÔNOMA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4310: HTTP 200, total 30, 30 nesta página; exemplo: [{"codigoGrupo": 43, "nomeGrupo": "BOMBAS E COMPRESSORES", "codigoClasse": 4310, "nomeClasse": "BOMBAS E COMPRESSORES A VÁCUO", "codigoPdm": 3730, "nomePdm": "BOMBA CENTRIFUGA DE FLUXO MISTO VERTICAL", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4730: HTTP 200, total 86, 86 nesta página; exemplo: [{"codigoGrupo": 47, "nomeGrupo": "CANOS, TUBOS, MANGUEIRAS E ACESSÓRIOS", "codigoClasse": 4730, "nomeClasse": "ACESSÓRIOS E FERRAGENS ESPECIAIS PARA  MANGUEIRAS, CANOS  E TUBOS", "codigoPdm": 622, "nomePdm": "NIPLE PARA TUBOS CANOS - ROSCÁVEL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 4970: HTTP 200, total 1, 1 nesta página; exemplo: [{"codigoGrupo": 49, "nomeGrupo": "EQUIPAMENTOS PARA OFICINAS DE MANUTENÇÃO E REPAROS", "codigoClasse": 4970, "nomeClasse": "EQUIPAMENTO ESPECIALIZADO PARA MANUTENÇÃO E REPARO DE ARMAS MÚLTIPLAS GUIADAS", "codigoPdm": 17378, "nomePdm": "EQUIPAMENTO ESPECIALIZADO PARA MANUTENÇÃO E REPARO DE ARMAS MÚLTIPLAS GUIADAS", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5100: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 51000: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5105: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5110: HTTP 200, total 68, 68 nesta página; exemplo: [{"codigoGrupo": 51, "nomeGrupo": "FERRAMENTAS MANUAIS", "codigoClasse": 5110, "nomeClasse": "FERRAMENTAS MANUAIS DE CORTE, NÃO ACIONADAS POR FORÇA MOTRIZ", "codigoPdm": 627, "nomePdm": "SERROTE CARPINTEIRO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5120: HTTP 200, total 133, 133 nesta página; exemplo: [{"codigoGrupo": 51, "nomeGrupo": "FERRAMENTAS MANUAIS", "codigoClasse": 5120, "nomeClasse": "FERRAMENTAS MANUAIS SEM CORTE, NÃO ACIONADAS  POR  FORÇA  MOTRIZ", "codigoPdm": 597, "nomePdm": "CHAVE SOQUETE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5130: HTTP 200, total 45, 45 nesta página; exemplo: [{"codigoGrupo": 51, "nomeGrupo": "FERRAMENTAS MANUAIS", "codigoClasse": 5130, "nomeClasse": "FERRAMENTAS MANUAIS ACIONADAS POR FORÇA MOTRIZ", "codigoPdm": 2893, "nomePdm": "APERTADEIRA LEVE PARAFUSO PNEUMATICA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5180: HTTP 200, total 20, 20 nesta página; exemplo: [{"codigoGrupo": 51, "nomeGrupo": "FERRAMENTAS MANUAIS", "codigoClasse": 5180, "nomeClasse": "JOGOS E CONJUNTOS DE FERRAMENTAS MANUAIS", "codigoPdm": 5658, "nomePdm": "CONJUNTO ( KIT ) FERRAMENTA", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5200: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 52000: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5210: HTTP 200, total 89, 89 nesta página; exemplo: [{"codigoGrupo": 52, "nomeGrupo": "INSTRUMENTOS DE MEDIÇÃO", "codigoClasse": 5210, "nomeClasse": "INSTRUMENTOS DE MEDIÇÃO PARA ARTÍFICES", "codigoPdm": 2764, "nomePdm": "APARELHO DIGITAL DIAGNÓSTICO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5214: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5218: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5234: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5235: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5237: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5250: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5261: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5269: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5270: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5440: HTTP 200, total 14, 14 nesta página; exemplo: [{"codigoGrupo": 54, "nomeGrupo": "ESTRUTURAS E ANDAIMES PRÉ-FABRICADOS", "codigoClasse": 5440, "nomeClasse": "EQUIPAMENTOS PARA MONTAGEM DE ANDAIME E FORMAS DE CONCRETO", "codigoPdm": 765, "nomePdm": "ESCADA DOMÉSTICA", "statusPdm": true, "dataHoraAtualizacao": "2022-12-10T03:00:00.175347"}]
- PDM 545: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 546: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5471: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 5510: HTTP 200, total 44, 44 nesta página; exemplo: [{"codigoGrupo": 55, "nomeGrupo": "TÁBUAS, ESQUADRIAS, COMPENSADOS E FOLHEADOS DE MADEIRA", "codigoClasse": 5510, "nomeClasse": "TÁBUAS E ARTIGOS CORRELATOS À BASE DE MADEIRA", "codigoPdm": 2632, "nomePdm": "APARA DE MADEIRA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5820: HTTP 200, total 21, 21 nesta página; exemplo: [{"codigoGrupo": 58, "nomeGrupo": "EQUIPAMENTOS DE COMUNICAÇÕES, DETEÇÃO E RADIAÇÃO COERENTE", "codigoClasse": 5820, "nomeClasse": "EQUIPAMENTOS PARA COMUNICAÇÃO POR RÁDIO E TELEVISÃO, EXCETO OS DE AERONAVES", "codigoPdm": 6732, "nomePdm": "EQUIPAMENTO RÁDIOCOMUNICACAO EM SHF", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5835: HTTP 200, total 24, 24 nesta página; exemplo: [{"codigoGrupo": 58, "nomeGrupo": "EQUIPAMENTOS DE COMUNICAÇÕES, DETEÇÃO E RADIAÇÃO COERENTE", "codigoClasse": 5835, "nomeClasse": "EQUIPAMENTOS PARA GRAVAÇÃO E REPRODUÇÃO DE SOM", "codigoPdm": 293, "nomePdm": "GRAVADOR SOM", "statusPdm": true, "dataHoraAtualizacao": "2022-08-04T03:00:00.403493"}]
- PDM 5836: HTTP 200, total 16, 16 nesta página; exemplo: [{"codigoGrupo": 58, "nomeGrupo": "EQUIPAMENTOS DE COMUNICAÇÕES, DETEÇÃO E RADIAÇÃO COERENTE", "codigoClasse": 5836, "nomeClasse": "EQUIPAMENTOS PARA GRAVAÇÃO E REPRODUÇÃO DE VÍDEO", "codigoPdm": 2683, "nomePdm": "ROLO PRESSOR", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5915: HTTP 200, total 7, 7 nesta página; exemplo: [{"codigoGrupo": 59, "nomeGrupo": "COMPONENTES DE EQUIPAMENTOS ELÉTRICOS E ELETRÔNICOS", "codigoClasse": 5915, "nomeClasse": "FILTROS E REDES", "codigoPdm": 12431, "nomePdm": "SUPRESSOR DE CORRENTE PARASITARIA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5920: HTTP 200, total 69, 69 nesta página; exemplo: [{"codigoGrupo": 59, "nomeGrupo": "COMPONENTES DE EQUIPAMENTOS ELÉTRICOS E ELETRÔNICOS", "codigoClasse": 5920, "nomeClasse": "FUSÍVEIS INTERRUPTORES, ISOLANTES E PROTETORES", "codigoPdm": 233, "nomePdm": "PROTETOR VARIAÇÃO TENSÃO", "statusPdm": true, "dataHoraAtualizacao": "2022-09-01T03:00:00.543801"}]
- PDM 5935: HTTP 200, total 70, 70 nesta página; exemplo: [{"codigoGrupo": 59, "nomeGrupo": "COMPONENTES DE EQUIPAMENTOS ELÉTRICOS E ELETRÔNICOS", "codigoClasse": 5935, "nomeClasse": "CONECTORES ELÉTRICOS", "codigoPdm": 486, "nomePdm": "TOMADA PISO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5965: HTTP 200, total 23, 23 nesta página; exemplo: [{"codigoGrupo": 59, "nomeGrupo": "COMPONENTES DE EQUIPAMENTOS ELÉTRICOS E ELETRÔNICOS", "codigoClasse": 5965, "nomeClasse": "FONES, MICROFONES E ALTO-FALANTES", "codigoPdm": 5562, "nomePdm": "CONE DE ALTO - FALANTE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5970: HTTP 200, total 43, 43 nesta página; exemplo: [{"codigoGrupo": 59, "nomeGrupo": "COMPONENTES DE EQUIPAMENTOS ELÉTRICOS E ELETRÔNICOS", "codigoClasse": 5970, "nomeClasse": "ISOLADORES ELÉTRICOS E MATERIAIS ISOLANTES", "codigoPdm": 506, "nomePdm": "ISOLADOR DESCARREGADOR CHIFRE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5975: HTTP 200, total 135, 135 nesta página; exemplo: [{"codigoGrupo": 59, "nomeGrupo": "COMPONENTES DE EQUIPAMENTOS ELÉTRICOS E ELETRÔNICOS", "codigoClasse": 5975, "nomeClasse": "FERRAGENS E SUPRIMENTOS DE ELETRICIDADE", "codigoPdm": 492, "nomePdm": "LUVA EMENDA COMPRESSÃO ESTANHADA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 5999: HTTP 200, total 56, 56 nesta página; exemplo: [{"codigoGrupo": 59, "nomeGrupo": "COMPONENTES DE EQUIPAMENTOS ELÉTRICOS E ELETRÔNICOS", "codigoClasse": 5999, "nomeClasse": "COMPONENTES ELÉTRICOS E ELETRÔNICOS DIVERSOS", "codigoPdm": 2768, "nomePdm": "APARELHO ELETRICO - ELIMINADOR INSETOS", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6110: HTTP 200, total 73, 73 nesta página; exemplo: [{"codigoGrupo": 61, "nomeGrupo": "CONDUTORES ELÉTRICOS E EQUIPAMENTOS PARA GERAÇÃO  E  DISTRI-BUIÇÃO DE ENERGIA", "codigoClasse": 6110, "nomeClasse": "EQUIPAMENTOS DE CONTROLE ELÉTRICO", "codigoPdm": 671, "nomePdm": "CHAVE FUSÍVEL REPETIDORA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6114: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6115: HTTP 200, total 24, 24 nesta página; exemplo: [{"codigoGrupo": 61, "nomeGrupo": "CONDUTORES ELÉTRICOS E EQUIPAMENTOS PARA GERAÇÃO  E  DISTRI-BUIÇÃO DE ENERGIA", "codigoClasse": 6115, "nomeClasse": "GERADORES E CONJUNTOS GERADORES ELÉTRICOS", "codigoPdm": 5751, "nomePdm": "CONJUNTO GERADOR ELETRICO - ACIONADO  CATA - VENTO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6130: HTTP 200, total 28, 28 nesta página; exemplo: [{"codigoGrupo": 61, "nomeGrupo": "CONDUTORES ELÉTRICOS E EQUIPAMENTOS PARA GERAÇÃO  E  DISTRI-BUIÇÃO DE ENERGIA", "codigoClasse": 6130, "nomeClasse": "CONVERSORES ELÉTRICOS ESTÁTICOS", "codigoPdm": 673, "nomePdm": "ACUMULADOR TENSÃO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6135: HTTP 200, total 17, 17 nesta página; exemplo: [{"codigoGrupo": 61, "nomeGrupo": "CONDUTORES ELÉTRICOS E EQUIPAMENTOS PARA GERAÇÃO  E  DISTRI-BUIÇÃO DE ENERGIA", "codigoClasse": 6135, "nomeClasse": "BATERIAS NAO RECARREGÁVEIS", "codigoPdm": 605, "nomePdm": "ACUMULADOR ELÉTRICO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6140: HTTP 200, total 24, 24 nesta página; exemplo: [{"codigoGrupo": 61, "nomeGrupo": "CONDUTORES ELÉTRICOS E EQUIPAMENTOS PARA GERAÇÃO  E  DISTRI-BUIÇÃO DE ENERGIA", "codigoClasse": 6140, "nomeClasse": "BATERIAS RECARREGÁVEIS", "codigoPdm": 3462, "nomePdm": "BATERIA TELEFONE CELULAR", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6260: HTTP 200, total 14, 14 nesta página; exemplo: [{"codigoGrupo": 62, "nomeGrupo": "EQUIPAMENTOS DE ILUMINAÇÃO E LÂMPADAS", "codigoClasse": 6260, "nomeClasse": "EQUIPAMENTOS DE ILUMINAÇÃO NÃO ELÉTRICOS", "codigoPdm": 679, "nomePdm": "VELA ILUMINAÇÃO", "statusPdm": true, "dataHoraAtualizacao": "2023-04-27T02:59:59.271532"}]
- PDM 631: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6310: HTTP 200, total 19, 19 nesta página; exemplo: [{"codigoGrupo": 63, "nomeGrupo": "SISTEMAS DE ALARME, SINALIZAÇÃO E DETECÇÃO PARA SEGURANÇA", "codigoClasse": 6310, "nomeClasse": "SISTEMA DE SINALIZAÇÃO DE TRÁFEGO E TRÂNSITO", "codigoPdm": 4124, "nomePdm": "CAIXA COMANDO SINALEIRA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 632: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6321: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6350: HTTP 200, total 115, 115 nesta página; exemplo: [{"codigoGrupo": 63, "nomeGrupo": "SISTEMAS DE ALARME, SINALIZAÇÃO E DETECÇÃO PARA SEGURANÇA", "codigoClasse": 6350, "nomeClasse": "SISTEMAS DIVERSOS DE SINALIZAÇÃO, ALARME E DETECÇÃO PARA  SEGURANÇA", "codigoPdm": 2627, "nomePdm": "ANUNCIADORES DE ALARME", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6411: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6413: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6414: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6429: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 643: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6430: HTTP 200, total 1, 1 nesta página; exemplo: [{"codigoGrupo": 64, "nomeGrupo": "MEDICAMENTOS, DROGAS E PRODUTOS BIOLOGICOS", "codigoClasse": 6430, "nomeClasse": "MEDICAMENTOS PARA HORMONIOS, EXCETO SEXUAIS E METABOLISMO", "codigoPdm": 17126, "nomePdm": "MEDICAMENTOS PARA HORMONIOS, EXCETO SEXUAIS E METABOLISMO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6435: HTTP 200, total 1, 1 nesta página; exemplo: [{"codigoGrupo": 64, "nomeGrupo": "MEDICAMENTOS, DROGAS E PRODUTOS BIOLOGICOS", "codigoClasse": 6435, "nomeClasse": "MEDICAMENTOS PARA QUIMIOTERAPIA", "codigoPdm": 17127, "nomePdm": "MEDICAMENTOS PARA QUIMIOTERAPIA", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6437: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6441: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6447: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6453: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6463: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6466: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6467: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6472: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6480: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6505: HTTP 200, total 1901, 500 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6505, "nomeClasse": "DROGAS E MEDICAMENTOS", "codigoPdm": 348, "nomePdm": "CIMETIDINA", "statusPdm": true, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 6508: HTTP 200, total 17, 17 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6508, "nomeClasse": "COSMÉTICOS E ARTIGOS DE TOUCADOR DE NATUREZA MEDICINAL", "codigoPdm": 375, "nomePdm": "PROTETOR SOLAR", "statusPdm": true, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 6515: HTTP 200, total 1378, 500 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6515, "nomeClasse": "INSTRUMENTOS, EQUIPAMENTOS E SUPRIMENTOS MÉDICOS  E  CIRÚRGICOS", "codigoPdm": 384, "nomePdm": "CUBA", "statusPdm": false, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 6518: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6519: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6520: HTTP 200, total 444, 444 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6520, "nomeClasse": "INSTRUMENTOS, EQUIPAMENTOS E SUPRIMENTOS DENTÁRIOS", "codigoPdm": 378, "nomePdm": "AMALGAMADOR", "statusPdm": false, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 6521: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6525: HTTP 200, total 122, 122 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6525, "nomeClasse": "EQUIPAMENTOS E SUPRIMENTOS DE RAIOS-X DE USO  MÉDICO,  DENTÁRIO E VETERINÁRIO", "codigoPdm": 407, "nomePdm": "FILME PARA RAIOS-X", "statusPdm": false, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 6530: HTTP 200, total 257, 257 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6530, "nomeClasse": "MOBILIÁRIO, EQUIPAMENTOS, UTENSÍLIOS E  SUPRIMENTOS  HOSPITALARES", "codigoPdm": 381, "nomePdm": "CADEIRA RODA (CONSULTAR INC 04076)", "statusPdm": false, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 6531: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6532: HTTP 200, total 43, 43 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6532, "nomeClasse": "VESTUÁRIO HOSPITALAR E CIRÚRGICO E ITENS CORRELATOS DE  FINALIDADES ESPECIAIS", "codigoPdm": 421, "nomePdm": "LUVA PARA PROCEDIMENTO NÃO CIRÚRGICO ( VER NOVO PDM 30247 )", "statusPdm": false, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 6550: HTTP 200, total 122, 122 nesta página; exemplo: [{"codigoGrupo": 65, "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "codigoClasse": 6550, "nomeClasse": "SUBSTÂNCIAS PARA DIAGNÓSTICO \"IN VITRO\",  REAGENTES,  CONJUNTOS E JOGOS PARA TESTE", "codigoPdm": 402, "nomePdm": "TIRA REAGENTE", "statusPdm": true, "dataHoraAtualizacao": "2026-06-10T11:28:28.238096"}]
- PDM 661: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6625: HTTP 200, total 97, 97 nesta página; exemplo: [{"codigoGrupo": 66, "nomeGrupo": "INSTRUMENTOS E EQUIPAMENTOS DE LABORATÓRIO", "codigoClasse": 6625, "nomeClasse": "INSTRUMENTO DE TESTE E DE MEDIÇÃO DE PROPRIEDADES ELÉTRICAS E ELETRÔNICAS", "codigoPdm": 4258, "nomePdm": "CALIBRADOR NÍVEL ÁUDIO - ANALISADOR ESPECTROS", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6640: HTTP 200, total 539, 500 nesta página; exemplo: [{"codigoGrupo": 66, "nomeGrupo": "INSTRUMENTOS E EQUIPAMENTOS DE LABORATÓRIO", "codigoClasse": 6640, "nomeClasse": "EQUIPAMENTOS E ARTIGOS DE LABORATÓRIO", "codigoPdm": 515, "nomePdm": "BALÃO VOLUMÉTRICO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6641: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6650: HTTP 200, total 38, 38 nesta página; exemplo: [{"codigoGrupo": 66, "nomeGrupo": "INSTRUMENTOS E EQUIPAMENTOS DE LABORATÓRIO", "codigoClasse": 6650, "nomeClasse": "INSTRUMENTOS ÓTICOS, EQUIPAMENTOS DE TESTE, COMPONENTES  E ACESSÓRIOS", "codigoPdm": 3166, "nomePdm": "AZIMUTE TELESCOPICO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6670: HTTP 200, total 25, 25 nesta página; exemplo: [{"codigoGrupo": 66, "nomeGrupo": "INSTRUMENTOS E EQUIPAMENTOS DE LABORATÓRIO", "codigoClasse": 6670, "nomeClasse": "ESCALAS E BALANÇAS", "codigoPdm": 491, "nomePdm": "BALANÇA COMERCIAL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6695: HTTP 200, total 56, 56 nesta página; exemplo: [{"codigoGrupo": 66, "nomeGrupo": "INSTRUMENTOS E EQUIPAMENTOS DE LABORATÓRIO", "codigoClasse": 6695, "nomeClasse": "INSTRUMENTOS COMBINADOS DIVERSOS", "codigoPdm": 2684, "nomePdm": "APARELHO CONTROLE COAGULAÇÃO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6730: HTTP 200, total 26, 26 nesta página; exemplo: [{"codigoGrupo": 67, "nomeGrupo": "EQUIPAMENTOS FOTOGRÁFICOS", "codigoClasse": 6730, "nomeClasse": "EQUIPAMENTO PARA PROJEÇÃO FOTOGRÁFICA", "codigoPdm": 2998, "nomePdm": "ARMAÇÃO SLIDE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6810: HTTP 200, total 1969, 500 nesta página; exemplo: [{"codigoGrupo": 68, "nomeGrupo": "SUBSTÂNCIAS E PRODUTOS QUÍMICOS", "codigoClasse": 6810, "nomeClasse": "PRODUTOS QUÍMICOS", "codigoPdm": 474, "nomePdm": "LUMINOL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6840: HTTP 200, total 265, 265 nesta página; exemplo: [{"codigoGrupo": 68, "nomeGrupo": "SUBSTÂNCIAS E PRODUTOS QUÍMICOS", "codigoClasse": 6840, "nomeClasse": "PESTICIDAS E DESINFETANTES", "codigoPdm": 364, "nomePdm": "PARATIONA METÍLICA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 6850: HTTP 200, total 97, 97 nesta página; exemplo: [{"codigoGrupo": 68, "nomeGrupo": "SUBSTÂNCIAS E PRODUTOS QUÍMICOS", "codigoClasse": 6850, "nomeClasse": "ESPECIALIDADES QUÍMICAS DIVERSAS", "codigoPdm": 739, "nomePdm": "NITRATO DE PRATA SOLUÇÃO (VER CLASSE 6810)", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 691: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 692: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 6940: HTTP 200, total 13, 13 nesta página; exemplo: [{"codigoGrupo": 69, "nomeGrupo": "APARELHOS E ACESSÓRIOS PARA TREINAMENTO", "codigoClasse": 6940, "nomeClasse": "ACESSÓRIOS PARA TREINAMENTO DE COMUNICAÇÕES", "codigoPdm": 2714, "nomePdm": "APARELHO INSTRUÇÃO DE COMUNICAÇÃO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7010: HTTP 200, total 31, 31 nesta página; exemplo: [{"codigoGrupo": 70, "nomeGrupo": "INFORMÁTICA - EQUIPAMENTOS,  PEÇAS, ACESSÓRIOS E SUPRIMENTOSDE TIC", "codigoClasse": 7010, "nomeClasse": "COMPUTADORES", "codigoPdm": 239, "nomePdm": "\"SERVIDOR IMPRESSÃO\"", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7030: HTTP 200, total 20, 20 nesta página; exemplo: [{"codigoGrupo": 70, "nomeGrupo": "INFORMÁTICA - EQUIPAMENTOS,  PEÇAS, ACESSÓRIOS E SUPRIMENTOSDE TIC", "codigoClasse": 7030, "nomeClasse": "EQUIPAMENTOS DE ARMAZENAMENTO DE DADOS", "codigoPdm": 242, "nomePdm": "TORRE CD ROM", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7035: HTTP 200, total 9, 9 nesta página; exemplo: [{"codigoGrupo": 70, "nomeGrupo": "INFORMÁTICA - EQUIPAMENTOS,  PEÇAS, ACESSÓRIOS E SUPRIMENTOSDE TIC", "codigoClasse": 7035, "nomeClasse": "EQUIPAMENTOS SUPORTES DE PROCESSAMENTO AUTOMÁTICO DE DADOS", "codigoPdm": 4125, "nomePdm": "CAIXA DE CONCENTRADOR DE TECLADO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7050: HTTP 200, total 19, 19 nesta página; exemplo: [{"codigoGrupo": 70, "nomeGrupo": "INFORMÁTICA - EQUIPAMENTOS,  PEÇAS, ACESSÓRIOS E SUPRIMENTOSDE TIC", "codigoClasse": 7050, "nomeClasse": "EQUIPAMENTOS DE REDE DE TIC - LOCAL E REMOTA", "codigoPdm": 3114, "nomePdm": "ATIVADOR DE LEITORA / COPIADORA  DE MICROFILME SISTEMA COM", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7060: HTTP 200, total 82, 82 nesta página; exemplo: [{"codigoGrupo": 70, "nomeGrupo": "INFORMÁTICA - EQUIPAMENTOS,  PEÇAS, ACESSÓRIOS E SUPRIMENTOSDE TIC", "codigoClasse": 7060, "nomeClasse": "PEÇAS E ACESSÓRIOS PARA COMPUTADORES", "codigoPdm": 3436, "nomePdm": "BASTIDOR EQUIPAMENTO PROCESSAMENTO DADOS", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7080: HTTP 200, total 18, 18 nesta página; exemplo: [{"codigoGrupo": 70, "nomeGrupo": "INFORMÁTICA - EQUIPAMENTOS,  PEÇAS, ACESSÓRIOS E SUPRIMENTOSDE TIC", "codigoClasse": 7080, "nomeClasse": "PEÇAS, ACESSÓRIOS E FERRAMENTAS PARA REDES DE TIC", "codigoPdm": 13991, "nomePdm": "CARTÃO REDE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7099: HTTP 200, total 10, 10 nesta página; exemplo: [{"codigoGrupo": 70, "nomeGrupo": "INFORMÁTICA - EQUIPAMENTOS,  PEÇAS, ACESSÓRIOS E SUPRIMENTOSDE TIC", "codigoClasse": 7099, "nomeClasse": "OUTROS", "codigoPdm": 11246, "nomePdm": "PROGRAMA ( SOFTWARE ) DE SISTEMA INTERPRETADOR", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7105: HTTP 200, total 64, 64 nesta página; exemplo: [{"codigoGrupo": 71, "nomeGrupo": "MOBILIÁRIOS", "codigoClasse": 7105, "nomeClasse": "MOBILIÁRIO DOMÉSTICO", "codigoPdm": 327, "nomePdm": "ARCA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 711: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 7110: HTTP 200, total 98, 98 nesta página; exemplo: [{"codigoGrupo": 71, "nomeGrupo": "MOBILIÁRIOS", "codigoClasse": 7110, "nomeClasse": "MOBILIÁRIO PARA ESCRITÓRIO", "codigoPdm": 310, "nomePdm": "ARQUIVO ESCRITÓRIO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7195: HTTP 200, total 86, 86 nesta página; exemplo: [{"codigoGrupo": 71, "nomeGrupo": "MOBILIÁRIOS", "codigoClasse": 7195, "nomeClasse": "MOBILIÁRIOS DIVERSOS E ACESSÓRIOS", "codigoPdm": 343, "nomePdm": "POLTRONA AUDITÓRIO DOBRÁVEL COM PRANCHETA", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 721: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 7210: HTTP 200, total 42, 42 nesta página; exemplo: [{"codigoGrupo": 72, "nomeGrupo": "UTENSILIOS E UTILIDADES DE USO DOMESTICO E COMERCIAL", "codigoClasse": 7210, "nomeClasse": "UTENSÍLIOS DOMÉSTICOS", "codigoPdm": 2996, "nomePdm": "ARMAÇÃO CORTINADO USO DOMÉSTICO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7240: HTTP 200, total 48, 48 nesta página; exemplo: [{"codigoGrupo": 72, "nomeGrupo": "UTENSILIOS E UTILIDADES DE USO DOMESTICO E COMERCIAL", "codigoClasse": 7240, "nomeClasse": "RECEPIENTES PARA USO DOMÉSTICO E COMERCIAL", "codigoPdm": 762, "nomePdm": "CESTO ROUPA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7290: HTTP 200, total 49, 49 nesta página; exemplo: [{"codigoGrupo": 72, "nomeGrupo": "UTENSILIOS E UTILIDADES DE USO DOMESTICO E COMERCIAL", "codigoClasse": 7290, "nomeClasse": "UTENSÍLIOS COMERCIAIS E DOMÉSTICOS DIVERSOS", "codigoPdm": 766, "nomePdm": "LAREIRA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7310: HTTP 200, total 59, 59 nesta página; exemplo: [{"codigoGrupo": 73, "nomeGrupo": "EQUIPAMENTOS PARA PREPARAR E SERVIR ALIMENTOS", "codigoClasse": 7310, "nomeClasse": "EQUIPAMENTOS PARA COZINHAR, ASSAR E SERVIR ALIMENTOS", "codigoPdm": 2928, "nomePdm": "AQUECEDOR DE MARMITA", "statusPdm": true, "dataHoraAtualizacao": "2023-04-13T02:59:58.898734"}]
- PDM 7312: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 732: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 7320: HTTP 200, total 29, 29 nesta página; exemplo: [{"codigoGrupo": 73, "nomeGrupo": "EQUIPAMENTOS PARA PREPARAR E SERVIR ALIMENTOS", "codigoClasse": 7320, "nomeClasse": "EQUIPAMENTOS E APARELHOS DE COZINHA", "codigoPdm": 3443, "nomePdm": "BATEDEIRA ELETRICA DE BOLO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7330: HTTP 200, total 89, 89 nesta página; exemplo: [{"codigoGrupo": 73, "nomeGrupo": "EQUIPAMENTOS PARA PREPARAR E SERVIR ALIMENTOS", "codigoClasse": 7330, "nomeClasse": "UTENSÍLIOS E FERRAMENTAS MANUAIS DE COZINHA", "codigoPdm": 3193, "nomePdm": "BACIA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7340: HTTP 200, total 24, 24 nesta página; exemplo: [{"codigoGrupo": 73, "nomeGrupo": "EQUIPAMENTOS PARA PREPARAR E SERVIR ALIMENTOS", "codigoClasse": 7340, "nomeClasse": "CUTELARIA E TALHERES", "codigoPdm": 7926, "nomePdm": "GARFO PARA FRITURA", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7350: HTTP 200, total 61, 61 nesta página; exemplo: [{"codigoGrupo": 73, "nomeGrupo": "EQUIPAMENTOS PARA PREPARAR E SERVIR ALIMENTOS", "codigoClasse": 7350, "nomeClasse": "LOUÇA E ARTIGOS DE MESA", "codigoPdm": 3074, "nomePdm": "ARTIGO DE PLASTICO PARA MESA", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7360: HTTP 200, total 20, 20 nesta página; exemplo: [{"codigoGrupo": 73, "nomeGrupo": "EQUIPAMENTOS PARA PREPARAR E SERVIR ALIMENTOS", "codigoClasse": 7360, "nomeClasse": "JOGOS, CONJUNTOS  E  EQUIPAMENTOS PARA PREPARAR E SERVIR ALIMENTOS", "codigoPdm": 2663, "nomePdm": "APARELHO COMPLETO SERVIÇO DE CAFÉ", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7420: HTTP 200, total 7, 7 nesta página; exemplo: [{"codigoGrupo": 74, "nomeGrupo": "MÁQUINAS PARA ESCRITÓRIO, SISTEMAS DE PROCESSAMENTO DE  TEX-TO E FICHÁRIOS DE CLASSIFICAÇÃO VISÍVEL", "codigoClasse": 7420, "nomeClasse": "MÁQUINAS DE CONTABILIDADE E DE CALCULAR", "codigoPdm": 299, "nomePdm": "MÁQUINA CONTABILIDADE", "statusPdm": true, "dataHoraAtualizacao": "2023-01-06T03:00:00.61862"}]
- PDM 7510: HTTP 200, total 270, 270 nesta página; exemplo: [{"codigoGrupo": 75, "nomeGrupo": "UTENSÍLIOS DE ESCRITÓRIO E MATERIAL DE EXPEDIENTE", "codigoClasse": 7510, "nomeClasse": "ARTIGOS PARA ESCRITÓRIO", "codigoPdm": 269, "nomePdm": "SACO DOCUMENTO", "statusPdm": true, "dataHoraAtualizacao": "2023-03-01T02:59:59.43723"}]
- PDM 7520: HTTP 200, total 111, 111 nesta página; exemplo: [{"codigoGrupo": 75, "nomeGrupo": "UTENSÍLIOS DE ESCRITÓRIO E MATERIAL DE EXPEDIENTE", "codigoClasse": 7520, "nomeClasse": "ACESSÓRIOS E DISPOSITIVOS PARA ESCRITÓRIO", "codigoPdm": 281, "nomePdm": "CARTUCHO CANETA TINTEIRO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7540: HTTP 200, total 89, 89 nesta página; exemplo: [{"codigoGrupo": 75, "nomeGrupo": "UTENSÍLIOS DE ESCRITÓRIO E MATERIAL DE EXPEDIENTE", "codigoClasse": 7540, "nomeClasse": "FORMULÁRIOS PADRONIZADOS", "codigoPdm": 3596, "nomePdm": "BLOCO COMUNICAÇÂO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7690: HTTP 200, total 19, 19 nesta página; exemplo: [{"codigoGrupo": 76, "nomeGrupo": "LIVROS, MAPAS E OUTRAS PUBLICAÇÕES", "codigoClasse": 7690, "nomeClasse": "IMPRESSOS DIVERSOS", "codigoPdm": 8306, "nomePdm": "IMPRESSO PRONTO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7730: HTTP 200, total 22, 22 nesta página; exemplo: [{"codigoGrupo": 77, "nomeGrupo": "INSTRUMENTOS MUSICAIS, FONÓGRAFOS E RÁDIOS DOMÉSTICOS", "codigoClasse": 7730, "nomeClasse": "FONÓGRAFOS, RÁDIOS E TELEVISORES DE TIPO DOMÉSTICO", "codigoPdm": 2864, "nomePdm": "APARELHO RAIO LASER PARA REPRODUÇÃO DISCO SONORO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7810: HTTP 200, total 72, 72 nesta página; exemplo: [{"codigoGrupo": 78, "nomeGrupo": "EQUIPAMENTOS PARA RECREAÇÃO E DESPORTOS", "codigoClasse": 7810, "nomeClasse": "EQUIPAMENTO PARA ATLETISMO E DESPORTO", "codigoPdm": 2629, "nomePdm": "ANZOL DE PESCARIA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7830: HTTP 200, total 53, 53 nesta página; exemplo: [{"codigoGrupo": 78, "nomeGrupo": "EQUIPAMENTOS PARA RECREAÇÃO E DESPORTOS", "codigoClasse": 7830, "nomeClasse": "EQUIPAMENTO PARA GINÁSTICA E RECREAÇÃO", "codigoPdm": 2649, "nomePdm": "APARELHO APOLO DE GINÁSTICA / COMPONENTES", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7910: HTTP 200, total 16, 16 nesta página; exemplo: [{"codigoGrupo": 79, "nomeGrupo": "EQUIPAMENTOS E MATERIAIS PARA LIMPEZA", "codigoClasse": 7910, "nomeClasse": "ENCERADEIRAS E ASPIRADORES DE PÓ", "codigoPdm": 3093, "nomePdm": "ASPIRADOR PO - LIVRO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7920: HTTP 200, total 44, 44 nesta página; exemplo: [{"codigoGrupo": 79, "nomeGrupo": "EQUIPAMENTOS E MATERIAIS PARA LIMPEZA", "codigoClasse": 7920, "nomeClasse": "VASSOURAS, ESCOVAS, RODOS, ESPONJAS E ESFREGÕES", "codigoPdm": 7630, "nomePdm": "FLANELA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 7930: HTTP 200, total 59, 59 nesta página; exemplo: [{"codigoGrupo": 79, "nomeGrupo": "EQUIPAMENTOS E MATERIAIS PARA LIMPEZA", "codigoClasse": 7930, "nomeClasse": "COMPOSTOS E PREPARADOS PARA LIMPEZA E POLIMENTO", "codigoPdm": 715, "nomePdm": "ÁLCOOL ETÍLICO LIMPEZA DE AMBIENTES", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8010: HTTP 200, total 80, 80 nesta página; exemplo: [{"codigoGrupo": 80, "nomeGrupo": "PINCÉIS, TINTAS, VEDANTES E ADESIVOS", "codigoClasse": 8010, "nomeClasse": "TINTAS, VERNIZES E PRODUTOS CORRELATOS", "codigoPdm": 8030, "nomePdm": "GOMA GRÁFICA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8020: HTTP 200, total 15, 15 nesta página; exemplo: [{"codigoGrupo": 80, "nomeGrupo": "PINCÉIS, TINTAS, VEDANTES E ADESIVOS", "codigoClasse": 8020, "nomeClasse": "PINCEL PARA ARTISTAS E PINTORES", "codigoPdm": 4034, "nomePdm": "CABO ROLO DE PINTURA", "statusPdm": true, "dataHoraAtualizacao": "2023-08-16T02:59:59.915522"}]
- PDM 8040: HTTP 200, total 40, 40 nesta página; exemplo: [{"codigoGrupo": 80, "nomeGrupo": "PINCÉIS, TINTAS, VEDANTES E ADESIVOS", "codigoClasse": 8040, "nomeClasse": "ADESIVOS", "codigoPdm": 3262, "nomePdm": "BÁLSAMO DO CANADÁ", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8105: HTTP 200, total 38, 38 nesta página; exemplo: [{"codigoGrupo": 81, "nomeGrupo": "RECIPIENTES E MATERIAIS PARA ACONDICIONAMENTO E EMBALAGEM", "codigoClasse": 8105, "nomeClasse": "SACOS E BOLSAS", "codigoPdm": 3688, "nomePdm": "BOLSA DE ALGODAO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8115: HTTP 200, total 22, 22 nesta página; exemplo: [{"codigoGrupo": 81, "nomeGrupo": "RECIPIENTES E MATERIAIS PARA ACONDICIONAMENTO E EMBALAGEM", "codigoClasse": 8115, "nomeClasse": "CAIXAS, CAIXOTES E ENGRADADOS", "codigoPdm": 4129, "nomePdm": "CAIXA DE EMBALAGEM", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8120: HTTP 200, total 14, 14 nesta página; exemplo: [{"codigoGrupo": 81, "nomeGrupo": "RECIPIENTES E MATERIAIS PARA ACONDICIONAMENTO E EMBALAGEM", "codigoClasse": 8120, "nomeClasse": "CILINDROS COMERCIAIS E INDUSTRIAIS PARA GASES", "codigoPdm": 13977, "nomePdm": "VÁLVULA ESTABILIZADORA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8125: HTTP 200, total 10, 10 nesta página; exemplo: [{"codigoGrupo": 81, "nomeGrupo": "RECIPIENTES E MATERIAIS PARA ACONDICIONAMENTO E EMBALAGEM", "codigoClasse": 8125, "nomeClasse": "GARRAFAS E JARROS", "codigoPdm": 7823, "nomePdm": "FRASCO DE EXPEDICAO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8135: HTTP 200, total 54, 54 nesta página; exemplo: [{"codigoGrupo": 81, "nomeGrupo": "RECIPIENTES E MATERIAIS PARA ACONDICIONAMENTO E EMBALAGEM", "codigoClasse": 8135, "nomeClasse": "MATERIAIS A GRANEL PARA ACONDICIONAMENTO E EMBALAGEM", "codigoPdm": 2651, "nomePdm": "APARELHO ARQUEADOR DE FITA DE ACO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8145: HTTP 200, total 28, 28 nesta página; exemplo: [{"codigoGrupo": 81, "nomeGrupo": "RECIPIENTES E MATERIAIS PARA ACONDICIONAMENTO E EMBALAGEM", "codigoClasse": 8145, "nomeClasse": "RECIPIENTES ESPECIALIZADOS PARA TRANSPORTE E ARMAZENAGEM", "codigoPdm": 5793, "nomePdm": "AMPOLA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8205: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8305: HTTP 200, total 39, 39 nesta página; exemplo: [{"codigoGrupo": 83, "nomeGrupo": "TECIDOS, COUROS, PELES, AVIAMENTOS, BARRACAS E BANDEIRAS", "codigoClasse": 8305, "nomeClasse": "TECIDOS", "codigoPdm": 7845, "nomePdm": "FRISA ( TECIDO )", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 831: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8310: HTTP 200, total 9, 9 nesta página; exemplo: [{"codigoGrupo": 83, "nomeGrupo": "TECIDOS, COUROS, PELES, AVIAMENTOS, BARRACAS E BANDEIRAS", "codigoClasse": 8310, "nomeClasse": "FIOS E LINHAS", "codigoPdm": 17263, "nomePdm": "FIOS E LINHAS", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8315: HTTP 200, total 50, 50 nesta página; exemplo: [{"codigoGrupo": 83, "nomeGrupo": "TECIDOS, COUROS, PELES, AVIAMENTOS, BARRACAS E BANDEIRAS", "codigoClasse": 8315, "nomeClasse": "MIUDEZAS E AVIAMENTOS PARA COSTURA", "codigoPdm": 3830, "nomePdm": "BOTAO DE ESTOFAMENTO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 839: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8415: HTTP 200, total 41, 41 nesta página; exemplo: [{"codigoGrupo": 84, "nomeGrupo": "VESTUÁRIOS, EQUIPAMENTOS INDIVIDUAIS E INSÍGNIAS", "codigoClasse": 8415, "nomeClasse": "VESTUÁRIO PARA FINS ESPECIAIS", "codigoPdm": 4189, "nomePdm": "CALÇA - RASPA DE COURO ( EPI )", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8440: HTTP 200, total 16, 16 nesta página; exemplo: [{"codigoGrupo": 84, "nomeGrupo": "VESTUÁRIOS, EQUIPAMENTOS INDIVIDUAIS E INSÍGNIAS", "codigoClasse": 8440, "nomeClasse": "MEIAS, LUVAS E OUTROS COMPLEMENTOS DO VESTUARIO MASCULINO", "codigoPdm": 4193, "nomePdm": "CALÇADEIRA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8450: HTTP 200, total 10, 10 nesta página; exemplo: [{"codigoGrupo": 84, "nomeGrupo": "VESTUÁRIOS, EQUIPAMENTOS INDIVIDUAIS E INSÍGNIAS", "codigoClasse": 8450, "nomeClasse": "VESTUÁRIO INFANTO-JUVENIL E COMPLEMENTOS", "codigoPdm": 5288, "nomePdm": "COBERTURA CABEÇA INFANTIL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8465: HTTP 200, total 33, 33 nesta página; exemplo: [{"codigoGrupo": 84, "nomeGrupo": "VESTUÁRIOS, EQUIPAMENTOS INDIVIDUAIS E INSÍGNIAS", "codigoClasse": 8465, "nomeClasse": "EQUIPAMENTOS INDIVIDUAIS", "codigoPdm": 3067, "nomePdm": "ARTES MARCIAIS - ARTIGOS / ACESSÓRIOS / PROTETORES", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 851: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8510: HTTP 200, total 13, 13 nesta página; exemplo: [{"codigoGrupo": 85, "nomeGrupo": "ARTIGOS DE HIGIENE", "codigoClasse": 8510, "nomeClasse": "PERFUMES, ARTIGOS PARA TOALETE E TOUCADOR", "codigoPdm": 3076, "nomePdm": "ARTIGO DE TOUCADOR PARA EMBELEZAMENTO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 852: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8520: HTTP 200, total 13, 13 nesta página; exemplo: [{"codigoGrupo": 85, "nomeGrupo": "ARTIGOS DE HIGIENE", "codigoClasse": 8520, "nomeClasse": "SABONETES, ARTIGOS PARA BARBEAR E DENTIFRÍCIOS", "codigoPdm": 2677, "nomePdm": "APARELHO DE BARBEAR DESCARTAVEL", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8529: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 853: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8530: HTTP 200, total 34, 34 nesta página; exemplo: [{"codigoGrupo": 85, "nomeGrupo": "ARTIGOS DE HIGIENE", "codigoClasse": 8530, "nomeClasse": "ARTIGOS PARA HIGIENE PESSOAL", "codigoPdm": 2676, "nomePdm": "APARELHO BARBEAR", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8534: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8540: HTTP 200, total 11, 11 nesta página; exemplo: [{"codigoGrupo": 85, "nomeGrupo": "ARTIGOS DE HIGIENE", "codigoClasse": 8540, "nomeClasse": "ARTIGOS DE PAPEL PARA HIGIENE", "codigoPdm": 8122, "nomePdm": "GUARDANAPO DE PAPEL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 859: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 871: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8715: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 872: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8724: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 873: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8739: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 881: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8905: HTTP 200, total 58, 58 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8905, "nomeClasse": "CARNES, AVES E PEIXES", "codigoPdm": 3151, "nomePdm": "\"AVE CAÇA\"", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 891: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 8910: HTTP 200, total 29, 29 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8910, "nomeClasse": "OVOS E LATICÍNIOS", "codigoPdm": 5285, "nomePdm": "COALHO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8915: HTTP 200, total 92, 92 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8915, "nomeClasse": "FRUTAS, VERDURAS E LEGUMES", "codigoPdm": 3043, "nomePdm": "\"ARROZ IN - NATURA\"", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8920: HTTP 200, total 79, 79 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8920, "nomeClasse": "PRODUTOS DE PANIFICAÇÃO E CEREAIS", "codigoPdm": 3876, "nomePdm": "BROA DE FUBÁ", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8925: HTTP 200, total 54, 54 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8925, "nomeClasse": "AÇÚCAR, CONFEITOS, CASTANHAS, NOZES E SIMILARES", "codigoPdm": 4220, "nomePdm": "CALDA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8935: HTTP 200, total 4, 4 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8935, "nomeClasse": "SOPAS E CALDOS", "codigoPdm": 4233, "nomePdm": "CALDO TEMPERO CULINÁRIO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8940: HTTP 200, total 35, 35 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8940, "nomeClasse": "ALIMENTOS ESPECIAIS DIETÉTICOS E PREPARADOS ALIMENTÍCIOS", "codigoPdm": 4794, "nomePdm": "CESTA BÁSICA - GÊNEROS ALIMENTÍCIOS", "statusPdm": true, "dataHoraAtualizacao": "2023-07-01T02:59:59.490484"}]
- PDM 8945: HTTP 200, total 11, 11 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8945, "nomeClasse": "ÓLEOS E GORDURAS COMESTÍVEIS", "codigoPdm": 3315, "nomePdm": "BANHA DE ORIGEM ANIMAL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8950: HTTP 200, total 36, 36 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8950, "nomeClasse": "CONDIMENTOS E PRODUTOS CORRELATOS", "codigoPdm": 939, "nomePdm": "AZEITONA", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8955: HTTP 200, total 22, 22 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8955, "nomeClasse": "CAFÉ, CHÁ E CHOCOLATE", "codigoPdm": 4100, "nomePdm": "CAFE EM GRAO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8960: HTTP 200, total 13, 13 nesta página; exemplo: [{"codigoGrupo": 89, "nomeGrupo": "SUBSISTÊNCIA", "codigoClasse": 8960, "nomeClasse": "BEBIDAS NÃO ALCOÓLICAS", "codigoPdm": 7960, "nomePdm": "GELO - ESCAMA / FLOCOS", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 8990: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 911: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 929: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 931: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 9310: HTTP 200, total 103, 103 nesta página; exemplo: [{"codigoGrupo": 93, "nomeGrupo": "MATERIAIS MANUFATURADOS, NÃO METÁLICOS", "codigoClasse": 9310, "nomeClasse": "PAPÉIS E PAPELÕES", "codigoPdm": 10358, "nomePdm": "PAPEL GELATINA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 9311: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 9320: HTTP 200, total 24, 24 nesta página; exemplo: [{"codigoGrupo": 93, "nomeGrupo": "MATERIAIS MANUFATURADOS, NÃO METÁLICOS", "codigoClasse": 9320, "nomeClasse": "ARTIGOS DE BORRACHA", "codigoPdm": 3240, "nomePdm": "BALÃO INFLÁVEL GÁS", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 9330: HTTP 200, total 32, 32 nesta página; exemplo: [{"codigoGrupo": 93, "nomeGrupo": "MATERIAIS MANUFATURADOS, NÃO METÁLICOS", "codigoClasse": 9330, "nomeClasse": "ARTIGOS DE PLÁSTICO", "codigoPdm": 3320, "nomePdm": "BANHEIRA USO INFANTIL", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 9390: HTTP 200, total 49, 49 nesta página; exemplo: [{"codigoGrupo": 93, "nomeGrupo": "MATERIAIS MANUFATURADOS, NÃO METÁLICOS", "codigoClasse": 9390, "nomeClasse": "PRODUTOS DIVERSOS NÃO METÁLICOS", "codigoPdm": 3064, "nomePdm": "ESFERA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 941: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 942: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 943: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 9450: HTTP 200, total 3, 3 nesta página; exemplo: [{"codigoGrupo": 94, "nomeGrupo": "MATÉRIAS-PRIMAS NAO METÁLICAS", "codigoClasse": 9450, "nomeClasse": "RESÍDUOS NAO METÁLICOS, EXCETO OS TÊXTEIS", "codigoPdm": 17325, "nomePdm": "RESÍDUOS NAO METÁLICOS, EXCETO OS TÊXTEIS", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 969: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 979: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 9799: HTTP 200, total 0, 0 nesta página; exemplo: []
- PDM 9905: HTTP 200, total 48, 48 nesta página; exemplo: [{"codigoGrupo": 99, "nomeGrupo": "DIVERSOS", "codigoClasse": 9905, "nomeClasse": "CARTAZES, MOSTRUÁRIOS E PLACAS DE IDENTIFICAÇÃO", "codigoPdm": 3239, "nomePdm": "BALAO INFLAVEL A AR QUENTE PARA PROPAGANDA AEREA", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 9920: HTTP 200, total 21, 21 nesta página; exemplo: [{"codigoGrupo": 99, "nomeGrupo": "DIVERSOS", "codigoClasse": 9920, "nomeClasse": "ARTIGOS PARA FUMANTES", "codigoPdm": 4133, "nomePdm": "CAIXA FUMO DE CACHIMBO", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 9930: HTTP 200, total 18, 18 nesta página; exemplo: [{"codigoGrupo": 99, "nomeGrupo": "DIVERSOS", "codigoClasse": 9930, "nomeClasse": "EQUIPAMENTOS E ARTIGOS MORTUÁRIOS E DE CEMITÉRIO", "codigoPdm": 3692, "nomePdm": "BOLSA DE DESPOJO HUMANO", "statusPdm": false, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]
- PDM 9999: HTTP 200, total 67, 67 nesta página; exemplo: [{"codigoGrupo": 99, "nomeGrupo": "DIVERSOS", "codigoClasse": 9999, "nomeClasse": "ITENS DIVERSOS", "codigoPdm": 2743, "nomePdm": "APARELHO DE TAPE", "statusPdm": true, "dataHoraAtualizacao": "2021-10-16T09:21:41.961529"}]

Itens 6505: HTTP 200, total 12408, 500 nesta página.
```json
{"aplica_margem_preferencia": null, "codigoClasse": 6505, "codigoGrupo": 65, "codigoItem": 105864, "codigoPdm": 8811, "codigo_ncm": null, "dataHoraAtualizacao": "2021-10-16T09:43:08.030221", "descricaoItem": "ALDESLEUCINA, NOME: LEVONORGESTREL + ETINILESTRADIOL ", "descricao_ncm": null, "itemSustentavel": false, "nomeClasse": "DROGAS E MEDICAMENTOS", "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "nomePdm": "ALDESLEUCINA", "statusItem": false}
```
```json
{"aplica_margem_preferencia": true, "codigoClasse": 6505, "codigoGrupo": 65, "codigoItem": 386846, "codigoPdm": 10956, "codigo_ncm": "30049029", "dataHoraAtualizacao": "2021-10-16T09:43:08.030221", "descricaoItem": "POLICARBOFILA CÁLCICA, CONCENTRAÇÃO: 500 MG", "descricao_ncm": null, "itemSustentavel": false, "nomeClasse": "DROGAS E MEDICAMENTOS", "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "nomePdm": "POLICARBOFILA CÁLCICA", "statusItem": true}
```
```json
{"aplica_margem_preferencia": true, "codigoClasse": 6505, "codigoGrupo": 65, "codigoItem": 326124, "codigoPdm": 2595, "codigo_ncm": "30024129", "dataHoraAtualizacao": "2021-10-16T09:43:08.030221", "descricaoItem": "ANTÍGENO, TIPO: BETA-LACTOGLOBULINA , APLICAÇÃO: P/ TESTE DE PUNTURA , ASPECTO FÍSICO: LÍQUIDO ", "descricao_ncm": null, "itemSustentavel": false, "nomeClasse": "DROGAS E MEDICAMENTOS", "nomeGrupo": "EQUIPAMENTOS E ARTIGOS PARA USO MÉDICO, DENTÁRIO E VETERINÁRIO", "nomePdm": "ANTÍGENO", "statusItem": true}
```

## Resumo

- Chamadas: 438; bytes: 8.1 MB; ritmo 1 req/s.
- JSON bruto só em memória; nada gravado no dados.db.

