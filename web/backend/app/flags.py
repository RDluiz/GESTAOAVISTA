"""Catálogo de módulos e feature flags (pilar 7 — versão mínima viável).

AVISO DE OVERENGINEERING (decisão de 10/08/2026): o sistema é pequeno e de
uma empresa — NÃO se constrói plataforma de plugin aqui. A fronteira mínima:

- cada capacidade já é um router do FastAPI (fronteira de módulo existe);
- cada módulo pode ser DESLIGADO por flag de ambiente, sem derrubar o resto;
- o catálogo vive em docs/MODULOS.md.

Flags por CLIENTE não se aplicam (é 1 empresa). Se um dia houver
multi-cliente, as flags viram dados por tenant no banco — não env vars.

Para desligar um módulo, defina no .env (ex.):
    MODULO_PNCP=0
"""
import os


def _ligado(chave: str) -> bool:
    return os.environ.get(chave, "1").strip() == "1"


MODULOS = {
    # Núcleo — nunca desligam (o resto depende deles)
    "auth": True,
    "contratos": True,
    "vendas": True,
    "relatorio": True,
    "importar": True,
    "cmm": True,
    "reservas": True,
    "clientes_unificados": True,
    "ajustes": True,
    "titulos": True,
    "config": True,
    "meta": True,
    # Error reporting — nunca desliga (pilar 8)
    "erros": True,
    # Desligáveis por flag
    "pncp": _ligado("MODULO_PNCP"),
    "oportunidades": _ligado("MODULO_OPORTUNIDADES"),
    "prospeccao": _ligado("MODULO_PROSPECCAO"),
    "reme": _ligado("MODULO_REME"),
    "auditoria": _ligado("MODULO_AUDITORIA"),
    "kpi": _ligado("MODULO_KPI"),
    # Aba Mercado — dados abertos dos estados (services/dados_publicos)
    "mercado": _ligado("MODULO_MERCADO"),
    # Ficha da molécula — marcas, onde vendemos, concorrência e preço (09/11/2026)
    "moleculas": _ligado("MODULO_MOLECULAS"),
}


def modulo_ativo(nome: str) -> bool:
    """True se o módulo está ligado. Módulo desconhecido = LIGADO (não
    derruba o sistema por um typo na flag)."""
    return MODULOS.get(nome, True)
