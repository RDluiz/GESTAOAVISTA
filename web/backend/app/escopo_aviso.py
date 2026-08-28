"""Sinalização de fail-closed do escopo para a UI.

ADICIONADO em 11/08/2026 (auditoria independente, achado B3/P2). A
inversão de fail-open para fail-closed (10/08/2026) resolveu o risco de
vazamento (coluna ausente ou escopo indisponível devolvia o país inteiro
antes; hoje devolve VAZIO). O efeito colateral é que "vazio porque o
filtro travou por segurança" fica indistinguível de "vazio porque não há
dado mesmo" — hoje isso só aparece no log do servidor
(`logger.warning(...)` em app/filtros.py e app/deps.py), que ninguém olha
em tempo real. Um consultor pode achar que não tem títulos/vendas quando
na verdade o sistema bloqueou por não conseguir aplicar o escopo dele —
e tomar decisão comercial com dado faltando, sem saber que está faltando.

Mecanismo: um `ContextVar` guarda um objeto MUTÁVEL (dict) por
requisição; as funções de filtro (`aplicar_filtro_consultor`,
`aplicar_filtro_setor`, `get_user_ufs`) marcam esse dict quando disparam
o fail-closed. `AvisoEscopoMiddleware` (em app/main.py) cria o dict antes
de processar a requisição e, depois, se o dict foi marcado, injeta um
campo `"aviso_escopo"` no corpo JSON da resposta — o front mostra isso
como um banner (ver Layout.jsx).

NOTA TÉCNICA — por que um dict mutável e não `ContextVar.set()` direto:
testado nesta revisão contra `starlette` 1.6.0: o `BaseHTTPMiddleware`
roda o handler numa task separada da task da própria função de
middleware, então uma reatribuição feita dentro do endpoint
(`var.set(...)`) NÃO é visível de volta no middleware depois do
`call_next()` — é uma limitação conhecida de contextvars com
BaseHTTPMiddleware. Só MUTAÇÃO de um objeto já referenciado (dict, lista)
atravessa essa fronteira, porque as duas tasks compartilham a mesma
referência de objeto. Testado e confirmado nesta revisão antes de usar em
produção.
"""
import contextvars

_estado: contextvars.ContextVar = contextvars.ContextVar("escopo_aviso_estado", default=None)


def iniciar_requisicao():
    """Chamado pelo middleware no início de cada requisição — cria um dict
    novo (isolado por requisição) e devolve o token para reset no `finally`."""
    return _estado.set({"disparado": False, "motivos": []})


def finalizar_requisicao(token) -> dict | None:
    """Chamado pelo middleware ao final — lê o estado acumulado e reseta o
    ContextVar (limpeza, evita reuso acidental entre requisições)."""
    estado = _estado.get()
    _estado.reset(token)
    return estado


def sinalizar_fail_closed(motivo: str) -> None:
    """Chamado pelas funções de filtro quando o fail-closed dispara.

    Silenciosamente não faz nada se não houver requisição HTTP em
    andamento (ex.: chamado a partir de um teste ou script standalone) —
    o mecanismo é só para a UI, nunca deve quebrar nada por conta própria.
    """
    d = _estado.get()
    if d is None:
        return
    d["disparado"] = True
    if motivo and motivo not in d["motivos"]:
        d["motivos"].append(motivo)


