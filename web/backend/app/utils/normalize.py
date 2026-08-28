"""
utils/normalize.py — Normalização de strings para comparações robustas.

Garante que filtros funcionem independente de:
  - Acentos: "Laboratório" == "laboratorio"
  - Maiúsculas/minúsculas: "PB" == "pb"
  - Espaços extras: " PB " == "pb"
  - Caracteres especiais em nomes de coluna
"""
import unicodedata
import pandas as pd


def norm(s) -> str:
    """
    Normaliza uma string: remove acentos, converte para minúsculas, remove espaços extras.

    Exemplos:
        norm("Laboratório") → "laboratorio"
        norm("UF_CLIENTE ")  → "uf_cliente"
        norm("PB")           → "pb"
        norm(None)           → ""
    """
    return (
        unicodedata.normalize("NFD", str(s or ""))
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
        .strip()
    )


def norm_series(s: pd.Series) -> pd.Series:
    """
    Normaliza uma Series inteira de forma vetorizada (mais rápido que apply).

    Remove acentos, converte para minúsculas, remove espaços extras.
    """
    return (
        s.astype(str)
         .str.normalize("NFD")
         .str.encode("ascii", errors="ignore")
         .str.decode("ascii")
         .str.lower()
         .str.strip()
    )


def cols_norm(df: pd.DataFrame) -> dict:
    """
    Retorna dict { nome_normalizado → nome_real } para as colunas do DataFrame.

    Permite encontrar colunas mesmo quando o Excel importa nomes com acentos,
    espaços ou capitalização diferente.

    Exemplo:
        df.columns = ["UF_CLIENTE", " Laboratório ", "ORGÃO"]
        cols_norm(df) → {"uf_cliente": "UF_CLIENTE",
                          "laboratorio": " Laboratório ",
                          "orgao": "ORGÃO"}
    """
    return {norm(c): c for c in df.columns}


def col_by_name(cn: dict, *nomes) -> str | None:
    """
    Retorna o nome real da coluna a partir de um dict cols_norm().

    Aceita múltiplos candidatos em ordem de preferência.

    Exemplo:
        cn = cols_norm(df)
        col_by_name(cn, "uf_cliente", "ufcliente", "uf", "estado")
    """
    for nome in nomes:
        c = cn.get(norm(nome))
        if c:
            return c
    return None


def filtrar_contem(df: pd.DataFrame, coluna: str, valor: str) -> pd.DataFrame:
    """
    Filtra df mantendo linhas onde coluna contém valor (normalizado, sem acento, sem case).
    """
    if not valor or coluna not in df.columns:
        return df
    return df[norm_series(df[coluna]).str.contains(norm(valor), na=False, regex=False)]


def filtrar_igual(df: pd.DataFrame, coluna: str, valor: str) -> pd.DataFrame:
    """
    Filtra df mantendo linhas onde coluna é igual a valor (normalizado).
    """
    if not valor or coluna not in df.columns:
        return df
    return df[norm_series(df[coluna]) == norm(valor)]


def filtrar_isin(df: pd.DataFrame, coluna: str, valores: list) -> pd.DataFrame:
    """
    Filtra df mantendo linhas onde coluna está na lista de valores (normalizados).
    """
    if not valores or coluna not in df.columns:
        return df
    norm_vals = {norm(v) for v in valores}
    return df[norm_series(df[coluna]).isin(norm_vals)]
