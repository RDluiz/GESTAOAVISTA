"""Um cálculo pesado por vez, dentro do processo (17/11/2026).

POR QUE EXISTE
--------------
O log de rotas lentas (app/middleware_tempo.py) mostrou o painel do KPI
levando 28 a 42 s às 08:07 de 17/11/2026: o e-mail do KPI chegou, a carga
recalculou a ligação e, ao mesmo tempo, as três consultas da tela (opções,
dashboard, painel) acharam a ligação "velha" e recalcularam CADA UMA a sua.
O mesmo cálculo de ~5 s rodou 4 vezes em paralelo e cada um levou 12-26 s.

Com `serializar(trava)`, quem chega enquanto o cálculo roda ESPERA; quando
entra, o `recalcular_se_velho` confere de novo e encontra o resultado pronto.
A trava é reentrante: `recalcular_se_velho` chama `recalcular` com ela já na mão.
Não vale entre processos (agendador externo) — lá a trava é `app/trava_rotina`.
"""
from __future__ import annotations

import functools
import threading


def nova_trava() -> threading.RLock:
    return threading.RLock()


def serializar(trava):
    def decorador(fn):
        @functools.wraps(fn)
        def envolvida(*args, **kwargs):
            with trava:
                return fn(*args, **kwargs)
        envolvida.trava = trava
        return envolvida
    return decorador
