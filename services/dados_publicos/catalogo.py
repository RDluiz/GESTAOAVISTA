"""Catálogo CATMAT/PDM do Compras.gov.br — cache local dos planos (Ponto 7).

Guarda em `dp_catalogo_item`/`dp_catalogo_pdm` só os códigos que aparecem no
PCA, com `consultado_em`: uma vez consultado, não busca de novo.

Estratégias (medidas por `scripts/carregar_catalogo_pca.py --medir`):
- por classe: baixa as páginas de `4_consultarItemMaterial?codigoClasse=X` e
  filtra os códigos presentes. Como o plano informa a classe em 100% dos
  itens (medido em 28/10/2026), essa é a via barata.
- por código: `4_consultarItemMaterial?codigoItem=Y`, uma chamada por código;
  só vale a pena quando há poucos códigos faltando.

O cliente respeita o ritmo (~1 req/s), repete só 408/425/429/5xx com
Retry-After e nunca repete 4xx. Falha não apaga nada: retorna `ok=False`.
"""
from __future__ import annotations

import logging
import time
from collections import Counter
from datetime import datetime

import requests

logger = logging.getLogger("oncoprod.dados_publicos")

BASE = "https://dadosabertos.compras.gov.br"
EP_ITEM = "/modulo-material/4_consultarItemMaterial"
EP_PDM = "/modulo-material/3_consultarPdmMaterial"
PAGE = 500
MAX_PAGINAS = 200


class SessaoLenta:
    """Cliente com ritmo e retry. `bytes`/`chamadas`/`status` para a medição."""

    RETRY = (408, 425, 429, 500, 502, 503, 504)

    def __init__(self, intervalo: float = 1.0, timeout: int = 60):
        self.s = requests.Session()
        self.s.headers.update({
            "Accept": "application/json",
            "User-Agent": "GestaoAVista/1.0 (dados abertos)",
        })
        self.intervalo = intervalo
        self.timeout = timeout
        self.ultimo = 0.0
        self.chamadas = 0
        self.bytes = 0
        self.status: Counter = Counter()

    def get(self, url: str, params: dict | None = None, timeout: int | None = None):
        ultima = None
        for tentativa in range(6):
            falta = self.intervalo - (time.monotonic() - self.ultimo)
            if falta > 0:
                time.sleep(falta)
            ultima = self.s.get(url, params=params, timeout=timeout or self.timeout)
            self.ultimo = time.monotonic()
            self.chamadas += 1
            self.bytes += len(ultima.content or b"")
            self.status[ultima.status_code] += 1
            if ultima.status_code in self.RETRY and tentativa < 5:
                ra = ultima.headers.get("Retry-After")
                try:
                    delay = float(ra) if ra else min(2 ** tentativa, 30)
                except (TypeError, ValueError):
                    delay = min(2 ** tentativa, 30)
                time.sleep(max(delay, self.intervalo))
                continue
            return ultima
        return ultima


def _json(r):
    try:
        return r.json()
    except ValueError:
        return None


def _lote(j):
    return (j or {}).get("resultado") or []


def _cod(v) -> str:
    return str(v or "").strip()


def _registro_item(it: dict) -> dict:
    return {
        "codigo_item": _cod(it.get("codigoItem")),
        "codigo_classe": _cod(it.get("codigoClasse")),
        "nome_classe": str(it.get("nomeClasse") or "").strip(),
        "codigo_grupo": _cod(it.get("codigoGrupo")),
        "nome_grupo": str(it.get("nomeGrupo") or "").strip(),
        "codigo_pdm": _cod(it.get("codigoPdm")),
        "nome_pdm": str(it.get("nomePdm") or "").strip(),
        "descricao_item": str(it.get("descricaoItem") or "").strip(),
    }


def _registro_pdm(p: dict) -> dict:
    return {
        "codigo_pdm": _cod(p.get("codigoPdm")),
        "nome_pdm": str(p.get("nomePdm") or "").strip(),
        "codigo_classe": _cod(p.get("codigoClasse")),
        "nome_classe": str(p.get("nomeClasse") or "").strip(),
        "codigo_grupo": _cod(p.get("codigoGrupo")),
        "nome_grupo": str(p.get("nomeGrupo") or "").strip(),
    }


#: Grupos cujo código ainda pode revelar medicamento/molécula. Material já
#: classificado não precisa de catálogo (economiza milhares de chamadas no BR).
GRUPOS_COM_CATALOGO = ("", "medicamento", "medicamento_sem_molecula", "a_revisar")


