"""config.json fora do git (Fase 4, Parte A — 07/12/2026).

Pedido do Luiz: o config.json sai do git (cada máquina tem o seu) e entra um
config.example.json versionado, sem nada sensível. Motivo prático: a tela de
Configurações regrava o config.json, e um arquivo rastreado alterado desligava
a atualização automática pelo GitHub em silêncio. Bônus: a mesma tela grava ali
dados do notificante (RG e CPF do signatário), que assim nunca vão ao GitHub.

O histórico do git NÃO foi reescrito (decisão pendente do Luiz): a versão de
28/08/2026 continua lá — sem senha nem chave, mas com e-mails, domínios e os
nomes dos consultores.

A transição em si (o git apaga o config.json limpo da máquina que só recebe e o
boot recria) está em test_atualizar_codigo.py.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
_GIT_OK = shutil.which("git") is not None and (RAIZ / ".git").exists()


def _git(*args, cwd=RAIZ):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "init.defaultBranch=main", *args],
                          cwd=cwd, capture_output=True, text=True)


@pytest.mark.skipif(not _GIT_OK, reason="sem git ou fora de um checkout")
def test_config_json_fora_do_git_e_ignorado_e_o_exemplo_versionado():
    assert _git("ls-files", "--error-unmatch", "config.json").returncode != 0
    assert _git("check-ignore", "-q", "config.json").returncode == 0
    assert _git("ls-files", "--error-unmatch", "config.example.json").returncode == 0


def _textos(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _textos(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _textos(v)
    elif isinstance(obj, str):
        yield obj


def test_config_example_tem_as_secoes_e_nada_sensivel():
    exemplo = json.loads((RAIZ / "config.example.json").read_text(encoding="utf-8"))
    assert {"sistema", "email", "pastas", "caminhos", "consultores", "interface",
            "performance", "auditoria"} <= set(exemplo)
    com_arroba = [t for t in _textos(exemplo) if "@" in t]
    assert com_arroba, "o exemplo deve mostrar onde vão e-mails e domínios"
    assert all(t.endswith("exemplo.com.br") for t in com_arroba), com_arroba
    assert exemplo["consultores"] and all(n.startswith("CONSULTOR_") for n in exemplo["consultores"])


@pytest.mark.skipif(shutil.which("git") is None, reason="git ausente")
def test_garantir_config_nao_inventa_arquivo(tmp_path):
    from config.settings import garantir_config_json
    assert garantir_config_json(tmp_path) is None  # pasta sem git
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git("init", "-q", cwd=repo).returncode == 0
    (repo / "app.py").write_text("v1\n", encoding="utf-8")
    _git("add", "app.py", cwd=repo)
    assert _git("commit", "-q", "-m", "v1", cwd=repo).returncode == 0
    # nunca houve config.json no git: não cria, e NÃO copia o modelo — os
    # valores fictícios dele passariam por cima dos padrões do código
    (repo / "config.example.json").write_text('{"email": {"alvo": "x@exemplo.com.br"}}',
                                              encoding="utf-8")
    assert garantir_config_json(repo) is None
    assert not (repo / "config.json").exists()
    # versão no git que não é JSON válido: também não recria
    (repo / "config.json").write_text("{quebrado", encoding="utf-8")
    _git("add", "config.json", cwd=repo)
    _git("commit", "-q", "-m", "c", cwd=repo)
    _git("rm", "-q", "--cached", "config.json", cwd=repo)
    assert _git("commit", "-q", "-m", "fora", cwd=repo).returncode == 0
    (repo / "config.json").unlink()
    assert garantir_config_json(repo) is None
    assert not (repo / "config.json").exists()


def test_boot_recria_o_config_antes_de_ler():
    fonte = (RAIZ / "config" / "settings.py").read_text(encoding="utf-8")
    assert "\ngarantir_config_json()\n" in fonte
    assert fonte.index("\ngarantir_config_json()\n") < fonte.index("\nCONFIG = carregar_config()\n")
