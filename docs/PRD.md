# PRD — GESTÃO A VISTA (Oncoprod)

> Documento de engenharia reversa do que **existe hoje** (não do que se gostaria).
> Data do levantamento: 10/08/2026. Fonte: leitura do código (`web/backend`, `web/frontend`, `services/`, `database.py`) + entrevista das planilhas de origem e do histórico de incidentes documentado nos comentários.
> Tudo aqui é verificável no código ou no banco.

---

## 1. Objetivo do produto

**GESTÃO A VISTA** é a ferramenta interna da **Oncoprod** (distribuidora de medicamentos oncológicos) que centraliza, em uma única tela, a operação comercial de vendas a órgãos públicos:

- consolida **vendas (notas fiscais)**, **contratos**, **reservas** e **títulos em aberto/inadimplência**;
- **monitora licitações públicas** no PNCP (Portal Nacional de Contratações Públicas) para achar oportunidades por princípio ativo e órgão;
- alimenta a **prospecção** (PCA, REME, oportunidades em aberto) e o **relatório de cobrança/inadimplência**;
- automatiza tarefas que hoje seriam manuais no **Outlook** e no **MobileLink** (Onco+).

É **ferramenta interna de apoio à decisão comercial** — não é sistema transacional de ERP. Não há venda processada por ele, não há emissão de nota, não há estoque físico contábil.

### Dados de referência (medidos em 04/08/2026)
| | |
|:--|:--|
| Vendas | 65.692 |
| Contratos | 31.500 |
| Reservas | 11.021 |
| Títulos | 2.159 |
| Banco | SQLite `dados.db` (~98 MB), mais `web_users.db` para usuários web |
| Usuários web | 10 cadastrados (1 admin, 1 supervisor, 8 consultores) |

---

## 2. Personas

### 2.1 Consultor comercial (8 pessoas)
Vê **apenas o seu setor**: as UFs que lhe foram atribuídas (ex.: LUIZ → PB/RN/CE/PI/MA) e seus clientes exclusivos. Usa o sistema para:
- acompanhar contratos, vendas e reservas da região;
- consultar títulos em aberto e inadimplência dos seus clientes;
- disparar varreduras no PNCP para as suas UFs e prospectar novos negócios;
- gerar relatórios de reservas e cobrança (e-mail para o cliente, via Outlook).

### 2.2 Supervisor (1 pessoa — Edir)
Vê **todas as UFs e todos os consultores** (papel `supervisor` = acesso irrestrito na prática, igual ao admin para leitura). Não tem poder administrativo hoje (a função `require_admin_ou_supervisor` existe no código mas **nenhuma rota a usa**).

### 2.3 Administrador (1 pessoa — Luiz)
Acesso total + **gestão do sistema**: criar/excluir usuários, renomear consultores, ajustar mapa de UFs/clientes por consultor, importar planilhas, reindexar FTS, zerar banco, configurar e-mail/auditoria.

### 2.4 (Não-persona) Cliente externo
Não acessa o sistema. Recebe e-mails de cobrança gerados por ele.

---

## 3. Regras de negócio (as que existem hoje)

### 3.1 Escopo por consultor
- Cada consultor tem **UFs** e **clientes exclusivos** (fonte da verdade: tabela `consultores` no `dados.db`; fallback `config.json` → `config/settings.MAPA_CONSULTORES` → `app/mapa._FALLBACK`).
- Regra de exclusividade (em `app/filtros.py`):
  1. linha pertence ao consultor se **UF ∈ suas UFs** **E** cliente **não** está alocado a outro consultor;
  2. **ou** cliente ∈ seus clientes específicos.
- Admin/supervisor não têm setor → veem tudo.
- Títulos não têm UF: o escopo é pelo **nome do consultor** (coluna `consultor`/`representante`), comparado por **prefixo** com o setor do usuário ("LUIZ VERGILIO…" casa com setor "LUIZ").

### 3.2 Importação de vendas
- Layouts aceitos: ADM e MobileLink (detecção automática de colunas).
- **Dedup por hash** (`hash_registro`, MD5 da fórmula canônica em `services/utils.hash_venda`, versão rastreada em `app_meta`); `INSERT OR IGNORE`.
- Planilha de contratos é **recusada** na importação de vendas (proteção contra mistura de arquivos).
- Importação via MobileLink pede **usuário/senha do sistema Onco+** (credenciais de terceiros) — hoje enviadas no corpo do POST `/api/vendas/importar_mobilelink`.

### 3.3 Reservas
- Importadas de planilha ou do Outlook (anexos de e-mail da pasta "Relatórios").
- **Dedup/colapso** por identidade de reserva (lista branca de ~13 colunas); colapso mantém a ocorrência mais recente.
- Cruzamento com contratos e vendas gera o relatório de reservas (tela "Relatórios").

