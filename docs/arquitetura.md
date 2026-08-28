# Arquitetura — GESTÃO A VISTA (Oncoprod)

> Mapa do sistema como ele **é hoje** (10/08/2026), em Mermaid (versionável em texto).
> Traz o caminho do dado da entrada do usuário até o banco e de volta, nos 3 fluxos que dão dinheiro/valor:
> **1) Login/consulta**, **2) Importação de vendas**, **3) Monitoramento PNCP → oportunidade de negócio**.

---

## 1. Diagrama de componentes (visão geral)

```mermaid
flowchart TB
    subgraph Navegador["Navegador (React/Vite)"]
        UI["UI (15 páginas)<br/>React 18 + Tailwind + Recharts"]
        AUTH["useAuth (JWT em localStorage)"]
        AX["api/client.js (axios)<br/>Authorization: Bearer"]
        SSE["fetch cru p/ SSE<br/>(importações, auditoria)"]
    end

    subgraph Servidor["Servidor local (Windows)"]
        subgraph FastAPI["FastAPI (porta 8000)"]
            MID["Middleware<br/>CORS · GZip · ETag<br/>RateLimitExceeded"]
            RTR["18 routers · 144 endpoints<br/>(auth, contratos, vendas, titulos,<br/>reservas, pncp, reme, cmm, ...)"]
            DEP["deps: get_current_user ·<br/>require_admin · get_user_ufs"]
            FLT["filtros.py / mapa.py<br/>filtro pandas por UF/cliente"]
            BKL["BackendLogica (services/backend.py)<br/>singleton"]
        end
        subgraph Servicos["services/ (raiz)"]
            SVC["vendas_service · contratos_service ·<br/>titulos_service · relatorio_service ·<br/>outlook_service · pncp_service ·<br/>prospeccao · oportunidades · pca · reme"]
        end
        subgraph INT["Integrações"]
            PNCP_API["PNCP API (pública)<br/>https://pncp.gov.br/api"]
            OUTLOOK["Outlook (win32com COM)"]
            MOB["MobileLink / Onco+<br/>(Playwright, credenciais<br/>Windows Credential Manager)"]
        end
        DB1[("dados.db (SQLite ~98MB)<br/>25 tabelas + agregações")]
        DB2[("web_users.db (SQLite)<br/>usuários, roles, setores")]
    end

    UI --> AUTH --> AX
    UI --> SSE
    AX --> MID --> RTR --> DEP
    DEP --> FLT
    RTR --> BKL --> SVC
    SVC --> DB1
    DEP --> DB2
    SVC --> PNCP_API
    SVC --> OUTLOOK
    SVC --> MOB
```

---

## 2. Fluxo 1 — Login e consulta de contratos (caminho do dado)

```mermaid
sequenceDiagram
    participant U as Usuário (LUIZ)
    participant F as Front (React)
    participant A as FastAPI /auth
    participant R as FastAPI /contratos
    participant D as deps.py
    participant B as BackendLogica
    participant DB as dados.db

    U->>F: login (usuário/senha)
    F->>A: POST /api/auth/login (form)
    A->>A: bcrypt.verify(senha)
    A->>DB2: SELECT user (web_users.db)
    A-->>F: 200 {access_token, role, setor}
    Note over F: guarda token no localStorage

    U->>F: abre painel de contratos
    F->>R: GET /api/contratos/?consultor=LUIZ&uf=PB;... (Bearer)
    R->>D: get_current_user(token) → user{LUIZ, role=consultor, setor=LUIZ}
    D->>B: get_user_ufs(user) → [PB, RN, CE, PI, MA]
    R->>B: carregar_contratos_gerencial(...)
    B->>DB: SELECT * FROM contratos ...
    DB-->>B: linhas (país inteiro)
    R->>R: aplicar_filtro_consultor(df, "LUIZ") ← pandas em memória
    R-->>F: 200 linhas filtradas (só PB/RN/CE/PI/MA)
    F-->>U: tabela + cards
```

