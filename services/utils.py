"""
Funções utilitárias compartilhadas entre os serviços.
"""
import re
from datetime import date as _date, datetime, timedelta

import numpy as np
import pandas as pd


# =========================================================================
# Detecção de colunas de planilha de VENDAS — FONTE ÚNICA DA VERDADE.
#
# Estas listas existiam DUPLICADAS em dois lugares: `vendas_service.py`
# (importação do desktop e da pasta Onco+) e `web/backend/app/routers/
# importar.py` (importação manual pela web). As duas divergiram, e o efeito
# apareceu em produção em 04/08/2026:
#
#   - a cópia da web não tinha "NOME" nas pistas de cliente. O relatório
#     ADM VENDAS tem a coluna `Nome` — então CLIENTE virava "ND" em TODAS as
#     linhas importadas por ali;
#   - a cópia da web não tinha o terceiro fallback de data (reler do arquivo).
#     O ADM traz a data como datetime, que o `.astype(str)` transforma em
#     "2024-01-02 00:00:00" e o formato "%d/%m/%Y" rejeita — resultado:
#     DATA_EMISSAO nula em TODAS as linhas.
#
# E como DATA_EMISSAO e CLIENTE entram em CAMPOS_HASH_VENDA, a mesma venda
# importada pelos dois caminhos gerava DOIS hashes diferentes — a
# deduplicação não reconhecia, e a venda entrava duas vezes. Era a origem da
# duplicação que ninguém explicava.
#
# Qualquer caminho de importação de vendas deve usar estas listas e
# `detectar_colunas_vendas()`. Não copie para outro arquivo.
# =========================================================================

PISTAS_COLUNAS_VENDAS = {
    # A ordem importa: `encontrar_coluna` devolve a PRIMEIRA que casar, e o
    # casamento é por substring. Pistas mais específicas vêm antes.
    #
    # "PEDIDODATA"/"DATA PEDIDO" ficam no FIM de propósito: no relatório ADM a
    # coluna correta é `Data` (data da nota), não a data do pedido.
    "data": ["DATA", "DT", "EMISSÃO", "EMISSAO", "DATA EMISSÃO", "DATA NF",
             "EMISSAO NF", "EMISSAO NOTA", "DATA DOC.", "DATA LANÇAMENTO",
             "DATA FATURA", "DT.FATURAMENTO", "DT FATURAMENTO",
             "DATA PEDIDO", "DT PEDIDO", "PEDIDODATA"],
    "produto": ["PRODUTO", "DESCRIÇÃO", "DESCRICAO", "ITEM", "DESCRIÇÃO PRODUTO",
                "PRODUTO NF", "DENOMINAÇÃO", "MATERIAL", "TEXTO BREVE MATERIAL",
                "NOME DO PRODUTO"],
    # "BANDEIRA" cobre o relatório do MobileLink, que chama o laboratório assim.
    "laboratorio": ["LABORATÓRIO", "LABORATORIO", "INDUSTRIA", "FABRICANTE", "LAB",
                    "LABORATORIO NF", "BANDEIRA", "MARCA", "FORNECEDOR"],
    "quantidade": ["QTD", "QUANTIDADE", "QTDE", "QDE", "QTD NF", "QUANT",
                   "QTD.FATURADA", "QUANTIDADE ACUMULADA", "QTD FATURADA"],
    "valor": ["VALOR", "VLR", "TOTAL", "VALOR NF", "VLR TOTAL", "VALOR TOTAL NF",
              "TOTAL NF", "VLR. TOTAL", "VL TOTAL", "PREÇO TOTAL", "PRECO TOTAL",
              "MONTANTE", "VLR.LIQ.", "RECEITA", "VALOR LIQUIDO", "VALOR BRUTO",
              "VL. TOTAL"],
    # "CLIENTE PJ/MÉDICO" primeiro (MobileLink); "NOME" por último, porque é
    # genérico — mas é EXATAMENTE a coluna de cliente do relatório ADM, e foi a
    # ausência dela na cópia da web que gerou 24.890 vendas com cliente "ND".
    # "CLIENTE" solto está fora de propósito: casaria "Cód. Cliente SAP".
    "cliente": ["CLIENTE PJ/MÉDICO", "NOME CLIENTE", "RAZÃO SOCIAL", "RAZAO SOCIAL",
                "HOSPITAL", "ORGÃO", "ORGAO", "CONTRATANTE", "NOME 1",
                "EMISSOR DA ORDEM", "CLIENTE/FORNECEDOR", "DESTINATARIO",
                "DESTINATÁRIO", "NOME"],
    "uf": ["UF", "ESTADO", "UFCLIENTE", "UF CLIENTE", "UF NF", "ESTADO NF",
           "UF CRM/CNPJ", "REGIAO", "REGIÃO", "UF CRM"],
    "nf": ["NÚMERO NF", "NUMERO NF", "NF", "NOTA FISCAL", "DOC", "Nº DO DOCUMENTO",
           "DOCUMENTO", "NUMERO DO DOCUMENTO", "FATURA", "Nº FATURA"],
    "serie": ["SÉRIE", "SERIE", "SÉRIE NF", "SERIE NF", "NF SERIE"],
    "item_cod": ["CÓD. ITEM ERP", "COD. ITEM ERP", "COD ITEM", "CODIGO ITEM",
                 "CÓDIGO ITEM", "ITEM CÓDIGO", "ITEM CODIGO", "EAN"],
    "obs": ["OBSERVAÇÃO", "OBSERVACAO", "OBS", "HISTÓRICO", "HISTORICO",
            "COMPLEMENTO", "DADOS ADICIONAIS", "INFORMAÇÕES", "INFORMACOES",
            "INFO", "OBS DA NOTA"],
}


def parece_planilha_de_contratos(df) -> bool:
    """Diz se a planilha é de CONTRATOS, não de vendas.

    Existe porque a importação de vendas varre TODOS os arquivos da pasta
    Onco+, e a planilha de contratos mora na mesma pasta. Ela tem colunas com
    nome parecido o suficiente para passar por planilha de venda:

        pista de venda        casa com (na planilha de contratos)
        "DATA"            ->  "DATA DO CONTRATO"    (data do contrato, não da NF)
        "VALOR"           ->  "VALOR UNT"           (unitário, não total)
        "FATURA"          ->  "FATURADO"            (!!) por substring
        "DESCRIÇÃO"       ->  "DESCRIÇÃO"
        "LABORATÓRIO"     ->  "LABORATÓRIO"
        "QTD"             ->  "QTD"

    Com produto, laboratório, quantidade e valor encontrados, ela passava na
    checagem de colunas obrigatórias e era gravada como venda. Medido em
    04/08/2026: 40.099 linhas de contrato na tabela `vendas`, todas com
    cliente "ND", `numero_nf` recebendo o valor de FATURADO (51, 8, 2...) e
    datas voltando a 2016. Inflava todo total e todo relatório.

    A distinção é sólida: planilha de venda SEMPRE tem coluna de nota fiscal;
    a de contratos nunca tem, e tem em troca vigência, saldo e faturado.
    """
    if df is None or len(getattr(df, "columns", [])) == 0:
        return False
    cols = {str(c).upper().strip() for c in df.columns}

    # Marcadores que só existem em planilha de contrato.
    marcadores = {"VIGÊNCIA", "VIGENCIA", "SALDO", "DESCONTO CAP", "PRINCIPIO ATIVO",
                  "PRINCÍPIO ATIVO", "TAXA DE CONVERSÃO", "TAXA DE CONVERSAO",
                  "UNIDADE DE TRATAMENTO", "VALIDADE EXIGIDA", "PRAZO DE ENTREGA"}
    achados = len(cols & marcadores)

    # Coluna de nota fiscal de verdade. "FATURADO" NÃO conta — é justamente a
    # armadilha que fazia a planilha de contrato passar por venda.
    tem_nf = any(
        ("NF" in c.split() or c.startswith("NF") or "NOTA FISCAL" in c
         or "NÚMERO NF" in c or "NUMERO NF" in c)
        for c in cols)

    return achados >= 2 and not tem_nf


def detectar_colunas_vendas(df):
    """Mapeia as colunas de uma planilha de vendas. Devolve dict campo -> coluna.

    Valor None significa "não encontrada no arquivo". Use as chaves de
    PISTAS_COLUNAS_VENDAS: data, produto, laboratorio, quantidade, valor,
    cliente, uf, nf, serie, item_cod, obs.
    """
    return {campo: encontrar_coluna(df, pistas)
            for campo, pistas in PISTAS_COLUNAS_VENDAS.items()}


def parse_coluna_data_planilha(serie_bruta):
    """Converte a coluna de data de uma planilha de vendas em datetime.

    Recebe a coluna COMO LIDA DO ARQUIVO (antes de qualquer conversão) e
    devolve uma Series datetime.

    Por que existe: as duas cópias da importação faziam isto na mão, e a da web
    fazia errado. O padrão quebrado era:

        col = col.astype(str).str.strip()
        col = pd.to_datetime(col, format="%d/%m/%Y", errors="coerce")
        if col.isna().all():
            col = pd.to_datetime(col, errors="coerce")   # <- col já é toda NaT

        O segundo `to_datetime` opera na coluna JÁ SOBRESCRITA por NaT: os
        valores originais foram perdidos na linha anterior, então o fallback
        não tem como funcionar. Para o relatório ADM (data como datetime, que
        virou "2024-01-02 00:00:00") o resultado era data nula em 100% das
        linhas.

    Aqui delega para `parse_series_datetime_robust`, que já cobre DD/MM/AAAA,
    ISO, serial do Excel e datetime nativo — e tem teste.
    """
    return parse_series_datetime_robust(serie_bruta)