### 3.4 Títulos e inadimplência
- Títulos importados do "Job Diário" (CSV/Excel) e planilha de inadimplência mensal.
- **Baixa automática**: propagação inequívoca de pagamento para título; divergência de valor gera reclassificação; reversão por planilha.
- Painel de risco de 90 dias com zonas (verde/amarelo/vermelho).
- Cobrança: gera template de e-mail e abre o Outlook (rascunho) — não envia automaticamente.

### 3.5 PNCP e prospecção
- Varre o PNCP por **princípio ativo** (molécula, sem sal — tabela `produtos_prioritarios`) × **CNPJ de órgão**.
- Cruzamento PNCP × contratos: acha editais onde um concorrente nos sucedeu (perda) ou órgão comprando a molécula.
- Status de cada item do cruzamento (olho da aba Contratos), em ordem de relevância — **atualizado em 09/11/2026**:

  | Status | Cor | Significa |
  |---|---|---|
  | `ABERTO` | 🔵 | proposta ainda aberta — dá para disputar; vence qualquer outro |
  | `CONCORRENTE` / `NOSSO` | 🔴 / 🟢 | fornecedor declarado (CNPJ manda; nome só sem CNPJ) — mesmo que a situação do item diga "Fracassado" |
  | `SEM_VENCEDOR` | 🟠 | proposta encerrada, sem fornecedor e situação do item `Fracassado`, `Deserto` ou `Anulado/Revogado/Cancelado` — ninguém venceu, relançamento provável. Medido em 09/11/2026: 1.959 das 4.443 linhas antes INDEFINIDO (44%) |
  | `INDEFINIDO` | 🟡 | proposta encerrada e resultado ainda não divulgado (`Em andamento`, `Homologado` sem resultado) — ainda pode sair vencedor |
  | `SEM_REGISTRO` | 🟡 | par varrido e nada encontrado no PNCP (não é falta de coleta) |
  | `SEM_ITENS` | ⚪ | achado sem itens legíveis |

  No olho de uma linha de contrato, **pendente prevalece**: o par só fica 🟠 quando todo achado posterior é `SEM_VENCEDOR`; um `INDEFINIDO` no meio mantém 🟡. A situação vem de `situacaoCompraItemNome` do item (coluna `pncp_cruzamentos.situacao_item`); o passado foi corrigido offline por `scripts/backfill_situacao_item.py` a partir do cache de itens.
- Oportunidades: editais com status "recebendo proposta".
- REME (Relação Municipal/Estadual de Medicamentos) e PCA (Planos de Contratação Anual): classificam responsabilidade de compra (1A/1B/2/SES) e antecipam compras planejadas.
- Varreduras rodam em **threads em background** (com cancelamento cooperativo) e uma vez por dia no boot do servidor.

### 3.6 Segurança que existe hoje
> **Atualizado em 11/08/2026** (verificação independente pós-fases 1-3 —
> `docs/VERIFICACAO.md` tem a evidência item a item). Estado ATUAL, não
> histórico.

- Autenticação: JWT (HS256, expira em 60 min) + bcrypt. Login com rate limit de 5/min **por IP** (slowapi).
- Papéis: `admin`, `supervisor`, `consultor` + `setor`.
- Filtro de escopo por UF/consultor aplicado **em memória (pandas)**, em **todas as 145 rotas** (verificado por introspecção real, não só pela documentação — ver `docs/VERIFICACAO.md`, item 1.4). O escopo é derivado do **token** (`app/deps.py::escopo_usuario`), não do parâmetro `?consultor=` do front — um consultor forjando esse parâmetro via DevTools não amplia o próprio escopo.
- As 15 rotas destrutivas (import em massa, apagar títulos/vendas, etc.) exigem `require_admin`/`require_admin_ou_supervisor`.
- Banco de usuários **separado** (`web_users.db`) do banco operacional.
- Quando o filtro de escopo trava por segurança (fail-closed — coluna ausente, setor sem UFs cadastradas), a resposta JSON vem com um campo `aviso_escopo` e o front mostra um banner — evita o consultor achar que "não tem dado" quando na verdade o sistema bloqueou por não conseguir aplicar o escopo dele com segurança (ver `docs/arquitetura.md`, item 10 das dívidas de arquitetura).

---

## 4. Fluxos principais

### 4.1 Acesso e uso diário (login → consulta)
1. Usuário faz login (`POST /api/auth/login`) → recebe JWT + role + setor.
2. Front guarda token e usuário no **localStorage** e anexa `Authorization: Bearer` em cada chamada.
3. Front envia `?consultor=X&uf=Y` como parâmetro (usado só para consultores admin/supervisor escolherem QUEM olhar, ou para um consultor restringir ainda mais a própria visão); **o backend deriva o escopo real do TOKEN**, não confia nesse parâmetro para um consultor ampliar o que vê (ver seção 3.6).
4. Admin/supervisor selecionam o consultor (modal) — a escolha também viaja como parâmetro.

### 4.2 Importação de vendas (Onco+ / MobileLink)
1. Admin importa arquivo (upload xlsx/csv) ou aciona `POST /api/vendas/importar_mobilelink` com credenciais do MobileLink (SSE de progresso).
2. Backend detecta layout, normaliza, calcula hash, `INSERT OR IGNORE`.
3. Endpoints de leitura consultam as agregações (`agg_vendas_mensal`) ou a tabela direta.

