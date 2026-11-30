"""Medição ANTES de construir — download em lote do Compras.gov.br e consultas
incrementais do PNCP (23/11/2026). SÓ LEITURA no dados.db; não grava nada no banco.

Por que existe: a pesquisa de 23/11/2026 (doc do projeto
claude/coleta_nacional_outras_ferramentas_20261123.md) achou dois caminhos que
as ferramentas de mercado usam para cobrir o Brasil inteiro e que o RESERVA_WEB
ainda não usa:
  1) Repositório CSV do Compras.gov.br — itens e resultados (vencedor/preço) de
     TODAS as contratações da Lei 14.133 publicadas no PNCP, em arquivo diário.
  2) PNCP /api/consulta/v1/*/atualizacao — "o que mudou desde ontem".
A VM do Claude não alcança esses servidores; por isso este script roda aqui.

O que ele responde (cada item vira uma seção do relatório):
  A. O repositório está vivo? (data do arquivo diário mais recente)
  B. Arquivo diário de ITENS: tamanho, colunas, quantas linhas são medicamento
     (classe 6505), quais UFs e esferas aparecem (só federal ou estados também?)
  C. Arquivo diário de RESULTADOS: colunas, vencedor/preço, chave de ligação
  D. Quanto disso o banco já tem (pncp_cruzamentos por numero_controle_pncp)
  E. Tamanho dos arquivos anuais (só cabeçalho HTTP, não baixa)
  F. PNCP /atualizacao: contratações, atas e contratos de 1 dia — total e filtros

USO:  python scripts\\medicoes\\medir_fontes_lote_pncp.py
      (~2 a 5 min; baixa ~30-60 MB em fluxo, sem gravar os CSV em disco)
Saída: tela + logs\\medicao_fontes_lote_AAAAMMDD_HHMM.txt
"""
from __future__ import annotations

import csv
import io
import re
import sqlite3
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

REPO = "https://repositorio.dados.gov.br/seges/comprasgov"
PNCP_CONSULTA = "https://pncp.gov.br/api/consulta/v1"
CLASSE_MEDICAMENTO = "6505"
csv.field_size_limit(10_000_000)

saida: list[str] = []


def p(*a) -> None:
    linha = " ".join(str(x) for x in a)
    print(linha, flush=True)
    saida.append(linha)


def sessao():
    try:
        from services.dados_publicos.comum import nova_sessao
        return nova_sessao()
    except Exception:  # noqa: BLE001 — script de medição: cai no requests puro
        import requests
        return requests.Session()


def caminho_banco() -> Path:
    try:
        from database import caminho_banco_principal
        return Path(caminho_banco_principal())
    except Exception:  # noqa: BLE001
        return RAIZ / "dados.db"


