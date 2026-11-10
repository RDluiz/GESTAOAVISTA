"""Diagnóstico do cruzamento PCA × contratos, por plano carregado.

Lê o `dados.db` em MODO SOMENTE LEITURA, copia as tabelas de origem para um
banco temporário, reconstrói o cruzamento com o código atual e grava:

- `diagnostico_cobertura_planos.csv` — uma linha por plano/ano;
- `docs/historico/DIAGNOSTICO_COBERTURA_PLANOS.md` — tabela legível + planos ausentes.

NÃO cria vínculo nenhum. CNPJ publicador × signatário sem vínculo aparece na
coluna `candidatos_cnpj` para o Luiz aprovar na tela de Vínculos de Órgão.

Uso:
    python scripts/medicoes/diagnostico_cobertura_planos.py
    python scripts/medicoes/diagnostico_cobertura_planos.py --db dados.db --ano 2026
"""
import argparse
import csv
import json
import os
import sqlite3
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from scripts.medicoes.amostra_cobertura_pca import _copia  # noqa: E402

CAMPOS = [
    "ano", "uf", "cnpj", "orgao", "existe", "completo", "plano_status",
    "itens_lidos", "itens_medicamento",
    "valor_medicamento_plano", "valor_medicamento_analisado", "com_molecula",
    "sem_molecula", "exame_servico", "dispositivo", "valor_sem_molecula",
    "pct_sem_molecula", "maior_share", "n_descricoes", "detalhado", "agregado",
    "coberto", "coberto_apresentacao_diferente", "apresentacao_nao_conferida",
    "coberto_estado", "saldo_nao_conferido",
    "saldo_insuficiente", "vence_antes", "sem_contrato", "sem_contrato_apresentacao",
    "contratos_orgao_total", "contratos_orgao_ativos", "casados", "nao_casados",
    "risco_sem_plano", "risco_agregado", "risco_nao_coletado", "risco_incompleto",
    "motivo_principal", "candidatos_cnpj",
]


def _keys(conn, cnpj, ano, indice, cruzamento):
    itens = conn.execute(
        """SELECT i.descricao, i.categoria
           FROM dp_pca_itens i JOIN dp_pca_unidades u USING (cnpj, ano, sequencial)
           WHERE i.ano=? AND i.cnpj=? AND i.lido_em >= COALESCE(u.ultima_completa,'')""",
        (ano, cnpj)).fetchall()
    chaves = set()
    for desc, categoria in itens:
        if cruzamento.exame_ou_servico(desc, categoria or ""):
            continue
        achados = cruzamento._mols_no_texto(desc, indice)
        if achados and cruzamento._DISPOSITIVO.search(cruzamento.norm(desc)):
            continue
        chaves.update(achados.keys())
    return chaves


