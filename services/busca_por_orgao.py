"""
Busca por ÓRGÃO — editais com proposta ABERTA de um órgão, item a item.

O PROBLEMA (Luiz, 15/10/2026)
-----------------------------
As três buscas do sistema partem da molécula: o PNCP só devolve o edital se o
nome que digitamos casar com o que o órgão escreveu. Muitos editais abertos
usam grafias que não estão nas nossas listas — e a busca responde "nada
achado" com o edital aberto. Aqui a pergunta é outra: *o que este órgão tem
aberto agora?* A molécula não entra no `q`.

POR QUE ISTO NÃO REABRE O ACHADO NEGATIVO §2.2
----------------------------------------------
A §2.2 (docs/PNCP_MELHORIAS_BUSCA.md, 31/08/2026) rejeitou a inversão de eixo
como VARREDURA AUTOMÁTICA: ~684 órgãos, janela de 365 dias, editais + atas +
contratos — 197 a 810 editais e até 15 mil contratos por órgão. Aqui é um
órgão por vez, a pedido do usuário, só `tipos_documento=edital` e só
`status=recebendo_proposta`, filtro aplicado NO SERVIDOR do PNCP (o mesmo de
`oportunidades_service.buscar_abertos`). O volume ainda não foi medido ao
vivo — `scripts/medicoes/medir_busca_por_orgao.py` faz isso na máquina do Luiz.

QUEM PUBLICA NÃO É QUEM ASSINA
------------------------------
`contratos.cnpj` é a ponta de faturamento. A SESA-CE fatura como
07954571000104 e publica como unidade 240001 do ESTADO DO CEARÁ
(07954480000179) — ver docs/historico/MEDICAO_VINCULO_ORGAO.md. Por isso, quando o órgão
é cliente nosso, a consulta usa as identidades APROVADAS em `orgao_vinculos`
(`termos_de_busca` + `filtro_de_identidades`), nunca só o CNPJ do contrato.

CLASSIFICAÇÃO — quem decide é o ITEM, não o objeto
--------------------------------------------------
Filtrar edital por palavra no objeto seria repetir a cegueira que esta tela
existe para resolver. Cada item vira:
  · PORTFOLIO   — casa com o vocabulário (prioritários + contratos + REME)
                  pela régua da conferência (`bate_grupo_tolerante`);
  · MEDICAMENTO — tem cara de medicamento (descritor CATMAT, ou dose + forma
                  farmacêutica) mas o nome não está nas nossas listas. É a
                  linha que o Luiz quer enxergar;
  · OUTRO       — o resto (material médico, serviço, escritório...).
Edital cujos itens não vieram (lista vazia OU falha de rede — `listar_itens`
devolve [] nos dois casos) NÃO some: sai como SEM_ITENS, com o objeto.

SILÊNCIO DA FONTE
-----------------
· Paginação por `total`, sem teto fixo de páginas; bateu no teto de offset do
  PNCP → `truncado=True`, dito na tela.
· HTTP ≠ 200 ou exceção na busca → `BuscaPorOrgaoErro`, nunca "0 editais".
· A resposta declara o ESCOPO olhado (termos consultados, filtro, UFs).
· Nada é gravado, apagado ou marcado — consulta sob demanda.
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from .pncp_service import (
    PNCP_DISPONIVEL, _norm, _so_digitos, _data_iso, link_por_controle,
    grupos_de_uma_molecula, bate_grupo_tolerante, _RE_PALAVRA, _RE_PALAVRA_HIFEN,
)

logger = logging.getLogger("oncoprod.busca_por_orgao")

SEARCH_URL = "https://pncp.gov.br/api/search/"
STATUS_ABERTO_API = "recebendo_proposta"
#: Tamanho de página da /api/search/. O cliente compartilhado usa 1000; aqui
#: 500 basta (o volume esperado é de dezenas) e não muda a regra de parada.
TAM_PAGINA = 500
#: Teto de offset da /api/search/ (medido na §2.2: ~10.000).
MAX_OFFSET = 10_000
#: Concorrência do download de itens — a mesma da conferência.
MAX_WORKERS = 8

CLASSES = ("PORTFOLIO", "MEDICAMENTO", "OUTRO")


class BuscaPorOrgaoErro(RuntimeError):
    """A fonte não respondeu. Nunca vira "0 editais"."""


# ── Classificação do item ───────────────────────────────────────────────────

#: Descritor do padrão CATMAT de medicamento ("PRINCIPIO ATIVO: ...;
#: CONCENTRACAO/DOSAGEM: ...; FORMA FARMACEUTICA: ..."). Sozinho já basta.
_RE_DESCRITOR = re.compile(
    r"\b(PRINCIPIO ATIVO|FORMA FARMACEUTICA|CONCENTRACAO|DOSAGEM)\b")
#: Dose: número + unidade farmacêutica. "G" e "L" ficam de fora de propósito —
#: "LUVA 100 G", "GALAO 5 L" são material.
_RE_DOSE = re.compile(
    r"\d+(?:[.,]\d+)?\s?(?:MG|MCG|UG|UI|U\.?I\.?|MEQ|ML|%)(?![A-Z])")
#: Forma farmacêutica.
_RE_FORMA = re.compile(
    r"\b(COMPRIMIDOS?|COMP|CPR|CAPSULAS?|CAPS|DRAGEAS?|AMPOLAS?|AMP|FRASCO[- ]AMPOLA|FA|"
    r"INJETAVEL|INJ|SOLUCAO|SOL|SUSPENSAO|SUSP|LIOFILIZADO|LIOFILO|PO PARA|XAROPE|"
    r"ELIXIR|EMULSAO|POMADA|CREME|COLIRIO|SUPOSITORIOS?|OVULOS?|AEROSSOL|SPRAY|"
    r"INALATORI[OA]|NEBULIZA\w*|TRANSDERMICO|CANETA|SERINGA PREENCHIDA|"
    r"GOTAS|ENVELOPES?|SACHES?|INFUSAO|ENDOVENOS[OA]|"
    r"SUBCUTANE[OA]|INTRAMUSCULAR|INTRAVENOS[OA])\b")
#: Exclusão FORTE — ganha de qualquer sinal, inclusive do descritor CATMAT:
#: uso veterinário, produto químico com nº CAS (inseticida/saneante usa
#: "Concentração"), descritor de MATERIAL ("material: polipropileno"),
#: disco de antibiograma e reagente (usam "princípio ativo"/"dosagem").
_RE_EXCLUI_FORTE = re.compile(
    r"\b(USO VETERINARIO|VETERINARI[OA]|REFERENCIA QUIMICA|CAS \d|MATERIAL ?:|"
    r"ANTIBIOGRAMA|REAGENTES?|DIAGNOSTICO|SOLUCAO PADRAO|PADRAO ANALITICO|INSETICIDA|HERBICIDA|LARVICIDA|"
    r"RATICIDA|AGROTOXICO|SANEANTE|DESINFETANTE|DETERGENTE)\b")
#: Exclusão FRACA — material médico que carrega números e formas parecidas com
#: medicamento ("SERINGA 10 ML", "EQUIPO PARA SOLUCAO"). Ganha só do sinal
#: fraco (dose + forma, ou objeto do edital), nunca do descritor CATMAT —
#: "ENOXAPARINA 40 MG/0,4 ML, SERINGA" continua medicamento pelo descritor.
_RE_MATERIAL = re.compile(
    r"\b(SERINGA(?! PREENCHIDA)|AGULHAS?|LUVAS?|CATETER|SONDAS?|EQUIPO|GAZES?|"
    r"ATADURAS?|COMPRESSAS?|SUTURA|BISTURI|LAMINAS?|ESPARADRAPO|FITA|"
    r"TESTE RAPIDO|KIT|COLETOR|MASCARAS?|AVENTAL|TOUCA|DRENO|"
    r"CURATIVO|CANULA|TUBO|ALMOTOLIA|PAPEL|SABONETE|HIPOCLORITO|"
    r"ALCOOL EM GEL|ALCOOL GEL|CALIBRADOR|CONTROLE|PADRAO|MEIO DE CULTURA|"
    r"LANCETAS?|TIRAS?|ELETRODOS?|FILTRO|FRASCO|BOLSA|ENXERTO|PARAFUSO|PROTESE|"
    r"ORTESE|PLACA|MALHA|CIMENTO|IMPLANTE)\b")
#: Objeto do edital que declara compra de medicamento — sinal de CONTEXTO para
#: item de nome solto ("Ampicilina", "TRAMADOL CLORIDRATO", "Polimixina b"),
#: que não traz dose nem forma. Medido em 15/10/2026 sobre 31.053 itens do
#: cache: é a família mais comum de medicamento que escapava das duas regras.
_RE_OBJETO_MEDICAMENTO = re.compile(
    r"\b(MEDICAMENTOS?|FARMACOS?|FARMACEUTIC\w*|ONCOLOGIC\w*|QUIMIOTERAPIC\w*|"
    r"IMUNOBIOLOGIC\w*|ANTINEOPLASIC\w*|ANTIBIOTICOS?|PSICOTROPICOS?|SOROS?)\b")


def objeto_e_de_medicamento(objeto: str) -> bool:
    """O objeto/título do edital diz que é compra de medicamento?"""
    return bool(_RE_OBJETO_MEDICAMENTO.search(_norm(objeto)))


def tem_cara_de_medicamento(descricao: str, material_ou_servico: str = "M",
                            objeto_medicamento: bool = False) -> str:
    """O item parece medicamento, independente do nome casar com as listas?

    Devolve o MOTIVO ("descritor", "dose_forma", "objeto") ou "" (não é).
    Ordem (testada em tests/test_busca_por_orgao.py com descrições reais):
      1. serviço (materialOuServico == "S") → não;
      2. exclusão forte (veterinário, químico com CAS, MATERIAL:, reagente) → não;
      3. descritor CATMAT de medicamento → sim;
      4. material médico explícito → não;
      5. dose E forma farmacêutica → sim;
      6. o OBJETO do edital é compra de medicamento e o item é material → sim
         (é o nome solto, "Ampicilina"; a tela diz que veio do objeto).
    """
    if str(material_ou_servico or "M").strip().upper().startswith("S"):
        return ""
    texto = _norm(descricao)
    if not texto:
        return ""
    if _RE_EXCLUI_FORTE.search(texto):
        return ""
    if _RE_DESCRITOR.search(texto):
        return "descritor"
    if _RE_MATERIAL.search(texto):
        return ""
    if _RE_DOSE.search(texto) and _RE_FORMA.search(texto):
        return "dose_forma"
    if objeto_medicamento:
        return "objeto"
    return ""


class Vocabulario:
    """Moléculas que trabalhamos, com índice para não testar 1.000 por item.

    O índice é EXATO, não heurístico: `_token_no_texto` (pncp_service) só
    aceita um token sem hífen se alguma palavra do texto começar com
    `token[:5]` (vale para o ramo da substring, o do prefixo e o de 1
    caractere). Indexando cada grupo pela sua palavra-chave (o maior token sem
    hífen) e consultando com os prefixos de 1 a 5 letras das palavras do item,
    nenhum casamento possível fica de fora. Grupo só com tokens hifenizados
    vai para a lista "sempre testar".
    """

    def __init__(self, moleculas: dict[str, set[str]]):
        #: molécula -> conjunto de fontes ("prioritarios", "carteira", "reme")
        self.fontes = moleculas
        self.grupos: dict[str, list[list[str]]] = {}
        self.indice: dict[str, set[str]] = {}
        self.sempre: set[str] = set()
        for m in moleculas:
            grupos = grupos_de_uma_molecula(m)
            if not grupos:
                continue
            self.grupos[m] = grupos
            for g in grupos:
                sem_hifen = [t for t in g if "-" not in t]
                if not sem_hifen:
                    self.sempre.add(m)
                    continue
                chave = max(sem_hifen, key=len)[:5]
                self.indice.setdefault(chave, set()).add(m)

    def __len__(self):
        return len(self.grupos)

    def casar(self, descricao: str) -> list[str]:
        """Moléculas do vocabulário presentes na descrição (ordenadas)."""
        texto = _norm(descricao)
        if not texto:
            return []
        palavras = _RE_PALAVRA.findall(texto)
        palavras_h = _RE_PALAVRA_HIFEN.findall(texto)
        prefixos = {p[:k] for p in palavras for k in range(1, min(5, len(p)) + 1)}
        candidatas = set(self.sempre)
        for p in prefixos:
            candidatas |= self.indice.get(p, set())
        saida = [m for m in candidatas
                 if bate_grupo_tolerante(texto, self.grupos[m], palavras=palavras,
                                         palavras_h=palavras_h, ja_normalizado=True)]
        # Combinação contida em outra ("METFORMINA" e "SITAGLIPTINA;METFORMINA")
        # — fica a mais específica primeiro, as duas são mostradas.
        return sorted(saida, key=lambda m: (-len(m), m))


def carregar_vocabulario(db) -> Vocabulario:
    """Prioritários + contratos + REME, cada molécula com as fontes de onde veio."""
    from .oportunidades_service import (
        moleculas_alvo, FONTE_PRIORITARIOS, FONTE_CARTEIRA, FONTE_REME)
    fontes: dict[str, set[str]] = {}
    for f in (FONTE_PRIORITARIOS, FONTE_CARTEIRA, FONTE_REME):
        try:
            for m in moleculas_alvo(db, fonte=f, limite=100_000):
                fontes.setdefault(m, set()).add(f)
        except Exception as e:  # fonte ausente não derruba a busca
            logger.warning("Vocabulário: fonte %s indisponível (%s)", f, e)
    return Vocabulario(fontes)


def classificar_item(item: dict, vocab: Vocabulario,
                     objeto_medicamento: bool = False) -> tuple[str, list[str], str]:
    """(classe, moléculas casadas, motivo) de um item do PNCP."""
    desc = item.get("descricao") or ""
    casadas = vocab.casar(desc) if vocab else []
    if casadas:
        return "PORTFOLIO", casadas, "lista"
    motivo = tem_cara_de_medicamento(desc, item.get("materialOuServico") or "M",
                                     objeto_medicamento)
    if motivo:
        return "MEDICAMENTO", [], motivo
    return "OUTRO", [], ""


# ── Quem consultar ──────────────────────────────────────────────────────────

def _e_cliente(db, cnpj: str) -> dict | None:
    """O CNPJ está nos nossos contratos? Devolve nome/UF, ou None."""
    conn = db.get_connection()
    try:
        r = conn.execute(
            "SELECT orgao, uf_cliente FROM contratos "
            "WHERE REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') = ? LIMIT 1",
            (cnpj,)).fetchone()
    except Exception:
        r = None
    finally:
        conn.close()
    if not r:
        return None
    return {"nome": r[0] or "", "uf": (r[1] or "").upper()}


# ── Publicadores que o sistema JÁ VIU no PNCP (16/10/2026) ───────────────────
#
# Caso real que abriu isto (Luiz, 16/10/2026): buscou "HOSP DE GUARNICAO DE
# JOAO PESSOA" em PB e veio ZERO. Três motivos somados, todos medidos:
#   1. o nome é o da NOSSA base, abreviado ("HOSP"); o PNCP escreve
#      "HOSPITAL DE GUARNICAO DE JOAO PESSOA" — o filtro por substring exata
#      não casava, e o `q` com "HOSP" (termos múltiplos = AND estrito, §2.2a)
#      provavelmente nem trazia o edital;
#   2. o CNPJ do nosso contrato (09.544.418/0001-34) NÃO publica: quem
#      publica é o COMANDO DO EXERCITO (00.394.452/0001-03), unidade 160139;
#   3. esse cliente não tem vínculo aprovado em `orgao_vinculos`.
# O sistema já sabia a resposta: `pncp_prospeccao` tem 30 registros com
# (00394452000103, COMANDO DO EXERCITO, HOSPITAL DE GUARNICAO DE JOAO PESSOA,
# 160139). Este índice junta o que as três varreduras já viram — prospecção,
# oportunidades e cruzamentos — e casa o NOME por token (abreviação expandida,
# stopword fora, prefixo tolerado), devolvendo o PAR (CNPJ publicador, UASG).

_CACHE_PUB = {"em": 0.0, "dados": None}
CACHE_PUB_SEGUNDOS = 600


def _tokens(nome) -> set[str]:
    from .orgao_vinculos import tokens_orgao
    return tokens_orgao(nome)


def _token_casa(q: str, alvo: set[str]) -> bool:
    """q está em alvo, igual ou como prefixo (nome truncado: "VELH" → "VELHO")."""
    if q in alvo:
        return True
    return len(q) >= 4 and any(a.startswith(q) for a in alvo)


def nome_casa(consulta: set[str], alvo: set[str]) -> bool:
    """TODOS os tokens da consulta aparecem no alvo."""
    return bool(consulta) and all(_token_casa(q, alvo) for q in consulta)


def _token_casa_sim(a: str, outro: set[str]) -> bool:
    return any(a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))
               for b in outro)


def mesmo_nome(a: set[str], b: set[str]) -> bool:
    """Os dois nomes têm as MESMAS palavras (prefixo tolerado nos dois sentidos:
    a nossa base trunca — "PORTO VELH" — e o PNCP às vezes também).

    É a régua para usar uma unidade SEM o humano escolher. Medido em
    16/10/2026 sobre os 1.265 clientes sem vínculo: a régua de "contém"
    casava "FUNDO MUNICIPAL DE SAUDE" (PE) com o fundo de FERREIROS e
    "ESTADO DO TOCANTINS" com a DEFENSORIA PÚBLICA — palavra a mais no nome do
    PNCP é outro órgão. Igualdade nos dois sentidos recusa os dois."""
    return bool(a) and bool(b) and all(_token_casa_sim(x, b) for x in a) and \
        all(_token_casa_sim(y, a) for y in b)


def publicadores_conhecidos(db, recarregar: bool = False) -> list[dict]:
    """(CNPJ publicador, UASG) já vistos no PNCP, com nomes, UF e volume."""
    import time
    agora = time.time()
    if not recarregar and _CACHE_PUB["dados"] is not None and \
            agora - _CACHE_PUB["em"] < CACHE_PUB_SEGUNDOS:
        return _CACHE_PUB["dados"]
    consultas = [
        "SELECT cnpj_orgao, orgao, unidade, uasg, uf, COUNT(*) FROM pncp_prospeccao "
        "WHERE COALESCE(cnpj_orgao,'')<>'' GROUP BY 1,2,3,4,5",
        "SELECT cnpj_orgao, orgao, unidade, uasg, uf, COUNT(*) FROM pncp_oportunidades "
        "WHERE COALESCE(cnpj_orgao,'')<>'' GROUP BY 1,2,3,4,5",
        "SELECT cnpj_orgao, orgao_pncp, unidade, uasg, uf_pncp, COUNT(*) FROM pncp_cruzamentos "
        "WHERE COALESCE(orgao_pncp,'')<>'' GROUP BY 1,2,3,4,5",
    ]
    # Nos cruzamentos, `cnpj_orgao` é o NOSSO alvo, não o publicador — o
    # publicador está no próprio número de controle; ver abaixo.
    acum: dict[tuple, dict] = {}
    conn = db.get_connection()
    try:
        for i, sql in enumerate(consultas):
            try:
                linhas = conn.execute(sql).fetchall()
            except Exception:
                continue
            for cnpj, orgao, unidade, uasg, uf, n in linhas:
                cnpj = _so_digitos(cnpj)
                if i == 2:
                    continue  # tratado na consulta seguinte, pelo controle
                if len(cnpj) != 14:
                    continue
                k = (cnpj, str(uasg or "").strip())
                d = acum.setdefault(k, {"cnpj": cnpj, "uasg": k[1], "orgao": orgao or "",
                                        "unidade": unidade or "", "uf": _norm(uf), "registros": 0})
                d["registros"] += int(n or 0)
        try:
            for ctrl, orgao, unidade, uasg, uf, n in conn.execute(
                    "SELECT substr(numero_controle,1,14), orgao_pncp, unidade, uasg, uf_pncp, COUNT(*) "
                    "FROM pncp_cruzamentos WHERE COALESCE(orgao_pncp,'')<>'' GROUP BY 1,2,3,4,5"):
                cnpj = _so_digitos(ctrl)
                if len(cnpj) != 14:
                    continue
                k = (cnpj, str(uasg or "").strip())
                d = acum.setdefault(k, {"cnpj": cnpj, "uasg": k[1], "orgao": orgao or "",
                                        "unidade": unidade or "", "uf": _norm(uf), "registros": 0})
                d["registros"] += int(n or 0)
        except Exception:
            pass
    finally:
        conn.close()
    dados = []
    for d in acum.values():
        d["tokens_unidade"] = _tokens(d["unidade"])
        d["tokens"] = d["tokens_unidade"] | _tokens(d["orgao"])
        dados.append(d)
    dados.sort(key=lambda d: (-d["registros"], d["cnpj"], d["uasg"]))
    _CACHE_PUB.update(em=agora, dados=dados)
    return dados


#: Palavras que não identificam órgão nenhum sozinhas. Um nome feito SÓ delas
#: ("FUNDO MUNICIPAL DE SAUDE", "SECRETARIA MUNICIPAL DA SAUDE") existe em
#: centenas de municípios — medido em 16/10/2026: casava o nosso cliente de PE
#: com o fundo de AFRÂNIO. Esses nomes nunca decidem sozinhos.
TOKENS_SEM_IDENTIDADE = frozenset({
    "SECRETARIA", "SAUDE", "ESTADO", "ESTADUAL", "MUNICIPIO", "MUNICIPAL", "PREFEITURA",
    "PREF", "FUNDO", "FUNDACAO", "HOSPITAL", "GERAL", "PUBLICA", "SERVICOS", "GESTAO",
    "ADMINISTRACAO", "CENTRAL", "INSTITUTO", "EMPRESA", "BRASILEIRA", "COMANDO",
    "DISTRITO", "FEDERAL", "NACIONAL", "REGIONAL", "CENTRO", "UNIDADE", "COORDENACAO",
    "DIRETORIA", "DEPARTAMENTO", "NUCLEO", "ASSISTENCIA", "FARMACEUTICA", "CONSORCIO",
    "INTERMUNICIPAL", "SECRETARIAS", "GOVERNO", "ATENCAO", "ESPECIALIZADA", "BASICA",
})


def _generico(t: str) -> bool:
    """Genérico, inclusive TRUNCADO ("MUNI" de MUNICIPIO, "SECR" de SECRETARIA)."""
    return t in TOKENS_SEM_IDENTIDADE or (
        len(t) >= 3 and any(g.startswith(t) for g in TOKENS_SEM_IDENTIDADE))


def tem_identidade(tokens: set[str]) -> bool:
    return any(not _generico(t) for t in tokens)


def usar_sem_perguntar(achados: list[dict], tokens_consulta: set[str]) -> list[dict]:
    """As unidades que a busca pode usar SEM o humano escolher.

    Exige as três coisas: nome IGUAL (`mesmo_nome`), ao menos uma palavra com
    identidade (cidade, nome próprio — não só "FUNDO MUNICIPAL DE SAUDE") e
    resposta única (um CNPJ publicador, ou uma UASG). Fora disso a unidade
    aparece só como sugestão, para clicar."""
    exatos = [p for p in achados if p.get("exato")]
    if not exatos or not tem_identidade(tokens_consulta):
        return []
    if len({p["cnpj"] for p in exatos}) > 1:
        # Mais de um publicador só passa se for a MESMA UASG canônica (6
        # dígitos, chave do Compras.gov) — o HMA de Brasília aparece sob o
        # Exército e sob a Base Administrativa com a 160088. Código local
        # ("1", "01") não une nada: "MUNICIPIO DE GUARA" (truncado) casava
        # GUARANTÃ e GUARACI, os dois com UASG "1".
        from .orgao_vinculos import uasg_canonica
        uasgs = {p["uasg"] for p in exatos}
        if len(uasgs) > 1 or not uasg_canonica(next(iter(uasgs))):
            return []
    return exatos[:3]


def achar_publicadores(db, nome: str, ufs: list[str] | None = None,
                       limite: int = 10) -> list[dict]:
    """Publicadores conhecidos cujo nome (órgão + unidade) contém todos os
    tokens de `nome`. Casar na UNIDADE vem antes de casar só no órgão — "HOSP
    DE GUARNICAO DE JOAO PESSOA" é a unidade 160139, não o Exército inteiro."""
    consulta = _tokens(nome)
    if not consulta:
        return []
    ufs_set = {str(u).upper() for u in (ufs or []) if u}
    saida = []
    for d in publicadores_conhecidos(db):
        if ufs_set and d["uf"] and d["uf"] not in ufs_set:
            continue
        if not nome_casa(consulta, d["tokens"]):
            continue
        exato = mesmo_nome(consulta, d["tokens_unidade"])
        na_unidade = exato or nome_casa(consulta, d["tokens_unidade"])
        ordem = 0 if exato else (1 if na_unidade else 2)
        saida.append((ordem, -d["registros"], d))
    saida.sort(key=lambda x: (x[0], x[1], x[2]["cnpj"], x[2]["uasg"]))
    return [{k: v for k, v in d.items() if not k.startswith("tokens")}
            | {"na_unidade": o <= 1, "exato": o == 0}
            for o, _, d in saida[:limite]]


