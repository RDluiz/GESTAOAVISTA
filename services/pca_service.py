"""
Plano de Contratações Anual (PCA).

Por que existe
-------------
Todo o resto do sistema é retrospectivo: só enxerga depois que a licitação foi
publicada. O PCA é o único dado com antecedência — é o que cada órgão
**planeja** comprar no ano, com quantidade, valor estimado e a data em que
pretende comprar. Publicado meses antes de existir edital.

Como funciona
-------------
    /v1/orgaos/{cnpj}/pca/{ano}/consolidado            cabeçalho do plano
    /v1/orgaos/{cnpj}/pca/{ano}/consolidado/unidades   unidades e sequenciais
    /v1/orgaos/{cnpj}/pca/{ano}/{seq}/itens            itens de cada unidade

Um PCA tem uma unidade por `sequencialPca` — na SES-PB são dezenas de hospitais
e maternidades, cada um com seu plano. Por isso é preciso listar as unidades
antes de chegar nos itens.

Para cada órgão vigiado, baixamos os itens do plano e marcamos quais são de
princípios ativos que nos interessam. O casamento é por texto: a descrição do
item do PCA ("MESALAZINA 800MG COMPRIMIDO") contra a lista de moléculas que
temos em contrato mais as da REME.
"""
from __future__ import annotations

import logging
import re

import pandas as pd

from .apresentacao import analisar as analisar_apresentacao
from .oportunidades_service import GENERICOS
from .pncp_service import (
    PNCP_DISPONIVEL, _norm, _so_digitos, pa_ignorado, grupos_de_termos,
    escopo_sql, registrar_norm_escopo,
)

logger = logging.getLogger("oncoprod.pca")

ANO_PADRAO_MIN = 4      # nº mínimo de caracteres para considerar uma molécula


def _cliente():
    if not PNCP_DISPONIVEL:
        raise RuntimeError("Cliente PNCP indisponível.")
    from pncp_api import PNCPClient          # type: ignore
    return PNCPClient()


def _get(client, url: str, **params):
    try:
        resp = client.session.get(url, params=params or None, timeout=client.timeout)
        if resp.status_code != 200:
            return None
        return resp.json()
    except Exception as e:
        logger.warning("Falha em %s: %s", url, e)
        return None


def consolidado(client, cnpj: str, ano: int) -> dict:
    """Cabeçalho do PCA do órgão num ano: valor total e quantidade de itens."""
    d = _so_digitos(cnpj)
    if len(d) != 14:
        return {}
    dados = _get(client, f"{client.PNCP_BASE}/orgaos/{d}/pca/{ano}/consolidado")
    return dados if isinstance(dados, dict) else {}


def listar_planos(client, cnpj: str, ano: int, max_paginas: int = 20) -> list[dict]:
    """Unidades com plano publicado — cada uma é um `sequencialPca`.

    O caminho óbvio (`GET /orgaos/{cnpj}/pca`) **não existe para leitura**: a
    API responde 405, porque essa rota é da API de manutenção e só aceita POST.
    Quem lista os planos de leitura é `consolidado/unidades`, e é dele que sai
    o sequencial necessário para chegar aos itens.
    """
    d = _so_digitos(cnpj)
    if len(d) != 14:
        return []
    url = f"{client.PNCP_BASE}/orgaos/{d}/pca/{ano}/consolidado/unidades"
    # A fonte devolve 10 unidades por página, ignore o tamanhoPagina (medido
    # em 27/10/2026: SES-PB tem 40). Parar em "< 50" lia só as 10 primeiras.
    # Depois da última página ela responde 404, que _get já devolve como None.
    unidades: list[dict] = []
    vistos: set = set()
    for pagina in range(1, max(max_paginas, 100) + 1):
        lote = _get(client, url, pagina=pagina, tamanhoPagina=50)
        if not isinstance(lote, list) or not lote:
            break
        novos = [u for u in lote if u.get("sequencialPca") not in vistos]
        if not novos:
            break
        vistos.update(u.get("sequencialPca") for u in novos)
        unidades.extend(novos)
    return unidades


