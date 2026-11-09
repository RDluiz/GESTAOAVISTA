"""Processos KPI — leitura do histórico de mudanças (`kpi_mudancas`).

A gravação acontece em `kpi_processos._gravar_aba`, na mesma transação da
carga: cada carga registra o que ENTROU, SAIU, VOLTOU e cada campo monitorado
que mudou (de → para). Ver `kpi_processos.CAMPOS_HISTORICO`.

O histórico começa na primeira carga feita com este código (26/10/2026); o
que mudou antes disso não foi guardado.
"""
from __future__ import annotations

import pandas as pd

from services.kpi_processos import ROTULO_FONTE_FATO

#: Rótulos para a tela.
ROTULO_CAMPO = {
    "id_item": "Código do item",
    "status_checklist": "Status do checklist", "data_abertura": "Data de abertura", "data_limite": "Data limite",
    "valor_total": "Valor total", "preco_fabrica": "Preço fábrica", "valor_unit_desc": "Valor unit. c/ desconto",
    "qtde_edital": "Qtde do edital", "data_retorno_lab": "Retorno do laboratório",
    "responsavel_processo": "Responsável pelo processo",
    "status": "Status da proposta", "status_item": "Resultado do item", "valor_final": "Valor final",
    "valor_unit": "Valor unitário", "data_sessao": "Data da sessão", "data_adjudicacao": "Adjudicação",
    "data_homolog": "Homologação", "data_liber_contrato": "Liberação do contrato", "concorrente": "Concorrente",
    "colocacao_conc": "Colocação do concorrente", "valor_final_conc": "Valor final do concorrente",
}
#: Campos cuja transição aparece agrupada no resumo ("Solicitado → Negado: 12").
CAMPOS_STATUS = ["status_checklist", "status_item", "status"]


def _q(conn, sql, p=()):
    try:
        return pd.read_sql_query(sql, conn, params=p)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def cargas(db, limite: int = 60) -> list[dict]:
    conn = db.get_connection()
    try:
        df = _q(conn, """SELECT c.id, c.data_planilha, c.carimbo, COUNT(m.id) AS mudancas
                         FROM kpi_cargas c LEFT JOIN kpi_mudancas m ON m.carga_id = c.id
                         WHERE c.status = 'ok' GROUP BY c.id ORDER BY c.id DESC LIMIT ?""", (limite,))
    finally:
        conn.close()
    return df.to_dict(orient="records")


def _contexto(conn, df: pd.DataFrame) -> pd.DataFrame:
    """Junta cliente, UF, regional, CNPJ, edital e produto a cada mudança."""
    cl = _q(conn, """SELECT chave, codigo, cliente, uf, regional, cnpj_dig AS cnpj, cod_edital, produto,
                            modalidade, data_lancamento, data_abertura FROM kpi_checklist""")
    pr = _q(conn, """SELECT chave, checklist_origem AS codigo, cliente, uf, regional, edital AS cod_edital,
                            nome_item AS produto, modalidade,
                            data_sessao AS data_abertura FROM kpi_proposta""")
    if not pr.empty:
        pr["codigo"] = pr.codigo.astype(str).str.replace(r"\.0$", "", regex=True)
        if not cl.empty:   # CNPJ da proposta vem do checklist de origem
            pr = pr.merge(cl.drop_duplicates("codigo")[["codigo", "cnpj"]], on="codigo", how="left")
    # molécula: do item (cl) pela tabela de ligação; da proposta, pelo nome do produto
    vin = _q(conn, "SELECT chave, produto AS _p, moleculas FROM kpi_vinculos")
    if not vin.empty:
        cl = cl.merge(vin[["chave", "moleculas"]], on="chave", how="left") if not cl.empty else cl
        por_nome = vin.dropna(subset=["moleculas"]).drop_duplicates("_p").set_index("_p").moleculas.to_dict()
        if not pr.empty:
            pr["moleculas"] = pr.produto.map(por_nome)
    a = df[df.aba == "cl"].merge(cl, on="chave", how="left") if not cl.empty else df[df.aba == "cl"]
    b = df[df.aba == "pr"].merge(pr, on="chave", how="left") if not pr.empty else df[df.aba == "pr"]
    return pd.concat([a, b], ignore_index=True)


