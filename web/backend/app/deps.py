"""FastAPI dependencies — injeção de usuário atual e instância de serviços."""
import logging
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from app.security import decode_token
from app.models.user import get_user_by_username
from app.escopo_aviso import sinalizar_fail_closed

logger = logging.getLogger("oncoprod.deps")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

# Cache da instância de BackendLogica (uma por processo)
_backend = None

def get_backend():
    global _backend
    if _backend is None:
        from services.backend import BackendLogica
        _backend = BackendLogica()
    return _backend



def get_backend_unsafe():
    """Retorna instÃ¢ncia de BackendLogica sem injeÃ§Ã£o de dependÃªncia do FastAPI.

    Usado internamente por app/mapa.py para acessar o banco de cache.
    Pode retornar None se o mÃ³dulo de serviÃ§os nÃ£o estiver disponÃ­vel.
    """
    global _backend
    if _backend is not None:
        return _backend
    try:
        from services.backend import BackendLogica
        _backend = BackendLogica()
        return _backend
    except Exception:
        return None


# Rotas que quem ainda deve trocar a senha pode chamar (Fase 3, item 8).
ROTAS_COM_TROCA_PENDENTE = frozenset({"/api/auth/change-password", "/api/auth/me",
                                      "/api/auth/logout"})


def usuario_do_token(token: str | None) -> dict | None:
    """Usuário ativo dono de um token válido, ou None (nunca levanta exceção).

    07/12/2026 (Fase 3, item 8): o token precisa trazer `sv` igual à
    `senha_versao` atual (trocar ou redefinir a senha derruba os tokens
    antigos) e `login_em` (início da sessão, para o teto da renovação). Token
    emitido antes disso não traz os dois e é recusado: todos logam de novo
    uma vez, e tokens de teste antigos morrem junto.

    07/12/2026 (Fase 3B, item d): o token também traz `ss`, a `sessao_versao`
    que o Sair incrementa. Token sem `ss` (emitido antes da 3B) conta como 0:
    vale até o primeiro Sair desse usuário, e ninguém precisa entrar de novo
    por causa da atualização."""
    payload = decode_token(token) if token else None
    if not payload or not payload.get("sub"):
        return None
    sv, login_em, ss = payload.get("sv"), payload.get("login_em"), payload.get("ss", 0)
    if not isinstance(sv, int) or not isinstance(login_em, (int, float)) or not isinstance(ss, int):
        return None
    user = get_user_by_username(payload["sub"])
    if (not user or int(user.get("senha_versao") or 0) != sv
            or int(user.get("sessao_versao") or 0) != ss):
        return None
    user["_sessao"] = {"login_em": int(login_em), "teste": bool(payload.get("teste"))}
    return user