def encontrar_coluna(df, pistas):
    """Localiza coluna no DataFrame por lista de pistas (nomes possíveis)."""
    colunas_df = [str(c).upper() for c in df.columns]
    for pista in pistas:
        pista_up = pista.upper()
        if pista_up in colunas_df:
            return df.columns[colunas_df.index(pista_up)]
        for col_real in df.columns:
            if pista_up in str(col_real).upper():
                return col_real
    return None


def detectar_separador(caminho):
    """Detecta separador e encoding de arquivo CSV."""
    encodings = ['utf-8-sig', 'latin1', 'cp1252']
    for enc in encodings:
        try:
            with open(caminho, 'r', encoding=enc) as f:
                line = f.readline()
                if ';' in line:
                    return ';', enc
                if ',' in line:
                    return ',', enc
        except (OSError, UnicodeDecodeError):
            continue
    return ';', 'utf-8-sig'


def chave_agressiva(valor):
    """Extrai apenas dígitos para comparação de chaves."""
    if pd.isna(valor):
        return ""
    s = str(valor).upper().strip()
    s = re.sub(r'[^0-9]', '', s)
    return s.lstrip('0')


def chave_agressiva_vectorized(series):
    """Versão vetorizada de chave_agressiva."""
    if series.empty:
        return series
    return series.astype(str).str.upper().str.replace(r'[^0-9]', '', regex=True).str.lstrip('0')


#: Sufixos que o pessoal anexa ao número do contrato sem mudar o contrato.
#
# "R" é renovação: 02/2025 e 02/2025 R são o mesmo instrumento, e o número
# aparece das duas formas conforme quem digitou. Fora daqui de propósito:
# "RR", "TROCA" e "ADITIVO", que mudam o vínculo e precisam de regra de
# negócio antes de virar equivalência automática.
# O lookbehind impede que "RR" perca um R e vire "R": são coisas diferentes, e
# "RR" fica intacto justamente para não ser tratado como renovação simples.
_SUFIXO_RENOVACAO = re.compile(r"(?<!R)\s*R\.?\s*$")
_LIXO_FINAL = re.compile(r"[\s.\-]+$")
_ZEROS_INICIAIS = re.compile(r"\b0+(\d)")


def normalizar_num_contrato(valor) -> str:
    """Forma canônica do número do contrato, para cruzar bases diferentes.

    O mesmo contrato aparece como `02/2025`, `02/2025 R`, `02/2025 R.` e
    `0078/2024` conforme a planilha. Sem uniformizar, reserva e venda ficam
    órfãs de um contrato que existe — eram 947 e 1.010 casos.

    Conservadora por escolha: normaliza grafia, não interpreta vínculo. Um
    "1 ADITIVO 429/2025" continua diferente de "429/2025", porque afirmar que
    são o mesmo contrato é decisão de negócio, não de formatação.
    """
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    s = str(valor).upper().strip()
    if not s or s in ("NAN", "NONE", "NAT"):
        return ""
    s = s.replace("CONTRATO", "").replace("CT ", " ").strip()
    s = _LIXO_FINAL.sub("", s)
    s = _SUFIXO_RENOVACAO.sub("", s)
    s = _LIXO_FINAL.sub("", s)
    s = _ZEROS_INICIAIS.sub(r"\1", s)      # 0078/2024 → 78/2024
    return re.sub(r"\s+", " ", s).strip()


def normalizar_num_contrato_vectorized(series: pd.Series) -> pd.Series:
    """Versão vetorizada — mesma regra, aplicada a uma coluna inteira."""
    if series is None or len(series) == 0:
        return series
    s = series.fillna("").astype(str).str.upper().str.strip()
    s = s.replace({"NAN": "", "NONE": "", "NAT": ""})
    s = s.str.replace("CONTRATO", "", regex=False).str.replace("CT ", " ", regex=False).str.strip()
    s = s.str.replace(r"[\s.\-]+$", "", regex=True)
    s = s.str.replace(r"(?<!R)\s*R\.?\s*$", "", regex=True)
    s = s.str.replace(r"[\s.\-]+$", "", regex=True)
    s = s.str.replace(r"\b0+(\d)", r"\1", regex=True)
    return s.str.replace(r"\s+", " ", regex=True).str.strip()


def _chave_cliente(series: pd.Series, tamanho: int = 24) -> pd.Series:
    """Nome de cliente reduzido a letras e dígitos, truncado.

    O mesmo órgão vem escrito de formas diferentes em cada planilha
    ("SECR. DE SAÚDE" / "SECRETARIA DE SAUDE"); cortar em 24 caracteres e
    remover pontuação absorve a maior parte dessa variação sem juntar órgãos
    de nomes realmente distintos.
    """
    return (series.fillna("").astype(str).str.upper()
                  .str.replace(r"[^A-Z0-9]", "", regex=True).str[:tamanho])


#: Níveis de casamento contrato↔venda, do mais específico ao mais frouxo.
#
# A UF nunca sai da chave. Um nível só com o número já existiu aqui: rendia
# 141 vendas a mais, e **todas as 141 apontavam para um contrato de outra UF**
# — venda do Rio caindo em contrato de Minas. Ganho de 0,6% de cobertura em
# troca de 141 atribuições erradas não é troca boa.
NIVEIS_CHAVE_CONTRATO = (("num", "uf", "cli"), ("num", "uf"))


def chave_contrato_cascata(df_alvo, df_contratos, *, col_num, col_uf, col_cliente,
                           col_c_num="contrato", col_c_uf="uf_cliente",
                           col_c_cliente="orgao", col_c_id="cnpj") -> pd.Series:
    """Liga cada linha de `df_alvo` a um contrato, sem chutar quando há dúvida.

    O número do contrato **não é único no país**: cada órgão numera do seu
    jeito, então "01/2023" existe em São Paulo, em Recife e em dois consórcios
    ao mesmo tempo. Cruzar só por número atribui a venda de um ao contrato do
    outro — na base atual isso alcança 46% das linhas de contrato e 3 milhões
    de unidades vendidas.

    A saída é uma cascata: tenta número+UF+cliente, depois número+UF, por fim
    número puro — e **só aceita o nível se aquela chave apontar para um único
    órgão**. Quando nem o nível mais frouxo desempata, devolve "" em vez de
    escolher um: consumo médio errado é pior do que consumo médio ausente.

    Devolve uma Série de chaves canônicas, alinhada a `df_alvo`, pronta para
    servir de `on=` num merge com `chave_contrato_canonica(df_contratos)`.
    """
    ref = pd.DataFrame({
        "num": normalizar_num_contrato_vectorized(df_contratos[col_c_num]),
        "uf": normalizar_uf_vectorized(df_contratos[col_c_uf]),
        "cli": _chave_cliente(df_contratos[col_c_cliente]),
        "_id": df_contratos[col_c_id].fillna("").astype(str),
    })
    alvo = pd.DataFrame({
        "num": normalizar_num_contrato_vectorized(df_alvo[col_num]),
        "uf": normalizar_uf_vectorized(df_alvo[col_uf]),
        "cli": _chave_cliente(df_alvo[col_cliente]),
    }, index=df_alvo.index)

    ref["_canon"] = ref["num"] + "|" + ref["uf"] + "|" + ref["cli"]
    saida = pd.Series("", index=df_alvo.index, dtype=object)

    for cols in NIVEIS_CHAVE_CONTRATO:
        pendentes = saida == ""
        if not pendentes.any():
            break
        g = ref.groupby(list(cols)).agg(orgaos=("_id", "nunique"), canon=("_canon", "first"))
        unicos = g[g["orgaos"] == 1]["canon"]
        if unicos.empty:
            continue
        chave = alvo.loc[pendentes, list(cols)]
        idx = pd.MultiIndex.from_frame(chave) if len(cols) > 1 else pd.Index(chave[cols[0]])
        saida.loc[pendentes] = idx.map(unicos).fillna("")

    return saida


def chave_contrato_canonica(df_contratos, col_num="contrato", col_uf="uf_cliente",
                            col_cliente="orgao") -> pd.Series:
    """Chave canônica de cada linha de contrato — o outro lado do merge."""
    return (normalizar_num_contrato_vectorized(df_contratos[col_num]) + "|"
            + normalizar_uf_vectorized(df_contratos[col_uf]) + "|"
            + _chave_cliente(df_contratos[col_cliente]))


def normalizar_empenho_ne(valor):
    """
    Extrai o núcleo do empenho no padrão oficial 20XXNEnnnn (independente de
    sufixos/prefixos anexados no campo — ex: reservas trazem "2026NE388 SC CT
    148/26 P2 18MG" e vendas trazem "EMPENHO: 2026NE00388 AF..."). Zeros à
    esquerda do número sequencial são removidos para que "2026NE00388" e
    "2026NE388" sejam reconhecidos como o mesmo empenho.

    Retorna "" quando o valor não contém o padrão NE (empenhos com outra
    numeração — AF, AFM, judiciais etc. — usam normalizar_alfanum).
    """
    if pd.isna(valor):
        return ""
    m = re.search(r'(20\d{2})\s*NE\s*0*(\d+)', str(valor).upper())
    if not m:
        return ""
    return f"{m.group(1)}NE{m.group(2)}"