def _cliente_por_nome(db, nome: str) -> str:
    """CNPJ do cliente cujo nome na nossa base é EXATAMENTE este (normalizado)."""
    alvo = _norm(nome)
    conn = db.get_connection()
    try:
        r = conn.execute(
            "SELECT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-',''), COUNT(*) n "
            "FROM contratos WHERE UPPER(TRIM(orgao)) = ? GROUP BY 1 ORDER BY n DESC LIMIT 1",
            (alvo,)).fetchone()
    except Exception:
        r = None
    finally:
        conn.close()
    return r[0] if r else ""


def _plano_por_pares(pares: list[dict], descricao: str, avisos: list[str], tipo: str) -> dict:
    """Consulta pelo CNPJ de cada publicador e aceita só o PAR (CNPJ, UASG)."""
    cnpjs = []
    for p in pares:
        if p["cnpj"] not in cnpjs:
            cnpjs.append(p["cnpj"])
    aceitos = {(p["cnpj"], p["uasg"]) for p in pares}

    def aceita(it, _a=aceitos):
        return (_so_digitos(it.get("orgao_cnpj")),
                str(it.get("unidade_codigo") or "").strip()) in _a

    return {"tipo": tipo, "termos": [_fmt_cnpj(c) for c in cnpjs], "aceita": aceita,
            "avisos": avisos, "descricao": descricao}


