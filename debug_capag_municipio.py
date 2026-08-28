"""Diagnóstico avulso: baixa a planilha real de municípios do Tesouro e
mostra, cru (sem passar pelo parser do capag_service), o cabeçalho e as
linhas que contêm o termo buscado — para conferir se o dado que está
errado na tela já vem errado da fonte ou se é o nosso parser que erra a
coluna. Não grava nada no banco; apague este arquivo depois de usar.

Uso: python debug_capag_municipio.py "Brejão"
"""
import sys
import os
import tempfile

import requests
import openpyxl

URL = ("https://www.tesourotransparente.gov.br/ckan/dataset/"
       "9ff93162-409e-48b5-91d9-cf645a47fdfc/resource/"
       "f117161f-44c4-4ada-9cfe-0d5da8c5b10e/download/"
       "capag-municipios-posicao-2026-jun.xlsx")

termo = sys.argv[1] if len(sys.argv) > 1 else "Brejão"

fd, caminho = tempfile.mkstemp(suffix=".xlsx")
os.close(fd)
print(f"Baixando... (procurando por '{termo}')")
with requests.get(URL, stream=True, timeout=240) as r:
    r.raise_for_status()
    with open(caminho, "wb") as fh:
        for bloco in r.iter_content(256 * 1024):
            if bloco:
                fh.write(bloco)

wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
ws = wb[wb.sheetnames[0]]
linhas = list(ws.iter_rows(values_only=True))
wb.close()
os.unlink(caminho)

print(f"\nPlanilha tem {len(linhas)} linhas. Primeiras 5 (índice de coluna entre colchetes):")
for i, linha in enumerate(linhas[:5]):
    print(f"  [{i}]", [f"{j}:{v!r}" for j, v in enumerate(linha[:14])])

print(f"\nLinhas que contêm '{termo}':")
achou = False
for i, linha in enumerate(linhas):
    if linha and any(v is not None and termo.lower() in str(v).lower() for v in linha):
        achou = True
        print(f"  linha {i}:", [f"{j}:{v!r}" for j, v in enumerate(linha[:14])])
if not achou:
    print("  (nenhuma linha encontrada)")
