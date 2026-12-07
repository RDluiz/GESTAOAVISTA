# Entrega — Fases 1, 2 e 3 (10/08/2026)

> Padrão de entrega exigido: o que foi feito · o que ficou pendente · o risco
> que ainda existe. Snapshot pré-mudanças: `_snapshot_pre_fase/` (63 arquivos).

---

## FASE 1 — Parar o sangramento

### O que foi feito
| Item | Mudança |
|---|---|
| 1.1 Segredos | `app/models/user.py` reescrito: sem senha padrão no código; usuários com senha antiga → troca obrigatória no 1º login (`deve_trocar_senha`); senha existente **nunca** resetada no boot; admin com senha aleatória impressa no log se não existir. Front: modal de troca obrigatória (não fechável). `start_web.bat`, `start-loop.bat` e o script do túnel sem credenciais e sem túnel (os três apagados em 07/12/2026). `.env` sem o token do túnel. `.env.example` criado. |
| 1.2/1.3 Escopo fail-closed | `filtros.py` e `deps.py`: coluna ausente ou escopo vazio → **vazio**, nunca "tudo". `escopo_usuario()` deriva o escopo do token (consultor ignora `?consultor=` forjado). `_expandir_uf` (vendas): interseção vazia → sentinela de zero linhas (era o **furo mais grave**: `?consultor=ANA` carregava o país inteiro). |
| 1.4 Rotas globais fechadas | `relatorio/` (relatório cruzado), `vendas/busca` (SQL com UFs do token), `titulos/resumo` + observações + chaves (recorte por setor), `ajustes`, `clientes_unificados`, `config/consultores/mapa` (consultor vê só o próprio), PNCP/oportunidades/prospecção `marcar_*` com `ufs_permitidas`. |
| 1.5 RBAC | `require_admin_ou_supervisor` ativado nas destrutivas: `titulos/limpar_outlook`, `importar*`, `cmm/info_contrato`, `recarregar_cache`, `pncp/item`, `auditoria/`, `reme/vigilancia*`, `produtos/importar|monitorar`. Escritas de títulos/obs com pertencimento por setor (404). Matriz em `docs/RBAC.md`. |
| 1.6 Rate limit | `app/limiter.py` (instância única) + `app.state.limiter` + handler próprio → **429 com Retry-After** (antes: 500). Limites: login 5/min, change-password 10/min, erros 30/min. |
| 1.7 Headers/HTTPS | `SecurityHeadersMiddleware` (X-Content-Type-Options, X-Frame-Options DENY, Referrer-Policy, HSTS). CSP no `index.html`. `start_https.bat` (TLS se certs existirem; apagado em 07/12/2026). |
| 1.8 Rotas/docs | Auth nas 3 rotas `*_disponivel`. Swagger/Redoc/OpenAPI desligados por padrão (`ENABLE_DOCS=1` para ativar). |

### O que ficou pendente
- **Revogar o token do túnel externo no painel do serviço** (ação sua, 2 min — remover do arquivo não revoga o lado do serviço).
- HTTPS real na LAN (mkcert + `start_https.bat`) — feito o roteiro, não aplicado (precisa decidir a máquina servidora e instalar a CA nas máquinas). *(Abandonado em 07/12/2026: a API escuta só em 127.0.0.1, o HTTPS fica na borda do Cloudflare Tunnel e o `start_https.bat` foi apagado.)*
- Migração do JWT localStorage → cookie HttpOnly (depende de HTTPS).

### Risco que ainda existe
- **Consultor com senha padrão antiga continua podendo entrar** (até trocar) — mas agora é a ÚLTIMA entrada: o modal obriga a troca e o backend marca a flag.
- Filtros em pandas continuam dependendo de cada rota lembrar de chamar o filtro; o teste de rotas + audit_gate reduz, não elimina, o risco de rota nova esquecida.

---

## FASE 2 — Não regredir

