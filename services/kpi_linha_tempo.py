"""Processos KPI — linha do tempo de um item, de qualquer aba (12/11/2026).

Pedido do Luiz: "ao clicar no item, abrir uma linha do tempo mostrando todas
as interações que houve com o item dentro da planilha", em qualquer parte do
Processos KPI. Antes só a aba Histórico tinha "ver linha do tempo", espremida
numa coluna, e checklist e proposta do mesmo item apareciam separados.

O que entra, em ordem de data:
  · MARCOS — as datas que a própria planilha traz no item (lançamento, retorno
    do laboratório, abertura, sessão, homologação...), mais 1ª nota e fim de
    vigência do contrato ligado (kpi_vinculos). Valem para qualquer item, até
    os de antes do histórico existir.
  · MUDANÇAS — o que o sistema viu mudar de uma planilha para a outra
    (kpi_mudancas: entrou, saiu, voltou, de → para). Só existem a partir da
    primeira carga gravada com histórico (02/10/2026); antes, só os marcos.

De onde se pode abrir (o "alvo"):
  · aba + chave — um item de checklist ('cl') ou de proposta ('pr');
  · codigo      — um checklist inteiro (Andamento das DL, Não captados);
  · contrato_id — um item de contrato (Saldo a vencer), ligado ao checklist
                  pelo mesmo trio da ligação: CNPJ + processo + item.
Checklist e proposta do mesmo item vêm juntos: a proposta liga ao checklist
por (checklist de origem, sequência) — a mesma regra de kpi_ligacao.

Eventos iguais em vários itens (o lançamento de um checklist de 12 itens, a
sessão de uma proposta) viram UM evento com a lista de itens.

Setor: o `filtrar` da rota (UFs do usuário) vale para todas as linhas; item
fora do setor não aparece, e se o alvo inteiro está fora a resposta diz isso
em vez de mostrar outro item no lugar.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from services import kpi_mudancas as MUD
from services.kpi_ligacao import _dig, _item, _proc

#: Um checklist grande tem dezenas de itens; acima disso a linha do tempo
#: deixa de ser legível — avisa em vez de cortar calado.
MAX_ITENS = 60

#: (coluna, rótulo, coluna de hora) — datas que a planilha traz no item.
MARCOS = {
    "cl": [("data_solicitacao", "Solicitação ao laboratório", None),
           ("data_lancamento", "Checklist lançado", None),
           ("data_retorno_lab", "Retorno do laboratório", None),
           ("data_credenciamento", "Credenciamento", None),
           ("data_limite", "Data limite", "hora_limite"),
           ("data_abertura", "Abertura do edital", "hora_abertura")],
    # data_retomada fica de fora: na planilha real vem 31/12/2025 em linhas
    # sem relação nenhuma com essa data (medido em 12/11/2026).
    "pr": [("data_proposta", "Proposta cadastrada", None),
           ("data_sessao", "Sessão", None),
           ("data_adjudicacao", "Adjudicação", None),
           ("data_homolog", "Homologação", None),
           ("data_liber_contrato", "Liberação do contrato", None)],
}
MARCOS_VINCULO = [("primeira_nf", "1ª nota fiscal"), ("vigencia_contrato", "Fim da vigência do contrato")]

COLS_ITEM_CL = ["chave", "codigo", "seq", "seq_norm", "cliente", "uf", "regional", "cnpj", "modalidade",
                "cod_edital", "produto", "industria", "status_checklist", "autoriz", "ativo"]
COLS_ITEM_PR = ["chave", "cod_proposta", "checklist_origem", "seq_norm", "cliente", "uf", "regional",
                "edital", "nome_item", "fabricante", "status", "status_item", "concorrente", "ativo"]


def _sem_zeros(s) -> str:
    s = str(s if s is not None else "").strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s.lstrip("0")


def _ler(conn, tabela: str, where: str, params=()) -> pd.DataFrame:
    try:
        return pd.read_sql_query(f"SELECT * FROM {tabela} WHERE {where}", conn, params=params)
    except Exception:  # noqa: BLE001 — tabela ausente (banco novo) = nada
        return pd.DataFrame()


def _valor(v):
    if v is None or (isinstance(v, float) and v != v):
        return None
    s = str(v).strip()
    return s or None


def _filtra(df: pd.DataFrame, filtrar, aba: str) -> pd.DataFrame:
    if filtrar is None or df.empty:
        return df
    if aba == "cl":
        return filtrar(df, "uf", "cliente", "regional", "cnpj")
    return filtrar(df, "uf", "cliente", "regional")


def _resolver(conn, aba=None, chave=None, codigo=None, contrato_id=None):
    """(checklist, proposta) do alvo, ainda sem o filtro de setor."""
    cl = pd.DataFrame()
    pr = pd.DataFrame()
    if aba == "cl" and chave:
        cl = _ler(conn, "kpi_checklist", "chave = ?", (chave,))
    elif aba == "pr" and chave:
        pr = _ler(conn, "kpi_proposta", "chave = ?", (chave,))
        if not pr.empty:
            r = pr.iloc[0]
            cl = _ler(conn, "kpi_checklist", "codigo = ? AND seq_norm = ?",
                      (_sem_zeros(r.get("checklist_origem")), str(r.get("seq_norm") or "")))
    elif codigo:
        cl = _ler(conn, "kpi_checklist", "codigo = ?", (_sem_zeros(codigo),))
    elif contrato_id is not None:
        ct = _ler(conn, "contratos", "id = ?", (int(contrato_id),))
        if not ct.empty:
            c = ct.iloc[0]
            cnpj, proc, item = _dig(c.get("cnpj")), _proc(c.get("processo")), _item(c.get("item"))
            if cnpj and proc:
                cand = _ler(conn, "kpi_checklist", "cnpj_dig = ?", (cnpj,))
                if not cand.empty:
                    m = (cand.processo_dig.fillna("").map(_proc) == proc) & \
                        (cand.id_item_norm.fillna("").map(_item) == item)
                    cl = cand[m]
    # Propostas de cada (checklist, sequência) do checklist achado.
    if not cl.empty:
        pares = {(_sem_zeros(a), str(b or "")) for a, b in zip(cl.codigo, cl.seq_norm)}
        codigos = sorted({p[0] for p in pares})
        marcas = ",".join("?" * len(codigos))
        todas = _ler(conn, "kpi_proposta", f"checklist_origem IN ({marcas})", tuple(codigos))
        if not todas.empty:
            k = list(zip(todas.checklist_origem.map(_sem_zeros), todas.seq_norm.fillna("").astype(str)))
            todas = todas[[x in pares for x in k]]
            pr = pd.concat([pr, todas]).drop_duplicates("chave") if not pr.empty else todas
    return cl, pr


def _descr_cl(r: dict, vinc: dict) -> dict:
    d = {c: _valor(r.get(c)) for c in COLS_ITEM_CL}
    v = vinc.get(r["chave"]) or {}
    d.update({"aba": "cl", "ativo": bool(r.get("ativo", 1)), "resultado": v.get("resultado"),
              "contratos": v.get("contratos"), "vendeu": bool(v.get("vendeu") or 0)})
    return d


def _descr_pr(r: dict) -> dict:
    d = {c: _valor(r.get(c)) for c in COLS_ITEM_PR}
    d.update({"aba": "pr", "ativo": bool(r.get("ativo", 1)), "produto": _valor(r.get("nome_item")),
              "checklist_origem": _sem_zeros(r.get("checklist_origem")) or None})
    return d


def _marcos(aba: str, r: dict, hoje: str) -> list[dict]:
    out = []
    for col, rotulo, col_hora in MARCOS[aba]:
        v = _valor(r.get(col))
        if not v or len(v) < 10:
            continue
        hora = v[11:16] if len(v) >= 16 else (_valor(r.get(col_hora)) or "")[:5] if col_hora else None
        if hora == "00:00":      # meia-noite = a planilha não trouxe a hora
            hora = None
        out.append({"data": v[:10], "hora": hora or None, "aba": aba, "chave": r["chave"],
                    "tipo": "marco", "campo": col, "rotulo": rotulo, "origem": "planilha",
                    "futuro": v[:10] > hoje})
    return out


def _mudancas(db, aba: str, chave: str) -> list[dict]:
    out = []
    cols_marco = {c for c, _, _ in MARCOS[aba]}
    for m in MUD.linha_do_tempo(db, aba, chave):
        quando = m.get("data_fato") or m.get("data_planilha")
        if not quando:
            continue
        # Data que só foi preenchida (vazio → data) repete o marco do mesmo
        # dia; a que MUDOU (abertura adiada, sessão remarcada) fica.
        if m.get("tipo") == "alterado" and m.get("campo") in cols_marco and not m.get("de"):
            continue
        out.append({"data": str(quando)[:10], "hora": str(quando)[11:16] if len(str(quando)) >= 16 else None,
                    "aba": aba, "chave": chave, "tipo": m.get("tipo"), "campo": m.get("campo"),
                    "rotulo": m.get("rotulo_campo") if m.get("tipo") == "alterado" else None,
                    "de": m.get("de"), "para": m.get("para"), "origem": "historico",
                    "visto_em": m.get("data_planilha"), "visto_desde": m.get("visto_desde"),
                    "fonte_fato": m.get("rotulo_fonte"), "futuro": False})
    return out


def _juntar(eventos: list[dict]) -> list[dict]:
    """Mesmo acontecimento em vários itens = um evento com a lista de chaves."""
    grupos: dict[tuple, dict] = {}
    for e in eventos:
        k = (e["data"], e.get("hora"), e["aba"], e["tipo"], e.get("campo"), e.get("de"), e.get("para"),
             e.get("visto_em"))
        if k in grupos:
            grupos[k]["chaves"].append(e["chave"])
        else:
            g = {c: v for c, v in e.items() if c != "chave"}
            g["chaves"] = [e["chave"]]
            grupos[k] = g
    ordem = {"marco": 0, "novo": 1, "voltou": 2, "alterado": 3, "trocou_item": 4, "saiu": 5}
    return sorted(grupos.values(), key=lambda e: (e["data"], e.get("hora") or "", 0 if e["aba"] == "cl" else 1,
                                                  ordem.get(e["tipo"], 9)))


def historico_desde(db) -> str | None:
    conn = db.get_connection()
    try:
        r = conn.execute("""SELECT MIN(c.data_planilha) FROM kpi_mudancas m
                            JOIN kpi_cargas c ON c.id = m.carga_id""").fetchone()
        return r[0] if r else None
    except Exception:  # noqa: BLE001
        return None
    finally:
        conn.close()


def linha_do_tempo(db, aba: str | None = None, chave: str | None = None, codigo: str | None = None,
                   contrato_id: int | None = None, filtrar=None, hoje: str | None = None) -> dict:
    hoje = hoje or date.today().isoformat()
    conn = db.get_connection()
    try:
        cl, pr = _resolver(conn, aba, chave, codigo, contrato_id)
        achou = not (cl.empty and pr.empty)
        cl, pr = _filtra(cl, filtrar, "cl"), _filtra(pr, filtrar, "pr")
        vinc = {}
        if not cl.empty:
            marcas = ",".join("?" * len(cl))
            vv = _ler(conn, "kpi_vinculos", f"chave IN ({marcas})", tuple(cl.chave))
            vinc = {r["chave"]: r for r in vv.to_dict(orient="records")} if not vv.empty else {}
    finally:
        conn.close()

    base = {"alvo": {"aba": aba, "chave": chave, "codigo": codigo, "contrato_id": contrato_id},
            "historico_desde": historico_desde(db), "max_itens": MAX_ITENS}
    if cl.empty and pr.empty:
        return {**base, "itens": [], "eventos": [], "cortado": False, "n_itens_total": 0,
                "motivo": "fora_do_setor" if achou else "nao_encontrado"}

    n_total = len(cl) + len(pr)
    cortado = n_total > MAX_ITENS
    if cortado:
        cl = cl.head(MAX_ITENS)
        if not pr.empty:
            pr = pr[pr.checklist_origem.map(_sem_zeros).isin(set(cl.codigo.map(_sem_zeros)))].head(MAX_ITENS)

    itens, eventos = [], []
    for r in cl.to_dict(orient="records"):
        itens.append(_descr_cl(r, vinc))
        eventos += _marcos("cl", r, hoje)
        v = vinc.get(r["chave"]) or {}
        for col, rotulo in MARCOS_VINCULO:
            d = _valor(v.get(col))
            if d and len(d) >= 10:
                eventos.append({"data": d[:10], "hora": None, "aba": "cl", "chave": r["chave"], "tipo": "marco",
                                "campo": col, "rotulo": rotulo, "origem": "contrato", "futuro": d[:10] > hoje})
        eventos += _mudancas(db, "cl", r["chave"])
    for r in pr.to_dict(orient="records"):
        itens.append(_descr_pr(r))
        eventos += _marcos("pr", r, hoje)
        eventos += _mudancas(db, "pr", r["chave"])

    return {**base, "itens": itens, "eventos": _juntar(eventos), "cortado": cortado, "n_itens_total": n_total,
            "motivo": None}
