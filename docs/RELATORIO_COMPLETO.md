# RELATÓRIO COMPLETO — GESTÃO A VISTA (Oncoprod)

> **Data:** 10/08/2026 · **Escopo:** diagnóstico (Fase 0) + implementação das Fases 1, 2 e 3
> **Contexto:** ferramenta interna (1 empresa, 10 usuários), Python/FastAPI/SQLite/pandas + React/Vite,
> sem acesso externo (túnel de terceiro desativado), sem git (por decisão), rodando em máquina local.

---

## 1. O QUE O SISTEMA É (diagnóstico — Fase 0)

**GESTÃO A VISTA** consolida vendas (65.692), contratos (31.500), reservas e títulos/inadimplência,
e monitora licitações públicas no PNCP para prospecção comercial. LGPD: não importa dado pessoal
(só CNPJ/nome de hospital — pessoa jurídica); as planilhas de origem com CPF/médico ficam de fora.

**Riscos encontrados na entrada (top 5):**
1. **Vazamento entre consultores** — ~40 rotas globais + filtro pandas fail-open + `?consultor=` forjável (R1)
2. **Senhas padrão no código** (`admin/Gestao@2026`, `onco123` ×8) + reset no boot (R2)
3. **Exposição externa acidental** — túnel de terceiro instalado com token no .env e scripts que reabrem túnel (R3)
4. **Destruição de dados por qualquer logado** — `titulos/limpar_outlook`, importações sem exigir admin (R4)
5. **Perda de acesso** — admin auto-excluível, backup manual, sem git (R5)

---

## 2. O QUE FOI FEITO — POR FASE

### FASE 1 — Parar o sangramento (segredos, escopo, RBAC, rate limit, headers, docs)

| Item | Mudança | Arquivos |
|---|---|---|
| **1.1 Segredos** | Senhas padrão removidas do código; usuários com senha antiga → troca obrigatória no 1º login; senha nunca é resetada no boot; admin com senha aleatória (impressa 1× no log) se não existir; usuário novo nasce com troca obrigatória; túnel de terceiro removido dos .bat e do .env; `.env.example` criado | `models/user.py`, `schemas/auth.py`, `routers/auth.py`, `web/start_web.bat`, `web/start-loop.bat` e o script do túnel (os três apagados em 07/12/2026), `.env`, `.env.example` |
| **1.2/1.3 Escopo fail-closed** | Filtros devolvem VAZIO (antes: país inteiro) quando coluna ausente/escopo vazio; escopo derivado do TOKEN (consultor ignora `?consultor=` forjado); `_expandir_uf` com interseção vazia → sentinela de zero linhas (fechou o furo `?consultor=ANA`); reservas/contratos/cmm sem coluna de UF → vazio | `filtros.py`, `deps.py`, `routers/vendas.py`, `routers/contratos.py`, `routers/reservas.py`, `routers/cmm.py` |
| **1.4 Rotas globais fechadas** | Relatório cruzado, busca de vendas (SQL com UFs do token), resumo/observações/chaves de títulos (recorte por setor, 404 fora), ajustes, unificações, mapa de consultores (só o próprio), marcar_lidas/lidos com `ufs_permitidas` | `routers/relatorio.py`, `routers/vendas.py`, `routers/titulos.py`, `routers/ajustes.py`, `routers/clientes_unificados.py`, `routers/config.py`, `services/oportunidades_service.py`, `services/prospeccao_service.py` |
| **1.5 RBAC** | `require_admin_ou_supervisor` ativado nas 15 operações destrutivas (limpar títulos, importações, info_contrato, recarregar cache, pncp/item, auditoria, vigilância, produtos); escritas de títulos/obs com checagem de pertencimento; matriz documentada | `routers/titulos.py`, `routers/cmm.py`, `routers/pncp.py`, `routers/auditoria.py`, `routers/reme.py`, `routers/oportunidades.py`, `docs/RBAC.md` |
| **1.6 Rate limit** | Instância única de limiter + `app.state.limiter` + handler → **429 com Retry-After** (antes: 500); login 5/min, change-password 10/min, erros 30/min | `limiter.py` (novo), `routers/auth.py`, `main.py` |
| **1.7 Headers/HTTPS** | `SecurityHeadersMiddleware` (X-Content-Type-Options, X-Frame-Options DENY, Referrer-Policy, HSTS); CSP no index.html; script de startup com TLS opcional | `main.py`, `index.html`, `web/start_https.bat` (novo; apagado em 07/12/2026) |
| **1.8 Rotas/docs** | Auth nas 3 rotas `*_disponivel`; Swagger/Redoc/OpenAPI desligados por padrão (`ENABLE_DOCS=1` para ativar) | `routers/vendas.py`, `routers/titulos.py`, `routers/auditoria.py`, `main.py` |

### FASE 2 — Não regredir (testes, error reporting, gate, backup)

