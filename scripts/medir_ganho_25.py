"""
Portão final da §2.5 — v2 (31/08/2026, critério ESTRITO após decisão do Luiz).

Mede, offline sobre o corpus do cache (T2.1), quantas linhas NOVAS o matcher
apertado adicionaria nas tabelas reais, e quantas entrariam nas faixas
RELACIONADA e COMPONENTE.

REGRAS (só o que a evidência sustenta; decisão de 31/08/2026):

  · EXCLUSÃO DO VOCABULÁRIO (15): "MEDICAMENTO 1-7", "NC" e material
    (AGULHA/CANETA/GEL/LANCETAS/PRESERVATIVO/SERINGAS/TIRAS). Remoção por
    lista de exclusão (estilo NAO_MEDICAMENTOS) — NUNCA DELETE nos dados.

  · TERMOS GENÉRICOS (LITIO, MAGNESIO, POTASSIO, CALCIO, ZINCO, SODIO,
    BICARBONATO): são MEDICAMENTOS, não lixo. O problema é palavra solta.
    Para casar, exige a FORMA SALINA COMPLETA na descrição (CARBONATO DE
    LITIO, SULFATO DE MAGNESIO, CLORETO DE POTASSIO...) — nunca a palavra
    solta.

  · NOVA (achado exato): depois de remover sal/éster/contraíon dos DOIS
    lados, a base da molécula é IGUAL como sequência COMPLETA e CONTÍGUA de
    tokens na descrição. Não subconjunto, não prefixo, não interseção.
    LEVOTIROXINA = LEVOTIROXINA ✓ ; ROCURONIO != UMECLIDINIO ✗.

  · RELACIONADA (faixa separada): as bases são IGUAIS e a diferença está
    APENAS no sal/éster/formulação, com AMBOS os lados tendo sal/formulação
    DIFERENTE (metoprolol tartarato x succinato; anfotericina desoxicolato x
    lipossomal). Sal presente num lado só = NOVA (sal omitido).

  · COMPONENTE DE COMBINAÇÃO (sub-caso de relacionada): a molécula é uma
    combinação (; ou +) e a descrição contém a base COMPLETA de UM dos
    componentes (VALSARTANA de VALSARTANA;ANLODIPINO ✓). Marcador distinto.

  · SINAL POSITIVO como DESEMPATE (D2 v3, decisão 31/08/2026) — nunca
    exigência dura (trocaria o lugar do falso negativo):
      - casa + marcador FARMACÊUTICO      → ACHADO
      - casa + marcador de DIAGNÓSTICO e NÃO farmacêutico → EXCLUÍDO (exame)
      - casa + nenhum dos dois            → ACHADO (mantém)
    Marcador farmacêutico = dose com unidade (MG, MCG, G, ML, UI, %) OU forma
    farmacêutica ampliada (COMPRIMIDO, CAPSULA, AMPOLA, FRASCO, SOLUCAO
    INJETAVEL, SOLUCAO P/ INFUSAO, SOL INJ, PO LIOFILIZADO, SUSPENSAO, EMULSAO,
    COLIRIO, SERINGA PREENCHIDA, FRASCO-AMPOLA, BOLSA, GOTAS, SACHE, POMADA,
    XAROPE, SPRAY, CANETA...). Dose sem unidade conta quando precedida de
    "DOSAGEM:"/"CONCENTRACAO:".

Contagem por PAR (documento do cache, molécula). O corpus cobre só o que já
abrimos — o ganho é um PISO do que uma varredura nova adicionaria.

USO (rede desligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t25.db"
    python scripts/medir_ganho_25.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho. Só LÊ o banco.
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
    print("uso: python medir_ganho_25.py C:\\caminho\\absoluto\\da\\copia.db")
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

#: Radicais de sal/éster/contraíon (D1) — removidos nos DOIS lados.
SAL_RADICAIS = [
    "ACETAT", "CLORIDRAT", "SUCCINAT", "FUMARAT", "MALEAT", "CITRAT",
    "FOSFAT", "SULFAT", "MESILAT", "BESILAT", "TARTRAT", "BROMIDRAT",
    "SODIC", "SODIO", "POTASS", "CALCIC", "CALCIO", "MAGNESIC",
    "MAGNESIO", "HIDRATAD", "MONOIDRAT", "DIIDRAT",
]
#: Radicais de formulação (contam para RELACIONADA quando diferentes).
FORMULACAO_RADICAIS = ["DESOXICOLAT", "LIPOSSOMAL"]

#: Exclusão do vocabulário (decisão 31/08/2026) — lista, nunca DELETE.
EXCLUIR_VOCAB = [
    "MEDICAMENTO 1", "MEDICAMENTO 2", "MEDICAMENTO 3", "MEDICAMENTO 4",
    "MEDICAMENTO 5", "MEDICAMENTO 6", "MEDICAMENTO 7", "NC",
    "AGULHA PARA CANETA APLICADORA DE INSULINA",
    "CANETA PARA APLICACAO DE INSULINA", "GEL LUBRIFICANTE",
    "LANCETAS PARA PUNCAO DIGITAL", "PRESERVATIVO EXTERNO",
    "PRESERVATIVO INTERNO",
    "SERINGAS COM AGULHA ACOPLADA PARA APLICACAO DE INSULINA",
    "TIRAS REAGENTES DE MEDIDA DE GLICEMIA CAPILAR",
]
#: Termos genéricos — exigem a forma salina COMPLETA na descrição.
GENERICOS = {
    "LITIO": "CARBONATO DE LITIO",
    "MAGNESIO": "SULFATO DE MAGNESIO",
    "POTASSIO": "CLORETO DE POTASSIO",
    "CALCIO": "GLUCONATO DE CALCIO",
    "ZINCO": "SULFATO DE ZINCO",
    "SODIO": "CLORETO DE SODIO",
    "BICARBONATO": "BICARBONATO DE SODIO",
}

#: Sinal positivo (D2 v3): dose com unidade OU forma farmacêutica (ampliada
#: com o que a medição mostrou faltando).
DOSE = r"\d+(?:[.,]\d+)?\s*(?:MG|MCG|G|ML|UI|IU|%)"
#: Dose sem unidade, precedida de DOSAGEM:/CONCENTRACAO: (ex.: "dosagem: 10").
DOSE_NUA = r"(?:DOSAGEM|CONCENTRACAO)\s*[:]\s*\d+(?:[.,]\d+)?"
FORMAS = ["COMPRIMIDO", "CAPSULA", "AMPOLA", "FRASCO-AMPOLA", "FRASCO",
          "POMADA", "XAROPE", "SPRAY", "SOLUCAO INJETAVEL", "INJETAVEL",
          "SOLUCAO P/ INFUSAO", "SOL INJ", "PO LIOFILIZADO", "LIOFILIZADO",
          "SUSPENSAO", "EMULSAO", "COLIRIO", "SERINGA PREENCHIDA", "BOLSA",
          "GOTAS", "SACHE", "CREME", "GEL", "DRAGEA", "SUPOSITORIO",
          "CANETA", "ADESIVO", "ENXAGUATORIO", "LOCAO"]
#: Marcador de DIAGNÓSTICO (blocklist — rede de segurança secundária).
DIAG = ["DOSAGEM DE", "PESQUISA DE ANTICORPOS", "PESQUISA DE ANTIGENO",
        "DETERMINACAO DE", "REAGENTE PARA DIAGNOSTICO", "EXAME", "SOROLOGIA",
        "ANALISE DE", "AVALIACAO DE", "TAXA DE", "TEMPO DE", "REAGENTE",
        "ANTIHBS", "ANTIHBE", "ANTIHBC", "ANTIDENGUE", "ANTIRUBEOLA",
        "ANTITOXOPLASMA", "ANTICMV", "ANTIHCV", "ANTIHIV", "ANTIHTLV",
        "ANTICORPOS", "ANTIBIOGRAMA", "GASOMETRIA"]
MIN_TOKEN = 6


def _norm(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


def _ident(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _norm(s))


def _e_sal(token: str) -> bool:
    return any(token.startswith(r) for r in SAL_RADICAIS)


def _e_formulacao(token: str) -> bool:
    return any(token.startswith(r) for r in FORMULACAO_RADICAIS)


def _tokens(texto: str, minlen: int = MIN_TOKEN) -> list:
    return [t for t in re.split(r"[^A-Z0-9]+", texto) if len(t) >= minlen]


def _base_lista(texto: str) -> list:
    """Tokens sem sal/éster/formulação, em ordem (a sequência da molécula)."""
    return [t for t in _tokens(texto) if not _e_sal(t) and not _e_formulacao(t)]


def _sal_de(texto: str):
    for t in _tokens(texto):
        for r in SAL_RADICAIS:
            if t.startswith(r):
                return r
    return None


def _form_de(texto: str):
    for t in _tokens(texto):
        for r in FORMULACAO_RADICAIS:
            if t.startswith(r):
                return r
    return None


def _contiguo(seq: list, alvo: list) -> bool:
    """`seq` aparece como subsequência CONTÍGUA (na ordem) em `alvo`."""
    if not seq:
        return False
    n = len(seq)
    return any(alvo[i:i + n] == seq for i in range(len(alvo) - n + 1))


def _marcador_farmaceutico(desc_n: str) -> bool:
    if re.search(DOSE, desc_n) or re.search(DOSE_NUA, desc_n):
        return True
    ident = _ident(desc_n)
    return any(_ident(f) in ident for f in FORMAS)


def _marcador_diagnostico(desc_n: str) -> bool:
    return any(re.search(r"(?<![A-Z0-9])" + re.escape(d) + r"(?![A-Z0-9])",
                         desc_n) for d in DIAG)


def _eh_excluido(pa: str) -> bool:
    ident = _ident(pa)
    if re.fullmatch(r"MEDICAMENTO\d", ident):
        return True
    return any(_ident(x) == ident for x in EXCLUIR_VOCAB)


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
    todas = de_contratos | reme | prio
    return {m for m in todas if not _eh_excluido(m)}


def _corpus():
    """(chave do documento, descricao original) por item do cache."""
    conn = db.get_connection()
    try:
        linhas = conn.execute(
            "SELECT chave, itens FROM pncp_itens_cache").fetchall()
    finally:
        conn.close()
    corpus = []
    for chave, itens_json in linhas:
        try:
            lista = json.loads(itens_json)
        except Exception:
            continue
        for it in lista:
            d = str(it.get("descricao") or "").strip()
            if d:
                corpus.append((chave, d))
    return corpus


def _preparar_mol(mol: str):
    grupos = grupos_de_termos(mol)
    norm = _norm(mol)
    if norm in GENERICOS:
        # termo genérico: exige a forma salina completa na descrição.
        forma = GENERICOS[norm]
        return {"raw": mol, "grupos": [grupos_de_termos(forma)[0]] if grupos_de_termos(forma) else [],
                "base": _base_lista(forma), "sal": None, "form": None,
                "e_comb": False, "componentes": [], "generico": True}
    comps = [c for c in re.split(r"[;+]+", norm) if c.strip()]
    e_comb = len(comps) > 1
    return {"raw": mol, "grupos": grupos,
            "base": _base_lista(norm), "sal": _sal_de(norm), "form": _form_de(norm),
            "e_comb": e_comb,
            "componentes": [_base_lista(c) for c in comps if _base_lista(c)],
            "generico": False}


def _preparar_desc(chave: str, desc: str):
    d = _norm(desc)
    return {"chave": chave, "orig": desc, "norm": d, "base": _base_lista(d),
            "sal": _sal_de(d), "form": _form_de(d),
            "farm": _marcador_farmaceutico(d), "diag": _marcador_diagnostico(d)}


def _classificar(m, d):
    """'atual' | 'nova' | 'relacionada' | 'componente' | None"""
    if bate_algum_grupo(d["norm"], m["grupos"]):
        # casa — o desempate (D2 v3): exame exclui, o resto mantém.
        if d["diag"] and not d["farm"]:
            return None
        return "atual"
    if not (d["farm"] or not d["diag"]):
        return None                     # diagnóstico e sem marcador farm.
    if m["generico"]:
        return None                     # só a forma completa casa (já testada)
    if m["base"] and _contiguo(m["base"], d["base"]):
        # bases IGUAIS (sequência completa contígua) — mesma molécula.
        if (m["sal"] and d["sal"] and m["sal"] != d["sal"]) or \
           (m["form"] and d["form"] and m["form"] != d["form"]):
            return "relacionada"        # sal/formulação diferentes
        return "nova"
    if m["e_comb"]:
        # componente: base completa de um componente da combinação.
        for i, comp in enumerate(m["componentes"]):
            if comp and _contiguo(comp, d["base"]):
                return ("componente", i, comp)
    return None


def main():
    todas = _vocabulario()
    corpus = _corpus()
    print(f"vocabulario (apos exclusao dos 15): {len(todas)} | "
          f"corpus: {len(corpus)} itens ({len({c for c, _ in corpus})} documentos)\n")

    mols = [_preparar_mol(m) for m in sorted(todas)]
    descs = [_preparar_desc(c, d) for c, d in corpus]
    com_farm = sum(1 for d in descs if d["farm"])
    com_diag = sum(1 for d in descs if d["diag"])
    print(f"descricoes com marcador FARMACEUTICO: {com_farm} "
          f"({100*com_farm/max(len(descs),1):.1f}%)")
    print(f"descricoes com marcador DIAGNOSTICO: {com_diag} "
          f"({100*com_diag/max(len(descs),1):.1f}%)\n")

    cont = {"atual": 0, "nova": 0, "relacionada": 0, "componente": 0}
    cont_primeiro = 0
    pares = {"nova": [], "relacionada": [], "componente": []}
    vistos = set()
    for d in descs:
        for m in mols:
            cls = _classificar(m, d)
            if not cls or (d["chave"], m["raw"]) in vistos:
                continue
            vistos.add((d["chave"], m["raw"]))
            if isinstance(cls, tuple):
                _, i, comp = cls
                cls = "componente"
                cont[cls] += 1
                if i == 0:
                    cont_primeiro += 1
                pares["componente"].append((m["raw"], d["orig"],
                                            " ".join(comp)))
            else:
                cont[cls] += 1
                if cls in pares:
                    pares[cls].append((m["raw"], d["orig"]))

    print("pares (documento, molecula) no corpus:")
    for k in ("atual", "nova", "relacionada", "componente"):
        print(f"  {k:12} {cont[k]:6}")
    print(f"  componente (primeiro ativo): {cont_primeiro}")

    rng = random.Random(20260831)
    print(f"\namostra 20 de NOVAS (seed 20260831):")
    for mol, desc in rng.sample(pares["nova"], min(20, len(pares["nova"]))):
        print(f"  {mol[:48]:50} | {desc[:80]}")
    print(f"\namostra 10 de RELACIONADA:")
    for mol, desc in rng.sample(pares["relacionada"], min(10, len(pares["relacionada"]))):
        print(f"  {mol[:48]:50} | {desc[:80]}")
    print(f"\namostra 20 de COMPONENTE (mol | descricao | componente casado):")
    for mol, desc, comp in rng.sample(pares["componente"],
                                      min(20, len(pares["componente"]))):
        print(f"  {mol[:48]:50} | {desc[:58]:60} | {comp[:30]}")


if __name__ == "__main__":
    main()
