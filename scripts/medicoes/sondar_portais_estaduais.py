"""Sondagem dos portais de dados dos 16 estados sem leitor — SÓ LEITURA (18/11/2026).

POR QUE EXISTE
--------------
Decisão do Luiz (18/11/2026): toda fonte deve cobrir as 27 UFs. Os portais
estaduais de despesa (quem vendeu à Saúde, quanto, qual produto) só têm
leitor em 11 estados. O inventário (claude/inventario_portais_estaduais.md,
27/10 e 03/11/2026) testou os outros 16 a partir da nuvem — vários "não
responderam". Este script testa de novo A PARTIR DO WINDOWS DO LUIZ, que
alcança os sites do governo, e procura conjuntos de dados de despesa,
empenho, pagamento, contrato e ata em cada portal CKAN conhecido.

O QUE NÃO FAZ: não grava no dados.db, não altera nada, não baixa arquivo
grande (só a lista de conjuntos e o cabeçalho dos recursos).

USO (no Windows, na pasta do sistema):
    python scripts\\medicoes\\sondar_portais_estaduais.py
Saída: scripts\\medicoes\\amostras\\sondagem_portais_AAAAMMDD_HHMM.txt (+ .json)
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "scripts" / "medicoes" / "amostras"

#: Endereços candidatos de portal CKAN por UF. Vários são palpites (padrão
#: dados.<uf>.gov.br): o relatório diz qual respondeu — não respondeu ≠ não existe.
CKAN = {
    "SP": ["https://dados.sp.gov.br", "https://www.dadosabertos.sp.gov.br"],
    "RS": ["https://dados.rs.gov.br"],
    "DF": ["https://dados.df.gov.br"],
    "PR": ["https://dados.pr.gov.br", "https://www.dadosabertos.pr.gov.br"],
    "MS": ["https://dados.ms.gov.br"],
    "AM": ["https://dados.am.gov.br"],
    "PA": ["https://dados.pa.gov.br"],
    "MT": ["https://dados.mt.gov.br"],
    "AC": ["https://dados.ac.gov.br"],
    "RO": ["https://dados.ro.gov.br"],
    "SE": ["https://dados.se.gov.br"],
    "AL": ["https://dados.al.gov.br"],
    "TO": ["https://dados.to.gov.br"],
    "AP": ["https://dados.ap.gov.br"],
    "RR": ["https://dados.rr.gov.br"],
    "RN": ["https://dados.rn.gov.br"],
}
TERMOS = ["despesa", "empenho", "pagamento", "credor", "contrato", "ata registro preco", "licitacao"]

#: Fontes específicas já localizadas no inventário, que valem um teste direto.
PONTUAIS = {
    "RN atas (planilha Google, medicamentos)":
        "https://docs.google.com/spreadsheets/d/10iVItZa4gtNnYlb0uoXFD5MIae1REr2A/export?format=csv",
    "SE ComprasNet atas": "https://sistema.comprasnet.se.gov.br/v2/atasrp.aspx",
    "SP BEC (portal)": "https://www.bec.sp.gov.br/",
    "AL transparência API (utilizações de ARP)": "https://transparencia.al.gov.br/licitacao/json-utilizacoes-arp/",
}


def get(s, url, **kw):
    t0 = time.time()
    try:
        r = s.get(url, timeout=40, **kw)
        return r, (time.time() - t0), ""
    except Exception as e:  # noqa: BLE001
        return None, (time.time() - t0), f"{type(e).__name__}: {str(e)[:150]}"


def sondar_ckan(s, base):
    r, dt, erro = get(s, f"{base}/api/3/action/status_show")
    out = {"base": base, "responde": False, "ckan": False, "ms": round(dt * 1000), "erro": erro, "conjuntos": {}}
    if r is None:
        return out
    out["responde"] = True
    out["http"] = r.status_code
    try:
        out["ckan"] = bool(r.json().get("success"))
    except ValueError:
        out["ckan"] = False
    if not out["ckan"]:
        return out
    for termo in TERMOS:
        r, _dt, erro = get(s, f"{base}/api/3/action/package_search", params={"q": termo, "rows": 15})
        if r is None or r.status_code != 200:
            out["conjuntos"][termo] = {"erro": erro or f"HTTP {r.status_code}"}
            continue
        try:
            res = r.json()["result"]
        except (ValueError, KeyError):
            out["conjuntos"][termo] = {"erro": "resposta inesperada"}
            continue
        achados = []
        for p in res.get("results", []):
            recursos = [{"nome": (x.get("name") or "")[:80], "formato": x.get("format") or "",
                         "url": x.get("url") or "", "modificado": (x.get("last_modified") or x.get("created") or "")[:10]}
                        for x in (p.get("resources") or [])][:8]
            achados.append({"titulo": p.get("title") or p.get("name"),
                            "organizacao": (p.get("organization") or {}).get("title") or "",
                            "modificado": (p.get("metadata_modified") or "")[:10], "recursos": recursos})
        out["conjuntos"][termo] = {"total": res.get("count", 0), "itens": achados}
    return out


def main() -> int:
    SAIDA.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M")
    s = requests.Session()
    s.headers["User-Agent"] = "GestaoAVista/1.0 (sondagem dados abertos)"
    linhas, bruto = [], {"ckan": {}, "pontuais": {}}

    def rel(t=""):
        print(t, flush=True)
        linhas.append(t)

    rel(f"Sondagem dos portais estaduais — {datetime.now():%d/%m/%Y %H:%M}. Só leitura.")
    rel("=" * 78)
    for uf, bases in CKAN.items():
        for base in bases:
            r = sondar_ckan(s, base)
            bruto["ckan"].setdefault(uf, []).append(r)
            if not r["responde"]:
                rel(f"{uf}  {base}: NÃO RESPONDEU ({r['erro']})")
                continue
            if not r["ckan"]:
                rel(f"{uf}  {base}: responde (HTTP {r.get('http')}), mas não é CKAN")
                continue
            rel(f"{uf}  {base}: CKAN ok")
            vistos = set()
            for termo, c in r["conjuntos"].items():
                if "erro" in c:
                    rel(f"      '{termo}': {c['erro']}")
                    continue
                novos = [x for x in c["itens"] if x["titulo"] not in vistos]
                rel(f"      '{termo}': {c['total']} conjuntos")
                for x in novos[:6]:
                    vistos.add(x["titulo"])
                    fmts = sorted({rc["formato"] for rc in x["recursos"] if rc["formato"]})
                    rel(f"         - {x['titulo'][:70]} | {x['organizacao'][:30]} | mod. {x['modificado']} | {','.join(fmts)}")
    rel("")
    rel("Fontes pontuais")
    rel("-" * 78)
    for nome, url in PONTUAIS.items():
        r, dt, erro = get(s, url, stream=True)
        if r is None:
            rel(f"  {nome}: NÃO RESPONDEU ({erro})")
            bruto["pontuais"][nome] = {"erro": erro}
            continue
        amostra = ""
        try:
            amostra = next(r.iter_content(600), b"").decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            pass
        r.close()
        rel(f"  {nome}: HTTP {r.status_code} em {dt:.1f}s · {r.headers.get('Content-Type', '')[:40]}")
        rel("     " + " ".join(amostra.split())[:220])
        bruto["pontuais"][nome] = {"http": r.status_code, "tipo": r.headers.get("Content-Type", ""),
                                   "amostra": amostra[:600]}
    txt = SAIDA / f"sondagem_portais_{carimbo}.txt"
    txt.write_text("\n".join(linhas), encoding="utf-8")
    (SAIDA / f"sondagem_portais_{carimbo}.json").write_text(json.dumps(bruto, ensure_ascii=False, indent=1),
                                                             encoding="utf-8")
    rel(f"\nRelatório: {txt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
