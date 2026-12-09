"""Remove do dados.db os achados do PNCP confirmados por item que NÃO é medicamento — 09/12/2026.

CONTEXTO: o pregão 4814/2026 da EBSERH-CE (materiais de laboratório) aparecia em
Oportunidades por causa de "Antibiograma princípio ativo: ciprofloxacino". As três
telas (Oportunidades, Prospecção, Cruzamentos) confirmavam a molécula só pelo NOME
no texto do item. A correção no código (services/item_nao_medicamento.py) vale daqui
para frente; este script limpa o que já estava gravado.

O QUE FAZ (padrão: SIMULAÇÃO, não grava nada):
  · acha as linhas de pncp_oportunidades, pncp_prospeccao e pncp_cruzamentos cujo
    `descricao_item` é antibiograma, reagente, exame, veterinário, serviço etc.;
  · em Oportunidades e Prospecção, só REMOVE se o cache de itens do edital não tem
    nenhum outro item bom que cite a molécula E o objeto/título também não a cita
    (a linha guarda só o primeiro item que casou; pode haver outro, legítimo);
  · sem cache de itens legível, MANTÉM (silêncio da fonte: não vi ≠ não existe);
  · em Cruzamentos a linha é de UM item: se o item não é medicamento, sai.

COM --aplicar: copia as linhas removidas, inteiras, para
Backups/linhas_removidas_nao_medicamento_AAAAMMDD_HHMMSS.db (mesmas tabelas, mesmas
colunas — dá para restaurar com INSERT ... SELECT) e só então apaga, numa transação.

USO (na máquina do sistema; avise "banco ocupado" antes e "banco livre" depois;
FECHE o sistema antes de --aplicar):
    python scripts\\limpar_itens_nao_medicamento.py            (simulação)
    python scripts\\limpar_itens_nao_medicamento.py --aplicar
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TABELAS = ("pncp_oportunidades", "pncp_prospeccao", "pncp_cruzamentos")


def _existe(conn, tabela: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (tabela,)).fetchone() is not None


def planejar(conn) -> dict:
    """{tabela: [(id, 'remover'|'manter', motivo), ...]} — só lê."""
    from services.item_nao_medicamento import item_nao_e_medicamento as nao_med
    from services.oportunidades_service import _partes_do_controle
    from services.pncp_service import (_norm, bate_grupo_tolerante, chave_cache_itens,
                                       desempacotar_itens, grupos_de_uma_molecula)

    def casa(texto, grupos) -> bool:
        return bool(texto) and bool(grupos) and bate_grupo_tolerante(_norm(texto), grupos)

    conn.row_factory = sqlite3.Row
    plano: dict = {}
    for tabela in TABELAS:
        plano[tabela] = []
        if not _existe(conn, tabela):
            continue
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({tabela})")}
        for r in conn.execute(f"SELECT * FROM {tabela} WHERE COALESCE(descricao_item,'')<>''"):
            if not nao_med(r["descricao_item"]):
                continue
            if tabela == "pncp_cruzamentos":
                plano[tabela].append((r["id"], "remover", "o item do registro não é medicamento"))
                continue
            cnpj, ano, seq = _partes_do_controle(r["numero_controle"])
            if not cnpj:
                plano[tabela].append((r["id"], "manter", "número de controle fora do padrão"))
                continue
            linha = conn.execute("SELECT itens FROM pncp_itens_cache WHERE chave=?",
                                 (chave_cache_itens(cnpj, ano, seq),)).fetchone()
            if not linha:
                plano[tabela].append((r["id"], "manter", "sem cache de itens do edital"))
                continue
            try:
                itens = json.loads(desempacotar_itens(linha[0]))
            except Exception:
                itens = []
            if not itens:
                plano[tabela].append((r["id"], "manter", "cache de itens ilegível"))
                continue
            grupos = grupos_de_uma_molecula(r["principio_ativo"])
            bom = next((i for i in itens
                        if not nao_med(i.get("descricao"), i.get("materialOuServico") or "M")
                        and casa(i.get("descricao"), grupos)), None)
            if bom:
                plano[tabela].append((r["id"], "manter",
                                      "outro item do edital é medicamento: "
                                      + str(bom.get("descricao"))[:80]))
                continue
            if casa(r["objeto"], grupos) or (("titulo" in cols) and casa(r["titulo"], grupos)):
                plano[tabela].append((r["id"], "manter", "o objeto/título cita a molécula"))
                continue
            plano[tabela].append((r["id"], "remover", "nenhum item bom e o objeto não cita a molécula"))
    return plano


def aplicar(conn, plano: dict, arquivo_backup: Path) -> dict:
    """Copia as linhas removidas para `arquivo_backup` e apaga, numa transação."""
    conn.row_factory = None
    arquivo_backup.parent.mkdir(parents=True, exist_ok=True)
    conn.commit()                       # nada pendente: ATTACH não roda dentro de transação
    isolamento = conn.isolation_level
    conn.isolation_level = None         # a transação abaixo é manual (BEGIN/COMMIT)
    conn.execute("ATTACH DATABASE ? AS bk", (str(arquivo_backup),))
    apagadas = {}
    try:
        conn.execute("BEGIN IMMEDIATE")
        for tabela, linhas in plano.items():
            ids = [i for i, acao, _ in linhas if acao == "remover"]
            apagadas[tabela] = 0
            if not ids:
                continue
            conn.execute("DROP TABLE IF EXISTS temp.ids_rem")
            conn.execute("CREATE TEMP TABLE ids_rem (id INTEGER PRIMARY KEY)")
            conn.executemany("INSERT INTO temp.ids_rem VALUES (?)", [(i,) for i in ids])
            conn.execute(f"CREATE TABLE bk.{tabela} AS SELECT * FROM main.{tabela} WHERE 0")
            conn.execute(f"INSERT INTO bk.{tabela} SELECT * FROM main.{tabela} "
                         f"WHERE id IN (SELECT id FROM temp.ids_rem)")
            copiadas = conn.execute(f"SELECT COUNT(*) FROM bk.{tabela}").fetchone()[0]
            if copiadas != len(ids):
                raise RuntimeError(f"{tabela}: backup com {copiadas} linhas, esperado {len(ids)}")
            apagadas[tabela] = conn.execute(
                f"DELETE FROM main.{tabela} WHERE id IN (SELECT id FROM temp.ids_rem)").rowcount
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("DETACH DATABASE bk")
        conn.isolation_level = isolamento
    return apagadas


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--aplicar", action="store_true", help="grava (padrão: só simula)")
    args = ap.parse_args(argv)

    import database
    from caminhos import RAIZ
    db = database.DatabaseManager()
    conn = db.get_connection()
    try:
        plano = planejar(conn)
        for tabela, linhas in plano.items():
            c = Counter((acao, motivo.split(":")[0]) for _, acao, motivo in linhas)
            rem = sum(v for (a, _), v in c.items() if a == "remover")
            print(f"{tabela}: {rem} a remover, {len(linhas) - rem} a manter")
            for (acao, motivo), n in sorted(c.items()):
                if acao == "manter":
                    print(f"     mantida ({motivo}): {n}")
        if not args.aplicar:
            print("\nSIMULAÇÃO — nada foi gravado. Feche o sistema e rode com --aplicar.")
            return 0
        destino = RAIZ / "Backups" / (
            "linhas_removidas_nao_medicamento_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".db")
        print("\nbanco ocupado — gravando...")
        apagadas = aplicar(conn, plano, destino)
        print("banco livre.")
        for t, n in apagadas.items():
            print(f"  {t}: {n} linhas removidas")
        print(f"Backup das linhas removidas: {destino}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