def tam(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


# ── A. repositório vivo? ────────────────────────────────────────────────────
def listar_indice(s, url: str) -> list[tuple[str, str, str]]:
    """(nome, data, tamanho) de uma página 'Index of' do nginx."""
    r = s.get(url, timeout=60)
    r.raise_for_status()
    itens = []
    for m in re.finditer(r'href="([^"]+)">[^<]*</a>\s+(\d{2}-\w{3}-\d{4} \d{2}:\d{2})\s+(\S+)', r.text):
        if m.group(1) != "../":
            itens.append((m.group(1), m.group(2), m.group(3)))
    return itens


def dia_mais_recente(s) -> tuple[str | None, list]:
    raiz = listar_indice(s, f"{REPO}/diario/")
    p("Raiz /diario/:")
    for n, d, t in raiz:
        p(f"   {n:70s} {d}  {t}")
    anos = sorted(n.strip("/") for n, _, _ in raiz if re.fullmatch(r"\d{4}/", n))
    for ano in reversed(anos):
        meses = sorted(n.strip("/") for n, _, _ in listar_indice(s, f"{REPO}/diario/{ano}/") if re.fullmatch(r"\d{2}/", n))
        for mes in reversed(meses):
            dias = sorted(n.strip("/") for n, _, _ in listar_indice(s, f"{REPO}/diario/{ano}/{mes}/") if re.fullmatch(r"\d{2}/", n))
            if dias:
                pasta = f"{REPO}/diario/{ano}/{mes}/{dias[-1]}/"
                return pasta, listar_indice(s, pasta)
    return None, []


# ── B/C. ler um CSV em fluxo ────────────────────────────────────────────────
def abrir_csv(s, url: str):
    r = s.get(url, stream=True, timeout=300)
    r.raise_for_status()
    r.raw.decode_content = True
    bruto = io.BufferedReader(r.raw, buffer_size=1 << 20)
    amostra = bruto.peek(65536)[:65536]
    cod = "utf-8-sig"
    try:
        amostra.decode("utf-8")
    except UnicodeDecodeError:
        cod = "latin-1"
    primeira = amostra.split(b"\n", 1)[0].decode(cod, errors="replace")
    sep = ";" if primeira.count(";") > primeira.count(",") else ","
    texto = io.TextIOWrapper(bruto, encoding=cod, errors="replace", newline="")
    return r, csv.DictReader(texto, delimiter=sep), sep, cod


def achar(cab: list[str], *pedacos: str) -> str | None:
    """Primeira coluna cujo nome (minúsculo) contém TODOS os pedaços."""
    for c in cab:
        cl = c.lower()
        if all(x in cl for x in pedacos):
            return c
    return None


def medir_itens(s, url: str) -> set[str]:
    p(f"\nArquivo: {url}")
    t = time.time()
    r, leitor, sep, cod = abrir_csv(s, url)
    p(f"   HTTP {r.status_code}  tamanho declarado {tam(r.headers.get('Content-Length'))}  sep '{sep}'  cod {cod}")
    cab = leitor.fieldnames or []
    p(f"   {len(cab)} colunas: {', '.join(cab)}")
    c_classe = achar(cab, "codigo", "classe") or achar(cab, "classe")
    c_uf = achar(cab, "uf")
    c_esfera = achar(cab, "esfera")
    c_ctrl = achar(cab, "controle") or achar(cab, "numerocontrole")
    c_desc = achar(cab, "descricao")
    c_cnpj = achar(cab, "orgao", "cnpj") or achar(cab, "cnpj")
    p(f"   colunas reconhecidas: classe={c_classe} uf={c_uf} esfera={c_esfera} controle={c_ctrl} cnpj={c_cnpj}")
    total = med = 0
    ufs, esferas, ufs_med, esferas_med = Counter(), Counter(), Counter(), Counter()
    controles_med: set[str] = set()
    exemplos = []
    for linha in leitor:
        total += 1
        uf = (linha.get(c_uf) or "").strip() if c_uf else ""
        esf = (linha.get(c_esfera) or "").strip() if c_esfera else ""
        ufs[uf] += 1
        esferas[esf] += 1
        if c_classe and str(linha.get(c_classe) or "").strip().split(".")[0] == CLASSE_MEDICAMENTO:
            med += 1
            ufs_med[uf] += 1
            esferas_med[esf] += 1
            if c_ctrl and linha.get(c_ctrl):
                controles_med.add(linha[c_ctrl].strip())
            if len(exemplos) < 2:
                exemplos.append(linha)
    p(f"   linhas: {total}  | medicamento (classe {CLASSE_MEDICAMENTO}): {med}  ({time.time() - t:.0f}s)")
    p(f"   UFs (todas, {len(ufs)}): {dict(ufs.most_common(30))}")
    p(f"   esferas (todas): {dict(esferas.most_common())}")
    p(f"   UFs com medicamento ({len(ufs_med)}): {dict(ufs_med.most_common(30))}")
    p(f"   esferas com medicamento: {dict(esferas_med.most_common())}")
    p(f"   contratações distintas com medicamento: {len(controles_med)}")
    for i, ex in enumerate(exemplos, 1):
        p(f"   exemplo {i}: " + " | ".join(f"{k}={str(v)[:80]}" for k, v in ex.items() if v not in (None, "")))
    if c_desc is None:
        p("   ATENÇÃO: nenhuma coluna de descrição — casar molécula dependeria só do código CATMAT/PDM")
    return controles_med


def medir_resultados(s, url: str, controles_med: set[str]) -> set[str]:
    p(f"\nArquivo: {url}")
    t = time.time()
    r, leitor, sep, cod = abrir_csv(s, url)
    p(f"   HTTP {r.status_code}  tamanho declarado {tam(r.headers.get('Content-Length'))}  sep '{sep}'  cod {cod}")
    cab = leitor.fieldnames or []
    p(f"   {len(cab)} colunas: {', '.join(cab)}")
    c_ctrl = achar(cab, "controle")
    c_forn = achar(cab, "fornecedor", "ni") or achar(cab, "nifornecedor") or achar(cab, "fornecedor")
    c_preco = achar(cab, "valor", "unitario") or achar(cab, "unitario")
    p(f"   colunas reconhecidas: controle={c_ctrl} fornecedor={c_forn} preco={c_preco}")
    total = do_med = com_forn = com_preco = 0
    controles = set()
    exemplo = None
    for linha in leitor:
        total += 1
        ctrl = (linha.get(c_ctrl) or "").strip() if c_ctrl else ""
        if ctrl:
            controles.add(ctrl)
        if ctrl in controles_med:
            do_med += 1
            com_forn += bool((linha.get(c_forn) or "").strip()) if c_forn else 0
            com_preco += bool((linha.get(c_preco) or "").strip()) if c_preco else 0
            exemplo = exemplo or linha
    p(f"   linhas: {total}  | de contratações com medicamento no arquivo de itens do mesmo dia: {do_med} "
      f"(com fornecedor {com_forn}, com preço {com_preco})  ({time.time() - t:.0f}s)")
    if exemplo:
        p("   exemplo: " + " | ".join(f"{k}={str(v)[:80]}" for k, v in exemplo.items() if v not in (None, "")))
    p("   Obs.: resultado sai dias/semanas depois do edital; no mesmo dia a sobreposição é baixa por natureza.")
    return controles


# ── D. o que o banco já tem ─────────────────────────────────────────────────
def cruzar_banco(controles_med: set[str], controles_res: set[str]) -> None:
    db = caminho_banco()
    p(f"\nBanco (só leitura): {db}")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=30)
    try:
        def norm(x: str) -> str:
            return re.sub(r"\s+", "", x or "")
        nossos = {norm(r[0]) for r in con.execute(
            "SELECT DISTINCT numero_controle_pncp FROM pncp_cruzamentos WHERE COALESCE(numero_controle_pncp,'')<>''")}
        sem_forn = {norm(r[0]) for r in con.execute(
            "SELECT DISTINCT numero_controle_pncp FROM pncp_cruzamentos WHERE COALESCE(numero_controle_pncp,'')<>'' "
            "AND COALESCE(cnpj_fornecedor,'')=''")}
        n_linhas_sem = con.execute(
            "SELECT COUNT(*) FROM pncp_cruzamentos WHERE COALESCE(cnpj_fornecedor,'')=''").fetchone()[0]
        p(f"   pncp_cruzamentos: {len(nossos)} contratações distintas; {n_linhas_sem} linhas sem fornecedor "
          f"({len(sem_forn)} contratações)")
        med = {norm(x) for x in controles_med}
        res = {norm(x) for x in controles_res}
        p(f"   medicamento do arquivo diário que JÁ está no banco: {len(med & nossos)} de {len(med)}")
        p(f"   ... que NÃO está (cobertura nova potencial): {len(med - nossos)}")
        p(f"   contratações sem fornecedor no banco que ganharam resultado NESTE dia: {len(sem_forn & res)}")
        amostra = sorted(sem_forn)[:3]
        p(f"   formato do nº de controle no banco (amostra): {amostra}")
        p(f"   formato no arquivo (amostra): {sorted(res)[:3]}")
    finally:
        con.close()