def normalizar_empenho_ne_vectorized(series):
    """Versão vetorizada de normalizar_empenho_ne."""
    if series.empty:
        return series
    extraido = series.astype(str).str.upper().str.extract(r'(20\d{2})\s*NE\s*0*(\d+)')
    valido = extraido[0].notna() & extraido[1].notna()
    resultado = pd.Series("", index=series.index, dtype=object)
    resultado.loc[valido] = extraido.loc[valido, 0] + "NE" + extraido.loc[valido, 1]
    return resultado


def normalizar_alfanum(valor):
    """Remove tudo que não for letra/dígito — chave bruta para comparar
    empenhos fora do padrão NE (AF, AFM, numeração judicial etc.)."""
    if pd.isna(valor):
        return ""
    return re.sub(r'[^0-9A-Z]', '', str(valor).upper())


def normalizar_alfanum_vectorized(series):
    """Versão vetorizada de normalizar_alfanum."""
    if series.empty:
        return series
    return series.astype(str).str.upper().str.replace(r'[^0-9A-Z]', '', regex=True)


def normalizar_uf(valor):
    """Normaliza sigla de UF."""
    if pd.isna(valor):
        return "ND"
    return str(valor).upper().strip()


def to_float(v):
    """Converte valor para float (suporta formato BR)."""
    s = str(v).strip()
    if not s or s.lower() == "nan":
        return 0.0
    try:
        s = s.replace("R$", "").replace(" ", "").replace("\xa0", "")
        if "," in s and "." in s:
            last_comma = s.rfind(",")
            last_dot = s.rfind(".")
            if last_comma > last_dot:
                s = s.replace(".", "").replace(",", ".")
            else:
                s = s.replace(",", "")
        elif "," in s:
            s = s.replace(".", "").replace(",", ".")
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def to_float_qtd(v):
    """Converte quantidade para float."""
    s = str(v).strip()
    if not s or s.lower() == "nan":
        return 0.0
    try:
        s = s.replace(".", "").replace(",", ".")
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def parse_datetime_robust(valor):
    """Converte valor para datetime, tentando vários formatos (DD/MM/YYYY, YYYY-MM-DD, Excel serial, etc)."""
    if pd.isna(valor) or str(valor).strip() in ["", "nan", "NaT"]:
        return pd.NaT
    if isinstance(valor, (pd.Timestamp, datetime)):
        return pd.Timestamp(valor)
    s_val = str(valor).strip()
    if " " in s_val:
        s_val = s_val.split(" ")[0]
    for fmt in ["%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"]:
        try:
            return datetime.strptime(s_val[:10], fmt)
        except (ValueError, TypeError):
            continue
    try:
        return pd.to_datetime(valor, dayfirst=True)
    except (ValueError, TypeError):
        pass
    try:
        return datetime(1899, 12, 30) + timedelta(days=float(s_val))
    except (ValueError, TypeError):
        pass
    return pd.NaT


def parse_series_datetime_robust(series):
    """Converte uma Series para datetime com a mesma semântica de
    `parse_datetime_robust`, mas sem pagar uma chamada Python por linha.

    OTIMIZAÇÃO (30/07/2026) — antes isto era `series.apply(parse_datetime_robust)`,
    ou seja ~66 mil chamadas de função Python, cada uma tentando até 4
    `strptime` em sequência. É o caminho quente de `recalcular_reservas()` e da
    importação de vendas.

    Estratégia: tenta primeiro os formatos exatos DE FORMA VETORIZADA (o C do
    pandas resolve a coluna inteira de uma vez) e só cai no `.apply()` para as
    linhas que NENHUM formato vetorizado conseguiu resolver — na prática um
    punhado de células com serial do Excel ou lixo de digitação.

    O resultado é idêntico ao da versão anterior; o que muda é só o custo.
    """
    if series is None or len(series) == 0:
        return series

    # Já é datetime? Nada a fazer.
    if pd.api.types.is_datetime64_any_dtype(series):
        return series

    # Mesma normalização de `parse_datetime_robust`: descarta a parte de hora
    # ("2026-07-30 14:22" -> "2026-07-30") e trata vazios como NaT.
    s = series.astype("string")
    s = s.str.strip()
    s = s.str.split(" ").str[0]
    s = s.mask(s.isin(["", "nan", "NaN", "NaT", "None", "<NA>"]))

    resultado = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")

    # Passo 1 — formatos exatos, vetorizados, na ordem original da função
    # escalar (DD/MM/YYYY primeiro: a base é brasileira).
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
        pendentes = resultado.isna() & s.notna()
        if not pendentes.any():
            break
        convertido = pd.to_datetime(
            s[pendentes].str.slice(0, 10), format=fmt, errors="coerce"
        )
        resultado.loc[pendentes] = convertido

    # Passo 2 — o resto (serial do Excel, formatos exóticos, objetos datetime
    # embutidos) vai pela função escalar original, que já cobre todos os casos.
    pendentes = resultado.isna() & series.notna()
    if pendentes.any():
        resultado.loc[pendentes] = series[pendentes].apply(parse_datetime_robust)

    return resultado


def formatar_data_iso(valor):
    """Formata valor para data ISO (YYYY-MM-DD)."""
    if pd.isna(valor) or str(valor).strip() in ["", "nan", "NaT"]:
        return None
    try:
        if isinstance(valor, (pd.Timestamp, datetime)):
            return valor.strftime("%Y-%m-%d")
        s_val = str(valor).strip()
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s_val) or re.match(r"^\d{4}-\d{2}-\d{2}\b", s_val):
            dt = pd.to_datetime(s_val[:10], errors="coerce", format="%Y-%m-%d")
        else:
            dt = pd.to_datetime(valor, errors="coerce", dayfirst=True)
        if pd.isna(dt):
            return None
        return dt.strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return None


def formatar_data_robusta(valor):
    """Formata data para DD/MM/YYYY. Prioriza interpretação brasileira (dia/mês/ano)."""
    if pd.isna(valor) or str(valor).strip() in ["", "nan", "NaT"]:
        return ""

    s_val = str(valor).strip()
    if " " in s_val:
        s_val = s_val.split(" ")[0]

    if isinstance(valor, (pd.Timestamp, datetime)):
        return valor.strftime("%d/%m/%Y")

    # 1) Já está em DD/MM/YYYY válido → preserva exatamente (evita alteração de datas corretas da planilha)
    if re.match(r"^\d{1,2}/\d{1,2}/\d{4}$", s_val):
        try:
            datetime.strptime(s_val, "%d/%m/%Y")
            return s_val  # retorna o valor original, sem reformatar
        except (ValueError, TypeError):
            pass

    # 2) Formatos ISO primeiro (evita inversão mês/dia em strings YYYY-MM-DD com dayfirst=True)
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s_val[:10], fmt).strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            pass
    if "T" in s_val:
        try:
            return datetime.strptime(s_val.split("T")[0], "%Y-%m-%d").strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            pass

    # 3) dayfirst=True (padrão brasileiro)
    try:
        dt = pd.to_datetime(s_val, errors="raise", dayfirst=True)
        if pd.notna(dt):
            return dt.strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        pass

    # 4) Serial Excel (número de dias desde 1899-12-30)
    # Excel trata 1900 como bissexto (bug) — ajuste para serial >= 61 evita deslocamento de 1 dia
    try:
        days = int(float(s_val))
        if days >= 61:
            days -= 1
        return (datetime(1899, 12, 30) + timedelta(days=days)).strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        pass

    return s_val


def formatar_real(valor):
    """Formata valor para R$ 1.821,67 (padrão pt-BR)."""
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    try:
        if str(valor).strip() in ("", "nan", "None", "—", "-"):
            return ""
        v = parse_brl(valor)
        if pd.isna(v):
            return ""
        return fmt_brl(v)
    except (ValueError, TypeError):
        return str(valor)


def parse_brl(valor):
    """
    Converte qualquer representação numérica para float.
    Suporta:
      "R$ 1.821,67"  → 1821.67   (pt-BR formatado)
      "1821.6666667" → 1821.67   (float Python)
      "1.821,67"     → 1821.67   (pt-BR sem símbolo)
      ""  / None     → 0.0
    Não remove pontos de strings sem vírgula (float Python).
    """
    if valor is None:
        return 0.0
    s = str(valor).replace("R$", "").replace(" ", "").strip()
    if s in ("", "nan", "None", "—", "-"):
        return 0.0
    try:
        if "," in s:
            # pt-BR: vírgula é decimal, pontos são milhar
            s = s.replace(".", "").replace(",", ".")
        # Se não tem vírgula: float Python ou inteiro — parse direto
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def fmt_brl(valor):
    """Formata número como 'R$ 1.821,67' (pt-BR)."""
    try:
        v = valor if isinstance(valor, (int, float)) else parse_brl(valor)
        if pd.isna(v):
            return "—"
        return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (ValueError, TypeError):
        return "—"


def fmt_qty(valor, decimais=None):
    """
    Formata quantidade numérica em pt-BR.
      inteiro ou sem decimais → "1.821"
      com decimais → "1.821,67"
    """
    try:
        v = valor if isinstance(valor, (int, float)) else parse_brl(valor)
        if pd.isna(v):
            return "—"
        if decimais is None:
            decimais = 0 if v == int(v) else 2
        return f"{v:,.{decimais}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (ValueError, TypeError):
        return "—"


