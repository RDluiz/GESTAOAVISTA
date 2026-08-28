"""
REME — Relação de Medicamentos Essenciais e Responsabilidade de Aquisição.

O que é
-------
A REME estadual classifica cada medicamento numa faixa de **responsabilidade
de aquisição**:

    1A   compra centralizada pelo Ministério da Saúde
    1B   compra pelo estado, com repasse financeiro do MS
    2    compra e financiamento do estado
    SES  decisão própria da Secretaria Estadual (fora do CEAF federal)

Saber a faixa muda a leitura comercial de um item: 1A não passa por licitação
estadual, enquanto 2 e SES são compra do estado — é onde disputamos.

Como o casamento funciona
-------------------------
A REME usa a Denominação Comum Brasileira com o sal na frente ("Acetato de
desmopressina"), e a nossa base ora usa o sal, ora não ("DESMOPRESSINA",
"ACETATO DE DESMOPRESSINA"). `molecula_base` remove os sais dos dois lados até
sobrar a molécula, que é a chave.

Quando a mesma molécula tem faixas diferentes por apresentação — RITUXIMABE é
1A em 10 mg/mL e SES em 50 mg/mL — o desempate usa dose e forma, reaproveitando
o parser de `apresentacao.py`. Sem casamento seguro, devolvemos AMBIGUO em vez
de chutar.
"""
from __future__ import annotations

import logging
import re
import unicodedata

import pandas as pd

from .apresentacao import analisar as analisar_apresentacao, casar as casar_apresentacao

logger = logging.getLogger("oncoprod.reme")

#: Faixas válidas. Qualquer outro texto na coluna é ruído do PDF.
FAIXAS = ("1A", "1B", "2", "3", "SES")

#: Ordem em que as faixas aparecem quando combinadas ("1A/SES").
_ORDEM_FAIXA = {f: i for i, f in enumerate(FAIXAS)}


def combinar_faixas(faixas) -> str:
    """'1A/SES' — usado quando a molécula tem mais de uma faixa possível.

    O RITUXIMABE é 1A pelo PCDT de Artrite e SES pela ACP Oncologia, na MESMA
    apresentação de 10 mg/mL: o que separa é a indicação clínica, que não está
    na descrição do produto. Mostrar as duas é mais útil que esconder.
    """
    unicas = sorted({f for f in faixas if f}, key=lambda f: _ORDEM_FAIXA.get(f, 99))
    return "/".join(unicas)

#: Sais e ésteres que precedem a molécula na DCB. Removidos em cascata, porque
#: existem nomes com dois ("Succinato de metoprolol", "Cloridrato de ...").
_SAIS = (
    "ACETATO", "CLORIDRATO", "DICLORIDRATO", "SUCCINATO", "MESILATO", "SULFATO",
    "FOSFATO", "MALEATO", "DIMALEATO", "TARTARATO", "HEMITARTARATO",
    "HIDROGENOTARTARATO", "BROMIDRATO", "BROMETO", "DIPROPIONATO", "VALERATO",
    "CITRATO", "FUMARATO", "HEMIFUMARATO", "OXALATO", "BESILATO", "ESILATO",
    "LACTATO", "NITRATO", "PAMOATO", "ETEXILATO", "UNDECILATO", "ENANTATO",
    "DECANOATO", "PALMITATO", "CIPIONATO", "PROPIONATO", "BUTIRATO", "CARBONATO",
    "GLUCONATO", "ESTOLATO", "ESTEARATO", "TOSILATO", "DITOSILATO", "DIMESILATO",
    "TRIFENATATO", "MALATO", "LEVOMALATO", "FENDIZOATO", "DIASPARTATO",
    "XINAFOATO", "ISETIONATO", "EMBONATO", "SODICO", "CALCICO", "POTASSICO",
    "DISSODICO", "FUROATO", "IODETO", "CLORETO",
)
_RE_SAL = re.compile(r"^(?:" + "|".join(_SAIS) + r")\s+DE\s+")

