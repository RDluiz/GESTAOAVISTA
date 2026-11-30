"""/api/moleculas — ficha da molécula (pedido do Luiz, 09/11/2026).

Digita o princípio ativo e vê: marcas, onde vendemos (marca atual por UF e
órgão), laboratórios, concorrência com marca e preço, e próximas compras.
Só leitura; a regra de cada bloco está em services/molecula_ficha.py.

- GET /api/moleculas/sugestoes?q=   nomes para o campo de busca
- GET /api/moleculas/ficha?nome=    nossos dados (rápido)
- GET /api/moleculas/mercado?nome=  concorrência, preço, próximas compras
  Filtros (os dois): uf=PB,CE · consultor=LUIZ · esfera=E,M,F,X ·
  meses=12|24|36 (nossos) · meses_externos=0|6|12 (0 = desde 2025)

ESCOPO: consultor vê só o setor dele (UFs + clientes específicos) em TODOS
os blocos com UF, mesmo forjando ?consultor= (montar_filtro). Fail-closed:
setor não cadastrado não vê nada. O catálogo de marcas não tem UF e é
igual para todos.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from app.deps import get_backend, get_current_user
from app.erro_seguro import mensagem_erro_segura

logger = logging.getLogger("oncoprod.moleculas")

router = APIRouter(prefix="/api/moleculas", tags=["moleculas"])


def _svc():
    from services import molecula_ficha
    return molecula_ficha


@router.get("/sugestoes")
async def sugestoes(q: str = Query("", max_length=80),
                    current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    try:
        return {"itens": await run_in_threadpool(_svc().sugestoes, backend.db, q)}
    except Exception as e:
        logger.exception("Erro em /moleculas/sugestoes")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


def _lista(texto: str) -> list[str]:
    return [t.strip().upper() for t in str(texto or "").split(",") if t.strip()]


def montar_filtro(user: dict, uf: str = "", consultor: str = "", esfera: str = "",
                  meses: int = 36, meses_externos: int = 0):
    """Filtro da ficha a partir da tela, SEMPRE dentro do escopo do usuário.

    - consultor logado: `escopo_usuario` ignora o `?consultor=` e usa o setor
      dele — um parâmetro forjado não amplia nada;
    - admin/supervisor: o consultor escolhido recorta UFs + clientes
      específicos dele (mesma regra de app/filtros.py);
    - os estados marcados só ESTREITAM o que já era permitido.
    """
    from app.deps import escopo_usuario, get_user_ufs
    from app.mapa import get_consultor_clientes, get_mapa_consultores, get_todos_clientes_alocados
    pedido = (consultor or "").strip().upper()
    if pedido == "TODOS":
        pedido = ""
    setor, _ = escopo_usuario(user, pedido or None)
    permitidas = get_user_ufs(user)
    ufs = None if permitidas is None else set(permitidas)
    proprios, outros = set(), set()
    if setor:
        setor = str(setor).upper()
        ufs_setor = {u.upper() for u in get_mapa_consultores().get(setor, [])}
        ufs = ufs_setor if ufs is None else (ufs & ufs_setor)
        proprios = set(get_consultor_clientes().get(setor, []))
        outros = set(get_todos_clientes_alocados()) - proprios
    chips = set(_lista(uf)) or None
    if chips is not None:
        ufs = chips if ufs is None else (ufs & chips)
    esferas = {e for e in _lista(esfera) if e in ("E", "M", "F", "X")} or None
    from app.flags import modulo_ativo
    # com_kpi (25/11/2026): editais abertos × checklist do KPI só com o módulo KPI ligado
    return _svc().Filtro(ufs=ufs, ufs_chips=chips, esferas=esferas, meses_nossos=meses,
                         meses_externos=meses_externos or None, clientes_proprios=proprios,
                         clientes_outros=outros, com_kpi=modulo_ativo("kpi"))


@router.get("/ficha")
async def ficha(nome: str = Query(..., min_length=3, max_length=120),
                uf: str = Query("", max_length=200), consultor: str = Query("", max_length=60),
                esfera: str = Query("", max_length=20), meses: int = Query(36, ge=12, le=36),
                meses_externos: int = Query(0, ge=0, le=12),
                current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    f = montar_filtro(current_user, uf, consultor, esfera, meses, meses_externos)
    try:
        return await run_in_threadpool(_svc().ficha_nossa, backend.db, nome, None, None, f)
    except Exception as e:
        logger.exception("Erro em /moleculas/ficha")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


@router.get("/mercado")
async def mercado(nome: str = Query(..., min_length=3, max_length=120),
                  uf: str = Query("", max_length=200), consultor: str = Query("", max_length=60),
                  esfera: str = Query("", max_length=20), meses: int = Query(36, ge=12, le=36),
                  meses_externos: int = Query(0, ge=0, le=12),
                  current_user: dict = Depends(get_current_user), backend=Depends(get_backend)):
    f = montar_filtro(current_user, uf, consultor, esfera, meses, meses_externos)
    try:
        return await run_in_threadpool(_svc().ficha_mercado, backend.db, nome, None, None, f)
    except Exception as e:
        logger.exception("Erro em /moleculas/mercado")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
