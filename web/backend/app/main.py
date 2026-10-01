"""
GESTÃO A VISTA Web API — FastAPI
Inicie com: uvicorn app.main:app --reload --port 8000
"""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from app.config import APP_TITLE, APP_VERSION, CORS_ORIGINS
from app.models.user import init_user_db
from app.etag import ETagMiddleware
from app.middleware_aviso_escopo import AvisoEscopoMiddleware
from app.limiter import limiter
from app.flags import modulo_ativo as MODULO
from app.routers import auth, contratos, relatorio, vendas, importar, cmm, reservas, clientes_unificados, ajustes, titulos, auditoria, config, meta, pncp, reme, oportunidades, prospeccao, erros, capag, badges


class SecurityHeadersMiddleware:
    """Cabeçalhos de segurança em TODA resposta HTTP.

    - X-Content-Type-Options: nosniff  — não adivinhar tipo MIME
    - X-Frame-Options: DENY            — recusa ser embutida em iframe
    - Referrer-Policy: no-referrer     — não vazar a URL para terceiros
    - Strict-Transport-Security        — só faz efeito sob HTTPS (o navegador
      ignora o header em HTTP puro); fica pronto para quando a API subir
      com TLS (uvicorn --ssl-* ou borda).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers", []))
                headers.setdefault(b"x-content-type-options", b"nosniff")
                headers.setdefault(b"x-frame-options", b"DENY")
                headers.setdefault(b"referrer-policy", b"no-referrer")
                headers.setdefault(
                    b"strict-transport-security",
                    b"max-age=31536000; includeSubDomains",
                )
                message["headers"] = list(headers.items())
            await send(message)

        await self.app(scope, receive, send_wrapper)


def _rate_limit_handler(request: Request, exc: RateLimitExceeded):
    """429 com Retry-After (contrato do pilar "rate limiting").

    Corrigido em 10/08/2026: o handler padrão do slowapi lê
    `request.app.state.limiter._inject_headers` — com `app.state.limiter`
    em None, exceder o limite devolvia 500. Aqui o 429 é garantido e o
    cliente recebe Retry-After para saber quando tentar de novo.
    """
    retry_after = getattr(exc, "retry_after", None)
    try:
        retry_after = int(retry_after)
    except (TypeError, ValueError):
        retry_after = None
    corpo = {
        "error": "Limite de requisições excedido. Tente novamente em instantes.",
        "retry_after": retry_after,
    }
    response = JSONResponse(corpo, status_code=429)
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_user_db()

    # O backend é obtido UMA vez, fora dos try/except seguintes.
    #
    # ATENÇÃO (corrigido em 30/07/2026): antes o `b = _gb()` ficava dentro do
    # primeiro `try/except: pass`. Se ele falhasse, `b` nunca era ligado e
    # TODOS os blocos seguintes estouravam com NameError — que os próprios
    # `except Exception: pass` engoliam. Resultado: views desagregadas, VACUUM
    # nunca rodando, links do PNCP nunca corrigidos, hashes nunca recalculados
    # e nenhuma mensagem no log dizendo isso. Falhar aqui tem de ser visível.
    b = None
    try:
        from app.deps import get_backend as _gb
        b = _gb()
    except Exception as e:
        print(f"ERRO CRÍTICO: backend não inicializou ({e}). "
              f"A API vai subir, mas as rotinas de manutenção foram puladas.")

    if b is not None:
        # Reagregação de views e VACUUM são operações SÍNCRONAS e pesadas
        # (dezenas de milhares de linhas, banco de 100 MB). Rodando direto
        # aqui, elas bloqueiam o event loop do asyncio: o processo aceita a
        # porta mas não responde a NENHUMA requisição até terminarem.
        # Vão para uma thread — a API sobe na hora e a manutenção acontece
        # em paralelo.
        import threading as _th

        def _manutencao_inicial():
            # Materialized views
            try:
                b.db.reagregar_vendas()
                b.db.reagregar_contratos()
            except Exception as e:
                print(f"Views: reagregação falhou ({e})")
            # VACUUM + ANALYZE (uma vez por dia)
            try:
                from datetime import datetime as _dt
                hoje_str = _dt.now().strftime('%Y-%m-%d')
                if b.db.get_meta('ultimo_vacuum', '') != hoje_str:
                    resultado = b.db.otimizar_banco()
                    if resultado.get('ok'):
                        b.db.set_meta('ultimo_vacuum', hoje_str)
                        print(f"VACUUM: {resultado.get('mensagem', '')}")
                    else:
                        print(f"VACUUM falhou: {resultado.get('mensagem', '')}")
            except Exception as e:
                print(f"VACUUM: não executado ({e})")
            # Conserta links do PNCP gravados com a rota antiga (/app/compras/ → 404).
            if MODULO("pncp"):
                try:
                    from services import pncp_service as _pncp
                    n = _pncp.corrigir_links(b.db)
                    if n:
                        print(f"PNCP: {n} link(s) corrigido(s).")
                except Exception as e:
                    print(f"PNCP: correção de links não executada ({e})")

        _th.Thread(target=_manutencao_inicial, daemon=True).start()

        # Recalcula os hashes de vendas pela fórmula canônica. Uma vez só,
        # marcado em app_meta. Thread separada porque são 66 mil UPDATEs:
        # rápido em disco local, mas em banco sobre pasta de rede chega a meio
        # minuto — e nada disso pode atrasar a subida do sistema.
        try:
            def _recalc():
                try:
                    r = b.db.recalcular_hashes_vendas()
                    if r.get("atualizados"):
                        print(f"Vendas: {r['atualizados']} hashes recalculados "
                              f"({r.get('hashes_repetidos', 0)} repetidos).")
                except Exception as e:
                    print(f"Vendas: recálculo de hashes adiado ({e})")

            _th.Thread(target=_recalc, daemon=True).start()
        except Exception as e:
            print(f"Vendas: recálculo de hashes não iniciado ({e})")

        # Monitor do PNCP: uma verificação por dia, em thread separada — a
        # inicialização não espera por ela. (Só se o módulo estiver ativo.)
        if MODULO("pncp"):
            try:
                from app.routers.pncp import iniciar_varredura_automatica
                if iniciar_varredura_automatica(b):
                    print("PNCP: verificação diária iniciada em segundo plano.")
            except Exception as e:
                print(f"PNCP: verificação diária não iniciada ({e})")

        # Backup diário. Era um script solto (`backup_auto.py`) que dependia de
        # um agendador externo do Windows — parou em 11/08/2026 e ninguém
        # soube, porque nada aqui dependia dele para funcionar. Um mês sem
        # backup enquanto o banco era alterado todo dia.
        # Agora segue a mesma disciplina das outras rotinas: uma vez por dia,
        # em thread separada, marcando o dia SÓ depois do sucesso — se falhar,
        # o próximo boot tenta de novo.
        try:
            from app.rotina_backup import iniciar_backup_diario
            if iniciar_backup_diario(b):
                print("Backup: rotina diária iniciada em segundo plano.")
        except Exception as e:
            print(f"Backup: rotina diária não iniciada ({e})")

        # Oportunidades: varre as moléculas prioritárias em todo o país, uma vez ao dia.
        if MODULO("oportunidades"):
            try:
                from app.routers.oportunidades import iniciar_varredura_automatica as _op_auto
                if _op_auto(b):
                    print("Oportunidades: varredura diária iniciada em segundo plano.")
            except Exception as e:
                print(f"Oportunidades: varredura diária não iniciada ({e})")

        # CAPAG: uma verificação por dia no CKAN do Tesouro (metadado leve).
        # A planilha (20+ MB) só é baixada de verdade quando o recurso lá
        # mudou desde a última vez — na prática, poucas vezes por ano
        # (o dataset é quadrimestral). Mesma receita de "já rodei hoje?" do
        # monitor do PNCP acima, para não checar de novo a cada reinício.
        if MODULO("prospeccao"):
            try:
                from datetime import datetime as _dt_capag

                def _capag_diario():
                    try:
                        from services import capag_service as _capag
                        r = _capag.verificar_atualizacao(b.db)
                        for tipo, info in r.items():
                            if info.get("atualizado"):
                                print(f"CAPAG: {tipo} atualizado "
                                      f"(referência {info.get('referencia', '?')}).")
                    except Exception as e:
                        print(f"CAPAG: verificação diária falhou ({e})")

                hoje_str = _dt_capag.now().strftime('%Y-%m-%d')
                if b.db.get_meta('capag_ultima_verificacao', '') != hoje_str:
                    # Marca antes de rodar: se a checagem falhar no meio, não
                    # insiste a cada reinício do sistema no mesmo dia.
                    b.db.set_meta('capag_ultima_verificacao', hoje_str)
                    _th.Thread(target=_capag_diario, daemon=True).start()
                    print("CAPAG: verificação diária iniciada em segundo plano.")
            except Exception as e:
                print(f"CAPAG: verificação diária não iniciada ({e})")

    app.state.backend = b
    yield


# Swagger/Redoc: desligados por padrão (a especificação completa da API não
# fica exposta na rede). Ative com ENABLE_DOCS=1 no .env — uso local de admin.
_docs_ativos = os.environ.get("ENABLE_DOCS", "").strip() == "1"

app = FastAPI(
    title=APP_TITLE,
    version=APP_VERSION,
    docs_url="/api/docs" if _docs_ativos else None,
    redoc_url="/api/redoc" if _docs_ativos else None,
    openapi_url="/api/openapi.json" if _docs_ativos else None,
    lifespan=lifespan,
)

# Aviso de escopo (achado B3/P2, 11/08/2026) — precisa rodar ANTES do GZip
# (mais "interno" na pilha de middlewares) para poder ler/reescrever o JSON
# em texto puro; se rodasse depois, o corpo já estaria comprimido.
app.add_middleware(AvisoEscopoMiddleware)

# GZip — comprime respostas JSON >500 bytes (70% menor)
app.add_middleware(GZipMiddleware, minimum_size=500)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

# Rate limiting central (pilar 11): o handler 429 usa app.state.limiter.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)

# ETag cache — 304 Not Modified quando conteúdo não mudou
app.add_middleware(ETagMiddleware)

# Headers de segurança — adicionado por último = mais externo (cobre tudo)
app.add_middleware(SecurityHeadersMiddleware)

# ── Núcleo (sempre ativos) ──
app.include_router(auth.router)
app.include_router(contratos.router)
app.include_router(relatorio.router)
app.include_router(vendas.router)
app.include_router(importar.router)
app.include_router(cmm.router)
app.include_router(reservas.router)
app.include_router(clientes_unificados.router)
app.include_router(ajustes.router)
app.include_router(titulos.router)
app.include_router(config.router)
app.include_router(meta.router)
app.include_router(badges.router)

# ── Módulos desligáveis por flag (ver app/flags.py e docs/MODULOS.md) ──
if MODULO("erros"):
    app.include_router(erros.router)
if MODULO("pncp"):
    app.include_router(pncp.router)
if MODULO("reme"):
    app.include_router(reme.router)
    app.include_router(reme.pca_router)
if MODULO("oportunidades"):
    app.include_router(oportunidades.router)
    app.include_router(oportunidades.produtos_router)
if MODULO("prospeccao"):
    app.include_router(prospeccao.router)
    app.include_router(capag.router)
if MODULO("auditoria"):
    app.include_router(auditoria.router)


@app.get("/api/health")
async def health():
    """Health check da API.

    Antes retornava `{"status": "ok"}` fixo — respondia "ok" mesmo com o banco
    inacessível ou corrompido, o que faz o endpoint inútil para monitoramento:
    ele só provava que o processo Python estava vivo.

    Agora consulta de fato o banco (COUNT barato numa tabela indexada) e
    reporta `degraded` quando o banco não responde, junto com tamanho do
    arquivo, data do último VACUUM e se o índice de busca FTS5 está ativo.

    CORRIGIDO em 11/08/2026 (auditoria independente, achado B6/P2): também
    reporta a saúde do backup automático (`backup_auto.py`). Antes, se a
    tarefa agendada do Windows parasse de rodar (ou falhasse), ninguém
    percebia até precisar restaurar e descobrir que o backup mais recente
    tinha dias — ficava em silêncio. Agora, se o último backup bem-sucedido
    tiver mais de 36h (a tarefa é diária, às 02:37 — 36h dá folga sem
    disparar falso alarme), o status vira `degraded`.
    """
    info = {"status": "ok", "version": APP_VERSION}
    b = getattr(app.state, "backend", None)
    if b is None:
        info["status"] = "degraded"
        info["db"] = "backend não inicializado"
        return info
    try:
        conn = b.db.get_read_connection()
        info["vendas"] = conn.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
        info["contratos"] = conn.execute("SELECT COUNT(*) FROM contratos").fetchone()[0]
        info["fts_ativo"] = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vendas_fts'"
        ).fetchone() is not None
        info["db_mb"] = round(b.db._get_db_size() / (1024 * 1024), 1)
        info["ultimo_vacuum"] = b.db.get_meta("ultimo_vacuum", "nunca")
        info["db"] = "ok"
    except Exception as e:
        info["status"] = "degraded"
        info["db"] = f"erro: {e}"

    info["backup"] = _status_backup()
    if info["backup"]["status"] != "ok":
        info["status"] = "degraded"
    return info


def _status_backup() -> dict:
    """Lê Backups/status.json (gravado por backup_auto.py) e avalia se o
    último backup bem-sucedido está recente o bastante."""
    import json as _json
    from datetime import datetime as _dt, timedelta as _timedelta

    caminho = Path(__file__).resolve().parents[3] / "Backups" / "status.json"
    if not caminho.exists():
        return {"status": "sem_dados", "mensagem": "nenhum backup_auto.py rodou ainda neste ambiente"}
    try:
        dados = _json.loads(caminho.read_text(encoding="utf-8"))
    except Exception as e:
        return {"status": "erro", "mensagem": f"status.json ilegível: {e}"}

    ultimo_sucesso = dados.get("ultimo_sucesso")
    if not ultimo_sucesso:
        return {"status": "nunca_teve_sucesso", "ultima_falha": dados.get("ultima_falha")}

    try:
        quando = _dt.fromisoformat(ultimo_sucesso)
    except Exception:
        return {"status": "erro", "mensagem": "ultimo_sucesso com formato inválido"}

    atraso = _dt.now() - quando
    resultado = {
        "status": "ok" if atraso <= _timedelta(hours=36) else "atrasado",
        "ultimo_sucesso": ultimo_sucesso,
        "horas_desde_ultimo_sucesso": round(atraso.total_seconds() / 3600, 1),
    }
    if dados.get("ultima_falha"):
        resultado["ultima_falha"] = dados["ultima_falha"]
    return resultado
