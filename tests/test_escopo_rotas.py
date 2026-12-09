"""Escopo por consultor em TODAS as rotas GET de dados (Fase 2, 04/12/2026).

Banco temporário com três clientes-marcadores, um por linha de cada tabela:

  VISPB  — cliente na UF PB, o setor do LUIZ;
  ROBCLI — cliente exclusivo da ROBERTA, consultora SEM UF (só clientes), em SP;
  SPSECR — cliente da UF SP, setor da ANA;
  PBEXCL — cliente da UF PB alocado ao MARCOS (também PB), só na
           inadimplência: o LUIZ vê esse título (decisão de 04/12/2026).

Cada rota GET de /api é chamada como LUIZ (consultor de outra UF) e como
ROBERTA (lista de UFs vazia, `[]`). Nenhuma resposta pode trazer marcador de
fora do escopo. Antes desta fase, `if ufs_permitidas:` tratava `[]` como "sem
filtro" — a ROBERTA via o país inteiro (e podia apagar a prospecção nacional).

Regra única (a mesma de app/filtros.py::aplicar_filtro_consultor):
  None (admin/supervisor) → sem filtro;
  [] (consultor só de clientes) → os clientes do consultor do TOKEN — nunca
  "sem filtro" e nunca "nada": a ROBERTA continua vendo os clientes dela.

A rede fica bloqueada (rotas que consultam o PNCP ao vivo falham na hora) e
nenhuma rota de Outlook/MobileLink é chamada. O dados.db real nunca é aberto:
ONCOPROD_DB aponta para o banco temporário e o singleton de app.deps também.
"""
import io
import json
import time

import pandas as pd
import pytest

_APP_OK = True
try:
    from fastapi.routing import APIRoute
    from fastapi.testclient import TestClient
    from app.main import app
    from app import deps as app_deps
    from app import mapa as app_mapa
except Exception:  # pragma: no cover — sem SECRET_KEY o app não importa
    _APP_OK = False

pytestmark = pytest.mark.skipif(not _APP_OK, reason="app indisponível (SECRET_KEY/.env)")

PB, ROB, SP = "VISPB", "ROBCLI", "SPSECR"
PBX, CLIENTE_PBX = "PBEXCL", "PBEXCL HOSPITAL"
CLIENTE = {PB: "VISPB HOSPITAL", ROB: "ROBCLI HOSPITAL", SP: "SPSECR HOSPITAL"}
UF_DO = {PB: "PB", ROB: "SP", SP: "SP"}
NUM = {PB: 1, ROB: 2, SP: 3}
#: CNPJs sem prefixo em comum: rota que expõe só CNPJ/chave (ex.: as flags do
#: PNCP) também é pega, não só a que mostra o nome do cliente.
CNPJ = {PB: "22222222000122", ROB: "33333333000133", SP: "44444444000144"}
CONTRATO = {m: f"C-{UF_DO[m]}-{NUM[m]}" for m in (PB, ROB, SP)}

USUARIOS = {
    "LUIZ": {"username": "luiz", "role": "consultor", "setor": "LUIZ", "ativo": 1},
    "ROBERTA": {"username": "roberta", "role": "consultor", "setor": "ROBERTA", "ativo": 1},
}
ADMIN = {"username": "adm", "role": "admin", "setor": None, "ativo": 1}


def _rastros(m):
    return (m, CNPJ[m], CONTRATO[m])


#: o que cada perfil NÃO pode receber: nome, CNPJ e contrato de fora do escopo
PROIBIDOS = {"LUIZ": _rastros(ROB) + _rastros(SP),
             "ROBERTA": _rastros(PB) + _rastros(SP) + (PBX,)}

#: GET que não devolvem dado de UF/cliente, ou que tocam sistema externo
#: (Outlook via COM, MobileLink via Playwright) — chamá-las num teste abriria
#: programas nesta máquina.
FORA = {
    "/api/auth/me", "/api/health",
    "/api/reservas/outlook_disponivel", "/api/titulos/outlook_disponivel",
    "/api/auditoria/outlook_disponivel", "/api/vendas/mobilelink_disponivel",
}

