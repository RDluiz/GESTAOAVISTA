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

07/12/2026 (Fase 3): o texto da exceção não sai mais do servidor, nem
encurtado: o cliente recebe "Erro interno (id xxxxxxxx)" e o log
(logs/sistema_AAAAMMDD.log) guarda o detalhe com o mesmo id.
"""
import logging
import secrets

_logger = logging.getLogger("oncoprod.erros_api")


def erro_interno(e: BaseException, onde: str = "") -> str:
    """Mensagem genérica com um id para o usuário; o detalhe vai só para o log.

    07/12/2026 (Fase 3, item 8): 39 rotas devolviam {"erro": str(e)} e outras
    devolviam o texto da exceção só sem o caminho (mensagem_erro_segura). Texto de
    exceção leva caminho, SQL, nome de tabela e de biblioteca; com acesso pela
    internet (túnel), ele não sai mais do servidor. O log leva o MESMO id, para
    achar o detalhe a partir do que o usuário viu na tela.
    """
    eid = secrets.token_hex(4)
    try:
        _logger.error("[erro %s] %s%s: %s", eid, f"{onde}: " if onde else "",
                      type(e).__name__, e, exc_info=e)
    except Exception:
        pass
    return f"Erro interno (id {eid}). O detalhe ficou no log do servidor."


def mensagem_erro_segura(e: Exception, limite: int = 300) -> str:
    """Mantida pelo nome (56 chamadas nas rotas, todas em `except Exception` → 500).

    Desde 07/12/2026 (Fase 3) devolve a mensagem genérica com id de
    `erro_interno`; antes devolvia o texto da exceção sem o caminho do arquivo.
    """
    return erro_interno(e)
