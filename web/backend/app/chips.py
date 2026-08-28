"""Cálculo dos chips (KPIs) por consultor — ciente de clientes específicos.

Antes, o total de cada consultor era a soma apenas das UFs dele. Isso fazia
com que consultores sem UF (só com clientes atribuídos, como ROBERTA) nunca
aparecessem, e que o faturamento dos clientes deles fosse contado para o dono
da UF.

Esta função aplica a MESMA regra de exclusividade de app.filtros:
  - UF pertence ao consultor E cliente NÃO está alocado a outro consultor
  - OU cliente está entre os clientes específicos do consultor

A comparação é normalizada (sem acento, sem case, sem espaços extras) para
casar nomes como "DEPART DE LOGÍS..." == "DEPART DE LOGIS...".
"""
import pandas as pd

from app.mapa import get_consultores_full, get_todos_clientes_alocados
from app.utils.normalize import norm, norm_series


def calcular_chips_consultores(
    df: pd.DataFrame,
    col_uf: str,
    col_cliente: str | None = None,
    col_valor: str | None = None,
) -> list[dict]:
    """Retorna [{"nome": str, "total": float}, ...] ordenado desc.

    - col_valor=None → conta registros (total = nº de linhas do consultor).
    - col_valor informado → soma o valor numérico.
    Nomes de coluna são resolvidos de forma normalizada (aceita acento/case).
    """
    if df is None or df.empty:
        return []

    lst = get_consultores_full() or []
    if not lst:
        return []

    # Resolve colunas reais de forma tolerante a acento/case
    cols = {norm(c): c for c in df.columns}
    uf_real = cols.get(norm(col_uf)) if col_uf else None
    cli_real = cols.get(norm(col_cliente)) if col_cliente else None
    if uf_real is None and cli_real is None:
        return []

    uf_s = norm_series(df[uf_real]) if uf_real is not None else None
    cli_s = norm_series(df[cli_real]) if cli_real is not None else None

    if col_valor:
        val_real = cols.get(norm(col_valor))
        if val_real is not None:
            val = pd.to_numeric(df[val_real], errors="coerce").fillna(0.0)
        else:
            val = pd.Series(1.0, index=df.index)
    else:
        val = pd.Series(1.0, index=df.index)

    todos_alocados = {norm(c) for c in get_todos_clientes_alocados()}

    resultado = []
    for c in lst:
        ufs_c = {norm(u) for u in (c.get("ufs") or [])}
        cli_c = {norm(x) for x in (c.get("clientes") or [])}
        if not ufs_c and not cli_c:
            continue

        cli_outros = todos_alocados - cli_c

        if uf_s is not None:
            mask_uf = uf_s.isin(ufs_c) if ufs_c else pd.Series(False, index=df.index)
        else:
            mask_uf = pd.Series(False, index=df.index)

        if cli_s is not None:
            mask_nao_excluido = (
                ~cli_s.isin(cli_outros) if cli_outros else pd.Series(True, index=df.index)
            )
            mask_clientes = cli_s.isin(cli_c) if cli_c else pd.Series(False, index=df.index)
            mask = (mask_uf & mask_nao_excluido) | mask_clientes
        else:
            # Sem coluna de cliente: só dá para filtrar por UF
            mask = mask_uf

        total = float(val[mask].sum())
        if total > 0:
            resultado.append({"nome": c["nome"], "total": total})

    resultado.sort(key=lambda x: x["total"], reverse=True)
    return resultado