def fmt_pct(valor, decimais=1):
    """Formata percentual em pt-BR: '12,5%'."""
    try:
        v = valor if isinstance(valor, (int, float)) else float(str(valor).replace("%", "").replace(",", ".").strip())
        if pd.isna(v):
            return "—"
        return f"{v:,.{decimais}f}%".replace(",", "X").replace(".", ",").replace("X", ".")
    except (ValueError, TypeError):
        return "—"


def detectar_tipo_coluna(nome_col):
    """
    Detecta tipo semântico de uma coluna pelo nome.
    Retorna: 'brl' | 'qty' | 'date' | 'pct' | 'text'
    """
    c = str(nome_col).upper()
    # Remove acentos para comparação
    for a, b in [("Ã","A"),("Á","A"),("À","A"),("Â","A"),("É","E"),("Ê","E"),
                 ("Í","I"),("Ó","O"),("Ô","O"),("Õ","O"),("Ú","U"),("Ç","C")]:
        c = c.replace(a, b)
    if any(k in c for k in ("VALOR","TOTAL","SALDO","FATURADO","ESTIMADO","VOLUME","RECEITA","PRECO")) \
       and not any(k in c for k in ("QTD","QTDE")):
        return "brl"
    if any(k in c for k in ("QTD","QTDE","QUANTIDADE","UNID","DOSES","PACIENTES","REGISTROS","SALDO")):
        return "qty"
    if any(k in c for k in ("DATA","DT_","DATE","EMISSAO","VENCIMENTO","VIGENCIA","CRIACAO","COMPRA","ULTIMA")):
        return "date"
    if any(k in c for k in ("PERCENT","CRESC","TAXA","CONV")):
        return "pct"
    return "text"


def gerar_chaves_comparacao(valor):
    """Gera set de chaves para comparação de empenhos/contratos."""
    if pd.isna(valor):
        return set()
    s_raw = str(valor).upper().strip()
    if s_raw == "":
        return set()
    keys = set()
    match_ano = re.search(r'(\d+)[/\-](\d{4})', s_raw)
    if match_ano:
        num, ano = match_ano.group(1), match_ano.group(2)
        keys.add(f"{ano}{int(num)}")
    s_full = re.sub(r'[^0-9]', '', s_raw).lstrip('0')
    if s_full:
        keys.add(s_full)
    match = re.search(r'(?:20\d{2})?(?:NE|EMPENHO|NED|AFM)?[\s\-\.]*0*(\d+)', s_raw)
    if match:
        serial = match.group(1).lstrip('0')
        if serial:
            keys.add(serial)
    return keys


def buscar_padrao_ne(texto):
    """Busca padrão de empenho (20XXNE...) em texto."""
    if not texto:
        return None
    texto = str(texto).upper()
    texto = texto.replace("\u00A0", " ")
    texto = re.sub(r'\bN\s*\.?\s*E\s*\.?\b', 'NE', texto)
    texto = re.sub(r'\s+', ' ', texto).strip()

    m_gold = re.search(r'\b(20\d{2})\s*NE\s*0*(\d+)\b', texto)
    if m_gold:
        return f"{m_gold.group(1)}NE{m_gold.group(2)}"

    m_silver_year = re.search(r'(?:EMPENHO|NE|NED|AFM)\s*[:\-\.]?\s*(\d+)\s*[\/\-]\s*(\d{4})', texto)
    if m_silver_year:
        return f"NE {m_silver_year.group(1)}/{m_silver_year.group(2)}"

    m_ne_year_loose = re.search(r'\bNE\b.*?\b(\d+)\s*/\s*(20\d{2})\b', texto)
    if m_ne_year_loose:
        return f"NE {m_ne_year_loose.group(1)}/{m_ne_year_loose.group(2)}"

    m_silver = re.search(r'(?:EMPENHO|NE|NED|AFM)\s*[:\-\.]?\s*(\d{4,})\b', texto)
    if m_silver:
        num = m_silver.group(1)
        if not num.startswith("20") or len(num) > 4:
            return f"NE {num}"
    m_of = re.search(r'OF[\s\./]*(\d+(?:/\d{4})?)', texto)
    if m_of:
        return f"OF {m_of.group(1)}"
    return None


def normalizar_nome_produto(s):
    """Normaliza nome de produto para agrupamento."""
    if pd.isna(s):
        return ""
    s = str(s).upper().strip()
    s = s.replace("C/", " ")
    s = re.sub(r'\bCPR\b', 'COMP', s)
    s = re.sub(r'\bCOMPR\b', 'COMP', s)
    s = re.sub(r'\bREC\b', 'REV', s)
    s = re.sub(r'\bREVESTIDO\b', 'REV', s)
    s = re.sub(r'(\d)\s*(MG|G|ML|MCG)\b', r'\1 \2', s)
    s = re.sub(r'[^A-Z0-9\s]', '', s)
    return re.sub(r'\s+', ' ', s).strip()


# ── Funções vetorizadas (originalmente em parsers_service.DataParser) ──

def to_float_vectorized(series: pd.Series) -> pd.Series:
    """Converte uma série de strings para float de forma eficiente (vetorizado)."""
    if series is None or len(series) == 0:
        return pd.Series(0.0, index=series.index if series is not None else [])
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float).fillna(0.0)
    s = series.astype(str).str.strip().str.replace(r'R\$|\s|\xa0', '', regex=True)
    s = s.str.replace(r'\.(?=.*,)', '', regex=True)
    s = s.str.replace(r',(?=.*\.)', '', regex=True)
    s = s.str.replace(',', '.', regex=False)
    return pd.to_numeric(s, errors='coerce').fillna(0.0)


def to_float_qtd_vectorized(series: pd.Series) -> pd.Series:
    """Converte quantidade (formato mais simples: ponto como decimal)."""
    if series is None or len(series) == 0:
        return pd.Series(0.0, index=series.index if series is not None else [])
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float).fillna(0.0)
    s = series.astype(str).str.strip().str.replace('.', '').str.replace(',', '.')
    return pd.to_numeric(s, errors='coerce').fillna(0.0)


def normalizar_uf_vectorized(series: pd.Series) -> pd.Series:
    """Normaliza UF para uma série inteira."""
    s = series.fillna("ND").astype(str).str.upper().str.strip()
    s = s.replace("", "ND").replace("NAN", "ND").replace("NONE", "ND")
    return s


# ── Identidade de uma venda ─────────────────────────────────────────────────
#
# Campos que definem se duas linhas são A MESMA venda. A ordem importa: mudar
# a lista ou a ordem muda todos os hashes e cega a deduplicação contra tudo o
# que já está gravado.
#
# São os campos JÁ NORMALIZADOS (os que vão para o banco), não os nomes de
# coluna da planilha de origem — que variam de arquivo para arquivo. É isso que
# permite que a importação pela tela e a importação pela pasta cheguem ao mesmo
# hash para a mesma venda.
# VALOR_TOTAL e UF entraram depois de um erro concreto: sem eles, duas linhas
# de URSACOL de R$ 64,80 e R$ 65,10 — preços diferentes — colidiam no mesmo
# hash e uma era descartada como duplicata. O caso aparece onde o número da NF
# vem zerado e o cliente vem "ND": sem NF, sobra pouco para distinguir, e todo
# campo que resta precisa entrar na conta.
CAMPOS_HASH_VENDA = ("DATA_EMISSAO", "PRODUTO", "LABORATORIO", "CLIENTE",
                     "QUANTIDADE", "VALOR_TOTAL", "UF", "NUMERO_NF", "SERIE_NF")


def compactar_texto(df: pd.DataFrame, limite_repeticao: float = 0.5) -> pd.DataFrame:
    """Converte colunas de texto repetitivo para `category`, no lugar.

    Numa base de contratos, `laboratorio`, `orgao`, `uf_cliente` e afins repetem
    os mesmos poucos valores em dezenas de milhares de linhas. Guardados como
    string, cada linha carrega o texto inteiro; como `category`, o pandas guarda
    o texto uma vez e um inteiro por linha.

    Medido nas tabelas reais: contratos 61,5 → 12,1 MB, vendas 76,4 → 23,9 MB,
    reservas 32,8 → 5,9 MB.

    Cuidado ao usar: coluna `category` recusa valor novo em atribuição e recusa
    `fillna("")` se "" não estiver nas categorias. Por isso todo caminho de
    saída passa por `descompactar_texto` antes de serializar.
    """
    if df is None or df.empty:
        return df
    total = len(df)
    for col in df.columns:
        if df[col].dtype != object:
            continue
        try:
            if df[col].nunique(dropna=False) / total < limite_repeticao:
                df[col] = df[col].astype("category")
        except (TypeError, ValueError):
            continue          # coluna com tipos mistos não vira category
    return df


def descompactar_texto(df: pd.DataFrame) -> pd.DataFrame:
    """Desfaz `compactar_texto` numa cópia — para serializar ou editar.

    Sem isto, `fillna("")` numa coluna `category` levanta TypeError quando ""
    não é uma das categorias, que é o caso normal.
    """
    if df is None or df.empty:
        return df
    cats = [c for c in df.columns if str(df[c].dtype) == "category"]
    if not cats:
        return df
    saida = df.copy()
    for c in cats:
        saida[c] = saida[c].astype(object)
    return saida


