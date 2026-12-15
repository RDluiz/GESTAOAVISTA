"""Vencedores e preços dentro do olho da aba Contratos (decisão do Luiz, 08/11/2026).

O olho de cada contrato vem de `pncp_service.carregar_flags`, que olha só o
PNCP. Medido no banco em 08/11/2026 (pares órgão × molécula do Nordeste):
mais da metade estava AMARELO — PB 203 de 285, RN 143 de 175 — porque a PB
quase não lança resultado no PNCP e compras SISPP / de hospital federal não
aparecem lá. `dp_licitacao_itens` (portais estaduais, Compras.gov.br e a busca
por molécula, com marca) responde boa parte disso.

Este módulo transforma as compras de `dp_licitacao_itens` em ACHADOS no mesmo
formato das linhas de `pncp_cruzamentos`, só para o MESMO CLIENTE do contrato.
O resto do julgamento (casar apresentação, marco de sucessão, "~ outra
apresentação", proposta aberta) continua inteiro em `carregar_flags` — não há
segunda regra de cor.

Mesmo cliente (sempre na UF do contrato):
  · CNPJ do órgão comprador igual ao do contrato, ou entre os vínculos de órgão
    aprovados (`orgao_vinculos.termos_de_busca`) e os irmãos (`irmaos`:
    clientes unificados + mesma raiz não genérica);
  · mesma raiz de CNPJ, se a raiz não é genérica;
  · raiz genérica (EBSERH, Marinha, Exército, Aeronáutica, DELOG, Conceição):
    só com o NOME da unidade parecido (`semelhanca_nome` ≥ 0,5) — regra do Luiz.
Na dúvida a compra NÃO entra como do cliente; aparece em "outros compradores
no estado" (`mercado_do_estado`).

Só acrescenta evidência: ausência de compra aqui nunca vira "sem compra" — o
silêncio de uma fonte não é informação (silencio_da_fonte).
"""
from __future__ import annotations

import logging
import re
from datetime import date

from ..identidade_compra import sem_repetidas

logger = logging.getLogger("oncoprod.dados_publicos.contratos_mercado")

LIMIAR_NOME = 0.5
ROTULO_FONTE = {
    "pb_compras": "Compras PB", "se_comprasnet": "ComprasNet SE", "tce_rs_licitacon": "LicitaCon TCE-RS",
    "compras_gov": "Compras.gov.br", "comprasgov_preco": "Compras.gov.br (pesquisa de preço)",
    "transparencia_contrato": "Portal da Transparência (contrato federal)",
    "rn_atas": "Atas da SESAP-RN", "rs_ses_contratos": "SES-RS (atas e contratos)",
}
_SUFIXO_UASG = re.compile(r"\s*·\s*UASG\s*\d+\s*$")