def faltantes(db) -> dict:
    """Códigos do PCA que ainda não estão no cache local."""
    conn = db.get_connection()
    grupos = "('', 'medicamento', 'medicamento_sem_molecula', 'a_revisar')"
    try:
        itens = [r[0] for r in conn.execute(
            f"""SELECT DISTINCT codigo_item FROM dp_pca_itens
                WHERE COALESCE(codigo_item,'')<>'' AND grupo IN {grupos}""")]
        pdms = [r[0] for r in conn.execute(
            f"""SELECT DISTINCT pdm_codigo FROM dp_pca_itens
                WHERE COALESCE(pdm_codigo,'')<>'' AND grupo IN {grupos}""")]
        classes = {str(r[0]).strip() for r in conn.execute(
            """SELECT DISTINCT classificacao_cod FROM dp_pca_itens
               WHERE COALESCE(classificacao_cod,'')<>''""")}
        itens = set(itens)
        pdms = set(pdms)
        tem_item = {r[0] for r in conn.execute("SELECT codigo_item FROM dp_catalogo_item")}
        tem_pdm = {r[0] for r in conn.execute("SELECT codigo_pdm FROM dp_catalogo_pdm")}
        # classes dos itens ainda sem consulta
        cl = {str(r[0]).strip() for r in conn.execute(
            f"""SELECT DISTINCT classificacao_cod FROM dp_pca_itens
                WHERE COALESCE(codigo_item,'')<>'' AND grupo IN {grupos}
                  AND codigo_item NOT IN (SELECT codigo_item FROM dp_catalogo_item)
                  AND trim(classificacao_cod) NOT IN
                      (SELECT codigo_classe FROM dp_catalogo_classe)""")}
        # classe informada para cada PDM (ajuda a resolver PDM sem item)
        pdm_classe = {r[0]: str(r[1]).strip() for r in conn.execute(
            """SELECT DISTINCT pdm_codigo, classificacao_cod FROM dp_pca_itens
               WHERE COALESCE(pdm_codigo,'')<>'' AND COALESCE(classificacao_cod,'')<>''""")}
    finally:
        conn.close()
    classes = {c for c in classes if c.isdigit() and len(c) <= 4}
    cl = {c for c in cl if c.isdigit() and len(c) <= 4}
    return {"codigos_item": itens - tem_item, "codigos_pdm": pdms - tem_pdm,
            "classes": cl, "pdm_classe": pdm_classe,
            "total_item": len(itens), "total_pdm": len(pdms),
            "faltam_item": len(itens - tem_item), "faltam_pdm": len(pdms - tem_pdm)}


def buscar_por_classe(sessao: SessaoLenta, classe: str, alvo_itens: set[str],
                      alvo_pdms: set[str], itens: dict, pdms: dict) -> dict:
    """Baixa uma classe e guarda só os códigos que o plano usa."""
    paginas = bytes0 = 0
    chamadas0 = sessao.chamadas
    bytes0 = sessao.bytes
    pagina = 1
    while pagina <= MAX_PAGINAS:
        r = sessao.get(BASE + EP_ITEM, {"codigoClasse": classe, "pagina": pagina,
                                       "tamanhoPagina": PAGE})
        j = _json(r)
        lote = _lote(j)
        paginas += 1
        for it in lote:
            reg = _registro_item(it)
            if reg["codigo_item"] and reg["codigo_item"] in alvo_itens:
                itens[reg["codigo_item"]] = reg
        if not lote or len(lote) < PAGE or (j or {}).get("paginasRestantes") == 0:
            break
        pagina += 1
    return {"classe": classe, "paginas": paginas,
            "chamadas": sessao.chamadas - chamadas0,
            "bytes": sessao.bytes - bytes0}


def buscar_por_codigo(sessao: SessaoLenta, codigos: set[str], itens: dict) -> set[str]:
    """Consulta item por item (`codigoItem=`). Devolve os códigos consultados
    (para registrar ausência, não repetir a busca)."""
    consultados: set[str] = set()
    for cod in sorted(codigos):
        r = sessao.get(BASE + EP_ITEM, {"codigoItem": cod, "tamanhoPagina": 10})
        consultados.add(cod)
        for it in _lote(_json(r)):
            reg = _registro_item(it)
            if reg["codigo_item"] == cod:
                itens[cod] = reg
                break
    return consultados


