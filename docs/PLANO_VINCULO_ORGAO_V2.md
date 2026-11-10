# Plano V2 — casamento de órgão no PNCP

**Data:** 10/09/2026 · Gatilho: o Luiz reprovou a fila de sugestões — "teve casos de
querer juntar marinha com exército, fundação municipal com secretaria estadual".
Antecedentes: `docs/historico/MEDICAO_VINCULO_ORGAO.md`, memória `cegueira_cnpj_publicador`,
`papeis_orgao_pncp`, `vinculos_orgao_implementacao`.

---

## 1. O QUE TEMOS HOJE

**Funcionando e provado**
- O diagnóstico: `contratos.cnpj` é a ponta contratual, nunca a publicadora. A SESA-CE
  publica como unidade 240001 do ESTADO DO CEARÁ. 96 de 146 órgãos com zero achado.
- `services/orgao_vinculos.py` — tabela, ciclo sugerir→aprovar→rejeitar, propagação
  para irmãos, expansão por UASG. 68 testes.
- `varrer()` monta a lista de identidades do grupo e corta achado de outra UF
  (`_so_da_uf_do_alvo`). 3 testes ponta a ponta com PNCP simulado.
- 4 rotas `/api/pncp/vinculos/*` + tela. Suíte: 486 passando.

**Construído mas nunca executado de verdade**
- `POST /vinculos/descobrir` (nem a VM nem o container alcançam o PNCP).
- Nenhum vínculo aprovado: na prática o sistema roda como antes.

**Reprovado pelo dono**
- A fila de 33 sugestões. É o objeto deste plano.

---

## 2. O QUE ESTÁ ERRADO (corrigir)

### B1 — `unidade_codigo` NÃO é chave nacional · **GRAVE**
Provado em 10/09/2026 no cadastro oficial do Compras.gov.br:

| onde | o código `240001` é |
|---|---|
| `/modulo-uasg/1_consultarUasg?codigoUasg=240001` | 1ª COMISSÃO BRASILEIRA DEMARCADORA DE LIMITES — Belém/PA, **federal**, órgão 00394536000139 |
| PNCP, dentro de `orgao_cnpj=07954480000179` | **SECRETARIA DA SAUDE — Fortaleza/CE** |

E `1_consultarUasg?cnpjCpfOrgao=07954480000179` devolve **uma única** UASG (943001,
GOVERNO DO ESTADO DO CEARÁ) — ou seja, 240001 **não existe** como UASG do Ceará no
cadastro. Órgãos fora do SISG numeram as próprias unidades e esses números colidem
com UASGs federais reais.

**Consequência:** `uasg_canonica()` (6 dígitos = chave nacional) está errado. Um vínculo
aprovado como `uasg 240001` casaria também a Comissão Demarcadora do Pará. A chave real
é o **par (orgao_cnpj, unidade_codigo)** — que é o que eu já havia concluído para códigos
curtos e indevidamente excetuei para os de 6 dígitos.

**Onde corrigir:** `uasg_canonica`, `termos_de_busca`, `expandir_por_uasg`,
`registrar` (tipo `uasg` passa a exigir o CNPJ âncora), e o pós-filtro — que precisa
comparar o par, não o código solto. `OrgIdentifier.matches` com `kind="uasg"` compara só
`unidade_codigo`, então o par tem que ser conferido do nosso lado.

### B2 — o score por nome usa lista fixa de palavras genéricas
`TOKENS_GENERICOS` é uma lista escrita à mão. É a versão pobre do ajuste por frequência
do modelo Fellegi–Sunter: casar em palavra comum é evidência fraca, casar em palavra rara
é evidência forte, e o peso certo se calcula da **frequência real na própria base**, não de
uma lista que alguém lembrou de preencher. É a causa direta dos casamentos ruins.

### B3 — não existe veto por esfera · **causa do "fundação municipal × secretaria estadual"**
Esferas diferentes deveriam ser recusa dura, antes de qualquer pontuação. Hoje nada disso
é consultado.

**E o dado já está nas duas pontas — não precisa de fonte externa:**
- **Do nosso lado:** `contratos.esfera` está PREENCHIDA — medido em 10/09/2026:
  `ESTADUAL 15.550 · FEDERAL 8.534 · MUNICIPAL 7.849 · PRIVADO 109 · AUTARQUIA 17 ·
  INSTITUIÇÃO 16`. Nunca foi usada no casamento.
- **Do lado do PNCP:** o payload da `/api/search/` traz `esfera_id`, `esfera_nome`,
  `poder_id`, `poder_nome` (confirmado na listagem de campos capturada em 09/09).
  **Falta confirmar se vêm preenchidos** — vira o portão P4.

Se P4 passar, o veto de esfera custa ZERO requisição a mais e zero dependência do cadastro
federal. Isso rebaixa o cadastro externo de "peça central" para "reforço", e é o caminho
mais barato para matar a classe de erro que o Luiz reprovou.

### B4 — não existe veto por identidade de órgão · **causa do "Marinha × Exército"**
Os dois são federais, então esfera não separa. O que separa é o `cnpjCpfOrgao` e a cadeia
`codigoOrgaoVinculado`/`Superior` do cadastro: são árvores distintas. Hoje o score só olha
nome, e "COMANDO" é token comum.

