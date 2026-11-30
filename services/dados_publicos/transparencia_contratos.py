"""Contratos federais vigentes — API do Portal da Transparência (18/11/2026).

POR QUE EXISTE
--------------
A Pesquisa de Preço do Compras.gov (pesquisa_preco.py) já traz os vencedores
das compras federais, mas só das compras feitas a partir de 2025. A sondagem
de 18/11/2026 (claude/sondagem_transparencia_20261118.md) mostrou que o que
falta são os CONTRATOS AINDA VIGENTES cuja compra é anterior: quem fornece
HOJE ao hospital federal, a que preço e ATÉ QUANDO (ex.: doxorrubicina no
HU do Ceará, pregão 90063/2024, contrato vigente em 2026).

Decisão do Luiz (18/11/2026): para esta fonte vale a VIGÊNCIA, não a data da
compra — entra todo contrato com vigência a partir de 01/01/2025.
Decisão do Luiz (18/11/2026): coleta NACIONAL (27 UFs); a tela filtra pela
região de quem está logado.

COMO FUNCIONA (incremental)
---------------------------
1. Lista de contratos de cada órgão (`/contratos`, 15 por página, filtro de
   vigência): relida inteira a cada rodada — é barata — para achar contratos
   novos e aditivos. A UF vem da UASG (código da unidade gestora = UASG →
   dp_uasg). O estado de cada contrato fica em `dp_tf_contratos`.
2. Itens (`/contratos/itens-contratados`, UMA consulta por contrato — a parte
   cara): só dos contratos novos ou com valor alterado. Aditivo que muda só o
   fim da vigência é propagado aos itens já gravados sem nova consulta.
   Grava contrato por contrato: interrompida, a próxima rodada continua dos
   pendentes.
3. Itens de medicamento vão para `dp_licitacao_itens` (fonte
   `transparencia_contrato`, esfera F) — Mercado, olho da aba Contratos e
   ficha da molécula já leem dali. Item que a Pesquisa de Preço já tem (mesmo
   idCompraItem) não é gravado de novo: a linha dela só ganha `vigencia_fim`.

Silêncio da fonte: listagem que não terminou marca o órgão incompleto e não
encerra nem apaga nada. Sem chave → "sem chave", nunca "zero contratos".
A chave (`TRANSPARENCIA_CHAVE` no .env) nunca vai para log nem resultado.

API: https://api.portaldatransparencia.gov.br/api-de-dados — cabeçalho
`chave-api-dados`; limite 400 req/min (6h–24h), 700 (0h–6h).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import date, datetime
from pathlib import Path

from .comum import cnpj14, norm

logger = logging.getLogger("oncoprod.dados_publicos.transparencia")

BASE = "https://api.portaldatransparencia.gov.br/api-de-dados"
FONTE = "transparencia_contrato"
META_DIA = "transparencia_contratos_dia"
INTERVALO = 0.2                 # ~300 req/min, abaixo do limite de 400
VIGENCIA_DESDE = "01/01/2025"   # decisão do Luiz (18/11/2026): pela vigência
VIGENCIA_ISO = "2025-01-01"
TETO_PAGINAS = 5000             # só contra laço infinito; atingir = incompleto

#: Códigos confirmados pela própria API em 18/11/2026.
ORGAOS = {
    "36000": "Ministério da Saúde",
    "26443": "EBSERH",
    "52121": "Comando do Exército",
    "52131": "Comando da Marinha",
    "52111": "Comando da Aeronáutica",
}

#: Objeto do contrato OBVIAMENTE sem medicamento: os itens nem são buscados.
#: Só o óbvio — na dúvida os itens são lidos (o filtro do item decide).
#: Medido em 18/11/2026: ~40% dos contratos do Exército são da Operação Carro-Pipa.
_OBJETO_SEM_MEDICAMENTO = re.compile(
    r"CARRO[- ]?PIPA|\bPIPA\b|\bOBRAS?\b|\bREFORMA\b|LOCACAO DE VEICULO|VIGILANCIA ARMADA|"
    r"\bVIGILANCIA PATRIMONIAL|LIMPEZA E CONSERVACAO|COMBUSTIVE|PASSAGENS? AERE|"
    r"MANUTENCAO PREDIAL|ENGENHARIA CIVIL|FORNECIMENTO DE AGUA POTAVEL")

#: Item com nome de molécula que NÃO é medicamento — vale mesmo com molécula
#: achada (medido na sondagem: reagente de estradiol, disco de amicacina,
#: amaciante com dialquildimetilamônio, exame terceirizado).
_ITEM_NAO_MEDICAMENTO = re.compile(
    r"\bREAGENTE|DIAGNOSTICO CLINICO|ANTIBIOGRAMA|\bDISCOS?\b|\bEXAMES?\b|DESINFETANTE|AMACIANTE|"
    r"SANEANTE|INDICADOR BIOLOGICO|AGENTE EMBOLICO|\bAPARELHO|\bVENTILADOR|EQUIPAMENTO|"
    r"CONTROLE (DE )?QUALIDADE|HEMOGRAMA|\bDETERGENTE|"
    # 18/11/2026 (1ª carga real): serviço, alimento e material que traziam nome de
    # molécula — análise de água ("bicarbonato"), nutrição parenteral como serviço
    # ("heparina"), brigadeiro, dentifrício, papel.
    r"\bANALISE|\bSERVICOS?\b|PROCEDIMENTOS|\bDOCE\b|BRIGADEIRO|\bPAPEL\b|DENTIFRICIO|CREME DENTAL|"
    # 18/11/2026 (2ª carga): bolo/panetone do Exército e contrato de PDP
    # ("transferência de tecnologia… estimativas de valor") — não é preço de compra.
    r"\bBOLO\b|PANETONE|ALIMENTICIO|TRANSFERENCIA DE TECNOLOGIA")

#: 18/11/2026 (2ª carga real) — contrato de equipamento, TI, serviço ou alimento
#: cuja lista de itens devolve remédio (LINET/camas → aciclovir R$ 17.900; MCR
#: SISTEMAS/software → clonidina; CHINA MEHECO/tomógrafo → abemaciclibe; GMX/gêneros
#: alimentícios → erlotinibe). O item não é daquele contrato: a API devolve itens da
#: compra. Quem decide é o OBJETO — mas se ele fala de medicamento/insumo, entra.
_OBJETO_DE_OUTRA_COISA = re.compile(
    r"SOFTWARE|TECNOLOGIA DA INFORMACAO|LICENCAS? DE|EQUIPAMENTO|\bAPARELHO|\bCAMAS?\b|MOBILIARIO|"
    r"\bLOCACAO|MANUTENCAO|\bSERVICOS?\b|GENEROS ALIMENTICIOS|ALIMENTICIOS|CESSAO DE USO|"
    r"TRANSFERENCIA DE TECNOLOGIA|MICROCOMPUTADOR|ENERGIA ELETRICA|DIESEL|COMBUSTIVE")
_OBJETO_FALA_DE_REMEDIO = re.compile(r"MEDICAMENT|FARMAC|INSUMO|MATERIAIS? MEDIC|NUTRICAO|DIALISE|COMODATO")


def objeto_de_outra_coisa(objeto: str) -> bool:
    o = norm(objeto or "")
    return bool(_OBJETO_DE_OUTRA_COISA.search(o)) and not _OBJETO_FALA_DE_REMEDIO.search(o)

ESTADOS_A_LER = ("pendente", "erro")


# ── chave e cliente HTTP ─────────────────────────────────────────────────

def ler_chave() -> str:
    """TRANSPARENCIA_CHAVE do ambiente ou do .env da pasta do sistema."""
    chave = os.environ.get("TRANSPARENCIA_CHAVE", "").strip()
    if chave:
        return chave
    env = Path(__file__).resolve().parents[2] / ".env"
    try:
        for linha in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            linha = linha.strip()
            if linha.startswith("TRANSPARENCIA_CHAVE="):
                return linha.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


class Cliente:
    """GET com ritmo e nova tentativa em 429/5xx/rede. Nunca expõe a chave."""

    def __init__(self, sessao, chave: str, intervalo: float = INTERVALO, dormir=time.sleep):
        self.s = sessao
        self._headers = {"chave-api-dados": chave, "Accept": "application/json"}
        self.intervalo = intervalo
        self.dormir = dormir
        self.requisicoes = 0
        self.erros: list[str] = []
        self._ultima = 0.0

    def get(self, caminho: str, **params):
        """JSON da resposta, ou None (falha registrada em self.erros)."""
        url = f"{BASE}{caminho}"
        for tentativa in range(3):
            espera = self.intervalo - (time.time() - self._ultima)
            if espera > 0:
                self.dormir(espera)
            self._ultima = time.time()
            self.requisicoes += 1
            try:
                r = self.s.get(url, params=params, headers=self._headers, timeout=60)
            except Exception as e:  # noqa: BLE001
                if tentativa < 2:
                    self.dormir(5 * (tentativa + 1))
                    continue
                self.erros.append(f"{caminho} {params}: {type(e).__name__}")
                return None
            if r.status_code in (429, 500, 502, 503, 504) and tentativa < 2:
                self.dormir(5 * (tentativa + 1))
                continue
            if r.status_code != 200:
                self.erros.append(f"{caminho} {params}: HTTP {r.status_code}")
                return None
            try:
                return r.json()
            except ValueError:
                self.erros.append(f"{caminho} {params}: resposta não é JSON")
                return None
        return None


# ── tabelas ──────────────────────────────────────────────────────────────

def garantir_tabelas(db) -> None:
    from . import licitacoes
    licitacoes.garantir_tabela(db, forcar=True)        # cria a coluna vigencia_fim
    conn = db.get_connection()
    try:
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_tf_contratos (
                    id INTEGER PRIMARY KEY, orgao TEXT, ug TEXT, ug_nome TEXT, uf TEXT, orgao_cnpj TEXT,
                    numero TEXT, objeto TEXT, fornecedor_nome TEXT, fornecedor_cnpj TEXT,
                    data_assinatura TEXT, vigencia_fim TEXT, valor REAL,
                    itens_estado TEXT, itens_valor_lido REAL, itens_lidos_em TEXT, itens_chaves TEXT,
                    visto_em TEXT)""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dp_tf_estado ON dp_tf_contratos(itens_estado)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS dp_tf_coletas (
                    orgao TEXT PRIMARY KEY, completo INTEGER, lidos INTEGER, paginas INTEGER,
                    detalhe TEXT, coletado_em TEXT)""")
    finally:
        conn.close()