#: Sufixos que não fazem parte da molécula ("TACROLIMO MONOIDRATADO"). O
#: adjetivo concorda em gênero com o nome que precede — "LOSARTANA POTÁSSICA"
#: (feminino) tanto quanto "TACROLIMO MONOIDRATADO" (masculino) — por isso as
#: duas formas de cada sufixo, senão a mesma molécula não bate consigo mesma
#: quando o gênero muda entre uma planilha e outra (ou entre os componentes
#: de uma combinação).
_RE_SUFIXO = re.compile(
    r"\s+(MONOIDRATAD[OA]|DIIDRATAD[OA]|TRIIDRATAD[OA]|ANIDR[OA]|SODIC[OA]|"
    r"CALCIC[OA]|POTASSIC[OA]|DISSODIC[OA])$")

#: Contraíon no FIM do nome ("MONTELUCASTE DE SODIO" → MONTELUCASTE). É uma
#: regra separada da dos prefixos de propósito: aqui a molécula vem primeiro, e
#: aplicar a regra de prefixo deixaria "SODIO" como se fosse o princípio ativo.
#: MOFETILA fica de fora — "MICOFENOLATO DE MOFETILA" é o nome completo.
_RE_CONTRAION = re.compile(
    r"\s+DE\s+(SODIO|POTASSIO|CALCIO|MAGNESIO|ZINCO|AMONIO|MEGLUMINA|LISINA|"
    r"DIETILAMINA|TROMETAMOL|COLINA|ARGININA|BETADEX)$")


def _norm(texto) -> str:
    if texto is None:
        return ""
    n = unicodedata.normalize("NFKD", str(texto))
    s = "".join(c for c in n if not unicodedata.combining(c)).upper()
    return re.sub(r"\s+", " ", s).strip()


def _sem_sal(s: str) -> str:
    """Aplica a remoção de sal/hidratação a UM ingrediente isolado."""
    anterior = None
    while anterior != s:
        anterior = s
        s = _RE_SAL.sub("", s).strip()
        s = _RE_CONTRAION.sub("", s).strip()
        s = _RE_SUFIXO.sub("", s).strip()
    return s


def molecula_base(texto) -> str:
    """Molécula sem sal nem hidratação — a chave de casamento entre as bases.

    'Acetato de desmopressina' → 'DESMOPRESSINA'
    'TACROLIMO MONOIDRATADO'   → 'TACROLIMO'

    Combinações (dois ou mais ativos com "+") são tratadas como **1 item
    só**: cada ativo tem o sal removido individualmente, e o resultado sai
    ordenado alfabeticamente e reunido de novo com " + ". Isso garante que
    'VALSARTANA + SACUBITRIL SODICO' e 'CLORIDRATO DE SACUBITRIL + VALSARTANA'
    caiam na mesma chave — sem isso, a mesma combinação vira duas moléculas
    diferentes só por causa da ordem ou da grafia do sal na planilha.
    """
    s = _norm(texto)
    if "+" in s:
        partes = sorted({_sem_sal(p.strip()) for p in s.split("+") if p.strip()})
        combinada = " + ".join(p for p in partes if p)
        return combinada or _norm(texto)
    return _sem_sal(s) or _norm(texto)   # nunca devolve vazio


# ═════════════════════════════════════════════════════════════════════════════
# Importação do PDF
# ═════════════════════════════════════════════════════════════════════════════

# ── Layouts reconhecidos ─────────────────────────────────────────────────────
#
# Três listas, três formatos. O que muda não é só a ordem das colunas: cada uma
# responde uma pergunta diferente, e por isso elas se somam em vez de competir.
#
#   RENAME (MS)   base nacional. Componente de financiamento, grupo do CEAF,
#                 modalidade em oncologia, ATC e AWaRe. É a única que classifica
#                 oncológicos — 40% dos nossos itens dependem dela.
#   REMEME (ES)   acrescenta a Lista Estadual Complementar (o que o estado banca
#                 por conta) e declara o comprador: União/Estado/Município.
#   REME (PB)     acrescenta o que a PB decide como "SES".
LAYOUT_RENAME, LAYOUT_REMEME, LAYOUT_REME = "rename", "rememe", "reme"

#: Menor vence quando duas listas divergem sobre a mesma molécula.
PRIORIDADE = {LAYOUT_RENAME: 1, LAYOUT_REMEME: 2, LAYOUT_REME: 3}


def detectar_layout(cabecalho: list[str]) -> str | None:
    """Descobre de qual lista é o PDF pelos títulos das colunas."""
    txt = _norm(" ".join(cabecalho))
    if "CLASSIFICACAO" in txt and "ATC" in txt:
        return LAYOUT_RENAME
    if "COMPONENTE DA ASSISTENCIA FARMACEUTICA" in txt and "DISPONIBILIDADE" in txt:
        return LAYOUT_REMEME
    if "RESPONSABILIDADE DE AQUISICAO" in txt or "RESPONSABILIDADE DE FINANCIAMENTO" in txt:
        return LAYOUT_REME
    return None


