"""Adaptador de Goiás — Portal de Dados Abertos (CKAN, dadosabertos.go.gov.br).

Classe C: conjunto "empenhos" com um CSV por mês no ano corrente ("Empenhos -
Agosto/2026", ~2 MB) e um ZIP por ano fechado ("Empenhos - 2025").
Atualização mensal (a última, 05/10/2026, trouxe até agosto).

O que este adaptador sabe (medido em 27/10/2026):
- Colunas: SALDO_EMPENHADO;RAZAO_SOCIAL_CREDOR;DATA_EMPENHO;NUMR_ANO;NUM_MES;
  DOTACAO;NOME_ORGAO;CODG_ORGAO;CPF_CNPJ;NUMR_EMPENHO;NUMR_PROCESSO_EMPENHO;
  DESCRICAO_EMPENHO — texto em minúsculas.
- Saúde: "fundo estadual de saúde - fes" (órgão 2850). Não há elemento de
  despesa: medicamento sai da descrição ("medicamento - ata - inexigibilidade").
- Mês ainda não publicado (setembro em outubro) = recurso inexistente: o mês
  fica incompleto, nunca "zero compras".
"""
from __future__ import annotations

from .comum import (Compra, ErroFonte, baixar, cnpj_ou_vazio, ckan_recursos, csv_do_zip, linhas_csv,
                    norm, RelatorioMes, texto, valor_br, cache_ano)

BASE = "https://dadosabertos.go.gov.br"
CONJUNTO = "empenhos"
MESES = ["JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO",
         "OUTUBRO", "NOVEMBRO", "DEZEMBRO"]


def _s(v) -> str:
    return " ".join(str(v or "").split())


def converter(linhas: list):
    compras = []
    for x in linhas:
        if "SAUDE" not in norm(x.get("NOME_ORGAO")):
            continue
        v = valor_br(x.get("SALDO_EMPENHADO"))
        if not v:
            continue
        num = _s(x.get("NUMR_EMPENHO"))
        org = _s(x.get("CODG_ORGAO"))
        nome = _s(x.get("RAZAO_SOCIAL_CREDOR")).upper()
        compras.append(Compra(
            uf="GO", fonte="go_empenhos", chave=f"NE|{org}|{num}", tipo="anulacao" if v < 0 else "empenho",
            data=_s(x.get("DATA_EMPENHO"))[:10], orgao=_s(x.get("NOME_ORGAO")).upper(), unidade=org,
            fornecedor_cnpj=cnpj_ou_vazio(x.get("CPF_CNPJ"), nome), fornecedor_nome=nome,
            descricao=_s(x.get("DESCRICAO_EMPENHO")).upper(), valor=abs(v), num_empenho=num,
            processo=_s(x.get("NUMR_PROCESSO_EMPENHO"))))
    return compras


def _recurso(recursos, nome):
    alvo = norm(nome)
    return next((r for r in recursos if norm(r.get("name")) == alvo), None)


def coletar_mes(sessao, ano: int, mes: int):
    am = f"{ano:04d}-{mes:02d}"
    rel = RelatorioMes("GO", am, "go_empenhos")
    try:
        recursos = cache_ano(sessao, "GO-recursos", 0, lambda: ckan_recursos(sessao, BASE, CONJUNTO, "GO"))
        if isinstance(recursos, ErroFonte):
            raise recursos
        rec = _recurso(recursos, f"Empenhos - {MESES[mes - 1]}/{ano}")
        if rec:
            compras = converter(linhas_csv(texto(baixar(sessao, rec["url"], f"GO {am}"))))
        else:
            anual = _recurso(recursos, f"Empenhos - {ano}")
            if not anual:
                raise ErroFonte(f"GO {am}: mês ainda não publicado")
            todas = cache_ano(sessao, "GO", ano, lambda: converter(linhas_csv(texto(csv_do_zip(
                baixar(sessao, anual["url"], f"GO {ano}")).encode("utf-8")))))
            if isinstance(todas, ErroFonte):
                raise todas
            compras = [c for c in todas if c.data[:7] == am]
    except ErroFonte as e:
        rel.completo = False
        rel.detalhe.append(str(e))
        return [], [], [rel]
    rel.registros = rel.total_fonte = len(compras)
    return compras, [], [rel]
