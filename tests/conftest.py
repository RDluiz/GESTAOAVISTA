"""
Configuração compartilhada dos testes do GESTÃO A VISTA.

FILOSOFIA DESTA SUÍTE — leia antes de escrever teste novo.

Estes são "testes de caracterização", não testes de especificação. A diferença
importa: eles NÃO afirmam qual é o comportamento *correto* do sistema — eles
travam o comportamento *atual*, que hoje está em produção e funciona.

Por que assim: o sistema tem ~36 mil linhas escritas ao longo de meses, sem
especificação escrita. Tentar decidir agora "qual deveria ser o resultado certo"
de cada função é uma discussão sem fim que trava o trabalho. Travar o que o
sistema já faz é rápido, e resolve o problema real: hoje NADA avisa quando uma
alteração muda silenciosamente um resultado.

Consequência prática: se um teste daqui quebrar, isso não significa
automaticamente que você errou. Significa "você mudou um comportamento —
foi de propósito?". Se foi, atualize o teste no mesmo commit e escreva no
comentário por quê. Se não foi, você acabou de evitar um bug em produção.

Os valores esperados aqui foram obtidos EXECUTANDO as funções contra o código
atual, nunca escritos de cabeça. Se você adicionar casos, faça o mesmo.
"""
import os
import sys
import tempfile
import warnings

# Os testes NÃO escrevem na pasta logs/ de produção (01/10/2026): sem isto,
# cada rodada do pytest gravava no log do dia do sistema real.
os.environ.setdefault("ONCOPROD_LOG_DIR", tempfile.mkdtemp(prefix="oncoprod_logs_teste_"))
# Nem no dados.db de produção (06/10/2026): `app.versao_dados.avisar()` grava
# um contador no app_meta sempre que um cache é invalidado. Desligado na
# suíte; tests/test_versao_dados.py religa apontando para um banco temporário.
os.environ.setdefault("ONCOPROD_VERSAO_DADOS_OFF", "1")
os.environ.setdefault("AGENDADOR_EXTERNO", "1")
from pathlib import Path

import pandas as pd
import pytest

# A raiz do projeto precisa estar no sys.path para `from services import utils`
# funcionar independentemente de onde o pytest foi chamado.
RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

# O cliente PNCP vive fora da raiz (COMPRAS/monitor_pncp) — os testes de
# contrato (test_pncp_api.py) importam `pncp_api` de lá, como o
# `services/pncp_service.py` faz em runtime.
_MONITOR = RAIZ / "COMPRAS" / "monitor_pncp"
if str(_MONITOR) not in sys.path:
    sys.path.insert(0, str(_MONITOR))

# O backend FastAPI (web/backend) também fica fora da raiz — o teste de
# integração do rodízio importa `app.routers.pncp` (iniciar_varredura_automatica).
_BACKEND = RAIZ / "web" / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

# Trava do banco de produção (04/12/2026). `app/mapa.py` pega o backend por
# `get_backend_unsafe()`, por fora do `dependency_overrides`: o teste que
# chegava ao mapa de consultores com o cache frio criava o BackendLogica em
# RAIZ/dados.db — o banco REAL — e a inicialização do esquema rodava nele
# (DDL, DROP TABLE IF EXISTS, UPDATE e DELETE de manutenção). Aconteceu na
# suíte de 04/12/2026 às 22:00 (test_escopo_antes_da_copia e
# test_flags_leves). Agora todo `sqlite3.connect` em escrita nos bancos de
# produção é recusado na hora e o teste sai com erro, mesmo quando o código
# engole a exceção (o mapa cai no config.json). Leitura `file:...?mode=ro`
# continua valendo (test_ficha_lab). Não cobre subprocesso: outro
# interpretador não herda o gancho.
_BANCOS_DE_PRODUCAO = {os.path.normcase(str(RAIZ / nome)) for nome in ("dados.db", "web_users.db")}
_ABERTURAS_BARRADAS: list = []


def _alvo_do_connect(database) -> tuple:
    """(caminho normalizado, só leitura?) do 1º argumento de sqlite3.connect."""
    from urllib.parse import unquote
    s = database.decode() if isinstance(database, bytes) else os.fspath(database)
    if not s.startswith("file:"):
        return os.path.normcase(os.path.abspath(s)), False
    caminho, _, consulta = s[5:].partition("?")
    caminho = unquote(caminho)
    if caminho.startswith("//"):
        caminho = caminho[2:].split("/", 1)[1] if caminho.count("/") > 2 else ""
        caminho = "/" + caminho  # file:///C:/x ou file://localhost/C:/x
    if caminho.startswith("/") and len(caminho) > 2 and caminho[2] == ":":
        caminho = caminho[1:]  # /C:/x → C:/x
    return os.path.normcase(os.path.abspath(caminho)), "mode=ro" in consulta.split("&")


