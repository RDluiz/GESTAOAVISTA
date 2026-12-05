"""
Serviço de Títulos em Aberto.
Importa titulos_vencidos.csv da pasta Job Diário, detecta pagamentos
automáticos (títulos que desapareceram da lista) e prepara emails de cobrança.
"""
import functools
import logging
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


def _to_float(v) -> float:
    try:
        return float(str(v).replace(",", ".").strip())
    except Exception:
        return 0.0


def _to_int(v) -> int:
    try:
        return int(float(str(v).strip()))
    except Exception:
        return 0


def _to_float_or_none(v):
    """Como _to_float, mas retorna None (NULL no SQL) quando o valor não veio
    da fonte, em vez de 0.0.

    Diferença importante para perda/recuperação: um título pode legitimamente
    zerar a perda quando é reclassificado (ex.: PERDA → RECUPERAÇÃO). Se
    _to_float fosse usado aqui, esse 0 legítimo ficaria indistinguível de
    "a planilha não trouxe essa coluna" (caso do formato Export, que não tem
    PERDA/RECUPERAÇÃO) — e o UPSERT preservaria o valor antigo por engano.
    Com None, o UPSERT (COALESCE simples) só preserva o valor antigo quando
    a fonte realmente não informou nada; um 0 explícito sobrescreve.
    """
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none", ""):
        return None
    try:
        return float(s.replace(",", ".").strip())
    except Exception:
        return None


def _normalizar_nome_coluna(s) -> str:
    """Normaliza nome de coluna vindo de planilha.

    Os relatórios às vezes têm quebras de linha, espaços não separáveis ou
    espaços duplos no cabeçalho (ex.: 'PERDA+\\nRECUPERAÇÃO'). Colapsa tudo
    em espaços simples — assim o COL_MAP precisa conhecer só a forma limpa.
    """
    s = str(s).replace("\n", " ").replace("\r", " ").replace(" ", " ")
    return " ".join(s.split()).strip()


# Mapeia nome de mês (completo ou abreviado) para número. Usado para derivar
# o nome interno das colunas "PERDA MÊS <mês>" — o relatório muda de mês a
# cada importação (agosto → SETEMBRO/OUTUBRO; setembro → OUTUBRO/NOVEMBRO).
_MESES_NUM = {
    "JANEIRO": 1, "JAN": 1,
    "FEVEREIRO": 2, "FEV": 2,
    "MARÇO": 3, "MARCO": 3, "MAR": 3,
    "ABRIL": 4, "ABR": 4,
    "MAIO": 5, "MAI": 5,
    "JUNHO": 6, "JUN": 6,
    "JULHO": 7, "JUL": 7,
    "AGOSTO": 8, "AGO": 8,
    "SETEMBRO": 9, "SET": 9,
    "OUTUBRO": 10, "OUT": 10,
    "NOVEMBRO": 11, "NOV": 11,
    "DEZEMBRO": 12, "DEZ": 12,
}


def _mes_to_key(nome_mes: str) -> str:
    """Converte 'SETEMBRO'/'SET' (completo ou abreviado, case-insensitive)
    no nome interno da coluna de perda.

    Mês reconhecido → 'perda_<numero>_<nome>' (ex.: 'perda_9_setembro'),
    ordenável e estável. Mês não reconhecido → 'perda_<slug>' (ex.:
    'perda_setembro' — mantém os nomes antigos funcionando).
    """
    n = str(nome_mes or "").strip().upper()
    num = _MESES_NUM.get(n)
    slug = n.lower()
    if num:
        return f"perda_{num}_{slug}"
    return f"perda_{slug}"


def _clean_num_str(v) -> str:
    """Normaliza string numérica: remove sufixo .0 e zeros à esquerda.

    Exemplos:
        '26000225710.0' → '26000225710'
        '0199876'       → '199876'
        '199876'        → '199876'
        'nan'           → ''
    """
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none", ""):
        return ""
    try:
        return str(int(float(s)))
    except (ValueError, OverflowError):
        return s


def _fmt_date(v) -> str:
    """Converte qualquer formato de data para DD/MM/AAAA.

    Aceita: YYYY-MM-DD, YYYY-MM-DD HH:MM:SS, DD/MM/AAAA, etc.
    Retorna string vazia se não conseguir parsear.

    PERFORMANCE (01/10/2026): é chamada linha a linha via `.apply` — 8.444
    vezes por abertura da Inadimplência — e cada `pd.to_datetime` escalar
    custa ~0,4 ms (adivinha o formato). Era 97% dos ~2-4 s da tela. As datas
    se repetem muito, então o resultado é memorizado por texto
    (`_fmt_date_txt`); a saída é idêntica à de antes.
    """
    return _fmt_date_txt(str(v).strip())


@functools.lru_cache(maxsize=65536)
def _fmt_date_txt(s: str) -> str:
    if not s or s.lower() in ("nan", "none", "", "nat"):
        return ""
    try:
        if "/" in s and len(s.split("/")[0]) == 2:
            # Já pode estar em DD/MM/AAAA — confirma e retorna
            dt = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
        else:
            dt = pd.to_datetime(s, errors="coerce")
        if pd.isna(dt):
            return s
        return dt.strftime("%d/%m/%Y")
    except Exception:
        return s


def _parse_vencimento(serie: "pd.Series") -> "pd.Series":
    """Converte a coluna `vencimento` da tabela `inadimplencia` para datetime.

    Essa coluna é SEMPRE gravada em ISO ('YYYY-MM-DD' ou
    'YYYY-MM-DD HH:MM:SS') pelo pipeline de importação/leitura do SQLite —
    nunca em DD/MM/AAAA. Por isso o parse aqui é feito SEM `dayfirst=True`.

    CORRIGIDO em 11/08/2026 (auditoria independente, achado P0-2): o código
    antigo usava `pd.to_datetime(..., dayfirst=True)` nesta coluna. O
    `pd.to_datetime` infere o formato em LOTE (para a Series inteira de uma
    vez, usando os valores não-ambíguos como âncora) — quando o lote é
    pequeno ou tem muitas linhas com dia E mês <= 12 ao mesmo tempo,
    `dayfirst=True` troca dia e mês mesmo em strings ISO inequívocas.
    Exemplo real, reproduzido com dado de produção (filtro por UF=GO):
    ``2026-08-23`` (23 de agosto, ainda não vencido) virava um valor sem
    sentido de "dias de atraso" e o título sumia do painel de risco
    (zona "sem_data"), escondendo ~R$1,55 milhão em títulos daquele
    estado. Não use `dayfirst=True` nesta coluna — se algum dia a coluna
    passar a aceitar DD/MM/AAAA como entrada, resolva na importação
    (grava sempre ISO), não aqui.
    """
    return pd.to_datetime(serie, errors="coerce")


# Colunas do CSV (linha 3 = cabeçalho; linhas 1-2 são metadados a pular)
# Aceita variações de nome (com ponto, espaço, acento ou sem)
COL_MAP = {
    "Cliente":          "cliente",
    "Nome":             "nome",
    "Supervisor":       "supervisor",
    "Representante":    "representante",
    # Variações da coluna de número do documento
    "N doc.":           "ndoc",
    "N.doc.":           "ndoc",
    "N. doc.":          "ndoc",
    "Ndoc":             "ndoc",
    "Setor do ERC":     "setor_erc",
    "Setor do Er":      "setor_erc",
    "Setor do ER":      "setor_erc",
    "Texto":            "texto",
    "Referência":       "referencia",
    "Referencia":       "referencia",
    "Atribuição":       "atribuicao",
    "Atribuicao":       "atribuicao",
    "Tipo":             "tipo",
    "Data Doc.":        "data_doc",
    "Data.Doc.":        "data_doc",
    "Data Doc":         "data_doc",
    "Venc.Liq.":        "venc_liq",
    "Venc. Liq.":       "venc_liq",
    "Venc Liq":         "venc_liq",
    "Montante":         "montante",
    "Mont. Desco":      "mont_desc",
    "Mont.Desc":        "mont_desc",
    "Mont. Desc.":      "mont_desc",
    "Mont.Desc.":       "mont_desc",
    "FrmPgto":          "frm_pgto",
    "FrmPgtc":          "frm_pgto",
    "Frm.Pgto":         "frm_pgto",
    "Bco empr.":        "bco_empr",
    "Bco.empr":         "bco_empr",
    "Bco.empr.":        "bco_empr",
    "Chv.ref 3":        "chv_ref3",
    "Chv.ref":          "chv_ref3",
    "Chv.ref?":         "chv_ref3",
    "Local":            "local",
    "PLP":              "plp",
    "PLF":              "plp",
    "Cnt. Créd.":       "cnt_cred",
    "Cnt. Cred.":       "cnt_cred",
    "Cnt.Créd":         "cnt_cred",
    "Nome Cnt. Créd.":  "nome_cnt_cred",
    "Nome Cnt. Cred.":  "nome_cnt_cred",
    "Nome Cnt.Créd":    "nome_cnt_cred",
    "Bandeira":         "bandeira",
    "Empresa":          "empresa",
    "Tp. Devol.":       "tp_devol",
    "Tp.Devol.":        "tp_devol",
}

#: Trava da baixa pelo CSV diário (04/12/2026, item 2 dos riscos). Mais que
#: esta fração dos títulos ABERTOS sumindo de uma vez = arquivo suspeito
#: (vazio, cortado, filtrado ou trocado), e nenhum deles é dado como PAGO
#: nessa carga. Medido nos logs de 09/11 a 04/12/2026: a maior baixa legítima
#: num arquivo foi 17 de 73 abertos (23%); o normal é 0 a 7 por dia. Mesma
#: ideia da trava dos 50% do KPI de processos.
FRACAO_MAXIMA_AUSENTES = 0.5
#: Um título sumindo sozinho nunca trava: numa base com 1 título aberto, a
#: baixa dele já seria 100% dos abertos.
MINIMO_AUSENTES_TRAVA = 2


