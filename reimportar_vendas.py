"""
Zera a tabela de vendas e reimporta tudo da pasta Onco+, com o código corrigido.

RODE COM O SISTEMA PARADO (desktop fechado e API web fora do ar).

    cd "C:\\Users\\PICHAU\\PROJETO APP\\RESERVA"
    python reimportar_vendas.py

O que ele faz, nesta ordem:
  1. backup do banco antes de qualquer escrita;
  2. confere quais arquivos existem em Onco+ e qual período cobrem;
  3. pede confirmação;
  4. apaga a tabela vendas e os agregados derivados dela;
  5. reimporta todos os arquivos de Onco+;
  6. recalcula os hashes pela fórmula nova e tenta tornar o índice UNIQUE;
  7. reconstrói o agregado mensal;
  8. relatório final com contagem, período e verificação de duplicatas.

Por que zerar em vez de consertar linha a linha: as 24.890 vendas atuais foram
gravadas sem data e com cliente "ND" pelo caminho manual da web, que tinha o
mapeamento de colunas divergente. Não há como recuperar a data delas a partir
do banco — a informação nunca chegou. Reimportar dos arquivos originais é o
único caminho que devolve o dado correto.
"""
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    from database import DatabaseManager
    from services.vendas_service import VendasService
    from services import utils
    from config import CAMINHOS

    print("=" * 68)
    print("  REIMPORTAÇÃO DE VENDAS")
    print("=" * 68)

    db = DatabaseManager()
    print(f"\nBanco  : {db.db_path}")
    print(f"Onco+  : {CAMINHOS['BASE'] / 'Onco+'}")

    pasta = CAMINHOS["BASE"] / "Onco+"
    if not pasta.is_dir():
        print("\nERRO: pasta Onco+ não encontrada. Confira ONCOPROD_BASE no .env.")
        return 1

    # ---- 1. Backup ----
    destino = Path(db.db_path).parent / f"dados.db.antes_reimport_{datetime.now():%Y%m%d_%H%M}"
    print(f"\n[1/7] Backup -> {destino.name}")
    try:
        origem = sqlite3.connect(f"file:{db.db_path}?mode=ro", uri=True)
        copia = sqlite3.connect(str(destino))
        origem.backup(copia)
        copia.close()
        origem.close()
        print(f"      OK ({destino.stat().st_size / 1048576:.0f} MB)")
    except Exception as e:
        print(f"      FALHOU: {e}")
        print("      Abortando: não mexo no banco sem backup.")
        return 1

    # ---- 2. Inventário ----
    print("\n[2/7] Arquivos em Onco+:")
    import pandas as pd
    arquivos = [f for f in sorted(os.listdir(pasta))
                if f.lower().endswith((".xlsx", ".xls", ".csv")) and not f.startswith("~$")]
    if not arquivos:
        print("      Nenhum arquivo. Abortando.")
        return 1
    for f in arquivos:
        try:
            dft = pd.read_excel(pasta / f, dtype=str) if not f.lower().endswith(".csv") \
                else pd.read_csv(pasta / f, dtype=str)
            c = utils.detectar_colunas_vendas(dft)
            if c["data"]:
                d = utils.parse_coluna_data_planilha(dft[c["data"]])
                per = f"{d.min():%d/%m/%Y} a {d.max():%d/%m/%Y}"
                nulas = f"  ({d.isna().sum()} sem data)" if d.isna().sum() else ""
            else:
                per, nulas = "SEM COLUNA DE DATA", ""
            print(f"      {f[:44]:<46} {len(dft):>6} linhas   {per}{nulas}")
        except Exception as e:
            print(f"      {f[:44]:<46} ERRO ao ler: {e}")

    atual = sqlite3.connect(db.db_path)
    n_antes = atual.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
    sem_data = atual.execute(
        "SELECT COUNT(*) FROM vendas WHERE TRIM(COALESCE(data_emissao,''))=''").fetchone()[0]
    atual.close()

    print(f"\n      Hoje no banco: {n_antes} vendas, {sem_data} sem data.")
    print("\n" + "!" * 68)
    print("  A tabela vendas será APAGADA e reimportada dos arquivos acima.")
    print(f"  Backup já feito em: {destino.name}")
    print("!" * 68)
    if input("\nDigite CONFIRMAR para prosseguir: ").strip().upper() != "CONFIRMAR":
        print("Cancelado. Nada foi alterado.")
        return 0

    # ---- 3. Zerar ----
    print("\n[3/7] Apagando vendas e agregados derivados...")
    conn = db.get_connection()
    try:
        for t in ("vendas", "agg_vendas_mensal", "arquivos_importados"):
            try:
                conn.execute(f"DELETE FROM {t}")
                print(f"      {t}: limpa")
            except Exception as e:
                print(f"      {t}: {e}")
        conn.commit()
    finally:
        conn.close()

    # ---- 4. Reimportar ----
    print("\n[4/7] Reimportando (pode levar alguns minutos)...")
    try:
        from parsers_service import DataParser
        parser = DataParser()
    except Exception:
        parser = None
    svc = VendasService(db, parser=parser)
    ok, msg = svc.importar_arquivos_vendas(lambda m: print(f"      {m}"),
                                           forcar_reimportar=True)
    print(f"      resultado: {'OK' if ok else 'FALHOU'} — {msg}")

    # ---- 5. Hashes + índice único ----
    print("\n[5/7] Recalculando hashes pela fórmula nova...")
    r = db.recalcular_hashes_vendas(forcar=True)
    print(f"      {r.get('atualizados', 0)} linhas, {r.get('hashes_repetidos', 0)} hashes repetidos")
    print("      Promovendo índice para UNIQUE...")
    p = db.promover_hash_para_unique()
    print(f"      {'OK' if p.get('ok') else p.get('erro')}")

    # ---- 6. Agregado ----
    print("\n[6/7] Reconstruindo agregado mensal...")
    try:
        print(f"      {db.reagregar_vendas()}")
    except Exception as e:
        print(f"      falhou: {e}")

    # ---- 7. Verificação ----
    print("\n[7/7] Verificação final:")
    c = sqlite3.connect(db.db_path)
    n = c.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
    sd = c.execute("SELECT COUNT(*) FROM vendas WHERE TRIM(COALESCE(data_emissao,''))=''").fetchone()[0]
    nd = c.execute("SELECT COUNT(*) FROM vendas WHERE cliente='ND'").fetchone()[0]
    dup = c.execute("SELECT COUNT(*) FROM (SELECT hash_registro FROM vendas "
                    "GROUP BY 1 HAVING COUNT(*)>1)").fetchone()[0]
    per = c.execute("SELECT MIN(data_emissao), MAX(data_emissao) FROM vendas").fetchone()
    agg = c.execute("SELECT COUNT(*) FROM agg_vendas_mensal").fetchone()[0]
    c.close()

    print(f"      vendas            : {n}   (antes: {n_antes})")
    print(f"      sem data          : {sd}   {'OK' if sd == 0 else '<<< PROBLEMA'}")
    print(f"      cliente 'ND'      : {nd}   {'OK' if nd == 0 else '<<< PROBLEMA'}")
    print(f"      hashes repetidos  : {dup}   {'OK' if dup == 0 else '<<< PROBLEMA'}")
    print(f"      período           : {per[0]} a {per[1]}")
    print(f"      agregado mensal   : {agg} linhas")

    print("\n" + "=" * 68)
    if sd == 0 and nd == 0 and dup == 0 and n > 0:
        print("  CONCLUÍDO. Suba o sistema e confira a tela de vendas.")
        print(f"  Se algo estiver errado, restaure: {destino.name}")
    else:
        print("  ATENÇÃO: a verificação apontou problema. NÃO apague o backup.")
        print(f"  Para voltar atrás, substitua dados.db por {destino.name}")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    sys.exit(main())
