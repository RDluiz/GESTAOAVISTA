# CONFERÊNCIA NOS ITENS — três defeitos na mesma função (04/09/2026)

## DECISÃO
A busca do PNCP **não falhou**. Ela trouxe o edital. Quem o jogou fora foi a
**conferência nos itens** (`confirmar_moleculas_nos_itens`). São três defeitos
distintos na mesma função — e um deles zera 12% do vocabulário prioritário
inteiro, não só este caso. Corrigir os três juntos, numa régua única, chamada
pelos três pontos que hoje repetem a regra.

**Não alterar nenhuma constante de `services/molecula_norm.py`** — mudar
qualquer uma invalida a comparação com as medições da §2.5 (R4). A régua nova
vai ao lado de `bate_algum_grupo`, em `services/pncp_service.py`.

## CASO TESTEMUNHA
Edital `07620396000119-1-000015/2026` — MUNICÍPIO DE BARRO/CE, Pregão
Eletrônico, objeto: *"Aquisição de medicamento Trodelvy 200mg (Sacituzumabe
Govitecan) para atendimento de demanda administrativa recomendada pelo
Ministério Público do Estado do Ceará"*. Busca por `SACITUZUMABE GOVITECANA`,
UF `CE`, "somente processos em aberto". Resultado na tela: `0 achado(s)` +
*"Conferência nos itens descartou 1 de 1 que a busca trouxe por relevância."*

## D1 — O ITEM MUDO: "não vi a molécula" virou "não é a molécula"
**Evidência.** `dados.db`, tabela `pncp_itens_cache`, chave
`07620396000119-2026-15`, coletado em `2026-09-03 15:44:02`,
`suspeita_truncagem = 0`, **1 item**, descrição literal:

    LOTE ÚNICO - MEDICAMENTO

A molécula não está no item. Está no **objeto** do edital, e só lá.

**Onde o descarte acontece.** `services/oportunidades_service.py`:
- `:245` — `descricoes` é montada **exclusivamente** de `client.listar_itens(...)`.
- `:256-258` — `alvo = molecula.split()` e `all(t in d for t in alvo)` roda só
  contra essas descrições.
- `:262-265` — listou e não casou ⇒ descarta, em silêncio.

O objeto e o título **já estão na mão**, no próprio dict `linha` que a função
recebe (`prospeccao_service.py:195-196` e `oportunidades_service.py:377-378`).
Consultá-los custa **zero requisição**.

**Exposição medida** (sobre os 5.393 editais com itens no `pncp_itens_cache`):
3 editais (0,06%) não trazem nenhuma palavra não-genérica em nenhum item —
`07620396000119-2026-15` (`LOTE ÚNICO - MEDICAMENTO`),
`00394700000108-2024-1` (`MATERIAL P, VNI - CPAP , BIPAP`) e
`16899700000108-2025-80` (**440 itens descritos só por código CATMAT**:
`203010019`, `202010023`…). Volume baixo, valor altíssimo: é o município
pequeno comprando um oncológico caro por decisão judicial.

**Ruído que isso admite.** Em 17.670 achados **já confirmados** de
`pncp_prospeccao`, a molécula aparece no objeto/título em 1.882 (**10,7%**).
Aceitar por objeto é sinal positivo raro, não porta aberta.

**Fazer:** aceitar o achado quando a molécula casar nos itens **OU** no
`objeto`/`titulo` da própria linha. Gravar em cada linha
`confirmado_por = "item" | "objeto" | "sem_leitura"`.

## D2 — GRAFIA: `GOVITECANA` não é substring de `GOVITECAN`
Mesmo com o D1 corrigido, este edital **continuaria caindo**: o objeto escreve
`Sacituzumabe Govitecan`, sem o "a" final. `"GOVITECANA" in "GOVITECAN"` é
`False`.

**Evidência no acervo.** Das 43 descrições do `pncp_itens_cache` que citam
sacituzumabe/govitecan, 42 casam com a regra atual e **1 é perdida**:
`67995027000132-2024-394` — `TRODELVY (SACITUZUMABE/GOVITECAN) 200MG`.

**Fazer:** casamento por token com tolerância de **prefixo**: dois tokens casam
se um for prefixo do outro **e o menor tiver ≥ 8 caracteres**. Não mexer em
`MIN_TOKEN` — a cegueira `FATOR IX × FATOR VIII` é outro problema e fica fora
desta onda.

