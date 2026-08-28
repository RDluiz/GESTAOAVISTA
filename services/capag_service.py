"""
CAPAG — Capacidade de Pagamento (Tesouro Nacional / COREM).

O que é
-------
Nota de risco fiscal (A/B/C/D) que o Tesouro atribui a cada estado e
município, resumindo três indicadores (endividamento, poupança corrente e
liquidez). Serve aqui como um sinal rápido de saúde financeira do comprador
na Prospecção: um órgão nota D pode fechar edital e atrasar pagamento — vale
saber isso ANTES de disputar.

Por que não é uma chamada de API a cada tela
---------------------------------------------
Não existe API oficial de consulta direta ao CAPAG. O Tesouro publica duas
planilhas XLSX (municípios e estados) no catálogo de dados abertos (CKAN),
atualizadas em média a cada 4 meses (quadrimestral, segundo o próprio
metadado do dataset). Buscar isso a cada requisição seria (a) lento — a
planilha de municípios passa de 20 MB — e (b) inútil, porque o dado não muda
de um dia para o outro.

Por isso o fluxo é:
    1. `verificar_atualizacao()` consulta só os METADADOS do pacote no CKAN
       (`package_show`, um JSON de poucos KB) e olha o id do recurso XLSX
       mais recente.
    2. Compara esse id com o que já foi importado (guardado em `app_meta`
       via `db.get_meta`/`set_meta` — o mesmo mecanismo que o monitor diário
       do PNCP já usa para "já rodei hoje?").
    3. SÓ baixa a planilha (e reprocessa) quando o id mudou, ou quando
       `forcar=True` é pedido explicitamente.
    4. O resultado fica cacheado em `capag_municipios`/`capag_estados`, e é
       ISSO que a Prospecção lê — nunca a rede.

Quem tem CAPAG e quem não tem
-------------------------------
Só estados, DF e municípios são avaliados. Órgãos federais (Exército,
Ministérios, universidades federais, EBSERH...) e consórcios intermunicipais
não têm nota própria — `classificar_orgao()` tenta reconhecer o tipo do
órgão pelo nome para saber em qual tabela (ou em nenhuma) procurar, e
`nota_para()` devolve nota vazia em vez de arriscar um casamento errado.

Sobre o parser da planilha
---------------------------
Não há acesso à planilha real neste ambiente de desenvolvimento para fixar
os nomes exatos das colunas — e mesmo que houvesse, o Tesouro já trocou o
layout dessas planilhas mais de uma vez nos últimos anos. Por isso
`_mapear_colunas()` não assume posição fixa: acha o cabeçalho por conteúdo
(UF, MUNICÍPIO) e reconhece a coluna de nota final por ela conter só letras
A-D, o mesmo espírito de `detectar_layout()` em `reme.py`. Sempre que
`atualizar_se_necessario()`/`verificar_atualizacao()` roda, ela devolve as
colunas que entendeu e uma amostra — é o que a rota `/api/capag/atualizar`
mostra ao admin, para dar para conferir num campo em vez de vasculhar logs.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
from datetime import datetime

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .pncp_service import _norm

logger = logging.getLogger("oncoprod.capag")

CKAN_PACKAGE_SHOW = "https://www.tesourotransparente.gov.br/ckan/api/3/action/package_show"
#: nome interno → dataset no CKAN do Tesouro Transparente.
DATASETS = {"municipios": "capag-municipios", "estados": "capag-estados"}

TIMEOUT_METADADOS = 20   # o package_show é só JSON leve
TIMEOUT_DOWNLOAD = 240   # a planilha de municípios passa de 20 MB

#: A escala oficial tem graus intermediários ('B+' entre B e C) — vistos de
#: verdade na planilha de Estados ("Classificação da CAPAG": A, A+, B, B+, C,
#: D). Aceitar só a letra pura fazia essa coluna nunca ser reconhecida como
#: nota (a maioria das linhas tinha "+"), e o mesmo apagão de "+" também
#: derrubava a detecção dos indicadores 2/3 nos municípios.
_RE_NOTA = re.compile(r"^[ABCD][+-]?$")


def _e_nota(v: str) -> bool:
    return bool(_RE_NOTA.match(v))


def _sessao() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=1.5,
                  status_forcelist=(429, 500, 502, 503, 504))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


# ═════════════════════════════════════════════════════════════════════════════
# Metadados do CKAN — a parte "barata" da checagem
# ═════════════════════════════════════════════════════════════════════════════

def _metadados(dataset: str) -> dict | None:
    """`package_show` do CKAN: só descreve o pacote, não baixa nenhum XLSX."""
    try:
        r = _sessao().get(CKAN_PACKAGE_SHOW, params={"id": dataset}, timeout=TIMEOUT_METADADOS)
        r.raise_for_status()
        j = r.json()
        if not j.get("success"):
            return None
        return j["result"]
    except Exception as e:
        logger.warning("CAPAG: metadados de '%s' indisponíveis (%s)", dataset, e)
        return None


#: Formatos aceitos. Municípios publica em XLSX; Estados publica em CSV —
#: descoberto na prática (a checagem de metadado não distinguia os dois
#: pacotes, e o filtro só aceitava XLSX/XLS, então Estados sempre voltava
#: "nenhum recurso encontrado", mesmo com o pacote respondendo normalmente).
FORMATOS_ACEITOS = ("XLSX", "XLS", "CSV")


def _ultimo_recurso(pacote: dict) -> dict | None:
    """O recurso mais recente do pacote (maior `created`) entre os formatos
    aceitos.

    O pacote acumula todo o histórico ("CAPAG Municípios 2018", 2019...
    até a posição mais atual) — sem isso pegaríamos o primeiro da lista, que
    no CKAN não tem ordem garantida.
    """
    planilhas = [r for r in pacote.get("resources", [])
                 if (r.get("format") or "").upper() in FORMATOS_ACEITOS]
    if not planilhas:
        return None
    return max(planilhas, key=lambda r: r.get("created") or "")


def _referencia_do_recurso(recurso: dict) -> str:
    """'Referência Siconfi: DD/MM/AAAA' mora na descrição do recurso; sem
    isso, usa o nome do recurso ou a data de criação no CKAN."""
    desc = recurso.get("description") or ""
    m = re.search(r"Refer[eê]ncia\s+Siconfi:?\s*(\d{2}/\d{2}/\d{4})", desc, re.IGNORECASE)
    if m:
        return m.group(1)
    return recurso.get("name") or (recurso.get("created") or "")[:10]


def _baixar(url: str, formato: str = "XLSX") -> str:
    """Baixa em streaming para um arquivo temporário; devolve o caminho.
    Chamado só quando `verificar_atualizacao` já confirmou que há novidade."""
    sufixo = "." + (formato or "xlsx").lower()
    fd, caminho = tempfile.mkstemp(suffix=sufixo)
    os.close(fd)
    with _sessao().get(url, timeout=TIMEOUT_DOWNLOAD, stream=True) as r:
        r.raise_for_status()
        with open(caminho, "wb") as fh:
            for bloco in r.iter_content(chunk_size=256 * 1024):
                if bloco:
                    fh.write(bloco)
    return caminho


# ═════════════════════════════════════════════════════════════════════════════
# Leitura da planilha — cabeçalho e colunas por conteúdo, não por posição
# ═════════════════════════════════════════════════════════════════════════════

#: Rótulos aceitos para a coluna que identifica o ente. A planilha de
#: municípios usa "UF"; a de estados às vezes rotula diferente (visto em
#: publicações anteriores do Tesouro: "ESTADO", "UNIDADE DA FEDERAÇÃO") —
#: sem esses sinônimos, a planilha de ESTADOS falha a detectar cabeçalho e a
#: importação inteira fica muda (0 linhas, sem nenhum erro visível na tela).
_TOKENS_UF = ("UF", "ESTADO", "SIGLA UF", "SIGLA", "UNIDADE DA FEDERACAO",
              "UNIDADE FEDERATIVA", "ENTE")


def _linha_tem_cabecalho(celulas, exige_municipio: bool) -> bool:
    normed = [_norm(c) for c in celulas if c is not None]
    tem_uf = any(c in _TOKENS_UF for c in normed)
    if not tem_uf:
        return False
    if not exige_municipio:
        return True
    return any("MUNICIP" in c for c in normed)


def _carregar_linhas_csv(caminho: str) -> list[tuple]:
    """CSV do Tesouro: delimitador e encoding variam (visto: ';' e ',',
    UTF-8 e Latin-1) — `sep=None` com engine python deixa o pandas sniffar
    o delimitador; tenta as duas codificações mais comuns em publicação de
    órgão público brasileiro antes de desistir.
    """
    ultimo_erro: Exception | None = None
    for encoding in ("utf-8-sig", "latin1"):
        try:
            df = pd.read_csv(caminho, sep=None, engine="python", encoding=encoding,
                              header=None, dtype=str, keep_default_na=False)
            return [tuple(l) for l in df.itertuples(index=False, name=None)]
        except Exception as e:
            ultimo_erro = e
    raise ultimo_erro


def _carregar_linhas(caminho: str, formato: str) -> list[tuple]:
    """Lê o arquivo e devolve uma lista de tuplas — a MESMA forma venha de
    XLSX/XLS (openpyxl) ou CSV (pandas), para o resto do parser (detecção
    de cabeçalho por conteúdo) não precisar saber de onde os dados vieram."""
    if (formato or "").upper() == "CSV":
        return _carregar_linhas_csv(caminho)

    import openpyxl
    wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        return list(ws.iter_rows(values_only=True))
    finally:
        wb.close()


def _ler_planilha(caminho: str, exige_municipio: bool,
                  formato: str = "XLSX") -> tuple[list[str], list[tuple], list[list]]:
    """Acha a linha de cabeçalho (procura nas 15 primeiras — o Tesouro
    costuma pôr título e linha em branco antes da tabela de verdade) e
    devolve (cabecalho_normalizado, linhas_de_dados, primeiras_linhas_brutas).

    O terceiro item só serve de diagnóstico: se a detecção falhar (cabeçalho
    vazio), é o que `/api/capag/atualizar` devolve para o admin ver o que o
    arquivo realmente trazia, em vez de um erro mudo sem pista nenhuma.
    """
    linhas = _carregar_linhas(caminho, formato)
    amostra_bruta = [list(l[:10]) for l in linhas[:15]]

    idx = next((i for i, linha in enumerate(linhas[:15])
               if _linha_tem_cabecalho(linha, exige_municipio)), None)
    if idx is None:
        return [], [], amostra_bruta
    cabecalho = [_norm(c) for c in linhas[idx]]
    return cabecalho, linhas[idx + 1:], amostra_bruta


def _valores_amostra(dados: list[tuple], i: int, amostra: int) -> list[str]:
    return [str(l[i]).strip() for l in dados[:amostra] if len(l) > i and l[i] not in (None, "")]


def _parece_nome(vistos: list[str]) -> bool:
    """True se a amostra parece nome de cidade (texto), não um código.

    Necessário porque a planilha real tem MAIS de uma coluna cujo cabeçalho
    contém 'MUNICIP' — a do código IBGE e a do nome — e às vezes (cabeçalho
    mesclado sobre as duas) o texto 'Município' fica ancorado na coluna do
    CÓDIGO, não na do nome. Sem esta checagem de conteúdo, a importação
    grava o código IBGE inteiro no lugar do nome, e o casamento com
    'São Francisco do Brejão' (ou qualquer outro nome) nunca bate — foi
    exatamente isso que aconteceu na primeira importação real.
    """
    if not vistos:
        return False
    nao_numericos = sum(1 for v in vistos if not v.replace(" ", "").isdigit())
    return (nao_numericos / len(vistos)) > 0.9


def _achar_coluna_municipio(cabecalho: list[str], dados: list[tuple],
                            idx_uf: int | None, amostra: int) -> int | None:
    candidatos = [i for i, c in enumerate(cabecalho) if "MUNICIP" in c]
    for i in candidatos:
        if _parece_nome(_valores_amostra(dados, i, amostra)):
            return i

    # Nenhum candidato com rótulo bateu no teste de conteúdo (provável
    # cabeçalho mesclado): tenta a vizinha do primeiro candidato — código e
    # nome quase sempre andam juntos — e por último varre a planilha toda.
    ordem = []
    if candidatos:
        base = candidatos[0]
        ordem += [base + 1, base - 1]
    ordem += [i for i in range(len(cabecalho)) if i not in ordem]
    for i in ordem:
        if i < 0 or i >= len(cabecalho) or i == idx_uf:
            continue
        vistos = _valores_amostra(dados, i, amostra)
        if len(vistos) >= 5 and _parece_nome(vistos):
            return i
    return candidatos[0] if candidatos else None  # melhor esforço, sem garantia


def _mapear_colunas(cabecalho: list[str], dados: list[tuple], exige_municipio: bool) -> dict | None:
    """Descobre a coluna de UF, Município (se aplicável) e a nota final.

    A nota final vem rotulada quando o cabeçalho ajuda ('NOTA CAPAG'). Sem
    rótulo, é a ÚLTIMA coluna cujos valores são quase todos uma letra A-D —
    convenção observada nessas planilhas: indicador 1, 2 e 3 vêm antes, a
    nota consolidada fecha a tabela.
    """
    idx_uf = next((i for i, c in enumerate(cabecalho) if c in _TOKENS_UF), None)
    if idx_uf is None:
        return None

    amostra = min(200, len(dados))
    idx_mun = _achar_coluna_municipio(cabecalho, dados, idx_uf, amostra) if exige_municipio else None
    if exige_municipio and idx_mun is None:
        return None

    # Três rótulos reais já confirmados contra planilha de verdade: "CAPAG"
    # sozinha (Municípios), "Classificação da CAPAG" (Estados) e variações
    # com "Nota". O rótulo exato tem PRIORIDADE sobre a heurística posicional
    # (última coluna com >90% de letra A-D): essa heurística é sensível à
    # amostra — municípios sem DCA publicada têm 'n.d.' bem na coluna certa
    # (a final), o que já a derrubou do teste de pureza para os 5.571
    # municípios reais, e o fallback posicional acabou pegando "Nota 3" no
    # lugar de "CAPAG". Nome de coluna bate primeiro, sem depender de sorte
    # de amostragem.
    idx_nota_rotulada = next(
        (i for i, c in enumerate(cabecalho) if c == "CAPAG"), None)
    if idx_nota_rotulada is None:
        idx_nota_rotulada = next(
            (i for i, c in enumerate(cabecalho)
             if "CAPAG" in c and ("NOTA" in c or "CLASSIFICACAO" in c)), None)
    if idx_nota_rotulada is None:
        idx_nota_rotulada = next(
            (i for i, c in enumerate(cabecalho)
             if c in ("NOTA", "NOTA FINAL", "CLASSIFICACAO", "CLASSIFICACAO FINAL")), None)

    candidatas_letra = []
    for i in range(len(cabecalho)):
        if i in (idx_uf, idx_mun):
            continue
        vistos = [str(l[i]).strip().upper() for l in dados[:amostra]
                  if len(l) > i and l[i] not in (None, "")]
        if len(vistos) < 5:
            continue
        acerto = sum(1 for v in vistos if _e_nota(v)) / len(vistos)
        if acerto > 0.9:
            candidatas_letra.append(i)

    idx_nota = idx_nota_rotulada if idx_nota_rotulada is not None else (
        candidatas_letra[-1] if candidatas_letra else None)
    if idx_nota is None:
        return None

    # Indicadores 1/2/3: best-effort — se não achar, fica em branco. A nota
    # final é o que a tela realmente usa; os indicadores são só contexto.
    indicadores = [i for i in candidatas_letra if i != idx_nota][:3]
    indicadores += [None] * (3 - len(indicadores))

    return {"uf": idx_uf, "municipio": idx_mun, "nota": idx_nota,
            "indicador1": indicadores[0], "indicador2": indicadores[1], "indicador3": indicadores[2]}


def _valor(linha, idx) -> str:
    if idx is None or idx >= len(linha):
        return ""
    v = linha[idx]
    return "" if v is None else str(v).strip()


# ═════════════════════════════════════════════════════════════════════════════
# Importação — substitui a tabela inteira a cada planilha nova
# ═════════════════════════════════════════════════════════════════════════════

def importar_municipios(db, caminho: str, referencia: str, formato: str = "XLSX") -> dict:
    cabecalho, dados, amostra_bruta = _ler_planilha(caminho, exige_municipio=True, formato=formato)
    if not cabecalho:
        return {"ok": False,
                "erro": "Não achei a linha de cabeçalho (UF + Município) nas 15 primeiras linhas.",
                "amostra_bruta": amostra_bruta}
    cols = _mapear_colunas(cabecalho, dados, exige_municipio=True)
    if not cols:
        return {"ok": False, "erro": "Não identifiquei as colunas de UF/Município/Nota nesta planilha.",
                "cabecalho_encontrado": cabecalho}

    registros = []
    for linha in dados:
        uf = _norm(_valor(linha, cols["uf"]))
        municipio = _valor(linha, cols["municipio"])
        nota = _valor(linha, cols["nota"]).upper()
        if not uf or not municipio or not _e_nota(nota):
            continue
        registros.append((
            uf, municipio, _norm(municipio), nota,
            _valor(linha, cols["indicador1"]).upper(),
            _valor(linha, cols["indicador2"]).upper(),
            _valor(linha, cols["indicador3"]).upper(),
            referencia,
        ))

    if not registros:
        return {"ok": False, "erro": "Cabeçalho identificado, mas nenhuma linha de dados válida.",
                "colunas_detectadas": cols, "cabecalho_encontrado": cabecalho}

    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM capag_municipios")
        cur.executemany(
            "INSERT INTO capag_municipios "
            "(uf, municipio, municipio_norm, nota, indicador1, indicador2, indicador3, referencia) "
            "VALUES (?,?,?,?,?,?,?,?)", registros)
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "municipios": len(registros), "colunas_detectadas": cols,
            "amostra": registros[:3]}


def importar_estados(db, caminho: str, referencia: str, formato: str = "XLSX") -> dict:
    cabecalho, dados, amostra_bruta = _ler_planilha(caminho, exige_municipio=False, formato=formato)
    if not cabecalho:
        return {"ok": False,
                "erro": "Não achei a linha de cabeçalho (UF) nas 15 primeiras linhas.",
                "amostra_bruta": amostra_bruta}
    cols = _mapear_colunas(cabecalho, dados, exige_municipio=False)
    if not cols:
        return {"ok": False, "erro": "Não identifiquei as colunas de UF/Nota nesta planilha.",
                "cabecalho_encontrado": cabecalho}

    registros = []
    for linha in dados:
        uf = _norm(_valor(linha, cols["uf"]))
        nota = _valor(linha, cols["nota"]).upper()
        if not uf or not _e_nota(nota):
            continue
        registros.append((
            uf, nota,
            _valor(linha, cols["indicador1"]).upper(),
            _valor(linha, cols["indicador2"]).upper(),
            _valor(linha, cols["indicador3"]).upper(),
            referencia,
        ))

    if not registros:
        return {"ok": False, "erro": "Cabeçalho identificado, mas nenhuma linha de dados válida.",
                "colunas_detectadas": cols, "cabecalho_encontrado": cabecalho}

    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM capag_estados")
        cur.executemany(
            "INSERT INTO capag_estados (uf, nota, indicador1, indicador2, indicador3, referencia) "
            "VALUES (?,?,?,?,?,?)", registros)
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "estados": len(registros), "colunas_detectadas": cols,
            "amostra": registros[:3]}


# ═════════════════════════════════════════════════════════════════════════════
# Orquestração — só baixa quando o CKAN mostra recurso novo
# ═════════════════════════════════════════════════════════════════════════════

def verificar_atualizacao(db, forcar: bool = False) -> dict:
    """Checa municípios e estados; baixa e reimporta só o que mudou.

    `forcar=True` ignora o cache do id de recurso e reimporta mesmo sem
    novidade — útil para o botão manual de admin depois de mexer no parser.
    """
    resultado = {}
    for tipo, dataset in DATASETS.items():
        pacote = _metadados(dataset)
        if pacote is None:
            resultado[tipo] = {"ok": False, "atualizado": False,
                                "erro": "Tesouro Transparente indisponível no momento."}
            continue

        recurso = _ultimo_recurso(pacote)
        if recurso is None:
            resultado[tipo] = {"ok": False, "atualizado": False,
                                "erro": f"Nenhum recurso em formato aceito ({', '.join(FORMATOS_ACEITOS)}) "
                                        f"encontrado no pacote."}
            continue

        resource_id = recurso["id"]
        formato = (recurso.get("format") or "XLSX").upper()
        ja_temos = db.get_meta(f"capag_{tipo}_resource_id", "")
        if resource_id == ja_temos and not forcar:
            resultado[tipo] = {
                "ok": True, "atualizado": False,
                "motivo": "já é a versão mais recente — nada baixado",
                "referencia": db.get_meta(f"capag_{tipo}_referencia", ""),
            }
            continue

        referencia = _referencia_do_recurso(recurso)
        logger.info("CAPAG %s: recurso novo (%s, %s) — baixando…", tipo, referencia, formato)

        caminho = None
        try:
            caminho = _baixar(recurso["url"], formato=formato)
            r = (importar_municipios if tipo == "municipios" else importar_estados)(
                db, caminho, referencia, formato=formato)
        except Exception as e:
            logger.exception("CAPAG %s: falha ao baixar/importar", tipo)
            resultado[tipo] = {"ok": False, "atualizado": False,
                                "erro": f"Falha ao baixar ou ler a planilha: {e}"}
            continue
        finally:
            if caminho and os.path.exists(caminho):
                try:
                    os.unlink(caminho)
                except Exception:
                    pass

        if r.get("ok"):
            db.set_meta(f"capag_{tipo}_resource_id", resource_id)
            db.set_meta(f"capag_{tipo}_referencia", referencia)
            db.set_meta(f"capag_{tipo}_atualizado_em",
                        datetime.now().isoformat(timespec="seconds"))
        r["atualizado"] = bool(r.get("ok"))
        resultado[tipo] = r

    return resultado


def status(db) -> dict:
    """Para o painel de admin: o que está carregado agora e desde quando."""
    conn = db.get_connection()
    try:
        n_mun = conn.execute("SELECT COUNT(*) FROM capag_municipios").fetchone()[0]
        n_uf = conn.execute("SELECT COUNT(*) FROM capag_estados").fetchone()[0]
    except Exception:
        n_mun = n_uf = 0
    finally:
        conn.close()
    return {
        "municipios": {
            "carregados": n_mun,
            "referencia": db.get_meta("capag_municipios_referencia", ""),
            "atualizado_em": db.get_meta("capag_municipios_atualizado_em", ""),
        },
        "estados": {
            "carregados": n_uf,
            "referencia": db.get_meta("capag_estados_referencia", ""),
            "atualizado_em": db.get_meta("capag_estados_atualizado_em", ""),
        },
    }


# ═════════════════════════════════════════════════════════════════════════════
# Classificação do órgão — decide em qual tabela (se alguma) procurar
# ═════════════════════════════════════════════════════════════════════════════
#
# Heurística por nome, porque só estados/DF e municípios têm CAPAG. Errar
# para "desconhecido" é sempre mais seguro que arriscar casar um órgão
# federal com a nota do município onde ele só tem sede.

_MARCADORES_CONSORCIO = ("CONSORCIO",)

_MARCADORES_FEDERAIS = (
    "MINISTERIO", "COMANDO DO EXERCITO", "COMANDO DA AERONAUTICA", "COMANDO DA MARINHA",
    "MARINHA DO BRASIL", "EXERCITO BRASILEIRO", "FORCA AEREA", "UNIVERSIDADE FEDERAL",
    "INSTITUTO FEDERAL", "HOSPITAL FEDERAL", "HOSPITAL UNIVERSITARIO", "EBSERH",
    "FUNASA", "FUNAI", "INSS", "POLICIA FEDERAL", "POLICIA RODOVIARIA FEDERAL",
    "DEFENSORIA PUBLICA DA UNIAO", "JUSTICA FEDERAL", "INCA", "FIOCRUZ",
    "AUTARQUIA FEDERAL", "EMPRESA BRASILEIRA",
)

_MARCADORES_MUNICIPAIS = (
    "MUNICIPIO DE", "PREFEITURA", "CAMARA MUNICIPAL", "FUNDO MUNICIPAL",
    "SECRETARIA MUNICIPAL", "AUTARQUIA MUNICIPAL", "INSTITUTO DE PREVIDENCIA MUNICIPAL",
    "SAAE", "SAMAE", "MUNICIPAL",
)

_MARCADORES_ESTADUAIS = (
    "ESTADO DE", "ESTADO DO", "GOVERNO DO ESTADO", "SECRETARIA DE ESTADO",
    "SECRETARIA ESTADUAL", "FUNDO ESTADUAL", "SECRETARIA DA SAUDE PUBLICA",
    "SECRETARIA DA ADMINISTRACAO PUBLICA", "DEFENSORIA PUBLICA DO ESTADO",
)


def classificar_orgao(orgao: str) -> str:
    """'municipal' | 'estadual' | 'federal' | 'consorcio' | 'desconhecido'."""
    n = _norm(orgao)
    if not n:
        return "desconhecido"
    if any(m in n for m in _MARCADORES_CONSORCIO):
        return "consorcio"
    if any(m in n for m in _MARCADORES_FEDERAIS):
        return "federal"
    if any(m in n for m in _MARCADORES_MUNICIPAIS):
        return "municipal"
    if any(m in n for m in _MARCADORES_ESTADUAIS):
        return "estadual"
    return "desconhecido"


# ═════════════════════════════════════════════════════════════════════════════
# Consulta — usada pela Prospecção
# ═════════════════════════════════════════════════════════════════════════════

def carregar_mapas(db) -> tuple[dict, dict]:
    """Carrega as duas tabelas de uma vez (algumas centenas/milhares de
    linhas) — evita ir ao banco por órgão na hora de montar `por_orgao()`."""
    conn = db.get_connection()
    try:
        mun = pd.read_sql_query(
            "SELECT uf, municipio_norm, nota, indicador1, indicador2, indicador3, referencia "
            "FROM capag_municipios", conn)
        uf_df = pd.read_sql_query(
            "SELECT uf, nota, indicador1, indicador2, indicador3, referencia "
            "FROM capag_estados", conn)
    except Exception:
        return {}, {}
    finally:
        conn.close()

    mapa_mun = {
        (r.uf, r.municipio_norm): {
            "nota": r.nota, "indicador1": r.indicador1, "indicador2": r.indicador2,
            "indicador3": r.indicador3, "referencia": r.referencia,
        } for r in mun.itertuples(index=False)
    } if not mun.empty else {}

    mapa_uf = {
        r.uf: {
            "nota": r.nota, "indicador1": r.indicador1, "indicador2": r.indicador2,
            "indicador3": r.indicador3, "referencia": r.referencia,
        } for r in uf_df.itertuples(index=False)
    } if not uf_df.empty else {}

    return mapa_mun, mapa_uf


def nota_para(mapa_mun: dict, mapa_uf: dict, orgao: str, uf: str, municipio: str) -> dict:
    """A nota CAPAG do comprador desta linha, ou vazia quando não se aplica
    (órgão federal/consórcio) ou não foi encontrada (planilha ainda não
    carregada, ou nome do município não bateu)."""
    tipo = classificar_orgao(orgao)
    info = None
    if tipo == "municipal":
        info = mapa_mun.get((_norm(uf), _norm(municipio)))
    elif tipo == "estadual":
        info = mapa_uf.get(_norm(uf))

    if not info:
        return {"capag_nota": "", "capag_tipo": tipo, "capag_referencia": ""}
    return {"capag_nota": info["nota"], "capag_tipo": tipo,
            "capag_referencia": info["referencia"]}
