# Diagnóstico — Fase 0 (estado atual) + resultado das fases 1–3

> Sistema: **GESTÃO A VISTA** (Oncoprod) — ferramenta interna de gestão de vendas, contratos, reservas, títulos e monitoramento de licitações públicas (PNCP).
> Data: 10/08/2026. Método: leitura de código + agentes de mapeamento (backend, frontend, raiz) + verificação pontual (slowapi, CORS, túnel externo de terceiro).
>
> **ATUALIZAÇÃO (10/08/2026, pós-implementação):** as Fases 1–3 foram executadas
> no mesmo dia — ver `docs/ENTREGA_FINAL.md`. Status dos pilares mudou:
> 3 (RBAC), 4 (escopo), 6 (segredos), 8 (error reporting), 9 (testes de
> isolamento), 10 (gate local), 11 (rate limit) e 12 (headers) agora estão
> **implementados na versão mínima viável**; 5 (RLS) segue documentado como
> pré-requisito de migração Postgres; 7 (flags) implementado no mínimo.
> As tabelas e o top-5 de riscos abaixo descrevem o ESTADO DE ENTRADA (pré-fase 1).

---

## 1. Mapa das pastas e responsabilidades

| Caminho | Responsabilidade | ~Linhas |
|---|---|---|
| `database.py` (raiz) | Classe `DatabaseManager`: schema, migrações, WAL, 25 tabelas, materialized views (`agg_*`), dedup por hash, cache de DataFrames | 2.856 |
| `services/` (raiz) | Lógica de negócio: `vendas_service` (2.036), `titulos_service` (2.495), `outlook_service` (1.322, win32com), `pncp_service` (1.987), `contratos_service`, `relatorio_service`, `reme`, `prospeccao`, `oportunidades`, `pca`, `produtos_serv`, `email_adapter` (Graph stub), `utils` (1.484) | ~14.700 |
| `web/backend/app/` | API FastAPI: 18 routers (144 endpoints), auth (JWT+bcrypt), deps, filtros pandas, mapa consultores, ETag, cache TTL, schemas | ~8.000 |
| `web/frontend/src/` | React 18 + Vite + React Router + React Query + Axios: 15 páginas, `api/client.js`, `useAuth`, `useConsultor` | ~13.700 |
| `config/` | `settings.py`: `.env` loader manual + config.json + constantes | 207 |
| `tests/` | 108 testes (pytest) de caracterização — sem CI | 12 arquivos |
| `COMPRAS/monitor_pncp/` | Cliente HTTP do PNCP (requests + retry) | — |
| `web_users.db` | Banco de usuários (SQLite separado) | — |
| `docs/` | Este diagnóstico + PRD + arquitetura (novos) | — |

**Integrações externas:** Outlook via win32com COM (auditoria, importação de reservas/títulos, rascunho de cobrança); PNCP via HTTP (varredura diária + sob demanda); MobileLink/Onco+ via Playwright (credenciais em Windows Credential Manager ou env).

---

## 2. Status dos 12 pilares (na realidade deste sistema)

| # | Pilar | Status | Evidência |
|---|---|---|---|
| 1 | PRD | **Parcial → criado** | `docs/PRD.md` (este trabalho) |
| 2 | UML/arquitetura | **Parcial → criado** | `docs/arquitetura.md` em Mermaid (este trabalho) |
| 3 | RBAC | **Inexistente** | Sem matriz; `require_admin`/`require_admin_ou_supervisor` (esta nunca usada); ~metade das rotas é global; escopo derivado do front (`?consultor=`) |
| 4 | Multi-tenancy | **N/A** (1 empresa) → **análogo: escopo por consultor** | Existe parcial (filtros pandas), mas fail-open e inconsistente (~40 rotas globais) |
| 5 | RLS | **Inexistente** | SQLite não tem RLS; isolamento só em memória (pandas) |
| 6 | Segredos | **Parcial** | `.env` no .gitignore (bom) · SECRET_KEY rotacionada (bom) · **senhas seed hardcoded em `user.py:61-71` + ressete no boot** · token do túnel externo no `.env` |
| 7 | Modularidade/flags | **Inexistente** | Módulos são arquivos grandes; sem catálogo de módulos nem feature flags |
| 8 | Error reporting | **Inexistente** | Zero ErrorBoundary; ~15 `.catch(()=>{})` silenciosos; 3+ unhandled rejections; 401 → hard redirect |
| 9 | Testes | **Parcial** | 108 testes de caracterização (backend puro) — sem CI, sem testes de auth/escopo/rotas, sem E2E |
| 10 | Auditoria de segurança | **Inexistente** | Sem gate de deploy; dependências fixadas sem scanner de CVE |
| 11 | WAF/Bot/Rate limiting | **Parcial** | Rate limit só no login (5/min/IP) — **quebrado**: `app.state.limiter=None` → excesso devolve 500 em vez de 429; sem bot/waf |
| 12 | HTTPS/HSTS | **Inexistente** | Tudo em HTTP local; o túnel externo usava HTTPS mas expunha a app; cookies sem Secure/HttpOnly (token em localStorage) |

