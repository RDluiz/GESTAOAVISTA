"""Coluna RESPONSABILIDADE (REME) anexada às respostas de listagem.

Contratos têm `principio_ativo`; vendas e reservas guardam só a descrição
comercial. Por isso existem dois caminhos, e ambos param no mesmo lugar: a
classificação da REME.

A classificação roda sempre sobre a PÁGINA já paginada, nunca sobre a base
inteira — são 31 mil contratos e 66 mil vendas, e classificar tudo a cada
requisição não se pagaria.
"""
import logging

logger = logging.getLogger("oncoprod.reme")

#: Nomes possíveis da coluna de descrição comercial, por ordem de preferência.
_COLS_PRODUTO = ("PRODUTO", "produto", "DESCRICAO", "DESCRIÇÃO", "descricao")


def _colunas(df, res) -> None:
    """Escreve as colunas derivadas da classificação no DataFrame.

    RESPONSABILIDADE é o grupo do CEAF (1A/1B/2/SES); COMPONENTE é o bloco de
    financiamento (Básico/Especializado/Estratégico/Oncológico); COMPRADOR é
    quem assina a compra — a leitura mais direta para vendas.
    """
    df["RESPONSABILIDADE"] = [r.get("faixa", "") for r in res]
    df["COMPONENTE"] = [r.get("componente", "") for r in res]
    df["COMPRADOR"] = [r.get("comprador", "") for r in res]
    df["ONCOLOGIA"] = [r.get("oncologia", "") for r in res]
    df["ATC"] = [r.get("atc", "") for r in res]
    df["RESP_NIVEL"] = [r.get("nivel", "") for r in res]


def _achar(df, nomes):
    for n in nomes:
        if n in df.columns:
            return n
    # Fallback tolerante a caixa e acento
    alvo = {str(n).upper().strip() for n in nomes}
    for c in df.columns:
        if str(c).upper().strip() in alvo:
            return c
    return None


def anexar_por_produto(backend, df, col_produto=None) -> None:
    """Adiciona RESPONSABILIDADE/RESP_NIVEL a um DataFrame de vendas ou reservas.

    Altera o DataFrame no lugar. Falha em silêncio: a coluna é um extra, e não
    pode derrubar a listagem se a REME não estiver importada.
    """
    if df is None or getattr(df, "empty", True):
        return
    try:
        from services import reme as _reme
        col = col_produto or _achar(df, _COLS_PRODUTO)
        if not col:
            return
        res = _reme.classificar_produtos(backend.db, df[col])
        _colunas(df, res)
    except Exception as e:
        logger.warning(f"Classificação REME indisponível: {e}")


def anexar_por_principio(backend, df, col_principio=None, col_descricao=None) -> None:
    """Adiciona RESPONSABILIDADE/RESP_NIVEL a um DataFrame de contratos."""
    if df is None or getattr(df, "empty", True):
        return
    try:
        from services import reme as _reme
        col_pa = col_principio or _achar(
            df, ("principio_ativo", "PRINCIPIO_ATIVO", "PRINCIPIO ATIVO"))
        if not col_pa:
            return
        col_desc = col_descricao or _achar(df, ("descricao", "DESCRICAO", "DESCRIÇÃO"))
        mapa = _reme.mapa_classificacao(backend.db)
        if not mapa:
            return
        descricoes = df[col_desc] if col_desc else [""] * len(df)
        res = [_reme.classificar(p, d, mapa) for p, d in zip(df[col_pa], descricoes)]
        _colunas(df, res)
    except Exception as e:
        logger.warning(f"Classificação REME indisponível: {e}")