def get_current_user(request: Request, token: str = Depends(oauth2_scheme)) -> dict:
    user = usuario_do_token(token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido ou expirado",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # 07/12/2026 (Fase 3, item 8): antes só a tela abria o aviso de troca
    # obrigatória; a API atendia tudo. Agora o servidor barra.
    if user.get("deve_trocar_senha") and request.url.path not in ROTAS_COM_TROCA_PENDENTE:
        raise HTTPException(status_code=403, detail="Troque a sua senha para continuar.")
    return user


def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Acesso restrito a administradores.")
    return current_user


def require_admin_ou_supervisor(current_user: dict = Depends(get_current_user)) -> dict:
    """Permite acesso a admin OU supervisor (Edir)."""
    if current_user.get("role") in ("admin", "supervisor"):
        return current_user
    raise HTTPException(status_code=403, detail="Acesso restrito a administradores ou supervisores.")


# Sentinela de "consultor sem escopo configurado" — nunca bate com uma UF
# real (todas têm 2 letras). Usado em vez de lista vazia [] para que
# qualquer checagem downstream escrita como `if ufs:` (verdadeiro/falso)
# continue filtrando por algo impossível, e não pule o filtro por engano
# (lista vazia é "falsy" em Python e algumas checagens usam `if ufs:` em
# vez de `if ufs is not None:` — ver P0-1 da auditoria de 11/08/2026).
SEM_ESCOPO_SENTINEL = "__SEM_ESCOPO__"


def get_user_setor(user: dict) -> str | None:
    """Retorna o setor do usuário consultor.

    - admin/supervisor → None (vê tudo)
    - consultor → nome do setor (ex: 'CLOVES')
    """
    role = user.get("role")
    if role in ("admin", "supervisor"):
        return None
    setor = (user.get("setor") or "").strip()
    if not setor:
        # CORRIGIDO em 06/10/2026 (PLANO_ESCALA_100, 5.1): consultor sem
        # setor devolvia None aqui — e None, em todo o código, quer dizer
        # "sem restrição" (igual admin). A tela de usuários oferecia
        # "— Sem restrição —" para consultor: a conta nascia vendo o país
        # inteiro. Agora é fail-closed, como setor não cadastrado.
        logger.warning(
            "get_user_setor: usuário '%s' (papel '%s') sem setor — "
            "bloqueando por fail-closed.", user.get("username"), role)
        sinalizar_fail_closed(f"usuário '{user.get('username')}' sem setor")
        return SEM_ESCOPO_SENTINEL
    return setor




def get_user_ufs(user: dict) -> list[str] | None:
    """Retorna as UFs que o usuário pode ver, ou None se acesso irrestrito.

    - admin/supervisor → None (vê tudo).
    - consultor com o setor cadastrado no mapa de consultores → lista de
      UFs (pode ser intencionalmente vazia — consultor só-com-clientes-
      específicos, ex. "ROBERTA" — o filtro por cliente é aplicado à parte
      em app/filtros.py::aplicar_filtro_consultor, que já falha fechado
      nesse caso).
    - consultor cujo setor NÃO está cadastrado no mapa → [SEM_ESCOPO_SENTINEL]
      (fail-closed). CORRIGIDO em 11/08/2026 (achado P0-1 da auditoria):
      antes devolvia None aqui, e None em toda a base do código significa
      "sem restrição" — um setor esquecido no config.json (aconteceu com
      DEBORAH e JAMILLE) dava acesso ao país inteiro, igual a um admin.
      Cadastre o consultor em config.json (chave "consultores") para ele
      voltar a enxergar dado.
    """
    setor = get_user_setor(user)
    if not setor:
        return None
    if setor == SEM_ESCOPO_SENTINEL:
        return [SEM_ESCOPO_SENTINEL]
    from app.mapa import get_mapa_consultores
    mapa = get_mapa_consultores()
    chave = setor.upper()
    if chave not in mapa:
        logger.warning(
            "get_user_ufs: setor '%s' não está cadastrado no mapa de "
            "consultores (config.json) — bloqueando por fail-closed. "
            "Antes desta correção isso dava acesso irrestrito.",
            chave,
        )
        sinalizar_fail_closed(f"setor '{chave}' não cadastrado no mapa de consultores")
        return [SEM_ESCOPO_SENTINEL]
    ufs = mapa.get(chave, [])
    return [u.upper() for u in ufs]


def clientes_proprios(user: dict) -> list[str] | None:
    """Fase 5 (09/12/2026). Os clientes do consultor SEM UF, ou None se o
    usuário não é desse tipo.

    - None → admin/supervisor, consultor COM UF, ou consultor sem setor
      cadastrado (fail-closed pelo `get_user_ufs`): o escopo é o de sempre.
    - lista → consultor só de clientes (ex.: ROBERTA, `get_user_ufs == []`):
      os clientes do consultor do TOKEN. Pode vir vazia (consultor sem cliente
      alocado): quem recebe a lista vazia não vê nada.

    Antes desta fase as telas de vendas, contratos, reservas, CMM, KPI e
    auditoria recortavam por `isin(UFs)`: com `[]` não sobrava linha nenhuma,
    e o consultor só de clientes via ZERO nelas. Nunca vem do `?consultor=`.
    """
    if user.get("role") in ("admin", "supervisor"):
        return None
    ufs = get_user_ufs(user)
    if ufs is None or len(ufs) != 0:
        return None
    from app.mapa import get_consultor_clientes
    setor = str(get_user_setor(user) or "").strip().upper()
    return list(get_consultor_clientes().get(setor, []))


def escopo_usuario(user: dict, consultor_param: str | None = None) -> tuple[str | None, list[str] | None]:
    """Resolve o escopo EFETIVO do usuário para uma requisição.

    A regra que fecha o furo de autorização por parâmetro (mudança de
    10/08/2026):

    - admin/supervisor (sem setor): usam o parâmetro do front
      (None = enxergam tudo).
    - consultor (com setor): o parâmetro do front é IGNORADO — o escopo
      SEMPRE é o próprio setor. Um `?consultor=OUTRO` forjado via DevTools
      não amplia nada.

    Retorna (setor_efetivo, ufs_efetivas). setor_efetivo é None para
    admin/supervisor; ufs_efetivas é None = irrestrito.
    """
    role = user.get("role")
    if role in ("admin", "supervisor"):
        return consultor_param or None, get_user_ufs(user)
    setor = get_user_setor(user)
    if setor == SEM_ESCOPO_SENTINEL:
        # Consultor sem setor. Antes de 06/10/2026 devolvia (None, None) —
        # que é o escopo de ADMIN (irrestrito). Agora não enxerga nada.
        return SEM_ESCOPO_SENTINEL, [SEM_ESCOPO_SENTINEL]
    return str(setor).strip().upper(), get_user_ufs(user)


def aplicar_filtro_consultor(df, col_consultor: str, setor: str | None) -> object:
    """Filtra por nome de consultor quando não existe coluna de UF.

    Títulos não guarda UF — guarda o nome cheio do vendedor ("LUIZ VERGILIO
    RAMOS DINIZ"), enquanto o setor do usuário é o primeiro nome ("LUIZ").
    Por isso a comparação é pela PRIMEIRA PALAVRA do nome, não pelo nome
    inteiro.

    CORRIGIDO em 11/08/2026 (auditoria independente, achado P1-2): antes a
    comparação era por PREFIXO de string (`nomes.str.startswith(alvo)`),
    o que faz um setor "ANA" casar com um vendedor "ANADIR MOREIRA" (ou um
    futuro setor "LUIZA" casar com títulos de "LUIZ ..."), vazando título
    de um consultor para outro. Hoje, com os setores reais cadastrados,
    isso não acontecia por coincidência — mas o mecanismo era latente e
    quebrava na próxima contratação com nome colidente. Comparar pela
    primeira palavra inteira resolve o caso real ("LUIZ" bate com "LUIZ
    VERGILIO ...") sem abrir a brecha de prefixo parcial.

    Linhas sem consultor preenchido ficam de fora para o consultor e visíveis
    para admin — na dúvida sobre a quem pertence o título, o consultor não vê.

    FAIL-CLOSED (mudança de 10/08/2026): se o setor está definido mas a
    coluna de consultor não existe no DataFrame, devolve VAZIO (antes
    devolvia o df inteiro — vazamento potencial).
    """
    if not setor or df is None or getattr(df, "empty", True):
        return df
    if col_consultor not in df.columns:
        logger.warning(
            "aplicar_filtro_consultor: coluna '%s' ausente com setor '%s' — "
            "devolvendo VAZIO (possível vazamento evitado).",
            col_consultor, setor,
        )
        sinalizar_fail_closed(f"coluna '{col_consultor}' ausente para setor '{setor}'")
        return df.iloc[:0]
    alvo = str(setor).strip().upper()
    nomes = df[col_consultor].fillna("").astype(str).str.strip().str.upper()
    primeira_palavra = nomes.str.split().str[0].fillna("")
    return df[primeira_palavra == alvo]


def aplicar_filtro_setor(df, col_uf: str, user_ufs: list[str] | None) -> object:
    """Aplica o filtro de setor no DataFrame, retornando o DataFrame filtrado.

    Se user_ufs for None (admin/supervisor), retorna o df original.
    Se user_ufs for uma lista, filtra apenas as UFs permitidas.

    FAIL-CLOSED (mudança de 10/08/2026): com UFs restritas mas coluna de UF
    ausente no DataFrame, devolve VAZIO (antes devolvia o df inteiro).
    """
    if user_ufs is None or df is None or df.empty:
        return df
    if col_uf not in df.columns:
        logger.warning(
            "aplicar_filtro_setor: coluna '%s' ausente com UFs restritas %s — "
            "devolvendo VAZIO (possível vazamento evitado).",
            col_uf, user_ufs,
        )
        sinalizar_fail_closed(f"coluna '{col_uf}' ausente com UFs restritas")
        return df.iloc[:0]
    mask = df[col_uf].astype(str).str.upper().str.strip().isin(user_ufs)
    return df[mask]