# ── E. arquivos anuais: só o tamanho ────────────────────────────────────────
def tamanhos_anuais(s) -> None:
    for ano in ("2025", "2026"):
        for nome in ("VW_FT_PNCP_COMPRA_ITEM", "VW_DM_PNCP_ITEM_RESULTADO", "VW_FT_PNCP_COMPRA"):
            for url in (f"{REPO}/anual/{ano}/comprasGOV-anual-{nome}-{ano}.csv",):
                try:
                    r = s.head(url, timeout=60, allow_redirects=True)
                    p(f"   {url}  HTTP {r.status_code}  {tam(r.headers.get('Content-Length'))}  "
                      f"modificado {r.headers.get('Last-Modified', '?')}")
                except Exception as e:  # noqa: BLE001
                    p(f"   {url}  ERRO {e}")
    try:
        p("   Índice /anual/:")
        for n, d, t in listar_indice(s, f"{REPO}/anual/"):
            p(f"      {n:70s} {d}  {t}")
    except Exception as e:  # noqa: BLE001
        p(f"   índice /anual/ indisponível: {e}")


# ── F. PNCP /atualizacao ────────────────────────────────────────────────────
def pncp(s, caminho: str, params: dict) -> None:
    url = f"{PNCP_CONSULTA}/{caminho}"
    t = time.time()
    try:
        r = s.get(url, params=params, timeout=120)
    except Exception as e:  # noqa: BLE001
        p(f"   {caminho} {params} → ERRO {e}")
        return
    dur = time.time() - t
    if r.status_code != 200:
        p(f"   {caminho} {params} → HTTP {r.status_code} ({dur:.0f}s) {r.text[:200]!r}")
        return
    j = r.json()
    dados = j.get("data") or []
    p(f"   {caminho} {params} → total {j.get('totalRegistros')} em {j.get('totalPaginas')} pág. ({dur:.0f}s)")
    if dados:
        p(f"      campos: {', '.join(sorted(dados[0].keys()))}")