def _rotulo_par(p: dict) -> str:
    return f"{p['orgao']} / {p['unidade'] or '—'} (UASG {p['uasg']}, {_fmt_cnpj(p['cnpj'])})"


#: Formato de seleção de UNIDADE vindo do autocomplete: "<cnpj 14>:<uasg>".
_RE_PAR = re.compile(r"^\s*(\d{14})\s*:\s*([^\s+]+)\s*$")

#: VÁRIAS unidades marcadas juntas no autocomplete (Luiz, 28/10/2026 — "me dê
#: a opção de escolher mais que uma"): "<cnpj>:<uasg>+<cnpj>:<uasg>+...".
#: Ex.: as três secretarias estaduais da PB que publicam medicamento. O `+`
#: ficou fora do `\S+` do par único para um não engolir o outro.
_RE_PARES = re.compile(r"^\s*\d{14}\s*:\s*[^\s+]+(?:\s*\+\s*\d{14}\s*:\s*[^\s+]+)+\s*$")
_RE_UM_PAR = re.compile(r"(\d{14})\s*:\s*([^\s+]+)")


def pares_da_escolha(texto: str) -> list[tuple[str, str]]:
    """"a:1+b:2+a:1" -> [(a,1),(b,2)] — sem repetir, na ordem marcada."""
    vistos: list[tuple[str, str]] = []
    for c, u in _RE_UM_PAR.findall(str(texto or "")):
        if (c, u) not in vistos:
            vistos.append((c, u))
    return vistos


