"""
Medição de RECALL do casamento por texto (§2.5) — v2 (31/08/2026)

A pergunta certa (após revisão): dada uma descrição de item que CONTÉM uma
molécula nossa escrita de outra forma, o matcher atual acha?

  · ESTRITO  = o de hoje (`bate_algum_grupo`: substring de TODOS os tokens),
               intocado.
  · RELAXADO = deliberadamente permissivo, SÓ para gerar candidatos:
      - ignora prefixo/sufixo de sal/éster ("ACETATO DE", "CLORIDRATO DE",
        "SÓDICO", "DE SÓDIO", "TRI-HIDRATADO", "SUCCINATO DE", ...) nos DOIS
        lados;
      - aceita UM dos tokens de uma combinação (; ou +) — o caso
        ALFAFOLITROPINA+ALFALUTROPINA x ALFAFOLITROPINA 300 UI;
      - aceita raiz comum >= 8 caracteres entre token da molécula e da
        descrição (ex.: ZOLEDRONATO x ZOLEDRONICO);
      - casa token com FRONTEIRA de palavra, não substring solta.
  A regra do relaxado que disparou sai em cada linha (COMBINACAO / SAL /
  PARCIAL / RAIZ8). NADA é classificado como "motivo" — quem rotula
  "mesma molécula" vs "molécula diferente" é o Luiz, e a distribuição real
  sai dos rótulos, não de heurística.

CANDIDATOS = pares (molécula, descrição) em que o RELAXADO casa e o ESTRITO
não. É esse conjunto que contém os achados perdidos — junto com falso
positivo, que é o que a revisão humana separa.

Corpus: itens reais do `pncp_itens_cache` (subproduto da T2.1: 1.210
documentos, ~55 mil descrições). Vocabulário curado: contratos.principio_ativo
+ reme_itens (dcb_base/dcb — não existe coluna `descricao`) +
produtos_prioritarios (principio_ativo/molecula/nome — não `descricao`).
Esse vocabulário curado (622 contratos / 472 prioritária / 628 REME) é a base
de partida da §2.5.

USO (rede desligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t25.db"
    python scripts/medicoes/medir_recall_25.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho resolvido. Só LÊ o
banco; nunca grava.
"""
import os
import sys
import json
import random
import hashlib

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python medir_recall_25.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
os.environ["ONCOPROD_DB"] = CAMINHO

import database                          # noqa: E402
from services.pncp_service import grupos_de_termos, bate_algum_grupo  # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'. Abortando.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")

# ── Critério da §2.5: importado, não redefinido (R4 da Onda 3) ───────────
# Mesma definição que `medir_ganho_25.py` usa e que a medição do CATMAT
# (Onda 3) passou a precisar. Uma cópia só, em `services/molecula_norm.py`;
# equivalência verificada sobre 1.316 entradas do vocabulário e 56.024
# descrições reais, ~1,08 milhão de comparações, ZERO divergência
# (02/09/2026).
#
# `_tokens` aqui devolve CONJUNTO (no ganho devolve lista em ordem) e
# `_remover_sal` NÃO filtra por tamanho — as duas diferenças são as
# originais destes scripts, e o módulo expõe as duas formas de propósito.
from services import molecula_norm as _mn               # noqa: E402

SAL_RADICAIS = _mn.SAL_RADICAIS
MIN_TOKEN = _mn.MIN_TOKEN
RAIZ = _mn.RAIZ
DIAGNOSTICO = _mn.DIAG_CORPUS

_norm = _mn.norm
_e_sal = _mn.e_sal
_remover_sal = _mn.remover_sal
_tokens = _mn.tokens_set

def _vocabulario():
    conn = db.get_connection()
    try:
        de_contratos = {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(principio_ativo)) FROM contratos "
            "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''")}
        reme = {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(COALESCE(dcb_base, dcb))) "
            "FROM reme_itens WHERE TRIM(COALESCE(dcb_base, dcb, '')) <> ''")}
        prio = {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(COALESCE(principio_ativo, molecula, nome))) "
            "FROM produtos_prioritarios "
            "WHERE TRIM(COALESCE(principio_ativo, molecula, nome, '')) <> ''")}
    finally:
        conn.close()
    return de_contratos, reme, prio


def _e_diagnostico(texto_norm: str) -> bool:
    """A descrição parece exame/diagnóstico (termos do D2, por _ident)?"""
    return _mn.e_diagnostico_corpus(texto_norm)


def _corpus_itens():
    """(descricao normalizada, descricao original) de cada item do cache.

    Descrições que parecem exame/diagnóstico (D2) são EXCLUÍDAS: não geram
    candidato — o recall aqui é de MEDICAMENTO.
    """
    conn = db.get_connection()
    try:
        linhas = conn.execute("SELECT itens FROM pncp_itens_cache").fetchall()
    finally:
        conn.close()
    corpus = []
    excluidos = 0
    for (itens_json,) in linhas:
        try:
            lista = json.loads(itens_json)
        except Exception:
            continue
        for it in lista:
            orig = str(it.get("descricao") or "").strip()
            if not orig:
                continue
            tn = _norm(orig)
            if _e_diagnostico(tn):
                excluidos += 1
                continue
            corpus.append((tn, orig))
    print(f"  descricoes excluidas por DIAGNOSTICO (D2): {excluidos}")
    return corpus


