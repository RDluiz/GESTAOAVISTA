"""
CATMAT — catálogo de materiais do Compras.gov.br (Onda 3, T3.1).

O QUE É E O QUE NÃO É
---------------------
Espelho local da classe **6505 ("Drogas e medicamentos")** do catálogo
federal. É dado de APOIO. Não é fonte de contratação, não muda o eixo da
busca e não encosta no matcher de produção (R2/R3 da Onda 3): a
`/api/search/` do PNCP continua sendo quem devolve contratações. O que o
CATMAT tem de interessante é o `nomePdm` — o princípio ativo canônico do
governo — que a §2.5 levantou como candidato a fonte de sinônimos. Se ele
serve ou não é o que a T3.2 vai MEDIR; esta carga só põe o dado ao alcance
da régua.

CONTRATO DA API — VALIDADO AO VIVO EM 02/09/2026
------------------------------------------------
Base: https://dadosabertos.compras.gov.br

  · Envelope: dict com `resultado` (array) + `totalRegistros` +
    `totalPaginas` + `paginasRestantes`. NÃO é `data` nem `items`.
  · `tamanhoPagina`: mínimo não documentado (5 devolve HTTP 400; 10
    funciona) e **teto real de 500** — 1000 devolve HTTP 400. Portanto
    12.372 itens custam **25 requisições**, dentro do teto da R7.
  · **Fim de coleção é HTTP 200 com `resultado` VAZIO e
    `paginasRestantes=0`** — e isto é o OPOSTO do `/atas` do PNCP, onde
    página além do fim devolvia HTTP 400. Quem copiar a condição de parada
    da Onda 2.5 para cá erra: aqui não vem 400 nenhum.
  · Volumes na 6505: 12.372 itens (6.736 com `statusItem=true`) e 1.892
    PDMs (1.582 com `statusPdm=true`). A literatura dizia 5.788/1.430 —
    está desatualizada.
  · A contagem **OSCILA entre chamadas** (12.372 e 12.359 com segundos de
    diferença). Nenhum aceite desta carga asserta igualdade exata.
  · `nomePdm` vem tanto no item quanto no PDM; `statusPdm` só vem no PDM.
  · Rate limit: **não medido** — o canal disponível na sessão em que este
    contrato foi validado tinha cache e não permitia medir cadência. Por
    isso a sessão nasce com backoff ligado, por precaução e não por
    medição.

A REGRA DA AUSÊNCIA (R11 + silêncio da fonte)
---------------------------------------------
Nenhum caminho deste módulo executa DELETE. Toda carga carimba `visto_em`
nas linhas que ENXERGOU. Só uma carga **íntegra** — que varreu a classe
inteira, sem `limite`, sem filtro de status e sem truncar — tem o direito
de carimbar `ausente_em` no que não viu. Carga parcial não tem opinião
sobre o que não olhou: a linha antiga fica exatamente como estava.
Item que reaparece tem o `ausente_em` zerado.

Este é o mesmo erro do "dia 366" da Onda 2.6 com outra roupa: apagar (ou
marcar) por ausência sem antes perguntar se a fonte chegou a olhar ali.
"""
import os
import sys
import logging
from datetime import datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

# A guarda de paginação da Onda 2.5 mora no cliente do PNCP. Reutilizada
# aqui de propósito (R8): este é o SEGUNDO lugar do projeto onde o bug do
# teto de página pode nascer. Se o import falhar, a carga RECUSA rodar —
# paginar sem a guarda é justamente o que produziu o item 101.
_RAIZ = Path(__file__).resolve().parent.parent
_MONITOR = _RAIZ / "COMPRAS" / "monitor_pncp"
try:
    if str(_MONITOR) not in sys.path:
        sys.path.insert(0, str(_MONITOR))
    from pncp_api import coletar_paginado  # type: ignore
    GUARDA_DISPONIVEL = True
except Exception as e:  # pragma: no cover - ambiente sem a pasta COMPRAS
    GUARDA_DISPONIVEL = False
    coletar_paginado = None  # type: ignore
    logger.warning("coletar_paginado indisponível (%s): a carga do CATMAT "
                   "vai recusar rodar.", e)

