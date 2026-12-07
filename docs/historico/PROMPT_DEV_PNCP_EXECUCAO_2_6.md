# Prompt para o agente de desenvolvimento — Execução da Onda 2.6 (Bloco 1)

> **Este prompt é de EXECUÇÃO, não de construção.** O código da Onda 2.6 está
> pronto, testado (298 passed) e commitado. O que falta é rodá-lo contra dado
> real — e o risco mudou de natureza: agora é escrita irreversível em produção,
> rodada longa contra uma API instável, e a tentação de pular um portão porque
> o passo anterior "foi bem".
>
> Ordem dos passos: 1 → 2 → 3 → 4 → 5 → 6. Cada passo produz o número que
> autoriza o seguinte. **Portão reprovado = pare ali e reporte.**

---

## PROMPT

Você é um engenheiro sênior no repositório **RESERVA_WEB**. A Onda 2.6 está
construída e testada; sua missão agora é **executá-la com segurança e medir**.

Leia isto antes de qualquer coisa: **nada da Onda 2.6 jamais rodou contra dado
real.** Os 298 testes são todos sem rede. As mecânicas estão provadas
isoladamente, não em situação. Trate cada passo como primeira vez.

### 0. Leia antes de começar (obrigatório)

1. `docs/historico/PROMPT_DEV_PNCP_REVARREDURA.md` — o desenho da onda.
2. `docs/historico/ONDA2_5_RESUMO.md` — o que a Onda 2.5 já entregou em produção.
3. `docs/PNCP_MELHORIAS_BUSCA.md` §2.10 (o defeito de origem) e §2.9 (o que
   `SEM_REGISTRO` significa por projeto).
4. `scripts/revarrer_prospeccao.py` e `services/prospeccao_service.py` — em
   especial as três válvulas: canário re-verificado sem cache, sonda de aborto
   derivada do acervo, e limpeza de órfãs restrita à janela varrida.

### 1. Verdade de base (medido em 02/09/2026 — não re-derive)

| Fato | Valor |
|---|---|
| `pncp_prospeccao` | 3.326 linhas, 242 moléculas, 26 UFs, **0 com `visto=1`** |
| Moléculas na fonte `contratos` | 624 |
| `pncp_cruzamentos` | 2.211 linhas (779+ achados reais, 1.150 sentinelas) |
| Cursor do rodízio | 709 pares, de 4.793 |
| Cache de itens | 1.641 contratações, 440 com >100 itens, 0 marcadas truncadas |
| Onde está o dano da truncagem | **374/440 (85%) fora da carteira → Prospecção**; 66 (15%) nos Cruzamentos |
| Baseline da cópia | `C:\Users\PICHAU\onda26_prosp2.db` (3.326 linhas intactas) |
| Última varredura automática | 02/09 15:11 (a API respondeu normal) |

### 2. Restrições de execução (violar qualquer uma invalida o trabalho)

- **RE1 — Nenhuma escrita em PRODUÇÃO sem ordem explícita do Luiz, passo a
  passo.** Aprovação de um passo não autoriza o seguinte. Cópia é livre;
  produção nunca é.
- **RE2 — Backup antes de toda escrita em produção** (`copiar_banco.py`), com o
  tamanho do arquivo conferido e reportado. Sem backup confirmado, não escreve.
- **RE3 — Varredura automática PARADA** durante escrita em produção, e
  **religada** ao fim (`web/start_web.bat` na época; apagado em 07/12/2026). Reporte os dois momentos.
- **RE4 — API instável não se vence na insistência.** Aborto da sonda, HTTP 500
  em série ou `ConnectionError` = **pare, reporte e reagende**. Nunca re-rode em
  laço contra fonte de terceiro.
- **RE5 — Nunca escalar sem o portão anterior verde.** 20 moléculas não são 624;
  a cópia não é produção.
- **RE6 — A rotulagem da amostra é do LUIZ, não sua.** Você prepara a amostra e
  apresenta; quem decide verdadeiro/fronteira/falso é ele. Declarar um portão
  verde com rotulagem própria é o erro mais caro deste prompt.
- **RE7 — `git add` arquivo por arquivo.** Nunca `git add -A`.
- **RE8 — Não começar a Onda 3.** Ela é de outra sessão, em paralelo. Não
  encoste em `docs/historico/PROMPT_DEV_PNCP_ONDA3.md` nem no que a T3.1/T3.2 criar.

### 3. Os passos

