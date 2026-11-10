# REVISÃO DA ONDA DA CONFERÊNCIA — 1 bloqueador, 2 portões (04/09/2026)

## VEREDITO
D1, D2, D3 e D4 estão corretos e bem feitos. A régua única, a lista de exceção
`INFLUENZA~INFLUENZAE`/`CONJUGADO~CONJUGADOS`, o `confirmado_por`, o
`descartados_detalhe` e o replay com `_regra_antiga` como linha de base: tudo
isso fica.

**Não subir assim mesmo assim.** Uma correção que não estava no escopo —
a vírgula deixar de separar grupos em `grupos_de_termos` — trocou o contrato de
uma função compartilhada por SEIS pontos do sistema para resolver DUAS entradas
do vocabulário. Ela quebra um filtro que a própria tela anuncia e invalida, por
via indireta, a linha de base da §2.5 que o critério 7 existia para proteger.
A correção é cirúrgica: **duas réguas, não uma.**

---

## C1 — BLOQUEADOR: a vírgula tem DOIS significados, e agora só tem um
`services/pncp_service.py:250-270` — `grupos_de_termos` deixou de quebrar por
`,`. O diagnóstico que motivou isso está certo (`VACINA DENGUE 1, 2, 3 E 4
(ATENUADA)` espedaçada em grupos-OU, 2.137 editais de ruído). **A conclusão é
que a função foi usada no lugar errado, não que o contrato dela estava errado.**

A mesma função atende dois contratos diferentes:

