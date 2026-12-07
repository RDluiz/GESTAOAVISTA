# VERIFICAÇÃO INDEPENDENTE — Fases 1–3 (GESTÃO A VISTA / Oncoprod)

Auditoria adversarial das entregas de 10/08/2026, feita sem confiar em `docs/ENTREGA_FINAL.md` nem em `docs/RELATORIO_COMPLETO.md`. Toda linha da tabela abaixo só entrou como CONFIRMADO se eu rodei algo e vi a saída. Onde não deu para rodar, está marcado NÃO VERIFICADO — nunca como feito.

**Metodologia.** Rodei o backend real (`uvicorn`) contra **cópias** de `dados.db` e `web_users.db` (nunca contra os arquivos de produção), usei `curl` para bater nos endpoints como um atacante bateria, criei usuários de teste (`AUDIT_ADMIN`, `AUDIT_CONS_LUIZ`, `AUDIT_CONS_ANA`, `AUDIT_CONS_DEBORAH2`) só nas cópias, e restaurei um backup real em diretório separado. Rodei `pytest` completo, `audit_gate.py` completo, e reconstruí a introspecção de rotas do zero porque a do projeto está quebrada (explicado no item A2 abaixo). Um efeito colateral real aconteceu e foi revertido: o teste do endpoint de erro (B7) gravou uma linha real em `logs/erros_reporte.jsonl` (arquivo de produção, fora do sandbox) — apaguei essa linha depois de confirmar o achado; está documentado no item correspondente.

Data da verificação: 11/08/2026. Ambiente: sandbox Linux (não é a máquina Windows de produção) — isso importa para o achado A2.3/A2.4 abaixo.

---

## BLOCO A2 — as perguntas que podem mudar a conclusão inteira

### A2.1 — Como o sistema detecta "senha antiga"? As strings continuam no código?

**Sim, as strings continuam no código, e isso é por desenho, não por descuido — mas a alegação "nenhuma senha padrão embutida no código" é literalmente falsa.**

`web/backend/app/models/user.py:39`:
```python
_SENHAS_PADRAO_ANTIGAS = ("Gestao@2026", "onco123")
```

Mecanismo (`user.py:112-138`, função `_marcar_se_senha_antiga`): no boot, para cada usuário do seed antigo, o código pega o hash bcrypt já salvo no banco e testa `pwd_ctx.verify(senha, hash_existente)` para cada uma das duas senhas antigas. Se bater, marca `deve_trocar_senha=1`. **A senha em si nunca é escrita** — só lida via `verify()` contra o hash. Isso é uma correção real do pilar 6: antes (`_snapshot_pre_fase/backend/user.py:61-71`) o sistema *recriava* os usuários com essas senhas a cada boot; agora só sinaliza.

Prova de que funciona: rodei contra a cópia do `web_users.db` de produção e 8 dos 10 usuários reais estão com `deve_trocar_senha=1` (todos exceto `admin` e `KARINE`) — ou seja, o mecanismo já rodou em produção e já pegou quem ainda está com senha padrão.

**Mas o docstring do arquivo (`user.py:13`) diz "Nenhuma senha padrão é embutida no código" — e duas linhas depois (`user.py:39`) as duas senhas padrão estão embutidas, em texto puro.** Não é um risco de segurança prático (são valores já conhecidos por toda a empresa, servem só para comparação, nunca para autenticar ou criar conta) — mas é uma afirmação imprecisa na própria documentação do código. Classifico como DIVERGENTE DA DOC, não como falha de segurança.

Achado colateral: `web/start_local.bat:113` ainda imprime `LOGIN: admin / Gestao@2026` na tela ao subir o sistema — script de produção, não é snapshot. Se o admin ainda usa essa senha, esse .bat está anunciando a senha real. Se já trocou, o .bat está mentindo. Nos dois casos é uma régua desatualizada que ninguém tocou nas fases 1–3.

### A2.2 — `_snapshot_pre_fase/` está fora do escopo do `audit_gate.py`? É um ponto cego?

**Sim, explicitamente.** `audit_gate.py:94-95`:
```python
if any(p in ("node_modules", "dist", "__pycache__", "_snapshot_pre_fase")
       for p in arq.parts):
    continue
```
A varredura de segredos pula a pasta por nome. Isso significa que as senhas antigas hardcoded em `_snapshot_pre_fase/backend/user.py:61-71` (que são segredos reais, ainda que de baixo valor hoje) **nunca serão detectadas pelo gate**, para sempre, enquanto a pasta existir dentro do projeto. Concordo com a sua leitura: `_snapshot_pre_fase/` deveria estar fora da pasta do projeto (ou pelo menos fora da árvore que o gate varre por padrão, com a exclusão sendo uma flag explícita e visível, não um item silencioso no meio de uma lista de diretórios de build). Ver melhoria P1 abaixo.

### A2.3 — Contradição na contagem de testes: qual é o número real?

**Nenhum dos dois documentos está certo. O número real, rodado agora, é 213 testes coletados, 24 falham, 189 passam — não "147/2" nem "145/2".**

```
$ python -m pytest -q
........................................................................ [ 33%]
.....................................................................FFF [ 67%]
...............................FFFFFFFFFFFFFFFFFFFFF.................    [100%]
24 failed, 189 passed
```

Quebra dos 24 que falham:
- `tests/test_painel_risco.py` — **3 falham** (não 2): `test_ordenacao_mais_urgente_primeiro`, `test_filtro_por_zona_nao_altera_resumo`, `test_filtro_uf_recorta_lista_e_resumo`. Bug real, ver Bloco B1 — não é "falha de ambiente".
- `tests/test_rbac_rotas.py` — **21 falham** de 23 (o arquivo que `ENTREGA_FINAL.md:37` descreve como "37 testes novos, todos passando" junto com `test_isolamento.py`). Causa raiz: ver A2 abaixo — não é falha de autorização real, é a ferramenta de teste que está quebrada.

`test_isolamento.py` tem 18 testes (não 16 como `ENTREGA_FINAL.md:37` afirma) e todos passam.

