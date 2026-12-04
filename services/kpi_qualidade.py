"""Processos KPI — relatório de qualidade dos dados da planilha.

Nasceu da análise de 26/10/2026 (17 planilhas, 01/10 a 26/10 — ver
docs/KPI_PROCESSOS.md, "Análise de out/2026"). Cada verificação diz o que
olhar, quantos casos e exemplos. Algumas o sistema já trata sozinho
(`tratado=True`); as outras são da planilha e só a equipe resolve.
"""
from __future__ import annotations

import json

import pandas as pd


def _q(conn, sql, p=()):
    try:
        return pd.read_sql_query(sql, conn, params=p)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def _ex(df, cols, n=10):
    if df is None or df.empty:
        return []
    d = df[[c for c in cols if c in df.columns]].head(n)
    return d.astype(object).where(pd.notna(d), None).to_dict(orient="records")


def relatorio(db, filtrar=None) -> dict:
    """`filtrar` (04/12/2026): o filtro de setor do KPI (routers/kpi.py::_filtro).
    Sem ele, qualquer usuário recebia exemplos — cliente, UF, valor,
    concorrente — da planilha inteira. Com ele, o checklist passa pelo setor;
    proposta e mudança, que não têm UF, só entram ligadas a checklist visível
    (na dúvida, o consultor não vê)."""
    conn = db.get_connection()
    try:
        cl = _q(conn, """SELECT chave, codigo, seq_norm, cliente, uf, produto, status_checklist, qtde_caixa,
                                qtde_edital, valor_unit_desc, valor_total, me_epp, data_abertura
                         FROM kpi_checklist WHERE ativo = 1""")
        pr = _q(conn, """SELECT chave, cod_proposta, checklist_origem, seq_norm, cliente, nome_item, status,
                                status_item, concorrente, concorrentes FROM kpi_proposta WHERE ativo = 1""")
        if pr.empty:   # banco anterior à coluna `concorrentes`
            pr = _q(conn, """SELECT chave, cod_proposta, checklist_origem, seq_norm, cliente, nome_item, status,
                                    status_item, concorrente, NULL AS concorrentes FROM kpi_proposta WHERE ativo = 1""")
        mud = _q(conn, "SELECT carga_id, aba, chave, tipo, campo, de, para FROM kpi_mudancas")
        ult = conn.execute("SELECT id, data_planilha, resumo FROM kpi_cargas WHERE status='ok' "
                           "ORDER BY id DESC LIMIT 1").fetchone()
        pend = _q(conn, "SELECT produto, itens FROM kpi_produto_molecula WHERE origem='pendente' ORDER BY itens DESC")
    finally:
        conn.close()
    if filtrar is not None and not cl.empty:
        cl = filtrar(cl, "uf", "cliente")
        codigos = set(cl["codigo"].astype(str))
        if not pr.empty:
            pr = pr[pr["checklist_origem"].astype(str).isin(codigos)]
        if not mud.empty:
            mud = mud[mud["chave"].astype(str).isin(set(cl["chave"].astype(str))
                                                    | set(pr["chave"].astype(str)))]
    itens = []

    def add(id_, titulo, n, explicacao, tom="alerta", tratado=False, exemplos=None, total=None):
        itens.append({"id": id_, "titulo": titulo, "n": int(n), "total": total, "explicacao": explicacao,
                      "tom": tom, "tratado": tratado, "exemplos": exemplos or []})

    if cl.empty:
        return {"carga": None, "itens": []}
    res = json.loads(ult[2]) if ult and ult[2] else {}

    # ── tratados pelo sistema ──
    me = cl[cl.chave.str.endswith("|ME")]
    add("cota_me_epp", "Cota reservada ME/EPP em linha própria", len(me),
        "O mesmo item aparece duas vezes na planilha — cota ampla e cota reservada ME/EPP, com quantidades "
        "diferentes. O sistema guarda as duas (a reservada com chave terminada em |ME). Antes uma apagava a outra.",
        "info", True, _ex(me, ["codigo", "cliente", "produto", "qtde_edital", "valor_total"]))
    dup = (res.get("duplicadas") or {})
    add("duplicadas", "Linhas repetidas idênticas na planilha", sum(dup.values()) if dup else 0,
        "Linhas exatamente iguais (mesma chave e mesmo conteúdo). O sistema guarda uma.", "info", True)
    mc = pr[pr.concorrentes.notna()] if "concorrentes" in pr else pr.iloc[:0]
    add("multi_concorrente", "Itens de proposta com vários concorrentes", len(mc),
        "A planilha repete o item uma linha por concorrente. O sistema fica com o 1º colocado como concorrente "
        "principal e guarda a lista completa. Antes ficava a última linha (podia ser o 4º colocado).",
        "info", True, _ex(mc, ["cod_proposta", "cliente", "nome_item", "concorrente"]))
    tr = mud[mud.tipo == "trocou_item"]
    add("troca_item", "Código do item trocado no mesmo checklist", len(tr),
        "Mesmo checklist e sequência, o código do item mudou (ex.: ELTROMBOPAGUE 309818 → 309881). "
        "O sistema trata como mudança e mantém a linha do tempo e o motivo registrado.",
        "info", True, _ex(tr, ["chave", "de", "para"]))
    if not mud.empty:
        saidas = mud[mud.tipo == "saiu"].groupby(["aba", "chave"]).size()
        pis = saidas[saidas >= 2]
        add("pisca", "Linhas que saem e voltam da planilha repetidamente", len(pis),
            "Saíram 2+ vezes no período (ex.: propostas 14117, 14164, 16588 em out/2026). Sumiço de um dia só "
            "não entra no histórico; os mais longos sim. Vale perguntar por que a planilha oscila.",
            "alerta", True, [{"aba": a, "chave": k, "saidas": int(n)} for (a, k), n in pis.head(10).items()])

    # ── da planilha (a equipe resolve) ──
    cods = set(cl.codigo.astype(str))
    pr["co"] = pr.checklist_origem.astype(str)
    sem_cl = pr[~pr.co.isin(cods)]
    add("proposta_sem_checklist", "Proposta cujo checklist de origem não existe", len(sem_cl),
        "O 'Checklist Origem' da proposta não está na base de checklist. A proposta fica sem cliente/CNPJ "
        "do checklist e fora do funil.", "alerta", False,
        _ex(sem_cl, ["cod_proposta", "checklist_origem", "cliente", "nome_item"]))
    k_pr = set(zip(pr.co, pr.seq_norm.astype(str)))
    cp = cl[cl.status_checklist == "Proposta"]
    sem_linha = cp[[(str(a), str(b)) not in k_pr for a, b in zip(cp.codigo, cp.seq_norm)]]
    add("proposta_sem_linha", "Item 'Proposta' no checklist sem linha na base de propostas", len(sem_linha),
        "Cerca de 1 em cada 4 itens com status Proposta não aparece na base de propostas (quase sempre pregão, "
        "em checklists que têm proposta para outras sequências). Esses itens ficam sem resultado (ganho/perdido) "
        "e contam como 'cotados' no funil. Confirmar a regra com a equipe.", "alerta", False,
        _ex(sem_linha, ["codigo", "seq_norm", "cliente", "produto", "data_abertura"]), total=len(cp))
    k_cl_np = set(zip(cl.loc[cl.status_checklist != "Proposta", "codigo"].astype(str),
                      cl.loc[cl.status_checklist != "Proposta", "seq_norm"].astype(str)))
    desc = cl[[(str(a), str(b)) in (k_cl_np & k_pr) for a, b in zip(cl.codigo, cl.seq_norm)]]
    add("status_descompasso", "Item com proposta, mas checklist não está como 'Proposta'", len(desc),
        "Há linha na base de propostas, mas o status do checklist é Liberado, Não Participamos, Suspenso etc. "
        "Um dos dois lados está desatualizado.", "alerta", False,
        _ex(desc, ["codigo", "seq_norm", "cliente", "produto", "status_checklist"]))
    for c in ("qtde_caixa", "qtde_edital", "valor_unit_desc", "valor_total"):
        cl[c] = pd.to_numeric(cl[c], errors="coerce")
    cl["caixas"] = cl.qtde_edital / cl.qtde_caixa.replace(0, pd.NA)
    med = cl.groupby("produto").caixas.transform("median")
    fora = cl[(cl.caixas > 100 * med) & (cl.valor_total > 1e7)].sort_values("valor_total", ascending=False)
    add("quantidade_fora_da_curva", "Quantidade mais de 100× a mediana do mesmo produto", len(fora),
        f"Somam R$ {fora.valor_total.sum() / 1e9:.1f} bi de R$ {cl.valor_total.sum() / 1e9:.1f} bi da planilha. "
        "Podem ser editais nacionais/registro de preço ou erro de digitação na quantidade (ex.: 899 mil EYLIA "
        "para Sergipe). O valor total da planilha é (quantidade ÷ unidades por caixa) × valor da caixa — a conta "
        "fecha em 100% das linhas; o problema, quando há, está na quantidade. Não some 'valor cotado' sem "
        "tirar estes.", "alerta", False,
        _ex(fora, ["codigo", "cliente", "uf", "produto", "qtde_edital", "valor_total", "status_checklist"]))
    zer = cl[cl.valor_total.fillna(0) <= 0]
    add("valor_zerado", "Itens com valor total zerado", len(zer), "Sem preço na planilha.", "alerta", False,
        _ex(zer, ["codigo", "cliente", "produto", "status_checklist"]))
    if not mud.empty:
        st = mud[(mud.tipo == "alterado") & mud.campo.isin(["status_checklist", "status_item"])]
        def vai_volta(g):
            s = list(zip(g.de, g.para))
            return any(a == d and b == c for i, (a, b) in enumerate(s) for c, d in s[i + 1:])
        vv = st.groupby(["aba", "chave", "campo"]).apply(vai_volta) if not st.empty else pd.Series(dtype=bool)
        vv = vv[vv] if len(vv) else vv
        add("vai_volta", "Status que foi e voltou (A → B → A)", len(vv),
            "Ex.: Perdido → Ganho → Perdido. Pode ser recurso, retomada de sessão ou erro de lançamento.",
            "alerta", False, [{"aba": a, "chave": k, "campo": c} for (a, k, c) in list(vv.index)[:10]])
    add("sem_molecula", "Produtos do checklist sem molécula", len(pend),
        "Ficam fora do cruzamento com o PNCP. Preencher em Não captados → 'Produtos do checklist sem molécula'.",
        "alerta", False, _ex(pend, ["produto", "itens"]))
    return {"carga": {"id": ult[0], "data_planilha": ult[1]} if ult else None, "itens": itens}
