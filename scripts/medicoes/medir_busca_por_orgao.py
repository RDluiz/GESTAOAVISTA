"""Portão 0 da busca por ÓRGÃO — mede ao vivo, na máquina do Luiz (15/10/2026).

A VM do Cowork não alcança o PNCP; este script roda no Windows, com o backend
parado ou não (só lê o banco; a única escrita é o cache de itens, a mesma que
a tela faz).

Uso:
    python scripts/medicoes/medir_busca_por_orgao.py                 # órgãos padrão
    python scripts/medicoes/medir_busca_por_orgao.py 07954480000179 "SECRETARIA DA SAUDE"

Para cada órgão roda a busca DUAS vezes (frio e com cache) e imprime:
editais abertos, itens lidos, do portfólio, medicamento fora das listas,
editais sem itens, tempo. Grava a tabela em docs/MEDICAO_BUSCA_POR_ORGAO.md.

Critério (docs/PROMPT_DEV_BUSCA_POR_ORGAO.md): p90 ≤ 100 editais abertos por
órgão e ≤ 90 s a frio. Se falhar, a tela continua funcionando, mas vira job em
segundo plano antes de ir para os consultores.
"""
import os
import sys
import time
from datetime import datetime
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

import database                                   # noqa: E402
from services import busca_por_orgao as bpo       # noqa: E402

#: SESA-CE como cliente (vínculo) e o publicador real; os outros saem dos
#: maiores clientes da carteira, para não chutar CNPJ.
PADRAO = ["07954571000104", "07954480000179"]


def maiores_clientes(db, n=8):
    conn = db.get_connection()
    try:
        return [r[0] for r in conn.execute(
            "SELECT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') c, COUNT(*) n "
            "FROM contratos WHERE TRIM(COALESCE(cnpj,''))<>'' GROUP BY c ORDER BY n DESC LIMIT ?",
            (n,))]
    finally:
        conn.close()


def main():
    db = database.DatabaseManager(os.environ.get("ONCOPROD_DB") or str(RAIZ / "dados.db"))
    print(f"BANCO: {db.db_path}")
    orgaos = sys.argv[1:] or (PADRAO + [c for c in maiores_clientes(db) if c not in PADRAO])
    vocab = bpo.carregar_vocabulario(db)
    print(f"Vocabulário: {len(vocab)} moléculas\n")
    linhas = []
    for o in orgaos:
        medidas = []
        for rodada in ("frio", "cache"):
            t = time.time()
            try:
                r = bpo.buscar(db, o, vocab=vocab)
                c = r["contagem"]
                medidas.append({"ok": True, "s": time.time() - t, "editais": len(r["editais"]),
                                "brutos": r["escopo"]["registros_brutos"],
                                "itens": c["PORTFOLIO"] + c["MEDICAMENTO"] + c["OUTRO"],
                                "port": c["PORTFOLIO"], "med": c["MEDICAMENTO"],
                                "sem": c["SEM_ITENS"], "trunc": r["truncado"],
                                "escopo": r["escopo"]["descricao"]})
            except Exception as e:
                medidas.append({"ok": False, "s": time.time() - t, "erro": str(e)})
        m, q = medidas
        if not m["ok"]:
            print(f"{o}: ERRO — {m['erro']}")
            linhas.append(f"| {o} | ERRO: {m['erro'][:80]} | | | | | | | |")
            continue
        print(f"{o}: {m['editais']} editais ({m['brutos']} brutos) · {m['itens']} itens · "
              f"portfólio {m['port']} · fora das listas {m['med']} · sem itens {m['sem']} · "
              f"{m['s']:.1f}s frio / {q['s']:.1f}s cache{' · TRUNCADO' if m['trunc'] else ''}")
        linhas.append(f"| {o} | {m['escopo'][:60]} | {m['editais']} | {m['brutos']} | {m['itens']} | "
                      f"{m['port']} | {m['med']} | {m['sem']} | {m['s']:.1f}s / {q['s']:.1f}s |")
    md = RAIZ / "docs" / "MEDICAO_BUSCA_POR_ORGAO.md"
    with open(md, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"# Medição — busca por órgão (Portão 0)\n\nRodado em "
                f"{datetime.now():%d/%m/%Y %H:%M} por scripts/medicoes/medir_busca_por_orgao.py, "
                f"vocabulário de {len(vocab)} moléculas.\n\n"
                "| órgão | escopo | editais abertos | registros brutos | itens | portfólio | "
                "fora das listas | sem itens | tempo frio / cache |\n"
                "|---|---|---|---|---|---|---|---|---|\n" + "\n".join(linhas) + "\n")
    print(f"\nTabela gravada em {md}")


if __name__ == "__main__":
    main()
