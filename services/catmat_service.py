"""
CATMAT — catálogo de materiais do Compras.gov.br (Onda 3, T3.1).

# ADICIONADO em 10/11/2026 (Tarefa B1): as tabelas `catmat_itens` e `catmat_pdm`
# e as funções que só existiam para elas (`carregar_catmat`, `gravar_itens`,
# `gravar_pdms`, `marcar_ausentes`, `nomes_pdm`, `e_lixo_pdm` e helpers de
# coleta) foram removidas — substituídas por `dp_catalogo_item` e
# `dp_catalogo_pdm` em `services/dados_publicos/catalogo.py`. Os comentários de
# decisão e constantes de referência da Onda 3 permanecem preservados abaixo.

O QUE É E O QUE NÃO É
---------------------
Espelho local da classe **6505 ("Drogas e medicamentos")** do catálogo
federal. É dado de APOIO. Não é fonte de contratação, não muda o eixo da
busca e não encosta no matcher de produção (R2/R3 da Onda 3): a
`/api/search/` do PNCP continua sendo quem devolve contratações. O que o
CATMAT tem de interessante é o `nomePdm` — o princípio ativo canônico do
governo — que a §2.5 levantou como candidato a fonte de sinônimos. Se ele
serve ou não é o que a T3.2 vai MEDIR; esta carga só põe o dado ao alcance
da régua.

CONTRATO DA API — VALIDADO AO VIVO EM 02/09/2026
------------------------------------------------
Base: https://dadosabertos.compras.gov.br

  · Envelope: dict com `resultado` (array) + `totalRegistros` +
    `totalPaginas` + `paginasRestantes`. NÃO é `data` nem `items`.
  · `tamanhoPagina`: mínimo não documentado (5 devolve HTTP 400; 10
    funciona) e **teto real de 500** — 1000 devolve HTTP 400. Portanto
    12.372 itens custam **25 requisições**, dentro do teto da R7.
  · **Fim de coleção é HTTP 200 com `resultado` VAZIO e
    `paginasRestantes=0`** — e isto é o OPOSTO do `/atas` do PNCP, onde
    página além do fim devolvia HTTP 400. Quem copiar a condição de parada
    da Onda 2.5 para cá erra: aqui não vem 400 nenhum.
  · Volumes na 6505: 12.372 itens (6.736 com `statusItem=true`) e 1.892
    PDMs (1.582 com `statusPdm=true`). A literatura dizia 5.788/1.430 —
    está desatualizada.
  · A contagem **OSCILA entre chamadas** (12.372 e 12.359 com segundos de
    diferença). Nenhum aceite desta carga asserta igualdade exata.
  · `nomePdm` vem tanto no item quanto no PDM; `statusPdm` só vem no PDM.
  · Rate limit: **não medido** — o canal disponível na sessão em que este
    contrato foi validado tinha cache e não permitia medir cadência. Por
    isso a sessão nasce com backoff ligado, por precaução e não por
    medição.

A REGRA DA AUSÊNCIA (R11 + silêncio da fonte)
---------------------------------------------
Nenhum caminho deste módulo executa DELETE. Toda carga carimba `visto_em`
nas linhas que ENXERGOU. Só uma carga **íntegra** — que varreu a classe
inteira, sem `limite`, sem filtro de status e sem truncar — tem o direito
de carimbar `ausente_em` no que não viu. Carga parcial não tem opinião
sobre o que não olhou: a linha antiga fica exatamente como estava.
Item que reaparece tem o `ausente_em` zerado.

Este é o mesmo erro do "dia 366" da Onda 2.6 com outra roupa: apagar (ou
marcar) por ausência sem antes perguntar se a fonte chegou a olhar ali.
"""

BASE = "https://dadosabertos.compras.gov.br"
EP_ITEM = "/modulo-material/4_consultarItemMaterial"
EP_PDM = "/modulo-material/3_consultarPdmMaterial"

#: Grupo 65 / classe 6505 = "Drogas e medicamentos".
CLASSE_MEDICAMENTOS = 6505

#: Teto REAL medido em 02/09/2026 (1000 → HTTP 400).
CATMAT_PAGE_SIZE = 500
#: 12.372 itens / 500 = 25 páginas. A folga cobre o catálogo crescer sem
#: mexer no código; a R7 (teto de ~50 requisições) continua respeitada.
CATMAT_MAX_PAGINAS = 40

TIMEOUT = 60

#: Kill-switch (R6): sem a flag, a carga recusa. Desligável sem deploy.
META_CATMAT_ATIVO = "catmat_carga_ativa"
ENV_CATMAT_ATIVO = "CATMAT_CARGA_ATIVA"

#: Lixo do catálogo — entradas de `nomePdm` que não são princípio ativo.
#: Mesmo tratamento que a §2.5 deu ao D3: lista de exclusão, nunca DELETE no
#: dado. Levantadas na inspeção do catálogo em 02/09/2026.
#:
#: Elas importam para a MEDIÇÃO, não para a carga: se entrarem no
#: denominador da cobertura do Portão 1, o catálogo parece pior do que é —
#: e um portão reprovado por lixo de catálogo é um achado negativo falso.
PDM_EXCLUIDOS = (
    "MATERIAL FARMACOLOGICO", "MATERIAL PARA DESINFECCAO",
    "MASSA SUPOSITORIO", "ENTORPECENTE", "MEDICAMENTO HOMEOPATICO",
    "LYSOFORM", "DILUENTE DE VACINA", "SORO",
)

#: Padrões de desativação que o próprio catálogo escreve no nome do PDM
#: ("BEZAFIBRATO INATIVO TEM OUTRO", "ANLODIPINA BESILATO INATIVADO TEM
#: OUTRO"). Note que o nome ainda contém a molécula — por isso a exclusão é
#: por PADRÃO no nome, e não por `statusPdm`: há PDM ativo com nome sujo e
#: PDM inativo com nome limpo.
#: Comparados contra o nome já passado por `norm()` — MAIÚSCULO e SEM
#: ACENTO. Por isso "NAO USAR" e não "NÃO USAR": a versão acentuada nunca
#: casaria, e ficaria ali parecendo cobertura que não existe. O catálogo
#: escreve `FITOTERÁPICO ( NÃO USAR)`, que vira `FITOTERAPICO ( NAO USAR)`.
PDM_PADROES_LIXO = ("INATIVO TEM OUTRO", "INATIVADO TEM OUTRO",
                    "TEM OUTRO", "NAO USAR", "CANCELADO")