def _linha_rename(c: list[str], dcb: str, forma: str) -> dict | None:
    """DCB | forma | concentração | componente | grupo | oncologia | ATC | AWaRe | obs"""
    componente = c[3].strip()
    if not componente:
        return None
    grupo = _norm(c[4])
    return {
        "dcb": dcb, "concentracao": c[2], "forma": forma,
        "componente": componente,
        "aquisicao": grupo if grupo in FAIXAS else "",
        "oncologia": c[5].strip() if len(c) > 5 else "",
        "atc": c[6].strip() if len(c) > 6 else "",
        "aware": c[7].strip() if len(c) > 7 else "",
        "documento": (c[8] if len(c) > 8 else "")[:400],
        "financiamento": "", "comprador": "",
    }


def _linha_rememe(c: list[str], dcb: str, forma: str) -> dict | None:
    """DCB | apresentação | componente | disponibilidade | documento | comprador"""
    comprador = _norm(c[5]) if len(c) > 5 else ""
    componente = c[2].strip()
    if comprador not in ("UNIAO", "ESTADO", "MUNICIPIO") and not componente:
        return None
    grupo = ""
    m = re.search(r"GRUPO\s*(1A|1B|2)", _norm(componente))
    if m:
        grupo = m.group(1)
    return {
        "dcb": dcb, "concentracao": c[1], "forma": c[1],
        "componente": re.sub(r"\s*\(.*", "", componente).strip(),
        "aquisicao": grupo,
        "comprador": comprador if comprador in ("UNIAO", "ESTADO", "MUNICIPIO") else "",
        "documento": (c[4] if len(c) > 4 else "")[:400],
        "oncologia": "", "atc": "", "aware": "", "financiamento": "",
    }


def _linha_reme(c: list[str], dcb: str, forma: str) -> dict | None:
    """DCB | concentração | forma | aquisição (1A/1B/2/SES) | financiamento | doc"""
    aquisicao = _norm(c[3])
    if aquisicao not in FAIXAS:
        return None
    return {
        "dcb": dcb, "concentracao": c[1], "forma": c[2],
        "aquisicao": aquisicao,
        "financiamento": _norm(c[4]) if len(c) > 4 else "",
        "documento": (c[5] if len(c) > 5 else "")[:400],
        "componente": "", "oncologia": "", "atc": "", "aware": "", "comprador": "",
    }


_MONTADORES = {LAYOUT_RENAME: _linha_rename,
               LAYOUT_REMEME: _linha_rememe,
               LAYOUT_REME: _linha_reme}


def extrair_pdf(caminho: str, layout: str | None = None) -> tuple[list[dict], str]:
    """Lê a tabela de medicamentos de um PDF, detectando o formato sozinho.

    Nas três listas a DCB fica numa célula mesclada que vale para várias
    apresentações; o nome é arrastado para baixo até aparecer outro. A RENAME
    faz o mesmo com a forma farmacêutica.

    Devolve (linhas, layout_detectado).
    """
    try:
        import pdfplumber
    except ImportError as e:
        raise RuntimeError("pdfplumber não instalado. Rode: pip install pdfplumber") from e

    linhas: list[dict] = []
    dcb = forma = ""
    with pdfplumber.open(caminho) as pdf:
        for pagina in pdf.pages:
            for tabela in (pagina.extract_tables() or []):
                for bruta in tabela:
                    if not bruta or len(bruta) < 5:
                        continue
                    c = [(x or "").replace("\n", " ").strip() for x in bruta]

                    if _norm(c[0]).startswith("DENOMINACAO"):
                        layout = layout or detectar_layout(c)
                        continue                       # cabeçalho, repete por página
                    if _norm(c[0]).startswith(("REMEME", "ELENCO", "RENAME")):
                        continue
                    if not layout:
                        continue                       # ainda não sabemos ler

                    if c[0]:
                        dcb = c[0]
                    if layout == LAYOUT_RENAME and len(c) > 1 and c[1]:
                        forma = c[1]
                    if not dcb:
                        continue

                    reg = _MONTADORES[layout](c, dcb, forma)
                    if reg:
                        reg["dcb_base"] = molecula_base(dcb)
                        linhas.append(reg)
    return linhas, (layout or "")