def buscar_pdms(sessao: SessaoLenta, codigos: set[str], pdms: dict,
                por_classe: dict[str, str] | None = None) -> dict:
    """Resolve os PDMs que vieram sem item. Usa a classe quando conhecida."""
    chamadas0 = sessao.chamadas
    bytes0 = sessao.bytes
    pendentes = set(codigos)
    consultados: set[str] = set()
    if por_classe:
        for classe, _ in Counter(por_classe.values()).items():
            if not pendentes:
                break
            pagina = 1
            while pagina <= MAX_PAGINAS:
                r = sessao.get(BASE + EP_PDM, {"codigoClasse": classe, "pagina": pagina,
                                               "tamanhoPagina": PAGE})
                j = _json(r)
                lote = _lote(j)
                for p in lote:
                    reg = _registro_pdm(p)
                    if reg["codigo_pdm"] in pendentes:
                        pdms[reg["codigo_pdm"]] = reg
                        pendentes.discard(reg["codigo_pdm"])
                if not lote or len(lote) < PAGE or (j or {}).get("paginasRestantes") == 0:
                    break
                pagina += 1
            consultados |= {c for c in codigos if por_classe.get(c) == classe}
    for cod in list(pendentes)[:500]:
        r = sessao.get(BASE + EP_PDM, {"codigoPdm": cod, "tamanhoPagina": 10})
        consultados.add(cod)
        for p in _lote(_json(r)):
            reg = _registro_pdm(p)
            if reg["codigo_pdm"] == cod:
                pdms[cod] = reg
                break
    return {"chamadas": sessao.chamadas - chamadas0, "bytes": sessao.bytes - bytes0,
            "consultados": consultados}


def marcar_classes(db, classes, agora: str | None = None) -> int:
    agora = agora or datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        with conn:
            for c in classes:
                conn.execute(
                    """INSERT INTO dp_catalogo_classe (codigo_classe, consultado_em)
                       VALUES (?, ?) ON CONFLICT(codigo_classe) DO UPDATE SET
                           consultado_em=excluded.consultado_em""", (str(c), agora))
        return len(list(classes))
    finally:
        conn.close()


def gravar(db, itens: dict, pdms: dict, agora: str | None = None,
           misses_itens: set[str] | None = None,
           misses_pdms: set[str] | None = None,
           classes_consultadas=None) -> dict:
    """Grava o cache. `misses_*` são códigos consultados e não encontrados:
    entram com campos vazios e `consultado_em`, para a próxima carga não
    repetir a busca (incremental de verdade)."""
    agora = agora or datetime.now().isoformat(timespec="seconds")
    misses_itens = misses_itens or set()
    misses_pdms = misses_pdms or set()
    classes_consultadas = classes_consultadas or ()
    conn = db.get_connection()
    try:
        with conn:
            for c in classes_consultadas:
                conn.execute(
                    """INSERT INTO dp_catalogo_classe (codigo_classe, consultado_em)
                       VALUES (?, ?) ON CONFLICT(codigo_classe) DO UPDATE SET
                           consultado_em=excluded.consultado_em""", (str(c), agora))
            for cod in misses_itens:
                if cod in itens:
                    continue
                conn.execute(
                    """INSERT INTO dp_catalogo_item
                           (codigo_item, codigo_classe, nome_classe, codigo_grupo, nome_grupo,
                            codigo_pdm, nome_pdm, descricao_item, consultado_em)
                       VALUES (?, '', '', '', '', '', '', '', ?)
                       ON CONFLICT(codigo_item) DO NOTHING""", (cod, agora))
            for cod in misses_pdms:
                if cod in pdms:
                    continue
                conn.execute(
                    """INSERT INTO dp_catalogo_pdm
                           (codigo_pdm, nome_pdm, codigo_classe, nome_classe,
                            codigo_grupo, nome_grupo, consultado_em)
                       VALUES (?, '', '', '', '', '', ?)
                       ON CONFLICT(codigo_pdm) DO NOTHING""", (cod, agora))
            for r in itens.values():
                conn.execute(
                    """INSERT INTO dp_catalogo_item
                           (codigo_item, codigo_classe, nome_classe, codigo_grupo, nome_grupo,
                            codigo_pdm, nome_pdm, descricao_item, consultado_em)
                       VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(codigo_item) DO UPDATE SET
                           codigo_classe=excluded.codigo_classe, nome_classe=excluded.nome_classe,
                           codigo_grupo=excluded.codigo_grupo, nome_grupo=excluded.nome_grupo,
                           codigo_pdm=excluded.codigo_pdm, nome_pdm=excluded.nome_pdm,
                           descricao_item=excluded.descricao_item,
                           consultado_em=excluded.consultado_em""",
                    (r["codigo_item"], r["codigo_classe"], r["nome_classe"],
                     r["codigo_grupo"], r["nome_grupo"], r["codigo_pdm"],
                     r["nome_pdm"], r["descricao_item"], agora))
            for r in pdms.values():
                conn.execute(
                    """INSERT INTO dp_catalogo_pdm
                           (codigo_pdm, nome_pdm, codigo_classe, nome_classe,
                            codigo_grupo, nome_grupo, consultado_em)
                       VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(codigo_pdm) DO UPDATE SET
                           nome_pdm=excluded.nome_pdm, codigo_classe=excluded.codigo_classe,
                           nome_classe=excluded.nome_classe, codigo_grupo=excluded.codigo_grupo,
                           nome_grupo=excluded.nome_grupo, consultado_em=excluded.consultado_em""",
                    (r["codigo_pdm"], r["nome_pdm"], r["codigo_classe"],
                     r["nome_classe"], r["codigo_grupo"], r["nome_grupo"], agora))
        return {"itens": len(itens), "pdms": len(pdms),
                "ausentes_itens": len(misses_itens - set(itens)),
                "ausentes_pdms": len(misses_pdms - set(pdms))}
    finally:
        conn.close()


