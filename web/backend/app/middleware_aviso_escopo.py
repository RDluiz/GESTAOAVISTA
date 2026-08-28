"""Middleware que injeta `aviso_escopo` no JSON quando o fail-closed disparou.

Ver app/escopo_aviso.py para a explicação completa do mecanismo (achado
B3/P2 da auditoria de 11/08/2026).
"""
import json
import logging

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.escopo_aviso import iniciar_requisicao, finalizar_requisicao

logger = logging.getLogger("oncoprod.escopo_aviso")

_MENSAGEM_PADRAO = (
    "Alguns dados podem não ter sido exibidos porque o sistema não conseguiu "
    "aplicar seu escopo de acesso com segurança (em vez de arriscar mostrar "
    "dado de fora do seu setor). Se você esperava ver algo aqui, avise o "
    "administrador."
)


class AvisoEscopoMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        token = iniciar_requisicao()
        try:
            response = await call_next(request)
        finally:
            estado = finalizar_requisicao(token)

        if not estado or not estado.get("disparado"):
            return response

        content_type = response.headers.get("content-type", "")
        if "json" not in content_type or response.status_code >= 400:
            return response

        try:
            # `call_next()` do BaseHTTPMiddleware devolve um `_StreamingResponse`
            # interno do Starlette — NÃO tem `.body` pronto (só `.body_iterator`).
            # Testado nesta revisão: usar `.body` direto lança AttributeError e
            # cai no except abaixo, silenciosamente devolvendo a resposta sem o
            # aviso (bug pego só ao testar de ponta a ponta, não pelos testes
            # unitários). É preciso consumir o iterador para juntar os bytes.
            corpo_partes = [secao async for secao in response.body_iterator]
            body = b"".join(
                parte if isinstance(parte, (bytes, bytearray)) else parte.encode("utf-8")
                for parte in corpo_partes
            )
            dados = json.loads(body)
            if isinstance(dados, dict) and "aviso_escopo" not in dados:
                dados["aviso_escopo"] = _MENSAGEM_PADRAO
            novo_corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
            headers = dict(response.headers)
            headers["content-length"] = str(len(novo_corpo))
            return Response(
                content=novo_corpo,
                status_code=response.status_code,
                headers=headers,
                media_type="application/json",
            )
        except Exception as e:
            logger.warning("AvisoEscopoMiddleware: não consegui injetar aviso (%s)", e)
            return response