class TitulosService:
    """Serviço de gestão de títulos em aberto."""

    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # IMPORTAÇÃO
    # ------------------------------------------------------------------

    def importar_csv(self, caminho_csv: str, data_arquivo: str = None,
                     forcar: bool = False) -> dict:
        """
        Lê titulos_vencidos.csv, detecta pagamentos (títulos que sumiram)
        e upsert dos títulos abertos.

        CORRIGIDO em 04/12/2026 (item 2 dos riscos): antes, todo título ABERTO
        fora do CSV virava PAGO, sem trava e sem volta. CSV vazio, cortado,
        com linha ilegível ou mais antigo que o último aplicado dava como
        pagos títulos em aberto; e o título PAGO que reaparecia caía no
        INSERT OR IGNORE e ficava PAGO para sempre. Agora:
          · arquivo mais antigo que o último aplicado é ignorado inteiro;
          · só carga íntegra dá título como pago. Se o leitor descartou alguma
            linha, ou se mais da metade dos abertos sumiu de uma vez
            (FRACAO_MAXIMA_AUSENTES), ninguém é marcado e o motivo vai em
            `avisos`. `forcar=True` (confirmação de quem importa) libera só o
            caso da metade; linha ilegível não tem como ser conferida;
          · título PAGO que volta ao CSV é reaberto, e a baixa que ele tinha
            propagado para a inadimplência é desfeita. O PAGO manual (botão
            da tela) não é reaberto.

        Retorna dict com contagens: novos, atualizados, reabertos, pagos (os
        efetivamente marcados nesta carga), baixas_suspensas (fora do arquivo
        e não marcados pela trava), forcavel e avisos.
        """
        if not os.path.exists(caminho_csv):
            return {"erro": f"Arquivo não encontrado: {caminho_csv}"}

        hoje = datetime.today().strftime("%Y-%m-%d")
        # data_arquivo: data do email/CSV de origem (passada pelo caller); cai para hoje se não informada
        data_arq = data_arquivo if data_arquivo else hoje

        # Retrato mais antigo que o último aplicado não entra: o título que
        # surgiu depois dele não está lá e viraria PAGO. Mesma data passa (a
        # importação do Outlook relê o último e-mail aplicado).
        ultimo = self._ultimo_arquivo_aplicado()
        if ultimo and data_arq < ultimo:
            aviso = (
                f"Arquivo de {_fmt_date(data_arq)} é mais antigo que o último já "
                f"aplicado ({_fmt_date(ultimo)}) e foi ignorado."
            )
            logger.warning(aviso)
            return {
                "ignorado": True, "avisos": [aviso], "total_csv": 0,
                "novos": 0, "atualizados": 0, "reabertos": 0, "pagos": 0,
                "baixas_inad": 0, "baixas_conferir": 0, "baixas_ignoradas": 0,
                "baixas_suspensas": 0, "forcavel": False,
                "data": hoje, "data_arquivo": data_arq,
            }

        # --- Detecta encoding + linha do cabeçalho + separador ---
        ENCODINGS_BASE    = ["latin-1", "cp1252", "utf-8-sig", "utf-8"]
        MARCADORES_HEADER = ["cliente", "montante", "venc", "n.doc", "n doc", "texto"]

        def _detectar_estrutura(caminho):
            # Verifica se é UTF-16 pelos bytes brutos (BOM ou densidade de nulls)
            try:
                with open(caminho, "rb") as fh:
                    raw = fh.read(200)
                is_utf16 = (
                    raw[:2] in (b'\xff\xfe', b'\xfe\xff')
                    or raw.count(b'\x00') > len(raw) // 4
                )
            except Exception:
                is_utf16 = False

            encodings = (
                ["utf-16", "utf-16-le", "utf-16-be"] + ENCODINGS_BASE
                if is_utf16 else ENCODINGS_BASE
            )

            for enc in encodings:
                try:
                    with open(caminho, encoding=enc, errors="replace") as fh:
                        linhas = [fh.readline() for _ in range(20)]
                except Exception:
                    continue

                for i, linha in enumerate(linhas):
                    linha_lower = linha.lower()
                    acertos = sum(1 for m in MARCADORES_HEADER if m in linha_lower)
                    if acertos >= 2:
                        sep = ";" if linha.count(";") >= linha.count("\t") else "\t"
                        return enc, i, sep, linhas

            return None, None, None, []

        enc, skiprows, sep, primeiras_linhas = _detectar_estrutura(caminho_csv)

        if enc is None:
            # Diagnóstico detalhado
            tamanho = 0
            bytes_brutos = b""
            linhas_raw = []
            try:
                tamanho = os.path.getsize(caminho_csv)
                with open(caminho_csv, "rb") as fh:
                    bytes_brutos = fh.read(512)
                with open(caminho_csv, encoding="latin-1", errors="replace") as fh:
                    linhas_raw = [fh.readline() for _ in range(8)]
            except Exception as ex_diag:
                logger.error(f"Erro ao diagnosticar CSV: {ex_diag}")

            logger.error(
                f"CSV não identificado.\n"
                f"  Arquivo : {caminho_csv}\n"
                f"  Tamanho : {tamanho} bytes\n"
                f"  Bytes   : {bytes_brutos[:80]!r}\n"
                f"  Linhas  :\n" +
                "".join(f"    [{i}] {repr(l)}\n" for i, l in enumerate(linhas_raw))
            )

            debug_linhas = "".join(
                f"Linha {i}: {repr(l)}\n" for i, l in enumerate(linhas_raw)
            )
            return {
                "erro": (
                    f"Não foi possível identificar o cabeçalho do CSV.\n"
                    f"Arquivo: {caminho_csv} ({tamanho} bytes)\n\n"
                    f"{debug_linhas[:500]}\n\n"
                    f"Verifique o arquivo de log para detalhes."
                )
            }

        # Lê o CSV com a estrutura detectada.
        # CORRIGIDO em 04/12/2026: a linha com campos a mais (separador dentro
        # do texto) era pulada em silêncio ("skip") e o título dela virava
        # PAGO. Continua descartada, mas contada: carga com linha ilegível não
        # dá ninguém como pago.
        linhas_ilegiveis = []

        def _linha_ilegivel(campos):
            linhas_ilegiveis.append(campos)
            return None

        try:
            df = pd.read_csv(
                caminho_csv,
                sep=sep,
                skiprows=skiprows,
                dtype=str,
                encoding=enc,
                on_bad_lines=_linha_ilegivel,
                engine="python",
            )
        except TypeError:
            try:
                df = pd.read_csv(
                    caminho_csv,
                    sep=sep,
                    skiprows=skiprows,
                    dtype=str,
                    encoding=enc,
                    error_bad_lines=False,
                    warn_bad_lines=False,
                    engine="python",
                )
            except Exception as e:
                return {"erro": f"Falha ao ler CSV: {e}"}
        except Exception as e:
            return {"erro": f"Falha ao ler CSV: {e}"}

        df.columns = [c.strip() for c in df.columns]
        df = df.dropna(how="all")

        # Renomeia colunas para nomes internos
        rename = {k: v for k, v in COL_MAP.items() if k in df.columns}
        df = df.rename(columns=rename)

        if "ndoc" not in df.columns:
            colunas_encontradas = ", ".join(df.columns.tolist()[:10])
            return {"erro": f"Coluna de N° do documento não encontrada. Colunas no CSV: {colunas_encontradas}"}

        # Normaliza ndoc (chave única)
        # Trata notação científica (ex: 1,6E+09 ou 1.6E+09 → inteiro como string)
        def _normalizar_ndoc(val):
            s = str(val).strip()
            if not s or s.lower() in ("nan", "none", ""):
                return ""
            # Remove separador de milhar e converte vírgula decimal p/ ponto
            s_limpo = s.replace(".", "").replace(",", ".")
            try:
                # Converte notação científica para inteiro
                return str(int(float(s_limpo)))
            except (ValueError, OverflowError):
                pass
            # Retorna original se não é número
            return s

        df["ndoc"] = df["ndoc"].apply(_normalizar_ndoc)
        df = df[df["ndoc"].notna() & (df["ndoc"] != "") & (df["ndoc"] != "nan")]

        # Converte montante
        for col in ("montante", "mont_desc"):
            if col in df.columns:
                df[col] = (
                    df[col]
                    .astype(str)
                    .str.replace(".", "", regex=False)
                    .str.replace(",", ".", regex=False)
                    .str.strip()
                )
                df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

        ndocs_novos = set(df["ndoc"].tolist())

        # Estado de TODOS os títulos do banco, não só dos abertos: o PAGO que
        # volta ao CSV precisa ser reconhecido para ser reaberto. Os ndocs do
        # banco são normalizados da mesma forma que os do CSV.
        # Antes, falha na leitura virava "banco vazio"; agora é erro.
        try:
            estado = self._estado_titulos()
        except Exception as e:
            logger.error(f"Erro ao ler os títulos do banco: {e}")
            return {"erro": f"Não consegui ler os títulos do banco: {e}"}
        estado = {_normalizar_ndoc(nd): v for nd, v in estado.items()}
        estado.pop("", None)
        abertos = {nd for nd, (st, _) in estado.items() if st == "ABERTO"}
        # PAGO automático (CSV diário, planilha da inadimplência ou antigo, sem
        # origem) que reaparece no CSV não estava pago. O manual fica.
        pagos_auto = {nd for nd, (st, orig) in estado.items()
                      if st == "PAGO" and orig != "manual"}

        ausentes = abertos - ndocs_novos
        novos = ndocs_novos - set(estado)
        atualizados = ndocs_novos & abertos
        reabertos = ndocs_novos & pagos_auto
        manuais = {nd for nd in ndocs_novos - pagos_auto
                   if estado.get(nd, ("",))[0] == "PAGO"}

        # ── Trava: só carga íntegra dá título como pago ──
        suspeita = (len(ausentes) >= MINIMO_AUSENTES_TRAVA
                    and len(ausentes) > FRACAO_MAXIMA_AUSENTES * len(abertos))
        marcar_ausentes = not linhas_ilegiveis and (forcar or not suspeita)
        avisos = []
        if linhas_ilegiveis:
            aviso = (f"{len(linhas_ilegiveis)} linha(s) do arquivo ilegível(is) "
                     f"(campos a mais que o cabeçalho).")
            if ausentes:
                aviso += (f" Sem saber de quais títulos eram, nenhum dos "
                          f"{len(ausentes)} título(s) fora do arquivo foi dado como pago.")
            avisos.append(aviso)
        if suspeita and not forcar:
            avisos.append(
                f"{len(ausentes)} dos {len(abertos)} títulos em aberto não estão no "
                f"arquivo. Mais da metade sumindo de uma vez costuma ser arquivo "
                f"vazio, cortado ou trocado, e nenhum foi dado como pago."
            )
        for aviso in avisos:
            logger.warning(f"CSV de títulos (arquivo {data_arq}): {aviso}")

        logger.info(
            f"Comparação (arquivo {data_arq}): "
            f"{len(abertos)} ABERTOs no banco | "
            f"{len(ndocs_novos)} no CSV | "
            f"novos={len(novos)} | atualizados={len(atualizados)} | "
            f"reabertos={len(reabertos)} | ausentes={len(ausentes)}"
        )
        if ausentes:
            situacao = "marcados PAGO" if marcar_ausentes else "baixa suspensa"
            logger.info(f"NDOCs fora do arquivo ({situacao}): {sorted(ausentes)}")
        if reabertos:
            logger.info(f"NDOCs PAGO de volta ao arquivo (reabertos): {sorted(reabertos)}")
        if manuais:
            logger.info(f"NDOCs PAGO manual que seguem no arquivo (mantidos): {sorted(manuais)}")

        marcados = 0
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()

            # Marca como PAGO (baixado)
            # data_pagamento = data_arq (data do CSV em que o título sumiu/baixou)
            # PROTEÇÃO: se o título ainda está vinculado a uma inadimplência ATIVA
            # com perda/recuperação > 0, NÃO marca PAGO — o relatório mensal
            # oficial (inadimplência) prevalece sobre a heurística "sumiu do
            # CSV = pago". Caso real: documento que o SAP substituiu (renumerou)
            # mas a fatura continua em atraso na inadimplência.
            # A proteção continua valendo para a marcação AUTOMÁTICA aqui; os
            # títulos que ela segura ainda passam pela propagação de baixa
            # abaixo, que usa critérios bem mais estritos (match único, valor
            # exato, nenhum outro documento aberto) e consegue liberar os
            # casos legítimos — tipicamente recuperações realizadas.
            for ndoc in (ausentes if marcar_ausentes else ()):
                if self._inadimplencia_ativa_com_perda(ndoc):
                    logger.info(
                        f"Título {ndoc} não marcado PAGO direto: inadimplência "
                        f"ativa mostra perda/recuperação — vai para a análise "
                        f"de baixa por vínculo inequívoco"
                    )
                    continue
                cur.execute(
                    """UPDATE titulos
                          SET status='PAGO',
                              data_pagamento=?,
                              pago_origem='csv_diario'
                        WHERE ndoc=? AND status='ABERTO'""",
                    (data_arq, ndoc),
                )
                marcados += cur.rowcount

            # Volta: está no CSV, então não estava pago. Reabre o título e
            # desfaz a baixa que ele tinha propagado para a inadimplência; sem
            # isso, o cruzamento do fim da importação do Outlook (baixado=1)
            # o fecharia de novo. O rastro fica em baixa_revertida_*, como na
            # reversão pela planilha mensal. Os campos vêm no upsert abaixo.
            for ndoc in reabertos:
                cur.execute(
                    "UPDATE titulos SET status='ABERTO', data_pagamento=NULL, "
                    "pago_origem=NULL WHERE ndoc=? AND status='PAGO'",
                    (ndoc,),
                )
                cur.execute(
                    """UPDATE inadimplencia
                          SET baixado=0, data_baixa=NULL, baixa_conferir=0,
                              baixa_revertida=1, baixa_revertida_em=?,
                              baixa_revertida_ndoc=baixa_ndoc,
                              baixa_revertida_origem=baixa_origem,
                              baixa_origem=NULL, baixa_ndoc=NULL
                        WHERE baixado=1 AND baixa_origem='csv_diario'
                          AND baixa_ndoc=?""",
                    (hoje, ndoc),
                )

            # Upsert: novos, atualizados e reabertos
            cols_insert = [
                "ndoc", "cliente", "nome", "supervisor", "representante",
                "texto", "referencia", "atribuicao", "tipo",
                "data_doc", "venc_liq", "montante", "mont_desc",
                "frm_pgto", "bco_empr", "chv_ref3", "local",
                "plp", "cnt_cred", "nome_cnt_cred", "bandeira", "empresa", "tp_devol",
            ]
            for _, row in df.iterrows():
                vals = {c: str(row.get(c, "") or "").strip() for c in cols_insert}
                vals["montante"] = float(row.get("montante", 0) or 0)
                vals["mont_desc"] = float(row.get("mont_desc", 0) or 0)
                ndoc = vals["ndoc"]

                if ndoc in novos:
                    cols = list(vals.keys()) + ["status", "data_importacao", "data_arquivo"]
                    placeholders = ",".join(["?"] * len(cols))
                    values = list(vals.values()) + ["ABERTO", hoje, data_arq]
                    cur.execute(
                        f"INSERT OR IGNORE INTO titulos ({','.join(cols)}) VALUES ({placeholders})",
                        values,
                    )
                else:
                    # Atualiza campos financeiros + data_arquivo (última vez que apareceu no CSV)
                    cur.execute(
                        """UPDATE titulos SET
                            nome=?, texto=?, referencia=?, venc_liq=?,
                            montante=?, mont_desc=?, data_importacao=?, data_arquivo=?
                           WHERE ndoc=? AND status='ABERTO'""",
                        (
                            vals["nome"], vals["texto"], vals["referencia"],
                            vals["venc_liq"], vals["montante"], vals["mont_desc"],
                            hoje, data_arq, ndoc,
                        ),
                    )
            conn.commit()
        finally:
            conn.close()

        # Propaga a baixa para a inadimplência — só nos vínculos inequívocos.
        # Roda depois do commit para enxergar os títulos já com status PAGO
        # (o critério "nenhum outro título ABERTO na mesma linha" depende disso).
        # Com a trava acionada não há baixa nenhuma a propagar.
        baixa = (self._propagar_baixa_inadimplencia(sorted(ausentes), data_baixa=data_arq)
                 if marcar_ausentes else {})

        return {
            "total_csv": len(df),
            "novos": len(novos),
            "atualizados": len(atualizados),
            "reabertos": len(reabertos),
            # Antes era o nº de títulos fora do arquivo, mesmo os que a
            # proteção da inadimplência segurava; agora é o que virou PAGO.
            "pagos": marcados + baixa.get("titulos_fechados", 0),
            "baixas_inad": baixa.get("baixados", 0),
            "baixas_conferir": baixa.get("conferir", 0),
            "baixas_ignoradas": baixa.get("ignorados", 0),
            "baixas_suspensas": 0 if marcar_ausentes else len(ausentes),
            # Só a trava da metade pode ser liberada por quem importa.
            "forcavel": bool(suspeita and not forcar and not linhas_ilegiveis),
            "avisos": avisos,
            "data": hoje,
            "data_arquivo": data_arq,
        }

    # ------------------------------------------------------------------
    # CONSULTAS
    # ------------------------------------------------------------------

    def _estado_titulos(self) -> dict:
        """{ndoc: (status, pago_origem)} de todos os títulos do banco.
        Erro de leitura sobe para quem chamou (não vira "banco vazio")."""
        conn = self.db.get_connection()
        try:
            return {str(nd): (st, orig) for nd, st, orig in conn.execute(
                "SELECT ndoc, status, pago_origem FROM titulos")}
        finally:
            conn.close()

    def _ultimo_arquivo_aplicado(self):
        """Data (AAAA-MM-DD) do CSV mais recente já aplicado: o maior
        data_arquivo dos títulos. None se não houver nenhum."""
        conn = self.db.get_connection()
        try:
            row = conn.execute("SELECT MAX(data_arquivo) FROM titulos").fetchone()
            return row[0] if row and row[0] else None
        except Exception:
            return None
        finally:
            conn.close()

    def _propagar_baixa_inadimplencia(self, ndocs_baixados: list, data_baixa: str = None) -> dict:
        """Propaga a baixa dos títulos (CSV diário) para a inadimplência.

        Só marca a linha da inadimplência como baixada quando NÃO HÁ DÚVIDA
        sobre o vínculo. Os quatro critérios, todos obrigatórios:

          1. Match único — o documento casa com exatamente UMA linha da
             inadimplência ativa (cliente = cod_sap + nº do título como
             sufixo de referencia/atribuicao, com DA casando só por
             atribuicao). Se casar com nenhuma ou com mais de uma, não mexe.
          2. Valor confere — Montante do título == VALOR da inadimplência
             (tolerância de 1 centavo). Nos dados reais isso bate em 100%
             dos casos, então divergência é sinal de match errado.
          3. Nenhum outro título ABERTO aponta para a mesma linha. É o que
             protege os casos DF+DA (a nota foi baixada mas a devolução
             continua em aberto) e a renumeração do SAP (o documento sumiu
             porque virou outro, e esse outro ainda está aberto).
          4. A linha ainda não estava baixada.

        Retorna {"baixados": n, "ignorados": n, "motivos": {...}} — o que
        não passou nos critérios fica registrado no log para conferência.
        """
        if not ndocs_baixados:
            return {"baixados": 0, "conferir": 0, "ignorados": 0, "motivos": {}}

        dt_baixa = data_baixa if data_baixa else datetime.today().strftime("%Y-%m-%d")
        motivos = {"sem_match": 0, "ambiguo": 0, "valor_divergente": 0,
                   "outro_titulo_aberto": 0, "ja_baixado": 0}
        baixados = 0
        conferir = 0
        fechados = 0  # títulos que esta propagação passou de ABERTO a PAGO

        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            df_inad = pd.read_sql_query(
                "SELECT id, cod_sap, titulo, valor, cliente, "
                "COALESCE(perda,0) AS perda, COALESCE(recuperacao,0) AS recuperacao, "
                "COALESCE(baixado,0) AS baixado "
                "FROM inadimplencia WHERE COALESCE(ativo,1)=1",
                conn,
            )
            if df_inad.empty:
                return {"baixados": 0, "conferir": 0,
                        "ignorados": len(ndocs_baixados),
                        "motivos": {"sem_match": len(ndocs_baixados)}}

            df_inad["cod_sap_str"] = df_inad["cod_sap"].apply(_clean_num_str)
            df_inad["titulo_str"] = df_inad["titulo"].apply(_clean_num_str)
            inad_por_cliente: dict = {}
            for row in df_inad.to_dict("records"):
                inad_por_cliente.setdefault(row["cod_sap_str"], []).append(row)

            # Títulos ainda ABERTOS — usados no critério 3
            df_abertos = pd.read_sql_query(
                "SELECT ndoc, cnt_cred, tipo, referencia, atribuicao "
                "FROM titulos WHERE status='ABERTO'",
                conn,
            )

            def casa(tipo, ref, atr, suf) -> bool:
                if not suf:
                    return False
                if str(tipo).strip().upper() == "DA":
                    return atr.endswith(suf)
                return ref.endswith(suf) or atr.endswith(suf)

            for ndoc in ndocs_baixados:
                cur.execute(
                    "SELECT cnt_cred, tipo, referencia, atribuicao, montante "
                    "FROM titulos WHERE ndoc=?",
                    (ndoc,),
                )
                t = cur.fetchone()
                if not t:
                    motivos["sem_match"] += 1
                    continue
                cnt = _clean_num_str(t[0])
                tipo = str(t[1] or "")
                ref = _clean_num_str(t[2])
                atr = _clean_num_str(t[3])
                montante = float(t[4] or 0)

                # 1. match único dentro do cliente
                candidatos = [
                    r for r in inad_por_cliente.get(cnt, [])
                    if casa(tipo, ref, atr, r["titulo_str"])
                ] if cnt else []

                if not candidatos:
                    motivos["sem_match"] += 1
                    continue
                if len(candidatos) > 1:
                    motivos["ambiguo"] += 1
                    logger.info(
                        f"Baixa NÃO propagada ({ndoc}): casa com "
                        f"{len(candidatos)} linhas da inadimplência"
                    )
                    continue

                alvo = candidatos[0]

                # 4. já baixado
                if int(alvo.get("baixado") or 0) == 1:
                    motivos["ja_baixado"] += 1
                    continue

                # 2. valor confere
                valor_inad = float(alvo.get("valor") or 0)
                if abs(montante - valor_inad) > 0.01:
                    motivos["valor_divergente"] += 1
                    logger.info(
                        f"Baixa NÃO propagada ({ndoc}): montante {montante} "
                        f"!= valor da inadimplência {valor_inad}"
                    )
                    continue

                # 3. nenhum outro título ABERTO na mesma linha
                outro_aberto = False
                if not df_abertos.empty:
                    for _, o in df_abertos.iterrows():
                        if str(o["ndoc"]) == str(ndoc):
                            continue
                        if _clean_num_str(o["cnt_cred"]) != cnt:
                            continue
                        if casa(o["tipo"], _clean_num_str(o["referencia"]),
                                _clean_num_str(o["atribuicao"]), alvo["titulo_str"]):
                            outro_aberto = True
                            break
                if outro_aberto:
                    motivos["outro_titulo_aberto"] += 1
                    logger.info(
                        f"Baixa NÃO propagada ({ndoc}): outro documento do "
                        f"mesmo título continua ABERTO"
                    )
                    continue

                # Linha já classificada (perda/recuperação) que foi baixada:
                # a baixa vale — os 4 critérios são estritos — mas fica
                # sinalizada. Normalmente é uma RECUPERAÇÃO realizada, que
                # merece conferência antes de virar número oficial.
                precisa_conferir = 1 if (
                    float(alvo.get("perda") or 0) > 0
                    or float(alvo.get("recuperacao") or 0) > 0
                ) else 0

                cur.execute(
                    "UPDATE inadimplencia SET baixado=1, data_baixa=?, "
                    "baixa_origem='csv_diario', baixa_ndoc=?, baixa_conferir=? "
                    "WHERE id=?",
                    (dt_baixa, str(ndoc), precisa_conferir, alvo["id"]),
                )
                # Fecha o título junto: aqui o vínculo é inequívoco, o que
                # supera a proteção genérica do importar_csv.
                cur.execute(
                    "UPDATE titulos SET status='PAGO', "
                    "data_pagamento=COALESCE(data_pagamento, ?), "
                    "pago_origem='csv_diario' "
                    "WHERE ndoc=? AND status='ABERTO'",
                    (dt_baixa, str(ndoc)),
                )
                fechados += cur.rowcount
                baixados += 1
                conferir += precisa_conferir
                alvo["baixado"] = 1  # evita rebaixar na mesma rodada
                logger.info(
                    f"Baixa propagada: título {alvo['titulo_str']} "
                    f"({alvo['cliente']}) baixado pelo documento {ndoc}"
                    + (" [CONFERIR: estava classificado]" if precisa_conferir else "")
                )

            conn.commit()
        except Exception as e:
            logger.error(f"Erro ao propagar baixa para a inadimplência: {e}")
        finally:
            conn.close()

        ignorados = sum(motivos.values())
        if baixados or ignorados:
            logger.info(
                f"Propagação de baixa: {baixados} baixado(s) "
                f"({conferir} p/ conferir), {ignorados} ignorado(s) {motivos}"
            )
        return {"baixados": baixados, "conferir": conferir,
                "ignorados": ignorados, "motivos": motivos,
                "titulos_fechados": fechados}

    def _inadimplencia_ativa_com_perda(self, ndoc: str) -> bool:
        """True se o título está vinculado a uma inadimplência ATIVA com
        perda ou recuperação > 0.

        Usado pelo CSV diário (importar_csv) para não marcar PAGO um título
        que o relatório mensal oficial ainda mostra em atraso — a
        inadimplência prevalece sobre a heurística "sumiu do CSV = pago".
        Usa a mesma chave do merge: cod_sap (cnt_cred) + sufixo do nº do
        documento em referencia/atribuicao.
        """
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT cnt_cred, referencia, atribuicao FROM titulos WHERE ndoc=?",
                (ndoc,),
            )
            row = cur.fetchone()
            if not row:
                return False
            cnt, ref, atr = (str(row[0] or ""), str(row[1] or ""), str(row[2] or ""))
            cur.execute(
                """SELECT 1 FROM inadimplencia i
                   WHERE COALESCE(i.ativo, 1) = 1
                     AND (COALESCE(i.perda, 0) > 0 OR COALESCE(i.recuperacao, 0) > 0)
                     AND (i.cod_sap = ? OR ? = '')
                     AND (? LIKE '%' || CAST(CAST(i.titulo AS REAL) AS INTEGER)
                          OR ? LIKE '%' || CAST(CAST(i.titulo AS REAL) AS INTEGER))
                   LIMIT 1""",
                (cnt, cnt, ref, atr),
            )
            return cur.fetchone() is not None
        except Exception:
            return False
        finally:
            conn.close()

    def carregar_titulos(
        self,
        status: str = None,
        cliente: str = None,
        nome: str = None,
        local: str = None,
    ) -> pd.DataFrame:
        """Carrega títulos com filtros opcionais."""
        conn = self.db.get_connection()
        try:
            query = "SELECT * FROM titulos WHERE 1=1"
            params = []
            if status:
                query += " AND status=?"
                params.append(status.upper())
            if cliente:
                query += " AND cliente=?"
                params.append(cliente)
            if nome:
                # O campo "Buscar..." também precisa achar pelo N° Doc — o
                # usuário muitas vezes tem só o número do lançamento em mãos,
                # não o nome do cliente.
                query += " AND (nome LIKE ? OR ndoc LIKE ?)"
                params += [f"%{nome}%", f"%{nome}%"]
            if local:
                query += " AND local LIKE ?"
                params.append(f"%{local}%")
            query += " ORDER BY CASE WHEN status='ABERTO' THEN 0 ELSE 1 END, venc_liq ASC"
            df = pd.read_sql_query(query, conn, params=params if params else None)

            # Padroniza datas para DD/MM/AAAA
            if not df.empty:
                for col in ("venc_liq", "data_arquivo", "data_pagamento", "data_doc"):
                    if col in df.columns:
                        df[col] = df[col].apply(_fmt_date)

            return df
        except Exception as e:
            logger.error(f"Erro ao carregar títulos: {e}")
            return pd.DataFrame()
        finally:
            conn.close()

    def resumo(self) -> dict:
        """Totais para o header da tela."""
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(montante),0) FROM titulos WHERE status='ABERTO'"
            )
            qtd_abertos, valor_aberto = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*), COALESCE(SUM(montante),0) FROM titulos WHERE status='PAGO'"
            )
            qtd_pagos, valor_pago = cur.fetchone()
            cur.execute("SELECT COUNT(DISTINCT cliente) FROM titulos WHERE status='ABERTO'")
            clientes_abertos = cur.fetchone()[0]
            return {
                "qtd_abertos": qtd_abertos or 0,
                "valor_aberto": valor_aberto or 0.0,
                "qtd_pagos": qtd_pagos or 0,
                "valor_pago": valor_pago or 0.0,
                "clientes_abertos": clientes_abertos or 0,
            }
        except Exception:
            return {"qtd_abertos": 0, "valor_aberto": 0.0, "qtd_pagos": 0, "valor_pago": 0.0, "clientes_abertos": 0}
        finally:
            conn.close()

    def salvar_observacao(self, ndoc: str, observacao: str) -> tuple:
        """Salva observação manual em um título."""
        try:
            with self.db._write_lock:
                conn = self.db.get_connection()
                conn.execute(
                    "UPDATE titulos SET observacao=? WHERE ndoc=?",
                    (observacao, ndoc),
                )
                conn.commit()
                conn.close()
            return True, "Observação salva."
        except Exception as e:
            return False, str(e)

    def carregar_inadimplencia(
        self,
        busca: str = None,
        ufs: list = None,
        consultor: str = None,
        cliente: str = None,
        mes_filtro: str = None,
        vencimento_filtro: str = None,
        tipo_filtro: str = None,
        tipo_exibicao: str = None,
        empenho_doc: str = None,
        data_dia: str = None,
        data_mes: str = None,
        data_ano: str = None,
        permitidas: list = None,
        clientes_permitidos: list = None,
        clientes_outros: list = None,
    ) -> tuple:
        """Carrega inadimplencia com JOIN no titulos para trazer o N° Doc (ndoc).

        Retorna (df, totais, meses_perda):
          - df: linhas filtradas (o que a visão mostra)
          - totais: dict com as somas de perda/recuperacao/perda_<mês>/
            perda_recuperacao aplicando os MESMOS filtros e pós-filtros da
            lista, exceto o tipo de exibição — os KPIs mostram o valor da
            base inteira e não mudam quando um tipo está ativo.
          - meses_perda: {coluna: nome} das colunas perda_<mês> com valor > 0
            (ex.: {'perda_9_setembro': 'Setembro'}) — alimenta os KPIs dinâmicos.

        ufs              — lista de códigos de UF (ex: ['SP'] ou ['AM','RO','AC'])
        consultor        — parte do nome do consultor (LIKE)
        cliente          — parte do nome do cliente (LIKE)
        busca            — busca livre em cliente/consultor/uf
        mes_filtro       — valor exato da coluna mes (combobox)
        vencimento_filtro— valor exato da coluna vencimento (combobox)
        tipo_filtro      — 'perda' (perda > 0) ou 'demais' (perda = 0/null)
        tipo_exibicao    — nome da coluna direto (perda | recuperacao |
                           perda_recuperacao) ou alias antigo
                           (perda_proximo_mes → perda_agosto,
                            perda_2_mes → perda_setembro)
        empenho_doc      — LIKE na coluna empenho (filtro DOC sidebar)
        data_dia         — filtra vencimento pelo dia (sidebar DIA)
        data_mes         — filtra vencimento pelo mês (sidebar MÊS)
        data_ano         — filtra vencimento pelo ano (sidebar ANO)
        permitidas       — lista de UFs permitidas do setor do usuário; os
                           totais e a lista respeitam esse corte.
        """
        conn = self.db.get_connection()
        try:
            conditions = ["COALESCE(i.ativo, 1) = 1"]
            params: list = []
            if busca:
                b = f"%{busca.lower()}%"
                conditions.append(
                    "(LOWER(COALESCE(i.cliente,'')) LIKE ?"
                    " OR LOWER(COALESCE(i.consultor,'')) LIKE ?"
                    " OR LOWER(COALESCE(i.uf,'')) LIKE ?)"
                )
                params += [b, b, b]
            if ufs:
                placeholders = ",".join("?" * len(ufs))
                conditions.append(f"UPPER(COALESCE(i.uf,'')) IN ({placeholders})")
                params += [u.upper() for u in ufs]
            if consultor:
                conditions.append("LOWER(COALESCE(i.consultor,'')) LIKE ?")
                params.append(f"%{consultor.lower()}%")
            if cliente:
                conditions.append("LOWER(COALESCE(i.cliente,'')) LIKE ?")
                params.append(f"%{cliente.lower()}%")
            if mes_filtro:
                conditions.append("LOWER(COALESCE(i.mes,'')) = LOWER(?)")
                params.append(mes_filtro.strip())
            # NOTA: vencimento_filtro é aplicado como pós-filtro após formatação da data (abaixo)
            if tipo_filtro:
                if tipo_filtro == "perda":
                    conditions.append("COALESCE(i.perda, 0) > 0")
                elif tipo_filtro == "demais":
                    conditions.append("(COALESCE(i.perda, 0) = 0 OR i.perda IS NULL)")
            # tipo_exibicao aceita o nome da coluna direto (ex.: 'perda_10_outubro',
            # 'perda_11_novembro' — dinâmico) ou aliases antigos
            # (perda_proximo_mes → perda_8_agosto, perda_2_mes → perda_9_setembro).
            # Valores fora da whitelist são ignorados (comportamento antigo).
            import re as _re_tipo
            COLS_PERDA = {"perda", "recuperacao", "perda_recuperacao",
                          "perda_julho", "perda_agosto", "perda_setembro", "perda_outubro"}
            ALIASES_TIPO = {"perda_proximo_mes": "perda_8_agosto", "perda_2_mes": "perda_9_setembro"}
            col_exibicao = None
            if tipo_exibicao:
                col_exibicao = ALIASES_TIPO.get(tipo_exibicao, tipo_exibicao)
                # Nomes internos dinâmicos: perda_<num>_<nome> ou perda_<nome>;
                # 'pagos' é o KPI de títulos pagos entre importações.
                valido = (
                    col_exibicao in COLS_PERDA
                    or col_exibicao == "pagos"
                    or bool(_re_tipo.match(r"^perda_\d+_[a-z]+$", col_exibicao))
                    or bool(_re_tipo.match(r"^perda_[a-z]+$", col_exibicao))
                )
                if not valido:
                    col_exibicao = None
            if empenho_doc:
                # Também busca pelo título — o usuário às vezes só tem o
                # número do título/NF em mãos, não o do empenho.
                conditions.append(
                    "(LOWER(COALESCE(i.empenho,'')) LIKE ? "
                    "OR LOWER(COALESCE(i.titulo,'')) LIKE ?)"
                )
                params += [f"%{empenho_doc.lower()}%", f"%{empenho_doc.lower()}%"]
            # Regra única de escopo (CORRIGIDO em 04/12/2026): `if permitidas:`
            # deixava o consultor sem UF ([]) ver a inadimplência do país
            # inteiro. Agora: UFs do setor (sem os clientes de outro
            # consultor) OU os clientes do próprio consultor — a regra de
            # app/filtros.py, no SQL, para lista e totais baterem.
            from services.pncp_service import escopo_sql, registrar_norm_escopo
            registrar_norm_escopo(conn)
            frag_esc, p_esc = escopo_sql(permitidas, clientes_permitidos,
                                         col_uf="UPPER(COALESCE(i.uf,''))",
                                         col_cliente="i.cliente",
                                         clientes_outros=clientes_outros)
            if frag_esc:
                conditions.append(frag_esc)
                params += p_esc

            # WHERE dos totais = filtros SEM o tipo de exibição; a lista aplica
            # o tipo por cima. Guarda a base (conditions/params) para os totais.
            conditions_base = list(conditions)
            params_base = list(params)
            where_totais = ("WHERE " + " AND ".join(conditions)) if conditions else ""
            where = where_totais
            if col_exibicao and col_exibicao != "pagos":
                # 'pagos' é tratado à parte (busca na inadimplencia_pagos);
                # aqui só os filtros de perda por coluna.
                if col_exibicao in COLS_PERDA:
                    # Coluna fixa da tabela inadimplencia (perda/recuperacao/
                    # perda_recuperacao)
                    conditions.append(f"COALESCE(i.{col_exibicao}, 0) > 0")
                else:
                    # Perda por mês dinâmica — mora na tabela auxiliar
                    conditions.append(
                        "EXISTS (SELECT 1 FROM inadimplencia_perda p "
                        "WHERE p.cod_sap=i.cod_sap AND p.titulo=i.titulo "
                        "AND p.mes=? AND p.valor > 0)"
                    )
                    params.append(col_exibicao)
                where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

            # ndoc_vinculado via subquery correlacionada (não JOIN direto): um
            # título pode ter dois documentos no banco de títulos (um DF e um
            # DA representando a mesma fatura — comum nestes dados). Um LEFT
            # JOIN casaria as DUAS linhas e duplicaria a linha da inadimplência
            # no resultado (inflando a contagem e, quando os totais dos KPIs
            # são recalculados a partir dessa lista — ex.: filtro de consultor
            # — inflando também os valores de PERDA/RECUPERAÇÃO). A subquery
            # com LIMIT 1 garante no máximo 1 match por título, com a mesma
            # prioridade de _computar_matches_inad (tipo DA casa só por
            # atribuicao; os demais casam por referência OU atribuição),
            # preferindo um título ainda ABERTO quando houver mais de um.
            query = f"""
                SELECT
                    i.*,
                    (
                        SELECT t.ndoc FROM titulos t
                        WHERE (
                            (t.tipo = 'DA' AND t.atribuicao LIKE '%' || CAST(CAST(i.titulo AS REAL) AS INTEGER))
                            OR (
                                COALESCE(t.tipo, '') != 'DA'
                                AND (
                                    t.referencia  LIKE '%' || CAST(CAST(i.titulo AS REAL) AS INTEGER)
                                    OR t.atribuicao LIKE '%' || CAST(CAST(i.titulo AS REAL) AS INTEGER)
                                )
                            )
                        )
                        ORDER BY CASE WHEN t.status = 'ABERTO' THEN 0 ELSE 1 END
                        LIMIT 1
                    ) AS ndoc_vinculado
                FROM inadimplencia i
                {where}
                ORDER BY i.cliente, i.dias_atraso DESC
            """
            df = pd.read_sql_query(query, conn, params=params if params else None)

            # Pós-filtros em pandas (DIA/MÊS/ANO + vencimento_filtro + datas
            # formatadas) — aplicados tanto na lista quanto nos totais.
            def aplicar_pos_filtros(df_sel):
                if df_sel is None or df_sel.empty:
                    return df_sel
                if "vencimento" in df_sel.columns and (data_dia or data_mes or data_ano):
                    try:
                        dt_venc = _parse_vencimento(df_sel["vencimento"])
                        if data_dia:
                            dia_int = int(data_dia)
                            if 1 <= dia_int <= 31:
                                df_sel = df_sel[dt_venc.dt.day == dia_int]
                        if data_mes and not data_ano:
                            # Só filtra por mês se o ano NÃO foi informado (senão dupla filtragem)
                            mes_int = int(data_mes)
                            if 1 <= mes_int <= 12:
                                df_sel = df_sel[dt_venc.dt.month == mes_int]
                        if data_ano:
                            ano_int = int(data_ano)
                            if 1900 <= ano_int <= 2100:
                                df_sel = df_sel[dt_venc.dt.year == ano_int]
                                # Se ano foi informado + mês, aplica ambos combinados
                                if data_mes:
                                    mes_int = int(data_mes)
                                    if 1 <= mes_int <= 12:
                                        df_sel = df_sel[dt_venc.dt.month == mes_int]
                    except (ValueError, TypeError):
                        pass
                # Padroniza datas para DD/MM/AAAA
                for col in ("emissao", "vencimento"):
                    if col in df_sel.columns:
                        df_sel[col] = df_sel[col].apply(_fmt_date)
                # Pós-filtro: vencimento_filtro (combobox com datas já formatadas)
                if vencimento_filtro and "vencimento" in df_sel.columns:
                    df_sel = df_sel[df_sel["vencimento"] == vencimento_filtro.strip()]
                return df_sel

            df = aplicar_pos_filtros(df)

            # ── Meses de perda presentes na importação (da tabela auxiliar) ──
            # Ordena por número do mês (perda_9_setembro < perda_10_outubro).
            meses_perda = {}
            colunas_perda_mes = []
            try:
                df_meses = pd.read_sql_query(
                    "SELECT DISTINCT mes FROM inadimplencia_perda "
                    "WHERE valor > 0 ORDER BY mes",
                    conn,
                )
                for m in df_meses["mes"].dropna().tolist():
                    m = str(m)
                    if not m.startswith("perda_"):
                        continue
                    # nome interno -> rótulo amigável (perda_9_setembro -> Setembro)
                    try:
                        partes = m.split("_")
                        num = int(partes[1]) if len(partes) > 2 and partes[1].isdigit() else None
                        nome = partes[-1]
                        rotulo = nome.capitalize()
                    except Exception:
                        num, rotulo = None, m.removeprefix("perda_").capitalize()
                    colunas_perda_mes.append((m, num, rotulo))
                    meses_perda[m] = rotulo
                # Ordena por número do mês quando conhecido
                colunas_perda_mes.sort(key=lambda x: (x[1] if x[1] is not None else 99, x[0]))
            except Exception as e:
                logger.error(f"Erro ao listar meses de perda: {e}")

            # ── Colunas perda_<mês> dinâmicas na lista (pivot da auxiliar) ──
            if colunas_perda_mes and not df.empty:
                try:
                    for m, _num, _rot in colunas_perda_mes:
                        if m not in df.columns:
                            df[m] = 0.0
                    df_aux = pd.read_sql_query(
                        "SELECT cod_sap, titulo, mes, valor FROM inadimplencia_perda",
                        conn,
                    )
                    if not df_aux.empty:
                        for m, _num, _rot in colunas_perda_mes:
                            sub = df_aux[df_aux["mes"] == m][["cod_sap", "titulo", "valor"]]
                            if sub.empty:
                                continue
                            chaves = dict(zip(zip(sub["cod_sap"], sub["titulo"]), sub["valor"]))
                            df[m] = [
                                float(chaves.get((str(cs), str(tit)), 0))
                                for cs, tit in zip(df["cod_sap"], df["titulo"])
                            ]
                except Exception as e:
                    logger.error(f"Erro ao pivotar perdas por mês: {e}")

            # ── Totais dos KPIs (respeitam todos os filtros, exceto tipo) ──
            totais = {
                "total": 0,
                "perda": 0.0, "recuperacao": 0.0,
                "perda_recuperacao": 0.0,
            }
            for m, _num, _rot in colunas_perda_mes:
                totais[m] = 0.0
            try:
                sql_totais = (
                    "SELECT vencimento, perda, recuperacao, perda_recuperacao "
                    f"FROM inadimplencia i {where_totais}"
                )
                df_tot = pd.read_sql_query(sql_totais, conn, params=params_base if params_base else None)
                if df_tot is not None and not df_tot.empty:
                    df_tot = aplicar_pos_filtros(df_tot)
                    for col in ("perda", "recuperacao", "perda_recuperacao"):
                        if col in df_tot.columns:
                            totais[col] = float(pd.to_numeric(df_tot[col], errors="coerce").fillna(0).sum())
                    totais["total"] = len(df_tot)
                    # Soma das perdas por mês a partir das colunas pivotadas da lista
                    if not df.empty:
                        for m, _num, _rot in colunas_perda_mes:
                            if m in df.columns:
                                totais[m] = float(pd.to_numeric(df[m], errors="coerce").fillna(0).sum())
            except Exception as e:
                logger.error(f"Erro ao calcular totais da inadimplência: {e}")

            # ── KPI Pagos — títulos que saíram na última importação ──
            # Calcula a soma com os MESMOS filtros (busca/UF/cliente/mês/
            # empenho/permitidas/vencimento). Quando o tipo 'pagos' está
            # ativo, a lista mostra essas linhas no lugar da inadimplência.
            try:
                df_pagos = pd.read_sql_query(
                    "SELECT * FROM inadimplencia_pagos ORDER BY cliente, valor DESC",
                    conn,
                )
                totais["pagos"] = 0.0
                p = df_pagos.copy() if df_pagos is not None and not df_pagos.empty else pd.DataFrame()
                if not p.empty:
                    if busca:
                        b = busca.lower()
                        p = p[p.apply(
                            lambda r: b in str(r.get("cliente", "")).lower()
                            or b in str(r.get("consultor", "")).lower()
                            or b in str(r.get("uf", "")).lower(), axis=1)]
                    if ufs:
                        p = p[p["uf"].astype(str).str.upper().str.strip().isin([u.upper() for u in ufs])]
                    if cliente:
                        p = p[p["cliente"].astype(str).str.lower().str.contains(cliente.lower(), na=False)]
                    if mes_filtro:
                        p = p[p["mes"].astype(str).str.lower() == mes_filtro.lower().strip()]
                    if empenho_doc:
                        e = empenho_doc.lower()
                        p = p[
                            p["empenho"].astype(str).str.lower().str.contains(e, na=False)
                            | p["titulo"].astype(str).str.lower().str.contains(e, na=False)
                        ]
                    from services.pncp_service import escopo_df
                    p = escopo_df(p, permitidas, clientes_permitidos, col_uf="uf",
                                  col_cliente="cliente", clientes_outros=clientes_outros)
                    p = aplicar_pos_filtros(p)
                    totais["pagos"] = float(pd.to_numeric(p.get("valor", pd.Series([0])), errors="coerce").fillna(0).sum())
                # Quando o filtro é 'pagos', a lista mostra as linhas pagas
                # (mesmo que vazias) no lugar da inadimplência ativa.
                if col_exibicao == "pagos":
                    df = p
            except Exception as e:
                logger.error(f"Erro ao calcular pagos da inadimplência: {e}")

            return df, totais, meses_perda
        except Exception as e:
            logger.error(f"Erro ao carregar inadimplência: {e}")
            return pd.DataFrame(), {}, {}
        finally:
            conn.close()

    def listar_meses_inadimplencia(self) -> list:
        """Retorna valores distintos da coluna mes na tabela inadimplencia para alimentar combobox."""
        conn = self.db.get_connection()
        try:
            df = pd.read_sql_query(
                "SELECT DISTINCT mes FROM inadimplencia WHERE mes IS NOT NULL AND mes != '' ORDER BY mes",
                conn,
            )
            return [str(v) for v in df["mes"].dropna().tolist()]
        except Exception as e:
            logger.error(f"Erro ao listar meses da inadimplência: {e}")
            return []
        finally:
            conn.close()

    def listar_vencimentos_inadimplencia(self) -> list:
        """Retorna valores distintos da coluna vencimento na tabela inadimplencia formatados como DD/MM/AAAA."""
        conn = self.db.get_connection()
        try:
            df = pd.read_sql_query(
                "SELECT DISTINCT vencimento FROM inadimplencia WHERE vencimento IS NOT NULL AND vencimento != '' ORDER BY vencimento",
                conn,
            )
            valores = [str(v) for v in df["vencimento"].dropna().tolist()]
            # Formata datas únicas
            fmt = []
            seen = set()
            for v in valores:
                f = _fmt_date(v)
                if f and f not in seen:
                    fmt.append(f)
                    seen.add(f)
            return fmt
        except Exception as e:
            logger.error(f"Erro ao listar vencimentos da inadimplência: {e}")
            return []
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # PAINEL DE RISCO — contagem regressiva para os 90 dias
    # ------------------------------------------------------------------

    # Prazo (em dias de atraso) a partir do qual o título vira PERDA.
    DIAS_LIMITE_PERDA = 90

    # Zonas do painel, da mais urgente para a menos. Cada faixa é definida
    # pelos dias de atraso; 'ordem' controla a exibição e a priorização.
    ZONAS_RISCO = [
        ("critico",     "Crítico (61-89 dias)",   61,  89),
        ("atencao",     "Atenção (31-60 dias)",   31,  60),
        ("recente",     "Recente (1-30 dias)",     1,  30),
        ("a_vencer",    "A vencer",           -99999,   0),
    ]

    def carregar_painel_risco(
        self,
        busca: str = None,
        ufs: list = None,
        cliente: str = None,
        zona: str = None,
        permitidas: list = None,
        clientes_permitidos: list = None,
        clientes_outros: list = None,
    ) -> tuple:
        """Painel de risco: quanto falta para cada título virar PERDA.

        A régua é a mesma da operação: o título vence, o consultor tem
        DIAS_LIMITE_PERDA (90) dias para receber, e ao cruzar esse prazo ele
        vira perda; depois disso passa a ser recuperação.

        Diferença essencial para a visão de Inadimplência: os dias de atraso
        são RECALCULADOS a partir do vencimento a cada consulta, não lidos da
        coluna dias_atraso — aquela congela na data da importação mensal e
        estaria defasada já no segundo dia do mês. Aqui a contagem regressiva
        anda sozinha todo dia.

        Classificação de cada linha:
          - já em recuperação (recuperacao > 0)  → zona 'recuperacao'
          - já em perda (perda > 0)              → zona 'perda'
          - senão, pela faixa de dias de atraso  → crítico/atenção/recente/a vencer

        Retorna (df, resumo):
          - df: linhas com dias_atraso_calc, dias_para_perda, zona, zona_label
          - resumo: {zona: {"qtd": n, "valor": x, "label": ...}} + totais
            gerais (valor em risco = tudo que ainda não virou perda).
        """
        conn = self.db.get_connection()
        try:
            conditions = ["COALESCE(i.ativo, 1) = 1"]
            params: list = []
            if busca:
                b = f"%{busca.lower()}%"
                conditions.append(
                    "(LOWER(COALESCE(i.cliente,'')) LIKE ?"
                    " OR LOWER(COALESCE(i.consultor,'')) LIKE ?"
                    " OR LOWER(COALESCE(i.uf,'')) LIKE ?)"
                )
                params += [b, b, b]
            if ufs:
                ph = ",".join("?" * len(ufs))
                conditions.append(f"UPPER(COALESCE(i.uf,'')) IN ({ph})")
                params += [u.upper() for u in ufs]
            if cliente:
                conditions.append("LOWER(COALESCE(i.cliente,'')) LIKE ?")
                params.append(f"%{cliente.lower()}%")
            # Regra única de escopo (CORRIGIDO em 04/12/2026): `if permitidas:`
            # deixava o consultor sem UF ([]) ver o painel do país inteiro.
            from services.pncp_service import escopo_sql, registrar_norm_escopo
            registrar_norm_escopo(conn)
            frag_esc, p_esc = escopo_sql(permitidas, clientes_permitidos,
                                         col_uf="UPPER(COALESCE(i.uf,''))",
                                         col_cliente="i.cliente",
                                         clientes_outros=clientes_outros)
            if frag_esc:
                conditions.append(frag_esc)
                params += p_esc

            where = "WHERE " + " AND ".join(conditions)
            df = pd.read_sql_query(
                f"SELECT i.* FROM inadimplencia i {where}",
                conn,
                params=params if params else None,
            )

            resumo = self._resumo_risco_vazio()
            if df is None or df.empty:
                return pd.DataFrame(), resumo

            # ── Contagem regressiva recalculada na hora ──
            hoje = pd.Timestamp(datetime.today().date())
            venc = _parse_vencimento(df["vencimento"])
            dias = (hoje - venc).dt.days
            df["dias_atraso_calc"] = dias
            df["dias_para_perda"] = self.DIAS_LIMITE_PERDA - dias

            perda_num = pd.to_numeric(df.get("perda"), errors="coerce").fillna(0)
            recup_num = pd.to_numeric(df.get("recuperacao"), errors="coerce").fillna(0)

            baixado_num = pd.to_numeric(df.get("baixado"), errors="coerce").fillna(0) \
                if "baixado" in df.columns else pd.Series(0, index=df.index)

            def classificar(idx) -> tuple:
                # Baixado pelo CSV diário: saiu do radar de risco, mas continua
                # visível até a próxima planilha mensal confirmar.
                if baixado_num.loc[idx] == 1:
                    return "baixado", "Baixado"
                if recup_num.loc[idx] > 0:
                    return "recuperacao", "Em recuperação"
                if perda_num.loc[idx] > 0:
                    return "perda", "Em perda"
                d = dias.loc[idx]
                if pd.isna(d):
                    return "sem_data", "Sem vencimento"
                if d >= self.DIAS_LIMITE_PERDA:
                    return "perda", "Em perda"
                for key, label, ini, fim in self.ZONAS_RISCO:
                    if ini <= d <= fim:
                        return key, label
                return "sem_data", "Sem vencimento"

            classif = [classificar(i) for i in df.index]
            df["zona"] = [c[0] for c in classif]
            df["zona_label"] = [c[1] for c in classif]

            # Datas amigáveis (mesmo padrão das outras telas)
            for col in ("emissao", "vencimento"):
                if col in df.columns:
                    df[col] = df[col].apply(_fmt_date)

            # ── Resumo por zona (antes de aplicar o filtro de zona) ──
            valor = pd.to_numeric(df.get("valor"), errors="coerce").fillna(0)
            for z in resumo["zonas"]:
                mask = df["zona"] == z
                resumo["zonas"][z]["qtd"] = int(mask.sum())
                resumo["zonas"][z]["valor"] = float(valor[mask].sum())

            # "Em risco" = ainda dá para agir (nada que já virou perda/recuperação)
            em_risco = df["zona"].isin(["critico", "atencao", "recente", "a_vencer"])
            resumo["valor_em_risco"] = float(valor[em_risco].sum())
            resumo["qtd_em_risco"] = int(em_risco.sum())
            # O que vira perda se ninguém agir neste ciclo
            crit = df["zona"] == "critico"
            resumo["valor_critico"] = float(valor[crit].sum())
            resumo["qtd_critico"] = int(crit.sum())
            resumo["total"] = int(len(df))

            # Filtro de zona (o clique no card) aplicado só na lista
            if zona and zona in resumo["zonas"]:
                df = df[df["zona"] == zona]

            # Mais urgente primeiro: menor prazo restante, maior valor
            df = df.assign(_v=pd.to_numeric(df.get("valor"), errors="coerce").fillna(0))
            df = df.sort_values(
                ["dias_para_perda", "_v"], ascending=[True, False]
            ).drop(columns=["_v"])

            return df, resumo
        except Exception as e:
            logger.error(f"Erro ao montar painel de risco: {e}")
            return pd.DataFrame(), self._resumo_risco_vazio()
        finally:
            conn.close()

    def _resumo_risco_vazio(self) -> dict:
        zonas = {k: {"label": lbl, "qtd": 0, "valor": 0.0}
                 for k, lbl, _i, _f in self.ZONAS_RISCO}
        zonas["perda"] = {"label": "Em perda", "qtd": 0, "valor": 0.0}
        zonas["recuperacao"] = {"label": "Em recuperação", "qtd": 0, "valor": 0.0}
        zonas["baixado"] = {"label": "Baixado", "qtd": 0, "valor": 0.0}
        zonas["sem_data"] = {"label": "Sem vencimento", "qtd": 0, "valor": 0.0}
        return {
            "zonas": zonas,
            "valor_em_risco": 0.0, "qtd_em_risco": 0,
            "valor_critico": 0.0, "qtd_critico": 0,
            "total": 0, "dias_limite": self.DIAS_LIMITE_PERDA,
        }

    def listar_consultores_inadimplencia(self) -> list:
        """Retorna valores distintos da coluna consultor na tabela inadimplencia para alimentar combobox."""
        conn = self.db.get_connection()
        try:
            df = pd.read_sql_query(
                "SELECT DISTINCT consultor FROM inadimplencia WHERE consultor IS NOT NULL AND consultor != '' ORDER BY consultor",
                conn,
            )
            return [str(v) for v in df["consultor"].dropna().tolist()]
        except Exception as e:
            logger.error(f"Erro ao listar consultores da inadimplência: {e}")
            return []
        finally:
            conn.close()

    def limpar_controle_outlook(self) -> tuple:
        """
        Apaga TODOS os títulos do banco e remove o controle de data incremental.
        Na próxima importação, todos os emails da pasta serão varridos do zero.
        """
        try:
            conn = self.db.get_connection()
            conn.execute("DELETE FROM titulos")
            conn.execute(
                "DELETE FROM app_meta WHERE chave=?",
                ("titulos_ultima_importacao_outlook",),
            )
            conn.commit()
            conn.close()
            logger.info("Títulos apagados e controle Outlook removido.")
            return True, "Todos os títulos foram apagados. Próxima importação reimportará tudo do zero."
        except Exception as e:
            return False, str(e)

    def marcar_pago_manual(self, ndoc: str) -> tuple:
        """Marca um título como pago manualmente."""
        hoje = datetime.today().strftime("%Y-%m-%d")
        try:
            with self.db._write_lock:
                conn = self.db.get_connection()
                # pago_origem='manual': o CSV diário não reabre (04/12/2026).
                conn.execute(
                    "UPDATE titulos SET status='PAGO', data_pagamento=?, "
                    "pago_origem='manual' WHERE ndoc=?",
                    (hoje, ndoc),
                )
                conn.commit()
                conn.close()
            return True, "Título marcado como pago."
        except Exception as e:
            return False, str(e)

    # ------------------------------------------------------------------
    # INADIMPLÊNCIA — enriquecimento de títulos
    # ------------------------------------------------------------------

    def _parse_inad_formato_titulos(self, xls: "pd.ExcelFile"):
        """Formato manual clássico: aba 'TITULOS', cabeçalho na 1ª linha de dados."""
        try:
            df_raw = pd.read_excel(xls, sheet_name="TITULOS", header=0)
        except Exception as e:
            return pd.DataFrame(), f"Erro ao ler aba 'TITULOS': {e}"

        if df_raw.empty:
            return pd.DataFrame(), "Aba 'TITULOS' está vazia."

        # Linha 0 contém os cabeçalhos reais (normaliza quebras de linha
        # e espaços extras — ex.: 'PERDA+\nRECUPERAÇÃO')
        df_raw.columns = [_normalizar_nome_coluna(c) for c in df_raw.iloc[0].astype(str)]
        df_inad = df_raw.iloc[1:].copy()

        col_map = {
            "LOJA": "loja", "COD SAP": "cod_sap", "TITULO": "titulo",
            "COD.": "cod", "CLIENTE": "cliente", "UF": "uf",
            "CONSULTOR": "consultor", "REGIONAL": "regional",
            "EMISSÃO": "emissao", "VENCIMENTO": "vencimento",
            "VALOR": "valor", "DF/ DA": "df_da", "EMPENHO": "empenho",
            "MÊS": "mes", "DIAS EM ATRASO": "dias_atraso",
            "PERDA": "perda", "RECUPERAÇÃO": "recuperacao",
            "PERDA+ RECUPERAÇÃO": "perda_recuperacao",
            # Variações com aspas ou espaços extras no nome original
            '"PERDA+ RECUPERAÇÃO"':  "perda_recuperacao",
            "PERDA+RECUPERAÇÃO":     "perda_recuperacao",
        }
        # Detecta "PERDA MÊS <qualquer mês>" dinamicamente — o relatório muda
        # de mês a cada importação (agosto → SETEMBRO/OUTUBRO; setembro →
        # OUTUBRO/NOVEMBRO...). _mes_to_key gera o nome interno (ex.:
        # 'perda_9_setembro', 'perda_11_novembro').
        import re as _re
        for col in list(df_inad.columns):
            m = _re.match(r"^PERDA\s+M[ÊE]S\s+(.+)$", str(col).strip(), _re.IGNORECASE)
            if m and col not in col_map:
                col_map[col] = _mes_to_key(m.group(1))
        df_inad = df_inad.rename(columns={k: v for k, v in col_map.items() if k in df_inad.columns})

        for c in ("cod_sap", "titulo"):
            if c not in df_inad.columns:
                return pd.DataFrame(), f"Coluna obrigatória '{c}' não encontrada na aba 'TITULOS'."

        df_inad["cod_sap"] = pd.to_numeric(df_inad["cod_sap"], errors="coerce")
        df_inad["titulo"]  = pd.to_numeric(df_inad["titulo"],  errors="coerce")
        df_inad = df_inad.dropna(subset=["cod_sap", "titulo"])
        df_inad["cod_sap_str"] = df_inad["cod_sap"].astype(int).astype(str)
        df_inad["titulo_str"]  = df_inad["titulo"].astype(int).astype(str)
        return df_inad, None

    def _parse_inad_formato_export(self, xls: "pd.ExcelFile"):
        """Formato do relatório mais completo (extrato tipo PBI), aba 'Export'.

        Colunas: NF, Empenho, Cod, Cliente, UF, Valor total, Tipo,
        Data doc., VencLíquid, Provisão. Não traz consultor/regional/mês/
        perda em R$ — esses campos ficam em branco nesta fonte e, quando
        o cruzamento achar o título, mantém o que já tiver sido preenchido
        antes (por outra importação ou fonte).
        """
        try:
            df_raw = pd.read_excel(xls, sheet_name="Export", header=0)
        except Exception as e:
            return pd.DataFrame(), f"Erro ao ler aba 'Export': {e}"

        if df_raw.empty:
            return pd.DataFrame(), "Aba 'Export' está vazia."

        df_raw.columns = [_normalizar_nome_coluna(c) for c in df_raw.columns]
        col_map = {
            "NF": "titulo", "Empenho": "empenho",
            "Cod": "cod_sap", "Cod.": "cod_sap",
            "Cliente": "cliente", "UF": "uf",
            "Valor total": "valor", "Tipo": "df_da",
            "Data doc.": "emissao", "Data doc": "emissao",
            "VencLíquid": "vencimento", "VencLiquid": "vencimento",
            "Provisão": "provisao", "Provisao": "provisao",
        }
        # Detecta "PERDA MÊS <qualquer mês>" dinamicamente (igual TITULOS)
        import re as _re
        for col in list(df_raw.columns):
            m = _re.match(r"^PERDA\s+M[ÊE]S\s+(.+)$", str(col).strip(), _re.IGNORECASE)
            if m and col not in col_map:
                col_map[col] = _mes_to_key(m.group(1))
        df_inad = df_raw.rename(columns={k: v for k, v in col_map.items() if k in df_raw.columns})

        for c in ("cod_sap", "titulo"):
            if c not in df_inad.columns:
                return pd.DataFrame(), f"Coluna obrigatória '{c}' não encontrada na aba 'Export'."

        df_inad["cod_sap"] = pd.to_numeric(df_inad["cod_sap"], errors="coerce")
        df_inad["titulo"]  = pd.to_numeric(df_inad["titulo"],  errors="coerce")
        df_inad = df_inad.dropna(subset=["cod_sap", "titulo"])
        df_inad["cod_sap_str"] = df_inad["cod_sap"].astype(int).astype(str)
        df_inad["titulo_str"]  = df_inad["titulo"].astype(int).astype(str)

        # Campos que este formato não traz — ficam vazios nesta fonte.
        for c in ("loja", "consultor", "regional", "mes", "perda", "recuperacao",
                  "perda_recuperacao"):
            if c not in df_inad.columns:
                df_inad[c] = None
        if "cod" not in df_inad.columns:
            df_inad["cod"] = df_inad["cod_sap_str"]

        # Datas do Excel já vêm como datetime — normaliza para ISO, o resto
        # do pipeline formata para DD/MM/AAAA na leitura da tela.
        for c in ("emissao", "vencimento"):
            if c in df_inad.columns:
                df_inad[c] = pd.to_datetime(df_inad[c], errors="coerce").dt.strftime("%Y-%m-%d")

        return df_inad, None

    def importar_inadimplencia(self, caminho: str) -> dict:
        """
        Importa a planilha de inadimplência e cruza com os títulos do banco.

        Aceita dois formatos, detectados pela aba presente no arquivo:
          - 'TITULOS'  — planilha manual clássica (LOJA, COD SAP, TITULO,
            CLIENTE, UF, CONSULTOR, REGIONAL, MÊS, DIAS EM ATRASO, PERDA...)
          - 'Export'   — relatório mais completo (NF, Empenho, Cod, Cliente,
            UF, Valor total, Tipo, Data doc., VencLíquid, Provisão)

        A CADA importação a base é SUBSTITUÍDA: todas as linhas ativas são
        desativadas (ativo=0, mantidas como histórico inativo) e só as que
        aparecem no arquivo novo são reativadas (ativo=1). A visão de
        inadimplência reflete exatamente a última importação, mesmo que o
        formato do arquivo mude entre meses (TITULOS ↔ Export).

        Títulos (tabela titulos) que saíram da inadimplência — não estão
        mais no arquivo, normalmente porque foram pagos — são marcados PAGO;
        títulos PAGO que voltam a aparecer são reabertos como ABERTO.
        O KPI "Pagos" (tabela inadimplencia_pagos) registra a transição
        entre a importação anterior e a atual: apenas os títulos que saíram
        da inadimplência ativa (não estão mais no relatório). O nº do TÍTULO
        é estável entre relatórios — não se compara por empenho (um mesmo
        empenho pode gerar vários títulos). Mudança de classificação
        (PERDA → RECUPERAÇÃO, projeção de perda) NÃO conta como pagamento —
        o título continua no relatório, só com outra classificação.

        Cruzamento com titulos usa chave composta:
            cnt_cred  ==  COD SAP / Cod       (cliente)
            referencia.endswith(str(TITULO/NF))  (sufixo do nº do documento)

        Atualiza consultor, regional, empenho, dias_atraso, perda, inad_mes
        e — quando estiverem em branco no título — cnt_cred/nome_cnt_cred.

        Retorna dict com contagens: total, vinculados, sem_vinculo, pagos, fonte.
        """
        if not os.path.exists(caminho):
            return {"erro": f"Arquivo não encontrado: {caminho}"}

        try:
            xls = pd.ExcelFile(caminho)
        except Exception as e:
            return {"erro": f"Erro ao abrir planilha: {e}"}

        sheets = xls.sheet_names
        if "TITULOS" in sheets:
            fonte = "TITULOS_MANUAL"
            df_inad, err = self._parse_inad_formato_titulos(xls)
        elif "Export" in sheets:
            fonte = "PBI_EXPORT"
            df_inad, err = self._parse_inad_formato_export(xls)
        else:
            return {
                "erro": (
                    "Planilha não reconhecida — esperada aba 'TITULOS' "
                    "(formato manual) ou 'Export' (relatório mais completo). "
                    f"Abas encontradas: {', '.join(sheets)}"
                )
            }
        if err:
            return {"erro": err}
        if df_inad.empty:
            return {"erro": "Planilha não trouxe nenhuma linha válida."}

        # Preenche dias_atraso quando a planilha não trouxe (ou veio vazio),
        # calculando pela diferença entre hoje e o vencimento.
        try:
            if "dias_atraso" in df_inad.columns:
                dias_num = pd.to_numeric(df_inad["dias_atraso"], errors="coerce")
            else:
                dias_num = pd.Series([None] * len(df_inad), index=df_inad.index, dtype="float64")
            venc_dt = pd.to_datetime(df_inad.get("vencimento"), errors="coerce")
            calc_dias = (pd.Timestamp(datetime.today().date()) - venc_dt).dt.days
            df_inad["dias_atraso"] = dias_num.fillna(calc_dias)
        except Exception:
            pass

        if "provisao" not in df_inad.columns:
            df_inad["provisao"] = None

        hoje = datetime.today().strftime("%Y-%m-%d")

        # ── 0. Estado atual ANTES da substituição ──
        # Guarda a base ativa de hoje (o "relatório anterior") inteira. Depois
        # da substituição, o que estava aqui e NÃO está no arquivo novo é o
        # que foi pago.
        #
        # IMPORTANTE: a comparação é feita pela chave da PRÓPRIA inadimplência
        # (cod_sap + titulo), não pelo vínculo com a tabela `titulos`. A tabela
        # `titulos` só contém os documentos do CSV diário (algumas dezenas de
        # linhas), enquanto a inadimplência tem milhares — usar o vínculo como
        # chave fazia o KPI "Pagos" enxergar só a fração de linhas que tinha
        # documento correspondente, e por isso ele aparecia zerado mesmo com
        # centenas de títulos realmente pagos entre um mês e outro.
        df_titulos = None
        matches_antigas = {}
        antigas_por_chave = {}
        try:
            conn = self.db.get_connection()
            # Linha completa: além da chave, o KPI "Pagos" precisa dos dados
            # da linha antiga (valor, cliente, UF...) para registrar quem saiu.
            df_antiga = pd.read_sql_query(
                "SELECT * FROM inadimplencia WHERE COALESCE(ativo,1)=1",
                conn,
            )
            conn.close()
            if not df_antiga.empty:
                for row in df_antiga.to_dict("records"):
                    chave = (
                        _clean_num_str(row.get("cod_sap")),
                        _clean_num_str(row.get("titulo")),
                    )
                    if chave[1]:
                        antigas_por_chave[chave] = row
                # O vínculo com `titulos` continua sendo calculado — não para
                # decidir quem foi pago, mas para saber QUAL documento marcar
                # como PAGO na tabela `titulos` quando houver correspondência.
                df_titulos = self._carregar_titulos_merge()
                if not df_titulos.empty:
                    matches_antigas = self._computar_matches_inad(df_antiga, df_titulos)
        except Exception as e:
            logger.error(f"Erro ao capturar estado anterior da inadimplência: {e}")

        # ── 1. Substituição total ──
        # Desativa TODAS as linhas (de todas as fontes); o upsert abaixo
        # reativa (ativo=1) as que estão no arquivo novo. O que sobrar em
        # ativo=0 é o que saiu da inadimplência (tipicamente títulos pagos)
        # — fica no banco como histórico inativo.
        conn = self.db.get_connection()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE inadimplencia SET ativo=0")
            for _, row in df_inad.iterrows():
                cur.execute(
                    """INSERT INTO inadimplencia
                       (loja,cod_sap,titulo,cod,cliente,uf,consultor,regional,
                        emissao,vencimento,valor,df_da,empenho,mes,
                        dias_atraso,perda,recuperacao,
                        perda_julho,perda_agosto,perda_setembro,perda_outubro,
                        perda_recuperacao,provisao,fonte,ativo,
                        data_importacao)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)
                       ON CONFLICT(cod_sap, titulo) DO UPDATE SET
                           -- Complementar: só troca o valor já salvo se o
                           -- arquivo novo realmente trouxer algo naquele
                           -- campo. Os dois relatórios têm colunas diferentes
                           -- (ex.: Provisão só existe no Export; Consultor/Mês/
                           -- Perda só existem no TITULOS) — assim a linha
                           -- reativada preserva o que o arquivo novo não traz.
                           loja=COALESCE(NULLIF(excluded.loja,''), inadimplencia.loja),
                           cod=COALESCE(NULLIF(excluded.cod,''), inadimplencia.cod),
                           cliente=COALESCE(NULLIF(excluded.cliente,''), inadimplencia.cliente),
                           uf=COALESCE(NULLIF(excluded.uf,''), inadimplencia.uf),
                           consultor=COALESCE(NULLIF(excluded.consultor,''), inadimplencia.consultor),
                           regional=COALESCE(NULLIF(excluded.regional,''), inadimplencia.regional),
                           emissao=COALESCE(NULLIF(excluded.emissao,''), inadimplencia.emissao),
                           vencimento=COALESCE(NULLIF(excluded.vencimento,''), inadimplencia.vencimento),
                           valor=COALESCE(NULLIF(excluded.valor,0), inadimplencia.valor),
                           df_da=COALESCE(NULLIF(excluded.df_da,''), inadimplencia.df_da),
                           empenho=COALESCE(NULLIF(excluded.empenho,''), inadimplencia.empenho),
                           mes=COALESCE(NULLIF(excluded.mes,''), inadimplencia.mes),
                           -- dias_atraso é sensível ao tempo (cresce todo dia) —
                           -- sempre atualiza para o mais recente, não preserva.
                           dias_atraso=excluded.dias_atraso,
                           -- perda/recuperação: COALESCE simples (não NULLIF-em-zero).
                           -- Um título pode legitimamente zerar a perda ao ser
                           -- reclassificado (PERDA -> RECUPERAÇÃO) — esse 0 real
                           -- tem que sobrescrever o valor antigo. Os valores vêm
                           -- como NULL (não 0.0) quando a fonte realmente não traz
                           -- a coluna (formato Export) — só nesse caso preserva.
                           perda=COALESCE(excluded.perda, inadimplencia.perda),
                           recuperacao=COALESCE(excluded.recuperacao, inadimplencia.recuperacao),
                           perda_julho=COALESCE(excluded.perda_julho, inadimplencia.perda_julho),
                           perda_agosto=COALESCE(excluded.perda_agosto, inadimplencia.perda_agosto),
                           perda_setembro=COALESCE(excluded.perda_setembro, inadimplencia.perda_setembro),
                           perda_outubro=COALESCE(excluded.perda_outubro, inadimplencia.perda_outubro),
                           perda_recuperacao=COALESCE(excluded.perda_recuperacao, inadimplencia.perda_recuperacao),
                           provisao=COALESCE(NULLIF(excluded.provisao,''), inadimplencia.provisao),
                           fonte=excluded.fonte,
                           -- Reaparecer no relatório oficial do mês significa
                           -- que o título NÃO estava quitado: a baixa detectada
                           -- pelo CSV diário é revertida. Mesmo princípio que já
                           -- vale no resto do fluxo — o relatório mensal manda.
                           -- Mas em vez de só apagar o rastro (baixa_ndoc/
                           -- baixa_origem/data_baixa iam pro limbo silenciosamente),
                           -- guarda ele nos campos baixa_revertida_* — só quando a
                           -- linha REALMENTE estava baixada antes desta importação
                           -- (senão fica reescrevendo com o histórico de sempre a
                           -- cada reimportação, mesmo sem nada pra reverter).
                           baixado=0, data_baixa=NULL,
                           baixa_revertida=CASE WHEN inadimplencia.baixado=1
                               THEN 1 ELSE inadimplencia.baixa_revertida END,
                           baixa_revertida_em=CASE WHEN inadimplencia.baixado=1
                               THEN ? ELSE inadimplencia.baixa_revertida_em END,
                           baixa_revertida_ndoc=CASE WHEN inadimplencia.baixado=1
                               THEN inadimplencia.baixa_ndoc ELSE inadimplencia.baixa_revertida_ndoc END,
                           baixa_revertida_origem=CASE WHEN inadimplencia.baixado=1
                               THEN inadimplencia.baixa_origem ELSE inadimplencia.baixa_revertida_origem END,
                           baixa_origem=NULL, baixa_ndoc=NULL,
                           baixa_conferir=0,
                           ativo=1, data_importacao=excluded.data_importacao
                    """,
                    (
                        str(row.get("loja","") or ""),
                        str(row.get("cod_sap_str","") or ""),
                        str(row.get("titulo_str","") or ""),
                        str(row.get("cod","") or ""),
                        str(row.get("cliente","") or ""),
                        str(row.get("uf","") or ""),
                        str(row.get("consultor","") or ""),
                        str(row.get("regional","") or ""),
                        str(row.get("emissao","") or ""),
                        str(row.get("vencimento","") or ""),
                        _to_float(row.get("valor")),
                        str(row.get("df_da","") or ""),
                        str(row.get("empenho","") or ""),
                        str(row.get("mes","") or ""),
                        _to_int(row.get("dias_atraso")),
                        _to_float_or_none(row.get("perda")),
                        _to_float_or_none(row.get("recuperacao")),
                        _to_float_or_none(row.get("perda_julho")),
                        _to_float_or_none(row.get("perda_agosto")),
                        _to_float_or_none(row.get("perda_setembro")),
                        _to_float_or_none(row.get("perda_outubro")),
                        _to_float_or_none(row.get("perda_recuperacao")),
                        str(row.get("provisao","") or ""),
                        fonte,
                        hoje,
                        hoje,  # baixa_revertida_em (só é usado quando o CASE dispara)
                    ),
                )

            # ── Projeções de perda por mês (tabela auxiliar) ──
            # Persiste as colunas "PERDA MÊS <mês>" de cada linha. Como o
            # mês muda a cada importação, usa-se a tabela EAV
            # inadimplencia_perda em vez de colunas fixas do schema.
            # Exclui perda/recuperacao/perda_recuperacao (fixas na inadimplencia).
            colunas_perda_mes = [
                c for c in df_inad.columns
                if c.startswith("perda_") and c not in ("perda", "perda_recuperacao")
            ]
            # LIMPA TODA a tabela a cada importação — os KPIs refletem só o
            # mês atual (relatório recém-importado). Sem isso, meses antigos
            # (junho/julho) continuariam aparecendo depois de importar agosto.
            cur.execute("DELETE FROM inadimplencia_perda")
            if colunas_perda_mes:
                rows_perda = []
                for _, row in df_inad.iterrows():
                    for col in colunas_perda_mes:
                        v = _to_float(row.get(col))
                        if v:
                            rows_perda.append((str(row["cod_sap_str"]), str(row["titulo_str"]), col, v))
                if rows_perda:
                    cur.executemany(
                        "INSERT OR REPLACE INTO inadimplencia_perda "
                        "(cod_sap, titulo, mes, valor) VALUES (?,?,?,?)",
                        rows_perda,
                    )
            conn.commit()
        except Exception as e:
            logger.error(f"Erro ao gravar inadimplencia: {e}")
            return {"erro": f"Erro ao gravar inadimplência: {e}"}
        finally:
            conn.close()

        # Delega cruzamento ao método reutilizável (reabre títulos PAGO que
        # voltaram à inadimplência; reaproveita o df_titulos do passo 0)
        resultado = self._executar_merge_inad(df_inad, df_titulos)
        if "erro" in resultado:
            resultado["fonte"] = fonte
            return resultado

        # ── 3. Títulos que saíram da inadimplência → PAGO ──
        # Critério de pagamento: o título NÃO está mais no relatório atual
        # (saiu da inadimplência ativa entre a importação anterior e a atual).
        # O nº do TÍTULO é estável entre relatórios — o que pode variar é um
        # mesmo EMPENHO gerar vários títulos, então NÃO se compara por
        # empenho/valor. Mudança de classificação (PERDA → RECUPERAÇÃO,
        # projeção de perda, MÊS de competência) NÃO é pagamento — o título
        # continua no relatório, só com outra classificação.
        pagos_realizados = 0

        # Chaves (cod_sap, titulo) que estão no arquivo novo. O que estava na
        # base anterior e não está aqui = pago.
        chaves_novas = {
            (str(r.get("cod_sap_str", "") or ""), str(r.get("titulo_str", "") or ""))
            for _, r in df_inad.iterrows()
        }
        chaves_pagas = sorted(set(antigas_por_chave) - chaves_novas)

        # Documentos da tabela `titulos` a marcar PAGO: só os que saíram E
        # tinham vínculo. A maioria das linhas da inadimplência não tem
        # documento correspondente no CSV diário — elas contam no KPI "Pagos"
        # mesmo assim, apenas não têm um título para atualizar.
        ndocs_vinculados_novos = set(resultado.get("ndocs_vinculados", []))
        ndocs_pagos = sorted(set(matches_antigas) - ndocs_vinculados_novos)
        try:
            conn = self.db.get_connection()
            cur = conn.cursor()
            cur.execute("DELETE FROM inadimplencia_pagos")
            if ndocs_pagos:
                cur.executemany(
                    "UPDATE titulos SET status='PAGO', data_pagamento=?, "
                    "pago_origem='inadimplencia' "
                    "WHERE ndoc=? AND status='ABERTO'",
                    [(hoje, nd) for nd in ndocs_pagos],
                )
                pagos_realizados = cur.rowcount
                logger.info(
                    f"Títulos marcados PAGO por saída da inadimplência: "
                    f"{pagos_realizados} de {len(ndocs_pagos)}"
                )

            if chaves_pagas:
                logger.info(
                    f"KPI Pagos: {len(chaves_pagas)} títulos saíram do relatório "
                    f"(base anterior tinha {len(antigas_por_chave)}, "
                    f"arquivo novo tem {len(chaves_novas)})"
                )
                # ── KPI Pagos — registra os que saíram (cópia da linha antiga) ──
                # Substituída a cada importação: é sempre a comparação entre
                # a importação anterior e a atual.
                rows_pagos = []
                for chave in chaves_pagas:
                    row = antigas_por_chave.get(chave)
                    if not row:
                        continue
                    rows_pagos.append((
                        str(row.get("cod_sap_str", "") or row.get("cod_sap", "") or ""),
                        str(row.get("titulo_str", "") or row.get("titulo", "") or ""),
                        str(row.get("loja", "") or ""),
                        str(row.get("cod", "") or ""),
                        str(row.get("cliente", "") or ""),
                        str(row.get("uf", "") or ""),
                        str(row.get("consultor", "") or ""),
                        str(row.get("regional", "") or ""),
                        str(row.get("emissao", "") or ""),
                        str(row.get("vencimento", "") or ""),
                        _to_float(row.get("valor")),
                        str(row.get("df_da", "") or ""),
                        str(row.get("empenho", "") or ""),
                        str(row.get("mes", "") or ""),
                        _to_int(row.get("dias_atraso")),
                        _to_float(row.get("perda")),
                        _to_float(row.get("recuperacao")),
                        _to_float(row.get("perda_recuperacao")),
                        hoje,
                    ))
                if rows_pagos:
                    cur.executemany(
                        """INSERT INTO inadimplencia_pagos
                           (cod_sap, titulo, loja, cod, cliente, uf, consultor,
                            regional, emissao, vencimento, valor, df_da, empenho,
                            mes, dias_atraso, perda, recuperacao,
                            perda_recuperacao, data_pagamento)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        rows_pagos,
                    )
            conn.commit()
        except Exception as e:
            logger.error(f"Erro ao marcar títulos PAGO: {e}")
        finally:
            conn.close()

        resultado["fonte"] = fonte
        # 'pagos' = documentos da tabela titulos atualizados para PAGO;
        # 'pagos_inad' = títulos que saíram do relatório (o KPI da tela).
        resultado["pagos"] = pagos_realizados
        resultado["pagos_inad"] = len(chaves_pagas)
        return resultado

    def reaplicar_merge_inadimplencia(self) -> dict:
        """
        Re-aplica o cruzamento inadimplência→títulos usando os dados já
        salvos na tabela 'inadimplencia' (sem precisar do arquivo Excel).
        Chamado automaticamente ao importar o CSV diário do Job Diário.
        """
        conn = self.db.get_connection()
        try:
            df_inad = pd.read_sql_query(
                "SELECT * FROM inadimplencia WHERE COALESCE(ativo,1)=1", conn
            )
        except Exception as e:
            return {"erro": str(e)}
        finally:
            conn.close()

        if df_inad.empty:
            return {"total": 0, "vinculados": 0, "sem_vinculo": 0,
                    "ndocs_vinculados": [], "pagos": 0}

        df_inad["cod_sap_str"] = df_inad["cod_sap"].apply(_clean_num_str)
        df_inad["titulo_str"]  = df_inad["titulo"].apply(_clean_num_str)

        return self._executar_merge_inad(df_inad)

    def _carregar_titulos_merge(self) -> "pd.DataFrame":
        """Carrega os títulos do banco para o cruzamento com a inadimplência."""
        conn = self.db.get_connection()
        try:
            return pd.read_sql_query(
                "SELECT ndoc, cnt_cred, nome_cnt_cred, tipo, referencia, "
                "atribuicao, status, data_pagamento FROM titulos",
                conn,
            )
        finally:
            conn.close()

    def _computar_matches_inad(self, df_inad: "pd.DataFrame", df_titulos: "pd.DataFrame" = None) -> dict:
        """Casa cada título do banco com uma linha da inadimplência.

        Chave composta: cnt_cred == COD SAP/Cod (cliente) e o nº do documento
        como SUFIXO de referencia/atribuicao. Sem cnt_cred no título, varre a
        inadimplência inteira exigindo sufixo >= 5 para não casar por acaso.

        Retorna dict {ndoc: row_inad_dict} — primeiro match encontrado, mesmo
        critério do merge. Não persiste nada.
        """
        if df_inad is None or df_inad.empty:
            return {}
        if df_titulos is None:
            df_titulos = self._carregar_titulos_merge()
        if df_titulos is None or df_titulos.empty:
            return {}

        df_inad = df_inad.copy()
        if "cod_sap_str" not in df_inad.columns:
            df_inad["cod_sap_str"] = df_inad["cod_sap"].apply(_clean_num_str)
        if "titulo_str" not in df_inad.columns:
            df_inad["titulo_str"] = df_inad["titulo"].apply(_clean_num_str)

        df_titulos = df_titulos.copy()
        df_titulos["cnt_cred_str"]  = df_titulos["cnt_cred"].apply(_clean_num_str)
        df_titulos["tipo_str"]       = df_titulos["tipo"].astype(str).str.strip().str.upper()
        df_titulos["referencia_str"] = df_titulos["referencia"].apply(_clean_num_str)
        df_titulos["atribuicao_str"] = df_titulos["atribuicao"].apply(_clean_num_str)

        # Índice por cod_sap; fallback em toda a inad quando cnt vazio
        inad_rows_dicts = df_inad.to_dict("records")

        inad_por_cliente: dict = {}
        for row in inad_rows_dicts:
            inad_por_cliente.setdefault(row["cod_sap_str"], []).append(row)

        # Quando o título não tem cnt_cred (cliente) no banco, a busca
        # precisa varrer a inadimplência inteira em vez de só o cliente —
        # exige um sufixo maior para reduzir o risco de casar por acaso
        # com o título de outro cliente.
        MIN_SUFIXO_BUSCA_AMPLA = 5

        matches: dict = {}
        for _, tit in df_titulos.iterrows():
            cnt  = tit["cnt_cred_str"]
            tipo = tit["tipo_str"]
            ref  = tit["referencia_str"]
            atr  = tit["atribuicao_str"]
            busca_ampla = not cnt

            candidatos = inad_por_cliente.get(cnt, []) if cnt else inad_rows_dicts
            match = None

            for inad_row in candidatos:
                suf = inad_row["titulo_str"]
                if not suf:
                    continue
                if busca_ampla and len(suf) < MIN_SUFIXO_BUSCA_AMPLA:
                    continue
                if tipo == "DA":
                    if atr.endswith(suf):
                        match = inad_row; break
                else:
                    if ref.endswith(suf) or atr.endswith(suf):
                        match = inad_row; break

            if match is not None:
                matches[tit["ndoc"]] = match

        return matches

    def _executar_merge_inad(self, df_inad: "pd.DataFrame", df_titulos: "pd.DataFrame" = None) -> dict:
        """
        Cruza df_inad (deve ter cod_sap_str e titulo_str) com os títulos
        do banco e atualiza consultor, regional, empenho, dias_atraso, perda,
        inad_mes em cada título com match. Quando o título estiver sem
        cliente vinculado (cnt_cred/nome_cnt_cred em branco — falha comum
        na importação do SAP para certos tipos de documento), preenche
        esses dois campos a partir do match, sem sobrescrever o que já
        existir.

        Títulos PAGO com match são REABERTOS (status ABERTO, data_pagamento
        NULL) — estar na inadimplência ativa significa estar em atraso. Isso
        vale tanto na importação da planilha quanto na reaplicação após o
        CSV diário (reaplicar_merge_inadimplencia).

        Retorna dict com total, vinculados, sem_vinculo, ndocs_vinculados
        (ndocs casados) e pagos (sempre 0 aqui — a marcação de PAGO por
        saída da inadimplência acontece em importar_inadimplencia).
        """
        if df_titulos is None:
            try:
                df_titulos = self._carregar_titulos_merge()
            except Exception as e:
                return {"erro": f"Erro ao carregar títulos: {e}"}

        if df_titulos is None or df_titulos.empty:
            return {"total": len(df_inad), "vinculados": 0, "sem_vinculo": 0,
                    "ndocs_vinculados": [], "pagos": 0}

        matches = self._computar_matches_inad(df_inad, df_titulos)

        # ── Monta UPDATEs (cnt_cred/nome_cnt_cred só se o título não tiver) ──
        # Se a linha da inadimplência já está com baixado=1 (baixa confirmada
        # pelo CSV diário via _propagar_baixa_inadimplencia), NÃO reabre o
        # título para ABERTO — mantém (ou restaura) status='PAGO' e
        # data_pagamento. Só reabre quando a inadimplência está em aberto
        # (baixado=0).
        titulos_por_ndoc = df_titulos.set_index("ndoc")
        updates = []
        for ndoc, match in matches.items():
            tit = titulos_por_ndoc.loc[ndoc]
            cnt_cred_novo = tit["cnt_cred"] if str(tit.get("cnt_cred") or "").strip() \
                else match.get("cod_sap_str", "")
            nome_novo = tit["nome_cnt_cred"] if str(tit.get("nome_cnt_cred") or "").strip() \
                else str(match.get("cliente", "") or "")
            ja_baixado = 1 if int(match.get("baixado") or 0) == 1 else 0
            dt_baixa_inad = str(match.get("data_baixa") or "").strip() or None
            updates.append((
                str(match.get("consultor",   "") or ""),
                str(match.get("regional",    "") or ""),
                str(match.get("empenho",     "") or ""),
                _to_int(match.get("dias_atraso")),
                _to_float(match.get("perda")),
                str(match.get("mes", "") or match.get("provisao", "") or ""),
                cnt_cred_novo,
                nome_novo,
                ja_baixado,
                ja_baixado,
                dt_baixa_inad,
                ndoc,
            ))
        sem_vinculo = len(df_titulos) - len(matches)

        # ── Persiste (reabre PAGO via CASE apenas quando baixado=0) ──
        vinculados = 0
        if updates:
            conn = self.db.get_connection()
            try:
                cur = conn.cursor()
                cur.executemany(
                    """UPDATE titulos
                          SET consultor=?, regional=?, empenho=?,
                              dias_atraso=?, perda=?, inad_mes=?,
                              cnt_cred=?, nome_cnt_cred=?,
                              status = CASE
                                  WHEN ?=1 THEN 'PAGO'
                                  WHEN status='PAGO' THEN 'ABERTO'
                                  ELSE status
                              END,
                              data_pagamento = CASE
                                  WHEN ?=1 THEN COALESCE(NULLIF(data_pagamento, ''), ?)
                                  WHEN status='PAGO' THEN NULL
                                  ELSE data_pagamento
                              END
                        WHERE ndoc=?""",
                    updates,
                )
                vinculados = cur.rowcount
                conn.commit()
            except Exception as e:
                logger.error(f"Erro ao atualizar títulos com inad: {e}")
                return {"erro": str(e)}
            finally:
                conn.close()

        logger.info(
            f"Merge inad: {len(df_inad)} linhas | "
            f"vinculados={vinculados} | sem_vinculo={sem_vinculo}"
        )
        return {
            "total":            len(df_inad),
            "vinculados":       vinculados,
            "sem_vinculo":      sem_vinculo,
            "ndocs_vinculados": sorted(matches.keys()),
            "pagos":            0,
        }

    # ------------------------------------------------------------------
    # EMAIL DE COBRANÇA
    # ------------------------------------------------------------------

    def preparar_email_cobranca(self, ndocs: list) -> dict:
        """
        Retorna assunto + corpo formatado para email de cobrança
        dos ndocs selecionados. O caller abre o rascunho no Outlook.
        """
        if not ndocs:
            return {"erro": "Nenhum título selecionado."}

        conn = self.db.get_connection()
        try:
            placeholders = ",".join(["?"] * len(ndocs))
            df = pd.read_sql_query(
                f"SELECT * FROM titulos WHERE ndoc IN ({placeholders})",
                conn,
                params=ndocs,
            )
        finally:
            conn.close()

        if df.empty:
            return {"erro": "Títulos não encontrados."}

        # ORDEM DA TELA (23/11/2026): o IN (...) do SQLite devolve na ordem do
        # banco, não na da lista — o rascunho do Outlook saía embaralhado
        # mesmo com a tabela ordenada por valor/data. Agora segue `ndocs`,
        # que a tela manda na ordem em que o Luiz classificou.
        if "ndoc" in df.columns:
            posicao = {str(n): i for i, n in enumerate(ndocs)}
            df = (
                df.assign(_ordem=df["ndoc"].astype(str).map(posicao))
                .sort_values("_ordem", kind="stable", na_position="last")
                .drop(columns="_ordem")
                .reset_index(drop=True)
            )

        # Agrupa por cliente/nome
        nome_cliente = df["nome"].iloc[0] if "nome" in df.columns else "Cliente"
        representante = df["representante"].iloc[0] if "representante" in df.columns else ""
        hoje_fmt = datetime.today().strftime("%d/%m/%Y")

        total = df["montante"].sum() if "montante" in df.columns else 0.0

        # Monta tabela de títulos
        linhas = []
        for _, row in df.iterrows():
            ndoc     = row.get("ndoc", "")
            venc     = row.get("venc_liq", "")
            montante = row.get("montante", 0)
            texto    = row.get("texto", "")
            empenho  = str(row.get("empenho", "") or "").strip()
            # Título SAP: prefere referencia, cai para atribuicao
            ref = str(row.get("referencia", "") or "").strip()
            atr = str(row.get("atribuicao", "") or "").strip()
            titulo_sap = ref if ref and ref not in ("nan", "") else atr
            try:
                montante_fmt = f"R$ {float(montante):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            except Exception:
                montante_fmt = str(montante)
            partes = [f"  • Título {titulo_sap}", f"Venc. {venc}", montante_fmt, texto]
            if empenho:
                partes.append(f"Empenho {empenho}")
            linhas.append(" | ".join(partes))

        try:
            total_fmt = f"R$ {float(total):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        except Exception:
            total_fmt = str(total)

        assunto = f"Cobrança – {nome_cliente} – {hoje_fmt}"

        try:
            from config import get_config_email
            _ecfg = get_config_email()
            intro  = _ecfg.get("intro_cobranca",  "Prezado(a),\n\nGostaríamos de informar que constam em aberto os seguintes títulos referentes ao seu fornecimento:")
            rodape = _ecfg.get("rodape_cobranca", "Solicitamos a regularização dos valores acima o quanto antes, a fim de evitar eventuais restrições.\n\nEm caso de dúvidas, estamos à disposição.\n\nAtenciosamente,")
        except Exception:
            intro  = "Prezado(a),\n\nGostaríamos de informar que constam em aberto os seguintes títulos referentes ao seu fornecimento:"
            rodape = "Solicitamos a regularização dos valores acima o quanto antes, a fim de evitar eventuais restrições.\n\nEm caso de dúvidas, estamos à disposição.\n\nAtenciosamente,"

        corpo = f"""{intro}

{chr(10).join(linhas)}

{"─" * 50}
TOTAL: {total_fmt}

{rodape}
{representante}
GESTÃO A VISTA"""

        return {
            "assunto": assunto,
            "corpo": corpo,
            "nome_cliente": nome_cliente,
            "total": total,
            "qtd_titulos": len(df),
        }

    def preparar_email_cobranca_inad(self, rows: list) -> dict:
        """Monta email de cobrança a partir de linhas de inadimplência.

        rows: lista de dicts com chaves cliente, titulo, valor, df_da,
              empenho, mes, dias_atraso.
        """
        if not rows:
            return {"erro": "Nenhuma linha selecionada."}

        nome_cliente = str(rows[0].get("cliente", "")).strip()
        hoje_fmt = datetime.today().strftime("%d/%m/%Y")

        try:
            representante = self.get_meta("representante", "Departamento Financeiro")
        except Exception:
            representante = "Departamento Financeiro"

        linhas = []
        total = 0.0
        for r in rows:
            titulo  = str(r.get("titulo", "")).strip()
            df_da   = str(r.get("df_da", "")).strip()
            empenho = str(r.get("empenho", "")).strip()
            mes     = str(r.get("mes", "")).strip()
            dias    = str(r.get("dias_atraso", "")).strip()
            try:
                val = float(r.get("valor", 0) or 0)
                total += val
                val_fmt = f"R$ {val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            except Exception:
                val_fmt = str(r.get("valor", ""))

            partes = [f"  • Título {titulo}", f"{df_da}", val_fmt]
            if empenho and empenho not in ("nan", ""):
                partes.append(f"Empenho {empenho}")
            if mes and mes not in ("nan", ""):
                partes.append(f"Mês {mes}")
            if dias and dias not in ("nan", ""):
                partes.append(f"{dias} dias em atraso")
            linhas.append(" | ".join(partes))

        try:
            total_fmt = f"R$ {total:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        except Exception:
            total_fmt = str(total)

        assunto = f"Cobrança – {nome_cliente} – {hoje_fmt}"

        try:
            from config import get_config_email
            _ecfg = get_config_email()
            intro  = _ecfg.get("intro_cobranca",  "Prezado(a),\n\nGostaríamos de informar que constam em aberto os seguintes títulos referentes ao seu fornecimento:")
            rodape = _ecfg.get("rodape_cobranca", "Solicitamos a regularização dos valores acima o quanto antes, a fim de evitar eventuais restrições.\n\nEm caso de dúvidas, estamos à disposição.\n\nAtenciosamente,")
        except Exception:
            intro  = "Prezado(a),\n\nGostaríamos de informar que constam em aberto os seguintes títulos referentes ao seu fornecimento:"
            rodape = "Solicitamos a regularização dos valores acima o quanto antes, a fim de evitar eventuais restrições.\n\nEm caso de dúvidas, estamos à disposição.\n\nAtenciosamente,"

        corpo = f"""{intro}

{chr(10).join(linhas)}

{"─" * 50}
TOTAL: {total_fmt}

{rodape}
{representante}
GESTÃO A VISTA"""

        return {
            "assunto": assunto,
            "corpo": corpo,
            "nome_cliente": nome_cliente,
            "total": total,
            "qtd_titulos": len(rows),
        }

    # ------------------------------------------------------------------
    # OBSERVAÇÕES DA INADIMPLÊNCIA (persistem reimportações)
    # ------------------------------------------------------------------

    def carregar_observacao_inad(self, cod_sap: str, titulo: str) -> str:
        """Retorna a observação acumulada de um título da inadimplência."""
        try:
            conn = self.db.get_connection()
            cur = conn.execute(
                "SELECT observacao FROM inadimplencia_observacoes WHERE cod_sap=? AND titulo=?",
                (cod_sap, titulo),
            )
            row = cur.fetchone()
            conn.close()
            return row[0] if row else ""
        except Exception as e:
            logger.error(f"Erro ao carregar observação: {e}")
            return ""

    def salvar_observacao_inad(self, cod_sap: str, titulo: str, texto: str) -> dict:
        """Salva ou complementa observação com timestamp.

        Se já existir observação, o novo texto é anexado com timestamp.
        Se for nova, cria com timestamp inicial.
        Retorna o texto completo atualizado.
        """
        from datetime import datetime
        agora = datetime.now().strftime("%d/%m %H:%M")
        nova_linha = f"({agora}) {texto.strip()}"

        try:
            conn = self.db.get_connection()
            cur = conn.execute(
                "SELECT observacao FROM inadimplencia_observacoes WHERE cod_sap=? AND titulo=?",
                (cod_sap, titulo),
            )
            row = cur.fetchone()

            if row:
                obs_atual = row[0]
                obs_completa = obs_atual + "\n" + nova_linha
                conn.execute(
                    """UPDATE inadimplencia_observacoes
                          SET observacao=?, atualizado_em=datetime('now','localtime')
                        WHERE cod_sap=? AND titulo=?""",
                    (obs_completa, cod_sap, titulo),
                )
            else:
                obs_completa = nova_linha
                conn.execute(
                    """INSERT INTO inadimplencia_observacoes(cod_sap, titulo, observacao, criado_em, atualizado_em)
                          VALUES (?, ?, ?, datetime('now','localtime'), datetime('now','localtime'))""",
                    (cod_sap, titulo, obs_completa),
                )
            conn.commit()
            conn.close()
            return {"ok": True, "observacao": obs_completa}
        except Exception as e:
            logger.error(f"Erro ao salvar observação: {e}")
            return {"ok": False, "erro": str(e)}

    def listar_todas_observacoes_inad(self, consultor: str = None, cliente: str = None) -> list:
        """Retorna todas as observações com dados do cliente para relatório.

        Faz JOIN com inadimplencia para trazer cliente, consultor, etc.
        """
        conn = self.db.get_connection()
        try:
            conditions = []
            params = []
            if consultor:
                conditions.append("LOWER(COALESCE(i.consultor,'')) LIKE ?")
                params.append(f"%{consultor.lower()}%")
            if cliente:
                conditions.append("LOWER(COALESCE(i.cliente,'')) LIKE ?")
                params.append(f"%{cliente.lower()}%")

            where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

            query = f"""
                SELECT
                    o.cod_sap,
                    o.titulo,
                    o.observacao,
                    o.criado_em,
                    o.atualizado_em,
                    i.cliente,
                    i.uf,
                    i.consultor,
                    i.regional,
                    i.valor,
                    i.perda,
                    i.recuperacao,
                    i.vencimento
                FROM inadimplencia_observacoes o
                LEFT JOIN inadimplencia i ON i.cod_sap = o.cod_sap AND i.titulo = o.titulo
                {where}
                ORDER BY o.atualizado_em DESC
            """
            df = pd.read_sql_query(query, conn, params=params if params else None)
            if df is None or df.empty:
                return []
            df = df.fillna("").astype(str)
            return df.to_dict(orient="records")
        except Exception as e:
            logger.error(f"Erro ao listar observações: {e}")
            return []
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # OBSERVAÇÕES DOS TÍTULOS EM ABERTO (persistem reimportações)
    # ------------------------------------------------------------------

    def carregar_observacao_titulo(self, ndoc: str) -> str:
        """Retorna a observação acumulada de um título."""
        try:
            conn = self.db.get_connection()
            cur = conn.execute(
                "SELECT observacao FROM titulos_observacoes WHERE ndoc=?",
                (ndoc,),
            )
            row = cur.fetchone()
            conn.close()
            return row[0] if row else ""
        except Exception as e:
            logger.error(f"Erro ao carregar observação de título: {e}")
            return ""

    def salvar_observacao_titulo(self, ndoc: str, texto: str) -> dict:
        """Salva ou complementa observação de título com timestamp."""
        from datetime import datetime
        agora = datetime.now().strftime("%d/%m %H:%M")
        nova_linha = f"({agora}) {texto.strip()}"

        try:
            conn = self.db.get_connection()
            cur = conn.execute(
                "SELECT observacao FROM titulos_observacoes WHERE ndoc=?",
                (ndoc,),
            )
            row = cur.fetchone()

            if row:
                obs_atual = row[0]
                obs_completa = obs_atual + "\n" + nova_linha
                conn.execute(
                    """UPDATE titulos_observacoes
                          SET observacao=?, atualizado_em=datetime('now','localtime')
                        WHERE ndoc=?""",
                    (obs_completa, ndoc),
                )
            else:
                obs_completa = nova_linha
                conn.execute(
                    """INSERT INTO titulos_observacoes(ndoc, observacao, criado_em, atualizado_em)
                          VALUES (?, ?, datetime('now','localtime'), datetime('now','localtime'))""",
                    (ndoc, obs_completa),
                )
            conn.commit()
            conn.close()
            return {"ok": True, "observacao": obs_completa}
        except Exception as e:
            logger.error(f"Erro ao salvar observação de título: {e}")
            return {"ok": False, "erro": str(e)}

    def listar_ndocs_com_observacao(self) -> list:
        """Só as chaves (ndoc) que têm observação — para marcar o ícone OBS na
        lista sem precisar carregar o texto de cada uma.

        Existe porque a lista de títulos (`carregar_titulos`) não traz o texto
        da observação — ela mora em `titulos_observacoes`, separada de
        propósito para sobreviver a reimportações e ao "Limpar". Sem essa
        consulta, a tela só saberia que um título tem observação depois que o
        usuário abrisse o modal dele.
        """
        conn = self.db.get_connection()
        try:
            df = pd.read_sql_query(
                "SELECT ndoc FROM titulos_observacoes "
                "WHERE TRIM(COALESCE(observacao,'')) <> ''",
                conn,
            )
            return df["ndoc"].astype(str).tolist() if not df.empty else []
        except Exception as e:
            logger.error(f"Erro ao listar ndocs com observação: {e}")
            return []
        finally:
            conn.close()

    def listar_chaves_com_observacao_inad(self) -> list:
        """Só as chaves (cod_sap, titulo) que têm observação na inadimplência
        — mesmo propósito de `listar_ndocs_com_observacao`, para a tela de
        Inadimplência/Risco marcar o ícone OBS sem carregar cada texto."""
        conn = self.db.get_connection()
        try:
            df = pd.read_sql_query(
                "SELECT cod_sap, titulo FROM inadimplencia_observacoes "
                "WHERE TRIM(COALESCE(observacao,'')) <> ''",
                conn,
            )
            if df.empty:
                return []
            return df.astype(str).to_dict(orient="records")
        except Exception as e:
            logger.error(f"Erro ao listar chaves com observação (inad): {e}")
            return []
        finally:
            conn.close()

    def listar_todas_observacoes_titulos(self, nome: str = None) -> list:
        """Retorna todas as observações de títulos para relatório."""
        conn = self.db.get_connection()
        try:
            conditions = []
            params = []
            if nome:
                conditions.append("LOWER(COALESCE(t.nome,'')) LIKE ?")
                params.append(f"%{nome.lower()}%")

            where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

            query = f"""
                SELECT
                    o.ndoc,
                    o.observacao,
                    o.criado_em,
                    o.atualizado_em,
                    t.nome AS cliente,
                    t.local,
                    t.empresa,
                    t.montante,
                    t.status
                FROM titulos_observacoes o
                LEFT JOIN titulos t ON t.ndoc = o.ndoc
                {where}
                ORDER BY o.atualizado_em DESC
            """
            df = pd.read_sql_query(query, conn, params=params if params else None)
            if df is None or df.empty:
                return []
            df = df.fillna("").astype(str)
            return df.to_dict(orient="records")
        except Exception as e:
            logger.error(f"Erro ao listar observações de títulos: {e}")
            return []
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Metadados de importação (última data de e-mail processado)
    # ------------------------------------------------------------------

    def get_meta(self, chave: str, default=None):
        try:
            conn = self.db.get_connection()
            cur = conn.execute("SELECT valor FROM app_meta WHERE chave=?", (chave,))
            row = cur.fetchone()
            conn.close()
            return row[0] if row else default
        except Exception:
            return default

    def set_meta(self, chave: str, valor: str):
        try:
            conn = self.db.get_connection()
            conn.execute(
                "INSERT INTO app_meta(chave, valor) VALUES(?,?) "
                "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
                (chave, valor),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.warning(f"set_meta erro: {e}")
