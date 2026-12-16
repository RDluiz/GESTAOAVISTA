"""Ficha da molécula — "digito Bevacizumabe e vejo tudo" (pedido do Luiz, 09/11/2026).

Uma consulta só leitura que junta, para UM princípio ativo:

1. Marcas do catálogo (produtos_prioritarios) e quais delas nós vendemos.
2. Onde vendemos, por UF e por órgão — contratos E empenhos dos últimos 3
   anos. REGRA DO LUIZ: a marca do evento MAIS RECENTE (contrato assinado ou
   empenho cadastrado) é a "marca atual" da UF/órgão; as outras viram
   histórico. Não precisa estar vigente.
3. Laboratórios com que trabalhamos a molécula.
4. Concorrência: quem venceu as compras de órgãos públicos (portais
   estaduais/Compras.gov.br em dp_licitacao_itens, PNCP em pncp_cruzamentos,
   empenhos estaduais em dp_compras), com marca quando a fonte informa.
   Só a partir de 01/01/2025 (regra_historico_2025).
5. Preço lado a lado, por apresentação (mg totais do frasco/unidade).
6. Próximas compras: plano anual (dp_pca_itens) e editais abertos
   (pncp_oportunidades). Cada edital aberto diz se o ITEM desta molécula está
   no checklist do KPI — credenciamento pedido, autorização do laboratório
   (25/11/2026, ver `checklist_dos_editais`).

SEMPRE ATUAL SEM ROTINA: não há tabela intermediária. Tudo é lido na hora das
tabelas que as importações e rotinas já mantêm — entrou contrato, empenho ou
licitação nova, a próxima consulta já mostra.

ESCOPO E FILTROS: tudo que tem UF passa por `Filtro.permite` — escopo do
usuário, consultor escolhido (UFs + clientes específicos), estados marcados,
esfera e período (ver a classe Filtro). Lista com o sentinela de fail-closed
não casa nada. O catálogo de marcas não
tem UF e é igual para todos.

SILÊNCIO DA FONTE: tabela ausente ou erro de leitura vira `fontes[x].ok=False`
— a tela diz "fonte indisponível", nunca "zero".

PREÇO: cada fonte escreve a apresentação de um jeito ("25MG ML X4ML",
"400 MG 16 ML", "CONCENTRAÇÃO: 25 MG/ML" sem volume). Só entra na comparação o
preço cuja apresentação dá para reduzir a mg totais (`mg_total`); o resto
aparece na lista marcado como apresentação incerta e fica FORA das médias.
Preço < R$ 1 (lance simbólico de R$ 0,01 do PNCP) não é preço. Dentro de cada
apresentação, preço acima de 10x ou abaixo de 1/10 da mediana é "fora da curva"
e também sai das médias (continua na lista). 10x e não 4x: medido 09/11/2026,
o AVASTIN (referência) custa ~6x o biossimilar na mesma apresentação — com 4x
o preço de referência sumia da comparação. Por isso o preço também sai POR
MARCA, que é o que separa referência de biossimilar.
"""
from __future__ import annotations

import json
import logging
import re
import math
import statistics
from functools import lru_cache
from datetime import date, datetime

from . import identidade_compra as _I
from . import molecula_norm as M
from .apresentacao import analisar, extrair_volume_ml

logger = logging.getLogger("oncoprod.molecula_ficha")

INICIO_EXTERNO = "2025-01-01"
PRECO_MINIMO = 1.0
FATOR_CURVA = 10.0
LIMITE_LINHAS = 400
LIMITE_VENCEDORES = 1000

ROTULO_FONTE = {
    "pb_compras": "Compras PB", "se_comprasnet": "ComprasNet SE", "tce_rs_licitacon": "LicitaCon TCE-RS",
    "compras_gov": "Compras.gov.br", "comprasgov_preco": "Compras.gov.br (pesquisa de preço)",
}


# ── utilitários ──────────────────────────────────────────────────────────────

def _raiz_oncoprod() -> str:
    from .dados_publicos.comum import CNPJ_ONCOPROD_RAIZ
    return CNPJ_ONCOPROD_RAIZ


def _dig(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def _num(v) -> float:
    """Número de célula: aceita 1234.5, '1234.5' e 'R$ 1.234,50'."""
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v) if v == v else 0.0  # NaN -> 0
    s = str(v).replace("R$", "").strip()
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _data_iso(v) -> str:
    """'dd/mm/aaaa', 'aaaa-mm-dd[ hh:mm:ss]' -> 'aaaa-mm-dd'; inválida -> ''."""
    s = str(v or "").strip()
    if not s or s.lower() in ("nan", "none", "nat"):
        return ""
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    return m.group(0) if m else ""


