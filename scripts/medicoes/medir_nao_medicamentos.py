"""
Medição D2 (31/08/2026) — acréscimo de termos de DIAGNÓSTICO ao
`NAO_MEDICAMENTOS`: quantas linhas existentes de pncp_cruzamentos e
pncp_prospeccao seriam reclassificadas?

Hoje `NAO_MEDICAMENTOS` cobre só material ("MAT MED", "MATERIAL HOSPITALAR"...).
A rotulagem do recall (§2.5) revelou um ruído NOVO que já afeta o sistema de
hoje: itens de licitação de saúde que citam a molécula mas são EXAME/DIAGNÓSTICO,
não medicamento ("TESTOSTERONA TOTAL", "IGE - dosagem de imunoglobulina",
"ANTI-HBS", "tempo de coagulação", "reagente anti dengue", "proteínas totais").
Isso não é artefato de matcher: o matcher estrito (bate_algum_grupo) casa vários
deles hoje.

Lista de termos de diagnóstico (base: termos observados na rotulagem, D2):
    DOSAGEM DE, PESQUISA DE ANTICORPOS, DETERMINACAO DE, REAGENTE PARA
    DIAGNOSTICO, EXAME, ANTI-, SOROLOGIA, ANALISE DE, AVALIACAO DE,
    DOSAGEM DE PROTEINAS, TAXA DE, IGE - DOSAGEM DE, TEMPO DE, REAGENTE

Este script MEDE o impacto de adicionar esses termos à lista atual (MAT...):
varre as linhas existentes e conta quantas casariam com o termo de diagnóstico
pelo `_ident` (só letras e dígitos — a comparação usada por
`NAO_MEDICAMENTOS`), separando cruzamentos e prospecção. NÃO altera o serviço.

USO (rede desligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t25.db"
    python scripts/medicoes/medir_nao_medicamentos.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho. Só LÊ o banco.
"""
import os
import re
import sys
import unicodedata

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python medir_nao_medicamentos.py C:\\caminho\\absoluto\\da\\copia.db")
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

DIAGNOSTICO = [
    "DOSAGEM DE", "PESQUISA DE ANTICORPOS", "DETERMINACAO DE",
    "REAGENTE PARA DIAGNOSTICO", "EXAME", "SOROLOGIA",
    "ANALISE DE", "AVALIACAO DE", "TAXA DE", "TEMPO DE", "REAGENTE",
    # "ANTI" genérico removido (casava "ANTINEOPLASICOS" em itens de med).
    # Padrões precisos — no _ident, "ANTI-HBS" vira "ANTIHBS":
    "ANTIHBS", "ANTIHBE", "ANTIHBC", "ANTIDENGUE", "ANTIRUBEOLA",
    "ANTITOXOPLASMA", "ANTICMV", "ANTIHCV", "ANTIHIV", "ANTIHTLV",
    "ANTICORPOS",
]


def _norm(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


def _ident(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _norm(s))


def _casa_termo(texto_norm: str, termo: str) -> bool:
    """O termo aparece como PALAVRA (borda), não substring.

    Sem borda, "EXAME" casaria dentro de "DEXAMETASONA" — falso positivo que
    a medição anterior pegou. A borda é no texto _norm (que preserva
    hífens/espaços): "ANTI-HBS" casa direto.
    """
    return re.search(r"(?<![A-Z0-9])" + re.escape(termo) + r"(?![A-Z0-9])",
                     texto_norm) is not None


def main():
    termos = [_ident(t) for t in DIAGNOSTICO]
    conn = db.get_connection()
    try:
        alvos = {
            "pncp_cruzamentos": conn.execute(
                "SELECT id, principio_ativo, descricao_item FROM pncp_cruzamentos").fetchall(),
            "pncp_prospeccao": conn.execute(
                "SELECT id, principio_ativo, descricao_item FROM pncp_prospeccao").fetchall(),
        }
    finally:
        conn.close()

    for tabela, linhas in alvos.items():
        print(f"\n== {tabela} ({len(linhas)} linhas)")
        casaram = 0
        por_termo = {}
        exemplos = {}
        for lid, pa, desc in linhas:
            alvo = _norm(desc) or _norm(pa)
            for t in DIAGNOSTICO:
                if _casa_termo(alvo, t):
                    casaram += 1
                    por_termo[t] = por_termo.get(t, 0) + 1
                    exemplos.setdefault(t, []).append((pa, desc))
                    break
        print(f"  reclassificariam por termo de DIAGNOSTICO: {casaram} "
              f"({100*casaram/max(len(linhas),1):.1f}%)")
        for t, n in sorted(por_termo.items(), key=lambda x: -x[1]):
            print(f"    {t:28} {n:4}")
            for pa, desc in exemplos[t][:2]:
                print(f"      ex: PA={str(pa)[:40]!r} | desc={str(desc)[:70]!r}")


if __name__ == "__main__":
    main()
