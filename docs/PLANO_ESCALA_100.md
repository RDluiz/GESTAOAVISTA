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
