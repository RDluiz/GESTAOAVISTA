"""
Recoleta das chaves truncadas do cache de itens (T2.5.2).

Refaz o download COM paginação das linhas marcadas `suspeita_truncagem`
(403 no banco real, 01/09/2026) e regrava. Roda SEMPRE sobre uma CÓPIA do
banco — o padrão do projeto para qualquer escrita experimental:

    python scripts/copiar_banco.py C:\\Users\\PICHAU\\t25_depois.db
    python scripts/recoletar_truncados.py C:\\Users\\PICHAU\\t25_depois.db --limite 100

`--limite` controla o tamanho do lote (custo de API sob controle — R7).
A flag da rotina vem de app_meta `pncp_recoleta_truncados_ativa` ou da
variável de ambiente `RECOLETA_TRUNCADOS_ATIVA`; sem ela, a rotina recusa.

Pressione Ctrl+C para cancelar ENTRE chaves (cooperativo) — o que já foi
recoletado fica gravado.

Depois, meça de novo:
    python scripts/medir_itens_truncados.py C:\\Users\\PICHAU\\t25_depois.db
"""
import os
import sys

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) < 2:
    print("uso: python scripts/recoletar_truncados.py C:\\caminho\\absoluto\\da\\copia.db"
          " [--limite N] [--ativo]")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
if not os.path.exists(CAMINHO):
    print(f"RECUSADO: {CAMINHO} nao existe.")
    sys.exit(2)

limite = 100
ativo = None
i = 2
while i < len(sys.argv):
    if sys.argv[i] == "--limite" and i + 1 < len(sys.argv):
        limite = int(sys.argv[i + 1])
        i += 2
    elif sys.argv[i] == "--ativo":
        ativo = True
        i += 1
    else:
        print(f"argumento desconhecido: {sys.argv[i]}")
        sys.exit(2)

if os.path.basename(CAMINHO) in ("dados.db", "dados.db-wal", "dados.db-shm"):
    print("RECUSADO: rode sobre uma CÓPIA (scripts/copiar_banco.py), nunca "
          "sobre o banco de produção.")
    sys.exit(2)

os.environ["ONCOPROD_DB"] = CAMINHO

import database                                          # noqa: E402
from services.pncp_service import recoletar_itens_truncados  # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'. Abortando.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")
print(f"limite do lote: {limite} | ativo: {ativo}")

resultado = recoletar_itens_truncados(db, limite=limite, ativo=ativo)

print("=" * 68)
print("RECOLETA DE TRUNCADAS (T2.5.2)")
print("=" * 68)
if not resultado.get("ok"):
    print(f"FALHOU: {resultado.get('erro')}")
    sys.exit(1)
for k, v in sorted(resultado.items()):
    if k != "ok":
        print(f"  {k:<14} {v}")
print("\nRode scripts/medir_itens_truncados.py na mesma cópia para conferir.")
sys.exit(0 if resultado.get("ok") else 1)