#: valores para parâmetros obrigatórios; os identificadores apontam para o
#: registro de SP (SPSECR) — pedir o id de outro setor também não pode vazar.
VALORES = {
    "contrato_nro": f"C-SP-{NUM[SP]}",
    "mes_ano": "2026-01",
    "termo": "RITUXIMABE",
    "cod_sap": f"SAP-{NUM[SP]}",
    "titulo": f"T-{NUM[SP]}",
    "ndoc": f"90000{NUM[SP]}",
    "chave": f"{CNPJ[SP]}|RITUXIMABE",
    "numero_controle": f"{CNPJ[SP]}-1-00000{NUM[SP]}/2026",
    "principio_ativo": "RITUXIMABE",
    "orgao": CLIENTE[SP],
    "q": "RITUXIMABE",
    "aba": "cl",
    "uf": "SP",
    "nome": "RITUXIMABE",
}


def _rotas_get():
    if not _APP_OK:
        return []
    return [r for r in app.routes
            if isinstance(r, APIRoute) and "GET" in r.methods
            and r.path.startswith("/api/") and r.path not in FORA]


def _obrigatorio(param) -> bool:
    """O parâmetro de query é obrigatório?

    CORRIGIDO em 08/12/2026 (Fase 4A-3): lia `param.required`, atributo do
    ModelField interno do FastAPI, que sumiu na 0.133 (144 falhas aqui). A
    leitura passa pelo FieldInfo do pydantic (`is_required()`, API pública),
    de onde o FastAPI tirava o `required`. Reserva: sem `field_info` (FastAPI
    antigo), vale o `required` de antes."""
    info = getattr(param, "field_info", None)
    if info is not None and hasattr(info, "is_required"):
        return info.is_required()
    return bool(param.required)


def _faltando(resp) -> list[str]:
    """Parâmetros de query que o FastAPI acusou como ausentes (HTTP 422)."""
    if resp.status_code != 422:
        return []
    try:
        erros = resp.json().get("detail") or []
    except ValueError:
        return []
    return [str(e["loc"][-1]) for e in erros
            if isinstance(e, dict) and e.get("type") == "missing"
            and list(e.get("loc") or [])[:1] == ["query"]]


def _url(rota) -> str:
    caminho = rota.path
    for p in rota.dependant.path_params:
        caminho = caminho.replace("{" + p.name + "}", str(VALORES.get(p.name, "x")))
    obrig = [p.name for p in rota.dependant.query_params if _obrigatorio(p)]
    if obrig:
        caminho += "?" + "&".join(f"{n}={VALORES.get(n, 'x')}" for n in obrig)
    return caminho


def _texto(resp) -> str:
    """Corpo como texto — planilha (exportação) é aberta e convertida."""
    tipo = resp.headers.get("content-type", "")
    if "spreadsheet" in tipo or "excel" in tipo:
        try:
            abas = pd.read_excel(io.BytesIO(resp.content), sheet_name=None)
            return "\n".join(df.to_string() for df in abas.values())
        except Exception:
            return resp.text
    return resp.text


# ── cenário ────────────────────────────────────────────────────────────────