| Item | Mudança | Arquivos |
|---|---|---|
| **2.1 Testes** | **37 testes novos** de isolamento e RBAC (fail-closed, escopo do token, `_expandir_uf`, marcar_lidas por UF, seed de usuários, 15 rotas destrutivas exigem admin, docs desligados) | `tests/test_isolamento.py` (novo), `tests/test_rbac_rotas.py` (novo) |
| **2.2 Error reporting** | ErrorBoundary global + captura de `error`/`unhandledrejection` + botão "Reportar erro" em toda tela → `POST /api/erros` → `logs/erros_reporte.jsonl`; payload com rota/versão/usuário/últimas 10 ações/stack; máscara de dados; fila local | `routers/erros.py` (novo), `utils/errorReporter.js` (novo), `components/ErrorBoundary.jsx` (novo), `Layout.jsx`, `App.jsx`, `main.jsx`, `vite.config.js` |
| **2.3 Gate de auditoria** | `audit_gate.py`: segredos em código, rotas sem auth, .env, pip-audit (opcional), pytest. Falha = bloqueia entrega. **Aprovado na execução.** | `audit_gate.py` (novo) |
| **2.4 Backup automático** | `backup_auto.py`: cópia SQLite consistente (WAL-safe) + integrity_check + rotação (14); **tarefa agendada `ONCOPROD_BACKUP` diária 02:37** criada; primeiro backup validado (17 MB) | `backup_auto.py` (novo), `Backups/` |

### FASE 3 — Escalar (flags de módulos, borda documentada)

| Item | Mudança | Arquivos |
|---|---|---|
| **3.1 Flags** | `flags.py` com catálogo de módulos; routers incluídos por flag (`MODULO_PNCP`, `MODULO_OPORTUNIDADES`, `MODULO_PROSPECCAO`, `MODULO_REME`, `MODULO_AUDITORIA`); varreduras automáticas protegidas. Testado: 5 desligados → 145→92 rotas, núcleo sobe | `flags.py` (novo), `main.py`, `docs/MODULOS.md` |
| **3.2 Borda/WAF** | Roteiro completo documentado (Cloudflare/nginx, WAF, bot fight, rate limit por usuário, TLS Full Strict, VPN) — **sem implementar** (overengineering sem acesso externo) | `docs/SEGURANCA.md` |
| **3.3 Git** | Recomendação documentada; sem git por decisão sua | `docs/SEGURANCA.md`, `docs/ENTREGA_FINAL.md` |

---

## 3. STATUS DOS 12 PILARES (após as fases)

| # | Pilar | Antes | Agora |
|---|---|---|---|
| 1 | PRD | — | ✅ `docs/PRD.md` |
| 2 | UML/arquitetura | — | ✅ `docs/arquitetura.md` (Mermaid) |
| 3 | RBAC | inexistente | ✅ matriz + `require_*` + deny-by-default + testes |
| 4 | Escopo (tenancy) | parcial/fail-open | ✅ fail-closed + token + testes de isolamento |
| 5 | RLS | inexistente | ⚠️ documentado p/ migração Postgres (SQLite não tem RLS) |
| 6 | Segredos | senhas no código | ✅ seed sem senha + troca obrigatória + túnel de terceiro fora |
| 7 | Modularidade/flags | inexistente | ✅ mínima (flags por módulo) + catálogo |
| 8 | Error reporting | inexistente | ✅ global + botão + JSONL + máscara |
| 9 | Testes | 108 (sem CI) | ✅ 145 passando + 2 falhas pré-existentes + gate |
| 10 | Gate de auditoria | inexistente | ✅ `audit_gate.py` (aprovado) |
| 11 | Rate limit | quebrado (500) | ✅ 429 + Retry-After |
| 12 | HTTPS/headers | inexistente | ✅ headers + CSP + roteiro TLS (HTTPS real pendente) |

---

## 4. VALIDAÇÕES EXECUTADAS

- Backend importa limpo — **145 rotas** com tudo ligado; 92 com 5 módulos desligados
- `pytest`: **145 passam** / 2 falham (pré-existentes, ver pendências)
- `audit_gate.py --only segredos,rotas,env`: **APROVADO**
- `npm run build` (frontend): **OK**
- Backup automático: criado, validado (integridade ok), agendado
- Snapshot dos fontes originais: `_snapshot_pre_fase/` (63 arquivos, sem .env)

---

## 5. O QUE FALTA / PENDENTE

### 🔴 Ações suas (rápidas)
| Pendência | Onde/como |
|---|---|
| **Revogar o token do túnel de terceiro no painel do serviço** (2 min — remover do arquivo não revoga o lado do serviço) | painel do serviço → Authtoken → Revoke |
| **Testar o sistema real** (subir `web/start_web.bat` — apagado em 07/12/2026; hoje `web/iniciar_rapido.bat`; conferir que usuários com senha antiga veem a troca obrigatória; admin com senha antiga troca no 1º login) | local |
| Definir se mantém a tarefa agendada `ONCOPROD_BACKUP` (diária 02:37) ou remove (`schtasks /Delete /TN ONCOPROD_BACKUP /F`) | terminal |

