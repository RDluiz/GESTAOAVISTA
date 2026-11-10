"""
T4.0 da Onda 4 — reconstruir as amostras que sustentam o desenho da §2.5.

POR QUE ESTE SCRIPT EXISTE
--------------------------
As rotulagens de 31/08 e 01/09 decidiram ADOTAR (SAL/ÉSTER nos dois lados,
D2, faixa RELACIONADA) e REJEITAR (COMBINACAO, PARCIAL, RAIZ8). A auditoria
de 03/09 descobriu que a amostra impressa por aqueles scripts **não era
reprodutível entre processos**: a semente era fixa, mas a ORDEM da população
sorteada mudava com o `PYTHONHASHSEED`. Os contadores sempre valeram; os
julgamentos conferiram um conjunto e o script reportou outro.

Este script re-sorteia as amostras sobre a população correta, de forma
reprodutível, para nova rotulagem. **Ele não decide nada** — quem rotula é
o Luiz (R3).

POR QUE NÃO É SÓ RODAR O `medir_ganho_25.py`
--------------------------------------------
Porque o corpus cresceu: 147.968 itens quando a §2.5 foi medida, **404.190
hoje** (×2,7). O laço do `medir_ganho_25` é O(descrições × moléculas) sem
índice: 528 milhões de classificações, ~100 minutos.

Aqui o mesmo resultado sai em minutos, e a economia é EXATA, não heurística:

  1. **Pré-filtro por token.** `classificar` só devolve nova/relacionada/
     componente quando a base da molécula aparece CONTÍGUA na base da
     descrição — e contiguidade exige o primeiro token presente. Descrição
     que não contém nenhuma chave da molécula não pode gerar essas faixas.
     (`matcher_25.chaves_de_prefiltro` documenta a prova.)
  2. **Replay para o desempate.** O pré-filtro acha os pares CANDIDATOS,
     mas o original resolve cada par (documento, molécula) pela PRIMEIRA
     descrição do documento que classifica — e essa primeira pode ser uma
     'atual' que o pré-filtro não enxerga (o matcher estrito casa por
     SUBSTRING, que não é indexável por token). Então, para cada par
     candidato, o script re-roda `classificar` sobre TODAS as descrições
     daquele documento, em ordem, e fica com a primeira não-nula. Isso
     reproduz o desempate do original exatamente.

O que este script NÃO reporta: o total da faixa 'atual'. Ela não é
indexável e não é necessária para as amostras. Está dito, não escondido.

Equivalência verificada contra o `medir_ganho_25.py` sobre fatia do banco
real — ver `--verificar`.

USO (rede desligada, só leitura):
    python scripts/medicoes/amostras_25.py C:\\caminho\\da\\copia.db
    python scripts/medicoes/amostras_25.py C:\\caminho\\da\\copia.db --docs 200 --verificar
"""
import io
import os
import sys
import json
import random

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) < 2:
    print("uso: python scripts/medicoes/amostras_25.py C:\\caminho\\da\\copia.db "
          "[--docs N] [--verificar] [--seed N]")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
os.environ["ONCOPROD_DB"] = CAMINHO
ARGS = sys.argv[2:]


def _valor(flag, padrao=None):
    if flag in ARGS:
        i = ARGS.index(flag)
        if i + 1 < len(ARGS):
            return int(ARGS[i + 1])
    return padrao


DOCS = _valor("--docs")
SEED = _valor("--seed", 20260903)
VERIFICAR = "--verificar" in ARGS
#: Fatiamento por DOCUMENTO. O levantamento sobre o corpus inteiro não cabe
#: numa única execução no ambiente onde isto roda (limite de ~2 min por
#: chamada); `--de/--ate` processam uma faixa e ACRESCENTAM ao arquivo de
#: saída, de modo que várias execuções somam. O corte é por documento, e o
#: desempate do original é por documento, então fatiar aqui não muda
#: resultado nenhum — cada documento é resolvido inteiro dentro da sua parte.
DE = _valor("--de", 0)
ATE = _valor("--ate")
SAIDA = None
if "--saida" in ARGS:
    i = ARGS.index("--saida")
    if i + 1 < len(ARGS):
        SAIDA = os.path.abspath(os.path.expanduser(ARGS[i + 1]))
AMOSTRAR = "--amostrar" in ARGS

import database                                       # noqa: E402
from services import molecula_norm as mn              # noqa: E402
from services import matcher_25 as mt                 # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}\n")