def _texto_para_hash(col: pd.Series) -> pd.Series:
    """Reduz uma coluna à forma canônica usada no hash.

    Números precisam de cuidado: vindo do Excel a quantidade chega como float
    (`1.0`), vindo do SQLite como REAL (`1.0`), e digitada como texto vem `1`.
    Sem uniformizar, a mesma venda muda de hash conforme a origem do arquivo —
    que era exatamente o defeito que esta função existe para eliminar.
    """
    if pd.api.types.is_numeric_dtype(col):
        return (col.fillna(0).astype(float)
                   .map(lambda v: str(int(v)) if float(v).is_integer() else repr(float(v))))
    s = col.fillna("").astype(str).str.strip().str.upper()
    # '1.0' digitado como texto vira '1', igualando ao caminho numérico acima.
    return s.str.replace(r"^(-?\d+)\.0+$", r"\1", regex=True)


def canonizar_produto_para_hash(valor) -> str:
    """Forma canônica do nome do produto, só para efeito de HASH.

    NÃO altera o nome gravado no banco — a planilha de origem continua sendo a
    fonte do texto exibido. Isto serve exclusivamente para que a mesma venda,
    reportada por fontes diferentes, gere o mesmo hash.

    Por que é necessário (medido em 04/08/2026): as duas fontes de venda
    escrevem o mesmo produto com pontuação diferente.

        relatório ADM   ->  "ENTRESTO 100MG C  60 COMP"     (barra virou espaço)
        MobileLink      ->  "ENTRESTO 100MG C/ 60 COMP"     (barra mantida)
        ADM             ->  "VEGZELMA 25MG ML SOL DIF"
        MobileLink      ->  "VEGZELMA 25MG/ML SOL DIF"

    Nas 570 linhas que as duas fontes reportam em comum, produto era o ÚNICO
    campo divergente: data, laboratório, quantidade, valor, NF e série batiam
    todos. Sem canonizar, 340 dessas 570 geravam hash diferente e entravam
    duas vezes na base.

    A regra é deliberadamente simétrica — troca QUALQUER caractere não
    alfanumérico por espaço e colapsa. `normalizar_nome_produto` não serve
    aqui: ela remove o literal "C/" mas preserva o "C" solto, então
    "C/21 CAP" e "C  21 CAP" continuavam diferentes. E remover a pontuação sem
    pôr espaço no lugar juntaria "25MG/ML" em "25MGML", que também não bate
    com "25MG ML".

    Medido: reconhecimento entre as fontes sobe de 37% para 92%. As 177
    grafias que se fundem foram conferidas uma a uma — todas são o mesmo
    produto, nenhuma fusão indevida.

    ATENÇÃO: mudar esta função muda todo hash de venda. Se mexer, é
    obrigatório subir VERSAO_HASH_VENDA e rodar
    `DatabaseManager.recalcular_hashes_vendas(forcar=True)` na mesma migração.
    """
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    s = str(valor).upper().strip()
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# Versão da fórmula do hash. Serve para o banco saber que os hashes gravados
# ficaram obsoletos e precisam ser recalculados.
#
#   1 = fórmula original
#   2 = 04/08/2026: produto canonizado (ver canonizar_produto_para_hash) e
#       correção do recálculo, que cobria só 7 dos 9 campos.
VERSAO_HASH_VENDA = 2


def hash_venda(df: pd.DataFrame) -> pd.Series:
    """Hash de deduplicação para um DataFrame de vendas já normalizado.

    Fonte única da verdade: existiam três implementações diferentes disso no
    sistema — uma na rota web, duas no serviço — e elas produziam hashes
    incompatíveis para a mesma venda. Qualquer caminho de importação deve
    chamar esta função, e nenhum outro.

    ATENÇÃO: mudar esta função invalida todos os hashes já gravados. Se for
    mesmo necessário, é obrigatório recalcular a coluna `hash_registro` da
    tabela inteira na mesma migração — senão a deduplicação fica cega contra
    todo o histórico.
    """
    import hashlib

    if df.empty:
        return pd.Series(dtype=str)

    partes = None
    for campo in CAMPOS_HASH_VENDA:
        col = (df[campo] if campo in df.columns
               else pd.Series([""] * len(df), index=df.index))
        if campo == "PRODUTO":
            # Canoniza a pontuação do nome do produto: as duas fontes de venda
            # (ADM e MobileLink) escrevem o mesmo item de formas diferentes.
            # Ver canonizar_produto_para_hash para a medição.
            col = col.map(canonizar_produto_para_hash)
        col = _texto_para_hash(col)
        partes = col if partes is None else partes + "|" + col

    return partes.map(lambda s: hashlib.md5(s.encode("utf-8")).hexdigest())


def gerar_hash_vectorized(df: pd.DataFrame, col_nf=None, col_item_cod=None, col_serie=None,
                          col_prod=None, col_data=None, col_org=None, col_vlr=None) -> pd.Series:
    """OBSOLETO — use `hash_venda` sobre o DataFrame já normalizado.

    Mantida porque hashea as colunas CRUAS da planilha, com três formatos
    possíveis conforme quais colunas o arquivo tem. Duas planilhas da mesma
    venda com cabeçalhos diferentes geravam hashes diferentes.
    """
    import hashlib

    def _hash_row(row):
        if col_nf and col_item_cod and col_nf in df.columns and col_item_cod in df.columns:
            parts = [
                str(row.get(col_nf, "")),
                str(row.get(col_item_cod, "")),
                str(row.get(col_vlr, "")) if col_vlr else "0",
            ]
        elif col_nf and col_serie and col_nf in df.columns:
            parts = [
                str(row.get(col_nf, "")),
                str(row.get(col_serie, "")),
                str(row.get(col_prod, "")) if col_prod else "",
                str(row.get(col_vlr, "")) if col_vlr else "0",
            ]
        else:
            parts = [
                str(row.get(col_data, "")) if col_data else "",
                str(row.get(col_org,  "")) if col_org  else "",
                str(row.get(col_prod, "")) if col_prod else "",
                str(row.get(col_vlr,  "")) if col_vlr  else "0",
            ]
        chave = "|".join(p.strip().upper() for p in parts)
        return hashlib.md5(chave.encode("utf-8")).hexdigest()

    return df.apply(_hash_row, axis=1)


import re

# Limite de campo usado para extrair EMPENHO/MODALIDADE/CONTRATO da OBS DA NOTA.
#
# O texto normalmente separa os campos com " - " (ex.: "CONTRATO: 30/2023 -
# ENDERECO: ..."), mas parte dos lançamentos (sobretudo bloqueios/penhoras
# judiciais) omite o hífen e emenda o próximo rótulo direto no valor (ex.:
# "CONTRATO: 14280-04-2026 END RUA ANDRE PUENTE, 239..."). Sem tratar esse
# caso, o valor capturado "vazava" para dentro do endereço de entrega,
# quebrando qualquer comparação posterior (ex.: cruzamento com Reservas).
#
# A solução: parar a captura tanto em " - " quanto no início de qualquer
# rótulo conhecido que costuma vir em seguida — com ou sem hífen antes dele.
_ROTULOS_OBS = (
    r'ENDERECO|END\.|END|ENTREGA|ND\.|DADOS BANCARIOS|MODALIDADE|MOD|CONTRATO|EMPENHO|EMP|PROCESSO|'
    r'CEP|BAIRRO|PRA[CÇ]A DE PAGAMENTO|PACIENTE|ISENTO DE|NAO ACEITAREMOS|N[ÃA]O ACEITAREMOS'
)
# \s* (em vez de \s+) antes do rótulo: alguns lançamentos colam o próximo
# rótulo direto no valor sem NENHUM espaço nem hífen (ex.: "...0114604-
# 0ENDERECO:", "...4670-03-2024-ENDERECO:"). Exigir espaço obrigatório
# deixava esses escaparem e o valor seguia vazando para o endereço.
_LIMITE_CAMPO_OBS = rf'(?:\s+-\s+|\s*(?:{_ROTULOS_OBS})\b|$)'


def _limpar_valor_obs(valor):
    """Remove hífen/dois-pontos/espaço residual no fim do valor capturado —
    sobra do limite de campo quando o rótulo seguinte está colado sem espaço
    (ex.: "4670-03-2024-" antes de "ENDERECO:", sem hífen-espaço entre eles)."""
    return re.sub(r'[\s\-:.]+$', '', valor).strip()


def extrair_dados_obs(obs: str):
    """Extrai EMPENHO, MODALIDADE e CONTRATO de uma string de observacao de NF."""
    emp = ""
    mod = ""
    contrato = ""

    if obs and str(obs).strip() and str(obs).strip().upper() not in ("NAN", "NONE", ""):
        obs_upper = str(obs).upper()

        match_ne = re.search(r'(20\d{2}NE\d+)', obs_upper)
        if match_ne:
            emp = match_ne.group(1)
        else:
            match_emp = re.search(r'(?:EMPENHO|EMP):\s*(.*?)' + _LIMITE_CAMPO_OBS, obs_upper)
            if match_emp:
                emp = _limpar_valor_obs(match_emp.group(1))

        match_mod = re.search(r'(?:MODALIDADE|MOD):\s*(.*?)' + _LIMITE_CAMPO_OBS, obs_upper)
        if match_mod:
            mod = _limpar_valor_obs(match_mod.group(1))

        match_cont = re.search(r'CONTRATO:\s*(.*?)' + _LIMITE_CAMPO_OBS, obs_upper)
        if match_cont:
            contrato = _limpar_valor_obs(match_cont.group(1))

    return emp, mod, contrato


