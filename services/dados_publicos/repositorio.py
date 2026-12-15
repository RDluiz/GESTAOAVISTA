"""Gravação e catálogo dos dados abertos (tabelas dp_*).

Regras:
- Grava por chave (upsert). Uma linha que não voltou numa coleta NÃO é
  apagada: a fonte pode simplesmente não tê-la olhado (silêncio da fonte).
- Cada mês coletado fica registrado em `dp_coletas`, com `completo` 0/1. A
  tela mostra quais meses estão incompletos; nada conclui ausência sobre eles.
- Molécula, marca e "é medicamento" são calculados na gravação a partir da
  descrição e do catálogo da carteira, e podem ser recalculados quando o
  catálogo muda (`recalcular_classificacao`).
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
import html
import logging
import re
from collections import Counter, defaultdict
from datetime import date, datetime

from . import rateio as _rateio
from ..razao_social import tirar_razao_social
from .comum import GENERICOS, Catalogo, eh_medicamento, extrair_marca, norm, termos_da_molecula
from .. import apresentacao as A
from .. import molecula_norm as M

logger = logging.getLogger("oncoprod.dados_publicos")


# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabelas(db) -> None:
    conn = db.get_connection()
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_compras (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uf TEXT NOT NULL, fonte TEXT NOT NULL, chave TEXT NOT NULL,
                    tipo TEXT NOT NULL, data TEXT, ano_mes TEXT,
                    orgao TEXT, unidade TEXT,
                    fornecedor_cnpj TEXT, fornecedor_raiz TEXT, fornecedor_nome TEXT,
                    descricao TEXT, elemento INTEGER, num_empenho TEXT, processo TEXT,
                    situacao TEXT, valor REAL, valor_pago REAL,
                    medicamento INTEGER DEFAULT 0, moleculas TEXT DEFAULT '', marca TEXT DEFAULT '',
                    rateio_json TEXT DEFAULT '', rateio_base TEXT DEFAULT '',
                    rateio_estimado INTEGER DEFAULT 1, pago_calc REAL,
                    coletado_em TEXT,
                    UNIQUE(uf, chave))""")
            for col, ddl in (
                ("rateio_json", "rateio_json TEXT DEFAULT ''"),
                ("rateio_base", "rateio_base TEXT DEFAULT ''"),
                ("rateio_estimado", "rateio_estimado INTEGER DEFAULT 1"),
                ("pago_calc", "pago_calc REAL"),
            ):
                try:
                    conn.execute(f"SELECT {col} FROM dp_compras LIMIT 1")
                except Exception:  # noqa: BLE001
                    conn.execute(f"ALTER TABLE dp_compras ADD COLUMN {ddl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_compras_uf_data ON dp_compras(uf, data)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_compras_raiz ON dp_compras(fornecedor_raiz)")
            # Resumo "Todos os estados" em SQL puro (medido: p95 ~169 ms em 186
            # mil compras simuladas). Cobre UF/período e as colunas do agregado.
            conn.execute("""CREATE INDEX IF NOT EXISTS idx_dp_compras_resumo
                            ON dp_compras(medicamento, ano_mes, uf, tipo, fornecedor_raiz,
                                          valor, pago_calc, situacao)""")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_preco_referencia (
                    molecule_key TEXT NOT NULL, molecule TEXT, uf TEXT,
                    source TEXT, source_id TEXT, date TEXT, price REAL,
                    dose_mg REAL, forma TEXT, unidade TEXT, coletado_em TEXT,
                    outlier INTEGER DEFAULT 0, motivo_outlier TEXT DEFAULT '')""")
            for col, ddl in (
                ("outlier", "outlier INTEGER DEFAULT 0"),
                ("motivo_outlier", "motivo_outlier TEXT DEFAULT ''"),
            ):
                try:
                    conn.execute(f"SELECT {col} FROM dp_preco_referencia LIMIT 1")
                except Exception:  # noqa: BLE001
                    conn.execute(f"ALTER TABLE dp_preco_referencia ADD COLUMN {ddl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_preco_mol_uf ON dp_preco_referencia(molecule_key, uf, date)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_preco_mol ON dp_preco_referencia(molecule_key, date)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pagamentos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uf TEXT NOT NULL, chave TEXT NOT NULL, data TEXT, ano_mes TEXT,
                    orgao TEXT, num_empenho TEXT,
                    fornecedor_cnpj TEXT, fornecedor_raiz TEXT, fornecedor_nome TEXT,
                    valor REAL, coletado_em TEXT,
                    UNIQUE(uf, chave))""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_pag_emp ON dp_pagamentos(uf, fornecedor_raiz, num_empenho)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_coletas (
                    uf TEXT NOT NULL, ano_mes TEXT NOT NULL, fonte TEXT NOT NULL,
                    completo INTEGER, registros INTEGER, total_fonte INTEGER,
                    detalhe TEXT, coletado_em TEXT,
                    PRIMARY KEY(uf, ano_mes, fonte))""")
            # Plano de compras (PCA). Desde 28/10/2026 guarda TODOS os itens,
            # com o grupo da classificação em camadas (Ponto 7): o que não é
            # medicamento fica visível em "mostrar excluídos", nunca apagado.
            # Item VIGENTE = lido_em >= ultima_completa da sua unidade: visto na
            # última leitura completa (ou depois). Item que saiu do plano numa
            # leitura completa deixa de ser vigente, mas não é apagado.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pca_itens (
                    cnpj TEXT NOT NULL, ano INTEGER NOT NULL, sequencial INTEGER NOT NULL,
                    numero_item INTEGER NOT NULL,
                    uf TEXT, orgao TEXT, unidade TEXT, descricao TEXT,
                    classificacao_cod TEXT, classificacao_nome TEXT, categoria TEXT,
                    unidade_fornecimento TEXT, quantidade REAL, valor_unitario REAL, valor_total REAL,
                    data_desejada TEXT, atualizado_fonte TEXT,
                    codigo_item TEXT DEFAULT '', pdm_codigo TEXT DEFAULT '',
                    pdm_nome TEXT DEFAULT '', identificado INTEGER DEFAULT 0,
                    grupo TEXT DEFAULT '', regra TEXT DEFAULT '', motivo TEXT DEFAULT '',
                    acao_judicial INTEGER DEFAULT 0, classificado_em TEXT,
                    moleculas TEXT DEFAULT '', moleculas_extras TEXT DEFAULT '', lido_em TEXT,
                    PRIMARY KEY(cnpj, ano, sequencial, numero_item))""")
            for col, ddl in (
                ("codigo_item", "codigo_item TEXT DEFAULT ''"),
                ("pdm_codigo", "pdm_codigo TEXT DEFAULT ''"),
                ("pdm_nome", "pdm_nome TEXT DEFAULT ''"),
                ("identificado", "identificado INTEGER DEFAULT 0"),
                ("grupo", "grupo TEXT DEFAULT ''"),
                ("regra", "regra TEXT DEFAULT ''"),
                ("motivo", "motivo TEXT DEFAULT ''"),
                ("acao_judicial", "acao_judicial INTEGER DEFAULT 0"),
                ("classificado_em", "classificado_em TEXT"),
                ("moleculas_extras", "moleculas_extras TEXT DEFAULT ''"),
            ):
                try:
                    conn.execute(f"SELECT {col} FROM dp_pca_itens LIMIT 1")
                except Exception:  # noqa: BLE001
                    conn.execute(f"ALTER TABLE dp_pca_itens ADD COLUMN {ddl}")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_pca_uf ON dp_pca_itens(uf, ano)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_pca_grupo ON dp_pca_itens(ano, uf, grupo)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_pca_unid ON dp_pca_itens(cnpj, ano, sequencial)")
            # Catálogo CATMAT/PDM só dos códigos usados nos planos. Consultado
            # uma vez (`consultado_em`); não busca de novo o que já está aqui.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_catalogo_item (
                    codigo_item TEXT PRIMARY KEY, codigo_classe TEXT, nome_classe TEXT,
                    codigo_grupo TEXT, nome_grupo TEXT, codigo_pdm TEXT, nome_pdm TEXT,
                    descricao_item TEXT, consultado_em TEXT)""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_catalogo_classe ON dp_catalogo_item(codigo_classe)")
            # Classes já varridas: a próxima carga NÃO rebaixa a classe inteira
            # (o 1º carregamento custou 166 MB/38 min; não pode repetir).
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_catalogo_classe (
                    codigo_classe TEXT PRIMARY KEY, consultado_em TEXT)""")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_catalogo_pdm (
                    codigo_pdm TEXT PRIMARY KEY, nome_pdm TEXT, codigo_classe TEXT,
                    nome_classe TEXT, codigo_grupo TEXT, nome_grupo TEXT,
                    consultado_em TEXT)""")
            # Correção manual do item planejado (admin). Vale em toda
            # reconstrução, inclusive quando o plano é relido.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pca_correcao (
                    cnpj TEXT NOT NULL, ano INTEGER NOT NULL, sequencial INTEGER NOT NULL,
                    numero_item INTEGER NOT NULL, grupo TEXT NOT NULL,
                    molecula TEXT DEFAULT '', motivo TEXT DEFAULT '', usuario TEXT DEFAULT '',
                    criado_em TEXT, atualizado_em TEXT,
                    PRIMARY KEY(cnpj, ano, sequencial, numero_item))""")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pca_unidades (
                    cnpj TEXT NOT NULL, ano INTEGER NOT NULL, sequencial INTEGER NOT NULL,
                    nome TEXT, quantidade_fonte INTEGER, valor_fonte REAL, itens_lidos INTEGER,
                    lido_em TEXT, ultima_completa TEXT,
                    PRIMARY KEY(cnpj, ano, sequencial))""")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_pca_planos (
                    cnpj TEXT NOT NULL, ano INTEGER NOT NULL,
                    uf TEXT, orgao TEXT, existe INTEGER, completo INTEGER,
                    valor_fonte REAL, quantidade_fonte INTEGER, itens_lidos INTEGER,
                    itens_medicamento INTEGER, valor_medicamento REAL,
                    atualizado_fonte TEXT, detalhe TEXT, coletado_em TEXT,
                    PRIMARY KEY(cnpj, ano))""")
    finally:
        conn.close()


