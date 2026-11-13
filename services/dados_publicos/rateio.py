"""Rateio do valor de uma compra entre as moléculas citadas na descrição.

Regra aprovada em 28/10/2026 (ajuste C):

(a) valor por item declarado na descrição -> rateio por valor, NÃO estimado;
(b) quantidade x preço unitário de referência da molécula (nossos contratos ou
    itens do PCA, mesma UF ou nacional, com data) -> estimado;
(c) divisão igual -> estimado.

Não existe `base="quantidade"` sozinha: quantidade sem preço não é peso
monetário. O JSON guarda as frações e as referências usadas (preço, data, UF,
fonte) para a tela e para a conferência.
"""
from __future__ import annotations

import json
import re
from datetime import date

from .comum import norm
from .. import apresentacao as A
from .. import molecula_norm as M

_QTD = re.compile(
    r"(\d{1,4})\s*(VIAL|VIALS|FRASCO|FRASCOS|AMPOLA|AMPOLAS|SERINGA|SERINGAS|"
    r"COMPRIMIDO|COMPRIMIDOS|CAPSULA|CAPSULAS|UNIDADE|UNIDADES|CAIXA|CAIXAS|"
    r"ENVELOPE|ENVELOPES|ENV|BISNAGA|BOLSAS?|BOLSA|KIT|PECA|PECAS)\b")
_VALOR = re.compile(
    r"(?:R\$\s*|VALOR(?:\s+UNITARIO|\s+TOTAL)?\s*:?\s*R?\$?\s*)"
    r"(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2}|\d+\.\d{2}|\d+)")


def chave(nome) -> tuple | None:
    base = tuple(M.base_lista(norm(nome)))
    return base or None


def _data(s):
    t = str(s or "").strip()
    if len(t) >= 10 and t[4] == "-" and t[7] == "-":
        try:
            return date.fromisoformat(t[:10])
        except ValueError:
            return None
    return None


def _segmentos(desc: str, mols: list[str]) -> dict[str, str]:
    """Parte a descrição por produto (' - ') e associa cada molécula à sua parte.

    O formato real da PB é '- AQUISICAO DE ACTEMRA ... 1 VIAL ...
    PRINCIPIO ATIVO: TOCILIZUMABE ... - OCREVUS ... 1 VIAL ... PRINCIPIO
    ATIVO: OCRELIZUMABE ...'. Cada parte tem um produto, a quantidade e o
    princípio ativo. Se a partição não for inequívoca, devolve {} e o rateio
    cai para igual.
    """
    partes = [p for p in re.split(r"\s+-\s+", str(desc or "")) if p.strip()]
    if len(partes) < 2:
        return {}
    mapa: dict[str, str] = {}
    for parte in partes:
        n = norm(parte)
        achadas = []
        for mol in mols:
            alvo = norm(mol)
            termos = [t for t in M.base_lista(alvo) if len(t) >= 6] or [alvo]
            if alvo and alvo in n or any(t in n for t in termos):
                achadas.append(mol)
        if len(achadas) == 1 and achadas[0] not in mapa:
            mapa[achadas[0]] = parte
    return mapa if len(mapa) == len(mols) else {}


def _qtd(segmento: str) -> float | None:
    m = _QTD.search(norm(segmento))
    if not m:
        return None
    try:
        return float(m.group(1).replace(".", "").replace(",", "."))
    except ValueError:
        return None


def _valor(segmento: str) -> float | None:
    m = _VALOR.search(norm(segmento))
    if not m:
        return None
    t = m.group(1).replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _relacao(a: A.Apresentacao, ref: dict) -> int:
    """0 exato, 1 inferido, 2 mesma dose, 3 mesma forma, 4 qualquer."""
    rd = ref.get("dose_mg")
    rf = ref.get("forma") or ""
    if a.dose_mg is not None and rd is not None:
        if float(a.dose_mg) != float(rd):
            if a.forma and rf and a.forma == rf:
                return 3
            return 4
        if a.forma and rf:
            return 0 if a.forma == rf else 2
        return 1
    if a.forma and rf and a.forma == rf:
        return 3
    return 4