def extrair_dados_obs_vectorized(series: pd.Series) -> pd.DataFrame:
    """Aplica extrair_dados_obs a uma Series, retornando DataFrame com EMPENHO, MODALIDADE, CONTRATO.

    OTIMIZAÇÃO (30/07/2026) — a versão anterior fazia
    `.apply(lambda: pd.Series([...]))`, que é o pior padrão possível em pandas:
    além de uma chamada Python por linha, CONSTRUÍA UM OBJETO Series NOVO POR
    LINHA (66 mil Series descartáveis) só para o pandas depois colá-las de
    volta num DataFrame.

    Duas mudanças, ambas preservando o resultado exatamente:

    1. Roda `extrair_dados_obs` só sobre os valores DISTINTOS de observação.
       Observação de NF é texto altamente repetido (o mesmo empenho aparece em
       dezenas de itens da mesma nota), então o número de regex executadas cai
       na proporção da repetição.
    2. Monta o DataFrame de uma vez a partir de listas, em vez de concatenar
       Series linha a linha.
    """
    s = series.fillna("").astype(str)

    if len(s) == 0:
        return pd.DataFrame(columns=["EMPENHO", "MODALIDADE", "CONTRATO"], index=s.index)

    # Uma passada de regex por texto distinto, não por linha.
    cache = {valor: extrair_dados_obs(valor) for valor in s.unique()}

    emp, mod, con = [], [], []
    for valor in s:
        e, m, c = cache[valor]
        emp.append(e)
        mod.append(m)
        con.append(c)

    return pd.DataFrame(
        {"EMPENHO": emp, "MODALIDADE": mod, "CONTRATO": con},
        index=s.index,
    )


def limpar_dados_excel(df: pd.DataFrame) -> pd.DataFrame:
    """Remove linhas e colunas completamente vazias, strip em strings."""
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    for col in df.select_dtypes(include="object").columns:
        df[col] = df[col].astype(str).str.strip().replace({"nan": "", "None": "", "NaN": ""})
    return df


# -- Numero que o Excel transformou em data -----------------------------------
#
# Achado em 11/09/2026: 25 reservas tinham QTD gravada como '1900-01-05 00:00:00'.
# Nao e dado corrompido ao acaso — e uma celula NUMERICA que alguem formatou como
# Data na planilha de origem. O Excel guarda numero e formato separados: a
# quantidade 5 continua sendo 5, mas exibida (e lida pelo pandas) como o 5o dia
# da era do Excel. Com dtype=str vira a string acima e o valor some do sistema:
# nao soma, nao filtra, nao aparece — sem nenhum aviso. Uma delas valia
# R$ 794.604,80 (128 unidades).
#
# A volta e exata. O Excel conta dias desde 1899-12-31, com o bug historico do
# 1900-02-29 que nunca existiu: a partir de marco/1900 a base anda um dia para
# tras. Conferido nas 25 linhas contra VALOR TOTAL / VALOR UNIT: 25 de 25.
#
# So o ano 1900 e tratado — nenhuma data real de 1900 aparece numa coluna de
# quantidade ou valor, e o teto (366) cobre a faixa util.
_RX_SERIAL_EXCEL = re.compile(r"^1900-(\d{2})-(\d{2})(?:[ T]00:00:00(?:\.0+)?)?$")