**Causa raiz do estouro em `test_rbac_rotas.py`:** o ambiente onde rodei tem `fastapi==0.141.1` / `starlette==1.6.0` instalados via `pip install -r requirements-dev.txt -r web/backend/requirements.txt` (que é exatamente o que qualquer pessoa faria numa instalação nova, porque **não existe lockfile nem versão travada** — `web/backend/requirements.txt` só diz `fastapi>=0.111.0`, sem teto). Nessas versões, `app.include_router()` não achata mais as rotas em `app.routes` como objetos `APIRoute` simples — envolve cada router em `fastapi.routing._IncludedRouter`, que não expõe `.path`/`.methods` diretamente (a lista real fica em `route.original_router.routes`). Tanto `tests/test_rbac_rotas.py:32-36` (função `_rota`) quanto `audit_gate.py:135-146` (função `nomes_dependencias`, chamada dentro do loop `for route in app.routes`) iteram `app.routes` esperando o formato antigo. Resultado:
- No teste, isso vira `route is None` → `assert route is not None` falha → 21 testes vermelhos "rota não encontrada", mesmo a rota existindo e funcionando normalmente.
- No gate (ver A2.5), o mesmo bug faz o loop **pular** silenciosamente quase todas as rotas (`if not methods: continue`), sem lançar nenhuma falha — o gate erra para o lado da falsa aprovação.

**Isso é uma falha real de segurança de processo, mas não é a mesma coisa que "a autorização não funciona".** Reconstruí a introspecção de rotas do zero (recursando em `original_router`) e, com a versão corrigida, **as 145 rotas exigem autenticação e as 15 destrutivas exigem admin — sem exceção** (saída completa no Bloco A, item 1.4/1.5). Ou seja: o comportamento real do sistema em runtime está correto (confirmei também batendo com `curl` sem token → 401 em rotas protegidas, e como consultor em rota destrutiva → 403). O que está quebrado é a **prova automatizada** disso — o que é grave por outro motivo: ninguém vai perceber quando um dia isso deixar de ser verdade, porque o gate vai continuar dizendo "APROVADO".

Não sei se isso se reproduz na máquina Windows do Luiz hoje — se o ambiente dele já tem uma versão mais antiga de fastapi/starlette instalada (cache local, sem reinstalar), os testes podem estar passando por lá. Mas isso é frágil por definição: sem lockfile, a primeira reinstalação de dependências (troca de máquina, `pip install --upgrade`, ambiente novo) quebra a suíte de RBAC e o gate para de significar qualquer coisa, silenciosamente.

### A2.4 — Contradição na contagem de rotas (144 vs 145)

Rodei a introspecção corrigida (recursando em `original_router`) com todos os módulos ligados: **145 rotas**, batendo com `ENTREGA_FINAL.md:73` e `RELATORIO_COMPLETO.md:78`. `DIAGNOSTICO.md` fala em 144 — não achei uma citação explícita desse número no corpo do arquivo revisado (o cabeçalho do documento já avisa que as tabelas descrevem o estado *pré-fase*, ver Bloco C), então trato como a contagem do estado de entrada, provavelmente antes de uma rota ser adicionada durante as fases. Não é uma contradição ativa — é um número de outra fotografia no tempo, e o documento já sinaliza isso (ainda que de forma frágil, ver Bloco C).

Com os 5 módulos desligáveis desligados juntos: **92 rotas** — bate exatamente com `145 → 92` de `ENTREGA_FINAL.md:58`. Testei também cada flag **individualmente** (o que a doc não mostra):

| Flag=0 | Rotas resultantes | Sobe sem erro? |
|---|---|---|
| `MODULO_PNCP` | 131 | Sim |
| `MODULO_OPORTUNIDADES` | 133 | Sim |
| `MODULO_PROSPECCAO` | 134 | Sim |
| `MODULO_REME` | 134 | Sim |
| `MODULO_AUDITORIA` | 140 | Sim |

Item 3.1 CONFIRMADO, inclusive no caso que a doc não testou.

### A2.5 — HSTS sobre HTTP: o item 12 está pronto de fato?

**Está implementado, mas inerte na configuração atual — exatamente o cenário que você suspeitava.**

```
$ curl -s -D - -o /dev/null http://127.0.0.1:8123/api/health
HTTP/1.1 200 OK
...
strict-transport-security: max-age=31536000; includeSubDomains
```

O header é enviado incondicionalmente, inclusive em HTTP puro (`web/backend/app/main.py:46-49`, dentro de `SecurityHeadersMiddleware`). O comentário no próprio código (`main.py:28-30`) já admite isso: "só faz efeito sob HTTPS (o navegador ignora o header em HTTP puro); fica pronto para quando a API subir com TLS". Então não é uma alegação enganosa — a doc não afirma proteção ativa, afirma que o header está pronto para quando houver TLS. Mas na prática, **hoje, na configuração padrão (HTTP puro na LAN), o HSTS não protege nada** — é código morto do ponto de vista de efeito real. E o segundo ponto que você levantou é ainda mais importante: **mesmo quando o HTTPS da LAN subir por IP (`start_https.bat`, apagado em 07/12/2026), HSTS não se aplica a endereços IP** (é uma regra do próprio mecanismo — HSTS é por nome de domínio). Então, a menos que o acesso passe a ser por hostname com certificado válido, esse item **nunca vai ter efeito prático nesta topologia**, mesmo depois do HTTPS subir. Classifico o item 12 como PARCIAL: implementado corretamente como código, mas sem — e sem perspectiva realista de — efeito prático na topologia atual (LAN por IP).

---

## BLOCO B1 — o bug de data no painel de risco (prioridade que você pediu)

**Confirmado como bug real de negócio, reproduzido com dados de produção, ativo hoje. Não é falha de ambiente.**

### Onde

`services/titulos_service.py:1252`, dentro de `carregar_painel_risco()`:
```python
venc = pd.to_datetime(df["vencimento"], errors="coerce", dayfirst=True)
```

