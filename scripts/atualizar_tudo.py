"""Atualiza TODAS as fontes externas de uma vez — 18/11/2026.

PNCP (cruzamento, esferas, oportunidades), vencedores e preços (27 UFs,
Compras.gov, Pesquisa de Preço, LicitaCon/TCE-RS, ComprasNet-SE, Compras PB,
contratos federais do Portal da Transparência, atas SESAP-RN, SES-RS), portais
estaduais de despesa (11 UFs, TCE-RJ), plano de compras (PCA), CAPAG e a
prospecção nacional (se ligada). Backup do banco antes.

Pode rodar com o sistema aberto ou fechado: usa a mesma trava das rotinas,
nunca roda a mesma fonte em dobro. Incremental; uma fonte que falha não para
as outras. No fim grava logs\\atualizacao_AAAAMMDD_HHMM.txt (resumo) e .log.

USO (na pasta do sistema):
    python scripts\\atualizar_tudo.py
    python scripts\\atualizar_tudo.py --forcar               # refaz o que já rodou hoje
    python scripts\\atualizar_tudo.py --so pncp,vencedores   # só algumas
    python scripts\\atualizar_tudo.py --hibernar             # hiberna o PC no fim
    python scripts\\atualizar_tudo.py --desligar             # desliga o PC no fim
Etapas: backup, pncp, esferas, oportunidades, vencedores, portais, capag, prospeccao
"""
from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
BACKEND = RAIZ / "web" / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(RAIZ))   # logger_service.py fica na raiz


def configurar_log(arquivo: Path) -> None:
    """Arquivo próprio desta execução + UMA saída na tela.

    19/11/2026: cada linha saía DUAS vezes no console — o basicConfig daqui
    punha um StreamHandler e o LoggerService do sistema (logger_service.py)
    põe outro na raiz. A tela agora é a do sistema; só se ela não existir
    (sistema não inicializou o log) este script põe a sua."""
    import logger_service  # noqa: F401 — garante o handler de tela/arquivo do sistema na raiz
    logger_service.LoggerService()
    raiz = logging.getLogger()
    raiz.setLevel(logging.INFO)
    fh = logging.FileHandler(arquivo, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s - %(message)s"))
    raiz.addHandler(fh)
    if not any(type(h) is logging.StreamHandler for h in raiz.handlers):
        raiz.addHandler(logging.StreamHandler(sys.stdout))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Atualiza todas as fontes externas do sistema.")
    ap.add_argument("--forcar", action="store_true", help="refaz também o que já rodou hoje")
    ap.add_argument("--so", default="", help="só estas etapas, separadas por vírgula")
    fim = ap.add_mutually_exclusive_group()
    fim.add_argument("--hibernar", action="store_true", help="hiberna o computador no fim")
    fim.add_argument("--desligar", action="store_true", help="desliga o computador no fim")
    args = ap.parse_args(argv)

    inicio = datetime.now()
    (RAIZ / "logs").mkdir(exist_ok=True)
    log = RAIZ / "logs" / f"atualizacao_{inicio:%Y%m%d_%H%M}.log"
    configurar_log(log)

    import app.config  # noqa: F401 — carrega o .env e põe a raiz no sys.path
    from app import atualizador as A
    from app.deps import get_backend
    from app.flags import modulo_ativo

    so = {s.strip() for s in args.so.split(",") if s.strip()} or None
    etapas = A.etapas_padrao()
    desconhecidas = (so or set()) - {e.nome for e in etapas}
    if desconhecidas:
        print(f"Etapa(s) desconhecida(s): {', '.join(sorted(desconhecidas))}. "
              f"Use: {', '.join(e.nome for e in etapas)}")
        return 2
    b = get_backend()
    linhas = A.rodar(b, etapas, forcar=args.forcar, so=so, ativo=modulo_ativo)
    texto = A.relatorio(linhas, inicio, datetime.now())
    p = A.gravar_relatorio(RAIZ, texto, inicio)
    print("\n" + texto + f"\n\nRelatório: {p}\nLog completo: {log}")

    if args.hibernar:
        subprocess.run(["shutdown", "/h"], check=False)
    elif args.desligar:
        subprocess.run(["shutdown", "/s", "/t", "120", "/c", "Atualização concluída — desligando em 2 min"],
                       check=False)
    return 0 if all(l["status"] in ("ok", "pulada", "desligada") for l in linhas) else 1


if __name__ == "__main__":
    raise SystemExit(main())
