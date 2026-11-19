"""Relê os vencedores e preços da PB com o par item × resultado do PNCP — 18/11/2026.

A API de compras da PB embaralha item e resultado (ex.: MEPOLIZUMABE "vencido"
pela Cristália a R$ 41,30, que era a SOMATROPINA). O leitor agora tira o par do
PNCP oficial; este script faz a primeira leitura e troca as linhas antigas.
1ª vez: ~10 a 20 min (confere ~330 processos no PNCP). Depois a rotina diária
só confere o que é novo ou recente. Pode rodar com o sistema aberto.

USO: python scripts\\corrigir_pb_vencedores.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _contar(db):
    conn = db.get_connection()
    try:
        tot = conn.execute("SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte='pb_compras'").fetchone()[0]
        absurdo = conn.execute(
            "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte='pb_compras' AND valor_unit_estimado>0 "
            "AND valor_unit_homologado>0 AND (valor_unit_homologado>valor_unit_estimado*3 "
            "OR valor_unit_homologado<valor_unit_estimado/10)").fetchone()[0]
        mepo = conn.execute(
            "SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte='pb_compras' AND descricao LIKE 'MEPOLIZUMABE%' "
            "AND fornecedor_nome LIKE 'CRIST%'").fetchone()[0]
    finally:
        conn.close()
    return tot, absurdo, mepo


def main() -> int:
    import database
    from services.dados_publicos import licitacoes as L
    db = database.DatabaseManager()
    antes = _contar(db)
    print(f"ANTES : {antes[0]} linhas da PB · {antes[1]} com preço absurdo · mepolizumabe/Cristália: {antes[2]}")
    r = L.atualizar(db, "PB", progresso=lambda t: print("  ", t, flush=True))
    depois = _contar(db)
    print(f"DEPOIS: {depois[0]} linhas da PB · {depois[1]} com preço absurdo · mepolizumabe/Cristália: {depois[2]}")
    print(f"completo: {r.get('completo')} · gravados: {r.get('gravados')} · antigas trocadas: {r.get('substituidas', 0)}")
    for ano, a in (r.get("anos") or {}).items():
        print(f"   {ano}: {a}")
    if not r.get("completo"):
        print("Leitura INCOMPLETA (PNCP ou PB fora do ar?) — nada antigo foi apagado. Rode de novo mais tarde.")
    return 0 if r.get("completo") else 1


if __name__ == "__main__":
    raise SystemExit(main())
