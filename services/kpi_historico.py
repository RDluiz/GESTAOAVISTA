"""Processos KPI — reconstrução do histórico a partir das planilhas antigas.

Pedido do Luiz (26/10/2026): importar as planilhas desde 01/10 para ter o
histórico de mudanças e analisar os dados. As planilhas antigas só existem
como anexo no Outlook, que só o backend (Windows) alcança; e o banco não
aceita escrita de fora com o backend no ar (WAL). Por isso o trabalho é pedido
por ARQUIVO numa pasta, e a rotina do KPI (que roda a cada 10 min — ver
`rotinas.REPETIR_NO_BOOT`) atende:

    Temp/KPI/historico/pedido_baixar.json       {"desde": "2026-10-01", "ate": "2026-10-26"}
        → baixa os anexos do período para a mesma pasta
        → resultado_baixar.json

    Temp/KPI/historico/pedido_reconstruir.json  {"desde": "2026-10-01"}
        → BACKUP das tabelas (kpi_*_bak_<carimbo>), limpa checklist, proposta,
          cargas e histórico, e reimporta em ORDEM DE DATA as planilhas da
          pasta (+ a mais recente de Temp/KPI); refaz as derivadas uma vez.
        → resultado_reconstruir.json

Atendido, o pedido vira `*.feito.json`. As tabelas de DECISÃO do usuário
(motivos, decisões dos não captados, de-para manual, conferências) não são
tocadas — as chaves dos itens são as mesmas em todas as planilhas.
"""
from __future__ import annotations

import glob
import json
import logging
import os
import time
from datetime import date, datetime

from services import kpi_processos as K

logger = logging.getLogger("oncoprod.kpi")

#: Tabelas refeitas pela reconstrução (as derivadas são recalculadas no fim).
TABELAS_REFEITAS = ["kpi_checklist", "kpi_proposta", "kpi_mudancas", "kpi_cargas"]


def pasta() -> str:
    try:
        from config import CAMINHOS
        base = str(CAMINHOS["TEMP"])
    except Exception:  # noqa: BLE001
        import tempfile
        base = tempfile.gettempdir()
    return os.path.join(base, "KPI", "historico")


def _escrever(caminho: str, dados: dict) -> None:
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2, default=str)
    os.replace(tmp, caminho)


def _marcar_feito(caminho: str) -> None:
    try:
        os.replace(caminho, caminho.replace(".json", f".feito_{datetime.now():%Y%m%d_%H%M%S}.json"))
    except OSError:
        pass


def planilhas_em_ordem(pasta_hist: str, desde: str, incluir: list[str] | None = None) -> list[tuple[str, str]]:
    """[(data_planilha, caminho)] — uma por data, a partir de `desde`, em ordem."""
    achados = {}
    for c in glob.glob(os.path.join(pasta_hist, "*.xlsx")) + list(incluir or []):
        dp = K.data_do_arquivo(os.path.basename(c))
        if dp and dp >= desde:
            achados[dp] = c   # a pasta do histórico vem antes; `incluir` (a do dia) sobrescreve
    return sorted(achados.items())


def reconstruir(db, desde: str, arquivos: list[tuple[str, str]], callback=None) -> dict:
    """Backup + limpa + reimporta em ordem de data. Devolve o resumo."""
    t0 = time.time()
    K.garantir_tabelas(db)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    conn = db.get_connection()
    try:
        with conn:
            # ADICIONADO em 10/11/2026 (Tarefa B5): remove as cópias _bak_ de
            # rodadas anteriores na MESMA transação que cria as novas (Foco 4:
            # mantém sempre 1 cópia de segurança por tabela refeita = 4 tabelas).
            for t in TABELAS_REFEITAS:
                antigas = [
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE ?",
                        (f"{t}_bak_%",),
                    ).fetchall()
                ]
                for nome_bak in antigas:
                    conn.execute(f"DROP TABLE IF EXISTS {nome_bak}")
            for t in TABELAS_REFEITAS:
                conn.execute(f"CREATE TABLE {t}_bak_{carimbo} AS SELECT * FROM {t}")
            for t in TABELAS_REFEITAS:
                conn.execute(f"DELETE FROM {t}")
    finally:
        conn.close()
    logger.info("KPI histórico: backup %s feito; reimportando %s planilhas", carimbo, len(arquivos))
    cargas = []
    for dp, caminho in arquivos:
        if callback:
            callback(f"Importando {os.path.basename(caminho)}...")
        try:
            r = K.importar_arquivo(db, caminho, origem="historico", derivadas=False)
        except Exception as e:  # noqa: BLE001
            r = {"status": "erro", "mensagem": str(e)}
        cargas.append({"data": dp, "arquivo": os.path.basename(caminho), "status": r.get("status"),
                       "mensagem": r.get("mensagem"), "resultado": r.get("resultado"),
                       "registros": r.get("registros"), "duracao_s": r.get("duracao_s")})
    derivadas = {}
    for nome, mod in (("ligacao", "kpi_ligacao"), ("nao_captados", "kpi_nao_captados"),
                      ("dl_andamento", "kpi_dl_andamento")):
        try:
            m = __import__(f"services.{mod}", fromlist=["recalcular"])
            derivadas[nome] = m.recalcular(db)
        except Exception as e:  # noqa: BLE001
            derivadas[nome] = {"erro": str(e)}
    try:
        db.set_meta("kpi_ultima_importacao", datetime.now().isoformat(timespec="minutes"))
    except Exception:  # noqa: BLE001
        pass
    return {"backup": carimbo, "tabelas_backup": [f"{t}_bak_{carimbo}" for t in TABELAS_REFEITAS],
            "cargas": cargas, "derivadas": derivadas, "segundos": round(time.time() - t0, 1)}


