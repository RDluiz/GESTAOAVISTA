"""Upload tem teto (14/12/2026, auditoria de 01/12).

Antes, as 8 entradas de arquivo carregavam qualquer tamanho na memória, e um
.xlsx "zip bomb" (pequeno no disco, gigante descompactado) passava direto.
"""
import io
import os
import zipfile
from pathlib import Path

import pytest
from fastapi import HTTPException, UploadFile

from app import upload_seguro as u

ROUTERS = Path(__file__).resolve().parents[1] / "web/backend/app/routers"


def _arq(dados: bytes, nome="a.xlsx"):
    return UploadFile(file=io.BytesIO(dados), filename=nome)


def _zip(tamanho, entradas=1):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(entradas):
            z.writestr(f"f{i}.xml", b"0" * tamanho)
    return b.getvalue()


@pytest.fixture
def temporarios(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    return tmp_path


def test_arquivo_normal_e_gravado_inteiro(temporarios):
    dados = _zip(1000)
    caminho = u.salvar_upload(_arq(dados), ".xlsx")
    assert caminho.endswith(".xlsx") and Path(caminho).read_bytes() == dados


def test_maior_que_o_teto_da_413_e_nao_deixa_resto(temporarios, monkeypatch):
    monkeypatch.setattr(u, "MAX_BYTES", 1000)
    with pytest.raises(HTTPException) as e:
        u.salvar_upload(_arq(b"x" * 1001, "a.csv"), ".csv")
    assert e.value.status_code == 413
    assert os.listdir(temporarios) == []


@pytest.mark.parametrize("limite,valor,conteudo", [
    ("MAX_DESCOMPACTADO", 5000, _zip(6000)),
    ("MAX_ENTRADAS", 2, _zip(10, entradas=3)),
])
def test_zip_bomb_e_recusado(temporarios, monkeypatch, limite, valor, conteudo):
    monkeypatch.setattr(u, limite, valor)
    with pytest.raises(HTTPException) as e:
        u.salvar_upload(_arq(conteudo), ".xlsx")
    assert e.value.status_code == 413
    assert os.listdir(temporarios) == []


def test_tetos_cabem_na_maior_planilha_real():
    # Medido em 14/12/2026: 30 MB no disco, 202 MB descompactada, 168 entradas.
    assert u.MAX_BYTES >= 2 * 30_300_000
    assert u.MAX_DESCOMPACTADO >= 2 * 201_700_000
    assert u.MAX_ENTRADAS >= 1000


def test_nenhuma_rota_le_upload_sem_teto():
    fontes = {p.name: p.read_text(encoding="utf-8") for p in ROUTERS.glob("*.py")}
    cruas = [n for n, s in fontes.items() if "await file.read()" in s or "copyfileobj(file.file" in s]
    assert cruas == []
    assert sum(s.count("salvar_upload(file,") for s in fontes.values()) == 8
