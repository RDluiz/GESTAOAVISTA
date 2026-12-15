"""Peças comuns aos adaptadores de dados abertos: HTTP, normalização e classificação.

Nada aqui toca o banco. Tudo aqui é função pura (menos `nova_sessao`).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

TIMEOUT = 60
CNPJ_ONCOPROD_RAIZ = "04307650"


class ErroFonte(Exception):
    """A fonte não respondeu como esperado. NUNCA vira "zero registros"."""


class _AdaptadorCertificadosDoSistema(HTTPAdapter):
    """HTTPAdapter que confere o certificado pelo repositório do SISTEMA
    (Windows/macOS/Linux) em vez do pacote certifi do Python.

    30/10/2026 (pacote 3 da varredura): um portal CKAN estadual manda a
    cadeia de certificado incompleta; o Windows completa sozinho (como o
    navegador), o certifi não — 36 tentativas recusadas em 29/10 com
    CERTIFICATE_VERIFY_FAILED. A verificação continua LIGADA, sempre.
    """

    def __init__(self, ssl_context, **kw):
        self._ssl_context = ssl_context
        super().__init__(**kw)

    def init_poolmanager(self, *a, **kw):
        kw["ssl_context"] = self._ssl_context
        return super().init_poolmanager(*a, **kw)

    def proxy_manager_for(self, *a, **kw):
        kw["ssl_context"] = self._ssl_context
        return super().proxy_manager_for(*a, **kw)


def _adaptador_https(retry) -> HTTPAdapter:
    try:
        import ssl
        import truststore
        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return _AdaptadorCertificadosDoSistema(ctx, max_retries=retry, pool_maxsize=8)
    except ImportError:
        # Sem truststore instalado: comportamento antigo (certifi).
        return HTTPAdapter(max_retries=retry, pool_maxsize=8)


def nova_sessao() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET",), raise_on_status=False)
    s.mount("https://", _adaptador_https(retry))
    s.headers.update({"Accept": "application/json", "User-Agent": "GestaoAVista/1.0 (dados abertos)"})
    return s


# ── normalização ────────────────────────────────────────────────────────

def norm(s) -> str:
    """Maiúsculas, sem acento, espaços colapsados."""
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    t = "".join(c for c in nfkd if not unicodedata.combining(c)).upper()
    return re.sub(r"\s+", " ", t).strip()


def so_digitos(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def cnpj14(s) -> str:
    """CNPJ com 14 dígitos. A PB devolve o mesmo CNPJ com e sem o zero da
    frente conforme o mês (medido: mar/2026 '4307650…', set/2026 '04307650…')
    e, nas liquidações, com pontuação. CPF mascarado ('***.049.***-**') vira ''."""
    d = so_digitos(s)
    if "*" in str(s or "") or len(d) < 12 or len(d) > 14:
        return ""
    return d.zfill(14)


def raiz(s) -> str:
    c = cnpj14(s)
    return c[:8] if c else ""


# ── classificação de descrições ─────────────────────────────────────────

_ANUL = re.compile(r"^\W*(ANUL|AQNUL|ANULC)")
#: ATUALIZADO em 15/12/2026: a PB escreve a anulação de muitos jeitos além de
#: começar por "ANUL" — "CANCELAMENTO DO VALOR TOTAL...", "EMPENHO DE ANULACAO...",
#: "EMPENHO CANCELADO TOTALMENTE", "O EMPENHO N X FOI TOTALMENTE ANULADO",
#: "ESTORNO...", "ANUALACAO" (erro de digitação) e "AQUISICAO DE ANULACAO PARCIAL".
#: Medido no dados.db: 453 linhas (R$ 13 mi, 405 só na PB) entraram como EMPENHO e
#: inflavam o mercado. A palavra tem de estar inteira (CANULA não é ANULA) e nos
#: primeiros 70 caracteres; "SUBSTITUI"/"HAVIA" antes dela é compra de verdade
#: ("EMPENHO SUBSTITUI O EMPENHO N X ANULADO", "HAVIA SIDO CANCELADO").
_ANUL_PALAVRA = re.compile(
    r"\b(ANULACAO|ANUALACAO|ANULAC\w*|ANULADO|ANULADA|CANCELAMENTO|CANCELADO|CANCELADA|ESTORNO)\b")
_ANUL_EXCECAO = re.compile(r"\b(SUBSTITUI|SUBSTITUIR|SUBSTITUICAO|HAVIA)\b")
_ANUL_JANELA = 70
_SUPL = re.compile(r"^\W*SUPLEMENTACAO")
_MED = re.compile(
    r"MEDICAMENT|\bMG\b|MG/|\d\s?MG\b|\bML\b|\bUI\b|COMPRIMID|\bCOMP\b|CAPSULA|\bCAPS\b|INJETAVEL|"
    r"FRASCO|AMPOLA|PRINCIPIO ATIVO|INSULINA|LIOFIL|SOLUCAO ORAL")
_MARCA = re.compile(
    r"\b(?:MARCA|FABRICANTE|LABORATORIO)\s*[:.\-]?\s*([A-Z0-9][A-Z0-9 &/\-]{1,40}?)"
    r"(?=\s*(?:[.,;()]|$|\bPARA\b|\bQUANTIDADE\b|\bPROCEDENCIA\b|\bPRINCIPIO\b|\bA FIM\b|\bEAN\b|\bCONFORME\b|\bQTD\b))")


def eh_anulacao(desc: str) -> bool:
    """A PB registra a anulação como OUTRA nota de empenho, com descrição
    'ANULACAO TOTAL/PARCIAL...' e valor positivo (medido em 27/10/2026)."""
    n = norm(desc)
    if _ANUL.match(n):
        return True
    m = _ANUL_PALAVRA.search(n[:_ANUL_JANELA])
    if not m:
        return False
    return not _ANUL_EXCECAO.search(n[:m.start() + 40])


def eh_suplementacao(desc: str) -> bool:
    return bool(_SUPL.match(norm(desc)))


def eh_medicamento(desc: str, elemento: int | None = None, moleculas=()) -> bool:
    """Compra de medicamento? Por molécula conhecida, elemento de despesa de
    sentença judicial / distribuição gratuita, ou marcador na descrição."""
    if moleculas:
        return True
    if elemento in (32, 91):
        return True
    return bool(_MED.search(norm(desc)))


def extrair_marca(desc: str) -> str:
    """'... MARCA: NOVO NORDISK. A FIM...' -> 'NOVO NORDISK'. '' quando não há."""
    m = _MARCA.search(norm(desc))
    if not m:
        return ""
    marca = m.group(1).strip(" -/")
    return marca if len(marca) >= 2 else ""


# ── catálogo de moléculas (nossa carteira) ──────────────────────────────

#: Palavras que sozinhas não identificam uma molécula. Quando a molécula é
#: "INSULINA ASPARTE", o que procura na descrição é "ASPARTE".
GENERICOS = frozenset("""INSULINA TOXINA HUMANA HUMANO HUMANOS RECOMBINANTE ALFA BETA FATOR COMPLEXO VACINA
SOLUCAO INJETAVEL COMPRIMIDO ACIDO VITAMINA OLAMINA ESILATO DIMALEATO PROTEINA PROTEINAS
SEMELHANTE INIBIDOR PURIFICADO INATIVADO ATENUADA MICRONIZADO ANIDRO
EXTERNA EXTERNO INTERNA MEMBRANA VESICULAS FUSAO GRUPO CEPA
SUPERFICIE ATIVADO PLASMA CONJUGADO ANTIGENO DENGUE COAGULACAO TA
NEISSERIA HAEMOPHILUS COELHO CAMUNDONGO PEROXIDO RESPIRATORIO TENSOATIVOS
IONICO IONICA VITAMINAS FLUORETO FERROSO BOVINO PAPOULA PARCIALMENTE SESQUI
HEPATITE
BRASIL DICLORIDRATO""".split())
# 09/11/2026: BRASIL (razão social "GLAXOSMITHKLINE BRASIL LTDA" colada no princípio
# ativo do produto 598) virou molécula e casou com "Consórcio ... do Brasil Central",
# "Policlínica Estadual Brasil" etc. — 460 compras / R$ 92,8 mi. DICLORIDRATO é sal
# que a régua `molecula_norm` não reconhece; aqui só deixa de ser termo de busca
# (a régua não foi alterada, para não invalidar as medições do PNCP).

#: Termos que também são palavra comum, reagente ou nutriente. Só valem como
#: molécula quando a descrição tem contexto farmacêutico (forma + dose,
#: `DOSAGEM:`, ou classe/PDM de medicamento).
TERMOS_FRACOS = frozenset("""BICARBONATO FIBRINOGENIO ARGININA GLUTAMINA CLORETO
LACTATO TAURINA PROLINA SORBITOL MANITOL""".split())


@dataclass
class Catalogo:
    """Moléculas da nossa carteira. `termos` liga a palavra procurada na
    descrição à molécula exibida; `laboratorio` liga a molécula ao(s)
    laboratório(s) que nos fornecem."""
    termos: dict = field(default_factory=dict)        # TERMO -> MOLECULA
    laboratorio: dict = field(default_factory=dict)   # MOLECULA -> {LAB,...}
    _re: re.Pattern | None = None
    _sem_e: dict = field(default_factory=dict)
    _variantes: dict = field(default_factory=dict)    # GRAFIA ERRADA -> termo do catálogo

    def compilar(self):
        """Uma regex só, com as grafias sem o final aportuguesado, comuns nas
        descrições: termo terminado em E aceita sem o E ('INSULINA ASPART',
        'PEMBROLIZUMAB'); terminado em GUE aceita só o G ('ELTROMBOPAG',
        grafia do plano de compras do MA em 2026)."""
        self._sem_e = {}
        for t in self.termos:
            if len(t) >= 7 and t.endswith("GUE"):
                self._sem_e.setdefault(t[:-2], t)
            if len(t) >= 7 and t.endswith("E"):
                self._sem_e.setdefault(t[:-1], t)
        if self.termos:
            # 15/12/2026: grafias erradas CURADAS (variantes_grafia.py). Só vale se o alvo é termo
            # do catálogo e a grafia errada não é, ela mesma, um termo (a do catálogo manda).
            from .variantes_grafia import VARIANTES
            self._variantes = {v: a for v, a in VARIANTES.items()
                               if a in self.termos and v not in self.termos and v not in self._sem_e}
            todas = set(self.termos) | set(self._sem_e) | set(self._variantes)
            alt = "|".join(re.escape(t) for t in sorted(todas, key=len, reverse=True))
            # ATUALIZADO em 15/12/2026: o fim era `\b`, e a SES-PB escreve a dose COLADA
            # na molécula ("ACALABRUTINIBE100 MG", "DAPAGLIFLOZINA10MG"): entre o E e o 1
            # não há fronteira de palavra, e o empenho ficava sem molécula (59 empenhos,
            # R$ 4,4 mi em PB/ES/SC/PE/BA). Agora o termo só não pode ser seguido de LETRA.
            self._re = re.compile(r"\b(" + alt + r")(?![A-Z])")
        return self

    def achados_em(self, desc: str) -> list:
        """(termo, molécula, início, fim) de cada termo da carteira achado.

        O termo é necessário para as regras de genérico/fraco/marca/negação;
        `moleculas_em` sozinho perde essa informação.
        """
        if not self._re:
            return []
        n = norm(desc)
        out = []
        for m in self._re.finditer(n):
            t = m.group(1)
            mol = (self.termos.get(t) or self.termos.get(self._sem_e.get(t, ""))
                   or self.termos.get(self._variantes.get(t, "")))
            if mol:
                out.append((t, mol, m.start(), m.end()))
        return out

    def moleculas_em(self, desc: str) -> list:
        """Moléculas da carteira citadas na descrição, sem repetição, em ordem."""
        vistos, out = set(), []
        for _t, m, _i, _f in self.achados_em(desc):
            if m not in vistos:
                vistos.add(m)
                out.append(m)
        return out


#: Grafias alternativas que os planos usam para a mesma molécula da carteira.
#: O termo alternativo existe para BUSCAR na descrição, mas o display é o
#: canônico (senão a cobertura não acha a chave do universo).
SINONIMOS = {"GOSSERRELINA": ("GOSERELINA",), "VALSARTANA": ("VALSARTAN",)}


def termos_da_molecula(nome: str) -> list:
    """Termos de busca de um nome de princípio ativo do cadastro.

    Usa `molecula_norm.base_lista` (o critério canônico de sal do sistema, que
    não reduz a molécula ao ânion: BROMETO DE ROCURÔNIO procura ROCURONIO) e
    tira as palavras genéricas. Associação ('VALSARTANA;SACUBITRIL') gera um
    termo por molécula."""
    from services import molecula_norm as M
    termos = []
    for parte in re.split(r"[;+/]|\bE\b", norm(nome)):
        for t in M.base_lista(parte):
            if t not in GENERICOS and len(t) >= 6 and t not in termos:
                termos.append(t)
                for s in SINONIMOS.get(t, ()):
                    if s not in GENERICOS and s not in termos:
                        termos.append(s)
    return termos


# ── modelo comum ────────────────────────────────────────────────────────

@dataclass
class Compra:
    uf: str
    fonte: str
    chave: str
    tipo: str                 # 'empenho' | 'anulacao' | 'contrato'
    data: str                 # YYYY-MM-DD
    orgao: str
    unidade: str
    fornecedor_cnpj: str
    fornecedor_nome: str
    descricao: str
    valor: float
    valor_pago: float = 0.0
    situacao: str = ""
    elemento: int | None = None
    num_empenho: str = ""
    processo: str = ""

    @property
    def fornecedor_raiz(self) -> str:
        return self.fornecedor_cnpj[:8] if self.fornecedor_cnpj else ""


@dataclass
class Pagamento:
    uf: str
    chave: str
    data: str
    orgao: str
    num_empenho: str
    fornecedor_cnpj: str
    fornecedor_nome: str
    valor: float


@dataclass
class RelatorioMes:
    """O que a fonte disse sobre UM mês. `completo=False` proíbe qualquer
    conclusão por ausência sobre esse mês."""
    uf: str
    ano_mes: str
    fonte: str
    completo: bool = True
    registros: int = 0
    total_fonte: int = 0
    detalhe: list = field(default_factory=list)
    #: arquivo da fonte igual ao da última leitura completa: nada a gravar.
    sem_mudanca: bool = False


# ── CPF disfarçado de CNPJ ──────────────────────────────────────────────

def _dv_cnpj_ok(d: str) -> bool:
    if len(d) != 14 or d == d[0] * 14:
        return False
    def dv(base, pesos):
        s = sum(int(a) * b for a, b in zip(base, pesos)) % 11
        return "0" if s < 2 else str(11 - s)
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    return dv(d[:12], p1) == d[12] and dv(d[:13], [6] + p1) == d[13]


def _dv_cpf_ok(d: str) -> bool:
    if len(d) != 11 or d == d[0] * 11:
        return False
    for n in (9, 10):
        s = sum(int(d[i]) * (n + 1 - i) for i in range(n)) % 11
        if str(0 if s < 2 else 11 - s) != d[n]:
            return False
    return True


_EMPRESA = re.compile(r"\b(LTDA|S\.?A\.?|S/A|EIRELI|ME|EPP|COMERCIO|COM\.|DISTRIB|FARMA|LABORAT|HOSPITAL|"
                      r"INSTITUTO|FUNDO|FUNDACAO|ASSOCIACAO|EMPRESA|SERVICOS|INDUSTRIA|CIA|SOCIEDADE|BANCO)\b")


def cnpj_ou_vazio(s, nome: str = "") -> str:
    """CNPJ de 14 dígitos, ou '' quando o documento é de pessoa física.
    O MA manda CPF completado com zeros à esquerda ('00001673383238' é o CPF
    016.733.832-38): sem conferir, viraria um CNPJ inventado. Quando os dois
    dígitos verificadores batem (acontece com '00000173652360'), decide o nome:
    razão social é CNPJ, nome de pessoa é CPF."""
    d = so_digitos(s)
    if "*" in str(s or "") or "#" in str(s or ""):
        return ""
    if len(d) == 11:
        return ""
    if len(d) > 14 or len(d) < 12:
        return ""
    d = d.zfill(14)
    if d.startswith("000") and _dv_cpf_ok(d[3:]):
        if not _dv_cnpj_ok(d) or not _EMPRESA.search(norm(nome)):
            return ""
    return d


def valor_br(v) -> float:
    """'1.234,5600' ou '688,5' ou 688.5 -> float."""
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip()
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return 0.0


# ── arquivos (CSV/ZIP) dos portais ──────────────────────────────────────

def baixar(sessao, url: str, rotulo: str, timeout: int = 600) -> bytes:
    """Baixa um arquivo inteiro. Falha vira ErroFonte (nunca 'arquivo vazio')."""
    try:
        r = sessao.get(url, timeout=timeout)
    except Exception as e:  # noqa: BLE001
        raise ErroFonte(f"{rotulo}: {e}") from e
    if r.status_code != 200:
        raise ErroFonte(f"{rotulo}: HTTP {r.status_code}")
    dados = r.content
    if not dados:
        raise ErroFonte(f"{rotulo}: arquivo vazio")
    return dados


def texto(dados: bytes) -> str:
    """Bytes de CSV (às vezes gzip, às vezes latin-1) -> texto."""
    import gzip
    if dados[:2] == b"\x1f\x8b":
        dados = gzip.decompress(dados)
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return dados.decode(enc)
        except UnicodeDecodeError:
            continue
    return dados.decode("utf-8", errors="replace")


def linhas_csv(conteudo: str, delimitador: str = ";", aspas: str = '"') -> list:
    """Lista de dicts. `aspas` muda por estado: SC usa apóstrofo e quebra linha
    dentro do histórico."""
    import csv
    import io
    leitor = csv.DictReader(io.StringIO(conteudo, newline=""), delimiter=delimitador, quotechar=aspas)
    return [{(k or "").strip(): (v or "") for k, v in r.items()} for r in leitor]


def csv_do_zip(dados: bytes, nome_contem: str = "") -> str:
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        nomes = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt")) and nome_contem.lower() in n.lower()]
        if not nomes:
            raise ErroFonte(f"ZIP sem CSV ({nome_contem})")
        return texto(z.read(nomes[0]))


def ckan_recursos(sessao, base: str, conjunto: str, rotulo: str) -> list:
    try:
        r = sessao.get(f"{base}/api/3/action/package_show", params={"id": conjunto}, timeout=TIMEOUT)
        j = r.json()
    except Exception as e:  # noqa: BLE001
        raise ErroFonte(f"{rotulo} package_show: {e}") from e
    if r.status_code != 200 or not j.get("success"):
        raise ErroFonte(f"{rotulo} package_show: HTTP {r.status_code}")
    return j["result"].get("resources", [])


class FonteSemMudanca(Exception):
    """O arquivo da fonte é o mesmo da última leitura completa (mesma data de
    alteração e tamanho no catálogo) e os meses pedidos já estão no banco."""


def conferir_versao(sessao, uf: str, anos, chave: str, rec: dict) -> None:
    """Antes de baixar um arquivo grande do catálogo: se a versão (url + data de
    alteração + tamanho informados pelo CKAN) é a da última leitura completa e
    os meses pedidos daquele estado/ano já estão completos no banco, levanta
    FonteSemMudanca — não baixa de novo. Sem informação de versão, baixa."""
    versao = "|".join(str(rec.get(k) or "") for k in ("url", "last_modified", "metadata_modified", "size"))
    if not (rec.get("last_modified") or rec.get("metadata_modified")):
        return
    antigas = getattr(sessao, "_versoes_antigas", None) or {}
    pode = getattr(sessao, "_pode_pular", None)
    if antigas.get(chave) == versao and pode is not None and pode(uf, set(anos)):
        raise FonteSemMudanca(chave)
    novas = getattr(sessao, "_versoes_novas", None)
    if novas is None:
        novas = {}
        try:
            setattr(sessao, "_versoes_novas", novas)
        except AttributeError:
            return
    novas[chave] = (uf, versao)


def cache_ano(sessao, chave: str, ano: int, carregar):
    """Um arquivo anual baixado uma vez por coleta. Erro também fica guardado,
    para não baixar 12 vezes o que falhou."""
    c = getattr(sessao, "_anos", None)
    if c is None:
        c = {}
        try:
            setattr(sessao, "_anos", c)
        except AttributeError:
            pass
    k = (chave, ano)
    if k not in c:
        try:
            c[k] = carregar()
        except (ErroFonte, FonteSemMudanca) as e:
            c[k] = e
    return c[k]


def elemento_de(codigo) -> int | None:
    """'33903009' ou '339030' ou '30 - MATERIAL' ou 30 -> 30."""
    t = str(codigo or "").strip()
    m = re.match(r"^(\d{2})\s*-", t)
    if m:
        return int(m.group(1))
    d = so_digitos(t)
    if len(d) >= 6:
        return int(d[4:6])
    return int(d) if d and len(d) <= 2 else None


def mes_de_um_ano(sessao, uf: str, fonte: str, ano: int, mes: int, carregar, sem_data: bool = False):
    """Para fontes que entregam o ANO de uma vez: baixa (uma vez por coleta),
    converte e devolve só o mês pedido. `sem_data`: a fonte não tem data (PE)."""
    am = f"{ano:04d}-{mes:02d}"
    rel = RelatorioMes(uf, am, fonte)
    res = cache_ano(sessao, uf, ano, lambda: carregar(sessao, ano))
    if isinstance(res, FonteSemMudanca):
        rel.sem_mudanca = True
        rel.detalhe.append("arquivo da fonte sem mudança desde a última leitura completa")
        return [], [], [rel]
    if isinstance(res, ErroFonte):
        rel.completo = False
        rel.detalhe.append(str(res))
        return [], [], [rel]
    compras, pagamentos = res
    if sem_data:
        # Sem data, o ano inteiro é gravado UMA vez: no mês corrente (ano atual)
        # ou em dezembro (anos fechados). Toda atualização inclui o mês corrente.
        from datetime import date
        hoje = date.today()
        vez = (ano == hoje.year and mes == hoje.month) or (ano < hoje.year and mes == 12)
        if not vez:
            compras, pagamentos = [], []
    else:
        compras = [c for c in compras if c.data[:7] == am]
        pagamentos = [p for p in pagamentos if p.data[:7] == am]
    rel.registros = len(compras)
    rel.total_fonte = len(compras) + len(pagamentos)
    return compras, pagamentos, [rel]