def _tabela_existe(conn, nome: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone() is not None


def _conn(db):
    conn = db.get_connection()
    conn.create_function("NORM", 1, lambda s: M.norm(s or ""), deterministic=True)
    return conn


# ── molécula ─────────────────────────────────────────────────────────────────

@lru_cache(maxsize=20000)
def chave_molecula(texto: str) -> str:
    """Chave da molécula (base sem sal; associação vira 'A|B'). A MESMA de
    `contratos_mercado.chave_do_principio`, que é a de dp_licitacao_itens."""
    from .dados_publicos.contratos_mercado import chave_do_principio
    return chave_do_principio(M.norm(texto or "").strip())


class _Casador:
    """Diz se o princípio ativo de uma linha é a molécula pedida.

    'exata'      — mesma chave (BEVACIZUMABE == BEVACIZUMABE);
    'associacao' — a molécula é um dos componentes (PERTUZUMABE|TRASTUZUMABE
                   para TRASTUZUMABE). Entra, marcada. Regra irmã de
                   associacao_conta_como_achado.
    None         — outra molécula (TRASTUZUMABE ENTANSINA não é TRASTUZUMABE).
    """

    def __init__(self, chave: str):
        self.chave = chave
        self._cache: dict[str, str | None] = {}

    def __call__(self, pa) -> str | None:
        s = str(pa or "")
        if s not in self._cache:
            k = chave_molecula(s)
            if not k or not self.chave:
                r = None
            elif k == self.chave:
                r = "exata"
            elif self.chave in k.split("|"):
                r = "associacao"
            else:
                r = None
            self._cache[s] = r
        return self._cache[s]

    def chave_pronta(self, k) -> str | None:
        """Mesma regra, para colunas que JÁ guardam a chave (molecula_chave)."""
        k = str(k or "")
        if not k or not self.chave:
            return None
        if k == self.chave:
            return "exata"
        return "associacao" if self.chave in k.split("|") else None

    def like(self) -> str:
        """Pré-filtro SQL (sobre NORM(coluna)): o token mais longo da chave."""
        toks = [t for parte in self.chave.split("|") for t in parte.split()]
        return f"%{max(toks, key=len)}%" if toks else "%"


def _tokens_base(chave: str) -> set:
    return {t for parte in chave.split("|") for t in parte.split()}


def marca_do_produto(produto: str, chave: str) -> str:
    """Marca = 1ª palavra do nome do produto ('VEGZELMA 25MG ML ...').
    Se a 1ª palavra é a própria molécula, o produto é genérico."""
    toks = re.findall(r"[A-Z][A-Z0-9-]{2,}", M.norm(produto or ""))
    if not toks:
        return ""
    if toks[0] in _tokens_base(chave):
        return "GENÉRICO"
    return toks[0]


# ── apresentação / preço ────────────────────────────────────────────────────

_RE_CONC = re.compile(r"(\d+(?:[.,]\d+)?)\s*MG\s*/?\s*ML")
_RE_DOSE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(MG|G|MCG|UI)(?![A-Z])")


def _mg_um_texto(texto: str) -> float | None:
    t = M.norm(texto or "")
    if not t:
        return None
    conc = _RE_CONC.search(t)
    vol = extrair_volume_ml(t)
    if conc:
        c = float(conc.group(1).replace(",", "."))
        return round(c * vol, 4) if vol else None
    if not _RE_DOSE.search(t):
        return None
    a = analisar(t)
    return float(a.dose_mg) if a.dose_mg else None


def mg_total(texto: str, extra: str = "") -> float | None:
    """mg totais por unidade vendida (frasco, comprimido...). None = incerto.

    'VEGZELMA 25MG ML ... X4ML' -> 100 · 'AVASTIN 400 MG 16 ML' -> 400 ·
    'CONCENTRAÇÃO: 25 MG/ML' sem volume -> None (a não ser que `extra`, ex.
    a marca informada 'ABEVMY 400MG', diga a dose)."""
    v = _mg_um_texto(texto)
    if v is None and extra:
        v = _mg_um_texto(extra)
    return v


def rotulo_apresentacao(mg: float | None) -> str:
    if mg is None:
        return ""
    if mg >= 1000 and mg % 1000 == 0:
        return f"{int(mg // 1000)} g"
    return f"{int(mg) if float(mg).is_integer() else round(mg, 2)} mg"


def _r2(x: float) -> float:
    """Meio centavo para cima — a MESMA conta de Math.round(x*100)/100 do JS
    (utils/moleculaPreco.js). O round() do Python arredonda ,5 para o par e
    as duas telas divergiam no centavo (medido: 708,58 x 708,59)."""
    return math.floor(x * 100 + 0.5) / 100


def _estat(valores: list[float]) -> dict:
    if not valores:
        return {"n": 0}
    return {"n": len(valores), "min": _r2(min(valores)), "mediana": _r2(statistics.median(valores)),
            "max": _r2(max(valores))}


# ── 1. catálogo ─────────────────────────────────────────────────────────────

def _labs_conhecidos(conn, chave_like: str) -> set:
    labs = set()
    for sql in ("SELECT DISTINCT laboratorio FROM contratos",):
        try:
            labs |= {M.norm(r[0]).strip() for r in conn.execute(sql) if r[0]}
        except Exception:  # noqa: BLE001
            pass
    if _tabela_existe(conn, "cache_reservas"):
        labs |= {M.norm(r[0]).strip() for r in conn.execute('SELECT DISTINCT "INDUSTRIA" FROM cache_reservas') if r[0]}
    return {l for l in labs if l}


def _parece_lab(nome: str, labs: set) -> bool:
    n = M.norm(nome or "").strip()
    if not n:
        return False
    if re.search(r"\b(LTDA|S\.?A\.?|FARMAC|LABORAT|DISTRIB|INDUSTRIA)\b", n):
        return True
    return n in labs or n.split()[0] in {l.split()[0] for l in labs}


def catalogo(conn, casa: _Casador) -> tuple[list, list]:
    """Marcas do catálogo. Corrige a TROCA de colunas que a planilha do
    LICITASYS tem em algumas linhas (medido 09/11/2026: 'laboratório=ABEVMY,
    marca=BIOCON') — sem apagar o dado original, que vai junto."""
    if not _tabela_existe(conn, "produtos_prioritarios"):
        return [], []
    rows = conn.execute(
        "SELECT status, nome, laboratorio, principio_ativo, molecula, marca, apresentacao, monitorar "
        "FROM produtos_prioritarios WHERE NORM(COALESCE(molecula,'')||' '||COALESCE(principio_ativo,'')) LIKE ?",
        (casa.like(),)).fetchall()
    labs = _labs_conhecidos(conn, casa.like())
    base = _tokens_base(casa.chave)
    out, avisos = [], []
    for status, nome, lab, pa, mol, marca, apres, monit in rows:
        tipo = casa(pa) or casa(mol)
        if not tipo:
            continue
        prefixo = M.norm(str(nome or "").split("|")[0]).strip()
        m_col, l_col = (marca or "").strip(), (lab or "").strip()
        trocado = False
        if prefixo and prefixo.split()[0] not in base:
            marca_ok = prefixo
            lab_ok = l_col
        elif M.norm(m_col).strip().split()[:1] and M.norm(m_col).split()[0] in base:
            marca_ok, lab_ok = "GENÉRICO", l_col
        elif _parece_lab(m_col, labs) and not _parece_lab(l_col, labs):
            marca_ok, lab_ok, trocado = M.norm(l_col), m_col, True
        else:
            marca_ok, lab_ok = M.norm(m_col), l_col
        if trocado:
            avisos.append(f"Catálogo com marca e laboratório trocados: '{nome}'")
        out.append({"marca": marca_ok.strip(), "laboratorio": lab_ok, "apresentacao": apres or "",
                    "mg": mg_total(f"{apres or ''} {nome or ''}"), "status": status or "",
                    "ativo": str(status or "").strip().upper() == "ATIVO", "nome": nome or "",
                    "monitorar": bool(monit), "associacao": tipo == "associacao", "colunas_trocadas": trocado})
    return out, avisos


# ── 2/3. nossos contratos e empenhos ────────────────────────────────────────

def _menos_meses(d: date, meses: int) -> str:
    a, m = divmod(d.year * 12 + d.month - 1 - meses, 12)
    from calendar import monthrange
    return date(a, m + 1, min(d.day, monthrange(a, m + 1)[1])).isoformat()


def _norm_org(s) -> str:
    return re.sub(r"\s+", " ", M.norm(s or "")).strip()


class Filtro:
    """Filtros da tela (pedido do Luiz, 09/11/2026) — TODOS os blocos com UF
    passam por `permite`.

    ufs        — None = irrestrito; conjunto = só essas (escopo do usuário ∩
                 consultor escolhido ∩ estados marcados). Vazio = nada.
    ufs_chips  — os estados marcados na tela (None = nenhum marcado).
    proprios   — clientes específicos do consultor (consultor só-de-clientes,
                 ex. ROBERTA): passam mesmo fora das UFs dele — mesma regra de
                 app/filtros.py::aplicar_filtro_consultor —, mas respeitam os
                 estados marcados.
    outros     — clientes alocados a OUTRO consultor: saem.
    esferas    — {'E','M','F','X'}; X = não identificada (nunca some calada).
    meses_nossos   — 12, 24 ou 36 (padrão) para contratos/empenhos.
    meses_externos — None (desde 2025, regra_historico_2025), 6 ou 12.
    """

    def __init__(self, ufs=None, ufs_chips=None, esferas=None, meses_nossos=36, meses_externos=None,
                 clientes_proprios=(), clientes_outros=(), hoje: date | None = None, com_kpi: bool = True):
        self.ufs = None if ufs is None else {str(u).upper() for u in ufs}
        self.ufs_chips = None if not ufs_chips else {str(u).upper() for u in ufs_chips}
        self.esferas = None if not esferas else {str(e).upper() for e in esferas}
        self.meses_nossos = meses_nossos if meses_nossos in (12, 24, 36) else 36
        self.meses_externos = meses_externos if meses_externos in (6, 12) else None
        self.proprios = {_norm_org(c) for c in clientes_proprios if c}
        self.outros = {_norm_org(c) for c in clientes_outros if c} - self.proprios
        self.hoje = hoje or date.today()
        self.esf: "_Esferas | None" = None
        #: módulo KPI ligado (MODULO_KPI) — desligado, os editais não dizem nada do checklist
        self.com_kpi = bool(com_kpi)

    @property
    def restrito(self) -> bool:
        return self.ufs is not None or bool(self.proprios) or bool(self.outros)

    @property
    def ufs_sql(self):
        # Cliente próprio pode estar FORA das UFs do consultor: o recorte por UF
        # não pode ir para o SQL nesse caso (o Python decide em `permite`).
        if self.proprios:
            return None if self.ufs_chips is None else self.ufs_chips
        return self.ufs

    @property
    def corte_nossos(self) -> str:
        return _menos_meses(self.hoje, self.meses_nossos)

    @property
    def corte_externos(self) -> str:
        if self.meses_externos is None:
            return INICIO_EXTERNO
        return max(INICIO_EXTERNO, _menos_meses(self.hoje, self.meses_externos))

    def permite(self, uf, orgao, esfera=None) -> bool:
        uf = (uf or "").upper()
        o = _norm_org(orgao)
        if o in self.outros:
            return False
        if self.esferas is not None and (esfera or "X") not in self.esferas:
            return False
        if self.ufs_chips is not None and uf not in self.ufs_chips:
            return False
        if self.ufs is None or uf in self.ufs:
            return True
        return o in self.proprios


# Esfera pelo NOME do órgão — usada só quando o CNPJ não está em
# pncp_orgao_esfera (cobre ~40% dos nossos clientes, medido 09/11/2026).
# Ordem importa: federal antes de estadual ("HOSP DAS CLIN DA UNIV FED"),
# municipal antes de estadual ("SECR MUNIC ... DO ESTADO"). Não casou = X.
_RE_FEDERAL = re.compile(
    r"\b(EBSERH|EBSE|EMP(RESA)? BRASILEIRA DE SERV\w*|UNIVERSIDADE FEDERAL|UNIV FED\w*|MINIST\w*|COMANDO|"
    r"MARINHA|EXERCITO|AERONAUTICA|MILITAR|NAVAL|INSTITUTO NACIONAL|FIOCRUZ|FEDERAL|DEPART DE LOG\w*|"
    r"HOSPITAL UNIVERSITARIO|HOSP UNIV|INCA|GUARNICAO|NACIONAL)\b")
_RE_MUNICIPAL = re.compile(r"\b(MUNICIPIO|MUNICIPAL|MUNIC|PREFEITURA|PREF|CONSORCIO|INTERMUNICIPAL)\b")
_RE_ESTADUAL = re.compile(
    r"\b(ESTADO|ESTADUAL|EST|ESTDE|SES|SESA|SESAP|SESAU|GOVERNO|GOVDO|UNIV EST|UNIVERSIDADE ESTADUAL|"
    r"DISTRITO FEDERAL|DRS|DEPTO REG\w*|DEPARTAMENTO REGIONAL)\b")


def esfera_por_nome(nome) -> str:
    n = _norm_org(nome)
    if not n:
        return "X"
    if _RE_FEDERAL.search(n) and "DISTRITO FEDERAL" not in n:
        return "F"
    if _RE_MUNICIPAL.search(n):
        return "M"
    if _RE_ESTADUAL.search(n):
        return "E"
    return "X"


class _Esferas:
    """Esfera do órgão: 1º pelo cadastro do PNCP (pncp_orgao_esfera, por CNPJ),
    2º pelo nome. DF conta como estadual (decisão do Luiz, esfera_orgao.py)."""

    def __init__(self, conn):
        self.por_cnpj: dict[str, str] = {}
        if _tabela_existe(conn, "pncp_orgao_esfera"):
            for cnpj, esf in conn.execute("SELECT cnpj, esfera FROM pncp_orgao_esfera"):
                if esf:
                    self.por_cnpj[_dig(cnpj)] = {"D": "E", "U": "F"}.get(str(esf).upper(), str(esf).upper())

    def de(self, cnpj, nome) -> str:
        e = self.por_cnpj.get(_dig(cnpj)[:14])
        return e if e in ("E", "M", "F") else esfera_por_nome(nome)


def _f(ufs) -> Filtro:
    return ufs if isinstance(ufs, Filtro) else Filtro(ufs=ufs)


def _filtro_uf(ufs, col: str) -> tuple[str, list]:
    if isinstance(ufs, Filtro):
        ufs = ufs.ufs_sql
    if ufs is None:
        return "", []
    if not ufs:
        return " AND 0", []
    return f" AND UPPER({col}) IN ({','.join('?' * len(ufs))})", [u.upper() for u in ufs]


def nossos_eventos(conn, casa: _Casador, ufs, hoje: date, fontes: dict) -> list[dict]:
    f = _f(ufs)
    f.esf = f.esf or _Esferas(conn)
    corte = f.corte_nossos
    eventos: list[dict] = []
    cnpj_do_contrato: dict = {}
    # contratos
    try:
        w, a = _filtro_uf(ufs, "uf_cliente")
        rows = conn.execute(
            "SELECT uf_cliente, orgao, cnpj, contrato, descricao, laboratorio, principio_ativo, data_contrato, "
            "vigencia, qtd_contratada, valor_unt, vl_total, faturado, saldo, item FROM contratos "
            "WHERE NORM(principio_ativo) LIKE ?" + w, [casa.like()] + a).fetchall()
        n = 0
        for (uf, orgao, cnpj, contrato, desc, lab, pa, dc, vig, qtd, vu, vt, fat, saldo, item) in rows:
            tipo = casa(pa)
            d = _data_iso(dc)
            if not tipo or not d or d < corte:
                continue
            cnpj_do_contrato[((uf or "").upper(), str(contrato or ""))] = cnpj
            esf = f.esf.de(cnpj, orgao)
            if not f.permite(uf, orgao, esf):
                continue
            n += 1
            eventos.append({
                "fonte": "contrato", "esfera": esf, "data": d, "uf": (uf or "").upper(), "orgao": orgao or "", "cnpj": _dig(cnpj),
                "contrato": str(contrato or ""), "produto": desc or "", "marca": marca_do_produto(desc, casa.chave),
                "laboratorio": (lab or "").strip().upper(), "associacao": tipo == "associacao",
                "vigencia": _data_iso(vig), "qtd": _num(qtd), "preco": _num(vu), "valor": _num(vt),
                "faturado_qtd": _num(fat), "saldo_qtd": _num(saldo), "mg": mg_total(desc), "item": str(item or ""),
                "empenho": ""})
        fontes["contratos"] = {"ok": True, "linhas": n}
    except Exception as e:  # noqa: BLE001
        logger.warning("ficha: contratos indisponível: %s", e)
        fontes["contratos"] = {"ok": False, "erro": "contratos indisponível"}
    # empenhos (Relatório de reservas)
    if not _tabela_existe(conn, "cache_relatorio_final"):
        fontes["empenhos"] = {"ok": False, "erro": "relatório de reservas ainda não importado"}
        return eventos
    try:
        w, a = _filtro_uf(ufs, '"UF"')
        rows = conn.execute(
            'SELECT "UF", "ORGÃO", "Nº CONTRATO", "PRODUTO", "LABORATÓRIO", "PRINC. ATIVO", "EMPENHO", '
            '"QTDE EMPENHO", "VALOR TOTAL", "CAD EMPENHO", "DATA PEDIDO" FROM cache_relatorio_final '
            'WHERE NORM("PRINC. ATIVO") LIKE ?' + w, [casa.like()] + a).fetchall()
        vistos, n = set(), 0
        for (uf, orgao, contrato, prod, lab, pa, emp, qtd, valor, cad, ped) in rows:
            tipo = casa(pa)
            d = _data_iso(cad) or _data_iso(ped)
            if not tipo or not d or d < corte:
                continue
            chave = (uf, contrato, prod, emp)
            if chave in vistos:  # o Relatório repete o empenho por pedido de venda
                continue
            vistos.add(chave)
            esf = f.esf.de(cnpj_do_contrato.get(((uf or "").upper(), str(contrato or "")), ""), orgao)
            if not f.permite(uf, orgao, esf):
                continue
            n += 1
            q, v = _num(qtd), _num(valor)
            eventos.append({
                "fonte": "empenho", "esfera": esf, "data": d, "uf": (uf or "").upper(), "orgao": orgao or "", "cnpj": "",
                "contrato": str(contrato or ""), "produto": prod or "", "marca": marca_do_produto(prod, casa.chave),
                "laboratorio": (lab or "").strip().upper(), "associacao": tipo == "associacao", "vigencia": "",
                "qtd": q, "preco": round(v / q, 2) if q else 0.0, "valor": v, "faturado_qtd": 0.0,
                "saldo_qtd": 0.0, "mg": mg_total(prod), "item": "", "empenho": str(emp or "")})
        fontes["empenhos"] = {"ok": True, "linhas": n}
    except Exception as e:  # noqa: BLE001
        logger.warning("ficha: relatório indisponível: %s", e)
        fontes["empenhos"] = {"ok": False, "erro": "relatório de reservas indisponível"}
    return eventos


def _ordem(ev: dict):
    # Mais recente vence; no MESMO dia o empenho vence o contrato (confirma o
    # que foi de fato pedido).
    return (ev["data"], 1 if ev["fonte"] == "empenho" else 0)


def _industrias(conn, produtos: set) -> dict:
    """produto -> indústrias da reserva (resolve MYLAN no contrato x BIOCON na reserva)."""
    if not produtos or not _tabela_existe(conn, "cache_reservas"):
        return {}
    out: dict = {}
    lista = sorted(produtos)
    for i in range(0, len(lista), 400):
        parte = lista[i:i + 400]
        for p, ind in conn.execute(
                f'SELECT DISTINCT "PRODUTO", "INDUSTRIA" FROM cache_reservas WHERE "PRODUTO" IN ({",".join("?" * len(parte))})',
                parte):
            if ind:
                out.setdefault(p, set()).add(str(ind).strip().upper())
    return out


def mapa_ufs(eventos: list[dict]) -> list[dict]:
    """Por UF: marca atual (evento mais recente), marcas de 3 anos e órgãos."""
    por_uf: dict[str, list] = {}
    for ev in eventos:
        por_uf.setdefault(ev["uf"], []).append(ev)
    out = []
    for uf, evs in por_uf.items():
        evs = sorted(evs, key=_ordem, reverse=True)
        atual = evs[0]
        marcas: dict[str, dict] = {}
        for ev in evs:
            m = marcas.setdefault(ev["marca"], {
                "marca": ev["marca"], "laboratorio": ev["laboratorio"], "ultima_data": ev["data"],
                "ultima_fonte": ev["fonte"], "contratos": set(), "empenhos": set(), "qtd_contratada": 0.0,
                "vl_contratado": 0.0, "faturado_qtd": 0.0, "vl_faturado": 0.0, "saldo_qtd": 0.0,
                "preco_recente": None, "apresentacao_recente": "", "associacao": False})
            m["associacao"] = m["associacao"] or ev["associacao"]
            if ev["fonte"] == "contrato":
                m["contratos"].add(ev["contrato"])
                m["qtd_contratada"] += ev["qtd"]
                m["vl_contratado"] += ev["valor"]
                m["faturado_qtd"] += ev["faturado_qtd"]
                m["vl_faturado"] += ev["faturado_qtd"] * ev["preco"]
                m["saldo_qtd"] += ev["saldo_qtd"]
            elif ev["empenho"]:
                m["empenhos"].add(ev["empenho"])
            if m["preco_recente"] is None and ev["preco"] >= PRECO_MINIMO:
                m["preco_recente"] = round(ev["preco"], 2)
                m["apresentacao_recente"] = rotulo_apresentacao(ev["mg"])
        orgaos: dict[str, dict] = {}
        for ev in evs:
            k = M.norm(ev["orgao"]).strip()
            o = orgaos.get(k)
            if o is None:
                orgaos[k] = {"orgao": ev["orgao"], "esfera": ev.get("esfera", "X"), "marca_atual": ev["marca"],
                             "laboratorio": ev["laboratorio"],
                             "data": ev["data"], "fonte": ev["fonte"], "contrato": ev["contrato"],
                             "marcas": [ev["marca"]]}
            elif ev["marca"] not in o["marcas"]:
                o["marcas"].append(ev["marca"])
            # Valores por órgão E marca: a tela soma isto quando filtra por
            # órgão/marca, para os cartões baterem com o que está à vista.
            v = orgaos[k].setdefault("valores", {}).setdefault(ev["marca"], {"vl_contratado": 0.0, "vl_faturado": 0.0})
            if ev["fonte"] == "contrato":
                v["vl_contratado"] = round(v["vl_contratado"] + ev["valor"], 2)
                v["vl_faturado"] = round(v["vl_faturado"] + ev["faturado_qtd"] * ev["preco"], 2)
        lista_m = []
        for m in marcas.values():
            m["contratos"] = len(m["contratos"])
            m["empenhos"] = len(m["empenhos"])
            for c in ("qtd_contratada", "vl_contratado", "faturado_qtd", "vl_faturado", "saldo_qtd"):
                m[c] = round(m[c], 2)
            lista_m.append(m)
        lista_m.sort(key=lambda m: m["ultima_data"], reverse=True)
        out.append({
            "uf": uf, "marca_atual": atual["marca"], "laboratorio_atual": atual["laboratorio"],
            "data_atual": atual["data"], "fonte_atual": atual["fonte"], "orgao_atual": atual["orgao"],
            "contrato_atual": atual["contrato"], "marcas": lista_m,
            "outras_marcas": [m["marca"] for m in lista_m if m["marca"] != atual["marca"]],
            "orgaos": sorted(orgaos.values(), key=lambda o: o["data"], reverse=True),
            "vl_contratado": round(sum(m["vl_contratado"] for m in lista_m), 2),
            "vl_faturado": round(sum(m["vl_faturado"] for m in lista_m), 2),
        })
    out.sort(key=lambda u: u["uf"])
    return out


def laboratorios(eventos: list[dict], industrias: dict, cat: list) -> list[dict]:
    labs: dict[str, dict] = {}
    for ev in eventos:
        l = labs.setdefault(ev["laboratorio"] or "—", {
            "laboratorio": ev["laboratorio"] or "—", "marcas": set(), "ufs": set(), "contratos": set(),
            "vl_contratado": 0.0, "vl_faturado": 0.0, "ultima_data": "", "industria_reserva": set()})
        l["marcas"].add(ev["marca"])
        l["ufs"].add(ev["uf"])
        if ev["fonte"] == "contrato":
            l["contratos"].add((ev["uf"], ev["contrato"]))
            l["vl_contratado"] += ev["valor"]
            l["vl_faturado"] += ev["faturado_qtd"] * ev["preco"]
        l["ultima_data"] = max(l["ultima_data"], ev["data"])
        for ind in industrias.get(ev["produto"], ()):
            if ind != l["laboratorio"]:
                l["industria_reserva"].add(ind)
    out = []
    for l in labs.values():
        out.append({**l, "marcas": sorted(l["marcas"]), "ufs": sorted(l["ufs"]), "contratos": len(l["contratos"]),
                    "vl_contratado": round(l["vl_contratado"], 2), "vl_faturado": round(l["vl_faturado"], 2),
                    "industria_reserva": sorted(l["industria_reserva"]), "vendemos": True})
    vendidas = {M.norm(l["laboratorio"]) for l in out}
    for c in cat:
        nl = M.norm(c["laboratorio"]).strip()
        if nl and nl not in vendidas and not any(v.split()[0] in nl.split() for v in vendidas if v):
            vendidas.add(nl)
            out.append({"laboratorio": c["laboratorio"], "marcas": [c["marca"]], "ufs": [], "contratos": 0,
                        "vl_contratado": 0.0, "vl_faturado": 0.0, "ultima_data": "", "industria_reserva": [],
                        "vendemos": False})
    out.sort(key=lambda l: (-l["vl_contratado"], l["laboratorio"]))
    return out


# ── 4. concorrência ─────────────────────────────────────────────────────────

#: Palavras do campo livre "marca" das compras que NÃO são marca (embalagem,
#: registro ANVISA, unidade, origem). Medido em dp_licitacao_itens, 09/11/2026:
#: "RMS 1166400010016/CX C/1", "100 MG PO LIOF SOL I", "BIOCON/ABEVMY 400MG/PRODUTO IMPORTADO".
NAO_MARCA = frozenset({
    "RMS", "REG", "REGISTRO", "ANVISA", "CAIXA", "SOL", "INJ", "DIL", "INF", "PRODUTO", "IMPORTADO",
    "NACIONAL", "GENERICO", "SIMILAR", "REFERENCIA", "LTDA", "COMERCIO", "DISTRIBUIDORA", "BRASIL",
    "INDUSTRIA", "HEALTHCARE", "PHARMA", "FARMA", "UNIDADE", "MARCA", "FABRICANTE", "NAO", "INFORMADO",
    "CONFORME", "EDITAL", "PROPOSTA", "VIDE", "ANEXO", "COM", "PARA", "MG", "MCG", "ML", "UI", "PO", "FA",
    "AMP", "CX", "UND", "UN", "TIPO", "USO", "VIA", "OUTROS", "DIVERSOS", "BIOSSIMILAR", "ORIGINAL",
})
#: Começos de palavra de forma/apresentação ("INJETA", "LIOF", "SERINGA", "FRASCO-AMPOLA").
PREFIXOS_FORMA = ("INJ", "LIOF", "APRES", "FRASC", "SERING", "CONCENT", "PREENC", "COMPR", "CAPS",
                  "SOLU", "BIOLOG", "AMPOL", "CONTEM", "PREFIL", "DILU", "INFUS", "SUSP", "XAROP",
                  "POMAD", "CREME", "GOTA", "ENVELOP", "BOLSA", "FARMAC", "LABORAT", "COMERC", "DISTRIB")
#: Laboratórios que aparecem no campo "marca" e não estão nas nossas tabelas.
LABS_COMUNS = frozenset({
    "BIONOVIS", "AMGEN", "DAIICHI", "SANKYO", "BIOEPIS", "SAMSUNG", "SANDOZ", "EUROFARMA", "HYPERA", "BLAU",
    "CRISTALIA", "LIBBS", "EMS", "ACHE", "MERCK", "ASTRAZENECA", "JANSSEN", "BAYER", "SANOFI", "ABBVIE",
    "LILLY", "BMS", "BRISTOL", "TAKEDA", "BIOMM", "TEVA", "ZYDUS", "REDDY", "ACCORD", "GLENMARK", "INTAS",
    "HETERO", "CIPLA", "LUPIN", "FRESENIUS", "BAXTER", "HOSPIRA", "MYLAN", "VIATRIS", "BIOCON", "CELLTRION",
    "ORGANON", "GSK", "GLAXO", "GLAXOSMITHKLINE", "NOVO", "NORDISK", "ASTELLAS", "BOEHRINGER", "SERVIER",
    "IPSEN", "CHIESI", "UCB", "BIOGEN", "GILEAD", "MSD", "ZODIAC", "APSEN", "GERMED", "PRATI", "MEDLEY",
    "BIOLAB", "ROCHE", "PFIZER", "NOVARTIS", "TEUTO", "UNIAO", "QUIMICA", "BIOLOGICS", "DR",
})


def _toks_marca(texto: str) -> list[str]:
    return [tk for tk in re.findall(r"[A-Z]{2,}", M.norm(texto or ""))]


def _e_forma(tk: str) -> bool:
    return tk in NAO_MARCA or tk.startswith(PREFIXOS_FORMA)


def _marca_informada(texto: str, marcas_conhecidas: set, labs: set, chave: str,
                     moleculas: frozenset = frozenset()) -> tuple[str, str]:
    """(marca, laboratório) lidos do campo livre "marca" da compra. CONSERVADOR:
    na dúvida devolve '' (a tela mostra o texto original), nunca um chute.

    'MVASI/AMGEN/1024...'      -> ('MVASI', 'AMGEN')
    'BIOCON/ABEVMY 400MG'      -> ('ABEVMY', 'BIOCON')   marca conhecida vence
    'HERCEPTI' (cortado)       -> ('HERCEPTIN', '')      prefixo de marca conhecida
    'CELLTRION-RMS ...'        -> ('', 'CELLTRION')      só laboratório
    '100 MG PO LIOF SOL I'     -> ('', '')               só apresentação
    'BEVACIZUMABE'             -> ('GENÉRICO', '')
    Marca desconhecida só é aceita se for a 1ª palavra do campo — é onde o
    fornecedor escreve a marca ('MVASI/AMGEN', 'BEVANOVIS 100MG')."""
    toks = _toks_marca(texto)
    if not toks:
        return "", ""
    base = _tokens_base(chave)
    labs1 = {l.split()[0] for l in labs if l} | LABS_COMUNS
    lab = next((tk for tk in toks if tk in labs1), "")
    for tk in toks:
        for m in marcas_conhecidas:
            if tk == m or (len(tk) >= 6 and (m.startswith(tk) or tk.startswith(m))):
                return m, lab
    primeiro = toks[0]
    if (len(primeiro) >= 4 and not _e_forma(primeiro) and primeiro not in labs1 and primeiro not in moleculas
            and not any(b.startswith(primeiro) or primeiro.startswith(b[:6]) for b in base)):
        return primeiro, lab
    if any(any(b.startswith(tk) or tk.startswith(b[:6]) for b in base) for tk in toks if len(tk) >= 6):
        return "GENÉRICO", lab
    return "", lab


def palavras_de_molecula(conn) -> frozenset:
    """Todas as palavras de nome de molécula do catálogo e dos contratos —
    'PERTUZUMABE' no campo marca é a associação (PHESGO), não uma marca."""
    out = set()
    for sql in ("SELECT DISTINCT molecula FROM produtos_prioritarios", "SELECT DISTINCT principio_ativo FROM contratos"):
        try:
            for (v,) in conn.execute(sql):
                out |= {t for t in re.findall(r"[A-Z]{6,}", M.norm(v or ""))}
        except Exception:  # noqa: BLE001
            pass
    return frozenset(out)


def irmas(conn, casa: _Casador) -> tuple[set, set]:
    """Marcas e palavras das moléculas IRMÃS (TRASTUZUMABE DERUXTECANA/ENHERTU
    para TRASTUZUMABE). Medido 09/11/2026: a fonte estadual classifica compras
    de Enhertu e Kadcyla como 'TRASTUZUMABE' — sem esta trava, elas entrariam
    como concorrência e puxariam o preço."""
    marcas, palavras = set(), set()
    if not _tabela_existe(conn, "produtos_prioritarios"):
        return marcas, palavras
    base = _tokens_base(casa.chave)
    for mol, nome, marca in conn.execute(
            "SELECT molecula, nome, marca FROM produtos_prioritarios WHERE NORM(molecula) LIKE ?", (casa.like(),)):
        if casa(mol):
            continue
        k = chave_molecula(mol or "")
        palavras |= {t[:7] for t in _tokens_base(k) if t not in base and len(t) >= 6}
        prefixo = M.norm(str(nome or "").split("|")[0]).strip()
        for cand in (prefixo, M.norm(marca or "").strip()):
            if cand and cand.split()[0] not in base:
                marcas.add(cand.split()[0])
    return marcas - {""}, palavras


def _e_irma(texto: str, marcas_irmas: set, palavras_irmas: set) -> bool:
    toks = _toks_marca(texto)
    if any(tk in marcas_irmas for tk in toks):
        return True
    return any(tk.startswith(p) or (len(tk) >= 6 and p.startswith(tk)) for tk in toks for p in palavras_irmas)


def _fracoes_do_rateio(rateio_json) -> dict:
    """{molécula: fração} gravada em dp_compras.rateio_json; {} se não houver/ilegível."""
    try:
        f = json.loads(rateio_json or "{}").get("fracoes") or {}
        return {str(k): float(v) for k, v in f.items()}
    except (TypeError, ValueError, AttributeError):
        return {}


def _parte_da_molecula(mols: list, rateio_json, casa: _Casador) -> tuple[float, bool]:
    """(fração do empenho que é DESTA molécula, se o empenho foi dividido).

    CORRIGIDO em 15/12/2026: a ficha somava o `valor` inteiro do empenho em CADA
    molécula citada — o empenho 16092 da SES-PB (Calquence + Tagrisso, R$ 784.221,60)
    entrava inteiro no acalabrutinibe e no osimertinibe. A fração vem do rateio já
    gravado (valor por item, preço de referência ou divisão igual — mesma regra de
    `dados_publicos/consultas.py`); sem rateio legível, divisão igual."""
    fr = _fracoes_do_rateio(rateio_json)
    n = len(mols) or 1
    parte = sum(fr.get(m, 1.0 / n) for m in mols if casa.chave_pronta(chave_molecula(m)))
    return min(parte, 1.0), n > 1


def selo_do_grupo(estimado: bool, nao_atribuido: float, valor: float | None = None) -> str:
    """Selo de confiança do grupo de empenhos (15/12/2026): "confirmado" (o texto cita a molécula),
    "estimado" (parte do empenho veio de rateio por divisão igual) ou "nao_atribuido" (nada do que o
    fornecedor recebeu neste processo pôde ser ligado a esta molécula: valor líquido 0 e há empenho do mesmo
    processo sem molécula). `valor=None` = há valor atribuído. O NÚMERO nunca muda: o selo só diz de onde ele vem."""
    if nao_atribuido and nao_atribuido > 0 and valor is not None and valor <= 0.005:
        return "nao_atribuido"
    return "estimado" if estimado else "confirmado"


def totais_contratados(linhas: list) -> dict:
    """Valor total CONTRATADO do item, por UF, de TODOS os fornecedores (a Oncoprod entra, separada).

    PEDIDO do Luiz em 15/12/2026: saber o tamanho do item no estado, não só o preço e quem
    ganhou. Valor da linha = quantidade × preço unitário homologado. Não soma linha sem preço
    ou sem quantidade (conta em `sem_valor`). `registro_preco` separa o TETO de uma ata (o
    estado pode não comprar tudo) da contratação direta/compra firme. Não é o gasto: o gasto
    é o empenhado (seção "Empenhos dos estados")."""
    por_uf: dict = {}
    sem_valor = 0
    mesma_qtd: dict = {}          # (uf, fornecedor, quantidade) -> [(numero, valor)]
    for r in linhas:
        q, p = _num(r.get("quantidade")), r.get("preco")
        if not p or q <= 0:
            sem_valor += 1
            continue
        v = q * p
        g = por_uf.setdefault(r["uf"], {"uf": r["uf"], "valor": 0.0, "valor_nosso": 0.0, "valor_outros": 0.0,
                                        "valor_ata": 0.0, "valor_licitacao": 0.0, "valor_direta": 0.0,
                                        "valor_contrato": 0.0, "itens_direta": 0, "itens": 0,
                                        "fornecedores": set()})
        tipo = r.get("tipo_contratacao") or "licitacao"
        g["valor_" + tipo] += v
        if tipo == "direta":
            g["itens_direta"] += 1
        g["valor"] += v
        g["itens"] += 1
        g["valor_nosso" if r["nosso"] else "valor_outros"] += v
        if r.get("registro_preco"):
            g["valor_ata"] += v
        g["fornecedores"].add(r["fornecedor_raiz"] or M.norm(r["fornecedor"]))
        mesma_qtd.setdefault((r["uf"], r["fornecedor_raiz"] or M.norm(r["fornecedor"]), q), []).append(
            (str(r.get("numero") or r.get("origem") or ""), v))
    # POSSÍVEL REPETIÇÃO: mesmo fornecedor, mesma quantidade, em licitações de números diferentes
    # (acalabrutinibe/PB: 14.400 comp. no pregão 103/2026 da Compras PB e no 79/2026 do Compras.gov).
    # NÃO é prova de duplicidade (são pregões distintos no PNCP): o valor em dúvida é só informado.
    for (uf, _forn, _q), itens in mesma_qtd.items():
        if len({n for n, _v in itens}) > 1:
            g = por_uf[uf]
            g["valor_possivel_repeticao"] = g.get("valor_possivel_repeticao", 0.0) + sum(v for _n, v in itens) - max(v for _n, v in itens)
            g["licitacoes_mesma_qtd"] = g.get("licitacoes_mesma_qtd", 0) + len(itens)
    ufs = sorted(({**g, "fornecedores": len(g["fornecedores"]),
                   **{k: round(g[k], 2) for k in ("valor", "valor_nosso", "valor_outros", "valor_ata",
                                                  "valor_licitacao", "valor_direta", "valor_contrato")},
                   "valor_possivel_repeticao": round(g.get("valor_possivel_repeticao", 0.0), 2),
                   "licitacoes_mesma_qtd": g.get("licitacoes_mesma_qtd", 0)}
                  for g in por_uf.values()), key=lambda g: -g["valor"])
    return {"ufs": ufs, "valor": round(sum(g["valor"] for g in ufs), 2), "itens": sum(g["itens"] for g in ufs),
            "sem_valor": sem_valor}


def concorrencia(conn, casa: _Casador, ufs, fontes: dict, marcas_conhecidas: set, labs: set) -> dict:
    f = _f(ufs)
    f.esf = f.esf or _Esferas(conn)
    desde = f.corte_externos
    raiz = _raiz_oncoprod()
    marcas_irmas, palavras_irmas = irmas(conn, casa)
    moleculas = palavras_de_molecula(conn)
    excluidas_irmas = 0
    linhas: list[dict] = []
    ctrl_vistos: set = set()
    repetidas = {"itens": 0, "valor": 0.0}
    # 4a. licitações homologadas (portais estaduais + Compras.gov.br)
    if _tabela_existe(conn, "dp_licitacao_itens"):
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(dp_licitacao_itens)")}
            marca_col = "marca" if "marca" in cols else "''"
            esf_col = "COALESCE(esfera,'E')" if "esfera" in cols else "'E'"
            rp_col = "COALESCE(registro_preco,0)" if "registro_preco" in cols else "0"
            w, a = _filtro_uf(ufs, "uf")
            rows = conn.execute(
                f"SELECT uf, fonte, orgao, data, descricao, unidade_medida, quantidade, valor_unit_homologado, "
                f"fornecedor_cnpj, fornecedor_raiz, fornecedor_nome, molecula_chave, {marca_col}, "
                f"numero_controle_pncp, modalidade, numero_licitacao, {esf_col}, {rp_col}, chave FROM dp_licitacao_itens "
                f"WHERE data >= ? AND COALESCE(fornecedor_raiz,'') <> '' AND molecula_chave LIKE ?" + w,
                [desde, casa.like()] + a).fetchall()
            n = 0
            for (uf, fonte, orgao, data, desc, um, qtd, preco, fcnpj, fraiz, fnome, mk, marca, ctrl, mod, numlic,
                 esf, rp, chave_linha) in rows:
                tipo = casa.chave_pronta(mk)
                if not tipo or not f.permite(uf, orgao, esf):
                    continue
                if _e_irma(f"{marca or ''} {desc or ''}", marcas_irmas, palavras_irmas):
                    excluidas_irmas += 1
                    continue
                n += 1
                if ctrl:
                    ctrl_vistos.add(str(ctrl))
                p = _num(preco)
                marca_lida, lab_lido = _marca_informada(marca, marcas_conhecidas, labs, casa.chave, moleculas)
                linhas.append({
                    "origem": ROTULO_FONTE.get(fonte, fonte or ""), "uf": uf or "", "orgao": orgao or "", "esfera": esf,
                    "data": _data_iso(data), "fornecedor": fnome or "", "fornecedor_raiz": fraiz or "",
                    "nosso": fraiz == raiz, "marca_informada": marca or "",
                    "marca": marca_lida, "laboratorio": lab_lido,
                    "descricao": (desc or "")[:220], "unidade": um or "", "quantidade": _num(qtd),
                    "preco": p if p >= PRECO_MINIMO else None, "mg": mg_total(desc, marca or ""),
                    "modalidade": mod or "", "numero": numlic or "", "associacao": tipo == "associacao",
                    "registro_preco": bool(rp), "fonte_bruta": fonte or "",
                    "tipo_contratacao": _I.tipo_contratacao(mod, fonte or ""),
                    "id_item": _I.id_do_item(fonte or "", chave_linha, fraiz or "")})
            # MESMA compra em duas fontes (Compras.gov × PNCP): provada por idCompra + item + fornecedor,
            # conta uma vez só (pedido do Luiz, 15/12/2026). Ver services/identidade_compra.py.
            linhas[:], removidas = _I.deduplicar(linhas)
            repetidas = {"itens": len(removidas), "valor": round(sum(
                _num(r.get("quantidade")) * (r.get("preco") or 0) for r in removidas), 2)}
            fontes["licitacoes"] = {"ok": True, "linhas": n - len(removidas), "repetidas_removidas": len(removidas)}
        except Exception as e:  # noqa: BLE001
            logger.warning("ficha: dp_licitacao_itens: %s", e)
            fontes["licitacoes"] = {"ok": False, "erro": "licitações estaduais indisponíveis"}
    else:
        fontes["licitacoes"] = {"ok": False, "erro": "licitações estaduais ainda não coletadas"}
    # 4b. PNCP (resultados cruzados com os nossos órgãos)
    if _tabela_existe(conn, "pncp_cruzamentos"):
        try:
            w, a = _filtro_uf(ufs, "COALESCE(NULLIF(uf_pncp,''), uf_cliente)")
            rows = conn.execute(
                "SELECT COALESCE(NULLIF(uf_pncp,''), uf_cliente), orgao_pncp, data_referencia, descricao_item, "
                "fornecedor, cnpj_fornecedor, status, qtd_homologada, preco_unitario, numero_controle, modalidade, "
                "principio_ativo FROM pncp_cruzamentos WHERE COALESCE(fornecedor,'') <> '' AND data_referencia >= ? "
                "AND NORM(principio_ativo) LIKE ?" + w, [desde, casa.like()] + a).fetchall()
            vistos, n = set(), 0
            for (uf, orgao, data, desc, forn, fcnpj, status, qtd, preco, ctrl, mod, pa) in rows:
                tipo = casa(pa)
                if not tipo or str(ctrl or "") in ctrl_vistos:
                    continue
                esf = f.esf.de(str(ctrl or "")[:14], orgao)  # o nº de controle começa pelo CNPJ do publicador
                if not f.permite(uf, orgao, esf):
                    continue
                if _e_irma(desc, marcas_irmas, palavras_irmas):
                    excluidas_irmas += 1
                    continue
                k = (ctrl, M.norm(forn), round(_num(preco), 2), _num(qtd))
                if k in vistos:  # o mesmo resultado cruza com vários contratos nossos
                    continue
                vistos.add(k)
                n += 1
                p = _num(preco)
                linhas.append({
                    "origem": "PNCP", "uf": uf or "", "orgao": orgao or "", "esfera": esf, "data": _data_iso(data),
                    "fornecedor": forn or "", "fornecedor_raiz": _dig(fcnpj)[:8],
                    "nosso": str(status or "").upper() == "NOSSO" or _dig(fcnpj)[:8] == raiz,
                    "marca_informada": "", "marca": "", "laboratorio": "", "descricao": (desc or "")[:220], "unidade": "",
                    "quantidade": _num(qtd), "preco": p if p >= PRECO_MINIMO else None, "mg": mg_total(desc),
                    "modalidade": mod or "", "numero": str(ctrl or ""), "associacao": tipo == "associacao"})
            fontes["pncp"] = {"ok": True, "linhas": n}
        except Exception as e:  # noqa: BLE001
            logger.warning("ficha: pncp_cruzamentos: %s", e)
            fontes["pncp"] = {"ok": False, "erro": "PNCP indisponível"}
    else:
        fontes["pncp"] = {"ok": False, "erro": "PNCP ainda não varrido"}
    linhas.sort(key=lambda r: r["data"], reverse=True)
    contratado = totais_contratados(linhas)
    contratado["repetidas_removidas"] = repetidas

    # resumo por fornecedor concorrente
    forn: dict[str, dict] = {}
    for r in linhas:
        if r["nosso"]:
            continue
        k = r["fornecedor_raiz"] or M.norm(r["fornecedor"])
        # CORRIGIDO em 09/11/2026: a variável aqui se chamava `f` e sobrescrevia o
        # Filtro — os empenhos estaduais logo abaixo caíam em "indisponível".
        fz = forn.setdefault(k, {"fornecedor": r["fornecedor"], "ufs": set(), "marcas": set(), "labs": set(),
                                 "vitorias": 0, "ultima": ""})
        fz["ufs"].add(r["uf"])
        if r["marca"]:
            fz["marcas"].add(r["marca"])
        if r["laboratorio"]:
            fz["labs"].add(r["laboratorio"])
        fz["vitorias"] += 1
        fz["ultima"] = max(fz["ultima"], r["data"])
    fornecedores = sorted(
        ({"fornecedor": g["fornecedor"], "ufs": sorted(g["ufs"]), "marcas": sorted(g["marcas"]),
          "laboratorios": sorted(g["labs"]), "vitorias": g["vitorias"], "ultima": g["ultima"]} for g in forn.values()),
        key=lambda g: (-g["vitorias"], g["fornecedor"]))

    # 4c. empenhos estaduais (quem RECEBEU do estado; não há preço unitário)
    # CORRIGIDO em 15/12/2026 (acalabrutinibe/PB: a tela mostrava R$ 4.470.213,00):
    #   · a anulação herda a molécula do empenho original e entrava SOMANDO — agora
    #     entra negativa (empenhado líquido = empenhos − anulações), como em consultas.py;
    #   · o empenho de 2+ moléculas entrava inteiro em cada uma — agora só a fração dela;
    #   · mostra o PAGO (pago_calc), que é o que o estado de fato desembolsou.
    # Grupo só de anulação (o empenho original ficou fora da janela) não vira linha.
    # · "NÃO ATRIBUÍDO" (15/12/2026): empenho do MESMO fornecedor e processo que nenhum texto liga
    #   a molécula nenhuma (a SES-PB não publica o item: a dispensa 388/2025 tem UM item genérico
    #   no PNCP). Pode ou não ser desta molécula — por isso NÃO entra na soma; aparece à parte.
    empenhos: list[dict] = []
    if _tabela_existe(conn, "dp_compras"):
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(dp_compras)")}
            sel_tipo = "tipo" if "tipo" in cols else "'empenho'"
            sel_pago = "valor_pago" if "valor_pago" in cols else "0"
            sel_calc = "pago_calc" if "pago_calc" in cols else "NULL"
            sel_rj = "rateio_json" if "rateio_json" in cols else "''"
            sel_est = "rateio_estimado" if "rateio_estimado" in cols else "1"
            w, a = _filtro_uf(ufs, "uf")
            rows = conn.execute(
                "SELECT uf, fornecedor_nome, fornecedor_raiz, moleculas, marca, data, valor, orgao, "
                + f"{sel_tipo}, {sel_pago}, {sel_calc}, {sel_rj}, {sel_est}, processo "
                + "FROM dp_compras NOT INDEXED WHERE moleculas LIKE ? AND data >= ?" + w,
                [casa.like(), desde] + a).fetchall()
            agg: dict = {}
            from .dados_publicos.repositorio import _proc as _proc_norm
            for (uf, fnome, fraiz, mols, marca, data, valor, orgao, tipo, vpago, pcalc, rj, est, proc) in rows:
                lista = [m for m in str(mols or "").split("|") if m]
                if not any(casa.chave_pronta(chave_molecula(m)) for m in lista):
                    continue
                # empenho do portal do ESTADO: esfera estadual
                if not f.permite(uf, orgao, "E"):
                    continue
                parte, dividido = _parte_da_molecula(lista, rj, casa)
                anula = tipo == "anulacao"
                k = (uf, fraiz or M.norm(fnome))
                g = agg.setdefault(k, {"uf": uf, "fornecedor": fnome or "", "nosso": fraiz == raiz, "empenhos": 0,
                                       "anulacoes": 0, "valor": 0.0, "pago": 0.0, "ultima": "", "marcas": set(),
                                       "rateado": False, "rateio_estimado": False, "_raiz": fraiz or "",
                                       "_procs": set()})
                if proc and not anula:
                    g["_procs"].add(_proc_norm(proc))
                v = _num(valor) * parte
                if anula:
                    g["anulacoes"] += 1
                    g["valor"] -= v
                else:
                    g["empenhos"] += 1
                    g["valor"] += v
                    g["pago"] += _num(pcalc if pcalc is not None else vpago) * parte
                    g["ultima"] = max(g["ultima"], _data_iso(data))
                if dividido:
                    g["rateado"] = True
                    g["rateio_estimado"] = g["rateio_estimado"] or bool(int(est if est is not None else 1))
                if marca and not anula:
                    g["marcas"].add(str(marca)[:40])
            # empenhos SEM molécula nos mesmos processos (valor líquido de anulações)
            soltos: dict = {}
            raizes = sorted({g["_raiz"] for g in agg.values() if g["_raiz"] and g["_procs"]})
            if raizes:
                w2, a2 = _filtro_uf(ufs, "uf")
                for (uf2, raiz2, proc2, tipo2, val2, d2) in conn.execute(
                        f"SELECT uf, fornecedor_raiz, processo, {sel_tipo}, valor, data FROM dp_compras "
                        f"WHERE fornecedor_raiz IN ({','.join('?' * len(raizes))}) AND data >= ? "
                        "AND COALESCE(moleculas,'')='' AND COALESCE(medicamento,0) IN (0,1)" + w2,
                        raizes + [desde] + a2):
                    k2 = (uf2, raiz2, _proc_norm(proc2 or ""))
                    t = soltos.setdefault(k2, {"valor": 0.0, "n": 0})
                    if tipo2 == "anulacao":
                        t["valor"] -= _num(val2)
                    else:
                        t["valor"] += _num(val2)
                        t["n"] += 1
            for g in agg.values():
                tot, n = 0.0, 0
                for pr in g["_procs"]:
                    t = soltos.get((g["uf"], g["_raiz"], pr))
                    if t and t["valor"] > 0.005:
                        tot += t["valor"]
                        n += t["n"]
                g["nao_atribuido"] = round(tot, 2)
                g["nao_atribuido_empenhos"] = n
                g.pop("_raiz", None)
                g.pop("_procs", None)
            # ADICIONADO em 15/12/2026 ("valor errado não pode haver"): pago acima do empenhado líquido é dado
            # da FONTE (RJ: agregado mensal no dia 01; PB: número de empenho reaproveitado — ver
            # docs/historico/fidelidade_empenhos_2026-12.md). O número NÃO é alterado: só ganha o aviso.
            # Tolerância de R$ 0,01 e comparação em centavos (evita o ruído de ponto flutuante).
            empenhos = sorted(({**g, "valor": round(max(g["valor"], 0.0), 2), "pago": round(g["pago"], 2),
                                "pago_acima": g["pago"] > 0 and round(g["pago"] - max(g["valor"], 0.0), 2) > 0.01,
                                "selo": selo_do_grupo(g["rateio_estimado"], g["nao_atribuido"], max(g["valor"], 0.0)),
                                "marcas": sorted(g["marcas"])} for g in agg.values() if g["empenhos"]),
                              key=lambda g: (-g["valor"]))
            fontes["empenhos_estaduais"] = {"ok": True, "linhas": sum(g["empenhos"] + g["anulacoes"] for g in empenhos)}
        except Exception as e:  # noqa: BLE001
            logger.warning("ficha: dp_compras: %s", e)
            fontes["empenhos_estaduais"] = {"ok": False, "erro": "empenhos estaduais indisponíveis"}
    else:
        fontes["empenhos_estaduais"] = {"ok": False, "erro": "empenhos estaduais ainda não coletados"}

    # 15/12/2026 (noite, "valor contratado aparece como 0"): o total contratado só somava ITENS de licitação,
    # então a dispensa feita por empenho (PB: R$ 3 mi da AstraZeneca) saía como zero. O empenhado líquido de cada
    # UF entra como coluna INFORMATIVA e fica FORA de `valor`: o item do portal e o empenho podem ser a mesma
    # compra e não há como provar (duplicaria). UF que só tem empenho ganha linha própria.
    emp_uf: dict = {}
    for g in empenhos:
        emp_uf[g["uf"]] = emp_uf.get(g["uf"], 0.0) + g["valor"]
    linhas_uf = {u["uf"]: u for u in contratado["ufs"]}
    for uf_, v in emp_uf.items():
        u = linhas_uf.get(uf_)
        if u is None:
            u = {"uf": uf_, "valor": 0.0, "valor_nosso": 0.0, "valor_outros": 0.0, "valor_ata": 0.0,
                 "valor_licitacao": 0.0, "valor_direta": 0.0, "valor_contrato": 0.0, "itens_direta": 0, "itens": 0,
                 "fornecedores": 0, "valor_possivel_repeticao": 0.0, "licitacoes_mesma_qtd": 0}
            contratado["ufs"].append(u)
        u["empenhado"] = round(v, 2)
    for u in contratado["ufs"]:
        u.setdefault("empenhado", 0.0)
    contratado["ufs"].sort(key=lambda u: (-u["valor"], -u["empenhado"]))
    contratado["empenhado"] = round(sum(emp_uf.values()), 2)

    return {"vencedores": linhas[:LIMITE_VENCEDORES], "total_vencedores": len(linhas),
            "excluidas_outra_molecula": excluidas_irmas,
            "fornecedores": fornecedores, "empenhos_estaduais": empenhos, "contratado_total": contratado,
            "_todas": linhas}


# ── 5. preço ────────────────────────────────────────────────────────────────

def comparar_precos(eventos: list[dict], vencedores: list[dict]) -> dict:
    """Nosso (contratos/empenhos, 3 anos) x concorrente (compras de terceiros,
    2025+), por apresentação em mg. Preço sem apresentação certa fica fora."""
    pontos = []  # (mg, lado, uf, preco, ref)
    incertos = 0
    for ev in eventos:
        if ev["preco"] < PRECO_MINIMO:
            continue
        if ev["mg"] is None:
            incertos += 1
            continue
        pontos.append({"mg": ev["mg"], "lado": "nosso", "uf": ev["uf"], "preco": _r2(ev["preco"]), "data": ev["data"],
                       "marca": ev["marca"] or "NÃO INFORMADA", "orgao": ev["orgao"], "fornecedor": ""})
    for r in vencedores:
        if r["nosso"] or r["preco"] is None:
            continue
        if r["mg"] is None:
            incertos += 1
            continue
        pontos.append({"mg": r["mg"], "lado": "concorrente", "uf": r["uf"], "preco": _r2(r["preco"]), "data": r["data"],
                       "marca": r["marca"] or "NÃO INFORMADA", "orgao": r["orgao"], "fornecedor": r["fornecedor"]})
    grupos: dict = {}
    for p in pontos:
        grupos.setdefault(p["mg"], []).append(p)
    apresentacoes, fora = [], 0
    for mg, ps in grupos.items():
        med = statistics.median(p["preco"] for p in ps)
        bons = [p for p in ps if med / FATOR_CURVA <= p["preco"] <= med * FATOR_CURVA]
        fora += len(ps) - len(bons)
        nos = [p["preco"] for p in bons if p["lado"] == "nosso"]
        con = [p["preco"] for p in bons if p["lado"] == "concorrente"]
        por_marca: dict = {}
        for p in bons:
            m = por_marca.setdefault(p["marca"], {"marca": p["marca"], "nosso": [], "concorrente": []})
            m[p["lado"]].append(p["preco"])
        por_uf: dict = {}
        for p in bons:
            u = por_uf.setdefault(p["uf"], {"uf": p["uf"], "nosso": [], "concorrente": []})
            u[p["lado"]].append(p["preco"])
        apresentacoes.append({
            "mg": mg, "rotulo": rotulo_apresentacao(mg), "nosso": _estat(nos), "concorrente": _estat(con),
            "diferenca_pct": (math.floor((statistics.median(nos) / statistics.median(con) - 1) * 1000 + 0.5) / 10
                              if nos and con else None),
            "por_uf": sorted(({"uf": u["uf"], "nosso": _estat(u["nosso"]), "concorrente": _estat(u["concorrente"])}
                              for u in por_uf.values()), key=lambda u: u["uf"]),
            "por_marca": sorted(({"marca": m["marca"], "nosso": _estat(m["nosso"]), "concorrente": _estat(m["concorrente"])}
                                 for m in por_marca.values()),
                                key=lambda m: (m["marca"] == "NÃO INFORMADA", -(m["nosso"]["n"] + m["concorrente"]["n"]))),
            "pontos": len(bons)})
    apresentacoes.sort(key=lambda a: -a["pontos"])
    # Os pontos vão para a tela: os filtros instantâneos (marca, apresentação,
    # fornecedor, órgão) recalculam as medianas lá, com a MESMA regra
    # (utils/moleculaPreco.js, travado por tests/test_molecula_ficha.py).
    return {"apresentacoes": apresentacoes, "incertos": incertos, "fora_da_curva": fora,
            "pontos": pontos, "fator_curva": FATOR_CURVA}


# ── 5b. panorama para o PARCEIRO ────────────────────────────────────────────

def panorama(todas: list[dict], prox: dict) -> dict:
    """Panorama de mercado para o PDF que vai ao PARCEIRO (decisão do Luiz,
    10/11/2026) — só AGREGADOS de compras públicas:

    - tamanho do mercado por UF: compras, unidades, R$ (só onde há preço) e
      nº de órgãos por esfera — SEM nome de órgão;
    - participação por marca em unidades — SEM nome de distribuidor;
    - preço de MERCADO por apresentação (todas as compras públicas juntas,
      inclusive as nossas, sem separar: o parceiro não vê o nosso preço);
    - demanda futura (plano anual e editais abertos) por UF.

    Nada de contrato, saldo, faturamento, cliente ou fonte (a regra de
    fichaLab.js: o fato é público, o método não). Usa a lista COMPLETA de
    compras (`_todas`), nunca a cortada que vai para a tela.
    """
    # Preço fora da curva (mais de 10x da mediana da apresentação) NÃO entra
    # no R$ do mercado: um só lance errado inflava o total da UF (medido em
    # 10/11/2026: R$ 9.358 por frasco de 400 mg, mediana R$ 1.247).
    por_mg: dict = {}
    for r in todas:
        if r.get("preco") and r.get("mg"):
            por_mg.setdefault(r["mg"], []).append(_r2(r["preco"]))
    medianas = {mg: statistics.median(v) for mg, v in por_mg.items()}

    def _valido(r) -> bool:
        pr, mg = r.get("preco"), r.get("mg")
        if not pr:
            return False
        if mg in medianas:
            return medianas[mg] / FATOR_CURVA <= _r2(pr) <= medianas[mg] * FATOR_CURVA
        return True

    por_uf: dict = {}
    por_marca: dict = {}
    tot_q = tot_v = 0.0
    com_preco = 0
    for r in todas:
        q = float(r.get("quantidade") or 0)
        ok = _valido(r)
        v = q * r["preco"] if ok else 0.0
        u = por_uf.setdefault(r["uf"], {"uf": r["uf"], "compras": 0, "unidades": 0.0, "valor": 0.0,
                                        "orgaos": {"E": set(), "M": set(), "F": set(), "X": set()}})
        u["compras"] += 1
        u["unidades"] += q
        u["valor"] += v
        u["orgaos"].setdefault(r.get("esfera") or "X", set()).add(_norm_org(r.get("orgao")))
        tot_q += q
        tot_v += v
        com_preco += 1 if ok else 0
        m = por_marca.setdefault(r.get("marca") or "NÃO INFORMADA", {"unidades": 0.0, "valor": 0.0, "compras": 0})
        m["unidades"] += q
        m["valor"] += v
        m["compras"] += 1
    ufs = sorted(({"uf": u["uf"], "compras": u["compras"], "unidades": round(u["unidades"], 2),
                   "valor": _r2(u["valor"]), "orgaos": {k: len(v) for k, v in u["orgaos"].items() if v}}
                  for u in por_uf.values()), key=lambda u: -u["valor"])
    # Participação em R$ (e não em unidades): unidade mistura frasco de 100 mg
    # com frasco de 400 mg; o valor já reflete o tamanho.
    marcas = sorted(({"marca": k, "unidades": round(v["unidades"], 2), "valor": _r2(v["valor"]), "compras": v["compras"],
                      "share": _r2(v["valor"] / tot_v * 100) if tot_v else 0.0} for k, v in por_marca.items()),
                    key=lambda m: (m["marca"] == "NÃO INFORMADA", -m["valor"]))
    apres = []
    for mg, ps in por_mg.items():
        bons = [x for x in ps if medianas[mg] / FATOR_CURVA <= x <= medianas[mg] * FATOR_CURVA]
        apres.append({"mg": mg, "rotulo": rotulo_apresentacao(mg), **_estat(bons)})
    apres.sort(key=lambda a: -a["n"])
    demanda: dict = {}
    for x in prox.get("plano_todos", prox.get("plano", [])):
        d = demanda.setdefault(x["uf"], {"uf": x["uf"], "itens_plano": 0, "unidades_plano": 0.0, "valor_plano": 0.0,
                                         "editais_abertos": 0})
        d["itens_plano"] += 1
        d["unidades_plano"] += float(x.get("quantidade") or 0)
        d["valor_plano"] += float(x.get("valor_total") or 0)
    for e in prox.get("editais", []):
        d = demanda.setdefault(e["uf"], {"uf": e["uf"], "itens_plano": 0, "unidades_plano": 0.0, "valor_plano": 0.0,
                                         "editais_abertos": 0})
        d["editais_abertos"] += 1
    return {
        "compras": len(todas), "com_preco": com_preco, "unidades": round(tot_q, 2), "valor": _r2(tot_v),
        "ufs": ufs, "marcas": marcas, "precos": apres,
        "demanda": sorted(({**d, "unidades_plano": round(d["unidades_plano"], 2), "valor_plano": _r2(d["valor_plano"])}
                           for d in demanda.values()), key=lambda d: -d["unidades_plano"]),
    }


# ── 6. próximas compras ─────────────────────────────────────────────────────

def proximas_compras(conn, casa: _Casador, ufs, hoje: date, fontes: dict, marcas: frozenset = frozenset()) -> dict:
    f = _f(ufs)
    f.esf = f.esf or _Esferas(conn)
    plano, editais = [], []
    hoje_s = hoje.isoformat()
    if _tabela_existe(conn, "dp_pca_itens"):
        try:
            w, a = _filtro_uf(ufs, "uf")
            rows = conn.execute(
                "SELECT uf, orgao, unidade, ano, descricao, moleculas, quantidade, unidade_fornecimento, "
                "valor_unitario, valor_total, data_desejada, acao_judicial, cnpj FROM dp_pca_itens NOT INDEXED "
                "WHERE moleculas LIKE ? AND COALESCE(data_desejada,'') >= ? AND ano >= 2025" + w,
                [casa.like(), hoje_s] + a).fetchall()
            for (uf, orgao, unid, ano, desc, mols, qtd, uforn, vu, vt, dd, judicial, cnpj) in rows:
                if not any(casa.chave_pronta(chave_molecula(m)) for m in str(mols or "").split("|")):
                    continue
                esf = f.esf.de(cnpj, orgao)
                if not f.permite(uf, orgao, esf):
                    continue
                vu_ = _num(vu)
                plano.append({"uf": uf or "", "orgao": orgao or "", "esfera": esf, "unidade": unid or "", "ano": ano,
                              "descricao": (desc or "")[:200], "quantidade": _num(qtd), "unidade_fornecimento": uforn or "",
                              "valor_unitario": vu_ if vu_ >= PRECO_MINIMO else None, "valor_total": _num(vt),
                              "data_desejada": _data_iso(dd), "acao_judicial": bool(judicial),
                              "rotulo": rotulo_apresentacao(mg_total(desc))})
            plano.sort(key=lambda r: r["data_desejada"])
            fontes["plano_compras"] = {"ok": True, "linhas": len(plano)}
        except Exception as e:  # noqa: BLE001
            logger.warning("ficha: dp_pca_itens: %s", e)
            fontes["plano_compras"] = {"ok": False, "erro": "plano de compras indisponível"}
    else:
        fontes["plano_compras"] = {"ok": False, "erro": "plano de compras ainda não coletado"}
    if _tabela_existe(conn, "pncp_oportunidades"):
        try:
            w, a = _filtro_uf(ufs, "uf")
            rows = conn.execute(
                "SELECT uf, orgao, municipio, modalidade, titulo, descricao_item, principio_ativo, data_publicacao, "
                "encerramento_proposta, valor_estimado, link, cnpj_orgao, numero_controle FROM pncp_oportunidades "
                "WHERE NORM(principio_ativo) LIKE ? AND COALESCE(encerramento_proposta,'') >= ?" + w,
                [casa.like(), hoje_s] + a).fetchall()
            for (uf, orgao, mun, mod, tit, desc, pa, pub, enc, val, link, cnpj, nc) in rows:
                if not casa(pa):
                    continue
                esf = f.esf.de(cnpj, orgao)
                if not f.permite(uf, orgao, esf):
                    continue
                editais.append({"uf": uf or "", "orgao": orgao or "", "esfera": esf, "municipio": mun or "",
                                "modalidade": mod or "",
                                "titulo": (tit or "")[:160], "descricao": (desc or "")[:200],
                                "publicado": _data_iso(pub), "encerramento": str(enc or "")[:16],
                                "valor_estimado": _num(val), "link": link or "", "numero_controle": nc or ""})
            # regra_ordem_publicado: publicado mais novo primeiro
            editais.sort(key=lambda r: r["publicado"], reverse=True)
            fontes["editais_abertos"] = {"ok": True, "linhas": len(editais)}
            if f.com_kpi:
                checklist_dos_editais(conn, casa, editais[:LIMITE_LINHAS], fontes, marcas)
        except Exception as e:  # noqa: BLE001
            logger.warning("ficha: pncp_oportunidades: %s", e)
            fontes["editais_abertos"] = {"ok": False, "erro": "editais abertos indisponíveis"}
    else:
        fontes["editais_abertos"] = {"ok": False, "erro": "editais ainda não varridos"}
    return {"plano": plano[:LIMITE_LINHAS], "total_plano": len(plano), "editais": editais[:LIMITE_LINHAS],
            "_plano_todos": plano}


# ── edital aberto × checklist do KPI ───────────────────────────────────────

#: coluna "Autoriz." da planilha KPI (confirmado pelo Luiz em 25/11/2026)
AUTORIZ = {"S": "autorizado", "N": "negado pelo lab", "AG": "aguardando lab"}


def _primeira_palavra(texto) -> str:
    """1ª palavra com letras ("EYDENZELT 40 MG/ML" → EYDENZELT); 'GENÉRICO' e curtas não contam."""
    toks = re.findall(r"[A-Z][A-Z0-9-]{3,}", M.norm(texto or ""))
    return toks[0] if toks and toks[0] not in ("GENERICO", "GENÉRICO") else ""


def _em_lotes(conn, sql: str, valores: list, lote: int = 500):
    for i in range(0, len(valores), lote):
        parte = valores[i:i + lote]
        yield from conn.execute(sql.format(ph=",".join("?" * len(parte))), parte).fetchall()


def checklist_dos_editais(conn, casa: _Casador, editais: list[dict], fontes: dict,
                          marcas: frozenset = frozenset()) -> None:
    """Pedido do Luiz (25/11/2026): no edital aberto, "pedimos credenciamento
    do item?". Grava em cada edital `checklist` = {situacao, codigo, itens…}.

    O casamento edital (PNCP) → checklist já existe: `kpi_nao_captados`
    (services/kpi_nao_captados.py), por órgão + data + molécula, recalculado
    uma vez por dia. Mas ele é por CONTRATAÇÃO: basta UMA molécula em comum.
    Medido em 25/11/2026: das 944 linhas (edital aberto × molécula) em
    editais "captados", só 213 têm a molécula entre os itens do checklist —
    num edital de 30 itens pedimos 4. Por isso aqui a resposta é POR ITEM: os
    itens do checklist cuja molécula (kpi_vinculos.moleculas) é a consultada.

    NOME COMERCIAL (25/11/2026, pedido do Luiz): o checklist pede o item pela
    marca ("EYDENZELT 40 MG/ML…"). A molécula do item vem do código e do
    de-para (kpi_produtos); o que nem assim resolve (165 itens em 25/11) casa
    aqui pela 1ª palavra do nome contra as `marcas` que a ficha conhece DESTA
    molécula (catálogo, nossos contratos/empenhos, marcas dos vencedores) ou
    contra o próprio nome da molécula. Restrito à molécula consultada, por isso
    o risco de casar errado é baixo; o item vem marcado `por_marca`.

    situacao:
      pedido          · item desta molécula no checklist (lista os itens:
                        data do credenciamento, Autoriz. s/n/ag, status)
      item_nao_pedido · edital no checklist, nenhum item desta molécula
      item_incerto    · edital no checklist, nenhum item casou, mas há item
                        SEM molécula identificada — não dá para dizer "não
                        pedido" (silêncio da fonte)
      nao_captado     · o cálculo olhou e nenhum checklist casou
      sem_calculo     · o edital não está no cálculo (molécula nunca cotada,
                        ou publicado depois do último recálculo) — o sistema
                        NÃO SABE; não é "não pedimos"
    Tabela ausente/erro → `fontes["checklist_kpi"].ok = False` e checklist None.
    """
    if not editais:
        return
    nomes = {t for t in _tokens_base(casa.chave) if len(t) >= 5} | \
            {mk for mk in (_primeira_palavra(x) for x in marcas) if mk}

    def _pela_marca(produto) -> bool:
        return _primeira_palavra(produto) in nomes

    if not (_tabela_existe(conn, "kpi_nao_captados") and _tabela_existe(conn, "kpi_checklist")):
        fontes["checklist_kpi"] = {"ok": False, "erro": "cruzamento com o KPI ainda não calculado"}
        for e in editais:
            e["checklist"] = None
        return
    try:
        ncs = sorted({e["numero_controle"] for e in editais if e.get("numero_controle")})
        calc = {}
        for nc, classe, cod, em in _em_lotes(
                conn, "SELECT numero_controle, classe, codigo_checklist, calculado_em FROM kpi_nao_captados "
                      "WHERE numero_controle IN ({ph})", ncs):
            calc[nc] = (classe, str(cod).strip() if cod not in (None, "") else None, em)
        decisao = {}
        if _tabela_existe(conn, "kpi_nc_decisoes"):
            decisao = dict(_em_lotes(conn, "SELECT numero_controle, decisao FROM kpi_nc_decisoes "
                                           "WHERE numero_controle IN ({ph})", ncs))
        codigos = sorted({c[1] for c in calc.values() if c[1]})
        mol = "v.moleculas" if _tabela_existe(conn, "kpi_vinculos") else "NULL"
        junta = "LEFT JOIN kpi_vinculos v ON v.chave = c.chave" if mol != "NULL" else ""
        itens: dict[str, list] = {}
        for (cod, seq, prod, aut, cred, ret, st, ab, m) in _em_lotes(
                conn, "SELECT c.codigo, c.seq_norm, c.produto, c.autoriz, c.data_credenciamento, c.data_retorno_lab, "
                      f"c.status_checklist, c.data_abertura, {mol} FROM kpi_checklist c {junta} "
                      "WHERE c.ativo = 1 AND c.codigo IN ({ph})", codigos):
            itens.setdefault(str(cod).strip(), []).append((seq, prod, aut, cred, ret, st, ab, m))
        for e in editais:
            c = calc.get(e.get("numero_controle"))
            if c is None:
                e["checklist"] = {"situacao": "sem_calculo"}
                continue
            classe, cod, em = c
            if not cod:
                e["checklist"] = {"situacao": "nao_captado", "decisao": decisao.get(e["numero_controle"]),
                                  "calculado_em": em}
                continue
            do_cod = itens.get(cod, [])
            meus = [r for r in do_cod if (r[7] and casa(r[7])) or (not r[7] and _pela_marca(r[1]))]
            base = {"codigo": cod, "calculado_em": em,
                    "status": next((r[5] for r in do_cod if r[5]), None),
                    "abertura": _data_iso(do_cod[0][6]) if do_cod else ""}
            if meus:
                aut = lambda a: AUTORIZ.get(str(a or "").strip().upper(), str(a or "").strip() or None)  # noqa: E731
                e["checklist"] = {**base, "situacao": "pedido", "itens": [
                    {"seq": s, "produto": p or "", "autorizacao": aut(a), "credenciamento": _data_iso(cr),
                     "retorno_lab": _data_iso(rt), "status": st, "por_marca": not m}
                    for (s, p, a, cr, rt, st, _ab, m) in meus]}
            elif any(not r[7] for r in do_cod):
                sem = sorted({r[1] or "" for r in do_cod if not r[7]})
                e["checklist"] = {**base, "situacao": "item_incerto",
                                  "sem_molecula": sum(1 for r in do_cod if not r[7]), "produtos_sem_molecula": sem[:5]}
            else:
                e["checklist"] = {**base, "situacao": "item_nao_pedido"}
        ems = [c[2] for c in calc.values() if c[2]]
        fontes["checklist_kpi"] = {"ok": True, "calculado_em": max(ems) if ems else None}
    except Exception as ex:  # noqa: BLE001
        logger.warning("ficha: checklist KPI: %s", ex)
        fontes["checklist_kpi"] = {"ok": False, "erro": "checklist do KPI indisponível"}
        for e in editais:
            e["checklist"] = None


# ── entrada ─────────────────────────────────────────────────────────────────

def sugestoes(db, texto: str, limite: int = 15) -> list[str]:
    """Nomes de molécula que contêm o texto digitado (contratos + catálogo)."""
    q = M.norm(texto or "").strip()
    if len(q) < 3:
        return []
    conn = _conn(db)
    try:
        nomes = set()
        for sql in ("SELECT DISTINCT principio_ativo FROM contratos WHERE NORM(principio_ativo) LIKE ?",
                    "SELECT DISTINCT molecula FROM produtos_prioritarios WHERE NORM(molecula) LIKE ?"):
            try:
                nomes |= {M.norm(r[0]).strip() for r in conn.execute(sql, (f"%{q}%",)) if r[0]}
            except Exception:  # noqa: BLE001 — tabela pode não existir
                pass
    finally:
        conn.close()
    return sorted(nomes, key=lambda n: (not n.startswith(q), len(n), n))[:limite]


def _base(texto: str, f: Filtro) -> dict:
    chave = chave_molecula(texto)
    return {"consulta": texto, "molecula": chave.replace("|", " + "), "chave": chave,
            "gerado_em": datetime.now().isoformat(timespec="seconds"),
            "corte_nossos": f.corte_nossos, "corte_externos": f.corte_externos,
            "escopo_restrito": f.restrito,
            "filtros": {"ufs": sorted(f.ufs) if f.ufs is not None else None,
                        "esferas": sorted(f.esferas) if f.esferas else None,
                        "meses_nossos": f.meses_nossos, "meses_externos": f.meses_externos}}


def _preparar(ufs, hoje, filtro) -> Filtro:
    f = filtro or Filtro(ufs=ufs)
    if hoje:
        f.hoje = hoje
    return f


_SEM_CHAVE = "Digite o nome do princípio ativo (ex.: bevacizumabe)."


def _nossa(conn, casa, ufs, hoje, fontes):
    cat, avisos = catalogo(conn, casa)
    eventos = nossos_eventos(conn, casa, ufs, hoje, fontes)
    return cat, avisos, eventos


def ficha_nossa(db, texto: str, ufs=None, hoje: date | None = None, filtro: Filtro | None = None) -> dict:
    """Blocos dos NOSSOS dados: marcas do catálogo, onde vendemos, laboratórios.
    Rápida (só tabelas nossas) — a tela mostra isto primeiro."""
    f = _preparar(ufs, hoje, filtro)
    base = _base(texto, f)
    if not base["chave"]:
        return {**base, "erro": _SEM_CHAVE}
    casa = _Casador(base["chave"])
    fontes: dict = {}
    conn = _conn(db)
    try:
        cat, avisos, eventos = _nossa(conn, casa, f, f.hoje, fontes)
        industrias = _industrias(conn, {e["produto"] for e in eventos})
    finally:
        conn.close()
    ufs_mapa = mapa_ufs(eventos)
    labs = laboratorios(eventos, industrias, cat)
    vendidas = {e["marca"] for e in eventos}
    for c in cat:
        c["vendemos"] = c["marca"] in vendidas
    fora_catalogo = sorted(m for m in vendidas if m and m != "GENÉRICO" and m not in {c["marca"] for c in cat})
    if fora_catalogo and cat:
        avisos.append("Marcas vendidas que não estão no catálogo: " + ", ".join(fora_catalogo))
    resumo = {
        "marcas_catalogo": len({c["marca"] for c in cat}),
        "marcas_vendidas": sorted(vendidas - {""}),
        "marcas_fora_catalogo": fora_catalogo,
        "ufs_vendemos": len(ufs_mapa),
        "laboratorios": len([l for l in labs if l["vendemos"]]),
        "vl_contratado": round(sum(u["vl_contratado"] for u in ufs_mapa), 2),
        "vl_faturado": round(sum(u["vl_faturado"] for u in ufs_mapa), 2),
    }
    eventos.sort(key=_ordem, reverse=True)
    return {**base, "resumo": resumo, "catalogo": cat, "ufs": ufs_mapa, "laboratorios": labs,
            "eventos": eventos[:LIMITE_LINHAS], "total_eventos": len(eventos), "fontes": fontes, "avisos": avisos}


def ficha_mercado(db, texto: str, ufs=None, hoje: date | None = None, filtro: Filtro | None = None) -> dict:
    """Blocos de MERCADO: concorrência, preço lado a lado, próximas compras."""
    f = _preparar(ufs, hoje, filtro)
    base = _base(texto, f)
    if not base["chave"]:
        return {**base, "erro": _SEM_CHAVE}
    casa = _Casador(base["chave"])
    fontes: dict = {}
    conn = _conn(db)
    try:
        cat, _avisos, eventos = _nossa(conn, casa, f, f.hoje, {})
        marcas_conhecidas = {c["marca"] for c in cat if c["marca"] and c["marca"] != "GENÉRICO"} | \
                            {e["marca"] for e in eventos if e["marca"] and e["marca"] != "GENÉRICO"}
        labs_nomes = _labs_conhecidos(conn, casa.like()) | {M.norm(c["laboratorio"]).strip() for c in cat}
        conc = concorrencia(conn, casa, f, fontes, marcas_conhecidas, labs_nomes)
        # marcas desta molécula (catálogo, nossas, vencedores) — casam item do checklist pedido pela marca
        marcas = frozenset(marcas_conhecidas | {v["marca"] for v in conc.get("vencedores", []) if v.get("marca")})
        prox = proximas_compras(conn, casa, f, f.hoje, fontes, marcas=marcas)
    finally:
        conn.close()
    todas = conc.pop("_todas")
    plano_todos = prox.pop("_plano_todos")
    precos = comparar_precos(eventos, todas)
    pan = panorama(todas, {"plano_todos": plano_todos, "editais": prox["editais"]})
    principal = precos["apresentacoes"][0] if precos["apresentacoes"] else None
    resumo = {
        "marcas_concorrentes": sorted({r["marca"] for r in todas if not r["nosso"] and r["marca"]}),
        "concorrentes": len(conc["fornecedores"]),
        "preco_principal": principal and {"rotulo": principal["rotulo"],
                                          "nosso": principal["nosso"].get("mediana"),
                                          "concorrente": principal["concorrente"].get("mediana"),
                                          "diferenca_pct": principal["diferenca_pct"]},
        "plano_itens": prox["total_plano"], "editais_abertos": len(prox["editais"]),
    }
    return {**base, "resumo": resumo, "concorrencia": conc, "precos": precos, "proximas": prox, "fontes": fontes,
            "panorama": pan}


def ficha(db, texto: str, ufs=None, hoje: date | None = None, filtro: Filtro | None = None) -> dict:
    """As duas metades juntas (usado pelos testes e por quem quiser tudo)."""
    a = ficha_nossa(db, texto, ufs, hoje, filtro)
    if a.get("erro"):
        return a
    if filtro is not None:
        filtro.esf = None
    b = ficha_mercado(db, texto, ufs, hoje, filtro)
    return {**a, **{k: v for k, v in b.items() if k not in ("resumo", "fontes")},
            "resumo": {**a["resumo"], **b["resumo"]}, "fontes": {**a["fontes"], **b["fontes"]}}