# ── Quem efetivamente compra ────────────────────────────────────────────────
#
# A REMEME declara o comprador; RENAME e REME não. Mas dá para deduzir do
# componente e do grupo, e essa é a informação comercial mais direta: diz a
# quem se vende. O caso que mais importa aqui é o oncológico DESCENTRALIZADO —
# o hospital compra e é ressarcido por APAC, então existe venda; no
# CENTRALIZADO o Ministério compra e não há disputa local.
COMPRADOR_UNIAO = "UNIÃO"
COMPRADOR_ESTADO = "ESTADO"
COMPRADOR_MUNICIPIO = "MUNICÍPIO"
COMPRADOR_HOSPITAL = "HOSPITAL"


def derivar_comprador(componente: str, grupo: str, oncologia: str) -> str:
    """Deduz o ente comprador. Devolve '' quando não dá para afirmar."""
    comp = _norm(componente)
    onc = _norm(oncologia)
    grupo = _norm(grupo)

    if "ONCOLOGICO" in comp:
        if onc.startswith("CENTRALIZADO") or "ATA DE NEGOCIACAO" in onc:
            return COMPRADOR_UNIAO
        if onc.startswith("DESCENTRALIZADO"):
            return COMPRADOR_HOSPITAL
        return COMPRADOR_HOSPITAL          # oncologia sem modalidade é APAC
    if "PROCEDIMENTO HOSPITALAR" in comp:
        return COMPRADOR_HOSPITAL
    if "ESPECIALIZADO" in comp:
        if grupo == "1A":
            return COMPRADOR_UNIAO
        if grupo in ("1B", "2"):
            return COMPRADOR_ESTADO
        return COMPRADOR_ESTADO
    if "ESTRATEGICO" in comp:
        return COMPRADOR_UNIAO
    if "BASICO" in comp:
        return COMPRADOR_MUNICIPIO
    # Sem componente, o grupo do CEAF ainda diz alguma coisa.
    if grupo == "1A":
        return COMPRADOR_UNIAO
    if grupo in ("1B", "2", "SES"):
        return COMPRADOR_ESTADO
    return ""


#: Nome padrão de cada fonte, usado quando o usuário não informa.
NOMES_FONTE = {LAYOUT_RENAME: "RENAME (MS)",
               LAYOUT_REMEME: "REMEME (ES)",
               LAYOUT_REME: "REME (PB)"}


def importar(db, caminho: str, fonte: str | None = None) -> dict:
    """Importa uma lista de um PDF, detectando qual das três é.

    Cada fonte é substituída por inteiro na reimportação, e as três convivem —
    a classificação depois resolve por prioridade.
    """
    linhas, layout = extrair_pdf(caminho)
    if not linhas:
        return {"ok": False, "itens": 0,
                "erro": "Nenhuma linha reconhecida. O PDF é da RENAME, REMEME ou REME?"}

    fonte = fonte or NOMES_FONTE.get(layout, "Lista de medicamentos")
    prioridade = PRIORIDADE.get(layout, 9)

    for l in linhas:
        # Dose e forma normalizadas desempatam as DCBs com faixas diferentes.
        apres = analisar_apresentacao(f"{l.get('concentracao','')} {l.get('forma','')}")
        l["dose_mg"] = apres.dose_mg
        l["forma_norm"] = apres.forma
        l["prolongada"] = 1 if apres.prolongada else 0
        l["fonte"] = fonte
        l["prioridade"] = prioridade
        if not l.get("comprador"):
            l["comprador"] = derivar_comprador(
                l.get("componente", ""), l.get("aquisicao", ""), l.get("oncologia", ""))

    cols = ["dcb", "dcb_base", "concentracao", "forma", "dose_mg", "forma_norm",
            "prolongada", "aquisicao", "financiamento", "documento",
            "componente", "oncologia", "atc", "aware", "comprador",
            "prioridade", "fonte"]
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        # Remove por fonte E por prioridade: a prioridade identifica o layout,
        # então uma reimportação limpa também o que entrou antes com o rótulo
        # errado, sem deixar a mesma lista duplicada sob dois nomes.
        cur.execute("DELETE FROM reme_itens WHERE fonte=? OR prioridade=?",
                    (fonte, prioridade))
        cur.executemany(
            f"INSERT OR REPLACE INTO reme_itens ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            [[l.get(c) for c in cols] for l in linhas],
        )
        conn.commit()
    finally:
        conn.close()

    invalidar_cache_classificacao()

    return {
        "ok": True,
        "itens": len(linhas),
        "moleculas": len({l["dcb_base"] for l in linhas}),
        "fonte": fonte,
        "layout": layout,
    }