---

## 3. Top 5 riscos críticos (probabilidade × impacto)

### R1 — Vazamento de dados entre consultores (ALTA × ALTO)
**O que:** ~40 rotas sem filtro de escopo (global) + filtro em pandas fail-open (se `consultor` for None ou coluna ausente, retorna tudo) + escopo derivado de `?consultor=` forjável via DevTools.
**Exemplos concretos:** `GET /api/relatorio/` (relatório cruzado global); `GET /api/vendas/busca` (busca FTS sem UF); `POST /api/titulos/pago` (marcar pago qualquer título); `GET /api/titulos/inadimplencia/observacoes-relatorio` (global); `GET /api/config/consultores/mapa` (UFs de todos).
**Impacto:** consultor vê faturamento, inadimplência e clientes de outro setor — dado comercial estratégico.

### R2 — Credenciais padrão no código + ressete no boot (ALTA × ALTO)
**O que:** `app/models/user.py:61-71` — admin `Gestao@2026` e 8 usuários com `onco123`; `_criar_se_nao_existir` redefine a senha no boot se role/setor/email divergirem.
**Impacto:** senhas alteradas por usuários são revertidas na reinicialização; qualquer pessoa que leia o código (ou os `.bat`, que estampam `Login: admin / Gestao@2026`) entra com a senha padrão.

### R3 — Exposição externa não intencional (MÉDIA × MUITO ALTO)
**O que:** túnel externo de terceiro instalado; token no `.env`; o script do túnel e o `start-loop.bat` (ambos apagados em 07/12/2026) reabrem túnel (UI + API, `allowedHosts: all`) a cada inicialização; Swagger público em `/api/docs` (especificação completa da API).
**Impacto:** sistema interno com dados comerciais visível na internet — shadow IT, risco para a reunião com o BP de TI.

### R4 — Destruição de dados por qualquer usuário logado (MÉDIA × MUITO ALTO)
**O que:** `POST /api/titulos/limpar_outlook` (apaga TODOS os títulos), `POST /api/titulos/importar`, `importar_inadimplencia`, `marcar_pago*` aceitam **qualquer usuário logado** (não exigem admin). `POST /api/cmm/info_contrato` edita campos gerenciais de qualquer contrato. Não há trilha de auditoria de quem fez o quê.
**Impacto:** perda de dados operacionais ou adulteração silenciosa da base.

### R5 — Perda de acesso ao sistema (MÉDIA × ALTO)
**O que:** admin pode se auto-excluir (`DELETE /api/auth/users/{id}` sem checagem de self-delete); banco em arquivo local único (`dados.db`) com backup manual; código em pasta sem git; dependência de uma pessoa (Luiz).
**Impacto:** sem admin → ninguém gerencia usuários; banco corrompido → sem histórico de restauração garantido.

---

## 4. Estimativa de esforço por pilar

| # | Pilar | Esforço | Justificativa |
|---|---|---|---|
| 1 | PRD | **P** | Feito (este trabalho) |
| 2 | UML | **P** | Feito (este trabalho) |
| 3 | RBAC | **G** | Matriz + guard central + revisar 144 rotas (aplicar deny-by-default) |
| 4 | Escopo consultor (tenancy) | **G** | Fechar ~40 rotas globais + derivar escopo do token + testes de isolamento |
| 5 | RLS (SQLite) | **P** (adaptado) | SQLite não tem RLS; documentar como pré-requisito p/ Postgres + endurecer filtro (fail-closed) |
| 6 | Segredos | **M** | Arrancar senhas do seed (gerar aleatórias + forçar troca), validar ressete, varredura gitleaks futura |
| 7 | Modularidade/flags | **P** (mínimo) | **Overengineering hoje** — só catálogo de módulos + flags simples por cliente/consultor |
| 8 | Error reporting | **M** | ErrorBoundary + botão + captura (print, stack, rota, build, ações) + máscara de dados + fila local |
| 9 | Testes | **G** | Unidade (regras) + integração (rotas, auth, isolamento) + E2E dos 3 fluxos; CI local |
| 10 | Gate de auditoria | **M** | Script de varredura (dependências, segredos, rotas expostas) + checklist manual |
| 11 | WAF/Bot/Rate limit | **M** | Corrigir slowapi (429 + `Retry-After`) + limites por usuário + nota de borda (sem nuvem) |
| 12 | HTTPS/HSTS | **M** | HTTPS na LAN (certificado local + `Secure` cookies) + HSTS + nota de borda |

