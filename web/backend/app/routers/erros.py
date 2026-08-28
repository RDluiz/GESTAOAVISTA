"""Endpoint de coleta de erros do frontend (pilar 8 — error reporting).

O front envia tickets estruturados (rota, usuário, versão do build, stack,
últimas ações, comentário opcional). Aqui eles são gravados em
logs/erros_reporte.jsonl — sem serviço externo, sem dependência nova.

Segurança:
- Só aceita requisições autenticadas (get_current_user).
- O corpo é limitado (max 64 KB).
- Rate limit de 30/min por IP (uma tela quebrada pode gerar muitos tickets).
- SANITIZAÇÃO (corrigida em 11/08/2026 — auditoria independente, achado
  P1/B7): antes o comentário deste arquivo dizia "sanitizados no front;
  aqui grava-se o que veio" — ou seja, a única barreira era o JavaScript
  do navegador, trivialmente contornável com uma requisição direta (não
  precisa nem de ferramenta especial, um `curl` com o token de qualquer
  usuário já basta). Testei isso na auditoria: enviei um JWT real, uma
  senha fictícia e CPF/CNPJ fictícios direto pelo corpo do POST e tudo foi
  gravado em texto puro no JSONL. Agora `_sanitizar()` roda no BACKEND,
  depois de qualquer sanitização que o front já faça — nunca confiar em
  cliente para dado que vai pro disco, é a mesma lição do fail-closed dos
  filtros de escopo.
"""
import json
import logging
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.deps import get_current_user
from app.erro_seguro import mensagem_erro_segura
from app.limiter import limiter

router = APIRouter(prefix="/api/erros", tags=["erros"])
logger = logging.getLogger("oncoprod.erros")

# Pasta de logs = raiz do projeto (mesma dos outros logs do sistema)
LOGS_DIR = Path(__file__).resolve().parents[4] / "logs"
ARQUIVO_REPORTE = LOGS_DIR / "erros_reporte.jsonl"


# ── Sanitização server-side (nunca confiar só no front) ────────────────────
_PADROES_SENSIVEIS = [
    # JWT (header.payload.signature em base64url — nosso token sempre
    # começa com "eyJ", que é o base64 de '{"').
    (re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"), "[JWT_REDIGIDO]"),
    # "Bearer <token>" em qualquer capitalização
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]{10,}"), "Bearer [REDIGIDO]"),
    # CNPJ (com ou sem máscara) — checar ANTES de CPF (14 dígitos vs 11)
    (re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b"), "[CNPJ_REDIGIDO]"),
    # CPF (com ou sem máscara)
    (re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b"), "[CPF_REDIGIDO]"),
    # Qualquer chave que CONTENHA senha/password/pwd/token/secret (ex.:
    # "senha_onco", "apiToken", "user_password") seguida de = ou : e um
    # valor — não exige que a palavra seja a chave inteira, porque nomes de
    # campo reais quase sempre têm prefixo/sufixo (ex.: senha_onco).
    (re.compile(r"(?i)\b(\w*(?:senha|password|pwd|passwd|token|secret)\w*)\s*[:=]\s*['\"]?[^\s'\",;]+"),
     r"\1=[REDIGIDO]"),
]


def _sanitizar(texto: str) -> str:
    """Aplica os padrões de redação acima. Roda em toda string livre que
    entra no ticket (mensagem, stack, comentário, ações)."""
    if not texto:
        return texto
    for padrao, substituicao in _PADROES_SENSIVEIS:
        texto = padrao.sub(substituicao, texto)
    return texto


class ReporteErro(BaseModel):
    mensagem: str = Field("", max_length=2000)
    stack: str = Field("", max_length=20000)
    rota: str = Field("", max_length=500)
    versao: str = Field("", max_length=100)
    usuario: str = Field("", max_length=100)
    acoes: list = Field(default_factory=list, max_length=20)
    comentario: str = Field("", max_length=4000)
    origem: str = Field("", max_length=50)  # erro_nao_tratado | boundary | reportar


@router.post("/")
@limiter.limit("30/minute")
def reportar_erro(
    request: Request,
    body: ReporteErro,
    current_user: dict = Depends(get_current_user),
):
    """Recebe um ticket de erro do front e grava em logs/erros_reporte.jsonl."""
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        registro = {
            "quando": json.dumps(__import__("datetime").datetime.now().isoformat(timespec="seconds")),
            "usuario_backend": current_user.get("username"),
            "mensagem": _sanitizar(body.mensagem[:2000]),
            "stack": _sanitizar(body.stack[:20000]),
            "rota": body.rota[:500],
            "versao": body.versao[:100],
            "usuario_front": body.usuario[:100],
            "acoes": [_sanitizar(str(a)[:200]) for a in (body.acoes or [])][:20],
            "comentario": _sanitizar(body.comentario[:4000]),
            "origem": body.origem[:50],
        }
        with open(ARQUIVO_REPORTE, "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        return {"ok": True}
    except Exception as e:
        logger.exception("Falha ao gravar reporte de erro")
        raise HTTPException(status_code=500, detail=f"Falha ao gravar reporte: {mensagem_erro_segura(e)}")