def destravar_serial_excel(valor):
    """'1900-01-05 00:00:00' -> '5'. Devolve o valor intacto se nao for o caso."""
    texto = str(valor).strip()
    m = _RX_SERIAL_EXCEL.match(texto)
    if not m:
        return valor
    try:
        dia = _date(1900, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return valor
    base = _date(1899, 12, 31) if dia < _date(1900, 3, 1) else _date(1899, 12, 30)
    return str((dia - base).days)


#: Colunas onde um "1900-..." e sempre numero disfarcado, nunca data.
COLUNAS_NUMERICAS_RESERVA = ("QTD", "VALOR UNIT", "VALOR TOTAL", "QTDE", "QUANTIDADE")


def destravar_seriais_do_lote(df):
    """Desfaz a troca numero->data nas colunas numericas de um lote de reservas.

    Devolve (df, quantos_valores_corrigidos). Nao toca em coluna de data.
    """
    if df is None or getattr(df, "empty", True):
        return df, 0
    corrigidos = 0
    for col in df.columns:
        nome = str(col).strip().upper()
        if nome not in COLUNAS_NUMERICAS_RESERVA:
            continue
        antes = df[col].astype(str)
        depois = antes.map(destravar_serial_excel).astype(str)
        corrigidos += int((antes != depois).sum())
        df[col] = depois
    return df, corrigidos


# -- Deduplicacao de reservas (cache_reservas) --------------------------------

def _normalizar_nome_col_reserva(nome):
    """Normaliza nome de coluna (maiúsculas, sem acento) só para comparar
    contra COLUNAS_MUTAVEIS_RESERVA — não afeta o nome salvo no DataFrame."""
    s = str(nome).strip().upper()
    for a, b in [("Ã", "A"), ("Á", "A"), ("À", "A"), ("Â", "A"), ("É", "E"), ("Ê", "E"),
                 ("Í", "I"), ("Ó", "O"), ("Ô", "O"), ("Õ", "O"), ("Ú", "U"), ("Ç", "C")]:
        s = s.replace(a, b)
    return s


# Colunas ESTÁVEIS da Reserva — LISTA FECHADA definida pelo usuário em
# 01/07/2026, que substitui a abordagem anterior por "lista negra" de colunas
# mutáveis. Só estas colunas entram na identidade usada para reconhecer "é a
# mesma reserva de antes"; TODAS as demais (datas de qualquer etapa, status,
# responsável, pedido de compra, NF, QTD, valores, observação etc.) ficam de
# fora — o usuário confirmou que essas outras podem vir vazias e ser
# preenchidas/corrigidas depois, sem que isso signifique um item novo.
#
# Por que a lista negra anterior não bastava: mesmo depois de expandida (ver
# histórico abaixo), ela ainda tratava ~30 das 48 colunas como "identidade" —
# bastava UMA delas mudar (ex.: DATA PROGRAMAÇÃO preenchida, QTD reduzida por
# entrega parcial, VALOR UNIT ajustado) para o item "novo" não ser reconhecido
# como o mesmo de antes, perpetuando o excesso de reservas. A lista branca
# abaixo inverte a lógica: só 13 colunas contam.
#
# Validação: auditou-se estatisticamente cada uma das 13 colunas contra dados
# reais (8.062 âncoras EMPENHO+CONTRATO+PRODUTO com 2+ fotos). PEDIDO DE
# VENDA, CNPJ FATURAMENTO e UF CONTRATO mostraram variação (11,3% / 6,9% /
# 6,2%) que a princípio pareceria contradizer a regra de "não considerar
# campos preenchidos depois" — mas o usuário confirmou que isso reflete
# empenho parcial (o mesmo EMPENHO, atendido em mais de uma remessa, gera
# PEDIDO DE VENDA e CNPJ FATURAMENTO distintos por remessa) e que UF CONTRATO
# não pode mudar para o mesmo empenho de um órgão — ou seja, quando essas
# colunas diferem, são de fato reservas/remessas DIFERENTES, não duplicatas.
# Por isso as 13 permanecem todas na identidade, sem exceção.
COLUNAS_ESTAVEIS_RESERVA = {
    _normalizar_nome_col_reserva(c) for c in (
        "CD",
        "PEDIDO DE VENDA",
        "EMPENHO",
        "CONTRATO",
        "MODALIDADE",
        "CNPJ CONTRATO",
        "CLIENTE CONTRATO",
        "UF CONTRATO",
        "CNPJ FATURAMENTO",
        "CLIENTE FATURAMENTO",
        "UF FATURAMENTO",
        "PRODUTO",
        "INDUSTRIA",
    )
}

# ── Histórico (mantido só para referência — NÃO é mais usado por
# recalcular_reservas, que agora usa COLUNAS_ESTAVEIS_RESERVA como lista
# branca) ────────────────────────────────────────────────────────────────
# Colunas "mutáveis" da Reserva: o relatório do cliente as recalcula/atualiza a
# cada exportação mesmo quando a reserva em si (o item comprado) não mudou nada
# — contador de dias parado em reserva, status de tramitação interna, datas e
# números de etapas administrativas posteriores (NF, pedido de compra, MIGO,
# agendamento de entrega), responsável designado, observação livre.
#
# Lista levantada por auditoria estatística real (ver conversa de 01/07/2026):
# para cada "âncora" (EMPENHO+CONTRATO+PRODUTO+QTD) que aparece em 2+ fotos,
# medimos a % de vezes que cada coluna muda de valor entre fotos consecutivas
# da MESMA âncora. Colunas abaixo de ~1% de mudança residual (após a
# normalização cosmética já existente) foram mantidas como identidade; as
# demais — quase todas datas/números de etapas posteriores do processo,
# reatribuição de responsável, ou colunas de anotação de transição de status
# (DE/PARA, COLUNA1/COLUNA2) — entraram aqui:
COLUNAS_MUTAVEIS_RESERVA = {
    _normalizar_nome_col_reserva(c) for c in (
        "DIAS EM RESERVA",
        "STATUS FINANCEIRO",
        "STATUS COMPRAS",
        "STATUS CONTRATO",
        "STATUS PEDIDO DE COMPRA",
        "STATUS RECEBIDO NÃO FATURADO",
        "OBSERVAÇÃO",
        "DATA LIMITE  PARA ENTREGA",
        "DATA PREVISÃO DE AGENDAMENTO",
        "RESPONSAVEL FOLLOW UP",
        "DATA MIGO",
        "PARA",
        "RESPONSÁVEL CONTRATOS",
        "DE",
        "RESPONSÁVEL COMPRAS",
        "RESPONSAVEL FATURAMENTO",
        "COLUNA1",
        "COLUNA2",
    )
}


# Alias conhecidos de INDUSTRIA (mesma empresa, grafias diferentes entre
# importacoes) -- descobertos em 01/07/2026 auditando EMPENHO+CONTRATO+PRODUTO
# com 2+ grafias de INDUSTRIA para o MESMO produto (ou seja, nao e coincidencia
# de contrato com varios itens: e o mesmo item, so que a grafia do fabricante
# mudou de uma foto pra outra). Ex.: GSK/GLAXO (8 casos), ELI LILLY/LILLY (14),
# GILEAD/GILEAD SCIENCES (4), fusao Mylan+Upjohn=Viatris (2020), BeiGene
# renomeada para BeOne (2025), MEGALABBS (erro de digitacao de MEGALABS).
# NAO inclui pares onde a industria pode genuinamente ser outra (ex.:
# NOVARTIS/UNIAO QUIMICA, MOKSHA8/UCB -- podem refletir troca real de
# fabricante/distribuidor, nao erro de grafia) -- esses ficam de fora de
# proposito, para nao mesclar empresas que podem ser realmente diferentes.
_ALIASES_INDUSTRIA_RESERVA = {
    "GSK": "GLAXO",
    "GLAXOSMITHKLINE": "GLAXO",
    "LILLY": "ELI LILLY",
    "GILEAD": "GILEAD SCIENCES",
    "MYLAN BRASIL": "VIATRIS",
    "UPJOHN - VIATRIS": "VIATRIS",
    "BEIGENE": "BEONE",
    "MEGALABBS": "MEGALABS",
}


def _dobra_acentos_reserva(s):
    """Remove acentos (so para comparacao) -- resolve grafias como
    'UNIAO QUIMICA' vs 'UNI\u00c3O QU\u00cdMICA' ou 'ACHE' vs 'ACH\u00c9'."""
    for a, b in [("\u00c3", "A"), ("\u00c1", "A"), ("\u00c0", "A"), ("\u00c2", "A"), ("\u00c9", "E"), ("\u00ca", "E"),
                 ("\u00cd", "I"), ("\u00d3", "O"), ("\u00d4", "O"), ("\u00d5", "O"), ("\u00da", "U"), ("\u00c7", "C")]:
        s = s.replace(a, b)
    return s


def _normalizar_celula_reserva(coluna, valor):
    """
    Normaliza uma celula apenas para fins de COMPARACAO (nao altera o valor salvo).
    Remove ruido cosmetico que nao deveria gerar linhas "diferentes":
      - espacos duplos / caixa;
      - ponto final e espaco apos barra em empenhos (2026NE00918. == 2026NE00918);
      - formatacao numerica em colunas de quantidade/valor (1.0 == 1; "R$ 1.821,67" == 1821.67);
      - sufixo de UF/regiao colado no codigo do CD (2026NE00918 "12" == "12 - ES");
      - grafia do fabricante/industria (acento, sigla, S/A, fusoes/rebrands
        conhecidos -- ver _ALIASES_INDUSTRIA_RESERVA).
    """
    if valor is None or (isinstance(valor, float) and pd.isna(valor)):
        return ""
    s = re.sub(r"\s+", " ", str(valor).strip())
    if s.lower() in ("nan", "none", "nat", "\u2014"):
        return ""
    tipo = detectar_tipo_coluna(coluna)
    if tipo in ("brl", "qty"):
        try:
            return f"{round(parse_brl(s), 4)}"
        except (ValueError, TypeError):
            return s.upper()
    s = s.upper()
    col_norm = _normalizar_nome_col_reserva(coluna)
    if "EMPENHO" in col_norm:
        s = re.sub(r"\.+$", "", s).strip()
        s = re.sub(r"/\s+", "/", s)
        s = re.sub(r"\s+", " ", s)
    elif col_norm == "CD":
        # "12 - ES", "22 -RS" etc. -> so o numero (mesmo CD, sufixo de
        # UF/regiao anexado de forma inconsistente entre exportacoes)
        s = re.sub(r"\s*-\s*[A-Z]{2,}\s*$", "", s).strip()
    elif col_norm == "INDUSTRIA":
        s = _dobra_acentos_reserva(s)
        s = re.sub(r"\s*\b(S/A|S\.A\.?|LTDA\.?|LTD)\b\.?\s*$", "", s).strip()
        s = _ALIASES_INDUSTRIA_RESERVA.get(s, s)
    return s


def recalcular_reservas(df, col_data="DATA_REF_OUTLOOK", col_flag="RESERVA ATUAL"):
    """
    Recalcula a marcacao de reservas atuais e deduplica o cache_reservas.

    Recebe o DataFrame ja concatenado (historico + foto(s) recem-importada(s)).

    Regras (definidas com o usuario):
      1. RESERVA ATUAL = "SIM" apenas para as linhas da DATA_REF_OUTLOOK mais
         recente; todas as demais ficam "NAO".
      2. Duplicata = linha igual em TODAS as colunas da LISTA BRANCA
         COLUNAS_ESTAVEIS_RESERVA (ver comentario acima da constante; lista
         fechada definida pelo usuario em 01/07/2026: CD, PEDIDO DE VENDA,
         EMPENHO, CONTRATO, MODALIDADE, CNPJ CONTRATO, CLIENTE CONTRATO, UF
         CONTRATO, CNPJ FATURAMENTO, CLIENTE FATURAMENTO, UF FATURAMENTO,
         PRODUTO, INDUSTRIA) \u2014 TODAS as demais colunas (datas de qualquer
         etapa, status, responsavel, QTD, valores, pedido de compra, NF,
         observacao etc.) ficam FORA da identidade, mesmo que estivessem
         vazias antes e sejam preenchidas/corrigidas depois. Substituiu a
         abordagem anterior de lista negra (COLUNAS_MUTAVEIS_RESERVA), que
         ainda deixava ~30 colunas na identidade e nao colapsava o suficiente.
         (Normalizacao cosmetica: empenho, qtd, valor, espacos.)
      3. Colapso por identidade: quando a MESMA identidade (lista branca)
         aparece em varias datas, mantem-se apenas a ocorrencia MAIS
         RECENTE; todas as ocorrencias mais antigas dessa mesma identidade sao
         removidas -- foram "substituidas" por ela, ainda que nao seja a foto
         mais recente do lote inteiro (RESERVA ATUAL='SIM' continua sendo so
         da data mais recente global, calculada em (1) antes deste passo).

         IMPORTANTE (bug corrigido em 01/07/2026): a versao anterior so
         comparava contra a identidade da foto MAIS RECENTE do lote inteiro.
         Isso funciona bem para importacao diaria incremental (cada dia
         supera o dia anterior em cascata), mas falha catastroficamente numa
         reimportacao em bloco de muitos meses de historico de uma vez: um
         item que ficou identico por 100 dias e so mudou nos ultimos 20 dias
         gerava 100 linhas nao colapsadas (porque nenhuma delas batia com a
         identidade do ULTIMO dia), em vez de 1 linha so. Colapsar por
         identidade (independente de qual data e a "mais recente do lote")
         resolve isso nos dois cenarios.

      4. Canonicalizacao via CNPJ (adicionado em 01/07/2026, mesma auditoria
         que revelou o problema de grafia do CD/INDUSTRIA): mesmo dentro das
         13 colunas estaveis, ha campos que sao "metadado" de um CNPJ (UF e
         nome do cliente) em vez de identidade propria -- e que a auditoria
         mostrou variar por erro de digitacao/abreviacao, nao por mudanca
         real:
           - UF CONTRATO: em 483 dos 484 casos onde ela varia dentro do mesmo
             EMPENHO+CONTRATO+PRODUTO, o CNPJ CONTRATO e IDENTICO -- ou seja,
             e o MESMO cliente, so que a UF foi digitada errado num dos dias
             (ex.: "RJ" por engano onde deveria ser "SP"). Se o CNPJ nao muda,
             a UF nao deveria "quebrar" a identidade.
           - CLIENTE CONTRATO / CLIENTE FATURAMENTO: o mesmo cliente aparece
             como nome abreviado num dia ("EMPRESA BR DE SERV HOSP EBSERH")
             e nome completo em outro ("EMPRESA BRASILEIRA DE SERVICOS
             HOSP..."), ou com espacamento diferente.
           - UF FATURAMENTO: mesmo problema (ex.: "DF" vs "SP" pro mesmo CNPJ
             FATURAMENTO).
         Solucao: para cada CNPJ (CONTRATO e FATURAMENTO, separadamente),
         calcula-se a UF e o nome de cliente MAIS FREQUENTES (moda) entre
         todas as linhas com aquele CNPJ, e usa-se esse valor canonico na
         identidade em vez do valor bruto da linha -- assim um dia com erro
         de digitacao/abreviacao nao gera uma reserva "nova".

      5. Preenchimento de CNPJ FATURAMENTO em branco (adicionado em
         01/07/2026): esse campo vem vazio em ~30% das linhas (nao foi
         extraido naquela exportacao) e e preenchido depois. Quando, para o
         mesmo EMPENHO+CONTRATO+PRODUTO+PEDIDO DE VENDA (a mesma entrega),
         existe exatamente 1 CNPJ FATURAMENTO nao-vazio entre as fotos, esse
         valor e usado para preencher as linhas em branco na identidade --
         sem isso, a foto com o campo vazio e a foto com o campo preenchido
         seriam tratadas como reservas diferentes. Quando ha 2+ CNPJs
         FATURAMENTO distintos para a mesma entrega (ambiguo), nada e
         preenchido -- mantem-se a distincao (pode ser genuinamente uma
         entrega diferente, empenho parcial).

    Retorna o DataFrame final, ordenado por data decrescente.
    """
    if df is None or len(df) == 0:
        return df

    df = df.copy().reset_index(drop=True)
    for c in ("CHAVE_VBA", "_LOTE", "_TMP_SORT", "_PREENCHE", "_ORD",
              "_IDENT", "_DT", "_IDENT_DATA"):
        if c in df.columns:
            df.drop(columns=[c], inplace=True)

    if col_data not in df.columns:
        return df

    _dt = parse_series_datetime_robust(df[col_data])
    maior = _dt.max()

    if col_flag not in df.columns:
        df[col_flag] = "N\u00c3O"
    if pd.notna(maior):
        df[col_flag] = np.where((_dt.notna()) & (_dt == maior), "SIM", "N\u00c3O")

    cols_id = [
        c for c in df.columns
        if c not in (col_data, col_flag)
        and _normalizar_nome_col_reserva(c) in COLUNAS_ESTAVEIS_RESERVA
    ]

    # Normaliza cada coluna estavel isoladamente (cosmetica de
    # _normalizar_celula_reserva: acento, sigla, CD, industria etc.)
    # OTIMIZAÇÃO (30/07/2026): antes era uma list comprehension chamando
    # `_normalizar_celula_reserva` uma vez POR CÉLULA — 13 colunas estáveis ×
    # ~11 mil linhas do cache_reservas = ~143 mil chamadas, cada uma refazendo
    # `detectar_tipo_coluna(coluna)` e de 1 a 4 `re.sub`.
    #
    # A função é pura (só depende de coluna + valor), então memorizar por
    # coluna dá o MESMO resultado executando apenas uma vez por valor
    # distinto. E estas colunas são exatamente as de baixa cardinalidade
    # (CD, PRODUTO, INDUSTRIA, CNPJ, UF, CLIENTE): poucas centenas de valores
    # distintos para milhares de linhas.
    norm = pd.DataFrame(index=df.index)
    for c in cols_id:
        col = df[c]
        memo = {}
        valores = []
        for v in col:
            try:
                # A chave inclui o TIPO porque a função converte via str():
                # sem isso, True e 1 colidiriam no cache (hash igual, ==
                # verdadeiro) e devolveriam "1" onde deveria sair "TRUE".
                chave = (type(v).__name__, v)
                hash(chave)
            except TypeError:
                # Valor não-hasheável (raro: lista/dict vindo de leitura de
                # planilha malformada) — cai direto na função, sem cache.
                valores.append(_normalizar_celula_reserva(c, v))
                continue
            if chave not in memo:
                memo[chave] = _normalizar_celula_reserva(c, v)
            valores.append(memo[chave])
        norm[c] = valores

    def _col_por_nome(nome_alvo):
        for c in cols_id:
            if _normalizar_nome_col_reserva(c) == nome_alvo:
                return c
        return None

    c_cnpj_ct = _col_por_nome("CNPJ CONTRATO")
    c_uf_ct = _col_por_nome("UF CONTRATO")
    c_cli_ct = _col_por_nome("CLIENTE CONTRATO")
    c_cnpj_fat = _col_por_nome("CNPJ FATURAMENTO")
    c_uf_fat = _col_por_nome("UF FATURAMENTO")
    c_cli_fat = _col_por_nome("CLIENTE FATURAMENTO")
    c_empenho = _col_por_nome("EMPENHO")
    c_contrato = _col_por_nome("CONTRATO")
    c_produto = _col_por_nome("PRODUTO")
    c_pedido = _col_por_nome("PEDIDO DE VENDA")

    # CNPJ so digitos (ignora formatacao "46.374.500/0077-92" vs "46374500007792")
    if c_cnpj_ct:
        norm[c_cnpj_ct] = norm[c_cnpj_ct].str.replace(r"[^0-9]", "", regex=True)
    if c_cnpj_fat:
        norm[c_cnpj_fat] = norm[c_cnpj_fat].str.replace(r"[^0-9]", "", regex=True)

    # Preenche CNPJ FATURAMENTO em branco quando so ha 1 candidato na mesma entrega
    if c_cnpj_fat and c_empenho and c_contrato and c_produto and c_pedido:
        ancora = list(zip(norm[c_empenho], norm[c_contrato], norm[c_produto], norm[c_pedido]))
        tmp = pd.DataFrame({"_anc": ancora, "_v": norm[c_cnpj_fat]})
        candidatos = tmp[tmp["_v"] != ""].groupby("_anc")["_v"].agg(lambda s: set(s))
        mapa_unico = {k: next(iter(v)) for k, v in candidatos.items() if len(v) == 1}
        norm[c_cnpj_fat] = [
            mapa_unico.get(a, v) if v == "" else v
            for a, v in zip(ancora, norm[c_cnpj_fat])
        ]

    # Canonicaliza UF/CLIENTE pela moda do CNPJ correspondente
    def _canonicaliza(col_valor, col_cnpj):
        if not col_valor or not col_cnpj:
            return
        tmp = pd.DataFrame({"_cnpj": norm[col_cnpj], "_v": norm[col_valor]})
        validos = tmp[(tmp["_cnpj"] != "") & (tmp["_v"] != "")]
        if validos.empty:
            return
        moda = validos.groupby("_cnpj")["_v"].agg(lambda s: s.value_counts().idxmax())
        norm[col_valor] = [
            moda.get(cnpj, v) if cnpj != "" else v
            for cnpj, v in zip(norm[col_cnpj], norm[col_valor])
        ]

    _canonicaliza(c_uf_ct, c_cnpj_ct)
    _canonicaliza(c_cli_ct, c_cnpj_ct)
    _canonicaliza(c_uf_fat, c_cnpj_fat)
    _canonicaliza(c_cli_fat, c_cnpj_fat)

    ident = [tuple(norm.at[i, c] for c in cols_id) for i in range(len(df))]
    df["_IDENT"] = ident
    df["_DT"] = _dt.values

    # 2) Remove duplicatas EXATAS (todas as colunas iguais, inclusive a data)
    df["_IDENT_DATA"] = list(zip(df["_IDENT"], df["_DT"].astype(str)))
    df = df.drop_duplicates(subset=["_IDENT_DATA"], keep="first").copy()

    # 3) Colapso por identidade: para cada _IDENT, mantem so a linha de data
    # mais recente (NaT fica por ultimo, so "vence" se for a UNICA ocorrencia
    # daquela identidade). Substitui a antiga logica de supersessao-so-vs-maior.
    df = df.sort_values("_DT", ascending=False, na_position="last")
    df = df.drop_duplicates(subset=["_IDENT"], keep="first").copy()

    df = df.drop(columns=["_IDENT", "_DT", "_IDENT_DATA"]).reset_index(drop=True)
    return df


def integrar_lote_reservas(df_historico, df_novo,
                           col_data="DATA_REF_OUTLOOK", col_flag="RESERVA ATUAL"):
    """
    Integra um lote recem-importado (df_novo) ao historico (df_historico).

    Regra do reenvio: cada DATA_REF_OUTLOOK representa UMA foto do dia. Se o lote
    novo traz uma data que ja existe no historico (reenvio do mesmo dia por erro/
    correcao), a versao anterior daquela data e SUBSTITUIDA -- nao somada. Em
    seguida aplica recalcular_reservas (dedup exata + supersessao + RESERVA ATUAL).
    """
    if df_novo is None or len(df_novo) == 0:
        if df_historico is None or len(df_historico) == 0:
            return df_novo
        return recalcular_reservas(df_historico, col_data, col_flag)

    if df_historico is None or len(df_historico) == 0:
        return recalcular_reservas(df_novo, col_data, col_flag)

    if col_data in df_historico.columns and col_data in df_novo.columns:
        d_novo = parse_series_datetime_robust(df_novo[col_data])
        datas_novas = set(d.date() for d in d_novo if pd.notna(d))
        if datas_novas:
            d_hist = parse_series_datetime_robust(df_historico[col_data])
            substituir = pd.Series(
                [(pd.notna(d) and d.date() in datas_novas) for d in d_hist],
                index=df_historico.index,
            )
            df_historico = df_historico[~substituir]

    df = pd.concat([df_historico, df_novo], ignore_index=True)
    return recalcular_reservas(df, col_data, col_flag)
