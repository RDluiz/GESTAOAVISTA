"""Busca por molécula — Pesquisa de Preço do Compras.gov.br (vencedor, MARCA e preço).

API: https://dadosabertos.compras.gov.br/modulo-pesquisa-preco/1_consultarMaterial
     ?tipo=codigoPdm&codigo=<PDM>&esfera=<E|M|F>&pagina=1&tamanhoPagina=500
Medido em 08/11/2026:
- uma consulta por PDM (o "nome do medicamento" no catálogo do governo) traz as
  compras de TODOS os estados de uma vez: trastuzumabe 271 registros em 0,2 s;
  omeprazol 423 em 0,3 s; enoxaparina 495 em 2,5 s — uma página cada;
- cada registro tem fornecedor (CNPJ), MARCA, quantidade, preço unitário,
  UASG/órgão, estado, data do resultado e a descrição do item;
- pega compras que o caminho por órgão (br_compras) não vê: ex. RN, compra
  SISPP 00387/2026 da SESAP, trastuzumabe deruxtecana, DUBEM, marca Daiichi
  Sankyo, R$ 14.000, resultado em 01/10/2026 — ausente do endpoint de itens;
- o filtro de data da API não filtra: o corte em 01/01/2025 é feito aqui.

Moléculas consultadas: as da carteira (produtos prioritários + princípio ativo
dos contratos) que têm PDM da classe 6505 em dp_catalogo_pdm (450 em 08/11/2026).

Esferas: estadual, municipal e federal (decisão do Luiz em 08/11/2026). Medido
com os 450 PDMs, desde 2025: estadual 6.724 registros (17 s), municipal 12.610
(36 s), federal ~10 mil. Mais de ~1.000 consultas seguidas em ~1 minuto dão
HTTP 429: as consultas seguem um ritmo fixo (INTERVALO) e o 429 espera e tenta.

Uma varredura serve o Brasil inteiro. ALTERADO em 23/11/2026 (decisão do Luiz):
roda no máximo a cada DIAS_ENTRE_VARREDURAS dias (≈ 2 vezes por semana), como
etapa própria da rotina de vencedores — antes rodava 1×/dia DENTRO da coleta de
cada estado: se não terminava (falha ou sistema reiniciado no meio), recomeçava
do zero no estado seguinte, até 26 vezes no dia. A API não filtra por data, por
isso cada varredura relê tudo desde 2025.
Progresso guardado (23/11/2026): cada consulta que responde vai para
dp_pp_progresso (zlib) em lotes de LOTE_PROGRESSO; sistema reiniciado no meio
continua de onde parou, não da consulta 1. Limpo quando a varredura termina.
Silêncio da fonte: PDM que falha deixa TODOS os estados incompletos (com o nome
do PDM no detalhe) e a varredura não é marcada como feita.
A mesma compra lida também pelo caminho por órgão é fundida (fica a linha do
órgão, com a marca copiada) — ver licitacoes.fundir_duplicatas.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from . import br_compras
from .comum import ErroFonte, cnpj14

logger = logging.getLogger("oncoprod.dados_publicos.pesquisa_preco")

URL = br_compras.BASE + "modulo-pesquisa-preco/1_consultarMaterial"
FONTE = "comprasgov_preco"
META_DIA = "dados_publicos_busca_molecula"
#: Esferas consultadas — decisão do Luiz (08/11/2026): estadual, municipal e federal.
ESFERAS = ("E", "M", "F")
NOMES_ESFERA = {"E": "Estadual", "M": "Municipal", "F": "Federal"}
POR_PAGINA = 500
LIMITE_PAGINAS = 40
PARALELO = 3
#: Ritmo: a API devolve 429 depois de ~1.000 consultas seguidas em ~1 minuto
#: (medido 08/11/2026). Uma consulta a cada INTERVALO s no total (todas as
#: linhas juntas) e, no 429, espera ESPERA_429 s e tenta de novo (até TENTATIVAS_429).
INTERVALO = 0.125
ESPERA_429 = 20.0
TENTATIVAS_429 = 6
PAUSA_SEGUNDA_CHANCE = 60.0
#: Decisão do Luiz (23/11/2026): 2 vezes por semana. Conta da última varredura COMPLETA.
DIAS_ENTRE_VARREDURAS = 3
#: Consultas guardadas valem por N dias (restart no dia seguinte ainda aproveita).
VALIDADE_PROGRESSO_DIAS = 2
LOTE_PROGRESSO = 25
#: Códigos de modalidade do SIASG.
MODALIDADES = {"1": "Convite", "2": "Tomada de preços", "3": "Concorrência", "5": "Pregão",
               "6": "Dispensa", "7": "Inexigibilidade"}


def pdms_da_carteira(conn) -> dict[str, str]:
    """{codigo_pdm: nome_pdm} dos medicamentos da carteira."""
    from . import cruzamento
    _u, indice = cruzamento._universo(conn)
    out = {}
    for cod, nome in conn.execute(
            "SELECT codigo_pdm, nome_pdm FROM dp_catalogo_pdm WHERE codigo_classe='6505' ORDER BY codigo_pdm"):
        if nome and cruzamento._mols_no_texto(nome, indice):
            out[str(cod)] = nome
    return out


def proxima_varredura(ultima: str) -> date | None:
    """Data a partir da qual a varredura volta a rodar. None = nunca rodou completa."""
    try:
        return date.fromisoformat(str(ultima)[:10]) + timedelta(days=DIAS_ENTRE_VARREDURAS)
    except ValueError:
        return None


def pendente(db, hoje: date) -> bool:
    prox = proxima_varredura(db.get_meta(META_DIA, "") or "")
    return prox is None or hoje >= prox


def chave_tarefa(cod: str, esfera: str) -> str:
    return f"{cod}|{esfera}"


def _tabela_progresso(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS dp_pp_progresso (tarefa TEXT PRIMARY KEY, dia TEXT, linhas BLOB)")


def progresso_guardado(db, hoje: date) -> dict:
    """{tarefa: registros} das consultas já respondidas nos últimos dias; o vencido sai."""
    corte = (hoje - timedelta(days=VALIDADE_PROGRESSO_DIAS)).isoformat()
    conn = db.get_connection()
    try:
        with conn:
            _tabela_progresso(conn)
            conn.execute("DELETE FROM dp_pp_progresso WHERE dia < ?", (corte,))
        out = {}
        for tarefa, blob in conn.execute("SELECT tarefa, linhas FROM dp_pp_progresso"):
            try:
                out[tarefa] = json.loads(zlib.decompress(blob).decode("utf-8"))
            except (zlib.error, ValueError, TypeError):
                continue          # linha estragada: a consulta é refeita
        return out
    finally:
        conn.close()


def guardar_progresso(db, lote: list, hoje: date) -> None:
    conn = db.get_connection()
    try:
        with conn:
            _tabela_progresso(conn)
            conn.executemany(
                "INSERT OR REPLACE INTO dp_pp_progresso (tarefa, dia, linhas) VALUES (?,?,?)",
                [(t, hoje.isoformat(), zlib.compress(json.dumps(l, ensure_ascii=False).encode("utf-8")))
                 for t, l in lote])
    finally:
        conn.close()


def limpar_progresso(db) -> None:
    conn = db.get_connection()
    try:
        with conn:
            _tabela_progresso(conn)
            conn.execute("DELETE FROM dp_pp_progresso")
    finally:
        conn.close()


class _Ritmo:
    """Uma consulta a cada `intervalo` segundos, somando todas as linhas de execução."""
    def __init__(self, intervalo: float):
        self.intervalo, self.proxima, self.trava = intervalo, 0.0, threading.Lock()

    def esperar(self):
        with self.trava:
            agora = time.monotonic()
            vez = max(agora, self.proxima)
            self.proxima = vez + self.intervalo
        if vez > agora:
            time.sleep(vez - agora)


def _consulta(sessao, params: dict, ritmo) -> dict:
    for tentativa in range(TENTATIVAS_429 + 1):
        ritmo.esperar()
        try:
            r = sessao.get(URL, params=params, timeout=br_compras.TIMEOUT)
        except Exception as e:  # noqa: BLE001
            raise ErroFonte(f"não respondeu: {type(e).__name__}") from e
        if br_compras._limite_de_taxa(r):
            if tentativa < TENTATIVAS_429:
                time.sleep(ESPERA_429)
                continue
            raise ErroFonte("limite de requisições (tente mais tarde)")
        if r.status_code != 200:
            raise ErroFonte(f"HTTP {r.status_code}")
        try:
            j = r.json()
        except ValueError as e:
            raise ErroFonte("resposta não é JSON") from e
        if not isinstance(j.get("resultado"), list):
            raise ErroFonte("resposta sem 'resultado'")
        return j
    raise ErroFonte("limite de requisições (tente mais tarde)")


def _paginas(sessao, pdm: str, esfera: str = "E", ritmo=None) -> list:
    ritmo = ritmo or _Ritmo(0)
    linhas, pagina, paginas, total = [], 1, 1, None
    while pagina <= paginas:
        try:
            j = _consulta(sessao, {"tipo": "codigoPdm", "codigo": pdm, "esfera": esfera,
                                   "pagina": pagina, "tamanhoPagina": POR_PAGINA}, ritmo)
        except ErroFonte as e:
            raise ErroFonte(f"PDM {pdm} ({NOMES_ESFERA.get(esfera, esfera)}): {e}") from e
        total = int(j.get("totalRegistros") or 0)
        paginas = int(j.get("totalPaginas") or 0)
        if paginas > LIMITE_PAGINAS:
            raise ErroFonte(f"PDM {pdm}: {paginas} páginas (limite {LIMITE_PAGINAS})")
        linhas.extend(j["resultado"])
        pagina += 1
    if total is not None and len(linhas) != total:
        raise ErroFonte(f"PDM {pdm}: {len(linhas)} de {total} registros declarados")
    return linhas


def item_pp(x: dict) -> dict | None:
    """Registro da Pesquisa de Preço -> linha de dp_licitacao_itens. None sem estado/data."""
    uf = str(x.get("estado") or "").strip().upper()
    data = str(x.get("dataResultado") or x.get("dataCompra") or "")[:10]
    if len(uf) != 2 or len(data) != 10:
        return None
    id_item = str(x.get("idCompraItem") or "")
    cnpj = cnpj14(x.get("niFornecedor"))                 # CPF (11 dígitos) não é guardado
    qtd = float(x.get("quantidade") or 0)
    unit = float(x.get("precoUnitario") or 0)
    # idCompraItem = UASG(6) + modalidade(2) + número(5) + ano(4) + item(5)
    numero = f"{int(id_item[8:13])}/{id_item[13:17]}" if len(id_item) >= 17 and id_item[8:17].isdigit() else ""
    desc = max((str(x.get("descricaoDetalhadaItem") or ""), str(x.get("descricaoItem") or "")), key=len)
    uasg = str(x.get("codigoUasg") or "")
    nome = " ".join(str(x.get("nomeUasg") or x.get("nomeOrgao") or "").split())
    esfera = str(x.get("esfera") or "E").strip().upper()[:1] or "E"
    municipio = " ".join(str(x.get("municipio") or "").split())
    if esfera == "M" and municipio and municipio.upper() not in nome.upper():
        nome = f"{nome} ({municipio})"
    return {
        "uf": uf, "fonte": FONTE, "chave": f"pp{id_item}-{cnpj[:8] or 'pf'}", "esfera": esfera,
        "orgao": f"{nome} · UASG {uasg}" if uasg else nome, "orgao_cnpj": "",
        "processo": id_item[:17], "numero_licitacao": numero,
        "modalidade": MODALIDADES.get(str(x.get("modalidade") or ""), str(x.get("modalidade") or "")),
        "registro_preco": 0, "numero_controle_pncp": "",
        "data": data, "ano_mes": data[:7], "ano_item": int(data[:4]),
        "descricao": " ".join(desc.split()),
        "unidade_medida": str(x.get("nomeUnidadeFornecimento") or x.get("siglaUnidadeFornecimento")
                              or x.get("nomeUnidadeMedida") or ""),
        "quantidade": qtd, "valor_unit_estimado": 0.0, "valor_unit_homologado": unit,
        "valor_total_homologado": round(qtd * unit, 2) if qtd and unit else 0.0,
        "fornecedor_cnpj": cnpj, "fornecedor_raiz": cnpj[:8] if cnpj else "",
        "fornecedor_nome": " ".join(str(x.get("nomeFornecedor") or "").split()),
        "marca": " ".join(str(x.get("marca") or "").split()),
        "_pdm": str(x.get("nomePdm") or ""),
    }


def coletar(sessao, pdms: dict, ufs, hoje: date | None = None, inicio: str = "2025-01-01", progresso=None,
            feitas: dict | None = None, guardar=None):
    """(itens, relatórios por UF e ano). Itens de 2025+ com vencedor.
    `feitas`: {tarefa: registros} já respondidas (não são consultadas de novo).
    `guardar(lote)`: recebe [(tarefa, registros)] das que responderam, em lotes."""
    hoje = hoje or date.today()
    avisar = progresso or (lambda _t: None)
    br_compras._preparar(sessao)
    anos = list(range(int(inicio[:4]), hoje.year + 1))
    rels = {(uf, a): {"uf": uf, "fonte": FONTE, "ano": a, "completo": True, "lidos": 0, "declarados": 0,
                      "gravados": 0, "detalhe": []} for uf in ufs for a in anos}
    ritmo = _Ritmo(INTERVALO)
    tarefas = [(cod, nome, e) for e in ESFERAS for cod, nome in sorted(pdms.items())]
    feitas = feitas or {}
    saidas = {i: (f"{n} ({NOMES_ESFERA[e].lower()})", feitas[chave_tarefa(c, e)], None)
              for i, (c, n, e) in enumerate(tarefas) if chave_tarefa(c, e) in feitas}
    a_fazer = [i for i in range(len(tarefas)) if i not in saidas]
    total, inicio_sessao, t0 = len(tarefas), len(saidas), time.monotonic()
    feitos = {"n": len(saidas)}
    trava_contagem = threading.Lock()
    if saidas:
        avisar(f"vencedores por molécula (Brasil) · continua de {len(saidas)} de {total}")

    def rodar(i):
        cod, nome, esfera = tarefas[i]
        try:
            linhas = _paginas(sessao, cod, esfera, ritmo)
            erro = None
        except ErroFonte as e:
            logger.warning("%s", e)
            linhas, erro = [], e
        with trava_contagem:
            feitos["n"] += 1
            n = feitos["n"]
        if n % 25 == 0 or n == total:
            nesta = n - inicio_sessao
            falta = (time.monotonic() - t0) / nesta * (total - n) / 60 if nesta else 0
            avisar(f"vencedores por molécula (Brasil) · {n} de {total}"
                   + (f" · falta ~{max(1, round(falta))} min" if n < total else ""))
        return f"{nome} ({NOMES_ESFERA[esfera].lower()})", linhas, erro

    lote = []

    def descarregar(tudo=False):
        if guardar and lote and (tudo or len(lote) >= LOTE_PROGRESSO):
            try:
                guardar(list(lote))
            except Exception:  # noqa: BLE001 — guardar progresso nunca derruba a varredura
                logger.exception("Busca por molécula: progresso não guardado")
            lote.clear()

    with ThreadPoolExecutor(max_workers=PARALELO) as ex:
        for i, saida in zip(a_fazer, ex.map(rodar, a_fazer)):
            saidas[i] = saida
            if saida[2] is None:
                cod, _n, e = tarefas[i]
                lote.append((chave_tarefa(cod, e), saida[1]))
                descarregar()
    descarregar(tudo=True)
    # 2ª chance para quem falhou (08/11/2026: 1 de 1.350 caiu no limite de
    # requisições e deixou os 27 estados incompletos). Uma pausa e tenta de novo,
    # uma por vez — o limite da API é por volume.
    refazer = sorted(i for i, (_n, _l, e) in saidas.items() if e is not None)
    if refazer:
        avisar(f"vencedores por molécula (Brasil) · tentando de novo {len(refazer)} consulta(s) que falharam")
        time.sleep(PAUSA_SEGUNDA_CHANCE)
        for i in refazer:
            saidas[i] = rodar(i)
            if saidas[i][2] is None:
                cod, _n, e = tarefas[i]
                lote.append((chave_tarefa(cod, e), saidas[i][1]))
        descarregar(tudo=True)
    saidas = [saidas[i] for i in range(len(tarefas))]
    falhas, itens = [], []
    for nome, linhas, erro in saidas:
        if erro is not None:
            falhas.append(f"{nome} ({erro})")
            continue
        for x in linhas:
            it = item_pp(x)
            if it is None or it["data"] < inicio or not it["valor_unit_homologado"]:
                continue
            rel = rels.get((it["uf"], it["ano_item"]))
            if rel is None:
                continue
            rel["lidos"] += 1
            rel["declarados"] += 1
            itens.append(it)
    for r in rels.values():
        r["detalhe"].append(f"Busca por molécula (estadual, municipal e federal): {r['lidos']} registros, "
                            f"{len(tarefas) - len(falhas)} de {len(tarefas)} consultas")
        if falhas:
            r["completo"] = False
            r["detalhe"].append(f"Busca por molécula sem resposta para {len(falhas)}: " + "; ".join(falhas[:5]))
    return itens, list(rels.values())


# ── Unidade compradora (UASG) -> CNPJ do órgão ──────────────────────────
# A Pesquisa de Preço traz só o código da UASG. Para dizer "é o MESMO cliente
# do nosso contrato" (aba Contratos) é preciso o CNPJ do órgão. Medido em
# 08/11/2026: modulo-uasg/1_consultarUasg?siglaUf=RN&statusUasg=true → 511 UASGs
# em 2 páginas (~1 s); SP 3.140 em 7. Ex.: UASG 925550 → órgão 08241754000145
# (SESAP-RN). `statusUasg` é obrigatório; lemos ativas e inativas (compra antiga
# pode vir de UASG desativada). Muda pouco: renova a cada DIAS_UASG dias.
URL_UASG = br_compras.BASE + "modulo-uasg/1_consultarUasg"
META_UASG = "dados_publicos_uasg_atualizado"
DIAS_UASG = 30


def garantir_tabela_uasg(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS dp_uasg (
        codigo TEXT PRIMARY KEY, cnpj_orgao TEXT, nome TEXT, uf TEXT, atualizado_em TEXT)""")