def _diagnostico(db, conn, ano_filtro, cruzamento):
    universo, indice = cruzamento._universo(conn)
    pares, ancoras = cruzamento._identidades_do_pca(conn)
    contratos = cruzamento._carregar_contratos(conn)
    linhas = []

    planos = conn.execute(
        """SELECT ano, cnpj, uf, orgao, existe, completo, itens_lidos, itens_medicamento,
                  valor_medicamento
           FROM dp_pca_planos ORDER BY ano, uf""").fetchall()
    for ano, cnpj, uf, orgao, existe, completo, lidos, med, valor_med in planos:
        if ano_filtro and int(ano) != ano_filtro:
            continue
        perfil = cruzamento._perfil_plano(conn, cnpj, ano, indice)
        if not existe:
            plano_status = "plano_nao_coletado"
        elif not completo:
            plano_status = "plano_incompleto"
        elif int(lidos or 0) <= 0:
            plano_status = "plano_nao_coletado"
        elif perfil["agregado"]:
            plano_status = "plano_agregado"
        else:
            plano_status = "detalhado"
        cobertura = Counter()
        for status, motivo, n in conn.execute(
                """SELECT status, motivo, COUNT(*) FROM dp_pca_cobertura
                   WHERE ano=? AND cnpj=? GROUP BY status, motivo""", (ano, cnpj)):
            cobertura[status] += n
            if status == "sem_contrato" and motivo == "apresentacao_diferente":
                cobertura["sem_contrato_apresentacao"] += n
        risco = Counter()
        for status, n in conn.execute(
                """SELECT status_risco, COUNT(*) FROM dp_pca_sem_plano
                   WHERE ano=? AND cnpj=? GROUP BY status_risco""", (ano, cnpj)):
            risco[status] += n

        ident = {c for c, nivel, _ in cruzamento._identidades(cnpj, pares, ancoras)}
        ident_sem_estado = {c for c, nivel, _ in cruzamento._identidades(cnpj, pares, ancoras)
                            if nivel != "estado"}
        do_orgao = [r for r in contratos if r["cnpj"] in ident]
        ativos = [r for r in do_orgao if r["vigencia_dt"] and r["vigencia_dt"] >= __import__("datetime").date.today()]
        chaves = _keys(conn, cnpj, ano, indice, cruzamento)
        candidatos = defaultdict(lambda: {"total": 0, "ativos": 0, "moleculas": set(),
                                          "orgao": "", "saldo": 0.0})
        for r in contratos:
            if r["cnpj"] in ident:
                continue
            if uf != "BR" and r["uf"] != uf:
                continue
            if not (set(r["keys"]) & chaves):
                continue
            c = candidatos[r["cnpj"]]
            c["total"] += 1
            c["orgao"] = r["orgao"]
            c["moleculas"] |= {universo[k]["display"] for k in r["keys"] if k in universo}
            c["saldo"] += r["saldo"]
            if r["vigencia_dt"] and r["vigencia_dt"] >= __import__("datetime").date.today():
                c["ativos"] += 1
        cand = [
            {"cnpj": k, "orgao": v["orgao"], "total": v["total"], "ativos": v["ativos"],
             "saldo": round(v["saldo"], 2), "moleculas": sorted(v["moleculas"])[:6]}
            for k, v in sorted(candidatos.items(), key=lambda kv: -kv[1]["total"])[:10]
        ]
        casados = sum(n for s, n in cobertura.items()
                      if s in ("coberto", "coberto_apresentacao_diferente",
                               "apresentacao_nao_conferida", "coberto_estado",
                               "saldo_nao_conferido", "saldo_insuficiente",
                               "vence_antes"))
        nao = cobertura.get("sem_contrato", 0)
        motivo = (plano_status if plano_status != "detalhado" else
                  ("sem_molecula" if perfil["com_molecula"] == 0 else "sem_contrato"))
        linhas.append({
            "ano": ano, "uf": uf, "cnpj": cnpj, "orgao": orgao, "existe": existe,
            "completo": completo, "plano_status": plano_status,
            "itens_lidos": lidos, "itens_medicamento": med,
            "valor_medicamento_plano": round(float(valor_med or 0), 2),
            "valor_medicamento_analisado": perfil["valor_medicamento"],
            "com_molecula": perfil["com_molecula"], "sem_molecula": perfil["sem_molecula"],
            "exame_servico": perfil["exame_servico"], "dispositivo": perfil["dispositivo"],
            "valor_sem_molecula": perfil["valor_sem_molecula"],
            "pct_sem_molecula": perfil["pct_sem_molecula"],
            "maior_share": perfil["maior_share"], "n_descricoes": perfil["n_descricoes"],
            "detalhado": perfil["detalhado"], "agregado": perfil["agregado"],
            "coberto": cobertura.get("coberto", 0),
            "coberto_apresentacao_diferente": cobertura.get("coberto_apresentacao_diferente", 0),
            "apresentacao_nao_conferida": cobertura.get("apresentacao_nao_conferida", 0),
            "coberto_estado": cobertura.get("coberto_estado", 0),
            "saldo_nao_conferido": cobertura.get("saldo_nao_conferido", 0),
            "saldo_insuficiente": cobertura.get("saldo_insuficiente", 0),
            "vence_antes": cobertura.get("vence_antes", 0),
            "sem_contrato": nao,
            "sem_contrato_apresentacao": cobertura.get("sem_contrato_apresentacao", 0),
            "contratos_orgao_total": len(do_orgao), "contratos_orgao_ativos": len(ativos),
            "casados": casados, "nao_casados": nao,
            "risco_sem_plano": risco.get("sem_plano_completo", 0),
            "risco_agregado": risco.get("plano_agregado", 0),
            "risco_nao_coletado": risco.get("plano_nao_coletado", 0),
            "risco_incompleto": risco.get("plano_incompleto", 0),
            "motivo_principal": motivo,
            "candidatos_cnpj": json.dumps(cand, ensure_ascii=False),
        })
    return linhas, contratos, pares, ancoras


def _planos_ausentes(conn, contratos, pares, ancoras, pca, ano):
    from datetime import date
    hoje = date.today()
    out = []
    for org in pca.ORGAOS:
        if not org.get("so_saude") or org["uf"] not in ("CE", "GO", "RJ"):
            continue
        tem = conn.execute("SELECT 1 FROM dp_pca_planos WHERE cnpj=? AND ano=? AND existe=1",
                           (org["cnpj"], ano)).fetchone()
        if tem:
            continue
        contratos_uf = [r for r in contratos if r["uf"] == org["uf"]]
        ativos = [r for r in contratos_uf if r["vigencia_dt"] and r["vigencia_dt"] >= hoje]
        signatarios = defaultdict(lambda: {"total": 0, "ativos": 0, "orgao": "", "saldo": 0.0})
        for r in contratos_uf:
            s = signatarios[r["cnpj"]]
            s["total"] += 1
            s["orgao"] = r["orgao"]
            s["saldo"] += r["saldo"]
            if r["vigencia_dt"] and r["vigencia_dt"] >= hoje:
                s["ativos"] += 1
        vinculos = conn.execute(
            """SELECT cnpj_alvo, tipo, valor, ancora_cnpj FROM orgao_vinculos
               WHERE status='aprovado' AND ativo=1 AND (ancora_cnpj=? OR cnpj_alvo=?)""",
            (org["cnpj"], org["cnpj"])).fetchall()
        out.append({
            "uf": org["uf"], "publicador": org["cnpj"], "sigla": org["sigla"],
            "contratos_total": len(contratos_uf), "contratos_ativos": len(ativos),
            "signatarios": [{"cnpj": k, **v} for k, v in sorted(
                signatarios.items(), key=lambda kv: -kv[1]["ativos"])[:15]],
            "vinculos": [{"cnpj_alvo": v[0], "tipo": v[1], "valor": v[2],
                          "ancora_cnpj": v[3]} for v in vinculos[:15]],
        })
    return out


