"""
Verificação da regra da janela do `_persistir` (Onda 2.6, caso 3 VERMELHO)
sobre o banco REAL — sempre numa CÓPIA, nunca no dados.db:

    python scripts/copiar_banco.py C:\\Users\\PICHAU\\onda26_antes.db
    python scripts/verificar_janela_onda26.py C:\\Users\\PICHAU\\onda26_antes.db

O que prova (aceite do Luiz, 02/09/2026):
  1. mede os achados reais com `data_publicacao` FORA da janela de 365 dias.
     A busca pede `dataInclusao` de `inicio` INCLUSIVE, mas uma linha com
     data = inicio já saiu da janela na rodada seguinte — então "fora da
     janela" é `data_publicacao <= inicio`. Na medição de hoje isso dá os
     107 do Luiz (50 INDEFINIDO, 41 CONCORRENTE, 15 NOSSO, 1 ABERTO — todos
     com visto=1, mais antigo 2024-08-22);
  2. simula a revarredura VAZIA desses pares (o que a busca devolveria para um
     edital que saiu da janela): `_persistir(copia, [], sem_registro, dias=365)`;
  3. confirma que as linhas fora da janela continuam lá, com `visto`,
     `primeira_vez_em` e `data_varredura` intocados, e sem sentinela
     SEM_REGISTRO nova ao lado.

O `_persistir` só toca o banco aberto — `invalidar_cache_flags` limpa um cache
em memória. Rodar sobre cópia é seguro.
"""
import os
import sys
from datetime import date, timedelta

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python scripts/verificar_janela_onda26.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
if not os.path.exists(CAMINHO):
    print(f"RECUSADO: {CAMINHO} nao existe.")
    sys.exit(2)
if os.path.basename(CAMINHO) in ("dados.db", "dados.db-wal", "dados.db-shm"):
    print("RECUSADO: rode sobre uma CÓPIA (scripts/copiar_banco.py). "
          "Nunca simule revarredura no banco de produção.")
    sys.exit(2)

os.environ["ONCOPROD_DB"] = CAMINHO

import database                                            # noqa: E402
from services import pncp_service as svc                    # noqa: E402

DIAS = 365
hoje = date.today()
inicio = (hoje - timedelta(days=DIAS)).isoformat()

db = database.DatabaseManager(CAMINHO)
conn = db.get_connection()

# ── ANTES ────────────────────────────────────────────────────────────────────
total_achados = conn.execute(
    "SELECT COUNT(*) FROM pncp_cruzamentos WHERE numero_controle <> ''").fetchone()[0]
# "fora da janela" = data_publicacao <= inicio (borda inclusive: a busca a
# pede com dataInclusao=inicio, mas a linha já saiu da janela na rodada
# seguinte — `_persistir` a protege com a comparação ESTRITA data > inicio).
fora = conn.execute(
    "SELECT COUNT(*) FROM pncp_cruzamentos WHERE numero_controle <> '' "
    "AND data_publicacao <> '' AND data_publicacao <= ?", (inicio,)).fetchone()[0]
sem_data = conn.execute(
    "SELECT COUNT(*) FROM pncp_cruzamentos WHERE numero_controle <> '' "
    "AND data_publicacao = ''").fetchone()[0]
print("=" * 72)
print(f"VERIFICAÇÃO DA REGRA DA JANELA — cópia {CAMINHO}")
print(f"janela da varredura: {DIAS} dias — publicações de {inicio} até hoje ({hoje})")
print(f"achados reais (numero_controle<>'') ......... {total_achados}")
print(f"  fora da janela (data_publicacao <= {inicio}): {fora}")
print(f"  sem data_publicacao ....................... {sem_data}")

por_status = dict(conn.execute(
    "SELECT status, COUNT(*) FROM pncp_cruzamentos WHERE numero_controle <> '' "
    "AND data_publicacao <> '' AND data_publicacao <= ? GROUP BY status",
    (inicio,)).fetchall())
mais_antigo = conn.execute(
    "SELECT MIN(data_publicacao) FROM pncp_cruzamentos WHERE numero_controle <> '' "
    "AND data_publicacao <> '' AND data_publicacao <= ?", (inicio,)).fetchone()[0]
visto_1 = conn.execute(
    "SELECT COUNT(*) FROM pncp_cruzamentos WHERE numero_controle <> '' "
    "AND data_publicacao <> '' AND data_publicacao <= ? AND visto = 1",
    (inicio,)).fetchone()[0]
print("fora da janela por status:", dict(sorted(por_status.items())))
print(f"mais antigo: {mais_antigo} | com visto=1: {visto_1}")

# ── identidade das linhas fora da janela + pares ─────────────────────────────
linhas_fora = conn.execute(
    "SELECT cnpj_orgao, principio_ativo, numero_controle, "
    "COALESCE(numero_item,''), visto, primeira_vez_em, data_varredura "
    "FROM pncp_cruzamentos WHERE numero_controle <> '' "
    "AND data_publicacao <> '' AND data_publicacao <= ?", (inicio,)).fetchall()
pares = sorted({(r[0], r[1]) for r in linhas_fora})
print(f"linhas fora da janela: {len(linhas_fora)} | pares distintos: {len(pares)}")

# ── SIMULA a revarredura vazia desses pares (o pior caso do aceite) ──────────
sem_registro = [{"cnpj_orgao": c, "principio_ativo": p, "orgao": "",
                 "uf_cliente": "", "data_referencia": "", "vigencia_nossa": ""}
                for c, p in pares]
res = svc._persistir(db, [], sem_registro, dias=DIAS)
print("\n_persistir simulado (varredura vazia, dias=365):", res)

# ── DEPOIS ───────────────────────────────────────────────────────────────────
conn2 = db.get_connection()
sobreviveram = 0
feridos = []
for cnpj, pa, nc, ni, visto, pve, dv in linhas_fora:
    row = conn2.execute(
        "SELECT numero_controle, COALESCE(numero_item,''), visto, "
        "primeira_vez_em, data_varredura FROM pncp_cruzamentos "
        "WHERE cnpj_orgao=? AND principio_ativo=? AND numero_controle=? "
        "AND COALESCE(numero_item,'')=?",
        (cnpj, pa, nc, ni)).fetchone()
    if row and row[2] == visto and str(row[3]) == str(pve) and str(row[4]) == str(dv):
        sobreviveram += 1
    else:
        feridos.append((cnpj, pa, nc, ni, row))

sentinelas_novas = 0
for cnpj, pa in pares:
    n = conn2.execute(
        "SELECT COUNT(*) FROM pncp_cruzamentos WHERE cnpj_orgao=? "
        "AND principio_ativo=? AND numero_controle='' AND status='SEM_REGISTRO'",
        (cnpj, pa)).fetchone()[0]
    if n > 0:
        sentinelas_novas += 1

print(f"\nDEPOIS: sobreviveram intactas (visto/pve/data_varredura) ... {sobreviveram}/{len(linhas_fora)}")
print(f"pares que ganharam sentinela SEM_REGISTRO nova ....... {sentinelas_novas} (tem que ser 0)")
if feridos:
    print("FERIDOS:")
    for f in feridos[:10]:
        print("  ", f)
print("VEREDITO:", "OK — regra da janela protege o acervo" if sobreviveram == len(linhas_fora) and sentinelas_novas == 0 and not feridos else "FALHOU")
