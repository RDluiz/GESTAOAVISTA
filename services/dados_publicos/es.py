"""Adaptador do Espírito Santo — Portal de Dados Abertos (CKAN, dados.es.gov.br).

Classe A: o arquivo "Despesas-AAAA.csv" do conjunto
"portal-da-transparencia-despesas-execucao-orcamentaria-e-financeira" está no
DataStore do CKAN, que filtra por coluna. Pedimos só Saúde (função 10) e os
elementos de medicamento, e só as colunas que usamos.

O que este adaptador sabe (medido em 27/10/2026):
- O arquivo de 2026 tem 1,2 GB; filtrado (função 10, elementos 30/32/91/92)
  são ~80 mil linhas. O DataStore entrega até 32.000 por página (~17 s e
  ~21 MB com as colunas escolhidas). O ano inteiro sai em 3 páginas.
- Não há filtro de mês (a data é texto "dd/mm/aaaa hh:mm:ss"). O ano é baixado
  uma vez por sessão e repartido por mês.
- Cada linha é um DOCUMENTO: NE (empenho; valor negativo = anulação, com
  `DocumentoEmpenho` apontando o empenho original), NL (liquidação), OB (ordem
  bancária: `ValorPago`), NS/GD (acertos, às vezes com pago negativo = estorno).
- Valores no formato "688,5000"; CPF mascarado "###.394.877-##".
- Atualização diária (o recurso de 2026 foi modificado em 27/10/2026 11:19).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

from .comum import Compra, ErroFonte, Pagamento, RelatorioMes, TIMEOUT, cnpj_ou_vazio, valor_br

logger = logging.getLogger("oncoprod.dados_publicos.es")

BASE = "https://dados.es.gov.br/api/3/action"
CONJUNTO = "portal-da-transparencia-despesas-execucao-orcamentaria-e-financeira"
ELEMENTOS = ["30", "32", "91", "92"]
POR_PAGINA = 32000
CAMPOS = ("Data,ValorEmpenho,ValorPago,CpfCnpjNis,Favorecido,HistoricoDocumento,Documento,"
          "DocumentoEmpenho,Processo,CodigoUnidadeGestora,UnidadeGestora,CodigoElementoDespesa")


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _data(v) -> str:
    """'30/04/2026 00:00:00' -> '2026-04-30'."""
    t = _s(v)[:10]
    try:
        return datetime.strptime(t, "%d/%m/%Y").date().isoformat()
    except ValueError:
        return ""


def _get(sessao, acao: str, params: dict) -> dict:
    try:
        r = sessao.get(f"{BASE}/{acao}", params=params, timeout=max(TIMEOUT, 180))
    except Exception as e:  # noqa: BLE001
        raise ErroFonte(f"ES {acao}: {e}") from e
    if r.status_code != 200:
        raise ErroFonte(f"ES {acao}: HTTP {r.status_code}")
    try:
        j = r.json()
    except ValueError as e:
        raise ErroFonte(f"ES {acao}: resposta não é JSON") from e
    if not j.get("success"):
        raise ErroFonte(f"ES {acao}: {str(j.get('error'))[:200]}")
    return j["result"]


def recurso_do_ano(sessao, ano: int) -> str:
    res = _get(sessao, "package_show", {"id": CONJUNTO})
    for r in res.get("resources", []):
        if _s(r.get("name")) == f"Despesas-{ano}.csv" and r.get("datastore_active"):
            return r["id"]
    raise ErroFonte(f"ES: recurso Despesas-{ano}.csv não está no DataStore")


def linhas_do_ano(sessao, ano: int) -> list:
    """Todas as linhas da Saúde (elementos de medicamento) do ano. Levanta
    ErroFonte se o número de linhas não bater com o total declarado."""
    rid = recurso_do_ano(sessao, ano)
    filtros = json.dumps({"CodigoFuncao": "10", "CodigoElementoDespesa": ELEMENTOS})
    linhas, total, offset = [], None, 0
    while True:
        res = _get(sessao, "datastore_search", {
            "resource_id": rid, "filters": filtros, "fields": CAMPOS, "sort": "_id",
            "limit": POR_PAGINA, "offset": offset})
        lote = res.get("records") or []
        total = int(res.get("total") or 0)
        linhas.extend(lote)
        offset += len(lote)
        if not lote or offset >= total:
            break
    if len(linhas) != total:
        raise ErroFonte(f"ES {ano}: {len(linhas)} linhas de {total} declaradas")
    return linhas


def _cache(sessao) -> dict:
    """Um ano baixado por sessão: a coleta pede mês a mês, o ES entrega o ano."""
    c = getattr(sessao, "_es_anos", None)
    if c is None:
        c = {}
        try:
            setattr(sessao, "_es_anos", c)
        except AttributeError:
            pass
    return c


def converter(linhas: list, ano_mes: str):
    compras, pagamentos = [], []
    for x in linhas:
        data = _data(x.get("Data"))
        if data[:7] != ano_mes:
            continue
        doc = _s(x.get("Documento"))
        tipo_doc = doc[4:6]
        orig = _s(x.get("DocumentoEmpenho")) or doc
        nome = " ".join(_s(x.get("Favorecido")).split())
        cnpj = cnpj_ou_vazio(x.get("CpfCnpjNis"), nome)
        ug = _s(x.get("CodigoUnidadeGestora"))
        try:
            el = int(_s(x.get("CodigoElementoDespesa")))
        except ValueError:
            el = None
        if tipo_doc == "NE":
            v = valor_br(x.get("ValorEmpenho"))
            if not v:
                continue
            compras.append(Compra(
                uf="ES", fonte="es_despesas", chave=f"NE|{ug}|{doc}",
                tipo="anulacao" if v < 0 else "empenho", data=data,
                orgao=" ".join(_s(x.get("UnidadeGestora")).split()), unidade=ug,
                fornecedor_cnpj=cnpj, fornecedor_nome=nome,
                descricao=" ".join(_s(x.get("HistoricoDocumento")).split()),
                valor=abs(v), elemento=el, num_empenho=orig,
                # O processo quase sempre vem vazio; o empenho original liga a
                # anulação a ele (repositorio._herdar_anulacoes).
                processo=orig))
        else:
            pago = valor_br(x.get("ValorPago"))
            if pago:
                pagamentos.append(Pagamento(
                    uf="ES", chave=f"PG|{ug}|{doc}|{orig}|{pago:.2f}", data=data,
                    orgao=" ".join(_s(x.get("UnidadeGestora")).split()), num_empenho=orig,
                    fornecedor_cnpj=cnpj, fornecedor_nome=nome, valor=pago))
    return compras, pagamentos


def coletar_mes(sessao, ano: int, mes: int):
    am = f"{ano:04d}-{mes:02d}"
    rel = RelatorioMes("ES", am, "es_despesas")
    cache = _cache(sessao)
    if ano not in cache:
        try:
            cache[ano] = linhas_do_ano(sessao, ano)
        except ErroFonte as e:
            cache[ano] = e
    if isinstance(cache[ano], ErroFonte):
        rel.completo = False
        rel.detalhe.append(str(cache[ano]))
        return [], [], [rel]
    compras, pagamentos = converter(cache[ano], am)
    rel.registros = len(compras)
    rel.total_fonte = len(compras) + len(pagamentos)
    return compras, pagamentos, [rel]
