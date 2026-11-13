"""O relator de erros não pode derrubar a tela de login (10/11/2026).

Visto no log do backend em 10/11/2026 ao abrir pelo iniciar_rapido.bat:
    GET / 200 → POST /api/erros/ 401 → GET /login 200 → POST /api/erros/ 401 → ...
sem fim. Causa: `main.jsx` chama `drenarFila()` no boot; com um ticket guardado
no localStorage e SEM token, o POST dá 401, o interceptor do `client.js` apaga
o token e manda para /login, a página recarrega e a fila (mantida pelo `break`)
é drenada de novo. O defeito é antigo; só aparece quando fila cheia e logout
coincidem.

Regra travada aqui (lida dos .js, como os outros test_frontend_*):
  1. `drenarFila` só envia com `oncoprod_token` presente — sem token, a fila
     fica guardada para depois do login;
  2. o envio de ticket marca a requisição com `semRedirect401`, e o interceptor
     NÃO faz logout/redirect para requisições com essa marca — relatar um erro
     nunca pode custar a sessão.
"""
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "web" / "frontend" / "src"
REPORTER = (SRC / "utils" / "errorReporter.js").read_text(encoding="utf-8")
CLIENT = (SRC / "api" / "client.js").read_text(encoding="utf-8")


def _corpo(texto, inicio):
    i = texto.index(inicio)
    return texto[i:texto.index("\n}", i)]


def test_drenar_fila_nao_envia_sem_token():
    corpo = _corpo(REPORTER, "export async function drenarFila()")
    pos_token = corpo.index("oncoprod_token")
    pos_post = corpo.index("api.post(")
    assert pos_token < pos_post, "o teste do token tem que vir ANTES do api.post"


def test_envio_de_ticket_e_marcado_para_nao_redirecionar():
    corpo = _corpo(REPORTER, "export async function drenarFila()")
    assert "semRedirect401: true" in corpo


def test_interceptor_respeita_a_marca():
    bloco = CLIENT[CLIENT.index("if (status === 401"):]
    bloco = bloco[:bloco.index("window.location.href = '/login'")]
    assert "semRedirect401" in bloco
