"""Adaptador do Ceará — API do Ceará Transparente (contratos).

Classe B: a fonte NÃO filtra por fornecedor nem por órgão (testei três filtros
de credor em 27/10/2026: todos ignorados em silêncio). Então cada mês de
assinatura é baixado inteiro (~50 a 85 páginas de 100) e só as linhas da
Saúde ficam.

O que este adaptador sabe:
- Único filtro de data: data de assinatura (dd/mm/aaaa).
- Página fixa de 100; `sumary.total_records` diz quantas linhas esperar.
- Com 8 pedidos simultâneos o servidor devolveu página HTML de erro no meio
  da coleta. Aqui são no máximo 3, com repetição.
- O valor pago é o acumulado do contrato, sem data do pagamento, e é
  atualizado em lote (todos os contratos de mar/2026 com `updated_at`
  30/09/2026). Por isso os meses recentes são relidos toda semana.
"""
from __future__ import annotations

import calendar
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from .comum import Compra, ErroFonte, RelatorioMes, TIMEOUT, cnpj14

logger = logging.getLogger("oncoprod.dados_publicos.ce")

BASE = "https://api-dados-abertos.cearatransparente.ce.gov.br"
CAMINHO = "/transparencia/contratos/contratos"
SECRETARIA_SAUDE = "24000000"
SIMULTANEOS = 3
TENTATIVAS = 4


def _pagina(sessao, params: dict):
    ultimo = ""
    for k in range(TENTATIVAS):
        try:
            r = sessao.get(BASE + CAMINHO, params=params, timeout=TIMEOUT)
            texto = r.text.lstrip()
            if r.status_code == 200 and texto.startswith("{"):
                return r.json()
            ultimo = f"HTTP {r.status_code}, {'HTML' if texto.startswith('<') else 'resposta inesperada'}"
        except Exception as e:  # noqa: BLE001
            ultimo = str(e)
        time.sleep(2 * (k + 1))
    raise ErroFonte(f"CE página {params.get('page')}: {ultimo}")


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def compra_de_contrato(x: dict) -> Compra:
    return Compra(
        uf="CE", fonte="ce_contratos", chave=f"CT|{x.get('id')}", tipo="contrato",
        data=_s(x.get("data_assinatura"))[:10], orgao=_s(x.get("cod_orgao")),
        unidade=_s(x.get("cod_gestora")),
        fornecedor_cnpj=cnpj14(x.get("plain_cpf_cnpj_financiador") or x.get("cpf_cnpj_financiador")),
        fornecedor_nome=_s(x.get("descricao_nome_credor")),
        descricao=" ".join(_s(x.get("descricao_objeto")).split()),
        valor=_f(x.get("valor_contrato")), valor_pago=_f(x.get("calculated_valor_pago")),
        situacao=_s(x.get("descricao_situacao")), processo=_s(x.get("num_spu")))


def coletar_mes(sessao, ano: int, mes: int):
    """Contratos da Saúde assinados no mês. Devolve (compras, [], relatórios)."""
    am = f"{ano:04d}-{mes:02d}"
    rel = RelatorioMes("CE", am, "ce_contratos")
    fim = calendar.monthrange(ano, mes)[1]
    base = {"data_assinatura_inicio": f"01/{mes:02d}/{ano}", "data_assinatura_fim": f"{fim:02d}/{mes:02d}/{ano}"}
    try:
        primeira = _pagina(sessao, dict(base, page=1))
    except ErroFonte as e:
        rel.completo = False
        rel.detalhe.append(str(e))
        return [], [], [rel]
    resumo = primeira.get("sumary") or {}
    total_pag = int(resumo.get("total_pages") or 1)
    rel.total_fonte = int(resumo.get("total_records") or 0)
    paginas = [primeira]
    lidas = len(primeira.get("data") or [])

    def uma(n):
        return _pagina(sessao, dict(base, page=n))

    with ThreadPoolExecutor(max_workers=SIMULTANEOS) as ex:
        futuros = {n: ex.submit(uma, n) for n in range(2, total_pag + 1)}
        for n, fut in futuros.items():
            try:
                j = fut.result()
            except ErroFonte as e:
                rel.completo = False
                rel.detalhe.append(str(e))
                continue
            paginas.append(j)
            lidas += len(j.get("data") or [])
    if lidas != rel.total_fonte:
        rel.completo = False
        rel.detalhe.append(f"lidas {lidas} de {rel.total_fonte} declaradas")
    compras, vistos = [], set()
    for j in paginas:
        for x in j.get("data") or []:
            if _s(x.get("cod_secretaria")) != SECRETARIA_SAUDE or x.get("id") in vistos:
                continue
            vistos.add(x.get("id"))
            compras.append(compra_de_contrato(x))
    rel.registros = len(compras)
    return compras, [], [rel]
