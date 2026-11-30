"""Segunda sondagem — RS (dados.rs.gov.br) e RN (planilha de atas) — SÓ LEITURA (18/11/2026).

A 1ª sondagem dos portais (sondagem_portais_20261118_1334) achou:
  · RS: CKAN com "Despesa do Estado" mensal (CAGE, CSV em zip), "Contratos do
    Estado" (fornecimento de bens) e o conjunto da Secretaria da Saúde com
    Contratos, Remessas e ESTOQUE (federal e estadual), atualizados hoje;
  · RN: a planilha pública de atas de medicamentos exporta CSV (marca, CNPJ,
    fornecedor, valor unitário, ata, vigência).
Esta sondagem baixa cada arquivo UMA vez e mostra: tamanho, arquivos dentro do
zip, separador, colunas, 5 linhas de exemplo, total de linhas e quantas citam
medicamento. Não grava no dados.db e não guarda os arquivos (só amostras).

USO (no Windows, na pasta do sistema):
    python scripts\\medicoes\\sondar_rs_rn.py
Saída: scripts\\medicoes\\amostras\\sondagem_rs_rn_AAAAMMDD_HHMM.txt (+ .json)
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "scripts" / "medicoes" / "amostras"
RS = "https://dados.rs.gov.br/dataset"
ALVOS = {
    "RS SES Contratos": f"{RS}/22b9ae71-6d57-484f-806e-d0d3a973f50e/resource/837d7547-4cac-43fc-8dcc-b7a3c14c8727/download/contrato.csv",
    "RS SES Remessas": f"{RS}/22b9ae71-6d57-484f-806e-d0d3a973f50e/resource/5f658ac9-ff66-4623-93f2-2ffadde2b507/download/guias.csv",
    "RS SES Estoque estadual": f"{RS}/22b9ae71-6d57-484f-806e-d0d3a973f50e/resource/30086998-3f33-4eee-9ef2-6f5c0761a822/download/estoque_responsabilidade_aquisicao_estadual.zip",
    "RS SES Estoque federal": f"{RS}/22b9ae71-6d57-484f-806e-d0d3a973f50e/resource/ff07093b-ce3e-4eb2-b72d-b980ff191923/download/estoque_responsabilidade_aquisicao_federal.zip",
    "RS CAGE Contratos de fornecimento de bens": f"{RS}/a314aad3-3c89-483d-bafe-74fa5679b001/resource/72738b1a-e093-45b6-89df-b3f6f739a317/download/contratos-de-fornecimento-de-bens.zip",
    "RS CAGE Despesa 08/2026": f"{RS}/6d9e3f69-a795-4122-bca2-0924fbf7ede9/resource/748f3622-203c-4541-bf49-8144d893c1dd/download/despesas-do-estado-202608.zip",
    "RN atas de medicamentos (1ª aba)": "https://docs.google.com/spreadsheets/d/10iVItZa4gtNnYlb0uoXFD5MIae1REr2A/export?format=csv",
}
#: Abas da planilha do RN: a página da planilha lista os gid de cada aba.
RN_PAGINA = "https://docs.google.com/spreadsheets/d/10iVItZa4gtNnYlb0uoXFD5MIae1REr2A/htmlview"
LIMITE_MB = 400
MED = re.compile(r"MEDICAMENT|FARMAC|MG/ML|\bMG\b|COMPRIMID|AMPOLA|INJETAV|FRASCO", re.I)


def ler_texto(dados: bytes) -> str:
    for cod in ("utf-8-sig", "latin-1"):
        try:
            return dados.decode(cod)
        except UnicodeDecodeError:
            continue
    return dados.decode("latin-1", "ignore")


def analisar_csv(texto: str) -> dict:
    primeira = texto.split("\n", 1)[0]
    sep = max((";", ",", "\t", "|"), key=primeira.count)
    linhas = list(csv.reader(io.StringIO(texto), delimiter=sep))
    if not linhas:
        return {"separador": sep, "linhas": 0}
    cab = linhas[0]
    corpo = linhas[1:]
    med = [l for l in corpo if MED.search(" ".join(l))]
    return {"separador": sep, "colunas": cab, "linhas": len(corpo), "linhas_medicamento": len(med),
            "exemplos": corpo[:5], "exemplos_medicamento": med[:5]}


def baixar(s, url):
    t0 = time.time()
    r = s.get(url, timeout=300, stream=True)
    r.raise_for_status()
    buf = io.BytesIO()
    for parte in r.iter_content(1 << 20):
        buf.write(parte)
        if buf.tell() > LIMITE_MB * (1 << 20):
            raise RuntimeError(f"maior que {LIMITE_MB} MB — interrompido")
    return buf.getvalue(), time.time() - t0, r.headers.get("Content-Type", "")


def main() -> int:
    SAIDA.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M")
    s = requests.Session()
    s.headers["User-Agent"] = "GestaoAVista/1.0 (sondagem dados abertos)"
    linhas, bruto = [], {}

    def rel(t=""):
        print(t, flush=True)
        linhas.append(t)

    rel(f"Sondagem RS e RN — {datetime.now():%d/%m/%Y %H:%M}. Só leitura.")
    try:
        r = s.get(RN_PAGINA, timeout=60)
        gids = sorted(set(re.findall(r"gid[=:]\\?\"?(\d{3,})", r.text)))
        rel(f"RN: abas encontradas na página da planilha (gid): {', '.join(gids) or 'nenhuma'}")
        for g in gids[:8]:
            ALVOS[f"RN aba gid={g}"] = ("https://docs.google.com/spreadsheets/d/10iVItZa4gtNnYlb0uoXFD5MIae1REr2A/"
                                        f"export?format=csv&gid={g}")
    except Exception as e:  # noqa: BLE001
        rel(f"RN: página da planilha não abriu ({type(e).__name__})")

    for nome, url in ALVOS.items():
        rel("")
        rel("=" * 78)
        rel(nome)
        try:
            dados, dt, tipo = baixar(s, url)
        except Exception as e:  # noqa: BLE001
            rel(f"  FALHOU: {type(e).__name__}: {str(e)[:200]}")
            bruto[nome] = {"erro": str(e)[:300]}
            continue
        rel(f"  {len(dados) / (1 << 20):.1f} MB em {dt:.0f}s · {tipo[:40]}")
        arquivos = {}
        if dados[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(dados)) as z:
                for info in z.infolist()[:6]:
                    rel(f"  no zip: {info.filename} ({info.file_size / (1 << 20):.1f} MB)")
                    if info.filename.lower().endswith((".csv", ".txt")):
                        arquivos[info.filename] = ler_texto(z.read(info))
        else:
            arquivos[url.rsplit("/", 1)[-1][:60]] = ler_texto(dados)
        bruto[nome] = {}
        for arq, texto in arquivos.items():
            a = analisar_csv(texto)
            bruto[nome][arq] = a
            rel(f"  {arq}: separador '{a['separador']}', {a['linhas']} linhas, "
                f"{a.get('linhas_medicamento', 0)} citam medicamento")
            rel(f"  colunas: {a.get('colunas')}")
            for ex in (a.get("exemplos_medicamento") or a.get("exemplos") or [])[:3]:
                rel(f"    · {' | '.join(c.strip()[:40] for c in ex)[:400]}")
    txt = SAIDA / f"sondagem_rs_rn_{carimbo}.txt"
    txt.write_text("\n".join(linhas), encoding="utf-8")
    (SAIDA / f"sondagem_rs_rn_{carimbo}.json").write_text(json.dumps(bruto, ensure_ascii=False, indent=1),
                                                           encoding="utf-8")
    rel(f"\nRelatório: {txt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