Essa é a **única** linha que importa — o docstring da função (`titulos_service.py:1199-1203`) confirma que o Painel de Risco recalcula os dias a partir do vencimento **a cada chamada**, então qualquer visita à tela passa por essa linha.

### Por que quebra mesmo com datas ISO (`YYYY-MM-DD`)

`vencimento` é gravado no banco em formato ISO com hora (`"2026-08-23 00:00:00"`) — confirmei lendo direto a cópia de `dados.db`. Isso deveria ser inequívoco e não precisar de `dayfirst`. O problema é um comportamento conhecido do parser em lote do pandas: `pd.to_datetime` numa `Series` tenta inferir **um único formato para o lote inteiro**, usando as entradas não-ambíguas (dia > 12) como âncora. Quando `dayfirst=True` e o lote tem entradas onde **dia e mês são os dois ≤ 12** (ambíguas), o resultado depende da composição do lote:

```python
>>> pd.to_datetime(pd.Series(['2026-06-08 00:00:00','2026-01-05 00:00:00','2026-12-01 00:00:00']),
...                 dayfirst=True)
[Timestamp('2026-08-06'), Timestamp('2026-05-01'), Timestamp('2026-01-12')]
```
`2026-06-08` (8 de junho) virou 6 de agosto. `2026-01-05` (5 de janeiro) virou 1º de maio. `2026-12-01` (1º de dezembro) virou 12 de janeiro. **Isso é exatamente o padrão que `ENTREGA_FINAL.md:43` descreveu e descartou como "falha de ambiente, provavelmente pandas/dayfirst" — só que a causa não some com o ambiente: ela está na linha 1252, é reproduzível com qualquer pandas 2.x, e afeta dado real.**

### Prova com dado de produção real (não é só o teste sintético)

Rodei `carregar_painel_risco(permitidas=['GO'])` contra a cópia de `dados.db`:

```
GO linhas= 10 sem_data= 4 valor_em_risco= 0.0
```

Detalhe das 10 linhas de GO — 4 títulos caem em `zona="sem_data"` (fora de qualquer contagem de risco) mesmo tendo vencimento real e valor real:

| título | vencimento real (banco) | valor | zona mostrada |
|---|---|---|---|
| 841517 | 2026-08-23 (daqui a 12 dias) | R$ 1.317.748,50 | `sem_data` |
| 842684 | 2026-08-30 (daqui a 19 dias) | R$ 190.020,60 | `sem_data` |
| 2076070 | 2026-08-14 (daqui a 3 dias) | R$ 24.254,90 | `sem_data` |
| 2103910 | 2026-08-29 (daqui a 18 dias) | R$ 22.716,00 | `sem_data` |

**R$ 1,55 milhão em títulos de GO, todos com vencimento nos próximos 20 dias, somem do painel de risco e do total "valor em risco" (que mostra R$ 0,00 para o estado inteiro).** Além disso, título 824684 (vencimento real 09/05/2026) é recalculado com `dias_atraso_calc = -25` — o sistema acha que ele ainda não venceu (mês trocado: maio virou setembro), quando na verdade já passou. Nesse caso específico a zona final não muda porque a coluna PERDA da planilha já sobrepõe a classificação por data — mas o número de dias errado fica gravado e pode aparecer em qualquer tela que mostre `dias_atraso_calc` diretamente.

Rodei a mesma função **sem filtro** (visão de admin, 2268 linhas) e o bug **não aparece** (`sem_data: 0`) — porque o lote grande tem entradas suficientes com dia > 12 para ancorar a inferência corretamente. **Isso é o que torna o bug perigoso: ele é intermitente e depende de qual filtro está ativo.** Um admin olhando o painel geral não vê nada de errado; um supervisor ou consultor filtrando por um estado menor, ou a tela reagindo a um filtro de zona/UF que reduz a base para um lote pequeno, pode ver tudo errado sem nenhum aviso.

### Resposta direta às suas perguntas

- **`dayfirst` em `services/titulos_service.py`, por quê só falha com filtro zona/permitidas?** Porque o bug depende do *tamanho e composição* do lote passado a `pd.to_datetime`, e filtrar por zona/UF/permitidas reduz esse lote. Com poucas linhas (como nos testes, 2-3 títulos) ou com sorte ruim na composição real (como GO), o lote fica todo ambíguo e quebra. Com a base inteira, geralmente não quebra.
- **O caminho quebrado é o mesmo que roda no painel real?** Sim — é literalmente `titulos_service.py:1252`, chamada por `GET /api/titulos/inadimplencia/risco` (`web/backend/app/routers/titulos.py:481-503`), que é o endpoint da tela.
- **Sim ou não: o usuário final vê data errada hoje?** **Sim, quando filtra por UF/zona/busca que reduz o resultado a um lote com maioria de dias ≤ 12.** Não é 100% das vezes (a visão sem filtro se salva pela composição do lote), mas é real, reproduzível com dado de produção, silencioso (sem erro, sem aviso) e já provoquei um caso com quase R$ 1,6 milhão desaparecendo do "valor em risco" de um estado.

Os outros dois lugares que usam `dayfirst=True` corretamente sobre dados já vindos como `%d/%m/%Y` string (`titulos_service.py:970`) não têm esse problema porque não são ISO. O problema é específico da combinação "coluna gravada em ISO" + "parse em lote com `dayfirst=True`" — e a correção é trivial: usar `format="%Y-%m-%d %H:%M:%S"` explícito (ou `dayfirst=False`) na linha 1252, já que o valor já sai do SQLite nesse formato fixo.

### O teste que foi descartado

`tests/test_painel_risco.py::test_ordenacao_mais_urgente_primeiro`, `test_filtro_por_zona_nao_altera_resumo` e `test_filtro_uf_recorta_lista_e_resumo` falham **isoladamente** (rodei cada um sozinho, sem interferência de outro teste) — não é vazamento de estado entre testes, é o bug real acima. São **3 falhas, não 2** como `ENTREGA_FINAL.md:43` registra. Marcar isso como "falha de ambiente, investigar separadamente" e seguir para entrega é o oposto do que deveria ter acontecido: era o próprio pilar de risco de inadimplência quebrando.

