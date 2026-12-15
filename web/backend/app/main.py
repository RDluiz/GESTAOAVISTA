"""
GESTÃO A VISTA Web API — FastAPI
Inicie com: uvicorn app.main:app --port 8000 --no-proxy-headers (ver app/limiter.py)
(só em 127.0.0.1, sem --reload; desenvolvimento: web/start_dev.bat)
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
from app.routers import auth, contratos, relatorio, vendas, importar, cmm, reservas, clientes_unificados, ajustes, titulos, auditoria, config, meta, pncp, reme, oportunidades, prospeccao, erros, capag, badges, kpi, mercado, moleculas, regras
from app.erro_seguro import erro_interno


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

    # Diz na janela QUAL banco está aberto (29/10/2026). Se um dia o sistema
    # abrir o arquivo errado (pasta copiada, variável esquecida), aparece
    # aqui na hora, em vez de passar meses invisível como em 31/07/2026.
    from app.config import WEB_DB_PATH as _web_db
    print(f"Pasta do sistema : {Path(__file__).resolve().parents[3]}")
    print(f"Banco em uso     : {b.db.db_path if b is not None else '(não abriu)'}")
    print(f"Usuários em uso  : {_web_db}")

    if b is not None:
        # Rotinas diárias (manutenção do banco, backup, varredura do PNCP,
        # Oportunidades, CAPAG). Desde 06/10/2026 (PLANO_ESCALA_100, etapa 2)
        # moram em app/rotinas.py, cada uma protegida por uma trava no banco
        # (app/trava_rotina.py) — duas cópias da API nunca rodam a mesma
        # varredura. Com AGENDADOR_EXTERNO=1 no .env, a API não dispara nada:
        # quem roda é `web/backend/agendador.py`, num horário fixo, todo dia.
        # O histórico de cada rotina (por que marca o dia antes/depois, o
        # backup que parou em 11/08/2026 etc.) está nos módulos de cada uma.
        from app import rotinas as _rotinas
        if _rotinas.agendador_externo():
            print("Rotinas diárias: a cargo do agendador separado (AGENDADOR_EXTERNO=1).")
        else:
            nomes = _rotinas.iniciar_no_boot(b)
            print(f"Rotinas diárias iniciadas em segundo plano: {', '.join(nomes)}.")

        _iniciar_aquecimento_selos(b)

    # Aviso de atualização do sistema (10/12/2026): só olha o GitHub de tempos em
    # tempos e avisa o admin; quem aplica é a abertura (scripts/atualizar_codigo.py).
    try:
        from app import verificador_codigo as _vc
        if _vc.iniciar() is not None:
            print(f"Verificação de atualização: a cada {_vc.horas_configuradas():g} h (só avisa).")
    except Exception as e:
        print(f"Verificação de atualização não iniciou ({e}); o sistema segue normal.")

    app.state.backend = b
    yield


#: Intervalo do aquecimento dos selos do PNCP (segundos). 0 desliga.
AQUECER_SELOS_S = int(os.environ.get("AQUECER_SELOS_S", "120") or 0)


def _iniciar_aquecimento_selos(b) -> None:
    """Mantém prontos os selos do PNCP da aba Contratos (17/11/2026).

    O log de rotas lentas mostrou /api/pncp/flags com mediana de 7,5 s: a
    montagem (16 mil selos) só acontecia quando alguém abria a tela, depois
    de cada reinício e de cada mudança nos dados. Aqui uma thread monta logo
    no boot e confere a cada `AQUECER_SELOS_S` se os dados mudaram (custa uma
    consulta de ~0,1 s; só remonta quando mudou). Um escopo por perfil:
    admin/supervisor (None) e o conjunto de UFs de cada consultor.
    """
    from app.flags import modulo_ativo
    if AQUECER_SELOS_S <= 0 or not modulo_ativo("pncp"):
        return
    import logging
    import threading
    import time as _t

    def _escopos():
        escopos, vistos = [None], set()
        try:
            from app.mapa import get_mapa_consultores
            for ufs in get_mapa_consultores().values():
                chave = tuple(sorted(u.upper() for u in (ufs or [])))
                if chave and chave not in vistos:
                    vistos.add(chave)
                    escopos.append(list(chave))
        except Exception:
            pass
        return escopos

    def _laco():
        _t.sleep(20)   # deixa o boot e as rotinas respirarem
        while True:
            try:
                from services import pncp_service as _p
                n = _p.aquecer_flags(b.db, _escopos())
                if n:
                    logging.getLogger("oncoprod.pncp").info(
                        "Selos do PNCP aquecidos: %s escopo(s) montado(s).", n)
            except Exception as e:  # noqa: BLE001 — aquecer nunca derruba a API
                logging.getLogger("oncoprod.pncp").warning("Aquecimento dos selos falhou: %s", e)
            _t.sleep(AQUECER_SELOS_S)

    threading.Thread(target=_laco, name="aquecer-selos", daemon=True).start()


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

# Rotas lentas no log (10/11/2026) — por último = mais externo: mede o tempo
# que o usuário sente, com GZip/ETag incluídos. Ver app/middleware_tempo.py.
from app.middleware_tempo import TempoMiddleware  # noqa: E402
app.add_middleware(TempoMiddleware)


@app.middleware("http")
async def conferir_versao_dados(request: Request, call_next):
    """Antes de atender, confere se outro processo mudou os dados (no máximo
    uma leitura do banco a cada 5 s por processo). PLANO_ESCALA_100, etapa 3."""
    if request.url.path.startswith("/api/"):
        from starlette.concurrency import run_in_threadpool
        from app.versao_dados import conferir
        try:
            await run_in_threadpool(conferir)
        except Exception:
            pass  # nunca derruba a requisição por causa do cache
    return await call_next(request)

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
app.include_router(regras.router)   # painel de Regras (11/11/2026) — núcleo, sem flag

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
if MODULO("kpi"):
    app.include_router(kpi.router)
if MODULO("mercado"):
    app.include_router(mercado.router)
if MODULO("moleculas"):
    app.include_router(moleculas.router)


async def _saude_completa():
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
    # 15/12/2026: último resultado da auditoria diária dos valores (só o admin chega aqui). Não muda o
    # "status": inconsistência de dado de fonte não é banco nem backup fora do ar.
    from services.auditoria_valores import ler_ultimo as _ultima_auditoria
    info["auditoria_valores"] = _ultima_auditoria()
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
        info["db"] = erro_interno(e, "health")

    info["backup"] = _status_backup()
    if info["backup"]["status"] != "ok":
        info["status"] = "degraded"
    # Fase 4 (07/12/2026): situação da atualização automática pelo GitHub. Não
    # mexe no "status": atualização parada não é banco nem backup fora do ar
    # (e a máquina de programação vive "divergente" até publicar).
    info["atualizacao"] = _status_atualizacao()
    from app.verificador_codigo import ler_disponivel
    info["atualizacao_disponivel"] = ler_disponivel()
    return info


@app.get("/api/health")
async def health(request: Request):
    """Health check: anônimo recebe só {"status"}; o resto, só admin.

    07/12/2026 (Fase 3, item 8): a rota é pública (os .bat esperam o 200 para
    saber que a API subiu) e devolvia contagens, tamanho do banco, versão e
    situação do backup a qualquer um. Agora isso só com token de admin.
    """
    info = await _saude_completa()
    if _admin_no_cabecalho(request):
        return info
    return {"status": info["status"]}


def _admin_no_cabecalho(request: Request) -> bool:
    from app.deps import usuario_do_token
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return False
    user = usuario_do_token(auth[7:].strip())
    return bool(user) and user.get("role") == "admin" and not user.get("deve_trocar_senha")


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
        return {"status": "erro", "mensagem": "status.json ilegível. " + erro_interno(e, "status.json do backup")}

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


# Gravado por scripts/atualizar_codigo.py a cada abertura do sistema.
_STATUS_ATUALIZACAO = Path(__file__).resolve().parents[3] / "logs" / "atualizacao_codigo.json"


def _status_atualizacao() -> dict:
    """Última atualização automática do código: resultado, quando e, se
    parou, o AVISO com o arquivo alterado que a travou (Fase 4, 07/12/2026).
    Só o admin chega aqui (ver health): nome de arquivo não vai ao anônimo."""
    import json as _json

    if not _STATUS_ATUALIZACAO.exists():
        return {"resultado": "sem_dados"}
    try:
        dados = _json.loads(_STATUS_ATUALIZACAO.read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            raise ValueError("não é um objeto JSON")
    except Exception as e:
        return {"resultado": "erro",
                "mensagem": "status ilegível. " + erro_interno(e, "status da atualização")}
    return dados


# ── Modo rápido: telas compiladas na mesma porta (SERVIR_TELAS=1) ──
# TEM de ficar no fim do arquivo: a rota coringa das telas pega qualquer GET
# que nenhuma rota da API pegou. Ver app/telas.py.
from app.telas import servir_telas_ativo, montar_telas  # noqa: E402

if servir_telas_ativo():
    montar_telas(app)