def _semear(b) -> None:
    from services import kpi_processos
    db = b.db
    # Banco novo nasce com os consultores do config.json (database.py): o
    # cenário precisa só dos três abaixo.
    conn = db.get_connection()
    try:
        conn.execute("DELETE FROM consultores")
        conn.commit()
    finally:
        conn.close()
    db.criar_consultor("LUIZ", ufs=["PB"], clientes=[])
    db.criar_consultor("ANA", ufs=["SP"], clientes=[])
    db.criar_consultor("ROBERTA", ufs=[], clientes=[CLIENTE[ROB]])
    db.criar_consultor("MARCOS", ufs=["PB"], clientes=[CLIENTE_PBX])
    kpi_processos.garantir_tabelas(db)

    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO inadimplencia (cod_sap, titulo, cliente, uf, consultor, vencimento, valor, "
            "perda, recuperacao, empenho, mes, dias_atraso) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("SAP-4", "T-4", CLIENTE_PBX, "PB", "MARCOS X", "2026-01-10", 100.0, 25.0, 0.0,
             "2026NE000004", "Janeiro", 30))
        conn.commit()
    finally:
        conn.close()

    conn = db.get_connection()
    try:
        for m, cli in CLIENTE.items():
            uf, n = UF_DO[m], NUM[m]
            cnpj = CNPJ[m]
            conn.execute(
                "INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, data_contrato, vigencia, "
                "item, descricao, principio_ativo, laboratorio, qtd_contratada, valor_unt, vl_total, "
                "saldo, representante) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"C-{uf}-{n}", cnpj, cli, uf, "2026-01-10", "2027-12-31", "1",
                 "RITUXIMABE 500MG", "RITUXIMABE", "ROCHE", 100, 10.0, 1000.0, 500, f"REP {m}"))
            conn.execute(
                "INSERT INTO vendas (data_emissao, produto, laboratorio, quantidade, valor_total, "
                "cliente, uf, arquivo_origem, hash_registro, numero_nf, serie_nf, empenho, contrato) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("2026-01-15", "RITUXIMABE 500MG", "ROCHE", 10, 100.0, cli, uf, "t.xlsx",
                 f"hash-{n}", f"10{n}", "1", f"2026NE00000{n}", f"C-{uf}-{n}"))
            conn.execute(
                "INSERT INTO titulos (ndoc, cliente, nome, supervisor, representante, status, "
                "montante, venc_liq, data_doc) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"90000{n}", f"CLI{n}", cli, "SUP", f"{'LUIZ' if m == PB else ('ROBERTA' if m == ROB else 'ANA')} X",
                 "ABERTO", 100.0, "2026-01-30", "2026-01-01"))
            conn.execute(
                "INSERT INTO inadimplencia (cod_sap, titulo, cliente, uf, consultor, vencimento, valor, "
                "perda, recuperacao, empenho, mes, dias_atraso) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"SAP-{n}", f"T-{n}", cli, uf,
                 {PB: "LUIZ X", ROB: "ROBERTA X", SP: "ANA X"}[m],
                 "2026-01-10", 100.0, 50.0, 0.0, f"2026NE00000{n}", "Janeiro", 30))
            conn.execute(
                "INSERT INTO inadimplencia_pagos (cod_sap, titulo, cliente, uf, consultor, vencimento, "
                "valor, empenho, mes) VALUES (?,?,?,?,?,?,?,?,?)",
                (f"SAP-P{n}", f"TP-{n}", cli, uf, "X", "2026-01-10", 10.0, f"2026NE00000{n}", "Janeiro"))
            controle = f"{cnpj}-1-00000{n}/2026"
            conn.execute(
                "INSERT INTO pncp_cruzamentos (cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente, "
                "numero_controle, numero_item, orgao_pncp, uf_pncp, objeto, status, data_publicacao, "
                "visto, primeira_vez_em, data_varredura) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cnpj, "RITUXIMABE", cli, uf, controle, "1", cli, uf, f"Compra {cli}", "CONCORRENTE",
                 "2026-11-01", 0, "2026-11-20 10:00:00", "2026-11-20 10:00:00"))
            conn.execute(
                "INSERT INTO pncp_prospeccao (numero_controle, principio_ativo, tipo, cnpj_orgao, orgao, "
                "uf, objeto, data_publicacao, visto, primeira_vez_em, data_varredura) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (controle, "RITUXIMABE", "contrato", cnpj, cli, uf, f"Prospecção {cli}",
                 "2026-11-01", 0, "2026-11-20 10:00:00", "2026-11-20 10:00:00"))
            conn.execute(
                "INSERT INTO pncp_oportunidades (numero_controle, principio_ativo, cnpj_orgao, orgao, uf, "
                "objeto, encerramento_proposta, data_publicacao, visto, primeira_vez_em, data_varredura) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (controle, "RITUXIMABE", cnpj, cli, uf, f"Oportunidade {cli}", "2099-12-31",
                 "2026-11-01", 0, "2026-11-20 10:00:00", "2026-11-20 10:00:00"))
            conn.execute(
                "INSERT INTO pncp_pca (cnpj_orgao, orgao, uf, ano, sequencial, numero_item, descricao, "
                "principio_ativo, quantidade, valor_unitario, valor_total, data_importacao) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (cnpj, cli, uf, 2026, 1, n, f"RITUXIMABE {cli}", "RITUXIMABE", 10, 10.0, 100.0,
                 "2026-11-20"))
            conn.execute(
                "INSERT INTO kpi_checklist (chave, codigo, seq_norm, cliente, uf, produto, "
                "status_checklist, valor_total, ativo) VALUES (?,?,?,?,?,?,?,?,1)",
                (f"CK{n}|1", f"CK{n}", "1", cli, uf, "RITUXIMABE 500MG", "Proposta", 0.0))
        conn.execute("INSERT INTO kpi_cargas (carimbo, status) VALUES ('teste-escopo', 'ok')")
        conn.commit()
    finally:
        conn.close()

    db.reagregar_vendas()
    db.reagregar_contratos()
    db.salvar_dataframe(pd.DataFrame([
        {"UF": UF_DO[m], "CLIENTE": cli, "PRODUTO": "RITUXIMABE 500MG", "QTD": 1,
         "STATUS": "RESERVADO", "CONTRATO": f"C-{UF_DO[m]}-{NUM[m]}", "DATA": "01/12/2026"}
        for m, cli in CLIENTE.items()]), "cache_reservas")
    auditoria = {"total": 3, "data_auditoria": "04/12/2026", "data_hora": "2026-12-04 10:00",
                 "dados": [{"DATA": "01/12/2026",
                            "REMETENTE": f"compras@saude.{UF_DO[m].lower()}.gov.br",
                            "EMPENHO ACHADO": f"2026NE00000{NUM[m]}",
                            "ASSUNTO": f"Empenho {cli}", "ORIGEM": "teste"}
                           for m, cli in CLIENTE.items()]}
    db.salvar_dataframe(pd.DataFrame([{"json_payload": json.dumps(auditoria)}]), "cache_auditoria")


