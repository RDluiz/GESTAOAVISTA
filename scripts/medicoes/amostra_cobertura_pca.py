"""Gera uma amostra estratificada do cruzamento PCA × contratos para conferência.

Lê o `dados.db` em MODO SOMENTE LEITURA, copia as tabelas de origem para um
banco temporário, reconstrói o cruzamento lá e grava um CSV. NÃO escreve no
banco de produção e não precisa do backend parado.

Uso:
    python scripts/medicoes/amostra_cobertura_pca.py
    python scripts/medicoes/amostra_cobertura_pca.py --ano 2026 --n 50 --saida amostra.csv
"""
import argparse
import csv
import os
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

ORIGEM = [
    ("produtos_prioritarios", "molecula, principio_ativo, laboratorio"),
    ("contratos", "id, contrato, cnpj, orgao, uf_cliente, modalidade, data_contrato, vigencia, "
                  "item, descricao, principio_ativo, laboratorio, qtd_contratada, valor_unt, "
                  "vl_total, faturado, saldo, unidade_tratamento, data_importacao"),
    # Sem `*`: a tabela real pode ter colunas de migração em ordem diferente
    # da tabela temporária. Copiar por NOME evita trocar status por score.
    ("orgao_vinculos", "cnpj_alvo, uf, tipo, ancora_cnpj, valor, status, origem, score, "
                       "sinais, evidencia, criado_em, decidido_em, ativo"),
    ("dp_pca_planos", "cnpj, ano, uf, orgao, existe, completo, valor_fonte, quantidade_fonte, "
                      "itens_lidos, itens_medicamento, valor_medicamento, atualizado_fonte, "
                      "detalhe, coletado_em"),
    ("dp_pca_unidades", "cnpj, ano, sequencial, nome, quantidade_fonte, valor_fonte, itens_lidos, "
                        "lido_em, ultima_completa"),
    ("dp_pca_itens", "cnpj, ano, sequencial, numero_item, uf, orgao, unidade, descricao, "
                     "classificacao_cod, classificacao_nome, categoria, unidade_fornecimento, "
                     "quantidade, valor_unitario, valor_total, data_desejada, atualizado_fonte, "
                     "moleculas, moleculas_extras, lido_em, codigo_item, pdm_codigo, pdm_nome, "
                     "identificado, grupo, regra, motivo, acao_judicial, classificado_em"),
]

CAMPOS = [
    "pca_orgao", "pca_cnpj", "pca_descricao", "pca_quantidade", "pca_unidade",
    "pca_valor", "pca_data_desejada", "contrato", "modalidade", "cnpj_signatario",
    "vinculo_usado", "vigencia", "saldo", "saldo_disponivel", "preco_contratado",
    "laboratorio", "status", "motivo", "moleculas", "dose_pca", "forma_pca",
    "dose_contrato", "forma_contrato", "cobertura_parcial", "n_itens_contrato",
    "item_contrato", "n_itens_item", "conferido_luiz",
]


def _copia(origem: str, destino: str) -> None:
    real = sqlite3.connect(f"file:{origem}?mode=ro", uri=True)
    mem = sqlite3.connect(destino)
    mem.executescript("""
        CREATE TABLE produtos_prioritarios (molecula TEXT, principio_ativo TEXT, laboratorio TEXT);
        CREATE TABLE contratos (id INTEGER PRIMARY KEY, contrato TEXT, cnpj TEXT, orgao TEXT,
          uf_cliente TEXT, modalidade TEXT, data_contrato TEXT, vigencia TEXT, item TEXT,
          descricao TEXT, principio_ativo TEXT, laboratorio TEXT, qtd_contratada REAL,
          valor_unt REAL, vl_total REAL, faturado REAL, saldo REAL, unidade_tratamento TEXT,
          data_importacao TEXT);
    """)
    from services import orgao_vinculos
    from services.dados_publicos import repositorio

    class DB:
        def get_connection(self):
            return sqlite3.connect(destino)

    db = DB()
    repositorio.garantir_tabelas(db)
    orgao_vinculos.garantir_tabela(db)
    for tabela, cols in ORIGEM:
        try:
            linhas = real.execute(f"SELECT {cols} FROM {tabela}").fetchall()
        except sqlite3.OperationalError as e:
            print(f"  {tabela}: ignorada ({e})")
            continue
        if not linhas:
            continue
        mem.executemany(
            f"INSERT INTO {tabela} ({cols}) VALUES ({','.join('?' * len(linhas[0]))})", linhas)
        print(f"  {tabela}: {len(linhas)} linhas")
    mem.commit()
    mem.close()
    real.close()


