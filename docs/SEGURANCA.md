# Segurança — estado atual e roteiro (pilares 6, 11, 12)

> **Atualizado em 11/08/2026** (correções da auditoria independente pós-fases
> 1-3 — ver `docs/VERIFICACAO.md`). Itens novos desde 10/08 marcados abaixo;
> o resto desta seção é a entrega original de 10/08, ainda válida.

## O que JÁ está implementado (10/08/2026, com adições de 11/08)

### Pilar 6 — Segredos
- Nenhuma senha padrão embutida no código (`app/models/user.py` reescrito):
  - usuários com senha padrão antiga → `deve_trocar_senha=1` (modal obrigatório);
  - senha de usuário existente **nunca** é redefinida pelo boot;
  - admin criado com senha aleatória impressa UMA vez no log, se não houver admin;
  - usuário novo criado por admin nasce com troca obrigatória (senha inicial temporária).
- `.env` no `.gitignore` (já era); `.env.example` versionado sem valores.
- Token ngrok **removido do .env** e blocos de ngrok **removidos dos .bat**.
  ⚠️ **Ação pendente sua (2 min):** revogar o token no painel do ngrok
  (dashboard.ngrok.com → Your Authtoken → Revoke). Remover do arquivo não
  revoga o lado do ngrok.
- **`[CORRIGIDO em 11/08/2026]`** `start_local.bat`/`start_ngrok.bat` ainda
  imprimiam `LOGIN: admin / Gestao@2026` fixo no console, divergente do
  mecanismo real (senha aleatória gerada no boot, impressa uma vez no log) —
  removido; o script agora só orienta a olhar o log.

### Pilar 11 — Rate limiting
- `app/limiter.py` (instância única) + `app.state.limiter` correto.
- Login: 5/min/IP · Troca de senha: 10/min/IP · Reporte de erros: 30/min/IP.
- Excesso → **429 com Retry-After** (antes devolvia 500).
- Limite por USUÁRIO (não IP) fica para quando houver borda (LAN compartilha IP).

### Pilar 12 — TLS e headers
- Headers de segurança em toda resposta (`SecurityHeadersMiddleware`):
  `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`,
  `Strict-Transport-Security` (ativa quando houver HTTPS).
- CSP no `index.html` (script-src 'self', frame-ancestors 'none', etc.) —
  mitiga o roubo do JWT do localStorage por XSS.
- `start_https.bat`: sobe o uvicorn com TLS se `cert.pem`/`key.pem` existirem.

### Pilar 8 — Error reporting
- ErrorBoundary global + captura de `error`/`unhandledrejection` + botão
  "Reportar erro" em toda tela → `POST /api/erros` → `logs/erros_reporte.jsonl`.
- Payload: rota, versão do build, usuário, últimas 10 ações, stack, comentário.
- Sanitização: nunca inclui valores de inputs/tokens no front; **`[REFORÇADO
  em 11/08/2026]`** o servidor agora também sanitiza (`app/routers/erros.py`)
  antes de gravar em `logs/erros_reporte.jsonl` — regex redige JWT, CPF,
  CNPJ e qualquer `senha*=`/`token*=`/`secret*=` que tenha escapado da
  sanitização do front (achado da auditoria: a mensagem de erro do
  navegador podia carregar esses valores sem que o front soubesse mascarar).
- **`[NOVO em 11/08/2026]`** `detail=str(e)` de exceção genérica revisado em
  12 routers (33 ocorrências) — trocado por `mensagem_erro_segura()`
  (`app/erro_seguro.py`), que loga a exceção completa no servidor e devolve
  ao cliente uma versão curta sem caminho de arquivo local.

### Pilar 10 — Gate de auditoria
- `python audit_gate.py` — segredos em código, rotas sem auth, .env, pip-audit
  (opcional), pytest. **Falha = bloqueia a entrega.**
- **`[REFORÇADO em 11/08/2026]`** a checagem de rotas usava introspecção que
  quebrava silenciosamente com fastapi/starlette sem pin de versão — o gate
  aprovava mesmo com rota sem autenticação plantada de propósito. Corrigido
  (recursão em `original_router.routes` + piso mínimo de rotas encontradas)
  e as dependências agora têm teto de versão (`requirements-lock.txt`).

### Monitoramento (novo em 11/08/2026)
- `backup_auto.py` grava `Backups/status.json` a cada execução (sucesso ou
  falha); `GET /api/health` lê esse arquivo e marca `status: "degraded"` se o
  último backup bem-sucedido tem mais de 36h ou nunca rodou — antes um backup
  quebrado só aparecia se alguém abrisse a pasta manualmente.
- Quando um filtro de escopo trava por fail-closed e zera o resultado, a
  resposta ganha `aviso_escopo` e o front mostra um banner (ver
  `docs/RBAC.md` item 6) — evita o usuário achar que "não tem dado" quando na
  verdade o sistema bloqueou por segurança.

---

## O que ainda NÃO existe e como chegar lá

### HTTPS real na LAN (recomendado antes de qualquer acesso externo)
1. `mkcert -install` (https://github.com/FiloSottile/mkcert) na máquina do servidor;
2. `mkcert -cert-file cert.pem -key-file key.pem localhost 192.168.x.x`;
3. Instalar a CA raiz do mkcert nas máquinas dos consultores (uma vez);
4. Rodar `web/start_https.bat` (ou uvicorn com `--ssl-keyfile/--ssl-certfile`);
5. Ajustar `vite.config.js` proxy target para `https://localhost:8000`.
- Com HTTPS ativo: evoluir o token do localStorage para **cookie HttpOnly +
  Secure + SameSite=Strict** + token CSRF (mudança maior no front — fazer como
  fase própria).

### WAF / Bot Fight / borda (quando houver acesso externo OFICIAL)
- Publicar atrás de **Cloudflare** (proxy) ou **nginx** com:
  - WAF rules + Bot Fight Mode (Cloudflare);
  - rate limit por IP **e** por usuário (login: 5/min; API: 60/min);
  - TLS Full (Strict) com HSTS (`max-age=31536000; includeSubDomains`);
  - bloqueio de países fora do Brasil, se aplicável.
- Alternativa corporativa: VPN — elimina a borda pública por completo.
- **Não usar ngrok de novo** (túnel de terceiro sem controle de rede).

### Cookies/CSRF (evolução)
- Hoje: JWT em localStorage + header `Authorization` (sem CSRF via cookie —
  o token viaja no header; a ameaça real é XSS, mitigada por CSP).
- Com HTTPS: migrar para cookie HttpOnly + CSRF token em header duplo.

### Monitoramento
- `logs/erros_reporte.jsonl` acumula tickets; revisar semanalmente.
- `GET /api/health` com `degraded` já cobre o básico de disponibilidade.

---

## Ação manual pendente (2 minutos)
1. **Revogar o token do ngrok** no painel (mesmo sem usar o túnel — o token
   já foi considerado comprometido em 31/07/2026).
2. Definir `ENABLE_DOCS=1` no `.env` somente quando quiser usar o Swagger
   local; deixar desligado no dia a dia.
