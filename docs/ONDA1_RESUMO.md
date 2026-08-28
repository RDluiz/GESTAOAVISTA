# PNCP — Onda 1: cobertura e alarme

Título do PR: `PNCP — Onda 1: cobertura e alarme`

## O que mudou

1. **Cursor rotativo com orçamento híbrido** (`services/pncp_service.py`):
   tabela própria `pncp_cursor_varredura` (o histórico do rodízio sobrevive à
   limpeza dos cruzamentos); chave canônica em **dígito puro**; varredura
   automática com `listar_alvos_hibrido` — `fatia_valor=100` (ordem `valor`,
   vigilância diária do que fatura) + 200 (ordem `rodizio`, cobertura da
   cauda), configurável, default explícito. A busca manual continua
   priorizando valor.
2. **Canário de contrato por rodada** (`pncp_api.py`,
   `services/pncp_service.py`, `prospeccao_service.py`,
   `oportunidades_service.py`): `verificar_saude_busca()` exige `total > 0` e
   os campos `items`/`total`/`numero_controle_pncp`/`data_publicacao_pncp`/
   `orgao_cnpj`; falha → `logger.error` com payload truncado, estado gravado
   em `app_meta` (`pncp_canario_estado`), varredura aborta com **erro
   estrutural** (nunca "0 achados"). Falha transitória NÃO fica cacheada
   (revalida). `/varredura/status` lê o estado de `app_meta` sem disparar
   rede (`canario_estado`). Badge vermelho na aba PNCP.
3. **Paginação** (`pncp_api.py`, `prospeccao_service.py`):
   `SEARCH_PAGE_SIZE` 500 → 1000; `buscar_em_aberto` com `tam_pagina=500`
   (teto 200 → 2.000 por molécula) e flag `truncado` repassada à tela.
4. **Status `SEM_ITENS`** (`services/pncp_service.py`): constante com peso
   próprio (5, depois de `SEM_REGISTRO`), aplicado no caminho "sem itens
   legíveis" de `_detalhar_itens`; Contrato/Empenho NUNCA recebem (item-less
   por definição); contado em `resumo()` e tratado em `carregar_flags`;
   card/filtro na aba PNCP.
5. **`estrito` reativado** (`_detalhar_itens`): a conferência item a item já
   era sempre feita; `precisao="itens"` agora DESCARTA a contratação cujos
   itens não puderam ser lidos (`listar_itens=[]`), o amplo mantém como
   `SEM_ITENS`. Docstring de `varrer` corrigida (texto enganoso).
6. **Testes** (`tests/test_pncp_api.py`, `tests/test_pncp_service.py`): 29
   testes novos, todos **sem rede**, com payloads reais gravados em
   `tests/fixtures/pncp/` (6 arquivos, ~140 KB).

## O que a seção 2 do diagnóstico move (e para quanto)

| Seção | Antes | Depois |
|---|---|---|
| §2.1 Cobertura | 25% da carteira (1.214/4.793 pares), sempre os mesmos 300 | 100% da carteira; top-100 diário + cauda em ~24 dias |
| §2.4 Paginação | `SEARCH_PAGE_SIZE=500`; `buscar_em_aberto` 50×4 = 200/molec., truncado em silêncio | 1000; 500×4 = 2.000/molec., truncamento reportado |
| §2.7 Canário/testes | 0 testes de PNCP; mudança de contrato = "0 achados" em silêncio | canário ruidoso + estado em `app_meta` + 29 testes de contrato |
| §2.9 Dado | 81 linhas "sem controle" (medição corrigida: 214 SEM_REGISTRO por projeto; 166 Contrato/Empenho item-less) | status `SEM_ITENS` separa o caminho latente de achado real |

## Validações ao vivo (2026-08-28)

- `tam_pagina=1000` na `/api/search/`: HTTP 200, 1000 itens de 240.305 —
  registrado na constante `SEARCH_PAGE_SIZE`.
- Consulta canário `q=medicamento`, `tipos_documento=edital`: total=240.305
  (e 240.323 na revalidação do E2E), campos todos presentes.
- Verificação **end-to-end** em cópia de `dados.db` (`/tmp/e2e.db`), rede
  ligada: rodada 1 (limite=5) → 5 alvos com cursor em dígito puro; rodada 2
  → 5 alvos **completamente diferentes** (intersecção vazia); canário
  `ok=True`; nenhuma varredura abortou.
- Fixtures capturadas ao vivo (payloads reais, GETs públicos de leitura).

## Bugs encontrados em revisão (B1–B9) e o que cada um teria custado

| Bug | O que era | O que teria custado |
|---|---|---|
| B1 | `CAMPOS_CONTRATO_BUSCA` sem `self.` → NameError em 100% das chamadas do canário | o canário (a apólice) derrubava TODAS as varreduras — pior que o problema que detecta |
| B2 | chave do cursor em string vs tupla na consulta | rodízio nunca casava → voltava ao comportamento antigo sem aviso |
| B3 | `.get()` sem default → `None` + `na_position="last"` | nunca-varrido ia para o FIM — rodízio invertido |
| B4 | `automatica=True` faltava no `VarrerRequest` | a varredura automática nunca usava o rodízio |
| B5 | falha do canário cacheada 30 min | uma falha transitória (timeout/502) travava as 3 varreduras por 30 min |
| B6 | `/varredura/status` (polling) disparava verificação nova | o frontend pagava requisição ao PNCP a cada poll |
| B7 | `estrito` parâmetro morto (conferência já era sempre feita) | `precisao="itens"` não fazia nada; docstring enganosa escondia |
| B8 | medição do §2.9 incorreta (81 era nº de princípios, não linhas) | consertaria 0 linhas; blindou caminho latente com critério errado |
| B9 | máscara de CNPJ: cursor grava dígito puro, consulta procurava mascarado | todo alvo parecia nunca-varrido → rodízio morto pela 3ª vez, disfarçado |

**Sinal:** quatro dos seis primeiros bugs passaram por teste verde — fixture
de teste com CNPJ limpo não reproduzia a assimetria da produção. A verificação
end-to-end em cópia do banco real é agora parte obrigatória do fechamento de
cada onda.

## Divergências entre o diagnóstico e a API real

Nenhuma hipótese do diagnóstico foi contrariada pela API. As validações ao
vivo confirmaram os parâmetros e campos documentados.

## Notas de operação

- `config.json` contém informação interna (e-mails corporativos, textos de
  cobrança, consultores) — **NÃO pode ir para remoto público**. A migração
  para `.env` continua pendente (`.env.example` já está no lugar).
- O backup pré-Onda 1 está em `C:\Users\PICHAU\backup_RESERVA_WEB_20260828\`
  (único retorno ao estado anterior — o commit baseline já contém a Onda 1).
