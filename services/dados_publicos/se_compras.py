"""Sergipe — atas de registro de preços do ComprasNet.SE (vencedor, item e valor).

Fonte: https://sistema.comprasnet.se.gov.br/v2/atasrp.aspx (ASP.NET WebForms,
sem API). Medido em 03/11/2026:
- filtro órgão SES + ano + "Localizar" = MEDICAMENTO: 247 atas em 2025 e 131
  em 2026 (369 atas SES em 2026 sem o filtro — o resto é material e serviço);
- 20 atas por página; o "detalhes" de cada ata é um postback que devolve a
  página com o modal preenchido: órgão, objeto, modalidade/número, vigência e,
  por FORNECEDOR (nome + CNPJ), a tabela "vencedoresLicitacaoTabela" com
  ordem, descrição (molécula, dose, forma), "quantidade + unidade" e valor total;
- o SE não tem outra fonte de vendas (a API de despesa só dá totais).

A leitura é só por clique e lê página por página; se o número de atas lidas
não bater com o total que a própria tela declara, o ano fica INCOMPLETO
(ErroFonte), nunca "zero".
"""
from __future__ import annotations

import hashlib
import html as _html
import logging
import re
from datetime import date
from html.parser import HTMLParser

from .comum import TIMEOUT, ErroFonte, cnpj14

logger = logging.getLogger("oncoprod.dados_publicos.se_compras")

URL = "https://sistema.comprasnet.se.gov.br/v2/atasrp.aspx"
P = "ctl00$phContent$ucConsulta$"
#: Órgãos de saúde que registram preço de medicamento (sigla do combo da tela).
ORGAOS = ("SES", "FSPH", "FUNESA")
FILTRO = "MEDICAMENTO"
MESES = {"JAN": 1, "FEV": 2, "MAR": 3, "ABR": 4, "MAI": 5, "JUN": 6,
         "JUL": 7, "AGO": 8, "SET": 9, "OUT": 10, "NOV": 11, "DEZ": 12}
LIMITE_PAGINAS = 200   # trava contra laço infinito se o paginador mudar


# ── formulário ASP.NET ──────────────────────────────────────────────────

