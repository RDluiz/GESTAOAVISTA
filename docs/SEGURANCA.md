# Segurança — estado atual e roteiro (pilares 6, 11, 12)

> **Atualizado em 08/12/2026** (Fase 4A-2: RG/CPF só do admin, padrões sem
> e-mail da empresa, auditoria das dependências).
>
> **Atualizado em 07/12/2026** (Fase 4, Parte A: atualização automática pelo
> GitHub; Fases 3 e 3B: pronto para o acesso dos consultores pelo túnel —
> seções logo abaixo).
>
> **Atualizado em 11/08/2026** (correções da auditoria independente pós-fases
> 1-3 — ver `docs/VERIFICACAO.md`). Itens novos desde 10/08 marcados abaixo;
> o resto desta seção é a entrega original de 10/08, ainda válida.

## Fase 4A-2 (08/12/2026) — correções antes da Parte B

| Tema | Como está | Onde |
|:--|:--|:--|
| RG e CPF do signatário | Só o admin vê. `GET /api/config/` já era só do admin (agora travado por teste). O ofício de suspensão (`POST /api/titulos/notificacao-extrajudicial/gerar`, aberto a todo usuário nos clientes do próprio setor) saía com "RG … / CPF …" na assinatura; o de consultor e supervisor sai com nome e cargo, o do admin completo. | `routers/titulos.py`, `tests/test_rg_cpf_so_admin.py` |
| E-mails e domínios da empresa no código | Os padrões ficaram vazios (`config/settings.py`, `routers/config.py`, tela de Configurações); os reais, só no `config.json` local. Sem a conta do Outlook ("Email Alvo"), as importações de títulos e de reservas param e avisam — antes, com o e-mail vazio, `endswith("")` casava com qualquer conta. Ofício sem e-mail não imprime "E-mail:" vazio. Continuam no código: razão social, CNPJ, endereço e telefone (padrões do ofício) e a lista `_SEED_ANTIGO` de `models/user.py`, com os e-mails dos usuários antigos. | `config/settings.py`, `services/outlook_service.py`, `tests/test_padroes_neutros.py` |
| Dependências | Auditoria de 08/12/2026: 107 vulnerabilidades em 14 pacotes do lock (tabela completa em `logs/auditoria_dependencias_20261208.md`, fora do git). Pela API exposta: starlette (inclusive `StaticFiles` no Windows), python-multipart, anyio, PyJWT. A correção pede FastAPI ≥ 0.133. Testada em venv temporário; o lock e a produção esperam o OK do Luiz. | `requirements-lock.txt` |
| Token de teste | `scripts/token_teste.py` lê a `sessao_versao`: depois de um "Sair" o token nascia recusado (`ss=0`). | `scripts/token_teste.py` |

## Fase 4, Parte A (07/12/2026) — atualização automática pelo GitHub

As máquinas que só recebem código rodam `scripts/atualizar_codigo.py` ao abrir o
sistema (`web/iniciar_rapido.bat`): só na `main`, só avanço limpo, sem pedir
senha. A Parte B — aplicar só commit assinado por uma chave da lista de
confiança — espera a assinatura dos commits estar configurada.

| Tema | Como está | Onde |
|:--|:--|:--|
| `config.json` | Fora do git (`/config.json` no `.gitignore`): cada máquina tem o seu. Modelo versionado, sem dado real: `config.example.json`. A tela de Configurações regrava o arquivo (e grava ali RG e CPF do signatário da notificação); rastreado, ele travava a atualização. | `.gitignore`, `config.example.json` |
| Histórico do `config.json` | **Não** reescrito (decisão pendente do Luiz). A única versão (28/08/2026) não tem senha, token nem chave, mas tem 3 e-mails, 2 domínios e os nomes dos consultores com as UFs. Desde a Fase 4A-2 esse e-mail e os domínios não são mais padrão no código: ficam só no `config.json` local. | — |
| Transição | O commit que tira o arquivo do git chega pelo atualizador ANTIGO. Com o `config.json` limpo, o git o **apaga**; o boot do código novo recria a última versão que esteve no git (`git show <commit que tirou>^:config.json`). Arquivo presente nunca é tocado, e o modelo nunca é copiado (os valores fictícios passariam por cima dos padrões do código). | `config/settings.py::garantir_config_json` |
| Arquivo alterado | Vira AVISO no `logs/atualizacao_codigo.log` com o nome do arquivo (até 20), e cada abertura grava `logs/atualizacao_codigo.json`. O `/api/health` mostra o bloco `atualizacao` só ao admin; o aviso some na primeira abertura sem bloqueio. Não muda o `status`: a máquina de programação fica "divergente" até publicar. | `scripts/atualizar_codigo.py`, `main.py` |
| Bibliotecas | Quando o `requirements-lock.txt` ou o `requirements.txt` do backend chega mudado: `pip install -r requirements-lock.txt` — as versões exatas onde a suíte passou, nunca as faixas. Sem o lock, não instala nada e avisa. O `web/install.bat` instala pelo mesmo lock (antes: 6 pacotes sem versão). | `scripts/atualizar_codigo.py`, `web/install.bat` |
| Lock | Sai de `python scripts/gerar_lock.py`: o fecho das dependências instaladas, com transitivas e extras; recusa pacote faltando ou fora da faixa. O de 11/08/2026 vinha de outro ambiente (Linux) e trocaria `starlette` 0.50 → 1.6 e `uvicorn` 0.40 → 0.52, rebaixaria o `bcrypt` para 3.2 e instalaria `python-jose` e `passlib`, que não se usam mais. | `scripts/gerar_lock.py`, `requirements-lock.txt` |