# ── catálogo da carteira ────────────────────────────────────────────────

def _exibicao(nome_norm: str, termo: str) -> str:
    return f"INSULINA {termo}" if "INSULINA" in nome_norm.split() else termo


def _lab(s) -> str:
    return norm(html.unescape(str(s or "")))


def carregar_catalogo(db) -> Catalogo:
    """Moléculas da carteira: cadastro de produtos prioritários + princípios
    ativos dos nossos contratos. Laboratório vem dos dois.

    A MARCA do cadastro também vira termo de busca ('VOTRIENT' -> PAZOPANIBE),
    porque muitas descrições trazem só o nome comercial. Marca que aparece em
    mais de uma molécula é ambígua e fica de fora."""
    cat = Catalogo()
    conn = db.get_connection()
    try:
        linhas, marcas = [], []
        for sql in ("SELECT COALESCE(NULLIF(molecula,''), principio_ativo), laboratorio FROM produtos_prioritarios",
                    "SELECT principio_ativo, laboratorio FROM contratos WHERE COALESCE(principio_ativo,'')<>''"):
            try:
                linhas.extend(conn.execute(sql).fetchall())
            except Exception as e:  # noqa: BLE001 — tabela ausente num banco novo
                logger.info("Catálogo: %s (%s)", sql.split()[3], e)
        try:
            marcas = conn.execute("""SELECT marca, COALESCE(NULLIF(molecula,''), principio_ativo),
                                            COALESCE(laboratorio,'')
                                     FROM produtos_prioritarios WHERE COALESCE(marca,'')<>''""").fetchall()
        except Exception:  # noqa: BLE001
            marcas = []
    finally:
        conn.close()
    from .comum import SINONIMOS as _SINONIMOS
    sinonimo_display = {s: t for t, variantes in _SINONIMOS.items() for s in variantes}
    for nome, lab in linhas:
        # 09/11/2026: tira o laboratório/razão social colado no princípio ativo
        # (produto 598 gerava as "moléculas" BRASIL e GLAXOSMITHKLINE).
        n = norm(tirar_razao_social(nome, lab))
        if not n:
            continue
        for t in termos_da_molecula(n):
            exib = cat.termos.setdefault(t, sinonimo_display.get(t) or _exibicao(n, t))
            if _lab(lab):
                cat.laboratorio.setdefault(exib, set()).add(_lab(lab))
    por_marca = {}
    for marca, nome, lab_marca in marcas:
        m, n = norm(marca), norm(tirar_razao_social(nome, lab_marca))
        termos = termos_da_molecula(n)
        if len(m) < 4 or " " in m or m in GENERICOS or not termos or m in cat.termos:
            continue
        por_marca.setdefault(m, set()).add(cat.termos.get(termos[0], _exibicao(n, termos[0])))
    for m, mols in por_marca.items():
        if len(mols) == 1:
            cat.termos[m] = next(iter(mols))
    return cat.compilar()


def classificar(desc: str, elemento, tipo: str, cat: Catalogo):
    """(medicamento 0/1, 'MOL1|MOL2', marca) de uma descrição."""
    if tipo == "anulacao":
        return 0, "", ""
    mols = cat.moleculas_em(desc)
    return int(eh_medicamento(desc, elemento, mols)), "|".join(mols), extrair_marca(desc)


# ── gravação ────────────────────────────────────────────────────────────

_SQL_COMPRA = """
INSERT INTO dp_compras (uf, fonte, chave, tipo, data, ano_mes, orgao, unidade,
    fornecedor_cnpj, fornecedor_raiz, fornecedor_nome, descricao, elemento, num_empenho,
    processo, situacao, valor, valor_pago, medicamento, moleculas, marca,
    rateio_json, rateio_base, rateio_estimado, pago_calc, coletado_em)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(uf, chave) DO UPDATE SET
    tipo=excluded.tipo, data=excluded.data, ano_mes=excluded.ano_mes, orgao=excluded.orgao,
    unidade=excluded.unidade, fornecedor_cnpj=excluded.fornecedor_cnpj,
    fornecedor_raiz=excluded.fornecedor_raiz, fornecedor_nome=excluded.fornecedor_nome,
    descricao=excluded.descricao, elemento=excluded.elemento, num_empenho=excluded.num_empenho,
    processo=excluded.processo, situacao=excluded.situacao, valor=excluded.valor,
    valor_pago=excluded.valor_pago, medicamento=excluded.medicamento,
    moleculas=excluded.moleculas, marca=excluded.marca,
    rateio_json=excluded.rateio_json, rateio_base=excluded.rateio_base,
    rateio_estimado=excluded.rateio_estimado, pago_calc=excluded.pago_calc,
    coletado_em=excluded.coletado_em
"""