META_DATA_FATO = "kpi_data_fato_preenchida"


def precisa_preencher_data_do_fato(db) -> str | None:
    """Data da 1ª planilha, se há histórico e nenhuma mudança tem data do fato.
    Uma vez só: grava `kpi_data_fato_preenchida` no app_meta ao disparar."""
    ler = getattr(db, "get_meta", None)
    if ler is None or ler(META_DATA_FATO):
        return None
    K.garantir_tabelas(db)
    conn = db.get_connection()
    try:
        n, com = conn.execute("SELECT COUNT(*), COUNT(data_fato) FROM kpi_mudancas").fetchone()
        if not n or com:
            return None
        r = conn.execute("SELECT MIN(data_planilha) FROM kpi_cargas WHERE status='ok'").fetchone()
        return r[0] if r else None
    finally:
        conn.close()


def atender_pedidos(db) -> list[str]:
    """Chamado pela rotina do KPI. Nunca levanta exceção."""
    feitos = []
    p = pasta()
    if not os.path.isdir(p):
        return feitos
    # 1) baixar
    ped = os.path.join(p, "pedido_baixar.json")
    if os.path.exists(ped):
        try:
            cfg = json.load(open(ped, encoding="utf-8"))
            desde = date.fromisoformat(cfg["desde"])
            ate = date.fromisoformat(cfg["ate"]) if cfg.get("ate") else None
            lst = K.baixar_anexos_periodo(p, desde, ate)
            _escrever(os.path.join(p, "resultado_baixar.json"),
                      {"pedido": cfg, "em": datetime.now().isoformat(timespec="seconds"), "planilhas": lst})
        except Exception as e:  # noqa: BLE001
            logger.exception("KPI histórico: falha ao baixar")
            _escrever(os.path.join(p, "resultado_baixar.json"), {"erro": str(e)})
        _marcar_feito(ped)
        feitos.append("baixar")
    # 1b) data do fato (09/11/2026): histórico gravado antes da coluna existir
    # fica sem data do fato. Uma única vez, refaz a cadeia desde a 1ª planilha.
    ped = os.path.join(p, "pedido_reconstruir.json")
    if not os.path.exists(ped):
        desde = precisa_preencher_data_do_fato(db)
        if desde:
            logger.info("KPI histórico: preenchendo a data do fato — reconstruindo desde %s", desde)
            _escrever(ped, {"desde": desde, "motivo": "data do fato"})
            try:
                db.set_meta(META_DATA_FATO, datetime.now().isoformat(timespec="seconds"))
            except Exception:  # noqa: BLE001
                pass
    # 2) reconstruir
    if os.path.exists(ped):
        try:
            cfg = json.load(open(ped, encoding="utf-8"))
            atual = sorted(glob.glob(os.path.join(os.path.dirname(p), "KPI*PROCESSOS*.xlsx")))
            arquivos = planilhas_em_ordem(p, cfg["desde"], atual)
            if not arquivos:
                raise K.ErroCarga("Nenhuma planilha na pasta do histórico para o período.")
            r = reconstruir(db, cfg["desde"], arquivos)
            _escrever(os.path.join(p, "resultado_reconstruir.json"),
                      {"pedido": cfg, "em": datetime.now().isoformat(timespec="seconds"), **r})
        except Exception as e:  # noqa: BLE001
            logger.exception("KPI histórico: falha ao reconstruir")
            _escrever(os.path.join(p, "resultado_reconstruir.json"), {"erro": str(e)})
        _marcar_feito(ped)
        feitos.append("reconstruir")
    return feitos
