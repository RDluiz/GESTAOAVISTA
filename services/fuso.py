"""Horário de Brasília na tela: a conversão única (07/12/2026).

Pedido do Luiz em 07/12/2026: toda data/hora de importação ou de atualização
que aparece na tela fica no horário de Brasília. Antes, parte delas saía em
UTC: uma varredura feita às 10:43 aparecia como 13:43.

O banco tem dois jeitos de gravar data/hora, conforme QUEM grava:

* o SQLite (`CURRENT_TIMESTAMP`, `datetime('now')`, inclusive como DEFAULT de
  coluna) grava em UTC, sem fuso no texto: '2026-12-07 13:43:00' é 10:43 em
  Brasília;
* o Python (`datetime.now()`) e o `datetime('now','localtime')` gravam no
  horário da máquina, que é Brasília.

O texto gravado não diz qual dos dois é. Por isso a regra é POR CAMPO: só os
campos gravados pelo SQLite que aparecem na tela passam por
`utc_para_brasilia` ao sair da API (lista em CAMPOS_UTC_NA_TELA). O banco não
muda, nada foi migrado, e as contas internas com DATE('now') continuam em UTC,
como sempre. Campo novo gravado por CURRENT_TIMESTAMP que for para a tela
entra na lista e passa por aqui.
"""
import re
from datetime import datetime, time, timedelta, timezone


def _carregar_fuso():
    """America/Sao_Paulo. Sem a base de fusos (Windows sem o pacote `tzdata`),
    -03:00 fixo: o Brasil não tem horário de verão desde 2019."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/Sao_Paulo")
    except Exception:
        return timezone(timedelta(hours=-3), "BRT")


FUSO_BRASILIA = _carregar_fuso()

# Campos gravados em UTC (pelo SQLite) que aparecem na tela -> onde a conversão
# é feita. `tests/test_fuso_tela.py` cobre cada um pela rota.
CAMPOS_UTC_NA_TELA = {
    "pncp_cruzamentos.data_varredura":
        "routers/pncp.py (/resumo, /dados, /monitor, /novidades) e pncp_service.flags_leves",
    "pncp_cruzamentos.primeira_vez_em": "routers/pncp.py (/novidades)",
    "ajustes_estoque.data_ajuste": "routers/ajustes.py (/estoque)",
    "clientes_unificados.data_criacao": "routers/clientes_unificados.py",
    "users.created_at (web_users.db)": "routers/auth.py (/users)",
    "contratos_info_extra.estoque_secretaria_data (salvo sem data)": "routers/cmm.py (_get_cmm_base)",
}

_DATA_HORA = re.compile(
    r"^(?P<data>\d{4}-\d{2}-\d{2})(?P<sep>[ T])(?P<hora>\d{2}:\d{2})"
    r"(?P<seg>:\d{2})?(?P<frac>\.\d{1,6})?(?P<fuso>Z|[+-]\d{2}:?\d{2})?$")


def _fuso_do_texto(fuso: str | None):
    """Sem fuso no texto = UTC (é assim que o SQLite grava)."""
    if not fuso or fuso == "Z":
        return timezone.utc
    sinal = -1 if fuso[0] == "-" else 1
    return timezone(sinal * timedelta(hours=int(fuso[1:3]), minutes=int(fuso[-2:])))


def utc_para_brasilia(valor):
    """'2026-12-07 13:43:00' (UTC, como o SQLite grava) -> '2026-12-07 10:43:00'.

    * texto sem fuso é UTC; com fuso ('Z', '+00:00', '-03:00') respeita o fuso;
    * devolve no MESMO formato que recebeu (separador ' ' ou 'T', mesma
      precisão) e sem fuso no texto: a tela corta os 16 primeiros caracteres;
    * datetime/Timestamp: sem fuso é UTC; devolve sem fuso, já em Brasília;
    * só data ('2026-12-07'), vazio, None, NaN e texto que não é data e hora
      voltam como vieram. Nunca levanta exceção: a tela não pode cair por causa
      de uma data.
    """
    try:
        if isinstance(valor, datetime):            # inclui pandas.Timestamp
            if valor != valor:                     # NaT
                return valor
            dt = valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
            return dt.astimezone(FUSO_BRASILIA).replace(tzinfo=None)
        if not isinstance(valor, str):
            return valor
        m = _DATA_HORA.match(valor.strip())
        if not m:
            return valor
        seg, frac = m["seg"] or "", m["frac"] or ""
        ano, mes, dia = (int(x) for x in m["data"].split("-"))
        hora, minuto = (int(x) for x in m["hora"].split(":"))
        dt = datetime(ano, mes, dia, hora, minuto, int(seg[1:] or 0),
                      int((frac[1:] + "000000")[:6]) if frac else 0,
                      tzinfo=_fuso_do_texto(m["fuso"]))
        local = dt.astimezone(FUSO_BRASILIA)
        saida = local.strftime("%Y-%m-%d") + m["sep"] + local.strftime("%H:%M")
        if seg:
            saida += local.strftime(":%S")
        if frac:
            saida += "." + local.strftime("%f")[:len(frac) - 1]
        return saida
    except Exception:
        return valor


def serie_utc_para_brasilia(serie):
    """Coluna do pandas: datetime64 (sem fuso = UTC) ou texto, valor a valor.
    Devolve uma coluna nova; a original não muda."""
    import pandas as pd
    if pd.api.types.is_datetime64_any_dtype(serie):
        s = serie.dt.tz_localize("UTC") if serie.dt.tz is None else serie
        return s.dt.tz_convert(FUSO_BRASILIA).dt.tz_localize(None)
    return serie.map(utc_para_brasilia)


def converter_campos(registros, *campos):
    """Cópia de um dict (ou de cada dict de uma lista) com os `campos` UTC em
    horário de Brasília. Não altera o original: quem guarda o resultado em
    memória não pode ter a hora deslocada de novo a cada chamada."""
    def _um(r):
        if not isinstance(r, dict):
            return r
        return {**r, **{c: utc_para_brasilia(r[c]) for c in campos if c in r}}
    if isinstance(registros, list):
        return [_um(r) for r in registros]
    return _um(registros)


def inicio_dos_ultimos_dias_utc(dias: int, agora: datetime | None = None) -> str:
    """Começo da janela "últimos N dias", no formato do CURRENT_TIMESTAMP (UTC).

    Regra (07/12/2026): contagem por dia de Brasília. A janela começa às 00:00
    de Brasília do dia (hoje − N), em que hoje é o dia de Brasília, e vai até
    agora: "último 1 dia" = ontem inteiro + hoje. Antes, DATE('now','-N days')
    contava em dias UTC: das 21h à meia-noite a janela começava às 21h de
    Brasília e deixava de fora quase um dia inteiro. Devolve texto
    'AAAA-MM-DD HH:MM:SS' em UTC, comparável com a coluna gravada pelo SQLite.
    """
    if agora is None:
        agora = datetime.now(FUSO_BRASILIA)
    elif agora.tzinfo is None:
        agora = agora.replace(tzinfo=FUSO_BRASILIA)
    hoje = agora.astimezone(FUSO_BRASILIA).date()
    inicio = datetime.combine(hoje - timedelta(days=int(dias)), time.min, tzinfo=FUSO_BRASILIA)
    return inicio.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def converter_colunas(df, *colunas):
    """Cópia do DataFrame com as `colunas` UTC em horário de Brasília."""
    presentes = [c for c in colunas if c in df.columns]
    if not presentes:
        return df
    return df.assign(**{c: serie_utc_para_brasilia(df[c]) for c in presentes})
