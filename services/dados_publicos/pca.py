"""Plano de Contratações Anual (PCA) — o que os órgãos AINDA vão comprar.

Fonte: PNCP, API por órgão (pncp.gov.br/api/pncp/v1). É a única base com
antecedência: quantidade, valor estimado e a data em que o órgão pretende
comprar, publicados antes do edital.

    /orgaos/{cnpj}/pca/{ano}/consolidado            cabeçalho: valor e nº de itens
    /orgaos/{cnpj}/pca/{ano}/consolidado/unidades   unidades (sequencialPca)
    /orgaos/{cnpj}/pca/{ano}/{seq}/itens            itens de uma unidade

O que este adaptador sabe (medido em 27/10/2026):
- `consolidado/unidades` devolve 10 unidades por página, ignore o
  `tamanhoPagina`. A SES-PB tem 40 unidades; quem esperava 50 por página lia
  só as 10 primeiras e perdia o plano central (era o defeito do pca_service).
- Página de unidades depois da última volta 404 "CNPJ do Órgão/Entidade
  inválido." — a mesma mensagem de CNPJ errado. Por isso a existência do plano
  e o total de itens vêm do `consolidado`, e a coleta só é completa quando a
  soma dos itens lidos bate com o que o consolidado declara.
- Sem plano no ano: `consolidado` 404 "Nenhum Plano de Contratações Anual…".
- Itens depois da última página: 204 sem corpo.
- A consulta nacional (/api/consulta/v1/pca/ por classificação) leva ~30 s
  para 20 itens e dá 500 com 50: não serve para coleta.
- Granularidade varia: AM, MA, SC, RN e PE publicam molécula a molécula; a
  SES-PB publica medicamento numa linha só ("MATERIAL FARMACOLOGICO", R$ 757 mi
  em 2026), MT e RO também agregam — dá o orçamento, não a molécula.
- Há erro de digitação grosseiro: no plano 2026 do MA, sacarato de hidróxido
  de ferro tem quantidade 78.400 e preço unitário R$ 78.400 (R$ 6,1 bi). A
  consulta separa esses itens (consultas.item_suspeito) em vez de somá-los.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from .classificacao import exame_ou_servico
from .comum import ErroFonte, TIMEOUT, norm, so_digitos

logger = logging.getLogger("oncoprod.dados_publicos.pca")

BASE = "https://pncp.gov.br/api/pncp/v1"
ITENS_POR_PAGINA = 500
MAX_PAGINAS = 200

#: Órgãos com PCA 2026 publicado no PNCP, conferidos em 28/10/2026: busca
#: dos órgãos estaduais que publicaram edital de medicamento em cada UF
#: (311) e teste do plano de cada um (154 têm). Ficaram os de saúde e os
#: estados que publicam um plano único. Filiais entram só acima de ~R$ 20 mi.
#: Sem plano de saúde 2026 no PNCP até essa data: BA, DF, ES, MG, PI, PR, RR,
#: RS, SE (as Secretarias de Saúde publicam edital, mas não o plano).
ORGAOS = [
    # Secretarias/Fundos de Saúde e órgãos de saúde com plano publicado
    {"cnpj": "04034526000143", "uf": "AC", "sigla": "SESACRE"},
    {"cnpj": "12200259000165", "uf": "AL", "sigla": "SESAU-AL"},
    {"cnpj": "12517793000108", "uf": "AL", "sigla": "UNCISAL"},
    {"cnpj": "23086176000103", "uf": "AP", "sigla": "SESA-AP"},
    {"cnpj": "50956623000100", "uf": "AP", "sigla": "FUNDESA-AP"},
    {"cnpj": "01762561000190", "uf": "AP", "sigla": "HEMOAP"},
    {"cnpj": "09472725000157", "uf": "AM", "sigla": "CEMA-AM"},
    {"cnpj": "00697295000105", "uf": "AM", "sigla": "SES-AM"},
    {"cnpj": "00697295009234", "uf": "AM", "sigla": "SES-AM (filial 9234)"},
    {"cnpj": "00697295007371", "uf": "AM", "sigla": "SES-AM (filial 7371)"},
    {"cnpj": "00697295000792", "uf": "AM", "sigla": "SES-AM (filial 0792)"},
    {"cnpj": "00697295007703", "uf": "AM", "sigla": "SES-AM (filial 7703)"},
    {"cnpj": "34570820000130", "uf": "AM", "sigla": "FCECON-AM"},
    {"cnpj": "63678320000115", "uf": "AM", "sigla": "HEMOAM"},
    {"cnpj": "06168092000108", "uf": "AM", "sigla": "FHAJ-AM"},
    {"cnpj": "21245455000147", "uf": "AM", "sigla": "FHCFM-AM"},
    {"cnpj": "02973240000106", "uf": "MA", "sigla": "SES-MA"},
    {"cnpj": "57252971000146", "uf": "MT", "sigla": "SES-MT"},
    {"cnpj": "02955271000126", "uf": "MS", "sigla": "SES-MS"},
    {"cnpj": "05837521000111", "uf": "PA", "sigla": "HEMOPA"},
    {"cnpj": "08778268000160", "uf": "PB", "sigla": "SES-PB"},
    {"cnpj": "11430018000140", "uf": "PE", "sigla": "FES-PE"},
    {"cnpj": "10572048000390", "uf": "PE", "sigla": "SES-PE"},
    {"cnpj": "10564953000136", "uf": "PE", "sigla": "HEMOPE"},
    {"cnpj": "08241754000145", "uf": "RN", "sigla": "SESAP-RN"},
    {"cnpj": "08241754011007", "uf": "RN", "sigla": "SESAP-RN (filial 1100)"},
    {"cnpj": "08241754010299", "uf": "RN", "sigla": "SESAP-RN (filial 1029)"},
    {"cnpj": "08241754010108", "uf": "RN", "sigla": "SESAP-RN (filial 1010)"},
    {"cnpj": "08241754010965", "uf": "RN", "sigla": "SESAP-RN (filial 1096)"},
    {"cnpj": "08241754010450", "uf": "RN", "sigla": "SESAP-RN (filial 1045)"},
    {"cnpj": "08241754010701", "uf": "RN", "sigla": "SESAP-RN (filial 1070)"},
    {"cnpj": "00733062000102", "uf": "RO", "sigla": "FES-RO"},
    {"cnpj": "80673411000187", "uf": "SC", "sigla": "FES-SC"},
    {"cnpj": "46374500000194", "uf": "SP", "sigla": "SES-SP"},
    {"cnpj": "60448040000122", "uf": "SP", "sigla": "HCFMUSP"},
    {"cnpj": "24082016000159", "uf": "SP", "sigla": "HC-SP (24082016)"},
    {"cnpj": "25053117000164", "uf": "TO", "sigla": "SES-TO"},
    # Estados que publicam UM plano para todo o governo (CE: 208 mil itens em
    # 590 unidades): só as unidades de saúde são lidas (`so_saude`). Medido:
    # CE 10 unidades/8,5 mil itens; GO a SES/1 unidade/2,6 mil; RJ SES, Fundação
    # Saúde e HUPE/9,4 mil. MG e PI têm plano único, mas sem unidade de saúde.
    # CE: fonte PARCIAL no PNCP (evidência de 29/10/2026 16h, painel oficial
    # Power BI): o PCA 2027 da SESA tem 1.884 itens no PNCP contra 5.903 linhas
    # no painel; 12 de 15 moléculas do risco estão planejadas no painel
    # (DABIGRATANA, LENALIDOMIDA, TRASTUZUMABE DERUXTECANA, RIVASTIGMINA,
    # CARBOXIMALTOSE FÉRRICA, PONATINIBE, PEGASPARGASE, PRASUGREL,
    # PROGESTERONA, VILANTEROL, TOXINA BOTULÍNICA A, MIGALASTATE); só
    # NUSINERSENA, ISAVUCONAZÔNIO e VALERATO DE ESTRADIOL não apareceram.
    # "completo=1" no PNCP só significa itens lidos = declarados pelo PNCP.
    # Até o item G trazer a fonte principal, este plano NUNCA gera risco.
    {"cnpj": "07954480000179", "uf": "CE", "sigla": "Estado do Ceará", "so_saude": True,
     "fonte_parcial": True,
     "fonte_parcial_motivo": "PNCP 2027/SESA 1.884 itens × painel oficial 5.903 linhas; "
                             "12 de 15 moléculas do risco estão no painel (29/10/2026)"},
    {"cnpj": "01409580000138", "uf": "GO", "sigla": "Estado de Goiás", "so_saude": True},
    {"cnpj": "42498600000171", "uf": "RJ", "sigla": "Estado do Rio de Janeiro", "so_saude": True},
    {"cnpj": "00394544000185", "uf": "BR", "sigla": "MS"},
    # 18/11/2026 — cobertura nacional (decisão do Luiz): as UFs que em 28/10/2026
    # não tinham plano de saúde no PNCP entram assim mesmo. Sem plano, a fonte
    # responde "não há plano" e a coleta registra isso (completo, sem itens);
    # quando o órgão publicar, entra sozinho. CNPJs = os que publicam edital de
    # medicamento no PNCP (pncp_oportunidades, 18/11/2026).
    # PR: o FUNSAUDE publica edital de medicamento no PNCP; o plano, a conferir.
    {"cnpj": "08597121000174", "uf": "PR", "sigla": "FUNSAUDE-PR"},
    {"cnpj": "05816630000152", "uf": "BA", "sigla": "FES-BA"},
    {"cnpj": "13937032000160", "uf": "BA", "sigla": "Estado da Bahia", "so_saude": True},
    {"cnpj": "00394700000108", "uf": "DF", "sigla": "SES-DF"},
    {"cnpj": "27080605000196", "uf": "ES", "sigla": "SESA-ES"},
    {"cnpj": "05461142000170", "uf": "MG", "sigla": "SEPLAG-MG", "so_saude": True},
    {"cnpj": "06553564000138", "uf": "PI", "sigla": "SESAPI"},
    {"cnpj": "53212344000120", "uf": "RR", "sigla": "SELC-RR", "so_saude": True},
    {"cnpj": "87958625000149", "uf": "RS", "sigla": "SES-RS"},
    {"cnpj": "04384829000196", "uf": "SE", "sigla": "FES-SE"},
]


#: Unidade de saúde dentro do plano único de um estado.
#: HOSP cobre a abreviação "HOSP." do CE (HOSP. GERAL POLICIA MILITAR) e
#: PENITENCI a Secretaria da Administração Penitenciária, que compra remédio
#: (medido no painel oficial do CE em 29/10/2026). `norm` tira o ponto.
UNIDADE_SAUDE = re.compile(r"SAUDE|SESA|HOSPITAL|\bHOSP\b|PENITENCI|HEMO|FARMAC|MATERNIDADE|CANCER|ONCOLOG|"
                           r"FUNDO ESTADUAL DE S|FHEMIG|FUNED|LACEN|POLICLINICA|UPA\b")


@dataclass
class ItemPca:
    cnpj: str
    uf: str
    orgao: str
    ano: int
    sequencial: int
    unidade: str
    numero_item: int
    descricao: str
    classificacao_cod: str
    classificacao_nome: str
    categoria: str
    unidade_fornecimento: str
    quantidade: float
    valor_unitario: float
    valor_total: float
    data_desejada: str
    atualizado_fonte: str
    #: Código do item / PDM no CATMAT (JSON bruto do PNCP). Guardados desde
    #: 28/10/2026 para a classificação em camadas do Ponto 7.
    codigo_item: str = ""
    pdm_codigo: str = ""
    #: Origem do texto quando `descricao` veio de `classificacaoSuperiorNome`
    #: (CE): "descricao_de_classificacao_superior". Vazio no caso normal.
    descricao_origem: str = ""


@dataclass
class UnidadePca:
    cnpj: str
    ano: int
    sequencial: int
    nome: str
    quantidade_fonte: int
    valor_fonte: float
    itens_lidos: int = 0
    #: `codigoUnidade` do PNCP (ex.: 240001 da SESA-CE), que NÃO é o
    #: `sequencialPca`; guardado para a conferência achar a unidade certa.
    codigo_unidade: str = ""

    @property
    def completa(self) -> bool:
        return self.itens_lidos == self.quantidade_fonte

    @property
    def possivel_corte(self) -> bool:
        """1.000 itens é o corte de publicação medido no CE 2026."""
        return self.quantidade_fonte == 1000


@dataclass
class RelatorioPca:
    cnpj: str
    uf: str
    ano: int
    existe: bool = False
    completo: bool = False
    orgao: str = ""
    valor_fonte: float = 0.0
    quantidade_fonte: int = 0
    itens_lidos: int = 0
    atualizado_fonte: str = ""
    detalhe: list = field(default_factory=list)
    #: Avisos que não são erro de leitura: hoje, "possível corte na
    #: publicação" (unidade com 1.000 itens no PNCP do CE). Plano com aviso
    #: NUNCA é completo.
    avisos: list = field(default_factory=list)


def _num(v) -> float:
    try:
        return float(v) if v not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _msg(r) -> str:
    try:
        return str((r.json() or {}).get("message") or "")
    except ValueError:
        return ""


def _get(sessao, caminho: str, **params):
    try:
        return sessao.get(BASE + caminho, params=params or None, timeout=TIMEOUT)
    except Exception as e:  # noqa: BLE001
        raise ErroFonte(f"PNCP {caminho}: {e}") from e


def _json(r, caminho):
    try:
        return r.json()
    except ValueError as e:
        raise ErroFonte(f"PNCP {caminho}: resposta não é JSON") from e


def consolidado(sessao, cnpj: str, ano: int):
    """Cabeçalho do plano ou None quando o órgão não tem plano no ano."""
    c = f"/orgaos/{cnpj}/pca/{ano}/consolidado"
    r = _get(sessao, c)
    if r.status_code == 404 and "Nenhum Plano" in _msg(r):
        return None
    if r.status_code != 200:
        raise ErroFonte(f"PNCP {c}: HTTP {r.status_code} {_msg(r)[:80]}")
    j = _json(r, c)
    if not isinstance(j, dict):
        raise ErroFonte(f"PNCP {c}: cabeçalho inesperado")
    return j


def unidades(sessao, cnpj: str, ano: int, esperado: int) -> list:
    """Todas as unidades do plano. Para quando a soma de itens declarada pelas
    unidades chega ao total do consolidado, ou quando a fonte diz que acabou
    (404 depois da 1ª página)."""
    c = f"/orgaos/{cnpj}/pca/{ano}/consolidado/unidades"
    out, vistos = [], set()
    for pagina in range(1, MAX_PAGINAS + 1):
        r = _get(sessao, c, pagina=pagina)
        if r.status_code in (204, 404) and pagina > 1:
            break
        if r.status_code != 200:
            raise ErroFonte(f"PNCP {c} p{pagina}: HTTP {r.status_code} {_msg(r)[:80]}")
        lote = _json(r, c)
        if not isinstance(lote, list) or not lote:
            break
        novos = [u for u in lote if u.get("sequencialPca") not in vistos]
        if not novos:          # fonte repetiu a página: não insistir
            break
        for u in novos:
            vistos.add(u.get("sequencialPca"))
            out.append(UnidadePca(cnpj=cnpj, ano=ano, sequencial=int(u.get("sequencialPca")),
                                  nome=str(u.get("nomeUnidade") or "").strip(),
                                  quantidade_fonte=int(u.get("quantidade") or 0),
                                  valor_fonte=_num(u.get("valorTotal")),
                                  codigo_unidade=str(u.get("codigoUnidade") or "").strip()))
        if sum(u.quantidade_fonte for u in out) >= esperado:
            break
    return out


def itens_da_unidade(sessao, cnpj: str, ano: int, seq: int) -> list:
    c = f"/orgaos/{cnpj}/pca/{ano}/{seq}/itens"
    out = []
    for pagina in range(1, MAX_PAGINAS + 1):
        r = _get(sessao, c, pagina=pagina, tamanhoPagina=ITENS_POR_PAGINA)
        if r.status_code == 204:
            break
        if r.status_code != 200:
            raise ErroFonte(f"PNCP {c} p{pagina}: HTTP {r.status_code} {_msg(r)[:80]}")
        lote = _json(r, c)
        if isinstance(lote, dict):
            lote = lote.get("data") or lote.get("itens") or []
        if not lote:
            break
        out.extend(lote)
        if len(lote) < ITENS_POR_PAGINA:
            break
    return out


def item_de(j: dict, org: dict, orgao: str, ano: int, seq: int) -> ItemPca:
    descricao = " ".join(str(j.get("descricao") or "").split())
    classificacao_nome = " ".join(str(j.get("classificacaoSuperiorNome") or "").split())
    origem = ""
    if not descricao and classificacao_nome:
        # No CE o `descricao` vem NULO em todos os itens e o nome do produto
        # está em `classificacaoSuperiorNome` (ex.: "RITUXIMABE, 10MG/ML...").
        # Ele é DESCRIÇÃO, não classe: se ficasse também em
        # `classificacao_nome`, as regras de classe excluiriam itens válidos
        # (anestésico odontológico LIDOCAÍNA em tubete, 6ª pré-conferência).
        descricao = classificacao_nome
        classificacao_nome = ""
        origem = "descricao_de_classificacao_superior"
    return ItemPca(
        cnpj=org["cnpj"], uf=org["uf"], orgao=orgao, ano=ano, sequencial=seq,
        unidade=str(j.get("nomeUnidade") or "").strip(),
        numero_item=int(j.get("numeroItem") or 0),
        descricao=descricao,
        classificacao_cod=str(j.get("classificacaoSuperiorCodigo") or "").strip(),
        classificacao_nome=classificacao_nome,
        categoria=str(j.get("categoriaItemPcaNome") or "").strip(),
        unidade_fornecimento=str(j.get("unidadeFornecimento") or "").strip(),
        quantidade=_num(j.get("quantidade")),
        valor_unitario=_num(j.get("valorUnitario")),
        valor_total=_num(j.get("valorTotal")),
        data_desejada=str(j.get("dataDesejada") or "")[:10],
        atualizado_fonte=str(j.get("dataAtualizacao") or "")[:19],
        codigo_item=str(j.get("codigoItem") or "").strip(),
        pdm_codigo=str(j.get("pdmCodigo") or "").strip(),
        descricao_origem=origem,
    )


def eh_medicamento_pca(item: ItemPca, moleculas=()) -> bool:
    """Item de medicamento? Cada órgão classifica de um jeito (medido em
    27/10/2026), então valem, nesta ordem:
    - molécula da carteira na descrição;
    - classe CATMAT 6505 ("DROGAS E MEDICAMENTOS");
    - classificação com MEDICAMENTO/FARMAC no nome (SC "Medicamentos; …",
      AM "MATERIAL FARMACOLÓGICO", MT "MEDICAMENTOS - ALTO CUSTO");
    - descrição de remédio: "Dosagem:", "forma farmacêutica", "princípio
      ativo", ou forma + dose ("comprimido … 50 mg").
    Não vale o prefixo 65 sozinho: no MA as classes 65xx incluem pinça e porta-
    agulha, e no PE o grupo 65 mistura remédio com luva e seringa. E o MA
    classifica remédio como "ANTINEOPLASICOS", "OUTROS PRODUTOS TERAPEUTICOS"…
    — por isso a descrição decide."""
    if exame_ou_servico(item.descricao, item.categoria, item.unidade_fornecimento):
        return False
    if moleculas:
        return True
    if item.classificacao_cod == "6505":
        return True
    nome = norm(item.classificacao_nome)
    if "MEDICAMENT" in nome or "FARMAC" in nome:
        return True
    if _NAO_REMEDIO.search(nome):
        return False
    d = norm(item.descricao)
    return bool(_FORTE.search(d) or (_FORMA.search(d) and _DOSE.search(d)))


_FORTE = re.compile(r"\bDOSAGEM\s*:|FORMA FARMACEUTICA|CONCENTRACAO/DOSAGEM|PRINCIPIO ATIVO")
_FORMA = re.compile(r"COMPRIMID|CAPSULA|INJETAVEL|LIOFILIZADO|SOLUCAO ORAL|DRAGEA|SUSPENSAO ORAL|"
                    r"SOLUCAO PARA INALACAO|POMADA|\bCREME\b")
_VETO_DESC = re.compile(
    r"^\W*(REALIZACAO|CONTRATACAO|LOCACAO|SERVICO|PRESTACAO|EXAME|MANUTENCAO|PAINEL|"
    r"CONFECCAO|INSTALACAO|ASSINATURA|AQUISICAO DE EQUIPAMENTO)\b")


def veto_servico(descricao: str, categoria: str = "") -> bool:
    """Item que é serviço, não compra de remédio, mesmo citando uma molécula:
    'REALIZAÇÃO do procedimento de hormonioterapia…', 'PAINEL … estrutura
    externa' (medido no plano da SES-PB 2026). Categoria 'Serviço' do PNCP ou
    descrição que começa com o verbo do serviço."""
    return norm(categoria).startswith(("SERVIC", "OBRA")) or bool(_VETO_DESC.match(norm(descricao)))


#: Classes onde "princípio ativo" e "forma farmacêutica" aparecem em
#: saneante e material odontológico (RN e AM, 2026).
_NAO_REMEDIO = re.compile(r"PESTICID|DESINFET|SANEANT|LIMPEZA|ODONTOLOG|QUIMICO")
_DOSE = re.compile(r"\d\s?(MG|MCG|UI)\b|MG/ML|UI/ML")


def coletar_orgao(sessao, org: dict, ano: int):
    """(itens, unidades, relatório) do plano de um órgão num ano.

    Uma unidade que falhar entra incompleta e a coleta segue; o relatório só é
    completo quando todas as unidades bateram com o total declarado."""
    cnpj = so_digitos(org["cnpj"])
    rel = RelatorioPca(cnpj=cnpj, uf=org["uf"], ano=ano)
    try:
        cab = consolidado(sessao, cnpj, ano)
    except ErroFonte as e:
        rel.detalhe.append(str(e))
        return [], [], rel
    if cab is None:
        rel.completo = True          # a fonte disse explicitamente: não há plano
        return [], [], rel
    rel.existe = True
    rel.orgao = str(cab.get("razaoSocial") or org.get("sigla") or "").strip()
    rel.valor_fonte = _num(cab.get("valorTotal"))
    rel.quantidade_fonte = int(cab.get("quantidade") or 0)
    rel.atualizado_fonte = str(cab.get("dataAtualizacao") or "")[:19]
    try:
        uns = unidades(sessao, cnpj, ano, rel.quantidade_fonte)
    except ErroFonte as e:
        rel.detalhe.append(str(e))
        return [], [], rel
    declarado_total = sum(u.quantidade_fonte for u in uns)
    if org.get("so_saude"):
        uns = [u for u in uns if UNIDADE_SAUDE.search(norm(u.nome))]
    itens = []
    for u in uns:
        try:
            brutos = itens_da_unidade(sessao, cnpj, ano, u.sequencial)
        except ErroFonte as e:
            rel.detalhe.append(str(e))
            continue
        u.itens_lidos = len(brutos)
        if u.possivel_corte and u.itens_lidos:
            # Aviso SÓ nas unidades efetivamente lidas (depois do `so_saude`):
            # unidade fora do filtro não é lida e não deve gerar aviso.
            rel.avisos.append(
                f"unidade {u.sequencial} — {u.nome}: 1.000 itens — possível corte na publicação")
        if not u.completa:
            rel.detalhe.append(f"unidade {u.sequencial}: {u.itens_lidos} de {u.quantidade_fonte} itens")
        itens.extend(item_de(j, org, rel.orgao, ano, u.sequencial) for j in brutos)
    rel.itens_lidos = len(itens)
    if declarado_total != rel.quantidade_fonte:
        rel.detalhe.append(f"unidades somam {declarado_total} itens, consolidado diz {rel.quantidade_fonte}")
    esperado = sum(u.quantidade_fonte for u in uns)
    rel.completo = (not rel.detalhe) and (not rel.avisos) and rel.itens_lidos == esperado
    return itens, uns, rel
