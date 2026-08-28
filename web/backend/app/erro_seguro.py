"""Mensagem de erro segura para devolver ao cliente HTTP.

ADICIONADO em 11/08/2026 (auditoria independente, achado B10/P2): 33
rotas em 12 arquivos devolviam `str(e)` (a mensagem crua da exceção
Python) direto no `detail` do `HTTPException`. Para este sistema (10
usuários internos, sem exposição pública) isso não é uma vulnerabilidade
grave — mas mensagens de exceção do Python frequentemente incluem
caminho de arquivo absoluto (`C:\\Users\\<nome>\\...`), fragmento de SQL
ou nome de driver/biblioteca, informação que não precisa ir para quem
está do outro lado do HTTP. A regra list_users aqui: LOGAR o erro
completo no servidor (para depuração), devolver ao cliente uma versão
mais curta e sem caminho de arquivo local.
"""
import logging
import re

_logger = logging.getLogger("oncoprod.erros_api")

# Caminho estilo Windows (C:\Users\...) ou Unix (/home/...), para tirar do
# texto que volta ao cliente — mantém o resto da mensagem (que costuma ser
# operacionalmente útil, tipo "arquivo inválido" ou "coluna ausente").
_RE_CAMINHO = re.compile(r"[A-Za-z]:\\[^\s,;'\"]+|/(?:home|Users|mnt|sessions)/[^\s,;'\"]+")


def mensagem_erro_segura(e: Exception, limite: int = 300) -> str:
    """Loga a exceção completa e devolve uma versão curta, sem caminho de
    arquivo local, para usar em `HTTPException(detail=...)`."""
    try:
        _logger.exception("Erro tratado e devolvido ao cliente (versão resumida no detail)")
    except Exception:
        pass
    texto = str(e)
    texto = _RE_CAMINHO.sub("[caminho]", texto)
    if len(texto) > limite:
        texto = texto[:limite].rstrip() + "…"
    return texto
