# LENTIDÃO DEPOIS DA ONDA DA CONFERÊNCIA — medida (04/09/2026)

## DECISÃO
Duas coisas diferentes estão juntas no relato, e só uma é nossa.

**O erro do log NÃO é bug.** `Página 1 de .../compras/2026/15/atas falhou
(ReadTimeout 30s) — devolvendo o acumulado (T2.5.1)` é o PNCP demorando mais
de 30s para responder, e é exatamente o comportamento que a T2.5.1 desenhou:
não apaga o acumulado, não vira "0 achados", só avisa. Nada a corrigir aí.
(É o edital de BARRO/CE — o mesmo do Trodelvy. Ele só chega até a etapa de
vigência porque a onda parou de descartá-lo. O log é sinal de que o conserto
funcionou, não de que quebrou.)

**A lentidão é nossa, e está medida.** A régua nova ficou **28x mais lenta**
que a antiga, por um motivo que não tem nada a ver com a tolerância em si.

## P1 — BLOQUEADOR (medido): 28x, e dá para recuperar quase tudo
Benchmark na máquina do Luiz, sobre o acervo real (400 editais do
`pncp_itens_cache` = **56.024 descrições**, 60 moléculas do vocabulário
prioritário — 3,36M pares):

    ANTIGA (produção anterior): 0,99s   (839 casamentos)
    NOVA como está           : 28,06s  (873 casamentos)   ← 28x mais lenta
    NOVA pré-tokenizada      :  5,45s  (873 casamentos)   ← 5,2x mais rápida,
                                                            resultado IDÊNTICO

**A causa.** `_token_no_texto` (`services/pncp_service.py:330-359`) chama
`re.findall(r"[A-Z0-9]+", texto)` **por token, por molécula, por descrição** —
e até 3 vezes no mesmo token quando entra no ramo do hífen. A régua antiga era
`t in d`, substring em C, sem alocar nada. A nova re-tokeniza a descrição
inteira, alocando uma lista nova, a cada pergunta. O trabalho é o mesmo
repetido milhares de vezes: a descrição não muda entre uma molécula e outra.

**Somado a isso:** `bate_grupo_tolerante` (`:362`) faz `_norm(valor)` no texto
que **já veio normalizado** — `descricoes`, `corpos` e `titulos` são montados
com `_norm` em `oportunidades_service.py:272-276`. É um `unicodedata.normalize`
+ join sobre a string inteira, de novo, para cada par (descrição × molécula).

**Fazer:**
1. Tokenizar **uma vez por descrição**, antes do laço de moléculas, com os
   dois padrões que a função usa hoje: `[A-Z0-9]+` e
   `[A-Z0-9]+(?:-[A-Z0-9]+)*` (o segundo é o do ramo do hífen — sem ele o
   resultado muda em 3 dos 873 casamentos; foi testado).
2. Passar as duas listas adiante:
   `bate_grupo_tolerante(texto, grupos, palavras=None, palavras_h=None)`,
   calculando dentro só quando não vierem prontas (mantém a assinatura atual
   funcionando para os testes e para `pncp_api.py`).
3. Não re-normalizar: quando o chamador já passou texto normalizado, pular o
   `_norm`. Em `confirmar_moleculas_nos_itens` ele sempre já está.
4. Compilar os dois padrões no módulo (`re.compile`), não inline.

Com isso o custo cai de 28x para ~5,5x a régua antiga — que é o preço honesto
da tolerância, e é o que o replay já pagou.

## P2 — `pares.index(...)` dentro do laço: O(n²) com comparação de dict
`services/oportunidades_service.py:302`, `:333` (os dois ramos):

    idx = pares.index((molecula, linha, chave))

`pares` é a lista de todos os pares daquele edital e `linha` é um dict de ~25
chaves — cada passo do `.index` compara dois dicts inteiros por valor. E isso
roda no **ramo mais comum** (o que não casou no item). Um edital genérico
("aquisição de medicamentos diversos") volta para dezenas de moléculas.

**Fazer:** `for idx, (molecula, linha, chave) in enumerate(pares):` e apagar as
duas chamadas a `.index`. O índice já existe de graça.

## P3 — PORTÃO: mais documentos sobrevivendo = mais requisição
Em `COMPRAS/monitor_pncp/pncp_api.py`, `search()` chama `enrich_with_itens`
(`:973`, que é quem filtra no `MatchMode.ITENS`) **antes** de
`enrich_with_vencedor` (`:983`, que é quem chama `listar_atas` em `:1353`).
Ou seja: no caminho `buscar()` (checkbox "Conferir itens" e a varredura
automática diária), tudo que a onda deixou de descartar agora **também** paga
requisição de vencedor e de ata. O ganho medido foi de +1.389 pares por item,
mais os admitidos por objeto. Isso é preço legítimo do conserto, mas ninguém
contou.

**Fazer:** contar as requisições de uma varredura pequena antes e depois (o
`ProgressReporter` já passa por ali) e escrever o número no resumo da onda. Se
o aumento for desproporcional ao ganho, a conversa passa a ser sobre adiar a
enriquecimento de vigência para o momento em que a linha é aberta na tela —
mas isso é outra onda, não esta.

## O QUE NÃO FAZER
Não mexer na tolerância de prefixo, na lista de exceção
(`INFLUENZA~INFLUENZAE`, `CONJUGADO~CONJUGADOS`) nem no `PREFIXO_TOLERANCIA`
para ganhar velocidade. O custo não está na regra, está em recalcular a mesma
coisa. Qualquer mudança de semântica aqui obriga a re-rodar o replay e as
medições da §2.5 (ver a revisão C1/C2).

## ACEITE
1. Benchmark repetido nas MESMAS condições (400 editais do cache, 60
   moléculas): tempo da régua nova **≤ 7s** (hoje 28,06s).
2. O número de casamentos continua **exatamente 873** — a otimização não pode
   mudar um único resultado.
3. `scripts/medicoes/medir_conferencia_onda.py` reproduz o mesmo ganho (+1.389 pares) e
   roda visivelmente mais rápido.
4. Os 59 testes PNCP continuam passando.
5. Nenhuma chamada a `.index` sobrando em `confirmar_moleculas_nos_itens`.
6. Resumo da onda com o número de requisições HTTP de uma varredura pequena,
   antes e depois.
