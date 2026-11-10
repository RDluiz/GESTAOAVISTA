"""Tabela dos 11 'coberto' de 2026 da 1ª rodada × status atual.

A 4ª pré-conferência pediu a lista, linha a linha, dos 11 itens que estavam
`coberto` em 2026 antes das rodadas de ajuste, com o status novo e o motivo
(saldo consumido por quais itens).

A lista é reconstruída com a lógica da 1ª rodada sobre a base atual:
apresentação sem unidade/ésteres, equivalência CAPS/COMPR, PEÇA/ADESIVO,
FRASCO/AMPOLA/FA, saldo sem rateio compartilhado. A reconstrução fecha em 11,
o mesmo número da rodada anterior.

Uso (somente leitura):
    python scripts/medicoes/comparar_coberto_2026.py
    python scripts/medicoes/comparar_coberto_2026.py --db dados.db
"""
import argparse
import json
import sqlite3
import sys
from collections import Counter
from datetime import date
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

EQUIV_1A = {
    "CAPSULA": {"CAPSULA", "COMPRIMIDO"}, "COMPRIMIDO": {"CAPSULA", "COMPRIMIDO"},
    "PECA": {"PECA", "ADESIVO"}, "ADESIVO": {"PECA", "ADESIVO"},
    "FRASCO": {"FRASCO", "AMPOLA", "FRASCO_AMPOLA"},
    "AMPOLA": {"FRASCO", "AMPOLA", "FRASCO_AMPOLA"},
    "FRASCO_AMPOLA": {"FRASCO", "AMPOLA", "FRASCO_AMPOLA"},
}
COBERTOS = ("coberto", "coberto_estado", "coberto_apresentacao_diferente",
            "apresentacao_nao_conferida", "saldo_nao_conferido")


def _equiv(a, b) -> bool:
    return bool(a and b and (a == b or b in EQUIV_1A.get(a, set())))


def _rel_1a(a, b) -> str:
    """Relação de apresentação da 1ª rodada (sem unidade/ésteres/nao_conferida)."""
    if a.dose_mg is not None and b.dose_mg is not None:
        if a.dose_mg != b.dose_mg or a.prolongada != b.prolongada:
            return "divergente"
        if a.forma and b.forma:
            return "exato" if a.forma == b.forma else "divergente"
        return "inferido"
    if a.forma and b.forma and a.forma != b.forma:
        return "divergente"
    return "nao_identificada"


def _coberto_1a(conn) -> list[dict]:
    from services import apresentacao as A
    from services.dados_publicos import cruzamento as C

    rows = [dict(r) for r in conn.execute(
        """SELECT cnpj, ano, sequencial, numero_item, descricao, quantidade,
                  unidade_fornecimento, data_referencia, detalhe
           FROM dp_pca_cobertura WHERE ano=2026""")]
    out = []
    for r in rows:
        det = json.loads(r["detalhe"] or "[]")
        if not det:
            continue
        best = det[0]
        plan = A.analisar(r["descricao"] or "", unidade="")
        ct = A.analisar(best.get("descricao_contrato") or "", unidade="")
        rel = _rel_1a(plan, ct)
        ref = date.fromisoformat(r["data_referencia"])
        uni = C.unidade_pca(r["unidade_fornecimento"])
        validos = []
        for d in det:
            try:
                vd = date.fromisoformat((d.get("vigencia") or "")[:10])
            except ValueError:
                continue
            if vd >= ref:
                validos.append(d)
        if not validos:
            continue
        try:
            bv = date.fromisoformat((best.get("vigencia") or "")[:10])
        except ValueError:
            bv = None
        if bv and bv < date(2026, 1, 1):
            continue
        conf = [d for d in validos if _equiv(
            uni, C.unidade_contrato(d.get("descricao_contrato") or "")["unidade"])]
        saldo_total = sum(float(d.get("saldo") or 0) for d in conf)
        qtd = float(r["quantidade"] or 0)
        zero = all(float(d.get("saldo") or 0) <= 0 for d in validos)
        if rel == "divergente":
            continue
        if zero or (conf and qtd and saldo_total < qtd):
            continue
        if best.get("nivel") == "estado":
            continue
        r["_contrato_item"] = best.get("item") or ""
        r["_contrato"] = best.get("contrato") or ""
        out.append(r)
    return out


def _cadeia(conn, row) -> str:
    """Quem consumiu o saldo do item de contrato antes desta linha."""
    atual = conn.execute(
        """SELECT contrato_item_id, contrato, status, motivo, saldo_disponivel
           FROM dp_pca_cobertura
           WHERE cnpj=? AND ano=? AND sequencial=? AND numero_item=?""",
        (row["cnpj"], row["ano"], row["sequencial"], row["numero_item"])).fetchone()
    if not atual:
        return "fora da cobertura atual"
    item_id = atual[0]
    if not item_id:
        return "sem item de contrato"
    grupo = conn.execute(
        """SELECT numero_item, data_desejada, quantidade, status, saldo_disponivel
           FROM dp_pca_cobertura WHERE contrato_item_id=?
           ORDER BY data_desejada, numero_item""", (item_id,)).fetchall()
    antes, achou = [], False
    for num, data, qtd, status, disp in grupo:
        if int(num) == int(row["numero_item"]) and data == (
                conn.execute("SELECT data_desejada FROM dp_pca_cobertura "
                             "WHERE cnpj=? AND ano=? AND sequencial=? AND numero_item=?",
                             (row["cnpj"], row["ano"], row["sequencial"],
                              row["numero_item"])).fetchone()[0]):
            achou = True
            break
        if status in COBERTOS:
            antes.append(f"#{num} {qtd:g} ({data})")
    if not achou:
        # fallback: lista até encontrar o próprio número
        antes = []
        for num, data, qtd, status, disp in grupo:
            if int(num) == int(row["numero_item"]):
                break
            if status in COBERTOS:
                antes.append(f"#{num} {qtd:g} ({data})")
    return (" → ".join(antes) + " consumiram antes") if antes else "nenhum consumo anterior"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    a = ap.parse_args(argv)
    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        antigos = _coberto_1a(con)
        print(f"coberto na 1ª rodada (2026): {len(antigos)}")
        print()
        print("| # | item | contrato | qtd | status atual | motivo | consumo anterior |")
        print("|---:|---|---|---:|---|---|---|")
        for r in antigos:
            atual = con.execute(
                """SELECT status, motivo FROM dp_pca_cobertura
                   WHERE cnpj=? AND ano=? AND sequencial=? AND numero_item=?""",
                (r["cnpj"], r["ano"], r["sequencial"], r["numero_item"])).fetchone()
            status = atual["status"] if atual else "fora da cobertura"
            motivo = atual["motivo"] if atual else ""
            print(f"| {r['numero_item']} | {r['descricao'][:55].replace('|', '/')} | "
                  f"{r['_contrato']} | {r['quantidade']:g} | {status} | {motivo} | "
                  f"{_cadeia(con, r)} |")
        atuais = Counter(row[0] for row in con.execute(
            "SELECT status FROM dp_pca_cobertura WHERE ano=2026"))
        print()
        print("status atuais 2026:", dict(sorted(atuais.items())))
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