# ═════════════════════════════════════════════════════════════════════════════
# Classificação dos nossos contratos
# ═════════════════════════════════════════════════════════════════════════════

def carregar_tabela(db, fonte: str | None = None) -> pd.DataFrame:
    conn = db.get_connection()
    try:
        if fonte:
            return pd.read_sql_query(
                "SELECT * FROM reme_itens WHERE fonte=?", conn, params=[fonte])
        return pd.read_sql_query("SELECT * FROM reme_itens", conn)
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()


def _primeiro(serie) -> str:
    """Primeiro valor não vazio de uma coluna, já ordenada por prioridade."""
    for v in serie:
        if v not in (None, "") and str(v).strip():
            return str(v).strip()
    return ""



# ── Cache do mapa de classificação ──────────────────────────────────────────
#
# mapa_classificacao() é chamada a cada listagem de contratos/vendas/reservas
# (via anexar_por_principio/anexar_por_produto) — e reconstruía a classificação
# inteira toda vez: ~0,9s lendo reme_itens + agrupando por molécula, só para
# classificar itens que na prática mudam raramente (a REME é reimportada de
# vez em quando, não a cada busca). Isso empacava a aba Contratos a cada
# filtro. Cache por ASSINATURA (nº de linhas + maior rowid de reme_itens),
# mesmo padrão usado no cache de contratos — não depende de lembrar de invalidar.
import threading as _threading
_classif_cache: dict = {"sig": None, "fonte": None, "mapa": None}
_classif_lock = _threading.Lock()


