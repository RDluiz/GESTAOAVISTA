"""Trava do conftest contra escrita no banco de produção (04/12/2026).

A suíte de 04/12/2026 abriu o dados.db REAL em escrita: o mapa de
consultores criava o BackendLogica por get_backend_unsafe(). A trava recusa
todo sqlite3.connect em escrita em RAIZ/dados.db e RAIZ/web_users.db.
Nenhum teste daqui encosta nesses arquivos: conferem o reconhecimento do
caminho e a trava num banco temporário posto no lugar do de produção.
"""
import os
import sqlite3

import pytest

import conftest as cf

R = cf.RAIZ


@pytest.mark.parametrize("alvo", [
    str(R / "dados.db"),
    R / "web_users.db",
    os.path.relpath(R / "dados.db"),
    f"file:{R / 'dados.db'}",
    f"file:///{(R / 'dados.db').as_posix()}?mode=rwc",
    f"file:{(R / 'dados.db').as_posix().replace(' ', '%20')}?cache=shared",
], ids=["str", "Path", "relativo", "uri", "uri-rwc", "uri-%20"])
def test_reconhece_o_banco_de_producao_em_escrita(alvo):
    caminho, so_leitura = cf._alvo_do_connect(alvo)
    assert caminho in cf._BANCOS_DE_PRODUCAO and not so_leitura


def test_leitura_mode_ro_e_outros_bancos_passam(tmp_path):
    caminho, so_leitura = cf._alvo_do_connect(f"file:{R / 'dados.db'}?mode=ro&immutable=1")
    assert caminho in cf._BANCOS_DE_PRODUCAO and so_leitura
    assert cf._alvo_do_connect(str(tmp_path / "dados.db"))[0] not in cf._BANCOS_DE_PRODUCAO
    assert cf._alvo_do_connect(":memory:")[0] not in cf._BANCOS_DE_PRODUCAO


def test_trava_recusa_a_conexao_e_marca_o_teste(tmp_path, monkeypatch):
    falso = tmp_path / "dados.db"
    sqlite3.connect(falso).close()  # criado antes de a trava valer para ele
    monkeypatch.setattr(cf, "_BANCOS_DE_PRODUCAO", {os.path.normcase(str(falso))})
    antes = len(cf._ABERTURAS_BARRADAS)
    with pytest.raises(PermissionError):
        sqlite3.connect(falso)
    assert len(cf._ABERTURAS_BARRADAS) == antes + 1
    del cf._ABERTURAS_BARRADAS[antes:]  # senão a fixture autouse reprova este teste
    sqlite3.connect(f"file:{falso.as_posix()}?mode=ro", uri=True).close()