---

## PLACAR DE VERIFICAÇÃO

| # | Alegação | Veredito | Evidência |
|---|---|---|---|
| 1.1 | Sem senha padrão no código | **DIVERGENTE DA DOC** | `user.py:39` tem as duas senhas antigas em texto puro (para detecção, não autenticação — ver A2.1). Docstring `user.py:13` afirma o contrário. `start_local.bat:113` ainda imprime a senha padrão do admin. |
| 1.1 | Senha existente nunca resetada no boot | **CONFIRMADO** | Leitura de `user.py:112-138`: só `UPDATE deve_trocar_senha`, nunca `UPDATE hashed_password` para usuário existente. Rodei `init_user_db()` contra cópia do banco real: 8/10 usuários marcados `deve_trocar_senha=1`, hashes inalterados. |
| 1.2 | Fail-closed (UF/escopo ausente → vazio) | **CONFIRMADO** | Código lido em `app/filtros.py:94-104`, `app/deps.py:141-146,163-169`: todos os 3 pontos devolvem `df.iloc[:0]` com log de aviso quando coluna/escopo ausente. Testes unitários dedicados existem e passam (`tests/test_isolamento.py:46-79`). |
| 1.3 | Escopo vem do token (não do `?consultor=`) | **CONFIRMADO** (nos módulos verificados) | `app/deps.py:99-121` (`escopo_usuario`) ignora o parâmetro para role=consultor. Testei ao vivo: LUIZ forjando `?consultor=ANA` em `/api/relatorio/`, `/api/titulos/resumo`, `/api/vendas/dashboard` — o parâmetro é descartado ou usado só para **restringir ainda mais** dentro do próprio escopo (nunca para ampliar), confirmado lendo `vendas.py:83-98` e `titulos.py:420-456` (o filtro por UF do usuário roda **antes** do filtro por `consultor` do query param). Não verifiquei as 15 rotas restantes que aceitam esse parâmetro (cmm.py, contratos.py, reservas.py) uma a uma — ver não verificado. |
| 1.4 | ~145 rotas globais fechadas | **CONFIRMADO, mas a ferramenta que deveria provar isso está quebrada** | Reconstruí a introspecção correta (ver A2.3): das 145 rotas, todas exigem `get_current_user`/`require_admin`/`require_admin_ou_supervisor`, exceto as 2 deliberadamente públicas (`GET /api/health`, `POST /api/auth/login`). `test_rbac_rotas.py` e `audit_gate.py --only rotas` **não provam isso hoje** — ver A2.3/2.3. |
| 1.5 | Destrutivas exigem admin | **CONFIRMADO** | As 15 rotas do catálogo (`audit_gate.py:56-72`) exigem `require_admin` ou `require_admin_ou_supervisor` (introspecção corrigida). Testei ao vivo: `DELETE /api/vendas/` e `POST /api/titulos/limpar_outlook` como consultor → `403`. |
| 1.6 | 429 com Retry-After | **CONFIRMADO** | `POST /api/auth/login` com `@limiter.limit("5/minute")` (`auth.py:16`). 6 tentativas seguidas → as 3 primeiras 401, a partir da 4ª (5º request contando os logins válidos anteriores no mesmo IP) → 429. Handler dedicado (`main.py:56-76`) seta `Retry-After` no header quando `retry_after` está disponível. |
| 1.7 | Headers de segurança | **CONFIRMADO** | `curl -I` real: `x-content-type-options: nosniff`, `x-frame-options: DENY`, `referrer-policy: no-referrer`, `strict-transport-security: ...` presentes em toda resposta (`main.py:22-53`, `SecurityHeadersMiddleware`, aplicado por último = mais externo). |
| 1.8 | Docs desligados | **CONFIRMADO** | `curl` real: `/api/docs`, `/api/redoc`, `/api/openapi.json` → `404` sem `ENABLE_DOCS=1` no ambiente (`main.py:181-190`). |
| 2.1 | 37 testes novos passam | **DIVERGENTE DA DOC** | `test_isolamento.py` tem 18 testes (doc diz 16), todos passam. `test_rbac_rotas.py` tem 23 testes (doc diz 25), **21 falham** por causa do bug de introspecção (A2.3) — não é falha de RBAC real, mas também não é "todos passando" como a doc afirma. |
| 2.2 | Error reporting funciona | **CONFIRMADO, com problema de sanitização grave — ver B7** | `POST /api/erros/` grava em `logs/erros_reporte.jsonl` corretamente (testei ao vivo). Mas grava **sem nenhuma sanitização no backend** — ver B7. |
| 2.3 | Gate reprova de verdade | **PARCIAL** | Segredo plantado (`password = "SuperSecreta123"` num arquivo temporário) → gate reprovou corretamente (`[FALHA] ... possível senha em código`). Rota sem auth plantada em `meta.py` → gate **aprovou** (`AUDITORIA APROVADA`) — mesmo bug de introspecção do item 1.4/2.1. O sub-check de segredos é confiável; o sub-check de rotas não é, hoje, neste ambiente. |
| 2.4 | Backup restaurável | **CONFIRMADO** | Restaurei `Backups/backup_20260810_221138.zip` em diretório separado, `PRAGMA integrity_check` → `ok` em `dados.db` e `web_users.db`, contagens batem com produção (25.967 vendas, 10 usuários). |
| 3.1 | Flags desligam módulos individualmente | **CONFIRMADO** | Testei as 5 flags uma a uma (não só as 5 juntas) — API sobe limpa em todos os casos, contagem de rotas cai de forma consistente (ver tabela em A2.4). |

---

## BUGS ENCONTRADOS

### P0-1 — Consultor sem UF mapeada em `config.json` enxerga o Brasil inteiro

**O maior achado desta auditoria — bug pré-existente (não é regressão das fases 1-3), ativo hoje em contas reais.**

