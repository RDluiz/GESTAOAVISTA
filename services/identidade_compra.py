"""Identidade da compra entre fontes: quando duas linhas são PROVADAMENTE o mesmo item da mesma compra.

PEDIDO do Luiz em 15/12/2026 (acalabrutinibe/PB): "se em duas fontes distintas aparecem o mesmo
pregão, confirmar isso e trazer só um dado, sem repetir". Medido no dados.db nesse dia:

  · `compras_gov` (contratações do PNCP via Compras.gov) e `comprasgov_preco` (pesquisa de preço do
    Compras.gov) trazem as MESMAS compras: 532 idCompra nas duas, 1.082 itens com a mesma chave
    (idCompra + nº do item), quantidade idêntica em todos. Antes desta regra a ficha somava os dois.
  · O idCompra do Compras.gov (UASG + modalidade + número + ano, ex.: 92530205000792026) está na
    `chave` das duas fontes: `cg<idCompra><item 5 dígitos>` e `pp<idCompra><item 5 dígitos>-<raiz>`.

Regra de prova (conservadora, NÃO adivinha):
  · mesma compra = mesmo idCompra; mesmo item = mesmo nº do item; mesma linha = mesmo fornecedor (raiz);
  · número do edital diferente, processo diferente ou "mesma quantidade" NÃO provam nada. Edital
    103/2026 (PNCP …-000209/2026, "parte 01") e pregão 79/2026 (PNCP …-000328/2026, "parte 06") da
    SEAD-PB têm três itens com a mesma quantidade e preço 2% diferente e são compras DISTINTAS no
    PNCP; continuam separados e só recebem o aviso de "possível repetição" na tela.
"""
from __future__ import annotations

import re
import unicodedata

#: menor valor = fonte preferida quando há repetição (a do PNCP é a oficial e traz o preço sem arredondar).
PRIORIDADE_FONTE = {"compras_gov": 0, "pb_compras": 1, "comprasgov_preco": 2}

# idCompra = UASG (6) + modalidade (2) + número (5) + ano (4) = 17 dígitos; conferido em 15/12/2026 nas
# 139.100 chaves reais das duas fontes. Chave fora desse formato não é identidade: não se adivinha.
_CG = re.compile(r"cg(\d{17})(\d{5})")
_PP = re.compile(r"pp(\d{17})(\d{5})-\w*")


def id_do_item(fonte: str, chave: str, raiz: str):
    """(idCompra, nº do item, raiz do fornecedor) de uma linha de dp_licitacao_itens, ou None se a fonte
    não tem identidade provável (portais estaduais próprios, atas, contratos)."""
    chave = str(chave or "")
    if fonte == "compras_gov":
        m = _CG.fullmatch(chave)
    elif fonte == "comprasgov_preco":
        m = _PP.fullmatch(chave)
    else:
        return None
    if not m or not raiz:
        return None
    return (m.group(1), int(m.group(2)), str(raiz))


def deduplicar(linhas: list) -> tuple[list, list]:
    """Tira as linhas repetidas ENTRE fontes (mesmo `id_item`), ficando com a fonte preferida.

    Devolve (linhas, removidas). Linha sem `id_item` nunca é removida. Duas linhas da MESMA fonte
    com a mesma chave não são repetição entre fontes e ficam as duas. A mantida herda o que lhe falta
    (marca, laboratório, fornecedor, preço) da removida."""
    por_id: dict = {}
    for i, r in enumerate(linhas):
        k = r.get("id_item")
        if k:
            por_id.setdefault(k, []).append(i)
    descartar: set = set()
    removidas: list = []
    for idx in por_id.values():
        fontes = {linhas[i].get("fonte_bruta") for i in idx}
        if len(fontes) < 2:
            continue
        melhor = min(fontes, key=lambda f: PRIORIDADE_FONTE.get(f, 9))
        mantidas = [i for i in idx if linhas[i].get("fonte_bruta") == melhor]
        for i in idx:
            if linhas[i].get("fonte_bruta") == melhor:
                continue
            descartar.add(i)
            removidas.append(linhas[i])
            alvo = linhas[mantidas[0]]
            for campo in ("marca_informada", "marca", "laboratorio", "fornecedor"):
                if not alvo.get(campo) and linhas[i].get(campo):
                    alvo[campo] = linhas[i][campo]
            if not alvo.get("preco") and linhas[i].get("preco"):
                alvo["preco"] = linhas[i]["preco"]
    return [r for i, r in enumerate(linhas) if i not in descartar], removidas


def tipo_contratacao(modalidade: str, fonte: str = "") -> str:
    """'direta' (dispensa/inexigibilidade), 'contrato' (contrato de portal/transparência) ou 'licitacao'."""
    m = unicodedata.normalize("NFKD", str(modalidade or "")).encode("ascii", "ignore").decode().upper()
    if fonte == "transparencia_contrato" or m.startswith("CONTRATO"):
        return "contrato"
    if "DISPENSA" in m or "INEXIGIBILIDADE" in m:
        return "direta"
    return "licitacao"


# ── Filtro SQL (15/12/2026) ────────────────────────────────────────────────────────────────────
# Os leitores que somam/listam direto no SQL (Mercado, Vencedores e Preços, PNCP) usam esta mesma regra:
# a linha da pesquisa de preço (`comprasgov_preco`, chave `pp<idCompra><item>-<raiz>`) que já existe na fonte
# PNCP do Compras.gov (`compras_gov`, chave `cg<idCompra><item>`, mesmo fornecedor) é a MESMA compra e sai;
# a do `compras_gov` fica (é a fonte preferida em PRIORIDADE_FONTE).
# Medido no dados.db real (somente leitura): 1.016 linhas removidas de 145.429, 0,46 s. A subconsulta NÃO é
# correlacionada: o SQLite a materializa uma vez; um EXISTS correlacionado reavaliaria 30 mil linhas por linha.
# `fornecedor_raiz` vazio nunca entra na subconsulta (sem fornecedor não há prova de identidade) e `chave`
# nula também não (um NULL na lista faria o NOT IN devolver NULL e sumir com linhas válidas).
SQL_SEM_REPETIDAS = (
    "NOT ({a}fonte='comprasgov_preco' AND {a}chave IN ("
    "SELECT 'pp'||substr(chave,3,22)||'-'||fornecedor_raiz FROM dp_licitacao_itens "
    "WHERE fonte='compras_gov' AND COALESCE(fornecedor_raiz,'')<>'' AND chave IS NOT NULL))"
)


def sem_repetidas(alias: str = "") -> str:
    """Condição SQL para o WHERE que exclui as repetidas entre fontes. `alias` prefixa as colunas da
    consulta externa (`i` → `i.fonte`, `i.chave`); a subconsulta interna usa a tabela sem alias."""
    return SQL_SEM_REPETIDAS.format(a=f"{alias}." if alias else "")