def _cotas(tamanhos: dict[str, int], n: int) -> dict[str, int]:
    """Quotas por status: mínimo 5 (ou todos, quando a população é menor).

    Decisão do Luiz (29/10/2026): não forçar ≥ 5 "coberto" — em 2026 existem
    3 e a amostra leva os 3. Nenhuma regra aprovada é afrouxada para encher
    amostra; a cota é `min(5, população)`.
    """
    cotas = {s: (5 if q >= 5 else q) for s, q in tamanhos.items()}
    resta = n - sum(cotas.values())
    if resta <= 0:
        while sum(cotas.values()) > n:
            s = max(cotas, key=lambda k: cotas[k] - min(5, tamanhos[k]))
            if cotas[s] <= min(5, tamanhos[s]):
                break
            cotas[s] -= 1
        return cotas
    peso = {s: max(0, q - cotas[s]) for s, q in tamanhos.items()}
    total_peso = sum(peso.values()) or 1
    brutos = {s: resta * peso[s] / total_peso for s in tamanhos}
    for s, b in brutos.items():
        cotas[s] += int(b)
    sobra = n - sum(cotas.values())
    for s in sorted(tamanhos, key=lambda k: brutos[k] - int(brutos[k]), reverse=True):
        if sobra <= 0:
            break
        if cotas[s] < tamanhos[s]:
            cotas[s] += 1
            sobra -= 1
    return cotas


def _estratificar(rows: list[dict], quota: int) -> list[dict]:
    """Dentro do status, distribui por (UF, motivo) e pega linhas espaçadas."""
    if quota <= 0:
        return []
    grupos: dict[tuple, list[dict]] = {}
    for r in rows:
        grupos.setdefault((r.get("uf") or "", r.get("motivo") or ""), []).append(r)
    for g in grupos.values():
        g.sort(key=lambda r: (r.get("data_desejada") or "", r.get("valor_total") or 0))
    chaves = sorted(grupos, key=lambda k: (-len(grupos[k]), k))
    if quota <= len(chaves):
        cotas = {k: 1 for k in chaves[:quota]}
    else:
        cotas = {k: 1 for k in chaves}
        resta = quota - len(chaves)
        peso = {k: len(grupos[k]) - 1 for k in chaves}
        total = sum(peso.values()) or 1
        for k in chaves:
            cotas[k] += int(resta * peso[k] / total)
        sobra = quota - sum(cotas.values())
        for k in sorted(chaves, key=lambda x: (resta * peso[x] / total) % 1, reverse=True):
            if sobra <= 0:
                break
            if cotas[k] < len(grupos[k]):
                cotas[k] += 1
                sobra -= 1
    saida = []
    for k in chaves:
        g = grupos[k]
        q = min(cotas.get(k, 0), len(g))
        if q <= 0:
            continue
        passo = len(g) / q
        for i in range(q):
            saida.append(g[min(len(g) - 1, int(i * passo))])
    return saida


def _amostra(conn, ano: int, n: int) -> list[dict]:
    cur = conn.execute("SELECT * FROM dp_pca_cobertura WHERE ano=?", (ano,))
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    por_status: dict[str, list[dict]] = {}
    for r in rows:
        por_status.setdefault(r["status"], []).append(r)
    cotas = _cotas({s: len(v) for s, v in por_status.items()}, n)
    saida = []
    for s, q in cotas.items():
        saida.extend(_estratificar(por_status[s], q))
    if len(saida) < n:
        vistos = {(r["cnpj"], r["ano"], r["sequencial"], r["numero_item"]) for r in saida}
        for r in rows:
            k = (r["cnpj"], r["ano"], r["sequencial"], r["numero_item"])
            if k not in vistos:
                vistos.add(k)
                saida.append(r)
            if len(saida) >= n:
                break
    def _chave(r):
        return (r.get("cnpj"), r.get("ano"), r.get("sequencial"), r.get("numero_item"))

    def _bloq(r):
        return "BLOQUEIO" in (r.get("modalidade") or "").upper()

    def _compart(r):
        return (r.get("n_itens_item") or 0) >= 2

    # ≥ 5 com saldo COMPARTILHADO (3ª pré-conferência) e ≥ 5 com BLOQUEIO
    # JUDICIAL: troca as últimas linhas que não atendem, sem mudar o tamanho.
    # Decisão do Luiz (29/10/2026): a troca nunca derruba a cota de um status —
    # com 3 `coberto` em 2026, os 3 continuam na amostra mesmo que as linhas
    # finais sejam as únicas candidatas a troca.
    minimos = dict(cotas)

    def _trocar(alvo: int, criterio, nao_remover=lambda r: False) -> None:
        n_atual = sum(1 for r in saida if criterio(r))
        if n_atual >= alvo:
            return
        contagem = Counter(r["status"] for r in saida)
        presentes = {_chave(r) for r in saida}
        faltam = [r for r in rows if criterio(r) and _chave(r) not in presentes]
        i = len(saida) - 1
        while faltam and n_atual < alvo and i >= 0:
            atual = saida[i]
            if (not criterio(atual) and not nao_remover(atual)
                    and contagem[atual["status"]] > minimos.get(atual["status"], 0)):
                novo = faltam.pop(0)
                presentes.discard(_chave(atual))
                presentes.add(_chave(novo))
                contagem[atual["status"]] -= 1
                contagem[novo["status"]] += 1
                saida[i] = novo
                n_atual += 1
            i -= 1

    _trocar(min(5, sum(1 for r in rows if _compart(r))), _compart)
    _trocar(min(5, sum(1 for r in rows if _bloq(r))), _bloq, _compart)
    return saida[:n]


