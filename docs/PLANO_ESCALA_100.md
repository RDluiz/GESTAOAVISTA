# Plano — Escala para 100 usuários (itens 2, 3, 4 e 5)

> Aberto em 06/10/2026. Executor: Claude (sessão Cowork), a pedido do Luiz.
> Fora de escopo agora: troca do SQLite por PostgreSQL (item 1).
> Ordem: 5 → 4 → 2 → 3. Um commit por etapa, `pytest -q` + `audit_gate.py` ao fim de cada uma.

## Regra geral
Nada muda o comportamento no PC do Luiz sem ele ligar. O que depende de
infraestrutura nova (agendador separado, Redis) entra atrás de variável de
ambiente, desligada por padrão.

## Etapa 5 — Usuários, consultores e UFs pelo banco

**O que o código mostrou (06/10/2026):** o mapa consultor → UF JÁ está no banco
(tabela `consultores` do `dados.db`, editável em Configurações). O `config.json`
é só reserva. O que falta para administrar 100 contas:

| # | Defeito encontrado | Evidência | Correção |
|---|---|---|---|
| 5.1 | Consultor sem setor enxerga o país inteiro | `deps.get_user_setor` devolve None → `get_user_ufs` devolve None = irrestrito. A tela de usuários oferece "— Sem restrição —" para consultor. | Consultor sem setor = fail-closed. Criar/editar consultor exige setor cadastrado. |
| 5.2 | O boot reescreve papel/setor/e-mail de 9 contas | `models/user.py::_SEED_ANTIGO` + `_marcar_se_senha_antiga` fazem UPDATE a cada inicialização. Qualquer edição do admin é desfeita no próximo boot. | Seed antigo só marca troca de senha; não sobrescreve mais nada. |
| 5.3 | DEBORAH está com setor órfão | `users.setor='DEBORAH'`, mas `consultores` tem KARINE no lugar (RJ, ES, MG). Hoje ela não vê nada (fail-closed) e o boot recoloca DEBORAH a cada reinício (5.2). | Tela passa a sinalizar "setor sem cadastro". Decisão do Luiz: desativar ou mover. |
| 5.4 | Não existe edição de usuário | Só há criar e excluir (`routers/auth.py`). | `PUT /auth/users/{id}` (e-mail, papel, setor, ativo) e `POST /auth/users/{id}/redefinir-senha`. Travas: não se autodesativar/rebaixar; não tirar o último admin ativo. |
| 5.5 | Consultor desativado continua dando escopo | `listar_consultores` traz ativos e inativos; o mapa não olha `ativo`. | Escopo só de consultor ativo. |
| 5.6 | Reserva fixa no código com nomes antigos | `app/mapa.py::_FALLBACK` (DEBORAH, JAMILLE). | Escopo de acesso nunca vem de reserva fixa: sem banco, fail-closed. |
| 5.7 | `contratos_service` usa o mapa congelado do `config.json` | `services/contratos_service.py:419` | Ler da tabela `consultores`. |

## Etapa 4 — Escopo antes da cópia (e filtro no SQL onde a leitura é direta)

**O que o código mostrou:** Contratos, Reservas e CMM mantêm a tabela inteira em
cache na memória e fazem `.copy()` da base inteira a cada requisição, para só
depois filtrar a UF no pandas. Medido no `dados.db` de 06/10/2026:

| Tabela | Base inteira | Fatia LUIZ (5 UFs) | Fatia ALYNE (SP) |
|---|---|---|---|
| contratos | 60,9 MB (32.377 linhas) | 4,3 MB | 18,5 MB |
| cache_reservas | 38,8 MB (12.959) | 1,9 MB | 10,9 MB |
| vendas | 40,3 MB (27.680) | 2,2 MB | 12,9 MB |

Trocar o cache por SQL puro pioraria a busca livre (que depende do cache em
memória). A correção certa é **aplicar o escopo do usuário ANTES da cópia**:
consultor recebe só a fatia dele (3 a 14 vezes menos memória por requisição);
admin segue com a base inteira. Onde a tela lê o banco direto a cada chamada
(badges), o filtro de UF vai para o `WHERE`. Garantia: teste de equivalência —
o resultado com escopo antecipado é idêntico ao de hoje.

## Etapa 2 — Agendador separado

- `AGENDADOR_EXTERNO=1` no `.env` → a API deixa de disparar as rotinas diárias.
  Sem a variável, nada muda.
