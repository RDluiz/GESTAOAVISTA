"""Rotinas automáticas do sistema — um só lugar para API e agendador.

PLANO_ESCALA_100, etapa 2 (06/10/2026). Antes, o `lifespan` da API disparava
as rotinas diárias a cada boot (varredura PNCP, Oportunidades, CAPAG, backup,
manutenção do banco). Dois problemas para crescer:

1. Com 2+ processos de API, cada boot disparava tudo de novo. A marca de
   "já rodei hoje" não é atômica e o "rodando" fica na memória de cada
   processo — varreduras em dobro. Agora cada rotina pega uma trava no banco
   (`app.trava_rotina`) antes de começar.
2. As rotinas só rodavam QUANDO a API reiniciava. Um servidor que fica de pé
   por uma semana fazia uma varredura na semana. O agendador separado
   (`web/backend/agendador.py`) roda num horário fixo, todo dia.

Modos:
- padrão (sem variável): a API dispara as rotinas no boot, com trava, e
  refaz a rodada do agendador a cada 10 min enquanto viver (vigia diária,
  05/12/2026; antes, depois do boot só o KPI se repetia);
- `AGENDADOR_EXTERNO=1` no .env: a API não dispara nada; quem roda é o
  processo `agendador.py`.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime

from app.flags import modulo_ativo
from app import trava_rotina

logger = logging.getLogger("oncoprod.rotinas")

#: Hora (0-23) a partir da qual o agendador roda as rotinas do dia.
HORA_PADRAO = 6
META_MANUTENCAO = "manutencao_ultimo_dia"


def agendador_externo() -> bool:
    return os.environ.get("AGENDADOR_EXTERNO", "").strip() == "1"


def hora_rotinas() -> int:
    try:
        h = int(os.environ.get("HORA_ROTINAS", HORA_PADRAO))
        return h if 0 <= h <= 23 else HORA_PADRAO
    except ValueError:
        return HORA_PADRAO


def _hoje() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ── as rotinas (cada uma roda até o fim na thread de quem chama) ─────────

def manutencao(b, diaria: bool = False):
    """Reagrega as views, VACUUM (só com espaço a recuperar) uma vez por dia, corrige links do PNCP e
    recalcula hashes de vendas (este último só uma vez na vida, marcado)."""
    if diaria and b.db.get_meta(META_MANUTENCAO, "") == _hoje():
        return None
    try:
        b.db.reagregar_vendas()
        b.db.reagregar_contratos()
    except Exception as e:
        logger.warning("Views: reagregação falhou (%s)", e)
    try:
        if b.db.get_meta("ultimo_vacuum", "") != _hoje():
            r = b.db.otimizar_banco(forcar=False)
            if r.get("ok"):
                b.db.set_meta("ultimo_vacuum", _hoje())
                logger.info("VACUUM: %s", r.get("mensagem", ""))
            else:
                logger.warning("VACUUM falhou: %s", r.get("mensagem", ""))
    except Exception as e:
        logger.warning("VACUUM: não executado (%s)", e)
    if modulo_ativo("pncp"):
        try:
            from services import pncp_service as _pncp
            n = _pncp.corrigir_links(b.db)
            if n:
                logger.info("PNCP: %s link(s) corrigido(s).", n)
        except Exception as e:
            logger.warning("PNCP: correção de links não executada (%s)", e)
    try:
        r = b.db.recalcular_hashes_vendas()
        if r.get("atualizados"):
            logger.info("Vendas: %s hashes recalculados (%s repetidos).",
                        r["atualizados"], r.get("hashes_repetidos", 0))
    except Exception as e:
        logger.warning("Vendas: recálculo de hashes adiado (%s)", e)
    if diaria:
        b.db.set_meta(META_MANUTENCAO, _hoje())
    return True


def _esperar_fim(modulo, limite_s: int = 6 * 3600):
    """Espera a thread de varredura do módulo terminar (o `_estado` é dele)."""
    t0 = time.time()
    while time.time() - t0 < limite_s:
        with modulo._lock:
            if not modulo._estado.get("rodando"):
                return
        time.sleep(5)
    logger.warning("Varredura de %s passou de %s s — a trava expira sozinha.",
                   modulo.__name__, limite_s)


def varredura_pncp(b):
    from app.routers import pncp as m
    if not m.iniciar_varredura_automatica(b):
        return None  # já rodou hoje, PNCP indisponível ou já rodando aqui
    _esperar_fim(m)
    # ADICIONADO em 10/11/2026: recoleta em lote (limite=50) os itens marcados
    # com suspeita_truncagem DEPOIS da varredura. Qualquer falha é só logada e
    # nunca derruba a rotina diária (Foco 2).
    try:
        from services import pncp_service
        rec = pncp_service.recoletar_itens_truncados(b.db, limite=50)
        logger.info("Rotina PNCP — recoleta de itens truncados: %s", rec)
    except Exception as e:
        logger.warning("Rotina PNCP — recoleta de truncados falhou (%s)", e)
    return True


def varredura_oportunidades(b):
    from app.routers import oportunidades as m
    if not m.iniciar_varredura_automatica(b):
        return None
    _esperar_fim(m)
    # Esta varredura só marca o dia quando COMPLETA. Se não marcou, falhou:
    # devolve False para a trava ficar como espera (6 h) — sem isso o
    # agendador repetiria a varredura inteira a cada 10 minutos com o PNCP
    # fora do ar (visto no teste de fumaça de 06/10/2026).
    return b.db.get_meta(m.META_AUTO, "") == _hoje()


def backup(b):
    from app.rotina_backup import executar_backup_diario
    return executar_backup_diario(b)


def capag(b):
    """Verificação diária do CKAN do Tesouro. Marca antes de rodar (mesma
    regra de antes: se falhar no meio, não insiste a cada reinício)."""
    if b.db.get_meta("capag_ultima_verificacao", "") == _hoje():
        return None
    b.db.set_meta("capag_ultima_verificacao", _hoje())
    from services import capag_service as _capag
    r = _capag.verificar_atualizacao(b.db)
    for tipo, info in (r or {}).items():
        if info.get("atualizado"):
            logger.info("CAPAG: %s atualizado (referência %s).", tipo, info.get("referencia", "?"))
    return True


def kpi_processos(b):
    """Importa a planilha "KPI DE PROCESSOS DIÁRIO" do e-mail do dia.

    O e-mail chega de manhã (~8h30), depois da hora das rotinas. Por isso
    "ainda não chegou" devolve None (pulada, sem espera de falha): o agendador
    confere de novo a cada 10 minutos até achar. Já importado hoje -> None.
    Só falha de verdade (planilha com coluna faltando, arquivo ilegível)
    devolve False e entra na espera de 1 h."""
    from datetime import date, time as dtime
    from services import kpi_processos as K
    # Pedidos por arquivo (baixar anexos antigos / reconstruir o histórico) —
    # ver services/kpi_historico.py. Nunca derruba a rotina.
    try:
        from services import kpi_historico
        if kpi_historico.atender_pedidos(b.db):
            logger.info("KPI: pedidos de histórico atendidos.")
    except Exception:  # noqa: BLE001
        logger.exception("KPI: falha ao atender pedidos de histórico.")
    if not K.outlook_disponivel():
        return None
    ult = K.status(b.db).get("ultima_carga_ok")
    if ult and ult.get("data_planilha") == date.today().isoformat():
        # Planilha do dia já entrou; contratos/vendas podem ter mudado depois.
        from services import kpi_ligacao, kpi_nao_captados
        kpi_ligacao.recalcular_se_velho(b.db)
        kpi_nao_captados.recalcular_se_velho(b.db)  # PNCP muda com as varreduras
        from services import kpi_dl_andamento
        kpi_dl_andamento.recalcular_se_velho(b.db)
        return None
    from app.routers.kpi import pasta_anexos, limpar_anexos_antigos
    try:
        r = K.importar_do_outlook(b.db, pasta_anexos(),
                                  desde=datetime.combine(date.today(), dtime.min),
                                  data_exigida=date.today().isoformat())
    except K.ErroCarga as e:
        # Ainda não chegou (ou chegou só um anexo de outro dia): pulada, sem
        # espera de 1 h — o agendador tenta de novo em 10 min.
        if "Nenhum e-mail" in str(e) or "ainda não chegou" in str(e):
            return None
        raise
    limpar_anexos_antigos(pasta_anexos())
    if r["status"] == "erro":
        logger.error("KPI: %s", r.get("mensagem"))
        return False
    return None if r["status"] == "ja_importado" else True



def dados_publicos(b):
    """Dados abertos dos estados e plano de compras — a busca é POR DEMANDA.
    Esta rotina só atualiza o que já está em uso e passou de
    DADOS_PUBLICOS_AUTO_DIAS dias (padrão 7) sem atualizar; nada vencido ->
    None (pulada). Ver services/dados_publicos/coleta.py."""
    from services.dados_publicos import coleta
    return coleta.rotina_automatica(b)


def licitacoes_nacional(b):
    """Vencedores e preços das 27 UFs + contratos federais vigentes — 18/11/2026.

    Decisão do Luiz: a coleta é nacional e não depende de ninguém clicar.
    Cada UF no máximo 1×/dia (incremental); incompleta -> False (espera 1 h e
    refaz só o que faltou). Ver services/dados_publicos/coleta.py."""
    from services.dados_publicos import coleta
    return coleta.rotina_licitacoes_nacional(b)


def prospeccao_nacional(b):
    """Prospecção do PNCP em todo o Brasil, N moléculas por rodada em rodízio — 18/11/2026.

    Desligada até PROSPECCAO_NACIONAL_POR_RODADA > 0 no .env (medir antes:
    scripts/medicoes/medir_prospeccao_nacional.py). Não roda junto com uma
    varredura manual da Prospecção."""
    from services import prospeccao_service as svc
    if svc.por_rodada_nacional() <= 0:
        return None
    from app.routers import prospeccao as m
    with m._lock:
        if m._estado.get("rodando"):
            return None
        m._estado.update({"rodando": True, "iniciado_por": "agendador (Brasil)", "mensagem": "Prospecção nacional"})
    try:
        r = svc.rodada_nacional(b.db)
    finally:
        with m._lock:
            m._estado["rodando"] = False
    if r is None:
        return None
    return bool(r.get("ok")) and not r.get("abortado")


def pncp_atualizacoes(b):
    """PNCP — "o que mudou desde ontem" nas compras que o sistema já acompanha — 23/11/2026.

    Lê as listas diárias de mudanças do PNCP (/api/consulta/v1/*/atualizacao),
    fica só com as compras de cruzamentos/oportunidades e relê o resultado só
    delas: o vencedor aparece no dia seguinte, sem esperar o rodízio da
    varredura. Dia com falha na fonte -> False (espera 1 h e refaz o dia).
    Ver services/pncp_atualizacoes.py."""
    from services import pncp_atualizacoes
    r = pncp_atualizacoes.rodar(b.db)
    if not r["dias_lidos"] and r["completo"]:
        return None
    return bool(r["completo"])


def esferas_pncp(b):
    """Esfera (Município/Estado/União) dos órgãos publicadores novos — 30/10/2026.

    Consulta o cadastro do PNCP só para CNPJs ainda não consultados: a 1ª
    rodada cobre o acervo (~2.100 órgãos, alguns minutos); as seguintes, só os
    órgãos novos do dia. Parou no meio (rede/recusa) -> False: a trava espera
    e a próxima rodada continua de onde parou."""
    from services import esfera_orgao
    r = esfera_orgao.completar(b.db, limite=3000)
    return not r["interrompido"]


def auditoria_valores(b):
    """Auditoria diária dos valores (15/12/2026, "valor errado não pode haver"): conta as inconsistências
    conhecidas, compara com a linha de base e grava logs/auditoria_valores_AAAAMMDD.txt; o admin vê o alerta
    no /api/health. SÓ LEITURA no banco. Alerta NÃO é falha da rotina; erro de checagem é (entra na espera de 1 h)."""
    from services import auditoria_valores as A
    r = A.rodar(b.db.get_read_connection())
    if r["erros"]:
        logger.error("auditoria_valores: checagem com erro: %s", ", ".join(r["erros"]))
        return False
    return True


#: (nome da trava, função, prazo da trava em s, módulo exigido ou None)
#: O prazo cobre a rotina mais lenta com folga; se o processo morrer, a trava
#: expira e a próxima rodada assume.
ROTINAS = [
    ("manutencao", manutencao, 2 * 3600, None),
    ("backup", backup, 1 * 3600, None),
    ("pncp", varredura_pncp, 6 * 3600, "pncp"),
    ("pncp_atualizacoes", pncp_atualizacoes, 2 * 3600, "pncp"),
    ("esferas_pncp", esferas_pncp, 1 * 3600, "pncp"),
    ("oportunidades", varredura_oportunidades, 6 * 3600, "oportunidades"),
    ("capag", capag, 1 * 3600, "prospeccao"),
    ("kpi_processos", kpi_processos, 1 * 3600, "kpi"),
    ("auditoria_valores", auditoria_valores, 1 * 3600, None),
    ("dados_publicos", dados_publicos, 2 * 3600, "mercado"),
    ("licitacoes_nacional", licitacoes_nacional, 6 * 3600, "mercado"),
    ("prospeccao_nacional", prospeccao_nacional, 6 * 3600, "prospeccao"),
]


#: Depois de uma falha, a rotina automática espera isto antes de tentar de
#: novo — senão o agendador repetiria um backup quebrado ou uma varredura com
#: o PNCP fora do ar a cada 10 minutos. A varredura MANUAL não espera.
ESPERA_APOS_FALHA_S = 3600


def _em_espera(b, nome) -> bool:
    try:
        ate = float(b.db.get_meta(f"espera_{nome}", "0") or 0)
    except (TypeError, ValueError):
        return False
    return time.time() < ate


#: Rotinas rodando AGORA neste processo (05/12/2026, item 5 dos riscos). A
#: trava do banco é por processo e reentra (`trava_rotina.dono_atual`): sem
#: este registro, a vigia diária rodaria junto uma rotina que o boot ainda
#: está rodando e, ao terminar, soltaria a trava dele.
_rodando_aqui: set[str] = set()
_rodando_lock = threading.Lock()


def executar_com_trava(nome, fn, b, ttl_s, origem="", **kw):
    """Roda `fn(b)` se conseguir a trava. Devolve 'ocupada', 'espera',
    'pulada', 'ok' ou 'falhou'. Em falha, a rotina automática entra em espera
    de `ESPERA_APOS_FALHA_S` antes da próxima tentativa.

    'ocupada' também quando a rotina já está rodando neste mesmo processo
    (05/12/2026); nesse caso a trava de quem está rodando fica intocada."""
    if _em_espera(b, nome):
        return "espera"
    with _rodando_lock:
        if nome in _rodando_aqui:
            logger.debug("Rotina '%s': já está rodando neste processo — pulada.", nome)
            return "ocupada"
        _rodando_aqui.add(nome)
    try:
        return _rodar_com_trava(nome, fn, b, ttl_s, origem, **kw)
    finally:
        with _rodando_lock:
            _rodando_aqui.discard(nome)


def _rodar_com_trava(nome, fn, b, ttl_s, origem, **kw):
    if not trava_rotina.reivindicar(b.db, nome, ttl_s, origem=origem):
        logger.info("Rotina '%s': outro processo está rodando — pulada aqui.", nome)
        return "ocupada"
    ok = False
    try:
        r = fn(b, **kw)
        ok = r is not False
    except Exception:
        logger.exception("Rotina '%s' falhou.", nome)
        r = False
    finally:
        trava_rotina.liberar(b.db, nome)
    if not ok:
        b.db.set_meta(f"espera_{nome}", str(time.time() + ESPERA_APOS_FALHA_S))
        logger.error("Rotina '%s' terminou com falha — nova tentativa em %s min.",
                     nome, ESPERA_APOS_FALHA_S // 60)
        return "falhou"
    return "pulada" if r is None else "ok"


#: Rotinas que, no modo padrão (sem agendador), a API continua tentando ao
#: longo do dia, com este intervalo em segundos. O KPI chega por e-mail ~8h30,
#: DEPOIS do boot: sem isto, a planilha do dia só entrava no próximo reinício
#: da API (medido em 26/10/2026 — a API subiu 08:24 e ninguém tentou de novo).
#: A rotina sai na hora quando a planilha de hoje já entrou, e a espera de
#: 1 h após falha continua valendo (`executar_com_trava`).
REPETIR_NO_BOOT = {"kpi_processos": 10 * 60}


def _vigia(nome, fn, b, ttl, intervalo, _dormir=time.sleep, _voltas=None):
    """Roda a rotina agora e de novo a cada `intervalo` s, enquanto a API viver."""
    n = 0
    while _voltas is None or n < _voltas:
        try:
            executar_com_trava(nome, fn, b, ttl, "api-vigia")
        except Exception:  # noqa: BLE001 — a vigia não pode morrer
            logger.exception("Vigia da rotina '%s' falhou; tenta de novo.", nome)
        n += 1
        _dormir(intervalo)


#: Intervalo da vigia diária da API, em s: o mesmo do agendador externo.
INTERVALO_VIGIA_S = 600


def _vigia_diaria(b, intervalo: int = INTERVALO_VIGIA_S, _dormir=time.sleep, _voltas=None):
    """Modo padrão (sem agendador): refaz a rodada do agendador
    (`rodar_rotinas_do_dia`) a cada `intervalo` s, enquanto a API viver.

    05/12/2026 (item 5 dos riscos): as rotinas só rodavam quando a API subia.
    De pé desde 03/12 17:34, a API não rodou rotina, backup nem VACUUM em
    04/12, e o "nova tentativa em 60 min" da falha não tinha laço que o
    cumprisse. Cada rotina se pula sozinha se já rodou no dia; a rodada
    respeita HORA_ROTINAS e a espera após falha. Dorme antes da 1ª volta,
    porque o boot acabou de disparar tudo; o que o boot ainda estiver rodando
    volta 'ocupada' (registro em `executar_com_trava`). As de
    `REPETIR_NO_BOOT` ficam de fora: já têm vigia própria."""
    n = 0
    while _voltas is None or n < _voltas:
        _dormir(intervalo)
        try:
            r = rodar_rotinas_do_dia(b, excluir=set(REPETIR_NO_BOOT), origem="api-vigia-diaria")
            feitas = {k: v for k, v in r.items() if v in ("ok", "falhou")}
            if feitas:
                logger.info("Vigia diária: %s", ", ".join(f"{k}={v}" for k, v in feitas.items()))
        except Exception:  # noqa: BLE001 — a vigia não pode morrer
            logger.exception("Vigia diária falhou; tenta de novo no próximo intervalo.")
        n += 1


def iniciar_no_boot(b) -> list[str]:
    """Modo padrão (sem agendador): cada rotina na sua thread, como antes.
    As de `REPETIR_NO_BOOT` ficam numa vigia que repete ao longo do dia; as
    demais voltam pela vigia diária (05/12/2026), que refaz a rodada do
    agendador a cada 10 min. Devolve os nomes disparados (para o log do boot)."""
    disparadas = []
    for nome, fn, ttl, modulo in ROTINAS:
        if modulo and not modulo_ativo(modulo):
            continue
        if nome in REPETIR_NO_BOOT:
            alvo, args = _vigia, (nome, fn, b, ttl, REPETIR_NO_BOOT[nome])
        else:
            alvo, args = executar_com_trava, (nome, fn, b, ttl, "api-boot")
        threading.Thread(target=alvo, args=args, daemon=True, name=f"rotina-{nome}").start()
        disparadas.append(nome)
    threading.Thread(target=_vigia_diaria, args=(b,), daemon=True,
                     name="rotinas-vigia-diaria").start()
    logger.info("Vigia diária: a rodada das rotinas se repete a cada %s min enquanto a API viver.",
                INTERVALO_VIGIA_S // 60)
    return disparadas


def rodar_rotinas_do_dia(b, agora: datetime | None = None, excluir=(),
                         origem: str = "agendador") -> dict:
    """Uma rodada do agendador: antes da hora marcada, nada; depois, a
    manutenção primeiro (VACUUM antes das varreduras) e as demais em paralelo,
    como no boot da API — a varredura do PNCP leva horas e não pode atrasar
    as outras. Cada rotina se pula sozinha se já rodou hoje. Volta quando
    todas terminam. `excluir`: rotinas que quem chama já repete por conta
    própria (a vigia diária da API deixa de fora as de REPETIR_NO_BOOT).
    `origem` vai para a trava: é o que outro processo vê como dono."""
    agora = agora or datetime.now()
    if agora.hour < hora_rotinas():
        return {}
    resultado = {}
    ativas = [(n, f, t) for n, f, t, mod in ROTINAS
              if (not mod or modulo_ativo(mod)) and n not in excluir]
    for nome, fn, ttl in ativas:
        if fn is manutencao:
            resultado[nome] = executar_com_trava(nome, fn, b, ttl, origem=origem, diaria=True)

    def _uma(nome, fn, ttl):
        resultado[nome] = executar_com_trava(nome, fn, b, ttl, origem=origem)

    threads = [threading.Thread(target=_uma, args=(n, f, t), name=f"rotina-{n}", daemon=True)
               for n, f, t in ativas if f is not manutencao]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return resultado
