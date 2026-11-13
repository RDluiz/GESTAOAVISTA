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
import threading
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
        r = resumo.setdefault(uf, {"meses": 0, "incompletos": [], "compras": 0, "pagamentos": 0, "sem_mudanca": 0})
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


def atualizar_estado(db, uf: str, desde=None, ate=None, hoje=None, sessao=None, catalogo=None) -> dict:
    """Atualiza um estado. Só marca a data da atualização quando todos os
    meses vieram completos — senão a próxima tentativa refaz o período."""
    hoje = hoje or date.today()
    if not desde or not ate:
        d, a = periodo_atualizacao(db, uf, hoje)
        desde, ate = desde or d, ate or a
    r = coletar_periodo(db, [uf], desde, ate, sessao=sessao, catalogo=catalogo)[uf]
    r.update(desde=desde, ate=ate)
    if not r["incompletos"]:
        db.set_meta(META_UF.format(uf=uf), hoje.isoformat())
    return r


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
            _set(resultado=res, mensagem="concluída")
        finally:
            _set(rodando=False, fim=datetime.now().isoformat(timespec="seconds"))

    threading.Thread(target=alvo, daemon=True, name="dados-publicos-licitacoes").start()
    return True


def _vencido(ultima, hoje: date, dias: int) -> bool:
    return dias > 0 and (ultima is None or (hoje - ultima).days >= dias)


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
            "incompletos": sorted({c["ano_mes"] for c in meses_uf if not c["completo"]}),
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

    Só atualiza o que JÁ ESTÁ EM USO e passou de `auto_dias()` sem atualizar.
    None = nada vencido (ou desligado, ou coleta manual rodando);
    True = atualizou tudo completo; False = algo ficou incompleto (entra na
    espera de 1 h do agendador e tenta de novo depois)."""
    db = b.db
    hoje = hoje or date.today()
    dias = auto_dias()
    if dias == 0 or estado()["rodando"]:
        return None
    repositorio.garantir_tabelas(db)
    vencidos = [uf for uf in ufs_ativas()
                if em_uso(db, uf) and _vencido(ultima_atualizacao(db, uf), hoje, dias)]
    plano = plano_em_uso(db) and _vencido(_data(db.get_meta(META_PCA, "")), hoje, dias)
    if not vencidos and not plano:
        return None
    _set(rodando=True, mensagem="atualização automática", inicio=datetime.now().isoformat(timespec="seconds"), fim=None)
    try:
        resumo, ok = {}, True
        catalogo = repositorio.carregar_catalogo(db)
        for uf in vencidos:
            resumo[uf] = atualizar_estado(db, uf, hoje=hoje, catalogo=catalogo)
            ok = ok and not resumo[uf]["incompletos"]
        if plano:
            resumo["plano_de_compras"] = atualizar_plano(db, hoje=hoje, catalogo=catalogo)
            ok = ok and all(p["completo"] for p in resumo["plano_de_compras"].values())
        _set(resultado=resumo, mensagem="atualização automática concluída" if ok else "atualização automática incompleta")
        logger.info("Dados abertos (automático): %s", resumo)
        return ok
    finally:
        _set(rodando=False, fim=datetime.now().isoformat(timespec="seconds"))
