"""Auditor de integridade dos valores — SÓ LEITURA (15/12/2026, pedido do Luiz: "valor errado não
pode haver no sistema"). Cada checagem conta um tipo de inconsistência medido no dados.db nesse dia;
a rotina diária compara com a linha de base (docs/historico/auditoria_valores_linha_de_base.json) e
avisa quando uma contagem SOBE. Nunca grava no banco e nunca corrige nada: o número da fonte fica
como veio, o auditor só deixa o erro visível.

Tabela ausente = contagem zero (banco novo). Erro de consulta NÃO vira zero: o resultado leva `erro`
(silêncio da fonte: falha não é "não existe").
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO_BASE = RAIZ / "docs" / "historico" / "auditoria_valores_linha_de_base.json"
ULTIMO = "auditoria_valores_ultimo.json"

# (id, descrição, tabela exigida, SQL -> linhas (uf, n, valor))
_CHECAGENS_SQL = [
    ("repetida_entre_fontes",
     "Item do Compras.gov (pesquisa de preço) que já existe na fonte PNCP do Compras.gov: mesma compra, item e fornecedor",
     "dp_licitacao_itens",
     "SELECT uf, COUNT(*), COALESCE(SUM(quantidade*valor_unit_homologado),0) FROM dp_licitacao_itens "
     "WHERE fonte='comprasgov_preco' AND COALESCE(fornecedor_raiz,'')<>'' AND chave IN "
     "(SELECT 'pp'||substr(chave,3,22)||'-'||fornecedor_raiz FROM dp_licitacao_itens "
     " WHERE fonte='compras_gov' AND COALESCE(fornecedor_raiz,'')<>'') GROUP BY uf"),
    ("anulacao_sem_origem",
     "Anulação sem empenho de origem: nem por (UF, nº, órgão) nem por (fornecedor, processo, data anterior) — a chave da herança",
     "dp_compras",
     "SELECT a.uf, COUNT(*), COALESCE(SUM(ABS(a.valor)),0) FROM dp_compras a WHERE a.tipo='anulacao' AND NOT EXISTS "
     "(SELECT 1 FROM dp_compras e WHERE e.tipo='empenho' AND e.uf=a.uf AND e.num_empenho=a.num_empenho "
     " AND e.orgao=a.orgao) AND NOT EXISTS (SELECT 1 FROM dp_compras h WHERE h.tipo='empenho' AND h.uf=a.uf "
     "AND h.fornecedor_raiz=a.fornecedor_raiz AND COALESCE(h.processo,'')<>'' AND h.processo=a.processo "
     "AND h.data<=a.data) GROUP BY a.uf"),
    ("pago_acima_do_empenhado",
     "Empenho com valor pago acima do valor empenhado (tolerância de R$ 0,01)",
     "dp_compras",
     "SELECT uf, COUNT(*), COALESCE(SUM(valor),0) FROM dp_compras WHERE tipo='empenho' AND valor>0 "
     "AND ROUND(COALESCE(valor_pago,0)-valor,2)>0.01 GROUP BY uf"),
    ("empenho_repetido_mesma_fonte",
     "Empenhos idênticos em fonte, UF, nº, órgão, valor, data e processo (sentinela: reforços da mesma NE podem coincidir; só o AUMENTO alerta)",
     "dp_compras",
     "SELECT uf, SUM(n-1), SUM((n-1)*v) FROM (SELECT uf, fonte, num_empenho, orgao, ROUND(valor,2) v, data, COUNT(*) n "
     "FROM dp_compras WHERE tipo='empenho' AND COALESCE(num_empenho,'')<>'' "
     "GROUP BY uf, fonte, num_empenho, orgao, ROUND(valor,2), data, COALESCE(processo,'') HAVING n>1) GROUP BY uf"),
    ("medicamento_sem_molecula",
     "Empenho marcado como medicamento mas sem molécula: some das telas de molécula",
     "dp_compras",
     "SELECT uf, COUNT(*), COALESCE(SUM(ABS(valor)),0) FROM dp_compras WHERE medicamento=1 "
     "AND COALESCE(moleculas,'')='' GROUP BY uf"),
    ("item_sem_preco",
     "Item de licitação com molécula e quantidade, mas sem preço homologado",
     "dp_licitacao_itens",
     "SELECT uf, COUNT(*), 0.0 FROM dp_licitacao_itens WHERE COALESCE(moleculas,'')<>'' AND quantidade>0 "
     "AND COALESCE(valor_unit_homologado,0)<=0 GROUP BY uf"),
    ("item_sem_fornecedor",
     "Item de licitação sem fornecedor identificado",
     "dp_licitacao_itens",
     "SELECT uf, COUNT(*), COALESCE(SUM(quantidade*valor_unit_homologado),0) FROM dp_licitacao_itens "
     "WHERE COALESCE(fornecedor_raiz,'')='' GROUP BY uf"),
]


def _tabelas(conn) -> set:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _uma(conn, tabelas: set, id_: str, desc: str, tabela: str, sql: str) -> dict:
    res = {"id": id_, "descricao": desc, "n": 0, "valor": 0.0, "por_uf": {}}
    if tabela not in tabelas:
        return res
    try:
        for uf, n, valor in conn.execute(sql).fetchall():
            res["por_uf"][uf or ""] = int(n)
            res["n"] += int(n)
            res["valor"] += float(valor or 0)
    except sqlite3.Error as e:
        logger.warning("auditoria_valores %s: %s", id_, e)
        res["erro"] = str(e)
    res["valor"] = round(res["valor"], 2)
    return res


#: id -> função(conn) -> resultado. Registro público para quem quer rodar uma checagem só.
CHECAGENS = {c[0]: (lambda conn, c=c: _uma(conn, _tabelas(conn), *c)) for c in _CHECAGENS_SQL}


def verificar(conn) -> list[dict]:
    """Roda todas as checagens (só SELECT). Uma lista de {id, descricao, n, valor, por_uf[, erro]}."""
    tabelas = _tabelas(conn)
    return [_uma(conn, tabelas, *c) for c in _CHECAGENS_SQL]


def comparar(resultados: list[dict], base: dict) -> list[dict]:
    """Os resultados cuja contagem SUBIU em relação à linha de base. Id fora da base conta como zero."""
    return [r for r in resultados if r["n"] > int(base.get(r["id"], 0))]


def relatorio_texto(resultados: list[dict], alertas: list[dict]) -> str:
    acesos = {a["id"] for a in alertas}
    linhas = ["AUDITORIA DOS VALORES (só leitura)"]
    for r in resultados:
        marca = "ALERTA" if r["id"] in acesos else ("ERRO  " if r.get("erro") else "ok    ")
        linhas.append(f"[{marca}] {r['id']}: {r['n']} (R$ {r['valor']:,.2f}) — {r['descricao']}"
                      + (f" | erro: {r['erro']}" if r.get("erro") else ""))
    linhas.append(f"{len(alertas)} alerta(s) acima da linha de base.")
    return "\n".join(linhas) + "\n"


# ── rotina diária (15/12/2026) ───────────────────────────────────────────────────────────────────
def pasta_logs() -> Path:
    """Mesma regra do logger_service: ONCOPROD_LOG_DIR (a suíte desvia os logs) ou logs/ da raiz."""
    env = os.environ.get("ONCOPROD_LOG_DIR", "").strip()
    return Path(env) if env else RAIZ / "logs"


def carregar_base(arquivo: Path | None = None) -> dict | None:
    """Contagens aceitas (linha de base). Ausente ou ilegível = None: sem base não se compara, e o relatório
    diz isso — nunca se inventa uma base zero (que acenderia tudo) nem se silencia."""
    try:
        dados = json.loads((arquivo or ARQUIVO_BASE).read_text(encoding="utf-8"))
        return {k: int(v) for k, v in dados.items() if k in CHECAGENS}
    except (OSError, ValueError, TypeError):
        return None


def rodar(conn, pasta: Path | None = None, base: dict | None = None, hoje: date | None = None,
          arquivo_base: Path | None = None) -> dict:
    """Roda as checagens, compara com a linha de base e grava o relatório em logs/ (txt do dia + json do
    último). SÓ LEITURA no banco. Devolve {"alertas", "erros", "base_ausente", "resultados"}."""
    pasta = pasta or pasta_logs()
    hoje = hoje or date.today()
    resultados = verificar(conn)
    base = base if base is not None else carregar_base(arquivo_base)
    base_ausente = base is None
    alertas = [] if base_ausente else comparar(resultados, base)
    erros = [r["id"] for r in resultados if r.get("erro")]
    texto = relatorio_texto(resultados, alertas)
    if base_ausente:
        texto += "AVISO: linha de base ausente — nada foi comparado (docs/historico/auditoria_valores_linha_de_base.json).\n"
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"auditoria_valores_{hoje:%Y%m%d}.txt"
    (pasta / nome).write_text(texto, encoding="utf-8", newline="\n")
    resumo = {"gerado_em": datetime.now().replace(microsecond=0).isoformat(),
              "alertas": [{"id": a["id"], "n": a["n"], "base": int((base or {}).get(a["id"], 0)), "valor": a["valor"]}
                          for a in alertas],
              "erros": erros, "base_ausente": base_ausente, "relatorio": nome}
    (pasta / ULTIMO).write_text(json.dumps(resumo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for a in alertas:
        logger.warning("auditoria_valores: %s subiu para %s (base %s)", a["id"], a["n"], (base or {}).get(a["id"], 0))
    return {"alertas": alertas, "erros": erros, "base_ausente": base_ausente, "resultados": resultados}


def ler_ultimo(pasta: Path | None = None) -> dict:
    """O que a última rodada registrou, para o /api/health do admin. Sem arquivo ou ilegível: vazio."""
    vazio = {"gerado_em": None, "alertas": [], "erros": []}
    try:
        d = json.loads(((pasta or pasta_logs()) / ULTIMO).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else vazio
    except (OSError, ValueError):
        return vazio
