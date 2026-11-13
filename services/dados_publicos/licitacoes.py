"""Vencedores e preços — itens licitados pelos estados (tabela dp_licitacao_itens).

Decisão do Luiz (03/11/2026): complementar o PNCP e a transparência com os
portais de COMPRAS dos estados — quem venceu cada item, a que preço — começando
pelo Nordeste e depois o resto do Brasil, e usar isso nos cruzamentos com os
nossos contratos, o PNCP e o plano de compras.

Por que não é redundante com o que já existe (medido em 03/11/2026, PB):
- a transparência (dp_compras) diz o que foi EMPENHADO e PAGO, sem preço por
  item nem licitação;
- o PNCP, do jeito que o sistema busca, só traz as moléculas que perguntamos:
  na SES-PB, 48 moléculas da carteira em 2025-2026;
- a API de compras da PB traz TODOS os itens licitados do estado de uma vez
  (~26 mil itens/2 anos, ~3 s): 496 itens de 158 moléculas da carteira na
  SES-PB, 110 delas fora do que o sistema conhecia (~R$ 73 mi), com vencedor
  e preço homologado em 100% dos itens.
Todo processo da PB também está no PNCP (urlPncp): guardamos o número de
controle para que o mesmo processo conte uma vez só nos cruzamentos.

Regras (as mesmas da aba Mercado):
- só por clique (nada roda sozinho); só dados de 01/01/2025 em diante;
- só medicamento: molécula da carteira na descrição, ou forma farmacêutica +
  dose declaradas;
- grava por chave (upsert). Nada é apagado por ausência: uma coleta que falha
  fica registrada como incompleta em dp_licitacao_coletas (silêncio da fonte).
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, datetime

from . import pb
from .comum import CNPJ_ONCOPROD_RAIZ, ErroFonte, cnpj14, norm, so_digitos
from .. import apresentacao as A

logger = logging.getLogger("oncoprod.dados_publicos.licitacoes")

INICIO = "2025-01-01"           # regra do Luiz (29/10/2026): nada antes disto
NOMES = {"AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas", "BA": "Bahia", "CE": "Ceará",
         "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão", "MT": "Mato Grosso",
         "MS": "Mato Grosso do Sul", "MG": "Minas Gerais", "PA": "Pará", "PB": "Paraíba", "PR": "Paraná",
         "PE": "Pernambuco", "PI": "Piauí", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte",
         "RS": "Rio Grande do Sul", "RO": "Rondônia", "RR": "Roraima", "SC": "Santa Catarina", "SP": "São Paulo",
         "SE": "Sergipe", "TO": "Tocantins"}
#: Fonte de cada UF. RS: LicitaCon do TCE-RS (vencedor e preço homologado por item,
#: 4,4 MB, baixado só quando muda — 08/11/2026). PB e SE: portal do estado (a PB não lança o resultado no
#: PNCP — 1 em 2025; o ComprasNet.SE traz a ata com CNPJ). Os demais: dados
#: abertos do Compras.gov.br (resultados do PNCP), que substituem PDF e
#: planilha (MA e RN) — decisão do Luiz em 03/11/2026.
FONTES = {uf: "compras_gov" for uf in NOMES}
FONTES.update({"PB": "pb_compras", "SE": "se_comprasnet", "RS": "tce_rs_licitacon"})
#: Fontes aposentadas: as linhas delas saem do banco na primeira abertura.
FONTES_APOSENTADAS = ("ma_siga",)
META = "dados_publicos_licit_{uf}"

#: A PB devolve processos de anos anteriores ao do item (item de 2026 em
#: processo de 2025): as contratações são lidas desde este ano para achar o
#: órgão e a data de cada processo. Não são gravadas.
ANO_MIN_CONTRATACOES = 2022


# ── tabela ──────────────────────────────────────────────────────────────

_TABELA_PRONTA: set = set()


def garantir_tabela(db, forcar: bool = False) -> None:
    """Cria/atualiza as tabelas. Nas leituras roda UMA vez por banco em cada
    processo: as telas chamam isto a cada leitura, e escrever aqui (DELETE das
    fontes aposentadas) fazia a leitura esperar qualquer coleta em andamento.
    As coletas (que já escrevem) passam forcar=True."""
    marca_db = getattr(db, "db_path", None) or getattr(db, "caminho", None) or id(db)
    if marca_db in _TABELA_PRONTA and not forcar:
        return
    conn = db.get_connection()
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_licitacao_itens (
                    uf TEXT NOT NULL, chave TEXT NOT NULL, fonte TEXT, orgao TEXT, orgao_cnpj TEXT,
                    processo TEXT, numero_licitacao TEXT, modalidade TEXT, registro_preco INTEGER,
                    numero_controle_pncp TEXT, data TEXT, ano_mes TEXT, descricao TEXT,
                    unidade_medida TEXT, quantidade REAL, valor_unit_estimado REAL,
                    valor_unit_homologado REAL, valor_total_homologado REAL,
                    fornecedor_cnpj TEXT, fornecedor_raiz TEXT, fornecedor_nome TEXT,
                    moleculas TEXT, molecula_chave TEXT, dose_mg REAL, forma TEXT,
                    coletado_em TEXT, PRIMARY KEY (uf, chave))""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_licit_chave ON dp_licitacao_itens(uf, molecula_chave)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_licit_forn ON dp_licitacao_itens(fornecedor_raiz)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_licitacao_coletas (
                    uf TEXT NOT NULL, fonte TEXT NOT NULL, ano INTEGER NOT NULL, completo INTEGER,
                    lidos INTEGER, declarados INTEGER, gravados INTEGER, detalhe TEXT, coletado_em TEXT,
                    PRIMARY KEY (uf, fonte, ano))""")
            colunas = {r[1] for r in conn.execute("PRAGMA table_info(dp_licitacao_itens)")}
            if "marca" not in colunas:
                conn.execute("ALTER TABLE dp_licitacao_itens ADD COLUMN marca TEXT")
            if "esfera" not in colunas:
                # E estadual, M municipal, F federal. Tudo o que existia era estadual.
                conn.execute("ALTER TABLE dp_licitacao_itens ADD COLUMN esfera TEXT DEFAULT 'E'")
            for f in FONTES_APOSENTADAS:
                if conn.execute("SELECT 1 FROM dp_licitacao_itens WHERE fonte=? LIMIT 1", (f,)).fetchone():
                    conn.execute("DELETE FROM dp_licitacao_itens WHERE fonte=?", (f,))
                if conn.execute("SELECT 1 FROM dp_licitacao_coletas WHERE fonte=? LIMIT 1", (f,)).fetchone():
                    conn.execute("DELETE FROM dp_licitacao_coletas WHERE fonte=?", (f,))
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_licit_fonte ON dp_licitacao_itens(fonte)")
        _TABELA_PRONTA.add(marca_db)
    finally:
        conn.close()


