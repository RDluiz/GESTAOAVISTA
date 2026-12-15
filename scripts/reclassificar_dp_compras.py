"""Reclassifica os empenhos já gravados em dp_compras — 15/12/2026.

CONTEXTO: o acalabrutinibe da PB apareceu com R$ 4.470.213,00 em "Empenhos dos estados"
(o mercado real era diferente). Duas falhas de classificação, corrigidas no código
(services/dados_publicos/comum.py), só valem para coletas FUTURAS; este script corrige
o que já está gravado:

  1. ANULAÇÃO gravada como empenho — "CANCELAMENTO DO VALOR...", "EMPENHO DE ANULACAO...",
     "O EMPENHO N X FOI TOTALMENTE ANULADO", "ANUALACAO"... (453 linhas, R$ 13 mi).
     Passam a tipo='anulacao' (herdam a molécula do empenho original, como as demais).
  2. MOLÉCULA COLADA NA DOSE — "ACALABRUTINIBE100 MG" ficava sem molécula (59 empenhos).
  3. GRAFIA ERRADA — "ACALUBRUTINIBE", "DAPAGLIFOZINA", "CIPROFLOXACINA"... (tabela curada em
     services/dados_publicos/variantes_grafia.py; ~780 empenhos).
  4. MESMOS ITENS DA MESMA CONTRATAÇÃO — empenho sem nome de remédio que cita os mesmos
     "ITENS 1 E 2" (mesmo fornecedor e processo) de um empenho que nomeia as moléculas
     (repositorio._herdar_por_itens). O que o texto não prova NÃO é atribuído.

PRINCÍPIO: mexe SÓ no que essas duas falhas explicam. Molécula só é ACRESCENTADA (se o
catálogo de hoje discorda do que está gravado por outro motivo, a linha é contada e
deixada como está). Anulação nunca volta a ser empenho.

O QUE FAZ (padrão: SIMULAÇÃO, não grava nada). COM --aplicar: copia as linhas que vai
alterar (e as anulações das UFs afetadas, que são reherdadas) para
Backups/dp_compras_antes_AAAAMMDD_HHMMSS.db (tabela dp_compras_antes, mesmas colunas —
restaura com INSERT OR REPLACE ... SELECT) e só então grava, numa transação.

USO (na máquina do sistema; avise "banco ocupado" antes e "banco livre" depois;
FECHE o sistema antes de --aplicar):
    python scripts\\reclassificar_dp_compras.py            (simulação)
    python scripts\\reclassificar_dp_compras.py --aplicar
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

LOTE = 500


def planejar(conn, cat) -> dict:
    """Só lê. {'anulacoes': [...], 'moleculas': [...], 'divergentes': n}."""
    from services.dados_publicos import repositorio as R
    from services.dados_publicos.comum import eh_anulacao

    anulacoes, moleculas, divergentes = [], [], 0
    nova_mol: dict = {}
    cur = conn.execute(
        "SELECT id, uf, descricao, elemento, tipo, moleculas, marca, valor, data FROM dp_compras "
        "WHERE tipo IN ('empenho','anulacao')")
    for id_, uf, desc, el, tipo, mols, marca, valor, data in cur:
        if tipo != "empenho":
            continue
        if eh_anulacao(desc or ""):
            anulacoes.append({"id": id_, "uf": uf, "valor": float(valor or 0)})
            continue
        _med, novas, nova_marca = R.classificar(desc or "", el, tipo, cat)
        nova_l = [m for m in novas.split("|") if m]
        antigas = [m for m in (mols or "").split("|") if m]
        if nova_l == antigas:
            continue
        if set(antigas) < set(nova_l):
            moleculas.append({"id": id_, "uf": uf, "valor": float(valor or 0), "descricao": desc or "",
                              "data": data, "antes": antigas, "depois": nova_l, "marca": nova_marca})
            nova_mol[id_] = nova_l
        else:
            divergentes += 1
    # 4) herança por itens, SIMULADA sobre o estado que ficará depois das etapas 1-3
    viram_anul = {x["id"] for x in anulacoes}
    itens = []
    for uf in sorted({r[0] for r in conn.execute("SELECT DISTINCT uf FROM dp_compras")}):
        rows = []
        for id_, raiz, proc, desc, data, mols, valor in conn.execute(
                """SELECT id, fornecedor_raiz, processo, descricao, data, moleculas, valor FROM dp_compras
                   WHERE uf=? AND tipo='empenho' AND COALESCE(descricao,'')<>''""", (uf,)):
            if id_ in viram_anul:
                continue
            rows.append((id_, raiz, proc, desc, data, "|".join(nova_mol[id_]) if id_ in nova_mol else mols))
        valores = {r[0]: r for r in conn.execute("SELECT id, valor FROM dp_compras WHERE uf=?", (uf,))}
        for id_, mols, desc, data in R._decidir_por_itens(rows):
            itens.append({"id": id_, "uf": uf, "valor": float(valores[id_][1] or 0), "moleculas": mols,
                          "descricao": desc, "data": data})
    return {"anulacoes": anulacoes, "moleculas": moleculas, "divergentes": divergentes, "itens": itens}


def aplicar(conn, plano: dict, arquivo_backup) -> dict:
    """Grava o plano. Backup inteiro antes; uma transação; confere a contagem do backup."""
    from services.dados_publicos import rateio as _rateio
    from services.dados_publicos import repositorio as R

    plano.setdefault("itens", [])
    ids = ([x["id"] for x in plano["anulacoes"]] + [x["id"] for x in plano["moleculas"]]
           + [x["id"] for x in plano["itens"]])
    if not ids:
        return {"anulacoes": 0, "moleculas": 0, "itens": 0, "reheradas": 0}
    ufs = sorted({x["uf"] for x in plano["anulacoes"]} | {x["uf"] for x in plano["moleculas"]}
                 | {x["uf"] for x in plano["itens"]})
    precos = R._carregar_precos(conn)

    conn.commit()
    conn.execute("ATTACH DATABASE ? AS bk", (str(arquivo_backup),))
    iso_antigo = conn.isolation_level
    try:
        conn.execute("CREATE TABLE bk.dp_compras_antes AS SELECT * FROM main.dp_compras WHERE 0")
        for i in range(0, len(ids), LOTE):
            lote = ids[i:i + LOTE]
            conn.execute("INSERT INTO bk.dp_compras_antes SELECT * FROM main.dp_compras WHERE id IN (%s)"
                         % ",".join("?" * len(lote)), lote)
        # as anulações das UFs afetadas são reherdadas: entram no backup também
        conn.execute(
            "INSERT INTO bk.dp_compras_antes SELECT * FROM main.dp_compras WHERE tipo='anulacao' AND uf IN (%s) "
            "AND id NOT IN (SELECT id FROM bk.dp_compras_antes)" % ",".join("?" * len(ufs)), ufs)
        conn.commit()
        salvas = conn.execute("SELECT COUNT(*) FROM bk.dp_compras_antes").fetchone()[0]
        if salvas < len(ids):
            raise RuntimeError(f"backup incompleto: {salvas} de {len(ids)} linhas — nada foi alterado")

        conn.isolation_level = None            # transação manual
        conn.execute("BEGIN IMMEDIATE")
        try:
            for x in plano["anulacoes"]:
                conn.execute(
                    "UPDATE main.dp_compras SET tipo='anulacao', medicamento=0, moleculas='', marca='', "
                    "rateio_json='', rateio_base='', rateio_estimado=1, pago_calc=0.0 WHERE id=?", (x["id"],))
            for x in plano["moleculas"]:
                r = _rateio.calcular(x["descricao"], x["depois"], precos, R._data_iso(x["data"]), x["uf"] or "")
                conn.execute(
                    "UPDATE main.dp_compras SET medicamento=1, moleculas=?, marca=COALESCE(NULLIF(marca,''),?), "
                    "rateio_json=?, rateio_base=?, rateio_estimado=? WHERE id=?",
                    ("|".join(x["depois"]), x["marca"] or "", _rateio.json_rateio(r), r["base"], r["estimado"], x["id"]))
            por_itens = R._herdar_por_itens(conn, set(ufs), precos)
            reheradas = R._herdar_anulacoes(conn, set(ufs))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.isolation_level = iso_antigo
        conn.execute("DETACH DATABASE bk")
    return {"anulacoes": len(plano["anulacoes"]), "moleculas": len(plano["moleculas"]),
            "itens": por_itens, "reheradas": reheradas}


def _resumo(plano: dict) -> None:
    an, mo = plano["anulacoes"], plano["moleculas"]
    print(f"anulações gravadas como empenho: {len(an)}  (R$ {sum(x['valor'] for x in an):,.2f})".replace(",", "."))
    for uf, n in sorted(Counter(x["uf"] for x in an).items()):
        print(f"     {uf}: {n}")
    print(f"empenhos que GANHAM molécula (texto colado etc.): {len(mo)}  (R$ {sum(x['valor'] for x in mo):,.2f})".replace(",", "."))
    for x in sorted(mo, key=lambda x: -x["valor"])[:10]:
        print(f"     {x['uf']}  {x['valor']:>14,.2f}  +{sorted(set(x['depois']) - set(x['antes']))}".replace(",", "."))
    it = plano.get("itens", [])
    print(f"empenhos que herdam molécula pelos MESMOS ITENS da contratação: {len(it)}  (R$ {sum(x['valor'] for x in it):,.2f})".replace(",", "."))
    for x in sorted(it, key=lambda x: -x["valor"])[:10]:
        print(f"     {x['uf']}  {x['valor']:>14,.2f}  {x['moleculas']}".replace(",", "."))
    print(f"linhas com molécula diferente por OUTRO motivo (deixadas como estão): {plano['divergentes']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aplicar", action="store_true", help="grava (padrão: só simula)")
    args = ap.parse_args(argv)

    import database
    from caminhos import RAIZ
    from services.dados_publicos import repositorio as R
    db = database.DatabaseManager()
    cat = R.carregar_catalogo(db)
    conn = db.get_connection()
    try:
        plano = planejar(conn, cat)
        _resumo(plano)
        if not args.aplicar:
            print("\nSIMULAÇÃO — nada foi gravado. Feche o sistema e rode com --aplicar.")
            return 0
        destino = RAIZ / "Backups" / ("dp_compras_antes_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".db")
        print("\nbanco ocupado — gravando...")
        r = aplicar(conn, plano, destino)
        print("banco livre.")
        print(f"  {r['anulacoes']} viraram anulação | {r['moleculas']} ganharam molécula | "
              f"{r['itens']} herdaram pelos itens | {r['reheradas']} anulações reherdaram molécula")
        print(f"Backup das linhas alteradas: {destino}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
