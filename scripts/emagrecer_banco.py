"""Emagrece o dados.db — pacote 2 da varredura de 30/10/2026.

O QUE FAZ (nesta ordem):
  1. Recusa rodar se o sistema estiver aberto (banco em uso).
  2. Faz uma cópia de segurança completa: dados_antes_emagrecer.db, na mesma
     pasta (apague-a quando tiver conferido que está tudo certo).
  3. Reescreve pncp_itens_cache guardando só os CAMPOS_ITEM_CACHE de cada
     item (services/pncp_service.py). Quantidade e ordem dos itens não mudam.
  4. Apaga as tabelas de cópia kpi_*_bak_* (criadas pela reconstrução do
     histórico do KPI; as cargas diárias seguintes já funcionaram).
  5. VACUUM — devolve o espaço ao disco. Sem ele o arquivo não diminui.
  6. Confere: mesma quantidade de linhas e de itens por edital antes e
     depois; se algo não bater, avisa e manda restaurar a cópia.

USO: feche o sistema e dê dois cliques em EMAGRECER_BANCO.bat
     (ou: python scripts/emagrecer_banco.py)
Leva alguns minutos. Precisa de espaço livre em disco ~2x o tamanho do banco.
Rodar de novo é seguro: linhas já enxutas ficam iguais.
"""
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from services.pncp_service import enxugar_itens  # noqa: E402

BANCO = RAIZ / "dados.db"
COPIA = RAIZ / "dados_antes_emagrecer.db"
LOTE = 300


def mb(p: Path) -> str:
    return f"{p.stat().st_size / 1e6:,.0f} MB".replace(",", ".")


def contagens(conn):
    """(linhas, soma de itens) do cache — o que NÃO pode mudar."""
    return conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(json_array_length(itens)),0) "
        "FROM pncp_itens_cache WHERE json_valid(itens)").fetchone()


def main() -> int:
    if not BANCO.exists():
        print(f"Banco não encontrado: {BANCO}")
        return 1
    livre = shutil.disk_usage(RAIZ).free
    if livre < BANCO.stat().st_size * 2.2:
        print(f"Espaço livre insuficiente ({livre/1e9:.1f} GB). "
              f"Precisa de ~{BANCO.stat().st_size*2.2/1e9:.1f} GB.")
        return 1

    conn = sqlite3.connect(str(BANCO), timeout=5)
    # Em modo WAL, BEGIN EXCLUSIVE não percebe quem só está LENDO. Sair do WAL
    # só funciona com nenhuma outra conexão aberta — é o teste de "sistema
    # fechado" que vale. O backend volta o banco para WAL sozinho ao abrir
    # (database.py, init_db).
    try:
        modo = conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
    except sqlite3.OperationalError:
        modo = "wal"
    if str(modo).lower() != "delete":
        conn.close()
        print("O banco está em uso. Feche o sistema (backend e agendador) e rode de novo.")
        return 1

    print(f"Tamanho antes: {mb(BANCO)}")
    if COPIA.exists():
        # Nunca sobrescreve: numa 2ª rodada a cópia existente é a ORIGINAL,
        # e o banco atual já está enxuto.
        print(f"1/5 Cópia de segurança já existe ({COPIA.name}, {mb(COPIA)}) — mantida.")
    else:
        print(f"1/5 Cópia de segurança -> {COPIA.name} ...")
        t = time.time()
        destino = sqlite3.connect(str(COPIA))
        conn.backup(destino)
        destino.close()
        print(f"    ok ({time.time()-t:.0f}s, {mb(COPIA)})")

    antes = contagens(conn)
    print(f"2/5 Enxugando pncp_itens_cache ({antes[0]} editais, {antes[1]} itens) ...")
    chaves = [r[0] for r in conn.execute("SELECT chave FROM pncp_itens_cache")]
    mudou = 0
    for i in range(0, len(chaves), LOTE):
        bloco = chaves[i:i + LOTE]
        marcas = ",".join("?" * len(bloco))
        novos = []
        for chave, itens in conn.execute(
                f"SELECT chave, itens FROM pncp_itens_cache WHERE chave IN ({marcas})", bloco):
            try:
                lista = json.loads(itens)
            except (TypeError, ValueError):
                continue
            novo = json.dumps(enxugar_itens(lista), ensure_ascii=False, separators=(",", ":"))
            if novo != itens:
                novos.append((novo, chave))
        if novos:
            # atualizado_em fica como está: é a data da coleta, não desta limpeza.
            conn.executemany("UPDATE pncp_itens_cache SET itens=? WHERE chave=?", novos)
            conn.commit()
            mudou += len(novos)
        print(f"    {min(i + LOTE, len(chaves))}/{len(chaves)}", end="\r")
    print(f"\n    {mudou} editais reescritos")

    print("3/5 Apagando tabelas de cópia do KPI (kpi_*_bak_*) ...")
    baks = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'kpi\\_%\\_bak\\_%' ESCAPE '\\'")]
    for nome in baks:
        conn.execute(f'DROP TABLE "{nome}"')
        print(f"    - {nome}")
    conn.commit()

    print("4/5 VACUUM (devolve o espaço ao disco; é a parte mais demorada) ...")
    t = time.time()
    conn.execute("VACUUM")
    print(f"    ok ({time.time()-t:.0f}s)")

    print("5/5 Conferindo ...")
    depois = contagens(conn)
    ok_integridade = conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    conn.close()
    if depois != antes or not ok_integridade:
        print(f"!! DIVERGÊNCIA: antes {antes}, depois {depois}, quick_check ok={ok_integridade}")
        print(f"!! NÃO abra o sistema. Restaure: apague dados.db e renomeie {COPIA.name} para dados.db")
        return 2
    print(f"    {depois[0]} editais e {depois[1]} itens — iguais a antes; integridade ok")
    print(f"\nTamanho depois: {mb(BANCO)}  (cópia de antes: {mb(COPIA)})")
    print(f"Tudo certo. Pode abrir o sistema. Depois de conferir, apague {COPIA.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