def _limpar_caches() -> None:
    """Caches de processo não sabem de qual banco vieram: entre testes, limpa."""
    from app import versao_dados
    for modulo, nome in versao_dados.INVALIDADORES:
        try:
            alvo = __import__(modulo, fromlist=["x"])
            for parte in nome.split("."):
                alvo = getattr(alvo, parte)
            alvo()
        except Exception:
            pass
    try:
        from services import pncp_service
        pncp_service.invalidar_cache_flags()
    except Exception:
        pass
    try:
        from app.routers import reservas
        with reservas._reservas_lock:
            reservas._reservas_cache.update({"sig": None, "df": None})
    except Exception:
        pass
    try:
        from app.routers import badges
        with badges._mapa_empenho_lock:
            badges._mapa_empenho_cache.update({"ref": None, "mapa": None})
    except Exception:
        pass


@pytest.fixture(scope="module")
def cenario(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        base = tmp_path_factory.mktemp("escopo_rotas")
        mp.setenv("ONCOPROD_DB", str(base / "dados.db"))

        # Rede: bloqueada no adaptador do `requests` (o cliente do PNCP e os
        # portais usam requests). No socket não dá: no Windows o laço do
        # asyncio do TestClient abre um par de sockets internos.
        import requests

        def _sem_rede(*_a, **_k):
            raise requests.exceptions.ConnectionError("rede bloqueada no teste de escopo")
        mp.setattr(requests.adapters.HTTPAdapter, "send", _sem_rede)
        mp.setattr(time, "sleep", lambda *_a, **_k: None)

        from services.backend import BackendLogica
        b = BackendLogica()
        _semear(b)
        # app/mapa.py busca o backend por get_backend_unsafe() (fora da injeção
        # do FastAPI): sem isto, abriria o dados.db de produção.
        mp.setattr(app_deps, "_backend", b)
        app.dependency_overrides[app_deps.get_backend] = lambda: b
        _limpar_caches()
        yield b
    finally:
        app.dependency_overrides.pop(app_deps.get_backend, None)
        app.dependency_overrides.pop(app_deps.get_current_user, None)
        _limpar_caches()
        mp.undo()


def _get(perfil: str, url: str):
    app.dependency_overrides[app_deps.get_current_user] = lambda: USUARIOS[perfil]
    return TestClient(app).get(url)


# ── testes ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("perfil", ["LUIZ", "ROBERTA"])
@pytest.mark.parametrize("rota", _rotas_get(), ids=lambda r: r.path)
def test_rota_nao_devolve_dado_de_fora_do_escopo(cenario, rota, perfil):
    url = _url(rota)
    r = _get(perfil, url)
    # Fase 4A-3 (08/12/2026): a URL tem de passar da validação do FastAPI. Com
    # parâmetro obrigatório faltando, a rota devolve 422 sem dado nenhum, e o
    # "não vazou" passaria sem ter olhado a rota.
    assert not _faltando(r), f"GET {url}: faltou {_faltando(r)} (leitura do obrigatório quebrada?)"
    vazou = [m for m in PROIBIDOS[perfil] if m in _texto(r)]
    assert not vazou, f"{perfil} recebeu {vazou} em GET {url} (HTTP {r.status_code})"


#: Rotas corrigidas nesta fase: antes a ROBERTA via o país inteiro; agora vê só
#: os clientes dela — e o LUIZ continua vendo a UF dele.
ROTAS_CORRIGIDAS = [
    "/api/titulos/inadimplencia",
    "/api/titulos/inadimplencia/risco",
    "/api/titulos/inadimplencia/clientes-risco",
    "/api/pncp/cruzamentos",
    "/api/pncp/novidades",
    "/api/pncp/monitor",
    "/api/pca/",
    "/api/oportunidades/",
    "/api/prospeccao/",
    "/api/prospeccao/por_orgao?principio_ativo=RITUXIMABE",
    "/api/vendas/dashboard",
]
#: Rotas que JÁ mostravam à ROBERTA só os clientes dela (medido em 04/12/2026
#: contra o código anterior a esta fase): ela tem de continuar vendo.
ROTAS_QUE_JA_MOSTRAVAM = [
    "/api/relatorio/",
    "/api/moleculas/ficha?nome=RITUXIMABE",
    "/api/moleculas/mercado?nome=RITUXIMABE",
]


@pytest.mark.parametrize("url", ROTAS_QUE_JA_MOSTRAVAM + ROTAS_CORRIGIDAS)
def test_consultor_sem_uf_continua_vendo_os_proprios_clientes(cenario, url):
    _limpar_caches()
    assert ROB in _texto(_get("ROBERTA", url))


@pytest.mark.parametrize("url", ROTAS_CORRIGIDAS)
def test_consultor_com_uf_continua_vendo_a_propria_uf(cenario, url):
    _limpar_caches()
    assert PB in _texto(_get("LUIZ", url))


#: as três rotas da inadimplência: lista (com os totais), risco e clientes-risco
ROTAS_INAD = ROTAS_CORRIGIDAS[:3]


def test_inadimplencia_do_consultor_com_uf_e_a_uf_inteira(cenario):
    """DECISÃO do Luiz (04/12/2026): o consultor COM UF vê todos os títulos
    das UFs dele, inclusive de cliente alocado a outro consultor da mesma UF
    (o PBEXCL é do MARCOS, também PB). A primeira versão da regra aplicava a
    exclusividade e tirava esse título da lista, dos totais, do risco e dos
    clientes-risco. O `?consultor=` da URL segue ignorado: vale o token."""
    for url in ROTAS_INAD + [ROTAS_INAD[0] + "?consultor=ANA", ROTAS_INAD[1] + "?consultor=ANA"]:
        _limpar_caches()
        texto = _texto(_get("LUIZ", url))
        assert PB in texto and PBX in texto, url
        vazou = [m for m in PROIBIDOS["LUIZ"] if m in texto]
        assert not vazou, f"LUIZ recebeu {vazou} em GET {url}"
    lista = _get("LUIZ", ROTAS_INAD[0]).json()
    assert (lista["total"], lista["totais"]["perda"]) == (2, 75.0)
    assert _get("LUIZ", ROTAS_INAD[1]).json()["total"] == 2


def test_inadimplencia_do_consultor_sem_uf_continua_so_com_os_clientes_dele(cenario):
    for url in ROTAS_INAD:
        _limpar_caches()
        texto = _texto(_get("ROBERTA", url))
        assert ROB in texto, url
        vazou = [m for m in PROIBIDOS["ROBERTA"] if m in texto]
        assert not vazou, f"ROBERTA recebeu {vazou} em GET {url}"
    lista = _get("ROBERTA", ROTAS_INAD[0] + "?consultor=LUIZ").json()
    assert (lista["total"], lista["totais"]["perda"]) == (1, 50.0)


def test_dashboard_nao_serve_ao_consultor_o_cache_do_admin(cenario):
    """A chave do cache era `hash(frozenset(user_ufs or []))`: admin (None) e
    consultor sem UF ([]) caíam na MESMA chave, e a leitura vinha antes do
    filtro de setor — quem abria depois do admin recebia o dashboard nacional."""
    _limpar_caches()
    app.dependency_overrides[app_deps.get_current_user] = lambda: ADMIN
    nacional = TestClient(app).get("/api/vendas/dashboard").text
    assert SP in nacional and PB in nacional  # controle: o admin vê o país
    r = _get("ROBERTA", "/api/vendas/dashboard")
    vazou = [m for m in PROIBIDOS["ROBERTA"] if m in _texto(r)]
    assert not vazou, f"ROBERTA recebeu {vazou} do cache do admin"


def test_delete_da_prospeccao_e_so_admin_ou_supervisor(cenario):
    for perfil in USUARIOS:
        app.dependency_overrides[app_deps.get_current_user] = lambda p=perfil: USUARIOS[p]
        assert TestClient(app).delete("/api/prospeccao/").status_code == 403
    conn = cenario.db.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0] == 3
    finally:
        conn.close()