_SQL_PAG = """
INSERT INTO dp_pagamentos (uf, chave, data, ano_mes, orgao, num_empenho, fornecedor_cnpj,
    fornecedor_raiz, fornecedor_nome, valor, coletado_em)
VALUES (?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(uf, chave) DO UPDATE SET
    data=excluded.data, ano_mes=excluded.ano_mes, orgao=excluded.orgao,
    num_empenho=excluded.num_empenho, fornecedor_cnpj=excluded.fornecedor_cnpj,
    fornecedor_raiz=excluded.fornecedor_raiz, fornecedor_nome=excluded.fornecedor_nome,
    valor=excluded.valor, coletado_em=excluded.coletado_em
"""


def _proc(p: str) -> str:
    """Processo comparável: 'SES-PRC-2024/01981' e 'SES-PRC-2024?01981' -> '2024-1981'."""
    d = re.sub(r"\D", " ", p or "").split()
    junto = "".join(d)
    m = re.match(r"(20\d\d)0*(\d+)$", junto)
    return f"{m.group(1)}-{int(m.group(2))}" if m else norm(p)


def _fornecedores_de_remedio(conn) -> set:
    """Raízes de CNPJ que vendem medicamento em algum estado com descrição."""
    try:
        return {r[0] for r in conn.execute(
            "SELECT DISTINCT fornecedor_raiz FROM dp_compras WHERE medicamento=1 AND fornecedor_raiz<>'' "
            "AND COALESCE(descricao,'')<>''")}
    except Exception:  # noqa: BLE001
        return set()


def marcar_sem_descricao(db) -> None:
    conn = db.get_connection()
    try:
        with conn:
            _marcar_sem_descricao(conn)
    finally:
        conn.close()


def _marcar_sem_descricao(conn) -> None:
    """Compra sem descrição (RJ, PI) de fornecedor que vende remédio em outro
    estado passa a contar como medicamento — também as gravadas antes de o
    fornecedor aparecer em outro estado."""
    conn.execute("""UPDATE dp_compras SET medicamento=1
                    WHERE COALESCE(descricao,'')='' AND tipo<>'anulacao' AND medicamento=0
                      AND fornecedor_raiz IN (SELECT DISTINCT fornecedor_raiz FROM dp_compras
                                              WHERE medicamento=1 AND COALESCE(descricao,'')<>''
                                                AND fornecedor_raiz<>'')""")


def _data_iso(s):
    t = str(s or "").strip()
    if len(t) >= 10 and t[4] == "-" and t[7] == "-":
        try:
            return date.fromisoformat(t[:10])
        except ValueError:
            return None
    return None


def _chaves_nome(nome) -> list[tuple]:
    out = []
    for parte in re.split(r"[;+/]", str(nome or "")):
        base = tuple(M.base_lista(norm(parte)))
        if base:
            out.append(base)
    return out


def _carregar_precos(conn) -> dict:
    """key -> lista de referências (preço, data, UF, fonte, dose/forma)."""
    out = defaultdict(list)
    try:
        rows = conn.execute(
            """SELECT molecule_key, molecule, uf, source, source_id, date, price,
                      dose_mg, forma, unidade FROM dp_preco_referencia
               WHERE COALESCE(outlier,0)=0""").fetchall()
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        try:
            key = tuple(str(r[0] or "").split())
        except Exception:  # noqa: BLE001
            continue
        out[key].append({
            "molecule": r[1] or "", "uf": (r[2] or "").upper(), "source": r[3] or "",
            "source_id": r[4] or "", "date": r[5] or "", "price": float(r[6] or 0),
            "dose_mg": r[7], "forma": r[8] or "", "unidade": r[9] or "",
        })
    return out


