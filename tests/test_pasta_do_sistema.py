"""Pasta do sistema (29/10/2026) — banco, usuários, dados, logs e backup
SEMPRE na pasta onde o código está, e todos na MESMA pasta.

Pedido do Luiz: o sistema não pode ter caminho fixo; tem de funcionar se a
pasta mudar de lugar, for renomeada ou for para outro computador.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "web" / "backend"))


@pytest.fixture
def sem_variaveis(monkeypatch):
    for k in ("ONCOPROD_DB", "ONCOPROD_BASE", "WEB_DB_PATH"):
        monkeypatch.delenv(k, raising=False)


def _caminhos():
    import database, logger_service, backup_auto
    from config import settings
    return {
        "banco": Path(database.DatabaseManager._resolve_db_path("dados.db")),
        "base": Path(settings.get_base_dir()),
        "logs": logger_service._get_runtime_dir() / "logs",
        "backup_banco": backup_auto.origem_de("dados.db"),
        "backup_users": backup_auto.origem_de("web_users.db"),
    }


def test_tudo_na_pasta_do_sistema(sem_variaveis):
    c = _caminhos()
    assert c["banco"] == RAIZ / "dados.db"
    assert c["base"] == RAIZ
    assert c["logs"] == RAIZ / "logs"
    assert c["backup_banco"] == c["banco"]
    assert c["backup_users"] == RAIZ / "web_users.db"


def test_pasta_de_onde_se_abre_nao_muda_nada(sem_variaveis, tmp_path, monkeypatch):
    """A regra antiga ('cwd, se tiver config.json') abria o banco de OUTRA
    pasta sem avisar. Uma pasta-armadilha com config.json não pode mudar nada."""
    esperado = _caminhos()
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert _caminhos() == esperado


def test_backup_segue_o_banco_que_o_sistema_usa(tmp_path, monkeypatch):
    """Com a variável apontando para outro arquivo, o backup tem de copiar
    ESSE arquivo — antes ele lia sempre RAIZ/dados.db."""
    alvo = tmp_path / "outro.db"
    monkeypatch.setenv("ONCOPROD_DB", str(alvo))
    import database, backup_auto
    assert Path(database.DatabaseManager._resolve_db_path("dados.db")) == alvo
    assert backup_auto.origem_de("dados.db") == alvo


def test_variavel_relativa_vale_a_partir_da_pasta_do_sistema(tmp_path, monkeypatch):
    monkeypatch.setenv("ONCOPROD_DB", "dados.db")
    monkeypatch.chdir(tmp_path)  # cwd diferente: não pode influenciar
    import database
    assert Path(database.DatabaseManager._resolve_db_path("dados.db")) == RAIZ / "dados.db"


def test_env_de_producao_sem_caminho_fixo():
    env = RAIZ / ".env"
    if not env.exists():
        pytest.skip("sem .env neste ambiente")
    for linha in env.read_text(encoding="utf-8", errors="ignore").splitlines():
        linha = linha.strip()
        if linha.startswith(("ONCOPROD_DB=", "ONCOPROD_BASE=", "WEB_DB_PATH=")):
            valor = linha.split("=", 1)[1].strip().strip('"').strip("'")
            assert not (Path(valor).is_absolute() or (len(valor) > 2 and valor[1] == ":")), \
                f".env com caminho fixo: {linha}"


def test_copia_numa_pasta_com_outro_nome(tmp_path):
    """Copia o código para uma pasta de NOME DIFERENTE (com espaço e acento)
    e confere, num processo novo, que tudo aponta para a cópia."""
    nova = tmp_path / "Outra Pasta Ação" / "SISTEMA RENOMEADO"
    nova.mkdir(parents=True)
    for nome in ("caminhos.py", "database.py", "logger_service.py", "backup_auto.py"):
        shutil.copy2(RAIZ / nome, nova / nome)
    shutil.copytree(RAIZ / "config", nova / "config",
                    ignore=shutil.ignore_patterns("__pycache__"))
    codigo = (
        "import sys, database, logger_service, backup_auto;"
        "from config import settings;"
        "print(database.DatabaseManager._resolve_db_path('dados.db'));"
        "print(settings.get_base_dir());"
        "print(logger_service._get_runtime_dir());"
        "print(backup_auto.origem_de('dados.db'))"
    )
    env = {k: v for k, v in os.environ.items()
           if k not in ("ONCOPROD_DB", "ONCOPROD_BASE", "WEB_DB_PATH", "PYTHONPATH")}
    saida = subprocess.run([sys.executable, "-c", codigo], cwd=tmp_path, env={**env, "PYTHONPATH": str(nova)},
                           capture_output=True, text=True, timeout=120)
    assert saida.returncode == 0, saida.stderr
    linhas = [l for l in saida.stdout.splitlines() if l.strip()][-4:]
    assert [Path(l) for l in linhas] == [nova / "dados.db", nova, nova, nova / "dados.db"]
