"""Brasil — vencedor e preço pelos dados abertos do Compras.gov.br (espelho do PNCP).

API: https://dadosabertos.compras.gov.br/modulo-contratacoes/2_consultarItensContratacoes_PNCP_14133
Medido em 03/11/2026:
- é o PNCP de todas as esferas (não só o governo federal): Secretaria de Saúde
  de SP com 43.269 resultados de item em 2025; Estado do Ceará 14.964; RN 2.054;
- cada ITEM já vem com o resultado: codFornecedor, nomeFornecedor,
  quantidadeResultado, valorUnitarioResultado, valorTotalResultado,
  dataResultado, temResultado — uma consulta só, 500 itens por página;
- filtros: orgaoEntidadeCnpj, dataInclusaoPncpInicial/Final, codigoClasse
  (6505 = drogas e medicamentos do CATMAT);
- o estado que não lança o resultado no PNCP aparece vazio (PB: 1 resultado em
  2025) — por isso PB e SE continuam nos leitores estaduais;
- é lenta (10–30 s por página com o ano inteiro) e às vezes não responde.

Regras: só por clique, desde 01/01/2025, só item com vencedor. Por órgão e ano:
1. pergunta ANTES se o órgão lançou algum resultado no PNCP desde o início do
   ano (consulta de contagem, uma página de 10). Zero = pula em segundos, com o
   aviso "não lança resultado no PNCP" (ex.: SESACRE, 0 em 2025);
2. lê os itens MÊS A MÊS, SEM filtro no servidor, e separa aqui: material com
   vencedor, classe 6505/65xx ou SEM classe (o classificador de medicamento
   decide). Mudança de 09/11/2026, medida ao vivo:
   - itens recentes vêm com codigoClasse = null (HC-SP, junho/2026: 206 itens,
     nenhum com classe, entre eles PEMBROLIZUMABE) — o filtro codigoClasse=6505
     devolvia ZERO para SES-SP, HC-SP e SESAP-RN em 2026;
   - filtros no servidor (materialOuServico, temResultado) deixam a consulta
     lenta: SES-SP junho/2026 com filtro 185 s; sem filtro 2,5 s (14 páginas);
   - o ano inteiro sem filtro derruba a conexão (SESAPI, SESACRE: ConnectionError);
   - mês com mais de LIMITE_PAGINAS_MES páginas é dividido ao meio até caber.
Espera de até TIMEOUT s por página e no máximo 1 nova tentativa; órgãos em
paralelo (PARALELO). Total declarado × lido conferido: divergência ou fonte
calada é ErroFonte (ano incompleto), nunca zero. Correção de 03/11/2026, depois
de a coleta do Acre demorar demais.
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from .comum import ErroFonte, cnpj14

logger = logging.getLogger("oncoprod.dados_publicos.br_compras")

BASE = "https://dadosabertos.compras.gov.br/"
URL = BASE + "modulo-contratacoes/2_consultarItensContratacoes_PNCP_14133"
URL_RESULTADOS = BASE + "modulo-contratacoes/3_consultarResultadoItensContratacoes_PNCP_14133"
CLASSE_MEDICAMENTO = "6505"
POR_PAGINA = 500
#: 09/11/2026, 42 órgãos medidos: 1 mês sem filtro leva 2–15 s em geral, mas
#: chegou a 108 s (SESACRE, SESAU-AL, junho/2026, 0 itens). Folga para isso.
TIMEOUT = 180
LIMITE_PAGINAS = 400
LIMITE_PAGINAS_MES = 40
PARALELO = 3
ESPERA_LIMITE = 5.0
#: Atualização incremental: a partir da 2ª coleta COMPLETA, relê só a janela
#: [última - JANELA_DIAS, hoje]. A 1ª coleta começa em 2024 (item publicado em
#: 2024 e homologado em 2025 entra; o banco só guarda resultado de 2025+).
JANELA_DIAS = 90
INICIO_LEITURA = "2024-01-01"

#: Quem PUBLICA no PNCP as compras de saúde de cada estado (esfera estadual).
#: Fontes: órgãos do plano de compras (pca.ORGAOS) e publicadores estaduais
#: de edital de medicamento gravados em pncp_prospeccao × pncp_orgao_esfera
#: (03/11/2026). Centrais de compras (SEPLAG, SAD, SEA...) entram porque
#: compram para a Saúde; a classe/classificador separa o que é remédio.
ORGAOS: dict[str, list[tuple[str, str]]] = {
    # 19/11/2026 (AC, AL, PE): centrais de compras que compram medicamento e só
    # apareciam pela busca por molécula — PE 1.440 itens/281 moléculas, AL 778/243, AC 291/163.
    "AC": [("04034526000143", "SESACRE"), ("16958425000148", "SEICT-AC (central de licitação)")],
    "AL": [("12200259000165", "SESAU-AL"), ("12517793000108", "UNCISAL"),
           ("07424905000138", "AMGESP-AL (central de compras)")],
    "AM": [("00697295000105", "SES-AM"), ("34570820000130", "FCECON-AM"), ("63678320000115", "HEMOAM"),
           ("09472725000157", "CEMA-AM"), ("06168092000108", "FHAJ-AM"), ("21245455000147", "FHCFM-AM")],
    "AP": [("23086176000103", "SESA-AP"), ("50956623000100", "FUNDESA-AP"), ("01762561000190", "HEMOAP")],
    "BA": [("05816630000152", "Fundo Estadual de Saúde da BA"), ("13937032000160", "Estado da Bahia")],
    "CE": [("07954480000179", "Estado do Ceará")],
    "DF": [("00394700000108", "SES-DF")],
    "ES": [("27080605000196", "SESA-ES")],
    "GO": [("01409580000138", "Estado de Goiás")],
    "MA": [("02973240000106", "SES-MA"), ("15553806000184", "SEGEP-MA (central de compras)")],
    "MG": [("05461142000170", "SEPLAG-MG (central de compras)")],
    "MS": [("02955271000126", "SES-MS"), ("02940523000143", "SAD-MS (central de compras)")],
    "MT": [("57252971000146", "SES-MT")],
    "PA": [("05054929000117", "SESPA"), ("05837521000111", "HEMOPA")],
    "PE": [("10572048000390", "SES-PE"), ("10572048001523", "SES-PE (filial 1523)"),
           ("10572022000180", "SAD-PE (central de compras)"),
           ("11430018000140", "FES-PE"), ("10564953000136", "HEMOPE")],
    # 19/11/2026: a SEADPREV-PI (UASG 927161) faz o pregão centralizado do estado
    # — inclusive de medicamento; a SESAPI sozinha deixava o PI com ~0 vencedores.
    "PI": [("06553564000138", "SESAPI"), ("06553481000300", "SEADPREV-PI (central de compras)")],
    # 18/11/2026: FUNSAUDE publica edital de medicamento no PNCP (pncp_oportunidades: 30)
    "PR": [("08597121000174", "FUNSAUDE-PR")],
    "RJ": [("42498600000171", "Estado do Rio de Janeiro")],
    "RN": [("08241754000145", "SESAP-RN")],
    "RO": [("00733062000102", "FES-RO")],
    "RR": [("53212344000120", "SELC-RR (central de licitação)")],
    "RS": [("87958625000149", "SES-RS")],
    "SC": [("80673411000187", "FES-SC"), ("82951351000142", "SEA-SC (central de compras)")],
    "SP": [("46374500000194", "SES-SP"), ("60448040000122", "HCFMUSP"), ("24082016000159", "HC-SP")],
    "TO": [("25053117000164", "SES-TO")],
}


def _preparar(sessao):
    """Esta API: espera curta e no máximo 1 nova tentativa (o padrão do sistema é 3,
    e com página travada isso virava ~10 minutos)."""
    if hasattr(sessao, "mount"):
        from urllib3.util.retry import Retry
        from .comum import _adaptador_https
        sessao.mount(BASE, _adaptador_https(Retry(total=1, backoff_factor=2,
                                                  status_forcelist=(429, 500, 502, 503, 504),
                                                  allowed_methods=("GET",), raise_on_status=False)))


def _limite_de_taxa(r) -> bool:
    """429, ou a página HTML que o gateway às vezes devolve com 200 no lugar do JSON."""
    if r.status_code == 429:
        return True
    tipo = str((getattr(r, "headers", None) or {}).get("Content-Type", "")).lower()
    return r.status_code == 200 and "html" in tipo


def _espera(r) -> float:
    try:
        return min(float((getattr(r, "headers", None) or {}).get("Retry-After", ESPERA_LIMITE)), 30.0)
    except (TypeError, ValueError):
        return ESPERA_LIMITE


#: Queda de conexão: 08/11/2026 à noite a API derrubou várias conexões
#: (ConnectionError em SESAPI e SES-MA) e deixou PI e MA incompletos. Uma pausa
#: e mais uma tentativa resolvem a maioria; persistindo, fica incompleto.
ESPERA_QUEDA = 15.0


def _get(sessao, params: dict, url: str = URL) -> dict:
    caiu = esperou = False
    while True:
        try:
            r = sessao.get(url, params=params, timeout=TIMEOUT)
        except Exception as e:  # noqa: BLE001
            if not caiu:
                caiu = True
                time.sleep(ESPERA_QUEDA)
                continue
            raise ErroFonte(f"Compras.gov.br não respondeu ({params.get('orgaoEntidadeCnpj')}): {type(e).__name__}") from e
        if _limite_de_taxa(r) and not esperou:
            esperou = True
            time.sleep(_espera(r))          # respeita o servidor e tenta UMA vez mais
            continue
        break
    if _limite_de_taxa(r):
        raise ErroFonte(f"Compras.gov.br {params.get('orgaoEntidadeCnpj')}: limite de requisições (tente mais tarde)")
    if r.status_code != 200:
        # 13/11/2026: o motivo do servidor entra na mensagem. Os HTTP 400 de
        # 08-09/11 (HC-SP 24082016000159, 08241754000145) ficaram no log só
        # como "HTTP 400" — não dava para saber qual filtro a API recusou.
        try:
            motivo = " ".join(str(getattr(r, "text", "") or "").split())[:160]
        except Exception:  # noqa: BLE001
            motivo = ""
        raise ErroFonte(f"Compras.gov.br {params.get('orgaoEntidadeCnpj')}: HTTP {r.status_code}"
                        + (f" — {motivo}" if motivo else ""))
    try:
        j = r.json()
    except ValueError as e:
        raise ErroFonte("Compras.gov.br: resposta não é JSON") from e
    if not isinstance(j.get("resultado"), list):
        raise ErroFonte("Compras.gov.br: resposta sem 'resultado'")
    return j


def _todas(sessao, base: dict, limite: int = LIMITE_PAGINAS, avisar=None, rotulo: str = "",
           erro=ErroFonte) -> list:
    linhas, pagina, total, paginas = [], 1, None, 1
    while pagina <= paginas:
        j = _get(sessao, {**base, "tamanhoPagina": POR_PAGINA, "pagina": pagina})
        total = int(j.get("totalRegistros") or 0)
        paginas = int(j.get("totalPaginas") or 0)
        if paginas > limite:
            raise erro(f"Compras.gov.br {base.get('orgaoEntidadeCnpj')}: {paginas} páginas (limite {limite})")
        linhas.extend(j["resultado"])
        if avisar and paginas > 1:
            avisar(f"{rotulo} · página {pagina} de {paginas}")
        pagina += 1
    if total is not None and len(linhas) != total:
        raise ErroFonte(f"Compras.gov.br {base.get('orgaoEntidadeCnpj')}: {len(linhas)} de {total} itens declarados")
    return linhas


def _total(sessao, base: dict, url: str = URL) -> int:
    return int(_get(sessao, {**base, "tamanhoPagina": 10, "pagina": 1}, url).get("totalRegistros") or 0)


#: A API recusa período maior que 365 dias: HTTP 400 "Período inicial e final
#: maior que 365 dias" (medido 08/11/2026 — derrubou a coleta 2025 do RN).
PERIODO_MAXIMO = 365


def resultados_desde(sessao, cnpj: str, desde: str, hoje: date) -> int:
    """Quantos resultados de item o órgão lançou no PNCP de `desde` até hoje.
    Consulta em fatias de até 365 dias (mais recente primeiro) e para na
    primeira que tiver resultado — a pergunta é "lança ou não lança"."""
    ini = date.fromisoformat(desde[:10])
    fim = hoje
    total = 0
    while fim >= ini:
        comeco = max(ini, fim - timedelta(days=PERIODO_MAXIMO - 1))
        total += _total(sessao, {"orgaoEntidadeCnpj": cnpj, "dataResultadoPncpInicial": comeco.isoformat(),
                                 "dataResultadoPncpFinal": fim.isoformat()}, URL_RESULTADOS)
        if total:
            return total
        fim = comeco - timedelta(days=1)
    return total


def item_br(x: dict, uf: str, orgao: str, ano: int) -> dict:
    forn = str(x.get("codFornecedor") or "")
    cnpj = cnpj14(forn) if len("".join(c for c in forn if c.isdigit())) >= 12 else ""   # CPF não é guardado
    desc = max((str(x.get("descricaodetalhada") or ""), str(x.get("descricaoResumida") or "")), key=len)
    qtd = float(x.get("quantidadeResultado") or x.get("quantidade") or 0)
    unit = float(x.get("valorUnitarioResultado") or 0)
    data = str(x.get("dataResultado") or "")[:10]
    unidade = str(x.get("unidadeOrgaoCodigoUnidade") or "")
    return {
        "uf": uf, "fonte": "compras_gov", "chave": f"cg{x.get('idCompraItem')}",
        "orgao": f"{orgao} · UASG {unidade}" if unidade else orgao,
        "orgao_cnpj": str(x.get("orgaoEntidadeCnpj") or ""),
        "processo": str(x.get("numeroControlePNCPCompra") or ""),
        "numero_licitacao": str(x.get("numeroControlePNCPCompra") or ""),
        "modalidade": str(x.get("criterioJulgamentoNome") or ""), "registro_preco": 0,
        "numero_controle_pncp": str(x.get("numeroControlePNCPCompra") or ""),
        "data": data, "ano_mes": data[:7], "ano_item": ano,
        "descricao": " ".join(desc.split()), "unidade_medida": str(x.get("unidadeMedida") or ""),
        "quantidade": qtd, "valor_unit_estimado": float(x.get("valorUnitarioEstimado") or 0),
        "valor_unit_homologado": unit,
        "valor_total_homologado": float(x.get("valorTotalResultado") or 0) or (round(qtd * unit, 2) if qtd and unit else 0.0),
        "fornecedor_cnpj": cnpj, "fornecedor_raiz": cnpj[:8] if cnpj else "",
        "fornecedor_nome": str(x.get("nomeFornecedor") or ""),
        "_classe": str(x.get("codigoClasse") or ""),
        "_pdm": str(x.get("nomePdm") or ""),
    }


def _e_candidato(x: dict) -> bool:
    """Leitura sem filtro de classe: pula o que o catálogo diz que NÃO é da família 65xx
    (material de saúde/medicamento); sem classe, quem decide é o classificador."""
    c = str(x.get("codigoClasse") or "")
    return not c or c.startswith("65")


#: Data em que o órgão entrou no mapa (19/11/2026). Órgão incluído DEPOIS da
#: última leitura completa da UF é lido desde o início — a leitura incremental
#: só pegaria os últimos JANELA_DIAS dele. Órgão sem data: está desde o começo.
INCLUIDO_EM: dict[str, str] = {"06553481000300": "2026-11-19", "10572022000180": "2026-11-19",
                                "07424905000138": "2026-11-19", "16958425000148": "2026-11-19"}


def _ultima_do_orgao(cnpj: str, ultima: str) -> str:
    """`ultima` da UF, ou "" (leitura desde o início) se o órgão entrou depois dela."""
    entrou = INCLUIDO_EM.get(cnpj, "")
    # ">" e não ">=" (20/11/2026): incluído e lido inteiro no MESMO dia já está
    # lido — com ">=" a leitura completa (2 h com a API lenta) se repetia no dia seguinte.
    return "" if (ultima and entrou and entrou > ultima[:10]) else ultima


def janelas(hoje: date, inicio: int, ultima: str = "") -> list[tuple[str, str, int]]:
    """[(início, fim, ano do relatório)] por ano-calendário. Sem `ultima`: desde
    INICIO_LEITURA. Com `ultima` (data da última coleta completa): só os últimos
    JANELA_DIAS antes dela até hoje."""
    ini = INICIO_LEITURA
    if ultima:
        try:
            ini = max(ini, (date.fromisoformat(ultima[:10]) - timedelta(days=JANELA_DIAS)).isoformat())
        except ValueError:
            pass
    out, a = [], int(ini[:4])
    while a <= hoje.year:
        i = max(ini, f"{a}-01-01")
        f = min(f"{a}-12-31", hoje.isoformat())
        if i <= f:
            out.append((i, f, max(a, inicio)))
        a += 1
    return out


def _meses(ini: str, fim: str) -> list[tuple[str, str]]:
    """[(início, fim)] mês a mês dentro de [ini, fim]."""
    out = []
    a = date.fromisoformat(ini[:10])
    z = date.fromisoformat(fim[:10])
    while a <= z:
        prox = (a.replace(day=1) + timedelta(days=32)).replace(day=1)
        out.append((a.isoformat(), min(z, prox - timedelta(days=1)).isoformat()))
        a = prox
    return out


class PaginasDemais(ErroFonte):
    pass


def _ler_periodo(sessao, cnpj: str, ini: str, fim: str, avisar, rotulo: str) -> list:
    """Todos os itens incluídos no período; se passar de LIMITE_PAGINAS_MES
    páginas, divide o período ao meio (até 1 dia)."""
    base = {"orgaoEntidadeCnpj": cnpj, "dataInclusaoPncpInicial": ini, "dataInclusaoPncpFinal": fim}
    try:
        return _todas(sessao, base, limite=LIMITE_PAGINAS_MES, avisar=avisar, rotulo=f"{rotulo} · {ini[:7]}",
                      erro=PaginasDemais)
    except PaginasDemais:
        a, z = date.fromisoformat(ini), date.fromisoformat(fim)
        if a >= z:
            raise
        meio = a + (z - a) // 2
        return (_ler_periodo(sessao, cnpj, ini, meio.isoformat(), avisar, rotulo)
                + _ler_periodo(sessao, cnpj, (meio + timedelta(days=1)).isoformat(), fim, avisar, rotulo))


def _e_medicamento_candidato(x: dict) -> bool:
    """Material com vencedor; classe da família 65xx ou sem classe (o
    classificador de medicamento decide depois)."""
    if not x.get("temResultado"):
        return False
    if str(x.get("materialOuServico") or "M").upper().startswith("S"):
        return False
    return _e_candidato(x)


def _orgao_ano(sessao, uf, cnpj, nome, janela, hoje, avisar, inicio: int = 2025):
    """(itens, linha de detalhe) de um órgão numa janela. ErroFonte sobe."""
    ini, fim, ano = janela
    rotulo = f"{nome} · {ini[:4]}"          # as janelas são por ano-calendário
    avisar(f"{rotulo} · conferindo se há resultado no PNCP")
    if resultados_desde(sessao, cnpj, max(ini, f"{inicio}-01-01"), hoje) == 0:
        return [], f"{nome}: não lança resultado no PNCP desde {max(ini, f'{inicio}-01-01')[:7]}"
    lidos, com = 0, []
    for a, z in _meses(ini, fim):
        avisar(f"{rotulo} · {a[:7]}")
        brutos = _ler_periodo(sessao, cnpj, a, z, avisar, nome)
        lidos += len(brutos)
        com += [x for x in brutos if _e_medicamento_candidato(x)]
    saida = []
    for x in com:
        it = item_br(x, uf, nome, ano)
        if it["data"][:4].isdigit() and int(it["data"][:4]) >= inicio:
            it["ano_item"] = int(it["data"][:4])       # o relatório conta pelo ano do resultado
        saida.append(it)
    sem_classe = sum(1 for x in com if not x.get("codigoClasse"))
    return saida, (f"{nome}: {len(com)} itens de material com vencedor ({sem_classe} sem classe no catálogo) "
                   f"de {lidos} lidos, mês a mês, {ini} a {fim}")


def coletar(sessao, uf: str, hoje: date | None = None, inicio: int = 2025, progresso=None, ultima: str = ""):
    """(itens, relatórios por ano) de um estado. `progresso(texto)` recebe o andamento.
    `ultima`: data da última coleta completa (atualização incremental)."""
    uf = uf.upper()
    hoje = hoje or date.today()
    avisar = progresso or (lambda _t: None)
    _preparar(sessao)
    orgaos = ORGAOS.get(uf) or []
    jans = janelas(hoje, inicio, ultima)
    jans_org = {cnpj: janelas(hoje, inicio, _ultima_do_orgao(cnpj, ultima)) for cnpj, _n in orgaos}
    anos = sorted({j[2] for js in [jans, *jans_org.values()] for j in js}) or [hoje.year]
    rels = {a: {"uf": uf, "fonte": "compras_gov", "ano": a, "completo": True, "lidos": 0,
                "declarados": 0, "gravados": 0, "detalhe": []} for a in anos}
    if not orgaos:
        for r in rels.values():
            r["completo"] = False
            r["detalhe"].append("sem órgão publicador mapeado para este estado")
        return [], list(rels.values())
    tarefas = [(cnpj, nome, jan) for cnpj, nome in orgaos for jan in jans_org[cnpj]]
    if ultima:
        for r in rels.values():
            r["detalhe"].append(f"incremental: desde {jans[0][0]}")

    def rodar(t):
        cnpj, nome, jan = t
        try:
            return t, _orgao_ano(sessao, uf, cnpj, nome, jan, hoje, avisar, inicio), None
        except ErroFonte as e:
            logger.warning("%s", e)
            return t, None, e

    with ThreadPoolExecutor(max_workers=min(PARALELO, len(tarefas))) as ex:
        saidas = list(ex.map(rodar, tarefas))
    itens = []
    for (cnpj, nome, jan), ok, erro in saidas:          # ordem estável: a das tarefas
        rel = rels[jan[2]]
        if erro is not None:
            rel["completo"] = False
            rel["detalhe"].append(f"{nome}: {erro}")
            continue
        lidos, detalhe = ok
        for it in lidos:
            r = rels.get(it["ano_item"], rel)
            r["lidos"] += 1
            r["declarados"] += 1
        rel["detalhe"].append(detalhe)
        itens.extend(lidos)
    return itens, list(rels.values())
