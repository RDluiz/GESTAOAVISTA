"""Painel de REGRAS por órgão e por laboratório (11/11/2026).

POR QUE EXISTE
--------------
Pedido do Luiz depois de ver o portal Oncolicita: as regras de captação
("órgão inadimplente", "participar só com exclusivos", "não cotar") viviam em
planilha, fora do sistema, e ninguém era avisado na hora de olhar um edital.
Aqui elas viram um cadastro editável (admin e supervisor editam; consultor só
lê) e as telas de editais mostram o aviso ao lado do órgão.

COMO UMA REGRA ACHA O ÓRGÃO
---------------------------
O apelido da planilha ("SES AL", "IRH") não é o nome que o PNCP publica. Então
cada regra carrega:
  * `cnpjs`  — CNPJs do órgão (só dígitos, separados por vírgula). Casa exato.
  * `termos` — palavras que TODAS precisam aparecer no nome do órgão, na mesma
               UF da regra; alternativas separadas por ";".
A comparação em si é feita na tela (web/frontend/src/utils/regras.js), que é
onde as linhas de edital estão — e é testada pelo pytest via Node.
Regra sem CNPJ e sem termo fica no painel mas não gera aviso (o painel avisa).

Nada é apagado: "excluir" desativa (ativo=0) e fica o registro de quem e
quando — regra de casa (ausência marca, nunca apaga).
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime

from services.ddl_unico import uma_vez_por_banco

logger = logging.getLogger("oncoprod.regras")

TIPOS = ("NAO_COTAR", "SO_EXCLUSIVOS", "INADIMPLENTE", "ATENCAO", "INFO")
META_CARGA = "regras_carga_inicial"
ARQUIVO_INICIAL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "config", "regras_iniciais.json")

CAMPOS_ORGAO = ("orgao", "uf", "regional", "tipo", "texto", "cnpjs", "termos")
CAMPOS_LAB = ("laboratorio", "status", "credenciamento", "quem_solicita",
              "regionalizacao", "contas_diretas", "obs")


def _agora() -> str:
    # horário LOCAL (o CURRENT_TIMESTAMP do SQLite é UTC — ver tests/*fuso*)
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def limpar_cnpjs(texto) -> str:
    """'12.200.259/0001-65; 11659171000143' -> '12200259000165, 11659171000143'.
    Só entra o que tem 14 dígitos; o resto é descartado em silêncio seria
    esconder erro de digitação, então quem chama valida com `cnpjs_invalidos`."""
    partes = [re.sub(r"\D", "", p) for p in re.split(r"[,;\s]+", str(texto or ""))]
    vistos = []
    for p in partes:
        if len(p) == 14 and p not in vistos:
            vistos.append(p)
    return ", ".join(vistos)


def cnpjs_invalidos(texto) -> list:
    partes = [p for p in re.split(r"[,;\s]+", str(texto or "").strip()) if p]
    return [p for p in partes if len(re.sub(r"\D", "", p)) != 14]


@uma_vez_por_banco
def garantir_tabelas(db):
    with db._conn_scope() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS regras_orgao (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                orgao TEXT NOT NULL, uf TEXT, regional TEXT,
                tipo TEXT NOT NULL, texto TEXT,
                cnpjs TEXT, termos TEXT,
                origem TEXT DEFAULT 'manual', ativo INTEGER DEFAULT 1,
                criado_por TEXT, criado_em TEXT, alterado_por TEXT, alterado_em TEXT
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS regras_laboratorio (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                laboratorio TEXT NOT NULL, status TEXT, credenciamento TEXT,
                quem_solicita TEXT, regionalizacao TEXT, contas_diretas TEXT, obs TEXT,
                origem TEXT DEFAULT 'manual', ativo INTEGER DEFAULT 1,
                criado_por TEXT, criado_em TEXT, alterado_por TEXT, alterado_em TEXT
            )""")
        _carga_inicial(conn)


