# Medição do vínculo órgão-comprador → órgão-publicador (Portão da onda)

**Data:** 09/09/2026 · **Executor:** sessão Cowork (Claude), chamadas ao PNCP feitas pelo
Chrome na máquina do Luiz — o container e a VM não têm rede para `pncp.gov.br`.
**Consulta:** `/api/search/?q=<molécula>&tipos_documento=<edital|contrato>&ordenacao=-data&tam_pagina=200&ufs=<UF>`,
**sem o CNPJ no `q`**, janela de 365 dias aplicada no cliente.
**Bruto:** `docs/_medicao_vinculo_bruto.psv`

## Veredito: **A HIPÓTESE PASSA** — e está provada, não só pontuada.

### A prova (não depende de score nenhum)
Consulta `TENECTEPLASE` + `ufs=CE`, registros do CNPJ `07954480000179`:

| orgao_cnpj | orgao_nome | unidade_codigo | unidade_nome |
|---|---|---|---|
| 07954480000179 | ESTADO DO CEARÁ | **240001** | **SECRETARIA DA SAUDE** |
| 07954480000179 | ESTADO DO CEARÁ | 943001 | GOVERNO DO ESTADO DO CEARÁ |

A Secretaria da Saúde do Ceará **publica no PNCP como unidade 240001 do órgão
ESTADO DO CEARÁ (CNPJ 07.954.480/0001-79)** e **fatura para nós como
07.954.571/0001-04**. O pós-filtro `OrgIdentifier.matches` (pncp_api.py:307) compara
esses dois CNPJs e descarta tudo. Não é uma hipótese: é o campo `unidade_nome`
dizendo o nome do nosso cliente.

### O caso que originou a investigação
`PEMBROLIZUMABE` + `ufs=CE`, sem CNPJ no `q`: **9+ registros**, entre eles

```
contrato | 240001 SECRETARIA DA SAUDE | 2026-08-21 | 07954480000179-2-030744/2026
contrato | 240001 SECRETARIA DA SAUDE | 2026-06-19 | 07954480000179-2-021633/2026
contrato | 240001 SECRETARIA DA SAUDE | 2026-05-02 | 07954480000179-2-012828/2026
contrato | 240001 SECRETARIA DA SAUDE | 2026-04-07 | 07954480000179-2-007853/2026
edital   | 943001 GOVERNO DO EST CEARA | 2026-01-14 | 07954480000179-1-025421/2025
```

O sistema respondeu "CONTRATO NOVO — NADA ACHADO" para esse mesmo par.
Quatro contratos assinados em 2026, um deles em 07/04/2026 — véspera do
`data_contrato` do nosso (08/04/2026).

## Portão, item a item
| | critério | resultado |
|---|---|---|
| A | ≥6 de 10 órgãos com candidato de 2+ sinais | **10/10** (2+ sinais) · **3/10** com sinal FORTE (nome ≥0,6 ou raiz não-genérica). Ver ressalva abaixo. |
| B | nº de controle PNCP real por candidato | **OK** — todos, em `_medicao_vinculo_bruto.psv` |
| C | ≤200 requisições | **60** (30 pares × 2 tipos), 0 erros |
| D | `dados.db` intacto | **OK** — SHA-256 idêntico antes e depois |
| E | candidatos só-raiz-genérica separados | **OK** — 2 casos (`00394429` Aeronáutica, `15126437` EBSERH), marcados |

### Ressalva honesta sobre o item A
O primeiro score que rodei pesava `JA_E_NOSSO_CLIENTE` como sinal de vínculo e dava
10/10 — estava **errado**: qualquer cliente nosso que publique naquela UF casa esse
sinal. Com o peso corrigido (nome dominante, UASG canônica e raiz não-genérica como
reforço), o automático acerta sozinho em **3 de 10**:

- `COMANDO DA AERONAUTICA` RJ `00394429017429` → `00394429000100` (nome 1.00)
- `COMANDO DO EXERCITO` RN `10295746000123` → **`00394452000103`** (nome 1.00, **raiz totalmente diferente** — a nossa base tem o Exército sob 10295746, o PNCP publica sob 00394452)
- `SECR DE SAUDE DO ESTADO DO CEARA` CE → `07954480000179` (nome 0.67, UASG 240001)

Nos outros 7 o candidato certo aparece na lista com folga (o ESTADO DO CEARÁ tem
17 a 52 achados contra 1-12 do segundo colocado), mas o score não decide sozinho —
**e não deve**: "o Hospital Geral de Fortaleza compra pelo Estado?" é julgamento humano.
Isso não reprova a onda; confirma o desenho de sugerir + aprovar.

## Consequência de desenho (mudança em relação ao plano)
1. **A UASG é a âncora certa, como o Luiz propôs** — `240001` é canônica de 6 dígitos.
   Aprovado o vínculo, nome e CNPJ podem mudar à vontade.
2. **`unidade_nome` é um eixo de casamento que já existe e não usamos.**
   `OrgIdentifier.matches` só olha `orgao_nome`/`unidade_nome`/`orgao_subrogado_nome`
   quando `kind=="nome"`; para `kind=="cnpj"` ele olha só `orgao_cnpj`. O nome da
   unidade dizia "SECRETARIA DA SAUDE" o tempo todo.
3. **Raiz de CNPJ não é o conserto principal.** No caso do Exército e no do Ceará as
   raízes são diferentes. Ela resolve matriz/filial, que é a minoria.