- `web/backend/agendador.py`: processo próprio, roda as rotinas num horário fixo
  (`HORA_ROTINAS`, padrão 06:00) e confere a cada 10 min.
- Trava no banco (`app_meta`) por rotina: duas cópias da API ou API + agendador
  nunca rodam a mesma varredura ao mesmo tempo. Varredura manual recusa (409)
  enquanto a automática estiver rodando no agendador.
- Corrige de quebra: hoje a varredura só roda quando o backend é reiniciado.

## Etapa 3 — Cache e limite prontos para vários processos

- "Versão dos dados" no `app_meta`: importação/varredura incrementa; cada
  processo confere (no máximo a cada 5 s) e limpa o próprio cache. Funciona já,
  sem Redis.
- `REDIS_URL` opcional: com ela, o limite de login passa a ser compartilhado
  (slowapi `storage_uri`). Sem ela, segue em memória como hoje.

---

## Resultado (06/10/2026)

| Etapa | Commit | Testes novos |
|---|---|---|
| 5 — usuários/escopo | `07786f8` | `tests/test_escopo_usuarios.py` |
| 4 — escopo antes da cópia | `d91005c` | `tests/test_escopo_antes_da_copia.py` |
| 2 — agendador + trava | `b39efcd` | `tests/test_agendador.py` |
| 3 — versão dos dados / Redis | `fcb5b3c` | `tests/test_versao_dados.py` |

Suíte: 935 → 987 passando. `audit_gate.py` aprovado ao fim de cada etapa.

**Etapa 4, medido no dado real** (pico de memória por requisição, tracemalloc):
contratos 16 → 5,5 MB; reservas 3,6 → 2,2 MB (LUIZ); CMM vigentes 21,6 → 3,8 MB
(LUIZ), 845 → 95 ms. Equivalência: 15 rotas × admin/LUIZ/ALYNE/ROBERTA com
resposta idêntica byte a byte ao comportamento anterior.

**Achados que viraram correção no caminho (não estavam no plano):**
- `GET /api/contratos/{n}/vendas` não olhava o escopo — qualquer consultor via
  as vendas de qualquer contrato pelo número.
- chips de contratos (via agregado) com `if user_ufs:` — consultor com lista de
  UFs vazia via os totais do país.
- `saldo_produto` sem coluna de UF não filtrava.
- `database.get_read_connection`: `threading.local` da classe; duas instâncias
  na mesma thread liam o mesmo banco.

## Como ligar no PC (nada muda até você ligar)

1. Reinicie o backend para carregar o código novo (tela de usuários nova).
2. Para usar o agendador: no `.env`, `AGENDADOR_EXTERNO=1` (e, se quiser,
   `HORA_ROTINAS=6`); reinicie o backend e abra `web/iniciar_agendador.bat`
   numa janela própria, como a do backend.
3. Sem o passo 2, a API continua disparando as rotinas no boot, como antes.

## Pendências / decisões do Luiz

- **DEBORAH**: conta com setor DEBORAH, que não existe mais em Configurações
  (RJ/ES/MG é da KARINE). Hoje bloqueada. Desativar ou mover — pela tela de
  usuários (agora tem "Editar").
- **Backup ignora `ONCOPROD_DB`**: `backup_auto.py` copia o `dados.db` da raiz
  do projeto. No PC é o mesmo arquivo; num servidor com o banco em outro
  caminho, o backup copiaria o arquivo errado. Corrigir antes de ir para o
  servidor.
- **Atrás de proxy** (CORRIGIDO em 07/12/2026, Fase 3B): a API sobe com
  `--no-proxy-headers` e o IP real do limite de login vem só de
  `PROXY_CONFIAVEL` no `.env` (`cloudflare` lê o CF-Connecting-IP; o
  X-Forwarded-For nunca é lido). Um Nginx na frente pediria um modo novo
  ali, com o Nginx sobrescrevendo o cabeçalho que o app passar a ler.
- A tela do PNCP/Oportunidades recebe `em_outro_processo` no status, mas ainda
  não mostra um selo próprio — a `mensagem` já diz "Varredura em andamento no
  agendador".
- Lixo de teste movido para `_to_delete/backup_teste_06-10/` (um teste de boot
  disparou o backup real por 3 s: zip vazio + cópia parcial). Apagar do Windows.