def _assinatura_reme(db, fonte: str | None) -> tuple | None:
    try:
        conn = db.get_connection()
        try:
            if fonte:
                return conn.execute(
                    "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM reme_itens WHERE fonte=?",
                    (fonte,),
                ).fetchone()
            return conn.execute(
                "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM reme_itens"
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return None


def invalidar_cache_classificacao() -> None:
    """Força mapa_classificacao() a recalcular na próxima chamada.

    Rede de segurança: a assinatura já se corrige sozinha a cada escrita em
    reme_itens, então isto é opcional — mas deixa a invalidação explícita
    depois de uma reimportação, sem depender só da assinatura.
    """
    with _classif_lock:
        _classif_cache["sig"] = None
        _classif_cache["mapa"] = None


def mapa_classificacao(db, fonte: str | None = None) -> dict:
    """Classificação consolidada por molécula, resolvida em camadas.

    A RENAME é a base (prioridade 1); as estaduais entram por cima só onde
    acrescentam — Lista Estadual Complementar do ES, decisões "SES" da PB e o
    comprador declarado. Ordenar por prioridade e pegar o primeiro valor não
    vazio de cada campo faz essa composição sem precisar de regra por campo.
    """
    sig = _assinatura_reme(db, fonte)
    if sig is not None:
        with _classif_lock:
            if (_classif_cache["sig"] == sig and _classif_cache["fonte"] == fonte
                    and _classif_cache["mapa"] is not None):
                return _classif_cache["mapa"]

    df = carregar_tabela(db, fonte)
    if df.empty:
        return {}

    if "prioridade" not in df.columns:
        df["prioridade"] = 9
    df = df.sort_values(["prioridade", "dcb"], kind="stable")

    mapa: dict[str, dict] = {}
    for base, grupo in df.groupby("dcb_base", sort=False):
        # Faixa do CEAF: só as linhas da fonte de maior prioridade que declara
        # alguma. Misturar RENAME e estaduais criaria ambiguidade artificial.
        com_faixa = grupo[grupo["aquisicao"].astype(str).str.strip() != ""]
        if not com_faixa.empty:
            melhor = com_faixa["prioridade"].min()
            com_faixa = com_faixa[com_faixa["prioridade"] == melhor]
        faixas = {f for f in com_faixa.get("aquisicao", []) if f}

        mapa[base] = {
            "faixa": next(iter(faixas)) if len(faixas) == 1 else "",
            "faixas_possiveis": combinar_faixas(faixas),
            "ambigua": len(faixas) > 1,
            "dcb": grupo.iloc[0]["dcb"],
            "componente": _primeiro(grupo.get("componente", [])),
            "oncologia": _primeiro(grupo.get("oncologia", [])),
            "atc": _primeiro(grupo.get("atc", [])),
            "aware": _primeiro(grupo.get("aware", [])),
            "comprador": _primeiro(grupo.get("comprador", [])),
            "financiamento": _primeiro(grupo.get("financiamento", [])),
            "documento": _primeiro(grupo.get("documento", [])),
            "fonte": grupo.iloc[0]["fonte"] or "",
            "fontes": sorted({f for f in grupo["fonte"] if f}),
            "apresentacoes": (com_faixa if not com_faixa.empty else grupo)[
                ["concentracao", "forma", "dose_mg", "forma_norm",
                 "prolongada", "aquisicao"]
            ].to_dict(orient="records"),
        }

    if sig is not None:
        with _classif_lock:
            _classif_cache["sig"] = sig
            _classif_cache["fonte"] = fonte
            _classif_cache["mapa"] = mapa

    return mapa


def classificar(principio_ativo, descricao, mapa: dict) -> dict:
    """Faixa de responsabilidade de um item de contrato.

    Devolve {faixa, nivel, dcb, fonte}. `nivel` diz o quanto confiar:
        'molecula'  a molécula inteira tem uma faixa só
        'exato'     desempatado por dose e forma
        'inferido'  desempatado por dose, com a forma ausente de um lado
        'ambiguo'   a molécula tem faixas diferentes e não deu para decidir
        ''          fora da REME
    """
    base = molecula_base(principio_ativo)
    info = mapa.get(base)
    if not info:
        return {"faixa": "", "nivel": "", "dcb": "", "fonte": "",
                "componente": "", "comprador": "", "oncologia": "", "atc": ""}

    comum = {"dcb": info["dcb"], "fonte": info["fonte"],
             "financiamento": info["financiamento"], "documento": info["documento"],
             "componente": info.get("componente", ""),
             "comprador": info.get("comprador", ""),
             "oncologia": info.get("oncologia", ""),
             "atc": info.get("atc", ""), "aware": info.get("aware", "")}

    if not info["ambigua"]:
        return {"faixa": info["faixa"], "nivel": "molecula", **comum}

    # Molécula com mais de uma faixa: desempata pela apresentação.
    apres = info["apresentacoes"]
    candidatos = [
        analisar_apresentacao(f"{a['concentracao']} {a['forma']}") for a in apres
    ]
    idx, nivel = casar_apresentacao(analisar_apresentacao(descricao), candidatos)
    if idx is None:
        # Não deu para desempatar: mostra as faixas possíveis ("1A/SES") em vez
        # de esconder a informação atrás de um rótulo genérico.
        return {"faixa": info["faixas_possiveis"], "nivel": "ambiguo", **comum}
    return {"faixa": apres[idx]["aquisicao"], "nivel": nivel, **comum}


def _chave_produto(texto) -> str:
    """Só letras e dígitos — absorve diferenças de espaço e pontuação."""
    return re.sub(r"[^A-Z0-9]", "", _norm(texto))


def mapa_produto_principio(db) -> dict:
    """{descrição comercial: princípio ativo}, tirado da base de contratos.

    Vendas e reservas guardam só o nome comercial ("MABTHERA 500MG FR.50ML"),
    sem princípio ativo. Como as mesmas descrições aparecem em contratos, a
    tradução sai de lá — cobre 98% das linhas de vendas e 100% das de reservas.
    """
    conn = db.get_connection()
    try:
        df = pd.read_sql_query("""
            SELECT descricao, principio_ativo
            FROM contratos
            WHERE TRIM(COALESCE(descricao,'')) <> ''
              AND TRIM(COALESCE(principio_ativo,'')) <> ''
            GROUP BY descricao, principio_ativo
        """, conn)
    except Exception:
        return {}
    finally:
        conn.close()
    if df.empty:
        return {}
    saida: dict[str, str] = {}
    for descricao, pa in zip(df["descricao"], df["principio_ativo"]):
        saida.setdefault(_chave_produto(descricao), pa)
    return saida


def classificar_produtos(db, produtos, fonte: str | None = None) -> list[dict]:
    """Classifica uma lista de descrições comerciais (vendas / reservas).

    Faz a ponte descrição → princípio ativo antes de aplicar a REME. Quando a
    descrição não existe em contratos, não há como saber a molécula e a linha
    fica sem faixa — em vez de adivinhar pelo nome de marca.
    """
    produtos = list(produtos)
    mapa = mapa_classificacao(db, fonte)
    if not mapa:
        return [{"faixa": "", "nivel": "", "dcb": "", "fonte": "", "componente": "", "comprador": "", "oncologia": "", "atc": ""}] * len(produtos)

    traducao = mapa_produto_principio(db)
    vazio = {"faixa": "", "nivel": "", "dcb": "", "fonte": "", "componente": "", "comprador": "", "oncologia": "", "atc": ""}
    cache: dict[str, dict] = {}
    saida = []
    for p in produtos:
        k = _chave_produto(p)
        if k not in cache:
            pa = traducao.get(k)
            cache[k] = classificar(pa, p, mapa) if pa else dict(vazio)
        saida.append(cache[k])
    return saida


def classificar_series(db, principios, descricoes, fonte: str | None = None) -> list[dict]:
    """Classifica em lote — carrega o mapa uma vez só."""
    mapa = mapa_classificacao(db, fonte)
    if not mapa:
        return [{"faixa": "", "nivel": "", "dcb": "", "fonte": "", "componente": "", "comprador": "", "oncologia": "", "atc": ""}] * len(list(principios))
    return [classificar(p, d, mapa) for p, d in zip(principios, descricoes)]


# ═════════════════════════════════════════════════════════════════════════════
# Vigilância: moléculas a buscar sempre, nos órgãos escolhidos
# ═════════════════════════════════════════════════════════════════════════════

def listar_vigilancia(db) -> pd.DataFrame:
    conn = db.get_connection()
    try:
        return pd.read_sql_query(
            "SELECT * FROM pncp_vigilancia ORDER BY uf, orgao", conn)
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()


def salvar_vigilancia(db, cnpj: str, orgao: str = "", uf: str = "",
                      ativo: bool = True, observacao: str = "") -> bool:
    d = re.sub(r"\D", "", str(cnpj or ""))
    if len(d) != 14:
        return False
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO pncp_vigilancia (cnpj, orgao, uf, ativo, observacao) "
            "VALUES (?,?,?,?,?) ON CONFLICT(cnpj) DO UPDATE SET "
            "orgao=excluded.orgao, uf=excluded.uf, ativo=excluded.ativo, "
            "observacao=excluded.observacao",
            (d, orgao, _norm(uf), 1 if ativo else 0, observacao),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def remover_vigilancia(db, cnpj: str) -> bool:
    d = re.sub(r"\D", "", str(cnpj or ""))
    conn = db.get_connection()
    try:
        conn.execute("DELETE FROM pncp_vigilancia WHERE cnpj=?", (d,))
        conn.commit()
        return True
    finally:
        conn.close()


def alvos_de_vigilancia(db, fonte: str | None = None, apenas_sem_contrato: bool = False):
    """Pares (CNPJ, molécula) a buscar sempre, venha ou não de contrato nosso.

    Produz o produto cartesiano entre os órgãos vigiados e as moléculas da
    REME. `apenas_sem_contrato` deixa de fora o que a varredura normal já cobre.
    """
    vig = listar_vigilancia(db)
    if vig.empty:
        return []
    vig = vig[vig["ativo"] == 1]
    if vig.empty:
        return []

    reme = carregar_tabela(db, fonte)
    if reme.empty:
        return []
    moleculas = sorted({m for m in reme["dcb_base"] if m})

    ja_temos: set = set()
    if apenas_sem_contrato:
        conn = db.get_connection()
        try:
            df = pd.read_sql_query("""
                SELECT DISTINCT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') AS c,
                       principio_ativo
                FROM contratos WHERE TRIM(COALESCE(cnpj,'')) <> ''
            """, conn)
        finally:
            conn.close()
        if not df.empty:
            ja_temos = {(r.c, molecula_base(r.principio_ativo)) for r in df.itertuples()}

    pares = []
    for cnpj in vig["cnpj"]:
        for m in moleculas:
            if apenas_sem_contrato and (cnpj, m) in ja_temos:
                continue
            pares.append({"cnpj": cnpj, "principio_ativo": m})
    return pares