def listar_itens_plano(client, cnpj: str, ano, sequencial, max_paginas: int = 20) -> list[dict]:
    """Itens de um plano, percorrendo a paginação."""
    d = _so_digitos(cnpj)
    url = f"{client.PNCP_BASE}/orgaos/{d}/pca/{ano}/{sequencial}/itens"
    itens: list[dict] = []
    for pagina in range(1, max_paginas + 1):
        dados = _get(client, url, pagina=pagina, tamanhoPagina=500)
        lote = dados if isinstance(dados, list) else (
            (dados or {}).get("data") or (dados or {}).get("items") or [])
        if not lote:
            break
        itens.extend(lote)
        if len(lote) < 500:
            break
    return itens


# ── Casamento com a nossa carteira ──────────────────────────────────────────

def moleculas_de_interesse(db, incluir_reme: bool = True) -> list[str]:
    """Princípios ativos a procurar nas descrições do PCA.

    Ordenados do mais longo para o mais curto: procurando "ACIDO
    URSODESOXICOLICO" antes de "ACIDO", o texto casa com o nome completo.
    """
    conn = db.get_connection()
    try:
        base = {_norm(r[0]) for r in conn.execute(
            "SELECT DISTINCT principio_ativo FROM contratos "
            "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''")}
        if incluir_reme:
            try:
                base |= {_norm(r[0]) for r in conn.execute(
                    "SELECT DISTINCT dcb_base FROM reme_itens WHERE dcb_base <> ''")}
            except Exception:
                pass
    finally:
        conn.close()
    # Mesmo descarte da varredura de oportunidades: `molecula_base` remove o
    # sal e alguns viram termos genéricos ("CARBONATO DE CÁLCIO" → "CÁLCIO").
    # Casar por eles marca qualquer item de saúde como sendo do nosso portfólio.
    # "MAT MED" sai pelo mesmo motivo — é material, não medicamento.
    return sorted({m for m in base
                   if len(m) >= ANO_PADRAO_MIN
                   and m not in GENERICOS and not pa_ignorado(m)},
                  key=len, reverse=True)


#: Termos que revelam SERVIÇO, não fornecimento de medicamento.
#
# O PCA mistura compra de produto com contratação de serviço de saúde, e a
# molécula casa nos dois: "REALIZAÇÃO de exame de Dosagem de Testosterona"
# contém TESTOSTERONA, mas o órgão não vai comprar testosterona — vai pagar um
# laboratório para dosá-la. Numa medição sobre os 36 itens importados, 34 eram
# serviço: 26 exames e 8 procedimentos de iodoterapia.
#
# Por isso a descrição tem poder de veto: casou a molécula, mas o texto diz
# que é serviço, o item não entra.
SERVICOS_NAO_PRODUTO = ("EXAME", "REALIZACAO DE", "REALIZACAO DO",
                        "PROCEDIMENTO", "DOSAGEM", "SOROLOG", "PESQUISA DE",
                        "SESSAO DE", "CONSULTA")

#: Termos extras via app_meta, separados por ";".
META_SERVICOS_PCA = "pca_termos_servico"


def termos_servico(db=None) -> tuple[str, ...]:
    """Termos de veto, com os cadastrados pelo usuário somados aos embutidos."""
    termos = list(SERVICOS_NAO_PRODUTO)
    if db is not None:
        try:
            conn = db.get_connection()
            try:
                row = conn.execute(
                    "SELECT valor FROM app_meta WHERE chave=?", (META_SERVICOS_PCA,)
                ).fetchone()
            finally:
                conn.close()
            if row and row[0]:
                termos += re.split(r"[;|\n]+", str(row[0]))
        except Exception:
            pass
    return tuple(t for t in (_norm(x) for x in termos) if t)


def parece_servico(texto: str, termos: tuple[str, ...] | None = None) -> str:
    """Devolve o termo que veta o item, ou '' se ele for mesmo um produto."""
    alvo = _norm(texto)
    if not alvo:
        return ""
    for t in (termos if termos is not None else termos_servico()):
        if t in alvo:
            return t
    return ""


def _palavra_inteira(texto: str, termo: str, pos: int) -> bool:
    """A ocorrência em `pos` está cercada por não-letras?

    Sem isso "IODO" casa dentro de "IODOPOVIDONA" e "FERRO" dentro de
    "FERROSO" — moléculas diferentes, produto diferente.
    """
    antes = texto[pos - 1] if pos > 0 else " "
    fim = pos + len(termo)
    depois = texto[fim] if fim < len(texto) else " "
    return not (antes.isalnum() or depois.isalnum())


