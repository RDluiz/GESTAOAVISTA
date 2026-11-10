"""Medição LEVE e read-only do JSON bruto do PCA (PNCP) e do catálogo Compras.

Não varre a população inteira: pega a 1ª página (até 500 itens) da 1ª unidade
de cada plano, mais as páginas dos itens do print. A população de itens de
medicina e a classe CATMAT vêm de `dp_pca_itens`, que já está no banco.

Não escreve no `dados.db`. Ritmo 1 req/s; retry só em 408/425/429/5xx com
Retry-After; 4xx não repete. JSON bruto só em memória; o relatório guarda
contagens e exemplos.

Uso:
    python scripts/medicoes/medir_pca_catalogo.py
    python scripts/medicoes/medir_pca_catalogo.py --sem-compras
"""
import argparse
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

import requests  # noqa: E402

from services.dados_publicos import pca  # noqa: E402
from services.dados_publicos.comum import norm  # noqa: E402

COMPRAS_BASE = "https://dadosabertos.compras.gov.br"
EP_PDM = "/modulo-material/3_consultarPdmMaterial"
EP_ITEM = "/modulo-material/4_consultarItemMaterial"
PAGE = 500


class SessaoLenta:
    RETRY = (408, 425, 429, 500, 502, 503, 504)

    def __init__(self, intervalo=1.0):
        self.s = requests.Session()
        self.s.headers.update({"Accept": "application/json",
                               "User-Agent": "GestaoAVista/1.0 (medicao dados abertos)"})
        self.intervalo = intervalo
        self.ultimo = 0.0
        self.chamadas = 0
        self.bytes = 0
        self.status = Counter()

    def get(self, url, params=None, timeout=60):
        ultima = None
        for tentativa in range(6):
            falta = self.intervalo - (time.monotonic() - self.ultimo)
            if falta > 0:
                time.sleep(falta)
            ultima = self.s.get(url, params=params, timeout=timeout)
            self.ultimo = time.monotonic()
            self.chamadas += 1
            self.bytes += len(ultima.content or b"")
            self.status[ultima.status_code] += 1
            if ultima.status_code in self.RETRY and tentativa < 5:
                ra = ultima.headers.get("Retry-After")
                try:
                    delay = float(ra) if ra else min(2 ** tentativa, 30)
                except (TypeError, ValueError):
                    delay = min(2 ** tentativa, 30)
                time.sleep(max(delay, self.intervalo))
                continue
            return ultima
        return ultima


def _eh_codigo_item(key: str) -> bool:
    k = key.lower()
    return ("codigo" in k and ("item" in k or "pdm" in k or "catalogo" in k)) or k in (
        "codigoitem", "codigopdm", "codigocatalogo")


def _pagina_itens(sessao, cnpj, ano, seq, pagina=1):
    url = f"{pca.BASE}/orgaos/{cnpj}/pca/{ano}/{seq}/itens"
    r = sessao.get(url, params={"pagina": pagina, "tamanhoPagina": PAGE})
    if r.status_code == 204:
        return []
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}")
    j = r.json()
    if isinstance(j, dict):
        j = j.get("data") or j.get("itens") or []
    return j or []