def _vocabulario():
    conn = db.get_connection()
    try:
        todas = set()
        for sql in (
            "SELECT DISTINCT UPPER(TRIM(principio_ativo)) FROM contratos "
            "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''",
            "SELECT DISTINCT UPPER(TRIM(COALESCE(dcb_base, dcb))) "
            "FROM reme_itens WHERE TRIM(COALESCE(dcb_base, dcb, '')) <> ''",
            "SELECT DISTINCT UPPER(TRIM(COALESCE(principio_ativo, molecula, "
            "nome))) FROM produtos_prioritarios WHERE "
            "TRIM(COALESCE(principio_ativo, molecula, nome, '')) <> ''",
        ):
            todas |= {r[0] for r in conn.execute(sql)}
    finally:
        conn.close()
    return {m for m in todas if not mn.eh_excluido(m)}


def _corpus():
    """(chave, descricao) na MESMA ordem que o `medir_ganho_25` monta."""
    sql = "SELECT chave, itens FROM pncp_itens_cache"
    if DOCS:
        sql += f" LIMIT {int(DOCS)}"
    elif ATE is not None:
        sql += f" LIMIT {int(ATE) - int(DE)} OFFSET {int(DE)}"
    conn = db.get_connection()
    try:
        linhas = conn.execute(sql).fetchall()
    finally:
        conn.close()
    corpus = []
    for chave, js in linhas:
        try:
            lista = json.loads(js)
        except Exception:
            continue
        for it in lista:
            d = str(it.get("descricao") or "").strip()
            if d:
                corpus.append((chave, d))
    return corpus


def levantar(vocab, corpus):
    """Pares (documento, molécula) por faixa — exato para nova/relacionada/
    componente; ver o cabeçalho para o que NÃO é reportado."""
    mols = [mt.preparar_mol(m) for m in sorted(vocab)]
    descs = [mt.preparar_desc(c, d) for c, d in corpus]

    # Índice: token de base -> índices de moléculas que o exigem.
    por_chave = {}
    for i, m in enumerate(mols):
        for k in mt.chaves_de_prefiltro(m):
            por_chave.setdefault(k, []).append(i)

    # Descrições de cada documento, em ordem (o replay precisa disso).
    do_doc = {}
    for j, d in enumerate(descs):
        do_doc.setdefault(d["chave"], []).append(j)

    # 1) pré-filtro: quais pares (documento, molécula) merecem exame
    candidatos = set()
    for d in descs:
        vistos_desc = set()
        for t in d["base"]:
            for i in por_chave.get(t, ()):
                if i not in vistos_desc:
                    vistos_desc.add(i)
                    candidatos.add((d["chave"], i))

    # 2) replay: a PRIMEIRA descrição do documento que classifica é a que
    #    vale — inclusive se ela for 'atual' e bloquear o par.
    faixas = {"nova": [], "relacionada": [], "componente": []}
    bloqueados_por_atual = 0
    for chave, i in sorted(candidatos):
        m = mols[i]
        for j in do_doc[chave]:
            cls = mt.classificar(m, descs[j])
            if not cls:
                continue
            if cls == "atual":
                bloqueados_por_atual += 1
            elif isinstance(cls, tuple):
                faixas["componente"].append(
                    (m["raw"], descs[j]["orig"], " ".join(cls[2])))
            else:
                faixas[cls].append((m["raw"], descs[j]["orig"]))
            break
    return faixas, len(candidatos), bloqueados_por_atual


def _gravar(faixas, n_cand, n_atual):
    with io.open(SAIDA, "a", encoding="utf-8") as f:
        for faixa in ("nova", "relacionada", "componente"):
            for item in faixas[faixa]:
                f.write(json.dumps([faixa] + list(item),
                                   ensure_ascii=False) + "\n")
        f.write(json.dumps(["#meta", n_cand, n_atual]) + "\n")


