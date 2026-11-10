"""
Medição D2 v3 (31/08/2026) — SINAL POSITIVO de medicamento nas tabelas reais.

Em vez de blocklist de exame (jogo de gato e rato: "ANTI" polido, vazou
"Antibiograma", "DETERMINACAO DE TEMPO DE COAGULACAO", "IGE"), exige SINAL
POSITIVO: para um item contar como achado de MEDICAMENTO, a descrição precisa
ter marcador farmacêutico — dose com unidade (MG, MCG, G, ML, UI, %) OU forma
farmacêutica (COMPRIMIDO, CAPSULA, AMPOLA, FRASCO, SOLUCAO INJETAVEL, POMADA,
XAROPE, SPRAY, CANETA...).

Este script MEDE quantas linhas EXISTENTES de pncp_cruzamentos e
pncp_prospeccao NÃO têm marcador (seriam excluídas) e amostra 20 das excluídas
para conferência humana (não derrubar achado real de item mal descrito).

USO (rede desligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t25.db"
    python scripts/medicoes/medir_sinal_positivo.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho. Só LÊ o banco.
"""
import os
import re
import sys
import random
import unicodedata

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python medir_sinal_positivo.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
os.environ["ONCOPROD_DB"] = CAMINHO

import database                          # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'. Abortando.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")

DOSE = r"\d+(?:[.,]\d+)?\s*(?:MG|MCG|G|ML|UI|IU|%)"
FORMAS = ["COMPRIMIDO", "CAPSULA", "AMPOLA", "FRASCO-AMPOLA", "FRASCO",
          "POMADA", "XAROPE", "SPRAY", "SOLUCAO INJETAVEL", "INJETAVEL",
          "SUSPENSAO", "CREME", "GEL", "DRAGEA", "SUPOSITORIO", "COLIRIO",
          "GOTAS", "CANETA", "ADESIVO", "ENXAGUATORIO", "LOCAO"]


def _norm(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


def _ident(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _norm(s))


def tem_marcador(desc: str) -> bool:
    n = _norm(desc)
    if re.search(DOSE, n):
        return True
    ident = _ident(n)
    return any(_ident(f) in ident for f in FORMAS)


def main():
    conn = db.get_connection()
    try:
        alvos = {
            "pncp_cruzamentos": conn.execute(
                "SELECT id, descricao_item FROM pncp_cruzamentos").fetchall(),
            "pncp_prospeccao": conn.execute(
                "SELECT id, descricao_item FROM pncp_prospeccao").fetchall(),
        }
    finally:
        conn.close()

    rng = random.Random(20260831)
    for tabela, linhas in alvos.items():
        total = len(linhas)
        sem = [(lid, (d or "")) for lid, d in linhas
               if not tem_marcador(d)]
        vazias = sum(1 for _, d in sem if not d.strip())
        print(f"\n== {tabela} ({total} linhas)")
        print(f"  SEM marcador farmaceutico (seriam excluidas): {len(sem)} "
              f"({100*len(sem)/max(total,1):.1f}%) | desc vazia: {vazias}")
        print(f"  amostra 20 das excluidas (seed 20260831):")
        for lid, d in rng.sample(sem, min(20, len(sem))):
            print(f"    id={lid} | {str(d)[:90]!r}")


if __name__ == "__main__":
    main()