def achar_molecula(descricao: str, moleculas: list[str]) -> str:
    """Primeira molécula da lista contida na descrição do item do PCA.

    A lista chega ordenada da mais longa para a mais curta, então o nome
    completo ganha do fragmento.
    """
    alvo = _norm(descricao)
    if not alvo:
        return ""
    for m in moleculas:
        pos = alvo.find(m)
        if pos >= 0 and _palavra_inteira(alvo, m, pos):
            return m
    return ""


# ── Importação ──────────────────────────────────────────────────────────────

_COLS = ["cnpj_orgao", "orgao", "uf", "ano", "sequencial", "numero_item",
         "descricao", "principio_ativo", "dose_mg", "forma",
         "unidade_fornecimento", "quantidade", "valor_unitario", "valor_total",
         "data_desejada", "unidade_requisitante", "grupo", "classificacao"]


def _anos_candidatos() -> list[int]:
    """Ano corrente e o seguinte — o PCA do ano que vem sai no meio do atual."""
    from datetime import date
    a = date.today().year
    return [a, a + 1]


def _num(v) -> float:
    try:
        return float(str(v).replace(",", ".")) if v not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def importar_orgao(db, cnpj: str, ano: int | None = None,
                   orgao: str = "", uf: str = "",
                   apenas_de_interesse: bool = True,
                   progresso=None) -> dict:
    """Baixa o PCA de um órgão e grava os itens.

    `apenas_de_interesse` descarta o que não é medicamento nosso — um plano de
    prefeitura tem milhares de itens, de merenda a combustível.
    """
    if not PNCP_DISPONIVEL:
        return {"ok": False, "erro": "Cliente PNCP indisponível.", "itens": 0}

    moleculas = moleculas_de_interesse(db) if apenas_de_interesse else []
    vetos = termos_servico(db)
    descartados: dict[str, int] = {}
    linhas: list[dict] = []
    planos_lidos = 0
    anos = [ano] if ano else _anos_candidatos()

    with _cliente() as client:
        planos = []
        for a in anos:
            for u in listar_planos(client, cnpj, a):
                u["_ano"] = a
                planos.append(u)

        for p in planos:
            seq = p.get("sequencialPca")
            ano_p = p.get("anoPca") or p.get("_ano")
            if seq is None:
                continue
            planos_lidos += 1
            if progresso:
                progresso(f"PCA {ano_p} · {p.get('nomeUnidade','')[:30]}",
                          planos_lidos, len(planos))

            for it in listar_itens_plano(client, cnpj, ano_p, seq):
                # Alguns órgãos publicam sem descrição; aí o grupo e a
                # classificação são tudo o que sobra para reconhecer o item.
                descricao = str(it.get("descricao") or "").strip()
                texto = " ".join(filter(None, [
                    descricao,
                    str(it.get("grupoContratacaoNome") or ""),
                    str(it.get("classificacaoSuperiorNome") or ""),
                ]))
                molecula = achar_molecula(texto, moleculas) if moleculas else ""
                if apenas_de_interesse and not molecula:
                    continue
                # A descrição veta mesmo com a molécula casada: exame de
                # dosagem de testosterona não é compra de testosterona.
                veto = parece_servico(texto, vetos)
                if veto:
                    descartados[veto] = descartados.get(veto, 0) + 1
                    continue
                apres = analisar_apresentacao(descricao)
                linhas.append({
                    "cnpj_orgao": _so_digitos(cnpj),
                    "orgao": orgao or str(it.get("nomeUnidade") or ""),
                    "uf": _norm(uf),
                    "ano": int(ano_p) if str(ano_p).isdigit() else None,
                    "sequencial": str(seq),
                    "numero_item": str(it.get("numeroItem") or ""),
                    "descricao": descricao[:500],
                    "principio_ativo": molecula,
                    "dose_mg": apres.dose_mg,
                    "forma": apres.forma,
                    "unidade_fornecimento": str(it.get("unidadeFornecimento") or ""),
                    "quantidade": _num(it.get("quantidade")),
                    "valor_unitario": _num(it.get("valorUnitario")),
                    "valor_total": _num(it.get("valorTotal")),
                    "data_desejada": str(it.get("dataDesejada") or "")[:10],
                    "unidade_requisitante": str(it.get("unidadeRequisitante") or ""),
                    "grupo": str(it.get("grupoContratacaoNome") or ""),
                    "classificacao": str(it.get("classificacaoSuperiorNome") or ""),
                })

    # Os anos LIDOS mandam na limpeza, não os anos que sobraram. Se uma regra
    # nova (o veto de serviço) zerar um órgão que antes tinha itens, os
    # antigos precisam sair — senão o descarte nunca chega à tela.
    anos_lidos = sorted({int(a) for a in anos if str(a).isdigit()})
    if anos_lidos and planos_lidos:
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            marcas = ",".join("?" * len(anos_lidos))
            cur.execute(
                f"DELETE FROM pncp_pca WHERE cnpj_orgao=? AND ano IN ({marcas})",
                [_so_digitos(cnpj)] + anos_lidos)
            if linhas:
                cur.executemany(
                    f"INSERT OR REPLACE INTO pncp_pca ({', '.join(_COLS)}) "
                    f"VALUES ({', '.join('?' * len(_COLS))})",
                    [[l[c] for c in _COLS] for l in linhas],
                )
            conn.commit()
        finally:
            conn.close()

    return {"ok": True, "itens": len(linhas), "planos": planos_lidos,
            "valor_total": sum(l["valor_total"] for l in linhas),
            "descartados": sum(descartados.values()),
            "descartados_por_termo": descartados}