def melhor_referencia(refs: list[dict], uf: str, apres: A.Apresentacao,
                      quando: date | None) -> dict | None:
    if not refs:
        return None
    # A UF entra como preferência, não como corte: um contrato nacional vale
    # mais que um PCA estimado da mesma UF (ajuste C). A dose/forma vem antes
    # de tudo — preço de outra dose não é comparável.
    def score(r):
        d = _data(r.get("date"))
        dist = abs((d - quando).days) if (d and quando) else 99999
        antes = 0 if (d and quando and d <= quando) else 1
        mesma_uf = 0 if (r.get("uf") or "").upper() == (uf or "").upper() else 1
        fonte = 0 if r.get("source") == "contrato" else 1
        return (_relacao(apres, r), fonte, mesma_uf, antes, dist,
                float(r.get("price") or 0))

    return min(refs, key=score)


def _ajustar_preco(preco: float, dose_ref, dose_ne) -> float:
    try:
        if dose_ref and dose_ne and float(dose_ref) > 0:
            return float(preco) * float(dose_ne) / float(dose_ref)
    except (TypeError, ValueError):
        pass
    return float(preco)


def calcular(desc: str, mols: list[str], precos: dict, quando=None, uf: str = "") -> dict:
    """Devolve {fracao: {mol: float}, base, estimado, referencias, quantidades}."""
    mols = [m for m in (mols or []) if m]
    if not mols:
        return {"fracoes": {}, "base": "", "estimado": 1, "referencias": {}, "quantidades": {}}
    if len(mols) == 1:
        return {"fracoes": {mols[0]: 1.0}, "base": "unico", "estimado": 0,
                "referencias": {}, "quantidades": {}}
    seg = _segmentos(desc, mols)
    if not seg:
        return _igual(mols, "descricao_sem_particao")

    # (a) valor por item declarado
    valores = {m: _valor(seg[m]) for m in mols}
    if all(v and v > 0 for v in valores.values()):
        total = sum(valores.values())
        return {"fracoes": {m: round(valores[m] / total, 6) for m in mols},
                "base": "valor_item", "estimado": 0, "referencias": {},
                "quantidades": {}}

    # (b) quantidade x preço de referência
    qtds = {m: _qtd(seg[m]) for m in mols}
    if all(q and q > 0 for q in qtds.values()):
        refs, pesos, faltou = {}, {}, []
        for m in mols:
            ch = chave(m)
            apres = A.analisar(seg[m])
            r = melhor_referencia(precos.get(ch, []) if ch else [], uf, apres, quando)
            if not r:
                faltou.append(m)
                continue
            p = _ajustar_preco(r.get("price") or 0, r.get("dose_mg"), apres.dose_mg)
            if p <= 0:
                faltou.append(m)
                continue
            refs[m] = {
                "preco": round(float(r.get("price") or 0), 4),
                "preco_ajustado": round(p, 4),
                "data": r.get("date") or "", "uf": r.get("uf") or "",
                "fonte": r.get("source") or "", "source_id": r.get("source_id") or "",
                "dose_mg": r.get("dose_mg"), "forma": r.get("forma") or "",
                "molecule": r.get("molecule") or m,
                "estimado": 1 if r.get("source") == "pca" else 0,
            }
            pesos[m] = float(qtds[m]) * p
        if not faltou and pesos and sum(pesos.values()) > 0:
            total = sum(pesos.values())
            return {"fracoes": {m: round(pesos[m] / total, 6) for m in mols},
                    "base": "preco_referencia", "estimado": 1,
                    "referencias": refs, "quantidades": qtds}
        return _igual(mols, "referencia_ausente:" + ",".join(faltou))

    return _igual(mols, "quantidade_ausente")


def _igual(mols: list[str], motivo: str) -> dict:
    n = len(mols)
    return {"fracoes": {m: round(1 / n, 6) for m in mols}, "base": "igual",
            "estimado": 1, "referencias": {}, "quantidades": {}, "motivo": motivo}


def json_rateio(r: dict) -> str:
    return json.dumps(r, ensure_ascii=False, sort_keys=True)