`app/deps.py:84-96` (`get_user_ufs`):
```python
def get_user_ufs(user: dict) -> list[str] | None:
    setor = get_user_setor(user)
    if not setor:
        return None
    from app.mapa import get_mapa_consultores
    mapa = get_mapa_consultores()
    ufs = mapa.get(setor.upper(), [])
    return [u.upper() for u in ufs] if ufs else None
```
Se `setor` existe mas não está em `get_mapa_consultores()` (fonte: `config.json:44`, chave `"consultores"`), `ufs` vem `[]`, e `[] if [] else None` devolve **`None`** — que em toda a base de código significa "sem restrição" (é o mesmo valor que admin/supervisor recebem). `get_user_ufs` é chamado diretamente (sem passar pelo filtro seguro de `app/filtros.py`) em praticamente todos os routers: `vendas.py`, `contratos.py`, `cmm.py`, `reservas.py`, `titulos.py`, `pncp.py`, `reme.py`, `oportunidades.py`, `prospeccao.py`, `clientes_unificados.py`, `ajustes.py` — 46 ocorrências.

`config.json:44` só mapeia 7 consultores: `ALYNE, ANA, DIANE, LUIZ, CLOVES, VAGO BA, KARINE`. O banco real de usuários (`web_users.db`) tem **8 consultores ativos**, incluindo **DEBORAH** e **JAMILLE** — que não estão no mapa.

**Reproduzido ao vivo, contra cópia idêntica de produção:** criei um usuário de teste com `role=consultor, setor=DEBORAH` (exatamente a configuração real da conta ativa) e chamei `GET /api/vendas/dashboard`:

```
DEBORAH (setor sem mapa): total_base = R$ 855.665.889,60 | itens_analisados = 759
LUIZ    (setor com mapa): total_base = R$  43.961.349,99  | itens_analisados = 168
```

DEBORAH vê ~19x mais valor que LUIZ — porque ela está vendo o país inteiro, igual a um admin. Isso vale hoje para **2 das 8 contas de consultor ativas** (25% da equipe comercial), em praticamente todos os módulos do sistema (vendas, contratos, reservas, títulos, CMM, PNCP, oportunidades, prospecção, REME).

**Por que passou pelas fases 1-3:** a nova suíte `test_isolamento.py` testa exaustivamente o fail-closed de `app/filtros.py::aplicar_filtro_consultor` (`test_filtro_consultor_sem_escopo_devolve_vazio`, linha 61-65) — mas essa é a função que já fazia a coisa certa. **Não existe nenhum teste para `get_user_ufs()` com um setor válido, porém ausente do mapa.** O gap ficou exatamente na função mais usada (46 chamadas) e menos testada.

**Isso já existia antes das fases 1-3** — confirmei em `_snapshot_pre_fase/backend/deps.py:81-93`: código idêntico, mesmo bug. Não é regressão. É um item que ficou de fora do escopo de "escopo vem do token" apesar de estar bem no meio do pilar 4.

**Como reproduzir:**
```
1. Copiar dados.db e web_users.db para um diretório de teste.
2. Rodar: python -m uvicorn app.main:app com ONCOPROD_DB/WEB_DB_PATH apontando pras cópias.
3. INSERT INTO users (username, role, setor, ...) VALUES ('teste','consultor','DEBORAH',...)
4. Login como esse usuário, GET /api/vendas/dashboard.
5. Comparar total_base com o de um consultor mapeado (ex.: LUIZ).
```

**Correção proposta:** em `get_user_ufs`, distinguir "setor não mapeado" de "sem restrição". Trocar `return [...] if ufs else None` por algo que devolva uma lista vazia real (`[]`) quando o setor existe mas não tem UF — e então cada chamador tratar `[]` como fail-closed (hoje `if user_ufs is not None:` trataria `[]` como restrição válida — zero UFs permitidas — que já é o comportamento correto de todos os call sites que eu li, então a mudança é só no valor de retorno, não nos chamadores). Adicionar teste equivalente ao de `aplicar_filtro_consultor` para este caminho.

- Risco de aplicar: nenhum identificado — o comportamento novo (bloquear) é estritamente mais restritivo; testar que DEBORAH/JAMILLE, depois da correção, precisam ser adicionados a `config.json` para voltar a ver dados (efeito esperado e desejado).
- Risco de não aplicar: 2 consultores continuam vendo dado do Brasil inteiro (concorrência interna entre vendedores, dado comercial sensível) até alguém notar.
- Como testar: o teste de reprodução acima, automatizado como `test_isolamento.py`.

### P0-2 — Painel de risco mostra data/zona errada silenciosamente

Ver Bloco B1 completo acima. `services/titulos_service.py:1252`. Correção: usar `format="%Y-%m-%d %H:%M:%S"` explícito em vez de `dayfirst=True` na linha 1252 (o valor já sai do SQLite nesse formato fixo, não precisa de inferência).
- Risco de aplicar: nenhum — formato explícito é estritamente mais previsível que inferência heurística; rodar a suíte `test_painel_risco.py` depois.
- Risco de não aplicar: valores em risco sub-relatados de forma imprevisível e silenciosa, dependendo do filtro ativo — decisão de cobrança sobre dado errado.
- Como testar: os 3 testes que já existem em `tests/test_painel_risco.py` (hoje falhando) mais um caso com lote pequeno e 100% ambíguo (o cenário real de GO).

### P1-1 — `audit_gate.py` aprova com rota sem autenticação plantada

Ver A2.3/2.3. Mesma causa raiz (bug de introspecção do FastAPI novo). Efeito prático: o gate hoje **não protege contra a regressão que ele foi criado para impedir**, e aprova silenciosamente.
- Correção proposta: (a) travar a versão de `fastapi`/`starlette` em `requirements.txt` com teto (`fastapi>=0.111.0,<0.120.0` ou pin exato) e manter um lockfile (`pip freeze > requirements-lock.txt`); (b) corrigir a introspecção em `audit_gate.py` e `test_rbac_rotas.py` para recursar em `original_router` quando presente, com fallback pro formato antigo.
- Risco de aplicar: baixo — travar versão pode exigir testar se a versão travada tem alguma vulnerabilidade conhecida (rodar `pip-audit`, que o próprio gate já sabe fazer).
- Risco de não aplicar: o gate continua sendo um teatro de segurança — aprova sempre, independente do que está no código.
- Como testar: repetir o teste de "plantar rota sem auth" depois da correção e confirmar reprovação.