BASE = "https://dadosabertos.compras.gov.br"
EP_ITEM = "/modulo-material/4_consultarItemMaterial"
EP_PDM = "/modulo-material/3_consultarPdmMaterial"

#: Grupo 65 / classe 6505 = "Drogas e medicamentos".
CLASSE_MEDICAMENTOS = 6505

#: Teto REAL medido em 02/09/2026 (1000 → HTTP 400).
CATMAT_PAGE_SIZE = 500
#: 12.372 itens / 500 = 25 páginas. A folga cobre o catálogo crescer sem
#: mexer no código; a R7 (teto de ~50 requisições) continua respeitada.
CATMAT_MAX_PAGINAS = 40

TIMEOUT = 60

#: Kill-switch (R6): sem a flag, a carga recusa. Desligável sem deploy.
META_CATMAT_ATIVO = "catmat_carga_ativa"
ENV_CATMAT_ATIVO = "CATMAT_CARGA_ATIVA"

_VERDADEIRO = ("1", "true", "sim", "on", "ativa", "ativo")


class CargaParcial(Exception):
    """A página veio vazia mas a API ainda declarava páginas restantes.

    Anomalia, não fim de coleção. Sobe para `coletar_paginado`, que devolve
    o acumulado com `truncado=True` — e carga truncada não marca ausência.
    """


def carga_ativa(db=None) -> bool:
    """O kill-switch está ligado? (app_meta, ou variável de ambiente.)"""
    valor = os.environ.get(ENV_CATMAT_ATIVO)
    if valor is not None:
        return str(valor).strip().lower() in _VERDADEIRO
    if db is None:
        return False
    try:
        bruto = db.get_meta(META_CATMAT_ATIVO, "")
    except Exception:
        return False
    return str(bruto or "").strip().lower() in _VERDADEIRO


def _sessao() -> requests.Session:
    """Sessão com retry/backoff — mesma configuração do `PNCPClient`.

    Coletores públicos relatam a API federal como instável e lenta; e o
    rate limit deste host não foi medido. Backoff por precaução.
    """
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=0.8,
                  status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=frozenset(["GET"]),
                  respect_retry_after_header=True)
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.headers.update({"Accept": "application/json"})
    return s


def _fazer_pagina(sessao, endpoint: str, filtros: dict):
    """Devolve o `chamar(pagina, tamanho) -> (lista, total)` do paginador.

    O contrato de `coletar_paginado`: `total >= 0` significa "a fonte
    informa o total" — é o caso aqui, e a parada é por total. A guarda do
    `len(corpo) == tamanho_pagina` continua valendo como defesa em
    profundidade contra total mentiroso.
    """
    def chamar(pagina: int, tamanho: int):
        params = dict(filtros)
        params["pagina"] = pagina
        params["tamanhoPagina"] = tamanho
        r = sessao.get(BASE + endpoint, params=params, timeout=TIMEOUT)
        if r.status_code != 200:
            # Aqui um HTTP != 200 é erro de verdade: nesta API o fim de
            # coleção vem como 200 com lista vazia, nunca como 400.
            logger.warning("CATMAT %s página %s: HTTP %s", endpoint, pagina,
                           r.status_code)
            return None, -1
        corpo = r.json() or {}
        lista = corpo.get("resultado") or []
        total = int(corpo.get("totalRegistros") or 0)
        if not lista:
            restantes = corpo.get("paginasRestantes")
            if restantes in (0, "0", None):
                # Fim de coleção legítimo. Devolver total=0 faz o paginador
                # parar imediatamente com o que já acumulou, sem marcar
                # truncagem — que é o comportamento correto.
                return [], 0
            raise CargaParcial(
                f"página {pagina} vazia com paginasRestantes={restantes}")
        return lista, total
    return chamar


def _coletar(sessao, endpoint: str, filtros: dict, max_paginas: int):
    """(lista acumulada, truncado) para um endpoint do catálogo."""
    if not GUARDA_DISPONIVEL:
        raise RuntimeError(
            "coletar_paginado indisponível: a carga do CATMAT não roda sem a "
            "guarda de paginação da Onda 2.5 (R8).")
    return coletar_paginado(
        _fazer_pagina(sessao, endpoint, filtros),
        url=BASE + endpoint,
        tamanho_pagina=CATMAT_PAGE_SIZE,
        max_paginas=max_paginas,
    )