### Máquina que só recebe, parada em "alterado" por causa do `config.json`
Acontece onde o app regravou o arquivo antes desta mudança: o atualizador
antigo pula todas as versões novas, em silêncio. Uma vez, com o sistema
fechado, na pasta do sistema:
1. `git status --short` — seguir só se o único arquivo listado for `config.json`.
2. `copy config.json %TEMP%\config.json.guardado`
3. `git checkout -- config.json`
4. `python scripts\atualizar_codigo.py` (aplica a versão nova; o arquivo some).
5. `copy /Y %TEMP%\config.json.guardado config.json` e abrir o sistema.

## Fases 3 e 3B (07/12/2026) — pronto para o acesso pelo túnel

Decisão do Luiz (07/12/2026): os consultores entram pelo **Cloudflare Tunnel +
Access** — o login do Access acontece antes de a requisição chegar à API —, com
o `cloudflared` apontando para `http://127.0.0.1:8000`. Tailscale é a
alternativa. Nunca porta aberta no roteador. O ngrok (túnel de terceiro, sem
controle de acesso) foi desligado em 10/08/2026; os scripts de subida antigos
(ngrok, TLS local e `--reload`) foram apagados em 07/12/2026.

| Tema | Como está | Onde |
|:--|:--|:--|
| Rede | API e Vite escutam só em `127.0.0.1`; nada em `0.0.0.0`. O `--reload` só existe no `start_dev.bat` (nunca em produção). | `web/*.bat` |
| Versão da senha | O token leva `sv` = `senha_versao`: trocar ou redefinir a senha derruba os tokens antigos. Token sem `sv` é recusado. Coluna criada no boot com zip antes. | `deps.usuario_do_token`, `models/user.py` |
| Teto da sessão | A renovação (`/api/auth/refresh`) é recusada depois de `SESSAO_MAX_HORAS` (padrão 12 h) desde o login; o token de acesso vale 60 min. | `.env`, `routers/auth.py` |
| Sair | `POST /api/auth/logout` incrementa `sessao_versao` e derruba os tokens do usuário em **todos os aparelhos** (celular, outro computador), não só no navegador que pediu; a sessão de outros usuários não muda. A tela chama a rota antes de apagar o token local; sem resposta, sai do mesmo jeito. Token sem `ss` (anterior à 3B) vale até o primeiro Sair. Coluna criada no boot com zip antes (`Backups/backup_antes_sessao_versao_*.zip`). | `routers/auth.py`, `hooks/useAuth.jsx` |
| Troca de senha pendente | Quem deve trocar a senha leva 403 em todas as rotas com login, menos troca de senha, `/me` e Sair. | `deps.ROTAS_COM_TROCA_PENDENTE` |
| IP do limite de login | `PROXY_CONFIAVEL` no `.env`: `nenhum` (padrão) usa o IP da conexão e não lê cabeçalho nenhum; `cloudflare` lê só o `CF-Connecting-IP` (a borda da Cloudflare sobrescreve o que o cliente mandar), e só da conexão local. Outro valor não sobe a API. `X-Forwarded-For` nunca é lido, e a API sobe com `--no-proxy-headers`: sem a flag, o uvicorn 0.40 troca o IP da conexão pelo `X-Forwarded-For` de quem conecta de 127.0.0.1 (medido em 07/12/2026). | `app/config.py`, `app/limiter.py` |
| `/api/health` | Anônimo devolve só `{"status"}`; contagens, banco, versão e backup só com token de admin sem troca pendente. | `main.py` |
| Erro inesperado | O cliente vê "Erro interno (id xxxxxxxx)"; o texto da exceção fica só no log do servidor, com o mesmo id. Validação (4xx) mantém a mensagem. | `app/erro_seguro.py` |
| Token de teste | `scripts/token_teste.py`: confirmação digitada, até 15 min, só na tela (nunca em arquivo), não se renova; `--invalidar` derruba antes da hora. | `scripts/token_teste.py` |
| Outlook | Importar reservas do Outlook e consultar se ele existe: só admin (403 aos outros); as telas nem mostram o botão. | `routers/reservas.py` |
| Endereço da API nas telas | Sempre relativo (`/api`): pelo túnel, `localhost` é o computador do consultor. | `web/frontend/src` |