def _amostrar(exportar=None):
    faixas = {"nova": [], "relacionada": [], "componente": []}
    cand = atual = 0
    with io.open(SAIDA, encoding="utf-8") as f:
        for linha in f:
            reg = json.loads(linha)
            if reg[0] == "#meta":
                cand += reg[1]
                atual += reg[2]
            else:
                faixas[reg[0]].append(tuple(reg[1:]))
    print(f"população acumulada (arquivo {os.path.basename(SAIDA)}):")
    print(f"  pares candidatos examinados .................... {cand}")
    print(f"  resolvidos como 'atual' (o estrito já pega) ... {atual}")
    for k in ("nova", "relacionada", "componente"):
        print(f"  {k:12} .................................... {len(faixas[k])}")

    rng = random.Random(SEED)
    exportado = {}
    for faixa, quantos, rotulos in (
            ("nova", 20, "[V] verdadeiro  [F] fronteira  [X] falso"),
            ("relacionada", 20, "[V] mesma molécula, sal/forma diferente  "
                                "[X] molécula diferente"),
            ("componente", 20, "[V] o componente é o produto  [X] não é")):
        pop = sorted(faixas[faixa])      # ordem fixa antes de sortear
        print(f"\n{'='*74}\nAMOSTRA DE {min(quantos,len(pop))} — faixa "
              f"{faixa.upper()}  (população {len(pop)}, seed {SEED})")
        print(f"{'='*74}\n{rotulos}\n")
        escolhidos = rng.sample(pop, min(quantos, len(pop)))
        exportado[faixa] = {"populacao": len(pop), "casos": escolhidos}
        for item in escolhidos:
            if len(item) == 3:
                mol, desc, comp = item
                print(f"  ____  {mol[:40]:42} | {desc[:56]:58} | {comp[:24]}")
            else:
                mol, desc = item
                print(f"  ____  {mol[:40]:42} | {desc[:78]}")
    if exportar:
        with io.open(exportar, "w", encoding="utf-8") as f:
            json.dump(exportado, f, ensure_ascii=False, indent=1)
        print(f"\namostras exportadas para {exportar}")


def main():
    if AMOSTRAR:
        if not SAIDA or not os.path.exists(SAIDA):
            print("RECUSADO: --amostrar exige --saida com o arquivo já gerado.")
            sys.exit(2)
        exp = None
        if "--exportar" in ARGS:
            i = ARGS.index("--exportar")
            if i + 1 < len(ARGS):
                exp = os.path.abspath(os.path.expanduser(ARGS[i + 1]))
        _amostrar(exp)
        return

    vocab = _vocabulario()
    corpus = _corpus()
    docs = len({c for c, _ in corpus})
    faixa_txt = f" [documentos {DE}..{ATE}]" if ATE is not None else ""
    print(f"vocabulário (pós-exclusão D3): {len(vocab)}")
    print(f"corpus: {len(corpus)} itens ({docs} documentos)"
          + ("  [FATIA]" if DOCS else "") + faixa_txt)

    faixas, n_cand, n_atual = levantar(vocab, corpus)
    print(f"\npares candidatos examinados: {n_cand}")
    print(f"  resolvidos como 'atual' (o estrito já pega) ... {n_atual}")
    for k in ("nova", "relacionada", "componente"):
        print(f"  {k:12} .................................... {len(faixas[k])}")

    if SAIDA:
        _gravar(faixas, n_cand, n_atual)
        print(f"\ngravado em {SAIDA}")
        return

    if VERIFICAR:
        print("\n[--verificar] compare estes números com "
              "`python scripts/medicoes/medir_ganho_25.py <mesmo banco>`:")
        print("  'nova', 'relacionada' e 'componente' têm que bater EXATAMENTE.")
        print("  'atual' NÃO bate — aqui só se contam os pares candidatos.")
        return

    rng = random.Random(SEED)
    for faixa, quantos, rotulos in (
            ("nova", 20, "[V] verdadeiro  [F] fronteira  [X] falso"),
            ("relacionada", 20, "[V] mesma molécula, sal/forma diferente  "
                                "[X] molécula diferente"),
            ("componente", 20, "[V] o componente é o produto  [X] não é")):
        pop = sorted(faixas[faixa])
        print(f"\n{'='*74}\nAMOSTRA DE {min(quantos,len(pop))} — faixa "
              f"{faixa.upper()}  (população {len(pop)}, seed {SEED})")
        print(f"{'='*74}\n{rotulos}\n")
        for item in rng.sample(pop, min(quantos, len(pop))):
            if len(item) == 3:
                mol, desc, comp = item
                print(f"  ____  {mol[:40]:42} | {desc[:56]:58} | {comp[:24]}")
            else:
                mol, desc = item
                print(f"  ____  {mol[:40]:42} | {desc[:78]}")


if __name__ == "__main__":
    main()
