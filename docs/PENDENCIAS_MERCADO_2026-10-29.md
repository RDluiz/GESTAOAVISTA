# Pendências da aba Mercado — registradas em 29/10/2026 (não executar agora)

## Item B — aviso de busca em andamento

Quando `coleta.coletar_em_segundo_plano` devolve `False` porque já há coleta
rodando, o botão não avisa. O clique do plano às 12:5x caiu durante a coleta
do PI; o de 14:5x caiu durante a BA. Fazer o botão mostrar
`busca em andamento: <UF/plano>, desde HH:MM`, lendo `coleta.estado()`
(`rodando`, `mensagem`, `inicio`). Vale para `/api/mercado/coletar` e
`/api/mercado/coletar-plano`.

## Item B/11 — reduções de requisições do PCA (aprovadas como ideia)

1. Testar `tamanhoPagina` no endpoint de **unidades** (hoje ele devolve 10 por
   página e ignora o parâmetro); se aceitar, reduz a maior fatia do CE.
2. Cachear a lista de unidades enquanto `consolidado.dataAtualizacao` e
   `quantidade_fonte` não mudarem.
3. Pular `itens_da_unidade` de unidades já lidas por completo
   (`ultima_completa` e `itens_lidos == quantidade_fonte`) quando a fonte não
   atualizou.
4. No plano inteiro, só reler se `dataAtualizacao`/quantidade mudarem.

Contexto medido: o PCA 2026 do CE não muda desde **05/09/2025**; a verificação
real de 29/10 gastou 253 requisições/375 s, sendo 183 só de unidades (10 por
página). O endpoint de itens já usa 500/página.

## Item D/3 — tamanho e conteúdo sem uso

O `dados.db` está em ~1,4 GB. A coleta do PI somou ~81 MB **sem descrição de
produto**; PI tem 10.543 linhas e RJ 37.640. Pedido: relatório de **tamanho por
tabela e por UF** e do que é guardado sem servir para molécula, fornecedor ou
valor. Não fazer agora; entra depois dos itens B e do certificado da BA.

## Item G — cortes de 1.000 em PE (2026)

- **SECRETARIA DE SAUDE** (10572048000390), unidade Hospital Agamenon
  Magalhães: **1.000 itens**; **HEMOPE** (10564953000136): **1.000 itens**.
- O PE-Integrado (peintegrado.pe.gov.br/Portal/Pages/PlanoContratacoesAnuais.aspx)
  só traz demanda por DFD/classe, sem molécula: avaliar como **reserva
  parcial**.

## Item 7 — preço unitário fora da curva

- **SERINGA 5ML 2027**: R$ 372 mi / 744 = **R$ 500 mil/unidade**. Marcar
  suspeito por preço unitário fora da curva do mesmo item, não só por total
  ≥ R$ 1 bi.

## D/3 — peso do plano

- Plano inteiro pela CLI: **~7 min 39 s** e **~+160 MB**; `dados.db` agora em
  **~1,55 GB**. Entra na análise de tamanho por tabela/UF do item D/3.

## Registro de 29/10/2026 17:31–17:35 (não corrigir agora)

### Rotina automática repete falha permanente de hora em hora

Com o `.env` sem `DADOS_PUBLICOS_AUTO_DIAS`, a rotina `dados_publicos` rodou na
subida (GO 2026-07..10 e BA 22 meses; BA falhou por SSL) e entrou em "nova
tentativa em 60 min". Uma fonte com defeito permanente (certificado) vira
tentativa de hora em hora para sempre. **Correção futura:** além do padrão 0,
falha do tipo certificado/configuração **não** entra no ciclo de repetição
horária — reporta e para.

### Coleta do botão × escrita concorrente no `dados.db`

`POST /api/mercado/coletar` às 17:32 falhou às 17:35 com
`sqlite3.OperationalError: database is locked` em `repositorio.gravar`
(l.531, INSERT em `dp_coletas`). A escrita concorrente foi a reclassificação
real de 29/10 (17:35:06–17:36:44), não a reconstrução (essa só rodou às 17:41).
**Correção futura:** `busy_timeout` adequado na conexão de gravação da coleta;
se ainda assim travar, a coleta marca "não gravou: banco ocupado por outra
operação" e a tela mostra isso (hoje a falha só aparece no log). Testar com
duas conexões disputando a escrita.

### Regra de trabalho: avisar banco ocupado/livre

Toda operação que grave no `dados.db` deve avisar **"banco ocupado" no início
e "banco livre" no fim**, para o Luiz não clicar em Atualizar no meio.

