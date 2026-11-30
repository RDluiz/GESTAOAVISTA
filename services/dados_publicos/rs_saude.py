"""RS — dados abertos da Secretaria Estadual da Saúde (18/11/2026).

FONTE: dados.rs.gov.br, conjunto "Secretaria Estadual da Saúde - Dados
Abertos" (atualizado todo dia de madrugada). Medido na sondagem de 18/11/2026
(sondagem_rs_rn_20261118_1340):
  · contrato.csv (158 linhas): atas/contratos de medicamento com preço
    unitário, quantidade PREVISTA e CONSUMIDA, CNPJ do credor, ata, pregão e
    vigência (também a prorrogada). NÃO traz o nome do medicamento — só o
    Código GCE, que os arquivos de estoque trazem com o nome;
  · estoque_responsabilidade_aquisicao_{estadual,federal}.zip: um CSV por
    município com a SITUAÇÃO de cada medicamento do componente especializado
    no órgão dispensador (Disponível / Indisponível / Novo Tratamento /
    Atendido). Sem quantidade. "Indisponível" = desabastecimento.

Decisões do Luiz (18/11/2026): contratos/atas entram pela VIGÊNCIA (desde
01/01/2025); o estoque vale uma peça nova na tela; a tela mostra só a quem vê RS.

Silêncio da fonte: retrato de estoque só substitui o anterior com leitura
íntegra (todos os arquivos lidos, ≥ 50% das linhas da última); GCE sem nome
fica gravado como "GCE <código>" e é contado — não some.
"""
from __future__ import annotations

import csv
import io
import logging
import zipfile
from datetime import date, datetime

from .comum import cnpj14, norm
from .rn_atas import data_br, numero_br

logger = logging.getLogger("oncoprod.dados_publicos.rs_saude")

FONTE = "rs_ses_contratos"
META_DIA = "rs_saude_dia"
META_LINHAS_ESTOQUE = "rs_saude_estoque_linhas"
ORGAO_CNPJ = "87958625000149"          # SES-RS
VIGENCIA_DESDE = "2025-01-01"
QUEDA_MAXIMA = 0.5
BASE = "https://dados.rs.gov.br/dataset/22b9ae71-6d57-484f-806e-d0d3a973f50e/resource"
URL_CONTRATOS = f"{BASE}/837d7547-4cac-43fc-8dcc-b7a3c14c8727/download/contrato.csv"
URL_ESTOQUE = {
    "Estadual": f"{BASE}/30086998-3f33-4eee-9ef2-6f5c0761a822/download/estoque_responsabilidade_aquisicao_estadual.zip",
    "Federal": f"{BASE}/ff07093b-ce3e-4eb2-b72d-b980ff191923/download/estoque_responsabilidade_aquisicao_federal.zip",
}


def _texto(v) -> str:
    return " ".join(str(v or "").split())


def _decodificar(b: bytes) -> str:
    for cod in ("utf-8-sig", "cp1252"):
        try:
            return b.decode(cod)
        except UnicodeDecodeError:
            continue
    return b.decode("latin-1", "ignore")


def _dicts(texto: str) -> list[dict]:
    """CSV com ';' → lista de dicts com as chaves normalizadas (sem acento, maiúsculas)."""
    leitor = csv.reader(io.StringIO(texto), delimiter=";")
    cab = None
    out = []
    for l in leitor:
        if cab is None:
            cab = [norm(c) for c in l]
            continue
        if any(c.strip() for c in l):
            out.append({cab[i]: (l[i] if i < len(l) else "") for i in range(len(cab))})
    return out


# ── estoque ──────────────────────────────────────────────────────────────

def ler_estoque_zip(dados: bytes) -> tuple[list[dict], int]:
    """(linhas, arquivos lidos). Levanta erro se um arquivo não tiver o cabeçalho esperado."""
    linhas, n = [], 0
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        for info in z.infolist():
            if not info.filename.lower().endswith(".csv"):
                continue
            regs = _dicts(_decodificar(z.read(info)))
            if regs and "NOME DO MEDICAMENTO" not in regs[0]:
                raise ValueError(f"{info.filename}: cabeçalho inesperado")
            linhas += regs
            n += 1
    return linhas, n


