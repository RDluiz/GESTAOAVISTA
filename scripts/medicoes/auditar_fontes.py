"""Auditoria de completude de TODAS as fontes externas, Brasil todo — SÓ LEITURA (19/11/2026).

Não acessa a rede: lê o que cada coleta registrou no banco (dp_licitacao_coletas,
dp_coletas, dp_tf_coletas) e aponta, por UF e fonte:
  · INCOMPLETO   — a última leitura não fechou (e o motivo que a fonte deu);
  · PARADO       — mês incompleto que não é relido há mais de 7 dias (buraco que
                   a rotina não volta a buscar);
  · SEM RESULTADO— órgão do estado que não lança vencedor no PNCP (o estado só
                   tem a Pesquisa de Preço; candidato a leitor do portal estadual);
  · ZERO         — leitura "completa" com 0 itens gravados nos dois anos.
Salva também em logs\\auditoria_fontes_AAAAMMDD.txt.

USO: python scripts\\medicoes\\auditar_fontes.py
"""
from __future__ import annotations

import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DIAS_PARADO = 7


def main() -> int:
    banco = RAIZ / "dados.db"
    conn = sqlite3.connect(f"file:{banco}?mode=ro", uri=True)
    hoje = date.today()
    out: list[str] = []
    p = out.append

    p(f"Auditoria das fontes externas — {datetime.now():%d/%m/%Y %H:%M}")
    p("=" * 78)

    p("\n1) VENCEDORES E PREÇOS (por UF e fonte)")
    linhas = conn.execute("SELECT uf, fonte, ano, completo, gravados, detalhe, coletado_em "
                          "FROM dp_licitacao_coletas ORDER BY uf, fonte, ano").fetchall()
    por = {}
    for uf, fonte, ano, comp, grav, det, em in linhas:
        por.setdefault((uf, fonte), []).append((ano, comp, grav or 0, det or "", em or ""))
    for (uf, fonte), anos in sorted(por.items()):
        marcas = []
        if any(not c for _a, c, *_ in anos):
            marcas.append("INCOMPLETO")
        if fonte != "comprasgov_preco" and all(g == 0 for _a, _c, g, *_ in anos):
            marcas.append("ZERO")
        det = " | ".join(d for *_x, d, _e in anos)
        if "não lança resultado no PNCP" in det:
            marcas.append("SEM RESULTADO NO PNCP (algum órgão)")
        if marcas:
            p(f"   {uf} {fonte}: {', '.join(marcas)} — " +
              "; ".join(f"{a}: {g} gravados{'' if c else ' (incompleto)'}" for a, c, g, *_ in anos))
            if "INCOMPLETO" in marcas:
                p(f"      motivo: {det[:300]}")

    p("\n2) PORTAIS ESTADUAIS DE DESPESA (mês a mês)")
    limite = (hoje - timedelta(days=DIAS_PARADO)).isoformat()
    for uf, fonte, ok, tot, ultima in conn.execute(
            "SELECT uf, fonte, SUM(completo), COUNT(*), MAX(coletado_em) FROM dp_coletas GROUP BY uf, fonte"):
        p(f"   {uf} {fonte}: {ok} de {tot} meses completos · última leitura {str(ultima)[:10]}")
    for uf, fonte, am, det, em in conn.execute(
            "SELECT uf, fonte, ano_mes, detalhe, coletado_em FROM dp_coletas WHERE completo=0 ORDER BY uf, ano_mes"):
        if re.search(r"n[ãa]o h[áa] CSV|n[ãa]o publica\b", str(det), re.I):
            estado = "a fonte não publica"
        elif re.search(r"ainda n[ãa]o publicad", str(det), re.I):
            estado = "aguardando publicação"
        else:
            estado = "PARADO" if (em or "") < limite else "incompleto"
        p(f"      {estado}: {uf} {am} — {str(det)[:120]} (lido em {str(em)[:10]})")

    p("\n3) CONTRATOS FEDERAIS (Portal da Transparência)")
    for orgao, comp, lidos, pags, det, em in conn.execute(
            "SELECT orgao, completo, lidos, paginas, detalhe, coletado_em FROM dp_tf_coletas"):
        p(f"   órgão {orgao}: {'completo' if comp else 'INCOMPLETO'} · {lidos} lidos · {str(em)[:16]}"
          f"{' — ' + str(det)[:120] if det else ''}")
    conn.close()

    texto = "\n".join(out)
    print(texto)
    (RAIZ / "logs").mkdir(exist_ok=True)
    arq = RAIZ / "logs" / f"auditoria_fontes_{hoje:%Y%m%d}.txt"
    arq.write_text(texto, encoding="utf-8")
    print(f"\nSalvo em {arq}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
