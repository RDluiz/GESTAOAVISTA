"""
TESTE 2 (prioritário) — semântica do `q` da /api/search/ com múltiplos termos.

Pergunta: o `q` aceita VÁRIAS moléculas com semântica de OU (ou relevância)?
Se sim, a T2.2 vira "uma busca por órgão com as moléculas DAQUELE órgão em
lote" — 4.793 pares -> ~684 buscas, SEM o custo de itens do termo genérico
(a API continua casando por molécula contra o índice de itens dela).

Para cada um de 2 órgãos da carteira (com ≥ 4 moléculas nossas), janela 365d,
tipos_documento=edital, guarda o CONJUNTO de numero_controle_pncp de:
  a..d) q = "<CNPJ> <molécula i>"  (cada uma)
  e)    q = "<CNPJ> <mol 1> <mol 2> <mol 3> <mol 4>"   ← o teste
Reporta |e| vs |a∪b∪c∪d| e |a∩b∩c∩d|; RECALL (quanto de (a∪b∪c∪d) está em e
e quais faltaram); ruído novo de (e). Depois o LIMITE DO LOTE: 4, 10, 20, 30
moléculas no mesmo q, medindo se o recall degrada.

USO (rede ligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t22.db"
    python scripts/teste_semantica_q.py "C:\\Users\\PICHAU\\t22.db"

Guardas V1: sobrescreve ONCOPROD_DB com a cópia; confere o caminho resolvido.
Só LÊ a carteira; nunca grava.
"""
import os
import sys
from datetime import date, timedelta

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python teste_semantica_q.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
os.environ["ONCOPROD_DB"] = CAMINHO

import pandas as pd                      # noqa: E402
import database                          # noqa: E402
from services import pncp_service as svc  # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'. Abortando.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")

from pncp_api import PNCPClient, format_cnpj, _to_dt  # noqa: E402


def _orgaos_com_moleculas(min_mols=4, limite=2):
    """2 órgãos publicadores com ≥4 moléculas nossas, por volume de achados."""
    conn = db.get_connection()
    try:
        contratos = pd.read_sql_query("""
            SELECT cnpj, MIN(orgao) AS orgao
            FROM contratos
            WHERE TRIM(COALESCE(cnpj,'')) <> ''
              AND TRIM(COALESCE(principio_ativo,'')) <> ''
            GROUP BY cnpj
        """, conn)
        publicadores = {r[0] for r in conn.execute(
            "SELECT DISTINCT cnpj_orgao FROM pncp_cruzamentos "
            "WHERE numero_controle <> ''")}
    finally:
        conn.close()
    sinteticos = {f"{d}" * 14 for d in "0123456789"}
    contratos["cnpj_d"] = contratos["cnpj"].map(svc._so_digitos)
    contratos = contratos[contratos["cnpj_d"].isin(publicadores)
                          & ~contratos["cnpj_d"].isin(sinteticos)
                          & (contratos["cnpj_d"].str.len() == 14)]
    # Ordena por nº de moléculas (prefere órgãos com muitas).
    mols = []
    for _, r in contratos.iterrows():
        conn = db.get_connection()
        try:
            n = conn.execute(
                "SELECT COUNT(DISTINCT UPPER(TRIM(principio_ativo))) FROM contratos "
                "WHERE REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') = ?",
                (r["cnpj_d"],)).fetchone()[0]
        finally:
            conn.close()
        mols.append((r["cnpj_d"], r["orgao"], n))
    mols.sort(key=lambda x: -x[2])
    escolhidos = [m for m in mols if m[2] >= min_mols][:limite]
    if len(escolhidos) < 2:
        print("FATAL: menos de 2 órgãos com >= 4 moléculas.")
        sys.exit(2)
    return escolhidos


