"""Entrada única de arquivo enviado pela tela (14/12/2026).

Antes, as 8 rotas de upload carregavam o arquivo inteiro sem teto. Aqui ele é
copiado em pedaços para um temporário e recusado (413) se passar do limite; se
for zip (.xlsx), o tamanho descompactado declarado também é conferido.

Os tetos têm folga sobre a maior planilha real medida em 14/12/2026: 30 MB no
disco, 202 MB descompactada, 168 entradas.
"""
import os
import tempfile
import zipfile

from fastapi import HTTPException, UploadFile

MAX_BYTES = 80 * 1024 * 1024
MAX_DESCOMPACTADO = 600 * 1024 * 1024
MAX_ENTRADAS = 5000
_PEDACO = 1024 * 1024


def _conferir_zip(caminho: str) -> None:
    if not zipfile.is_zipfile(caminho):
        return
    with zipfile.ZipFile(caminho) as z:
        itens = z.infolist()
    if len(itens) > MAX_ENTRADAS or sum(i.file_size for i in itens) > MAX_DESCOMPACTADO:
        raise HTTPException(status_code=413, detail="Planilha grande demais por dentro. Envio recusado.")


def salvar_upload(file: UploadFile, sufixo: str) -> str:
    """Grava o upload num temporário e devolve o caminho; quem chama apaga."""
    tmp = tempfile.NamedTemporaryFile(suffix=sufixo, delete=False)
    try:
        with tmp:
            total = 0
            while pedaco := file.file.read(_PEDACO):
                total += len(pedaco)
                if total > MAX_BYTES:
                    raise HTTPException(status_code=413, detail=(
                        f"Arquivo maior que {MAX_BYTES // (1024 * 1024)} MB. Envio recusado."))
                tmp.write(pedaco)
        _conferir_zip(tmp.name)
    except BaseException:
        os.unlink(tmp.name)
        raise
    return tmp.name
