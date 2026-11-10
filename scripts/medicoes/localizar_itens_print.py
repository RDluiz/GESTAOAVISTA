"""Localiza no PCA bruto do PNCP os itens do print de 28/10/2026.

Vira fixture de teste (`tests/fixtures/pca_itens_print.json`): manequim, maca,
luva, resina, "DOSAGEM: 850/500/2.000", creme vaginal, associação com
epinefrina e clavulanato. São itens que NÃO estão em `dp_pca_itens` (o banco
só guardava medicamento), por isso a busca é nas páginas cruas.

Uso (raiz do projeto):
    python scripts/medicoes/localizar_itens_print.py --db dados.db
    python scripts/medicoes/localizar_itens_print.py --ufs PB,SC,MA
"""
import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from services.dados_publicos import pca  # noqa: E402
from services.dados_publicos.catalogo import SessaoLenta  # noqa: E402
from services.dados_publicos.comum import norm  # noqa: E402

#: (nome no fixture, regex sobre a descrição normalizada, grupo esperado)
TERMOS = [
    ("manequim", r"MANEQUIM|SILICONE.*TREINAMENTO|TREINAMENTO.*SILICONE", "nao_medicamento"),
    ("maca", r"\bMACA\b.*(MATERIAL|RODIZIO|RODAS|COMPRIMENTO)|"
             r"ACO INOXIDAVEL.*(RODIZIO|RODAS)", "nao_medicamento"),
    ("luva", r"LUVA.*LATEX|LATEX.*LUVA|ESTERILIDADE.*LATEX|"
             r"BORRACHA NATURAL.*LATEX", "nao_medicamento"),
    ("resina", r"RESINA ACRILICA", "nao_medicamento"),
    ("dosagem_2000", r"DOSAGEM:\s*2\.?000|CONCENTRACAO:\s*2\.?000", "medicamento"),
    ("dosagem_850", r"DOSAGEM:\s*850", "medicamento_sem_molecula"),
    ("dosagem_500", r"DOSAGEM:\s*500", "medicamento_sem_molecula"),
    ("creme_vaginal", r"CREME VAGINAL.*2\s?%|2\s?%.*CREME VAGINAL|"
                      r"CREME VAGINAL", "medicamento_sem_molecula"),
    ("epinefrina", r"ASSOCIADA COM EPINEFRINA|EPINEFRINA.*ASSOCIADA", "medicamento"),
    ("clavulanato", r"CLAVULANATO.*POTASSIO|POTASSIO.*CLAVULANATO", "medicamento"),
]


def _org(uf):
    return next((o for o in pca.ORGAOS if o["uf"] == uf), None)


def main(argv=None) -> int:
    from database import DatabaseManager

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--ufs", default="PB,SC,MA")
    ap.add_argument("--anos", default="2026")
    ap.add_argument("--saida", default="tests/fixtures/pca_itens_print.json")
    ap.add_argument("--intervalo", type=float, default=1.0)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    db = DatabaseManager(a.db)
    achados: dict[str, dict] = {}
    sessao = SessaoLenta(intervalo=a.intervalo)
    t0 = time.perf_counter()
    for uf in [u.strip().upper() for u in a.ufs.split(",") if u.strip()]:
        org = _org(uf)
        if not org:
            print(f"{uf}: órgão não configurado")
            continue
        for ano in [int(x) for x in a.anos.split(",") if x.strip().isdigit()]:
            consolidado = pca.consolidado(sessao, org["cnpj"], ano)
            if not consolidado:
                print(f"{uf} {ano}: sem plano")
                continue
            esperado = int(consolidado.get("quantidade") or 0)
            unidades = pca.unidades(sessao, org["cnpj"], ano, esperado)
            print(f"{uf} {ano}: {len(unidades)} unidade(s), {esperado} itens declarados")
            for u in unidades:
                itens = pca.itens_da_unidade(sessao, org["cnpj"], ano, u.sequencial)
                for j in itens:
                    n = norm(j.get("descricao") or "")
                    for nome, rx, grupo in TERMOS:
                        if nome in achados:
                            continue
                        if re.search(rx, n):
                            achados[nome] = {
                                "termo": nome, "grupo_esperado": grupo,
                                "uf": uf, "ano": ano, "orgao": org.get("sigla", ""),
                                "cnpj": org["cnpj"], "sequencial": u.sequencial,
                                "item": j,
                            }
                            print(f"  achou {nome:14s} {u.sequencial:>3}/{j.get('numeroItem')} "
                                  f"{(j.get('descricao') or '')[:80]}")
                if len(achados) == len(TERMOS):
                    break
            if len(achados) == len(TERMOS):
                break
        if len(achados) == len(TERMOS):
            break

    faltam = [nome for nome, _, _ in TERMOS if nome not in achados]
    saida = {
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "fonte": "PNCP /orgaos/{cnpj}/pca/{ano}/{seq}/itens",
        "ufs": a.ufs, "anos": a.anos,
        "chamadas": sessao.chamadas, "bytes": sessao.bytes,
        "duracao_s": round(time.perf_counter() - t0, 1),
        "faltam": faltam,
        "itens": list(achados.values()),
    }
    p = Path(a.saida)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(saida, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"\n{len(achados)}/{len(TERMOS)} termos; faltam: {faltam or 'nenhum'}")
    print(f"fixture: {p.resolve()} ({sessao.chamadas} chamadas, "
          f"{sessao.bytes/1024/1024:.1f} MB, {saida['duracao_s']}s)")
    return 0 if not faltam else 2


if __name__ == "__main__":
    sys.exit(main())
