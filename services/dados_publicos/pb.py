"""Adaptador da Paraíba — API de Dados Abertos (api.dados.pb.gov.br).

Classe A: a fonte filtra por órgão e por elemento de despesa, então um mês da
Secretaria de Saúde inteira cabe em ~10 chamadas.

O que este adaptador sabe (medido em 27/10/2026):
- Ano e mês são obrigatórios; até 1.000 registros por página; dados até a véspera.
- "Nada encontrado" volta como 404, com o texto em `detail` em umas consultas
  e em `message` em outras. Qualquer outra resposta é ERRO, nunca vazio.
- A anulação de empenho é OUTRA nota de empenho ("ANULACAO TOTAL..."), com
  valor positivo. O repositório a desconta no agregado.
- O número do empenho só é único dentro de (órgão, ano).
"""
from __future__ import annotations

import logging

from .comum import Compra, ErroFonte, Pagamento, RelatorioMes, TIMEOUT, cnpj14, eh_anulacao

logger = logging.getLogger("oncoprod.dados_publicos.pb")

BASE = "https://api.dados.pb.gov.br/api/v1"
POR_PAGINA = 1000

#: Órgãos coletados. A Secretaria de Saúde publica empenhos como órgão 250001
#: e os pagamentos com o CNPJ 08.778.268/0001-60.
ORGAOS = [{"codigo": 250001, "cnpj": "08778268000160", "sigla": "SES-PB"}]

#: Material de consumo, distribuição gratuita, sentenças judiciais e despesas
#: de exercícios anteriores: onde caem os medicamentos (as compras da Oncoprod
#: em set/2026: 12 em sentenças, 1 em consumo, 1 em distribuição gratuita).
ELEMENTOS = (30, 32, 91, 92)


def _vazio(resp) -> bool:
    try:
        j = resp.json()
    except ValueError:
        return False
    texto = str(j.get("detail") or "") + " " + str(j.get("message") or "")
    return "Nenhum dado encontrado" in texto


def _todas_as_paginas(sessao, caminho: str, params: dict) -> list:
    """Todas as linhas de uma consulta. Levanta ErroFonte se a fonte falhar ou
    se o número de linhas não bater com o total que ela mesma declarou."""
    linhas, pagina, total = [], 1, None
    while True:
        p = dict(params, per_page=POR_PAGINA, page=pagina)
        try:
            r = sessao.get(BASE + caminho, params=p, timeout=TIMEOUT)
        except Exception as e:  # noqa: BLE001
            raise ErroFonte(f"PB {caminho} {params}: {e}") from e
        if r.status_code == 404 and _vazio(r):
            if pagina == 1:
                return []
            raise ErroFonte(f"PB {caminho} {params}: página {pagina} vazia no meio da coleção")
        if r.status_code != 200:
            raise ErroFonte(f"PB {caminho} {params}: HTTP {r.status_code}")
        try:
            j = r.json()
        except ValueError as e:
            raise ErroFonte(f"PB {caminho}: resposta não é JSON") from e
        lista = next((v for v in j.values() if isinstance(v, list)), None)
        if lista is None:
            raise ErroFonte(f"PB {caminho}: resposta sem lista de dados")
        pag = j.get("paginacao") or {}
        total = pag.get("total", total)
        linhas.extend(lista)
        if pagina >= int(pag.get("total_paginas") or 1):
            break
        pagina += 1
    if total is not None and len(linhas) != int(total):
        raise ErroFonte(f"PB {caminho} {params}: {len(linhas)} linhas de {total} declaradas")
    return linhas


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def compra_de_empenho(x: dict, elemento: int, sigla: str) -> Compra:
    data = _s(x.get("dataEmpenho"))[:10]
    desc = " ".join(_s(x.get("descricaoEmpenho")).split())
    num = _s(x.get("numeroEmpenho"))
    return Compra(
        uf="PB", fonte="pb_empenhos",
        chave=f"NE|{x.get('codigoOrgao')}|{data[:4]}|{num}",
        tipo="anulacao" if eh_anulacao(desc) else "empenho",
        data=data, orgao=sigla, unidade=_s(x.get("codigoUnidade")),
        fornecedor_cnpj=cnpj14(x.get("cpfCnpj")), fornecedor_nome=_s(x.get("nomeCredor")),
        descricao=desc, valor=_f(x.get("valorEmpenhado")), valor_pago=_f(x.get("valorPago")),
        situacao=_s(x.get("nomeSituacaoNE")), elemento=elemento, num_empenho=num,
        processo=_s(x.get("processo")))


def pagamento_de_ap(x: dict, sigla: str) -> Pagamento:
    data = _s(x.get("dataPagamento"))[:10]
    num = _s(x.get("numeroEmpenho"))
    try:
        num = str(int(float(num)))
    except ValueError:
        pass
    return Pagamento(
        uf="PB",
        chave=f"AP|{x.get('codigoOrgao')}|{_s(x.get('numeroDocumento'))}|{num}|{data}|{_f(x.get('valorPago')):.2f}",
        data=data, orgao=sigla, num_empenho=num,
        fornecedor_cnpj=cnpj14(x.get("cnpjCpfCredor")), fornecedor_nome=_s(x.get("nomeCredor")),
        valor=_f(x.get("valorPago")))


def coletar_mes(sessao, ano: int, mes: int):
    """Empenhos e pagamentos de um mês. Devolve (compras, pagamentos, relatórios).
    Um relatório com completo=False significa: a fonte falhou nesse mês."""
    am = f"{ano:04d}-{mes:02d}"
    compras, pagamentos = [], []
    rel_ne = RelatorioMes("PB", am, "pb_empenhos")
    rel_ap = RelatorioMes("PB", am, "pb_pagamentos")
    for org in ORGAOS:
        for el in ELEMENTOS:
            try:
                linhas = _todas_as_paginas(sessao, "/despesas/notas_empenho",
                                           {"ano": ano, "mes": mes, "codigoOrgao": org["codigo"], "codigoElemento": el})
            except ErroFonte as e:
                rel_ne.completo = False
                rel_ne.detalhe.append(str(e))
                logger.warning("%s", e)
                continue
            compras.extend(compra_de_empenho(x, el, org["sigla"]) for x in linhas)
            rel_ne.total_fonte += len(linhas)
        try:
            linhas = _todas_as_paginas(sessao, "/despesas/autorizacoes_pagamento",
                                       {"ano": ano, "mes": mes, "cnpjOrgao": org["cnpj"]})
            pagamentos.extend(pagamento_de_ap(x, org["sigla"]) for x in linhas)
            rel_ap.total_fonte += len(linhas)
        except ErroFonte as e:
            rel_ap.completo = False
            rel_ap.detalhe.append(str(e))
            logger.warning("%s", e)
    rel_ne.registros = len(compras)
    rel_ap.registros = len(pagamentos)
    return compras, pagamentos, [rel_ne, rel_ap]
