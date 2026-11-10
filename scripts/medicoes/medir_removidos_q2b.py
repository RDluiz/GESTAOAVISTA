"""
Medição Q2b (31/08/2026) — o conjunto que a regra de exclusão REALMENTE remove.

A regra de produção (desempate D2 v3):
    casa + marcador DIAGNÓSTICO e NÃO farmacêutico → EXCLUÍDO.
Nem toda descrição com marcador de diagnóstico é excluída (só quando NÃO tem
o farmacêutico). Este script mede o conjunto REALMENTE removido:
    (marcador_diag) E NOT (marcador_farm)
e amostra 20 delas para conferência humana — o lado perigoso da remoção
(falso negativo é invisível). Mesmos marcadores do medir_ganho_25.

Fonte: corpus de itens do cache T2.1 (onde o casamento roda) + as tabelas
reais (descricao_item não-vazia).

USO (rede desligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t25.db"
    python scripts/medicoes/medir_removidos_q2b.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho. Só LÊ o banco.
"""
import os
import re
import sys
import json
import random
import hashlib
import unicodedata

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python medir_removidos_q2b.py C:\\caminho\\absoluto\\da\\copia.db")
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
DOSE_NUA = r"(?:DOSAGEM|CONCENTRACAO)\s*[:]\s*\d+(?:[.,]\d+)?"
FORMAS = ["COMPRIMIDO", "CAPSULA", "AMPOLA", "FRASCO-AMPOLA", "FRASCO",
          "POMADA", "XAROPE", "SPRAY", "SOLUCAO INJETAVEL", "INJETAVEL",
          "SOLUCAO P/ INFUSAO", "SOL INJ", "PO LIOFILIZADO", "LIOFILIZADO",
          "SUSPENSAO", "EMULSAO", "COLIRIO", "SERINGA PREENCHIDA", "BOLSA",
          "GOTAS", "SACHE", "CREME", "GEL", "DRAGEA", "SUPOSITORIO",
          "CANETA", "ADESIVO", "ENXAGUATORIO", "LOCAO"]
DIAG = ["DOSAGEM DE", "PESQUISA DE ANTICORPOS", "PESQUISA DE ANTIGENO",
        "DETERMINACAO DE", "REAGENTE PARA DIAGNOSTICO", "EXAME", "SOROLOGIA",
        "ANALISE DE", "AVALIACAO DE", "TAXA DE", "TEMPO DE", "REAGENTE",
        "ANTIHBS", "ANTIHBE", "ANTIHBC", "ANTIDENGUE", "ANTIRUBEOLA",
        "ANTITOXOPLASMA", "ANTICMV", "ANTIHCV", "ANTIHIV", "ANTIHTLV",
        "ANTICORPOS", "ANTIBIOGRAMA", "GASOMETRIA"]


def _norm(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


def _ident(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _norm(s))


def _farm(n: str) -> bool:
    if re.search(DOSE, n) or re.search(DOSE_NUA, n):
        return True
    ident = _ident(n)
    return any(_ident(f) in ident for f in FORMAS)


def _diag(n: str) -> bool:
    return any(re.search(r"(?<![A-Z0-9])" + re.escape(d) + r"(?![A-Z0-9])",
                         n) for d in DIAG)


def main():
    # T4.0 (Onda 4): hash de reprodutibilidade sobre as linhas impressas —
    # o conjunto que a exclusão D2 REALMENTE remove é o lado perigoso
    # (falso negativo invisível); a amostra precisa conferir com o rótulo.
    rng = random.Random(20260831)
    h = hashlib.md5()
    conn = db.get_connection()
    try:
        # 1) corpus do cache (onde o casamento roda).
        linhas = conn.execute("SELECT itens FROM pncp_itens_cache").fetchall()
        descs = []
        for (itens_json,) in linhas:
            try:
                lista = json.loads(itens_json)
            except Exception:
                continue
            for it in lista:
                d = str(it.get("descricao") or "").strip()
                if d:
                    descs.append(d)
        # 2) tabelas reais (descrição não-vazia).
        tab = {}
        for t in ("pncp_cruzamentos", "pncp_prospeccao"):
            tab[t] = [d for (d,) in conn.execute(
                f"SELECT descricao_item FROM {t} "
                "WHERE TRIM(COALESCE(descricao_item,'')) <> ''")]
    finally:
        conn.close()

    for rotulo, fonte in [("corpus cache", descs),
                          ("pncp_cruzamentos (nao-vazias)", tab["pncp_cruzamentos"]),
                          ("pncp_prospeccao (nao-vazias)", tab["pncp_prospeccao"])]:
        n = len(fonte)
        removidas = [d for d in fonte if _diag(_norm(d)) and not _farm(_norm(d))]
        print(f"\n== {rotulo}: {n} descricoes")
        print(f"  REMOVIDAS pela regra (diag E nao farm): {len(removidas)} "
              f"({100*len(removidas)/max(n,1):.1f}%)")
        if removidas:
            print(f"  amostra 20 (seed 20260831):")
            for d in rng.sample(removidas, min(20, len(removidas))):
                s = f"    {d[:110]!r}"
                print(s)
                h.update(s.encode("utf-8", "replace"))
    print(f"\nREPRO_HASH (md5 das linhas de amostra acima): {h.hexdigest()}")


if __name__ == "__main__":
    main()