# ── O sistema APRENDE quem publica (pedido do Luiz, 16/10/2026) ──────────────
#
# "Quando eu escrevo SECRETARIA DE ESTADO DE SAUDE com a UF CE selecionada, são
# vários CNPJs — o sistema deve aprender que deve direcionar sempre como
# prioridade o CNPJ/UASG do publicador."
#
# Três fontes de conhecimento, nesta ordem de prioridade:
#   1. ESCOLHA do usuário: cada vez que ele digita um texto e escolhe uma
#      unidade/cliente na lista, o par (texto, UFs) → escolha é gravado. Na
#      próxima vez, o mesmo texto vai DIRETO para a escolha (e ela aparece em
#      primeiro na lista). Escolher outra substitui — a mais recente manda.
#   2. VÍNCULO aprovado: os nossos 5+ CNPJs da SESA-CE apontam todos para a
#      unidade 240001 do ESTADO DO CEARÁ. Texto que casa com esses clientes vai
#      para a(s) UASG(s) do publicador, não para os CNPJs de contrato.
#   3. NOME igual de unidade já vista no PNCP (com as travas de
#      `usar_sem_perguntar`).
# Prioridade dentro do vínculo: UASG antes de CNPJ inteiro. O ESTADO DO CEARÁ
# publica para 252 unidades (polícia, bombeiros); quando o cliente tem a UASG
# aprovada, o CNPJ inteiro sai da consulta.

TABELA_APRENDIDO = "busca_orgao_aprendido"