# ── Gravação ─────────────────────────────────────────────────────────────

def _agora() -> str:
    """Carimbo desta carga — COM microssegundos, e isso não é cosmético.

    `visto_em` é a IDENTIDADE da carga, não só a hora dela: `marcar_ausentes`
    marca o que não tem este carimbo exato. Com precisão de segundo, duas
    cargas seguidas (uma recarga logo depois da outra, ou a suíte de testes)
    compartilhariam o carimbo, e a segunda concluiria que já viu tudo —
    marcando ZERO ausência e escondendo a regra que este módulo existe para
    cumprir. O bug apareceu na primeira rodada da suíte, em 02/09/2026.
    """
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")


def gravar_itens(db, itens: list, visto_em: str) -> dict:
    """UPSERT dos itens. A API GANHA em toda coluna vinda dela (R1).

    `coletado_em` é preservado na atualização — é o primeiro contato com a
    linha, não o último. `ausente_em` volta a NULL: item que reaparece
    deixa de estar ausente.
    """
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        antes = cur.execute("SELECT COUNT(*) FROM catmat_itens").fetchone()[0]
        for it in itens:
            cur.execute("""
                INSERT INTO catmat_itens
                    (codigo_item, codigo_pdm, nome_pdm, codigo_classe,
                     codigo_grupo, descricao_item, status_item, codigo_ncm,
                     atualizado_fonte, coletado_em, visto_em, ausente_em)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL)
                ON CONFLICT(codigo_item) DO UPDATE SET
                    codigo_pdm       = excluded.codigo_pdm,
                    nome_pdm         = excluded.nome_pdm,
                    codigo_classe    = excluded.codigo_classe,
                    codigo_grupo     = excluded.codigo_grupo,
                    descricao_item   = excluded.descricao_item,
                    status_item      = excluded.status_item,
                    codigo_ncm       = excluded.codigo_ncm,
                    atualizado_fonte = excluded.atualizado_fonte,
                    visto_em         = excluded.visto_em,
                    ausente_em       = NULL
            """, (
                it.get("codigoItem"), it.get("codigoPdm"),
                str(it.get("nomePdm") or ""), it.get("codigoClasse"),
                it.get("codigoGrupo"), str(it.get("descricaoItem") or ""),
                1 if it.get("statusItem") else 0,
                str(it.get("codigo_ncm") or ""),
                str(it.get("dataHoraAtualizacao") or ""),
                visto_em, visto_em,
            ))
        conn.commit()
        depois = cur.execute("SELECT COUNT(*) FROM catmat_itens").fetchone()[0]
    finally:
        conn.close()
    return {"recebidos": len(itens), "novos": depois - antes, "total": depois}


def gravar_pdms(db, pdms: list, visto_em: str) -> dict:
    """UPSERT dos PDMs. Mesmas regras de `gravar_itens`."""
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        antes = cur.execute("SELECT COUNT(*) FROM catmat_pdm").fetchone()[0]
        for p in pdms:
            cur.execute("""
                INSERT INTO catmat_pdm
                    (codigo_pdm, nome_pdm, codigo_classe, codigo_grupo,
                     status_pdm, atualizado_fonte, coletado_em, visto_em,
                     ausente_em)
                VALUES (?,?,?,?,?,?,?,?,NULL)
                ON CONFLICT(codigo_pdm) DO UPDATE SET
                    nome_pdm         = excluded.nome_pdm,
                    codigo_classe    = excluded.codigo_classe,
                    codigo_grupo     = excluded.codigo_grupo,
                    status_pdm       = excluded.status_pdm,
                    atualizado_fonte = excluded.atualizado_fonte,
                    visto_em         = excluded.visto_em,
                    ausente_em       = NULL
            """, (
                p.get("codigoPdm"), str(p.get("nomePdm") or ""),
                p.get("codigoClasse"), p.get("codigoGrupo"),
                1 if p.get("statusPdm") else 0,
                str(p.get("dataHoraAtualizacao") or ""),
                visto_em, visto_em,
            ))
        conn.commit()
        depois = cur.execute("SELECT COUNT(*) FROM catmat_pdm").fetchone()[0]
    finally:
        conn.close()
    return {"recebidos": len(pdms), "novos": depois - antes, "total": depois}


