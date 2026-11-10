"""
Carga do catálogo CATMAT — classe 6505 (Onda 3, T3.1).

USO (na máquina do Luiz, que é a única com rede para a API federal):

    REM 1) cópia, para experimentar sem risco
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t3.db"
    python scripts/medicoes/carregar_catmat.py "C:\\Users\\PICHAU\\t3.db" --ativar

    REM 2) no banco real, depois de conferir o resumo acima
    python scripts/medicoes/carregar_catmat.py "C:\\Users\\PICHAU\\PROJETO APP\\RESERVA_WEB\\dados.db" --producao --ativar

Flags:
    --ativar        liga o kill-switch (R6) só para ESTA execução, via
                    variável de ambiente. Sem ele — e sem a chave
                    `catmat_carga_ativa` em app_meta — a carga recusa.
    --limite N      no máximo N páginas por endpoint (controle de custo,
                    R7). **Torna a carga PARCIAL**: ela deixa de marcar
                    ausência, porque não olhou a classe inteira.
    --ativo         só itens/PDMs com status ativo (6.736 dos 12.372).
                    Também torna a carga PARCIAL, pelo mesmo motivo.
    --producao      autoriza rodar contra o `dados.db` real.
    --classe N      outra classe do catálogo (padrão 6505).

CUSTO: 12.372 itens + 1.892 PDMs a 500/página = 25 + 4 = **29 requisições**
(medido em 02/09/2026). O teto da R7 é ~50.

A migração das tabelas é do `init_db` (R5) — este script nunca roda DDL.
"""
import os
import sys

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) < 2:
    print("uso: python scripts/medicoes/carregar_catmat.py C:\\caminho\\absoluto\\do\\banco.db"
          " [--ativar] [--limite N] [--ativo] [--producao] [--classe N]")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)

ARGS = sys.argv[2:]
PRODUCAO = "--producao" in ARGS
SO_ATIVOS = "--ativo" in ARGS
ATIVAR = "--ativar" in ARGS


def _valor(flag, padrao=None, tipo=int):
    if flag in ARGS:
        i = ARGS.index(flag)
        if i + 1 < len(ARGS):
            return tipo(ARGS[i + 1])
    return padrao


LIMITE = _valor("--limite")
CLASSE = _valor("--classe", 6505)

if os.path.basename(CAMINHO).lower() == "dados.db" and not PRODUCAO:
    print("RECUSADO: este é o banco de PRODUÇÃO. Use --producao se for "
          "mesmo a intenção, e prefira rodar antes numa cópia.")
    sys.exit(2)

os.environ["ONCOPROD_DB"] = CAMINHO
if ATIVAR:
    os.environ["CATMAT_CARGA_ATIVA"] = "1"

import database                                      # noqa: E402
from services import catmat_service as cat           # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != pedido '{CAMINHO}'.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")

if not cat.carga_ativa(db):
    print("RECUSADO: kill-switch desligado. Use --ativar, ou grave "
          f"'{cat.META_CATMAT_ATIVO}' = '1' em app_meta.")
    sys.exit(2)


def _contagens():
    conn = db.get_connection()
    try:
        def q(sql):
            return conn.execute(sql).fetchone()[0]
        return {
            "itens": q("SELECT COUNT(*) FROM catmat_itens"),
            "itens_ausentes": q("SELECT COUNT(*) FROM catmat_itens "
                                "WHERE ausente_em IS NOT NULL"),
            "pdms": q("SELECT COUNT(*) FROM catmat_pdm"),
            "pdms_ausentes": q("SELECT COUNT(*) FROM catmat_pdm "
                               "WHERE ausente_em IS NOT NULL"),
        }
    finally:
        conn.close()


antes = _contagens()
print(f"ANTES : itens={antes['itens']} (ausentes {antes['itens_ausentes']}) | "
      f"pdms={antes['pdms']} (ausentes {antes['pdms_ausentes']})")
print(f"carga: classe={CLASSE} limite={LIMITE} somente_ativos={SO_ATIVOS}")

r = cat.carregar_catmat(db, classe=CLASSE, limite=LIMITE,
                        somente_ativos=SO_ATIVOS)
if not r.get("ok"):
    print(f"FALHOU: {r.get('motivo')}")
    sys.exit(1)

depois = _contagens()
print()
print(f"itens: recebidos={r['itens']['recebidos']} novos={r['itens']['novos']} "
      f"truncado={r['truncado_itens']} integra={r['integra_itens']} "
      f"marcados_ausentes={r['ausentes_itens']}")
print(f"pdms : recebidos={r['pdms']['recebidos']} novos={r['pdms']['novos']} "
      f"truncado={r['truncado_pdms']} integra={r['integra_pdms']} "
      f"marcados_ausentes={r['ausentes_pdms']}")
print(f"DEPOIS: itens={depois['itens']} (ausentes {depois['itens_ausentes']}) | "
      f"pdms={depois['pdms']} (ausentes {depois['pdms_ausentes']})")

# A contagem da fonte OSCILA entre chamadas (12.372 e 12.359 com segundos de
# diferença, medido em 02/09/2026). Por isso o aceite é por ordem de
# grandeza e não por igualdade — asserção exata aqui daria falso alarme.
if not r["escopo_completo"]:
    print("\nNOTA: carga PARCIAL (--limite e/ou --ativo). Ela não marcou "
          "nenhuma ausência, de propósito: não varreu a classe inteira.")
elif r["truncado_itens"] or r["truncado_pdms"]:
    print("\nATENÇÃO: a coleta veio TRUNCADA. Nenhuma ausência foi marcada. "
          "Rode de novo antes de confiar nas contagens.")
else:
    esperado_itens = 12372
    desvio = abs(depois["itens"] - esperado_itens) / esperado_itens
    print(f"\nintegridade: {depois['itens']} itens "
          f"({desvio*100:.1f}% de desvio dos 12.372 medidos em 02/09/2026)")
    if desvio > 0.10:
        print("ATENÇÃO: desvio acima de 10% do volume conhecido. "
              "Confira antes de usar o catálogo na medição.")