def carregar(db, sessao: SessaoLenta | None = None, gravar_resultado: bool = False,
             limite_classes: int | None = None, ao_medir=None,
             por_codigo: bool = False, limite_codigos: int = 200) -> dict:
    """Carrega o que falta. Mede e (opcionalmente) grava.

    Incremental: classes já varridas ficam em `dp_catalogo_classe` e não são
    baixadas de novo. Com poucos códigos novos (≤ 600) consulta por código;
    `por_codigo=True` força esse modo para uma retentativa limitada.

    `ao_medir(resumo)` é chamado DEPOIS do download e ANTES de gravar — é o
    ponto para mostrar quantos códigos, bytes e tempo antes de criar as linhas.
    """
    from . import repositorio
    repositorio.garantir_tabelas(db)
    f = faltantes(db)
    if not f["codigos_item"] and not f["codigos_pdm"]:
        return {"ok": True, "motivo": "cache completo", "medicao": f}
    sessao = sessao or SessaoLenta()
    t0 = time.perf_counter()
    itens: dict = {}
    pdms: dict = {}
    consultados_item: set[str] = set()
    classes_ok: list[str] = []
    detalhe = []
    # Carga incremental: poucos códigos novos → consulta por código (1 req
    # cada), sem rebaixar classes inteiras. Carga inicial grande → por classe;
    # a classe varrida fica registrada e não é baixada de novo.
    if por_codigo:
        alvo = set(sorted(f["codigos_item"])[:limite_codigos])
        consultados_item = buscar_por_codigo(sessao, alvo, itens)
    elif len(f["codigos_item"]) <= 600:
        consultados_item = buscar_por_codigo(sessao, f["codigos_item"], itens)
    else:
        classes = sorted(f["classes"])
        if limite_classes:
            classes = classes[:limite_classes]
        for classe in classes:
            detalhe.append(buscar_por_classe(sessao, classe, f["codigos_item"],
                                             f["codigos_pdm"], itens, pdms))
            classes_ok.append(classe)
            if len(itens) >= len(f["codigos_item"]):
                break
        # novos códigos de classes já varridas: retentativa por código,
        # limitada (não rebaixa 166 MB; só o que é novo)
        restantes = f["codigos_item"] - set(itens) - consultados_item
        if restantes and len(restantes) <= 600:
            consultados_item |= buscar_por_codigo(sessao, restantes, itens)
    # PDMs que vieram sem item: tenta pela classe informada no plano
    falta_pdm = f["codigos_pdm"] - set(pdms)
    consultados_pdm: set[str] = set()
    if falta_pdm:
        por_classe = {r["codigo_pdm"]: r["codigo_classe"] for r in itens.values()
                      if r.get("codigo_pdm") and r.get("codigo_classe")}
        por_classe.update({k: v for k, v in f.get("pdm_classe", {}).items()
                           if k in falta_pdm and v.isdigit() and len(v) <= 4})
        info_pdm = buscar_pdms(sessao, falta_pdm, pdms, por_classe)
        consultados_pdm = info_pdm.get("consultados", set())
    duracao = round(time.perf_counter() - t0, 2)
    misses_item = consultados_item - set(itens)
    misses_pdm = consultados_pdm - set(pdms)
    resumo = {
        "ok": True, "faltavam": f, "encontrados_item": len(itens), "encontrados_pdm": len(pdms),
        "ausentes_item": len(misses_item), "ausentes_pdm": len(misses_pdm),
        "chamadas": sessao.chamadas, "bytes": sessao.bytes, "duracao_s": duracao,
        "http": dict(sessao.status), "classes": len(detalhe), "detalhe_classes": detalhe[:20],
    }
    if ao_medir:
        ao_medir(resumo)
    if gravar_resultado:
        resumo["gravado"] = gravar(db, itens, pdms, misses_itens=misses_item,
                                   misses_pdms=misses_pdm,
                                   classes_consultadas=classes_ok)
        try:
            cat = repositorio.carregar_catalogo(db)
            resumo["reclassificados"] = repositorio.reclassificar_pca(db, cat)
        except Exception:  # noqa: BLE001
            logger.exception("catálogo carregado, mas a reclassificação do PCA falhou")
    else:
        resumo["gravado"] = {"itens": 0, "pdms": 0}
    return resumo
