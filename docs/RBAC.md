# RBAC — Matriz de permissões (pilar 3)

> Papéis: **admin** · **supervisor** (vê tudo, sem gestão) · **consultor** (só o próprio setor).
> Ações: **C**riar · **L**er · **E**ditar · **X**excluir. `—` = sem acesso.
> Implementado em `web/backend/app/deps.py` (`get_current_user`, `require_admin`,
> `require_admin_ou_supervisor`, `escopo_usuario`) e aplicado em cada router.
> **Regra de ouro: rota nova sem permissão declarada = negada por padrão.**
> Verificação automática: `audit_gate.py` + `tests/test_rbac_rotas.py`.

## Matriz por módulo

| Recurso | Admin | Supervisor | Consultor |
|:--|:--:|:--:|:--:|
| **Auth** | | | |
| Login (POST /api/auth/login) | Público | Público | Público |
| Trocar própria senha | E | E | E |
| Usuários (CRUD) | C/L/E/X (não pode se autoexcluir nem excluir o último admin ativo) | — | — |
| **Escopo (dados por UF/cliente)** | | | |
| Contratos, vendas, reservas, CMM, relatório | Todo o país | Todo o país | Só o setor (fail-closed) |
| Títulos / inadimplência / observações | Todos | Todos | Só o setor (404 fora) |
| Unif. clientes, ajustes, nº pacientes | Todos | Todos | Só o setor |
| Mapa de consultores (/config/consultores/mapa) | Completo | Completo | Só o próprio |
| **Operações destrutivas / gerenciais** | | | |
| Importar contratos / vendas | C | — | — |
| Importar títulos / inadimplência / Outlook | C | C | — |
| Limpar títulos (limpar_outlook) | X | X | — |
| Marcar título pago / observação / e-mail de cobrança | C/E | C/E | C/E (só do setor) |
| Zerar banco / otimizar / config geral | X/E | — | — |
| Ajustes de estoque / pacientes (escrita) | C/E | — | — |
| CMM: editar info_contrato / recarregar cache | E | E | — |
| **PNCP / REME / Oportunidades / Prospecção** | | | |
| Varredura em lote (varrer) | C | C | C (só UFs do setor) |
| Busca pontual PNCP (/pncp/item) | C | C | — |
| Vigilância REME (cadastrar/remover órgão) | C/X | C/X | — |
| Importar produtos / monitorar molécula | C/E | C/E | — |
| Marcar lidas/lidos (oportunidades/prospecção) | E | E | E (só UFs do setor) |
| **Auditoria Outlook** (executar) | C | C | — |
| **Erros** (reportar) | C | C | C |
| **Health** | Público | Público | Público |

## Como o isolamento de setor funciona (consultor)

> **Atualizado em 11/08/2026** (correções da auditoria independente — ver
> `docs/VERIFICACAO.md` e `docs/arquitetura.md` §6).

1. O backend deriva o escopo do **token** (`escopo_usuario`): setor fixo do
   usuário; o `?consultor=` do front é **ignorado** para consultores.
2. UFs do setor vêm da tabela `consultores` (mapa) → filtro em memória
   (fail-closed: sem coluna utilizável, escopo vazio ou **setor não
   cadastrado no mapa** → **nenhum** dado). O caso "setor não cadastrado"
   antes devolvia acesso irrestrito por engano (achado P0-1, corrigido em
   `app/deps.py::get_user_ufs`).
3. Títulos: pertencimento pela **primeira palavra** do nome do consultor
   (ex.: setor "LUIZ" bate com "LUIZ VERGILIO ..."), não mais por prefixo de
   string — prefixo deixava "ANA" casar com "ANADIR" por coincidência de
   caracteres (achado P1-2, corrigido em `app/deps.py::aplicar_filtro_consultor`).
   Fora do setor → 404.
4. Escritas em títulos/inadimplência: 404 se o registro não for do setor.
5. PNCP/oportunidades/prospecção: `ufs_permitidas` no SQL do UPDATE/SELECT.
6. Quando o fail-closed do item 2 dispara e zera o resultado, a resposta JSON
   ganha um campo `aviso_escopo` (via `app/escopo_aviso.py` +
   `app/middleware_aviso_escopo.py`) e o front mostra um banner — sem isso, a
   tela "vazia por bloqueio de segurança" ficava indistinguível de "vazia
   porque não há dado mesmo".

## Deny by default

- `get_current_user` é a base de toda rota (exceto `/api/health` e login).
- Rotas destrutivas exigem `require_admin` ou `require_admin_ou_supervisor`.
- Swagger/Redoc desligados por padrão (`ENABLE_DOCS=1` para ativar local).
- O `audit_gate.py` reprova se qualquer rota nova aparecer sem auth.
