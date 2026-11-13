"""Adaptador de Pernambuco — Portal de Dados Abertos (CKAN, dados.pe.gov.br).

Classe C: "todas-despesas-detalhadas" tem um CSV por ano (195 MB em 2026),
refeito todo dia ("Despesas_Detalhadas_2026_20261027"). Baixado uma vez por
coleta.

O que este adaptador sabe (medido em 27/10/2026):
- NÃO há data do empenho, só o número ("2026NE000013"). Cada empenho entra
  com data 1º de janeiro do ano: o valor do ano aparece em janeiro na série
  mensal. Qualquer atualização relê o ano inteiro.
- O arquivo do ano traz também empenhos de anos anteriores (restos a pagar)
  com valor empenhado zero: ficam fora (o pago deles não tem empenho no ano).
- Saúde: cd_nm_funcao "10 - SAÚDE" (47 mil linhas em 2026); credor no
  formato "04307650002693 - ONCO PROD ...".
- A descrição do empenho é o campo "obs"; às vezes cita a molécula.
"""
from __future__ import annotations

import re

from .comum import (Compra, ErroFonte, baixar, cnpj_ou_vazio, ckan_recursos, conferir_versao, elemento_de, linhas_csv,
                    mes_de_um_ano, texto, valor_br)

BASE = "https://dados.pe.gov.br"
CONJUNTO = "todas-despesas-detalhadas"
ELEMENTOS = {30, 32, 91, 92}


def _s(v) -> str:
    return " ".join(str(v or "").split())


def _credor(v):
    m = re.match(r"^\s*(\d{11,14})\s*-\s*(.*)$", str(v or ""))
    return (m.group(1), _s(m.group(2))) if m else ("", _s(v))


def converter(linhas: list, ano: int):
    compras = []
    for x in linhas:
        if not _s(x.get("cd_nm_funcao")).startswith("10 "):
            continue
        el = elemento_de(x.get("cd_nm_elemento"))
        if el not in ELEMENTOS:
            continue
        v = valor_br(x.get("vlrempenhado"))
        if not v:
            continue
        num = _s(x.get("numero_empenho"))
        doc, nome = _credor(x.get("credor"))
        ug = _s(x.get("unidade_gestora"))
        compras.append(Compra(
            uf="PE", fonte="pe_despesas", chave=f"NE|{ug}|{num}",
            tipo="anulacao" if v < 0 else "empenho", data=f"{ano:04d}-01-01",
            orgao=ug, unidade=ug, fornecedor_cnpj=cnpj_ou_vazio(doc, nome), fornecedor_nome=nome,
            descricao=_s(x.get("obs")), valor=abs(v), valor_pago=valor_br(x.get("vlrtotalpago")),
            elemento=el, num_empenho=num, processo=num))
    return compras, []


def carregar_ano(sessao, ano: int):
    recs = [r for r in ckan_recursos(sessao, BASE, CONJUNTO, "PE")
            if _s(r.get("name")).startswith(f"Despesas_Detalhadas_{ano}") and _s(r.get("format")).upper() == "CSV"]
    if not recs:
        raise ErroFonte(f"PE: não há CSV de despesas detalhadas de {ano}")
    rec = sorted(recs, key=lambda r: _s(r.get("name")))[-1]
    conferir_versao(sessao, "PE", {ano}, f"PE|{ano}", rec)     # 195 MB: só baixa se mudou
    return converter(linhas_csv(texto(baixar(sessao, rec["url"], f"PE {ano}", timeout=900))), ano)


def coletar_mes(sessao, ano: int, mes: int):
    return mes_de_um_ano(sessao, "PE", "pe_despesas", ano, mes, carregar_ano, sem_data=True)
