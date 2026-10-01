"""Aprova ou rejeita sugestões de vínculo pelo ID — mesmo caminho da tela.

Uso (no Windows, na pasta do projeto; pode rodar com o backend aberto):
    python scripts\\decidir_vinculos.py aprovar 106 107 108
    python scripts\\decidir_vinculos.py rejeitar 50

Chama `orgao_vinculos.decidir`, então a rejeição fica gravada e a aprovação
propaga para os irmãos exatamente como o botão da página Vínculos.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database  # noqa: E402
from services.orgao_vinculos import decidir  # noqa: E402


def main(argv) -> int:
    if len(argv) < 2 or argv[0] not in ("aprovar", "rejeitar"):
        print(__doc__)
        return 1
    aprovado = argv[0] == "aprovar"
    db = database.DatabaseManager()
    conn = db.get_connection()
    try:
        for i in argv[1:]:
            l = conn.execute("SELECT id, cnpj_alvo, tipo, valor, status FROM orgao_vinculos "
                             "WHERE id=?", (int(i),)).fetchone()
            print(f"{i}: {tuple(l) if l else 'NÃO EXISTE'}")
    finally:
        conn.close()
    for i in argv[1:]:
        r = decidir(db, int(i), aprovado)
        print(f"  vínculo {i} -> {r['status'] or 'não encontrado'}"
              f"{' (+%d propagados)' % len(r['propagados']) if r['propagados'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