def _guarda_banco_de_producao(evento, args):
    if evento != "sqlite3.connect":
        return
    try:
        caminho, so_leitura = _alvo_do_connect(args[0])
    except Exception:
        return
    if caminho in _BANCOS_DE_PRODUCAO and not so_leitura:
        _ABERTURAS_BARRADAS.append((os.environ.get("PYTEST_CURRENT_TEST", "(fora de teste)"), caminho))
        raise PermissionError(f"teste abriu o banco de PRODUÇÃO em escrita: {caminho}")


sys.addaudithook(_guarda_banco_de_producao)


@pytest.fixture(autouse=True)
def _sem_escrita_no_banco_de_producao():
    """Reprova o teste em que a trava barrou uma abertura do banco de produção."""
    antes = len(_ABERTURAS_BARRADAS)
    yield
    barradas = _ABERTURAS_BARRADAS[antes:]
    if barradas:
        pytest.fail(f"abriu o banco de PRODUÇÃO em escrita (barrado pela trava do conftest): "
                    f"{barradas}. Isole o backend do teste — ver a fixture mapa_isolado.",
                    pytrace=False)


warnings.filterwarnings("ignore")


@pytest.fixture(scope="session")
def utils():
    """Módulo services.utils, importado uma vez por sessão."""
    from services import utils as u
    return u


@pytest.fixture
def db_vazio(tmp_path, monkeypatch):
    """Um DatabaseManager novo, em banco temporário, com schema criado.

    Usa `tmp_path` do pytest — cada teste ganha a sua pasta, apagada no fim.
    NUNCA aponte teste para o dados.db real: além do risco de escrita, o
    resultado passaria a depender do estado da produção.
    """
    # Impede que ONCOPROD_DB do .env sequestre o caminho durante o teste.
    monkeypatch.delenv("ONCOPROD_DB", raising=False)
    import database
    return database.DatabaseManager(str(tmp_path / "teste.db"))


@pytest.fixture
def mapa_isolado(db_vazio, monkeypatch):
    """O banco temporário também para `get_backend_unsafe()`, com o cache do
    mapa de consultores zerado. `app/mapa.py` não passa pelo
    `dependency_overrides`: sem isto, o teste que lê o mapa com o cache frio
    abre o dados.db de produção (ver a trava no topo deste arquivo)."""
    from types import SimpleNamespace
    from app import deps, mapa
    monkeypatch.setattr(deps, "_backend", SimpleNamespace(db=db_vazio))
    monkeypatch.setattr(mapa, "_consultores_full_cache", None)
    monkeypatch.setattr(mapa, "_consultor_clientes_cache", None)
    return db_vazio


@pytest.fixture
def vendas_exemplo():
    """Cinco vendas sintéticas cobrindo os casos que a busca precisa achar."""
    return [
        # (empenho,        numero_nf, contrato,  observacoes,                     arquivo_origem)
        ("2026NE000123",   "1001",    "55/2026", "EMPENHO: 2026NE000123",         "vendas_jan.xlsx"),
        ("2026NE000124",   "1002",    "55/2026", "CONTRATO: 55/2026 PREGAO",      "vendas_jan.xlsx"),
        ("2025NE009999",   "2001",    "12/2025", "licitação municipal",           "vendas_fev.xlsx"),
        ("",               "3001",    "",        "compra direta sem empenho",     "vendas_fev.xlsx"),
        ("2026NE000125",   "1003",    "78/2024", "LICITAÇÃO estadual",            "vendas_mar.xlsx"),
    ]


@pytest.fixture
def reservas_exemplo():
    """DataFrame mínimo de reservas com as colunas de identidade que importam.

    `recalcular_reservas` só considera as colunas de COLUNAS_ESTAVEIS_RESERVA
    na identidade; as demais entram no DataFrame mas não afetam a deduplicação.
    """
    def linha(data, empenho, produto, qtd, status):
        return {
            "DATA_REF_OUTLOOK": data,
            "RESERVA ATUAL": "NÃO",
            "CD": "12",
            "PEDIDO DE VENDA": "PV001",
            "EMPENHO": empenho,
            "CONTRATO": "55/2026",
            "MODALIDADE": "PREGAO",
            "CNPJ CONTRATO": "11222333000144",
            "CLIENTE CONTRATO": "HOSPITAL X",
            "UF CONTRATO": "SP",
            "CNPJ FATURAMENTO": "11222333000144",
            "CLIENTE FATURAMENTO": "HOSPITAL X",
            "UF FATURAMENTO": "SP",
            "PRODUTO": produto,
            "INDUSTRIA": "LAB Y",
            # colunas FORA da identidade — podem variar sem criar reserva nova
            "QTD": qtd,
            "STATUS": status,
        }
    return linha
