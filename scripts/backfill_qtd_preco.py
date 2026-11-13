"""Backfill de quantidade e preço nas linhas da Prospecção (06/10/2026).

POR QUE EXISTE
--------------
A conferência de itens baixava o item COM quantidade e preço, usava só a
descrição para confirmar a molécula e descartava os números (corrigido em
`oportunidades_service._completar_numeros_do_item`). As linhas gravadas ANTES
dessa correção ficaram com 0 — medido: 22.336 linhas `confirmado_por='item'`,
nenhuma com quantidade ou valor.

O `pncp_itens_cache` guarda o JSON cru dos itens dessas contratações, com
`quantidade`, `valorUnitarioEstimado` e `valorTotal`. Então o conserto do
passado é OFFLINE: zero requisição ao PNCP.

REGRAS
------
· Usa a MESMA régua da conferência (`grupos_de_uma_molecula` +
  `bate_grupo_tolerante`). Escrever uma régua nova aqui faria o backfill
  discordar da varredura — é o erro clássico da casa (ver `molecula_norm`).
· Só preenche campo ZERADO. Nunca sobrescreve valor homologado.
· Nunca calcula: `valorTotal` ausente NÃO vira quantidade × unitário.
· Só UPDATE dos três campos. Nenhum DELETE, não toca em `visto`,
  `primeira_vez_em` nem `data_varredura`.
· `--dry-run` é o PADRÃO. Para gravar, `--aplicar`.

USO
    python scripts/backfill_qtd_preco.py            # simula e reporta
    python scripts/backfill_qtd_preco.py --aplicar  # grava
"""
import argparse
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.pncp_service import (  # noqa: E402
    bate_grupo_tolerante, desempacotar_itens, grupos_de_uma_molecula,
)
from services.molecula_norm import norm as _norm  # noqa: E402

CAMPOS = (("quantidade", "quantidade"),
          ("preco_unitario", "valorUnitarioEstimado"),
          ("valor_total", "valorTotal"))


def _num(v):
    try:
        n = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    return n if n > 0 else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--banco", default="dados.db")
    ap.add_argument("--aplicar", action="store_true",
                    help="grava de verdade (sem isto, só simula)")
    ap.add_argument("--exemplos", type=int, default=10)
    args = ap.parse_args()

    con = sqlite3.connect(args.banco)
    con.row_factory = sqlite3.Row

    # Índice do cache por número de controle do PNCP.
    cache = {}
    for r in con.execute("SELECT numero_controle_pncp, itens FROM pncp_itens_cache "
                         "WHERE COALESCE(numero_controle_pncp,'') <> ''"):
        try:
            # 10/11/2026: a coluna pode estar comprimida (pncp_service.desempacotar_itens).
            cache[r["numero_controle_pncp"]] = json.loads(desempacotar_itens(r["itens"]) or "[]")
        except Exception:
            continue

    alvo = con.execute(
        "SELECT id, numero_controle, principio_ativo, quantidade, preco_unitario, valor_total "
        "FROM pncp_prospeccao "
        "WHERE confirmado_por = 'item' AND COALESCE(quantidade,0) = 0"
    ).fetchall()

    casou, sem_cache, sem_item, atualizar = 0, 0, 0, []
    ex_casou, ex_sem_cache, ex_sem_item = [], [], []

    for linha in alvo:
        itens = cache.get(linha["numero_controle"])
        if itens is None:
            sem_cache += 1
            if len(ex_sem_cache) < args.exemplos:
                ex_sem_cache.append(f'{linha["principio_ativo"][:30]} | {linha["numero_controle"]}')
            continue
        grupos = grupos_de_uma_molecula(linha["principio_ativo"])
        achado = None
        if grupos:
            for it in itens:
                texto = _norm(str(it.get("descricao") or ""))
                if texto and bate_grupo_tolerante(texto, grupos, ja_normalizado=True):
                    achado = it
                    break
        if achado is None:
            sem_item += 1
            if len(ex_sem_item) < args.exemplos:
                ex_sem_item.append(f'{linha["principio_ativo"][:30]} | {linha["numero_controle"]}')
            continue

        novos = {}
        for destino, origem in CAMPOS:
            if _num(linha[destino]) > 0:      # já tem (homologado) — não mexe
                continue
            v = _num(achado.get(origem))
            if v > 0:
                novos[destino] = v
        if not novos:
            sem_item += 1
            continue
        casou += 1
        atualizar.append((linha["id"], novos))
        if len(ex_casou) < args.exemplos:
            ex_casou.append(
                f'{linha["principio_ativo"][:28]:30} qtd={novos.get("quantidade", 0):>12,.0f} '
                f'unit={novos.get("preco_unitario", 0):>12,.2f} total={novos.get("valor_total", 0):>16,.2f}')

    print(f"linhas candidatas (confirmado_por='item' e quantidade=0): {len(alvo)}")
    print(f"  contratação ausente do cache ....... {sem_cache}")
    print(f"  no cache, item não casou ........... {sem_item}")
    print(f"  COM NÚMEROS PARA GRAVAR ............ {casou}")
    for titulo, ex in (("exemplos que casaram", ex_casou),
                       ("exemplos sem cache", ex_sem_cache),
                       ("exemplos sem item", ex_sem_item)):
        if ex:
            print(f"\n{titulo}:")
            for e in ex:
                print("   ", e)

    if not args.aplicar:
        print("\n(simulação — nada gravado. Use --aplicar para gravar.)")
        return

    cur = con.cursor()
    for id_, novos in atualizar:
        sets = ", ".join(f"{k}=?" for k in novos)
        cur.execute(f"UPDATE pncp_prospeccao SET {sets} WHERE id=?",
                    (*novos.values(), id_))
    con.commit()
    print(f"\nGRAVADO: {len(atualizar)} linhas atualizadas.")


if __name__ == "__main__":
    main()