def test_gate_checa_rota_so_delete_sem_autenticacao():
    """audit_gate.py: `if not methods or "GET" not in methods and "POST" not in
    methods` (and/or sem parênteses) pulava as rotas só PUT/DELETE — uma
    destrutiva sem login passava no gate. CORRIGIDO em 04/12/2026."""
    import audit_gate
    antes = list(app.router.routes)
    app.add_api_route("/api/__teste_gate_so_delete", lambda: {"ok": True}, methods=["DELETE"])
    try:
        assert audit_gate.auditar_rotas() is False
    finally:
        app.router.routes[:] = antes


# ── Fase 5 (09/12/2026): consultor sem UF vê os PRÓPRIOS clientes em todas as telas ──
#
# Medido em 09/12/2026 contra o código anterior: para a ROBERTA (lista de UFs
# vazia) vendas, contratos, reservas, CMM, KPI e a auditoria devolviam ZERO —
# o recorte por `isin(UFs)` com lista vazia não deixa linha nenhuma. DECISÃO do
# Luiz (07/12/2026): ela passa a ver os clientes dela nessas telas, pela mesma
# regra das telas do PNCP (aplicar_filtro_consultor: clientes do consultor do
# TOKEN). O consultor COM UF e o admin não mudam.
ROTAS_LISTA_FASE5 = [
    "/api/vendas/",
    "/api/vendas/agrupado",
    "/api/contratos/",
    "/api/reservas/",
    "/api/cmm/",
    "/api/cmm/por_produto",
    "/api/kpi/checklist_itens",
    "/api/kpi/procurar?q=RITUXIMABE",
    "/api/kpi/qualidade",
    "/api/auditoria/ultimo_resultado",
]


