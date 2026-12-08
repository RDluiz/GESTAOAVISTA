"""Token para testar a API: até 15 min, sai só na tela, nunca em disco.

07/12/2026 (Fase 3 da segurança). Até aqui o CLAUDE.md ensinava a gerar um
token de admin com `create_access_token({'sub': 'admin'})`: 60 min, sem
confirmação — e um desses serviu para conferir a tela na Fase 1. Desde a
Fase 3 o token precisa da versão da senha (`sv`) e aquele comando não
funciona mais; este script é o caminho.

Uso (da raiz do sistema):
    python scripts/token_teste.py admin               # pede confirmação; vale 15 min
    python scripts/token_teste.py admin --minutos 5   # de 1 a 15
    python scripts/token_teste.py admin --invalidar   # derruba JÁ todos os tokens do usuário

O token é a ÚNICA coisa que sai no stdout (perguntas e avisos vão para o
stderr), para ir direto numa variável do shell, sem passar por arquivo:
    TOKEN=$(python scripts/token_teste.py admin)      # digite "admin" e Enter
    curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/auth/me

Regras (procedimento completo no PROGRESSO.md, "Token de teste"):
- nunca grave o token em arquivo, log, commit, chamado ou mensagem;
- ele vence em até 15 min e não se renova (/api/auth/refresh recusa);
- para matá-lo antes, --invalidar incrementa a senha_versao do usuário, o que
  derruba também a sessão do navegador dele (precisa entrar de novo).
"""
import argparse
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
BACKEND = RAIZ / "web" / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _aviso(msg: str = "", fim: str = "\n") -> None:
    print(msg, end=fim, file=sys.stderr, flush=True)


def _confirmar(usuario: str, pergunta: str) -> bool:
    _aviso(pergunta)
    _aviso(f"Digite o nome do usuário ({usuario}) para confirmar: ", fim="")
    return sys.stdin.readline().strip() == usuario


def _ler_usuario(caminho: Path, nome: str) -> dict | None:
    # Só leitura: gerar token não grava nada no web_users.db.
    conn = sqlite3.connect(f"{caminho.as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        if "senha_versao" not in colunas:
            raise SystemExit("web_users.db ainda sem senha_versao: reinicie a API com o "
                             "código da Fase 3 (a migração cria a coluna) e rode de novo.")
        # CORRIGIDO em 07/12/2026 (Fase 4A-2): lia só a senha_versao, e o token
        # saía com ss=0; depois de um "Sair" do usuário (sessao_versao>0) ele
        # nascia recusado. Banco sem a coluna = 0, como em deps.usuario_do_token.
        campos = "username, role, senha_versao" + (", sessao_versao" if "sessao_versao" in colunas else "")
        row = conn.execute(f"SELECT {campos} FROM users "
                           "WHERE username = ? AND ativo = 1", (nome,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _invalidar(caminho: Path, nome: str) -> None:
    conn = sqlite3.connect(str(caminho))
    try:
        conn.execute("UPDATE users SET senha_versao = senha_versao + 1 WHERE username = ?", (nome,))
        conn.commit()
    finally:
        conn.close()


def main(argv=None) -> int:
    from app.config import WEB_DB_PATH
    from app.security import TOKEN_TESTE_MAX_MINUTOS, token_de_teste

    p = argparse.ArgumentParser(description="Token curto para testar a API (até 15 min).")
    p.add_argument("usuario")
    p.add_argument("--minutos", type=int, default=TOKEN_TESTE_MAX_MINUTOS,
                   help=f"de 1 a {TOKEN_TESTE_MAX_MINUTOS} (padrão {TOKEN_TESTE_MAX_MINUTOS})")
    p.add_argument("--invalidar", action="store_true",
                   help="derruba já todos os tokens do usuário (inclusive a sessão do navegador)")
    args = p.parse_args(argv)

    if not 1 <= args.minutos <= TOKEN_TESTE_MAX_MINUTOS:
        _aviso(f"--minutos vai de 1 a {TOKEN_TESTE_MAX_MINUTOS}.")
        return 2
    caminho = Path(WEB_DB_PATH)
    if not caminho.exists():
        _aviso(f"Banco de usuários não encontrado: {caminho}")
        return 2
    user = _ler_usuario(caminho, args.usuario)
    if not user:
        _aviso(f"Usuário '{args.usuario}' não existe ou está inativo.")
        return 2

    nome = user["username"]
    if args.invalidar:
        if not _confirmar(nome, f"Derrubar AGORA todos os tokens de '{nome}', inclusive a "
                                f"sessão aberta no navegador?"):
            _aviso("Não confirmado; nada mudou.")
            return 1
        _invalidar(caminho, nome)
        _aviso(f"Tokens de '{nome}' invalidados. Quem estava logado como '{nome}' entra de novo.")
        return 0

    if not _confirmar(nome, f"Token de TESTE para '{nome}' (papel {user['role']}), válido por "
                            f"{args.minutos} min. Quem tiver o texto age como esse usuário."):
        _aviso("Não confirmado; nenhum token gerado.")
        return 1
    token = token_de_teste(user, args.minutos)
    vence = (datetime.now() + timedelta(minutes=args.minutos)).strftime("%H:%M")
    print(token, flush=True)
    _aviso(f"Vale até {vence} e não se renova. Use direto na chamada; não grave em arquivo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
