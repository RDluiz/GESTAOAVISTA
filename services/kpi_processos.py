"""
kpi_processos.py — importação diária da planilha "KPI DE PROCESSOS DIÁRIO".

A planilha chega todo dia por e-mail (assunto "KPI DE PROCESSOS DIÁRIO",
anexo "KPI PROCESSOS dd.mm.aaaa.xlsx", ~24 MB). Ela é ACUMULADA: cada arquivo
traz o retrato completo desde set/2024, não só o dia. Por isso a carga
ATUALIZA PELA CHAVE e nunca soma linhas.

Duas bases viram duas tabelas:
- "1 - BASE CL"        -> kpi_checklist  (agenda checklist: tudo que foi captado)
- "2 - BASE PROPOSTAS" -> kpi_proposta   (agenda proposta: o pós-sessão)

Regras (estudo de 23/10/2026, doc "KPI de Processos x PNCP"):
1. Contrato de cabeçalho. Falta coluna esperada -> a carga inteira aborta e
   nada é gravado. Coluna nova é ignorada e avisada.
2. Números convertidos COLUNA A COLUNA. A mesma planilha mistura "516.548,43"
   (padrão brasileiro) e "1573351.64" (ponto decimal) em colunas diferentes.
3. Código do item sem zeros à esquerda na chave ("01287" = "1287"): sem isso
   a ligação com contratos cai de 92% para 53%.
4. Ausência marca, nunca apaga. Linha que some do arquivo fica ativo=0 com a
   carga em que sumiu. E só marca se a carga é confiável: arquivo lido inteiro
   e com pelo menos METADE das linhas da última carga boa (o silêncio de uma
   fonte só vale dentro do que ela de fato olhou — silencio_da_fonte).
5. Carimbo de carga é identidade (microssegundos), não hora.
6. O mesmo arquivo (sha256) não é processado duas vezes.
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
import contextlib
import hashlib
import json
import logging
import os
import re
import sqlite3
import time
import unicodedata
from datetime import timedelta, date, datetime

logger = logging.getLogger("oncoprod.kpi")

ABA_CL = "1 - BASE CL"
ABA_PR = "2 - BASE PROPOSTAS"
ABA_DINAMICA_CL = "1 - AGENDA CL"

ASSUNTO_EMAIL = "KPI DE PROCESSOS"
RE_ANEXO = re.compile(r"^KPI\s*PROCESSOS.*\.xlsx$", re.IGNORECASE)
RE_DATA_ARQUIVO = re.compile(r"(\d{2})[.\-_](\d{2})[.\-_](\d{4})")

#: Carga com menos que esta fração das linhas da última carga boa não marca
#: ninguém como ausente (arquivo cortado, aba filtrada, exportação pela metade).
FRACAO_MINIMA_PARA_AUSENCIA = 0.5


def slug(nome) -> str:
    s = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^0-9a-zA-Z]+", "_", s.strip().lower()).strip("_")
    return s


# ── Contrato de cabeçalho (planilha de 22/10/2026) ──────────────────────────

COLUNAS_CL = [
    'Código', 'CNPJ', 'UF', 'REGIONAL', 'ICMS', 'Cliente', 'ID ERP', 'Modalidade', 'EQUIPE',
    'Cod. Edital', 'Cod. Processo', 'Vigência', 'CAP', 'Porcent.CAP', 'Data Solicitação',
    'Data Lançamento', 'LD TIME LANÇ', 'Data Abertura', 'LD TIME ABERTURA X RET LAB', 'MÊS', 'ANO',
    'Hora Abertura', 'Data Limite', 'Hora Limite', 'Data Credenciamento', 'Validade Exigida',
    'Status Checklist', 'Prazo Entrega', 'Observações Internas', 'Portal Pago',
    'Responsavel Captação', 'Responsavel Captação2', 'Responsavel Processo', 'Seq.', 'ID Item',
    'Produto', 'INDUSTRIA', 'Fabricante', 'Licit. Lab', 'Desc. CAP', 'Ação Judic.',
    'Desc. Ação Judic.', 'Qtde/Caixa', 'Qtde Edital', 'Preço Fábrica', 'valor Unit. Desc',
    'Valor Total', 'Me Epp', 'Regime', 'Valor Min. Lance', 'Loja', 'Autoriz.', 'Data Retorno Lab',
    'LD TIME LAB',
]
COLUNAS_PR = [
    'Cod. Proposta', 'Data Sessão', 'MÊS', 'ANO', 'PERIODO', 'Data Proposta', 'Data Retomada',
    'Data Adjudicação', 'Data Homolog.', 'Data Liber. Contrato', 'LD TIME LIBERAÇÃO PROCESSOS',
    'LD TIME LIBERAÇÃO CONTRATO', 'LD TIME SESSÃO', 'Status', 'EQUIPE RESPONSAVEL ', 'Modalidade',
    'Checklist Origem', 'Analista Processo', 'Responsável Captação', 'Status Item', 'Cliente', 'UF',
    'REGIONAL', 'Edital', 'Loja', 'Observações', 'Portal Pago', 'Sequenc. Edital', 'Processo',
    'Id Item', 'Nome Item', 'Fabricante', 'Fabricante2', 'RMS', 'Principio Ativo', 'EAN',
    'Unidade', 'Qtde/Embalag.', 'Qtde Edital', 'Valor Unit.', 'Preço Mínimo', 'Subtotal',
    'Valor Inicial', 'Valor Final', 'Licit. Lab', 'Status Laboratório', 'Concorrente',
    'Colocação Conc.', 'Valor Inicial Conc.', 'Valor Final Conc.', 'Marca Conc.', 'Obs Concorrente',
]

DATAS = {
    "cl": {"data_solicitacao", "data_lancamento", "data_abertura", "data_limite",
           "data_credenciamento", "data_retorno_lab"},
    "pr": {"data_sessao", "data_proposta", "data_retomada", "data_adjudicacao",
           "data_homolog", "data_liber_contrato"},
}
NUMEROS = {
    "cl": {"icms", "porcent_cap", "ld_time_lanc", "ld_time_abertura_x_ret_lab", "ano",
           "prazo_entrega", "desc_acao_judic", "qtde_caixa", "qtde_edital", "preco_fabrica",
           "valor_unit_desc", "valor_total", "valor_min_lance", "ld_time_lab"},
    "pr": {"ano", "ld_time_liberacao_processos", "ld_time_liberacao_contrato", "ld_time_sessao",
           "qtde_embalag", "qtde_edital", "valor_unit", "preco_minimo", "subtotal",
           "valor_inicial", "valor_final", "colocacao_conc", "valor_inicial_conc",
           "valor_final_conc"},
}
#: Códigos: guardados como texto, sem ".0" de célula numérica.
CODIGOS = {
    "cl": {"codigo", "cnpj", "id_erp", "seq", "id_item", "licit_lab", "loja"},
    "pr": {"cod_proposta", "checklist_origem", "sequenc_edital", "id_item", "rms", "ean",
           "licit_lab"},
}

TABELA = {"cl": "kpi_checklist", "pr": "kpi_proposta"}
COLUNAS = {"cl": [slug(c) for c in COLUNAS_CL], "pr": [slug(c) for c in COLUNAS_PR]}
DERIVADAS = {
    "cl": ["cnpj_dig", "processo_dig", "id_item_norm", "seq_norm"],
    # concorrentes: JSON com TODOS os concorrentes do item, em ordem de
    # colocação — a planilha repete o item uma linha por concorrente (ver
    # _normalizar); só existe quando há mais de um.
    "pr": ["processo_dig", "id_item_norm", "seq_norm", "concorrentes"],
}


# ── Conversões ──────────────────────────────────────────────────────────────

def _vazio(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        s = v.strip()
        return s == "" or s.lower() in ("nan", "none", "null") or s.startswith("#")
    return False


def texto(v):
    if _vazio(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    return str(v).strip()


def codigo(v):
    """'000123' fica '000123'; 123.0 vira '123'. Não tira zero à esquerda aqui
    (CNPJ precisa deles) — a forma sem zeros vai para as colunas *_norm."""
    if _vazio(v):
        return None
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return repr(v)
    return str(v).strip()


def sem_zeros(v):
    s = codigo(v)
    if s is None:
        return None
    t = s.lstrip("0")
    return t or "0"


def digitos(v):
    s = re.sub(r"\D", "", str(v or ""))
    return s or None


def data_iso(v):
    if _vazio(v):
        return None
    if isinstance(v, datetime):
        if v.hour or v.minute or v.second:
            return v.strftime("%Y-%m-%d %H:%M:%S")
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip()
    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d", "%d/%m/%y"):
        try:
            d = datetime.strptime(s, fmt)
            return data_iso(d)
        except ValueError:
            continue
    return None


_RE_MILHAR_BR = re.compile(r"^-?\d{1,3}(\.\d{3})+$")


def numero(v, coluna_br: bool = False):
    """Converte um valor numérico. `coluna_br`: a coluna usa o padrão brasileiro
    neste arquivo (algum valor dela tem vírgula) — então '1.234' é milhar."""
    if _vazio(v) or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("R$", "").replace(" ", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif coluna_br and _RE_MILHAR_BR.match(s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


RE_DATA_SEM_ANO = re.compile(r"(?<!\d)(\d{2})[.\-_](\d{2})(?![.\-_]?\d)")


def data_do_arquivo(nome: str, referencia=None):
    """'KPI PROCESSOS 23.11.2026.xlsx' → '2026-11-23'.

    23/11/2026: chegou 'KPI PROCESSOS 23.11.xlsx' (sem o ano) e a carga ficou
    sem data — o que desliga a cadeia, a data do fato e a regra de planilha
    mais antiga. Sem o ano, vale o ano de `referencia` (data do e-mail; sem
    ela, hoje); se isso cair mais de 7 dias no futuro, é do ano anterior
    (planilha de dezembro aberta em janeiro)."""
    m = RE_DATA_ARQUIVO.search(nome or "")
    try:
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        m = RE_DATA_SEM_ANO.search(nome or "")
        if not m:
            return None
        ref = referencia or date.today()
        if isinstance(ref, str):
            ref = date.fromisoformat(ref[:10])
        elif isinstance(ref, datetime):
            ref = ref.date()
        d = date(ref.year, int(m.group(2)), int(m.group(1)))
        if d > ref + timedelta(days=7):
            d = date(ref.year - 1, d.month, d.day)
        return d.isoformat()
    except ValueError:
        return None


# ── Esquema ─────────────────────────────────────────────────────────────────

# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabelas(db) -> None:
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS kpi_cargas (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                carimbo          TEXT NOT NULL UNIQUE,
                arquivo          TEXT,
                sha256           TEXT,
                data_planilha    TEXT,
                origem           TEXT,
                email_recebido_em TEXT,
                status           TEXT,
                mensagem         TEXT,
                resumo           TEXT,
                duracao_s        REAL
            )""")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_kpi_cargas_sha ON kpi_cargas(sha256, status)")
        for aba in ("cl", "pr"):
            t = TABELA[aba]
            cols = COLUNAS[aba] + DERIVADAS[aba]
            tipos = []
            for c in cols:
                tipo = "REAL" if c in NUMEROS[aba] else "TEXT"
                tipos.append(f"{c} {tipo}")
            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS {t} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chave TEXT NOT NULL UNIQUE,
                    {", ".join(tipos)},
                    row_hash TEXT,
                    ativo INTEGER NOT NULL DEFAULT 1,
                    primeira_carga INTEGER,
                    ultima_carga INTEGER,
                    alterado_na_carga INTEGER,
                    ausente_desde_carga INTEGER
                )""")
            existentes = {r[1] for r in cur.execute(f"PRAGMA table_info({t})")}
            for c in cols:
                if c not in existentes:
                    tipo = "REAL" if c in NUMEROS[aba] else "TEXT"
                    cur.execute(f"ALTER TABLE {t} ADD COLUMN {c} {tipo}")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_kpi_cl_codigo ON kpi_checklist(codigo)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_kpi_cl_proc ON kpi_checklist(cnpj_dig, processo_dig)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_kpi_pr_origem ON kpi_proposta(checklist_origem)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_kpi_pr_proc ON kpi_proposta(processo_dig)")
        # Histórico (26/10/2026, pedido do Luiz): antes, a linha era ATUALIZADA
        # e o valor anterior se perdia — "Solicitado" virava "Negado" sem
        # rastro. Agora cada carga grava o que entrou, saiu, voltou e cada
        # campo monitorado que mudou (de → para). Nunca é apagado.
        cur.execute("""
            CREATE TABLE IF NOT EXISTS kpi_mudancas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                carga_id INTEGER NOT NULL,
                aba TEXT NOT NULL,            -- cl | pr
                chave TEXT NOT NULL,
                tipo TEXT NOT NULL,           -- novo | saiu | voltou | alterado | trocou_item
                campo TEXT, de TEXT, para TEXT)""")
        mcols = {r[1] for r in cur.execute("PRAGMA table_info(kpi_mudancas)")}
        for c in ("data_fato", "fonte_fato"):   # 09/11/2026: data real do acontecimento
            if c not in mcols:
                cur.execute(f"ALTER TABLE kpi_mudancas ADD COLUMN {c} TEXT")
        # 23/11/2026: cargas de arquivo sem o ano no nome ficaram sem data — conserta
        for cid, arq, rec, carimbo in cur.execute(
                "SELECT id, arquivo, email_recebido_em, carimbo FROM kpi_cargas "
                "WHERE data_planilha IS NULL AND arquivo IS NOT NULL").fetchall():
            dp = data_do_arquivo(arq, rec or carimbo)
            if dp:
                cur.execute("UPDATE kpi_cargas SET data_planilha=? WHERE id=?", (dp, cid))
        cur.execute("CREATE INDEX IF NOT EXISTS idx_kpi_mud_carga ON kpi_mudancas(carga_id, aba, campo)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_kpi_mud_chave ON kpi_mudancas(aba, chave)")
        conn.commit()
    finally:
        conn.close()


# ── Leitura ─────────────────────────────────────────────────────────────────

class ErroCarga(Exception):
    """Carga recusada: nada é gravado nas tabelas de dados."""


def _ler_aba(wb, nome_aba: str, esperadas: list[str]):
    if nome_aba not in wb.sheetnames:
        raise ErroCarga(f"Aba '{nome_aba}' não encontrada (abas: {', '.join(wb.sheetnames)}).")
    ws = wb[nome_aba]
    linhas = ws.iter_rows(values_only=True)
    cab = next(linhas, None)
    if not cab:
        raise ErroCarga(f"Aba '{nome_aba}' sem cabeçalho.")
    pos = {}
    for i, h in enumerate(cab):
        s = slug(h)
        if s and s not in pos:
            pos[s] = i
    esperadas_s = [slug(c) for c in esperadas]
    faltando = [c for c, s in zip(esperadas, esperadas_s) if s not in pos]
    if faltando:
        raise ErroCarga(f"Aba '{nome_aba}': faltam as colunas {faltando}. Carga recusada.")
    extras = [str(h) for h in cab if slug(h) and slug(h) not in set(esperadas_s)]
    dados = []
    for row in linhas:
        if row is None or all(_vazio(v) for v in row):
            continue
        dados.append({s: (row[pos[s]] if pos[s] < len(row) else None) for s in esperadas_s})
    return dados, extras


def _colunas_br(linhas, colunas_num) -> set:
    br = set()
    for c in colunas_num:
        for r in linhas:
            v = r.get(c)
            if isinstance(v, str) and "," in v:
                br.add(c)
                break
    return br


def _normalizar(aba: str, linhas: list[dict]):
    """Devolve (registros por chave, duplicadas, falhas de conversão por coluna)."""
    nums, datas, cods = NUMEROS[aba], DATAS[aba], CODIGOS[aba]
    br = _colunas_br(linhas, nums)
    falhas: dict[str, int] = {}
    saida: dict[str, dict] = {}
    duplicadas = 0
    for r in linhas:
        reg = {}
        for c, v in r.items():
            if c in nums:
                n = numero(v, c in br)
                if n is None and not _vazio(v):
                    falhas[c] = falhas.get(c, 0) + 1
                reg[c] = n
            elif c in datas:
                d = data_iso(v)
                if d is None and not _vazio(v):
                    falhas[c] = falhas.get(c, 0) + 1
                reg[c] = d
            elif c in cods:
                reg[c] = codigo(v)
            else:
                reg[c] = texto(v)
        if aba == "cl":
            cnpj = digitos(reg.get("cnpj"))
            reg["cnpj"] = cnpj.zfill(14) if cnpj else None
            reg["cnpj_dig"] = reg["cnpj"]
            reg["processo_dig"] = (digitos(reg.get("cod_processo")) or "").lstrip("0") or None
            k1 = sem_zeros(reg.get("codigo"))
        else:
            reg["processo_dig"] = (digitos(reg.get("processo")) or "").lstrip("0") or None
            reg["checklist_origem"] = sem_zeros(reg.get("checklist_origem"))
            k1 = sem_zeros(reg.get("cod_proposta"))
        seq_col = "seq" if aba == "cl" else "sequenc_edital"
        reg["seq_norm"] = sem_zeros(reg.get(seq_col))
        reg["id_item_norm"] = sem_zeros(reg.get("id_item"))
        if not k1:
            falhas["(sem chave)"] = falhas.get("(sem chave)", 0) + 1
            continue
        chave = f"{k1}|{reg['seq_norm'] or ''}|{reg['id_item_norm'] or ''}"
        if aba == "pr":
            reg["concorrentes"] = None
        if chave in saida:
            ant = saida[chave]
            # Checklist: a mesma chave em DUAS cotas — ampla (ME/EPP "n") e
            # reservada (ME/EPP "s"), com quantidades diferentes (ex.: JUNEVE
            # 45.000 + 5.000, medido em 26/10/2026). Antes uma sobrescrevia a
            # outra. Agora a reservada vira linha própria, chave + "|ME".
            if aba == "cl" and _cota(ant) != _cota(reg) and f"{chave}|ME" not in saida:
                ampla, reservada = (reg, ant) if _cota(ant) == "s" else (ant, reg)
                saida[chave] = ampla
                saida[f"{chave}|ME"] = reservada
                continue
            # Proposta: a planilha repete o item UMA LINHA POR CONCORRENTE
            # (1º, 2º, 3º colocado...). Antes ficava a última — podia ser o 4º.
            # Agora fica a do melhor colocado e a lista vai em `concorrentes`.
            if aba == "pr":
                lista = ant.pop("_lista", None) or [_conc(ant)]
                lista.append(_conc(reg))
                principal = min((ant, reg), key=_colocacao)
                principal["_lista"] = lista
                saida[chave] = principal
                continue
            duplicadas += 1
        saida[chave] = reg
    if aba == "pr":
        for reg in saida.values():
            lista = reg.pop("_lista", None)
            if lista:
                reg["concorrentes"] = json.dumps(sorted(lista, key=lambda c: (c["colocacao"] is None, c["colocacao"] or 0)),
                                                 ensure_ascii=False)
    return saida, duplicadas, falhas


def _cota(reg) -> str:
    """'s' = cota reservada ME/EPP; qualquer outra coisa = ampla."""
    return "s" if str(reg.get("me_epp") or "").strip().lower().startswith("s") else "n"


def _colocacao(reg):
    try:
        return float(str(reg.get("colocacao_conc")).replace(",", "."))
    except (TypeError, ValueError):
        return float("inf")


def _conc(reg) -> dict:
    col = _colocacao(reg)
    return {"concorrente": reg.get("concorrente"), "colocacao": None if col == float("inf") else int(col),
            "valor_inicial": reg.get("valor_inicial_conc"), "valor_final": reg.get("valor_final_conc"),
            "marca": reg.get("marca_conc")}


def _hash(reg: dict, cols: list[str]) -> str:
    return hashlib.sha1(json.dumps([reg.get(c) for c in cols], default=str,
                                   ensure_ascii=False).encode()).hexdigest()[:20]


def _ler_dinamica_cl(wb):
    """Lê a tabela STATUS | QTD ITENS | QTD EDITAIS da aba '1 - AGENDA CL'
    (valores calculados pelo Excel). Melhor esforço: layout mudou -> None."""
    if ABA_DINAMICA_CL not in wb.sheetnames:
        return None
    ws = wb[ABA_DINAMICA_CL]
    try:
        rows = list(ws.iter_rows(min_row=1, max_row=40, max_col=12, values_only=True))
    except Exception:
        return None
    for i, row in enumerate(rows):
        row = list(row or [])
        for j, v in enumerate(row):
            if slug(v) == "status" and j + 2 < len(row) and slug(row[j + 1]) == "qtd_itens" \
                    and slug(row[j + 2]) == "qtd_editais":
                out = {}
                for r2 in rows[i + 1:]:
                    r2 = list(r2 or [])
                    st = r2[j] if j < len(r2) else None
                    if _vazio(st):
                        break
                    if slug(st) in ("total", "total_geral"):
                        continue
                    try:
                        out[str(st).strip()] = [int(r2[j + 1] or 0), int(r2[j + 2] or 0)]
                    except (TypeError, ValueError):
                        return None
                return out or None
    return None


def ler_planilha(caminho: str) -> dict:
    """Lê e normaliza o arquivo. Levanta ErroCarga se o contrato não fecha."""
    import openpyxl
    wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        cl_bruto, extras_cl = _ler_aba(wb, ABA_CL, COLUNAS_CL)
        pr_bruto, extras_pr = _ler_aba(wb, ABA_PR, COLUNAS_PR)
        dinamica = _ler_dinamica_cl(wb)
    finally:
        wb.close()
    cl, dup_cl, falhas_cl = _normalizar("cl", cl_bruto)
    pr, dup_pr, falhas_pr = _normalizar("pr", pr_bruto)
    if not cl or not pr:
        raise ErroCarga("Uma das bases veio vazia — carga recusada.")
    conferencia = None
    if dinamica:
        base = {}
        cods = {}
        for r in cl_bruto:  # a dinâmica conta as linhas da base, antes de deduplicar
            st = texto(r.get("status_checklist")) or "(vazio)"
            base[st] = base.get(st, 0) + 1
            cods.setdefault(st, set()).add(sem_zeros(r.get("codigo")))
        conferencia = {st: {"planilha": v, "base": [base.get(st, 0), len(cods.get(st, ()))]}
                       for st, v in dinamica.items()}
    return {
        "cl": cl, "pr": pr,
        "linhas_arquivo": {"cl": len(cl_bruto), "pr": len(pr_bruto)},
        "duplicadas": {"cl": dup_cl, "pr": dup_pr},
        "falhas_conversao": {"cl": falhas_cl, "pr": falhas_pr},
        "colunas_novas": {"cl": extras_cl, "pr": extras_pr},
        "conferencia_dinamica": conferencia,
    }


# ── Gravação ────────────────────────────────────────────────────────────────

def _ultima_carga_ok(conn):
    return conn.execute(
        "SELECT id, resumo FROM kpi_cargas WHERE status='ok' ORDER BY id DESC LIMIT 1").fetchone()


#: Campos cuja mudança vai para o histórico (`kpi_mudancas`). Os demais
#: também são atualizados, só não ganham linha de histórico — observação
#: interna e afins mudariam todo dia e afogariam o que importa.
CAMPOS_HISTORICO = {
    "cl": ["status_checklist", "data_abertura", "data_limite", "valor_total", "preco_fabrica",
           "valor_unit_desc", "qtde_edital", "data_retorno_lab", "responsavel_processo"],
    "pr": ["status", "status_item", "valor_final", "valor_unit", "data_sessao", "data_adjudicacao",
           "data_homolog", "data_liber_contrato", "concorrente", "colocacao_conc", "valor_final_conc"],
}


def _txt(v) -> str | None:
    """Valor para o histórico: número sem casas inúteis, vazio = None."""
    if v is None:
        return None
    if isinstance(v, float):
        if v != v:            # NaN
            return None
        return str(int(v)) if v.is_integer() else repr(round(v, 4))
    s = str(v).strip()
    return s or None


#: Data do fato (09/11/2026, pedido do Luiz): a planilha traz a data real de
#: vários acontecimentos. Cada mudança do histórico guarda, além da planilha em
#: que apareceu, a data tirada da coluna certa — quando existe e é plausível.
#: Medido em out–nov/2026 (26 planilhas): Data Lançamento cai entre a planilha
#: anterior e a atual em 83% dos itens novos; Data Retorno Lab em 77% dos
#: "Solicitado → Negado"; quando não cai, quase sempre é ANTERIOR (~7 dias:
#: lançado com atraso). Mudança sem coluna correspondente (ex.: "Liberado →
#: Proposta", "Adjudicado → Pendente de Resultado") fica sem data do fato: a
#: tela mostra o intervalo entre as duas planilhas — nunca se inventa data.
#: Regra: (aba, tipo, campo, para, de) → colunas candidatas, em ordem.
FATO_TOLERANCIA_DIAS = 30   # aceita data até 30 dias antes da planilha anterior


def _colunas_do_fato(aba: str, tipo: str, campo, de, para) -> list[str]:
    if tipo == "novo":
        return ["data_lancamento", "data_solicitacao"] if aba == "cl" else ["data_proposta"]
    if tipo != "alterado":
        return []
    if aba == "cl":
        if campo == "status_checklist":
            if para == "Solicitado":
                return ["data_solicitacao"]
            if de == "Solicitado":       # o laboratório respondeu
                return ["data_retorno_lab"]
            return []
        if campo in ("data_retorno_lab", "data_solicitacao"):
            return ["@para"]
        return []
    if campo == "status":
        return {"Em Sessão": ["data_sessao"], "Aguardando Adjudicação": ["data_sessao"],
                "Adjudicado": ["data_adjudicacao"], "Adjudicado Parcial": ["data_adjudicacao"],
                "Homologado": ["data_homolog"]}.get(para, [])
    if campo == "status_item" and para in ("Ganho", "Perdido", "Fracassado"):
        return ["data_sessao"]
    if campo in ("data_adjudicacao", "data_homolog", "data_liber_contrato"):
        return ["@para"]
    return []


ROTULO_FONTE_FATO = {
    "data_lancamento": "Data Lançamento", "data_solicitacao": "Data Solicitação",
    "data_retorno_lab": "Data Retorno Lab", "data_proposta": "Data Proposta",
    "data_sessao": "Data Sessão", "data_adjudicacao": "Data Adjudicação",
    "data_homolog": "Data Homologação", "data_liber_contrato": "Data Liberação Contrato",
}


def data_do_fato(aba, tipo, campo, de, para, reg: dict | None, ant: str | None, cur: str | None):
    """(data_fato, fonte) ou (None, None). `ant`/`cur`: datas das planilhas comparadas."""
    if not cur:
        return None, None
    try:
        lim_sup = date.fromisoformat(cur[:10])
        lim_inf = (date.fromisoformat(ant[:10]) if ant else lim_sup) - timedelta(days=FATO_TOLERANCIA_DIAS)
    except ValueError:
        return None, None
    for col in _colunas_do_fato(aba, tipo, campo, de, para):
        v = para if col == "@para" else (reg or {}).get(col)
        fonte = campo if col == "@para" else col
        if v is None or v != v:
            continue
        txt = v.isoformat(sep=" ", timespec="minutes") if isinstance(v, datetime) else str(v).strip()
        try:
            d = date.fromisoformat(txt[:10])
        except ValueError:
            continue
        if lim_inf <= d <= lim_sup:
            hora = txt[11:16] if len(txt) >= 16 and txt[11:16] != "00:00" else ""
            return (f"{d.isoformat()} {hora}".strip(), fonte)
    return None, None


def _gravar_aba(conn, aba: str, regs: dict, carga_id: int, marcar_ausentes: bool) -> dict:
    t = TABELA[aba]
    cols = COLUNAS[aba] + DERIVADAS[aba]
    mon = [c for c in CAMPOS_HISTORICO.get(aba, []) if c in cols]
    atuais = {k: (h, a) for k, h, a in conn.execute(f"SELECT chave, row_hash, ativo FROM {t}")}
    ausente_desde = {k: d for k, d in conn.execute(
        f"SELECT chave, ausente_desde_carga FROM {t} WHERE ativo = 0")}
    r_ant = conn.execute("SELECT MAX(id) FROM kpi_cargas WHERE status='ok' AND id < ?", (carga_id,)).fetchone()
    carga_anterior = r_ant[0] if r_ant else None
    _d = lambda i: (conn.execute("SELECT data_planilha FROM kpi_cargas WHERE id=?", (i,)).fetchone() or [None])[0] \
        if i is not None else None
    data_cur, data_ant = _d(carga_id), _d(carga_anterior)
    antes = {}
    if mon:
        antes = {r[0]: r[1:] for r in conn.execute(f"SELECT chave, {', '.join(mon)} FROM {t}")}
    historico = []
    novos, alterados, reativados, iguais = [], [], [], []
    for chave, reg in regs.items():
        h = _hash(reg, cols)
        if chave not in atuais:
            novos.append((chave, reg, h))
        else:
            h0, ativo = atuais[chave]
            if h0 != h:
                alterados.append((chave, reg, h))
            elif not ativo:
                reativados.append(chave)
            else:
                iguais.append(chave)
    ph = ", ".join("?" for _ in cols)
    conn.executemany(
        f"INSERT INTO {t} (chave, {', '.join(cols)}, row_hash, ativo, primeira_carga, ultima_carga) "
        f"VALUES (?, {ph}, ?, 1, ?, ?)",
        [(k, *[r.get(c) for c in cols], h, carga_id, carga_id) for k, r, h in novos])
    sets = ", ".join(f"{c}=?" for c in cols)
    conn.executemany(
        f"UPDATE {t} SET {sets}, row_hash=?, ativo=1, ausente_desde_carga=NULL, "
        f"ultima_carga=?, alterado_na_carga=? WHERE chave=?",
        [(*[r.get(c) for c in cols], h, carga_id, carga_id, k) for k, r, h in alterados])
    conn.executemany(
        f"UPDATE {t} SET ativo=1, ausente_desde_carga=NULL, ultima_carga=? WHERE chave=?",
        [(carga_id, k) for k in reativados])
    conn.executemany(f"UPDATE {t} SET ultima_carga=? WHERE chave=?",
                     [(carga_id, k) for k in iguais])
    ausentes = [k for k, (h, a) in atuais.items() if a and k not in regs]
    if marcar_ausentes and ausentes:
        conn.executemany(f"UPDATE {t} SET ativo=0, ausente_desde_carga=? WHERE chave=?",
                         [(carga_id, k) for k in ausentes])

    # ── histórico ──
    # Primeira carga da tabela: 25 mil "novo" não informam nada — não grava.
    if atuais:
        # Troca do CÓDIGO DO ITEM no mesmo checklist + sequência (+ cota):
        # 16 casos em out/2026 (ELTROMBOPAGUE 309818 → 309881, FRISIUM
        # 4346 → 115955...). O código do item é parte da chave — não dá para
        # tirar, a mesma sequência tem vários produtos em 128 casos —, então a
        # troca chegava como "saiu" + "novo" e a linha do tempo quebrava.
        # Quando no mesmo grupo sai UM e entra UM, vira "trocou_item".
        def grupo(k):
            p_ = k.split("|")
            return (p_[0], p_[1] if len(p_) > 1 else "", "|".join(p_[3:]))
        trocas = {}
        if marcar_ausentes:
            sai_g, entra_g = {}, {}
            for k in ausentes:
                sai_g.setdefault(grupo(k), []).append(k)
            for k, _, _ in novos:
                entra_g.setdefault(grupo(k), []).append(k)
            for g_, ks in sai_g.items():
                if len(ks) == 1 and len(entra_g.get(g_, [])) == 1:
                    trocas[ks[0]] = entra_g[g_][0]
        novos_trocados = set(trocas.values())
        for velho, novo in trocas.items():
            historico.append((carga_id, aba, novo, "trocou_item", "id_item", velho, novo))
        if trocas and aba == "cl":   # o motivo registrado acompanha o item
            try:
                conn.executemany("UPDATE kpi_motivos SET chave=? WHERE chave=?",
                                 [(n, v) for v, n in trocas.items()])
            except sqlite3.OperationalError:
                pass   # tabela ainda não existe
        historico += [(carga_id, aba, k, "novo", None, None, None) for k, _, _ in novos
                      if k not in novos_trocados]
        # Sumiço de UM dia (saiu na carga anterior e voltou nesta): a planilha
        # oscilou, o item não. Apaga o "saiu" e não grava "voltou". Medido em
        # out/2026: propostas 14117/14164/16588 entravam e saíam a cada poucos dias.
        def piscou(k):
            return carga_anterior is not None and ausente_desde.get(k) == carga_anterior
        voltas = list(reativados) + [k for k, _, _ in alterados if not atuais[k][1]]
        blips = [k for k in voltas if piscou(k)]
        if blips:
            conn.executemany("DELETE FROM kpi_mudancas WHERE aba=? AND chave=? AND tipo='saiu' AND carga_id=?",
                             [(aba, k, carga_anterior) for k in blips])
        historico += [(carga_id, aba, k, "voltou", None, None, None) for k in reativados if not piscou(k)]
        if marcar_ausentes:
            historico += [(carga_id, aba, k, "saiu", None, None, None) for k in ausentes if k not in trocas]
        for k, r, _ in alterados:
            velho = antes.get(k)
            if velho is None:
                continue
            for c, v0 in zip(mon, velho):
                a, b = _txt(v0), _txt(r.get(c))
                if a != b:
                    historico.append((carga_id, aba, k, "alterado", c, a, b))
            if not atuais[k][1] and not piscou(k):   # estava ausente e voltou já mudado
                historico.append((carga_id, aba, k, "voltou", None, None, None))
    if historico:
        por_chave = {k: r for k, r, _ in novos}
        por_chave.update({k: r for k, r, _ in alterados})
        linhas = [(*h, *data_do_fato(h[1], h[3], h[4], h[5], h[6], por_chave.get(h[2]), data_ant, data_cur))
                  for h in historico]
        conn.executemany("INSERT INTO kpi_mudancas (carga_id, aba, chave, tipo, campo, de, para, "
                         "data_fato, fonte_fato) VALUES (?,?,?,?,?,?,?,?,?)", linhas)
    return {"novos": len(novos), "alterados": len(alterados), "reativados": len(reativados),
            "iguais": len(iguais), "ausentes": len(ausentes) if marcar_ausentes else 0,
            "ausentes_nao_marcados": 0 if marcar_ausentes else len(ausentes),
            "historico": len(historico)}


def _sha256(caminho: str) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def importar_arquivo(db, caminho: str, origem: str = "upload", nome_arquivo: str | None = None,
                     email_recebido_em: str | None = None, forcar: bool = False,
                     derivadas: bool = True) -> dict:
    """Importa um arquivo KPI. Devolve o resumo da carga (também gravado em
    kpi_cargas). status: 'ok' | 'ja_importado' | 'erro'."""
    t0 = time.time()
    garantir_tabelas(db)
    nome = nome_arquivo or os.path.basename(caminho)
    carimbo = datetime.now().isoformat(timespec="microseconds")
    sha = _sha256(caminho)
    base = {"carimbo": carimbo, "arquivo": nome, "sha256": sha, "origem": origem,
            "data_planilha": data_do_arquivo(nome, email_recebido_em), "email_recebido_em": email_recebido_em}

    conn = db.get_connection()
    try:
        if not forcar:
            # Só a ÚLTIMA carga boa conta: um arquivo igual a um de dias atrás,
            # depois de outro diferente no meio, precisa ser processado — é ele
            # que reativa as linhas que tinham sumido.
            ja = conn.execute("SELECT id, carimbo, sha256 FROM kpi_cargas WHERE status='ok' "
                              "ORDER BY id DESC LIMIT 1").fetchone()
            if ja and ja[2] == sha:
                return {**base, "status": "ja_importado", "carga_id": ja[0],
                        "mensagem": f"Este arquivo já foi importado na carga {ja[0]} ({ja[1][:16]})."}
    finally:
        conn.close()

    # Planilha MAIS ANTIGA que a última importada nunca entra sozinha: ela é
    # acumulada, então tudo que foi lançado depois dela seria marcado como
    # "saiu da planilha". Só com forcar=True (decisão humana).
    if not forcar and base["data_planilha"]:
        conn = db.get_connection()
        try:
            ult = conn.execute("SELECT data_planilha FROM kpi_cargas WHERE status='ok' "
                               "AND data_planilha IS NOT NULL ORDER BY data_planilha DESC LIMIT 1").fetchone()
        finally:
            conn.close()
        if ult and ult[0] and base["data_planilha"] < ult[0]:
            return _registrar_falha(
                db, base, f"Planilha de {base['data_planilha']} é mais antiga que a última importada "
                          f"({ult[0]}). Recusada para não marcar como ausentes as linhas mais novas.", t0)

    try:
        lido = ler_planilha(caminho)
    except ErroCarga as e:
        return _registrar_falha(db, base, str(e), t0)
    except Exception as e:  # arquivo corrompido, não é xlsx etc.
        logger.exception("KPI: falha ao ler %s", nome)
        return _registrar_falha(db, base, f"Não consegui ler o arquivo: {e}", t0)

    lock = getattr(db, "_write_lock", None) or contextlib.nullcontext()
    with lock:
        conn = db.get_connection()
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO kpi_cargas (carimbo, arquivo, sha256, data_planilha, origem, "
                    "email_recebido_em, status) VALUES (?,?,?,?,?,?, 'processando')",
                    (carimbo, nome, sha, base["data_planilha"], origem, email_recebido_em))
                carga_id = cur.lastrowid
                anterior = _ultima_carga_ok(conn)
                avisos = []
                marcar = {}
                for aba in ("cl", "pr"):
                    n_novo = len(lido[aba])
                    n_ant = None
                    if anterior and anterior[1]:
                        try:
                            n_ant = json.loads(anterior[1])["registros"][aba]
                        except Exception:
                            n_ant = None
                    ok = not n_ant or n_novo >= FRACAO_MINIMA_PARA_AUSENCIA * n_ant
                    marcar[aba] = ok
                    if not ok:
                        avisos.append(f"{TABELA[aba]}: {n_novo} registros contra {n_ant} da carga "
                                      f"anterior — ausências NÃO marcadas.")
                resultado = {aba: _gravar_aba(conn, aba, lido[aba], carga_id, marcar[aba])
                             for aba in ("cl", "pr")}
                for aba, cols in lido["colunas_novas"].items():
                    if cols:
                        avisos.append(f"{TABELA[aba]}: colunas novas ignoradas {cols}.")
                conf = lido["conferencia_dinamica"]
                if conf:
                    diverg = {k: v for k, v in conf.items() if v["planilha"] != v["base"]}
                    if diverg:
                        avisos.append(f"Dinâmica do checklist diverge da base em {list(diverg)}.")
                resumo = {
                    "registros": {aba: len(lido[aba]) for aba in ("cl", "pr")},
                    "linhas_arquivo": lido["linhas_arquivo"],
                    "duplicadas": lido["duplicadas"],
                    "falhas_conversao": lido["falhas_conversao"],
                    "resultado": resultado,
                    "conferencia_dinamica": conf,
                    "avisos": avisos,
                }
                dur = round(time.time() - t0, 1)
                conn.execute("UPDATE kpi_cargas SET status='ok', mensagem=?, resumo=?, duracao_s=? "
                             "WHERE id=?", ("; ".join(avisos) or None,
                                            json.dumps(resumo, ensure_ascii=False), dur, carga_id))
        finally:
            conn.close()
    try:
        db.set_meta("kpi_ultima_importacao", datetime.now().isoformat(timespec="minutes"))
    except Exception:
        pass
    logger.info("KPI: carga %s ok (%s) — checklist %s, proposta %s, %.1fs", carga_id, nome,
                resultado["cl"], resultado["pr"], dur)
    # Fase 2: refaz a ligação checklist ↔ contrato ↔ venda. Falhar aqui não
    # desfaz a carga — os dados de origem já estão gravados; o funil só fica
    # com a ligação anterior até o próximo recálculo.
    ligacao = None
    if not derivadas:   # reimportação em lote: as derivadas são refeitas uma vez, no fim
        return {**base, "status": "ok", "carga_id": carga_id, "duracao_s": dur, **resumo, "ligacao": None}
    try:
        from services import kpi_ligacao
        ligacao = kpi_ligacao.recalcular(db)
    except Exception as e:  # noqa: BLE001
        logger.exception("KPI: ligação não recalculada após a carga %s: %s", carga_id, e)
    # Fase 4: não captados (PNCP × checklist). Mesma regra: falha não desfaz a carga.
    try:
        from services import kpi_nao_captados
        kpi_nao_captados.recalcular(db)
    except Exception as e:  # noqa: BLE001
        logger.exception("KPI: não captados não recalculados após a carga %s: %s", carga_id, e)
    try:
        from services import kpi_dl_andamento
        kpi_dl_andamento.recalcular(db)
    except Exception as e:  # noqa: BLE001
        logger.exception("KPI: andamento das DL não recalculado após a carga %s: %s", carga_id, e)
    return {**base, "status": "ok", "carga_id": carga_id, "duracao_s": dur, **resumo,
            "ligacao": ligacao}


def _registrar_falha(db, base: dict, msg: str, t0: float) -> dict:
    logger.error("KPI: carga recusada (%s): %s", base.get("arquivo"), msg)
    dur = round(time.time() - t0, 1)
    conn = db.get_connection()
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO kpi_cargas (carimbo, arquivo, sha256, data_planilha, origem, "
                "email_recebido_em, status, mensagem, duracao_s) VALUES (?,?,?,?,?,?,'erro',?,?)",
                (base["carimbo"], base["arquivo"], base["sha256"], base["data_planilha"],
                 base["origem"], base["email_recebido_em"], msg, dur))
            cid = cur.lastrowid
    finally:
        conn.close()
    return {**base, "status": "erro", "carga_id": cid, "mensagem": msg, "duracao_s": dur}


# ── Consulta ────────────────────────────────────────────────────────────────

def listar_cargas(db, limite: int = 30) -> list[dict]:
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        rows = conn.execute(
            "SELECT id, carimbo, arquivo, data_planilha, origem, email_recebido_em, status, "
            "mensagem, resumo, duracao_s FROM kpi_cargas ORDER BY id DESC LIMIT ?",
            (int(limite),)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(zip(("id", "carimbo", "arquivo", "data_planilha", "origem", "email_recebido_em",
                      "status", "mensagem", "resumo", "duracao_s"), r))
        try:
            d["resumo"] = json.loads(d["resumo"]) if d["resumo"] else None
        except Exception:
            d["resumo"] = None
        out.append(d)
    return out


def status(db) -> dict:
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        tot = {}
        for aba, t in TABELA.items():
            a, i = conn.execute(f"SELECT SUM(ativo=1), SUM(ativo=0) FROM {t}").fetchone()
            tot[t] = {"ativos": a or 0, "ausentes": i or 0}
        por_status = dict(conn.execute(
            "SELECT COALESCE(status_checklist,'(vazio)'), COUNT(*) FROM kpi_checklist "
            "WHERE ativo=1 GROUP BY 1 ORDER BY 2 DESC").fetchall())
    finally:
        conn.close()
    cargas = listar_cargas(db, 1)
    ok = [c for c in listar_cargas(db, 30) if c["status"] == "ok"]
    return {"totais": tot, "checklist_por_status": por_status,
            "ultima_carga": cargas[0] if cargas else None,
            "ultima_carga_ok": ok[0] if ok else None,
            "cadeia": cadeia(db)}


def _dias_uteis(d0: date, d1: date) -> list[date]:
    """Dias seg–sex em [d0, d1]."""
    return [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1) if (d0 + timedelta(days=i)).weekday() < 5]


def cadeia(db, hoje: date | None = None) -> dict:
    """Continuidade das planilhas (09/11/2026, pedido do Luiz).

    - `faltando`: dias úteis depois da última planilha e antes de hoje — serão
      buscados no Outlook e importados em sequência na próxima importação
      (`recuperar_lacunas`). Enquanto isso, a comparação do dia junta tudo.
    - `buracos`: dias úteis SEM planilha no meio do histórico (o e-mail não foi
      achado — feriado, não enviado ou apagado). Não há calendário de feriados.
    """
    hoje = hoje or date.today()
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        datas = sorted({r[0] for r in conn.execute(
            "SELECT data_planilha FROM kpi_cargas WHERE status='ok' AND data_planilha IS NOT NULL")})
    finally:
        conn.close()
    if not datas:
        return {"ultima": None, "faltando": [], "buracos": []}
    tem = set(datas)
    ult = date.fromisoformat(datas[-1])
    faltando = [d.isoformat() for d in _dias_uteis(ult + timedelta(days=1), hoje - timedelta(days=1))]
    ini = date.fromisoformat(datas[0])
    buracos = [d.isoformat() for d in _dias_uteis(ini, ult) if d.isoformat() not in tem]
    return {"ultima": datas[-1], "primeira": datas[0], "faltando": faltando, "buracos": buracos}


# ── Outlook ─────────────────────────────────────────────────────────────────

#: Teto de e-mails olhados por pasta (a lista é ordenada, o do dia está no topo).
LIMITE_ITENS_POR_PASTA = 3000


def _sem_fuso(rt) -> datetime:
    """Datas do COM vêm como pywintypes com fuso; compara-se sem fuso."""
    return datetime(rt.year, rt.month, rt.day, rt.hour, rt.minute, rt.second)


def outlook_disponivel() -> bool:
    try:
        import win32com.client  # noqa: F401
        return True
    except Exception:
        return False


def buscar_anexo_outlook(destino_dir: str, desde: datetime | None = None, callback=None):
    """Procura o e-mail mais recente com o anexo 'KPI PROCESSOS dd.mm.aaaa.xlsx'
    na Caixa de Entrada (e subpastas de 1º nível) da conta configurada.
    Devolve (caminho, recebido_em: datetime, nome_anexo) ou levanta ErroCarga."""
    from services.outlook_service import com_apartment

    @com_apartment
    def _buscar():
        def cb(m):
            logger.info("KPI Outlook: %s", m)
            if callback:
                try:
                    callback(m)
                except Exception:
                    pass
        try:
            import win32com.client
            ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
        except Exception as e:
            raise ErroCarga(f"Não foi possível conectar ao Outlook: {e}")
        try:
            from config import EMAIL_ALVO
        except Exception:
            EMAIL_ALVO = ""
        inbox = None
        if EMAIL_ALVO:
            for f in ns.Folders:
                if str(f.Name).lower() == EMAIL_ALVO.lower():
                    for sub in f.Folders:
                        if slug(sub.Name) in ("caixa_de_entrada", "inbox"):
                            inbox = sub
                            break
                    break
        if inbox is None:
            inbox = ns.GetDefaultFolder(6)
        pastas = [inbox]
        try:
            for sub in inbox.Folders:
                pastas.append(sub)
        except Exception:
            pass
        cb(f"Procurando em {len(pastas)} pasta(s) da Caixa de Entrada...")
        # NÃO usar Restrict com data: o formato aceito depende do idioma do
        # Windows e, quando falha, a busca cai numa lista SEM ordem — em
        # 26/10/2026 isso fez a rotina pegar um e-mail de 17/11/2025. Aqui a
        # lista é ordenada pela data de recebimento (mais novo primeiro) e a
        # varredura para no corte `desde`; o primeiro anexo que casa em cada
        # pasta é o mais recente dela.
        melhor = None  # (recebido, att)
        for pasta in pastas:
            try:
                itens = pasta.Items
                itens.Sort("[ReceivedTime]", True)
            except Exception as e:
                cb(f"Pasta ignorada ({e})")
                continue
            vistos = 0
            try:
                it = itens.GetFirst()
            except Exception:
                it = None
            while it is not None and vistos < LIMITE_ITENS_POR_PASTA:
                vistos += 1
                try:
                    rt = _sem_fuso(it.ReceivedTime)
                except Exception:
                    rt = None
                if desde and rt and rt < desde:
                    break
                try:
                    if getattr(it, "Class", None) == 43 and rt and \
                            ASSUNTO_EMAIL.lower() in str(getattr(it, "Subject", "")).lower():
                        achou = None
                        for i in range(1, int(it.Attachments.Count) + 1):
                            att = it.Attachments.Item(i)
                            if RE_ANEXO.match(str(att.FileName).strip()):
                                achou = att
                                break
                        if achou is not None:
                            if melhor is None or rt > melhor[0]:
                                melhor = (rt, achou)
                            break  # lista ordenada: o primeiro desta pasta é o mais novo
                except Exception:
                    pass
                try:
                    it = itens.GetNext()
                except Exception:
                    break
        if melhor is None:
            raise ErroCarga("Nenhum e-mail 'KPI DE PROCESSOS' com o anexo 'KPI PROCESSOS "
                            "dd.mm.aaaa.xlsx' encontrado" + (f" desde {desde:%d/%m/%Y}" if desde else "") + ".")
        rt, att = melhor
        nome = str(att.FileName).strip()
        os.makedirs(destino_dir, exist_ok=True)
        caminho = os.path.join(destino_dir, nome)
        cb(f"Encontrado: {nome} (recebido {rt:%d/%m/%Y %H:%M}). Salvando...")
        att.SaveAsFile(caminho)
        return caminho, rt, nome

    return _buscar()


def importar_do_outlook(db, destino_dir: str, desde: datetime | None = None, callback=None,
                        data_exigida: str | None = None) -> dict:
    """Baixa o anexo mais recente e importa.

    `data_exigida` (ISO) é a trava da rotina automática: se a data do NOME do
    arquivo não for essa, nada é importado e levanta `ErroCarga` com
    "Planilha de hoje ainda não chegou" — a rotina trata como "pulada", sem
    espera de falha. Motivo (26/10/2026): o filtro de data do Outlook falhou e
    a rotina pegou o e-mail de 17/11/2025, com layout antigo; a carga foi
    recusada e a espera de 1 h atrasou a planilha do dia. O botão manual não
    passa `data_exigida` — quem clica decide o que importa.
    """
    caminho, recebido, nome = buscar_anexo_outlook(destino_dir, desde, callback)
    if data_exigida and data_do_arquivo(nome, recebido) != data_exigida:
        try:
            os.remove(caminho)
        except OSError:
            pass
        raise ErroCarga(f"Planilha de hoje ainda não chegou (último anexo: {nome}).")
    lacunas = recuperar_lacunas(db, destino_dir, data_do_arquivo(nome, recebido), callback)
    if callback:
        callback("Lendo a planilha (pode levar 1 a 2 minutos)...")
    r = importar_arquivo(db, caminho, origem="outlook", nome_arquivo=nome,
                         email_recebido_em=recebido.isoformat(timespec="minutes"))
    r["lacunas_recuperadas"] = lacunas
    return r


def recuperar_lacunas(db, destino_dir: str, data_nova: str | None, callback=None) -> list[dict]:
    """Importa, em ordem, as planilhas que faltaram entre a última carga e `data_nova`.

    Caso real (09/11/2026): o backend não rodou em 31/10, 04/11, 05/11 e 06/11.
    A planilha de 09/11 foi comparada direto com a de 03/11 — o CABOMETYX
    lançado em 04/11 "entrou" em 09/11 e as etapas do meio se perderam. Depois
    que a planilha mais nova entra, as mais velhas não podem mais entrar (regra
    da planilha mais antiga), então a recuperação tem de vir ANTES.

    Baixa do Outlook os anexos dos dias que faltam e importa cada um sem
    recalcular as derivadas (a carga do dia recalcula tudo logo em seguida).
    Nunca levanta exceção: sem Outlook ou sem e-mail daquele dia, segue.
    """
    if not data_nova:
        return []
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        r = conn.execute("SELECT MAX(data_planilha) FROM kpi_cargas WHERE status='ok'").fetchone()
    finally:
        conn.close()
    ultima = r[0] if r else None
    if not ultima:
        return []
    d0 = date.fromisoformat(ultima) + timedelta(days=1)
    d1 = date.fromisoformat(data_nova) - timedelta(days=1)
    uteis = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)
             if (d0 + timedelta(days=i)).weekday() < 5] if d1 >= d0 else []
    if not uteis:
        return []
    if callback:
        callback(f"Faltam planilhas entre {ultima} e {data_nova}; procurando no Outlook...")
    pasta = os.path.join(destino_dir, "historico")
    try:
        baixadas = baixar_anexos_periodo(pasta, d0, d1, callback)
    except Exception as e:  # noqa: BLE001
        logger.warning("KPI: não deu para recuperar as planilhas que faltaram (%s)", e)
        return [{"erro": str(e)}]
    feitas = []
    if callback and baixadas:
        callback(f"Importando em sequência {len(baixadas)} planilha(s) que faltaram...")
    for b in sorted((x for x in baixadas if x.get("caminho")), key=lambda x: x["data"]):
        if callback:
            callback(f"Importando a planilha de {b['data']} (que faltou)...")
        try:
            res = importar_arquivo(db, b["caminho"], origem="outlook-lacuna", nome_arquivo=b["arquivo"],
                                   email_recebido_em=b.get("recebido_em"), derivadas=False)
        except Exception as e:  # noqa: BLE001
            res = {"status": "erro", "mensagem": str(e)}
        feitas.append({"data": b["data"], "status": res.get("status"), "mensagem": res.get("mensagem")})
        logger.info("KPI: planilha que faltou (%s) importada: %s", b["data"], res.get("status"))
    sem_email = sorted({d.isoformat() for d in uteis} - {x["data"] for x in baixadas})
    if sem_email:
        logger.info("KPI: sem e-mail do KPI nos dias úteis %s (feriado ou não enviado).", sem_email)
        if callback:
            callback(f"Sem e-mail do KPI em: {', '.join(sem_email)} (feriado, não enviado ou apagado).")
    feitas += [{"data": d, "status": "nao_encontrada", "mensagem": "Sem e-mail do KPI neste dia"}
               for d in sem_email]
    return sorted(feitas, key=lambda x: x["data"])


def baixar_anexos_periodo(destino_dir: str, desde: date, ate: date | None = None, callback=None) -> list[dict]:
    """Baixa TODOS os anexos 'KPI PROCESSOS dd.mm.aaaa.xlsx' cuja data do nome
    está em [desde, ate], um por dia (o e-mail mais recente daquele dia).

    Para reconstruir o histórico (`services/kpi_historico.py`). Mesma busca de
    `buscar_anexo_outlook` (lista ordenada, sem Restrict), só que não para no
    primeiro: percorre até o e-mail ficar mais velho que `desde` (com 3 dias de
    folga, para e-mail recebido depois da data do arquivo).
    Devolve [{"data", "arquivo", "caminho", "recebido_em"}] em ordem de data.
    """
    from services.outlook_service import com_apartment
    ate = ate or date.today()
    os.makedirs(destino_dir, exist_ok=True)
    corte = datetime.combine(desde, datetime.min.time()) - timedelta(days=3)

    @com_apartment
    def _baixar():
        def cb(m):
            logger.info("KPI histórico Outlook: %s", m)
            if callback:
                try:
                    callback(m)
                except Exception:
                    pass
        try:
            import win32com.client
            ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
        except Exception as e:
            raise ErroCarga(f"Não foi possível conectar ao Outlook: {e}")
        try:
            from config import EMAIL_ALVO
        except Exception:
            EMAIL_ALVO = ""
        inbox = None
        if EMAIL_ALVO:
            for f in ns.Folders:
                if str(f.Name).lower() == EMAIL_ALVO.lower():
                    for sub in f.Folders:
                        if slug(sub.Name) in ("caixa_de_entrada", "inbox"):
                            inbox = sub
                            break
                    break
        if inbox is None:
            inbox = ns.GetDefaultFolder(6)
        pastas = [inbox]
        try:
            for sub in inbox.Folders:
                pastas.append(sub)
        except Exception:
            pass
        por_dia = {}   # data_planilha -> (recebido, att, nome)
        for pasta in pastas:
            try:
                itens = pasta.Items
                itens.Sort("[ReceivedTime]", True)
                it = itens.GetFirst()
            except Exception as e:
                cb(f"Pasta ignorada ({e})")
                continue
            vistos = 0
            while it is not None and vistos < LIMITE_ITENS_POR_PASTA * 3:
                vistos += 1
                try:
                    rt = _sem_fuso(it.ReceivedTime)
                except Exception:
                    rt = None
                if rt and rt < corte:
                    break
                try:
                    if getattr(it, "Class", None) == 43 and rt and \
                            ASSUNTO_EMAIL.lower() in str(getattr(it, "Subject", "")).lower():
                        for i in range(1, int(it.Attachments.Count) + 1):
                            att = it.Attachments.Item(i)
                            nome = str(att.FileName).strip()
                            dp = data_do_arquivo(nome, rt) if RE_ANEXO.match(nome) else None
                            if dp and desde.isoformat() <= dp <= ate.isoformat():
                                if dp not in por_dia or rt > por_dia[dp][0]:
                                    por_dia[dp] = (rt, att, nome)
                except Exception:
                    pass
                try:
                    it = itens.GetNext()
                except Exception:
                    break
        cb(f"{len(por_dia)} planilha(s) no período. Salvando...")
        out = []
        for dp in sorted(por_dia):
            rt, att, nome = por_dia[dp]
            caminho = os.path.join(destino_dir, nome)
            try:
                att.SaveAsFile(caminho)
                out.append({"data": dp, "arquivo": nome, "caminho": caminho,
                            "recebido_em": rt.isoformat(timespec="minutes")})
            except Exception as e:
                out.append({"data": dp, "arquivo": nome, "erro": str(e)})
        return out

    return _baixar()