### B5 — a fila atual está contaminada
As 33 sugestões foram semeadas sob as regras erradas (B1 inclusive: 4 delas são vínculo por
UASG que hoje seria ambíguo). Precisa ser apagada e refeita. Nenhuma tem decisão humana,
então apagar não destrói evidência.

### B6 — `LIMITE_UNIDADES_PARA_CNPJ = 6` é calibração frágil
O vão medido (6 → 34) veio de amostra de 400 registros por CNPJ, que subestima os grandes.
O erro é para o lado seguro, mas o número é de uma amostra pequena. Revisar quando houver
carga completa.

---

## 3. CORREÇÃO DE ROTA — o que eu afirmei demais em 09/09

Eu disse que o cadastro "declara o vínculo que eu tentava adivinhar". **Não declara.**
`cnpjCpfOrgaoVinculado=07954480000179` devolve **200 órgãos**, e a lista inclui prefeituras
municipais (Fortaleza, Sobral, Caucaia...). Então `orgaoVinculado` é um agrupamento
administrativo/geográfico do Ceará — **não** a afirmação de que a SESA publica sob o CNPJ do
Estado.

O que o cadastro dá de verdade, e é muito:
- **esfera, poder e tipo de administração** por CNPJ → veto duro (B3);
- **a identidade e a árvore do órgão** → veto duro (B4);
- **o conjunto de candidatos plausíveis** de uma UF/esfera → bloqueio antes de pontuar.

O que ele **não** dá: quem publica por quem. Isso continua sendo descoberta + aprovação humana.

### Cobertura: MEDIDA E BAIXA na amostra
Consultei 8 CNPJs da base. Responderam 2 (SESA-CE, ESTADO DO CEARÁ). Deram vazio 6:
SES-RJ `42498717000155` (mesmo com `statusOrgao=false`), COORD ASSIST FARM SES-SP,
FUNDO ESTADUAL DE SAUDE-CE, EBSERH-CE, HOSP GERAL DE FORTALEZA, HOSP NAVAL DE NATAL.
**Nenhum plano pode depender do cadastro antes de medir a cobertura real nos 464 órgãos.**

---

## 4. O QUE MELHORAR

- **M1 — cadastro como fonte de veto.** Carga única pelos endpoints CSV
  (`1.1_consultarUasg_CSV`, `2.1_consultarOrgao_CSV`) para tabelas locais, no molde do CATMAT.
  Sem custo por consulta.
- **M2 — peso por frequência medida.** Trocar `TOKENS_GENERICOS` por IDF calculado sobre
  `contratos.orgao` + nomes de publicadores do acervo. Duas travas da literatura: teto para
  token raríssimo (erro de digitação não pode virar casamento perfeito) e peso menor quando o
  casamento é aproximado em vez de exato.
- **M3 — bloqueio antes de pontuar.** Candidato só é pontuado se passar por UF **e** esfera.
  Reduz o espaço de comparação e elimina classes inteiras de erro sem depender de score.
- **M4 — "Histórico do órgão" no card** (achados com `posterior=0`). Decidido em 09/09,
  não implementado. Sem isso, mesmo com o vínculo certo o pembrolizumabe de 13/03 fica escondido.
- **M5 — executar a descoberta uma vez, observada.** Nunca rodou.

---

## 5. PORTÕES (medir antes de construir — padrão da casa)

- **P1 · cobertura do cadastro.** Cruzar os 464 CNPJs de `pncp_cruzamentos` com
  `2_consultarOrgao`. **Critério: ≥60% respondem com `esfera` preenchida.** Abaixo disso, o
  cadastro vira reforço opcional e o peso do plano volta para M2/M3.
- **P2 · a colisão de código é geral ou pontual?** Para as 87 unidades do acervo, conferir
  quantas existem no cadastro de UASG com órgão DIFERENTE do publicador do PNCP.
  **Critério: se >0, B1 é obrigatório antes de qualquer aprovação** (já sabemos de 1).
- **P4 · o PNCP devolve `esfera_nome`/`poder_nome` preenchidos?** Uma consulta basta.
  **Se sim, é o caminho principal do B3/B4** e o cadastro externo vira opcional.
- **P3 · o IDF derruba os casos reprovados?** Recalcular o score com IDF e conferir que
  Marinha×Exército e fundação municipal×secretaria estadual caem abaixo do corte, **sem**
  derrubar SESA-CE→ESTADO DO CEARÁ.

Rede: só a máquina do Luiz (Windows) alcança gov.br. VM e container não.

---

## 6. ORDEM

1. **B1** — o par (órgão, código). É correção de segurança: sem ela, aprovar vínculo por
   unidade pode trazer órgão de outro estado. Bloqueia tudo.
2. **P1 + P2** — as duas medições, num script só, na máquina do Luiz.
3. **P4 primeiro** (uma consulta). Se o PNCP devolver esfera preenchida, **B3 + B4 + M3
   saem de graça**, cruzando `contratos.esfera` com `esfera_nome` do publicador — sem
   cadastro externo, sem requisição a mais. P1 e o cadastro viram reforço para os casos
   federais que a esfera não separa (Marinha × Exército).
