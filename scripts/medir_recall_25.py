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
    python scripts/medir_recall_25.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho resolvido. Só LÊ o
banco; nunca grava.
"""
import os
import re
import sys
import json
import random
import unicodedata

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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

#: RADICAIS de sal/éster/contraíon — qualquer token da frase cujo radical bata
#: é ignorado pelo RELAXADO (nos dois lados). Cobrir por radical (e não por
#: palavra exata) pega as variações de gênero/número: SODIC cobre SÓDICA,
#: SÓDICO, SÓDIO; POTASS cobre POTÁSSIO/POTÁSSICO; ACETAT cobre ACETATO/ACETATO.
SAL_RADICAIS = [
    "ACETAT", "CLORIDRAT", "SUCCINAT", "FUMARAT", "MALEAT", "CITRAT",
    "FOSFAT", "SULFAT", "MESILAT", "BESILAT", "TARTRAT", "BROMIDRAT",
    "SODIC", "SODIO", "POTASS", "CALCIC", "CALCIO", "MAGNESIC",
    "MAGNESIO", "HIDRATAD", "MONOIDRAT", "DIIDRAT",
]

MIN_TOKEN = 6   # tokens menores não geram candidato (evita "MEDICAMENTO",
                # "AGUA", "INSULINA", "VIRUS"... — só o relaxado; o estrito
                # continua substring de todos os tokens)
RAIZ = 8        # raiz comum mínima para casamento por raiz

#: D2 — itens de licitação de saúde que são EXAME/DIAGNÓSTICO, não
#: medicamento ("TESTOSTERONA TOTAL", "IGE - dosagem de imunoglobulina",
#: "ANTI-HBS", "reagente anti dengue"...). O matcher estrito casa vários
#: deles hoje; para a medição do recall de MEDICAMENTO eles não entram como
#: candidato. Comparação por _ident (só letras e dígitos).
DIAGNOSTICO = [
    "DOSAGEM DE", "PESQUISA DE ANTICORPOS", "DETERMINACAO DE",
    "REAGENTE PARA DIAGNOSTICO", "EXAME", "ANTI-", "SOROLOGIA",
    "ANALISE DE", "AVALIACAO DE", "TAXA DE", "TEMPO DE", "REAGENTE",
]


def _norm(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


def _e_sal(token: str) -> bool:
    """O token é uma palavra de sal/contraíon (por radical)? (>= MIN_TOKEN.)"""
    return any(token.startswith(r) for r in SAL_RADICAIS)


def _remover_sal(texto: str) -> str:
    """Remove palavras de sal/éster (por radical), deixando o resto intacto."""
    return " ".join(t for t in re.split(r"[^A-Z0-9]+", texto) if t and not _e_sal(t))


def _tokens(texto: str, minlen: int = MIN_TOKEN) -> set:
    return {t for t in re.split(r"[^A-Z0-9]+", texto) if len(t) >= minlen}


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
    ident = re.sub(r"[^A-Z0-9]", "", texto_norm)
    return any(re.sub(r"[^A-Z0-9]", "", t) in ident for t in DIAGNOSTICO)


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
        for i in cands:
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

    rng = random.Random(20260831)
    amostra = rng.sample(candidatos, min(30, len(candidatos)))
    print(f"\n{len(amostra)} casos (amostra ALEATORIA, seed 20260831):")
    for mol, desc, regra in amostra:
        d = desc if len(desc) <= 120 else desc[:117] + "..."
        print(f"{mol}  |  {d}  |  {regra}")


if __name__ == "__main__":
    main()