### P1-2 — Filtro de títulos por prefixo de nome (`aplicar_filtro_consultor` em `app/deps.py:124-149`)

Confirmado no código: `nomes.str.startswith(alvo)` (`deps.py:148-149`), usado por `titulos.py:33,117` na tabela `titulos` (coluna `consultor`, nomes completos tipo "LUIZ VERGILIO RAMOS DINIZ"). **Hoje, com os dados reais, não há colisão** — consultei a tabela `titulos` de produção (cópia) e o único valor não-nulo de `consultor` é `"LUIZ VERGILIO RAMOS DINIZ"`, que só colide com o setor `LUIZ` (o pretendido). Os 8 setores reais (`ALYNE, ANA, CLOVES, DIANE, LUIZ, DEBORAH, JAMILLE, KARINE`) não são prefixo uns dos outros hoje. Mas o mecanismo é latente: se um novo vendedor entrar com nome que comece com o setor de outro consultor (ex.: "ANADIR MOREIRA" prefixado por "ANA", ou uma futura "LUIZA" colidindo com "LUIZ"), o vazamento acontece sem nenhum aviso.
- Correção proposta: migrar para chave por ID (ou, no mínimo, casar por token completo do primeiro nome com fronteira de palavra, não por prefixo de string) na tabela `titulos`.
- Risco de aplicar: médio-baixo — requer mapear os nomes completos de vendedor para os setores corretamente uma vez; testar contra a base real inteira antes de trocar.
- Risco de não aplicar: latente hoje, vira vazamento real na próxima contratação cujo nome colida.
- Como testar: teste unitário com dois nomes reais que colidem por prefixo (`"ANA"` vs `"ANADIR MOREIRA"`), confirmando que cada consultor só vê o seu.

### P2-1 — `POST /api/erros/` grava dados sensíveis sem sanitização no backend

Ver B7 abaixo.

### P2-2 — SSE de importação não trata token expirado

Ver B9 abaixo.

---

## REGRESSÕES

**Nenhuma regressão funcional confirmada da inversão fail-open → fail-closed.** Testei especificamente os 3 cenários que você pediu:

- **Consultor com UFs corretas continua vendo tudo que via antes?** Sim, para os 6 consultores que estão em `config.json` (`ALYNE, ANA, CLOVES, DIANE, LUIZ, KARINE`) — o fail-closed só dispara quando a coluna/escopo está genuinamente ausente, não quando está presente e correto. Testei LUIZ ao vivo em vendas/relatório/inadimplência — resultado consistente com as UFs dele.
- **Admin/supervisor continuam vendo o país inteiro em todas as telas?** Sim — `escopo_usuario` (`deps.py:114-116`) e `get_user_ufs` (`deps.py:79-81`, via `get_user_setor`) tratam `role in ("admin","supervisor")` como irrestrito em todos os pontos que li.
- **Alguma tela ficou vazia silenciosamente por coluna ausente?** Não encontrei nenhum caso ativo — os `logger.warning` em `filtros.py:98-103` e `deps.py:141-145,163-168` disparam quando isso acontece, mas ficam só no log do servidor, nunca chegam à UI. Não é uma regressão (o comportamento anterior — devolver tudo — era pior), mas é uma lacuna real: **hoje, se uma tela zerar por fail-closed, o usuário vê "sem dados" sem nenhuma pista de que é um problema de mapeamento, não a ausência real do dado.** Isso é diferente do P0-1 (que é o inverso: vazamento por retornar tudo) — aqui o risco é decisão comercial tomada com dado faltando, achando que "não há nada para mostrar".

**Proposta (P2, esforço P):** quando `aplicar_filtro_consultor`/`aplicar_filtro_setor` devolverem vazio por fail-closed (coluna ausente ou escopo indisponível — não por filtro legítimo sem resultado), acrescentar um campo `"aviso"` na resposta JSON (ex.: `"aviso": "escopo não pôde ser aplicado — verifique o cadastro do consultor"`) que o front exiba como banner, distinguindo de "não há dados no seu filtro".

---

## DOCUMENTAÇÃO DIVERGENTE

