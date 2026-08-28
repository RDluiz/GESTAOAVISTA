#!/usr/bin/env python3
"""backup_auto.py — backup automático do banco de dados (pilar 9/10).

Copia os bancos vivos (dados.db + web_users.db) e o config.json para a
pasta Backups/ com carimbo de data/hora, valida a integridade de cada cópia
(PRAGMA integrity_check) e mantém rotação: os 14 backups mais recentes.

Uso:
    python backup_auto.py                # roda agora
    python backup_auto.py --manter 30    # rotação customizada

Agendamento (Windows — roda diariamente às 02:37):
    schtasks /Create /TN "ONCOPROD_BACKUP" /TR "python \\<caminho>\\backup_auto.py" /SC DAILY /ST 02:37 /F

Cuidado: o SQLite usa WAL — copiar dados.db enquanto o sistema escreve pode
gerar cópia inconsistente. O backup usa o modo de backup do sqlite3
(conexão de leitura + .backup) que garante consistência mesmo com o sistema
aberto.
"""
import argparse
import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PASTA_BACKUP = RAIZ / "Backups"

ARQUIVOS = ["dados.db", "web_users.db", "config.json"]

# Arquivo de status — ADICIONADO em 11/08/2026 (auditoria independente,
# achado B6/P2): antes, se a tarefa agendada do Windows parasse de rodar
# (ou o script falhasse) ninguém saberia até precisar restaurar um backup
# e descobrir que o mais recente tem vários dias. Este arquivo registra a
# última execução (sucesso ou falha) e é lido por GET /api/health, que já
# é a rota que a equipe olha para saber se o sistema está saudável — sem
# precisar de e-mail/serviço externo novo.
ARQUIVO_STATUS = PASTA_BACKUP / "status.json"


def _gravar_status(ok: bool, detalhe: str = ""):
    PASTA_BACKUP.mkdir(exist_ok=True)
    agora = datetime.now().isoformat(timespec="seconds")
    status = {}
    if ARQUIVO_STATUS.exists():
        try:
            status = json.loads(ARQUIVO_STATUS.read_text(encoding="utf-8"))
        except Exception:
            status = {}
    if ok:
        status["ultimo_sucesso"] = agora
        status["ultima_falha"] = status.get("ultima_falha")  # preserva histórico
    else:
        status["ultima_falha"] = {"quando": agora, "detalhe": detalhe}
    status["ultima_execucao"] = agora
    status["ultima_execucao_ok"] = ok
    try:
        ARQUIVO_STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[AVISO] não consegui gravar {ARQUIVO_STATUS}: {e}")


def backup_sqlite_consistente(origem: Path, destino: Path) -> bool:
    """Copia um SQLite de forma consistente via API de backup (WAL-safe)."""
    src = sqlite3.connect(str(origem))
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
        integridade = dst.execute("PRAGMA integrity_check").fetchone()[0]
        return integridade == "ok"
    finally:
        dst.close()
        src.close()


def rotacionar(manter: int):
    backups = sorted(PASTA_BACKUP.glob("backup_*.zip")) if PASTA_BACKUP.exists() else []
    while len(backups) > manter:
        backups[0].unlink()
        backups = backups[1:]


def rodar(manter: int = 14):
    PASTA_BACKUP.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = PASTA_BACKUP / f"backup_{stamp}.zip"

    import zipfile

    ok_total = True
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for nome in ARQUIVOS:
            origem = RAIZ / nome
            if not origem.exists():
                print(f"[AVISO] {nome} não existe — pulando")
                continue
            if origem.suffix == ".db":
                # Copia temporária consistente e embala
                tmp = PASTA_BACKUP / f"tmp_{nome}"
                try:
                    integro = backup_sqlite_consistente(origem, tmp)
                    if not integro:
                        print(f"[ERRO] {nome}: integrity_check falhou — NÃO embalado")
                        ok_total = False
                        tmp.unlink(missing_ok=True)
                        continue
                    zf.write(tmp, arcname=nome)
                    tmp.unlink(missing_ok=True)
                except Exception as e:
                    print(f"[ERRO] {nome}: {e}")
                    ok_total = False
                    tmp.unlink(missing_ok=True)
                    continue
            else:
                zf.write(origem, arcname=nome)
            print(f"[OK] {nome}")

    if not ok_total:
        zip_path.unlink(missing_ok=True)
        print("[FALHA] backup NÃO concluído — o zip foi descartado")
        _gravar_status(False, "integrity_check falhou ou erro ao empacotar — ver saída do console")
        return 1

    rotacionar(manter)
    print(f"[OK] backup criado: {zip_path.name}")
    print(f"[OK] rotação: mantendo os {manter} mais recentes em {PASTA_BACKUP}")
    _gravar_status(True)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Backup automático dos bancos")
    parser.add_argument("--manter", type=int, default=14, help="quantos backups manter")
    args = parser.parse_args()
    try:
        return rodar(manter=args.manter)
    except Exception as e:
        # Falha inesperada (disco cheio, permissão, etc.) — ainda assim
        # precisa ficar registrada, senão o /api/health nunca vê a falha.
        print(f"[FALHA] backup_auto.py quebrou de forma inesperada: {e}")
        _gravar_status(False, f"exceção não tratada: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
