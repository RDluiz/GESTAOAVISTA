"""
DIMENSIONAMENTO da T2.6.0b — a ponte `pncp_itens_cache.numero_controle_pncp`
(descartável; roda sobre uma CÓPIA).

    python scripts/copiar_banco.py C:\\Users\\PICHAU\\onda26_ponte.db
    python scripts/medicoes/dimensionar_ponte_cache.py C:\\Users\\PICHAU\\onda26_ponte.db

Responde:
  1. estado atual da ponte: quantas das N linhas do cache têm
     `numero_controle_pncp` preenchido (a coluna ligaria o cache — chave
     cnpj-ano-seq — ao `pncp_cruzamentos.numero_controle`);
  2. o que um BACKFILL OFFLINE (sem API) recuperaria, e por quais fontes:
     (1) o item do cache guarda um `numeroControlePncpCompra` (empenho→
     compra); (2) a chave vira `numero_controle` em `pncp_cruzamentos`;
     (3) o número no "objeto"/descrição.

CONCLUSÃO MEDIDA (02/09/2026): backfill offline = 0%. O motivo NÃO é
disjunção das bases — os CNPJs do cache e dos cruzamentos se cruzam (52
CNPJs do cache aparecem em `numero_controle`, 66 em `cnpj_orgao`, 77 de 108
pares cnpj-ano). O bloqueio é que o CACHE NÃO GUARDA o metadado da
contratação (nem o `numero_controle_pncp` — coluna criada e nunca
preenchida — nem o número no item: o `numeroControlePncpCompra` dos empenhos
vem do detalhe do `enrich_with_vencedor`, que o cache não vê). Sem o número
no cache não há o que casar offline; as 1.641 linhas só recuperam via API
(re-varredura) ou pelo contexto novo (T2.6.0b). O reprocessamento local da
Onda 2.6 (4.334 pares) foi avaliado e DESCARTADO pela mesma razão — o
metadado da contratação não está em lugar nenhum offline (02/09/2026).
"""
import os
import re
import sqlite3
import sys

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python scripts/medicoes/dimensionar_ponte_cache.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.exists(CAMINHO):
    print(f"RECUSADO: {CAMINHO} nao existe.")
    sys.exit(2)
if os.path.basename(CAMINHO) in ("dados.db", "dados.db-wal", "dados.db-shm"):
    print("RECUSADO: rode sobre uma CÓPIA (scripts/copiar_banco.py).")
    sys.exit(2)

# Uso sqlite3 direto (read-only) — não abre o DatabaseManager, não grava nada.
conn = sqlite3.connect(f"file:{CAMINHO}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row

total = conn.execute("SELECT COUNT(*) FROM pncp_itens_cache").fetchone()[0]
preenchidas = conn.execute(
    "SELECT COUNT(*) FROM pncp_itens_cache "
    "WHERE TRIM(COALESCE(numero_controle_pncp,'')) <> ''").fetchone()[0]

print("=" * 74)
print("PONTE DO CACHE (T2.6.0b) —", CAMINHO)
print(f"linhas no cache ........................ {total}")
print(f"com numero_controle_pncp preenchido ... {preenchidas} "
      f"({100 * preenchidas / total:.1f}%)" if total else "0 (0.0%)")

# Vazias com itens (json válido) e vazias com itens=[] (sem nada para casar).
vazias = conn.execute(
    "SELECT chave, itens FROM pncp_itens_cache "
    "WHERE TRIM(COALESCE(numero_controle_pncp,'')) = ''").fetchall()
print(f"vazias com itens (json != '[]') ....... "
      f"{sum(1 for r in vazias if r['itens'] not in ('[]',''))} / {len(vazias)}")

# ── Fontes de backfill offline ───────────────────────────────────────────────
# 1) item do cache com numeroControlePncpCompra (empenho→compra), normalizado.
_RE_NC = re.compile(r"^(\d{14})-\d+-(\d+)/(\d{4})")
fonte_1 = 0
# 2) a chave cnpj-ano-seq vira numero_controle em pncp_cruzamentos (junta).
fonte_2 = 0
# 3) chave de cruzamento normalizada também casa (X-1-000229/2026 → ...).
fonte_3 = 0
achados = {}
for r in vazias:
    chave = r["chave"]
    m = _RE_NC.match(chave)
    if m:
        cnpj, seq, ano = m.group(1), m.group(2).lstrip("0"), m.group(3)
        # formato do numero_controle: "cnpj-tipo-seq/ano" — tentamos seq como
        # o sequencial (a chave já é cnpj-ano-seq).
        candidatos = (f"{cnpj}-1-{seq:0>6}/{ano}",
                      f"{cnpj}-1-{seq}/{ano}",
                      f"{cnpj}-2-{seq:0>6}/{ano}",
                      f"{cnpj}-2-{seq}/{ano}")
        existe = conn.execute(
            "SELECT 1 FROM pncp_cruzamentos WHERE numero_controle IN (%s) LIMIT 1"
            % ",".join("?" * len(candidatos)), candidatos).fetchone()
        if existe:
            fonte_3 += 1
            achados[chave] = True
            continue
    # (1) item do cache com numeroControlePncpCompra.
    try:
        itens = json.loads(r["itens"]) if r["itens"] not in ("[]", "") else []
    except Exception:
        itens = []
    for it in itens:
        if not isinstance(it, dict):
            continue
        origem = str(it.get("numeroControlePncpCompra") or "").strip()
        if not origem:
            continue
        m2 = _RE_NC.match(origem)
        if m2:
            # a origem já é "cnpj-seq/ano" → casa com uma chave do cache?
            chave_origem = f"{m2.group(1)}-{m2.group(3)}-{m2.group(2).lstrip('0')}"
            if conn.execute("SELECT 1 FROM pncp_itens_cache WHERE chave=?",
                            (chave_origem,)).fetchone():
                fonte_1 += 1
                achados[chave] = True
                break
    # (2) a própria chave (cnpj-ano-seq) existe como numero_controle.
    if chave in achados:
        continue
    if conn.execute(
            "SELECT 1 FROM pncp_cruzamentos WHERE numero_controle=?", (chave,)
    ).fetchone():
        fonte_2 += 1
        achados[chave] = True

print("\nBACKFILL OFFLINE (sem API):")
print(f"  via item com numeroControlePncpCompra ........... {fonte_1}")
print(f"  via chave == numero_controle em cruzamentos ..... {fonte_2}")
print(f"  via chave normalizada == numero_controle ........ {fonte_3}")
total_recuperaveis = len(achados)
print(f"  TOTAL recuperável .............................. {total_recuperaveis} "
      f"({100 * total_recuperaveis / len(vazias):.1f}% das vazias)"
      if vazias else "0 (0.0%)")
nao_recuperaveis = len(vazias) - total_recuperaveis
print(f"  NÃO recuperável offline (precisa da API ou do "
      f"contexto) ... {nao_recuperaveis}")

conn.close()