# ── conversões ───────────────────────────────────────────────────────────

def valor_reais(v) -> float:
    """'R$ 1.010,00' → 1010.0; número passa direto; vazio → 0."""
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d,.-]", "", str(v or ""))
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _data(v) -> str:
    s = str(v or "")[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


# ── 1. lista de contratos ────────────────────────────────────────────────

#: 18/11/2026 — MEDIDO (scripts/medicoes/sondar_filtro_vigencia.py, EBSERH): a API
#: devolve o contrato cuja vigência INTEIRA cabe na janela — início ≥ dataInicial
#: E fim ≤ dataFinal. Janela 2025→hoje: 0 vigentes (só os já encerrados);
#: 2026→2026: 18; 2025→2031: 471 vigentes nas 900 primeiras. Janela larga é aceita.
#: Por isso: dataInicial recuada (pega o vigente que começou antes de 2025) e
#: dataFinal bem à frente (pega o que vence daqui a anos). Contrato que terminou
#: antes de 2025 vem na lista mas não tem os itens buscados.
LISTA_DESDE = "01/01/2023"
ANOS_A_FRENTE = 6
#: Lista inteira 1×/semana; nos outros dias só os contratos que COMEÇARAM nos
#: últimos N dias (os novos). Aditivo de prazo/valor de contrato antigo é pego na
#: lista semanal.
DIAS_JANELA_CURTA = 120
DIAS_ENTRE_COMPLETAS = 7
META_COMPLETA = "transparencia_lista_completa_{orgao}"


def janela(hoje: date, completa: bool) -> tuple[str, str]:
    from datetime import timedelta
    d_fim = f"31/12/{hoje.year + ANOS_A_FRENTE}"
    if completa:
        return LISTA_DESDE, d_fim
    return (hoje - timedelta(days=DIAS_JANELA_CURTA)).strftime("%d/%m/%Y"), d_fim


def precisa_lista_completa(db, orgao: str, hoje: date) -> bool:
    v = db.get_meta(META_COMPLETA.format(orgao=orgao), "") or ""
    try:
        return (hoje - date.fromisoformat(v[:10])).days >= DIAS_ENTRE_COMPLETAS
    except ValueError:
        return True


def listar_contratos(cli: Cliente, orgao: str, hoje: date, completa: bool = True) -> tuple[list, bool, int]:
    """(contratos, completo, páginas lidas). Pagina até a página vazia."""
    d_ini, d_fim = janela(hoje, completa)
    lista: list = []
    pagina = 1
    while pagina <= TETO_PAGINAS:
        js = cli.get("/contratos", codigoOrgao=orgao, dataInicial=d_ini, dataFinal=d_fim, pagina=pagina)
        if js is None or not isinstance(js, list):
            return _sem_repetir(lista), False, pagina - 1
        if not js:
            return _sem_repetir(lista), True, pagina - 1
        lista += js
        pagina += 1
    return _sem_repetir(lista), False, TETO_PAGINAS


def _sem_repetir(lista: list) -> list:
    vistos, out = set(), []
    for c in lista:
        k = c.get("id")
        if k not in vistos:
            vistos.add(k)
            out.append(c)
    return out


def _unidades(conn) -> dict:
    try:
        return {str(c): (uf or "", cnpj14(cnpj), nome or "")
                for c, cnpj, nome, uf in conn.execute("SELECT codigo, cnpj_orgao, nome, uf FROM dp_uasg")}
    except Exception:  # noqa: BLE001 — cadastro de UASG ainda não criado
        return {}


def sincronizar_lista(conn, orgao: str, contratos: list, agora: str) -> dict:
    """Grava/atualiza os contratos; decide quais precisam dos itens."""
    unidades = _unidades(conn)
    res = {"novos": 0, "alterados": 0, "vigencia_alterada": 0, "sem_uf": 0, "pulados": 0}
    vistos = set()
    for c in contratos:
        try:
            cid = int(c.get("id"))
        except (TypeError, ValueError):
            continue
        if cid in vistos:
            continue
        vistos.add(cid)
        ug = c.get("unidadeGestora") or {}
        cod = str(ug.get("codigo") or "")
        uf, cnpj_ug, _nome = unidades.get(cod, ("", "", ""))
        forn = c.get("fornecedor") or {}
        orgao_cnpj = cnpj_ug or cnpj14((ug.get("orgaoVinculado") or {}).get("cnpj"))
        linha = {
            "id": cid, "orgao": orgao, "ug": cod, "ug_nome": " ".join(str(ug.get("nome") or "").split()),
            "uf": uf, "orgao_cnpj": orgao_cnpj, "numero": str(c.get("numero") or ""),
            "objeto": " ".join(str(c.get("objeto") or "").split())[:1000],
            "fornecedor_nome": " ".join(str(forn.get("nome") or "").split()),
            "fornecedor_cnpj": cnpj14(forn.get("cnpjFormatado") or forn.get("cnpj")),
            "data_assinatura": _data(c.get("dataAssinatura")), "vigencia_fim": _data(c.get("dataFimVigencia")),
            "valor": valor_reais(c.get("valorFinalCompra")),
        }
        if linha["vigencia_fim"] and linha["vigencia_fim"] < VIGENCIA_ISO:
            estado_novo = "fora_do_periodo"        # terminou antes de 2025 (regra do Luiz)
        elif not uf:
            estado_novo = "sem_uf"
        elif _OBJETO_SEM_MEDICAMENTO.search(norm(linha["objeto"])):
            estado_novo = "pulado_objeto"
        else:
            estado_novo = "pendente"
        antes = conn.execute("SELECT itens_estado, itens_valor_lido, vigencia_fim, itens_chaves "
                             "FROM dp_tf_contratos WHERE id=?", (cid,)).fetchone()
        if antes is None:
            estado = estado_novo
            res["novos"] += 1
        else:
            est_ant, valor_lido, fim_ant, chaves = antes
            estado = est_ant
            if est_ant == "sem_uf" and uf:
                estado = estado_novo
            if est_ant == "lido" and round(float(valor_lido or 0), 2) != round(linha["valor"], 2):
                estado = "pendente"            # aditivo de valor: itens podem ter mudado
                res["alterados"] += 1
            if (fim_ant or "") != linha["vigencia_fim"] and chaves:
                lista = json.loads(chaves)
                conn.executemany("UPDATE dp_licitacao_itens SET vigencia_fim=? WHERE uf=? AND chave=?",
                                 [(linha["vigencia_fim"], uf_c, ch) for uf_c, ch in lista])
                res["vigencia_alterada"] += 1
        res["sem_uf"] += estado == "sem_uf"
        res["pulados"] += estado == "pulado_objeto"
        conn.execute(
            "INSERT INTO dp_tf_contratos (id, orgao, ug, ug_nome, uf, orgao_cnpj, numero, objeto, fornecedor_nome, "
            "fornecedor_cnpj, data_assinatura, vigencia_fim, valor, itens_estado, visto_em) "
            "VALUES (:id,:orgao,:ug,:ug_nome,:uf,:orgao_cnpj,:numero,:objeto,:fornecedor_nome,:fornecedor_cnpj,"
            ":data_assinatura,:vigencia_fim,:valor,:estado,:agora) "
            "ON CONFLICT(id) DO UPDATE SET orgao=excluded.orgao, ug=excluded.ug, ug_nome=excluded.ug_nome, "
            "uf=excluded.uf, orgao_cnpj=excluded.orgao_cnpj, numero=excluded.numero, objeto=excluded.objeto, "
            "fornecedor_nome=excluded.fornecedor_nome, fornecedor_cnpj=excluded.fornecedor_cnpj, "
            "data_assinatura=excluded.data_assinatura, vigencia_fim=excluded.vigencia_fim, valor=excluded.valor, "
            "itens_estado=excluded.itens_estado, visto_em=excluded.visto_em",
            {**linha, "estado": estado, "agora": agora})
    return res


# ── 2. itens ─────────────────────────────────────────────────────────────

def ler_itens(cli: Cliente, cid: int):
    """Itens do contrato, sem repetição; None se a consulta falhou.
    Só a página 1: a página 2 repete os mesmos itens (medido em 18/11/2026)."""
    js = cli.get("/contratos/itens-contratados", id=cid, pagina=1)
    if js is None or not isinstance(js, list):
        return None
    out, vistos = [], set()
    for it in js:
        k = (str(it.get("numero") or ""), str(it.get("descricao") or ""),
             str(it.get("descComplementarItemCompra") or ""))
        if k not in vistos:
            vistos.add(k)
            out.append(it)
    return out


def item_tc(it: dict, c: dict) -> dict:
    """Item do contrato → linha de dp_licitacao_itens (antes de classificar)."""
    numero = str(it.get("numero") or "")
    desc = " ".join(f"{it.get('descricao') or ''} {it.get('descComplementarItemCompra') or ''}".split())
    qtd = valor_reais(it.get("quantidade"))
    unit = valor_reais(it.get("valor"))
    raiz = (c["fornecedor_cnpj"] or "")[:8]
    num_lic = (f"{int(numero[8:13])}/{numero[13:17]}"
               if len(numero) >= 17 and numero[8:17].isdigit() else "")
    data = c["data_assinatura"] or ""
    return {
        "uf": c["uf"], "chave": f"tc{numero or c['id']}-{raiz or 'pf'}", "fonte": FONTE, "esfera": "F",
        "orgao": f"{c['ug_nome']} · UASG {c['ug']}" if c["ug"] else c["ug_nome"],
        "orgao_cnpj": c["orgao_cnpj"], "processo": numero[:17] if len(numero) >= 17 else str(c["id"]),
        "numero_licitacao": num_lic, "modalidade": f"Contrato {c['numero']}".strip(),
        "registro_preco": 0, "numero_controle_pncp": "", "data": data, "ano_mes": data[:7],
        "descricao": desc, "unidade_medida": "", "quantidade": qtd, "valor_unit_estimado": 0.0,
        "valor_unit_homologado": unit, "valor_total_homologado": round(qtd * unit, 2) if qtd and unit else 0.0,
        "fornecedor_cnpj": c["fornecedor_cnpj"], "fornecedor_raiz": raiz,
        "fornecedor_nome": c["fornecedor_nome"], "marca": "", "vigencia_fim": c["vigencia_fim"],
        "_numero": numero,
    }


def _ja_na_pesquisa(conn, uf: str, numero: str) -> list:
    """Linhas da Pesquisa de Preço do mesmo idCompraItem (chave 'pp{numero}-{raiz}')."""
    if not numero:
        return []
    ini = f"pp{numero}-"
    return [r[0] for r in conn.execute(
        "SELECT chave FROM dp_licitacao_itens WHERE uf=? AND chave>=? AND chave<?",
        (uf, ini, f"pp{numero}.")).fetchall()]


def gravar_contrato(conn, c: dict, itens: list, indice, agora: str) -> dict:
    """Classifica e grava os itens de um contrato e marca-o lido (uma transação)."""
    from . import licitacoes as L
    res = {"gravados": 0, "ja_na_pesquisa_de_preco": 0, "descartados": 0}
    chaves: list = []
    linhas = []
    outra_coisa = objeto_de_outra_coisa(c.get("objeto") or "")
    for it in itens:
        bruto = item_tc(it, c)
        if outra_coisa or _ITEM_NAO_MEDICAMENTO.search(norm(bruto["descricao"])):
            res["descartados"] += 1
            continue
        cl = L.classificar(bruto, indice)
        if cl is None:
            res["descartados"] += 1
            continue
        pp = _ja_na_pesquisa(conn, c["uf"], bruto["_numero"])
        if pp:
            conn.executemany("UPDATE dp_licitacao_itens SET vigencia_fim=? WHERE uf=? AND chave=?",
                             [(c["vigencia_fim"], c["uf"], k) for k in pp])
            chaves += [[c["uf"], k] for k in pp]
            res["ja_na_pesquisa_de_preco"] += 1
            continue
        cl["coletado_em"] = agora
        if [c["uf"], cl["chave"]] not in chaves:
            linhas.append(tuple(cl.get(k) for k in L._COLS))
            chaves.append([c["uf"], cl["chave"]])
            res["gravados"] += 1
    if linhas:
        conn.executemany(L._SQL, linhas)
    conn.execute("UPDATE dp_tf_contratos SET itens_estado='lido', itens_valor_lido=valor, itens_lidos_em=?, "
                 "itens_chaves=? WHERE id=?", (agora, json.dumps(chaves), c["id"]))
    return res


# ── orquestração ─────────────────────────────────────────────────────────

def _itens_por_rodada() -> int:
    try:
        return max(0, int(os.environ.get("TRANSPARENCIA_ITENS_POR_RODADA", "3000")))
    except ValueError:
        return 3000


def _limpar_recusados(db) -> int:
    """Tira as linhas desta fonte que o filtro atual recusa (o filtro cresceu
    depois da 1ª carga). São linhas DERIVADAS por nós, não ausência na fonte."""
    conn = db.get_connection()
    try:
        ruins = [(uf, ch) for uf, ch, d in conn.execute(
            "SELECT uf, chave, descricao FROM dp_licitacao_itens WHERE fonte=?", (FONTE,))
            if _ITEM_NAO_MEDICAMENTO.search(norm(d or ""))]
        # 18/11/2026: e as que vieram de contrato de equipamento/TI/serviço/alimento.
        for obj, ch in conn.execute("SELECT objeto, itens_chaves FROM dp_tf_contratos "
                                    "WHERE itens_chaves IS NOT NULL AND itens_chaves<>'[]'").fetchall():
            if objeto_de_outra_coisa(obj or ""):
                ruins += [(uf, k) for uf, k in json.loads(ch or "[]") if k.startswith("tc")]
        if ruins:
            with conn:
                conn.executemany("DELETE FROM dp_licitacao_itens WHERE uf=? AND chave=? AND fonte=?",
                                 [(uf, k, FONTE) for uf, k in ruins])
        return len(ruins)
    finally:
        conn.close()


def atualizar(db, sessao=None, hoje: date | None = None, progresso=None, limite_itens: int | None = None,
              forcar: bool = False, orgaos: dict | None = None, intervalo: float = INTERVALO,
              dormir=time.sleep) -> dict:
    """Uma rodada: lista os contratos de todos os órgãos e lê os itens pendentes.
    No máximo 1×/dia completa (META_DIA); incompleta, a próxima rodada continua."""
    hoje = hoje or date.today()
    if not forcar and db.get_meta(META_DIA, "") == hoje.isoformat():
        return {"ja_feita_hoje": True}
    chave = ler_chave()
    if not chave:
        return {"completo": False, "erro": "Sem chave da API (TRANSPARENCIA_CHAVE no .env)"}
    avisar = progresso or (lambda texto: None)
    garantir_tabelas(db)
    _limpar_recusados(db)
    if sessao is None:
        from .comum import nova_sessao
        sessao = nova_sessao()
    cli = Cliente(sessao, chave, intervalo=intervalo, dormir=dormir)
    orgaos = orgaos or ORGAOS
    agora = datetime.now().isoformat(timespec="seconds")
    resumo: dict = {"orgaos": {}, "itens": {}}

    for cod, nome in orgaos.items():
        avisar(f"contratos federais: {nome}")
        completa = precisa_lista_completa(db, cod, hoje)
        contratos, completo, paginas = listar_contratos(cli, cod, hoje, completa)
        if completa and completo:
            db.set_meta(META_COMPLETA.format(orgao=cod), hoje.isoformat())
        conn = db.get_connection()
        try:
            with conn:
                r = sincronizar_lista(conn, cod, contratos, agora)
                conn.execute(
                    "INSERT INTO dp_tf_coletas (orgao, completo, lidos, paginas, detalhe, coletado_em) "
                    "VALUES (?,?,?,?,?,?) ON CONFLICT(orgao) DO UPDATE SET completo=excluded.completo, "
                    "lidos=excluded.lidos, paginas=excluded.paginas, detalhe=excluded.detalhe, "
                    "coletado_em=excluded.coletado_em",
                    (cod, int(completo), len(contratos), paginas,
                     "" if completo else "; ".join(cli.erros[-3:])[:500], agora))
        finally:
            conn.close()
        resumo["orgaos"][cod] = {"nome": nome, "contratos": len(contratos), "completo": completo, **r}

    limite = _itens_por_rodada() if limite_itens is None else limite_itens
    conn = db.get_connection()
    try:
        from . import licitacoes as L
        _u, indice = L._universo(conn)
        pend = conn.execute(
            f"SELECT id, orgao, ug, ug_nome, uf, orgao_cnpj, numero, objeto, fornecedor_nome, fornecedor_cnpj, "
            f"data_assinatura, vigencia_fim FROM dp_tf_contratos WHERE itens_estado IN "
            f"({','.join('?' * len(ESTADOS_A_LER))}) AND orgao IN ({','.join('?' * len(orgaos))}) "
            f"ORDER BY data_assinatura DESC, id", (*ESTADOS_A_LER, *orgaos)).fetchall()
    finally:
        conn.close()
    cols = ("id", "orgao", "ug", "ug_nome", "uf", "orgao_cnpj", "numero", "objeto", "fornecedor_nome", "fornecedor_cnpj",
            "data_assinatura", "vigencia_fim")
    tot = {"contratos_lidos": 0, "gravados": 0, "ja_na_pesquisa_de_preco": 0, "descartados": 0, "erros": 0}
    for n, row in enumerate(pend[:limite], 1):
        c = dict(zip(cols, row))
        if n % 50 == 0:
            avisar(f"contratos federais: itens {n} de {min(limite, len(pend))}")
        itens = ler_itens(cli, c["id"])
        conn = db.get_connection()
        try:
            with conn:
                if itens is None:
                    conn.execute("UPDATE dp_tf_contratos SET itens_estado='erro' WHERE id=?", (c["id"],))
                    tot["erros"] += 1
                    continue
                g = gravar_contrato(conn, c, itens, indice, agora)
        finally:
            conn.close()
        tot["contratos_lidos"] += 1
        for k in ("gravados", "ja_na_pesquisa_de_preco", "descartados"):
            tot[k] += g[k]
    conn = db.get_connection()
    try:
        tot["pendentes"] = conn.execute(
            f"SELECT COUNT(*) FROM dp_tf_contratos WHERE itens_estado IN ({','.join('?' * len(ESTADOS_A_LER))}) "
            f"AND orgao IN ({','.join('?' * len(orgaos))})", (*ESTADOS_A_LER, *orgaos)).fetchone()[0]
    finally:
        conn.close()
    resumo["itens"] = tot
    resumo["requisicoes"] = cli.requisicoes
    resumo["completo"] = all(o["completo"] for o in resumo["orgaos"].values()) and tot["pendentes"] == 0
    if resumo["completo"]:
        db.set_meta(META_DIA, hoje.isoformat())
    logger.info("Contratos federais: %s", {k: v for k, v in resumo.items() if k != "orgaos"})
    return resumo


def situacao(db) -> dict:
    """Para a tela: por órgão, quando leu, se completou, e quantos contratos/itens."""
    garantir_tabelas(db)
    conn = db.get_connection()
    try:
        coletas = {o: {"completo": bool(c), "lidos": l, "coletado_em": em}
                   for o, c, l, em in conn.execute("SELECT orgao, completo, lidos, coletado_em FROM dp_tf_coletas")}
        estados = {}
        for o, e, n in conn.execute("SELECT orgao, itens_estado, COUNT(*) FROM dp_tf_contratos GROUP BY 1, 2"):
            estados.setdefault(o, {})[e] = n
        itens = conn.execute("SELECT COUNT(*) FROM dp_licitacao_itens WHERE fonte=?", (FONTE,)).fetchone()[0]
    finally:
        conn.close()
    return {"orgaos": [{"codigo": o, "nome": n, **coletas.get(o, {}), "contratos": estados.get(o, {})}
                       for o, n in ORGAOS.items()],
            "itens_gravados": itens, "ultima_completa": db.get_meta(META_DIA, "") or ""}
