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
- Token do túnel de terceiro **removido do .env** (10/08/2026); o
  `audit_gate.py` reprova o `.env` se ele voltar. **`[07/12/2026]`** os
  scripts de subida antigos (túnel de terceiro, TLS local e `--reload`)
  foram apagados: a subida é `iniciar_rapido.bat` (uso diário),
  `start_local.bat` e `start_dev.bat` (este com `--reload`, só para
  programar).
- **`[CORRIGIDO em 11/08/2026]`** `start_local.bat` (e o script do túnel, hoje
  apagado) imprimiam `LOGIN: admin / Gestao@2026` fixo no console, divergente do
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
- TLS: a API escuta só em `127.0.0.1`, em HTTP; o HTTPS fica na borda do
  Cloudflare Tunnel + Access (decisão de 07/12/2026). O script de TLS local
  foi apagado em 07/12/2026.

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

### HTTPS (na borda do túnel)
- Desde 07/12/2026 a API e o Vite escutam só em `127.0.0.1`: não há acesso
  pela LAN, e o roteiro antigo de HTTPS na LAN (mkcert, certificado por IP)
  foi abandonado. Quem está fora entra pelo Cloudflare Tunnel + Access, que
  termina o TLS na borda com certificado de domínio (onde o HSTS vale).
- Com o HTTPS da borda ativo: evoluir o token do localStorage para **cookie
  HttpOnly + Secure + SameSite=Strict** + token CSRF (mudança maior no front —
  fazer como fase própria).

### WAF / Bot Fight / borda (quando houver acesso externo OFICIAL)
- Publicar atrás de **Cloudflare** (proxy) ou **nginx** com:
  - WAF rules + Bot Fight Mode (Cloudflare);
  - rate limit por IP **e** por usuário (login: 5/min; API: 60/min);
  - TLS Full (Strict) com HSTS (`max-age=31536000; includeSubDomains`);
  - bloqueio de países fora do Brasil, se aplicável.
- Alternativa corporativa: VPN — elimina a borda pública por completo.
- **Nenhum túnel sem controle de acesso**: só Cloudflare Tunnel + Access (ou
  Tailscale); nunca porta aberta no roteador.

### Cookies/CSRF (evolução)
- Hoje: JWT em localStorage + header `Authorization` (sem CSRF via cookie —
  o token viaja no header; a ameaça real é XSS, mitigada por CSP).
- Com HTTPS: migrar para cookie HttpOnly + CSRF token em header duplo.

### Monitoramento
- `logs/erros_reporte.jsonl` acumula tickets; revisar semanalmente.
- `GET /api/health` com `degraded` já cobre o básico de disponibilidade.

---

## Ação manual pendente
1. Definir `ENABLE_DOCS=1` no `.env` somente quando quiser usar o Swagger
   local; deixar desligado no dia a dia.