def _moleculas_do_orgao(cnpj_d, limite=30):
    conn = db.get_connection()
    try:
        mols = pd.read_sql_query("""
            SELECT UPPER(TRIM(principio_ativo)) AS pa,
                   SUM(COALESCE(vl_total,0)) AS vl
            FROM contratos
            WHERE REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') = ?
            GROUP BY pa ORDER BY vl DESC LIMIT ?
        """, conn, params=[cnpj_d, limite])
    finally:
        conn.close()
    return list(mols["pa"])


def _controles(client, q, dias=365):
    """Conjunto de numero_controle_pncp de editais na janela (parada cedo)."""
    inicio = (date.today() - timedelta(days=dias)).isoformat()
    ini_dt = date.fromisoformat(inicio)
    vistos = set()
    pagina = 1
    while True:
        payload = client.search_page(q=q, tipo_documento="edital",
                                     pagina=pagina, tam_pagina=1000)
        itens = payload.get("items") or []
        if not itens:
            break
        todos_antigos = True
        for it in itens:
            pub = _to_dt(it.get("data_publicacao_pncp"))
            if pub is not None and pub.date() >= ini_dt:
                vistos.add(it.get("numero_controle_pncp"))
                todos_antigos = False
        if todos_antigos:
            break
        if pagina * 1000 >= int(payload.get("total") or 0):
            break
        pagina += 1
    return vistos


def _testar_orgao(client, cnpj, nome, mols, chamadas):
    print(f"\n=== ÓRGÃO: {cnpj} | {str(nome)[:45]} | {len(mols)} moléculas ===")
    individuais = []
    for i, mol in enumerate(mols[:4]):
        c = _controles(client, f"{format_cnpj(cnpj)} {mol}")
        individuais.append(c)
        chamadas[0] += 1
        print(f"  {chr(97 + i)}) {mol[:35]:37} -> {len(c)} controles")
    uniao = set().union(*individuais) if individuais else set()
    inter = set.intersection(*individuais) if individuais else set()
    lote4 = _controles(client, f"{format_cnpj(cnpj)} {' '.join(mols[:4])}")
    chamadas[0] += 1
    print(f"  e) lote 4: {len(lote4)} controles")
    print(f"  |e|={len(lote4)}  |a∪b∪c∪d|={len(uniao)}  |a∩b∩c∩d|={len(inter)}")
    recall = len(lote4 & uniao) / len(uniao) * 100 if uniao else 0
    faltaram = uniao - lote4
    ruido = lote4 - uniao
    print(f"  RECALL: {recall:.1f}%  ({len(lote4 & uniao)}/{len(uniao)})")
    if faltaram:
        print(f"  FALTARAM ({len(faltaram)}): {sorted(faltaram)[:8]}")
    if ruido:
        print(f"  RUÍDO NOVO ({len(ruido)}): {sorted(ruido)[:8]}")

    # Limite do lote: 4, 10, 20, 30.
    base = f"{format_cnpj(cnpj)}"
    ref = lote4
    for n in (10, 20, 30):
        lote = _controles(client, f"{base} {' '.join(mols[:n])}")
        chamadas[0] += 1
        r = len(lote & ref) / len(ref) * 100 if ref else 0
        print(f"  lote {n}: {len(lote)} controles | recall vs lote4={r:.1f}%")
    return recall


def main():
    orgaos = _orgaos_com_moleculas()
    chamadas = [0]
    with PNCPClient() as client:
        recalls = []
        for cnpj, nome, n in orgaos:
            mols = _moleculas_do_orgao(cnpj, limite=30)
            if len(mols) < 4:
                print(f"  {cnpj}: só {len(mols)} moléculas — pula.")
                continue
            recalls.append(_testar_orgao(client, cnpj, nome, mols, chamadas))
    print(f"\nTOTAL DE CHAMADAS: {chamadas[0]}")
    print(f"RECALL MÉDIO: {sum(recalls) / len(recalls):.1f}%" if recalls else "n/a")


if __name__ == "__main__":
    main()