def _linha_csv(r: dict) -> dict:
    return {
        "pca_orgao": r.get("orgao"), "pca_cnpj": r.get("cnpj"),
        "pca_descricao": r.get("descricao"), "pca_quantidade": r.get("quantidade"),
        "pca_unidade": r.get("unidade_fornecimento"), "pca_valor": r.get("valor_total"),
        "pca_data_desejada": r.get("data_desejada"), "contrato": r.get("contrato"),
        "modalidade": r.get("modalidade"), "cnpj_signatario": r.get("cnpj_contrato"),
        "vinculo_usado": r.get("nivel"), "vigencia": r.get("vigencia"),
        "saldo": r.get("saldo"), "saldo_disponivel": r.get("saldo_disponivel"),
        "preco_contratado": r.get("valor_unt"),
        "laboratorio": r.get("laboratorio"), "status": r.get("status"),
        "motivo": r.get("motivo"), "moleculas": (r.get("moleculas") or "").replace("|", ", "),
        "dose_pca": r.get("dose_pca"), "forma_pca": r.get("forma_pca"),
        "dose_contrato": r.get("dose_contrato"), "forma_contrato": r.get("forma_contrato"),
        "cobertura_parcial": r.get("cobertura_parcial"),
        "n_itens_contrato": r.get("n_itens_contrato"),
        "item_contrato": r.get("item_contrato"),
        "n_itens_item": r.get("n_itens_item"), "conferido_luiz": "",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--ano", type=int, default=2026)
    ap.add_argument("--n", type=int, default=50)
    # ADICIONADO em 10/11/2026 (Tarefa C2): saída padrão em scripts/medicoes/amostras/
    ap.add_argument("--saida", default=f"scripts/medicoes/amostras/amostra_cobertura_{2026}.csv")
    a = ap.parse_args(argv)

    tmp = tempfile.mktemp(suffix=".db")
    try:
        print(f"copiando {a.db} (somente leitura) para {tmp}...")
        _copia(a.db, tmp)

        from services.dados_publicos import cruzamento

        class DB:
            def get_connection(self):
                return sqlite3.connect(tmp)

        db = DB()
        r = cruzamento.reconstruir(db)
        print(f"build: {r['duracao_s']}s | {r['por_status']} | risco={r['risco']} "
              f"linhas={r['risco_linhas']}")
        conn = sqlite3.connect(tmp)
        totais = dict(conn.execute(
            "SELECT status, COUNT(*) FROM dp_pca_cobertura WHERE ano=? GROUP BY status",
            (a.ano,)).fetchall())
        linhas = _amostra(conn, a.ano, a.n)
        conn.close()
        with open(a.saida, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS, extrasaction="ignore")
            w.writeheader()
            for linha in linhas:
                w.writerow(_linha_csv(linha))
        print(f"amostra: {len(linhas)} linhas em {os.path.abspath(a.saida)}")
        print(f"população por status: {totais}")
        amostra_status = Counter(l["status"] for l in linhas)
        print("amostra por status: " + ", ".join(
            f"{k}={v}" for k, v in sorted(amostra_status.items())))
        for s, q in sorted(totais.items()):
            tem = amostra_status.get(s, 0)
            if tem < min(5, q):
                print(f"AVISO: status {s}: população {q}, amostra {tem} "
                      f"(mínimo {min(5, q)})")
        for linha in linhas:
            print(f"  {linha['uf']} {linha['status']:32s} {linha['motivo']:22s} "
                  f"{(linha['descricao'] or '')[:60]}")
        return 0
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
