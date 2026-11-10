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
    python scripts/medicoes/medir_ganho_25.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho. Só LÊ o banco.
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

# ── Critério da §2.5: importado, não redefinido (R4 da Onda 3) ───────────
# Estas definições viviam aqui e, iguais, em `medir_recall_25.py`. Com a
# Onda 3 precisando do MESMO critério para medir o CATMAT, seriam três
# cópias — e a próxima onda que editasse uma delas quebraria a
# comparabilidade dos números sem que nada avisasse. Agora há uma
# definição só, em `services/molecula_norm.py`.
#
# A extração foi verificada confrontando as duas implementações sobre o
# vocabulário inteiro (1.316 entradas) e 56.024 descrições reais do cache:
# ~1,08 milhão de comparações, ZERO divergência (02/09/2026). Os aliases
# abaixo existem para que nenhum ponto de chamada deste script mudasse.
from services import molecula_norm as _mn               # noqa: E402

SAL_RADICAIS = _mn.SAL_RADICAIS
FORMULACAO_RADICAIS = _mn.FORMULACAO_RADICAIS
EXCLUIR_VOCAB = _mn.EXCLUIR_VOCAB
GENERICOS = _mn.GENERICOS
DOSE = _mn.DOSE
DOSE_NUA = _mn.DOSE_NUA
FORMAS = _mn.FORMAS
DIAG = _mn.DIAG_MARCADOR
MIN_TOKEN = _mn.MIN_TOKEN

_norm = _mn.norm
_ident = _mn.ident
_e_sal = _mn.e_sal
_e_formulacao = _mn.e_formulacao
_tokens = _mn.tokens_lista
_base_lista = _mn.base_lista
_sal_de = _mn.sal_de
_form_de = _mn.form_de
_contiguo = _mn.contiguo
_marcador_farmaceutico = _mn.marcador_farmaceutico
_marcador_diagnostico = _mn.marcador_diagnostico
_eh_excluido = _mn.eh_excluido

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

    # ── T4.0 (Onda 4): hash de reprodutibilidade sobre as MESMAS linhas
    # impressas. A amostra de cada faixa sustenta uma decisão do desenho;
    # o md5 das linhas exibidas prova que a rotulagem confere com o que o
    # script reporta (defeito 1 da auditoria de 03/09).
    import hashlib
    h = hashlib.md5()

    rng = random.Random(20260831)
    def _linha(s):
        h.update(s.encode("utf-8", "replace"))

    print(f"\namostra 20 de NOVAS (seed 20260831) — faixa ADOTADA; revalidar:")
    for mol, desc in rng.sample(pares["nova"], min(20, len(pares["nova"]))):
        s = f"  {mol[:48]:50} | {desc[:80]}"
        print(s)
        _linha(s)
    print(f"\namostra 10 de RELACIONADA (seed 20260831) — faixa ADOTADA; "
          f"revalidar:")
    for mol, desc in rng.sample(pares["relacionada"], min(10, len(pares["relacionada"]))):
        s = f"  {mol[:48]:50} | {desc[:80]}"
        print(s)
        _linha(s)
    print(f"\namostra 20 de COMPONENTE (mol | descricao | componente casado) "
          f"— faixa SEPARADA; revalidar:")
    for mol, desc, comp in rng.sample(pares["componente"],
                                      min(20, len(pares["componente"]))):
        s = f"  {mol[:48]:50} | {desc[:58]:60} | {comp[:30]}"
        print(s)
        _linha(s)
    print(f"\nREPRO_HASH (md5 das linhas de amostra acima): {h.hexdigest()}")


if __name__ == "__main__":
    main()
