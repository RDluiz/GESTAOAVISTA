"""Sondagem da API do Portal da Transparência federal — SÓ LEITURA (18/11/2026).

POR QUE EXISTE
--------------
O RESERVA_WEB não tem nenhuma fonte de "quem vendeu, o quê e a que preço" para
os clientes FEDERAIS e MILITARES (Ministério da Saúde, EBSERH, Exército,
Marinha, Aeronáutica). A pesquisa de fontes apontou a API do Portal da
Transparência, mas ninguém a testou de verdade. Este script responde, com
respostas reais, antes de construirmos qualquer coisa:
  1. quais códigos de órgão usar;
  2. quantos contratos de 2025+ cada órgão tem e quantos são de medicamento;
  3. se os ITENS do contrato trazem o nome do medicamento, a dose, a
     quantidade e o valor unitário;
  4. quanto da descrição a nossa régua de molécula reconhece;
  5. quanto custa (requisições e segundos) cobrir um órgão.

O QUE NÃO FAZ
-------------
Não grava no dados.db (lê só a carteira de moléculas, em modo somente
leitura), não altera nada do sistema e não é importado por ele.
A chave é lida do .env (TRANSPARENCIA_CHAVE) e NUNCA vai para o relatório.

USO (no Windows, na pasta do sistema)
    python scripts\\medicoes\\sondar_transparencia.py
    python scripts\\medicoes\\sondar_transparencia.py --paginas 10   # mais rápido
Saída: scripts\\medicoes\\amostras\\sondagem_transparencia_AAAAMMDD_HHMM.txt
       (+ um .json com as respostas cruas dos itens, sem a chave)

API: https://api.portaldatransparencia.gov.br/api-de-dados — cabeçalho
`chave-api-dados`. Limite oficial: 400 req/min (6h–23h59), 700 (0h–5h59).
Este script fica em ~240 req/min.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import date, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from services import molecula_norm as M  # noqa: E402  (régua única de molécula — só leitura)

BASE = "https://api.portaldatransparencia.gov.br/api-de-dados"
INTERVALO = 0.25            # ~240 req/min, abaixo do limite de 400
DESDE = "01/01/2025"        # regra do Luiz: dado externo só a partir de 2025

#: Órgãos que já sabemos procurar. Os códigos são CONFIRMADOS na etapa 1 pela
#: própria API (/orgaos-siafi?codigo=); código que não existir é relatado.
ORGAOS_ALVO = {
    "36000": "Ministério da Saúde",
    "36901": "Fundo Nacional de Saúde",
    "26443": "EBSERH",
    "52121": "Comando do Exército",
    "52131": "Comando da Marinha",
    "52111": "Comando da Aeronáutica",
}
#: Termos para descobrir outros códigos (hospitais, institutos, fundos).
TERMOS_DESCOBERTA = ["EBSERH", "HOSPITAL", "SAUDE", "EXERCITO", "MARINHA",
                     "AERONAUTICA", "INSTITUTO NACIONAL DE CANCER"]

PALAVRAS_MEDICAMENTO = ("MEDICAMENT", "FARMAC", "QUIMIOTER", "ONCOLOG", "ANTINEOPL",
                        "IMUNOBIOL", "BIOLOGIC", "INJETAVEL", "COMPRIMIDO",
                        "AMPOLA", "FRASCO-AMPOLA", "FRASCO AMPOLA", " MG ", "MG/ML")


# ── infraestrutura ───────────────────────────────────────────────────────────

def ler_chave() -> str:
    """TRANSPARENCIA_CHAVE do ambiente ou do .env da pasta do sistema."""
    chave = os.environ.get("TRANSPARENCIA_CHAVE", "").strip()
    if chave:
        return chave
    env = RAIZ / ".env"
    if env.is_file():
        for linha in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            linha = linha.strip()
            if linha.startswith("TRANSPARENCIA_CHAVE="):
                return linha.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


class Cliente:
    """GET com ritmo, nova tentativa em 429/5xx e contabilidade. Nunca expõe a chave."""

    def __init__(self, sessao, chave: str, intervalo: float = INTERVALO):
        self.s = sessao
        self.headers = {"chave-api-dados": chave, "Accept": "application/json"}
        self.intervalo = intervalo
        self.requisicoes = 0
        self.erros: list[str] = []
        self._ultima = 0.0

    def get(self, caminho: str, **params):
        """(status, json|None, ms). Status 0 = falha de rede."""
        url = f"{BASE}{caminho}"
        for tentativa in range(3):
            espera = self.intervalo - (time.time() - self._ultima)
            if espera > 0:
                time.sleep(espera)
            self._ultima = time.time()
            t0 = time.time()
            try:
                r = self.s.get(url, params=params, headers=self.headers, timeout=60)
                self.requisicoes += 1
                ms = (time.time() - t0) * 1000
                if r.status_code in (429, 500, 502, 503, 504) and tentativa < 2:
                    time.sleep(5 * (tentativa + 1))
                    continue
                if r.status_code != 200:
                    self.erros.append(f"{caminho} {params} -> HTTP {r.status_code}: {r.text[:200]}")
                    return r.status_code, None, ms
                try:
                    return 200, r.json(), ms
                except ValueError:
                    self.erros.append(f"{caminho} {params} -> resposta não é JSON: {r.text[:200]}")
                    return 200, None, ms
            except Exception as e:  # noqa: BLE001
                self.requisicoes += 1
                if tentativa < 2:
                    time.sleep(5 * (tentativa + 1))
                    continue
                self.erros.append(f"{caminho} {params} -> {type(e).__name__}: {str(e)[:200]}")
                return 0, None, (time.time() - t0) * 1000
        return 0, None, 0.0


class Relatorio:
    def __init__(self):
        self.linhas: list[str] = []

    def __call__(self, texto: str = ""):
        print(texto)
        self.linhas.append(texto)

    def secao(self, titulo: str):
        self("")
        self("=" * 78)
        self(titulo)
        self("=" * 78)


# ── régua de molécula (a do sistema, só leitura) ─────────────────────────────

def carteira_de_moleculas() -> dict[str, str]:
    """{chave normalizada: nome} das moléculas da carteira (produtos
    prioritários + princípios ativos dos nossos contratos), em leitura."""
    banco = RAIZ / "dados.db"
    if not banco.is_file():
        return {}
    con = sqlite3.connect(f"file:{banco.as_posix()}?mode=ro", uri=True, timeout=30)
    nomes: set[str] = set()
    try:
        for sql in ("SELECT DISTINCT molecula FROM produtos_prioritarios",
                    "SELECT DISTINCT principio_ativo FROM contratos"):
            try:
                nomes |= {str(r[0]) for r in con.execute(sql) if r[0]}
            except sqlite3.Error:
                pass
    finally:
        con.close()
    saida = {}
    for nome in nomes:
        for parte in re.split(r"\s*\+\s*|;|/", nome):
            base = M.norm(M.remover_sal(parte))
            if len(base) >= 5:
                saida[base] = parte.strip()
    return saida


def moleculas_no_texto(texto: str, carteira: dict[str, str]) -> list[str]:
    n = f" {M.norm(texto)} "
    return sorted({nome for base, nome in carteira.items() if f" {base} " in n or
                   (len(base) >= 8 and base in n)})


def parece_medicamento(texto: str, carteira: dict[str, str]) -> bool:
    n = f" {M.norm(texto)} "
    return any(p in n for p in PALAVRAS_MEDICAMENTO) or bool(moleculas_no_texto(texto, carteira))


def dinheiro(v) -> str:
    if v in (None, ""):
        return "—"
    try:
        x = float(str(v).replace("R$", "").replace(".", "").replace(",", ".")) \
            if isinstance(v, str) and "," in str(v) else float(v)
        return f"R$ {x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return str(v)


# ── etapas ───────────────────────────────────────────────────────────────────

def etapa_orgaos(cli: Cliente, rel: Relatorio) -> dict[str, str]:
    rel.secao("1. CÓDIGOS DE ÓRGÃO (confirmados na própria API /orgaos-siafi)")
    confirmados: dict[str, str] = {}
    for codigo, esperado in ORGAOS_ALVO.items():
        st, js, _ = cli.get("/orgaos-siafi", codigo=codigo, pagina=1)
        if st == 200 and js:
            desc = js[0].get("descricao", "")
            confirmados[codigo] = desc
            rel(f"  {codigo}  OK   {desc}   (esperado: {esperado})")
        else:
            rel(f"  {codigo}  ???  não confirmado (HTTP {st}, {len(js or [])} registro(s)) — esperado: {esperado}")
    rel("")
    rel("  Outros códigos achados por termo (para decidir se entram):")
    vistos = set(confirmados)
    for termo in TERMOS_DESCOBERTA:
        achados = []
        for pagina in range(1, 4):
            st, js, _ = cli.get("/orgaos-siafi", descricao=termo, pagina=pagina)
            if st != 200 or not js:
                break
            achados += js
        novos = [o for o in achados if o.get("codigo") not in vistos]
        rel(f"  [{termo}] {len(achados)} achado(s), {len(novos)} novo(s)")
        for o in novos[:15]:
            rel(f"      {o.get('codigo')}  {o.get('descricao')}")
            vistos.add(o.get("codigo"))
        if len(novos) > 15:
            rel(f"      … e mais {len(novos) - 15}")
    return confirmados


def etapa_contratos(cli: Cliente, rel: Relatorio, orgaos: dict[str, str], carteira, max_paginas: int):
    rel.secao(f"2. CONTRATOS COM VIGÊNCIA DESDE {DESDE} (até {max_paginas} páginas por órgão)")
    hoje = date.today().strftime("%d/%m/%Y")
    por_orgao: dict[str, list] = {}
    for codigo, nome in orgaos.items():
        t0, reqs0 = time.time(), cli.requisicoes
        todos, paginas, tam_pagina, cortou = [], 0, 0, False
        for pagina in range(1, max_paginas + 1):
            st, js, _ = cli.get("/contratos", codigoOrgao=codigo, dataInicial=DESDE,
                                dataFinal=hoje, pagina=pagina)
            if st != 200:
                rel(f"  {codigo} {nome}: página {pagina} falhou (HTTP {st}) — contagem PARCIAL")
                cortou = True
                break
            if not js:
                break
            paginas += 1
            tam_pagina = max(tam_pagina, len(js))
            todos += js
            if pagina == max_paginas:
                cortou = True
        med = [c for c in todos if parece_medicamento(
            f"{c.get('objeto', '')} {(c.get('compra') or {}).get('objeto', '')}", carteira)]
        por_orgao[codigo] = med
        ugs = {(c.get("unidadeGestora") or {}).get("nome", "") for c in todos}
        rel(f"  {codigo} {nome}")
        rel(f"      contratos lidos: {len(todos)} em {paginas} página(s) de até {tam_pagina}"
            f"{'  ⚠ PARADO NO TETO DE PÁGINAS — há mais' if cortou else ''}")
        rel(f"      parecem medicamento: {len(med)}   |   unidades gestoras distintas: {len(ugs)}")
        rel(f"      custo: {cli.requisicoes - reqs0} requisições, {time.time() - t0:.0f}s")
        for c in med[:3]:
            ug = c.get("unidadeGestora") or {}
            f = c.get("fornecedor") or {}
            rel(f"      • {c.get('numero')} | {ug.get('nome', '')} | {f.get('nome', '')} "
                f"{f.get('cnpjFormatado', '')} | {dinheiro(c.get('valorFinalCompra'))}")
            rel(f"        objeto: {str(c.get('objeto', ''))[:160]}")
    return por_orgao


def etapa_itens(cli: Cliente, rel: Relatorio, orgaos, por_orgao, carteira, cru: list):
    rel.secao("3. ITENS DOS CONTRATOS DE MEDICAMENTO (/contratos/itens-contratados)")
    stats = {"itens": 0, "com_molecula": 0, "com_valor": 0, "com_qtd": 0, "moleculas": set()}
    for codigo, nome in orgaos.items():
        contratos = por_orgao.get(codigo) or []
        rel(f"  {codigo} {nome}: {len(contratos)} contrato(s) de medicamento; olhando até 3")
        for c in contratos[:3]:
            itens, pagina = [], 1
            while pagina <= 10:
                st, js, _ = cli.get("/contratos/itens-contratados", id=c.get("id"), pagina=pagina)
                if st != 200 or not js:
                    if st != 200:
                        rel(f"      contrato id {c.get('id')}: itens HTTP {st}")
                    break
                itens += js
                pagina += 1
            f = c.get("fornecedor") or {}
            ug = c.get("unidadeGestora") or {}
            ov = ug.get("orgaoVinculado") or {}
            rel(f"    ▸ contrato {c.get('numero')} (id {c.get('id')}) — {len(itens)} item(ns)")
            rel(f"      UG {ug.get('codigo', '')} {ug.get('nome', '')} | órgão {ov.get('nome', '')} CNPJ {ov.get('cnpj', '')}")
            rel(f"      fornecedor: {f.get('nome', '')} {f.get('cnpjFormatado', '')} | "
                f"assinatura {c.get('dataAssinatura', '')} | vigência até {c.get('dataFimVigencia', '')}")
            cru.append({"orgao": codigo, "contrato": {k: c.get(k) for k in (
                "id", "numero", "objeto", "dataAssinatura", "dataFimVigencia", "valorFinalCompra")},
                "fornecedor": {k: f.get(k) for k in ("nome", "cnpjFormatado")},
                "unidadeGestora": {"codigo": ug.get("codigo"), "nome": ug.get("nome"),
                                   "orgao_cnpj": ov.get("cnpj")},
                "itens": itens})
            for it in itens:
                desc = f"{it.get('descricao', '')} {it.get('descComplementarItemCompra', '') or ''}"
                mols = moleculas_no_texto(desc, carteira)
                stats["itens"] += 1
                stats["com_molecula"] += bool(mols)
                stats["com_valor"] += it.get("valor") not in (None, "", "0", 0)
                stats["com_qtd"] += bool(it.get("quantidade"))
                stats["moleculas"] |= set(mols)
            for it in itens[:6]:
                desc = f"{it.get('descricao', '')} | {it.get('descComplementarItemCompra', '') or ''}"
                mols = moleculas_no_texto(desc, carteira)
                rel(f"        item {it.get('numero')}: qtd {it.get('quantidade')} | valor {it.get('valor')} "
                    f"| molécula: {', '.join(mols) or '—'}")
                rel(f"          {desc[:220]}")
            if len(itens) > 6:
                rel(f"        … e mais {len(itens) - 6} item(ns)")
    return stats


def etapa_licitacao(cli: Cliente, rel: Relatorio, carteira, cru: list):
    """Bônus: /licitacoes/itens-licitados traz o VENCEDOR por item. Testa na EBSERH."""
    rel.secao("4. BÔNUS — VENCEDOR POR ITEM (/licitacoes + /licitacoes/itens-licitados, EBSERH)")
    hoje = date.today().strftime("%d/%m/%Y")
    st, js, _ = cli.get("/licitacoes", codigoOrgao="26443", dataInicial=DESDE, dataFinal=hoje, pagina=1)
    if st != 200 or not js:
        rel(f"  /licitacoes não respondeu como esperado (HTTP {st}, {len(js or [])} registro(s)).")
        rel("  (Os parâmetros de data desta rota podem ter outro nome — ver erros no fim.)")
        return
    rel(f"  {len(js)} licitação(ões) na 1ª página. Campos da licitação: {sorted(js[0].keys())}")
    med = [l for l in js if parece_medicamento(json.dumps(l, ensure_ascii=False), carteira)][:2]
    for l in med:
        st, itens, _ = cli.get("/licitacoes/itens-licitados", id=l.get("id"), pagina=1)
        rel(f"  ▸ licitação id {l.get('id')}: HTTP {st}, {len(itens or [])} item(ns)")
        for it in (itens or [])[:5]:
            rel(f"      {it.get('descricao', '')[:120]} | qtd {it.get('quantidade')} | valor {it.get('valor')} "
                f"| vencedor {it.get('nome', '')} {it.get('cpfCnpjVencedor', '')}")
        cru.append({"licitacao": l, "itens_licitados": itens})


# ── principal ────────────────────────────────────────────────────────────────

def main(argv=None, sessao=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--paginas", type=int, default=30, help="teto de páginas de contratos por órgão")
    args = ap.parse_args(argv)

    chave = ler_chave()
    if not chave:
        print("Chave não encontrada. Ponha no .env da pasta do sistema uma linha:\n"
              "  TRANSPARENCIA_CHAVE=sua_chave")
        return 1
    if sessao is None:
        import requests
        sessao = requests.Session()

    rel = Relatorio()
    cli = Cliente(sessao, chave)
    inicio = time.time()
    rel(f"Sondagem do Portal da Transparência federal — {datetime.now():%d/%m/%Y %H:%M}")
    rel(f"Período: contratos com vigência desde {DESDE}. Somente leitura.")

    carteira = carteira_de_moleculas()
    rel(f"Carteira de moléculas lida do dados.db (só leitura): {len(carteira)} nomes.")

    st, js, ms = cli.get("/orgaos-siafi", codigo="36000", pagina=1)
    if st in (401, 403):
        rel(f"\nA API recusou a chave (HTTP {st}). Confira o código recebido por e-mail.")
        rel(*cli.erros[-1:]) if cli.erros else None
        _salvar(rel, [])
        return 2
    if st == 0:
        rel("\nSem rede até api.portaldatransparencia.gov.br. Erro:")
        for e in cli.erros[-1:]:
            rel(f"  {e}")
        _salvar(rel, [])
        return 3

    cru: list = []
    orgaos = etapa_orgaos(cli, rel) or dict(ORGAOS_ALVO)
    por_orgao = etapa_contratos(cli, rel, orgaos, carteira, args.paginas)
    stats = etapa_itens(cli, rel, orgaos, por_orgao, carteira, cru)
    etapa_licitacao(cli, rel, carteira, cru)

    rel.secao("5. RESUMO")
    n = stats["itens"] or 1
    rel(f"  itens lidos: {stats['itens']}")
    rel(f"  com molécula da carteira reconhecida: {stats['com_molecula']} ({100 * stats['com_molecula'] / n:.0f}%)")
    rel(f"  com valor preenchido: {stats['com_valor']} ({100 * stats['com_valor'] / n:.0f}%)")
    rel(f"  com quantidade: {stats['com_qtd']} ({100 * stats['com_qtd'] / n:.0f}%)")
    rel(f"  moléculas da carteira vistas: {', '.join(sorted(stats['moleculas'])) or '—'}")
    rel(f"  requisições: {cli.requisicoes} em {time.time() - inicio:.0f}s")
    if cli.erros:
        rel(f"\n  ERROS ({len(cli.erros)}):")
        for e in cli.erros[:30]:
            rel(f"    {e}")
    _salvar(rel, cru)
    return 0


def _salvar(rel: Relatorio, cru: list) -> None:
    pasta = RAIZ / "scripts" / "medicoes" / "amostras"
    pasta.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M")
    txt = pasta / f"sondagem_transparencia_{carimbo}.txt"
    txt.write_text("\n".join(rel.linhas) + "\n", encoding="utf-8")
    if cru:
        (pasta / f"sondagem_transparencia_{carimbo}.json").write_text(
            json.dumps(cru, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nRelatório salvo em: {txt}")


if __name__ == "__main__":
    sys.exit(main())
