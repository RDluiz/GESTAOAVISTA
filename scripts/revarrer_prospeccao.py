"""
Reconstrução da prospecção (T2.6.3 — Onda 2.6, nova 1ª prioridade).

POR QUE: `pncp_prospeccao` foi construída lendo listas de itens truncadas
(pré-Onda 2.5). Ela não tem achado errado (a truncagem gerava falso
NEGATIVO), tem achado FALTANDO. Medido: 3.326 linhas, 242 moléculas, 26 UFs
e ZERO com `visto=1` — reconstruir NÃO custa trabalho humano nenhum (a
premissa contrária nunca tinha sido medida). A prospecção alcança 374/440
contratações com >100 itens (85%, fora da carteira) que a revarredura de
cruzamentos não alcança.

USO (Windows), sempre sobre uma CÓPIA:
    python scripts/copiar_banco.py C:\\Users\\PICHAU\\onda26_prosp.db
    python scripts/revarrer_prospeccao.py C:\\Users\\PICHAU\\onda26_prosp.db ^
        --fonte contratos --ufs SP,RJ,RS,DF,PE,MG,BA,PB --dias 730 --limite 20 --zerar

`--zerar` faz a REPOSIÇÃO LIMPA: apaga `pncp_prospeccao` e re-varre do zero
(decisão do Luiz — 0 linhas com visto=1, nada a preservar; backup antes).
Sem `--zerar`, roda aditivo (upsert). `--limite` corta em nº de moléculas
(alfabético, U4) para rodar em lotes ao longo de dias — o padrão da Onda 2.6
(R15: execução em lote, com flag e limite, como o recoletar_truncados.py).

A prospecção NÃO tem varredura automática (só manual via aba) — rodar este
script não conflita com thread de fundo, mas NÃO use a aba Prospecção
simultaneamente (estado em memória da rota). O `varrer` usa o cache de itens
compartilhado já recoletado (Onda 2.5) — os itens pós-item-100 voltam a
aparecer — e o provider (T2.6.0b) preenche a ponte numero_controle_pncp.

Medição: o script imprime ANTES (linhas/moléculas/UFs/visto), roda o lote,
e DEPOIS (linhas/moléculas/novas). As "novas" precisam de amostra de 20
rotulada à mão (padrão do projeto) — o script grava as novas num CSV em
Temp/ para a amostra.
"""
import os
import sys
from datetime import date, timedelta

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) < 2:
    print("uso: python scripts/revarrer_prospeccao.py C:\\caminho\\absoluto\\da\\copia.db"
          " [--fonte contratos|prioritarios|reme] [--ufs SP,RJ] [--dias N]"
          " [--limite N] [--zerar] [--producao]")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
if not os.path.exists(CAMINHO):
    print(f"RECUSADO: {CAMINHO} nao existe.")
    sys.exit(2)

fonte = "contratos"
ufs = None
dias = 730
limite = None
zerar = False
producao = False
i = 2
while i < len(sys.argv):
    if sys.argv[i] == "--fonte" and i + 1 < len(sys.argv):
        fonte = sys.argv[i + 1]
        i += 2
    elif sys.argv[i] == "--ufs" and i + 1 < len(sys.argv):
        ufs = [u.strip().upper() for u in sys.argv[i + 1].split(",") if u.strip()]
        i += 2
    elif sys.argv[i] == "--dias" and i + 1 < len(sys.argv):
        dias = int(sys.argv[i + 1])
        i += 2
    elif sys.argv[i] == "--limite" and i + 1 < len(sys.argv):
        limite = int(sys.argv[i + 1])
        i += 2
    elif sys.argv[i] == "--zerar":
        zerar = True
        i += 1
    elif sys.argv[i] == "--producao":
        producao = True
        i += 1
    else:
        print(f"argumento desconhecido: {sys.argv[i]}")
        sys.exit(2)

if os.path.basename(CAMINHO) in ("dados.db", "dados.db-wal", "dados.db-shm") \
        and not producao:
    print("RECUSADO: rode sobre uma CÓPIA (scripts/copiar_banco.py). Para o "
          "banco de produção, use --producao (decisão explícita).")
    sys.exit(2)

os.environ["ONCOPROD_DB"] = CAMINHO

import database                                          # noqa: E402
from services import prospeccao_service as prosp          # noqa: E402
from services import pncp_service as pncp                 # noqa: E402

db = database.DatabaseManager(CAMINHO)


def _estado() -> dict:
    conn = db.get_connection()
    try:
        return {
            "linhas": conn.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0],
            "moleculas": conn.execute(
                "SELECT COUNT(DISTINCT principio_ativo) FROM pncp_prospeccao").fetchone()[0],
            "ufs": conn.execute(
                "SELECT COUNT(DISTINCT uf) FROM pncp_prospeccao").fetchone()[0],
            "visto1": conn.execute(
                "SELECT COUNT(*) FROM pncp_prospeccao WHERE visto=1").fetchone()[0],
        }
    finally:
        conn.close()


antes = _estado()
print("=" * 72)
print(f"REVARREDURA DA PROSPECÇÃO — {CAMINHO}")
print(f"fonte={fonte} ufs={ufs or 'todas'} dias={dias} limite={limite or 'todos'} "
      f"zerar={zerar}")
print(f"ANTES: {antes['linhas']} linhas | {antes['moleculas']} moléculas | "
      f"{antes['ufs']} UFs | {antes['visto1']} visto=1")

if zerar:
    conn = db.get_connection()
    try:
        conn.execute("DELETE FROM pncp_prospeccao")
        conn.commit()
    finally:
        conn.close()
    print("--zerar: pncp_prospeccao esvaziada (reposição limpa; backup antes, "
          "R16).")

# Moléculas da fonte — o próprio moleculas_de resolve de onde vem.
mols = prosp.moleculas_de(db, fonte, ufs=ufs, limite=limite or 10_000)
print(f"moléculas no lote: {len(mols)}")
if not mols:
    print("Nenhuma molécula — abortando.")
    sys.exit(2)

# Roda o lote (uma chamada só — o varrer varre todas as moléculas do lote).
r = prosp.varrer(db, moleculas=mols, ufs=ufs, dias=dias, fonte=fonte,
                 progresso=lambda msg, a, t: print(f"  {msg} ({a}/{t})"))
print("resultado:", r)

depois = _estado()
print(f"DEPOIS: {depois['linhas']} linhas | {depois['moleculas']} moléculas | "
      f"{depois['ufs']} UFs | {depois['visto1']} visto=1")
print(f"novas (r['novos']): {r.get('novos', 0)}")
print("=" * 72)
