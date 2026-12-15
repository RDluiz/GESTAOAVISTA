"""Investigação SÓ LEITURA dos empenhos (15/12/2026, projeto "fidelidade dos valores").

Para cada hipótese do spec, imprime a evidência que decide se o erro é NOSSO (corrigir na leitura)
ou DA FONTE (rotular e seguir):
  (a) anulações sem origem: por mês e se existe empenho anterior do mesmo (fornecedor_raiz, processo);
  (b) pago acima do empenhado: por UF/fonte, razão pago/valor, e colisão de nº de empenho (mesmo
      órgão+número em anos diferentes);
  (c) empenho repetido na mesma fonte: idênticos ou lotes legítimos (diferem em data/processo/descrição).

Uso: python scripts/investigar_empenhos.py [--uf PB] [--banco CAMINHO]
Abre o banco em mode=ro&immutable=1 — nunca grava (CLAUDE.md: dados.db é produção).
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def abrir(banco: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{banco.as_posix()}?mode=ro&immutable=1", uri=True)


def anulacoes_orfas(c, uf: str) -> list[str]:
    out = ["(a) ANULAÇÕES SEM ORIGEM (mesma UF, nº e órgão)"]
    base = ("FROM dp_compras a WHERE a.uf=? AND a.tipo='anulacao' AND NOT EXISTS (SELECT 1 FROM dp_compras e "
            "WHERE e.tipo='empenho' AND e.uf=a.uf AND e.num_empenho=a.num_empenho AND e.orgao=a.orgao)")
    tot = c.execute(f"SELECT COUNT(*), COALESCE(SUM(ABS(a.valor)),0) {base}", (uf,)).fetchone()
    out.append(f"  total: {tot[0]} anulações, R$ {tot[1]:,.2f}")
    out.append("  por mês da anulação (ano_mes):")
    for am, n, v in c.execute(f"SELECT COALESCE(a.ano_mes,'?'), COUNT(*), SUM(ABS(a.valor)) {base} GROUP BY 1 ORDER BY 1", (uf,)):
        out.append(f"    {am}: {n:>5}  R$ {v:,.2f}")
    # A herança (_herdar_anulacoes) casa por (fornecedor_raiz, processo): existe empenho anterior?
    com_origem = c.execute(
        f"SELECT COUNT(*) {base} AND EXISTS (SELECT 1 FROM dp_compras e WHERE e.tipo='empenho' AND e.uf=a.uf "
        "AND e.fornecedor_raiz=a.fornecedor_raiz AND COALESCE(e.processo,'')<>'' AND e.processo=a.processo "
        "AND e.data<=a.data)", (uf,)).fetchone()[0]
    out.append(f"  com empenho anterior do mesmo (fornecedor_raiz, processo): {com_origem}")
    out.append(f"  sem NENHUM candidato (origem fora da base, p.ex. empenho de 2024 antes do corte de 2025): {tot[0]-com_origem}")
    return out


def pago_acima(c, uf: str) -> list[str]:
    out = ["(b) PAGO ACIMA DO EMPENHADO (tolerância R$ 0,01)"]
    out.append("  por fonte:  n | razão pago/valor (mín / mediana-ish / máx) | excesso R$")
    for fonte, n, rmin, rmax, exc in c.execute(
            "SELECT fonte, COUNT(*), MIN(valor_pago/valor), MAX(valor_pago/valor), SUM(valor_pago-valor) FROM dp_compras "
            "WHERE uf=? AND tipo='empenho' AND valor>0 AND ROUND(COALESCE(valor_pago,0)-valor,2)>0.01 GROUP BY fonte", (uf,)):
        out.append(f"    {fonte}: {n} | {rmin:.3f} .. {rmax:.3f} | R$ {exc:,.2f}")
    dias = c.execute(
        "SELECT SUBSTR(data,9,2), COUNT(*) FROM dp_compras WHERE uf=? AND tipo='empenho' AND valor>0 "
        "AND ROUND(COALESCE(valor_pago,0)-valor,2)>0.01 GROUP BY 1 ORDER BY 2 DESC LIMIT 3", (uf,)).fetchall()
    out.append(f"  dia do mês mais comum nesses empenhos (dia, n): {dias}  (dia 01 sempre = agregado mensal da fonte)")
    # colisão de número: mesmo órgão+nº com datas em anos diferentes, entre os pagos-acima
    col = c.execute(
        "SELECT COUNT(*) FROM (SELECT p.orgao, p.num_empenho FROM dp_compras p WHERE p.uf=? AND p.tipo='empenho' "
        "AND p.valor>0 AND ROUND(COALESCE(p.valor_pago,0)-p.valor,2)>0.01 AND COALESCE(p.num_empenho,'')<>'' "
        "AND EXISTS (SELECT 1 FROM dp_compras o WHERE o.uf=p.uf AND o.tipo='empenho' AND o.orgao=p.orgao "
        "AND o.num_empenho=p.num_empenho AND SUBSTR(o.data,1,4)<>SUBSTR(p.data,1,4)) GROUP BY 1,2)", (uf,)).fetchone()[0]
    out.append(f"  grupos pago-acima cujo (órgão, nº) também aparece em OUTRO ano (colisão de número): {col}")
    return out


def repetidos(c, uf: str) -> list[str]:
    out = ["(c) EMPENHO REPETIDO NA MESMA FONTE (fonte, nº, órgão, valor)"]
    g = ("FROM dp_compras WHERE uf=? AND tipo='empenho' AND COALESCE(num_empenho,'')<>'' "
         "GROUP BY fonte, num_empenho, orgao, ROUND(valor,2) HAVING COUNT(*)>1")
    n = c.execute(f"SELECT COUNT(*), COALESCE(SUM(k-1),0) FROM (SELECT COUNT(*) k {g})", (uf,)).fetchone()
    out.append(f"  grupos: {n[0]}, linhas além da primeira: {n[1]}")
    # contagem por critério (SQLite não aninha agregados): usa subconsulta
    q = ("SELECT SUM(d>1), SUM(p>1), SUM(s>1), COUNT(*) FROM (SELECT COUNT(DISTINCT data) d, "
         "COUNT(DISTINCT COALESCE(processo,'')) p, COUNT(DISTINCT COALESCE(descricao,'')) s " + g + ")")
    d, p, s, t = c.execute(q, (uf,)).fetchone()
    out.append(f"  grupos que diferem em data: {d or 0} | em processo: {p or 0} | em descrição: {s or 0} (de {t})")
    out.append("  idênticos nos três = duplicata provável; os demais podem ser lote legítimo.")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--uf", required=True)
    ap.add_argument("--banco", default=str(RAIZ / "dados.db"))
    a = ap.parse_args(argv)
    c = abrir(Path(a.banco))
    for bloco in (anulacoes_orfas, pago_acima, repetidos):
        print("\n".join(bloco(c, a.uf.upper())))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