### 4.3 Monitoramento PNCP (diário)
1. No boot do servidor, thread dispara varredura diária (PNCP + oportunidades).
2. Varre UFs permitidas do usuário; grava `pncp_cruzamentos`, `pncp_oportunidades`, `pncp_prospeccao`, `pncp_vigilancia`.
3. Front mostra "novidades" (sino, contagem a cada 5 min) e selos por órgão/molécula.

### 4.4 Cobrança / inadimplência
1. Consultor abre títulos/inadimplência do setor; painel de risco.
2. Gera template de cobrança; abre rascunho no Outlook.
3. Marca pagos (batch) — hoje sem checagem de setor no servidor.

---

## 5. Fora de escopo (hoje)

- **Venda transacional / emissão de nota / estoque físico** (o sistema acompanha, não emite).
- **Autenticação integrada ao AD** da Oncoprod (lacuna conhecida — os usuários são cadastrados manualmente no `web_users.db`).
- **Porta aberta para a internet**: a API escuta só em `127.0.0.1`; quem está fora entra pelo Cloudflare Tunnel + Access apontando para `http://127.0.0.1:8000` (decisão de 07/12/2026; Tailscale como alternativa).
- **Microsoft Graph**: `email_adapter.py` tem o esqueleto (GraphApiAdapter), mas `iter_messages` lança `NotImplementedError` — integração futura não usada.
- **Multi-cliente/tenancy**: não existe; é ferramenta de uma empresa.
- **Dado pessoal de paciente**: o sistema **não importa** CPF/médico/CRM/e-mail/telefone das planilhas de origem (15 colunas de dado pessoal ficam de fora); grava apenas pessoa jurídica (CNPJ de órgão, nome de hospital) e `qtd_pacientes` agregado por contrato.

---

## 6. Lacunas conhecidas (risco de produto — detalhes de segurança no docs/DIAGNOSTICO.md e docs/VERIFICACAO.md)

> **Atualizado em 11/08/2026.** Os itens 1-4 abaixo foram o estado de
> ENTRADA das fases 1-3 (10/08) e estão marcados `[RESOLVIDO]` — cada um
> foi reverificado de forma independente em 11/08 (não só lido na
> documentação da entrega; testado com requisição real). Itens sem
> marcação seguem em aberto.

1. `[RESOLVIDO em 10-11/08/2026]` ~~Escopo inconsistente: ~metade das rotas aplica o filtro por UF/consultor; a outra metade é global~~ — hoje as 145 rotas aplicam escopo (verificado por introspecção real de `app.routes`, não só pela documentação da entrega — ver `docs/VERIFICACAO.md` item 1.4).
2. `[RESOLVIDO em 10/08/2026]` ~~Confiança no cliente: o escopo é derivado de parâmetro enviado pelo front (`?consultor=`), forjável via DevTools~~ — `app/deps.py::escopo_usuario` ignora o parâmetro para role=consultor; testado ao vivo forjando `?consultor=` em 3 telas diferentes.
3. `[RESOLVIDO em 10/08/2026]` ~~Operações destrutivas sem admin~~ — as 15 rotas destrutivas do catálogo exigem `require_admin`/`require_admin_ou_supervisor`; testado ao vivo (consultor → 403).
4. `[RESOLVIDO em 10/08/2026, com ressalva]` ~~Credenciais padrão embutidas no código, com reset no boot~~ — o boot não redefine mais senha nenhuma, só sinaliza troca obrigatória (`deve_trocar_senha`). Ressalva: as duas senhas padrão antigas ainda existem como texto puro em `app/models/user.py` (usadas só para detectar quem ainda está com elas via hash, nunca para autenticar) — não é uma vulnerabilidade prática, mas o comentário do próprio arquivo que dizia "nenhuma senha padrão embutida" não era preciso.
5. **Sem trilha de auditoria de acesso** (quem viu/alterou o quê) — ainda em aberto.
6. `[ENCONTRADO E CORRIGIDO em 11/08/2026]` **Consultor com setor não cadastrado no mapa de UFs (`config.json`) enxergava o país inteiro** — afetava contas reais ativas (DEBORAH, JAMILLE). Corrigido em `app/deps.py::get_user_ufs` (fail-closed por padrão quando o setor não está mapeado). Ver `docs/VERIFICACAO.md`, achado P0-1.
7. `[ENCONTRADO E CORRIGIDO em 11/08/2026]` **Qualquer admin (exceto o usuário literalmente chamado "admin") conseguia se autoexcluir** via `DELETE /api/auth/users/{id}`. Corrigido em `app/routers/auth.py::delete_user` (bloqueia autoexclusão e exclusão do último admin ativo, por regra, não por nome).

*(Referências completas a arquivo:linha em `docs/DIAGNOSTICO.md` — estado de entrada — e `docs/VERIFICACAO.md` — verificação e correção pós-fase.)*
