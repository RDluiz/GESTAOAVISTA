"""Gera TODAS as amostras da etapa 3 a partir de UMA cópia do dados.db.

A cópia é feita uma vez com a API de backup do SQLite (consistente mesmo com
o backend em WAL). A amostra de cobertura lê essa cópia; a de classificação
usa a MESMA cópia via `--db`, sem uma segunda cópia de 1,5 GB.

Uso (backend ocioso; não escreve no dados.db):
    python scripts/medicoes/amostras_pca.py
"""
import csv
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))

from scripts.medicoes.amostra_classificacao_pca import main as amostra_classificacao
from scripts.medicoes.amostra_cobertura_pca import CAMPOS, _amostra, _linha_csv


def _copia_unica(origem: str) -> str:
    fd, destino = tempfile.mkstemp(prefix="amostras_pca_", suffix=".db")
    os.close(fd)
    src = sqlite3.connect(f"file:{origem}?mode=ro", uri=True)
    dst = sqlite3.connect(destino)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return destino


def _cobertura(conn, ano: int, n: int, saida: str) -> None:
    linhas = _amostra(conn, ano, n)
    with open(saida, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS, extrasaction="ignore")
        w.writeheader()
        for linha in linhas:
            w.writerow(_linha_csv(linha))
    print(f"{len(linhas)} linhas em {Path(saida).resolve()}")


def main() -> int:
    tmp = _copia_unica("dados.db")
    try:
        conn = sqlite3.connect(tmp)
        try:
            # ADICIONADO em 10/11/2026 (Tarefa C2): saída padrão em scripts/medicoes/amostras/
            _cobertura(conn, 2026, 50, "scripts/medicoes/amostras/amostra_cobertura_2026.csv")
            _cobertura(conn, 2027, 5, "scripts/medicoes/amostras/amostra_cobertura_2027.csv")
        finally:
            conn.close()
        # Mesma cópia: a classificação NÃO copia de novo (--db aponta para tmp).
        amostra_classificacao([
            "--db", tmp, "--ano", "2026",
            "--medicamento", "200", "--excluidos", "100", "--outros", "10",
        ])
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
