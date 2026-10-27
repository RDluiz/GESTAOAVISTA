"""Serve as telas compiladas (web/frontend/dist) pelo próprio backend.

POR QUE EXISTE (27/10/2026): o sistema rodava sempre em modo de
desenvolvimento — `npm run dev` (Vite convertendo cada arquivo na hora,
React em modo dev, Node aberto o tempo todo) + `uvicorn --reload` (processo
extra vigiando arquivos). Em computador simples isso deixava tudo lento.

No modo rápido (web/iniciar_rapido.bat) as telas são compiladas uma vez
(`npm run build`) e este módulo as entrega na mesma porta da API (8000):
uma janela, um processo, sem Node rodando.

Só liga com SERVIR_TELAS=1 (o .bat define). No modo de desenvolvimento
nada muda: as telas continuam vindo do Vite na porta 5174.
"""
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

DIST_PADRAO = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class _AssetsImutaveis(StaticFiles):
    """Os arquivos de assets/ têm o hash no nome (index-BkoVD1Yc.js): se o
    conteúdo muda, o nome muda. Então o navegador pode guardá-los para
    sempre e não perguntar de novo a cada tela."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


def servir_telas_ativo() -> bool:
    return os.environ.get("SERVIR_TELAS", "").strip() == "1"


def montar_telas(app: FastAPI, dist: Path = DIST_PADRAO) -> bool:
    """Registra /assets e a rota coringa das telas. Chame DEPOIS de todos os
    routers da API — a rota coringa pega qualquer GET que sobrou.
    Devolve False (e não registra nada) se não houver build."""
    dist = Path(dist).resolve()
    index = dist / "index.html"
    if not index.is_file():
        print(f"SERVIR_TELAS=1, mas não há build em {dist}. Rode `npm run build` em web/frontend.")
        return False

    if (dist / "assets").is_dir():
        app.mount("/assets", _AssetsImutaveis(directory=dist / "assets"), name="assets")

    @app.get("/{caminho:path}", include_in_schema=False)
    async def telas(caminho: str):
        # Rota da API que não existe continua sendo 404 em JSON — nunca a
        # tela inicial (senão o frontend tentaria ler HTML como JSON).
        if caminho == "api" or caminho.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if caminho:
            alvo = (dist / caminho).resolve()
            if alvo.is_file() and dist in alvo.parents:
                return FileResponse(alvo)
        # Qualquer outra rota (/contratos, /kpi...) é do React Router:
        # devolve o index.html, sem cache, para pegar o build novo na hora.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    print(f"Telas compiladas servidas de {dist} (modo rápido).")
    return True
