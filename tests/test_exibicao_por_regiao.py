"""Coleta nacional, exibição pela região de quem está logado (decisão do Luiz, 18/11/2026).

Com as fontes cobrindo as 27 UFs, a aba Mercado (que não filtrava por região)
passaria a mostrar a um consultor da PB os dados de SP. Estes testes travam a regra."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "web" / "backend"))

from app.routers.mercado import UF_NENHUMA, restringir_ufs  # noqa: E402


def test_admin_ve_o_que_pediu():
    assert restringir_ufs("SP,PB", None) == "SP,PB"
    assert restringir_ufs("", None) == ""


def test_consultor_nao_ve_uf_de_fora():
    assert restringir_ufs("SP", ["PB", "RN"]) == UF_NENHUMA
    assert restringir_ufs("SP,PB", ["PB", "RN"]) == "PB"


def test_pedido_vazio_vira_a_regiao_inteira():
    assert restringir_ufs("", ["RN", "PB"]) == "PB,RN"


def test_plano_nacional_entra_como_extra():
    assert restringir_ufs("", ["PB"], ("BR",)) == "BR,PB"
    assert restringir_ufs("BR", ["PB"], ("BR",)) == "BR"
    assert restringir_ufs("BR", ["PB"]) == UF_NENHUMA


def test_consultor_sem_uf_nao_ve_nada():
    assert restringir_ufs("", []) == UF_NENHUMA
    assert restringir_ufs("PB", ["__SEM_ESCOPO__"]) == UF_NENHUMA


def test_toda_rota_de_leitura_do_mercado_com_uf_passa_pelo_filtro():
    """Guarda estática: rota GET de /api/mercado que recebe `uf` tem que chamar _uf(...)."""
    arvore = ast.parse((RAIZ / "web/backend/app/routers/mercado.py").read_text(encoding="utf-8"))
    sem_filtro = []
    for no in arvore.body:
        if not isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        e_get = any(isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "get" for d in no.decorator_list)
        recebe_uf = any(a.arg == "uf" for a in no.args.args)
        if not (e_get and recebe_uf):
            continue
        chama = any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_uf" for n in ast.walk(no))
        if not chama:
            sem_filtro.append(no.name)
    assert sem_filtro == []


def test_estoque_rs_some_para_quem_nao_ve_o_rs(monkeypatch):
    import asyncio
    from app.routers import mercado
    monkeypatch.setattr(mercado, "get_user_ufs", lambda user: ["PB", "RN"])
    r = asyncio.run(mercado.estoque_rs(principio_ativo="ATORVASTATINA", current_user={}, backend=None))
    assert r == {"oculto": True, "situacoes": []}
