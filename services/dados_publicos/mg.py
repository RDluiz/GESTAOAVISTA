"""Adaptador de Minas Gerais — Portal de Dados Abertos (CKAN, dados.mg.gov.br).

Classe C: conjunto "portal_despesa_empenho", um CSV por ano ("Empenho 2026",
~20 MB, 53 mil linhas), atualizado toda semana. Baixado uma vez por coleta.

O que este adaptador sabe (medido em 27/10/2026):
- Uma linha por empenho, com credor (CNPJ formatado), data, valor empenhado,
  liquidado e pago no ano. Valores com vírgula decimal ("943945,56").
- Saúde: unidades FES (4291), FHEMIG, FUNED, HEMOMINAS (e outras com SAÚDE
  no nome). Medicamento: elemento 30, item de despesa 12 "MEDICAMENTOS".
- NÃO há descrição do produto: o item de despesa diz só "MEDICAMENTOS". O
  número do processo SIAD do empenho não casa com o dos itens de contratos
  (0 de 1.126 processos testados). Em MG o painel mostra quem vende e quanto,
  mas a molécula fica em branco.
- As colunas valor_liquidado_rp / valor_pago_rp são totais do credor, não do
  empenho: não são usadas.
"""
from __future__ import annotations

import re

from .comum import (Compra, ErroFonte, baixar, cnpj_ou_vazio, ckan_recursos, conferir_versao, linhas_csv,
                    mes_de_um_ano, texto, valor_br)

BASE = "https://dados.mg.gov.br"
CONJUNTO = "portal_despesa_empenho"
UNIDADES_SAUDE = {"FES", "FHEMIG", "FUNED", "HEMOMINAS", "SES"}
ELEMENTOS = {30, 32, 91, 92}


def _s(v) -> str:
    return " ".join(str(v or "").split())


def _saude(x) -> bool:
    sigla = _s(x.get("unidade_orcamentaria_sigla")).upper()
    return sigla in UNIDADES_SAUDE or bool(re.search(r"SAUDE|SAÚDE", _s(x.get("unidade_orcamentaria_nome")).upper()))


def converter(linhas: list):
    compras = []
    for x in linhas:
        if not _saude(x):
            continue
        try:
            el = int(_s(x.get("elemento_despesa_codigo")))
        except ValueError:
            continue
        if el not in ELEMENTOS:
            continue
        v = valor_br(x.get("valor_despesa_empenhada"))
        if not v:
            continue
        uo = _s(x.get("unidade_orcamentaria_codigo"))
        num = _s(x.get("numero_empenho"))
        nome = _s(x.get("razao_social_credor"))
        item = _s(x.get("item_despesa_descricao"))
        compras.append(Compra(
            uf="MG", fonte="mg_empenhos", chave=f"NE|{uo}|{_s(x.get('ano_de_exercicio'))}|{num}",
            tipo="anulacao" if v < 0 else "empenho", data=_s(x.get("data_registro_doc_empenho"))[:10],
            orgao=_s(x.get("unidade_orcamentaria_sigla")), unidade=uo,
            fornecedor_cnpj=cnpj_ou_vazio(x.get("cnpj_cpf_credor_formatado"), nome), fornecedor_nome=nome,
            # Sem descrição do produto: o item de despesa ("MEDICAMENTOS") e a
            # modalidade são o que existe.
            descricao=f"{item} - {_s(x.get('licitacao_descricao_da_modalidade'))}",
            valor=abs(v), valor_pago=valor_br(x.get("valor_pago_financeiro")), elemento=el,
            num_empenho=num, processo=_s(x.get("numero_processo_compra_siad"))))
    return compras, []


def carregar_ano(sessao, ano: int):
    rec = next((r for r in ckan_recursos(sessao, BASE, CONJUNTO, "MG") if _s(r.get("name")) == f"Empenho {ano}"), None)
    if not rec:
        raise ErroFonte(f"MG: não há 'Empenho {ano}'")
    conferir_versao(sessao, "MG", {ano}, f"MG|{ano}", rec)
    return converter(linhas_csv(texto(baixar(sessao, rec["url"], f"MG {ano}"))))


def coletar_mes(sessao, ano: int, mes: int):
    return mes_de_um_ano(sessao, "MG", "mg_empenhos", ano, mes, carregar_ano)