class _Campos(HTMLParser):
    """Campos do <form>: inputs (hidden/text/submit) e o valor selecionado de
    cada <select>; e as opções dos selects (para achar o código do órgão)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.campos: dict[str, str] = {}
        self.opcoes: dict[str, list[tuple[str, str]]] = {}
        self._select = None
        self._opt = None
        self._primeira: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input" and a.get("name"):
            tipo = (a.get("type") or "text").lower()
            if tipo in ("hidden", "text", "submit"):
                self.campos[a["name"]] = a.get("value") or ""
            elif tipo == "checkbox" and "checked" in a:
                self.campos[a["name"]] = a.get("value") or "on"
        elif tag == "select" and a.get("name"):
            self._select = a["name"]
            self.opcoes.setdefault(self._select, [])
        elif tag == "option" and self._select:
            self._opt = [a.get("value") or "", ""]
            if "selected" in a:
                self.campos[self._select] = self._opt[0]
            self._primeira.setdefault(self._select, self._opt[0])

    def handle_data(self, data):
        if self._opt is not None:
            self._opt[1] += data

    def handle_endtag(self, tag):
        if tag == "option" and self._opt is not None and self._select:
            self.opcoes[self._select].append((self._opt[0], " ".join(self._opt[1].split())))
            self._opt = None
        elif tag == "select" and self._select:
            self.campos.setdefault(self._select, self._primeira.get(self._select, ""))
            self._select = None


def campos(html: str) -> _Campos:
    p = _Campos()
    p.feed(html)
    return p


def _base(c: _Campos) -> dict:
    """Campos para um postback: tudo do form, sem os botões de submit."""
    d = {k: v for k, v in c.campos.items() if not k.endswith("btnPesq") and not k.endswith("limpaPesquisaButton")}
    d["__EVENTARGUMENT"] = ""
    return d


# ── leitura do HTML ─────────────────────────────────────────────────────

def _txt(s) -> str:
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


def _num(s) -> float:
    s = str(s or "").replace("R$", "").strip()
    m = re.search(r"-?[\d.]+(?:,\d+)?", s)
    if not m:
        return 0.0
    return float(m.group(0).replace(".", "").replace(",", "."))


def _data(s) -> str:
    """'09/Jul de 2026' -> '2026-07-09'."""
    m = re.search(r"(\d{1,2})/([A-Za-zçÇ]{3})\w*\s+de\s+(\d{4})", s or "")
    if not m or m.group(2).upper()[:3] not in MESES:
        return ""
    return f"{m.group(3)}-{MESES[m.group(2).upper()[:3]]:02d}-{int(m.group(1)):02d}"


def total_declarado(html: str):
    m = re.search(r"um total de\s*(?:<[^>]+>\s*)*(\d+)", html)
    if m:
        return int(m.group(1))
    if "Nenhum registro" in html or "nenhum registro" in html:
        return 0
    return None


_LINHA = re.compile(r"<tr>\s*<td>\s*<a[^>]*\$Grid\$(ctl\d+)\$lnk3.*?</tr>", re.S)


def atas_da_pagina(html: str) -> list[dict]:
    """Linhas da grade: número da ata, objeto, modalidade, vigência, alvo do 'detalhes'."""
    out = []
    for m in _LINHA.finditer(html):
        bloco, ctl = m.group(0), m.group(1)
        num = re.search(r"<b[^>]*>(.*?)</b>", bloco, re.S)
        obj = re.search(r'class="fw-light"[^>]*>(.*?)</div>', bloco, re.S)
        vig = re.search(r"Vig[êe]ncia\s*<b>(.*?)</b>\s*at[ée]\s*<b>(.*?)</b>", bloco, re.S)
        divs = re.findall(r"<div>(.*?)</div>", bloco, re.S)
        mod = next((_txt(d) for d in divs if re.search(r"Preg|Inexig|Dispensa|Concorr|Ades", d)), "")
        out.append({
            "alvo": f"{P}Grid${ctl}$cmdPesq",
            "ata": _txt(num.group(1)) if num else "",
            "objeto": _txt(obj.group(1)) if obj else "",
            "modalidade_numero": mod,
            "vigencia_ini": _data(vig.group(1)) if vig else "",
            "vigencia_fim": _data(vig.group(2)) if vig else "",
        })
    return out


def total_da_busca(html: str, cod_orgao: str, ano: int):
    """Total de atas; 0 quando a tela confirma o filtro (órgão e ano ecoados) e
    não traz grade. Medido em 19/11/2026: FUNESA 2026 e FSPH 2025 voltam o
    formulário com o filtro aplicado, sem grade e sem "Nenhum registro" — o
    leitor tratava como falha e o SE inteiro ficava incompleto todo dia. Sem o
    eco do filtro não dá para afirmar zero (silêncio da fonte): None."""
    total = total_declarado(html)
    if total is not None:
        return total
    if atas_da_pagina(html) or "Exibindo resultados" in html:
        return None
    c = campos(html).campos
    if c.get(f"{P}cmbOrgao") == str(cod_orgao) and c.get(f"{P}cmbAno") == str(ano):
        return 0
    return None


def alvo_da_pagina(html: str, n: int):
    # 19/11/2026: o site passou a escapar as aspas do href (&#39;) — sem o
    # unescape o leitor parava em "sem link para a página 2 (20 de 247)".
    html = _html.unescape(html)
    for alvo, txt in re.findall(r"__doPostBack\('([^']*lstPaginacao1[^']*)',''\)\"[^>]*>\s*(\d+)\s*</a>", html):
        if int(txt) == n:
            return alvo
    return None


_FORN = re.compile(
    r'<span class="bold"[^>]*>(.*?)</span>\s*<span[^>]*>\s*([\d]{2}\.?[\d]{3}\.?[\d]{3}/?[\d]{4}-?[\d]{2})\s*</span>', re.S)
_ITEM = re.compile(r"<tr>\s*<td>\s*(\d+)\s*</td>\s*<td>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>", re.S)


def detalhe(html: str) -> dict:
    """Modal de detalhes: cabeçalho da ata e itens por fornecedor."""
    i = html.find('id="div_info"')
    if i < 0:
        raise ErroFonte("SE: detalhe da ata sem o bloco div_info (a tela mudou?)")
    corpo = html[i:]
    cab = {
        "ata": _txt((re.search(r"<h4[^>]*>(.*?)<span", corpo, re.S) or [None, ""])[1]),
        "orgao": _txt((re.search(r"rg[ãa]o respons[áa]vel:</b>(.*?)</p>", corpo, re.S) or [None, ""])[1]),
        "objeto": _txt((re.search(r"Objeto:</b>(.*?)</p>", corpo, re.S) or [None, ""])[1]),
    }
    mod = re.search(r"<p><b>([^<:]*(?:Preg|Inexig|Dispensa|Concorr|Ades)[^<:]*):</b>(.*?)</p>", corpo, re.S)
    cab["modalidade"] = _txt(mod.group(1)) if mod else ""
    cab["numero_licitacao"] = _txt(mod.group(2)) if mod else ""
    vig = re.search(r"Vig[êe]ncia de\s*<b>(.*?)</b>\s*at[ée]\s*<b>(.*?)</b>", corpo, re.S)
    cab["vigencia_ini"] = _data(vig.group(1)) if vig else ""
    cab["vigencia_fim"] = _data(vig.group(2)) if vig else ""
    j = corpo.find("div_cadastroforn")
    itens = []
    if j >= 0:
        forn_html = corpo[j:]
        fim = forn_html.find('class="modal-footer"')
        if fim > 0:
            forn_html = forn_html[:fim]
        partes = _FORN.split(forn_html)
        # partes = [antes, nome1, cnpj1, resto1, nome2, cnpj2, resto2, ...]
        for k in range(1, len(partes) - 2, 3):
            nome, cnpj, resto = _txt(partes[k]), cnpj14(partes[k + 1]), partes[k + 2]
            for ordem, desc, qtde, total in _ITEM.findall(resto):
                q = _txt(qtde)
                mq = re.match(r"([\d.,]+)\s*(.*)", q)
                qtd = _num(mq.group(1)) if mq else 0.0
                itens.append({"ordem": int(ordem), "descricao": _txt(desc), "quantidade": qtd,
                              "unidade_medida": (mq.group(2) if mq else q).strip(),
                              "valor_total": _num(total), "fornecedor_nome": nome, "fornecedor_cnpj": cnpj})
    cab["itens"] = itens
    return cab


# ── coleta ──────────────────────────────────────────────────────────────

def _post(sessao, dados: dict) -> str:
    try:
        r = sessao.post(URL, data=dados, timeout=TIMEOUT)
    except Exception as e:  # noqa: BLE001
        raise ErroFonte(f"SE ComprasNet: {e}") from e
    if r.status_code != 200:
        raise ErroFonte(f"SE ComprasNet: HTTP {r.status_code}")
    return r.text


def _orgao(c: _Campos, sigla: str):
    for v, t in c.opcoes.get(f"{P}cmbOrgao", []):
        if re.match(rf"^{re.escape(sigla)}\s*-", t):
            return v, t
    return None, None


def coletar_ano(sessao, ano: int, sigla: str = "SES") -> tuple[list[dict], dict]:
    """(itens, relatório) de um órgão num ano. Levanta ErroFonte se a fonte falhar
    ou se o número de atas lidas não bater com o total declarado."""
    try:
        r = sessao.get(URL, timeout=TIMEOUT)
    except Exception as e:  # noqa: BLE001
        raise ErroFonte(f"SE ComprasNet: {e}") from e
    if r.status_code != 200:
        raise ErroFonte(f"SE ComprasNet: HTTP {r.status_code}")
    c = campos(r.text)
    cod, nome_orgao = _orgao(c, sigla)
    if not cod:
        raise ErroFonte(f"SE ComprasNet: órgão {sigla} não está no combo da tela")
    dados = _base(c)
    dados.update({f"{P}cmbAno": str(ano), f"{P}cmbOrgao": cod, f"{P}cmbSituacao": "",
                  f"{P}txtFiltro": FILTRO, "__EVENTTARGET": "",
                  f"{P}btnPesq": c.campos.get(f"{P}btnPesq", "Pesquisar")})
    pagina_html = _post(sessao, dados)
    total = total_da_busca(pagina_html, cod, ano)
    if total is None:
        raise ErroFonte(f"SE ComprasNet {sigla} {ano}: a tela não informou o total de atas")
    itens, lidas, pagina = [], 0, 1
    vistos = set()
    while lidas < total:
        atas = atas_da_pagina(pagina_html)
        if not atas:
            raise ErroFonte(f"SE ComprasNet {sigla} {ano}: página {pagina} sem atas ({lidas} de {total})")
        atual = pagina_html
        for ata in atas:
            if ata["ata"] in vistos:
                continue
            vistos.add(ata["ata"])
            d = _base(campos(atual))
            d["__EVENTTARGET"] = ata["alvo"]
            det_html = _post(sessao, d)
            det = detalhe(det_html)
            atual = det_html
            for it in det["itens"]:
                itens.append({**it, "ata": det["ata"] or ata["ata"], "orgao": det["orgao"] or nome_orgao,
                              "objeto": det["objeto"] or ata["objeto"], "modalidade": det["modalidade"],
                              "numero_licitacao": det["numero_licitacao"],
                              "data": det["vigencia_ini"] or ata["vigencia_ini"],
                              "vigencia_fim": det["vigencia_fim"] or ata["vigencia_fim"], "ano_item": ano})
            lidas += 1
        if lidas >= total:
            break
        pagina += 1
        if pagina > LIMITE_PAGINAS:
            raise ErroFonte(f"SE ComprasNet {sigla} {ano}: mais de {LIMITE_PAGINAS} páginas")
        alvo = alvo_da_pagina(atual, pagina)
        if not alvo:
            raise ErroFonte(f"SE ComprasNet {sigla} {ano}: sem link para a página {pagina} ({lidas} de {total})")
        d = _base(campos(atual))
        d["__EVENTTARGET"] = alvo
        pagina_html = _post(sessao, d)
    return itens, {"atas": lidas, "total": total}


def item_se(it: dict) -> dict:
    """Item do detalhe -> dicionário de dp_licitacao_itens (antes de classificar)."""
    forn = it.get("fornecedor_cnpj") or ""
    qtd = it.get("quantidade") or 0.0
    total = it.get("valor_total") or 0.0
    chave = hashlib.sha1(f"{it.get('ata')}|{forn}|{it.get('ordem')}|{it.get('descricao')}".encode("utf-8")).hexdigest()[:20]
    return {
        "uf": "SE", "fonte": "se_comprasnet", "chave": chave,
        "orgao": it.get("orgao") or "", "orgao_cnpj": "", "processo": it.get("ata") or "",
        "numero_licitacao": " ".join(x for x in (it.get("modalidade"), it.get("numero_licitacao")) if x),
        "modalidade": it.get("modalidade") or "", "registro_preco": 1, "numero_controle_pncp": "",
        "data": it.get("data") or "", "ano_mes": (it.get("data") or "")[:7], "ano_item": it.get("ano_item"),
        "descricao": it.get("descricao") or "", "unidade_medida": it.get("unidade_medida") or "",
        "quantidade": qtd, "valor_unit_estimado": 0.0,
        "valor_unit_homologado": round(total / qtd, 4) if qtd and total else 0.0,
        "valor_total_homologado": total,
        "fornecedor_cnpj": forn, "fornecedor_raiz": forn[:8] if forn else "",
        "fornecedor_nome": it.get("fornecedor_nome") or "",
    }


def coletar(sessao, hoje: date | None = None, inicio: int = 2025):
    """(itens, relatórios por ano) — todos os órgãos de saúde, de `inicio` até hoje."""
    hoje = hoje or date.today()
    sessao.headers.update({"Accept": "text/html,application/xhtml+xml"})   # página, não API
    itens, rels = [], []
    for ano in range(inicio, hoje.year + 1):
        rel = {"uf": "SE", "fonte": "se_comprasnet", "ano": ano, "completo": True,
               "lidos": 0, "declarados": 0, "gravados": 0, "detalhe": []}
        for sigla in ORGAOS:
            try:
                brutos, r = coletar_ano(sessao, ano, sigla)
            except ErroFonte as e:
                logger.warning("%s", e)
                rel["completo"] = False
                rel["detalhe"].append(str(e))
                continue
            rel["lidos"] += len(brutos)
            rel["declarados"] += len(brutos)
            rel["detalhe"].append(f"{sigla}: {r['atas']} atas")
            itens.extend(item_se(b) for b in brutos)
        rels.append(rel)
    return itens, rels
