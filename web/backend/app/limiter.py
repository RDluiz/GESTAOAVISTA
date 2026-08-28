"""Rate limiter central (slowapi) — UMA instância para a app inteira.

Bug corrigido em 10/08/2026: o router auth.py criava a própria instância de
Limiter e o main.py deixava `app.state.limiter = None`. O handler padrão do
slowapi chama `request.app.state.limiter._inject_headers(...)` — com None,
exceder o limite devolvia 500 em vez de 429, e sem `Retry-After` o cliente
não sabia quando tentar de novo.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

# key_func = IP de origem. Na LAN todos compartilham o IP do escritório —
# por isso os limites de login são conservadores e rotas sensíveis usam
# limites maiores. Quando houver autenticação, os limites por usuário
# entram no app (ver docs/SEGURANCA.md).
limiter = Limiter(key_func=get_remote_address)
