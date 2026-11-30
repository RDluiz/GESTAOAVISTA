"""Orquestra a coleta dos dados abertos — POR DEMANDA.

Decisão do Luiz (27/10/2026): nada de busca diária. Cada estado e o plano de
compras são atualizados quando ele pede (botão "Atualizar" na aba Mercado). A
única coisa automática: um estado JÁ EM USO (que já foi buscado alguma vez)
que passar de `DADOS_PUBLICOS_AUTO_DIAS` dias (padrão 7) sem atualizar se
atualiza sozinho uma vez — o caso do sistema que ficou parado. Estado nunca
buscado nunca é buscado sozinho. `DADOS_PUBLICOS_AUTO_DIAS=0` desliga.

Atualizar um estado busca só o que falta: do mês da última atualização (menos
um) até o mês atual, e no mínimo os últimos meses de RELEITURA (o valor pago de
compras antigas muda; o CE atualiza o pago em lote). Primeira busca: desde
jan/2025.

Peso na máquina (medido em 27/10/2026):
- PB: ~10 chamadas por mês, segundos.
- CE: um mês inteiro de contratos (50 a 85 páginas de 100), ~30 s com 3 pedidos.
- MA: 2 chamadas por mês (~15 s cada); o pagamento vem na linha do empenho, por
  isso relê 6 meses.
- ES: o ano inteiro de uma vez (3 páginas de 32 mil, ~1 min, ~60 MB).
- SC 111 MB, PE 195 MB, MG 20 MB por ano (um download por atualização).
- RJ: o ano em páginas de 20 mil (~5 s cada). PI: ~31 páginas de 100 por mês.
- GO: um CSV de ~2 MB por mês; anos fechados em ZIP.
- BA: um zip de 341 MB (CSV de 2,27 GB, todos os anos) lido em fluxo; minutos.
- Plano de compras: de 1 a 27 páginas por estado; Ministério ~100 páginas.

`DADOS_PUBLICOS_UFS` no .env limita os estados (ex.: "PB"); vazio = todos.
`PCA_UFS` limita os órgãos do plano de compras (ex.: "MA,AM"; "BR" = Ministério).
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime

from . import ba, ce, es, go, ma, mg, pb, pca, pe, pi, repositorio, rj, sc
from .comum import nova_sessao

logger = logging.getLogger("oncoprod.dados_publicos")

FONTES = {"PB": pb.coletar_mes, "CE": ce.coletar_mes, "MA": ma.coletar_mes, "ES": es.coletar_mes,
          "SC": sc.coletar_mes, "PE": pe.coletar_mes, "MG": mg.coletar_mes, "RJ": rj.coletar_mes,
          "PI": pi.coletar_mes, "GO": go.coletar_mes, "BA": ba.coletar_mes}
NOMES = {"PB": "Paraíba", "CE": "Ceará", "MA": "Maranhão", "ES": "Espírito Santo", "SC": "Santa Catarina",
         "PE": "Pernambuco", "MG": "Minas Gerais", "RJ": "Rio de Janeiro", "PI": "Piauí", "GO": "Goiás",
         "BA": "Bahia"}
RELEITURA = {"PB": 3, "CE": 12, "MA": 6, "ES": 2, "SC": 2, "PE": 1, "MG": 3, "RJ": 3, "PI": 3, "GO": 3, "BA": 2}
# meses relidos em toda atualização (o pago muda; SC e GO publicam uma vez por mês)
INICIO_PADRAO = "2025-01"
META_UF = "dados_publicos_uf_{uf}"    # data da última atualização COMPLETA do estado
META_PCA = "dados_publicos_pca_ultima"
AUTO_DIAS_PADRAO = 7

_lock = threading.Lock()
_estado = {"rodando": False, "mensagem": "", "inicio": None, "fim": None, "resultado": None}


def estado() -> dict:
    with _lock:
        return dict(_estado)


def _set(**kw):
    with _lock:
        _estado.update(kw)


# ── Busca por molécula (vencedores do Brasil, Compras.gov) ───────────────
# 23/11/2026: etapa própria, com estado próprio. A parte demorada (1.350
# consultas, dezenas de minutos) é só rede e NÃO segura a trava das coletas —
# os botões "Atualizar" da aba Mercado continuam livres. Só a gravação final
# pega a trava, para nunca duas escritas grandes ao mesmo tempo.
_lock_busca = threading.Lock()
_estado_busca = {"rodando": False, "mensagem": "", "inicio": None, "fim": None, "resultado": None}
ESPERA_TRAVA_BUSCA = 1800.0     # s esperando outra coleta largar o banco para gravar


def estado_busca() -> dict:
    with _lock_busca:
        return dict(_estado_busca)


def _set_busca(**kw):
    with _lock_busca:
        _estado_busca.update(kw)


@contextmanager
def _trava_para_gravar(mensagem: str, espera: float | None = None, passo: float = 5.0):
    """Pega a trava das coletas só para gravar; espera quem estiver com ela."""
    limite = time.monotonic() + (ESPERA_TRAVA_BUSCA if espera is None else espera)
    while True:
        with _lock:
            if not _estado["rodando"]:
                _estado.update(rodando=True, mensagem=mensagem, inicio=datetime.now().isoformat(timespec="seconds"),
                               fim=None)
                break
        if time.monotonic() >= limite:
            raise TimeoutError("outra coleta ficou com o banco; a gravação fica para a próxima tentativa")
        time.sleep(passo)
    try:
        yield
    finally:
        _set(rodando=False, mensagem="", fim=datetime.now().isoformat(timespec="seconds"))


def busca_molecula_nacional(db, hoje: date | None = None, forcar: bool = False) -> dict:
    """Varredura nacional por molécula (licitacoes.busca_por_molecula), no máximo
    2×/semana. Nunca levanta exceção."""
    from . import licitacoes
    with _lock_busca:
        if _estado_busca["rodando"]:
            return {"ja_rodando": True}
        _estado_busca.update(rodando=True, mensagem="vencedores por molécula (Brasil)",
                             inicio=datetime.now().isoformat(timespec="seconds"), fim=None, resultado=None)
    try:
        r = licitacoes._busca_segura(
            db, None, hoje or date.today(), lambda texto: _set_busca(mensagem=texto), forcar=forcar,
            trava=lambda: _trava_para_gravar("gravando vencedores por molécula (Brasil)"))
        _set_busca(resultado={k: v for k, v in r.items() if k != "unidades"})
        if not r.get("em_dia"):
            logger.info("Vencedores por molécula: %s", r)
        return r
    finally:
        _set_busca(rodando=False, mensagem="", fim=datetime.now().isoformat(timespec="seconds"))


def _busca_ok(r: dict) -> bool:
    return bool(r.get("completo") or r.get("em_dia") or r.get("ja_rodando"))


def ufs_ativas() -> list:
    cfg = os.environ.get("DADOS_PUBLICOS_UFS", "").strip()
    if not cfg:
        return list(FONTES)
    return [u.strip().upper() for u in cfg.split(",") if u.strip().upper() in FONTES]


def meses(desde: str, ate: str) -> list:
    """['2025-11', '2025-12', '2026-01'] entre desde e ate, inclusive."""
    a, m = map(int, desde.split("-"))
    fa, fm = map(int, ate.split("-"))
    out = []
    while (a, m) <= (fa, fm):
        out.append((a, m))
        m += 1
        if m > 12:
            a, m = a + 1, 1
    return out


def _mes_anterior(d: date, n: int = 1) -> str:
    a, m = d.year, d.month
    for _ in range(n):
        m -= 1
        if m == 0:
            a, m = a - 1, 12
    return f"{a:04d}-{m:02d}"


#: 19/11/2026 — mês que a fonte AINDA não publicou (GO publica com ~2 meses de
#: atraso): fica pendente no banco (nada se conclui por ausência), mas não é
#: falha — não trava a marcação nem faz a rotina tentar de hora em hora.
_AGUARDANDO = re.compile(r"ainda n[ãa]o publicad", re.I)
#: Buraco que a FONTE não tem como preencher (PE não publica despesa detalhada
#: de 2025): não adianta reler.
_FONTE_NAO_PUBLICA = re.compile(r"n[ãa]o h[áa] CSV|n[ãa]o publica\b", re.I)


def coletar_periodo(db, ufs, desde: str, ate: str, sessao=None, catalogo=None) -> dict:
    """Coleta mês a mês. Um mês que falha fica registrado como incompleto e a
    coleta segue para o próximo. Devolve o resumo por estado."""
    repositorio.garantir_tabelas(db)
    sessao = sessao or nova_sessao()
    catalogo = catalogo or repositorio.carregar_catalogo(db)
    _preparar_versoes(db, sessao, ufs, desde, ate)
    resumo = {}
    for uf in ufs:
        fn = FONTES[uf]
        r = resumo.setdefault(uf, {"meses": 0, "incompletos": [], "aguardando": [], "compras": 0, "pagamentos": 0,
                                   "sem_mudanca": 0})
        for ano, mes in meses(desde, ate):
            _set(mensagem=f"{uf} {mes:02d}/{ano}")
            compras, pagamentos, rels = fn(sessao, ano, mes)
            r["meses"] += 1
            if rels and all(getattr(x, "sem_mudanca", False) for x in rels):
                # arquivo igual ao da última leitura completa: o mês no banco continua valendo
                r["sem_mudanca"] += 1
                continue
            repositorio.gravar(db, compras, pagamentos, rels, catalogo)
            r["compras"] += len(compras)
            r["pagamentos"] += len(pagamentos)
            if not all(x.completo for x in rels):
                motivos = [d for x in rels if not x.completo for d in (x.detalhe or [])]
                if motivos and all(_AGUARDANDO.search(str(d)) for d in motivos):
                    r["aguardando"].append(f"{ano:04d}-{mes:02d}")
                else:
                    r["incompletos"].append(f"{ano:04d}-{mes:02d}")
    _guardar_versoes(db, sessao, resumo)
    if ufs:
        repositorio.marcar_sem_descricao(db)
        # O resumo SQL do modo "Todos" lê pago_calc; os pagamentos acabaram de
        # entrar. Falha não invalida a coleta.
        try:
            repositorio.recalcular_pago_calc(db)
        except Exception:  # noqa: BLE001
            logger.exception("pago_calc não recalculado após a coleta")
    return resumo


META_VERSOES = "dados_publicos_versoes_arquivos"


def _preparar_versoes(db, sessao, ufs, desde: str, ate: str) -> None:
    """Download condicional dos arquivos grandes (BA, PE, SC, MG): a versão
    (data de alteração + tamanho no catálogo) da última leitura COMPLETA, e a
    regra de quando dá para pular — todos os meses pedidos daquele estado/ano
    já completos no banco (mês nunca lido sempre baixa)."""
    import json
    try:
        antigas = json.loads(db.get_meta(META_VERSOES, "") or "{}")
    except (TypeError, ValueError):
        antigas = {}
    pedidos: dict = {}
    for ano, mes in meses(desde, ate):
        pedidos.setdefault(ano, set()).add(f"{ano:04d}-{mes:02d}")
    conn = db.get_connection()
    try:
        completos = {(u, am) for u, am in conn.execute("SELECT uf, ano_mes FROM dp_coletas WHERE completo=1")}
    except Exception:  # noqa: BLE001
        completos = set()
    finally:
        conn.close()

    def pode_pular(uf: str, anos: set) -> bool:
        alvo = [am for a in anos for am in pedidos.get(a, ())]
        return bool(alvo) and all((uf, am) in completos for am in alvo)

    try:
        sessao._versoes_antigas = {k: v[1] if isinstance(v, list) else v for k, v in antigas.items()}
        sessao._pode_pular = pode_pular
        sessao._versoes_novas = {}
    except AttributeError:
        pass


def _guardar_versoes(db, sessao, resumo: dict) -> None:
    """Grava a versão nova só dos estados que terminaram sem mês incompleto."""
    import json
    novas = getattr(sessao, "_versoes_novas", None) or {}
    if not novas:
        return
    try:
        guardadas = json.loads(db.get_meta(META_VERSOES, "") or "{}")
    except (TypeError, ValueError):
        guardadas = {}
    for chave, (uf, versao) in novas.items():
        if uf in resumo and not resumo[uf]["incompletos"]:
            guardadas[chave] = versao
    db.set_meta(META_VERSOES, json.dumps(guardadas))


def orgaos_pca() -> list:
    """Órgãos do plano de compras. `PCA_UFS` no .env limita (ex.: "MA,AM,BR")."""
    cfg = os.environ.get("PCA_UFS", "").strip()
    if not cfg:
        return list(pca.ORGAOS)
    alvo = {u.strip().upper() for u in cfg.split(",") if u.strip()}
    return [o for o in pca.ORGAOS if o["uf"] in alvo]


def anos_pca(hoje: date | None = None) -> list:
    """Ano corrente e o seguinte: o plano do ano que vem sai no meio do atual."""
    a = (hoje or date.today()).year
    return [a, a + 1]


def coletar_pca(db, orgaos=None, anos=None, sessao=None, catalogo=None) -> dict:
    """Plano de compras de cada órgão e ano. Um órgão que falha fica
    registrado como incompleto e a coleta segue."""
    repositorio.garantir_tabelas(db)
    sessao = sessao or nova_sessao()
    catalogo = catalogo or repositorio.carregar_catalogo(db)
    resumo = {}
    for org in (orgaos if orgaos is not None else orgaos_pca()):
        for ano in (anos or anos_pca()):
            _set(mensagem=f"Plano de compras {org['sigla']} {ano}")
            itens, uns, rel = pca.coletar_orgao(sessao, org, ano)
            r = repositorio.gravar_pca(db, itens, uns, rel, catalogo)
            resumo[f"{org['sigla']} {ano}"] = {"existe": rel.existe, **r}
    # O plano mudou: refaz o cruzamento com os nossos contratos. Falhar aqui
    # não invalida a coleta; o meta fica velho e a tela avisa para recalcular.
    try:
        from . import cruzamento
        cruzamento.reconstruir(db)
        repositorio.reconstruir_precos(db)
        repositorio.recalcular_rateio(db)
        repositorio.recalcular_pago_calc(db)
    except Exception:  # noqa: BLE001
        logger.exception("Falha ao reconstruir o cruzamento/preços/rateio")
    return resumo


def auto_dias() -> int:
    """Dias sem atualizar até a atualização automática. 0 = nunca."""
    try:
        return max(0, int(os.environ.get("DADOS_PUBLICOS_AUTO_DIAS", AUTO_DIAS_PADRAO)))
    except ValueError:
        return AUTO_DIAS_PADRAO


def _mes(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _data(s: str):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def ultima_atualizacao(db, uf: str):
    return _data(db.get_meta(META_UF.format(uf=uf), ""))


def em_uso(db, uf: str) -> bool:
    """Estado já buscado alguma vez (tem mês registrado)."""
    return any(c["uf"] == uf for c in repositorio.coletas(db))


def periodo_atualizacao(db, uf: str, hoje: date | None = None) -> tuple:
    """(desde, até) que uma atualização do estado precisa buscar."""
    hoje = hoje or date.today()
    ate = _mes(hoje)
    ultima = ultima_atualizacao(db, uf)
    if ultima is None:
        meses_uf = [c["ano_mes"] for c in repositorio.coletas(db) if c["uf"] == uf and c["completo"]]
        if not meses_uf:
            return INICIO_PADRAO, ate                    # primeira busca
        a, m = map(int, max(meses_uf).split("-"))
        ultima = date(a, m, 1)
    desde = min(_mes_anterior(ultima, 1), _mes_anterior(hoje, RELEITURA.get(uf, 3)))
    return max(desde, INICIO_PADRAO), ate


def atualizar_estado(db, uf: str, desde=None, ate=None, hoje=None, sessao=None, catalogo=None,
                     marcar: bool = True) -> dict:
    """Atualiza um estado. Só marca a data da atualização quando todos os
    meses vieram completos — senão a próxima tentativa refaz o período.
    `marcar=False`: fatia de uma carga maior — não marca a data (a carga não acabou)."""
    hoje = hoje or date.today()
    if not desde or not ate:
        d, a = periodo_atualizacao(db, uf, hoje)
        desde, ate = desde or d, ate or a
    r = coletar_periodo(db, [uf], desde, ate, sessao=sessao, catalogo=catalogo)[uf]
    r.update(desde=desde, ate=ate)
    if marcar:
        r["buracos"] = reler_buracos(db, uf, desde, sessao=sessao, catalogo=catalogo)
    if not r["incompletos"] and marcar:
        db.set_meta(META_UF.format(uf=uf), hoje.isoformat())
    return r


def buracos(db, uf: str, antes_de: str) -> list:
    """Meses incompletos ANTERIORES à janela de releitura (`antes_de`, AAAA-MM),
    fora os que a fonte não tem como preencher."""
    return sorted({c["ano_mes"] for c in repositorio.coletas(db)
                   if c["uf"] == uf and not c["completo"] and c["ano_mes"] < antes_de
                   and not _FONTE_NAO_PUBLICA.search(str(c.get("detalhe") or ""))})


def reler_buracos(db, uf: str, antes_de: str, sessao=None, catalogo=None) -> dict:
    """19/11/2026: mês que falhou e saiu da janela de releitura nunca mais era
    buscado (MA fev/2025 e mar/2026, HTTP 500 em 28/10). Agora cada atualização
    completa relê esses meses um a um. O que continuar falhando fica pendente
    no banco e NÃO trava a marcação do estado (senão a janela cresceria sem fim)."""
    out = {"relidos": [], "pendentes": []}
    for am in buracos(db, uf, antes_de):
        try:
            r = coletar_periodo(db, [uf], am, am, sessao=sessao, catalogo=catalogo)[uf]
        except Exception:  # noqa: BLE001 — buraco é bônus; não derruba a atualização
            logger.exception("Releitura do buraco %s %s", uf, am)
            out["pendentes"].append(am)
            continue
        out["pendentes" if (r["incompletos"] or r["aguardando"]) else "relidos"].append(am)
    return out


def meses_por_rodada() -> int:
    """Teto de meses por estado em cada rodada automática (carga inicial fatiada)."""
    try:
        return max(1, int(os.environ.get("DADOS_PUBLICOS_MESES_POR_RODADA", "6")))
    except ValueError:
        return 6


def _somar_meses(ano_mes: str, n: int) -> str:
    a, m = map(int, ano_mes.split("-"))
    t = a * 12 + (m - 1) + n
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def plano_em_uso(db) -> bool:
    repositorio.garantir_tabelas(db)
    conn = db.get_connection()
    try:
        return bool(conn.execute("SELECT 1 FROM dp_pca_planos LIMIT 1").fetchone())
    finally:
        conn.close()


def atualizar_plano(db, hoje=None, sessao=None, catalogo=None) -> dict:
    hoje = hoje or date.today()
    res = coletar_pca(db, anos=anos_pca(hoje), sessao=sessao, catalogo=catalogo)
    # "Possível corte na publicação" é limitação da fonte, não falha da
    # coleta: o plano não é completo, mas a data da atualização avança.
    if all(p["completo"] or p.get("possivel_corte") for p in res.values()):
        db.set_meta(META_PCA, hoje.isoformat())
    return res


def coletar_em_segundo_plano(db, ufs, desde=None, ate=None, plano: bool = False) -> bool:
    """Para os botões da tela. Sem `desde`/`ate`, cada estado busca só o que
    falta (ver periodo_atualizacao). False se já há coleta rodando."""
    with _lock:
        if _estado["rodando"]:
            return False
        _estado.update(rodando=True, mensagem="iniciando", inicio=datetime.now().isoformat(timespec="seconds"),
                       fim=None, resultado=None)

    def alvo():
        try:
            res = {}
            catalogo = repositorio.carregar_catalogo(db)
            for uf in ufs:
                res[uf] = atualizar_estado(db, uf, desde, ate, catalogo=catalogo)
            if plano:
                res["plano_de_compras"] = atualizar_plano(db, catalogo=catalogo)
            _set(resultado=res, mensagem="concluída")
        except Exception as e:  # noqa: BLE001
            logger.exception("Coleta de dados abertos falhou")
            _set(resultado={"erro": str(e)}, mensagem="falhou")
        finally:
            _set(rodando=False, fim=datetime.now().isoformat(timespec="seconds"))

    threading.Thread(target=alvo, daemon=True, name="dados-publicos").start()
    return True


def coletar_licitacoes_em_segundo_plano(db, ufs) -> bool:
    """Botão "Atualizar vencedores e preços": itens licitados pelos estados
    (licitacoes.py). Divide a trava com as outras coletas, para nunca duas
    escritas grandes ao mesmo tempo. False se já há coleta rodando."""
    from . import licitacoes
    with _lock:
        if _estado["rodando"]:
            return False
        _estado.update(rodando=True, mensagem="vencedores e preços", inicio=datetime.now().isoformat(timespec="seconds"),
                       fim=None, resultado=None)

    def alvo():
        res = {}
        try:
            for uf in ufs:
                _set(mensagem=f"vencedores e preços: {uf}")
                try:
                    res[f"licitacoes_{uf}"] = licitacoes.atualizar(
                        db, uf, progresso=lambda texto, uf=uf: _set(mensagem=f"{uf} · {texto}"))
                except Exception as e:  # noqa: BLE001
                    logger.exception("Vencedores e preços %s falhou", uf)
                    res[f"licitacoes_{uf}"] = {"erro": str(e)}
            # 18/11/2026: contratos federais vigentes (nacional, no máximo 1×/dia)
            try:
                from . import transparencia_contratos as TC
                _set(mensagem="contratos federais (Portal da Transparência)")
                r = TC.atualizar(db, progresso=lambda texto: _set(mensagem=texto))
                res["contratos_federais"] = {k: v for k, v in r.items() if k != "orgaos"}
            except Exception as e:  # noqa: BLE001
                logger.exception("Contratos federais falharam")
                res["contratos_federais"] = {"erro": str(e)}
            _set(resultado=res, mensagem="concluída")
        finally:
            _set(rodando=False, fim=datetime.now().isoformat(timespec="seconds"))
        busca_molecula_nacional(db)       # fora da trava; no máximo 2×/semana

    threading.Thread(target=alvo, daemon=True, name="dados-publicos-licitacoes").start()
    return True


def _vencido(ultima, hoje: date, dias: int) -> bool:
    return dias > 0 and (ultima is None or (hoje - ultima).days >= dias)


def _tipo_pendencia(c: dict) -> str:
    det = str(c.get("detalhe") or "")
    if _AGUARDANDO.search(det):
        return "aguardando"
    if _FONTE_NAO_PUBLICA.search(det):
        return "fonte_nao_publica"
    return "incompleto"


def situacao(db, hoje: date | None = None) -> dict:
    """O que a tela mostra: cada estado e o plano, quando atualizou, se venceu."""
    hoje = hoje or date.today()
    dias = auto_dias()
    cols = repositorio.coletas(db)
    estados = []
    for uf in ufs_ativas():
        meses_uf = [c for c in cols if c["uf"] == uf]
        ultima = ultima_atualizacao(db, uf)
        estados.append({
            "uf": uf, "nome": NOMES.get(uf, uf), "em_uso": bool(meses_uf),
            "ultima_atualizacao": ultima.isoformat() if ultima else "",
            "meses": len({c["ano_mes"] for c in meses_uf}),
            # 20/11/2026: separados — só "incompletos" é falha nossa/da fonte fora do ar.
            "incompletos": sorted({c["ano_mes"] for c in meses_uf if not c["completo"]
                                   and _tipo_pendencia(c) == "incompleto"}),
            "aguardando": sorted({c["ano_mes"] for c in meses_uf if not c["completo"]
                                  and _tipo_pendencia(c) == "aguardando"}),
            "fonte_nao_publica": sorted({c["ano_mes"] for c in meses_uf if not c["completo"]
                                         and _tipo_pendencia(c) == "fonte_nao_publica"}),
            "de": min((c["ano_mes"] for c in meses_uf), default=""),
            "ate": max((c["ano_mes"] for c in meses_uf), default=""),
            "desatualizado": bool(meses_uf) and _vencido(ultima, hoje, dias)})
    ult_pca = _data(db.get_meta(META_PCA, ""))
    usa_pca = plano_em_uso(db)
    return {"estados": estados, "auto_dias": dias,
            "plano": {"em_uso": usa_pca, "ultima_atualizacao": ult_pca.isoformat() if ult_pca else "",
                      "orgaos": [o["sigla"] for o in orgaos_pca()],
                      "desatualizado": usa_pca and _vencido(ult_pca, hoje, dias)}}


def rotina_automatica(b, hoje: date | None = None):
    """Rotina do agendador (app/rotinas.py), conferida a cada 10 minutos.

    Decisão do Luiz (18/11/2026): a coleta é NACIONAL — todo estado com leitor
    (e o plano de compras) é atualizado sozinho quando passa de `auto_dias()`,
    mesmo que ninguém o tenha pedido antes (antes: só o que já estava em uso).
    Estado nunca coletado entra em fatias de `meses_por_rodada()` meses, para a
    1ª carga não segurar o banco horas; a fatia que não chega a hoje devolve
    False e a próxima rodada continua do último mês completo.
    None = nada vencido (ou desligado, ou coleta manual rodando);
    True = atualizou tudo completo; False = algo ficou incompleto (entra na
    espera de 1 h do agendador e tenta de novo depois)."""
    db = b.db
    hoje = hoje or date.today()
    dias = auto_dias()
    if dias == 0 or estado()["rodando"]:
        return None
    repositorio.garantir_tabelas(db)
    vencidos = [uf for uf in ufs_ativas() if _vencido(ultima_atualizacao(db, uf), hoje, dias)]
    plano = _vencido(_data(db.get_meta(META_PCA, "")), hoje, dias)
    if not vencidos and not plano:
        return None
    _set(rodando=True, mensagem="atualização automática", inicio=datetime.now().isoformat(timespec="seconds"), fim=None)
    try:
        resumo, ok = {}, True
        catalogo = repositorio.carregar_catalogo(db)
        for uf in vencidos:
            desde, ate = periodo_atualizacao(db, uf, hoje)
            fim_fatia = ate
            if ultima_atualizacao(db, uf) is None:
                # 1ª carga em fatias, CONTINUANDO do último mês completo. CORRIGIDO
                # 19/11/2026: a fatia recomeçava sempre do mesmo mês (o período sai da
                # janela de releitura — 12 meses no CE, 6 no MA) e nunca chegava a
                # hoje: a data não era marcada e a rotina "falhava" toda hora.
                feitos = [c["ano_mes"] for c in repositorio.coletas(db) if c["uf"] == uf and c["completo"]]
                if feitos:
                    desde = min(ate, max(desde, _somar_meses(max(feitos), -1)))   # relê o último
                fim_fatia = min(ate, _somar_meses(desde, meses_por_rodada() - 1))
            try:
                resumo[uf] = atualizar_estado(db, uf, desde=desde, ate=fim_fatia, hoje=hoje, catalogo=catalogo,
                                              marcar=fim_fatia == ate)
                ok = ok and not resumo[uf]["incompletos"] and fim_fatia == ate
            except Exception as e:  # noqa: BLE001 — um estado fora do ar não para os outros
                logger.exception("Atualização automática de %s falhou", uf)
                resumo[uf] = {"erro": str(e)}
                ok = False
        if plano:
            resumo["plano_de_compras"] = atualizar_plano(db, hoje=hoje, catalogo=catalogo)
            # 19/11/2026: mesmo critério de atualizar_plano — o teto de 1.000 itens do
            # PNCP (SES-PE, HEMOPE, Estado do Ceará) é aviso no plano, não falha: repetir
            # de hora em hora traz os mesmos 1.000.
            ok = ok and all(p["completo"] or p.get("possivel_corte")
                            for p in resumo["plano_de_compras"].values())
        _set(resultado=resumo, mensagem="atualização automática concluída" if ok else "atualização automática incompleta")
        logger.info("Dados abertos (automático): %s", resumo)
        return ok
    finally:
        _set(rodando=False, fim=datetime.now().isoformat(timespec="seconds"))


# ── itens licitados das 27 UFs + contratos federais (18/11/2026) ────────

def _sem_orgao_mapeado(uf: str) -> bool:
    """UF lida pelo Compras.gov sem nenhum órgão publicador mapeado (hoje: PR).
    A coleta dela é sempre incompleta e não adianta repetir a cada hora."""
    from . import br_compras, licitacoes
    return licitacoes.FONTES.get(uf) == "compras_gov" and not br_compras.ORGAOS.get(uf)


def _fontes_extras() -> list:
    """Fontes estaduais próprias que complementam vencedor e preço (18/11/2026):
    atas da SESAP-RN e dados abertos da SES-RS (contratos e estoque)."""
    from . import rn_atas, rs_saude
    return [("atas SESAP-RN", rn_atas), ("SES-RS (contratos e estoque)", rs_saude)]


def rotina_licitacoes_nacional(b, hoje: date | None = None, forcar: bool = False):
    """Rotina do agendador (decisão do Luiz, 18/11/2026: coleta nacional).

    Itens licitados (vencedor e preço) das 27 UFs — cada uma no máximo 1×/dia,
    incremental pela meta da própria UF — e depois os contratos federais
    vigentes (Portal da Transparência). Uma UF fora do ar não para as outras.
    Por último, fora da trava, a busca por molécula (nacional, 2×/semana —
    busca_molecula_nacional); incompleta, conta como falha e a próxima tentativa
    só refaz as consultas que faltaram.
    None = nada a fazer (ou outra coleta rodando); True = tudo completo;
    False = algo ficou incompleto (o agendador espera 1 h e tenta o que faltou)."""
    from . import licitacoes
    from . import transparencia_contratos as TC
    db = b.db
    hoje = hoje or date.today()
    # forcar (atualizador geral, --forcar): refaz também o que já rodou hoje.
    pendentes = [uf for uf in licitacoes.FONTES
                 if (forcar or db.get_meta(licitacoes.META.format(uf=uf), "") != hoje.isoformat())
                 and not _sem_orgao_mapeado(uf)]
    tc_feito = not forcar and db.get_meta(TC.META_DIA, "") == hoje.isoformat()
    extras = [(nome, m) for nome, m in _fontes_extras()
              if forcar or db.get_meta(m.META_DIA, "") != hoje.isoformat()]
    busca = forcar or licitacoes.busca_molecula_pendente(db, hoje)
    if not pendentes and tc_feito and not extras:
        if not busca:
            return None
        return _busca_ok(busca_molecula_nacional(db, hoje, forcar))
    ok = _rotina_estados(db, hoje, forcar, pendentes, tc_feito, extras)
    if ok is None:
        return None
    if busca:
        # 23/11/2026: depois de largar a trava, uma vez só (antes: dentro de cada UF).
        ok = _busca_ok(busca_molecula_nacional(db, hoje, forcar)) and ok
    return ok


def _rotina_estados(db, hoje, forcar, pendentes, tc_feito, extras):
    from . import licitacoes
    from . import transparencia_contratos as TC
    with _lock:
        if _estado["rodando"]:
            return None
        _estado.update(rodando=True, mensagem="vencedores e preços (Brasil)",
                       inicio=datetime.now().isoformat(timespec="seconds"), fim=None, resultado=None)
    res, ok = {}, True
    try:
        for uf in pendentes:
            _set(mensagem=f"vencedores e preços: {uf}")
            try:
                r = licitacoes.atualizar(db, uf, hoje=hoje,
                                         progresso=lambda texto, uf=uf: _set(mensagem=f"{uf} · {texto}"))
                res[uf] = {"completo": bool(r.get("completo")), "gravados": r.get("gravados", 0)}
                ok = ok and bool(r.get("completo"))
            except Exception as e:  # noqa: BLE001
                logger.exception("Vencedores e preços %s falhou", uf)
                res[uf] = {"erro": str(e)}
                ok = False
        if not tc_feito:
            _set(mensagem="contratos federais (Portal da Transparência)")
            try:
                r = TC.atualizar(db, hoje=hoje, progresso=lambda texto: _set(mensagem=texto), forcar=forcar)
                res["contratos_federais"] = {k: v for k, v in r.items() if k != "orgaos"}
                ok = ok and bool(r.get("completo") or r.get("ja_feita_hoje"))
            except Exception as e:  # noqa: BLE001
                logger.exception("Contratos federais falharam")
                res["contratos_federais"] = {"erro": str(e)}
                ok = False
        for nome, m in extras:
            _set(mensagem=nome)
            try:
                r = m.atualizar(db, hoje=hoje, progresso=lambda texto: _set(mensagem=texto), forcar=forcar)
                res[nome] = {k: v for k, v in r.items() if k != "detalhe"} | {"detalhe": r.get("detalhe", [])[:3]}
                ok = ok and bool(r.get("completo") or r.get("ja_feita_hoje"))
            except Exception as e:  # noqa: BLE001
                logger.exception("%s falhou", nome)
                res[nome] = {"erro": str(e)}
                ok = False
        _set(resultado=res, mensagem="vencedores e preços (Brasil) concluída" if ok
             else "vencedores e preços (Brasil) incompleta")
        logger.info("Vencedores e preços (automático): %s", res)
        return ok
    finally:
        _set(rodando=False, fim=datetime.now().isoformat(timespec="seconds"))