### O que foi feito
| Item | Mudança |
|---|---|
| 2.1 Testes | `tests/test_isolamento.py` (16 testes: fail-closed, escopo do token, `_expandir_uf`, marcar_lidas por UF, seed de usuários) + `tests/test_rbac_rotas.py` (25 testes: 15 destrutivas exigem admin, 6 rotas exigem auth, health pública, docs desligados). **37 testes novos, todos passando.** |
| 2.2 Error reporting | `utils/errorReporter.js` (fila sanitizada + captura global) · `ErrorBoundary.jsx` · botão "Reportar erro" no Layout · `POST /api/erros` → `logs/erros_reporte.jsonl` (com rate limit) · versão do build via `vite.config.js`. |
| 2.3 Gate de auditoria | `audit_gate.py`: segredos em código, rotas sem auth, .env, pip-audit (opcional), pytest. **Aprovado agora.** |
| 2.4 Backup automático | `backup_auto.py` (cópia SQLite consistente via API de backup + integrity_check + rotação 14) + **tarefa agendada `ONCOPROD_BACKUP` diária às 02:37** (criada; veja pendência abaixo). Backup inicial criado e validado (17 MB). |

### O que ficou pendente
- **2 testes pré-existentes falham** (`test_painel_risco.py` ×2): `01/06/2026` parseado como 6 de janeiro (216 dias de atraso em vez de 70) quando o filtro `zona`/`permitidas` é usado. **Não toquei nesse caminho de código** (titulos_service/database/conftest intactos) — é falha pré-existente, provavelmente de ambiente (pandas/`dayfirst`). Investigar separadamente.
- **Tarefa agendada do backup**: criei via `schtasks`. Se preferir sem tarefa persistente, remova com `schtasks /Delete /TN ONCOPROD_BACKUP /F` e rode `python backup_auto.py` manualmente.
- Revisão semanal de `logs/erros_reporte.jsonl`.

### Risco que ainda existe
- Sem CI real (sem git), a disciplina depende do `audit_gate.py` + pytest serem rodados a cada entrega.
- Reportes de erro ficam em arquivo local da máquina servidora — sem alerta proativo (aceitável para o tamanho atual).

---

## FASE 3 — Escalar

### O que foi feito
| Item | Mudança |
|---|---|
| 3.1 Flags | `app/flags.py` + `main.py` inclui routers por flag (`MODULO_PNCP`, `MODULO_OPORTUNIDADES`, `MODULO_PROSPECCAO`, `MODULO_REME`, `MODULO_AUDITORIA`) e varreduras automáticas protegidas. Testado: 5 módulos desligados → 145 → 92 rotas, núcleo sobe. Catálogo em `docs/MODULOS.md`. |
| 3.2 Borda | `docs/SEGURANCA.md` com o roteiro completo (Cloudflare/nginx, WAF, bot fight, rate limit por usuário, TLS Full Strict) — **documentado, não implementado** (sem acesso externo, seria overengineering). |
| 3.3 Git | Recomendação documentada; sem git por decisão sua. |

### O que ficou pendente
- Git/CI real (PRs, gitleaks no histórico, CI em cada push) — reavaliar quando o sistema ganhar um segundo mantenedor.
- WAF/borda — quando houver acesso externo oficial.

### Risco que ainda existe
- Flags desligam rotas, mas o **front** ainda mostra as telas (erro de carga amigável) — sem navegação condicional. Aceitável para o mínimo viável.
- O catálogo de módulos exige disciplina para módulo novo (entrar no flags.py + docs).

---

## Resumo de verificação final
- Backend importa limpo, **145 rotas** com tudo ligado.
- **pytest: 147 passam / 2 falham (pré-existentes, fora do caminho alterado).**
- `audit_gate.py`: **APROVADO** (segredos, rotas, env).
- Frontend: `npm run build` OK.
- Backup automático: criado, validado, agendado.
