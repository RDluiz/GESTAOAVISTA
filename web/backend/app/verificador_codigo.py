"""Verifica de tempos em tempos se há versão nova do sistema no GitHub (10/12/2026).

Pedido do Luiz: com o sistema aberto o dia todo, a máquina que só recebe código
não pode depender de alguém fechar e abrir para saber que saiu atualização. A
decisão dele foi SÓ AVISAR: esta thread olha o GitHub (git fetch) e registra em
logs/atualizacao_disponivel.json; a tela do admin mostra "atualização pronta,
feche e abra o sistema". Quem APLICA continua sendo o `scripts/atualizar_codigo.py`
na abertura (iniciar_rapido.bat): o backend roda sem --reload e as telas precisam
recompilar, então trocar arquivo com o sistema em uso derrubaria quem está usando.

Regras (todas a favor de "nunca atrapalhar o sistema"):
- Máquina de programação (outra branch que não a main): `verificar` nunca avisa.
- Sem internet, GitHub fora, login vencido: não vira "em dia" e não apaga o último
  aviso (falha de rede não é ausência de versão nova).
- Qualquer erro aqui é engolido e logado; a thread nunca derruba a API.
- VERIFICAR_CODIGO_HORAS no .env: intervalo em horas (padrão 4); 0 desliga.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger("oncoprod.verificador_codigo")

RAIZ = Path(__file__).resolve().parents[3]
ARQUIVO = RAIZ / "logs" / "atualizacao_disponivel.json"
HORAS_PADRAO = 4.0
ATRASO_INICIAL_S = 120  # deixa o sistema terminar de subir antes de ir à rede


def horas_configuradas() -> float:
    """Intervalo em horas; 0 (ou valor inválido negativo) desliga."""
    bruto = os.environ.get("VERIFICAR_CODIGO_HORAS", "").strip()
    if not bruto:
        return HORAS_PADRAO
    try:
        return max(0.0, float(bruto.replace(",", ".")))
    except ValueError:
        return HORAS_PADRAO


def ler_disponivel(arquivo: Path | None = None) -> dict:
    """O que a última verificação registrou. Sem arquivo ou ilegível: não há aviso.
    Nunca devolve nome de arquivo nem de branch — só o que a tela precisa."""
    try:
        dados = json.loads((arquivo or ARQUIVO).read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            raise ValueError("não é um objeto JSON")
    except (OSError, ValueError):
        return {"disponivel": False}
    return {"disponivel": bool(dados.get("disponivel")),
            "commits": int(dados.get("commits") or 0),
            "verificado_em": dados.get("verificado_em")}


def _carregar_script():
    caminho = RAIZ / "scripts" / "atualizar_codigo.py"
    spec = importlib.util.spec_from_file_location("atualizar_codigo_verificador", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def verificar_uma_vez() -> str:
    """Uma verificação. Nunca levanta."""
    try:
        return _carregar_script().verificar(RAIZ)
    except Exception as e:  # git ausente, pasta sem .git, etc.
        logger.warning("Verificação de atualização falhou: %s", e)
        return "erro"


def _laco(horas: float) -> None:
    time.sleep(ATRASO_INICIAL_S)
    while True:
        resultado = verificar_uma_vez()
        if resultado == "disponivel":
            logger.info("Há atualização do sistema pronta no GitHub (aplicada na próxima abertura).")
        time.sleep(horas * 3600)


def iniciar() -> threading.Thread | None:
    """Sobe a thread (daemon). Devolve None se desligada por VERIFICAR_CODIGO_HORAS=0
    ou se esta pasta não é um clone git (não há o que verificar)."""
    horas = horas_configuradas()
    if horas <= 0 or not (RAIZ / ".git").exists():
        return None
    t = threading.Thread(target=_laco, args=(horas,), name="verificador-codigo", daemon=True)
    t.start()
    return t
