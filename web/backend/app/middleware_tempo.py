"""Loga as rotas lentas — uma linha por requisição acima do limite (10/11/2026).

POR QUE EXISTE
--------------
A varredura de 10/11/2026 procurou "o que está lento" e não achou resposta
nos logs: não havia nenhuma medição de tempo por rota. Sem isso, otimizar é
palpite. Este middleware é ASGI puro (não o BaseHTTPMiddleware): não bufferiza
a resposta, então não atrapalha as importações em SSE.

O QUE MEDE
----------
O tempo até a resposta TERMINAR de ser enviada (para SSE, a duração da
importação inteira — por isso `text/event-stream` fica de fora). Loga só o
método, o caminho (sem querystring: pode ter nome de cliente), o status e os
milissegundos. Limite padrão 1000 ms; `LOG_ROTA_LENTA_MS=0` desliga.
"""
import logging
import os
import time

logger = logging.getLogger("oncoprod.tempo")


def _limite_padrao() -> int:
    try:
        return max(0, int(os.environ.get("LOG_ROTA_LENTA_MS", "1000")))
    except ValueError:
        return 1000


class TempoMiddleware:
    def __init__(self, app, limite_ms: int | None = None):
        self.app = app
        self.limite_ms = _limite_padrao() if limite_ms is None else int(limite_ms)

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or self.limite_ms <= 0:
            return await self.app(scope, receive, send)
        inicio = time.perf_counter()
        estado = {"status": 0, "sse": False, "fim": None}

        async def enviar(mensagem):
            if mensagem.get("type") == "http.response.start":
                estado["status"] = mensagem.get("status", 0)
                for chave, valor in mensagem.get("headers") or []:
                    if chave == b"content-type" and b"text/event-stream" in valor:
                        estado["sse"] = True
            await send(mensagem)
            if mensagem.get("type") == "http.response.body" and not mensagem.get("more_body"):
                # CORRIGIDO em 17/11/2026: o relógio para quando a resposta
                # termina de ser ENVIADA. Antes parava no fim da chamada, que
                # inclui as BackgroundTasks do Starlette — o POST /pncp/varrer
                # aparecia com 702 s (a varredura inteira), mas a tela recebe
                # "Varredura iniciada" na hora.
                estado["fim"] = time.perf_counter()

        try:
            await self.app(scope, receive, enviar)
        finally:
            ms = ((estado["fim"] or time.perf_counter()) - inicio) * 1000
            if ms >= self.limite_ms and not estado["sse"]:
                logger.warning("ROTA LENTA %s %s -> %s em %.0f ms",
                               scope.get("method", "?"), scope.get("path", "?"),
                               estado["status"], ms)