# ── Leitura ─────────────────────────────────────────────────────────────────

def carregar(db, cnpj: str | None = None, principio_ativo: str | None = None,
             ano: int | None = None, ufs_permitidas: list[str] | None = None,
             limite: int = 5000,
             clientes_permitidos: list[str] | None = None) -> pd.DataFrame:
    where, params = ["1=1"], []
    if cnpj:
        d = _so_digitos(cnpj)
        where.append("cnpj_orgao LIKE ?")
        params.append(f"%{d}%")
    if principio_ativo:
        # Mesma convenção do resto do sistema: "," separa moléculas diferentes
        # (OU); ";"/"+" junta os ativos de uma combinação num só termo (E) —
        # cada palavra pode bater tanto em `principio_ativo` quanto na
        # `descricao` livre do item, então uma combinação bate mesmo se só a
        # descrição citar os dois ativos.
        grupos = grupos_de_termos(principio_ativo)
        if grupos:
            ou_partes = []
            for grupo in grupos:
                e_partes = []
                for t in grupo:
                    e_partes.append("(principio_ativo LIKE ? OR UPPER(descricao) LIKE ?)")
                    params += [f"%{t}%"] * 2
                ou_partes.append("(" + " AND ".join(e_partes) + ")")
            where.append("(" + " OR ".join(ou_partes) + ")")
    if ano:
        where.append("ano = ?")
        params.append(int(ano))
    # Regra única de escopo (CORRIGIDO em 04/12/2026): `if ufs_permitidas:`
    # deixava o consultor sem UF ([]) ver o PCA do país inteiro.
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf", col_cliente="orgao")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc
    params.append(int(limite))

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        return pd.read_sql_query(f"""
            SELECT * FROM pncp_pca WHERE {' AND '.join(where)}
            ORDER BY valor_total DESC LIMIT ?
        """, conn, params=params)
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()


def resumo(db, ufs_permitidas: list[str] | None = None,
           clientes_permitidos: list[str] | None = None) -> dict:
    where, params = [], []
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf", col_cliente="orgao")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc
    clausula = f"WHERE {' AND '.join(where)}" if where else ""

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.execute(f"""
            SELECT COUNT(*), COUNT(DISTINCT cnpj_orgao), COUNT(DISTINCT principio_ativo),
                   COALESCE(SUM(valor_total),0), COALESCE(MAX(data_importacao),'')
            FROM pncp_pca {clausula}
        """, params)
        itens, orgaos, moleculas, valor, atualizado = cur.fetchone()
        anos = [r[0] for r in conn.execute(
            f"SELECT DISTINCT ano FROM pncp_pca {clausula} ORDER BY ano DESC", params) if r[0]]
    except Exception as e:
        return {"erro": str(e), "itens": 0, "orgaos": 0, "moleculas": 0,
                "valor_total": 0.0, "anos": []}
    finally:
        conn.close()

    return {"itens": itens or 0, "orgaos": orgaos or 0, "moleculas": moleculas or 0,
            "valor_total": float(valor or 0), "anos": anos,
            "atualizado_em": atualizado or "", "disponivel": PNCP_DISPONIVEL}
