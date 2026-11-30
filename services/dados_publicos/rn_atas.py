"""RN — atas de registro de preço de medicamentos da SESAP (18/11/2026).

FONTE: planilha pública de atas mantida pela SESAP-RN (link em
compras.rn.gov.br/registro-de-preco → "Tabelas Gerais"), exportada em CSV aba
por aba. Medido na sondagem de 18/11/2026 (sondagem_rs_rn_20261118_1340):
  · várias abas com o MESMO formato (ITEM, CATMAT, DESCRIÇÃO, UND, MARCA, CNPJ,
    FORNECEDOR, VALOR UNITÁRIO, QTD, REGISTRO DE PREÇOS, PREGÃO ELETRÔNICO,
    UNIDADE DETENTORA, PROCESSO, VIGÊNCIA) — a 1ª tem atas de 2024/2025 e as
    outras, as de 2026; algumas começam com uma linha "Contagem de Atas =";
  · uma aba de fornecedores (CNPJ × nome): a aba de atas traz o CNPJ em branco
    em muitas linhas, e o nome às vezes abreviado ("F WILTON");
  · a aba de atas encerradas (desde 2010) tem outro formato e fica de fora
    pela regra de 2025.
Decisão do Luiz (18/11/2026): ata entra pela VIGÊNCIA — toda ata com vigência
a partir de 01/01/2025, mesmo com pregão anterior.

A planilha é mantida à mão: cabeçalho achado pelo nome das colunas; aba sem o
cabeçalho esperado ou leitura que despenca (< 50% da anterior) = incompleta,
nada é apagado (silêncio da fonte).
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
from datetime import date, datetime, timedelta

from .comum import cnpj14, norm

logger = logging.getLogger("oncoprod.dados_publicos.rn_atas")

FONTE = "rn_atas"
META_DIA = "rn_atas_dia"
META_LINHAS = "rn_atas_linhas"
PLANILHA = "10iVItZa4gtNnYlb0uoXFD5MIae1REr2A"
URL_CSV = "https://docs.google.com/spreadsheets/d/{id}/export?format=csv&gid={gid}"
URL_PAGINA = "https://docs.google.com/spreadsheets/d/{id}/htmlview"
#: Abas conhecidas em 18/11/2026; abas novas são achadas pela página da planilha.
ABAS_ATAS = ("299177704", "1560321314", "740081879", "889200060", "99652587")
ABA_FORNECEDORES = "1692561182"
ORGAO_CNPJ = "08241754000145"          # SESAP-RN
VIGENCIA_DESDE = "2025-01-01"          # decisão do Luiz (18/11/2026): pela vigência
QUEDA_MAXIMA = 0.5

COLUNAS = {"item": "ITEM", "catmat": "CATMAT", "descricao": "DESCRICAO", "und": "UND", "marca": "MARCA",
           "cnpj": "CNPJ", "fornecedor": "FORNECEDOR", "valor": "VALOR UNITARIO", "qtd": "QTD",
           "registro": "REGISTRO DE PRECOS", "pregao": "PREGAO ELETRONICO", "unidade": "UNIDADE DETENTORA",
           "processo": "PROCESSO", "vigencia": "VIGENCIA"}


def numero_br(v) -> float:
    """'0,0300' → 0.03; '12.600' → 12600; 'R$ 4,18' → 4.18; '1.680,0800' → 1680.08."""
    s = re.sub(r"[^\d,.-]", "", str(v or ""))
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") >= 1 and len(s.split(".")[-1]) == 3:
        s = s.replace(".", "")                     # milhar sem vírgula: "12.600"
    try:
        return float(s)
    except ValueError:
        return 0.0


def data_br(v) -> str:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(v or ""))
    if not m:
        return ""
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        return ""


def _texto(v) -> str:
    return " ".join(str(v or "").split())


def ler_aba(texto: str) -> list[dict] | None:
    """Linhas da aba de atas como dicts; None se o cabeçalho esperado não existe."""
    linhas = list(csv.reader(io.StringIO(texto)))
    for i, lin in enumerate(linhas[:15]):
        cab = [norm(c) for c in lin]
        if "DESCRICAO" in cab and "FORNECEDOR" in cab and "VIGENCIA" in cab:
            pos = {k: cab.index(v) for k, v in COLUNAS.items() if v in cab}
            out = []
            for l in linhas[i + 1:]:
                if not any(c.strip() for c in l):
                    continue
                out.append({k: (l[p] if p < len(l) else "") for k, p in pos.items()})
            return out
    return None


_TIPO_EMPRESA = re.compile(r"\b(LTDA|LIMITADA|EIRELI|EPP|ME|S ?A|S A|SA|CIA)\b")


def chave_nome(s) -> str:
    """Nome de empresa comparável: sem acento, pontuação e tipo societário
    ('F WILTON CAVALCANTE MONTEIRO EIRELI' = '... LTDA')."""
    n = re.sub(r"[^A-Z0-9 ]", " ", norm(s))
    n = _TIPO_EMPRESA.sub(" ", n)
    return " ".join(n.split())


def ler_fornecedores(texto: str) -> dict:
    """{nome comparável: cnpj14}."""
    out = {}
    for l in csv.reader(io.StringIO(texto)):
        if len(l) < 2:
            continue
        c = cnpj14(l[0])
        nome = chave_nome(l[1])
        if c and nome:
            out[nome] = c
    return out


def cadastro_do_banco(conn) -> dict:
    """{nome comparável: cnpj14} dos fornecedores que as outras fontes já
    conhecem (Compras.gov, PNCP, portais). Nome com raízes diferentes fica de fora."""
    out, ambiguos = {}, set()
    try:
        rows = conn.execute("SELECT fornecedor_nome, fornecedor_cnpj FROM dp_licitacao_itens "
                            "WHERE COALESCE(fornecedor_cnpj,'')<>'' AND fonte<>? GROUP BY 1, 2", (FONTE,)).fetchall()
    except Exception:  # noqa: BLE001
        return {}
    for nome, c in rows:
        k = chave_nome(nome)
        if not k or k in ambiguos:
            continue
        if k in out and out[k][:8] != c[:8]:
            ambiguos.add(k)
            del out[k]
            continue
        out.setdefault(k, c)
    return out


def cnpj_do_fornecedor(nome: str, cadastro: dict) -> str:
    """Nome igual; senão a ÚNICA empresa (raiz de CNPJ) cujo nome começa com o abreviado."""
    n = chave_nome(nome)
    if not n:
        return ""
    if n in cadastro:
        return cadastro[n]
    cand = {}
    for k, c in cadastro.items():
        if k.startswith(n + " "):
            cand.setdefault(c[:8], c)
    return next(iter(cand.values())) if len(cand) == 1 else ""


def item_rn(l: dict, cadastro: dict) -> dict | None:
    """Linha da ata → linha de dp_licitacao_itens (antes de classificar). None se não serve."""
    desc = _texto(l.get("descricao"))
    fim = data_br(l.get("vigencia"))
    if not desc or not fim:
        return None
    forn = _texto(l.get("fornecedor"))
    cnpj = cnpj14(l.get("cnpj")) or cnpj_do_fornecedor(forn, cadastro)
    qtd = numero_br(l.get("qtd"))
    unit = numero_br(l.get("valor"))
    registro = _texto(l.get("registro"))
    processo = _texto(l.get("processo"))
    ident = "|".join([processo, registro, _texto(l.get("item")), norm(desc), norm(forn), f"{unit:.4f}"])
    inicio = (date.fromisoformat(fim) - timedelta(days=365)).isoformat()
    unidade = _texto(l.get("unidade"))
    return {
        "uf": "RN", "fonte": FONTE, "esfera": "E",
        "chave": "rn" + hashlib.sha1(ident.encode("utf-8")).hexdigest()[:20],
        "orgao": f"SESAP-RN · {unidade}" if unidade else "SESAP-RN", "orgao_cnpj": ORGAO_CNPJ,
        "processo": processo, "numero_licitacao": registro,
        "modalidade": "Ata de registro de preços" + (f" · PE {_texto(l.get('pregao'))}" if l.get("pregao") else ""),
        "registro_preco": 1, "numero_controle_pncp": "", "data": inicio, "ano_mes": inicio[:7],
        "descricao": desc, "unidade_medida": _texto(l.get("und")), "quantidade": qtd,
        "valor_unit_estimado": 0.0, "valor_unit_homologado": unit,
        "valor_total_homologado": round(qtd * unit, 2) if qtd and unit else 0.0,
        "fornecedor_cnpj": cnpj, "fornecedor_raiz": cnpj[:8], "fornecedor_nome": forn,
        "marca": _texto(l.get("marca")), "vigencia_fim": fim,
    }


def _baixar(sessao, gid: str) -> str:
    r = sessao.get(URL_CSV.format(id=PLANILHA, gid=gid), timeout=120)
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def abas(sessao) -> list[str]:
    """Abas de atas: as conhecidas + as que a página da planilha listar."""
    achadas = []
    try:
        r = sessao.get(URL_PAGINA.format(id=PLANILHA), timeout=60)
        achadas = re.findall(r"gid[=:]\\?\"?(\d{3,})", r.text or "")
    except Exception:  # noqa: BLE001 — a lista conhecida basta
        pass
    out = list(ABAS_ATAS)
    for g in achadas:
        if g not in out and g != ABA_FORNECEDORES:
            out.append(g)
    return out


def atualizar(db, sessao=None, hoje: date | None = None, progresso=None, forcar: bool = False) -> dict:
    """Lê todas as abas de atas, classifica e grava. No máximo 1×/dia completa."""
    from . import licitacoes as L
    from .comum import nova_sessao
    hoje = hoje or date.today()
    if not forcar and db.get_meta(META_DIA, "") == hoje.isoformat():
        return {"ja_feita_hoje": True}
    sessao = sessao or nova_sessao()
    avisar = progresso or (lambda t: None)
    L.garantir_tabela(db, forcar=True)
    detalhe, completo = [], True
    try:
        cadastro = ler_fornecedores(_baixar(sessao, ABA_FORNECEDORES))
    except Exception as e:  # noqa: BLE001
        cadastro, completo = {}, False
        detalhe.append(f"aba de fornecedores: {type(e).__name__}")
    linhas: list[dict] = []
    for gid in abas(sessao):
        avisar(f"RN atas: aba {gid}")
        try:
            lidas = ler_aba(_baixar(sessao, gid))
        except Exception as e:  # noqa: BLE001
            completo = False
            detalhe.append(f"aba {gid}: {type(e).__name__}")
            continue
        if lidas is None:
            if gid in ABAS_ATAS:              # aba conhecida mudou de formato
                completo = False
                detalhe.append(f"aba {gid}: cabeçalho de atas não encontrado")
            continue
        linhas += lidas
    for l in linhas:                          # a própria aba ensina CNPJ de nome abreviado
        c = cnpj14(l.get("cnpj"))
        n = chave_nome(l.get("fornecedor"))
        if c and n:
            cadastro.setdefault(n, c)
    conn = db.get_connection()
    try:
        # 18/11/2026: 318 de 713 itens ficaram sem CNPJ na 1ª carga — fornecedores
        # fora da aba da planilha (EMMARKA, MTK, UNI HOSPITALAR...). As outras fontes
        # do banco conhecem esses nomes.
        for k, c in cadastro_do_banco(conn).items():
            cadastro.setdefault(k, c)
        _u, indice = L._universo(conn)
        agora = datetime.now().isoformat(timespec="seconds")
        gravar, vistas = [], set()
        fora, nao_med, sem_cnpj = 0, 0, 0
        for l in linhas:
            it = item_rn(l, cadastro)
            if it is None:
                continue
            if it["chave"] in vistas:
                continue
            vistas.add(it["chave"])
            if it["vigencia_fim"] < VIGENCIA_DESDE:
                fora += 1
                continue
            c = L.classificar(it, indice)
            if c is None:
                nao_med += 1
                continue
            sem_cnpj += not c["fornecedor_cnpj"]
            c["coletado_em"] = agora
            gravar.append(tuple(c.get(k) for k in L._COLS))
        anterior = int(db.get_meta(META_LINHAS, "0") or 0)
        if anterior and len(gravar) < anterior * QUEDA_MAXIMA:
            completo = False
            detalhe.append(f"leitura caiu de {anterior} para {len(gravar)} itens — não gravada")
            gravar = []
        with conn:
            if gravar:
                conn.executemany(L._SQL, gravar)
    finally:
        conn.close()
    if completo:
        db.set_meta(META_DIA, hoje.isoformat())
        db.set_meta(META_LINHAS, str(len(gravar)))
    res = {"completo": completo, "gravados": len(gravar), "fora_da_vigencia": fora, "nao_medicamento": nao_med,
           "sem_cnpj": sem_cnpj, "linhas_lidas": len(linhas), "detalhe": detalhe}
    logger.info("Atas RN: %s", res)
    return res