def dias_sem_planilha(antes: str | None, depois: str | None) -> list[str]:
    """Dias úteis (seg–sex) entre duas planilhas comparadas que não têm planilha.

    Quando há buraco, tudo o que aconteceu nesses dias aparece junto na planilha
    seguinte — um item lançado em 04/11 'entra' em 09/11 se 04 a 06/11 faltaram.
    Feriado também aparece aqui (não há calendário de feriados): a tela avisa.
    """
    from datetime import date, timedelta
    if not antes or not depois:
        return []
    a, b = date.fromisoformat(antes[:10]), date.fromisoformat(depois[:10])
    return [(a + timedelta(days=i)).isoformat() for i in range(1, (b - a).days)
            if (a + timedelta(days=i)).weekday() < 5]


def _planilhas(conn) -> tuple[dict, dict]:
    """carga_id -> data da planilha e -> data da planilha ok anterior."""
    rows = conn.execute("SELECT id, data_planilha FROM kpi_cargas WHERE status='ok' ORDER BY id").fetchall()
    cur = {i: d for i, d in rows}
    ant, ultima = {}, None
    for i, d in rows:
        ant[i] = ultima
        ultima = d
    return cur, ant


def _quando(df: pd.DataFrame, cur: dict, ant: dict) -> pd.DataFrame:
    """Colunas visto_em (planilha onde apareceu) e visto_desde (planilha anterior):
    sem data do fato, o acontecimento está entre as duas."""
    df["visto_em"] = df.carga_id.map(cur)
    df["visto_desde"] = df.carga_id.map(ant)
    if "data_fato" not in df.columns:
        df["data_fato"] = None
    if "fonte_fato" not in df.columns:
        df["fonte_fato"] = None
    df["rotulo_fonte"] = df.fonte_fato.map(lambda f: ROTULO_FONTE_FATO.get(f, f) if f else None)
    return df


def resumo(db, carga_id: int | None = None, filtrar=None, aba: str | None = None, tipo: str | None = None,
           campo: str | None = None, de: str | None = None, para: str | None = None, limite: int = 2000,
           fato_de: str | None = None, fato_ate: str | None = None) -> dict:
    """Mudanças de UMA planilha (carga_id) ou, com `fato_de`/`fato_ate`, de um
    PERÍODO pela data do fato (sem data do fato, vale a data da planilha)."""
    if fato_de or fato_ate:
        return _resumo_periodo(db, fato_de, fato_ate, filtrar, aba, tipo, campo, de, para, limite)
    conn = db.get_connection()
    try:
        if carga_id is None:
            r = conn.execute("SELECT MAX(carga_id) FROM kpi_mudancas").fetchone()
            carga_id = r[0] if r else None
        if carga_id is None:
            return {"carga": None, "total": 0, "itens": [], "por_tipo": {}, "transicoes": [], "campos": {}}
        info = conn.execute("SELECT id, data_planilha, carimbo FROM kpi_cargas WHERE id=?", (carga_id,)).fetchone()
        anterior = conn.execute("SELECT data_planilha FROM kpi_cargas WHERE status='ok' AND id < ? "
                                "ORDER BY id DESC LIMIT 1", (carga_id,)).fetchone()
        df = _q(conn, "SELECT * FROM kpi_mudancas WHERE carga_id = ?", (carga_id,))
        if not df.empty:
            df = _quando(_contexto(conn, df), *_planilhas(conn))
    finally:
        conn.close()
    base = {"carga": {"id": info[0], "data_planilha": info[1], "carimbo": info[2]} if info else {"id": carga_id},
            "comparada_com": anterior[0] if anterior else None,
            "dias_sem_planilha": dias_sem_planilha(anterior[0] if anterior else None, info[1] if info else None)}
    return _montar(df, base, filtrar, aba, tipo, campo, de, para, limite)


def _resumo_periodo(db, fato_de, fato_ate, filtrar, aba, tipo, campo, de, para, limite) -> dict:
    conn = db.get_connection()
    try:
        cur, ant = _planilhas(conn)
        df = _q(conn, """SELECT m.* FROM kpi_mudancas m JOIN kpi_cargas c ON c.id = m.carga_id
                         WHERE COALESCE(substr(m.data_fato, 1, 10), c.data_planilha) BETWEEN ? AND ?""",
                (fato_de or "0000-00-00", fato_ate or "9999-99-99"))
        if not df.empty:
            df = _quando(_contexto(conn, df), cur, ant)
    finally:
        conn.close()
    base = {"carga": None, "comparada_com": None, "dias_sem_planilha": [],
            "periodo": {"de": fato_de, "ate": fato_ate}}
    return _montar(df, base, filtrar, aba, tipo, campo, de, para, limite)


