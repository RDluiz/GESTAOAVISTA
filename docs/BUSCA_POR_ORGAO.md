# Busca por ÓRGÃO — editais abertos, item a item (15/10/2026)

## O pedido
Luiz, 15/10/2026: *"gostaria de poder buscar editais não por nome do
medicamento, mas por órgão — colocar o nome do órgão e buscar todos os editais
de medicamentos que ele publicou. Tem muitos editais que os nomes não estão de
acordo com minhas listas e ele acaba não achando nada mesmo quando o edital
está aberto."*

As três buscas do sistema (PNCP, Oportunidades, Prospecção) partem da
molécula: o PNCP só devolve o edital se o nome que mandamos casar com o que o
órgão escreveu. Esta tela inverte a pergunta: **o que este órgão tem aberto
agora?**

## Onde está
- **Tela:** aba Prospecção → alternância no topo **"Por molécula | Por órgão
  (editais abertos)"** (`web/frontend/src/components/BuscaPorOrgao.jsx`; a
  escolha fica lembrada em `prospeccao_modo`).
- **Serviço:** `services/busca_por_orgao.py`.
- **Endpoints:** `GET /api/prospeccao/orgao/abertos?orgao=...&ufs=CE,RN` e
  `GET /api/prospeccao/orgao/sugestoes?q=...` (autocomplete de clientes).
- **Testes:** `tests/test_busca_por_orgao.py` (63 testes).
- **UF manda também na lista de órgãos** (pedido do Luiz, 15/10/2026): com
  UF marcada, o autocomplete só mostra clientes daquelas UFs; com o campo
  vazio, clicar nele lista os clientes da UF (os de mais linhas de contrato
  primeiro, até 100). O setor do consultor continua valendo por cima.
- **Colunas** (15/10/2026): PUBLICADO (data de publicação do edital no PNCP),
  ENCERRA, DIAS, unidade, UASG, UF, objeto, item, descrição, QTD,
  VL_UNIT_ESTIMADO, **VL_TOTAL_ITEM** (`valorTotal` do item), classe, por quê,
  molécula, fonte. Item com `orcamentoSigiloso` mostra "sigiloso" nos dois
  valores em vez de célula vazia.
- **Contador da última busca** (pedido do Luiz, 15/10/2026): na lista de
  órgãos, à frente do nome, um selo "N editais · dd/mm" com o resultado da
  última busca daquele órgão (verde se algum edital tinha item do portfólio,
  azul se só medicamento fora das listas, cinza "0 abertos"). Passando o mouse:
  data, UFs usadas e quantos editais com portfólio / fora das listas. Tabela
  `busca_orgao_ultima` (um resumo por órgão, sobrescrito a cada busca que
  COMPLETA; erro do PNCP não grava). É uma foto datada, não estado atual.
- **Medição ao vivo:** `scripts/medicoes/medir_busca_por_orgao.py` → grava
  `docs/MEDICAO_BUSCA_POR_ORGAO.md`. **Ainda não rodado** — a VM do Cowork
  não alcança o PNCP; tem que rodar no Windows.

## Nome da nossa base × nome do PNCP (16/10/2026)
Caso que abriu: Luiz buscou **"HOSP DE GUARNICAO DE JOAO PESSOA"** em PB e
veio zero. Medido no banco, eram três defeitos somados:
1. o nome digitado é o da NOSSA base, abreviado; o PNCP escreve "HOSPITAL DE
   GUARNICAO DE JOAO PESSOA". O filtro exigia o texto inteiro, e o `q` levava
   "HOSP" (termos múltiplos são AND na busca do PNCP, §2.2a);
2. o CNPJ do contrato (09.544.418/0001-34) não publica; quem publica é o
   **COMANDO DO EXERCITO (00.394.452/0001-03), unidade 160139**;
3. o cliente não tinha vínculo aprovado (1.265 dos 1.284 clientes não têm).

O sistema já sabia a resposta: `pncp_prospeccao` tinha 30 registros desse par.

**O que mudou:**
- **Índice de publicadores já vistos** (`publicadores_conhecidos`): junta
  prospecção, oportunidades e cruzamentos (publicador tirado do nº de
  controle) — 2.677 pares (CNPJ publicador, UASG) com nome do órgão, da
  unidade e UF. Cache de 10 min.
- **Nome por palavra, não por texto:** abreviação expandida (HOSP→HOSPITAL,
  SECR→SECRETARIA…), DE/DA/DO fora, prefixo tolerado (nome truncado).