def marcar_ausentes(db, tabela: str, classe: int, visto_em: str,
                    integra: bool) -> int:
    """Carimba `ausente_em` no que a carga ÍNTEGRA não viu. Nunca DELETE.

    `integra=False` marca ZERO linhas, de propósito e sem exceção: uma
    carga que não varreu a classe inteira não tem opinião sobre o que não
    olhou. Esta é a regra do silêncio da fonte escrita em código — e a
    única razão de este parâmetro ser obrigatório em vez de ter default.
    """
    if not integra:
        logger.info("CATMAT %s: carga não íntegra — nenhuma ausência marcada "
                    "(a fonte não olhou a classe inteira).", tabela)
        return 0
    if tabela not in ("catmat_itens", "catmat_pdm"):
        raise ValueError(f"tabela inesperada: {tabela}")
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            # `<>` e não `<`: o teste é de IDENTIDADE da carga ("esta
            # linha não foi vista por ESTA carga"), não de ordem no tempo.
            # Comparação por ordem depende da resolução do relógio; a de
            # identidade, não.
            f"UPDATE {tabela} SET ausente_em = ? "
            "WHERE codigo_classe = ? AND ausente_em IS NULL "
            "AND (visto_em IS NULL OR visto_em <> ?)",
            (visto_em, classe, visto_em))
        n = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    if n:
        logger.warning("CATMAT %s: %s linha(s) marcadas AUSENTES pela carga "
                       "íntegra de %s (não apagadas).", tabela, n, visto_em)
    return n


# ── Orquestração ─────────────────────────────────────────────────────────

def carregar_catmat(db, classe: int = CLASSE_MEDICAMENTOS,
                    limite: int | None = None, somente_ativos: bool = False,
                    sessao=None) -> dict:
    """Carga completa da classe. Devolve o resumo, não levanta em falha de rede.

    `limite` = máximo de PÁGINAS por endpoint (controle de custo, R7).
    `somente_ativos` filtra no servidor por `statusItem`/`statusPdm`.

    Qualquer um dos dois torna a carga PARCIAL, e carga parcial não marca
    ausência — é o mesmo motivo nos dois casos: ela não olhou a classe
    inteira.
    """
    if not carga_ativa(db):
        return {"ok": False, "motivo": "kill-switch desligado "
                f"({META_CATMAT_ATIVO} / {ENV_CATMAT_ATIVO})"}

    if limite is not None and limite < 1:
        # `limite or CATMAT_MAX_PAGINAS` transformaria 0 em carga COMPLETA —
        # zero é falsy. Um `--limite 0` pedindo "não baixe nada" viraria
        # silenciosamente uma carga inteira COM licença para marcar
        # ausência. Recusar é a única resposta segura.
        return {"ok": False, "motivo": f"limite inválido ({limite}): "
                                       "use 1 ou mais páginas, ou omita"}

    sessao = sessao or _sessao()
    max_paginas = min(limite, CATMAT_MAX_PAGINAS) if limite else CATMAT_MAX_PAGINAS
    escopo_completo = (limite is None) and not somente_ativos
    visto_em = _agora()

    filtros_item = {"codigoClasse": classe}
    filtros_pdm = {"codigoClasse": classe}
    if somente_ativos:
        filtros_item["statusItem"] = "true"
        filtros_pdm["statusPdm"] = "true"

    resumo = {"ok": True, "classe": classe, "visto_em": visto_em,
              "escopo_completo": escopo_completo}
    try:
        itens, trunc_i = _coletar(sessao, EP_ITEM, filtros_item, max_paginas)
        pdms, trunc_p = _coletar(sessao, EP_PDM, filtros_pdm, max_paginas)
    except Exception as e:
        logger.exception("CATMAT: carga falhou (%s)", e)
        return {"ok": False, "motivo": f"falha na coleta: {e}"}

    if not itens and not pdms:
        # Fonte muda. Pode ser rede, pode ser classe inexistente — o que NÃO
        # pode é virar "o catálogo inteiro sumiu". Sem esta parada, o
        # `bool(itens)` lá embaixo é a única coisa entre um timeout e uma
        # carga que marca as 12 mil linhas como ausentes de uma vez.
        return {"ok": False, "classe": classe,
                "motivo": "a fonte não devolveu nada: nada gravado, nenhuma "
                          "ausência marcada"}

    resumo["itens"] = gravar_itens(db, itens, visto_em)
    resumo["pdms"] = gravar_pdms(db, pdms, visto_em)
    resumo["truncado_itens"] = trunc_i
    resumo["truncado_pdms"] = trunc_p

    # Íntegra POR ENDPOINT: a carga de itens pode truncar sem que a de PDMs
    # trunque, e cada tabela responde pelo próprio silêncio.
    integra_i = escopo_completo and not trunc_i and bool(itens)
    integra_p = escopo_completo and not trunc_p and bool(pdms)
    resumo["ausentes_itens"] = marcar_ausentes(
        db, "catmat_itens", classe, visto_em, integra_i)
    resumo["ausentes_pdms"] = marcar_ausentes(
        db, "catmat_pdm", classe, visto_em, integra_p)
    resumo["integra_itens"] = integra_i
    resumo["integra_pdms"] = integra_p
    return resumo