#### PASSO 1 — Piloto da prospecção, NA CÓPIA
```
python scripts/revarrer_prospeccao.py C:\Users\PICHAU\onda26_prosp2.db \
  --fonte contratos --ufs SP,RJ,RS,DF,PE,MG,BA,PB --dias 730 --limite 20
```
- **O que tem que acontecer:** as moléculas COM histórico do lote — ABATACEPTE,
  ABEMACICLIBE, ACALABRUTINIBE, ACETATO DE ABIRATERONA — voltarem com achado.
- **Se a sonda abortar:** é a API, não o código. Confirme com uma chamada crua
  (`requests.get` na `/api/search/`) e **reporte sem insistir** (RE4). O aborto
  funcionando é um resultado bom — a válvula fez o trabalho dela.
- **Reporte:** moléculas processadas, achados por molécula, órfãs removidas,
  se houve aborto e por quê, e o estado do canário.

#### PASSO 2 — Medir o piloto (PORTÃO 1)
- **Meça, na cópia:** linhas antes (3.326) e depois; quantas são **novas**
  (`primeira_vez_em` desta rodada); quantas órfãs foram removidas e se alguma
  estava FORA da janela de 730d (tem que ser **zero** — é a regra do dia 731);
  moléculas distintas.
- **Prepare a amostra:** 20 das linhas novas, com molécula, órgão, UF, objeto e
  descrição do item, num formato que o Luiz consiga ler e rotular.
- **PORTÃO:** apresente a amostra ao Luiz e **AGUARDE a rotulagem dele**
  (RE6). Amostra suja = pare e investigue antes de escalar.

#### PASSO 3 — Rodada completa na CÓPIA (PORTÃO 2)
- As 624 moléculas em lotes (`--limite`), retomando entre execuções.
- **Reporte por lote:** achados, abortos, órfãs removidas, tempo.
- **Meça no fim:** as mesmas métricas do Passo 2, mais o ganho total.
- **PORTÃO:** o ganho tem que ser consistente com o que o piloto projetava. Se
  divergir muito para menos, pare e explique antes de tocar produção.

#### PASSO 4 — Prospecção em PRODUÇÃO (só com ordem explícita — RE1)
- Backup (RE2) → varredura automática parada (RE3) → rodada em lotes →
  verificação com as mesmas métricas → varredura religada.
- **Reporte antes/depois em produção.** Aqui é onde os ~85% do dano viram
  achado na tela do Luiz.

#### PASSO 5 — Revarredura dos cruzamentos (T2.6.1/T2.6.2)
- Os ~15% restantes, mas são achados da carteira — os mais valiosos por unidade.
- **`somente_adicao` LIGADO** (a revarredura só acrescenta; a expiração continua
  no fluxo diário).
- Invalidar o cursor sem apagá-lo, priorizando `--somente-suspeitos` (os pares
  com sentinela `SEM_REGISTRO`, que têm a maior chance de virar achado).
- ~14.400 buscas: **em lotes ao longo de DIAS**, não numa sentada. Reporte
  progresso por lote.
- **Meça:** quantas das sentinelas viraram achado real; linhas duplicadas (tem
  que ser **zero**); `visto` perdidos (tem que ser **zero**). Amostra de 20 das
  que viraram achado, rotulada pelo Luiz (RE6).

#### PASSO 6 — Fechar a onda
- `docs/ONDA2_6_RESUMO.md` no formato dos anteriores, com todas as medições
  antes/depois, as amostras rotuladas e as divergências encontradas.
- Merge `--no-ff` na main + suíte rodada na main depois do merge.

### 4. Anti-padrões (não faça)

- ❌ **Rotular a amostra sozinho e declarar o portão verde.** A rotulagem é
  julgamento de negócio, é do Luiz (RE6).
- ❌ Ir para produção porque a cópia deu certo, sem ordem explícita (RE1).
- ❌ Pular o Passo 3 porque o piloto foi bem. 20 moléculas não são 624.
- ❌ Insistir contra a API instável, ou re-rodar em laço (RE4).
- ❌ Interpretar "0 achados" como resultado sem confirmar a API com chamada
  crua. Foi exatamente esse reflexo que salvou o piloto de 02/09.
- ❌ Escrever em produção sem backup confirmado (RE2).
- ❌ Esquecer de religar a varredura automática (RE3).
- ❌ `git add -A` (RE7). ❌ Encostar na Onda 3 (RE8).

### 5. Comece por aqui

Rode o **PASSO 1** e reporte. Não siga para o Passo 2 sem apresentar o
resultado; não siga para o Passo 3 sem a rotulagem do Luiz; não toque em
produção sem ordem dele.
