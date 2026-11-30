"""Segunda sondagem do Portal da Transparência federal — SÓ LEITURA (18/11/2026).

A primeira (`sondar_transparencia.py`, relatório 20261118_1149) provou que a
API devolve fornecedor + item + quantidade + valor unitário para MS, EBSERH e
as três Forças. Esta responde o que falta ANTES de construir:

  A. VOLUME: quantos contratos com vigência desde 01/01/2025 cada órgão tem e
     quanto tempo leva para ler tudo.
  B. UF: o código da unidade gestora (UG) é a UASG — a UF sai da tabela
     `dp_uasg` que o sistema já tem. Quantos contratos caem nos 5 estados.
  C. ITENS dos contratos dos 5 estados (e uma amostra do resto), SEM
     duplicata (a API repete os itens na página 2) e classificados como
     medicamento PELO ITEM, não pelo objeto (o objeto pegou TI e reforma).
  D. SOBREPOSIÇÃO: o `numero` do item é o `idCompraItem` do Compras.gov —
     o mesmo id que o sistema já guarda em `dp_licitacao_itens` (chave
     `pp<id>-<raiz>`). Mede quanto é dado NOVO de verdade.
  E. VENCEDOR POR ITEM DA LICITAÇÃO (/licitacoes + /itens-licitados), com
     janela de 1 mês (limite da API).

Não grava no dados.db (lê em modo somente leitura) e não altera o sistema.
A chave vem do .env (TRANSPARENCIA_CHAVE) e nunca vai para o relatório.

USO (no Windows, na pasta do sistema):
    python scripts\\medicoes\\sondar_transparencia_2.py
    python scripts\\medicoes\\sondar_transparencia_2.py --paginas 100   # mais rápido, volume parcial
Leva ~10–15 min com o padrão. Saída em scripts\\medicoes\\amostras\\.
"""
from __future__ import annotations

import argparse
import calendar
import json
import random
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import sondar_transparencia as S  # noqa: E402  (cliente, chave, régua — da 1ª sondagem)
from services import molecula_norm as M  # noqa: E402

UFS_LUIZ = ("PB", "RN", "PI", "MA", "CE")
ORGAOS = {"36000": "Ministério da Saúde", "26443": "EBSERH", "52121": "Comando do Exército",
          "52131": "Comando da Marinha", "52111": "Comando da Aeronáutica"}
MESES_LICITACAO = [(2025, 3), (2025, 9), (2026, 10)]

#: Item é medicamento se casa molécula da carteira OU tem forma farmacêutica /
#: dose — e não tem palavra de serviço, obra, insumo de fábrica ou material.
FORMA = (" INJETAVEL", " COMPRIMIDO", " CAPSULA", " SOLUCAO", " SUSPENSAO", " PO LIOFILO",
         " LIOFILIZADO", " XAROPE", " POMADA", " CREME", " COLIRIO", " AMPOLA", " FRASCO AMPOLA",
         " MG/ML", " MG ", " UI ", " UI/ML", " MCG", " SERINGA PREENCHIDA", " ORAL ")
NAO_MED = ("SERVICO", "MANUTENCAO", "REFORMA", "INSTALACAO", "LOCACAO", "REAGENTE", "CURATIVO",
           "COBERTURA", "EXCIPIENTE", "ASPECTO FISICO", "FORMULA QUIMICA", "PECA", "EQUIPAMENTO",
           "GERENCIAMENTO", "USINAGEM", "CONSULTORIA", "LIMPEZA", "MATERIAL MEDICO", "LUVA", "SONDA",
           "CATETER", "AGULHA", "EQUIPO", "GAZE", "SERINGA DESCARTAVEL")


def item_e_medicamento(desc: str, carteira: dict) -> tuple[bool, list]:
    n = f" {M.norm(desc)} "
    mols = S.moleculas_no_texto(desc, carteira)
    if any(p in n for p in NAO_MED) and not mols:
        return False, mols
    return bool(mols) or any(f in n for f in FORMA), mols