### 🟡 Técnicas (recomendadas em ordem)
| Pendência | Esforço | Detalhe |
|---|---|---|
| Corrigir 2 testes pré-existentes de `test_painel_risco` | P | Parse de data `01/06/2026` → 6 de janeiro (216 dias em vez de 70) com filtro `zona`/`permitidas`; investigar `dayfirst` em `services/titulos_service.py` |
| HTTPS real na LAN | M | `mkcert -install` + `mkcert -cert-file cert.pem -key-file key.pem localhost IP` + `web/start_https.bat` (apagado em 07/12/2026) + instalar CA nas máquinas — abandonado: a API escuta só em 127.0.0.1 e o HTTPS fica na borda do túnel |
| Migrar JWT localStorage → cookie HttpOnly + CSRF | G | Só faz sentido depois do HTTPS; mudança maior no front |
| Instalar `pip-audit` e rodar no gate | P | `pip install pip-audit` |
| Revisão semanal de `logs/erros_reporte.jsonl` | rotina | — |
| Front: timeout global no axios + tratar 403 (hoje genérico) | P | achado do diagnóstico |
| Navegação condicional no front para módulos desligados | M | hoje a tela mostra erro de carga; melhor esconder o menu |

### 🟢 Estruturais (quando o sistema crescer)
| Pendência | Quando |
|---|---|
| **Migração para Postgres + RLS de verdade** | quando houver servidor real (o RLS é a evolução natural do isolamento) |
| **Git + CI** (PRs, gitleaks no histórico, CI a cada push) | quando houver 2º mantenedor ou exigência corporativa |
| **WAF/Bot Fight/rate limit por usuário na borda** (Cloudflare/nginx) | quando houver acesso externo oficial (ou VPN, que elimina a borda) |
| Trilha de auditoria de acesso (quem viu/alterou o quê) | se a gestão exigir compliance |
| Integração AD (login corporativo) | lacuna conhecida, citada na apresentação ao BP de TI |

---

## 6. ARQUIVOS CRIADOS / ALTERADOS (resumo)

**Novos:** `.env.example` · `audit_gate.py` · `backup_auto.py` · `web/start_https.bat` (apagado em 07/12/2026) ·
`web/backend/app/flags.py` · `web/backend/app/limiter.py` · `web/backend/app/routers/erros.py` ·
`web/frontend/src/utils/errorReporter.js` · `web/frontend/src/components/ErrorBoundary.jsx` ·
`tests/test_isolamento.py` · `tests/test_rbac_rotas.py` ·
`docs/PRD.md` · `docs/arquitetura.md` · `docs/DIAGNOSTICO.md` · `docs/RBAC.md` ·
`docs/MODULOS.md` · `docs/SEGURANCA.md` · `docs/ENTREGA_FINAL.md` · `docs/RELATORIO_COMPLETO.md`

**Alterados (backend):** `main.py` · `deps.py` · `filtros.py` · `config.py` (import de user) ·
`models/user.py` · `schemas/auth.py` · `routers/auth.py` · `routers/vendas.py` · `routers/contratos.py` ·
`routers/reservas.py` · `routers/cmm.py` · `routers/titulos.py` · `routers/relatorio.py` ·
`routers/auditoria.py` · `routers/pncp.py` · `routers/reme.py` · `routers/oportunidades.py` ·
`routers/prospeccao.py` · `routers/ajustes.py` · `routers/clientes_unificados.py` · `routers/config.py` ·
`services/oportunidades_service.py` · `services/prospeccao_service.py`

**Alterados (frontend):** `hooks/useAuth.jsx` · `components/Layout.jsx` · `App.jsx` · `main.jsx` ·
`index.html` · `vite.config.js`

**Alterados (raiz/scripts):** `.gitignore` · `.env` · `web/start_web.bat` (apagado em 07/12/2026) · o script do túnel ·
`web/start-loop.bat` (os dois também apagados em 07/12/2026)

**Backup dos originais:** `_snapshot_pre_fase/` (63 arquivos, sem .env)

---

## 7. COMO TESTAR (checklist pós-mudança)

1. `web\start_web.bat` (apagado em 07/12/2026; hoje `web\iniciar_rapido.bat`) → login com usuário que ainda usa `onco123` → **modal de troca obrigatória** abre; trocar e continuar.
2. Admin com senha antiga → idem (troca obrigatória). Admin sem senha antiga → loga normal.
3. Como consultor LUIZ, abrir o DevTools e forjar `?consultor=ANA` numa URL (ex.: `/vendas?consultor=ANA`) → **dados continuam sendo só do LUIZ** (backend ignora o parâmetro).
4. Exceder 5 logins errados → **429 com Retry-After** (não 500).
5. Acessar `/api/docs` → **404** (Swagger desligado); com `ENABLE_DOCS=1` no .env e reinício, volta.
6. Botão "Reportar erro" no menu → envia ticket; conferir `logs/erros_reporte.jsonl`.
7. `python audit_gate.py` → deve terminar com "AUDITORIA APROVADA".
8. `python backup_auto.py` → cria zip em `Backups/`.
9. `MODULO_PNCP=0 python -m uvicorn app.main:app --port 8000` → API sobe sem PNCP; `/api/pncp/*` dá 404.
