"""Adaptador de Santa Catarina — Portal de Dados Abertos (CKAN, dados.sc.gov.br).

Classe C: um CSV por ano ("empenhos-AAAA.csv", 111 MB em 2026), atualizado
uma vez por mês (o de 2026 em 01/09/2026). Baixado uma vez por coleta.

O que este adaptador sabe (medido em 27/10/2026):
- Separador ';' e ASPAS SIMPLES: o histórico vem entre apóstrofos e tem quebra
  de linha dentro (lido com aspas duplas, 172 mil das 193 mil linhas quebram).
- CDTIPOEMPENHO: 1 Emissão, 2 Reforço, 3 Anulação (valor negativo, com
  NUNOTAEMPENHOORIGINAL), 4 Estorno (negativo).
- Secretaria de Estado da Saúde = órgão 48000; medicamento no subelemento
  33903009 (Material Farmacológico) e 33909174 (Decisão Judicial PJ).
- O histórico traz a molécula ("REFERENTE AQUISIÇÃO Pegcetacoplana 1080 mg").
- Não há pagamento neste arquivo (os conjuntos de pagamento pararam em 2022).
"""
from __future__ import annotations

from .comum import (Compra, cnpj_ou_vazio, ckan_recursos, baixar, conferir_versao, elemento_de, linhas_csv,
                    mes_de_um_ano, texto, valor_br, ErroFonte)

BASE = "https://dados.sc.gov.br"
CONJUNTO = "empenhos"
ORGAO_SAUDE = "48000"
ELEMENTOS = {30, 32, 91, 92}


def _s(v) -> str:
    return " ".join(str(v or "").split())


def converter(linhas: list):
    compras = []
    for x in linhas:
        if _s(x.get("CDORGAO")) != ORGAO_SAUDE:
            continue
        el = elemento_de(x.get("CDSUBELEMENTO"))
        if el not in ELEMENTOS:
            continue
        v = valor_br(x.get("VLEMPENHO"))
        if not v:
            continue
        num = _s(x.get("NUNOTAEMPENHO"))
        orig = _s(x.get("NUNOTAEMPENHOORIGINAL")) or num
        ug = _s(x.get("CDUNIDADEGESTORA"))
        nome = _s(x.get("NMCREDOR"))
        compras.append(Compra(
            uf="SC", fonte="sc_empenhos", chave=f"NE|{ug}|{num}",
            tipo="anulacao" if v < 0 else "empenho", data=_s(x.get("DTLANCAMENTO"))[:10],
            orgao=_s(x.get("NMUNIDADEGESTORA")), unidade=ug,
            fornecedor_cnpj=cnpj_ou_vazio(x.get("NUIDENTIFICACAO"), nome), fornecedor_nome=nome,
            descricao=_s(x.get("DEHISTORICOEMPENHO")), valor=abs(v), elemento=el,
            num_empenho=orig, processo=orig, situacao=_s(x.get("NMTIPOEMPENHO"))))
    return compras, []


def carregar_ano(sessao, ano: int):
    rec = next((r for r in ckan_recursos(sessao, BASE, CONJUNTO, "SC")
                if _s(r.get("name")).lower() == f"empenhos-{ano}.csv"), None)
    if not rec:
        raise ErroFonte(f"SC: não há empenhos-{ano}.csv")
    conferir_versao(sessao, "SC", {ano}, f"SC|{ano}", rec)     # 111 MB: só baixa se mudou
    return converter(linhas_csv(texto(baixar(sessao, rec["url"], f"SC {ano}")), aspas="'"))


def coletar_mes(sessao, ano: int, mes: int):
    return mes_de_um_ano(sessao, "SC", "sc_empenhos", ano, mes, carregar_ano)