def ler_banco():
    """UG→(uf, nome) de dp_uasg e o conjunto de idCompraItem já guardados."""
    banco = S.RAIZ / "dados.db"
    con = sqlite3.connect(f"file:{banco.as_posix()}?mode=ro", uri=True, timeout=30)
    try:
        ug = {str(c): (u or "", n or "") for c, u, n in con.execute("SELECT codigo, uf, nome FROM dp_uasg")}
        itens_ja, compras_ja = set(), set()
        for (chave,) in con.execute(
                "SELECT chave FROM dp_licitacao_itens WHERE fonte='comprasgov_preco' AND chave LIKE 'pp%'"):
            id_item = chave[2:].split("-", 1)[0]
            itens_ja.add(id_item)
            compras_ja.add(id_item[:17])
        return ug, itens_ja, compras_ja
    finally:
        con.close()


def ler_todos_contratos(cli, rel, codigo, nome, max_paginas):
    hoje = date.today().strftime("%d/%m/%Y")
    t0, req0 = time.time(), cli.requisicoes
    todos, completo = [], True
    for pagina in range(1, max_paginas + 1):
        st, js, _ = cli.get("/contratos", codigoOrgao=codigo, dataInicial=S.DESDE, dataFinal=hoje, pagina=pagina)
        if st != 200:
            rel(f"    ⚠ página {pagina} falhou (HTTP {st}) — volume PARCIAL")
            completo = False
            break
        if not js:
            break
        todos += js
        if pagina == max_paginas:
            completo = False
    vistos, unicos = set(), []
    for c in todos:
        if c.get("id") not in vistos:
            vistos.add(c.get("id"))
            unicos.append(c)
    rel(f"  {codigo} {nome}: {len(unicos)} contratos ({len(todos) - len(unicos)} repetidos descartados) "
        f"em {cli.requisicoes - req0} req / {time.time() - t0:.0f}s"
        f"{'' if completo else '  ⚠ NÃO terminou (teto de páginas ou falha)'}")
    return unicos, completo


def itens_do_contrato(cli, id_contrato):
    """Página 1 só: na 1ª sondagem a página 2 repetiu os mesmos itens. Dedup por número."""
    st, js, _ = cli.get("/contratos/itens-contratados", id=id_contrato, pagina=1)
    if st != 200 or not js:
        return st, []
    vistos, saida = set(), []
    for it in js:
        k = (it.get("numero"), it.get("descricao"))
        if k not in vistos:
            vistos.add(k)
            saida.append(it)
    return st, saida