| Documento | O que diz | Realidade | 
|---|---|---|
| `PRD.md:89,99,132-134` | "~metade das rotas" com escopo, `?consultor=` confiável, destrutivas sem admin | Todas as 145 rotas exigem auth, escopo vem do token (não do parâmetro) para consultor, as 15 destrutivas exigem admin — corrigido nas fases 1-3, PRD não foi atualizado |
| `arquitetura.md:85` | "Ponto de atenção: ... o df retorna inteiro (fail-open) — a linha vaza o país inteiro" | Comportamento invertido para fail-closed (`filtros.py:94-104`) — o texto descreve o problema antigo como se fosse atual |
| `arquitetura.md:149` | "~metade das rotas é global (sem escopo)" | Não é mais verdade — ver item 1.4 |
| `arquitetura.md:159` (dívida #2) | "Escopo derivado de parâmetro do front... forjável" | Corrigido (`escopo_usuario`), não marcado como resolvido |
| `arquitetura.md:160` (dívida #3) | "`require_admin_ou_supervisor` existe e não é usada" | Falso — 18 ocorrências em 6 routers hoje |
| `arquitetura.md:165` (dívida #8) | SSE via fetch cru, sem interceptor, 401 não tratado | **Ainda verdadeiro** — este item da doc está correto e atualizado (ver B9) |
| `DIAGNOSTICO.md:1-9` | Tem um cabeçalho "ATUALIZAÇÃO" avisando que as tabelas abaixo são do estado pré-fase | Correto e presente, mas é um aviso único no topo de um documento longo — fácil de perder o contexto ao ler uma tabela específica 6 meses depois |
| `ENTREGA_FINAL.md:37,43,73-74` | 37 testes novos todos passando, 147 passam/2 falham, 145 rotas | Real: `test_rbac_rotas.py` tem 21/23 falhando (causa: introspecção, não RBAC); total real é 189 passam/24 falham; 145 rotas está correto |
| `RELATORIO_COMPLETO.md:69,79` | 145 passam/2 falham | Mesma divergência acima |

**Padrão proposto para os docs (P1, esforço P):** todo `.md` de status ganha um cabeçalho de 3 linhas — `Data:`, `Status: [ATUAL | HISTÓRICO]`, e uma lista curta "resolvido nesta revisão: X, Y, Z" — e cada afirmação de "pendência" ou "dívida" ganha um marcador inline (`[RESOLVIDO em 10/08]` / `[ABERTO]`) na própria linha, não só num aviso solto no topo. Documento que descreve um sistema que não existe mais é pior que não ter documento — quem ler daqui a 6 meses vai confiar nele por padrão.

---

## MELHORIAS PRIORIZADAS

**P0 (bloqueante, corrigir antes de qualquer nova entrega):**
1. `get_user_ufs` tratar setor-sem-mapa como bloqueio, não como irrestrito (P0-1) — esforço P.
2. Corrigir parse de data no painel de risco (P0-2) — esforço P.

**P1 (corrigir logo, não bloqueia uso imediato):**
3. Travar versão de fastapi/starlette + lockfile + corrigir introspecção do gate/teste (P1-1) — esforço M.
4. Trocar filtro de títulos por prefixo de nome por chave estável (P1-2) — esforço M.
5. Sanitização server-side no endpoint de erros, ou pelo menos redação de padrões óbvios (token JWT, CPF/CNPJ) antes de gravar no JSONL (ver B7) — esforço P.
6. Mover `_snapshot_pre_fase/` para fora da pasta do projeto (ou pelo menos documentar a exclusão do gate de forma visível, com aviso) — esforço P.
7. Atualizar `PRD.md` e `arquitetura.md` para refletir o estado pós-fase (Bloco C) — esforço M.

**P2 (qualidade, sem risco imediato):**
8. Aviso na UI quando fail-closed zerar um resultado, distinguindo de "sem dados" (ver Regressões) — esforço M.
9. SSE de importação tratar `res.status` não-OK antes de ler o corpo como stream (B9) — esforço P.
10. Alerta se o backup automático falhar (ou simplesmente não rodar) por N dias seguidos (B6) — esforço P.
11. `web/start_local.bat:113` parar de imprimir a senha do admin fixa no console — esforço P.
12. Revisar os 33 pontos onde `HTTPException(detail=f"...{e}")` devolve a mensagem crua da exceção ao cliente (B10) — baixo risco isolado, mas é padrão disperso por 12 arquivos — esforço M.

---

## Achados adicionais do Bloco B (resumo — evidência já embutida acima onde relevante)

- **B3 (fail-closed):** ver seção Regressões.
- **B4 (credenciais MobileLink no POST):** `vendas.py:826-828,840-845` — vão no corpo JSON (não na URL/query string, não vazam em log de acesso), rota protegida por `require_admin`. `script_mobilelink.py:39-56` já usa Windows Credential Manager (`win32cred`) para persistir — o padrão que a especificação pede já existe aqui, só não usado universalmente. Não encontrei o valor da senha sendo interpolado em nenhuma mensagem de exceção/log que eu tenha lido. Residual real e não tratado nesta fase: tráfego em HTTP puro por padrão na LAN (mencionado como conhecido, fora do escopo das fases 1-3) — P2, esforço G (exigiria TLS interno).
- **B5 (auto-exclusão de admin):** `auth.py:80-97` — `DELETE /api/auth/users/{id}` só bloqueia `username == "admin"` (comparação de string literal), não checa role nem "é o último admin". **Testei ao vivo:** logado como `AUDIT_ADMIN` (role=admin, username diferente de "admin"), consegui excluir a própria conta (`DELETE /api/auth/users/{meu_id}` → 200 "excluído permanentemente"). Ou seja, qualquer admin cujo usuário não seja literalmente `"admin"` pode se autoexcluir ou excluir todos os outros admins/supervisores, sem confirmação. O sistema não fica sem admin *permanentemente* porque a conta `"admin"` é protegida e `_garantir_admin()` (`user.py:141-163`) recria um admin com senha aleatória no próximo boot se não sobrar nenhum ativo — mas entre a exclusão acidental e o próximo restart, a equipe fica sem ninguém com privilégio de admin. P1, esforço P: trocar o check por `current_user["id"] == user_id` (bloqueia autoexclusão) e por contagem de admins ativos (bloqueia excluir o último, independente do nome de usuário).
- **B6 (backup):** ver seção de melhorias P2 #10. Só existe **1 arquivo** em `Backups/` (de 10/08 22:11, claramente uma execução manual durante a implementação) — não há evidência de que a tarefa agendada `ONCOPROD_BACKUP` (02:37 diário) tenha rodado desde então; já passou das 02:37 de 11/08 no momento desta verificação e não há backup novo. **NÃO VERIFICÁVEL a partir daqui** se a tarefa está de fato registrada no Agendador de Tarefas do Windows — isso só se confirma na máquina real com `schtasks /Query /TN ONCOPROD_BACKUP`. `backup_auto.py` não tem nenhum mecanismo de alerta em caso de falha (só imprime no console e retorna exit code).
- **B7 (error reporting):** confirmado que **não existe captura de tela** em nenhum lugar do payload (`app/routers/erros.py:31-39`, modelo `ReporteErro`) nem no frontend (não encontrei `html2canvas` ou equivalente). Não há registro de que isso foi uma decisão consciente documentada — parece omissão, não decisão. Mais grave: testei sanitização enviando diretamente (bypassando o front) um payload com um JWT real, uma "senha" fictícia e CPF/CNPJ fictícios — **tudo foi gravado em `logs/erros_reporte.jsonl` sem nenhuma redação**, confirmando a lacuna que o próprio comentário do código admite (`erros.py:9-10`: "sanitizados no front; aqui grava-se o que veio"). *Nota de metodologia: esse teste gravou uma linha real no arquivo de produção (fora do sandbox) — apaguei essa linha imediatamente após confirmar o achado; o arquivo está vazio novamente, como estava antes do teste.* P2, esforço P: sanitização mínima no backend (mascarar padrões de JWT, CPF, CNPJ) antes de gravar, já que confiar em sanitização client-side para dado que vai pra disco é a mesma classe de erro que motivou o fail-closed dos filtros.
- **B8 (rate limit por IP):** `auth.py:16` (`5/minute`) e `erros.py:43` (`30/minute`) são por IP (via slowapi, padrão `get_remote_address`). Não consegui verificar a topologia de rede real (se os 10 usuários saem por NAT/proxy compartilhado) — **NÃO VERIFICÁVEL** sem acesso à rede da empresa. Se saírem todos pelo mesmo IP de saída, um usuário errando a senha 5 vezes bloqueia login de todo mundo por 1 minuto — impacto baixo (janela curta) mas real. Recomendo perguntar ao Luiz se há proxy/NAT compartilhado antes de decidir se isso é P2 ou pode ser ignorado.
- **B9 (SSE fora do interceptor):** confirmado, ainda é assim, e a própria `arquitetura.md:165` já documenta isso corretamente (não é divergência de doc, é dívida conhecida e não tratada). `VendasPage.jsx:200-234,244-279` usa `fetch()` cru com `localStorage.getItem('oncoprod_token')` e **nunca checa `res.status`/`res.ok`** antes de `res.body.getReader()`. Com token expirado (60 min), a resposta 401 (corpo JSON) não bate com o formato esperado (`data: ...`), o loop de parse simplesmente ignora essas linhas, e a tela fica travada em "Iniciando importação..." indefinidamente, sem nenhum erro visível, até o timeout de 10 minutos do lado do servidor (`vendas.py:905-907`) ou o usuário cancelar manualmente.
- **B10 (varredura geral):** não encontrei rotas novas sem escopo nem `except/.catch` silenciosos novos além dos já documentados como decisão deliberada (`main.py:83-97`, com comentário explicando por quê). Encontrei 33 ocorrências de `detail=f"...{e}"`/`detail=str(e)` em 12 arquivos de routers, expondo mensagem crua de exceção ao cliente — padrão pré-existente, não introduzido nas fases 1-3, baixa severidade isolada (ambiente interno, 10 usuários) mas vale limpeza (melhoria P2 #12). Não fiz varredura completa de "onde o front decide permissão que o backend não confirma" — caberia uma passada dedicada no frontend, que não priorizei dado o volume do resto.

---

## O que verifiquei · o que não consegui verificar e por quê · o risco que ainda existe

**O que verifiquei (com comando/saída real, não documentação):** mecanismo de detecção de senha antiga e seu texto no código; escopo do `audit_gate.py` em relação a `_snapshot_pre_fase/`; contagem real de testes (`pytest -q` completo, 213 coletados/24 falham/189 passam) e causa raiz das 21 falhas de `test_rbac_rotas.py`; contagem real de rotas (145 e 92) inclusive flag por flag; HSTS sobre HTTP; o bug de data do painel de risco, reproduzido com dado de produção real (caso de GO); fail-closed nos 3 pontos do código e ausência de regressão nos casos que testei; escopo por token em 3 endpoints reais via `curl` com usuários forjados; as 145 rotas exigindo auth e as 15 destrutivas exigindo admin (com introspecção corrigida por mim); rate limit 429 com Retry-After; headers de segurança; docs desligados; backup restaurado e íntegro; gate reprovando segredo plantado e **não** reprovando rota sem auth plantada; auto-exclusão de admin (reproduzida ao vivo); conteúdo gravado sem sanitização no endpoint de erros (reproduzido ao vivo, com limpeza do artefato depois); SSE sem tratamento de 401 (leitura de código); filtro de títulos por prefixo (leitura de código + checagem dos dados reais, sem colisão hoje); e o achado não pedido na lista original — `get_user_ufs` devolvendo acesso irrestrito para consultor com setor não mapeado, reproduzido ao vivo com dado de produção (P0-1).

**O que não consegui verificar e por quê:** se a tarefa agendada `ONCOPROD_BACKUP` está de fato registrada e rodando às 02:37 (exige `schtasks` na máquina Windows real, que não tenho); a topologia de rede real dos 10 usuários para avaliar o risco prático do rate limit por IP (B8); se os testes passam "de fábrica" na máquina Windows do Luiz com as dependências que ele já tem instaladas (meu ambiente é Linux, com fastapi/starlette recém-instalados — pode não bater com o que está lá); comportamento de PNCP/Outlook/e-mail reais (dependem de credenciais e rede externas que não tentei acessar); as 15 rotas restantes que aceitam `?consultor=` em `cmm.py`/`contratos.py`/`reservas.py` uma a uma (verifiquei o padrão em 2 delas e o mesmo padrão de código nas outras, mas não testei cada uma ao vivo); varredura completa de decisões de permissão no frontend sem confirmação no backend.

**O risco que ainda existe, mesmo depois desta verificação:** o P0-1 (consultor sem UF mapeada vê tudo) é o item de maior risco real e prático — afeta contas ativas, hoje, num sistema que já está em produção com dado comercial sensível entre 8 vendedores. O segundo maior risco não é um bug único, é estrutural: **a suíte de testes e o gate de segurança não são confiáveis no estado atual** (P1-1) — enquanto isso não for corrigido, qualquer regressão futura no RBAC pode passar despercebida exatamente pela ferramenta que deveria pegá-la. Antes de qualquer nova mudança no sistema, vale tirar um novo snapshot **fora** da pasta do projeto (`_snapshot_pre_fase` atual já deveria ter saído de dentro dela) para a próxima rodada de comparação ter uma base limpa.
