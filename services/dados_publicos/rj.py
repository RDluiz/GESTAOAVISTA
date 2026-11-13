"""Adaptador do Rio de Janeiro — API de Dados Abertos do TCE-RJ (dados.tcerj.tc.br).

Classe B: `/api/v1/empenho_estado?ano&inicio&limite` traz TODOS os empenhos
do estado no ano (sem filtro de órgão); paginado de 20 mil em 20 mil (~5 s).

O que este adaptador sabe (medido em 27/10/2026):
- Campos: Unidade, Ano, Mes, NumeroEmpenho, TipoPessoa, CPFCNPJ, Funcao,
  Empenho, AnulacaoEmpenho, Pagamento, Empenhado, Liquidado, Pago.
- NÃO tem nome do fornecedor nem descrição: o painel mostra o CNPJ (o nome vem
  de outros estados quando o mesmo fornecedor aparece lá) e a molécula fica em
  branco. Nem elemento de despesa: entra toda a função SAÚDE (2.684 de 20 mil
  na 1ª página de 2026), não só medicamento.
- Não há data, só o mês: o empenho entra no dia 1º do mês.
- CPF vem mascarado ("11*******80"); TipoPessoa diz FÍSICA/JURÍDICA/GENÉRICO.
"""
from __future__ import annotations

from .comum import Compra, ErroFonte, TIMEOUT, cnpj_ou_vazio, mes_de_um_ano, valor_br

BASE = "https://dados.tcerj.tc.br/api/v1"
POR_PAGINA = 20000
MAX_PAGINAS = 50


def _s(v) -> str:
    return " ".join(str(v or "").split())


def converter(linhas: list):
    compras = []
    for x in linhas:
        if _s(x.get("Funcao")).upper() not in ("SAÚDE", "SAUDE"):
            continue
        v = valor_br(x.get("Empenho")) - abs(valor_br(x.get("AnulacaoEmpenho")))
        if not v:
            continue
        try:
            ano, mes = int(x.get("Ano")), int(x.get("Mes"))
        except (TypeError, ValueError):
            continue
        unid = _s(x.get("Unidade"))
        num = _s(x.get("NumeroEmpenho"))
        pj = _s(x.get("TipoPessoa")).upper().startswith("JUR")
        compras.append(Compra(
            uf="RJ", fonte="rj_tce_empenhos", chave=f"NE|{unid}|{ano}|{num}",
            tipo="anulacao" if v < 0 else "empenho", data=f"{ano:04d}-{mes:02d}-01",
            orgao=unid, unidade=unid, fornecedor_cnpj=cnpj_ou_vazio(x.get("CPFCNPJ")) if pj else "",
            fornecedor_nome="", descricao="", valor=abs(v), valor_pago=valor_br(x.get("Pago")),
            num_empenho=num, processo=f"{ano}-{num}"))
    return compras, []


def carregar_ano(sessao, ano: int):
    linhas = []
    for p in range(MAX_PAGINAS):
        try:
            r = sessao.get(f"{BASE}/empenho_estado",
                           params={"ano": ano, "inicio": p * POR_PAGINA, "limite": POR_PAGINA},
                           timeout=max(TIMEOUT, 180))
            j = r.json() if r.status_code == 200 else None
        except Exception as e:  # noqa: BLE001
            raise ErroFonte(f"RJ {ano} página {p + 1}: {e}") from e
        if not isinstance(j, dict) or not isinstance(j.get("Empenhos"), list):
            raise ErroFonte(f"RJ {ano} página {p + 1}: HTTP {r.status_code}")
        lote = j["Empenhos"]
        linhas.extend(lote)
        if len(lote) < POR_PAGINA:
            return converter(linhas)
    raise ErroFonte(f"RJ {ano}: mais de {MAX_PAGINAS} páginas")


def coletar_mes(sessao, ano: int, mes: int):
    return mes_de_um_ano(sessao, "RJ", "rj_tce_empenhos", ano, mes, carregar_ano)
