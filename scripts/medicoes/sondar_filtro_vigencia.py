"""Como o filtro de datas de /contratos funciona de verdade? — SÓ LEITURA (18/11/2026).

A carga com janelas de um ano (2026, 2027…) trouxe poucos contratos (EBSERH 106,
MS 217), e a 1ª carga (01/01/2025 → hoje) trouxe só contratos já encerrados.
Hipótese: a API devolve o contrato cuja vigência INTEIRA cabe na janela
(início ≥ dataInicial e fim ≤ dataFinal) — então nenhum contrato que começou em
2025 e termina em 2027 aparece numa janela de um ano.

Este script testa janelas diferentes para a EBSERH e mostra, para cada uma:
quantos contratos, menor/maior início de vigência, assinatura e fim, e quantos
ainda estão vigentes. Não grava nada. ~1 a 3 minutos.

USO: python scripts\\medicoes\\sondar_filtro_vigencia.py
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

ORGAO = "26443"   # EBSERH
JANELAS = [
    ("01/01/2025", "18/11/2026"),
    ("01/01/2026", "31/12/2026"),
    ("01/01/2025", "31/12/2031"),
    ("01/01/2023", "31/12/2031"),
    ("18/11/2026", "18/11/2026"),
]
MAX_PAGINAS = 60


def main() -> int:
    from services.dados_publicos import transparencia_contratos as T
    from services.dados_publicos.comum import nova_sessao
    chave = T.ler_chave()
    if not chave:
        print("Sem TRANSPARENCIA_CHAVE no .env")
        return 1
    cli = T.Cliente(nova_sessao(), chave)
    hoje = date.today().isoformat()
    for ini, fim in JANELAS:
        lista, pag, erro = [], 1, ""
        while pag <= MAX_PAGINAS:
            js = cli.get("/contratos", codigoOrgao=ORGAO, dataInicial=ini, dataFinal=fim, pagina=pag)
            if js is None:
                erro = cli.erros[-1] if cli.erros else "falha"
                break
            if not js:
                break
            lista += js
            pag += 1
        corte = " (parou no teto de páginas)" if pag > MAX_PAGINAS else ""
        print(f"\nJanela {ini} a {fim}: {len(lista)} contratos{corte}{' — ERRO: ' + erro[:150] if erro else ''}")
        if not lista:
            continue
        for campo in ("dataInicioVigencia", "dataAssinatura", "dataFimVigencia", "dataPublicacaoDOU"):
            vals = sorted(str(c.get(campo) or "")[:10] for c in lista if c.get(campo))
            if vals:
                print(f"   {campo:<20} menor {vals[0]}  maior {vals[-1]}  ({len(vals)} preenchidos)")
        vig = sum(1 for c in lista if str(c.get("dataFimVigencia") or "")[:10] > hoje)
        print(f"   vigentes hoje (fim > {hoje}): {vig}")
    print("\nCampos de um contrato:", sorted(lista[0].keys()) if lista else "—")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
