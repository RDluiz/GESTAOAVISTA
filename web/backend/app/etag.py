"""Middleware de ETag para cache HTTP — retorna 304 se o conteúdo não mudou."""
import hashlib
import logging
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.requests import Request

logger = logging.getLogger("oncoprod.etag")

# Endpoints que usam SSE (server-sent events) — não devem ser cacheados
_STREAMING_PATHS = {"/api/vendas/importar_mobilelink", "/api/vendas/importar_onco"}


class ETagMiddleware(BaseHTTPMiddleware):
    """Adiciona ETag (hash MD5 do body) e responde 304 se Nothing Modified.

    Reduz tráfego: navegador/frontend não precisa baixar dados que não mudaram.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Pula SSE e métodos não-GET
        if request.method != "GET" or request.url.path in _STREAMING_PATHS:
            return await call_next(request)

        # Processa a requisição
        response = await call_next(request)

        # Só cacheia respostas JSON (200 OK)
        if response.status_code != 200:
            return response
        content_type = response.headers.get("content-type", "")
        if "json" not in content_type:
            return response

        # Gera ETag baseado no body
        try:
            body = response.body
            etag = hashlib.md5(body).hexdigest() if body else ""
            response.headers["ETag"] = f'W/"{etag}"'

            # Verifica se o cliente já tem essa versão
            if_none_match = request.headers.get("if-none-match")
            if if_none_match and etag in if_none_match:
                return Response(status_code=304, headers={
                    "ETag": response.headers["ETag"],
                    "Cache-Control": "private, must-revalidate",
                })
        except Exception:
            pass

        return response
