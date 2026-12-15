# Catálogo de módulos e feature flags (pilar 7 — versão mínima)

> **Aviso de overengineering (10/08/2026):** o sistema é pequeno e de uma
> empresa. NÃO construímos plataforma de plugin. A fronteira de módulo é o
> router do FastAPI + uma flag de ambiente que o desliga sem derrubar o resto.
> Quando houver multi-cliente, flags viram dados por tenant no banco.

## Módulos

| Módulo | Routers (prefixo /api/) | Flag | Padrão |
|:--|:--|:--|:--:|
| auth | auth | — (núcleo) | sempre |
| contratos | contratos | — (núcleo) | sempre |
| vendas | vendas, importar | — (núcleo) | sempre |
| relatorio | relatorio | — (núcleo) | sempre |
| cmm | cmm | — (núcleo) | sempre |
| reservas | reservas | — (núcleo) | sempre |
| titulos | titulos | — (núcleo) | sempre |
| clientes_unificados | clientes_unificados | — (núcleo) | sempre |
| ajustes | ajustes | — (núcleo) | sempre |
| config | config, meta | — (núcleo) | sempre |
| badges | badges | — (núcleo) | sempre |
| auditoria_valores | rotina `auditoria_valores` (15/12/2026; só leitura: conta inconsistências dos valores, compara com `docs/historico/auditoria_valores_linha_de_base.json`, grava `logs/auditoria_valores_AAAAMMDD.txt` e mostra o alerta no `/api/health` do admin) | — (núcleo) | sempre |
| **pncp** | pncp | `MODULO_PNCP` | 1 |
| **oportunidades** | oportunidades, produtos | `MODULO_OPORTUNIDADES` | 1 |
| **prospeccao** | prospeccao | `MODULO_PROSPECCAO` | 1 |
| **reme** | reme, pca | `MODULO_REME` | 1 |
| **auditoria** | auditoria | `MODULO_AUDITORIA` | 1 |
| **kpi** | kpi (planilha KPI DE PROCESSOS DIÁRIO + rotina `kpi_processos`) | `MODULO_KPI` | 1 |
| **mercado** | mercado (dados abertos PB e CE; rotina `dados_publicos`) | `MODULO_MERCADO` | 1 |
| **moleculas** | moleculas (ficha da molécula: marcas, onde vendemos, laboratórios, concorrência, preço, próximas compras — só leitura) | `MODULO_MOLECULAS` | 1 |
| **erros** | erros | — (nunca desliga) | sempre |

## Como desligar um módulo

No `.env`:

```
MODULO_PNCP=0
```

Efeitos:
- Os routers do módulo somem da API (404 nas chamadas).
- As varreduras automáticas daquele módulo não sobem no boot.
- O restante do sistema (núcleo) continua funcionando.
- O front: as telas do módulo desligado mostram erro de carga (o padrão
  `.catch` das páginas) — sem derrubar o layout.

## Regras de fronteira

- Módulo novo = router novo + entrada no `app/flags.py` + linha neste catálogo.
- Módulos de núcleo não podem importar módulos desligáveis (ex.: contratos não
  deve importar pncp no topo). Serviços compartilhados moram em `services/`.
- Teste rápido de que desligar não derruba: `MODULO_PNCP=0 python -m pytest tests/ -q`
  e `MODULO_PNCP=0 python -c "from app.main import app; print(len(app.routes))"`.