**Auditoria já rodada sobre as 1.257 entradas do vocabulário:** a regra funde
exatamente **10 pares** de tokens longos. Oito são o mesmo produto escrito de
duas formas (`BASILIXIMAB~BASILIXIMABE`, `BUDESONID~BUDESONIDA`,
`COLECALCIFER~COLECALCIFEROL`, `HIALURON~HIALURONATO`, `HIALURON~HIALURONICO`,
`INATIVADO~INATIVADOS`, `PROTEINA~PROTEINAS`, `RECOMBINA~RECOMBINANTE`) — é o
ganho pretendido. Dois pedem lista de exceção explícita:
**`INFLUENZA~INFLUENZAE`** (vacina influenza × *Haemophilus influenzae*) e
**`CONJUGADO~CONJUGADOS`** (estrogênios conjugados × vacina conjugada).

## D3 — COMBINAÇÃO `;`/`+`: 12% do vocabulário nunca pode achar nada
A tela promete: *'";" junta como 1 combinação — ex.: SACUBITRIL;VALSARTANA'*.
A conferência faz `molecula.split()`, que separa **só por espaço**. Logo
`BUDESONIDA;FUMARATO DE FORMOTEROL DI-HIDRATADO` vira o token
`BUDESONIDA;FUMARATO`, que não existe em descrição nenhuma. Toda busca de
combinação com conferência ligada devolve zero **por construção**.

**Evidência.** 57 das 473 moléculas do vocabulário prioritário (12,0%) são
combinação. Moléculas com ao menos um achado em `pncp_prospeccao`:
- combinação (`;`/`+`): **3 de 57 — 5,3%**
- simples: **355 de 416 — 85,3%**

Os 29 achados de combinação que existem vieram do modo AMPLO, sem conferência.

**Fazer:** trocar `molecula.split()` por `grupos_de_termos(...)` +
`bate_algum_grupo(...)` (`services/pncp_service.py:250-265`), que já resolvem
`,` (OU) e `;`/`+` (E). A régua certa já existe no projeto — só não é chamada
aqui.

## D4 — TERCEIRA CÓPIA DA MESMA REGRA
`COMPRAS/monitor_pncp/pncp_api.py:1133-1138` repete
`normalize(item["_keyword"]).split()` + `all(t in normalize(descricao))` para
`MatchMode.ITENS` (checkbox "Conferir itens", caminho sem "somente em aberto").
Tem os três defeitos. Fazer os dois pontos chamarem **uma única** função nova
em `pncp_service.py` (ex.: `bate_grupo_tolerante(valor, grupos)`), como
`molecula_norm.py` fez com a régua da §2.5.

## CRITÉRIOS DE ACEITE (verificáveis)
1. Buscar `SACITUZUMABE GOVITECANA`, UF `CE`, "somente processos em aberto":
   o edital `07620396000119-1-000015/2026` **aparece**, com
   `confirmado_por = "objeto"` e `descricao_item = "LOTE ÚNICO - MEDICAMENTO"`.
2. Teste unitário: descrição `TRODELVY (SACITUZUMABE/GOVITECAN) 200MG` casa
   com o alvo `SACITUZUMABE GOVITECANA`.
3. Teste unitário: alvo `BUDESONIDA;FUMARATO DE FORMOTEROL DI-HIDRATADO` casa
   com `BUDESONIDA + FUMARATO DE FORMOTEROL DI-HIDRATADO 6/200MCG PO INAL` e
   **não** casa com uma descrição que só tenha `BUDESONIDA`.
4. Teste unitário de não-fusão: `INFLUENZA` **não** casa com `INFLUENZAE`;
   `MIN_TOKEN` intocado, logo `FATOR IX` continua distinto de `FATOR VIII`.
5. Não-regressão **medida**, sobre os 5.393 editais do `pncp_itens_cache` com o
   vocabulário atual: o total de confirmados **não pode cair**. O nº de linhas
   admitidas por objeto tem que ser reportado com a lista de nº de controle. Se
   passar de ~11% do total (a taxa medida de objeto que já cita a molécula),
   **parar e revisar** antes de subir.
6. Rastro: o retorno da varredura passa a trazer `descartados_detalhe`
   (nº de controle + molécula + motivo). Hoje "descartou 1 de 1" não diz o quê,
   e foi por isso que este defeito viveu meses invisível.
7. `services/molecula_norm.py` sem uma linha alterada (R4).