#: Lixo do catálogo — entradas de `nomePdm` que não são princípio ativo.
#: Mesmo tratamento que a §2.5 deu ao D3: lista de exclusão, nunca DELETE no
#: dado. Levantadas na inspeção do catálogo em 02/09/2026.
#:
#: Elas importam para a MEDIÇÃO, não para a carga: se entrarem no
#: denominador da cobertura do Portão 1, o catálogo parece pior do que é —
#: e um portão reprovado por lixo de catálogo é um achado negativo falso.
PDM_EXCLUIDOS = (
    "MATERIAL FARMACOLOGICO", "MATERIAL PARA DESINFECCAO",
    "MASSA SUPOSITORIO", "ENTORPECENTE", "MEDICAMENTO HOMEOPATICO",
    "LYSOFORM", "DILUENTE DE VACINA", "SORO",
)

#: Padrões de desativação que o próprio catálogo escreve no nome do PDM
#: ("BEZAFIBRATO INATIVO TEM OUTRO", "ANLODIPINA BESILATO INATIVADO TEM
#: OUTRO"). Note que o nome ainda contém a molécula — por isso a exclusão é
#: por PADRÃO no nome, e não por `statusPdm`: há PDM ativo com nome sujo e
#: PDM inativo com nome limpo.
#: Comparados contra o nome já passado por `norm()` — MAIÚSCULO e SEM
#: ACENTO. Por isso "NAO USAR" e não "NÃO USAR": a versão acentuada nunca
#: casaria, e ficaria ali parecendo cobertura que não existe. O catálogo
#: escreve `FITOTERÁPICO ( NÃO USAR)`, que vira `FITOTERAPICO ( NAO USAR)`.
PDM_PADROES_LIXO = ("INATIVO TEM OUTRO", "INATIVADO TEM OUTRO",
                    "TEM OUTRO", "NAO USAR", "CANCELADO")


def e_lixo_pdm(nome: str) -> bool:
    """O `nomePdm` é entrada de catálogo, não princípio ativo?"""
    from services.molecula_norm import ident, norm
    n = norm(nome)
    i = ident(nome)
    if any(ident(x) == i for x in PDM_EXCLUIDOS):
        return True
    return any(p in n for p in PDM_PADROES_LIXO)


def nomes_pdm(db, classe: int = CLASSE_MEDICAMENTOS,
              somente_ativos: bool = False, incluir_ausentes: bool = False
              ) -> list[str]:
    """Nomes de PDM do catálogo local — a matéria-prima da T3.2."""
    sql = ("SELECT DISTINCT nome_pdm FROM catmat_pdm "
           "WHERE codigo_classe = ? AND TRIM(COALESCE(nome_pdm,'')) <> ''")
    params: list = [classe]
    if somente_ativos:
        sql += " AND status_pdm = 1"
    if not incluir_ausentes:
        sql += " AND ausente_em IS NULL"
    conn = db.get_connection()
    try:
        return [r[0] for r in conn.execute(sql, params)]
    finally:
        conn.close()
