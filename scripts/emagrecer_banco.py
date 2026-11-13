"""Emagrece o dados.db — pacote 2 da varredura de 30/10/2026.

O QUE FAZ (nesta ordem):
  1. Recusa rodar se o sistema estiver aberto (banco em uso).
  2. Faz uma cópia de segurança completa e NOVA: dados_antes_emagrecer.db, na
     mesma pasta (apague-a quando tiver conferido que está tudo certo). Se já
     existe uma cópia de rodada anterior, ela é renomeada com a data dela
     (dados_antes_emagrecer_AAAAMMDD.db) e NÃO é apagada — ver nota abaixo.
  3. Reescreve pncp_itens_cache guardando só os CAMPOS_ITEM_CACHE de cada
     item (services/pncp_service.py) e COMPRIMIDO (zlib — desde 10/11/2026;
     medido: 538 MB → ~50 MB). Quantidade e ordem dos itens não mudam; o
     sistema lê as duas formas (texto antigo e comprimido).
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

from services.pncp_service import (  # noqa: E402
    desempacotar_itens, empacotar_itens, enxugar_itens,
)

BANCO = RAIZ / "dados.db"
COPIA = RAIZ / "dados_antes_emagrecer.db"
LOTE = 300


def mb(p: Path) -> str:
    return f"{p.stat().st_size / 1e6:,.0f} MB".replace(",", ".")


def contagens(conn):
    """(linhas, soma de itens) do cache — o que NÃO pode mudar."""
    # ALTERADO em 10/11/2026: era `json_array_length` em SQL, que não lê a
    # coluna comprimida. Conta em Python, lendo as duas formas.
    linhas = itens = 0
    for (valor,) in conn.execute("SELECT itens FROM pncp_itens_cache"):
        try:
            lista = json.loads(desempacotar_itens(valor) or "null")
        except (TypeError, ValueError):
            continue
        if isinstance(lista, list):
            linhas += 1
            itens += len(lista)
    return (linhas, itens)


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
        # ALTERADO em 09/11/2026: antes, uma cópia existente era "mantida" e a
        # rodada seguia SEM backup novo. Em 09/11 a cópia na pasta era a de
        # 30/10 (10 dias de vendas, KPI e PNCP a menos) — restaurar dela seria
        # perder dado. Agora a cópia antiga é renomeada com a data dela e uma
        # cópia nova do banco atual é feita sempre. Nunca se apaga nada aqui:
        # quem decide o que apagar é quem conferiu o resultado.
        carimbo = time.strftime("%Y%m%d", time.localtime(COPIA.stat().st_mtime))
        antiga = COPIA.with_name(f"dados_antes_emagrecer_{carimbo}.db")
        n = 1
        while antiga.exists():
            antiga = COPIA.with_name(f"dados_antes_emagrecer_{carimbo}_{n}.db")
            n += 1
        COPIA.rename(antiga)
        print(f"1/5 Cópia anterior renomeada para {antiga.name} ({mb(antiga)}).")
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
            texto = desempacotar_itens(itens)
            try:
                lista = json.loads(texto)
            except (TypeError, ValueError):
                # Não é JSON: preserva o conteúdo, só comprime se ainda é texto.
                if isinstance(itens, str):
                    novos.append((empacotar_itens(itens), chave))
                continue
            novo = json.dumps(enxugar_itens(lista), ensure_ascii=False, separators=(",", ":"))
            # Regrava se o enxugamento mudou algo OU se a linha ainda está em
            # texto (10/11/2026: passa a ficar comprimida).
            if novo != texto or isinstance(itens, str):
                novos.append((empacotar_itens(novo), chave))
        if novos:
            # atualizado_em fica como está: é a data da coleta, não desta limpeza.
            conn.executemany("UPDATE pncp_itens_cache SET itens=? WHERE chave=?", novos)
            conn.commit()
            mudou += len(novos)
        print(f"    {min(i + LOTE, len(chaves))}/{len(chaves)}", end="\r")
    print(f"\n    {mudou} editais reescritos (enxutos e/ou comprimidos)")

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