def medir_atualizacao(s) -> None:
    ontem = (date.today() - timedelta(days=1)).strftime("%Y%m%d")
    base = {"dataInicial": ontem, "dataFinal": ontem, "pagina": 1}
    # 6 = Pregão Eletrônico, 8 = Dispensa no PNCP (tabela de domínio /v1/modalidades)
    for mod in (6, 8):
        pncp(s, "contratacoes/atualizacao", {**base, "codigoModalidadeContratacao": mod, "tamanhoPagina": 50})
    pncp(s, "contratacoes/atualizacao", {**base, "codigoModalidadeContratacao": 6, "tamanhoPagina": 50, "uf": "PB"})
    pncp(s, "atas/atualizacao", {**base, "tamanhoPagina": 500})
    pncp(s, "contratos/atualizacao", {**base, "tamanhoPagina": 500})
    pncp(s, "contratos/atualizacao", {**base, "tamanhoPagina": 500, "cnpjOrgao": "08761140000194"})
    pncp(s, "pca/atualizacao", {"dataInicio": ontem, "dataFim": ontem, "pagina": 1, "tamanhoPagina": 500})


def secao(titulo: str, f, *a):
    p(f"\n{'=' * 78}\n{titulo}\n{'=' * 78}")
    try:
        return f(*a)
    except Exception as e:  # noqa: BLE001 — silêncio da fonte: registrar, não concluir "não existe"
        p(f"   FALHOU: {type(e).__name__}: {e}")
        return None


def main() -> None:
    p(f"Medição de fontes em lote — {datetime.now():%d/%m/%Y %H:%M}")
    s = sessao()
    s.headers.setdefault("User-Agent", "RESERVA_WEB-medicao/1.0")
    achado = secao("A. Repositório CSV do Compras.gov.br está vivo?", dia_mais_recente, s)
    pasta, arquivos = achado if achado else (None, [])
    if pasta:
        p(f"\nPasta diária mais recente: {pasta}")
        for n, d, t in arquivos:
            p(f"   {n:70s} {d}  {t}")
    url_itens = url_res = None
    for n, _, _ in arquivos:
        if "VW_FT_PNCP_COMPRA_ITEM" in n:
            url_itens = pasta + n
        elif "VW_DM_PNCP_ITEM_RESULTADO" in n:
            url_res = pasta + n
    url_itens = url_itens or f"{REPO}/diario/comprasGOV-diario-VW_FT_PNCP_COMPRA_ITEM-latest.csv"
    url_res = url_res or f"{REPO}/diario/comprasGOV-diario-VW_DM_PNCP_ITEM_RESULTADO-latest.csv"
    controles_med = secao("B. Itens do dia (todas as classes) — quanto é medicamento, de quais UFs/esferas",
                          medir_itens, s, url_itens) or set()
    controles_res = secao("C. Resultados do dia (vencedor e preço)", medir_resultados, s, url_res, controles_med) or set()
    secao("D. Quanto disso o banco já tem", cruzar_banco, controles_med, controles_res)
    secao("E. Tamanho dos arquivos anuais (não baixa)", tamanhos_anuais, s)
    secao("F. PNCP — consultas por data de atualização (ontem)", medir_atualizacao, s)
    pasta_logs = RAIZ / "logs"
    pasta_logs.mkdir(exist_ok=True)
    arq = pasta_logs / f"medicao_fontes_lote_{datetime.now():%Y%m%d_%H%M}.txt"
    arq.write_text("\n".join(saida) + "\n", encoding="utf-8", newline="\n")
    p(f"\nRelatório salvo em {arq}")


if __name__ == "__main__":
    main()
