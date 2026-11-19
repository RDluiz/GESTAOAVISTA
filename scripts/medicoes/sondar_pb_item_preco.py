"""Item × vencedor/preço da API da PB batem? — SÓ LEITURA (18/11/2026).

Caso: pregão 047/2026 da SEAD-PB (processo 19.000.000101.2025, PNCP
08761140000194-1-000113/2026). Na tela, MEPOLIZUMABE aparece vencido pela
Cristália a R$ 41,30 (estimado R$ 2.025,83) — e o homologado de cada linha bate
com o ESTIMADO de outro item do mesmo pregão. No banco, ~30% das linhas da PB
têm preço homologado absurdo (>3× ou <1/10 do estimado).

Este script mostra, lado a lado:
  1) as linhas CRUAS da API da PB para esse processo (todos os campos);
  2) o resultado OFICIAL do PNCP, item a item (descrição, estimado, vencedor, preço).
Não grava nada no banco. Saída também em logs\\sondagem_pb_preco.txt. ~1 a 3 min.

USO: python scripts\\medicoes\\sondar_pb_item_preco.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

PROCESSO = "19.000.000101.2025"
ANOS = (2025, 2026)
PNCP_CNPJ, PNCP_ANO, PNCP_SEQ = "08761140000194", 2026, 113
PNCP = "https://pncp.gov.br/api/pncp/v1"

saida: list[str] = []


def p(*a):
    t = " ".join(str(x) for x in a)
    print(t)
    saida.append(t)


def main() -> int:
    from services.dados_publicos import pb
    from services.dados_publicos.comum import nova_sessao
    s = nova_sessao()

    p(f"=== 1) API da PB — itens do processo {PROCESSO}")
    linhas = []
    for ano in ANOS:
        try:
            todas = pb._todas_as_paginas(s, "/compras/itens_contratacoes", {"ano": ano})
        except Exception as e:  # noqa: BLE001
            p(f"   ano {ano}: ERRO {e}")
            continue
        achadas = [x for x in todas if str(x.get("nuProcesso") or "").strip() == PROCESSO]
        p(f"   ano {ano}: {len(todas)} linhas na fonte, {len(achadas)} deste processo")
        linhas += achadas
    if linhas:
        p("   campos:", sorted(linhas[0].keys()))
        for x in linhas:
            p("   " + json.dumps(x, ensure_ascii=False))

    p(f"\n=== 2) PNCP oficial — {PNCP_CNPJ}/{PNCP_ANO}/{PNCP_SEQ}")
    base = f"{PNCP}/orgaos/{PNCP_CNPJ}/compras/{PNCP_ANO}/{PNCP_SEQ}"
    try:
        r = s.get(f"{base}/itens", params={"pagina": 1, "tamanhoPagina": 500}, timeout=60)
        itens = r.json() if r.status_code == 200 else []
        if r.status_code != 200:
            p(f"   itens: HTTP {r.status_code}")
    except Exception as e:  # noqa: BLE001
        p(f"   itens: ERRO {e}")
        itens = []
    for it in itens:
        n = it.get("numeroItem")
        linha = (f"   item {n:>3} | {str(it.get('descricao') or '')[:70]:<70} | qtd {it.get('quantidade')} "
                 f"| est {it.get('valorUnitarioEstimado')}")
        if it.get("temResultado"):
            try:
                rr = s.get(f"{base}/itens/{n}/resultados", timeout=60)
                for res in (rr.json() if rr.status_code == 200 else []):
                    linha += (f" | VENCEDOR {res.get('nomeRazaoSocialFornecedor')} "
                              f"({res.get('niFornecedor')}) a {res.get('valorUnitarioHomologado')}")
            except Exception as e:  # noqa: BLE001
                linha += f" | resultado: ERRO {e}"
        else:
            linha += " | sem resultado"
        p(linha)

    (RAIZ / "logs").mkdir(exist_ok=True)
    (RAIZ / "logs" / "sondagem_pb_preco.txt").write_text("\n".join(saida), encoding="utf-8")
    p("\nSalvo em logs\\sondagem_pb_preco.txt — mande esse arquivo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
