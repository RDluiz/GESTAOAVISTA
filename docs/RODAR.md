# Como rodar e validar o app (validação manual da UI)

Guia para subir o app e conferir na tela as mudanças das abas PNCP,
Oportunidades e Prospecção (onda de leitura de 08/09/2026). A validação por
browser é manual — são 2 minutos de clique.

## Subir o app

```bash
# Terminal 1 — backend FastAPI (porta 8000)
cd web/backend
python -m uvicorn app.main:app --port 8000 --host 127.0.0.1

# Terminal 2 — frontend React/Vite (porta 5174, proxy /api -> 8000)
cd web/frontend
npm run dev
```

Acesse **http://localhost:5174** e faça login.

> Para testar a API sem a UI (curl), gere um token com o MESMO mecanismo do
> login — **sem imprimir o token em lugar nenhum** (use na mesma chamada):
> `cd web/backend && python -c "from app.security import create_access_token; print(create_access_token({'sub': '<usuario>'}))"`
> e passe `Authorization: Bearer <token>`. O token expira em ~60 min.
> **Usuários de teste:** `admin` (vê tudo) ou um consultor do mapa
> (ex.: `ALYNE` → só SP) para exercer o isolamento por UF.

## Checklist de validação da UI (abas alteradas)

### Aba Prospecção (Contratos → Prospecção)
1. **Visão "por órgão" (a que abre por padrão)** com um princípio ativo
   (ex.: DENOSUMABE). Clicar cada chip de estágio e conferir que a coluna
   ESTAGIO da tabela mostra o estágio clicado (o filtro é do servidor).
2. **Chip cujo estágio não tem órgão** (ex.: "Contrato vigente" em
   DENOSUMABE): tabela vazia e **NENHUMA faixa âmbar**. (Antes do F1-BUG a
   tela dizia "Mostrando 0 de 364" — esse texto não pode voltar.)
3. **Alternar** para "documento a documento" **com o chip ativo**: o filtro
   é preservado e as contagens continuam coerentes.
4. **Baixar o limite para 10** (campo "Limite" ao lado do Filtrar): a faixa
   âmbar "Mostrando X de Y" volta com os números certos (ex.: Homologado em
   DENOSUMABE → 159 total, 10 exibidos).
5. Cartões do topo batem com a tabela (mesmos filtros).

### Aba Oportunidades (Contratos → Oportunidades)
6. Confirmar que aparecem **órgãos onde ainda não vendemos** (coluna
   RELAÇÃO = "novo órgão") — a ordenação é por urgência, não por carteira.
7. Campo "Limite" + faixa âmbar de truncamento (total 6.965 hoje).
8. Buscar um **lote** no campo princípio ativo (ex.:
   `PEMBROLIZUMABE, ELTROMBOPAGUE`) — volta das duas moléculas.

### Aba PNCP (Contratos → PNCP)
9. Campo **"Empresa / Fornecedor"**: digitar `ONCOPROD` (ou um CNPJ) e
   Filtrar — a listagem mostra só os cruzamentos onde ela é a vencedora.

## Notas de operação (importantes)

- **Commit `e067c91`** mistura a onda de leitura D1–D4 do service de
  Oportunidades com a **Frente 2** (correção do `DATE('now')` UTC + margem
  do DELETE). Está documentado na mensagem — **reverter `e067c91` reverteria
  também a proteção do DELETE** que apaga oportunidades à noite.
- **`DATE('now')` em `pncp_service.py:842/862/867`** (seleção de alvos da
  varredura) segue **aberto**, aguardando decisão — não mexer sem o Luiz.
- **Isolamento por UF**: a regra mora em `_where_prospeccao`/
  `_where_oportunidades` via `ufs_permitidas` (derivado do setor do usuário
  no mapa de consultores). Os testes `tests/test_isolamento.py` cobrem os
  caminhos novos com `estagio`/`por_orgao` e incluem teste de mutação.
