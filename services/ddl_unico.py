"""`garantir_tabela(s)` uma vez por banco em cada processo (10/11/2026).

POR QUE EXISTE
--------------
Cada serviço cria as próprias tabelas com `CREATE TABLE IF NOT EXISTS` /
`ALTER TABLE` condicional numa função `garantir_tabela(s)(db)`, e as rotas de
LEITURA chamam essa função a cada requisição. No log de 08/11/2026 isso deu
`database is locked` 9 vezes em `/mercado/status` e `/mercado/licitacoes`: a
leitura abria conexão, tentava escrever o esquema e esperava a coleta em
andamento. `dados_publicos/licitacoes.py` ganhou a própria marca em memória;
os outros nove serviços continuavam abrindo uma conexão de DDL por leitura.

REGRA
-----
A primeira chamada para um banco executa; as seguintes, no mesmo processo,
voltam na hora sem abrir conexão. Quem ESCREVE esquema de propósito (coleta,
migração, teste que recria tabela) passa `forcar=True`.
A marca é por (função, caminho do banco): o `db_vazio` de cada teste tem um
caminho próprio, e trocar de banco em runtime executa de novo. Objeto de banco
sem `db_path`/`caminho` não é memorizado (executa sempre).
Se a função levantar, nada é marcado — a próxima chamada tenta outra vez.
"""
from __future__ import annotations

import functools

_PRONTOS: set = set()


def uma_vez_por_banco(fn):
    @functools.wraps(fn)
    def embrulho(db, *args, forcar: bool = False, **kwargs):
        # Só memoriza por CAMINHO de banco. `id(db)` não serve: o Python
        # reaproveita o id depois que o objeto morre, e um banco novo passaria
        # por "já garantido" (visto na suíte em 10/11/2026). Sem caminho
        # conhecido, executa sempre — o comportamento de antes.
        caminho = getattr(db, "db_path", None) or getattr(db, "caminho", None)
        if not caminho:
            return fn(db, *args, **kwargs)
        chave = (fn.__module__, fn.__qualname__, str(caminho))
        if chave in _PRONTOS and not forcar:
            return None
        resultado = fn(db, *args, **kwargs)
        _PRONTOS.add(chave)
        return resultado
    return embrulho


def esquecer() -> None:
    """Zera as marcas (uso em teste ou depois de restaurar um backup)."""
    _PRONTOS.clear()