def _dig(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def chave_do_principio(pa: str) -> str:
    """Mesma chave de `licitacoes._chaves_contratos` (base sem sal, associação ordenada)."""
    from . import cruzamento
    from .. import molecula_norm as M
    from .comum import norm
    chaves = []
    for parte in cruzamento._componentes(pa or ""):
        base = tuple(M.base_lista(norm(parte)))
        if base:
            chaves.append(base)
    return "|".join(" ".join(c) for c in sorted(chaves, key=len, reverse=True))


def versao(db) -> tuple:
    """Assinatura barata de dp_licitacao_itens — entra na validade do cache das flags."""
    conn = db.get_connection()
    try:
        return tuple(conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(coletado_em),''), COUNT(marca) FROM dp_licitacao_itens").fetchone())
    except Exception:  # noqa: BLE001 — tabela ainda não existe
        return (0, "", 0)
    finally:
        conn.close()


class Identificador:
    """Decide se o órgão de uma compra é o cliente do contrato."""

    def __init__(self, db):
        self.db = db
        self._termos: dict[str, set] = {}
        self._sim: dict[tuple, bool] = {}
        try:
            from services import orgao_vinculos as V
            self.V = V
            self.idf = V.idf_do_vocabulario(db)
            self.genericas = V.RAIZES_GENERICAS
        except Exception as e:  # noqa: BLE001
            logger.warning("Vínculos de órgão indisponíveis (%s): só CNPJ/raiz", e)
            self.V, self.idf = None, None
            self.genericas = frozenset({"15126437", "00394429", "00394502", "00394544", "92787118"})

    def _carregar_irmaos(self) -> None:
        """Mesma regra de `orgao_vinculos.irmaos` (clientes unificados + mesma raiz
        não genérica, sempre na mesma UF), mas lendo `contratos` UMA vez — chamar
        `irmaos` por CNPJ relia a tabela inteira a cada contrato."""
        self._irmaos: dict[str, set] = {}
        if self.V is None:
            return
        conn = self.db.get_connection()
        try:
            base = [(_dig(d), o or "", (u or "").upper().strip()) for d, o, u in conn.execute(
                "SELECT DISTINCT cnpj, orgao, uf_cliente FROM contratos WHERE TRIM(COALESCE(cnpj,''))<>''")]
            try:
                equiv = self.db.carregar_mapa_equiv_clientes(conn=conn, norm_fn=self.V.normalizar) or {}
            except Exception as e:  # noqa: BLE001
                logger.warning("Equivalências de clientes indisponíveis: %s", e)
                equiv = {}
        finally:
            conn.close()
        base = [b for b in base if len(b[0]) == 14]
        por_nome: dict[tuple, set] = {}
        por_raiz: dict[tuple, set] = {}
        for d, o, u in base:
            por_nome.setdefault((u, self.V.normalizar(o)), set()).add(d)
            por_raiz.setdefault((u, d[:8]), set()).add(d)
        for d, o, u in base:
            t = self._irmaos.setdefault(d, set())
            for nome in equiv.get((u, self.V.normalizar(o)), set()):
                t |= por_nome.get((u, nome), set())
            if d[:8] not in self.genericas:
                t |= por_raiz.get((u, d[:8]), set())

    def _carregar_vinculos(self) -> None:
        """Vínculos de órgão APROVADOS, numa consulta só. Identidade de CNPJ vale
        para o CNPJ inteiro; identidade de UNIDADE (UASG) vale só para aquela
        unidade — nunca para o CNPJ âncora todo (o ESTADO DO CEARÁ tem 252
        unidades; é a trava 3 de orgao_vinculos)."""
        self._vinculos: dict[str, set] = {}
        self._uasgs: dict[str, set] = {}
        conn = self.db.get_connection()
        try:
            linhas = conn.execute("SELECT cnpj_alvo, tipo, valor, ancora_cnpj FROM orgao_vinculos "
                                  "WHERE status='aprovado' AND ativo=1").fetchall()
        except Exception:  # noqa: BLE001 — tabela ainda não existe
            linhas = []
        finally:
            conn.close()
        for alvo, tipo, valor, ancora in linhas:
            if tipo == "cnpj" and _dig(valor):
                self._vinculos.setdefault(_dig(alvo), set()).add(_dig(valor))
            elif tipo == "uasg" and _dig(valor) and len(_dig(ancora)) == 14:
                self._uasgs.setdefault(_dig(alvo), set()).add((_dig(valor), _dig(ancora)))

    def unidades(self, cnpj: str) -> set:
        """{(uasg, cnpj âncora)} aprovadas para o alvo."""
        self.termos(cnpj)
        return getattr(self, "_uasgs", {}).get(cnpj, set())

    def termos(self, cnpj: str) -> set:
        if cnpj not in self._termos:
            t = {cnpj}
            if self.V is not None:
                try:
                    if not hasattr(self, "_irmaos"):
                        self._carregar_irmaos()
                        self._carregar_vinculos()
                    t |= self._vinculos.get(cnpj, set())
                    t |= self._irmaos.get(cnpj, set())
                except Exception as e:  # noqa: BLE001
                    logger.warning("Vínculos de %s: %s", cnpj, e)
            self._termos[cnpj] = {x for x in t if len(x) == 14}
        return self._termos[cnpj]

    def nome_parecido(self, a: str, b: str) -> bool:
        k = (a, b)
        if k not in self._sim:
            b = _SUFIXO_UASG.sub("", b or "")
            if self.V is not None:
                self._sim[k] = self.V.semelhanca_nome(a, b, self.idf) >= LIMIAR_NOME
            else:
                self._sim[k] = bool(a) and a.strip().upper() == b.strip().upper()
        return self._sim[k]

    def mesmo_cliente(self, cnpj: str, orgao_contrato: str, cnpj_compra: str, orgao_compra: str,
                       uasg_compra: str = "") -> bool:
        cnpj, cnpj_compra = _dig(cnpj), _dig(cnpj_compra)
        if len(cnpj) != 14 or len(cnpj_compra) != 14:
            return False
        if uasg_compra and (_dig(uasg_compra), cnpj_compra) in self.unidades(cnpj):
            return True
        generica = cnpj_compra[:8] in self.genericas or cnpj[:8] in self.genericas
        if cnpj_compra in self.termos(cnpj) or cnpj_compra[:8] == cnpj[:8]:
            return self.nome_parecido(orgao_contrato, orgao_compra) if generica else True
        return False


def _linhas(conn, ufs) -> dict:
    """{(uf, molecula_chave): [compras com vencedor, 2025+, mais nova primeiro]}."""
    # 15/12/2026 (fidelidade dos valores): a mesma compra vinda do Compras.gov (PNCP) e da pesquisa de preço
    # conta UMA vez — sem isto o Mercado e as flags do PNCP somavam em dobro (CE 72 itens, RN 19, MA 3).
    where = ["fornecedor_raiz<>''", "COALESCE(molecula_chave,'')<>''", sem_repetidas()]
    args: list = []
    if ufs:
        where.append(f"uf IN ({','.join('?' * len(ufs))})")
        args += list(ufs)
    cols = ("uf", "chave", "fonte", "orgao", "orgao_cnpj", "processo", "numero_licitacao", "modalidade",
            "numero_controle_pncp", "data", "descricao", "unidade_medida", "quantidade",
            "valor_unit_homologado", "valor_total_homologado", "fornecedor_cnpj", "fornecedor_raiz",
            "fornecedor_nome", "molecula_chave", "marca", "esfera", "vigencia_fim", "quantidade_consumida",
            "coletado_em")
    try:
        # Banco anterior às colunas marca/esfera (criadas na 1ª abertura de Vencedores
        # e preços): lê assim mesmo, com valor vazio — a aba Contratos pode abrir antes.
        existentes = {r[1] for r in conn.execute("PRAGMA table_info(dp_licitacao_itens)")}
        sel = [c if c in existentes else f"NULL AS {c}" for c in cols]
        # Compra desde 2025 — OU contrato federal com vigência desde 2025, mesmo com
        # compra anterior (decisão do Luiz, 18/11/2026).
        if "vigencia_fim" in existentes:
            where.append("(data>='2025-01-01' OR COALESCE(vigencia_fim,'')>='2025-01-01')")
        else:
            where.append("data>='2025-01-01'")
        rows = conn.execute(f"SELECT {', '.join(sel)} FROM dp_licitacao_itens WHERE {' AND '.join(where)} "
                            f"ORDER BY data DESC", args).fetchall()
    except Exception as e:  # noqa: BLE001 — tabela ainda não criada
        logger.info("dp_licitacao_itens indisponível: %s", e)
        return {}
    out: dict = {}
    for r in rows:
        d = dict(zip(cols, r))
        d["orgao_cnpj"] = _dig(d["orgao_cnpj"])
        out.setdefault((d["uf"], d["molecula_chave"]), []).append(d)
    return out


def _uasg(d: dict) -> str:
    """UASG da compra — busca por molécula e contrato federal (processo = idCompraItem[:17])."""
    return (str(d.get("processo") or "")[:6]
            if d.get("fonte") in ("comprasgov_preco", "transparencia_contrato") else "")


def _por_raiz(lista: list) -> dict:
    out: dict = {}
    for d in lista:
        out.setdefault(d["orgao_cnpj"][:8], []).append(d)
    return out


def _candidatos(indice: dict, cnpj: str, termos: set) -> list:
    """Só as compras cujo órgão PODE ser o cliente: mesma raiz ou CNPJ entre os
    termos. Evita julgar milhares de compras por contrato (medido: 6,6 milhões
    de comparações → 43 s com 60 mil compras sintéticas)."""
    out = []
    for r in sorted({cnpj[:8]} | {t[:8] for t in termos}):
        out += indice.get(r, [])
    out.sort(key=lambda d: d["data"] or "", reverse=True)
    return out


def achado(d: dict, base: dict) -> dict:
    """Compra de dp_licitacao_itens no formato de uma linha de pncp_cruzamentos."""
    from .licitacoes import CNPJ_ONCOPROD_RAIZ
    ref = str(base.get("data_referencia") or "")[:10]
    data = str(d.get("data") or "")[:10]
    nosso = d.get("fornecedor_raiz") == CNPJ_ONCOPROD_RAIZ
    return {
        "cnpj_orgao": base.get("cnpj_orgao") or "", "principio_ativo": base.get("principio_ativo") or "",
        "orgao_contrato": base.get("orgao_contrato") or "", "uf_cliente": d.get("uf") or "",
        "numero_controle": f"dp:{d.get('chave')}", "numero_controle_pncp": d.get("numero_controle_pncp") or "",
        "tipo": "Compra", "modalidade": d.get("modalidade") or "", "orgao_pncp": d.get("orgao") or "",
        "uf_pncp": d.get("uf") or "", "objeto": d.get("orgao") or "",
        "descricao_item": d.get("descricao") or "", "fornecedor": d.get("fornecedor_nome") or "",
        "cnpj_fornecedor": d.get("fornecedor_cnpj") or "",
        "status": "NOSSO" if nosso else "CONCORRENTE",
        "data_referencia": ref, "vigencia_nossa": base.get("vigencia_nossa") or "",
        "posterior": 1 if (not ref or (data and data > ref)) else 0,
        "qtd_homologada": float(d.get("quantidade") or 0),
        "preco_homologado": float(d.get("valor_unit_homologado") or 0),
        "valor_homologado": float(d.get("valor_total_homologado") or 0),
        "data_publicacao": data, "fim_vigencia": d.get("vigencia_fim") or "", "link": "", "numero_item": "",
        "abertura_proposta": "", "encerramento_proposta": "",
        "data_varredura": d.get("coletado_em") or "",
        # campos novos — o PNCP não tem
        "fonte_externa": ROTULO_FONTE.get(d.get("fonte"), d.get("fonte") or ""),
        "marca": d.get("marca") or "", "esfera_compra": d.get("esfera") or "E",
        "numero_licitacao": d.get("numero_licitacao") or "",
    }


def _ja_no_pncp(d: dict, itens: list[dict]) -> bool:
    """A compra já está entre os achados do PNCP deste alvo (mesma contratação
    ou mesmo fornecedor/preço/quantidade em até 120 dias)."""
    ctrl = d.get("numero_controle_pncp") or ""
    data = str(d.get("data") or "")[:10]
    for i in itens:
        if ctrl and ctrl in (i.get("numero_controle_pncp"), i.get("numero_controle")):
            return True
        if (_dig(i.get("cnpj_fornecedor"))[:8] == d.get("fornecedor_raiz")
                and round(float(i.get("preco_homologado") or 0), 2) == round(float(d.get("valor_unit_homologado") or 0), 2)
                and round(float(i.get("qtd_homologada") or 0), 3) == round(float(d.get("quantidade") or 0), 3)):
            p = str(i.get("data_publicacao") or "")[:10]
            try:
                if p and data and abs((date.fromisoformat(p) - date.fromisoformat(data)).days) <= 120:
                    return True
            except ValueError:
                pass
    return False


def achados_para_alvos(db, alvos: list[dict], ufs=None, por_alvo: dict | None = None) -> dict:
    """{"<cnpj>|<PA>": [achados novos]} — compras do mesmo cliente, fora do que o PNCP já trouxe.

    `alvos`: dicts com cnpj (14 díg.), pa (normalizado), uf, orgao, data_referencia,
    vigencia_nossa. `por_alvo`: achados do PNCP já carregados, para não duplicar."""
    por_alvo = por_alvo or {}
    conn = db.get_connection()
    try:
        compras = _linhas(conn, ufs)
    finally:
        conn.close()
    if not compras:
        return {}
    ident = Identificador(db)
    chaves: dict[str, str] = {}
    indices: dict[tuple, dict] = {}
    out: dict[str, list] = {}
    for a in alvos:
        pa = a.get("pa") or ""
        if pa not in chaves:
            chaves[pa] = chave_do_principio(pa)
        lista = compras.get((a.get("uf") or "", chaves[pa]))
        if not lista:
            continue
        k = f"{a['cnpj']}|{pa}"
        existentes = por_alvo.get(k, [])
        base = {"cnpj_orgao": a["cnpj"], "principio_ativo": pa, "orgao_contrato": a.get("orgao") or "",
                "data_referencia": a.get("data_referencia") or "", "vigencia_nossa": a.get("vigencia_nossa") or ""}
        gk = (a.get("uf") or "", chaves[pa])
        if gk not in indices:
            indices[gk] = _por_raiz(lista)
        cand = _candidatos(indices[gk], a["cnpj"],
                           ident.termos(a["cnpj"]) | {anc for _u, anc in ident.unidades(a["cnpj"])})
        novos = [achado(d, base) for d in cand
                 if ident.mesmo_cliente(a["cnpj"], a.get("orgao") or "", d.get("orgao_cnpj"), d.get("orgao"),
                                        _uasg(d))
                 and not _ja_no_pncp(d, existentes)]
        if novos:
            out[k] = novos
    return out


def mercado_do_estado(db, uf: str, principio_ativo: str, cnpj: str = "", orgao: str = "",
                      limite: int = 15) -> dict:
    """Compras da molécula no estado, desde 2025 — referência de preço para o card.
    Separa as do mesmo cliente (mesma regra do olho) das de outros compradores."""
    from .licitacoes import CNPJ_ONCOPROD_RAIZ
    uf = (uf or "").upper().strip()
    k = chave_do_principio(principio_ativo)
    if not uf or not k:
        return {"cliente": [], "outros": [], "molecula_chave": k}
    conn = db.get_connection()
    try:
        lista = _linhas(conn, [uf]).get((uf, k), [])
    finally:
        conn.close()
    ident = Identificador(db) if cnpj else None
    cliente, outros = [], []
    for d in lista:
        linha = {"data": d["data"], "orgao": d["orgao"], "esfera": d.get("esfera") or "E",
                 "fornecedor": d["fornecedor_nome"], "fornecedor_cnpj": d["fornecedor_cnpj"],
                 "marca": d.get("marca") or "", "preco": d["valor_unit_homologado"], "quantidade": d["quantidade"],
                 "unidade": d["unidade_medida"], "descricao": (d["descricao"] or "")[:200],
                 "numero_licitacao": d["numero_licitacao"], "modalidade": d["modalidade"],
                 "fonte": ROTULO_FONTE.get(d["fonte"], d["fonte"]),
                 "vigencia_fim": d.get("vigencia_fim") or "",
                 "quantidade_consumida": d.get("quantidade_consumida"),
                 "nosso": d["fornecedor_raiz"] == CNPJ_ONCOPROD_RAIZ}
        if ident and ident.mesmo_cliente(cnpj, orgao, d.get("orgao_cnpj"), d.get("orgao"), _uasg(d)):
            if len(cliente) < limite:
                cliente.append(linha)
        elif len(outros) < limite:
            outros.append(linha)
    return {"cliente": cliente, "outros": outros, "molecula_chave": k, "total_estado": len(lista)}