- **Autocomplete com duas seções:** "Clientes nossos" e **"Unidades que
  publicam no PNCP"**. Escolher uma unidade consulta pelo par exato
  (`cnpj:uasg`), com o contador da última busca.
- **Cliente sem vínculo:** se o nome dele casa com uma unidade já vista na
  mesma UF, a busca inclui essa unidade e AVISA ("aprove o vínculo na aba PNCP
  → Vínculos"). Nada é gravado em `orgao_vinculos` — quem aprova é o humano.
- **Quando a unidade é usada sem o humano escolher** (`usar_sem_perguntar`),
  as três travas, cada uma de um erro medido sobre os 1.265 clientes sem
  vínculo:
  - nome IGUAL nos dois sentidos — "ESTADO DO TOCANTINS" não é a "DEFENSORIA
    PÚBLICA DO ESTADO DO TOCANTINS";
  - pelo menos uma palavra com identidade — "FUNDO MUNICIPAL DE SAUDE" (PE)
    casava o fundo de AFRÂNIO; truncado também conta ("MUNI");
  - resposta única: um CNPJ publicador, ou a MESMA UASG canônica (HMA de
    Brasília sob Exército e Base Administrativa, 160088). "MUNICIPIO DE
    GUARA" casava GUARANTÃ e GUARACI, ambos com UASG "1" — recusado.
  Resultado: 82 dos 1.265 clientes sem vínculo passam a ter a unidade certa
  achada pelo nome (amostra conferida à mão: Exército, EBSERH, municípios,
  Fiocruz, HFA). Os outros seguem como antes e a tela sugere.
- **Zero com explicação:** quando o PNCP devolve editais abertos mas nenhum
  casa, a tela lista quais órgãos/unidades vieram, clicáveis.
- Nome digitado IDÊNTICO ao de um cliente vai pelo caminho do cliente.

## O sistema aprende quem publica (16/10/2026)
Pedido do Luiz: *"quando eu escrevo SECRETARIA DE ESTADO DE SAUDE com a UF CE
selecionada, são vários CNPJs — o sistema deve aprender que deve direcionar
sempre como prioridade o CNPJ/UASG do publicador."*

**Prioridade, nesta ordem** (vale para a lista e para o botão Buscar com texto livre):
1. **★ sua escolha** — cada vez que o usuário digita um texto e escolhe um
   publicador ou cliente na lista (inclusive nos botões de "órgãos que o PNCP
   devolveu"), grava (palavras do texto, UFs) → escolha em
   `busca_orgao_aprendido`. Da próxima vez o MESMO texto (mesmas palavras, em
   qualquer ordem/acentuação) nas MESMAS UFs vai direto para lá, com aviso.
   Escolher outra coisa substitui: vale a mais recente. É compartilhado entre
   usuários (o publicador da SESA-CE é o mesmo para todo mundo).
2. **✓ vínculo** — clientes nossos que casam com o texto por palavra ("SECR
   DE SAUDE DO ESTADO DO CEARA", "SECR DA SAUDE DO EST DO CEARA"…) e têm UASG
   aprovada viram UMA linha por publicador: 07.954.480/0001-79 / 240001 (e as
   outras aprovadas, 460101 e 943001). Só decide sozinho se todos apontarem
   para o mesmo CNPJ publicador.
3. **nome** — unidade já vista no PNCP com o mesmo nome (travas acima).

**UASG antes de CNPJ inteiro:** quando o cliente tem a UASG aprovada, o
vínculo de CNPJ inteiro do mesmo publicador sai da consulta — o ESTADO DO
CEARÁ publica para 252 unidades (Polícia Militar, Bombeiros…).

Na lista, a seção **"Publicador no PNCP (prioridade)"** vem antes de
"Clientes nossos", e cada cliente com vínculo mostra "publica como: …".
O cliente agora também casa por palavra ("SECRETARIA DE ESTADO DE SAUDE"
não achava "SECR DE SAUDE DO ESTADO DO CEARA" por substring).

## Por que isto NÃO reabre o achado negativo §2.2
A §2.2 (`PNCP_MELHORIAS_BUSCA.md`, 31/08/2026) rejeitou a inversão de eixo
como **varredura automática**: ~684 órgãos, janela de 365 dias, editais +
atas + contratos — 197 a 810 editais e até 15 mil contratos por órgão, ~270
mil downloads de itens/ano. Aqui: **um órgão por vez, a pedido do usuário, só
editais, só `status=recebendo_proposta`** (filtro aplicado no servidor do
PNCP). O volume esperado é de dezenas de editais por órgão — **hipótese até o
script de medição rodar**. A conclusão da §2.2 continua de pé para varredura
em massa.

## Como funciona
1. **Quem consultar** (`resolver_consulta`):
   - CNPJ que está nos nossos contratos → **cliente**: consulta o CNPJ dele e
     os publicadores APROVADOS em `orgao_vinculos` (`termos_de_busca`), e
     filtra pelo par (CNPJ publicador, unidade) de `filtro_de_identidades`.
     Caso SESA-CE: fatura como 07.954.571/0001-04, publica como unidade 240001
     do ESTADO DO CEARÁ (07.954.480/0001-79) — a Polícia Militar, que publica
     sob o mesmo CNPJ, fica de fora. Sem vínculo aprovado → aviso de cegueira.
   - CNPJ que não é cliente → aceita esse publicador inteiro (todas as
     unidades; a tela tem um filtro de unidade).
   - Número de 4 a 9 dígitos → UASG (com aviso: 240001 também é uma comissão
     no Pará — o código não é chave nacional).
   - Texto → nome (o texto tem que estar no nome do órgão ou da unidade).
2. **Coleta:** `/api/search/` com `q=<termo>`, `tipos_documento=edital`,
   `status=recebendo_proposta`, `ufs` repetido; paginação por `total` sem teto
   fixo de páginas; teto de offset (10.000) → `truncado` na tela. Prazo já
   vencido é descartado. Depois os itens de cada edital, pelo cliente com cache
   (T2.1), 8 em paralelo.
3. **Classificação — quem decide é o ITEM, nunca o objeto:**
   - **Do portfólio:** casa com prioritários + contratos + REME pela régua da
     conferência (`bate_grupo_tolerante`). Mostra a molécula e a(s) fonte(s).
     O vocabulário é indexado pelo prefixo de 5 letras da palavra-chave — índice
     exato, teste compara com força bruta.
   - **Medicamento fora das listas** (`tem_cara_de_medicamento`), em ordem:
     serviço → não; exclusão forte (uso veterinário, químico com nº CAS,
     descritor "MATERIAL:", antibiograma, reagente, saneante) → não; descritor
     CATMAT de medicamento (PRINCÍPIO ATIVO / FORMA FARMACÊUTICA / CONCENTRAÇÃO
     / DOSAGEM) → sim; material médico (seringa sem "preenchida", equipo,
     luva…) → não; dose + forma farmacêutica → sim; nome solto ("Ampicilina")
     em edital cujo objeto é medicamento → sim, com motivo "pelo objeto do
     edital".
   - **Outros:** escondidos por padrão, contados no chip.
   - **Sem itens:** o PNCP não devolveu a lista (`listar_itens` devolve [] tanto
     para lista vazia quanto para falha de rede) — o edital fica na tela com o
     objeto.

   Medido sobre 31.053 itens do `pncp_itens_cache` (15/10/2026), sem o sinal
   do objeto: 15.556 portfólio · 2.033 medicamento fora das listas · 13.464
   outros. Os nomes soltos (Dimenidrinato, Diclofenaco, Deslanósido) só são
   pegos pelo sinal do objeto, que o cache não guarda — por isso não entram
   nessa conta.

## Silêncio da fonte (regras aplicadas)
- HTTP ≠ 200, exceção ou formato inesperado → HTTP 502 com a mensagem; nunca
  "0 editais".
- A resposta declara o escopo olhado (publicadores, unidades, UFs).
- Zero editais → *"diz respeito SÓ a esse publicador — o mesmo órgão pode
  publicar sob outro CNPJ"*.
- Consultor só consulta as UFs do seu setor (`get_user_ufs`).
- Nada é apagado nem marcado por ausência. Gravações: o cache de itens (como
  em qualquer leitura de itens) e o resumo da última busca por órgão.

## O que falta
1. **Rodar `python scripts/medicoes/medir_busca_por_orgao.py` no Windows.** Critério:
   p90 ≤ 100 editais abertos por órgão e ≤ 90 s a frio. Se passar disso, a
   chamada vira job em segundo plano (padrão de `/prospeccao/varrer`).
2. Conferir com 2–3 editais reais que a busca por molécula não achou.
3. Não validado ao vivo: `q` só com UASG e só com nome na `/api/search/`. Há
   também o endpoint oficial `/api/consulta/v1/contratacoes/proposta` com
   `cnpj` + `codigoUnidadeAdministrativa`, que filtra no servidor — candidato
   se a busca por nome se mostrar fraca.
4. A busca de abertos da aba Oportunidades (`oportunidades_service.
   buscar_abertos`) ainda corta em 4 páginas × 50 e trata erro HTTP como lista
   vazia — mesmo defeito que esta tela evita. Conserto separado.