> **Ponto de atenção — `[RESOLVIDO em 10/08/2026, reverificado em 11/08/2026]`:** o filtro por escopo acontece **no final**, em pandas, sobre o resultado completo do banco (isso continua igual — o banco não impõe isolamento algum, SQLite sem RLS). O que mudou: se `consultor` vier None ou a coluna UF/ORGAO não existir no DataFrame, **o df agora retorna VAZIO (fail-closed)** — `app/filtros.py::aplicar_filtro_consultor` e `app/deps.py::aplicar_filtro_setor`/`aplicar_filtro_consultor` devolvem `df.iloc[:0]` com aviso no log, nunca mais o df inteiro. Testado em 11/08/2026 com dado de produção; ver `docs/VERIFICACAO.md` item 1.2.
>
> **Achado novo em 11/08/2026, também corrigido:** o fail-closed acima cobre a função de filtro em si, mas `app/deps.py::get_user_ufs` tinha uma lacuna irmã — um consultor cujo setor não estivesse cadastrado em `config.json` recebia `None` desse helper (= "sem restrição", o mesmo valor que admin/supervisor), não um filtro vazio. Na prática isso dava acesso ao país inteiro para 2 das 8 contas de consultor ativas (DEBORAH, JAMILLE). Corrigido — ver `docs/VERIFICACAO.md`, achado P0-1.

---

## 3. Fluxo 2 — Importação de vendas (Onco+ / MobileLink)

```mermaid
sequenceDiagram
    participant U as Admin
    participant F as Front
    participant A as FastAPI /vendas
    participant B as VendasService
    participant H as hash_venda (utils)
    participant DB as dados.db

    U->>F: escolhe arquivo (xlsx/csv) ou credenciais MobileLink
    F->>A: POST /api/vendas/importar_onco (SSE) ou importar_mobilelink
    A->>A: require_admin (usuário tem role=admin?)
    A-->>F: SSE progresso (eventos linha a linha)
    A->>B: processa arquivo
    B->>B: detecta layout (ADM/MobileLink), normaliza colunas
    B->>H: calcula hash_registro (fórmula canônica)
    B->>DB: INSERT OR IGNORE INTO vendas (dedup por hash)
    DB-->>B: ok / ignorado (duplicado)
    B-->>A: resumo (inseridos/ignorados)
    A-->>F: SSE final {ok, total, duplicados}
    F-->>U: toast de sucesso + invalida cache React Query
```

---

## 4. Fluxo 3 — Monitoramento PNCP → oportunidade de negócio

```mermaid
sequenceDiagram
    participant S as Scheduler (boot do servidor)
    participant V as PncpService (varredura)
    participant P as PNCP API (pública)
    participant C as Contratos (dados.db)
    participant N as Tabelas PNCP (dados.db)
    participant U as Usuário consultor
    participant F as Front

    S->>V: thread diária (varredura automática)
    V->>P: busca editais por princípio ativo × CNPJ
    P-->>V: editais + órgãos
    V->>C: lê contratos nossos (CNPJ, UF, PA)
    V->>V: cruza: concorrente nos sucedeu? / órgão comprando?
    V->>N: INSERT/UPDATE pncp_cruzamentos, oportunidades, prospeccao
    Note over V: grava com ON CONFLICT DO UPDATE
    U->>F: abre painel PNCP
    F->>N: GET /api/pncp/... (filtro por UFs do usuário)
    N-->>F: achados, novidades (sino), selos
    F-->>U: oportunidade visível (pode virar proposta comercial)
```

---

## 5. Rastreio do dado (entrada → banco → volta)

| Etapa | Onde | Observação |
|---|---|---|
| Entrada do usuário | Front (React) | token no localStorage, header `Authorization: Bearer` |
| Autenticação | `app/deps.get_current_user` | decodifica JWT, busca usuário em `web_users.db` |
| Autorização | `require_admin`/`require_admin_ou_supervisor` (15 rotas destrutivas) / escopo via filtro pandas | `[RESOLVIDO 10/08]` todas as 145 rotas exigem autenticação e aplicam escopo — reverificado por introspecção real em 11/08 (ver `docs/VERIFICACAO.md` item 1.4) |
| Acesso a dados | `BackendLogica` → services | SQL puro via `sqlite3` (sem ORM) |
| Banco | `dados.db` (SQLite, WAL) | conexões por chamada; leituras cacheadas por thread; `web_users.db` separado |
| Volta | FastAPI → JSON → React Query | ETag/304, GZip, cache TTL em memória |

---

## 6. Dívidas de arquitetura (para o plano de 12 pilares)

> **Atualizado em 11/08/2026** — cada item reverificado de forma
> independente, não só relido na documentação da entrega.