def _montar_indices(corpus):
    """token -> indices; prefixo8 -> indices. Descrições SEM sal nos tokens."""
    indice, indice8 = {}, {}
    for i, (tn, _) in enumerate(corpus):
        for t in _tokens(_remover_sal(tn)):
            indice.setdefault(t, set()).add(i)
            if len(t) >= RAIZ:
                indice8.setdefault(t[:RAIZ], set()).add(i)
    return indice, indice8


def _preparar_mol(mol):
    e_comb = (";" in mol) or ("+" in mol)
    limpo = _remover_sal(mol)
    toks = _tokens(limpo)
    return {"raw": mol, "e_comb": e_comb, "toks": toks,
            "tinha_sal": bool(_tokens(mol) - toks),
            "prefixos8": {t[:RAIZ] for t in toks if len(t) >= RAIZ}}


def _regra_disparada(m, texto_norm):
    """Primeira regra do relaxado que dispara — ou None.

    D1 (rotulagem): o sal é removido nos DOIS lados, e a palavra de sal
    (SODICA, BROMETO...) NUNCA é o que decide o casamento. Se, após remover o
    sal da descrição, só a palavra de sal comum sobra, NÃO há casamento.
    """
    toks = _tokens(_remover_sal(texto_norm))
    if not toks:
        return None                    # só o sal em comum — não casa (D1)
    if m["e_comb"] and m["toks"] & toks:
        return "COMBINACAO"
    if m["tinha_sal"] and m["toks"] & toks:
        return "SAL"
    if m["toks"] & toks:
        return "PARCIAL"
    if m["prefixos8"] & {t[:RAIZ] for t in toks if len(t) >= RAIZ}:
        return "RAIZ8"
    return None


def main():
    contratos, reme, prio = _vocabulario()
    todas = contratos | reme | prio
    corpus = _corpus_itens()
    print(f"vocabulario curado: contratos={len(contratos)} reme={len(reme)} "
          f"prioritarios={len(prio)} | uniao={len(todas)}")
    print(f"corpus de itens do cache: {len(corpus)} descricoes\n")

    indice, indice8 = _montar_indices(corpus)

    candidatos = []
    for mol in sorted(todas):
        m = _preparar_mol(mol)
        if not m["toks"]:
            continue
        cands = set()
        for t in m["toks"]:
            cands |= indice.get(t, set())
        for p in m["prefixos8"]:
            cands |= indice8.get(p, set())
        grupos = grupos_de_termos(mol)
        # `sorted` NÃO é enfeite. `cands` é um set alimentado por iteração
        # sobre sets de STRINGS, e a ordem de iteração de string depende do
        # PYTHONHASHSEED, que muda a cada processo. Sem ordenar aqui, a lista
        # `candidatos` sai numa ordem diferente a cada execução — e o
        # `rng.sample(seed=20260831)` lá embaixo, apesar da semente fixa,
        # imprime uma AMOSTRA DIFERENTE a cada vez.
        #
        # Medido em 02/09/2026 no script pristino: 3 execuções, 2 saídas
        # distintas; com PYTHONHASHSEED=0, estável. Os CONTADORES sempre
        # foram corretos (são independentes de ordem) — o que não se
        # sustentava era a amostra: rotular 30 casos à mão e depois re-rodar
        # para conferir devolvia outros 30. Uma amostra que não se
        # re-deriva não é evidência auditável.
        for i in sorted(cands):
            if bate_algum_grupo(corpus[i][0], grupos):
                continue          # o ESTRITO já casa — não é candidato
            regra = _regra_disparada(m, corpus[i][0])
            if regra:
                candidatos.append((mol, corpus[i][1], regra))

    from collections import Counter
    regras = Counter(r for _, _, r in candidatos)
    moleculas = {mol for mol, _, _ in candidatos}
    print(f"CANDIDATOS (relaxado casa e estrito nao): {len(candidatos)}")
    print(f"  moleculas distintas envolvidas: {len(moleculas)}")
    print("  por regra do relaxado (primeira que disparou):")
    for k, v in regras.most_common():
        print(f"    {k:11} {v:5}  ({100*v/max(len(candidatos),1):.1f}%)")

    # ── T4.0 (Onda 4): amostras POR DECISÃO + prova de reprodutibilidade ──
    # O sorteio único de 30 misturava as faixas e não dava a cada decisão
    # (REJEITAR COMBINACAO/PARCIAL/RAIZ8) uma leitura limpa. Sortear por
    # faixa com a MESMA semente, sobre a lista que o `sorted()` em `cands`
    # já deixou em ordem estável (defeito 1 da auditoria de 03/09): a mesma
    # execução devolve a mesma amostra, e o REPRO_HASH final prova.
    por_faixa = {}
    for mol, desc, regra in candidatos:
        por_faixa.setdefault(regra, []).append((mol, desc))

    repro = []
    rng = random.Random(20260831)
    for regra in ("COMBINACAO", "PARCIAL", "RAIZ8"):
        linhas = por_faixa.get(regra, [])
        n = min(10, len(linhas))
        amostra = rng.sample(linhas, n)
        print(f"\namostra {n} de {regra} (seed 20260831) — faixa "
              f"REJEITADA em 31/08; revalidar:")
        for mol, desc in amostra:
            d = desc if len(desc) <= 120 else desc[:117] + "..."
            linha = f"{mol}  |  {d}"
            repro.append(linha)
            print(f"  {linha}")

    h = hashlib.md5()
    for linha in repro:
        h.update(linha.encode("utf-8", "replace"))
    print(f"\nREPRO_HASH (md5 das {len(repro)} linhas de amostra acima): "
          f"{h.hexdigest()}")


if __name__ == "__main__":
    main()