def _mediana(vals: list[float]) -> float:
    v = sorted(x for x in vals if x > 0)
    if not v:
        return 0.0
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def reconstruir_precos(db) -> dict:
    """Refaz `dp_preco_referencia` com contratos e itens do PCA.

    Só entram nomes de UM componente: o preço de uma combinação não é o preço
    de cada molécula isolada. Preços aberrantes (>10x a mediana da molécula)
    ficam fora — o item de OCRELIZUMABE do PCA com valor unitário de R$ 3,9 mi
    é o caso medido.
    """
    agora = datetime.now().isoformat(timespec="seconds")
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        refs = []
        for (id_, contrato, item, cnpj, uf, pa, desc, lab, dt_contrato, vig, valor) in conn.execute(
                """SELECT id, contrato, item, cnpj, uf_cliente, principio_ativo, descricao,
                          laboratorio, data_contrato, vigencia, valor_unt
                   FROM contratos WHERE COALESCE(principio_ativo,'')<>'' AND COALESCE(valor_unt,0)>0"""):
            chaves = _chaves_nome(pa)
            if len(chaves) != 1:
                continue
            ap = A.analisar(f"{pa or ''} {desc or ''}")
            refs.append((chaves[0], norm(pa), (uf or "").upper(), "contrato",
                         f"{contrato or ''}/{item or ''}", (dt_contrato or vig or "")[:10],
                         float(valor or 0), ap.dose_mg, ap.forma, ""))
        for (cnpj, ano, seq, num, uf, desc, unif, vu, data_des, mols) in conn.execute(
                """SELECT cnpj, ano, sequencial, numero_item, uf, descricao, unidade_fornecimento,
                          valor_unitario, data_desejada, moleculas
                   FROM dp_pca_itens WHERE COALESCE(valor_unitario,0)>0"""):
            displays = [m for m in (mols or "").split("|") if m]
            if len(displays) != 1:
                continue
            chaves = _chaves_nome(displays[0])
            if len(chaves) != 1:
                continue
            ap = A.analisar(desc or "")
            refs.append((chaves[0], displays[0], (uf or "").upper(), "pca",
                         f"{cnpj}/{ano}/{seq}/{num}", (data_des or "")[:10],
                         float(vu or 0), ap.dose_mg, ap.forma, unif or ""))
        # Mediana/outlier por molécula + dose + forma. Sem dose, o grupo é
        # "dose desconhecida". Outlier é MARCADO, nunca apagado.
        por_grupo = defaultdict(list)
        for r in refs:
            dose = round(float(r[7]), 6) if r[7] is not None else None
            forma = (r[8] or "").strip()
            por_grupo[(r[0], dose, forma)].append(r)
        marcados, fora = [], 0
        for (key, dose, forma), grupo in por_grupo.items():
            med = _mediana([r[6] for r in grupo])
            for r in grupo:
                out = bool(med and (r[6] > med * 10 or r[6] < med / 10))
                motivo = "preco_10x_mediana" if out else ""
                if out:
                    fora += 1
                marcados.append((*r, int(out), motivo))
        with conn:
            conn.execute("DELETE FROM dp_preco_referencia")
            if marcados:
                conn.executemany(
                    """INSERT INTO dp_preco_referencia
                       (molecule_key, molecule, uf, source, source_id, date, price,
                        dose_mg, forma, unidade, coletado_em, outlier, motivo_outlier)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    [((" ".join(r[0])), r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8],
                      r[9], agora, r[10], r[11]) for r in marcados])
    finally:
        conn.close()
    return {"referencias": len(marcados), "outliers": fora,
            "moleculas": len({r[0] for r in refs}), "grupos": len(por_grupo)}


def recalcular_rateio(db) -> dict:
    """Recalcula as frações das compras já gravadas e das anulações."""
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        precos = _carregar_precos(conn)
        rows = conn.execute(
            "SELECT id, uf, descricao, valor, data, tipo, moleculas FROM dp_compras").fetchall()
        atualizadas = 0
        with conn:
            for id_, uf, desc, valor, data, tipo, mols in rows:
                if tipo == "anulacao" or not (mols or ""):
                    conn.execute(
                        "UPDATE dp_compras SET rateio_json='', rateio_base='', rateio_estimado=1 WHERE id=?",
                        (id_,))
                    continue
                r = _rateio.calcular(desc or "", mols.split("|"), precos, _data_iso(data), uf or "")
                conn.execute(
                    "UPDATE dp_compras SET rateio_json=?, rateio_base=?, rateio_estimado=? WHERE id=?",
                    (_rateio.json_rateio(r), r["base"], r["estimado"], id_))
                atualizadas += 1
            _herdar_anulacoes(conn, {r[1] for r in rows})
    finally:
        conn.close()
    return {"atualizadas": atualizadas, "referencias": sum(len(v) for v in precos.values())}


def recalcular_pago_calc(db) -> dict:
    """Grava o pago_calc de cada compra (mesmo merge_asof do painel).

    O resumo SQL do modo 'Todos' lê esta coluna em vez de carregar todas as
    compras no pandas. O painel detalhado continua com o merge em memória.
    """
    import pandas as pd

    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        df = pd.read_sql_query(
            "SELECT id, uf, fornecedor_raiz, num_empenho, data, tipo, valor_pago FROM dp_compras",
            conn)
        if df.empty:
            return {"atualizadas": 0}
        df["data"] = pd.to_datetime(df["data"], errors="coerce")
        df["pago_calc"] = df["valor_pago"].fillna(0.0)
        df.loc[df["tipo"] == "anulacao", "pago_calc"] = 0.0
        pags = pd.read_sql_query(
            "SELECT uf, fornecedor_raiz, num_empenho, data, valor FROM dp_pagamentos", conn)
        if not pags.empty:
            pags["data"] = pd.to_datetime(pags["data"], errors="coerce")
            emp = df[df["tipo"] == "empenho"][
                ["id", "uf", "fornecedor_raiz", "num_empenho", "data"]].dropna(subset=["data"]).sort_values("data")
            pags = pags.dropna(subset=["data"]).sort_values("data")
            lig = pd.merge_asof(pags, emp, on="data", by=["uf", "fornecedor_raiz", "num_empenho"],
                                direction="backward")
            soma = lig.dropna(subset=["id"]).groupby("id")["valor"].sum()
            df["pago_calc"] = df[["pago_calc"]].join(
                df["id"].map(soma).rename("ap")).max(axis=1)
        with conn:
            conn.executemany("UPDATE dp_compras SET pago_calc=? WHERE id=?",
                             [(float(v), int(i)) for i, v in zip(df["id"], df["pago_calc"])])
    finally:
        conn.close()
    return {"atualizadas": len(df)}


# Linhas por transação em gravar(). Varredura de 30/10/2026 (B4): a
# gravação era UMA transação que classificava e rateava cada compra lá
# dentro — o banco ficava travado para escrita durante toda a classificação
# e as outras rotinas desistiam ("database is locked", 29/10). Agora a
# classificação roda ANTES, sem transação aberta, e a escrita vai em lotes
# curtos. As linhas são upsert (ON CONFLICT), então um lote repetido é
# inofensivo; e o mês só é marcado em dp_coletas no ÚLTIMO passo, depois de
# todas as linhas — falha no meio deixa o mês "não coletado" e ele é refeito.
LOTE_GRAVACAO = 2000


def gravar(db, compras, pagamentos, relatorios, cat: Catalogo) -> dict:
    agora = datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        # RJ (TCE) e PI não têm descrição: ali "é medicamento" = fornecedor que
        # vende remédio onde há descrição (outros estados).
        sem_desc = [c for c in compras if not (c.descricao or "").strip()]
        remedio = _fornecedores_de_remedio(conn) if sem_desc else set()
        precos = _carregar_precos(conn)
        # Leituras acima não podem deixar transação aberta antes da parte lenta.
        if conn.in_transaction:
            conn.commit()

        def _linhas_compras():
            for c in compras:
                med, mols, marca = classificar(c.descricao, c.elemento, c.tipo, cat)
                if not (c.descricao or "").strip() and c.tipo != "anulacao" and c.fornecedor_raiz in remedio:
                    med = 1
                mols_lista = mols.split("|") if mols else []
                if c.tipo == "anulacao" or not mols_lista:
                    rj, rb, re = "", "", 1
                else:
                    r = _rateio.calcular(c.descricao, mols_lista, precos,
                                         _data_iso(c.data), c.uf)
                    rj, rb, re = _rateio.json_rateio(r), r["base"], r["estimado"]
                yield (
                    c.uf, c.fonte, c.chave, c.tipo, c.data, c.data[:7], c.orgao, c.unidade,
                    c.fornecedor_cnpj, c.fornecedor_raiz, c.fornecedor_nome, c.descricao, c.elemento,
                    c.num_empenho, c.processo, c.situacao, c.valor, c.valor_pago, med, mols, marca,
                    rj, rb, re, c.valor_pago, agora)

        def _em_lotes(sql, linhas):
            lote = []
            for linha in linhas:
                lote.append(linha)  # classificação acontece aqui, fora da transação
                if len(lote) >= LOTE_GRAVACAO:
                    with conn:
                        conn.executemany(sql, lote)
                    lote = []
            if lote:
                with conn:
                    conn.executemany(sql, lote)

        _em_lotes(_SQL_COMPRA, _linhas_compras())
        _em_lotes(_SQL_PAG, ((
            p.uf, p.chave, p.data, p.data[:7], p.orgao, p.num_empenho, p.fornecedor_cnpj,
            p.fornecedor_cnpj[:8] if p.fornecedor_cnpj else "", p.fornecedor_nome, p.valor, agora)
            for p in pagamentos))
        with conn:
            for r in relatorios:
                conn.execute("""INSERT INTO dp_coletas (uf, ano_mes, fonte, completo, registros, total_fonte, detalhe, coletado_em)
                                VALUES (?,?,?,?,?,?,?,?)
                                ON CONFLICT(uf, ano_mes, fonte) DO UPDATE SET completo=excluded.completo,
                                registros=excluded.registros, total_fonte=excluded.total_fonte,
                                detalhe=excluded.detalhe, coletado_em=excluded.coletado_em""",
                             (r.uf, r.ano_mes, r.fonte, int(r.completo), r.registros, r.total_fonte,
                              "; ".join(r.detalhe)[:2000], agora))
            _herdar_por_itens(conn, {c.uf for c in compras})
            herdadas = _herdar_anulacoes(conn, {c.uf for c in compras})
    finally:
        conn.close()
    return {"compras": len(compras), "pagamentos": len(pagamentos), "anulacoes_ligadas": herdadas}


def _herdar_anulacoes(conn, ufs) -> int:
    """A anulação não diz o que anulou. Ela herda medicamento/molécula/marca do
    empenho original mais recente do mesmo fornecedor e processo, para o valor
    anulado sair da molécula certa no agregado."""
    n = 0
    for uf in ufs:
        anul = conn.execute("""SELECT id, fornecedor_raiz, processo, data FROM dp_compras
                               WHERE uf=? AND tipo='anulacao'""", (uf,)).fetchall()
        if not anul:
            continue
        orig = conn.execute("""SELECT fornecedor_raiz, processo, data, medicamento, moleculas, marca,
                                      rateio_json, rateio_base, rateio_estimado
                               FROM dp_compras WHERE uf=? AND tipo='empenho' ORDER BY data""", (uf,)).fetchall()
        idx = {}
        # `estim` (não `re`): o nome antigo escondia o módulo `re` dentro desta
        # função — inofensivo hoje, armadilha para o próximo `re.sub` (13/11/2026).
        for raiz, proc, data, med, mols, marca, rj, rb, estim in orig:
            idx.setdefault((raiz, _proc(proc)), []).append((data, med, mols, marca, rj, rb, estim))
        for id_, raiz, proc, data in anul:
            cand = [o for o in idx.get((raiz, _proc(proc)), []) if o[0] <= data]
            if cand:
                _, med, mols, marca, rj, rb, estim = cand[-1]
                conn.execute("""UPDATE dp_compras SET medicamento=?, moleculas=?, marca=?,
                                       rateio_json=?, rateio_base=?, rateio_estimado=? WHERE id=?""",
                             (med, mols, marca, rj or "", rb or "",
                              int(estim) if estim is not None else 1, id_))
                n += 1
    return n


# ── mesma contratação, mesmos ITENS → mesmas moléculas (15/12/2026) ─────────
# MEDIDO no PB (dispensa 388/2025, contrato 1027/2025 da SES com a AstraZeneca, R$ 9,75 mi):
# o empenho 10413 diz "ITENS 1 E 2 ... CALQUENCE ... TAGRISSO"; o 10420 (reemissão do
# mesmo PF 349/2026) e o 18080 dizem só "ITENS 1 E 2 DO PF ... DISPENSA 388/2025", SEM
# nome de remédio, e ficavam fora de qualquer molécula (R$ 1,3 mi). O PNCP não ajuda: a
# contratação 08778268000160-1-000996/2025 tem UM item genérico ("Planilha não contêm
# itens", R$ 9.753.066,24) — a SES-PB não publica o item. Então a única prova é o texto.
# REGRA (só o que o texto prova): empenho SEM molécula que cita o MESMO CONJUNTO DE ITENS,
# do mesmo fornecedor e processo, de um empenho que nomeia as moléculas — e nesse empenho há
# uma molécula por item. Conjunto diferente (ex.: "ITENS 1, 2 E 3" quando só 1 e 2 são
# conhecidos) NÃO herda: o item 3 é desconhecido. O rateio entre as moléculas fica ESTIMADO.
# a SES-PB cola palavras ("NOSITENS 1 E 2 DO PF"): o ITEM pode vir colado em NOS/DOS
_ITENS_CITADOS = re.compile(r"(?:(?<![A-Z])|(?<=NOS)|(?<=DOS))ITE(?:NS|M)\s+(\d[\d.,E\s]*?)\s+D[OA]\b")


def _itens_citados(desc: str) -> frozenset:
    """{1, 2} de '…NOS ITENS 1 E 2 DO PF…'; '2.0 E 25.0' vale {2, 25}. Vazio se não há ou
    se algum número não é um item inteiro."""
    m = _ITENS_CITADOS.search(norm(desc))
    if not m:
        return frozenset()
    out = set()
    for t in re.findall(r"\d+(?:[.,]\d+)?", m.group(1)):
        if re.fullmatch(r"\d+[.,]0+", t):
            t = re.split(r"[.,]", t)[0]
        if not t.isdigit():
            return frozenset()
        out.add(int(t))
    return frozenset(out)


def _decidir_por_itens(rows) -> list:
    """PURA (o script de reclassificação simula com ela, sem gravar). `rows`: empenhos de UMA
    UF como (id, fornecedor_raiz, processo, descricao, data, moleculas). Devolve
    [(id, [moléculas], descricao, data)] dos que ganham molécula."""
    from .comum import eh_anulacao
    conhecidos, alvos = {}, []
    for id_, raiz, proc, desc, data, mols in rows:
        itens = _itens_citados(desc or "")
        if not itens or not raiz or not (proc or "").strip():
            continue
        chave = (raiz, _proc(proc), itens)
        lista = [m for m in (mols or "").split("|") if m]
        if lista:
            if len(lista) == len(itens):              # uma molécula por item citado
                conhecidos.setdefault(chave, set()).add(tuple(sorted(lista)))
        elif not eh_anulacao(desc or ""):
            alvos.append((id_, chave, desc, data))
    out = []
    for id_, chave, desc, data in alvos:
        opcoes = conhecidos.get(chave)
        if opcoes and len(opcoes) == 1:               # fontes que discordam: não herda
            out.append((id_, list(next(iter(opcoes))), desc, data))
    return out


def _herdar_por_itens(conn, ufs, precos=None) -> int:
    """Veja o bloco acima. Devolve quantos empenhos ganharam molécula."""
    n = 0
    for uf in ufs:
        rows = conn.execute(
            """SELECT id, fornecedor_raiz, processo, descricao, data, moleculas FROM dp_compras
               WHERE uf=? AND tipo='empenho' AND COALESCE(descricao,'')<>''""", (uf,)).fetchall()
        decididos = _decidir_por_itens(rows)
        if not decididos:
            continue
        if precos is None:
            precos = _carregar_precos(conn)
        for id_, mols, desc, data in decididos:
            r = _rateio.calcular(desc, mols, precos, _data_iso(data), uf)
            conn.execute(
                """UPDATE dp_compras SET medicamento=1, moleculas=?, rateio_json=?, rateio_base=?,
                          rateio_estimado=? WHERE id=?""",
                ("|".join(mols), _rateio.json_rateio(r), r["base"], int(r["estimado"]), id_))
            n += 1
    return n

_SQL_PCA_ITEM = """
INSERT INTO dp_pca_itens (cnpj, ano, sequencial, numero_item, uf, orgao, unidade, descricao,
    classificacao_cod, classificacao_nome, categoria, unidade_fornecimento, quantidade,
    valor_unitario, valor_total, data_desejada, atualizado_fonte,
    codigo_item, pdm_codigo, pdm_nome, identificado,
    grupo, regra, motivo, acao_judicial, classificado_em,
    moleculas, moleculas_extras, lido_em)
VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
ON CONFLICT(cnpj, ano, sequencial, numero_item) DO UPDATE SET
    uf=excluded.uf, orgao=excluded.orgao, unidade=excluded.unidade, descricao=excluded.descricao,
    classificacao_cod=excluded.classificacao_cod, classificacao_nome=excluded.classificacao_nome,
    categoria=excluded.categoria, unidade_fornecimento=excluded.unidade_fornecimento,
    quantidade=excluded.quantidade, valor_unitario=excluded.valor_unitario,
    valor_total=excluded.valor_total, data_desejada=excluded.data_desejada,
    atualizado_fonte=excluded.atualizado_fonte,
    codigo_item=excluded.codigo_item, pdm_codigo=excluded.pdm_codigo,
    pdm_nome=excluded.pdm_nome, identificado=excluded.identificado,
    grupo=excluded.grupo, regra=excluded.regra, motivo=excluded.motivo,
    acao_judicial=excluded.acao_judicial, classificado_em=excluded.classificado_em,
    moleculas=excluded.moleculas, moleculas_extras=excluded.moleculas_extras,
    lido_em=excluded.lido_em
"""


def catalogo_pca_maps(conn) -> tuple[dict, dict]:
    """Índices locais código → classe/PDM (só o que já foi consultado)."""
    itens = {
        r[0]: {"codigo_classe": r[1] or "", "nome_classe": r[2] or "",
               "codigo_pdm": r[3] or "", "nome_pdm": r[4] or ""}
        for r in conn.execute(
            """SELECT codigo_item, codigo_classe, nome_classe, codigo_pdm, nome_pdm
               FROM dp_catalogo_item""")}
    pdms = {
        r[0]: {"nome_pdm": r[1] or "", "codigo_classe": r[2] or "", "nome_classe": r[3] or ""}
        for r in conn.execute(
            "SELECT codigo_pdm, nome_pdm, codigo_classe, nome_classe FROM dp_catalogo_pdm")}
    return itens, pdms


def correcoes_do_plano(conn, cnpj: str, ano: int) -> dict:
    """Correções manuais do plano, por (sequencial, numero_item)."""
    return {
        (r[0], r[1]): {"grupo": r[2], "molecula": r[3] or "", "usuario": r[4] or ""}
        for r in conn.execute(
            """SELECT sequencial, numero_item, grupo, molecula, usuario
               FROM dp_pca_correcao WHERE cnpj=? AND ano=?""", (cnpj, ano))}


#: Palavras que aparecem em nome de PDM/descrição CATMAT mas não são
#: molécula (descritor de classe, forma, material ou rótulo). Só filtram a
#: CONSTRUÇÃO do whitelist — a extra em si só é aceita se estiver nele.
_DESCRITORES_CATALOGO = frozenset("""CONTRASTE RADIOLOGICO RADIOFARMACO
RADIOISOTOPO PROBIOTICO AMENDOAS BALANCEADA CONCENTRADO PROTECAO INFANTIL
ADULTO FISICO ADMINISTRACAO COMPOSTO ISENTO NEUTRO SUBCUTANEA INTRAVENOSO
ORAL NASAL TOPICO RETAL OFTALMICO OFTALMICA VAGINAL INJETAVEL SOLUCAO
SUSPENSAO COMPRIMIDO CAPSULA GRANULADO AEROSOL AEROSSOL GELEIA CLISTER
MASTIGAVEL ORODISPERSIVEL DISPERSIVEL HIDROGEL REVESTIDO PROLONGADA
REGULAR SIMPLES ENERGETICO PUREZA AQUOSA ACIDULADO ESPECIALMENTE
DOSIFICADORA APLICADOR ABERTURA FISIOLOGICA PIJAMA TRAJE""".split())


def _classe_medicinal(classe) -> bool:
    """6505 ou grupo 64 (classe de 4 dígitos) — a mesma régua do classificador."""
    c = str(classe or "").strip()
    return c == "6505" or (len(c) == 4 and c.startswith("64"))


def _termo_do_whitelist(t: str) -> bool:
    from .classificacao import _CAMPOS_EXTRAS
    from .comum import GENERICOS, TERMOS_FRACOS
    return (len(t) >= 5 and t[0].isalpha() and t not in GENERICOS
            and t not in TERMOS_FRACOS and t not in _CAMPOS_EXTRAS
            and t not in _DESCRITORES_CATALOGO and not M.e_sal(t))


def _termos_do_catalogo(texto) -> set[str]:
    """Nomes de produto de uma descrição/nome de PDM do CATMAT.

    Usa o mesmo critério estrutural das extras: campo `PRINCIPIO ATIVO`/
    `COMPOSICAO`, senão o primeiro segmento antes de vírgula/`CONCENTRACAO`.
    Nome que descreve material/equipamento/serviço não entra.
    """
    from .classificacao import (_EQUIPAMENTO, _MATERIAL, _SANEANTE,
                                _SERVICO_DIAGNOSTICO, _VETERINARIO)
    n = norm(texto)
    if not n:
        return set()
    if any(rx.search(n) for rx in (_MATERIAL, _EQUIPAMENTO, _SANEANTE,
                                   _SERVICO_DIAGNOSTICO, _VETERINARIO)):
        return set()
    out: set[str] = set()
    m = re.search(r"(?:PRINCIPIO\s+ATIVO|COMPOSICAO)\s*:\s*(.+)", n)
    trecho = m.group(1) if m else n
    trecho = re.split(r";|CONCENTRACAO|FORMA\s+FARMACEUTICA|APRESENTACAO", trecho)[0]
    for parte in re.split(r"\+|;", trecho):
        t = next((x for x in M.base_lista(parte) if _termo_do_whitelist(x)), None)
        if t:
            out.add(t)
    if not out:
        t = next((x for x in M.base_lista(re.split(r"[,;]", n)[0])
                  if _termo_do_whitelist(x)), None)
        if t:
            out.add(t)
    return out


def lexico_moleculas(cat: Catalogo, cat_itens, cat_pdms) -> set[str]:
    """WHITELIST das `moleculas_extras` (3ª pré-conferência, 28/10/2026).

    Só entra termo da carteira OU de nome/descrição de PDM do CATMAT local
    (classes medicinais) OU da lista curada das extras aceitas nas
    pré-conferências. A stoplist não decide mais sozinha: um adjetivo novo
    ('PROTECAO', 'GRANULADO', 'SUBCUTANEA') não vira molécula mesmo que a
    descrição o destaque — ele não está no whitelist.
    """
    from .classificacao import MOLECULAS_EXTRA_VALIDADAS

    out: set[str] = set(cat.termos)
    for m in cat.termos.values():
        out.update(M.base_lista(norm(m)))
    for reg in cat_itens.values():
        if not _classe_medicinal(reg.get("codigo_classe")):
            continue
        out |= _termos_do_catalogo(reg.get("descricao_item") or reg.get("nome_pdm"))
        out |= _termos_do_catalogo(reg.get("nome_pdm"))
    for reg in cat_pdms.values():
        if _classe_medicinal(reg.get("codigo_classe")):
            out |= _termos_do_catalogo(reg.get("nome_pdm"))
    out |= set(MOLECULAS_EXTRA_VALIDADAS)
    return {t for t in out if _termo_do_whitelist(t)}


def classificar_pca_item(it, cat: Catalogo, cat_itens, cat_pdms, correcao=None,
                         conhecidos=None) -> dict:
    """Classifica um ItemPca com o catálogo local e a correção manual."""
    from .classificacao import classificar_item
    achados = cat.achados_em(it.descricao)
    ci = cat_itens.get(it.codigo_item) if it.codigo_item else None
    cp = cat_pdms.get(it.pdm_codigo) if it.pdm_codigo else None
    nome_pdm = (ci or {}).get("nome_pdm") or (cp or {}).get("nome_pdm") or ""
    mols_pdm = cat.moleculas_em(nome_pdm) if nome_pdm else []
    if conhecidos is None:
        conhecidos = lexico_moleculas(cat, cat_itens, cat_pdms)
    return classificar_item(
        descricao=it.descricao, categoria=it.categoria,
        classificacao_cod=it.classificacao_cod, classificacao_nome=it.classificacao_nome,
        codigo_item=it.codigo_item, pdm_codigo=it.pdm_codigo,
        moleculas_pdm=mols_pdm, achados_carteira=achados, pdm_nome=nome_pdm,
        catalogo_item=ci, catalogo_pdm=cp, correcao=correcao,
        conhecidos=conhecidos, unidade_fornecimento=it.unidade_fornecimento)


def gravar_pca(db, itens, unidades, rel, cat: Catalogo, agora: str | None = None) -> dict:
    """Grava o plano de um órgão/ano. TODOS os itens entram, com o grupo da
    classificação (medicamento / medicamento sem molécula / não medicamento /
    a revisar); o que não é medicamento fica para "mostrar excluídos".

    Nada é apagado. Uma unidade lida por inteiro ganha `ultima_completa=agora`;
    os itens dela que não voltaram deixam de ser vigentes (ficam na tabela).
    Unidade incompleta não mexe em `ultima_completa`: sem leitura completa,
    ausência não prova nada."""
    agora = agora or datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        cat_itens, cat_pdms = catalogo_pca_maps(conn)
        correcoes = correcoes_do_plano(conn, rel.cnpj, rel.ano)
        conhecidos = lexico_moleculas(cat, cat_itens, cat_pdms)
        todos = []
        for it in itens:
            res = classificar_pca_item(
                it, cat, cat_itens, cat_pdms,
                correcoes.get((it.sequencial, it.numero_item)), conhecidos)
            if it.descricao_origem:
                # Rastreia que o texto veio de `classificacaoSuperiorNome`
                # (CE), preservando a regra que decidiu o grupo/molécula.
                res["motivo"] = f"{it.descricao_origem}; {res.get('motivo', '')}".strip("; ")
            todos.append((it, res))
        with conn:
            for it, res in todos:
                conn.execute(_SQL_PCA_ITEM, (
                    it.cnpj, it.ano, it.sequencial, it.numero_item, it.uf, it.orgao, it.unidade,
                    it.descricao, it.classificacao_cod, it.classificacao_nome, it.categoria,
                    it.unidade_fornecimento, it.quantidade, it.valor_unitario, it.valor_total,
                    it.data_desejada, it.atualizado_fonte,
                    it.codigo_item, it.pdm_codigo, res.get("pdm_nome", ""),
                    int(res.get("identificado", 0)),
                    res["grupo"], res["regra"], res["motivo"],
                    res["acao_judicial"], agora,
                    "|".join(res["moleculas"]),
                    "|".join(res.get("moleculas_extras", [])), agora))
            for u in unidades:
                conn.execute("""INSERT INTO dp_pca_unidades (cnpj, ano, sequencial, nome, quantidade_fonte,
                                    valor_fonte, itens_lidos, lido_em, ultima_completa)
                                VALUES (?,?,?,?,?,?,?,?,?)
                                ON CONFLICT(cnpj, ano, sequencial) DO UPDATE SET nome=excluded.nome,
                                    quantidade_fonte=excluded.quantidade_fonte, valor_fonte=excluded.valor_fonte,
                                    itens_lidos=excluded.itens_lidos, lido_em=excluded.lido_em,
                                    ultima_completa=COALESCE(excluded.ultima_completa, dp_pca_unidades.ultima_completa)""",
                             (u.cnpj, u.ano, u.sequencial, u.nome, u.quantidade_fonte, u.valor_fonte,
                              u.itens_lidos, agora, agora if u.completa else None))
            if rel.existe or rel.completo:
                n_med, v_med = conn.execute(
                    """SELECT COUNT(*), COALESCE(SUM(i.valor_total),0) FROM dp_pca_itens i
                       JOIN dp_pca_unidades u USING (cnpj, ano, sequencial)
                       WHERE i.cnpj=? AND i.ano=? AND i.lido_em >= COALESCE(u.ultima_completa, '')
                         AND i.grupo IN ('medicamento', 'medicamento_sem_molecula')""",
                    (rel.cnpj, rel.ano)).fetchone()
                conn.execute("""INSERT INTO dp_pca_planos (cnpj, ano, uf, orgao, existe, completo, valor_fonte,
                                    quantidade_fonte, itens_lidos, itens_medicamento, valor_medicamento,
                                    atualizado_fonte, detalhe, coletado_em)
                                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                                ON CONFLICT(cnpj, ano) DO UPDATE SET uf=excluded.uf,
                                    orgao=COALESCE(NULLIF(excluded.orgao,''), dp_pca_planos.orgao),
                                    existe=excluded.existe, completo=excluded.completo,
                                    valor_fonte=excluded.valor_fonte, quantidade_fonte=excluded.quantidade_fonte,
                                    itens_lidos=excluded.itens_lidos, itens_medicamento=excluded.itens_medicamento,
                                    valor_medicamento=excluded.valor_medicamento,
                                    atualizado_fonte=excluded.atualizado_fonte, detalhe=excluded.detalhe,
                                    coletado_em=excluded.coletado_em""",
                             (rel.cnpj, rel.ano, rel.uf, rel.orgao, int(rel.existe), int(rel.completo),
                              rel.valor_fonte, rel.quantidade_fonte, rel.itens_lidos, n_med, v_med,
                              rel.atualizado_fonte,
                              "; ".join(rel.detalhe + rel.avisos)[:2000], agora))
            else:
                # A fonte falhou: guarda o aviso sem tocar no que já se sabia do plano.
                conn.execute("""INSERT INTO dp_pca_planos (cnpj, ano, uf, existe, completo, detalhe, coletado_em)
                                VALUES (?,?,?,0,0,?,?)
                                ON CONFLICT(cnpj, ano) DO UPDATE SET completo=0, detalhe=excluded.detalhe,
                                    coletado_em=excluded.coletado_em""",
                             (rel.cnpj, rel.ano, rel.uf,
                              "; ".join(rel.detalhe + rel.avisos)[:2000], agora))
    finally:
        conn.close()
    por_grupo = Counter(res["grupo"] for _, res in todos)
    return {"itens": len(todos),
            "medicamentos": por_grupo["medicamento"] + por_grupo["medicamento_sem_molecula"],
            "com_molecula": por_grupo["medicamento"],
            "sem_molecula": por_grupo["medicamento_sem_molecula"],
            "nao_medicamento": por_grupo["nao_medicamento"],
            "a_revisar": por_grupo["a_revisar"],
            "completo": rel.completo,
            "possivel_corte": bool(rel.avisos)}


def recalcular_classificacao(db, cat: Catalogo) -> int:
    """Refaz medicamento/molécula/marca das compras e a classificação do PCA
    (catálogo da carteira ou catálogo CATMAT mudou)."""
    conn = db.get_connection()
    try:
        linhas = conn.execute("SELECT id, descricao, elemento, tipo FROM dp_compras").fetchall()
        with conn:
            for id_, desc, el, tipo in linhas:
                med, mols, marca = classificar(desc, el, tipo, cat)
                conn.execute("UPDATE dp_compras SET medicamento=?, moleculas=?, marca=? WHERE id=?",
                             (med, mols, marca, id_))
            _ufs_todas = {r[0] for r in conn.execute("SELECT DISTINCT uf FROM dp_compras")}
            _herdar_por_itens(conn, _ufs_todas)
            _herdar_anulacoes(conn, _ufs_todas)
            _marcar_sem_descricao(conn)
    finally:
        conn.close()
    reclassificar_pca(db, cat)
    return len(linhas)


def reclassificar_pca(db, cat: Catalogo, cnpj: str | None = None, ano: int | None = None) -> int:
    """Refaz grupo/regra/motivo/moléculas dos itens do PCA já gravados.

    Usado depois de carregar o catálogo CATMAT e depois de uma correção
    manual. `cnpj`/`ano` limitam a um plano (rebuild leve).
    """
    from .pca import ItemPca
    conn = db.get_connection()
    try:
        cat_itens, cat_pdms = catalogo_pca_maps(conn)
        correcoes = {
            (r[0], r[1], r[2], r[3]): {"grupo": r[4], "molecula": r[5] or "", "usuario": r[6] or ""}
            for r in conn.execute(
                """SELECT cnpj, ano, sequencial, numero_item, grupo, molecula, usuario
                   FROM dp_pca_correcao""")}
        where, params = [], []
        if cnpj:
            where.append("cnpj=?")
            params.append(cnpj)
        if ano is not None:
            where.append("ano=?")
            params.append(ano)
        sql = """SELECT cnpj, ano, sequencial, numero_item, uf, orgao, unidade, descricao,
                        classificacao_cod, classificacao_nome, categoria, unidade_fornecimento,
                        quantidade, valor_unitario, valor_total, data_desejada, atualizado_fonte,
                        codigo_item, pdm_codigo, motivo
                 FROM dp_pca_itens"""
        if where:
            sql += " WHERE " + " AND ".join(where)
        rows = conn.execute(sql, params).fetchall()
        agora = datetime.now().isoformat(timespec="seconds")
        conhecidos = lexico_moleculas(cat, cat_itens, cat_pdms)
        atual = 0
        with conn:
            for r in rows:
                it = ItemPca(
                    cnpj=r[0], ano=r[1], sequencial=r[2], numero_item=r[3], uf=r[4] or "",
                    orgao=r[5] or "", unidade=r[6] or "", descricao=r[7] or "",
                    classificacao_cod=r[8] or "", classificacao_nome=r[9] or "",
                    categoria=r[10] or "", unidade_fornecimento=r[11] or "",
                    quantidade=float(r[12] or 0), valor_unitario=float(r[13] or 0),
                    valor_total=float(r[14] or 0), data_desejada=r[15] or "",
                    atualizado_fonte=r[16] or "", codigo_item=r[17] or "",
                    pdm_codigo=r[18] or "",
                    descricao_origem=("descricao_de_classificacao_superior"
                                      if str(r[19] or "").startswith(
                                          "descricao_de_classificacao_superior") else ""))
                res = classificar_pca_item(
                    it, cat, cat_itens, cat_pdms,
                    correcoes.get((r[0], r[1], r[2], r[3])), conhecidos)
                if it.descricao_origem:
                    res["motivo"] = f"{it.descricao_origem}; {res.get('motivo', '')}".strip("; ")
                conn.execute(
                    """UPDATE dp_pca_itens SET grupo=?, regra=?, motivo=?, acao_judicial=?,
                              pdm_nome=?, identificado=?, moleculas=?, moleculas_extras=?,
                              classificado_em=?
                       WHERE cnpj=? AND ano=? AND sequencial=? AND numero_item=?""",
                    (res["grupo"], res["regra"], res["motivo"], res["acao_judicial"],
                     res.get("pdm_nome", ""), int(res.get("identificado", 0)),
                     "|".join(res["moleculas"]),
                     "|".join(res.get("moleculas_extras", [])),
                     agora, r[0], r[1], r[2], r[3]))
                atual += 1
            # os cards do plano leem dp_pca_planos; mantém os totais de
            # medicamento coerentes com a reclassificação
            filtro = ""
            pparams: list = []
            if cnpj:
                filtro += " AND p.cnpj=?"
                pparams.append(cnpj)
            if ano is not None:
                filtro += " AND p.ano=?"
                pparams.append(ano)
            conn.execute(
                f"""UPDATE dp_pca_planos AS p SET
                        itens_medicamento = COALESCE((
                            SELECT COUNT(*) FROM dp_pca_itens i
                            JOIN dp_pca_unidades u
                              ON u.cnpj=i.cnpj AND u.ano=i.ano AND u.sequencial=i.sequencial
                            WHERE i.cnpj=p.cnpj AND i.ano=p.ano
                              AND i.lido_em >= COALESCE(u.ultima_completa,'')
                              AND i.grupo IN ('medicamento','medicamento_sem_molecula')), 0),
                        valor_medicamento = COALESCE((
                            SELECT SUM(i.valor_total) FROM dp_pca_itens i
                            JOIN dp_pca_unidades u
                              ON u.cnpj=i.cnpj AND u.ano=i.ano AND u.sequencial=i.sequencial
                            WHERE i.cnpj=p.cnpj AND i.ano=p.ano
                              AND i.lido_em >= COALESCE(u.ultima_completa,'')
                              AND i.grupo IN ('medicamento','medicamento_sem_molecula')), 0)
                    WHERE 1=1 {filtro}""", pparams)
        return atual
    finally:
        conn.close()


def gravar_correcao(db, cnpj: str, ano: int, sequencial: int, numero_item: int,
                    grupo: str, molecula: str = "", motivo: str = "",
                    usuario: str = "", agora: str | None = None) -> None:
    """Correção manual do item planejado (admin). Vale em toda reconstrução."""
    agora = agora or datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        with conn:
            conn.execute(
                """INSERT INTO dp_pca_correcao
                       (cnpj, ano, sequencial, numero_item, grupo, molecula, motivo,
                        usuario, criado_em, atualizado_em)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(cnpj, ano, sequencial, numero_item) DO UPDATE SET
                       grupo=excluded.grupo, molecula=excluded.molecula,
                       motivo=excluded.motivo, usuario=excluded.usuario,
                       atualizado_em=excluded.atualizado_em""",
                (cnpj, ano, sequencial, numero_item, grupo, molecula, motivo,
                 usuario, agora, agora))
    finally:
        conn.close()


def apagar_correcao(db, cnpj: str, ano: int, sequencial: int, numero_item: int) -> None:
    conn = db.get_connection()
    try:
        with conn:
            conn.execute(
                """DELETE FROM dp_pca_correcao
                   WHERE cnpj=? AND ano=? AND sequencial=? AND numero_item=?""",
                (cnpj, ano, sequencial, numero_item))
    finally:
        conn.close()


def coletas(db) -> list:
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        cols = ["uf", "ano_mes", "fonte", "completo", "registros", "total_fonte", "detalhe", "coletado_em"]
        return [dict(zip(cols, r)) for r in conn.execute(
            f"SELECT {', '.join(cols)} FROM dp_coletas ORDER BY uf, ano_mes DESC, fonte")]
    finally:
        conn.close()
