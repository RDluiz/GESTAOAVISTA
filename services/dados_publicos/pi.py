"""Adaptador do Piauí — API do Portal da Transparência (api.transparencia.pi.gov.br).

Classe B: `/api/v2/despesas/{ano}/{mes}/{mes}/?orgao_codigo=17&page=N` (API
usada pelo próprio portal) filtra por órgão; página fixa de 100 (page_size é
ignorado). Saúde em set/2026: 3.009 linhas = 31 páginas.

O que este adaptador sabe (medido em 27/10/2026):
- Uma linha por empenho: documento_codigo, emissao_data, credor_codigo
  ("34.973.438/0001-78"), credor_titulo, natureza_codigo ("339030"),
  orig_empenhado_saldo, temp_pago_saldo.
- NÃO há descrição do produto. Medicamento = elementos 32/91 ou fornecedor
  que vende remédio em outro estado (repositorio.marcar_sem_descricao).
- `count` declara o total: a coleta confere.
"""
from __future__ import annotations

import logging

from .comum import Compra, ErroFonte, RelatorioMes, TIMEOUT, cnpj_ou_vazio, elemento_de, valor_br

logger = logging.getLogger("oncoprod.dados_publicos.pi")

BASE = "https://api.transparencia.pi.gov.br/api/v2/despesas"
ORGAO_SAUDE = "17"
ELEMENTOS = {30, 32, 91, 92}
MAX_PAGINAS = 400


def _s(v) -> str:
    return " ".join(str(v or "").split())


def converter(linhas: list):
    compras = []
    for x in linhas:
        el = elemento_de(x.get("natureza_codigo"))
        if el not in ELEMENTOS:
            continue
        v = valor_br(x.get("orig_empenhado_saldo"))
        if not v:
            continue
        num = _s(x.get("documento_codigo"))
        ug = _s(x.get("unidade_gestora_codigo"))
        nome = _s(x.get("credor_titulo"))
        compras.append(Compra(
            uf="PI", fonte="pi_despesas", chave=f"NE|{ug}|{num}", tipo="anulacao" if v < 0 else "empenho",
            data=_s(x.get("emissao_data"))[:10], orgao=_s(x.get("unidade_gestora_titulo")), unidade=ug,
            fornecedor_cnpj=cnpj_ou_vazio(x.get("credor_codigo"), nome), fornecedor_nome=nome,
            descricao="", valor=abs(v), valor_pago=valor_br(x.get("temp_pago_saldo")), elemento=el,
            num_empenho=num, processo=num))
    return compras


def coletar_mes(sessao, ano: int, mes: int):
    am = f"{ano:04d}-{mes:02d}"
    rel = RelatorioMes("PI", am, "pi_despesas")
    linhas, total = [], None
    try:
        for page in range(1, MAX_PAGINAS + 1):
            try:
                r = sessao.get(f"{BASE}/{ano}/{mes}/{mes}/", params={"page": page, "orgao_codigo": ORGAO_SAUDE},
                               timeout=TIMEOUT)
                j = r.json() if r.status_code == 200 else None
            except Exception as e:  # noqa: BLE001
                raise ErroFonte(f"PI {am} página {page}: {e}") from e
            if not isinstance(j, dict) or not isinstance(j.get("results"), list):
                raise ErroFonte(f"PI {am} página {page}: HTTP {r.status_code}")
            total = int(j.get("count") or 0)
            linhas.extend(j["results"])
            if not j.get("next") or len(linhas) >= total:
                break
        if total is not None and len(linhas) != total:
            raise ErroFonte(f"PI {am}: {len(linhas)} linhas de {total} declaradas")
    except ErroFonte as e:
        rel.completo = False
        rel.detalhe.append(str(e))
        logger.warning("%s", e)
        return [], [], [rel]
    compras = converter(linhas)
    rel.total_fonte = total or 0
    rel.registros = len(compras)
    return compras, [], [rel]