def garantir_tabela_estoque(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dp_rs_estoque (
            responsabilidade TEXT NOT NULL, municipio TEXT NOT NULL, dispensador TEXT NOT NULL,
            medicamento TEXT NOT NULL, codigo_gce TEXT, tipo TEXT, situacao TEXT, situacao_desde TEXT,
            molecula_chave TEXT, atualizado_em TEXT,
            PRIMARY KEY (responsabilidade, municipio, dispensador, medicamento))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_rs_estoque_mol ON dp_rs_estoque(molecula_chave)")


def gravar_estoque(conn, linhas: list[dict], hoje: str, indice) -> int:
    """Substitui o retrato (chamado só com leitura íntegra). `situacao_desde`
    só muda quando a situação muda."""
    from . import licitacoes as L
    antes = {(r, m, d, med): (s, desde) for r, m, d, med, s, desde in conn.execute(
        "SELECT responsabilidade, municipio, dispensador, medicamento, situacao, situacao_desde FROM dp_rs_estoque")}
    novos, cache_mol = {}, {}
    for l in linhas:
        med = _texto(l.get("NOME DO MEDICAMENTO"))
        if not med:
            continue
        k = (_texto(l.get("RESPONSABILIDADE DE AQUISICAO")) or "?", _texto(l.get("MUNICIPIO")),
             _texto(l.get("ORGAO DISPENSADOR")), med)
        sit = _texto(l.get("QUANTIDADE EM ESTOQUE"))
        if med not in cache_mol:
            c = L.classificar({"descricao": med, "unidade_medida": ""}, indice)
            cache_mol[med] = (c or {}).get("molecula_chave") or ""
        ant = antes.get(k)
        desde = ant[1] if ant and ant[0] == sit and ant[1] else hoje
        novos[k] = (*k, _texto(l.get("CODIGO GCE")), _texto(l.get("TIPO DE MEDICAMENTO")), sit, desde,
                    cache_mol[med], hoje)
    conn.execute("DELETE FROM dp_rs_estoque")
    conn.executemany("INSERT INTO dp_rs_estoque VALUES (?,?,?,?,?,?,?,?,?,?)", list(novos.values()))
    return len(novos)


def resumo_estoque(db, molecula_chave: str) -> dict:
    """Por situação: quantos municípios e quais, desde quando. Para a tela."""
    conn = db.get_connection()
    try:
        garantir_tabela_estoque(conn)
        rows = conn.execute(
            "SELECT situacao, municipio, dispensador, medicamento, responsabilidade, situacao_desde, atualizado_em "
            "FROM dp_rs_estoque WHERE molecula_chave=? ORDER BY situacao, municipio", (molecula_chave,)).fetchall()
    finally:
        conn.close()
    por: dict = {}
    for sit, mun, disp, med, resp, desde, em in rows:
        p = por.setdefault(sit or "?", {"situacao": sit or "?", "municipios": set(), "linhas": []})
        p["municipios"].add(mun)
        p["linhas"].append({"municipio": mun, "dispensador": disp, "medicamento": med,
                            "responsabilidade": resp, "desde": desde})
    ordem = {"Indisponível": 0, "Novo Tratamento": 1, "Atendido": 2, "Disponível": 3}
    out = sorted(({"situacao": p["situacao"], "municipios": len(p["municipios"]), "linhas": p["linhas"][:300]}
                  for p in por.values()), key=lambda x: ordem.get(x["situacao"], 9))
    return {"molecula_chave": molecula_chave, "situacoes": out,
            "atualizado_em": max((r[6] for r in rows), default=""), "fonte": "SES-RS (dados.rs.gov.br)"}


# ── contratos ────────────────────────────────────────────────────────────

def item_rs(l: dict, nomes_gce: dict) -> dict | None:
    gce = _texto(l.get("CODIGO GCE"))
    fim = data_br(l.get("DATA FIM VIGENCIA PRORROGADA")) or data_br(l.get("DATA FIM VIGENCIA"))
    inicio = data_br(l.get("DATA INICIO VIGENCIA"))
    if not gce or not fim:
        return None
    cnpj = cnpj14(l.get("CPF/CNPJ CREDOR"))
    ata = f"{_texto(l.get('NRO ATA REGISTRO DE PRECO'))}/{_texto(l.get('ANO ATA REGISTRO DE PRECO'))}".strip("/")
    pregao = f"{_texto(l.get('NRO PREGAO'))}/{_texto(l.get('ANO PREGAO'))}".strip("/")
    qtd = numero_br(l.get("QTD. PREVISAO"))
    unit = numero_br(l.get("VALOR UNITARIO"))
    data = inicio or fim
    return {
        "uf": "RS", "fonte": FONTE, "esfera": "E", "chave": f"rs{gce}-{ata}-{cnpj[:8] or 'pf'}",
        "orgao": "SES-RS", "orgao_cnpj": ORGAO_CNPJ, "processo": f"GCE {gce}",
        "numero_licitacao": f"ARP {ata}" if ata else "",
        "modalidade": f"Ata de registro de preços · PE {pregao}" if pregao else "Ata de registro de preços",
        "registro_preco": 1, "numero_controle_pncp": "", "data": data, "ano_mes": data[:7],
        "descricao": nomes_gce.get(gce) or f"GCE {gce}", "unidade_medida": _texto(l.get("SIGLA UNIDADE MEDIDA")),
        "quantidade": qtd, "quantidade_consumida": numero_br(l.get("QTD. CONSUMIDA")),
        "valor_unit_estimado": 0.0, "valor_unit_homologado": unit,
        "valor_total_homologado": numero_br(l.get("VALOR TOTAL")) or round(qtd * unit, 2),
        "fornecedor_cnpj": cnpj, "fornecedor_raiz": cnpj[:8], "fornecedor_nome": _texto(l.get("RAZAO SOCIAL CREDOR")),
        "marca": "", "vigencia_fim": fim, "_tem_nome": gce in nomes_gce,
    }


# ── orquestração ─────────────────────────────────────────────────────────

def _baixar(sessao, url: str) -> bytes:
    r = sessao.get(url, timeout=300)
    r.raise_for_status()
    return r.content


def atualizar(db, sessao=None, hoje: date | None = None, progresso=None, forcar: bool = False) -> dict:
    from . import licitacoes as L
    from .comum import nova_sessao
    hoje = hoje or date.today()
    if not forcar and db.get_meta(META_DIA, "") == hoje.isoformat():
        return {"ja_feita_hoje": True}
    sessao = sessao or nova_sessao()
    avisar = progresso or (lambda t: None)
    L.garantir_tabela(db, forcar=True)
    detalhe, completo = [], True
    estoque, arquivos = [], 0
    for resp, url in URL_ESTOQUE.items():
        avisar(f"RS saúde: estoque {resp.lower()}")
        try:
            linhas, n = ler_estoque_zip(_baixar(sessao, url))
            estoque += linhas
            arquivos += n
            if n == 0:
                raise ValueError("zip sem arquivos de município")
        except Exception as e:  # noqa: BLE001
            completo = False
            detalhe.append(f"estoque {resp}: {type(e).__name__}: {str(e)[:120]}")
    nomes_gce = {}
    for l in estoque:
        g, n = _texto(l.get("CODIGO GCE")), _texto(l.get("NOME DO MEDICAMENTO"))
        if g and n:
            nomes_gce.setdefault(g, n)
    contratos = []
    try:
        avisar("RS saúde: contratos")
        contratos = _dicts(_decodificar(_baixar(sessao, URL_CONTRATOS)))
        if contratos and "CODIGO GCE" not in contratos[0]:
            raise ValueError("cabeçalho de contratos inesperado")
    except Exception as e:  # noqa: BLE001
        completo, contratos = False, []
        detalhe.append(f"contratos: {type(e).__name__}: {str(e)[:120]}")

    agora = datetime.now().isoformat(timespec="seconds")
    res = {"contratos_gravados": 0, "contratos_sem_nome": 0, "fora_da_vigencia": 0, "estoque_linhas": 0}
    conn = db.get_connection()
    try:
        _u, indice = L._universo(conn)
        garantir_tabela_estoque(conn)
        linhas = []
        for l in contratos:
            it = item_rs(l, nomes_gce)
            if it is None:
                continue
            if it["vigencia_fim"] < VIGENCIA_DESDE:
                res["fora_da_vigencia"] += 1
                continue
            tem_nome = it.pop("_tem_nome")
            c = L.classificar(it, indice) if tem_nome else None
            if c is None:
                # sem nome (GCE desconhecido) ou fora da régua: guarda assim mesmo, sem molécula
                c = dict(it, moleculas="", molecula_chave="", dose_mg=None, forma="")
                res["contratos_sem_nome"] += not tem_nome
            c["coletado_em"] = agora
            linhas.append(tuple(c.get(k) for k in L._COLS))
        anterior = int(db.get_meta(META_LINHAS_ESTOQUE, "0") or 0)
        estoque_integro = bool(estoque) and arquivos > 0 and not any(d.startswith("estoque") for d in detalhe)
        if estoque_integro and anterior and len(estoque) < anterior * QUEDA_MAXIMA:
            estoque_integro, completo = False, False
            detalhe.append(f"estoque caiu de {anterior} para {len(estoque)} linhas — retrato anterior mantido")
        with conn:
            if linhas:
                conn.executemany(L._SQL, linhas)
            if estoque_integro:
                res["estoque_linhas"] = gravar_estoque(conn, estoque, hoje.isoformat(), indice)
        res["contratos_gravados"] = len(linhas)
    finally:
        conn.close()
    if res["estoque_linhas"]:
        db.set_meta(META_LINHAS_ESTOQUE, str(len(estoque)))
    if completo:
        db.set_meta(META_DIA, hoje.isoformat())
    res.update(completo=completo, detalhe=detalhe, arquivos_estoque=arquivos)
    logger.info("RS saúde: %s", res)
    return res