4. **B2 + M2 + P3** — o IDF, com o portão medindo os casos que o Luiz reprovou.
5. **B5** — apagar e re-semear a fila.
6. **M4** — histórico do órgão no card.
7. **M5** — descoberta observada.

**Só depois disso a fila volta para a tela de aprovação.** Aprovar sobre as regras atuais
sujaria o acervo, e acervo sujo não se re-deriva (`silencio_da_fonte`).


---

## 7. EXECUÇÃO — 10/09/2026

### ✅ B1 · o par (órgão, unidade)
Coluna `ancora_cnpj`; chave única passa a incluí-la; `registrar` recusa tipo `uasg` sem
âncora de 14 dígitos; `termos_de_busca` devolve o **CNPJ âncora** (a consulta vai pelo
CNPJ, que traz demais) e o recorte fino virou `filtro_de_identidades` +
`_filtrar_por_vinculo`, comparando o PAR.
**Ganho colateral:** antes o pós-filtro só olhava UF — registro de terceiro órgão na mesma
UF passava sem ninguém ter aprovado aquele órgão. Agora não passa.
**A regra da UASG foi reescrita:** "mesmo código sob CNPJ novo" tem duas leituras, então
`expandir_por_uasg` SUGERE em vez de aprovar.

### ✅ P4 + B3 · veto por esfera, custo zero
MEDIDO: `esfera_nome` vem preenchido em **50/50** registros da `/api/search/`
("Estadual"/"Municipal"/"Federal"), e `contratos.esfera` já está preenchida.
Conferido contra o banco real: FUNDO MUNICIPAL (PB) × SEC. ESTADO DA SAUDE PB → **VETADO**;
SECR MUNIC JOÃO PESSOA × SEC. ESTADO DA ADMINISTRAÇÃO → **VETADO**; SESA-CE × ESTADO DO
CEARÁ → passa. AUTARQUIA/INSTITUIÇÃO/PRIVADO são forma jurídica, viram '' e não vetam.

### ✅ B2 + P3 · peso medido no lugar da lista à mão
`idf_do_vocabulario` mede sobre **nomes distintos** (1.232), nunca por linha — a SESA tem
340 contratos e sozinha entortaria o vocabulário. `semelhanca_nome` virou Jaccard ponderado:
responde "a evidência a favor pesa mais que a contra?".

**Por que corte absoluto de 'palavra rara' não resolveria:** COMANDO tem idf 4,28 (1,4% dos
nomes) e passaria em qualquer corte. O que separa é a comparação — EXERCITO (6,02) e
MARINHA (5,32) diferem e pesam mais.

Portão P3 contra o vocabulário real:

| | par | nome | peso |
|---|---|---|---|
| cai | COMANDO DO EXERCITO × COMANDO DA MARINHA | 0,27 | 1,5 |
| cai | COMANDO DA AERONÁUTICA × COMANDO DA MARINHA | 0,28 | 1,5 |
| cai | HOSP NAVAL DE NATAL × COMANDO DO EXÉRCITO | 0,00 | 1,5 |
| cai | SECR MUNIC JOÃO PESSOA × SEC. ESTADO DA ADMIN. | 0,12 | 1,5 |
| cai | HOSP GERAL FORTALEZA × ESTADO DO CEARÁ | 0,00 | 1,5 |
| **fica** | SESA-CE × ESTADO DO CEARÁ | **0,64** | **4,5** |
| **fica** | COMANDO DO EXÉRCITO × COMANDO DO EXÉRCITO | **1,00** | **4,5** |

`PISO_DA_SUGESTAO = 2.0`: os reprovados somavam 1,5 = `uf` + `uasg_canonica`, que descreve
metade do PNCP. Agora nem aparecem.

### ⚠️ LIMITE MEDIDO — os nomes da base estão truncados
204 pares em que o CNPJ do alvo e o do publicador são O MESMO (mesma entidade por
definição) foram pontuados pelo nome: **29% ficam abaixo de 0,50**. A causa está na amostra —
`contratos.orgao` vem truncado e com abreviação colada:
`INSTPROTASSISTINFANCIA RIO GDENORT` · `HOSPDAS CLIN FAC DE MED DA U` ·
`PREFEITURA MUNICIPAL DE ARARAQ`. Palavra sem espaço não vira token e nenhum esquema de
peso conserta isso.
**Consequência aceita:** o nome nunca decide sozinho; quem veta é a estrutura (UF, esfera,
par órgão×unidade). E onde o nome não é legível, o candidato CERTO também não alcança o
piso — esses casos ficam para o cadastro manual e para o log de descartados.
**Candidato a onda futura:** casamento por caractere (não por token) para nomes colados.

### Estado
Suíte **518 passando**. Fila: **não foi possível apagar** — banco em WAL com o backend
rodando (ver memória `sqlite_wal_mount`). Contornado: `sugestoes_pendentes` esconde as de
unidade sem âncora. **Apagar e re-semear (B5) continua pendente.**
