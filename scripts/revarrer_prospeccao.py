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
        --fonte contratos --ufs SP,RJ,RS,DF,PE,MG,BA,PB --dias 730 --limite 20

SEGURANÇA (furos fechados em 02/09/2026, Onda 2.6):
  · FURO 1 — canário re-verificado a cada N moléculas SEM cache (o ok=True
    cacheado 30 min cegaria uma rodada longa contra um host que caiu no
    meio). Se falhar, a rodada ABORTA.
  · FURO 2 — canário por molécula: a sonda é o próprio acervo. Molécula COM
    achado histórico que volta VAZIA (2 seguidas, `abortar_apos`) aborta a
    rodada ruidosamente — em vez de "K zeros" (a maior sequência natural de
    moléculas sem achado é 69).
  · FURO 3 — NUNCA apaga antes de ter o resultado. A reposição é POR
    MOLÉCULA: varre primeiro (upsert), e SÓ se a busca da molécula devolveu
    algo remove as linhas antigas dela que não voltaram (órfãos) — e só as
    com `data_publicacao` DENTRO da janela varrida (`dias`, estrito na
    esquerda, mesma regra do `_persistir` do caso 3). Fora da janela ou sem
    data permanece. Molécula que volta vazia não tem linha tocada. Não
    existe mais `--zerar`.

`--limite` corta em nº de moléculas (alfabético, U4) para rodar em lotes ao
longo de dias (R15, como o recoletar_truncados.py). Retomada: re-rodar com o
mesmo `--limite` maior — o upsert é idempotente e as já varridas não são
apagadas à toa (só as que voltaram a achar).

A prospecção NÃO tem varredura automática (só manual via aba) — rodar este
script não conflita com thread de fundo, mas NÃO use a aba Prospecção
simultaneamente. O `varrer` usa o cache de itens compartilhado já recoletado
(Onda 2.5) — os itens pós-item-100 voltam a aparecer — e o provider (T2.6.0b)
preenche a ponte numero_controle_pncp.

Medição: o script imprime ANTES (linhas/moléculas/UFs/visto), o snapshot de
histórico (a sonda), roda o lote por molécula, e DEPOIS. Se a rodada for
abortada, o erro sai ruidoso e a tabela permanece como estava para as
moléculas não concluídas.
"""
import os
import sys
from datetime import datetime

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) < 2:
    print("uso: python scripts/revarrer_prospeccao.py C:\\caminho\\absoluto\\da\\copia.db"
          " [--fonte contratos|prioritarios|reme] [--ufs SP,RJ] [--dias N]"
          " [--limite N] [--producao]")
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
print(f"fonte={fonte} ufs={ufs or 'todas'} dias={dias} limite={limite or 'todos'}")
print(f"ANTES: {antes['linhas']} linhas | {antes['moleculas']} moléculas | "
      f"{antes['ufs']} UFs | {antes['visto1']} visto=1")

# A sonda do aborto (FURO 2) é derivada DENTRO do varrer, do próprio banco
# (moléculas com linha em pncp_prospeccao) — não depende de passar à mão.
mols = prosp.moleculas_de(db, fonte, ufs=ufs, limite=limite or 10_000)
print(f"moléculas no lote: {len(mols)}")
if not mols:
    print("Nenhuma molécula — abortando.")
    sys.exit(2)

inicio = datetime.now()
marco = inicio.strftime("%Y-%m-%d %H:%M:%S")
abortado = False
total_novos = 0
total_removidas = 0
for pos, mol in enumerate(mols, start=1):
    print(f"  [{pos}/{len(mols)}] {mol} ...", end=" ", flush=True)
    # Varrer UMA molécula: o upsert grava o que ela achou. A sonda do FURO 2
    # (com_historico não passado → o varrer deriva do próprio banco) e a
    # re-verificação do canário (FURO 1) rodam dentro do varrer.
    r = prosp.varrer(db, moleculas=[mol], ufs=ufs, dias=dias, fonte=fonte,
                     abortar_apos=2, reverificar_canario_a_cada=10)
    if r.get("abortado"):
        print(f"ABORTADO: {r.get('motivo_aborto', '')}")
        abortado = True
        break
    if r.get("achados", 0) > 0:
        # FURO 3 + regra da janela: a molécula ACHOU — pode remover as linhas
        # antigas DELA que não voltaram E cuja data_publicacao está DENTRO da
        # janela varrida (dias). Fora da janela ou sem data permanece (a
        # busca não olhou lá — mesmo defeito do caso 3). Nunca antes do
        # resultado; `marco` protege as linhas que acabaram de voltar.
        removidas = prosp.limpar_orfas_molecula(
            db, mol, dias=dias, desde=marco)
        total_removidas += removidas
        print(f"{r['achados']} achados ({r.get('novos', 0)} novos, "
              f"{removidas} órfãs dentro da janela removidas)")
    else:
        # Voltou vazia SEM abortar (sem histórico): não toca em nada.
        print("0 achados (sem histórico — deixado como estava)")
    total_novos += r.get("novos", 0)

depois = _estado()
print("-" * 72)
print(f"DEPOIS: {depois['linhas']} linhas | {depois['moleculas']} moléculas | "
      f"{depois['ufs']} UFs | {depois['visto1']} visto=1")
print(f"novos no total: {total_novos} | órfãs removidas (dentro da janela): "
      f"{total_removidas}")
if abortado:
    print("RODADA ABORTADA — as moléculas não concluídas ficaram intactas. "
          "Rode de novo quando a API estabilizar (upsert idempotente).")
    sys.exit(3)
print("=" * 72)
