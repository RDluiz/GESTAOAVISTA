"""Endpoints do relatório final (cruzamento reservas × contratos)."""
import logging

from fastapi import APIRouter, Depends, Query
from app.deps import get_current_user, get_backend, escopo_usuario
from app.filtros import aplicar_filtro_consultor

logger = logging.getLogger("oncoprod.relatorio")

router = APIRouter(prefix="/api/relatorio", tags=["relatorio"])


@router.get("/")
def gerar_relatorio(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Processa e retorna o relatório final cruzado.

    Isolamento (mudança de 10/08/2026): antes este relatório era GLOBAL —
    um consultor via o cruzamento do país inteiro. Agora o escopo sai do
    token: consultor só vê o próprio setor; admin/supervisor veem tudo.
    """
    try:
        resultado = backend.processar_relatorio_final()
        # processar_relatorio_final retorna (df, erro_str) igual à versão desktop
        if isinstance(resultado, tuple):
            df, erro_msg = resultado
        else:
            df, erro_msg = resultado, None
    except Exception as e:
        logger.exception("Falha em gerar relatorio")
        return {"erro": str(e), "total": 0, "dados": []}

    if erro_msg:
        return {"erro": erro_msg, "total": 0, "dados": []}
    if df is None or (hasattr(df, "empty") and df.empty):
        return {"total": 0, "dados": []}

    # Escopo por setor (fail-closed: se as colunas do relatório não casarem
    # com o escopo, o filtro devolve vazio em vez do país inteiro).
    setor_efetivo, _ = escopo_usuario(current_user, None)
    if setor_efetivo:
        df = aplicar_filtro_consultor(df, setor_efetivo,
                                      col_uf="uf", col_cliente="orgao")

    df = df.fillna("").astype(str)
    from app.reme_col import anexar_por_produto
    anexar_por_produto(backend, df)
    return {"total": len(df), "dados": df.to_dict(orient="records")}
