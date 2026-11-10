"""
T3.2 da Onda 3 — os TRÊS PORTÕES do CATMAT (docs/historico/PROMPT_DEV_PNCP_ONDA3.md §5).

MEDIÇÃO PURA. Este script não cria tabela de sinônimo, não toca no matcher
de produção e não grava nada: só LÊ o banco e imprime números. A tabela de
sinônimos, se vier, é onda separada e depende dos três portões passarem.

  · Portão 1 — COBERTURA. Das entradas do vocabulário curado, quantas casam
    com o `nomePdm` de um PDM da classe 6505? Reprova abaixo de 50%.
  · Portão 2 — SINÔNIMO DE VERDADE. Das que casaram, quantas ganham uma
    grafia que hoje NÃO temos? Reprova se a esmagadora maioria já era nossa.
  · Portão 3 — GANHO PROJETADO. Sobre o corpus de itens, quantas linhas
    NOVA/RELACIONADA aparecem ALÉM da linha de base da §2.5? Reprova se for
    marginal ou se a amostra mostrar ruído alto.

**Cada portão tem parada.** Reprovou, o script para e escreve o achado
negativo. Achado negativo é entregável válido — já aconteceu três vezes
neste projeto (§2.2, §2.8, faixa COMPONENTE da §2.5).

USO (rede desligada; o catálogo já tem que estar carregado):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t32.db"
    python scripts/medicoes/carregar_catmat.py "C:\\Users\\PICHAU\\t32.db" --ativar
    python scripts/medicoes/medir_catmat_pdm.py "C:\\Users\\PICHAU\\t32.db"

    --ate N          para depois do portão N (1, 2 ou 3)
    --limite-docs N  Portão 3 sobre os N primeiros documentos do cache
                     (ensaio rápido; o número final exige o corpus inteiro)

CUSTO DO PORTÃO 3: o corpus completo (147.968 itens x ~1.300 moléculas) leva
da ordem de 35-40 minutos numa passada — medido em 02/09/2026 extrapolando
uma fatia de 3.531 itens em 52 s. Não é travamento; é o tamanho do problema.

A normalização é a da §2.5, importada de `services/molecula_norm.py` (R4).
Escrever uma nova aqui tornaria estes números incomparáveis com os 8.022 /
505 da §2.5 — que é justamente a comparação que dá sentido à medição.
"""
import os
import re
import sys
import json
import random

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) < 2:
    print("uso: python scripts/medicoes/medir_catmat_pdm.py C:\\caminho\\da\\copia.db "
          "[--ate N] [--limite-docs N]")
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


ATE = _valor("--ate", 3)
LIMITE_DOCS = _valor("--limite-docs")
SEED = 20260902

import database                                              # noqa: E402
from services import molecula_norm as mn                     # noqa: E402
from services import catmat_service as cat                   # noqa: E402
from services.pncp_service import (                          # noqa: E402
    grupos_de_termos, bate_algum_grupo)

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}\n")


def _linha(c="─"):
    print(c * 74)


def _reprovar(portao: str, motivo: str):
    _linha("=")
    print(f"PORTÃO {portao}: REPROVADO")
    print(motivo)
    print("\nACHADO NEGATIVO. O script para aqui, de propósito: seguir para o "
          "portão seguinte com este em vermelho é o anti-padrão nomeado na "
          "§6 do prompt ('resultado promissor, vale seguir').")
    _linha("=")
    sys.exit(0)


# ── Insumos ──────────────────────────────────────────────────────────────