def _garantir_tabela_aprendido(conn) -> None:
    conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABELA_APRENDIDO} (
        texto TEXT NOT NULL,
        ufs TEXT NOT NULL DEFAULT '',
        escolha TEXT NOT NULL,
        rotulo TEXT NOT NULL DEFAULT '',
        vezes INTEGER NOT NULL DEFAULT 1,
        ultima_em TEXT NOT NULL,
        PRIMARY KEY (texto, ufs, escolha))""")


def chave_do_texto(texto: str) -> str:
    """Texto digitado → chave estável: palavras normalizadas e ordenadas
    ("SECRETARIA DE ESTADO DE SAUDE" == "secretaria estado saúde")."""
    return " ".join(sorted(_tokens(texto)))


def _chave_ufs(ufs) -> str:
    return ",".join(sorted({str(u).strip().upper() for u in (ufs or []) if str(u).strip()}))


def aprender(db, texto: str, ufs, escolha: str, rotulo: str = "",
             quando: str | None = None) -> bool:
    """Grava que, para este texto nestas UFs, o usuário escolheu `escolha`
    ("cnpj:uasg" ou CNPJ de cliente). Falha aqui nunca derruba a busca."""
    from datetime import datetime
    t = chave_do_texto(texto)
    escolha = str(escolha or "").strip()
    if not t or not escolha or _norm(texto) == _norm(escolha):
        return False
    try:
        conn = db.get_connection()
        try:
            _garantir_tabela_aprendido(conn)
            conn.execute(
                f"INSERT INTO {TABELA_APRENDIDO} (texto, ufs, escolha, rotulo, vezes, ultima_em) "
                "VALUES (?,?,?,?,1,?) ON CONFLICT(texto, ufs, escolha) DO UPDATE SET "
                "vezes = vezes + 1, ultima_em = excluded.ultima_em, rotulo = excluded.rotulo",
                (t, _chave_ufs(ufs), escolha, rotulo[:200],
                 quando or datetime.now().isoformat(timespec="seconds")))
            conn.commit()
        finally:
            conn.close()
        return True
    except Exception as e:
        logger.warning("Não gravou o aprendizado de %r: %s", texto, e)
        return False


def aprendido(db, texto: str, ufs) -> list[dict]:
    """Escolhas gravadas para este texto e estas UFs, a MAIS RECENTE primeiro."""
    t = chave_do_texto(texto)
    if not t:
        return []
    conn = db.get_connection()
    try:
        _garantir_tabela_aprendido(conn)
        return [{"escolha": r[0], "rotulo": r[1], "vezes": r[2], "ultima_em": r[3]}
                for r in conn.execute(
                    f"SELECT escolha, rotulo, vezes, ultima_em FROM {TABELA_APRENDIDO} "
                    "WHERE texto=? AND ufs=? ORDER BY ultima_em DESC, vezes DESC",
                    (t, _chave_ufs(ufs)))]
    except Exception:
        return []
    finally:
        conn.close()


def pares_do_cliente(db, cnpj: str) -> list[dict]:
    """Unidades publicadoras APROVADAS para um cliente nosso (vínculo de UASG),
    com o nome que o PNCP usa. Vazio = sem vínculo de unidade."""
    from .orgao_vinculos import filtro_de_identidades
    pares = filtro_de_identidades(db, _so_digitos(cnpj))["pares"]
    if not pares:
        return []
    nomes = {(p["cnpj"], p["uasg"]): p for p in publicadores_conhecidos(db)}
    saida = []
    for c, u in sorted(pares):
        p = nomes.get((c, u), {})
        saida.append({"cnpj": c, "uasg": u, "orgao": p.get("orgao", ""),
                      "unidade": p.get("unidade", ""), "uf": p.get("uf", ""),
                      "registros": p.get("registros", 0)})
    return saida


def _clientes_que_casam(db, texto: str, ufs=None) -> list[dict]:
    """Clientes nossos cujo nome casa por PALAVRA (abreviação expandida) —
    "SECRETARIA DE ESTADO DE SAUDE" casa "SECR DE SAUDE DO ESTADO DO CEARA"."""
    consulta = _tokens(texto)
    if not consulta:
        return []
    ufs_set = {str(u).upper() for u in (ufs or []) if u}
    conn = db.get_connection()
    try:
        linhas = conn.execute(
            "SELECT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') AS c, "
            "MAX(orgao), UPPER(MAX(uf_cliente)), COUNT(*) FROM contratos "
            "WHERE TRIM(COALESCE(cnpj,'')) <> '' GROUP BY c").fetchall()
    finally:
        conn.close()
    return [{"cnpj": c, "nome": n or "", "uf": (uf or "").strip().upper(), "contratos": k}
            for c, n, uf, k in linhas
            if (not ufs_set or (uf or "").strip().upper() in ufs_set)
            and nome_casa(consulta, _tokens(n))]


def publicador_pelos_clientes(db, texto: str, ufs=None) -> list[dict]:
    """Se TODOS os clientes que casam com o texto apontam (por vínculo de
    unidade) para o MESMO publicador, devolve as unidades dele. Senão, vazio —
    dois publicadores diferentes é pergunta para o humano."""
    clientes = _clientes_que_casam(db, texto, ufs)
    pares: dict[tuple, dict] = {}
    publicadores = set()
    for cli in clientes:
        for p in pares_do_cliente(db, cli["cnpj"]):
            pares[(p["cnpj"], p["uasg"])] = p
            publicadores.add(p["cnpj"])
    if len(publicadores) != 1:
        return []
    return [pares[k] for k in sorted(pares)]


def plano_da_escolha(db, escolha: str, ufs=None) -> dict | None:
    """Resolve uma escolha gravada (par "cnpj:uasg" ou CNPJ de cliente)."""
    if _RE_PARES.match(escolha) or _RE_PAR.match(escolha) or (len(_so_digitos(escolha)) == 14 and
                                  re.fullmatch(r"[0-9./\- ]+", escolha)):
        return resolver_consulta(db, escolha, ufs=ufs, _sem_aprendizado=True)
    return None


def resolver_consulta(db, orgao: str, ufs: list[str] | None = None,
                      _sem_aprendizado: bool = False) -> dict:
    """Transforma o que o usuário digitou no plano de consulta ao PNCP.

    Devolve:
      tipo        — "cliente" | "unidade" | "cnpj" | "uasg" | "nome"
      termos      — o que vai no `q` (uma consulta por termo)
      aceita      — função item -> bool (pós-filtro estrito, a busca é fuzzy)
      descricao   — texto do escopo, para a tela
      avisos      — lista de avisos já conhecidos antes de consultar
    """
    from .orgao_vinculos import termos_de_busca, filtro_de_identidades

    bruto = str(orgao or "").strip()
    if not bruto:
        raise ValueError("Informe o órgão (CNPJ, UASG ou nome).")
    avisos: list[str] = []

    # Várias unidades marcadas juntas: uma consulta por CNPJ, aceita só os pares.
    if _RE_PARES.match(bruto):
        conhecidos = {(p["cnpj"], p["uasg"]): p for p in publicadores_conhecidos(db)}
        pares = [conhecidos.get((c, u), {"cnpj": c, "uasg": u, "orgao": "", "unidade": ""})
                 for c, u in pares_da_escolha(bruto)]
        return _plano_por_pares(
            pares, f"{len(pares)} unidades: " + "; ".join(_rotulo_par(p) for p in pares),
            avisos, "unidades")

    # Unidade escolhida no autocomplete: par exato.
    m = _RE_PAR.match(bruto)
    if m:
        cnpj, uasg = m.group(1), m.group(2)
        par = next((p for p in publicadores_conhecidos(db)
                    if p["cnpj"] == cnpj and p["uasg"] == uasg),
                   {"cnpj": cnpj, "uasg": uasg, "orgao": "", "unidade": ""})
        return _plano_por_pares([par], f"unidade {_rotulo_par(par)}", avisos, "unidade")

    digitos = _so_digitos(bruto)
    numerico = bool(re.fullmatch(r"[0-9./\- ]+", bruto))

    # 1. O que o usuário já escolheu para este texto nestas UFs.
    if not numerico and not _sem_aprendizado:
        for a in aprendido(db, bruto, ufs):
            plano = plano_da_escolha(db, a["escolha"], ufs)
            if plano:
                plano["avisos"].insert(0,
                    f'Para "{bruto}"{" em " + ", ".join(ufs) if ufs else ""} a busca foi direto '
                    f'para {a["rotulo"] or a["escolha"]} — a sua escolha em '
                    f'{a["ultima_em"][8:10]}/{a["ultima_em"][5:7]} ({a["vezes"]}x). '
                    "Para outro órgão, escolha na lista ao digitar; a nova escolha passa a valer.")
                plano["aprendido"] = a
                return plano

    # Nome IDÊNTICO ao de um cliente nosso → caminho do cliente (com vínculos).
    if not numerico:
        c = _cliente_por_nome(db, bruto)
        if c:
            digitos, numerico = c, True

    if numerico and len(digitos) == 14:
        cli = _e_cliente(db, digitos)
        if cli is not None:
            termos = termos_de_busca(db, digitos) or [digitos]
            filtro = filtro_de_identidades(db, digitos)
            pares = set(filtro["pares"])
            # Prioridade do publicador (16/10/2026): com a UASG aprovada, o CNPJ
            # inteiro do mesmo publicador SAI — o ESTADO DO CEARÁ publica para
            # 252 unidades e o que interessa é a 240001 (e as outras aprovadas).
            com_unidade = {c for c, _ in pares}
            cnpjs = {digitos} | {c for c in filtro["cnpjs"] if c not in com_unidade}
            vinculos = len(termos) - 1 + len(pares)
            pelo_nome: list[dict] = []
            if not vinculos and cli["nome"]:
                # Sem vínculo aprovado: o nome do contrato procura a unidade
                # entre os publicadores que o sistema já viu, na MESMA UF.
                # Só unidade (não o órgão inteiro) e só NOME IGUAL (`mesmo_nome`).
                pelo_nome = usar_sem_perguntar(
                    achar_publicadores(db, cli["nome"], ufs=[cli["uf"]] if cli["uf"] else None),
                    _tokens(cli["nome"]))
                for p in pelo_nome:
                    pares.add((p["cnpj"], p["uasg"]))
                    if p["cnpj"] not in termos:
                        termos.append(p["cnpj"])

            def aceita(it, _c=cnpjs, _p=pares):
                c = _so_digitos(it.get("orgao_cnpj"))
                return c in _c or (c, str(it.get("unidade_codigo") or "").strip()) in _p

            if pelo_nome:
                avisos.append(
                    "Este cliente não tem vínculo de publicador aprovado, mas o nome dele "
                    "casa com unidade(s) que o sistema já viu publicando no PNCP: "
                    + "; ".join(_rotulo_par(p) for p in pelo_nome)
                    + ". A busca incluiu essas unidades. Se estiver certo, aprove o vínculo "
                      "na aba PNCP → Vínculos para valer também nos cruzamentos.")
            elif not vinculos:
                avisos.append(
                    "Este CNPJ é de contrato nosso e não tem vínculo de publicador aprovado. "
                    "O CNPJ que assina o contrato muitas vezes NÃO é quem publica no PNCP "
                    "(ex.: SESA-CE fatura como 07.954.571/0001-04 e publica como unidade "
                    "240001 do ESTADO DO CEARÁ). Se vier pouco, veja Vínculos na aba PNCP "
                    "ou busque pelo CNPJ/nome do publicador.")
            return {"tipo": "cliente", "termos": [_fmt_cnpj(t) if len(_so_digitos(t)) == 14 else t
                                                   for t in termos],
                    "aceita": aceita, "avisos": avisos,
                    "descricao": (f"cliente {cli['nome'] or _fmt_cnpj(digitos)} — publicadores: "
                                  + ", ".join(_fmt_cnpj(c) for c in sorted(cnpjs))
                                  + (f"; unidades: {', '.join(f'{c}/{u}' for c, u in sorted(pares))}"
                                     if pares else ""))}
        return {"tipo": "cnpj", "termos": [_fmt_cnpj(digitos)], "avisos": avisos,
                "aceita": lambda it, _d=digitos: _so_digitos(it.get("orgao_cnpj")) == _d,
                "descricao": f"CNPJ publicador {_fmt_cnpj(digitos)}"}

    if numerico and 4 <= len(digitos) <= 9:
        avisos.append(
            "Código de unidade (UASG) não é chave nacional: 240001 é a Secretaria da "
            "Saúde do Ceará E uma comissão no Pará. Confira a coluna Órgão; para "
            "precisão use o CNPJ do publicador.")
        return {"tipo": "uasg", "termos": [digitos], "avisos": avisos,
                "aceita": lambda it, _d=digitos: _so_digitos(it.get("unidade_codigo")).lstrip("0")
                == _d.lstrip("0"),
                "descricao": f"unidade (UASG) {digitos}"}

    consulta = _tokens(bruto)
    if not consulta or len(_norm(bruto)) < 4:
        raise ValueError(f'"{bruto}" é curto demais para buscar por nome.')

    # 2. Clientes nossos com esse nome que apontam, por vínculo aprovado, para
    #    UM publicador → as UASGs dele.
    pelos_clientes = publicador_pelos_clientes(db, bruto, ufs)
    if pelos_clientes:
        return _plano_por_pares(
            pelos_clientes,
            f'nome "{bruto}" → publicador aprovado dos nossos clientes: '
            + "; ".join(_rotulo_par(p) for p in pelos_clientes),
            avisos, "nome")

    # Nome que bate com UNIDADE já vista no PNCP → consulta pelo par exato.
    # Só nome IGUAL decide sozinho; nome que só "contém" fica na lista de
    # sugestões para o usuário escolher ("SECRETARIA DA SAUDE" contém-se em
    # dezenas de secretarias municipais).
    usados = usar_sem_perguntar(achar_publicadores(db, bruto, ufs=ufs), consulta)
    if usados:
        return _plano_por_pares(
            usados, f'nome "{bruto}" → ' + "; ".join(_rotulo_par(p) for p in usados),
            avisos, "nome")

    # Sem unidade conhecida: `q` com as palavras POR EXTENSO (abreviação
    # expandida, sem DE/DA/DO — a busca do PNCP é AND entre termos) e filtro
    # tolerante por token no nome do órgão ou da unidade.
    def aceita_nome(it, _q=consulta):
        alvo = set()
        for c in ("orgao_nome", "unidade_nome", "orgao_subrogado_nome"):
            alvo |= _tokens(it.get(c))
        return nome_casa(_q, alvo)

    termo = " ".join(sorted(consulta, key=lambda t: (-len(t), t))[:4])
    avisos.append(
        "Nenhuma unidade com esse nome aparece no que o sistema já viu do PNCP; a busca "
        "foi pelo texto. Se vier vazio, veja abaixo os órgãos que o PNCP devolveu, ou "
        "busque pelo CNPJ do publicador.")
    return {"tipo": "nome", "termos": [termo], "aceita": aceita_nome, "avisos": avisos,
            "descricao": f'nome com "{" ".join(sorted(consulta))}"'}


def _fmt_cnpj(c: str) -> str:
    d = _so_digitos(c)
    if len(d) != 14:
        return str(c)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


# ── Coleta ──────────────────────────────────────────────────────────────────

def buscar_abertos_do_termo(session, termo: str, ufs: list[str] | None,
                            timeout: float = 30.0) -> tuple[list[dict], bool]:
    """Editais RECEBENDO PROPOSTA para um termo de órgão. (registros, truncado).

    Pagina por `total` até o fim. Erro HTTP/rede levanta — "não consegui
    olhar" não pode virar "não há nada".
    """
    registros: list[dict] = []
    pagina = 1
    while True:
        if (pagina - 1) * TAM_PAGINA >= MAX_OFFSET:
            return registros, True
        params = {"q": termo, "tipos_documento": "edital", "status": STATUS_ABERTO_API,
                  "ordenacao": "-data", "pagina": pagina, "tam_pagina": TAM_PAGINA}
        if ufs:
            params["ufs"] = list(ufs)   # parâmetro repetido; vírgula devolve 0
        try:
            resp = session.get(SEARCH_URL, params=params, timeout=timeout)
        except Exception as e:
            raise BuscaPorOrgaoErro(f"PNCP não respondeu (página {pagina} de '{termo}'): {e}")
        if resp.status_code != 200:
            raise BuscaPorOrgaoErro(
                f"PNCP devolveu HTTP {resp.status_code} (página {pagina} de '{termo}').")
        try:
            payload = resp.json() or {}
        except ValueError:
            raise BuscaPorOrgaoErro(f"Resposta ilegível do PNCP (página {pagina} de '{termo}').")
        if not isinstance(payload, dict) or "items" not in payload:
            raise BuscaPorOrgaoErro("Formato inesperado da busca do PNCP (sem 'items').")
        itens = payload.get("items") or []
        registros.extend(itens)
        total = int(payload.get("total") or 0)
        if not itens or len(itens) < TAM_PAGINA or pagina * TAM_PAGINA >= total:
            return registros, False
        pagina += 1


def _partes_do_controle(controle: str):
    m = re.match(r"^(\d{14})-\d+-(\d+)/(\d{4})", str(controle or "").strip())
    if not m:
        return "", "", ""
    return m.group(1), m.group(3), (m.group(2).lstrip("0") or "0")


def _cliente(db):
    if not PNCP_DISPONIVEL:
        raise BuscaPorOrgaoErro("Cliente PNCP indisponível.")
    from .pncp_service import _cliente_com_cache
    return _cliente_com_cache(db)


def buscar(db, orgao: str, ufs: list[str] | None = None,
           ufs_permitidas: list[str] | None = None,
           client=None, vocab: Vocabulario | None = None,
           hoje: str | None = None) -> dict:
    """Ponto de entrada: editais abertos do órgão, item a item, classificados.

    `ufs_permitidas` (None = sem restrição) é o setor do consultor: a busca
    nunca olha fora dele, e o que vier de fora é descartado no pós-filtro.
    """
    hoje = hoje or date.today().isoformat()
    ufs_pedidas = [str(u).strip().upper() for u in (ufs or []) if str(u).strip()]
    if ufs_permitidas is not None:
        perm = {str(u).upper() for u in ufs_permitidas}
        ufs_pedidas = [u for u in ufs_pedidas if u in perm] or sorted(perm)
    ufs_set = set(ufs_pedidas)
    plano = resolver_consulta(db, orgao, ufs=ufs_pedidas or None)

    vocab = vocab if vocab is not None else carregar_vocabulario(db)
    proprio_cliente = client is None
    client = client or _cliente(db)
    try:
        # Fase 1 — editais abertos, uma consulta por termo.
        editais: dict[str, dict] = {}
        # Quem o PNCP devolveu e o filtro recusou — a tela mostra quando vier
        # vazio, para o usuário ver o nome que o PNCP usa (silêncio da fonte:
        # "não casou" precisa dizer COM O QUÊ não casou).
        recusados: dict[tuple, int] = {}
        truncado = False
        brutos = 0
        for termo in plano["termos"]:
            regs, trunc = buscar_abertos_do_termo(
                client.session, termo, ufs_pedidas or None,
                timeout=getattr(client, "timeout", 30.0))
            truncado = truncado or trunc
            brutos += len(regs)
            for it in regs:
                controle = str(it.get("numero_controle_pncp") or "")
                if not controle or controle in editais:
                    continue
                if not plano["aceita"](it):
                    k = (_so_digitos(it.get("orgao_cnpj")), str(it.get("orgao_nome") or ""),
                         str(it.get("unidade_codigo") or "").strip(), str(it.get("unidade_nome") or ""),
                         _norm(it.get("uf")))
                    recusados[k] = recusados.get(k, 0) + 1
                    continue
                uf = _norm(it.get("uf"))
                if ufs_set and uf and uf not in ufs_set:
                    continue
                fim = _data_iso(it.get("data_fim_vigencia"))
                if fim and fim < hoje:       # a API filtra; conferimos a data
                    continue
                editais[controle] = it

        # Fase 2 — itens de cada edital (cache T2.1), em paralelo.
        def _itens(controle):
            cnpj, ano, seq = _partes_do_controle(controle)
            if not (cnpj and ano and seq):
                return controle, []
            try:
                return controle, client.listar_itens(cnpj, ano, seq,
                                                     contexto=editais[controle]) or []
            except TypeError:  # cliente sem o parâmetro `contexto` (testes)
                return controle, client.listar_itens(cnpj, ano, seq) or []
            except Exception as e:
                logger.warning("Itens de %s indisponíveis: %s", controle, e)
                return controle, []

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            itens_por_edital = dict(pool.map(_itens, list(editais)))
    finally:
        if proprio_cliente:
            try:
                client.close()
            except Exception:
                pass

    # Fase 3 — classificação e montagem.
    linhas, resumo_editais = [], []
    contagem = {c: 0 for c in CLASSES}
    contagem["SEM_ITENS"] = 0
    unidades: dict[str, int] = {}
    for controle, it in editais.items():
        base = {
            "numero_controle": controle,
            "orgao": str(it.get("orgao_nome") or ""),
            "cnpj_orgao": _so_digitos(it.get("orgao_cnpj")),
            "unidade": str(it.get("unidade_nome") or ""),
            "uasg": str(it.get("unidade_codigo") or "").strip(),
            "uf": _norm(it.get("uf")),
            "municipio": str(it.get("municipio_nome") or ""),
            "modalidade": str(it.get("modalidade_licitacao_nome") or ""),
            "objeto": str(it.get("description") or "")[:1000],
            "titulo": str(it.get("title") or "")[:300],
            "abertura_proposta": _data_iso(it.get("data_inicio_vigencia")),
            "encerramento_proposta": _data_iso(it.get("data_fim_vigencia")),
            "data_publicacao": _data_iso(it.get("data_publicacao_pncp")),
            "valor_global": float(it.get("valor_global") or 0),
            "link": link_por_controle(controle, "Edital"),
        }
        rot_un = f"{base['unidade'] or base['orgao']} ({base['uasg']})" if base["uasg"] else (
            base["unidade"] or base["orgao"])
        unidades[rot_un] = unidades.get(rot_un, 0) + 1
        itens = itens_por_edital.get(controle) or []
        obj_med = objeto_e_de_medicamento(f"{base['objeto']} {base['titulo']}")
        por_classe = {c: 0 for c in CLASSES}
        if not itens:
            contagem["SEM_ITENS"] += 1
            linhas.append({**base, "numero_item": "", "descricao_item": "",
                           "quantidade": 0, "valor_unitario": 0, "valor_total_item": 0,
                           "sigiloso": False,
                           "classe": "SEM_ITENS", "motivo": "", "moleculas": "",
                           "fontes": ""})
        for item in itens:
            classe, casadas, motivo = classificar_item(item, vocab, obj_med)
            por_classe[classe] += 1
            contagem[classe] += 1
            fontes = sorted({f for m in casadas for f in vocab.fontes.get(m, ())})
            linhas.append({
                **base,
                "numero_item": item.get("numeroItem") or "",
                "descricao_item": str(item.get("descricao") or "")[:600],
                "quantidade": _num(item.get("quantidade")),
                "valor_unitario": _num(item.get("valorUnitarioEstimado")),
                "valor_total_item": _num(item.get("valorTotal")),
                "sigiloso": bool(item.get("orcamentoSigiloso")),
                "classe": classe,
                "motivo": motivo,
                "moleculas": "; ".join(casadas),
                "fontes": ", ".join(fontes),
            })
        resumo_editais.append({**{k: base[k] for k in (
            "numero_controle", "orgao", "unidade", "uasg", "uf", "objeto",
            "encerramento_proposta", "link")},
            "objeto_medicamento": obj_med,
            "itens": len(itens), "portfolio": por_classe["PORTFOLIO"],
            "medicamento": por_classe["MEDICAMENTO"], "outro": por_classe["OUTRO"],
            "sem_itens": not itens})

    avisos = list(plano["avisos"])
    if truncado:
        avisos.append(f"A busca do PNCP bateu no teto de {MAX_OFFSET:,} resultados — "
                      "há editais abertos que não vieram. Restrinja por UF.".replace(",", "."))
    if not editais:
        avisos.append("Nenhum edital com proposta aberta foi publicado por "
                      f"{plano['descricao']}"
                      + (f" em {', '.join(ufs_pedidas)}" if ufs_pedidas else "")
                      + ". Isso diz respeito SÓ a esse publicador — o mesmo órgão pode "
                        "publicar sob outro CNPJ.")
    return {
        "escopo": {"tipo": plano["tipo"], "descricao": plano["descricao"],
                   "termos": plano["termos"], "ufs": ufs_pedidas,
                   "vocabulario": len(vocab), "registros_brutos": brutos},
        "truncado": truncado,
        "avisos": avisos,
        "editais": sorted(resumo_editais,
                          key=lambda e: (e["encerramento_proposta"] or "9999", e["numero_controle"])),
        "unidades": [{"unidade": u, "editais": n}
                     for u, n in sorted(unidades.items(), key=lambda x: (-x[1], x[0]))],
        "contagem": contagem,
        "linhas": linhas,
        "recusados": [{"cnpj": c, "orgao": o, "uasg": u, "unidade": un, "uf": uf, "editais": n}
                      for (c, o, u, un, uf), n in sorted(recusados.items(),
                                                         key=lambda x: (-x[1], x[0]))[:15]],
    }


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


# ── Última busca por órgão (pedido do Luiz, 15/10/2026) ─────────────────────
#
# "Quando uma busca trouxer resultados, coloque na frente do nome do órgão a
# quantidade de editais achados na última busca." Guardamos só o RESUMO da
# última consulta de cada órgão — quantos editais abertos, quantos itens do
# portfólio e fora das listas, com DATA e UFs. O número é uma foto: edital
# encerra e outro abre, então a tela sempre mostra quando foi a busca. Nada
# aqui marca ausência nem apaga achado; é só um contador por órgão.

TABELA_ULTIMA = "busca_orgao_ultima"


def _garantir_tabela_ultima(conn) -> None:
    conn.execute(f"""CREATE TABLE IF NOT EXISTS {TABELA_ULTIMA} (
        chave TEXT PRIMARY KEY,
        editais INTEGER NOT NULL,
        portfolio INTEGER NOT NULL,
        medicamento INTEGER NOT NULL,
        ufs TEXT NOT NULL DEFAULT '',
        buscado_em TEXT NOT NULL)""")


def chave_do_orgao(orgao: str) -> str:
    """CNPJ (só dígitos) quando for CNPJ; "cnpj:uasg" para unidade escolhida;
    senão o texto normalizado."""
    if _RE_PARES.match(str(orgao or "")):
        # Mesmo conjunto em outra ordem é a mesma busca.
        return "+".join(f"{c}:{u}" for c, u in sorted(pares_da_escolha(orgao)))
    m = _RE_PAR.match(str(orgao or ""))
    if m:
        return f"{m.group(1)}:{m.group(2)}"
    d = _so_digitos(orgao)
    if re.fullmatch(r"[0-9./\- ]+", str(orgao or "").strip() or "x") and len(d) == 14:
        return d
    return _norm(orgao)


def gravar_ultima_busca(db, orgao: str, resultado: dict, quando: str | None = None) -> None:
    """Guarda o resumo da busca. Falha aqui nunca derruba a busca."""
    from datetime import datetime
    try:
        c = resultado.get("contagem") or {}
        editais = resultado.get("editais") or []
        conn = db.get_connection()
        try:
            _garantir_tabela_ultima(conn)
            conn.execute(
                f"INSERT INTO {TABELA_ULTIMA} (chave, editais, portfolio, medicamento, ufs, buscado_em) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(chave) DO UPDATE SET editais=excluded.editais, "
                "portfolio=excluded.portfolio, medicamento=excluded.medicamento, "
                "ufs=excluded.ufs, buscado_em=excluded.buscado_em",
                (chave_do_orgao(orgao), len(editais),
                 sum(1 for e in editais if e.get("portfolio")),
                 sum(1 for e in editais if e.get("medicamento")),
                 ",".join((resultado.get("escopo") or {}).get("ufs") or []),
                 quando or datetime.now().isoformat(timespec="minutes")))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Não gravou a última busca de %r: %s", orgao, e)


def ultimas_buscas(db) -> dict:
    """{chave: {editais, portfolio, medicamento, ufs, buscado_em}}."""
    conn = db.get_connection()
    try:
        _garantir_tabela_ultima(conn)
        return {r[0]: {"editais": r[1], "portfolio": r[2], "medicamento": r[3],
                       "ufs": r[4], "buscado_em": r[5]}
                for r in conn.execute(
                    f"SELECT chave, editais, portfolio, medicamento, ufs, buscado_em FROM {TABELA_ULTIMA}")}
    except Exception:
        return {}
    finally:
        conn.close()


# ── Autocomplete ────────────────────────────────────────────────────────────

def sugerir_unidades(db, texto: str, ufs: list[str] | None = None,
                     ufs_permitidas: list[str] | None = None, limite: int = 15) -> list[dict]:
    """PUBLICADORES (CNPJ + UASG) para o texto — a seção que vem PRIMEIRO na
    lista (16/10/2026: "direcionar sempre como prioridade o CNPJ/UASG do
    publicador").

    Ordem, e o selo `origem` que a tela mostra:
      escolha  — o que o usuário já escolheu para este texto nestas UFs;
      vinculo  — UASG aprovada dos clientes nossos que casam com o texto
                 (os 5+ CNPJs da SESA-CE viram UMA linha: 240001);
      nome     — unidades já vistas no PNCP cujo nome casa (igual primeiro).
    Com UF marcada e campo vazio, lista as unidades da UF com mais registros.
    """
    filtro_uf = [str(u).strip().upper() for u in (ufs or []) if str(u).strip()]
    if ufs_permitidas is not None:
        perm = {str(u).upper() for u in ufs_permitidas}
        filtro_uf = [u for u in filtro_uf if u in perm] or sorted(perm)
    tem_texto = len(_tokens(texto)) > 0 and len(_norm(texto)) >= 3
    conhecidos = {(p["cnpj"], p["uasg"]): p for p in publicadores_conhecidos(db)}
    saida: dict[str, dict] = {}

    def _add(p: dict, origem: str, **extra):
        chave = f"{p['cnpj']}:{p['uasg']}"
        if chave in saida:
            for k, v in extra.items():
                if k == "clientes":
                    saida[chave].setdefault("clientes", [])
                    saida[chave]["clientes"] += [c for c in v if c not in saida[chave]["clientes"]]
            return
        base = conhecidos.get((p["cnpj"], p["uasg"]), {})
        d = {"cnpj": p["cnpj"], "uasg": p["uasg"],
             "orgao": p.get("orgao") or base.get("orgao", ""),
             "unidade": p.get("unidade") or base.get("unidade", ""),
             "uf": p.get("uf") or base.get("uf", ""),
             "registros": p.get("registros") or base.get("registros", 0),
             "origem": origem, "chave": chave, "clientes": []}
        d.update(extra)
        saida[chave] = d

    if tem_texto:
        for a in aprendido(db, texto, filtro_uf):
            m = _RE_PAR.match(a["escolha"])
            if m:
                _add({"cnpj": m.group(1), "uasg": m.group(2)}, "escolha",
                     escolhido_em=a["ultima_em"], vezes=a["vezes"])
        for cli in _clientes_que_casam(db, texto, filtro_uf or None):
            for p in pares_do_cliente(db, cli["cnpj"]):
                _add(p, "vinculo", clientes=[cli["nome"]])
        for p in achar_publicadores(db, texto, ufs=filtro_uf or None, limite=limite):
            _add(p, "nome", exato=p.get("exato", False))
    elif filtro_uf:
        uf_set = set(filtro_uf)
        for p in publicadores_conhecidos(db):
            if p["uf"] in uf_set:
                _add(p, "nome")
            if len(saida) >= limite:
                break
    else:
        return []
    ultimas = ultimas_buscas(db)
    ordem = {"escolha": 0, "vinculo": 1, "nome": 2}
    lista = sorted(saida.values(), key=lambda d: (ordem[d["origem"]], not d.get("exato", False),
                                                  -int(d["registros"] or 0), d["chave"]))[:limite]
    for d in lista:
        d["ultima_busca"] = ultimas.get(chave_do_orgao(d["chave"]))
    return lista


def sugerir_orgaos(db, texto: str, ufs_permitidas: list[str] | None = None,
                   limite: int = 15, ufs: list[str] | None = None) -> list[dict]:
    """Clientes nossos cujo nome ou CNPJ contém o texto — com quantos vínculos
    de publicador aprovados cada um tem (0 = provável cegueira).

    `ufs` (pedido do Luiz, 15/10/2026): com UF marcada na tela, só aparecem
    órgãos daquelas UFs. Com UF marcada e texto vazio, lista os clientes da UF
    (os de mais linhas de contrato primeiro) — dá para escolher sem digitar.
    `ufs_permitidas` (setor do consultor) continua valendo por cima.
    """
    alvo = _norm(texto)
    dig = _so_digitos(texto)
    consulta = _tokens(texto)
    filtro_uf = {str(u).strip().upper() for u in (ufs or []) if str(u).strip()}
    tem_texto = len(alvo) >= 3 or len(dig) >= 4
    if not tem_texto and not filtro_uf:
        return []
    conn = db.get_connection()
    try:
        linhas = conn.execute(
            "SELECT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') AS c, "
            "MAX(orgao), UPPER(MAX(uf_cliente)), COUNT(*) "
            "FROM contratos WHERE TRIM(COALESCE(cnpj,'')) <> '' GROUP BY c").fetchall()
        try:
            vinc = dict(conn.execute(
                "SELECT cnpj_alvo, COUNT(*) FROM orgao_vinculos "
                "WHERE status='aprovado' AND ativo=1 GROUP BY cnpj_alvo").fetchall())
        except Exception:
            vinc = {}
    finally:
        conn.close()
    perm = {str(u).upper() for u in ufs_permitidas} if ufs_permitidas is not None else None
    ultimas = ultimas_buscas(db)
    saida = []
    for c, nome, uf, n in linhas:
        uf = (uf or "").strip().upper()
        if perm is not None and uf not in perm:
            continue
        if filtro_uf and uf not in filtro_uf:
            continue
        # Por PALAVRA (16/10/2026): "SECRETARIA DE ESTADO DE SAUDE" tem que
        # achar "SECR DE SAUDE DO ESTADO DO CEARA" — substring não achava.
        if tem_texto and not ((dig and len(dig) >= 4 and dig in (c or ""))
                              or (len(alvo) >= 3 and (alvo in _norm(nome)
                                                      or nome_casa(consulta, _tokens(nome))))):
            continue
        saida.append({"cnpj": c, "nome": nome or "", "uf": uf,
                      "contratos": n, "vinculos": int(vinc.get(c, 0)),
                      "ultima_busca": ultimas.get(c)})
    saida.sort(key=lambda s: (-s["contratos"], s["nome"]))
    saida = saida[:limite]
    # Quem PUBLICA por este cliente (vínculo de unidade aprovado) — a tela
    # mostra "publica como …" e quem escolhe o cliente já vai por ali.
    for s_ in saida:
        if s_["vinculos"]:
            s_["publica_como"] = [f"{p['unidade'] or p['orgao']} (UASG {p['uasg']})"
                                  for p in pares_do_cliente(db, s_["cnpj"])][:3]
    return saida
