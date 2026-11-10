"""
Levantamento D3 (31/08/2026) — entradas do vocabulário curado que NÃO são
princípio ativo (para aprovação do Luiz — é limpeza de cadastro, não código).

O vocabulário é a união de três origens:
    contratos.principio_ativo       (o que a carteira fornece)
    reme_itens.dcb_base/dcb         (REME/RENAME)
    produtos_prioritarios.principio_ativo/molecula/nome

Heurística de "não é princípio ativo" (transparente, para triagem):
  1. contém MEDICAMENTO / NC / MATERIAL / CORRELATO (lixo explícito);
  2. tem ≤ 2 tokens e um deles é dígito (MEDICAMENTO 4) ou é elemento químico
     isolado (LITIO, SODIO, ZINCO — lista fixa);
  3. é material/dispositivo médico (AGUA PARA INJETAVEIS, SERINGAS,
     PRESERVATIVO, LANCETAS, TIRAS, CANETA, GEL, AGULHA, LUVA, EQUIPO,
     SONDA, CATETER, ATADURA, ALGODAO, ESPARADRAPO, FRALDA, SABONETE...);
  4. é solução/diluente (SOLUCAO RINGER + LACTATO, SORO, AGUA) — categoria
     própria, não molécula prospectável.

O script só LISTA (origem + entrada + n) — não altera nada.

USO (rede desligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t25.db"
    python scripts/medicoes/levantar_lixo_vocab.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho. Só LÊ o banco.
"""
import os
import re
import sys
import unicodedata
from collections import Counter

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python levantar_lixo_vocab.py C:\\caminho\\absoluto\\da\\copia.db")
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

ELEMENTOS = {"LITIO", "SODIO", "ZINCO", "FERRO", "CALCIO", "POTASSIO",
             "MAGNESIO", "FLUOR", "IODETO", "CLORETO", "BICARBONATO"}
DISPOSITIVO = ["AGUA PARA INJETAVEIS", "SERINGA", "AGULHA", "PRESERVATIVO",
               "LANCETA", "TIRAS", "CANETA", "GEL LUBRIFICANTE", "LUVA",
               "EQUIPO", "SONDA", "CATETER", "ATADURA", "ALGODAO",
               "ESPARADRAPO", "FRALDA", "SABONETE", "TOALHA", "ESCOVA",
               "ELETRODO", "TERMOMETRO", "ESTETOSCOPIO", "ESPECULO",
               "COMPRESSA", "GAZE", "SOLUCAO", "AGUA"]
# "DEDO" removido (casava na junção "DE DONEpezila"); "SORO" removido
# (SOROGRUPO de vacinas; SORO ANTIBOTROPICO etc. são medicamentos reais).


def _norm(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


def _ident(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _norm(s))


def lixo(pa: str) -> bool:
    p = _norm(pa).strip()
    ident = _ident(p)
    if not ident:
        return False
    # 1. lixo explícito
    if re.search(r"\b(MEDICAMENTO|NC|MATERIAL|CORRELATO)\b", p):
        return True
    # 2. ≤2 tokens com dígito, ou elemento isolado
    toks = [t for t in re.split(r"[^A-Z0-9]+", p) if t]
    if len(toks) <= 2 and any(t.isdigit() for t in toks):
        return True
    if len(toks) == 1 and toks[0] in ELEMENTOS:
        return True
    # 3/4. dispositivo ou solução/diluente — casamento por PREFIXO/substring
    # (sem borda à direita: "SERINGA" tem que pegar "SERINGAS", "LANCETA"
    # pega "LANCETAS"; palavra de dispositivo raramente é prefixo de um
    # princípio ativo de verdade).
    for d in DISPOSITIVO:
        if _ident(d) in ident:
            return True
    return False


def main():
    origens = {
        "contratos": ("SELECT DISTINCT UPPER(TRIM(principio_ativo)) FROM contratos",),
        "reme": ("SELECT DISTINCT UPPER(TRIM(COALESCE(dcb_base, dcb))) "
                 "FROM reme_itens",),
        "prioritarios": ("SELECT DISTINCT UPPER(TRIM(COALESCE(principio_ativo, "
                         "molecula, nome))) FROM produtos_prioritarios",),
    }
    conn = db.get_connection()
    try:
        encontrados = Counter()
        for nome, (q,) in origens.items():
            vals = [r[0] for r in conn.execute(q) if r[0]]
            lixos = sorted({v for v in vals if lixo(v)})
            print(f"\n== {nome} ({len(vals)} entradas) -> {len(lixos)} lixo")
            for v in lixos:
                print(f"    {v!r}")
                encontrados[v] += 1
    finally:
        conn.close()
    print(f"\nTOTAL (com repetidos entre origens): {sum(encontrados.values())}")
    print(f"TOTAL (distintos): {len(encontrados)}")


if __name__ == "__main__":
    main()
