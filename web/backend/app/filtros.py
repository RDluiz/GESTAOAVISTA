"""Funções centrais de filtragem — reutilizadas por todos os routers.

Fornece aplicar_filtro_consultor() que trata tanto UFs quanto clientes
específicos dos consultores, aplicando a regra de exclusividade:
- Clientes atribuídos a um consultor são removidos dos resultados
  dos consultores que cobrem a UF daquele cliente.
"""
import pandas as pd
import logging
from app.mapa import get_mapa_consultores, get_consultor_clientes, get_todos_clientes_alocados
from app.utils.normalize import norm, norm_series
from app.escopo_aviso import sinalizar_fail_closed

logger = logging.getLogger("oncoprod.filtros")


def aplicar_filtro_consultor(
    df: pd.DataFrame,
    consultor: str | None,
    col_uf: str = "UF",
    col_cliente: str = "ORGAO",
) -> pd.DataFrame:
    """
    Filtra dataframe considerando UFs E clientes específicos do consultor.

    Regras:
    1. Se não há consultor selecionado, retorna o df sem filtro adicional
    2. Obtém UFs do consultor (de config.json)
    3. Obtém clientes específicos do consultor (do banco)
    4. Obtém TODOS os clientes alocados a QUALQUER consultor (para exclusão)
    5. Clientes de OUTROS consultores = todos_alocados - clientes_do_consultor
    6. Filtro final:
       - (UF nas UFs do consultor E cliente NÃO está em clientes_de_outros)
       - OU (cliente está nos clientes_específicos do consultor)
    """
    if not consultor:
        return df

    if df is None or df.empty:
        return df

    consultor_up = consultor.upper().strip()

    mapa = get_mapa_consultores()
    # Conjuntos normalizados (sem acento/case/espaços) para casamento robusto
    ufs_cons = {norm(u) for u in mapa.get(consultor_up, [])}

    clientes_map = get_consultor_clientes()
    clientes_cons = {norm(c) for c in clientes_map.get(consultor_up, [])}

    # Se não tem UFs nem clientes, retorna df vazio (consultor sem escopo)
    if not ufs_cons and not clientes_cons:
        sinalizar_fail_closed(f"consultor '{consultor_up}' sem UFs nem clientes cadastrados")
        return df.iloc[:0]  # DataFrame vazio (preserva schema)

    todos_alocados = {norm(c) for c in get_todos_clientes_alocados()}
    clientes_outros = todos_alocados - clientes_cons

    # Verifica quais colunas estão disponíveis no DataFrame (tolerante a acento/case)
    df_cols_norm = {norm(c): c for c in df.columns}
    col_uf_real = df_cols_norm.get(norm(col_uf))
    col_cliente_real = df_cols_norm.get(norm(col_cliente))

    # Caso 1: Temos ambas as colunas (UF e cliente) — filtro completo
    if col_uf_real and col_cliente_real:
        uf_series = norm_series(df[col_uf_real])
        cli_series = norm_series(df[col_cliente_real])

        # Máscara: UF pertence ao consultor
        mask_uf = uf_series.isin(ufs_cons) if ufs_cons else pd.Series(False, index=df.index)

        # Máscara: cliente não está alocado a outro consultor
        if clientes_outros:
            mask_nao_excluido = ~cli_series.isin(clientes_outros)
        else:
            mask_nao_excluido = pd.Series(True, index=df.index)

        # Máscara: cliente está nos clientes específicos do consultor
        if clientes_cons:
            mask_clientes = cli_series.isin(clientes_cons)
        else:
            mask_clientes = pd.Series(False, index=df.index)

        return df[(mask_uf & mask_nao_excluido) | mask_clientes]

    # Caso 2: Só temos coluna de UF
    if col_uf_real and ufs_cons:
        uf_series = norm_series(df[col_uf_real])
        return df[uf_series.isin(ufs_cons)]

    # Caso 3: Só temos coluna de cliente
    if col_cliente_real and clientes_cons:
        cli_series = norm_series(df[col_cliente_real])
        return df[cli_series.isin(clientes_cons)]

    # FAIL-CLOSED (mudança de 10/08/2026): o consultor TEM escopo definido,
    # mas nenhuma coluna utilizável apareceu no DataFrame. Antes devolvia o
    # df INTEIRO (vazamento potencial se o nome da coluna divergisse).
    # Agora devolve VAZIO e registra o problema no log.
    logger.warning(
        "aplicar_filtro_consultor: escopo de '%s' não aplicável ao DataFrame "
        "(procurou colunas %r/%r; disponíveis: %s). Devolvendo VAZIO — "
        "possível vazamento evitado.",
        consultor_up, col_uf, col_cliente, list(df.columns)[:15],
    )
    sinalizar_fail_closed(f"colunas de escopo ausentes para '{consultor_up}'")
    return df.iloc[:0]  # DataFrame vazio (preserva schema)


def filtrar_so_clientes(df: pd.DataFrame, clientes, col_cliente: str = "cliente") -> pd.DataFrame:
    """Fase 5 (09/12/2026): fica só com as linhas dos `clientes` (consultor sem
    UF). Compara pela mesma régua do resto do sistema (`norm`: sem acento,
    maiúsculas, sem espaço nas pontas). FAIL-CLOSED: sem lista, ou sem a coluna
    de cliente, devolve VAZIO — nunca o df inteiro."""
    if df is None or getattr(df, "empty", True):
        return df
    alvo = {norm(c) for c in (clientes or []) if c}
    col = {norm(c): c for c in df.columns}.get(norm(col_cliente))
    if not alvo or col is None:
        if col is None:
            logger.warning("filtrar_so_clientes: coluna '%s' ausente — devolvendo VAZIO.", col_cliente)
            sinalizar_fail_closed(f"coluna '{col_cliente}' ausente para consultor sem UF")
        return df.iloc[:0]
    return df[norm_series(df[col]).isin(alvo)]