**(a) TEXTO LIVRE do usuário — vírgula = OU.** Continua valendo:
- `services/prospeccao_service.py:889-905` — filtro da aba. O comentário ali
  registra que o comma-OU foi ADICIONADO para consertar um bug ("com 2+
  moléculas no campo o filtro simplesmente não era aplicado"). Com a mudança
  ele volta invertido: `PEMBROLIZUMABE, ELTROMBOPAGUE` vira um grupo só e o SQL
  fica `LIKE %PEMBROLIZUMABE% AND LIKE %ELTROMBOPAGUE%` → **zero linhas**.
- `web/backend/app/routers/prospeccao.py:45` — `principio_ativo: str =
  Query(None)`: a string vai **crua** do campo para o filtro. O botão
  "Importar lista" enche esse campo com o catálogo do fabricante (187/472/620
  moléculas). **Importar lista + Filtrar hoje esvazia a tabela.**
- `web/backend/app/routers/reme.py:60-63`; `services/pncp_service.py:995`
  (cruzamento por cliente digitado) e `:2394`; `services/pca_service.py:360`.
- O placeholder da própria tela continua prometendo:
  *"(vírgula separa moléculas diferentes; ';' junta como 1 combinação)"*.

**(b) UMA molécula, vinda do vocabulário — a vírgula é parte do nome.** É só
onde a onda mexeu: `oportunidades_service.py:286`, `prospeccao_service.py:283`
(`buscar_item_origem`) e o `_keyword` do `pncp_api.py`. São 2 entradas em 473
que têm vírgula (`VACINA DENGUE 1, 2, 3 E 4 (ATENUADA)` e a de `;PROTEINA D`).

**Fazer:**
1. Restaurar `grupos_de_termos` ao comportamento anterior (`re.split(r"[,\n]+")`),
   sem tocar em mais nada dela.
2. Criar ao lado `grupos_de_uma_molecula(texto)`: **não** quebra por `,` nem por
   `\n`; troca `,`, `(` e `)` por espaço; mantém `;`/`+` como E. Herda a nota
   do DENGUE, que é o motivo de ela existir.
3. Trocar para a nova função **apenas** os três pontos de (b).
4. A guarda de token de 1 caractere (`_token_no_texto`) fica como está — ela
   resolve o "E" de "3 E 4" e vale nos dois caminhos.

## C2 — BLOQUEADOR: o critério 7 passou na letra e falhou no conteúdo
`services/molecula_norm.py` está intocado, e o `git diff` prova. Mas a régua da
§2.5 não mora só lá: `services/matcher_25.py:41`, `scripts/medicoes/medir_ganho_25.py:76`,
`scripts/medicoes/medir_recall_25.py:62`, `scripts/medicoes/medir_catmat_pdm.py:77` e
`scripts/medicoes/corte_rotulagem_t40.py:51` **importam `grupos_de_termos` de
`pncp_service`**. Mudar essa função muda o número que sai desses scripts sem que
`molecula_norm.py` mude uma linha — ou seja, os 8.022 NOVA / 505 RELACIONADA
deixam de ser reprodutíveis, que é exatamente o que a R4 existe para impedir.

**Fazer:** o C1 já resolve (a função volta ao que era). Depois, rodar
`scripts/medicoes/medir_ganho_25.py` e conferir que ele **reproduz 8.022 / 505**. Se não
reproduzir, parar: alguma outra coisa da onda entrou no caminho da medição.
E acrescentar ao cabeçalho de `pncp_service.grupos_de_termos` a linha que hoje
só existe em `molecula_norm.py`: *alterar esta função invalida as medições da
§2.5 — quem mudar re-mede no mesmo commit.*

## C3 — Quatro comentários passaram a mentir
Depois do C1 eles voltam a ser verdade, mas confira um a um, porque hoje
descrevem o contrato oposto ao do código:
`oportunidades_service.py:227` ("," OU) · `prospeccao_service.py:889` ·
`pncp_service.py:987` · `pncp_service.py:2390`.

## C4 — PORTÃO (não bloqueia): o D1 subiu sem medição nenhuma
Está registrado com honestidade, e a limitação é real — `pncp_itens_cache` não
guarda o objeto, então o replay não alcança essa metade. Só que o efeito
prático é que **a única mudança que admite linhas novas por um caminho novo é
a única sem número**. O critério 5 cobriu D2/D3 (+1.389 pares, todos por item).

**Fazer antes da primeira varredura larga:**
- Rodar **uma** varredura pequena e conferível: `SACITUZUMABE GOVITECANA` em CE,
  "somente em aberto". Contar as linhas com `confirmado_por='objeto'` e **abrir
  uma a uma** — são poucas.
- Só depois soltar a varredura do vocabulário inteiro, e aí sim medir a razão
  `objeto / total` contra os ~11% de referência.
- Deixar um interruptor (`CONFERENCIA_ACEITA_OBJETO`, ligado por padrão) para
  desligar o D1 sem reverter a onda, caso a primeira varredura larga passe
  muito de 11%.

## C5 — PORTÃO: o critério 1 ainda não foi executado de verdade
`test_aceita_por_objeto_item_mudo` usa fixture. O que começou esta onda foi uma
busca real que devolveu zero. Enquanto ninguém repetir **essa** busca contra o
PNCP ao vivo, o critério 1 está verificado só no papel. Rodar na máquina do
Luiz (o container e a VM não têm rede para a API) e colar a saída.

---

## ACEITE DA CORREÇÃO
1. `grupos_de_termos("PEMBROLIZUMABE, ELTROMBOPAGUE")` devolve **2 grupos**;
   `grupos_de_uma_molecula("VACINA DENGUE 1, 2, 3 E 4 (ATENUADA)")` devolve
   **1 grupo** com os tokens VACINA/DENGUE/1/2/3/E/4/ATENUADA.
2. Teste de ponta a ponta do filtro: com achados de duas moléculas na base,
   `GET /prospeccao/?principio_ativo=PEMBROLIZUMABE, ELTROMBOPAGUE` traz linhas
   **das duas**, e não zero.
3. `scripts/medicoes/medir_ganho_25.py` reproduz **8.022 NOVA / 505 RELACIONADA**.
4. `scripts/medicoes/medir_conferencia_onda.py` roda de novo e o ganho por item continua
   **≥ +1.389 pares, com zero ruído DENGUE** (a nova função preserva o
   comportamento medido no caminho (b)).
5. Os 59 testes PNCP continuam passando, mais os dois novos do item 1.
6. Saída real da busca `SACITUZUMABE GOVITECANA` / CE / "somente em aberto",
   colada no relatório, mostrando o edital `07620396000119-1-000015/2026` com
   `confirmado_por = objeto`.