def _vocabulario():
    """As três fontes curadas, menos a exclusão do vocabulário (D3)."""
    conn = db.get_connection()
    try:
        contratos = {r[0] for r in conn.execute(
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
    todas = contratos | reme | prio
    print(f"vocabulário curado: contratos={len(contratos)} reme={len(reme)} "
          f"prioritários={len(prio)} | união={len(todas)}")
    limpo = {m for m in todas if not mn.eh_excluido(m)}
    print(f"  após exclusão do vocabulário (D3): {len(limpo)}")
    return limpo


def _pdms():
    """Nomes de PDM da 6505, separando o lixo do catálogo ANTES de medir."""
    conn = db.get_connection()
    try:
        linhas = conn.execute(
            "SELECT nome_pdm, status_pdm, ausente_em FROM catmat_pdm "
            "WHERE codigo_classe = ?", (cat.CLASSE_MEDICAMENTOS,)).fetchall()
    finally:
        conn.close()
    if not linhas:
        print("FATAL: `catmat_pdm` está vazia. Rode antes:\n"
              "  python scripts/medicoes/carregar_catmat.py <banco> --ativar")
        sys.exit(2)

    presentes = [l for l in linhas if l[2] is None]
    nomes = {str(l[0]).strip() for l in presentes if str(l[0] or "").strip()}
    lixo = {n for n in nomes if cat.e_lixo_pdm(n)}
    uteis = nomes - lixo
    ativos = {str(l[0]).strip() for l in presentes if l[1]}

    print(f"\nPDMs da classe 6505: {len(linhas)} linhas "
          f"({len(linhas) - len(presentes)} marcadas ausentes)")
    print(f"  nomes distintos: {len(nomes)} | ativos: {len(ativos)}")
    print(f"  LIXO de catálogo (D3 do CATMAT): {len(lixo)} "
          f"({100*len(lixo)/max(len(nomes),1):.1f}%)")
    for n in sorted(lixo)[:12]:
        print(f"    · {n}")
    if len(lixo) > 12:
        print(f"    ... e mais {len(lixo)-12}")
    print(f"  PDMs úteis (denominador honesto): {len(uteis)}")
    return uteis


# ── PORTÃO 1 — cobertura ─────────────────────────────────────────────────

def portao_1(vocab, pdms):
    _linha("=")
    print("PORTÃO 1 — COBERTURA DO VOCABULÁRIO PELOS PDMs")
    _linha("=")

    por_ident = {}
    por_base = {}
    # `sorted` pelo mesmo motivo do `medir_recall_25.py`: `pdms` é um set de
    # strings, e sem ordenar as listas de PDM saem em ordem que muda a cada
    # processo — o que faz o `rng.sample` do Portão 2 imprimir uma amostra
    # diferente a cada execução, apesar da semente fixa. O defeito estava no
    # script de recall desde 31/08 e eu o repeti aqui em 02/09; achado na
    # varredura de 03/09.
    for p in sorted(pdms):
        por_ident.setdefault(mn.ident(p), []).append(p)
        base = tuple(mn.base_lista(mn.norm(p)))
        if base:
            por_base.setdefault(base, []).append(p)

    exato, normalizado, sem = {}, {}, []
    for v in sorted(vocab):
        i = mn.ident(v)
        if i in por_ident:
            exato[v] = por_ident[i]
            continue
        base = tuple(mn.base_lista(mn.norm(v)))
        if base and base in por_base:
            normalizado[v] = por_base[base]
            continue
        sem.append(v)

    total = len(vocab)
    casaram = len(exato) + len(normalizado)
    pct = 100 * casaram / max(total, 1)
    print(f"\nentradas do vocabulário: {total}")
    print(f"  casamento EXATO ............ {len(exato):5}  "
          f"({100*len(exato)/max(total,1):.1f}%)")
    print(f"  casamento PÓS-NORMALIZAÇÃO . {len(normalizado):5}  "
          f"({100*len(normalizado)/max(total,1):.1f}%)")
    print(f"  SEM casamento .............. {len(sem):5}  "
          f"({100*len(sem)/max(total,1):.1f}%)")
    print(f"\n  COBERTURA = {casaram}/{total} = {pct:.1f}%")

    print("\nganho que a normalização da §2.5 trouxe sozinha "
          f"(o sal fora de ordem): +{len(normalizado)} entradas, "
          f"{100*len(normalizado)/max(total,1):.1f} pontos de cobertura.")
    rng = random.Random(SEED)
    if normalizado:
        print("  exemplos (nossa grafia | PDM):")
        for v in rng.sample(sorted(normalizado), min(8, len(normalizado))):
            print(f"    {v[:42]:44} | {normalizado[v][0][:40]}")

    print(f"\nAMOSTRA DE 20 SEM-CASAMENTO (seed {SEED}) — rotular à mão:")
    print("  [G] grafia nossa  [C] o CATMAT não tem  [V] nem devia estar no "
          "vocabulário (candidata à VOCABULARIO_EXCLUIDOS)\n")
    for v in rng.sample(sem, min(20, len(sem))):
        print(f"  ____  {v}")

    # EXPOSIÇÃO DA COBERTURA (varredura de 03/09/2026).
    # A régua casa por BASE — sal e tokens curtos removidos. Quando duas
    # entradas nossas colapsam na mesma base e diferem só por um token curto
    # de verdade (FATOR IX x FATOR VIII), o "casou" pode ter sido com o PDM
    # da OUTRA. Não dá para corrigir mudando a régua sem quebrar a
    # comparabilidade com a §2.5 (R4) — mas dá para dizer de quanto se trata.
    ambiguas = {}
    for v in sorted(vocab):
        b = tuple(mn.base_lista(mn.norm(v)))
        if b:
            ambiguas.setdefault(b, []).append(v)
    bases_ruins = {b for b, vs in ambiguas.items() if len(vs) > 1
                   and len({mn.discriminadores_curtos(x) for x in vs}) > 1}
    expostas = [v for v in list(exato) + list(normalizado)
                if tuple(mn.base_lista(mn.norm(v))) in bases_ruins]
    print(f"\nEXPOSIÇÃO deste número: {len(expostas)} das {casaram} entradas "
          f"cobertas ({100*len(expostas)/max(casaram,1):.1f}%) estão numa base")
    print("que outra entrada do vocabulário também ocupa, diferindo só por um")
    print("token curto que a régua descarta. Nessas, o casamento pode ter sido")
    print("com o PDM da molécula vizinha. Ver scripts/medicoes/auditar_min_token.py.")

    if pct < 50:
        _reprovar("1 (cobertura)",
                  f"Cobertura de {pct:.1f}%, abaixo do piso de 50%. O PDM não "
                  "é a fonte de sinônimos que a §2.5 esperava.\n"
                  "A T3.1 continua valendo por si: o catálogo local serve à "
                  "T3.3 (segundo eixo por código) e à T3.5 (PCA por "
                  "catálogo), que não dependem deste portão.")
    print(f"\nPORTÃO 1: APROVADO ({pct:.1f}% >= 50%)")
    return exato, normalizado, sem


# ── PORTÃO 2 — o PDM agrega grafia que não temos? ────────────────────────

def portao_2(vocab, exato, normalizado):
    _linha("=")
    print("PORTÃO 2 — O PDM AGREGA GRAFIA QUE HOJE NÃO TEMOS?")
    _linha("=")
    print("\nRégua: um `nomePdm` só é grafia NOVA se o matcher ESTRITO de "
          "hoje\n(`bate_algum_grupo` sobre `grupos_de_termos`) não o "
          "reconheceria a\npartir de NENHUMA entrada do vocabulário. Se "
          "reconheceria, já era nosso.")

    grupos_vocab = [(v, grupos_de_termos(v)) for v in sorted(vocab)]

    pares_novos, pares_ja_tinhamos = [], []
    for origem in (exato, normalizado):
        for v, lista in origem.items():
            for p in lista:
                if any(bate_algum_grupo(p, g) for _, g in grupos_vocab):
                    pares_ja_tinhamos.append((v, p))
                else:
                    pares_novos.append((v, p))

    total = len(pares_novos) + len(pares_ja_tinhamos)
    pct = 100 * len(pares_novos) / max(total, 1)
    print(f"\npares (nossa entrada x PDM) examinados: {total}")
    print(f"  grafia que JÁ tínhamos ..... {len(pares_ja_tinhamos):5}  "
          f"({100-pct:.1f}%)")
    print(f"  grafia NOVA ................ {len(pares_novos):5}  ({pct:.1f}%)")

    # A PERGUNTA QUE DECIDE O PORQUÊ, e não só o quanto.
    #
    # A régua acima compara com o matcher ESTRITO — que é o que roda em
    # produção hoje. Mas a §2.5 já mediu (e ainda não implementou) uma régua
    # mais larga: remover sal dos dois lados e exigir a base igual. Se as
    # grafias "novas" que o CATMAT traz forem justamente as que essa régua
    # já cobriria, o catálogo não é uma fonte nova de recall — é um pedaço
    # pequeno de um conserto que o projeto já tem medido em 8.022 linhas
    # NOVA e 505 RELACIONADA, e que custa zero requisição de API.
    #
    # É a diferença entre "o CATMAT não serve" e "o CATMAT serve, mas para
    # um problema que já tem solução melhor". As duas reprovam o portão; só
    # a segunda diz o que fazer em seguida.
    cobertas = [(v, p) for v, p in pares_novos
                if mn.base_lista(mn.norm(v)) == mn.base_lista(mn.norm(p))]
    fora = [par for par in pares_novos if par not in cobertas]
    print(f"\n  dessas {len(pares_novos)} grafias novas, a regra da §2.5 "
          f"(base sem sal) já cobre {len(cobertas)} "
          f"({100*len(cobertas)/max(len(pares_novos),1):.0f}%)")
    print(f"  fora do alcance da §2.5, isto é, ganho EXCLUSIVO do CATMAT: "
          f"{len(fora)}")
    for v, p in fora[:10]:
        print(f"    · {v[:42]:44} | {p[:40]}")

    rng = random.Random(SEED)
    if pares_novos:
        print(f"\nAMOSTRA DE 20 GRAFIAS NOVAS (seed {SEED}) — rotular à mão:")
        print("  [S] sinônimo real da mesma molécula  [D] molécula diferente "
              " [L] lixo\n")
        for v, p in rng.sample(pares_novos, min(20, len(pares_novos))):
            print(f"  ____  {v[:40]:42} | {p[:40]}")

    if pct < 10:
        extra = ""
        if len(fora) == 0 and pares_novos:
            extra = ("\n\nE o pouco que ele traz não é dele: as "
                     f"{len(pares_novos)} grafias novas estão TODAS dentro do "
                     "que a regra da §2.5 (remover sal dos dois lados) já "
                     "cobre — 8.022 linhas NOVA e 505 RELACIONADA, medidas, "
                     "sem custo de API e sem catálogo externo. O CATMAT não é "
                     "uma fonte nova de recall; é um pedaço pequeno de um "
                     "conserto que já está medido e ainda não foi "
                     "implementado. O próximo passo não é tabela de "
                     "sinônimos: é levar a §2.5 para produção.")
        elif fora:
            extra = (f"\n\nSobram {len(fora)} grafias fora do alcance da "
                     "§2.5 — ganho exclusivo do catálogo. É pouco para mover "
                     "o portão, mas está listado acima e merece o olho antes "
                     "de descartar de vez.")
        _reprovar("2 (sinônimo de verdade)",
                  f"Só {pct:.1f}% dos pares trazem grafia nova ({len(pares_novos)} "
                  f"de {total}). O catálogo confirma o que já sabíamos e não "
                  "adiciona recall.\nCasar não é o mesmo que acrescentar: um "
                  "portão 1 alto com portão 2 baixo significa exatamente que "
                  "o CATMAT concorda conosco — e concordância não move "
                  "número nenhum." + extra)
    print(f"\nPORTÃO 2: APROVADO ({len(pares_novos)} grafias novas, {pct:.1f}%)")
    return pares_novos


# ── PORTÃO 3 — ganho projetado sobre o corpus ────────────────────────────

# As três funções abaixo (`_preparar_mol`, `_preparar_desc`, `_classificar`)
# repetem a régua de classificação do `medir_ganho_25.py`. Não dá para
# importá-las de lá: aquele script executa a CLI no topo do módulo, e
# importá-lo abriria banco e mataria o processo por falta de argumento.
#
# Por isso a equivalência foi PROVADA por número, não por leitura: os dois
# rodaram sobre o mesmo banco (25 documentos, 2.253 itens) em 02/09/2026 e
# deram exatamente a mesma linha de base —
#     atual=1485  nova=301  relacionada=24  componente=348
# Se você mexer aqui, refaça esse confronto no mesmo commit; do contrário o
# "ganho além da base" do Portão 3 estará comparando duas réguas diferentes,
# que é a forma mais silenciosa de fabricar um ganho que não existe.
def _preparar_mol(mol: str):
    """Idêntico ao `_preparar_mol` do `medir_ganho_25.py` (mesma régua)."""
    grupos = grupos_de_termos(mol)
    norm = mn.norm(mol)
    if norm in mn.GENERICOS:
        forma = mn.GENERICOS[norm]
        g = grupos_de_termos(forma)
        return {"raw": mol, "grupos": [g[0]] if g else [],
                "base": mn.base_lista(forma), "sal": None, "form": None,
                "e_comb": False, "componentes": [], "generico": True}
    comps = [c for c in re.split(r"[;+]+", norm) if c.strip()]
    return {"raw": mol, "grupos": grupos, "base": mn.base_lista(norm),
            "sal": mn.sal_de(norm), "form": mn.form_de(norm),
            "e_comb": len(comps) > 1,
            "componentes": [mn.base_lista(c) for c in comps
                            if mn.base_lista(c)],
            "generico": False}


def _preparar_desc(chave, desc):
    d = mn.norm(desc)
    return {"chave": chave, "orig": desc, "norm": d, "base": mn.base_lista(d),
            "sal": mn.sal_de(d), "form": mn.form_de(d),
            "farm": mn.marcador_farmaceutico(d),
            "diag": mn.marcador_diagnostico(d)}


def _classificar(m, d):
    """'atual' | 'nova' | 'relacionada' | ('componente', i, comp) | None."""
    if bate_algum_grupo(d["norm"], m["grupos"]):
        if d["diag"] and not d["farm"]:
            return None
        return "atual"
    if not (d["farm"] or not d["diag"]):
        return None
    if m["generico"]:
        return None
    if m["base"] and mn.contiguo(m["base"], d["base"]):
        if (m["sal"] and d["sal"] and m["sal"] != d["sal"]) or \
           (m["form"] and d["form"] and m["form"] != d["form"]):
            return "relacionada"
        return "nova"
    if m["e_comb"]:
        for i, comp in enumerate(m["componentes"]):
            if comp and mn.contiguo(comp, d["base"]):
                return ("componente", i, comp)
    return None


def _corpus():
    sql = "SELECT chave, itens FROM pncp_itens_cache"
    if LIMITE_DOCS:
        sql += f" LIMIT {int(LIMITE_DOCS)}"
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


def portao_3(vocab, pares_novos):
    _linha("=")
    print("PORTÃO 3 — GANHO PROJETADO SOBRE O CORPUS DE ITENS")
    _linha("=")

    variantes = sorted({p for _, p in pares_novos} - set(vocab))
    corpus = _corpus()
    docs = len({c for c, _ in corpus})
    print(f"\ncorpus: {len(corpus)} itens ({docs} documentos)"
          + ("  [FATIA — não é o número final]" if LIMITE_DOCS else ""))
    print(f"variantes do CATMAT acrescentadas ao gerador: {len(variantes)}")

    base_mols = [_preparar_mol(m) for m in sorted(vocab)]
    extra_mols = [_preparar_mol(m) for m in variantes]
    descs = [_preparar_desc(c, d) for c, d in corpus]

    def contar(mols):
        cont = {"atual": 0, "nova": 0, "relacionada": 0, "componente": 0}
        pares = {"nova": [], "relacionada": []}
        vistos = set()
        for d in descs:
            for m in mols:
                cls = _classificar(m, d)
                if not cls:
                    continue
                chave = (d["chave"], m["raw"])
                if chave in vistos:
                    continue
                vistos.add(chave)
                if isinstance(cls, tuple):
                    cont["componente"] += 1
                    continue
                cont[cls] += 1
                if cls in pares:
                    pares[cls].append((m["raw"], d["orig"]))
        return cont, pares

    print("\nlinha de base (vocabulário atual, régua da §2.5)...")
    base_cont, _ = contar(base_mols)
    print(f"  atual={base_cont['atual']} nova={base_cont['nova']} "
          f"relacionada={base_cont['relacionada']} "
          f"componente={base_cont['componente']}")

    print("\nacréscimo das variantes do CATMAT...")
    extra_cont, extra_pares = contar(extra_mols)
    print(f"  NOVA adicionais ......... {extra_cont['nova']}")
    print(f"  RELACIONADA adicionais .. {extra_cont['relacionada']}")

    ganho_nova = 100 * extra_cont["nova"] / max(base_cont["nova"], 1)
    ganho_rel = 100 * extra_cont["relacionada"] / max(base_cont["relacionada"], 1)
    print(f"\n  ganho relativo: NOVA +{ganho_nova:.1f}% | "
          f"RELACIONADA +{ganho_rel:.1f}%")

    rng = random.Random(SEED)
    adicionados = extra_pares["nova"] + extra_pares["relacionada"]
    if adicionados:
        print(f"\nAMOSTRA DE 20 ADICIONADOS (seed {SEED}) — rotular à mão.")
        print("Toda regra que ADICIONA exige amostra do adicionado (padrão "
              "da Q2b).")
        print("  [V] verdadeiro  [F] fronteira  [X] falso\n")
        for mol, desc in rng.sample(adicionados, min(20, len(adicionados))):
            print(f"  ____  {mol[:38]:40} | {desc[:70]}")

    if LIMITE_DOCS:
        print("\nNOTA: rodou sobre uma FATIA (--limite-docs). O veredito do "
              "portão exige o corpus inteiro.")
        return

    if extra_cont["nova"] + extra_cont["relacionada"] < 0.05 * (
            base_cont["nova"] + base_cont["relacionada"]):
        _reprovar("3 (ganho projetado)",
                  f"O acréscimo ({extra_cont['nova']} NOVA + "
                  f"{extra_cont['relacionada']} RELACIONADA) é marginal "
                  "diante da base.\nNão adotar.")
    print("\nPORTÃO 3: número acima. O veredito final depende da AMOSTRA "
          "rotulada à mão:\nse o ruído for alto, o portão reprova mesmo com "
          "o número grande — foi assim que a\nfaixa COMPONENTE da §2.5 caiu.")


# ── Execução ─────────────────────────────────────────────────────────────

def main():
    vocab = _vocabulario()
    pdms = _pdms()
    exato, normalizado, _sem = portao_1(vocab, pdms)
    if ATE < 2:
        return
    pares_novos = portao_2(vocab, exato, normalizado)
    if ATE < 3:
        return
    portao_3(vocab, pares_novos)
    _linha("=")
    print("Se os TRÊS portões passaram (inclusive na rotulagem à mão), o "
          "próximo passo é\nPROPOR o desenho da tabela de sinônimos (1:N — "
          "uma molécula pode ter vários\nPDMs) e PARAR para aprovação. A "
          "implementação é onda separada.")
    _linha("=")


if __name__ == "__main__":
    main()
