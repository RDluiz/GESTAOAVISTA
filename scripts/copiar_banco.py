"""
Cópia CONSISTENTE do banco de produção para verificação (R11).

USO (Windows):
    python scripts/copiar_banco.py C:\\Users\\PICHAU\\t21.db

Por que não `cp dados.db`:
  · existe WAL ativo (dados.db-wal) — um cp simples ignora o WAL e a cópia
    pode sair sem os últimos commits, ou no meio de um checkpoint.
  · `sqlite3.backup()` é o backup do próprio SQLite: lida com WAL e produz
    uma cópia consistente num arquivo único.

Guardas:
  · O banco de PRODUÇÃO é aberto SOMENTE-LEITURA (mode=ro) — este script
    nunca grava em dados.db.
  · O destino TEM que ser absoluto no formato do Windows (C:\\...).
  · Recusa escrever por cima do próprio dados.db.

Nunca roda varredura; não toca em mais nada do projeto.
"""
import os
import sqlite3
import sys

if len(sys.argv) != 2:
    print("uso: python scripts/copiar_banco.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

DESTINO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(DESTINO):
    print("RECUSADO: destino precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
if os.path.basename(DESTINO) in ("dados.db", "dados.db-wal", "dados.db-shm"):
    print("RECUSADO: destino é o próprio banco de produção.")
    sys.exit(2)

ORIGEM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dados.db")
ORIGEM = os.path.normpath(ORIGEM)
if not os.path.exists(ORIGEM):
    print(f"FATAL: banco de produção não encontrado em {ORIGEM}")
    sys.exit(2)

# Abre a produção SOMENTE-LEITURA (uri mode=ro) — este script nunca grava lá.
s = sqlite3.connect(f"file:{ORIGEM}?mode=ro", uri=True)
d = sqlite3.connect(DESTINO)
try:
    s.backup(d)
    print(f"copia consistente ok: {DESTINO}")
    print(f"tamanho: {os.path.getsize(DESTINO) / (1024 * 1024):.1f} MB")
finally:
    d.close()
    s.close()
