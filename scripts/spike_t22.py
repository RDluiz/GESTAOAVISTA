"""
Spike de medição da T2.2 (G2) — antes de escrever o modo por órgão.

Mede, para 5 órgãos da carteira de portes diferentes (1 grande, 1 pequeno,
3 médios), em janela de 365 dias:
  · quantas contratações a busca só-por-CNPJ devolve (total e só Editais);
  · quantas contratações o modo ATUAL abriria (q = "CNPJ <molécula>") para as
    moléculas que temos naquele órgão;
  · se o teto de ~10.000 de offset é atingido, e em qual órgão.

USO (rede ligada), com caminho ABSOLUTO no formato do Windows:
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t22.db"
    python scripts/spike_t22.py "C:\\Users\\PICHAU\\t22.db"

Guardas V1 (o incidente de 31/07/2026): sobrescreve ONCOPROD_DB com a cópia
ANTES de importar database/config; confere o caminho resolvido e aborta se não
for a cópia. Só LÊ a carteira do banco (nomes, moléculas, vl_total) — nunca
grava; as medições de volume vêm da API (somente leitura).

~30 chamadas à /api/search/ no total.
"""
import os
import sys
from datetime import date, datetime, timedelta

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python spike_t22.py C:\\caminho\\absoluto\\da\\copia.db")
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


def _selecionar_orgaos():
    """5 órgãos da carteira que PUBLICAM no PNCP (têm pncp_cruzamentos),
    distribuídos por VOLUME DE ACHADOS — não por vl_total.

    O vl_total da carteira guarda CNPJ de UNIDADES (coordenações, fundos) que
    não são o publicador no PNCP — a amostra anterior devolveu 0 para os 3
    "grandes". Publicador comprovado = tem linha em pncp_cruzamentos (que só
    entra quando a busca com aquele CNPJ achou algo).

    A comparação é em PYTHON (não em SQL): contratos.cnpj é MASCARADO
    ('00.136.858/0001-88') e pncp_cruzamentos.cnpj_orgao é DÍGITO PURO — a
    fronteira B9. Normalizar os dois lados com _so_digitos é o que casa.
    """
    conn = db.get_connection()
    try:
        contratos = pd.read_sql_query("""
            SELECT cnpj, MIN(orgao) AS orgao,
                   SUM(COALESCE(vl_total,0)) AS vl_total,
                   COUNT(DISTINCT UPPER(TRIM(principio_ativo))) AS moleculas
            FROM contratos
            WHERE TRIM(COALESCE(cnpj,'')) <> ''
              AND TRIM(COALESCE(principio_ativo,'')) <> ''
            GROUP BY cnpj
        """, conn)
        publicadores = {r[0] for r in conn.execute(
            "SELECT DISTINCT cnpj_orgao FROM pncp_cruzamentos "
            "WHERE numero_controle <> ''")}
        achados = dict(conn.execute(
            "SELECT cnpj_orgao, COUNT(*) FROM pncp_cruzamentos "
            "WHERE numero_controle <> '' GROUP BY cnpj_orgao"))
    finally:
        conn.close()

    # CNPJs sintéticos de teste (ORGÃO X etc.) — não são publicadores reais.
    sinteticos = {f"{d}" * 14 for d in "0123456789"}

    contratos["cnpj_d"] = contratos["cnpj"].map(svc._so_digitos)
    contratos = contratos[
        contratos["cnpj_d"].isin(publicadores)
        & ~contratos["cnpj_d"].isin(sinteticos)
        & (contratos["cnpj_d"].str.len() == 14)
    ].copy()
    contratos["achados"] = contratos["cnpj_d"].map(achados).fillna(0)
    contratos = contratos.sort_values("achados", ascending=False).reset_index(drop=True)

    if len(contratos) < 5:
        print(f"FATAL: só {len(contratos)} órgãos publicadores — não dá para amostrar 5.")
        sys.exit(2)
    n = len(contratos)
    escolhidos = [contratos.iloc[0], contratos.iloc[n // 4], contratos.iloc[n // 2],
                  contratos.iloc[3 * n // 4], contratos.iloc[-1]]
    return escolhidos


def _moleculas_do_orgao(cnpj_d, limite=2):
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


def _total_busca(client, q, tipo):
    """total do payload (todas as contratações, sem filtro de data)."""
    payload = client.search_page(q=q, tipo_documento=tipo, pagina=1, tam_pagina=1)
    return int(payload.get("total") or 0)


def _editais_na_janela(client, cnpj, dias=365, max_paginas=6):
    """Editais do órgão publicados nos últimos `dias` (pagina com parada
    antecipada por data — a API não filtra data no servidor)."""
    inicio = (date.today() - timedelta(days=dias)).isoformat()
    ini_dt = datetime.fromisoformat(inicio)
    na_janela = 0
    paginas = 0
    pagina = 1
    while paginas < max_paginas:
        payload = client.search_page(q=format_cnpj(cnpj), tipo_documento="edital",
                                     pagina=pagina, tam_pagina=1000)
        itens = payload.get("items") or []
        if not itens:
            break
        todos_antigos = True
        for it in itens:
            pub = _to_dt(it.get("data_publicacao_pncp"))
            if pub is not None and pub >= ini_dt:
                na_janela += 1
                todos_antigos = False
        paginas += 1
        if todos_antigos:
            break
        if pagina * 1000 >= int(payload.get("total") or 0):
            break
        pagina += 1
    return na_janela, paginas, paginas >= max_paginas


def main():
    orgaos = _selecionar_orgaos()
    print(f"carteira amostrada: {len(orgaos)} órgãos\n")
    chamadas = 0

    with PNCPClient() as client:
        for o in orgaos:
            cnpj, nome = o["cnpj_d"], str(o["orgao"])
            porte = f"R$ {o['vl_total'] / 1e6:.1f}M"
            print(f"ÓRGÃO: {cnpj} | {nome[:50]} | porte={porte} | "
                  f"moléculas={o['moleculas']} | achados_pncp={o['achados']}")

            # (1) totais por tipo — 1 chamada cada (tam_pagina=1).
            totais = {}
            for tipo in ("edital", "ata", "contrato"):
                totais[tipo] = _total_busca(client, format_cnpj(cnpj), tipo)
                chamadas += 1
            soma = sum(totais.values())
            teto = soma > 10_000
            print(f"  busca CNPJ: edital={totais['edital']} ata={totais['ata']} "
                  f"contrato={totais['contrato']} | SOMA={soma}"
                  + ("  <<< TETO ~10.000 ATINGIDO" if teto else ""))

            # (2) editais na janela de 365d (pagina com parada antecipada).
            janela, paginas, truncou = _editais_na_janela(client, cnpj)
            chamadas += paginas
            suf = " (limitado a 6 páginas — pode ser maior)" if truncou else ""
            print(f"  editais janela 365d: {janela}{suf} "
                  f"[{paginas} página(s)]")

            # (3) modo atual: q="CNPJ <molécula>" para as top moléculas.
            mols = _moleculas_do_orgao(cnpj)
            abertas = 0
            for mol in mols:
                t = _total_busca(client, f"{format_cnpj(cnpj)} {mol}", "edital")
                chamadas += 1
                abertas += t
            print(f"  modo atual ({len(mols)} molécula(s), edital): "
                  f"abriria ≈ {abertas} contratações")
            print()

    print(f"TOTAL DE CHAMADAS: {chamadas}")


if __name__ == "__main__":
    main()