@pytest.mark.parametrize("url", ROTAS_LISTA_FASE5)
def test_fase5_consultor_sem_uf_ve_os_proprios_clientes_nas_listas(cenario, url):
    _limpar_caches()
    texto = _texto(_get("ROBERTA", url))
    assert ROB in texto, f"ROBERTA não vê o cliente dela em GET {url}"
    vazou = [m for m in PROIBIDOS["ROBERTA"] if m in texto]
    assert not vazou, f"ROBERTA recebeu {vazou} em GET {url}"


@pytest.mark.parametrize("url", ROTAS_LISTA_FASE5)
def test_fase5_consultor_com_uf_nao_muda_nas_listas(cenario, url):
    _limpar_caches()
    texto = _texto(_get("LUIZ", url))
    assert PB in texto, f"LUIZ deixou de ver a UF dele em GET {url}"
    vazou = [m for m in PROIBIDOS["LUIZ"] if m in texto]
    assert not vazou, f"LUIZ recebeu {vazou} em GET {url}"


def _dig(obj, caminho):
    for parte in caminho.split("."):
        obj = obj[int(parte)] if parte.isdigit() else obj[parte]
    return obj


#: (rota, caminho no JSON, valor esperado de UM cliente). Cada perfil tem UM
#: cliente semeado com 1 linha; o admin vê os 3. São os TOTAIS: a lista pode
#: mostrar o cliente certo e o total ainda somar o país (ou zero).
TOTAIS_FASE5 = [
    ("/api/vendas/por_mes", "total_geral", 100.0, 300.0),
    ("/api/vendas/por_mes", "registros_analisados", 1, 3),
    ("/api/contratos/stats", "total_contratos", 1, 3),
    ("/api/contratos/stats", "vl_total", 1000.0, 3000.0),
    ("/api/reservas/totais", "total", 1, 3),
    ("/api/cmm/por_mes", "dados.0.total_valor", 100.0, 300.0),
    ("/api/kpi/dashboard", "kpis.itens", 1, 3),
]