1. **Filtro de escopo em memória (pandas) e não no banco** — sem RLS (SQLite), o isolamento depende de cada rota lembrar de filtrar. Qualquer rota nova esquecida vaza dados. **Ainda em aberto** (é uma limitação estrutural do SQLite, não algo que as fases 1-3 pretendiam resolver — o fail-closed reduz o dano de esquecer, mas não impede o esquecimento).
2. `[RESOLVIDO em 10/08/2026]` ~~Escopo derivado de parâmetro do front (`?consultor=`), não do token — forjável.~~ `app/deps.py::escopo_usuario` deriva do token para role=consultor; testado ao vivo.
3. `[RESOLVIDO — hoje é usado]` ~~`require_admin_ou_supervisor` existe e não é usada.~~ 18 ocorrências em 6 routers (`cmm.py`, `auditoria.py`, `pncp.py`, `oportunidades.py`, `titulos.py`, `reme.py`) nesta revisão.
4. **Sem camada de autorização central** (matriz RBAC inexistente): permissões espalhadas em `if role == ...` e `Depends`. **Ainda em aberto** — `require_admin`/`require_admin_ou_supervisor`/`escopo_usuario` são um mínimo funcional, não uma matriz central.
5. **Código duplicado entre `RESERVA` e `RESERVA_WEB`** (config.json e dados.db em duas pastas) — já mitigado por `ONCOPROD_DB`/`ONCOPROD_BASE`, mas o risco de divergência permanece. **Ainda em aberto.**
6. **Dois carregadores de `.env`** (`app/config.py` e `config/settings.py`) com prioridades distintas — mudanças precisam respeitar os dois. **Ainda em aberto.**
7. **Sem git / sem CI** — sem histórico, sem gate de segurança automático no push (não existe push). `audit_gate.py` existe como gate LOCAL manual desde 10/08 e, desde 11/08, reprova de verdade quando algo está errado (antes tinha um ponto cego que fazia o check de rotas aprovar sempre — ver achado A2.3 em `docs/VERIFICACAO.md`). Ainda depende de alguém lembrar de rodar `python audit_gate.py` antes de entregar; não é automático.
8. `[RESOLVIDO em 11/08/2026]` ~~SSE via `fetch` cru no front — não passa pelo interceptor do axios (token lido direto do localStorage, 401 não tratado).~~ `VendasPage.jsx` (`importarOncoPlus`/`importarMobileLink`) agora checa `res.ok` antes de ler o stream: 401 mostra "Sessão expirada — faça login novamente", outro erro tenta ler `detail` do corpo. Verificado com `npx vite build` (não houve teste manual de navegador com token expirado real).
9. **Sem pin de versão nas dependências Python** (`requirements.txt` só com piso, sem teto, sem lockfile) — `[ENCONTRADO E RESOLVIDO em 11/08/2026]`: uma reinstalação limpa puxou fastapi/starlette bem mais novos e quebrou silenciosamente a introspecção de rotas usada por `audit_gate.py`/`test_rbac_rotas.py`, fazendo o gate aprovar mesmo com rota sem autenticação plantada de propósito. `web/backend/requirements.txt` agora tem teto de versão e existe `requirements-lock.txt` com as versões testadas.
10. **Fail-closed vazio indistinguível de "sem dado mesmo"** — `[ENCONTRADO E RESOLVIDO em 11/08/2026]`: a inversão fail-open→fail-closed (10/08) tem um efeito colateral: quando o filtro trava por segurança (coluna ausente, setor não mapeado), o consultor via uma tela vazia igual a "não tem título/venda", sem saber que era bloqueio, não ausência real de dado. Criado `app/escopo_aviso.py` (ContextVar por requisição) + `app/middleware_aviso_escopo.py`, que injeta `"aviso_escopo"` no JSON quando algum filtro (`aplicar_filtro_consultor`, `aplicar_filtro_setor`, `get_user_ufs`) dispara fail-closed; o front (`client.js` + banner em `Layout.jsx`) mostra isso como aviso. **Achado de bug no próprio teste de ponta a ponta desta correção:** a primeira versão do middleware usava `response.body`, que não existe no `_StreamingResponse` interno do `BaseHTTPMiddleware` do Starlette (só testes unitários não pegariam isso — precisou de uma chamada HTTP real). Corrigido para consumir `response.body_iterator`. Verificado ao vivo: usuário com setor não mapeado recebe o aviso; admin e requisições normais não recebem.

*(Mermaid renderiza em qualquer editor que suporte o formato — GitHub, VSCode com extensão, mermaid.live.)*