def _get_uasg(sessao, params: dict, ritmo) -> dict:
    for tentativa in range(TENTATIVAS_429 + 1):
        ritmo.esperar()
        try:
            r = sessao.get(URL_UASG, params=params, timeout=br_compras.TIMEOUT)
        except Exception as e:  # noqa: BLE001
            raise ErroFonte(f"cadastro de UASG não respondeu: {type(e).__name__}") from e
        if br_compras._limite_de_taxa(r) and tentativa < TENTATIVAS_429:
            time.sleep(ESPERA_429)
            continue
        if r.status_code != 200:
            raise ErroFonte(f"cadastro de UASG: HTTP {r.status_code}")
        j = r.json()
        if not isinstance(j.get("resultado"), list):
            raise ErroFonte("cadastro de UASG: resposta sem 'resultado'")
        return j
    raise ErroFonte("cadastro de UASG: limite de requisições")


def atualizar_uasgs(db, sessao, ufs, hoje: date | None = None, forcar: bool = False, progresso=None) -> dict:
    """Recarrega o cadastro de UASG (no máximo 1×/DIAS_UASG) e preenche o CNPJ do
    órgão nas compras da busca por molécula. Uma UF que falha não apaga o que já
    havia dela; o cadastro só é dado como renovado se todas responderem."""
    from datetime import timedelta
    hoje = hoje or date.today()
    avisar = progresso or (lambda _t: None)
    conn = db.get_connection()
    try:
        with conn:
            garantir_tabela_uasg(conn)
    finally:
        conn.close()
    ultima = db.get_meta(META_UASG, "")
    lidas, falhas = 0, []
    if forcar or not ultima or ultima < (hoje - timedelta(days=DIAS_UASG)).isoformat():
        br_compras._preparar(sessao)
        ritmo = _Ritmo(INTERVALO)
        for uf in ufs:
            avisar(f"cadastro de unidades compradoras · {uf}")
            linhas = []
            try:
                for ativo in ("true", "false"):
                    pagina, paginas = 1, 1
                    while pagina <= paginas:
                        j = _get_uasg(sessao, {"siglaUf": uf, "statusUasg": ativo, "pagina": pagina}, ritmo)
                        paginas = int(j.get("totalPaginas") or 0)
                        linhas += j["resultado"]
                        pagina += 1
            except ErroFonte as e:
                logger.warning("UASG %s: %s", uf, e)
                falhas.append(f"{uf} ({e})")
                continue
            conn = db.get_connection()
            try:
                with conn:
                    conn.executemany(
                        "INSERT INTO dp_uasg (codigo, cnpj_orgao, nome, uf, atualizado_em) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(codigo) DO UPDATE SET cnpj_orgao=excluded.cnpj_orgao, nome=excluded.nome, "
                        "uf=excluded.uf, atualizado_em=excluded.atualizado_em",
                        [(str(x.get("codigoUasg") or "").strip(), cnpj14(x.get("cnpjCpfOrgao")),
                          " ".join(str(x.get("nomeUasg") or "").split()), uf, hoje.isoformat())
                         for x in linhas if str(x.get("codigoUasg") or "").strip()])
            finally:
                conn.close()
            lidas += len(linhas)
        if not falhas:
            db.set_meta(META_UASG, hoje.isoformat())
    conn = db.get_connection()
    try:
        with conn:
            preenchidas = conn.execute(
                "UPDATE dp_licitacao_itens SET orgao_cnpj=(SELECT u.cnpj_orgao FROM dp_uasg u "
                "WHERE u.codigo=substr(dp_licitacao_itens.processo,1,6)) "
                "WHERE fonte=? AND COALESCE(orgao_cnpj,'')='' AND EXISTS (SELECT 1 FROM dp_uasg u "
                "WHERE u.codigo=substr(dp_licitacao_itens.processo,1,6) AND COALESCE(u.cnpj_orgao,'')<>'')",
                (FONTE,)).rowcount
    finally:
        conn.close()
    return {"uasgs_lidas": lidas, "falhas": falhas, "orgaos_preenchidos": preenchidas}
