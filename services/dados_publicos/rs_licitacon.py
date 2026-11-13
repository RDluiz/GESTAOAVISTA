"""Rio Grande do Sul — LicitaCon do TCE-RS (vencedor, item e preço homologado).

Fonte: https://dados.tce.rs.gov.br/dados/licitacon/licitacao/orgao/<CD_ORGAO>.csv.zip
Medido em 08/11/2026 (Secretaria da Saúde, órgão 88004):
- ZIP de 4,4 MB com TODOS os anos; Last-Modified/ETag (atualização semanal);
- item.csv (17.703 linhas): CD_ORGAO, NR_LICITACAO, ANO_LICITACAO,
  CD_TIPO_MODALIDADE, NR_LOTE, NR_ITEM, DS_ITEM, QT_ITENS, SG_UNIDADE_MEDIDA,
  VL_UNITARIO_ESTIMADO, VL_UNITARIO_HOMOLOGADO, VL_TOTAL_HOMOLOGADO…
  (o cabeçalho repete TP_DOCUMENTO/NR_DOCUMENTO: lê-se por posição);
- item_prop.csv: a(s) proposta(s) vencedora(s) do item — NR_DOCUMENTO (CNPJ),
  VL_UNITARIO; 332 itens têm mais de um vencedor (cotas);
- pessoas.csv: NR_DOCUMENTO -> NM_PESSOA;
- licitacao.csv: NM_ORGAO, NR_PROCESSO, CD_TIPO_FASE_ATUAL, DS_OBJETO,
  DT_HOMOLOGACAO, DT_ADJUDICACAO.
Ex. real: 336/2025 PCE, ATOMOXETINA 40MG, 4.550 CAP, homologado R$ 2,119,
vencedor 05782733000149 CIAMED DISTRIBUIDORA DE MEDICAMENTOS LTDA, 26/06/2025.

O download é condicional (If-None-Match/If-Modified-Since): arquivo igual ao da
última leitura = nada a fazer (o que já está no banco continua valendo).
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import zipfile
from datetime import date

from .comum import TIMEOUT, ErroFonte, cnpj14

logger = logging.getLogger("oncoprod.dados_publicos.rs_licitacon")

URL = "https://dados.tce.rs.gov.br/dados/licitacon/licitacao/orgao/{orgao}.csv.zip"
ORGAOS = {"88004": "SES - Secretaria da Saúde do RS"}
MODALIDADES = {"PRE": "Pregão eletrônico", "PRP": "Pregão presencial", "PRD": "Dispensa",
               "PRI": "Inexigibilidade", "CPC": "Concorrência", "PCE": "Pregão (compra centralizada)",
               "PDE": "Pregão / dispensa eletrônica", "RPO": "Adesão a ata"}
META = "licitacon_rs_{orgao}"


def _tabela(z: zipfile.ZipFile, nome: str):
    """(cabeçalho, linhas) de um CSV do pacote, em UTF-8 com BOM."""
    with z.open(nome) as f:
        r = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))
        cab = next(r, [])
        return cab, list(r)        # pacote pequeno (4,4 MB): cabe na memória


def _f(v) -> float:
    try:
        return float(str(v or "").replace(",", "."))
    except ValueError:
        return 0.0


def ler_pacote(conteudo: bytes, inicio: str = "2025-01-01") -> list[dict]:
    """Itens homologados a partir de `inicio`, um por vencedor."""
    try:
        z = zipfile.ZipFile(io.BytesIO(conteudo))
    except zipfile.BadZipFile as e:
        raise ErroFonte("TCE-RS LicitaCon: arquivo não é ZIP") from e
    nomes = set(z.namelist())
    for n in ("item.csv", "item_prop.csv", "licitacao.csv", "pessoas.csv"):
        if n not in nomes:
            raise ErroFonte(f"TCE-RS LicitaCon: pacote sem {n} (o formato mudou?)")

    cab, linhas = _tabela(z, "licitacao.csv")
    ix = {c: i for i, c in enumerate(cab)}
    lics = {}
    for r in linhas:
        if len(r) < len(cab):
            continue
        data = (r[ix["DT_HOMOLOGACAO"]] or r[ix["DT_ADJUDICACAO"]] or "")[:10]
        if data < inicio:
            continue
        chave = (r[ix["CD_ORGAO"]], r[ix["NR_LICITACAO"]], r[ix["ANO_LICITACAO"]], r[ix["CD_TIPO_MODALIDADE"]])
        lics[chave] = {"orgao": r[ix["NM_ORGAO"]].strip(), "processo": r[ix["NR_PROCESSO"]],
                       "modalidade": r[ix["CD_TIPO_MODALIDADE"]], "data": data,
                       "objeto": r[ix["DS_OBJETO"]].strip()}
    if not lics:
        return []

    cab, linhas = _tabela(z, "pessoas.csv")
    ix = {c: i for i, c in enumerate(cab)}
    nomes_p = {r[ix["NR_DOCUMENTO"]]: r[ix["NM_PESSOA"]].strip() for r in linhas if len(r) > ix["NM_PESSOA"]}

    cab, linhas = _tabela(z, "item_prop.csv")
    ix = {c: i for i, c in enumerate(cab)}
    vencedores: dict[tuple, list] = {}
    for r in linhas:
        if len(r) < len(cab):
            continue
        k = (r[ix["CD_ORGAO"]], r[ix["NR_LICITACAO"]], r[ix["ANO_LICITACAO"]], r[ix["CD_TIPO_MODALIDADE"]],
             r[ix["NR_LOTE"]], r[ix["NR_ITEM"]])
        if k[:4] in lics:
            vencedores.setdefault(k, []).append((r[ix["TP_DOCUMENTO"]], r[ix["NR_DOCUMENTO"]], _f(r[ix["VL_UNITARIO"]]),
                                                 _f(r[ix["VL_TOTAL_ITEM"]])))

    cab, linhas = _tabela(z, "item.csv")
    pos = {}
    for i, c in enumerate(cab):
        pos.setdefault(c, i)          # cabeçalho repete TP_DOCUMENTO/NR_DOCUMENTO: vale a 1ª
    out = []
    for r in linhas:
        if len(r) < pos["VL_TOTAL_HOMOLOGADO"] + 1:
            continue
        k4 = (r[pos["CD_ORGAO"]], r[pos["NR_LICITACAO"]], r[pos["ANO_LICITACAO"]], r[pos["CD_TIPO_MODALIDADE"]])
        lic = lics.get(k4)
        unit_hom = _f(r[pos["VL_UNITARIO_HOMOLOGADO"]])
        if lic is None or unit_hom <= 0:
            continue
        k6 = k4 + (r[pos["NR_LOTE"]], r[pos["NR_ITEM"]])
        venc = vencedores.get(k6) or [("", "", unit_hom, _f(r[pos["VL_TOTAL_HOMOLOGADO"]]))]
        for tp, doc, unit, total in venc:
            cnpj = cnpj14(doc) if tp == "J" else ""          # CPF não é guardado
            out.append({
                "chave_rs": "|".join(k6) + f"|{doc if tp == 'J' else ''}",
                "orgao": lic["orgao"], "processo": lic["processo"], "modalidade": lic["modalidade"],
                "numero_licitacao": f"{k4[1]}/{k4[2]} {k4[3]}", "data": lic["data"], "objeto": lic["objeto"],
                "descricao": " ".join(r[pos["DS_ITEM"]].split()), "unidade_medida": r[pos["SG_UNIDADE_MEDIDA"]],
                "quantidade": _f(r[pos["QT_ITENS"]]), "valor_unit_estimado": _f(r[pos["VL_UNITARIO_ESTIMADO"]]),
                "valor_unit_homologado": unit or unit_hom,
                "valor_total_homologado": total or _f(r[pos["VL_TOTAL_HOMOLOGADO"]]),
                "fornecedor_cnpj": cnpj, "fornecedor_nome": nomes_p.get(doc, "") if cnpj else "",
            })
    return out


def item_rs(x: dict) -> dict:
    chave = hashlib.sha1(x["chave_rs"].encode("utf-8")).hexdigest()[:20]
    forn = x.get("fornecedor_cnpj") or ""
    return {
        "uf": "RS", "fonte": "tce_rs_licitacon", "chave": f"rs{chave}",
        "orgao": x["orgao"], "orgao_cnpj": "", "processo": x["processo"],
        "numero_licitacao": x["numero_licitacao"],
        "modalidade": MODALIDADES.get(x["modalidade"], x["modalidade"]), "registro_preco": 0,
        "numero_controle_pncp": "", "data": x["data"], "ano_mes": x["data"][:7], "ano_item": int(x["data"][:4]),
        "descricao": x["descricao"], "unidade_medida": x["unidade_medida"], "quantidade": x["quantidade"],
        "valor_unit_estimado": x["valor_unit_estimado"], "valor_unit_homologado": x["valor_unit_homologado"],
        "valor_total_homologado": x["valor_total_homologado"],
        "fornecedor_cnpj": forn, "fornecedor_raiz": forn[:8] if forn else "", "fornecedor_nome": x["fornecedor_nome"],
    }


def baixar(sessao, orgao: str, etag_anterior: str = ""):
    """(conteúdo ou None se não mudou, etag novo)."""
    cab = {"Accept": "application/zip"}
    if etag_anterior:
        cab["If-None-Match"] = etag_anterior
    try:
        r = sessao.get(URL.format(orgao=orgao), headers=cab, timeout=TIMEOUT)
    except Exception as e:  # noqa: BLE001
        raise ErroFonte(f"TCE-RS LicitaCon {orgao}: {type(e).__name__}") from e
    if r.status_code == 304:
        return None, etag_anterior
    if r.status_code != 200:
        raise ErroFonte(f"TCE-RS LicitaCon {orgao}: HTTP {r.status_code}")
    return r.content, r.headers.get("ETag", "")


def coletar(sessao, hoje: date | None = None, inicio: str = "2025-01-01", etags: dict | None = None, progresso=None):
    """(itens, relatórios por ano, etags novos, órgãos sem mudança)."""
    hoje = hoje or date.today()
    avisar = progresso or (lambda _t: None)
    etags = dict(etags or {})
    anos = list(range(int(inicio[:4]), hoje.year + 1))
    rels = {a: {"uf": "RS", "fonte": "tce_rs_licitacon", "ano": a, "completo": True, "lidos": 0,
                "declarados": 0, "gravados": 0, "detalhe": []} for a in anos}
    itens, sem_mudanca = [], []
    for orgao, nome in ORGAOS.items():
        avisar(f"{nome} · baixando")
        try:
            conteudo, etag = baixar(sessao, orgao, etags.get(orgao, ""))
            if conteudo is None:
                sem_mudanca.append(orgao)
                continue
            avisar(f"{nome} · lendo")
            brutos = ler_pacote(conteudo, inicio)
        except ErroFonte as e:
            logger.warning("%s", e)
            for r in rels.values():
                r["completo"] = False
                r["detalhe"].append(f"{nome}: {e}")
            continue
        etags[orgao] = etag
        for b in brutos:
            it = item_rs(b)
            rel = rels.get(it["ano_item"])
            if rel is None:
                continue
            rel["lidos"] += 1
            rel["declarados"] += 1
            itens.append(it)
        for r in rels.values():
            r["detalhe"].append(f"{nome}: {r['lidos']} itens homologados")
    return itens, list(rels.values()), etags, sem_mudanca
