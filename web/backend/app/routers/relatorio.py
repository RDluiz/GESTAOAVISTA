"""Endpoints do relatório final (cruzamento reservas × contratos)."""
import json
import logging
import threading

from fastapi import APIRouter, Depends, Query, Response
from app.deps import get_current_user, get_backend, escopo_usuario
from app.filtros import aplicar_filtro_consultor
from app.erro_seguro import erro_interno

logger = logging.getLogger("oncoprod.relatorio")

router = APIRouter(prefix="/api/relatorio", tags=["relatorio"])

# Resposta pronta em memória (17/11/2026). O log de rotas lentas mostrou esta
# rota 99 vezes acima de 1 s numa semana (mediana 1,5 s) MESMO com o cache do
# banco válido: a cada pedido relia as 13,8 mil linhas, classificava a REME
# (~0,9 s, medido) e passava tudo pelo jsonable_encoder (~0,55 s). Agora a
# resposta já serializada fica guardada por (importações, REME, escopo) e é
# limpa por `versao_dados` (mapa de consultores, importações em outro processo).
_resposta_cache: dict = {}
_resposta_lock = threading.Lock()
_RESPOSTA_MAX = 8


def invalidar_cache_resposta() -> None:
    with _resposta_lock:
        _resposta_cache.clear()


def _assinatura(backend) -> tuple | None:
    try:
        db = backend.db
        from services import reme as _reme
        return (db.get_meta("reservas_ultima_importacao", ""),
                db.get_meta("contratos_ultima_importacao", ""),
                db.get_meta("vendas_ultima_importacao", ""),
                tuple(_reme._assinatura_reme(db, None) or ()))
    except Exception:
        return None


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
    setor_efetivo, _ = escopo_usuario(current_user, None)
    sig = _assinatura(backend)
    chave = (sig, setor_efetivo or "")
    if sig is not None:
        with _resposta_lock:
            pronto = _resposta_cache.get(chave)
        if pronto is not None:
            return Response(content=pronto, media_type="application/json")
    try:
        resultado = backend.processar_relatorio_final()
        # processar_relatorio_final retorna (df, erro_str) igual à versão desktop
        if isinstance(resultado, tuple):
            df, erro_msg = resultado
        else:
            df, erro_msg = resultado, None
    except Exception as e:
        logger.exception("Falha em gerar relatorio")
        return {"erro": erro_interno(e), "total": 0, "dados": []}

    if erro_msg:
        return {"erro": erro_msg, "total": 0, "dados": []}
    if df is None or (hasattr(df, "empty") and df.empty):
        return {"total": 0, "dados": []}

    # Escopo por setor (fail-closed: se as colunas do relatório não casarem
    # com o escopo, o filtro devolve vazio em vez do país inteiro).
    if setor_efetivo:
        df = aplicar_filtro_consultor(df, setor_efetivo,
                                      col_uf="uf", col_cliente="orgao")

    df = df.fillna("").astype(str)
    from app.reme_col import anexar_por_produto
    anexar_por_produto(backend, df)
    corpo = json.dumps({"total": len(df), "dados": df.to_dict(orient="records")},
                       ensure_ascii=False, default=str).encode("utf-8")
    if sig is not None:
        with _resposta_lock:
            if len(_resposta_cache) >= _RESPOSTA_MAX:
                _resposta_cache.clear()
            _resposta_cache[chave] = corpo
    return Response(content=corpo, media_type="application/json")