---

## 5. Plano proposto (adaptado à decisão: local, sem git)

> **Decisão do usuário:** sem git por ora (respeitada — mas **PRs/CI e varredura de segredos no histórico ficam inviáveis**; substituídos por pacotes de mudança com backup da pasta + gate de auditoria manual).
> **Escopo adaptado:** tenancy = escopo por consultor; RLS documentado para futura migração Postgres; WAF = borda documentada, sem implementar nuvem.

### Fase 1 — Parar o sangramento (crítico)
| Item | O que |
|---|---|
| 1.1 | **Segredos**: remover senhas do seed (`user.py`); gerar aleatórias no boot e forçar troca no 1º login; remover senha dos `.bat`; revogar o token do túnel externo e remover script de autostart |
| 1.2 | **Escopo fail-closed**: `filtros.py` — se consultor setado mas sem UFs/clientes → retorna **vazio** (hoje retorna tudo); logar quando coluna ausente |
| 1.3 | **Escopo derivado do token**: `get_user_ufs`/`get_user_setor` no backend aplicam o escopo do usuário, ignorando `?consultor=` quando o usuário tem setor fixo |
| 1.4 | **Fechar rotas globais**: `relatorio/`, `vendas/busca`, resumo/obs de títulos, ajustes, clientes_unificados — aplicar escopo por UF/consultor |
| 1.5 | **RBAC mínimo**: `require_admin_ou_supervisor` nas operações destrutivas (títulos: limpar/importar/marcar_pago; cmm/info_contrato) |
| 1.6 | **Rate limit**: consertar slowapi (`app.state.limiter`), 429 + `Retry-After`, limite por usuário |
| 1.7 | **HTTPS local + cookies**: certificado local (mkcert ou self-signed) para a LAN + `Secure`/`HttpOnly`/`SameSite` nos cookies (troca de localStorage → cookie; ajuste no login) |
| 1.8 | **Rotas sem auth**: exigir auth (ou remover) em `/auditoria/outlook_disponivel`, `/titulos/outlook_disponivel`, `/vendas/mobilelink_disponivel`; proteger `/api/docs` |

### Fase 2 — Não regredir
| Item | O que |
|---|---|
| 2.1 | **Testes de isolamento**: Cliente A tenta ler dado do Cliente B → 403/404 (testes de integração nas rotas críticas) |
| 2.2 | **Error reporting**: ErrorBoundary + botão em todo layout + captura (print/stack/rota/build/ações) + máscara de dados sensíveis + fila local |
| 2.3 | **Gate de auditoria local**: `audit_gate.py` (CVE de deps, segredos em arquivos, rotas sem auth, checklist) — bloqueia "deploy" manual |
| 2.4 | **Backup automático**: cópia agendada do `dados.db` + `web_users.db` (rotação) |

### Fase 3 — Escalar
| Item | O que |
|---|---|
| 3.1 | **Modularidade**: catálogo de módulos + flags por consultor (mínimo, sem plataforma de plugin) |
| 3.2 | **Borda**: documentar WAF/bot/rate-limit em borda real (Cloudflare/nginx) quando houver acesso externo oficial |
| 3.3 | **Git**: reavaliar no futuro (para PRs/CI reais) |

---

## 6. O que cada entrega termina com (padrão de trabalho)

- O que foi feito (com arquivos/rotas alterados)
- O que ficou pendente
- O risco que ainda existe

---

## 7. Aviso de overengineering

- **Pilares 7 (modularidade/flags) e 11 (WAF)** foram marcados como P/M **porque o projeto é pequeno e sem acesso externo**: construir plataforma de plugin ou contratar nuvem seria overengineering. O mínimo viável (fronteira de módulos + flags simples; borda documentada) é o recomendado, e isso está explicitado.
- **Pilar 5 (RLS)**: SQLite não suporta RLS. A "trava no banco" só existe ao migrar para Postgres. O plano registra isso como pré-requisito de migração, e a defesa em profundidade passa por filtro fail-closed na aplicação + testes.
- **Pilar 4 (multi-tenancy)**: sem multi-cliente, o tenancy real é **escopo por consultor** — já documentado e com testes obrigatórios.
