"""Pasta do sistema — a ÚNICA origem dos caminhos do RESERVA_WEB.

POR QUE EXISTE (29/10/2026, pedido do Luiz): o sistema não pode depender de
caminho fixo. Tem de continuar funcionando se a pasta mudar de lugar, for
renomeada ou for para outro computador com pastas de nomes diferentes.

A regra é uma só: tudo (dados.db, web_users.db, config.json, Onco+, Temp,
Backups, logs) fica na pasta onde ESTE arquivo está. Ela é descoberta pelo
próprio código, a cada execução — nunca escrita em lugar nenhum.

Antes havia quatro regras diferentes (caminho fixo no .env, "pasta de onde
o sistema foi aberto se tiver config.json", pasta do código...). Elas só
concordavam por coincidência; se o .env apontasse para outra pasta, o
sistema usava um banco e o backup copiava outro.

As variáveis ONCOPROD_DB / ONCOPROD_BASE / WEB_DB_PATH continuam existindo
só como porta técnica (testes e um eventual servidor). Valor relativo é
resolvido a partir desta pasta, nunca a partir da pasta de onde se abriu.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent


def na_raiz(valor) -> Path:
    """Caminho relativo -> relativo à pasta do sistema; absoluto fica igual."""
    p = Path(str(valor))
    return p if p.is_absolute() else RAIZ / p
