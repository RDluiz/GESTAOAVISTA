"""Adaptador do Maranhão — API do Portal da Transparência (transparencia.ma.gov.br/api).

Classe B: filtra por ano, mês e unidade gestora, mas não por fornecedor nem por
elemento. Um mês do Fundo Estadual de Saúde (UG 210901) tem ~1.300 a 2.400
linhas (~1,7 MB) e leva ~15 s.

O que este adaptador sabe (medido em 27/10/2026):
- `/api/consulta-despesas?ano&mes&codigo_ug` traz o empenho com credor,
  descrição e os valores empenhado/liquidado/pago. `/api/consulta-notas`
  IGNORA o mês (devolve o ano inteiro, 77 mil linhas) e não traz credor.
- Uma linha por ordem bancária: o empenho com dois pagamentos vem em duas
  linhas, repetindo o valor empenhado. Por isso o empenho é contado uma vez
  por `num_doc` e cada `num_ob` vira um pagamento.
- Reforço e anulação são outra nota (`num_doc` diferente de
  `num_empenho_original`). Nas medidas, essas notas vieram com valor 0 (425 de
  1.292 linhas em set/2026) e nenhuma com valor negativo: entram só se tiverem
  valor, ligadas ao empenho original.
- O credor pessoa física vem como CPF completado com zeros até 14 dígitos
  ("00001673383238"). `cnpj_ou_vazio` separa CPF de CNPJ pelo dígito
  verificador.
- Medicamento cai sobretudo no elemento 32 (distribuição gratuita), com
  descrição às vezes genérica ("Aquisição emergencial dos medicamentos do
  Programa SES- Elenco Estadual") e às vezes com a molécula ("AZATIOPRINA 50
  mg").
- A UG 210101 (SES) veio vazia em set/2026; a compra de remédio está no Fundo
  (210901). As duas são lidas.
"""
from __future__ import annotations

import logging

from .comum import Compra, ErroFonte, Pagamento, RelatorioMes, TIMEOUT, cnpj_ou_vazio, valor_br

logger = logging.getLogger("oncoprod.dados_publicos.ma")

BASE = "https://transparencia.ma.gov.br/api"
UNIDADES = [{"codigo": "210901", "sigla": "FES-MA"}, {"codigo": "210101", "sigla": "SES-MA"}]
#: Material de consumo, distribuição gratuita, sentenças judiciais, exercícios anteriores.
ELEMENTOS = {30, 32, 91, 92}
TENTATIVAS = 3


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _el(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _consulta(sessao, ano: int, mes: int, ug: str) -> list:
    ultimo = ""
    for _ in range(TENTATIVAS):
        try:
            r = sessao.get(f"{BASE}/consulta-despesas", params={"ano": ano, "mes": mes, "codigo_ug": ug},
                           timeout=max(TIMEOUT, 120))
        except Exception as e:  # noqa: BLE001
            ultimo = str(e)
            continue
        if r.status_code != 200:
            ultimo = f"HTTP {r.status_code}"
            continue
        try:
            j = r.json()
        except ValueError:
            ultimo = "resposta não é JSON"
            continue
        if not isinstance(j, list):
            raise ErroFonte(f"MA UG {ug} {mes:02d}/{ano}: resposta sem lista")
        return j
    raise ErroFonte(f"MA UG {ug} {mes:02d}/{ano}: {ultimo}")


def converter(linhas: list, sigla: str, ug: str):
    """(compras, pagamentos) das linhas de um mês de uma UG."""
    compras, pagamentos, vistos, obs = [], [], set(), set()
    for x in linhas:
        el = _el(x.get("codigo_el"))
        if el not in ELEMENTOS:
            continue
        num = _s(x.get("num_doc"))
        orig = _s(x.get("num_empenho_original")) or num
        nome = " ".join(_s(x.get("credor_nome")).split())
        cnpj = cnpj_ou_vazio(x.get("credor"), nome)
        valor = valor_br(x.get("valor_emp"))
        if num and num not in vistos and valor:
            vistos.add(num)
            compras.append(Compra(
                uf="MA", fonte="ma_despesas", chave=f"NE|{ug}|{num}",
                tipo="anulacao" if valor < 0 else "empenho",
                data=_s(x.get("data_emissao") or x.get("data"))[:10], orgao=sigla, unidade=ug,
                fornecedor_cnpj=cnpj, fornecedor_nome=nome,
                descricao=" ".join(_s(x.get("descricao")).split()),
                valor=abs(valor), elemento=el, num_empenho=orig,
                processo=_s(x.get("num_processo") or x.get("processo")) or orig))
        num_ob = _s(x.get("num_ob"))
        pago = valor_br(x.get("valor_ob"))
        if num_ob and pago and (num_ob, num) not in obs:
            obs.add((num_ob, num))
            pagamentos.append(Pagamento(
                uf="MA", chave=f"OB|{ug}|{num_ob}|{num}", data=_s(x.get("dt_ob"))[:10], orgao=sigla,
                num_empenho=orig, fornecedor_cnpj=cnpj, fornecedor_nome=nome, valor=pago))
    return compras, pagamentos


def coletar_mes(sessao, ano: int, mes: int):
    am = f"{ano:04d}-{mes:02d}"
    rel = RelatorioMes("MA", am, "ma_despesas")
    compras, pagamentos = [], []
    for u in UNIDADES:
        try:
            linhas = _consulta(sessao, ano, mes, u["codigo"])
        except ErroFonte as e:
            rel.completo = False
            rel.detalhe.append(str(e))
            logger.warning("%s", e)
            continue
        rel.total_fonte += len(linhas)
        c, p = converter(linhas, u["sigla"], u["codigo"])
        compras.extend(c)
        pagamentos.extend(p)
    rel.registros = len(compras)
    return compras, pagamentos, [rel]