def _markdown(linhas, ausentes):
    cab = ("| Ano | UF | Órgão | Status | Lidos | Med. | Com mol. | Exames | Disp. | "
           "% valor sem mol. | Agregado | Coberto | ~ outra | Vence | Sem contrato | "
           "Contratos órgão | CNPJs sem vínculo |")
    sep = "|" + "---|" * 17
    out = ["# Diagnóstico do cruzamento PCA × contratos", "",
           "Gerado por `scripts/medicoes/diagnostico_cobertura_planos.py` a partir de cópia somente leitura do banco.",
           "", cab, sep]
    for l in linhas:
        cand = json.loads(l["candidatos_cnpj"] or "[]")
        cand_txt = ", ".join(c["cnpj"] for c in cand[:5]) or "—"
        out.append(
            f"| {l['ano']} | {l['uf']} | {l['orgao'][:45]} | {l['plano_status']} | "
            f"{l['itens_lidos']} | "
            f"{l['itens_medicamento']} | {l['com_molecula']} | {l['exame_servico']} | "
            f"{l['dispositivo']} | {l['pct_sem_molecula']:.1%} | "
            f"{'sim' if l['agregado'] else 'não'} | {l['coberto']} | "
            f"{l['coberto_apresentacao_diferente']} | {l['vence_antes']} | "
            f"{l['sem_contrato']} | {l['contratos_orgao_total']}/{l['contratos_orgao_ativos']} | "
            f"{cand_txt} |")
    out += ["", "## Planos estaduais únicos ainda não coletados", ""]
    for a in ausentes:
        out.append(f"### {a['uf']} — {a['sigla']} ({a['publicador']})")
        out.append(f"- Contratos na UF: {a['contratos_total']} linhas, "
                   f"{a['contratos_ativos']} ativas.")
        out.append("- Signatários com mais contratos: " + "; ".join(
            f"{s['cnpj']} {s['orgao'][:35]} ({s['ativos']} ativos)" for s in a["signatarios"][:8]))
        out.append("- Vínculos aprovados: " + (", ".join(
            f"{v['cnpj_alvo']}→{v['ancora_cnpj']} ({v['tipo']} {v['valor']})"
            for v in a["vinculos"][:8]) or "nenhum"))
        out.append("")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    from datetime import date
    from services.dados_publicos import cruzamento, pca

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dados.db")
    ap.add_argument("--ano", type=int, default=date.today().year)
    # ADICIONADO em 10/11/2026 (Tarefa C2): saída padrão em scripts/medicoes/amostras/
    ap.add_argument("--csv", default="scripts/medicoes/amostras/diagnostico_cobertura_planos.csv")
    ap.add_argument("--md", default="docs/historico/DIAGNOSTICO_COBERTURA_PLANOS.md")
    a = ap.parse_args(argv)

    tmp = tempfile.mktemp(suffix=".db")
    try:
        print(f"copiando {a.db} (somente leitura) para {tmp}...")
        _copia(a.db, tmp)

        class DB:
            def get_connection(self):
                return sqlite3.connect(tmp)

        db = DB()
        r = cruzamento.reconstruir(db)
        print(f"build: {r['duracao_s']}s | {r['por_status']} | risco={r['risco']} "
              f"linhas={r['risco_linhas']}")
        conn = db.get_connection()
        linhas, contratos, pares, ancoras = _diagnostico(db, conn, a.ano, cruzamento)
        ausentes = _planos_ausentes(conn, contratos, pares, ancoras, pca, a.ano)
        conn.close()

        with open(a.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS, extrasaction="ignore")
            w.writeheader()
            for l in linhas:
                w.writerow(l)
        Path(a.md).write_text(_markdown(linhas, ausentes), encoding="utf-8")
        print(f"diagnóstico: {len(linhas)} planos em {os.path.abspath(a.csv)}")
        for l in linhas:
            print(f"  {l['ano']} {l['uf']:2s} com_mol={l['com_molecula']:4d} "
                  f"exames={l['exame_servico']:4d} sem_mol={l['sem_molecula']:4d} "
                  f"pct_sem={l['pct_sem_molecula']:.1%} agregado={l['agregado']} "
                  f"coberto={l['coberto']} vence={l['vence_antes']} "
                  f"sem_contrato={l['sem_contrato']} contratos={l['contratos_orgao_total']}/"
                  f"{l['contratos_orgao_ativos']}")
        return 0
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