def main(argv=None, sessao=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paginas", type=int, default=400, help="teto de páginas de contratos por órgão (15/pág)")
    ap.add_argument("--amostra", type=int, default=30, help="contratos fora dos 5 estados, por órgão, para medir sobreposição")
    args = ap.parse_args(argv)
    chave = S.ler_chave()
    if not chave:
        print("Chave não encontrada (TRANSPARENCIA_CHAVE no .env).")
        return 1
    if sessao is None:
        import requests
        sessao = requests.Session()
    rel, cli, inicio = S.Relatorio(), S.Cliente(sessao, chave), time.time()
    random.seed(20261118)
    rel(f"Segunda sondagem do Portal da Transparência — {datetime.now():%d/%m/%Y %H:%M}. Somente leitura.")
    carteira = S.carteira_de_moleculas()
    ug_map, itens_ja, compras_ja = ler_banco()
    rel(f"Do banco (só leitura): {len(carteira)} moléculas da carteira; {len(ug_map)} UASGs com UF; "
        f"{len(itens_ja)} itens do Compras.gov (Pesquisa de Preço) já guardados.")
    cru: dict = {"contratos_5ufs": [], "licitacoes": []}

    # A. volume
    rel.secao(f"A. VOLUME — contratos com vigência desde {S.DESDE} (até {args.paginas} páginas por órgão)")
    contratos = {}
    for codigo, nome in ORGAOS.items():
        contratos[codigo], _ = ler_todos_contratos(cli, rel, codigo, nome, args.paginas)

    # B. UF
    rel.secao("B. UF PELA UASG (código da unidade gestora = UASG → dp_uasg)")
    alvo = defaultdict(list)
    for codigo, nome in ORGAOS.items():
        por_uf, sem_uf = Counter(), 0
        for c in contratos[codigo]:
            ug = str((c.get("unidadeGestora") or {}).get("codigo") or "")
            uf = ug_map.get(ug, ("", ""))[0]
            if not uf:
                sem_uf += 1
                continue
            por_uf[uf] += 1
            if uf in UFS_LUIZ:
                alvo[codigo].append(c)
        tot = len(contratos[codigo]) or 1
        rel(f"  {codigo} {nome}: UF achada em {tot - sem_uf} de {len(contratos[codigo])} ({100 * (tot - sem_uf) / tot:.0f}%)")
        rel(f"      nos 5 estados: " + ", ".join(f"{u} {por_uf.get(u, 0)}" for u in UFS_LUIZ)
            + f"   |   maiores UFs: " + ", ".join(f"{u} {n}" for u, n in por_uf.most_common(5)))
        ugs = Counter((c.get("unidadeGestora") or {}).get("nome", "") for c in alvo[codigo])
        for n, q in ugs.most_common(8):
            rel(f"        {q:4d}  {n}")

    # C + D. itens
    rel.secao("C/D. ITENS (sem duplicata, medicamento pelo ITEM) e SOBREPOSIÇÃO com o que o sistema já tem")
    tot = Counter()
    exemplos_novos = []
    for codigo, nome in ORGAOS.items():
        resto = [c for c in contratos[codigo] if c not in alvo[codigo]]
        lote = [(c, True) for c in alvo[codigo]] + [(c, False) for c in random.sample(resto, min(args.amostra, len(resto)))]
        k = Counter()
        for c, nos5 in lote:
            st, itens = itens_do_contrato(cli, c.get("id"))
            if st != 200:
                k["falha_itens"] += 1
                continue
            ug = str((c.get("unidadeGestora") or {}).get("codigo") or "")
            for it in itens:
                desc = f"{it.get('descricao', '')} {it.get('descComplementarItemCompra') or ''}"
                med, mols = item_e_medicamento(desc, carteira)
                k["itens"] += 1
                if not med:
                    continue
                k["med"] += 1
                k["med_carteira"] += bool(mols)
                idi = str(it.get("numero") or "")
                if idi in itens_ja:
                    k["ja_item"] += 1
                elif idi[:17] in compras_ja:
                    k["ja_compra"] += 1
                else:
                    k["novo"] += 1
                    if mols and len(exemplos_novos) < 25:
                        f = c.get("fornecedor") or {}
                        exemplos_novos.append(f"{ug_map.get(ug, ('?', ''))[0]} | {(c.get('unidadeGestora') or {}).get('nome', '')[:34]} | "
                                              f"{', '.join(mols)} | {f.get('nome', '')[:28]} | qtd {it.get('quantidade')} | {it.get('valor')}")
                if nos5:
                    k["med_5ufs"] += 1
            if nos5:
                f = c.get("fornecedor") or {}
                cru["contratos_5ufs"].append({"orgao": codigo, "id": c.get("id"), "numero": c.get("numero"),
                                              "ug": ug, "uf": ug_map.get(ug, ("", ""))[0],
                                              "ug_nome": (c.get("unidadeGestora") or {}).get("nome"),
                                              "fornecedor": f.get("nome"), "cnpj": f.get("cnpjFormatado"),
                                              "objeto": c.get("objeto"), "vigencia_fim": c.get("dataFimVigencia"),
                                              "itens": itens})
        tot.update(k)
        m = k["med"] or 1
        rel(f"  {codigo} {nome}: {len(lote)} contratos ({len(alvo[codigo])} nos 5 estados) → {k['itens']} itens, "
            f"{k['med']} de medicamento ({k['med_5ufs']} nos 5 estados), {k['med_carteira']} com molécula da carteira")
        rel(f"      já no sistema: item idêntico {k['ja_item']} ({100 * k['ja_item'] / m:.0f}%) · mesma compra, outro item "
            f"{k['ja_compra']} ({100 * k['ja_compra'] / m:.0f}%) · NOVO {k['novo']} ({100 * k['novo'] / m:.0f}%)"
            f"{'   | falhas de itens: ' + str(k['falha_itens']) if k['falha_itens'] else ''}")
    rel("")
    rel("  Exemplos de itens NOVOS com molécula da carteira (UF | unidade | molécula | fornecedor | qtd | valor):")
    for e in exemplos_novos:
        rel(f"    {e}")

    # E. licitações
    rel.secao("E. VENCEDOR POR ITEM DA LICITAÇÃO (/licitacoes por mês + /licitacoes/itens-licitados)")
    for codigo in ("26443", "52121"):
        for ano, mes in MESES_LICITACAO:
            ini = f"01/{mes:02d}/{ano}"
            fim = f"{calendar.monthrange(ano, mes)[1]:02d}/{mes:02d}/{ano}"
            todas = []
            for pagina in range(1, 21):
                st, js, _ = cli.get("/licitacoes", codigoOrgao=codigo, dataInicial=ini, dataFinal=fim, pagina=pagina)
                if st != 200 or not js:
                    if st != 200:
                        rel(f"  {codigo} {mes:02d}/{ano}: HTTP {st}")
                    break
                todas += js
            if not todas:
                rel(f"  {codigo} {ORGAOS[codigo]} {mes:02d}/{ano}: 0 licitações")
                continue
            if not cru["licitacoes"]:
                rel(f"  (campos da licitação: {sorted(todas[0].keys())})")
            med = [l for l in todas if S.parece_medicamento(json.dumps(l, ensure_ascii=False), carteira)]
            rel(f"  {codigo} {ORGAOS[codigo]} {mes:02d}/{ano}: {len(todas)} licitações, {len(med)} parecem medicamento")
            for l in med[:4]:
                st, its, _ = cli.get("/licitacoes/itens-licitados", id=l.get("id"), pagina=1)
                its = its or []
                com_venc = sum(1 for i in its if i.get("cpfCnpjVencedor") or i.get("nome"))
                rel(f"    ▸ licitação id {l.get('id')}: HTTP {st}, {len(its)} itens, {com_venc} com vencedor")
                for i in its[:3]:
                    rel(f"        {str(i.get('descricao', ''))[:70]} | qtd {i.get('quantidade')} | valor {i.get('valor')} "
                        f"| vencedor {i.get('nome', '')} {i.get('cpfCnpjVencedor', '')}")
                cru["licitacoes"].append({"orgao": codigo, "licitacao": l, "itens": its})

    rel.secao("RESUMO")
    m = tot["med"] or 1
    rel(f"  contratos lidos: " + ", ".join(f"{ORGAOS[c].split()[-1]} {len(v)}" for c, v in contratos.items()))
    rel(f"  contratos nos 5 estados: " + ", ".join(f"{ORGAOS[c].split()[-1]} {len(alvo[c])}" for c in ORGAOS))
    rel(f"  itens de medicamento olhados: {tot['med']} — já no sistema {tot['ja_item'] + tot['ja_compra']} "
        f"({100 * (tot['ja_item'] + tot['ja_compra']) / m:.0f}%), NOVOS {tot['novo']} ({100 * tot['novo'] / m:.0f}%)")
    rel(f"  requisições: {cli.requisicoes} em {time.time() - inicio:.0f}s")
    if cli.erros:
        rel(f"\n  ERROS ({len(cli.erros)}):")
        for e in cli.erros[:30]:
            rel(f"    {e}")
    pasta = S.RAIZ / "scripts" / "medicoes" / "amostras"
    pasta.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M")
    (pasta / f"sondagem2_transparencia_{carimbo}.txt").write_text("\n".join(rel.linhas) + "\n", encoding="utf-8")
    (pasta / f"sondagem2_transparencia_{carimbo}.json").write_text(
        json.dumps(cru, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nRelatório salvo em: {pasta / f'sondagem2_transparencia_{carimbo}.txt'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