@pytest.mark.parametrize("url,caminho,um,tres", TOTAIS_FASE5)
def test_fase5_totais_do_consultor_sem_uf_somam_so_os_clientes_dele(cenario, url, caminho, um, tres):
    for perfil in ("ROBERTA", "LUIZ"):
        _limpar_caches()
        assert _dig(_get(perfil, url).json(), caminho) == um, f"{perfil} em {url} {caminho}"
    _limpar_caches()
    app.dependency_overrides[app_deps.get_current_user] = lambda: ADMIN
    assert _dig(TestClient(app).get(url).json(), caminho) == tres, f"admin em {url} {caminho}"


def test_fase5_chips_de_contratos_so_com_o_proprio_consultor(cenario):
    _limpar_caches()
    j = _get("ROBERTA", "/api/contratos/chips").json()
    assert [c["nome"] for c in j["consultores"]] == ["ROBERTA"]


def test_fase5_consultor_sem_uf_nao_amplia_com_parametro_da_url(cenario):
    """O `?consultor=` e o `?uf=` da URL não ampliam o escopo da ROBERTA."""
    for url in ("/api/vendas/?consultor=LUIZ", "/api/vendas/?uf=PB", "/api/contratos/?consultor=LUIZ",
                "/api/reservas/?uf=PB", "/api/cmm/?consultor=LUIZ"):
        _limpar_caches()
        texto = _texto(_get("ROBERTA", url))
        vazou = [m for m in PROIBIDOS["ROBERTA"] if m in texto]
        assert not vazou, f"ROBERTA recebeu {vazou} em GET {url}"