### Para ligar o túnel
1. `PROXY_CONFIAVEL=cloudflare` no `.env` e reiniciar a API pelo `iniciar_rapido.bat`.
2. `cloudflared` com o serviço apontando para `http://127.0.0.1:8000` e uma
   política do Access só com os e-mails dos consultores.
3. Conferir que dois consultores errando a senha não se bloqueiam (o limite
   conta por `CF-Connecting-IP`).

### Pendência fora do código (07/12/2026)
- O ngrok ainda estava instalado nesta máquina, com um token no arquivo de
  configuração dele (`%LOCALAPPDATA%\ngrok\ngrok.yml`). Revogar o token no
  painel do ngrok e desinstalar o programa.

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
2. **Publicar e reiniciar**: o push da Fase 4A-2 foi feito em 08/12/2026. O
   commit da Fase 4A-3 está só nesta máquina (até o push, o health mostra
   "divergente"). Reiniciar a API pelo `web\iniciar_rapido.bat` para valer as duas.
3. **Dependências** — feito na Fase 4A-3 (08/12/2026): o sistema roda no
   `.venv` da raiz com a atualização mínima (proposta A) mais o `httpx` e o
   `pywin32`, que vinham do Python compartilhado sem estar no lock (o `pywin32`
   é o Outlook pelo COM). Restam no pip-audit do `.venv`: pillow 11.3.0 (só
   dependência do pdfplumber, que o sistema usa para texto e tabelas, sem
   decodificar imagem), pip 24.2 (só instala), pygments e pytest (só testes) e
   python-dotenv (a falha é no `set_key`, que o sistema não usa). Próximo passo,
   se aprovado: pillow 13 e pip novo no `.venv`, onde já não conflitam com nada.
   Falta trocar a tarefa agendada ONCOPROD_BACKUP para o Python do `.venv`.
4. **Assinatura dos commits** (pré-requisito da Parte B da Fase 4), no Windows:
   1. `ssh-keygen -t ed25519 -C "assinatura-commits" -f $env:USERPROFILE\.ssh\assinatura_git` (com senha).
   2. `git config --global gpg.format ssh`, `git config --global user.signingkey ~/.ssh/assinatura_git.pub`,
      `git config --global commit.gpgsign true` e
      `git config --global gpg.ssh.allowedSignersFile ~/.ssh/allowed_signers`. Nesse
      arquivo, uma linha com o e-mail do git (`git config user.email`), um espaço e o
      conteúdo de `assinatura_git.pub`.
   3. GitHub: Settings → SSH and GPG keys → New SSH key → Key type **Signing Key** →
      colar o conteúdo do `.pub`.
   4. Testar num repositório descartável: `git commit --allow-empty -m "teste"` e
      `git log --show-signature -1` → `Good "git" signature … ED25519`. No GitHub, os
      commits novos aparecem como "Verified".
   5. Os commits antigos ficam sem assinatura (o histórico não é reescrito). A Parte B
      guarda o commit atual da `main` como âncora de confiança e exige assinatura só
      dos posteriores; a lista de chaves do atualizador fica fora do repositório.
5. **Decidir** se saem do código também a razão social, o CNPJ, o endereço e o
   telefone da empresa (padrões do ofício, `config/settings.py`) e os e-mails da
   lista `_SEED_ANTIGO` (`web/backend/app/models/user.py`).