# ── PB: API de dados abertos, módulo de compras ─────────────────────────

_URL_PNCP = re.compile(r"/(\d{14})/(\d{4})/(\d+)")


def controle_pncp(url: str) -> str:
    """'…/editais/08778268000160/2025/1142' -> '08778268000160-1-001142/2025'
    (o formato de numero_controle_pncp do resto do sistema)."""
    m = _URL_PNCP.search(str(url or ""))
    if not m:
        return ""
    return f"{m.group(1)}-1-{int(m.group(3)):06d}/{m.group(2)}"


def _s(v) -> str:
    return "" if v is None else " ".join(str(v).split())


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _data(c: dict) -> str:
    for k in ("dataAdjudicacao", "dataAbertura", "dataCriacao"):
        d = _s(c.get(k))[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            return d
    return ""


def _chave(*partes) -> str:
    return hashlib.sha1("|".join(str(p) for p in partes).encode("utf-8")).hexdigest()[:20]


def item_pb(it: dict, contr: dict | None) -> dict:
    """Linha crua da PB -> dicionário pronto para classificar e gravar."""
    contr = contr or {}
    desc = _s(it.get("descricao"))
    url = _s(contr.get("urlPncp"))
    qtd = _f(it.get("quantidade"))
    unit = _f(it.get("valorUnitarioHomologado"))
    # Pessoa física: não guardamos CPF (só o nome), nem raiz de CNPJ inventada.
    pf = str(it.get("tipoPessoa") or "").strip().upper().startswith("F")
    forn = "" if pf else cnpj14(it.get("cpfCnpjFornecedor"))
    data = _data(contr)
    return {
        "uf": "PB", "fonte": "pb_compras",
        "chave": _chave(it.get("nuProcesso"), desc, forn, qtd, unit, it.get("unidadeMedida")),
        "orgao": _s(contr.get("nomeOrgao")), "orgao_cnpj": (_URL_PNCP.search(url).group(1) if _URL_PNCP.search(url) else ""),
        "processo": _s(it.get("nuProcesso")), "numero_licitacao": _s(contr.get("numeroLicitacao")),
        "modalidade": _s(contr.get("modalidade")),
        "registro_preco": 1 if str(contr.get("registroPreco") or "").strip().upper() in ("1", "S", "SIM", "TRUE") else 0,
        "numero_controle_pncp": controle_pncp(url), "data": data, "ano_mes": data[:7],
        "ano_item": int(_f(it.get("ano"))) or None,
        "descricao": desc, "unidade_medida": _s(it.get("unidadeMedida")), "quantidade": qtd,
        "valor_unit_estimado": _f(it.get("valorUnitarioEstimado")), "valor_unit_homologado": unit,
        "valor_total_homologado": round(qtd * unit, 2) if qtd and unit else 0.0,
        "fornecedor_cnpj": forn, "fornecedor_raiz": forn[:8] if forn else "",
        "fornecedor_nome": _s(it.get("razaoSocialFornecedor")),
    }


def coletar_pb(sessao, hoje: date | None = None):
    """(itens, relatórios por ano). Lê as contratações (para órgão/data/PNCP)
    e os itens de 2025 até o ano atual. Ano cujos itens falharam fica
    incompleto e não é gravado pela metade."""
    hoje = hoje or date.today()
    anos_itens = list(range(int(INICIO[:4]), hoje.year + 1))
    contratacoes, rels = {}, {}
    falha_contr = []
    for ano in range(ANO_MIN_CONTRATACOES, hoje.year + 1):
        try:
            for c in pb._todas_as_paginas(sessao, "/compras/contratacoes", {"ano": ano}):
                contratacoes[_s(c.get("numeroProcesso"))] = c
        except ErroFonte as e:
            falha_contr.append(str(e))
            logger.warning("%s", e)
    itens = []
    for ano in anos_itens:
        rel = {"uf": "PB", "fonte": "pb_compras", "ano": ano, "completo": True, "lidos": 0,
               "declarados": 0, "gravados": 0, "detalhe": list(falha_contr)}
        if falha_contr:
            # Sem as contratações não dá para saber órgão/data: o ano não é concluído.
            rel["completo"] = False
        try:
            brutos = pb._todas_as_paginas(sessao, "/compras/itens_contratacoes", {"ano": ano})
        except ErroFonte as e:
            rel["completo"] = False
            rel["detalhe"].append(str(e))
            rels[ano] = rel
            continue
        rel["lidos"] = rel["declarados"] = len(brutos)
        sem_processo = 0
        for it in brutos:
            c = contratacoes.get(_s(it.get("nuProcesso")))
            if c is None:
                sem_processo += 1
            itens.append(item_pb(it, c))
        if sem_processo:
            rel["detalhe"].append(f"{sem_processo} itens sem contratação correspondente (órgão/data desconhecidos)")
        rels[ano] = rel
    return itens, list(rels.values())


# ── classificação ───────────────────────────────────────────────────────

def _universo(conn):
    from . import cruzamento
    return cruzamento._universo(conn)


def classificar(item: dict, indice) -> dict | None:
    """Molécula (critério canônico do cruzamento), apresentação e o filtro de
    medicamento. None = não é medicamento: não entra no banco."""
    from . import cruzamento
    desc = item.get("descricao") or ""
    achados = cruzamento._mols_no_texto(desc, indice)
    if not achados and item.get("_pdm"):
        # descrição pobre: o nome do medicamento no catálogo do governo (PDM) decide
        achados = cruzamento._mols_no_texto(item["_pdm"], indice)
    ap = A.analisar(desc, unidade=item.get("unidade_medida") or "")
    tem_forma_dose = bool(ap.forma) and bool(ap.dose_mg or ap.concentracao_mg_ml)
    if not achados and not tem_forma_dose:
        return None
    if not achados and _NAO_REMEDIO.search(norm(desc)):
        return None
    chaves = sorted(achados.keys(), key=len, reverse=True)
    out = dict(item)
    out["moleculas"] = "|".join(achados[k] for k in chaves)
    out["molecula_chave"] = "|".join(" ".join(k) for k in chaves)
    out["dose_mg"] = ap.dose_mg
    out["forma"] = ap.forma or ""
    return out


#: Itens com forma + dose que não são remédio (reagente, teste, saneante).
_NAO_REMEDIO = re.compile(
    r"\b(REAGENTE|TESTE|KIT|CALIBRADOR|CONTROLE|SANEANTE|DETERGENTE|DESINFETANTE|ALCOOL|"
    r"SERINGA|AGULHA|EQUIPO|LUVA|SONDA|CATETER|FIO|CURATIVO|DIETA|SUPLEMENTO|FORMULA)\b")


# ── gravação ────────────────────────────────────────────────────────────

_COLS = ("uf", "chave", "fonte", "orgao", "orgao_cnpj", "processo", "numero_licitacao", "modalidade",
         "registro_preco", "numero_controle_pncp", "data", "ano_mes", "descricao", "unidade_medida",
         "quantidade", "valor_unit_estimado", "valor_unit_homologado", "valor_total_homologado",
         "fornecedor_cnpj", "fornecedor_raiz", "fornecedor_nome", "moleculas", "molecula_chave",
         "dose_mg", "forma", "marca", "esfera", "coletado_em")
# marca: só a busca por molécula traz; a fusão de duplicatas copia para a linha do
# órgão — uma nova coleta do órgão (sem marca) não pode apagá-la.
_SQL = (f"INSERT INTO dp_licitacao_itens ({', '.join(_COLS)}) VALUES ({', '.join('?' * len(_COLS))}) "
        "ON CONFLICT(uf, chave) DO UPDATE SET "
        + ", ".join(f"{c}=excluded.{c}" if c != "marca" else "marca=COALESCE(NULLIF(excluded.marca,''), marca)"
                    for c in _COLS if c not in ("uf", "chave")))

#: Mesma compra lida por dois caminhos (órgão no PNCP / portal e busca por molécula):
#: mesmo estado, fornecedor, molécula, quantidade e preço, datas até 120 dias de distância
#: (cada fonte data de um jeito; PB: adjudicação). Fica a linha da outra fonte
#: (tem número de controle do PNCP), com a marca da busca por molécula.
JANELA_MESMA_COMPRA = 120


def fundir_duplicatas(conn) -> int:
    """Copia a marca e apaga a linha repetida da busca por molécula. Devolve quantas saíram.

    Em Python, uma passada só (era um SELECT correlacionado em SQL: com 118 mil
    linhas da busca por molécula, em 08/11/2026, segurou o banco travado por
    minutos — a tela inteira de Mercado dava "database is locked")."""
    from .pesquisa_preco import FONTE
    outras: dict[tuple, list] = {}
    for rowid, uf, raiz, qtd, unit, data, marca, mol in conn.execute(
            "SELECT rowid, uf, fornecedor_raiz, quantidade, valor_unit_homologado, data, marca, molecula_chave "
            "FROM dp_licitacao_itens WHERE fonte<>? AND COALESCE(fornecedor_raiz,'')<>''", (FONTE,)):
        try:
            d = date.fromisoformat(str(data)[:10])
        except ValueError:
            continue
        k = (uf, raiz, round(float(qtd or 0), 3), round(float(unit or 0), 2), mol or "")
        outras.setdefault(k, []).append((d, rowid, marca or ""))
    if not outras:
        return 0
    apagar, marcar = [], {}
    for rowid, uf, raiz, qtd, unit, data, marca, mol in conn.execute(
            "SELECT rowid, uf, fornecedor_raiz, quantidade, valor_unit_homologado, data, marca, molecula_chave "
            "FROM dp_licitacao_itens WHERE fonte=? AND COALESCE(fornecedor_raiz,'')<>''", (FONTE,)):
        # mesma molécula também: em 08/11/2026 uma linha da API da PB descrita como
        # LEUPRORRELINA (R$ 3,86 × 300.000) ganhou a marca ENTRESTO da busca por
        # molécula — era a mesma compra com a descrição trocada NA FONTE.
        cand = outras.get((uf, raiz, round(float(qtd or 0), 3), round(float(unit or 0), 2), mol or ""))
        if not cand:
            continue
        try:
            d = date.fromisoformat(str(data)[:10])
        except ValueError:
            continue
        par = next((c for c in cand if abs((c[0] - d).days) <= JANELA_MESMA_COMPRA), None)
        if par is None:
            continue
        apagar.append((rowid,))
        if marca and not par[2] and par[1] not in marcar:
            marcar[par[1]] = marca
    if marcar:
        conn.executemany("UPDATE dp_licitacao_itens SET marca=? WHERE rowid=?",
                         [(m, r) for r, m in marcar.items()])
    if apagar:
        conn.executemany("DELETE FROM dp_licitacao_itens WHERE rowid=?", apagar)
    return len(apagar)


def _dentro_do_periodo(it: dict) -> bool:
    if it.get("data"):
        return it["data"] >= INICIO
    return (it.get("ano_item") or 0) >= int(INICIO[:4])


def gravar(db, itens: list, rels: list, agora: str | None = None) -> dict:
    """Classifica, filtra e grava. Devolve o resumo por ano."""
    garantir_tabela(db, forcar=True)
    agora = agora or datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        _u, indice = _universo(conn)
        por_ano = {(r["uf"], r["ano"]): r for r in rels}
        linhas, descartados = [], {"fora_do_periodo": 0, "nao_medicamento": 0}
        for it in itens:
            if not _dentro_do_periodo(it):
                descartados["fora_do_periodo"] += 1
                continue
            c = classificar(it, indice)
            if c is None:
                descartados["nao_medicamento"] += 1
                continue
            c["coletado_em"] = agora
            c.setdefault("esfera", "E")          # leitores estaduais (PB, SE, RS, órgãos do PNCP)
            linhas.append(c)
            r = por_ano.get((it.get("uf"), it.get("ano_item")))
            if r is not None:
                r["gravados"] += 1
        with conn:
            conn.executemany(_SQL, [tuple(c.get(k) for k in _COLS) for c in linhas])
            fundidas = fundir_duplicatas(conn) if linhas else 0
            for r in rels:
                conn.execute(
                    "INSERT INTO dp_licitacao_coletas (uf, fonte, ano, completo, lidos, declarados, gravados, detalhe, coletado_em) "
                    "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(uf, fonte, ano) DO UPDATE SET "
                    "completo=excluded.completo, lidos=excluded.lidos, declarados=excluded.declarados, "
                    "gravados=excluded.gravados, detalhe=excluded.detalhe, coletado_em=excluded.coletado_em",
                    (r["uf"], r["fonte"], r["ano"], int(r["completo"]), r["lidos"], r["declarados"],
                     r["gravados"], "; ".join(r["detalhe"])[:2000], agora))
    finally:
        conn.close()
    return {"gravados": len(linhas), "descartados": descartados, "repetidos_fundidos": fundidas,
            "anos": {r["ano"]: {k: r[k] for k in ("completo", "lidos", "gravados")} for r in rels},
            "completo": all(r["completo"] for r in rels)}


def atualizar(db, uf: str, sessao=None, hoje: date | None = None, progresso=None) -> dict:
    """O botão "Atualizar vencedores e preços" de um estado."""
    uf = uf.upper()
    if uf not in FONTES:
        raise ValueError(f"Sem leitor de itens licitados para {uf}.")
    from .comum import nova_sessao
    sessao = sessao or nova_sessao()
    hoje = hoje or date.today()
    if uf == "PB":
        itens, rels = coletar_pb(sessao, hoje)
    elif uf == "SE":
        from . import se_compras
        itens, rels = se_compras.coletar(sessao, hoje, inicio=int(INICIO[:4]))
    elif uf == "RS":
        from . import rs_licitacon
        etags = {o: db.get_meta(rs_licitacon.META.format(orgao=o), "") for o in rs_licitacon.ORGAOS}
        itens, rels, etags, sem_mudanca = rs_licitacon.coletar(sessao, hoje, INICIO, etags, progresso)
        if sem_mudanca and not itens and all(r["completo"] for r in rels):
            # arquivo igual ao da última leitura: o que está no banco continua valendo
            db.set_meta(META.format(uf=uf), hoje.isoformat())
            return {"gravados": 0, "descartados": {}, "anos": {}, "completo": True, "sem_mudanca": True,
                    "busca_molecula": _busca_segura(db, sessao, hoje, progresso)}
        for o, e in etags.items():
            if e and all(r["completo"] for r in rels):
                db.set_meta(rs_licitacon.META.format(orgao=o), e)
    else:
        from . import br_compras
        # A leitura mês a mês sem filtro de classe (09/11/2026) acha itens que a
        # leitura antiga perdia (classe nula). A 1ª coleta nela é COMPLETA, não
        # incremental — senão só os últimos 90 dias seriam relidos.
        mensal = db.get_meta(META_MENSAL.format(uf=uf), "")
        ultima = (db.get_meta(META.format(uf=uf), "") or "") if mensal else ""
        itens, rels = br_compras.coletar(sessao, uf, hoje, inicio=int(INICIO[:4]), progresso=progresso, ultima=ultima)
    res = gravar(db, itens, rels)
    if res["completo"]:
        db.set_meta(META.format(uf=uf), hoje.isoformat())
        if FONTES.get(uf, "compras_gov") == "compras_gov":
            db.set_meta(META_MENSAL.format(uf=uf), hoje.isoformat())
    res["busca_molecula"] = _busca_segura(db, sessao, hoje, progresso)
    return res


def _busca_segura(db, sessao, hoje, progresso) -> dict:
    """A busca por molécula complementa; nunca derruba a coleta do estado."""
    try:
        return busca_por_molecula(db, sessao, hoje, progresso)
    except Exception as e:  # noqa: BLE001
        logger.exception("Busca por molécula")
        return {"erro": str(e)}


META_MARCA_V2 = "dados_publicos_marca_fusao_v2"
META_MENSAL = "licitacoes_{uf}_leitura_mensal"


def busca_por_molecula(db, sessao=None, hoje: date | None = None, progresso=None, forcar: bool = False) -> dict:
    """Varredura nacional da Pesquisa de Preço (pesquisa_preco.py), no máximo 1×/dia.
    Grava todos os estados; só é marcada como feita se completa."""
    from . import pesquisa_preco as P
    from .comum import nova_sessao
    hoje = hoje or date.today()
    if not forcar and db.get_meta(P.META_DIA, "") == hoje.isoformat():
        return {"ja_feita_hoje": True}
    garantir_tabela(db, forcar=True)
    conn = db.get_connection()
    try:
        pdms = P.pdms_da_carteira(conn)
    finally:
        conn.close()
    if not pdms:
        # catálogo vazio = não sabemos o que perguntar; nunca vira "zero itens"
        rels = [{"uf": uf, "fonte": P.FONTE, "ano": a, "completo": False, "lidos": 0, "declarados": 0,
                 "gravados": 0, "detalhe": ["Busca por molécula: catálogo de PDM vazio (atualize o catálogo)"]}
                for uf in NOMES for a in range(int(INICIO[:4]), hoje.year + 1)]
        gravar(db, [], rels)
        return {"completo": False, "medicamentos": 0}
    sessao = sessao or nova_sessao()
    itens, rels = P.coletar(sessao, pdms, list(NOMES), hoje, INICIO, progresso)
    if not db.get_meta(META_MARCA_V2, ""):
        # A 1ª fusão (08/11/2026) não exigia a mesma molécula e copiou marca errada
        # para linhas de outras fontes. Limpa uma vez; esta gravação recopia certo.
        conn = db.get_connection()
        try:
            with conn:
                conn.execute("UPDATE dp_licitacao_itens SET marca=NULL WHERE fonte<>? AND marca IS NOT NULL",
                             (P.FONTE,))
        finally:
            conn.close()
        db.set_meta(META_MARCA_V2, hoje.isoformat())
    res = gravar(db, itens, rels)
    if res["completo"]:
        db.set_meta(P.META_DIA, hoje.isoformat())
    try:   # CNPJ do órgão comprador — para a aba Contratos reconhecer o mesmo cliente
        uasg = P.atualizar_uasgs(db, sessao, list(NOMES), hoje, progresso=progresso)
    except Exception as e:  # noqa: BLE001
        logger.exception("Cadastro de UASG")
        uasg = {"erro": str(e)}
    return {"completo": res["completo"], "medicamentos": len(pdms), "gravados": res["gravados"],
            "repetidos_fundidos": res["repetidos_fundidos"], "unidades": uasg}


def situacao(db) -> list:
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        cols = conn.execute("SELECT uf, ano, completo, gravados, detalhe, coletado_em, fonte FROM dp_licitacao_coletas").fetchall()
        n = dict(conn.execute("SELECT uf, COUNT(*) FROM dp_licitacao_itens GROUP BY uf").fetchall())
    finally:
        conn.close()
    out = []
    for uf in FONTES:
        mine = [c for c in cols if c[0] == uf and c[6] in (FONTES[uf], "comprasgov_preco")]
        out.append({"uf": uf, "nome": NOMES.get(uf, uf), "itens": n.get(uf, 0),
                    "ultima_atualizacao": db.get_meta(META.format(uf=uf), ""),
                    "anos": [{"ano": c[1], "completo": bool(c[2]), "gravados": c[3], "detalhe": c[4]} for c in mine],
                    "incompleto": any(not c[2] for c in mine)})
    return out


# ── cruzamento com os nossos contratos ──────────────────────────────────

_cache_contratos: dict = {}


def _chaves_contratos(conn) -> dict:
    """{uf: {molecula_chave: [contratos...]}} dos nossos contratos.
    Mesma chave do cruzamento do plano (base_lista sem sal, associação
    ordenada). Em cache enquanto a tabela de contratos não mudar."""
    from . import cruzamento
    from .. import molecula_norm as M
    arquivo = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    assinatura = (arquivo, *conn.execute("SELECT COUNT(*), MAX(rowid) FROM contratos").fetchone())
    if _cache_contratos.get("assinatura") == assinatura:
        return _cache_contratos["dados"]
    dados: dict = {}
    for uf, pa, contrato, vig, cnpj in conn.execute(
            "SELECT UPPER(COALESCE(uf_cliente,'')), principio_ativo, contrato, vigencia, cnpj FROM contratos "
            "WHERE COALESCE(principio_ativo,'')<>''"):
        chaves = []
        for parte in cruzamento._componentes(pa):
            base = tuple(M.base_lista(norm(parte)))
            if base:
                chaves.append(base)
        if not chaves:
            continue
        k = "|".join(" ".join(c) for c in sorted(chaves, key=len, reverse=True))
        dados.setdefault(uf, {}).setdefault(k, []).append(
            {"contrato": str(contrato or ""), "vigencia": str(vig or "")[:10], "cnpj": so_digitos(cnpj)})
    _cache_contratos.update(assinatura=assinatura, dados=dados)
    return dados


def relacao(item: dict, contratos_uf: dict, hoje: str) -> str:
    """nosso | concorrente_com_contrato_nosso | sem_contrato_nosso | fora_da_carteira."""
    if item.get("fornecedor_raiz") == CNPJ_ONCOPROD_RAIZ:
        return "nosso"
    k = item.get("molecula_chave") or ""
    if not k:
        return "fora_da_carteira"
    if k in contratos_uf:
        return "concorrente_com_contrato_nosso"
    return "sem_contrato_nosso"


RELACOES = {
    "nosso": "Vencido pela Oncoprod",
    "concorrente_com_contrato_nosso": "Concorrente venceu molécula que temos contrato no estado",
    "sem_contrato_nosso": "Molécula da carteira sem contrato nosso no estado (oportunidade)",
    "fora_da_carteira": "Fora da carteira",
}


# ── consultas ───────────────────────────────────────────────────────────

def _where(f: dict) -> tuple[str, list]:
    cond, args = ["1=1"], []
    ufs = [u.strip().upper() for u in str(f.get("uf") or "").split(",") if u.strip()]
    if ufs:
        cond.append(f"uf IN ({','.join('?' * len(ufs))})")
        args += ufs
    if f.get("data_ini"):
        cond.append("data >= ?"); args.append(f["data_ini"])
    if f.get("data_fim"):
        cond.append("data <= ?"); args.append(f["data_fim"])
    if f.get("molecula"):
        partes = [norm(m) for m in str(f["molecula"]).split(",") if m.strip()]
        cond.append("(" + " OR ".join(["moleculas LIKE ?"] * len(partes)) + ")")
        args += [f"%{p}%" for p in partes]
    if f.get("fornecedor"):
        v = norm(f["fornecedor"])
        d = so_digitos(v)
        if len(d) >= 8:
            cond.append("fornecedor_raiz = ?"); args.append(d[:8])
        else:
            cond.append("UPPER(fornecedor_nome) LIKE ?"); args.append(f"%{v}%")
    if f.get("orgao"):
        cond.append("UPPER(orgao) LIKE ?"); args.append(f"%{norm(f['orgao'])}%")
    if f.get("busca"):
        cond.append("UPPER(descricao) LIKE ?"); args.append(f"%{norm(f['busca'])}%")
    esferas = [e.strip().upper() for e in str(f.get("esfera") or "").split(",") if e.strip()]
    if esferas:
        cond.append(f"COALESCE(esfera,'E') IN ({','.join('?' * len(esferas))})")
        args += esferas
    if f.get("so_carteira"):
        cond.append("COALESCE(molecula_chave,'') <> ''")
    return " AND ".join(cond), args


def listar(db, f: dict | None = None, pagina: int = 1, por_pagina: int = 50) -> dict:
    """Itens licitados com a relação com os nossos contratos, e o resumo."""
    f = f or {}
    garantir_tabela(db)
    where, args = _where(f)
    hoje = date.today().isoformat()
    conn = db.get_connection()
    try:
        contratos = _chaves_contratos(conn)
        cols = [c for c in _COLS if c != "coletado_em"]
        todas = [dict(zip(cols, r)) for r in conn.execute(
            f"SELECT {', '.join(cols)} FROM dp_licitacao_itens WHERE {where} "
            "ORDER BY data DESC, valor_total_homologado DESC", args).fetchall()]
    finally:
        conn.close()
    for r in todas:
        r["relacao"] = relacao(r, contratos.get(r["uf"], {}), hoje)
        if r["relacao"] == "concorrente_com_contrato_nosso":
            r["contratos_nossos"] = contratos[r["uf"]][r["molecula_chave"]][:3]
    alvo = f.get("relacao") or ""
    filtradas = [r for r in todas if not alvo or r["relacao"] == alvo]
    resumo = {"itens": len(todas), "valor": round(sum(r["valor_total_homologado"] or 0 for r in todas), 2),
              "moleculas": len({r["molecula_chave"] for r in todas if r["molecula_chave"]}),
              "fornecedores": len({r["fornecedor_raiz"] for r in todas if r["fornecedor_raiz"]})}
    por_esfera = {}
    for r in todas:
        e = por_esfera.setdefault(r.get("esfera") or "E", {"itens": 0, "valor": 0.0})
        e["itens"] += 1
        e["valor"] += r["valor_total_homologado"] or 0
    resumo["por_esfera"] = {k: {"itens": v["itens"], "valor": round(v["valor"], 2)} for k, v in por_esfera.items()}
    por_relacao = {}
    for r in todas:
        p = por_relacao.setdefault(r["relacao"], {"itens": 0, "valor": 0.0, "moleculas": set()})
        p["itens"] += 1
        p["valor"] += r["valor_total_homologado"] or 0
        if r["molecula_chave"]:
            p["moleculas"].add(r["molecula_chave"])
    resumo["por_relacao"] = {k: {"itens": v["itens"], "valor": round(v["valor"], 2), "moleculas": len(v["moleculas"]),
                                 "rotulo": RELACOES[k]} for k, v in por_relacao.items()}
    forn = {}
    for r in filtradas:
        if not r["fornecedor_raiz"]:
            continue
        x = forn.setdefault(r["fornecedor_raiz"], {"raiz": r["fornecedor_raiz"], "nome": r["fornecedor_nome"],
                                                   "itens": 0, "valor": 0.0, "moleculas": set()})
        x["itens"] += 1
        x["valor"] += r["valor_total_homologado"] or 0
        if r["moleculas"]:
            x["moleculas"].update(r["moleculas"].split("|"))
    top = sorted(forn.values(), key=lambda x: -x["valor"])[:15]
    for x in top:
        x["valor"] = round(x["valor"], 2)
        x["moleculas"] = len(x["moleculas"])
        x["oncoprod"] = x["raiz"] == CNPJ_ONCOPROD_RAIZ
    i = (max(1, pagina) - 1) * por_pagina
    return {"resumo": resumo, "fornecedores": top, "total": len(filtradas),
            "linhas": filtradas[i:i + por_pagina], "situacao": situacao(db)}


def vencedores_por_chave(db, pares) -> dict:
    """{(uf, molecula_chave): {último vencedor, preço, data, órgão, nosso}}.
    Para anexar ao plano de compras: quem atende hoje e a referência de preço."""
    pares = {(u, k) for u, k in pares if u and k}
    if not pares:
        return {}
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        out = {}
        for uf in {u for u, _ in pares}:
            ks = [k for u, k in pares if u == uf]
            for i in range(0, len(ks), 400):
                lote = ks[i:i + 400]
                rows = conn.execute(
                    f"SELECT molecula_chave, fornecedor_nome, fornecedor_raiz, valor_unit_homologado, "
                    f"unidade_medida, data, orgao, descricao, marca FROM dp_licitacao_itens "
                    f"WHERE uf=? AND molecula_chave IN ({','.join('?' * len(lote))}) AND fornecedor_raiz<>'' "
                    f"ORDER BY data DESC", [uf, *lote]).fetchall()
                for k, nome, raiz_, unit, um, data, orgao, desc, marca in rows:
                    d = out.setdefault((uf, k), {"vezes": 0, "fornecedores": set()})
                    d["vezes"] += 1
                    d["fornecedores"].add(raiz_)
                    if "fornecedor" not in d:
                        d.update(fornecedor=nome, raiz=raiz_, preco=unit, unidade=um, data=data,
                                 orgao=orgao, descricao=desc, marca=marca or "",
                                 nosso=raiz_ == CNPJ_ONCOPROD_RAIZ)
    finally:
        conn.close()
    for d in out.values():
        d["fornecedores"] = len(d["fornecedores"])
    return out


def anexar_vencedores(db, linhas: list) -> list:
    """Acrescenta `vencedor_ref` às linhas do plano (uf + molecula_chave).
    Nunca derruba a consulta do plano: qualquer erro devolve as linhas como vieram."""
    try:
        mapa = vencedores_por_chave(db, [(r.get("uf"), r.get("molecula_chave")) for r in linhas])
    except Exception:  # noqa: BLE001
        logger.exception("Vencedores para o plano")
        return linhas
    for r in linhas:
        v = mapa.get((r.get("uf"), r.get("molecula_chave")))
        if v:
            r["vencedor_ref"] = v
    return linhas
