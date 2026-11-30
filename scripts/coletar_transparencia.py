"""Carga dos contratos federais vigentes (Portal da Transparência) — 18/11/2026.

Para a CARGA INICIAL (todos os contratos e itens de MS, EBSERH, Exército,
Marinha e Aeronáutica, 27 UFs; ~1 h a 1 h 30). Depois dela, o agendador do
sistema complementa sozinho, 1×/dia (rotina `licitacoes_nacional`).

Pode ser interrompido (Ctrl+C, PC desligado): grava contrato por contrato e,
rodando de novo, continua dos que faltam. Pode rodar com o sistema aberto.

USO (no Windows, na pasta do sistema):
    python scripts\\coletar_transparencia.py
    python scripts\\coletar_transparencia.py --itens 500     # só uma fatia
Precisa de TRANSPARENCIA_CHAVE no .env. A chave nunca é impressa.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--itens", type=int, default=100000,
                    help="máximo de contratos com itens a ler nesta execução (padrão: todos)")
    args = ap.parse_args(argv)

    import database
    from services.dados_publicos import transparencia_contratos as TC

    db = database.DatabaseManager()
    t0 = time.time()

    def progresso(texto):
        print(f"[{time.time() - t0:6.0f}s] {texto}", flush=True)

    r = TC.atualizar(db, progresso=progresso, limite_itens=args.itens, forcar=True)
    if r.get("erro"):
        print(f"\nNÃO RODOU: {r['erro']}")
        return 1
    print("\nContratos por órgão:")
    for cod, o in r["orgaos"].items():
        print(f"  {o['nome']:<26} {o['contratos']:>6} contratos  novos {o['novos']:>5}  "
              f"{'completo' if o['completo'] else 'INCOMPLETO (rode de novo)'}")
    it = r["itens"]
    print(f"\nItens: {it['contratos_lidos']} contratos lidos · {it['gravados']} itens de medicamento gravados · "
          f"{it['ja_na_pesquisa_de_preco']} já existiam (ganharam a vigência) · {it['descartados']} descartados "
          f"(não medicamento) · {it['erros']} com erro")
    print(f"Faltam: {it['pendentes']} contratos. {r['requisicoes']} consultas em {time.time() - t0:.0f}s.")
    print("CONCLUÍDO." if r["completo"] else "Ainda não terminou — rode de novo para continuar de onde parou.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
