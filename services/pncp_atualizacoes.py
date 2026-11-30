"""PNCP — "o que mudou desde ontem" (ADICIONADO em 23/11/2026, pedido do Luiz).

Por que existe
--------------
O vencedor e o preço de uma compra que o sistema já achou só eram descobertos
quando o par (órgão, molécula) voltava no rodízio da varredura — até ~27 dias
depois para a cauda (5.447 pares; 100 por valor todo dia + 200 em rodízio).
Medido em 23/11/2026: 2.667 INDEFINIDO + 2.058 SEM_VENCEDOR + 316 ABERTO sem
fornecedor, e 3.484 CONCORRENTE sem preço homologado em `pncp_cruzamentos`.

O PNCP publica, por dia, a lista de TUDO que mudou no país:
  /api/consulta/v1/contratacoes/atualizacao  (por modalidade, página ≤ 50)
  /api/consulta/v1/atas/atualizacao          (página ≤ 500)
  /api/consulta/v1/contratos/atualizacao     (página ≤ 500)
Medido na máquina do Luiz em 23/11/2026 (`scripts/medicoes/medir_fontes_lote_pncp.py`):
domingo 22/11 = 34 pregões, 83 dispensas, 44 atas, 82 contratos; `uf=PB` filtra;
sem resultado = HTTP 204.

O que esta rotina faz
---------------------
1. Lê dia a dia, do dia seguinte ao último lido (`app_meta`) até ontem. Na 1ª
   vez, os últimos `DIAS_PRIMEIRA_RODADA` dias. Nacional (27 UFs) — o que cada
   consultor VÊ continua filtrado na tela.
2. Fica SÓ com o que o sistema já acompanha: compras de `pncp_cruzamentos`
   (edital e compra de origem de contrato/empenho) e de `pncp_oportunidades`;
   contratos/empenhos de `pncp_cruzamentos`. O resto é descartado na hora —
   o banco não cresce com o PNCP inteiro.
3. Para essas:
   · contratação: situação (revogada/suspensa/anulada) e datas de proposta
     em cruzamentos e oportunidades — sem requisição extra;
   · ata: fim de vigência onde estava vazio;
   · contrato/empenho: fornecedor e fim de vigência onde estavam vazios;
   · relê os itens da compra (1 lista) e o RESULTADO só dos itens que temos
     sem fornecedor ou sem preço, e recalcula o status com a MESMA regra da
     varredura (`pncp_service.status_do_item`).

Regras da casa respeitadas
--------------------------
· Silêncio da fonte: erro de rede, 5xx, 403/429 ou JSON inválido NÃO é "não
  mudou". O dia só conta como lido se TODAS as páginas e TODAS as releituras
  vieram íntegras; senão a marca não avança e a próxima rodada refaz o dia
  (as gravações são idempotentes). 204/404 = resposta válida, sem dado.
· Nada é apagado; campo preenchido não é sobrescrito por vazio. Status só sai
  de ABERTO/INDEFINIDO/SEM_VENCEDOR (nunca rebaixa NOSSO/CONCORRENTE).
· Incremental: dado até ontem já lido não é relido.

CORRIGIDO em 24/11/2026 (medido no ATUALIZAR_TUDO de 24/11 e no sistema em 23/11)
---------------------------------------------------------------------------------
Antes: 1ª rodada voltava 30 dias; cada dia do PNCP nacional são ~6 mil compras +
~6 mil contratos em páginas de 50 (~45-50 min por dia). Rodou 2h36 para 3 dias
e parou num HTTP 503 na página 56 das dispensas de 28/10 — sem nova tentativa, e
as 55 páginas lidas iam fora (o dia recomeçava da página 1). Em 23/11 parou num
429 depois de 93 s. O atraso nunca diminuía.
Agora:
· 429/5xx/queda de rede: a MESMA página é pedida de novo (ESPERAS_REPETIR) antes
  de virar ErroFonte; ritmo mínimo entre pedidos (INTERVALO).
· Andamento do dia guardado página a página (META_ANDAMENTO, só os registros que
  acompanhamos): falha ou pausa continua da página em que parou.
· Limite de LIMITE_SEGUNDOS por rodada: pausa e continua na próxima (o agendador
  tenta de novo em 1 h); não prende o ATUALIZAR_TUDO por horas.
· Lê no máximo os últimos MAX_DIAS_ATRASO dias (decisão do Luiz, 24/11/2026).
  Dia mais antigo é PULADO, não lido: fica registrado em META_PULADOS e coberto
  pelo rodízio da varredura (pncp_service). Nada é apagado nem marcado ausente.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta

logger = logging.getLogger("oncoprod.pncp_atualizacoes")

PNCP_CONSULTA = "https://pncp.gov.br/api/consulta/v1"
PNCP_API = "https://pncp.gov.br/api/pncp/v1"

META_ULTIMO_DIA = "pncp_atualizacoes_ultimo_dia"
META_RESULTADO = "pncp_atualizacoes_resultado"
META_ANDAMENTO = "pncp_atualizacoes_andamento"
META_PULADOS = "pncp_atualizacoes_pulados"

#: Modalidades do PNCP (tabela de domínio /v1/modalidades: 1 Leilão eletrônico …
#: 6 Pregão eletrônico, 8 Dispensa, 9 Inexigibilidade, 12 Credenciamento …
#: 13 Leilão presencial). A consulta EXIGE a modalidade; modalidade vazia no dia
#: responde 204, que custa uma requisição curta.
MODALIDADES = tuple(range(1, 14))
PAGINA_CONTRATACOES = 50      # teto do endpoint
PAGINA_ATAS_CONTRATOS = 500   # teto do endpoint
ITENS_POR_PAGINA = 500
ITENS_MAX_PAGINAS = 10
MAX_PAGINAS_POR_CONSULTA = 400   # trava de segurança: 400 × 50 = 20 mil compras/modalidade/dia
#: Decisão do Luiz (24/11/2026): só os últimos dias; o mais antigo fica com o rodízio da varredura.
MAX_DIAS_ATRASO = 3
DIAS_PRIMEIRA_RODADA = MAX_DIAS_ATRASO
TIMEOUT = 90
#: Limite por rodada (s): pausa e continua na próxima. 0 = sem limite.
LIMITE_SEGUNDOS = 1800
#: Nova tentativa da mesma página: espera estes segundos antes de cada uma.
ESPERAS_REPETIR = (10, 30, 60)
STATUS_REPETIR = (429, 500, 502, 503, 504)
#: Pausa mínima entre pedidos (o PNCP devolveu 429 em 23/11/2026).
INTERVALO = 0.2
_dormir = time.sleep

#: Status que podem ganhar fornecedor/mudar com o resultado. NOSSO/CONCORRENTE
#: entram só para completar o PREÇO (o status deles não muda aqui).
STATUS_PENDENTES = ("ABERTO", "INDEFINIDO", "SEM_VENCEDOR")

_RE_CONTROLE = re.compile(r"^(\d{14})-(\d)-(\d+)/(\d{4})$")


class ErroFonte(Exception):
    """A fonte não respondeu de forma íntegra — o dia NÃO conta como lido."""


class Pausa(Exception):
    """Limite de tempo da rodada — o andamento fica guardado e a próxima continua."""


def _checar_prazo(prazo, relogio=time.monotonic) -> None:
    if prazo is not None and relogio() >= prazo:
        raise Pausa()


# ── utilidades ──────────────────────────────────────────────────────────────

def norm_controle(v) -> str:
    return re.sub(r"\s+", "", str(v or "")).strip()


def partes_controle(ncp: str):
    """'08761140000194-1-000113/2026' -> ('08761140000194', 2026, 113) ou None."""
    m = _RE_CONTROLE.match(norm_controle(ncp))
    if not m:
        return None
    return m.group(1), int(m.group(4)), int(m.group(3))


def _data(v) -> str:
    """'2026-11-25T08:00:00' -> '2026-11-25'; vazio fica vazio."""
    s = str(v or "").strip()
    return s[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", s) else ""


def _num(v):
    try:
        if v in (None, ""):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _vazio(v) -> bool:
    return v is None or str(v).strip() in ("", "0", "0.0", "None", "nan")


def nova_sessao():
    from services.dados_publicos.comum import nova_sessao as _ns
    return _ns()


def _get(sessao, url: str, params=None):
    """JSON (200), None (204/404 = não há) ou ErroFonte (qualquer outra coisa).
    429/5xx e queda de rede: tenta de novo (ESPERAS_REPETIR) antes de desistir."""
    for espera in (*ESPERAS_REPETIR, None):
        if INTERVALO:
            _dormir(INTERVALO)
        try:
            r = sessao.get(url, params=params, timeout=TIMEOUT)
        except Exception as e:  # noqa: BLE001 — rede: silêncio, não ausência
            if espera is None:
                raise ErroFonte(f"{url}: {type(e).__name__}: {e}") from e
            _dormir(espera)
            continue
        if r.status_code in STATUS_REPETIR and espera is not None:
            _dormir(espera)
            continue
        break
    if r.status_code in (204, 404):
        return None
    if r.status_code != 200:
        raise ErroFonte(f"{url} {params or ''}: HTTP {r.status_code}")
    if not (r.content or b"").strip():
        return None
    try:
        return r.json()
    except ValueError as e:
        raise ErroFonte(f"{url}: JSON inválido") from e


def _paginas(sessao, caminho: str, params: dict, tamanho: int, estado: dict | None = None, filtro=None,
             salvar=None, prazo=None, relogio=time.monotonic) -> list[dict]:
    """Todas as páginas de uma consulta /atualizacao. Parada pelo total declarado.
    `estado` {pagina, fim, regs, total}: continua de onde parou e é atualizado a
    cada página (com `salvar()`); `filtro` guarda só o que acompanhamos."""
    st = estado if estado is not None else {"pagina": 1, "fim": False, "regs": [], "total": 0}
    while not st["fim"]:
        _checar_prazo(prazo, relogio)
        pagina = st["pagina"]
        if pagina > MAX_PAGINAS_POR_CONSULTA:
            raise ErroFonte(f"{caminho} {params}: mais de {MAX_PAGINAS_POR_CONSULTA} páginas — dia não lido inteiro")
        j = _get(sessao, f"{PNCP_CONSULTA}/{caminho}", {**params, "pagina": pagina, "tamanhoPagina": tamanho})
        dados = (j.get("data") or [] if isinstance(j, dict) else []) if j else []
        dados = [d for d in dados if isinstance(d, dict)]
        st["total"] += len(dados)
        st["regs"].extend(d for d in dados if filtro is None or filtro(d))
        if not j:
            st["fim"] = True
        else:
            total_pag = int(j.get("totalPaginas") or 0) if isinstance(j, dict) else 0
            restantes = j.get("paginasRestantes") if isinstance(j, dict) else None
            if restantes is not None:
                st["fim"] = int(restantes or 0) <= 0
            else:
                st["fim"] = pagina >= total_pag or not dados
        st["pagina"] = pagina + 1
        if salvar:
            salvar()
    return st["regs"]


# ── leitura de um dia ───────────────────────────────────────────────────────

def _filtro(tipo: str, alvo: dict | None):
    if alvo is None:
        return None
    if tipo == "compras":
        return lambda c: norm_controle(c.get("numeroControlePNCP")) in alvo["compras"]
    if tipo == "atas":
        return lambda a: norm_controle(a.get("numeroControlePNCPCompra")) in alvo["compras"]
    return lambda c: (norm_controle(c.get("numeroControlePNCP")) in alvo["contratos"]
                      or norm_controle(c.get("numeroControlePncpCompra")) in alvo["compras"])


def ler_dia(sessao, dia: date, alvo: dict | None = None, andamento: dict | None = None, salvar=None,
            prazo=None, relogio=time.monotonic) -> dict:
    """As três listas do dia, completas, ou ErroFonte/Pausa. Com `alvo`, guarda só o
    que acompanhamos; `andamento` (do dia) faz continuar de onde parou."""
    d = dia.strftime("%Y%m%d")
    base = {"dataInicial": d, "dataFinal": d}
    andamento = andamento if andamento is not None else {}
    consultas = andamento.setdefault("consultas", {})
    plano = [(f"c{mod}", "contratacoes/atualizacao", {**base, "codigoModalidadeContratacao": mod},
              PAGINA_CONTRATACOES, "compras") for mod in MODALIDADES]
    plano += [("atas", "atas/atualizacao", base, PAGINA_ATAS_CONTRATOS, "atas"),
              ("contratos", "contratos/atualizacao", base, PAGINA_ATAS_CONTRATOS, "contratos")]
    out = {"compras": [], "atas": [], "contratos": [], "totais": {"compras": 0, "atas": 0, "contratos": 0}}
    for chave, caminho, params, tamanho, tipo in plano:
        st = consultas.setdefault(chave, {"pagina": 1, "fim": False, "regs": [], "total": 0})
        _paginas(sessao, caminho, params, tamanho, st, _filtro(tipo, alvo),
                 (lambda: salvar(andamento)) if salvar else None, prazo, relogio)
        out[tipo] += st["regs"]
        out["totais"][tipo] += st["total"]
    return out


# ── o que o sistema acompanha ───────────────────────────────────────────────

def acompanhados(conn) -> dict:
    compras, contratos = set(), set()
    for ncp, tipo, origem in conn.execute(
            "SELECT numero_controle_pncp, tipo, contratacao_origem FROM pncp_cruzamentos "
            "WHERE COALESCE(numero_controle_pncp,'')<>'' OR COALESCE(contratacao_origem,'')<>''"):
        n = norm_controle(ncp)
        if partes_controle(n) and n.split("-")[1] == "1":
            compras.add(n)
        elif n:
            contratos.add(n)
        o = norm_controle(origem)
        if partes_controle(o):
            compras.add(o)
    for (ncp,) in conn.execute("SELECT DISTINCT numero_controle FROM pncp_oportunidades "
                               "WHERE COALESCE(numero_controle,'')<>''"):
        n = norm_controle(ncp)
        if partes_controle(n):
            compras.add(n)
    return {"compras": compras, "contratos": contratos}


# ── aplicar ─────────────────────────────────────────────────────────────────

def _aplicar_compras(conn, registros: list[dict], rel: dict) -> None:
    """Situação e datas da contratação — vêm na própria lista, sem requisição extra."""
    for c in registros:
        ncp = norm_controle(c.get("numeroControlePNCP"))
        sit = str(c.get("situacaoCompraNome") or "").strip()
        enc = _data(c.get("dataEncerramentoProposta"))
        abe = _data(c.get("dataAberturaProposta"))
        if sit:
            n = conn.execute("UPDATE pncp_oportunidades SET situacao=? WHERE numero_controle=? "
                             "AND COALESCE(situacao,'')<>?", (sit, ncp, sit)).rowcount
            n += conn.execute("UPDATE pncp_cruzamentos SET situacao=? WHERE numero_controle_pncp=? "
                              "AND COALESCE(situacao,'')<>?", (sit, ncp, sit)).rowcount
            rel["situacoes_atualizadas"] += n
        if enc:
            n = conn.execute("UPDATE pncp_oportunidades SET encerramento_proposta=? WHERE numero_controle=? "
                             "AND COALESCE(encerramento_proposta,'')<>?", (enc, ncp, enc)).rowcount
            n += conn.execute("UPDATE pncp_cruzamentos SET encerramento_proposta=? WHERE numero_controle_pncp=? "
                              "AND COALESCE(encerramento_proposta,'')<>?", (enc, ncp, enc)).rowcount
            rel["prazos_atualizados"] += n
        if abe:
            conn.execute("UPDATE pncp_oportunidades SET abertura_proposta=? WHERE numero_controle=? "
                         "AND COALESCE(abertura_proposta,'')<>?", (abe, ncp, abe))
            conn.execute("UPDATE pncp_cruzamentos SET abertura_proposta=? WHERE numero_controle_pncp=? "
                         "AND COALESCE(abertura_proposta,'')<>?", (abe, ncp, abe))


def _aplicar_atas(conn, registros: list[dict], rel: dict) -> None:
    for a in registros:
        if a.get("cancelado") in (True, "true", 1):
            continue
        fim = _data(a.get("vigenciaFim"))
        compra = norm_controle(a.get("numeroControlePNCPCompra"))
        if fim and compra:
            rel["vigencias_preenchidas"] += conn.execute(
                "UPDATE pncp_cruzamentos SET fim_vigencia=? WHERE numero_controle_pncp=? "
                "AND COALESCE(fim_vigencia,'')=''", (fim, compra)).rowcount


def _aplicar_contratos(conn, registros: list[dict], rel: dict) -> None:
    for c in registros:
        ncp = norm_controle(c.get("numeroControlePNCP"))
        fim = _data(c.get("dataVigenciaFim"))
        ni = re.sub(r"\D", "", str(c.get("niFornecedor") or ""))
        nome = str(c.get("nomeRazaoSocialFornecedor") or "").strip()
        if fim:
            rel["vigencias_preenchidas"] += conn.execute(
                "UPDATE pncp_cruzamentos SET fim_vigencia=? WHERE numero_controle_pncp=? "
                "AND COALESCE(fim_vigencia,'')=''", (fim, ncp)).rowcount
        if ni or nome:
            rel["fornecedores_preenchidos"] += conn.execute(
                "UPDATE pncp_cruzamentos SET fornecedor=?, cnpj_fornecedor=? WHERE numero_controle_pncp=? "
                "AND COALESCE(fornecedor,'')='' AND COALESCE(cnpj_fornecedor,'')=''",
                (nome, ni, ncp)).rowcount


def _linhas_pendentes(conn, compra: str) -> list:
    return conn.execute(
        "SELECT id, numero_item, status, fornecedor, cnpj_fornecedor, encerramento_proposta, "
        "COALESCE(situacao_item,''), qtd_homologada, preco_homologado, valor_homologado "
        "FROM pncp_cruzamentos WHERE numero_controle_pncp=? AND COALESCE(numero_item,'')<>'' "
        "AND (status IN ({}) OR (status IN ('NOSSO','CONCORRENTE') AND COALESCE(preco_homologado,0)=0))"
        .format(",".join("?" * len(STATUS_PENDENTES))), (compra, *STATUS_PENDENTES)).fetchall()


def _itens_da_compra(sessao, cnpj: str, ano: int, seq: int) -> dict:
    """{numeroItem(str): item} — paginado; lista pura, parada por página menor que a pedida."""
    out = {}
    for pagina in range(1, ITENS_MAX_PAGINAS + 1):
        lista = _get(sessao, f"{PNCP_API}/orgaos/{cnpj}/compras/{ano}/{seq}/itens",
                     {"pagina": pagina, "tamanhoPagina": ITENS_POR_PAGINA}) or []
        if isinstance(lista, dict):
            lista = lista.get("data") or []
        for i in lista:
            if isinstance(i, dict):
                out[str(i.get("numeroItem"))] = i
        if len(lista) < ITENS_POR_PAGINA:
            return out
    raise ErroFonte(f"itens de {cnpj}/{ano}/{seq}: mais de {ITENS_MAX_PAGINAS} páginas")


def _resultado(sessao, cnpj: str, ano: int, seq: int, num) -> dict | None:
    j = _get(sessao, f"{PNCP_API}/orgaos/{cnpj}/compras/{ano}/{seq}/itens/{num}/resultados")
    if isinstance(j, dict):
        j = j.get("data") or []
    if isinstance(j, list) and j and isinstance(j[0], dict):
        return j[0]
    return None


def reler_resultados(conn, sessao, compra: str, rel: dict, tokens, raizes) -> None:
    """Relê itens e resultado só das linhas pendentes desta compra. ErroFonte sobe."""
    from services.pncp_service import status_do_item
    linhas = _linhas_pendentes(conn, compra)
    if not linhas:
        return
    partes = partes_controle(compra)
    if not partes:
        return
    cnpj, ano, seq = partes
    itens = _itens_da_compra(sessao, cnpj, ano, seq)
    rel["compras_relidas"] += 1
    for (id_, num, status, forn, cnpj_f, encerr, sit_atual, qtd, preco, valor) in linhas:
        item = itens.get(str(num))
        if item is None:
            continue
        sit = str(item.get("situacaoCompraItemNome") or "").strip()[:60] or sit_atual
        res = None
        if item.get("temResultado") in (True, "true", 1) or str(item.get("temResultado")).lower() == "true":
            res = _resultado(sessao, cnpj, ano, seq, num)
            rel["resultados_lidos"] += 1
        novo = {"fornecedor": forn, "cnpj_fornecedor": cnpj_f, "qtd_homologada": qtd,
                "preco_homologado": preco, "valor_homologado": valor, "situacao_item": sit}
        if res:
            if _vazio(forn) and _vazio(cnpj_f):
                novo["fornecedor"] = str(res.get("nomeRazaoSocialFornecedor") or "").strip()
                novo["cnpj_fornecedor"] = re.sub(r"\D", "", str(res.get("niFornecedor") or ""))
                if novo["fornecedor"] or novo["cnpj_fornecedor"]:
                    rel["fornecedores_preenchidos"] += 1
            if _vazio(preco) and _num(res.get("valorUnitarioHomologado")):
                novo["preco_homologado"] = _num(res.get("valorUnitarioHomologado"))
                rel["precos_preenchidos"] += 1
            if _vazio(qtd) and _num(res.get("quantidadeHomologada")):
                novo["qtd_homologada"] = _num(res.get("quantidadeHomologada"))
            if _vazio(valor) and _num(res.get("valorTotalHomologado")):
                novo["valor_homologado"] = _num(res.get("valorTotalHomologado"))
        novo_status = status
        if status in STATUS_PENDENTES:
            novo_status = status_do_item(encerr, novo["fornecedor"], novo["cnpj_fornecedor"], sit, tokens, raizes)
        mudou = (novo_status != status or sit != sit_atual
                 or any(novo[k] != v for k, v in (("fornecedor", forn), ("cnpj_fornecedor", cnpj_f),
                                                   ("qtd_homologada", qtd), ("preco_homologado", preco),
                                                   ("valor_homologado", valor))))
        if not mudou:
            continue
        if novo_status != status:
            chave = f"{status}->{novo_status}"
            rel["status_alterados"][chave] = rel["status_alterados"].get(chave, 0) + 1
        conn.execute(
            "UPDATE pncp_cruzamentos SET fornecedor=?, cnpj_fornecedor=?, qtd_homologada=?, preco_homologado=?, "
            "valor_homologado=?, situacao_item=?, status=? WHERE id=?",
            (novo["fornecedor"], novo["cnpj_fornecedor"], novo["qtd_homologada"], novo["preco_homologado"],
             novo["valor_homologado"], sit, novo_status, id_))


# ── a rodada ────────────────────────────────────────────────────────────────

def _relatorio_vazio() -> dict:
    return {"dias_lidos": [], "mudancas": {"compras": 0, "atas": 0, "contratos": 0},
            "acompanhadas": 0, "compras_relidas": 0, "resultados_lidos": 0,
            "fornecedores_preenchidos": 0, "precos_preenchidos": 0, "status_alterados": {},
            "situacoes_atualizadas": 0, "prazos_atualizados": 0, "vigencias_preenchidas": 0,
            "completo": True, "erro": "", "ultimo_dia": "", "segundos": 0,
            "pausado": False, "dias_pulados": ""}


def _piso(hoje: date) -> date:
    return hoje - timedelta(days=MAX_DIAS_ATRASO)


def dias_a_ler(ultimo: str, hoje: date) -> list[date]:
    """Do dia seguinte ao último lido até ontem — no máximo os últimos MAX_DIAS_ATRASO."""
    ontem = hoje - timedelta(days=1)
    try:
        inicio = date.fromisoformat(ultimo) + timedelta(days=1) if ultimo else _piso(hoje)
    except ValueError:
        inicio = _piso(hoje)
    inicio = max(inicio, _piso(hoje))
    dias, d = [], inicio
    while d <= ontem:
        dias.append(d)
        d += timedelta(days=1)
    return dias


def dias_pulados(ultimo: str, hoje: date) -> tuple[date, date] | None:
    """(de, até) dos dias que ficaram para trás e NÃO serão lidos (rodízio cobre)."""
    try:
        prox = date.fromisoformat(ultimo) + timedelta(days=1)
    except (TypeError, ValueError):
        return None                       # 1ª rodada: não havia nada lido para trás
    if prox >= _piso(hoje):
        return None
    return prox, _piso(hoje) - timedelta(days=1)


def _registrar_pulados(db, faixa: tuple[date, date]) -> None:
    try:
        lista = json.loads(db.get_meta(META_PULADOS, "") or "[]")
    except ValueError:
        lista = []
    de, ate = faixa[0].isoformat(), faixa[1].isoformat()
    if lista and lista[-1][0] == de:
        lista[-1][1] = max(lista[-1][1], ate)
    else:
        lista.append([de, ate])
    db.set_meta(META_PULADOS, json.dumps(lista[-50:]))


def _andamento(db, dia: date) -> dict:
    try:
        a = json.loads(db.get_meta(META_ANDAMENTO, "") or "{}")
    except ValueError:
        a = {}
    return a if a.get("dia") == dia.isoformat() else {"dia": dia.isoformat(), "consultas": {}, "relidas": []}


def _salvar_andamento(db, andamento: dict) -> None:
    db.set_meta(META_ANDAMENTO, json.dumps(andamento, ensure_ascii=False))


def rodar(db, sessao=None, hoje: date | None = None, progresso=None, limite_segundos: float | None = None,
          relogio=time.monotonic) -> dict:
    """Uma rodada: dias pendentes até ontem. Devolve o relatório (também salvo no app_meta)."""
    from services.pncp_service import raizes_nossas, tokens_nossos
    t0 = time.time()
    limite = LIMITE_SEGUNDOS if limite_segundos is None else limite_segundos
    prazo = relogio() + limite if limite else None
    hoje = hoje or date.today()
    sessao = sessao or nova_sessao()
    rel = _relatorio_vazio()
    ultimo = db.get_meta(META_ULTIMO_DIA, "") or ""
    rel["ultimo_dia"] = ultimo
    faixa = dias_pulados(ultimo, hoje)
    if faixa:
        rel["dias_pulados"] = f"{faixa[0]:%d/%m/%Y} a {faixa[1]:%d/%m/%Y}"
        _registrar_pulados(db, faixa)
        logger.info("Atualizações do PNCP: %s pulados (mais de %s dias; cobertos pelo rodízio da varredura)",
                    rel["dias_pulados"], MAX_DIAS_ATRASO)
    tokens, raizes = tokens_nossos(db), raizes_nossas(db)
    conn = db.get_connection()
    try:
        alvo = acompanhados(conn)
    finally:
        conn.close()
    for dia in dias_a_ler(ultimo, hoje):
        if progresso:
            progresso(f"PNCP — mudanças de {dia:%d/%m/%Y}")
        andamento = _andamento(db, dia)
        try:
            lido = ler_dia(sessao, dia, alvo, andamento, lambda a: _salvar_andamento(db, a), prazo, relogio)
            compras, atas, contratos = lido["compras"], lido["atas"], lido["contratos"]
            mudadas = ({norm_controle(c.get("numeroControlePNCP")) for c in compras}
                       | {norm_controle(a.get("numeroControlePNCPCompra")) for a in atas}
                       | {norm_controle(c.get("numeroControlePncpCompra")) for c in contratos}) & alvo["compras"]
            conn = db.get_connection()
            try:
                with conn:
                    _aplicar_compras(conn, compras, rel)
                    _aplicar_atas(conn, atas, rel)
                    _aplicar_contratos(conn, contratos, rel)
                for compra in sorted(mudadas - set(andamento.get("relidas", []))):
                    _checar_prazo(prazo, relogio)
                    with conn:  # uma transação curta por compra: a tela não espera
                        reler_resultados(conn, sessao, compra, rel, tokens, raizes)
                    andamento.setdefault("relidas", []).append(compra)
                    _salvar_andamento(db, andamento)
            finally:
                conn.close()
        except Pausa:
            rel["completo"] = False
            rel["pausado"] = True
            rel["erro"] = (f"{dia:%d/%m/%Y}: pausada no limite de {round(limite / 60)} min — "
                           f"continua da mesma página na próxima rodada")
            logger.info("Atualizações do PNCP: %s", rel["erro"])
            break
        except ErroFonte as e:
            rel["completo"] = False
            rel["erro"] = f"{dia:%d/%m/%Y}: {e}"
            logger.warning("Atualizações do PNCP paradas em %s (continua da mesma página): %s", dia, e)
            break
        for k in ("compras", "atas", "contratos"):
            rel["mudancas"][k] += lido["totais"][k]
        rel["acompanhadas"] += len(mudadas)
        rel["dias_lidos"].append(dia.isoformat())
        db.set_meta(META_ULTIMO_DIA, dia.isoformat())
        db.set_meta(META_ANDAMENTO, "")
        rel["ultimo_dia"] = dia.isoformat()
    rel["segundos"] = round(time.time() - t0)
    try:
        db.set_meta(META_RESULTADO, json.dumps({**rel, "em": datetime.now().isoformat(timespec="seconds")},
                                               ensure_ascii=False))
    except Exception:  # noqa: BLE001 — relatório é conveniência
        pass
    if rel["fornecedores_preenchidos"] or rel["precos_preenchidos"] or rel["status_alterados"]:
        try:
            from app import versao_dados
            versao_dados.avisar("pncp_atualizacoes")
        except Exception:  # noqa: BLE001 — fora da API (script) não há cache para limpar
            pass
    logger.info("Atualizações do PNCP: %s", rel)
    return rel


def resumo(rel: dict) -> str:
    """Uma linha para logs/relatório do atualizador."""
    if not rel:
        return "sem rodada"
    m = rel.get("mudancas", {})
    txt = (f"{len(rel.get('dias_lidos', []))} dia(s) lido(s) até {rel.get('ultimo_dia') or '—'} · "
           f"mudanças no PNCP: {m.get('compras', 0)} compras, {m.get('atas', 0)} atas, {m.get('contratos', 0)} contratos · "
           f"nossas: {rel.get('acompanhadas', 0)} · fornecedores preenchidos {rel.get('fornecedores_preenchidos', 0)}, "
           f"preços {rel.get('precos_preenchidos', 0)}, status {rel.get('status_alterados') or {}}")
    if rel.get("dias_pulados"):
        txt += f" · pulados {rel['dias_pulados']} (rodízio da varredura cobre)"
    if rel.get("pausado"):
        txt += f" · PAUSADO ({rel.get('erro')})"
    elif not rel.get("completo", True):
        txt += f" · INCOMPLETO ({rel.get('erro')}) — continua da mesma página"
    return txt
