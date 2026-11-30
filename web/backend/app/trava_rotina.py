"""Trava de rotina no banco — uma rotina automática por vez, entre processos.

PLANO_ESCALA_100, etapa 2 (06/10/2026). As rotinas diárias (varredura do
PNCP, Oportunidades, CAPAG, backup, manutenção) se protegiam só com:
- uma marca de "já rodei hoje" no `app_meta` (lida e gravada sem atomicidade);
- um `_estado["rodando"]` na MEMÓRIA do processo.
Com dois processos (duas cópias da API, ou API + agendador), os dois liam a
marca ao mesmo tempo, os dois começavam, e cada um só enxergava o próprio
`_estado`. Resultado: varredura em dobro, chamadas em dobro ao PNCP.

A trava é uma linha `trava_<rotina>` no `app_meta`, reivindicada dentro de
`BEGIN IMMEDIATE` (o SQLite serializa quem escreve, então só um ganha).
Ela expira sozinha (`ttl_s`): se o processo dono morrer no meio, a rotina
volta a ficar livre depois do prazo — nunca trava para sempre.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import time

logger = logging.getLogger("oncoprod.trava")

PREFIXO = "trava_"


def dono_atual() -> str:
    """Identifica o processo: máquina + PID (o mesmo processo pode reentrar)."""
    return f"{socket.gethostname()}:{os.getpid()}"


def _processo_vivo(pid: int) -> bool:
    """O processo `pid` desta máquina ainda existe? Na dúvida, True (não toma a trava)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if pid <= 0:
        return True
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return k32.GetLastError() == 5             # acesso negado = existe
            codigo = ctypes.c_ulong()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(codigo))
            k32.CloseHandle(h)
            return (not ok) or codigo.value == 259         # STILL_ACTIVE
        except Exception:  # noqa: BLE001
            return True
    try:
        os.kill(pid, 0)                                    # POSIX: sinal 0 só testa
        return True
    except ProcessLookupError:
        return False
    except Exception:  # noqa: BLE001 — sem permissão etc.: existe
        return True


def _dono_morto(dono) -> bool:
    """Dono 'maquina:pid' DESTA máquina cujo processo já não existe (18/11/2026:
    reiniciar o sistema deixava a trava do processo fechado por até 6 h)."""
    host, _, pid = str(dono or "").rpartition(":")
    if not host or host != socket.gethostname() or not pid.isdigit():
        return False
    if int(pid) == os.getpid():
        return False
    return not _processo_vivo(int(pid))


def _ler(conn, chave):
    row = conn.execute("SELECT valor FROM app_meta WHERE chave=?", (chave,)).fetchone()
    if not row or not row[0]:
        return None
    try:
        return json.loads(row[0])
    except (TypeError, ValueError):
        return None


def reivindicar(db, nome: str, ttl_s: int, dono: str | None = None, origem: str = "") -> bool:
    """Tenta pegar a trava. True = é sua; False = outro processo está rodando."""
    dono = dono or dono_atual()
    chave = PREFIXO + nome
    agora = time.time()
    conn = db.get_connection()
    try:
        conn.isolation_level = None  # controle manual da transação
        conn.execute("BEGIN IMMEDIATE")
        atual = _ler(conn, chave)
        livre = (atual is None
                 or atual.get("dono") == dono
                 or agora - float(atual.get("desde", 0)) > float(atual.get("ttl", ttl_s))
                 or _dono_morto(atual.get("dono")))
        if livre:
            valor = json.dumps({"dono": dono, "desde": agora, "ttl": ttl_s, "origem": origem})
            conn.execute(
                "INSERT INTO app_meta(chave, valor) VALUES(?,?) "
                "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
                (chave, valor))
        conn.execute("COMMIT")
        return livre
    except Exception as e:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        # Sem conseguir decidir, NÃO roda: rodar em dobro é o defeito que esta
        # trava existe para evitar.
        logger.warning("Trava '%s' não pôde ser reivindicada (%s) — rotina pulada.", nome, e)
        return False
    finally:
        conn.close()


def liberar(db, nome: str, dono: str | None = None) -> None:
    """Solta a trava, só se ainda for sua."""
    dono = dono or dono_atual()
    chave = PREFIXO + nome
    conn = db.get_connection()
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        atual = _ler(conn, chave)
        if atual and atual.get("dono") == dono:
            conn.execute("DELETE FROM app_meta WHERE chave=?", (chave,))
        conn.execute("COMMIT")
    except Exception as e:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        logger.warning("Trava '%s' não pôde ser liberada (%s) — expira sozinha.", nome, e)
    finally:
        conn.close()


def ocupada_por_outro(db, nome: str, dono: str | None = None) -> dict | None:
    """Devolve a trava se OUTRO processo a detém e ela não expirou; senão None."""
    dono = dono or dono_atual()
    try:
        conn = db.get_connection()
        try:
            atual = _ler(conn, PREFIXO + nome)
        finally:
            conn.close()
    except Exception:
        return None
    if not atual or atual.get("dono") == dono:
        return None
    if time.time() - float(atual.get("desde", 0)) > float(atual.get("ttl", 0)):
        return None
    return atual
