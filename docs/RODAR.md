# Como rodar e validar o app (validação manual da UI)

Guia para subir o app e conferir na tela as mudanças das abas PNCP,
Oportunidades e Prospecção (onda de leitura de 08/09/2026). A validação por
browser é manual — são 2 minutos de clique.

## Subir o app

```bash
# Terminal 1 — backend FastAPI (porta 8000)
cd web/backend
python -m uvicorn app.main:app --port 8000 --host 127.0.0.1 --no-proxy-headers

# Terminal 2 — frontend React/Vite (porta 5174, proxy /api -> 8000)
cd web/frontend
npm run dev
```

Acesse **http://localhost:5174** e faça login.

> Para testar a API sem a UI (curl), gere um token de teste — **sem gravar o
> token em lugar nenhum** (use na mesma chamada):
> `TOKEN=$(python scripts/token_teste.py <usuario>)` (da raiz; digite o nome do
> usuário para confirmar) e passe `Authorization: Bearer $TOKEN`. Vale no máximo
> 15 min e não se renova; `--invalidar` derruba antes da hora. Desde 07/12/2026
> o token leva a versão da senha, e o antigo `create_access_token({'sub': ...})`
> é recusado.
> **Usuários de teste:** `admin` (vê tudo) ou um consultor do mapa
> (ex.: `ALYNE` → só SP) para exercer o isolamento por UF.

## Checklist de validação da UI (abas alteradas)

### Aba Prospecção (Contratos → Prospecção)
1. **Visão "por órgão" (a que abre por padrão)** com um princípio ativo
   (ex.: DENOSUMABE). Clicar cada chip de estágio e conferir que a coluna
   ESTAGIO da tabela mostra o estágio clicado (o filtro é do servidor).
2. **Chip cujo estágio não tem órgão** (ex.: "Contrato vigente" em
   DENOSUMABE): tabela vazia e **NENHUMA faixa âmbar**. (Antes do F1-BUG a
   tela dizia "Mostrando 0 de 364" — esse texto não pode voltar.)
3. **Alternar** para "documento a documento" **com o chip ativo**: o filtro
   é preservado e as contagens continuam coerentes.
4. **Baixar o limite para 10** (campo "Limite" ao lado do Filtrar): a faixa
   âmbar "Mostrando X de Y" volta com os números certos (ex.: Homologado em
   DENOSUMABE → 159 total, 10 exibidos).
5. Cartões do topo batem com a tabela (mesmos filtros).

### Aba Oportunidades (Contratos → Oportunidades)
6. Confirmar que aparecem **órgãos onde ainda não vendemos** (coluna
   RELAÇÃO = "novo órgão") — a ordenação é por urgência, não por carteira.
7. Campo "Limite" + faixa âmbar de truncamento (total 6.965 hoje).
8. Buscar um **lote** no campo princípio ativo (ex.:
   `PEMBROLIZUMABE, ELTROMBOPAGUE`) — volta das duas moléculas.

### Aba PNCP (Contratos → PNCP)
9. Campo **"Empresa / Fornecedor"**: digitar `ONCOPROD` (ou um CNPJ) e
   Filtrar — a listagem mostra só os cruzamentos onde ela é a vencedora.

## Notas de operação (importantes)

- **Commit `e067c91`** mistura a onda de leitura D1–D4 do service de
  Oportunidades com a **Frente 2** (correção do `DATE('now')` UTC + margem
  do DELETE). Está documentado na mensagem — **reverter `e067c91` reverteria
  também a proteção do DELETE** que apaga oportunidades à noite.
- **`DATE('now')` em `pncp_service.py:842/862/867`** (seleção de alvos da
  varredura) segue **aberto**, aguardando decisão — não mexer sem o Luiz.
- **Isolamento por UF**: a regra mora em `_where_prospeccao`/
  `_where_oportunidades` via `ufs_permitidas` (derivado do setor do usuário
  no mapa de consultores). Os testes `tests/test_isolamento.py` cobrem os
  caminhos novos com `estagio`/`por_orgao` e incluem teste de mutação.

## Rotas administrativas (operação via `curl`)

<!-- ADICIONADO em 10/11/2026 (Tarefa C4): documentação das 6 rotas administrativas -->
Estas 6 rotas não têm botão dedicado na tela principal e existem para manutenção
e operação manual com token de administrador (`<TOKEN>` gerado pelo comando da
seção acima):

1. **`POST /api/config/otimizar_banco`** (`require_admin`)
   - **O que faz:** executa `VACUUM` + `ANALYZE` no SQLite, desfragmentando o
     arquivo `dados.db` e atualizando as estatísticas do planejador de queries.
   - **Quando chamar:** após limpezas grandes, backfills volumosos ou remoção de
     tabelas/índices.
   ```bash
   curl -X POST http://localhost:8000/api/config/otimizar_banco \
     -H "Authorization: Bearer <TOKEN>"
   ```

2. **`POST /api/vendas/reindexar_fts`** (`require_admin`)
   - **O que faz:** reconstrói o índice textual FTS5 (`vendas_fts`) sobre
     `empenho`, `numero_nf`, `contrato` e `observacoes` da tabela `vendas`.
   - **Quando chamar:** após importações ou correções manuais em massa na tabela
     `vendas` quando `FTS_VENDAS_HABILITADO` estiver ativo.
   ```bash
   curl -X POST http://localhost:8000/api/vendas/reindexar_fts \
     -H "Authorization: Bearer <TOKEN>"
   ```

3. **`POST /api/vendas/reagregar`** (`require_admin`)
   - **O que faz:** invalida todos os caches em memória (TTL + CMM) e reconstrói
     a tabela agregada `agg_vendas_mensal`.
   - **Quando chamar:** após ajustes manuais no banco em `vendas` ou `contratos`
     feitos fora do fluxo normal de upload.
   ```bash
   curl -X POST http://localhost:8000/api/vendas/reagregar \
     -H "Authorization: Bearer <TOKEN>"
   ```

4. **`POST /api/kpi/religar`** (`require_admin`)
   - **O que faz:** recalcula imediatamente o cruzamento (`kpi_ligacao`) entre
     os processos do checklist KPI e os contratos/editais PNCP.
   - **Quando chamar:** após aprovar novos vínculos de órgão (`orgao_vinculos`),
     alterar de-para manual ou rodar backfill do PNCP sem querer esperar a
     rotina periódica.
   ```bash
   curl -X POST http://localhost:8000/api/kpi/religar \
     -H "Authorization: Bearer <TOKEN>"
   ```

5. **`GET /api/capag/status`** (`get_current_user`)
   - **O que faz:** informa quantos municípios e estados estão carregados nas
     tabelas CAPAG (`capag_municipios` e `capag_estados`) e a data da última
     verificação/atualização.
   - **Quando chamar:** para conferir rapidamente se a base CAPAG do Tesouro
     Nacional está populada e atualizada.
   ```bash
   curl http://localhost:8000/api/capag/status \
     -H "Authorization: Bearer <TOKEN>"
   ```

6. **`POST /api/capag/atualizar`** (`require_admin_ou_supervisor`)
   - **O que faz:** consulta o CKAN do Tesouro Nacional e baixa/reimporta as
     planilhas CAPAG se houver recurso novo (ou sempre, se `?forcar=true`),
     devolvendo as colunas identificadas e amostra de linhas.
   - **Quando chamar:** quando o Tesouro publicar nova versão da CAPAG ou para
     validar o parser com `?forcar=true`.
   ```bash
   curl -X POST "http://localhost:8000/api/capag/atualizar?forcar=true" \
     -H "Authorization: Bearer <TOKEN>"
   ```