def _carga_inicial(conn, caminho=None):
    """Semeia as tabelas UMA vez. A marca fica no app_meta: se o usuário
    desativar tudo depois, a carga não volta sozinha."""
    try:
        feito = conn.execute("SELECT valor FROM app_meta WHERE chave = ?", (META_CARGA,)).fetchone()
    except Exception:
        conn.execute("CREATE TABLE IF NOT EXISTS app_meta (chave TEXT PRIMARY KEY, valor TEXT)")
        feito = None
    if feito:
        return 0
    caminho = caminho or ARQUIVO_INICIAL
    try:
        with open(caminho, encoding="utf-8") as f:
            dados = json.load(f)
    except FileNotFoundError:
        return 0          # sem arquivo não marca: tenta de novo quando ele existir
    agora, n = _agora(), 0
    for r in dados.get("orgaos", []):
        if str(r.get("tipo")) not in TIPOS or not str(r.get("orgao") or "").strip():
            logger.warning("Regra inicial ignorada (tipo/órgão inválido): %r", r)
            continue
        conn.execute(
            "INSERT INTO regras_orgao (orgao, uf, regional, tipo, texto, cnpjs, termos, origem,"
            " criado_por, criado_em) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r["orgao"].strip(), (r.get("uf") or "").upper(), r.get("regional"), r["tipo"],
             r.get("texto"), limpar_cnpjs(r.get("cnpjs")), r.get("termos"), "oncolicita",
             "carga inicial", agora))
        n += 1
    for r in dados.get("laboratorios", []):
        if not str(r.get("laboratorio") or "").strip():
            continue
        conn.execute(
            "INSERT INTO regras_laboratorio (laboratorio, status, credenciamento, quem_solicita,"
            " regionalizacao, contas_diretas, obs, origem, criado_por, criado_em)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (r["laboratorio"].strip(), r.get("status"), r.get("credenciamento"),
             r.get("quem_solicita"), r.get("regionalizacao"), r.get("contas_diretas"),
             r.get("obs"), "oncolicita", "carga inicial", agora))
        n += 1
    conn.execute("INSERT OR REPLACE INTO app_meta (chave, valor) VALUES (?, ?)",
                 (META_CARGA, f"{agora} | {n} regra(s)"))
    logger.info("Regras: carga inicial de %d registro(s).", n)
    return n


def _linhas(conn, sql, params=()):
    cur = conn.execute(sql, params)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def listar_orgaos(db, ufs=None, incluir_inativas=False):
    """`ufs` = escopo do consultor (None = tudo). Regra sem UF vale para todos."""
    garantir_tabelas(db)
    conn = db.get_read_connection()
    sql = "SELECT * FROM regras_orgao" + ("" if incluir_inativas else " WHERE ativo = 1")
    linhas = _linhas(conn, sql + " ORDER BY uf, orgao")
    if ufs is not None:
        ok = {str(u).strip().upper() for u in ufs}
        linhas = [r for r in linhas if not (r.get("uf") or "").strip() or r["uf"].upper() in ok]
    return linhas


def listar_laboratorios(db, incluir_inativas=False):
    garantir_tabelas(db)
    conn = db.get_read_connection()
    sql = "SELECT * FROM regras_laboratorio" + ("" if incluir_inativas else " WHERE ativo = 1")
    return _linhas(conn, sql + " ORDER BY laboratorio")


def _salvar(db, tabela, campos, dados, usuario, obrigatorio):
    garantir_tabelas(db)
    valores = {c: (str(dados.get(c)).strip() if dados.get(c) is not None else None) for c in campos}
    if not valores.get(obrigatorio):
        return False, f"Informe o campo '{obrigatorio}'.", None
    agora = _agora()
    with db._write_lock:
        with db._conn_scope() as conn:
            rid = dados.get("id")
            if rid:
                if not conn.execute(f"SELECT 1 FROM {tabela} WHERE id = ?", (rid,)).fetchone():
                    return False, "Regra não encontrada.", None
                sets = ", ".join(f"{c} = ?" for c in campos)
                conn.execute(f"UPDATE {tabela} SET {sets}, ativo = 1, alterado_por = ?, alterado_em = ?"
                             " WHERE id = ?", [valores[c] for c in campos] + [usuario, agora, rid])
            else:
                cols = ", ".join(campos)
                cur = conn.execute(
                    f"INSERT INTO {tabela} ({cols}, origem, criado_por, criado_em)"
                    f" VALUES ({', '.join('?' * len(campos))}, 'manual', ?, ?)",
                    [valores[c] for c in campos] + [usuario, agora])
                rid = cur.lastrowid
    return True, "Regra salva.", rid


def salvar_orgao(db, dados, usuario):
    dados = dict(dados)
    if str(dados.get("tipo")) not in TIPOS:
        return False, f"Tipo inválido. Use um de: {', '.join(TIPOS)}.", None
    ruins = cnpjs_invalidos(dados.get("cnpjs"))
    if ruins:
        return False, f"CNPJ inválido (precisa de 14 dígitos): {', '.join(ruins)}", None
    dados["cnpjs"] = limpar_cnpjs(dados.get("cnpjs"))
    dados["uf"] = str(dados.get("uf") or "").strip().upper()
    return _salvar(db, "regras_orgao", CAMPOS_ORGAO, dados, usuario, "orgao")


def salvar_laboratorio(db, dados, usuario):
    return _salvar(db, "regras_laboratorio", CAMPOS_LAB, dados, usuario, "laboratorio")


def desativar(db, tabela, rid, usuario):
    """Desativa (não apaga). `tabela` vem do router, nunca do usuário."""
    assert tabela in ("regras_orgao", "regras_laboratorio")
    garantir_tabelas(db)
    with db._write_lock:
        with db._conn_scope() as conn:
            cur = conn.execute(f"UPDATE {tabela} SET ativo = 0, alterado_por = ?, alterado_em = ?"
                               " WHERE id = ? AND ativo = 1", (usuario, _agora(), rid))
            return cur.rowcount > 0
