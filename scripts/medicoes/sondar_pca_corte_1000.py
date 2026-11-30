"""O corte de 1.000 itens do Plano de Compras é da publicação ou da leitura? — SÓ LEITURA (20/11/2026).

SES-PE, HEMOPE e uma unidade do Estado do Ceará declaram exatamente 1.000 itens
no PCA 2026. Para cada unidade com 1.000 itens, este script mede:
  A) itens lidos com páginas de 500 (como o leitor) e com páginas de 100 até a
     página 20 — se a de 100 passar de 1.000, o corte é da paginação;
  B) maior "numeroItem" e buracos na numeração — item 1.001+ ou buracos = há
     itens que não vieram;
  C) soma do valor dos itens × valor total que a unidade declara — soma menor
     que o declarado = faltam itens.
Não grava nada. Salva em logs\\sondagem_pca_corte.txt. ~2 a 5 min.

USO: python scripts\\medicoes\\sondar_pca_corte_1000.py
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

ORGAOS = [("10572048000390", "SES-PE"), ("10564953000136", "HEMOPE"), ("07954480000179", "Estado do Ceará")]
ANO = 2026
saida: list[str] = []


def p(*a):
    t = " ".join(str(x) for x in a)
    print(t, flush=True)
    saida.append(t)


def ler(P, s, cnpj, seq, tamanho, max_pag):
    c = f"/orgaos/{cnpj}/pca/{ANO}/{seq}/itens"
    out, ult = [], ""
    for pag in range(1, max_pag + 1):
        r = P._get(s, c, pagina=pag, tamanhoPagina=tamanho)
        ult = f"p{pag}: HTTP {r.status_code}"
        if r.status_code != 200:
            break
        lote = r.json()
        if isinstance(lote, dict):
            lote = lote.get("data") or lote.get("itens") or []
        if not lote:
            break
        out.extend(lote)
        if len(lote) < tamanho:
            break
    return out, ult


def main() -> int:
    from services.dados_publicos import pca as P
    from services.dados_publicos.comum import nova_sessao
    s = nova_sessao()
    for cnpj, nome in ORGAOS:
        p(f"\n=== {nome} ({cnpj}) {ANO}")
        cab = P.consolidado(s, cnpj, ANO)
        if not cab:
            p("   sem plano")
            continue
        total = int(cab.get("quantidadeItens") or cab.get("quantidade") or 0)
        p(f"   consolidado: {total} itens · R$ {cab.get('valorTotal')}")
        uns = P.unidades(s, cnpj, ANO, total)
        p(f"   {len(uns)} unidades · soma declarada {sum(u.quantidade_fonte for u in uns)} itens")
        for u in uns:
            if u.quantidade_fonte < 1000:
                continue
            p(f"\n   unidade {u.sequencial} — {u.nome}: declara {u.quantidade_fonte} itens, R$ {u.valor_fonte:,.2f}")
            a500, f500 = ler(P, s, cnpj, u.sequencial, 500, 10)
            a100, f100 = ler(P, s, cnpj, u.sequencial, 100, 20)
            p(f"      A) páginas de 500: {len(a500)} itens (parou em {f500}) · de 100: {len(a100)} (parou em {f100})")
            nums = sorted(int(x.get("numeroItem") or 0) for x in (a100 if len(a100) >= len(a500) else a500))
            if nums:
                faltam = sorted(set(range(1, nums[-1] + 1)) - set(nums))
                p(f"      B) numeroItem de {nums[0]} a {nums[-1]} · buracos na numeração: {len(faltam)}"
                  f"{' (ex.: ' + ', '.join(map(str, faltam[:10])) + ')' if faltam else ''}")
            itens = a100 if len(a100) >= len(a500) else a500
            soma = sum(float(x.get("valorTotal") or 0) for x in itens)
            dif = u.valor_fonte - soma
            p(f"      C) soma dos itens R$ {soma:,.2f} × declarado R$ {u.valor_fonte:,.2f} → diferença R$ {dif:,.2f}"
              f" ({100 * dif / u.valor_fonte:.1f}% do declarado)" if u.valor_fonte else "      C) unidade sem valor declarado")
            if itens:
                p(f"      campos de um item: {sorted(itens[0].keys())}")
    (RAIZ / "logs").mkdir(exist_ok=True)
    (RAIZ / "logs" / "sondagem_pca_corte.txt").write_text("\n".join(saida), encoding="utf-8")
    p("\nSalvo em logs\\sondagem_pca_corte.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