def _montar(df, base, filtrar, aba, tipo, campo, de, para, limite) -> dict:
    if df.empty:
        return {**base, "total": 0, "itens": [], "por_tipo": {}, "transicoes": [], "campos": {}}
    for c in ("uf", "cliente", "regional", "cnpj"):
        if c not in df.columns:
            df[c] = None
    if filtrar is not None:
        df = filtrar(df, "uf", "cliente", "regional", col_cnpj="cnpj", col_produto="produto", col_mol="moleculas")
    por_tipo = {f"{a}|{t}": int(n) for (a, t), n in df.groupby(["aba", "tipo"]).size().items()}
    alt = df[df.tipo == "alterado"]
    campos = alt.campo.value_counts().to_dict()
    st = alt[alt.campo.isin(CAMPOS_STATUS)]
    st = st.assign(doc=st.chave.str.split("|").str[0])
    # "Status da proposta" vale para a proposta inteira e se repete em cada item:
    # contar só itens inflava (uma proposta de 12 itens contava 12). Vão os dois.
    trans = (st.groupby(["aba", "campo", "de", "para"], dropna=False)
               .agg(n=("chave", "size"), docs=("doc", "nunique")).reset_index()
               .sort_values("n", ascending=False))
    transicoes = [{"aba": a, "campo": c, "rotulo": ROTULO_CAMPO.get(c, c), "de": d, "para": p_, "n": int(n),
                   "documentos": int(dc)}
                  for a, c, d, p_, n, dc in trans.itertuples(index=False)]
    sel = df
    if aba:
        sel = sel[sel.aba == aba]
    if tipo:
        sel = sel[sel.tipo == tipo]
    if campo:
        sel = sel[sel.campo == campo]
    if de is not None:
        sel = sel[sel.de.fillna("") == de]
    if para is not None:
        sel = sel[sel.para.fillna("") == para]
    sel = sel.sort_values(["aba", "cliente", "codigo"], na_position="last")
    if base.get("periodo"):   # período: mais recente primeiro, pela data do fato
        sel = sel.assign(_q=sel.data_fato.fillna(sel.visto_em)).sort_values("_q", ascending=False)
    cols = [c for c in ["aba", "chave", "tipo", "campo", "de", "para", "codigo", "cliente", "uf", "regional",
                        "cod_edital", "produto", "modalidade", "data_lancamento", "data_abertura",
                        "data_fato", "fonte_fato", "rotulo_fonte", "visto_em", "visto_desde"]
            if c in sel.columns]
    itens = sel[cols].head(limite)
    itens = itens.astype(object).where(pd.notna(itens), None).to_dict(orient="records")
    for i in itens:
        i["rotulo_campo"] = ROTULO_CAMPO.get(i.get("campo"), i.get("campo"))
    return {**base, "total": int(len(sel)), "itens": itens, "por_tipo": por_tipo,
            "transicoes": transicoes, "campos": {ROTULO_CAMPO.get(k, k): int(v) for k, v in campos.items()}}


def linha_do_tempo(db, aba: str, chave: str) -> list[dict]:
    """Eventos do item — e das chaves anteriores dele, se o código do item foi
    trocado (evento `trocou_item`: de = chave antiga, para = chave nova)."""
    conn = db.get_connection()
    try:
        chaves, fila = [chave], [chave]
        while fila and len(chaves) < 10:
            atual = fila.pop()
            for (velha,) in conn.execute("SELECT de FROM kpi_mudancas WHERE aba=? AND chave=? AND tipo='trocou_item'",
                                         (aba, atual)):
                if velha and velha not in chaves:
                    chaves.append(velha)
                    fila.append(velha)
        marcas = ",".join("?" * len(chaves))
        df = _q(conn, f"""SELECT m.carga_id, c.data_planilha, m.tipo, m.campo, m.de, m.para, m.chave,
                                 m.data_fato, m.fonte_fato
                          FROM kpi_mudancas m JOIN kpi_cargas c ON c.id = m.carga_id
                          WHERE m.aba = ? AND m.chave IN ({marcas}) ORDER BY m.carga_id, m.id""", (aba, *chaves))
        if not df.empty:
            df = _quando(df, *_planilhas(conn))
    finally:
        conn.close()
    df = df.astype(object).where(pd.notna(df), None)
    out = df.to_dict(orient="records")
    for i in out:
        i["rotulo_campo"] = ROTULO_CAMPO.get(i.get("campo"), i.get("campo"))
    return out