def medir_pncp(con, sessao):
    planos = con.execute(
        """SELECT p.ano, p.uf, p.cnpj, p.orgao, p.itens_lidos,
                  (SELECT u.sequencial FROM dp_pca_unidades u
                   WHERE u.cnpj=p.cnpj AND u.ano=p.ano ORDER BY u.sequencial LIMIT 1) seq
           FROM dp_pca_planos p WHERE p.existe=1 ORDER BY p.ano, p.uf, p.cnpj""").fetchall()
    por_plano = []
    chaves = Counter()
    nao_vazias = Counter()
    exemplos = {}
    total_amostra = 0
    com_codigo = 0
    com_classe = 0
    classes = Counter()
    erros = []
    termos = ["SILICONE", "ACO INOX", "LATEX", "LUVA", "RESINA ACR",
              "DOSAGEM: 850", "CLAVULANATO", "NIVOLUMABE", "EDARAVONA"]

    for ano, uf, cnpj, orgao, lidos, seq in planos:
        if seq is None:
            por_plano.append((ano, uf, cnpj, orgao, 0, 0, 0, 0, "sem unidade"))
            continue
        t0 = time.perf_counter()
        try:
            itens = _pagina_itens(sessao, cnpj, ano, seq, 1)
        except Exception as e:  # noqa: BLE001
            erros.append(f"{ano} {uf} {cnpj}: {e}")
            por_plano.append((ano, uf, cnpj, orgao, 0, 0, 0, 0, str(e)[:60]))
            continue
        n = com_cod = com_cls = 0
        for j in itens:
            n += 1
            for k, v in j.items():
                chaves[k] += 1
                if v not in (None, "", [], {}):
                    nao_vazias[k] += 1
            if any(_eh_codigo_item(x) and j.get(x) not in (None, "") for x in j):
                com_cod += 1
            cls = str(j.get("classificacaoSuperiorCodigo") or "").strip()
            if cls:
                com_cls += 1
                classes[cls] += 1
            d = norm(j.get("descricao") or "")
            for termo in termos:
                if termo not in exemplos and termo in d:
                    exemplos[termo] = json.dumps(j, ensure_ascii=False, sort_keys=True)
                    break
        total_amostra += n
        com_codigo += com_cod
        com_classe += com_cls
        por_plano.append((ano, uf, cnpj, orgao, n, com_cod, com_cls,
                          round(time.perf_counter() - t0, 1), ""))
        print(f"  {ano} {uf:2s} {orgao[:32]:32s} amostra={n:4d} cod_item={com_cod:4d} "
              f"classe={com_cls:4d}")

    # Páginas dos itens do print (localiza a unidade e a página pelo numeroItem)
    alvos = []
    for termo in termos:
        row = con.execute(
            """SELECT cnpj, ano, sequencial, numero_item FROM dp_pca_itens
               WHERE descricao LIKE ? LIMIT 1""", (f"%{termo}%",)).fetchone()
        if row:
            alvos.append((termo, *row))
    vistos = set()
    for termo, cnpj, ano, seq, num in alvos:
        if termo in exemplos:
            continue
        pagina = max(1, (int(num) - 1) // PAGE + 1)
        chave = (cnpj, ano, seq, pagina)
        if chave in vistos:
            # a página já foi lida; procura o item nela
            continue
        vistos.add(chave)
        try:
            itens = _pagina_itens(sessao, cnpj, ano, seq, pagina)
        except Exception as e:  # noqa: BLE001
            erros.append(f"print {termo}: {e}")
            continue
        for j in itens:
            if termo in norm(j.get("descricao") or ""):
                exemplos[termo] = json.dumps(j, ensure_ascii=False, sort_keys=True)
                break

    # População local (classe CATMAT que o órgão informou), por UF/plano
    local = con.execute(
        """SELECT uf, cnpj, ano, COUNT(*),
                  SUM(CASE WHEN COALESCE(classificacao_cod,'')<>'' THEN 1 ELSE 0 END)
           FROM dp_pca_itens GROUP BY uf, cnpj, ano ORDER BY ano, uf""").fetchall()
    return {"planos": por_plano, "total_amostra": total_amostra,
            "com_codigo_item": com_codigo, "com_classe": com_classe,
            "classes": classes, "chaves": chaves, "nao_vazias": nao_vazias,
            "exemplos": exemplos, "local": local, "erros": erros}


def _json_resp(r):
    try:
        j = r.json()
    except ValueError:
        return None
    return j


def medir_compras(sessao, classes):
    out = {"swagger": "", "classes": sorted(c for c in classes if str(c).isdigit()),
           "pdm": {}, "itens_6505": {}, "exemplos": [], "erros": []}
    for path in ("/v3/api-docs", "/v2/api-docs", "/swagger-ui/index.html"):
        try:
            r = sessao.get(COMPRAS_BASE + path)
            if r.status_code == 200:
                out["swagger"] = path
                j = _json_resp(r)
                if j:
                    out["paths"] = sorted(p for p in (j.get("paths") or {})
                                          if "modulo-material" in p or "pesquisa-preco" in p)[:30]
                break
        except Exception as e:  # noqa: BLE001
            out["erros"].append(f"swagger {path}: {e}")
    for cls in out["classes"]:
        try:
            r = sessao.get(COMPRAS_BASE + EP_PDM, params={
                "codigoClasse": cls, "pagina": 1, "tamanhoPagina": PAGE})
            j = _json_resp(r)
            lote = (j or {}).get("resultado") or []
            out["pdm"][cls] = {"status": r.status_code, "total": (j or {}).get("totalRegistros"),
                               "pagina": len(lote), "exemplos": lote[:1]}
            if str(cls) == "6505":
                out["exemplos"].extend(lote[:3])
        except Exception as e:  # noqa: BLE001
            out["erros"].append(f"PDM {cls}: {e}")
    try:
        r = sessao.get(COMPRAS_BASE + EP_ITEM, params={
            "codigoClasse": 6505, "pagina": 1, "tamanhoPagina": PAGE})
        j = _json_resp(r)
        lote = (j or {}).get("resultado") or []
        out["itens_6505"] = {"status": r.status_code, "total": (j or {}).get("totalRegistros"),
                             "pagina": len(lote), "exemplos": lote[:3]}
    except Exception as e:  # noqa: BLE001
        out["erros"].append(f"itens 6505: {e}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--sem-compras", action="store_true")
    ap.add_argument("--saida", default="docs/historico/MEDICAO_PCA_CATALOGO_2026.md")
    a = ap.parse_args(argv)

    con = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
    sessao = SessaoLenta(1.0)
    t0 = time.perf_counter()
    print("PNCP — amostra do JSON bruto...")
    r = medir_pncp(con, sessao)
    t_pncp = time.perf_counter() - t0
    compras = None
    if not a.sem_compras:
        print("Compras.gov.br — catálogo das classes presentes...")
        compras = medir_compras(sessao, set(r["classes"]))
    con.close()

    linhas = ["# Medição leve — JSON bruto do PCA e catálogo Compras", "",
              f"Execução: {datetime.now().isoformat(timespec='seconds')} · PNCP {t_pncp:.1f}s · "
              f"{sessao.chamadas} chamadas · {sessao.bytes/1024/1024:.1f} MB · "
              f"HTTP {dict(sessao.status)}", "",
              "Amostra: 1ª página (até 500 itens) da 1ª unidade de cada plano; "
              "as páginas dos itens do print são buscadas pelo `numeroItem`.", "",
              "## PNCP — amostra por plano", "",
              "| Ano | UF | CNPJ | Órgão | Amostra | Itens cod_item/PDM | Com classe |",
              "|---|---|---|---|---:|---:|---:|"]
    for p in r["planos"]:
        linhas.append(f"| {p[0]} | {p[1]} | {p[2]} | {(p[3] or '')[:40]} | {p[4]} | "
                      f"{p[5]} | {p[6]} |")
    linhas += ["", f"Amostra total: **{r['total_amostra']}**; com código item/PDM: "
               f"**{r['com_codigo_item']}**; com classe: **{r['com_classe']}**.", "",
               "## População local (classe informada pelo órgão)", "",
               "| Ano | UF | CNPJ | Itens | Com classe |", "|---|---|---|---:|---:|"]
    for p in r["local"]:
        linhas.append(f"| {p[2]} | {p[0]} | {p[1]} | {p[3]} | {p[4]} |")
    linhas += ["", "### Chaves do JSON bruto (não vazias/total)", ""]
    for k, n in r["nao_vazias"].most_common():
        linhas.append(f"- `{k}`: {n}/{r['chaves'][k]}")
    linhas += ["", "### Exemplos crus", ""]
    for termo, ex in r["exemplos"].items():
        linhas += [f"**{termo}**", "```json", ex, "```", ""]
    if r["erros"]:
        linhas += ["### Erros PNCP", *[f"- {e}" for e in r["erros"]], ""]
    if compras:
        linhas += ["## Compras.gov.br", "",
                   f"Swagger: `{compras.get('swagger') or 'não localizado'}`; "
                   f"classes: {', '.join(compras['classes'])}.", ""]
        if compras.get("paths"):
            linhas += ["Endpoints vistos:", *[f"- `{p}`" for p in compras["paths"]], ""]
        for cls, d in compras["pdm"].items():
            linhas.append(f"- PDM {cls}: HTTP {d['status']}, total {d['total']}, "
                          f"{d['pagina']} nesta página; exemplo: "
                          f"{json.dumps(d['exemplos'][:1], ensure_ascii=False)[:600]}")
        it = compras.get("itens_6505") or {}
        linhas += ["", f"Itens 6505: HTTP {it.get('status')}, total {it.get('total')}, "
                   f"{it.get('pagina')} nesta página."]
        for ex in it.get("exemplos") or []:
            linhas += ["```json", json.dumps(ex, ensure_ascii=False, sort_keys=True)[:1500], "```"]
        if compras["erros"]:
            linhas += ["Erros Compras:", *[f"- {e}" for e in compras["erros"]]]
    linhas += ["", "## Resumo", "",
               f"- Chamadas: {sessao.chamadas}; bytes: {sessao.bytes/1024/1024:.1f} MB; "
               f"ritmo 1 req/s.", "- JSON bruto só em memória; nada gravado no dados.db.", ""]
    Path(a.saida).write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print(f"relatório: {Path(a.saida).resolve()}")
    print(f"PNCP amostra: {r['total_amostra']} itens, {r['com_codigo_item']} com cod_item/PDM, "
          f"{r['com_classe']} com classe; {sessao.chamadas} chamadas, "
          f"{sessao.bytes/1024/1024:.1f} MB")
    if compras:
        print("Compras PDM:", {c: d["total"] for c, d in compras["pdm"].items()},
              "| itens 6505:", (compras.get("itens_6505") or {}).get("total"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
