"""Atualizador geral das fontes externas — 18/11/2026 (pedido do Luiz).

Roda, numa única execução e uma depois da outra, todas as rotinas que buscam
dado FORA da Oncoprod (PNCP, Compras.gov, Portal da Transparência, portais
estaduais, tribunais de contas, plano de compras, CAPAG, prospecção), para
deixar a noite rodando — com o sistema aberto ou fechado.

Reaproveita as MESMAS rotinas do agendador (app/rotinas.py) e a MESMA trava no
banco: se a API ou o agendador estiverem rodando a mesma fonte, ela é pulada
aqui ("ocupada") — nunca roda em dobro. Cada fonte é incremental (guarda até
onde leu). Uma fonte que falha não para as outras.

Fora daqui (internos da Oncoprod, têm caminho próprio): KPI do e-mail,
vendas/títulos/reservas, Onco+/MobileLink, manutenção pesada do banco.

Uso: scripts/atualizar_tudo.py (ou ATUALIZAR_TUDO.bat na raiz).
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("oncoprod.atualizador")


@dataclass
class Etapa:
    nome: str            # nome curto (usado em --so)
    titulo: str          # o que aparece no relatório
    trava: str           # nome da trava no banco (o mesmo das rotinas)
    ttl: int             # prazo da trava
    modulo: str | None   # módulo do sistema que precisa estar ligado
    fn: object           # fn(b, forcar) -> True / False / None
    metas_do_dia: tuple = field(default_factory=tuple)   # apagadas com --forcar


def _detalhe_coleta() -> dict:
    from services.dados_publicos import coleta
    return coleta.estado().get("resultado") or {}


def etapas_padrao() -> list[Etapa]:
    from app import rotinas
    from app.routers import oportunidades as rop
    from app.routers import pncp as rpncp
    from services.dados_publicos import coleta

    def portais(b, f):
        # Explícito: roda mesmo com DADOS_PUBLICOS_AUTO_DIAS=0; --forcar = tudo que não
        # foi atualizado hoje (em vez de esperar os N dias).
        if f:
            os.environ["DADOS_PUBLICOS_AUTO_DIAS"] = "1"
        elif coleta.auto_dias() == 0:
            os.environ["DADOS_PUBLICOS_AUTO_DIAS"] = str(coleta.AUTO_DIAS_PADRAO)
        r = coleta.rotina_automatica(b)
        return r

    return [
        Etapa("backup", "Backup do banco", "backup", 3600, None, lambda b, f: rotinas.backup(b)),
        Etapa("pncp", "PNCP — cruzamento com os nossos contratos", "pncp", 6 * 3600, "pncp",
              lambda b, f: rotinas.varredura_pncp(b), (rpncp.META_AUTO,)),
        Etapa("atualizacoes", "PNCP — o que mudou desde ontem (vencedor, preço, situação)", "pncp_atualizacoes",
              2 * 3600, "pncp", lambda b, f: rotinas.pncp_atualizacoes(b)),
        Etapa("esferas", "PNCP — esfera dos órgãos novos", "esferas_pncp", 3600, "pncp",
              lambda b, f: rotinas.esferas_pncp(b)),
        Etapa("oportunidades", "PNCP — oportunidades (editais abertos)", "oportunidades", 6 * 3600,
              "oportunidades", lambda b, f: rotinas.varredura_oportunidades(b), (rop.META_AUTO,)),
        Etapa("vencedores", "Vencedores e preços (27 UFs, TCE-RS, contratos federais, RN, RS)",
              "licitacoes_nacional", 6 * 3600, "mercado",
              lambda b, f: coleta.rotina_licitacoes_nacional(b, forcar=f)),
        Etapa("portais", "Portais estaduais de despesa (11 UFs, TCE-RJ) e plano de compras",
              "dados_publicos", 4 * 3600, "mercado", portais),
        Etapa("capag", "CAPAG (Tesouro)", "capag", 3600, "prospeccao",
              lambda b, f: rotinas.capag(b), ("capag_ultima_verificacao",)),
        Etapa("prospeccao", "Prospecção nacional (se ligada)", "prospeccao_nacional", 6 * 3600, "prospeccao",
              lambda b, f: rotinas.prospeccao_nacional(b)),
    ]


ROTULO = {"ok": "atualizou", "pulada": "já estava em dia / nada a fazer", "ocupada": "OCUPADA (outro processo rodando)",
          "espera": "em espera após falha recente (use --forcar)", "falhou": "INCOMPLETA / FALHOU",
          "desligada": "módulo desligado"}


def rodar(b, etapas: list[Etapa], forcar: bool = False, so: set | None = None, ativo=None) -> list[dict]:
    """Roda as etapas em sequência sob a trava das rotinas. Devolve uma linha por etapa."""
    from app import rotinas
    ativo = ativo or (lambda m: True)
    out = []
    for e in etapas:
        if so and e.nome not in so:
            continue
        if e.modulo and not ativo(e.modulo):
            out.append({"etapa": e.nome, "titulo": e.titulo, "status": "desligada", "segundos": 0})
            continue
        if forcar:
            b.db.set_meta(f"espera_{e.trava}", "0")
            for m in e.metas_do_dia:
                b.db.set_meta(m, "")
        logger.info("=== %s", e.titulo)
        t0 = time.time()
        try:
            status = rotinas.executar_com_trava(e.trava, e.fn, b, e.ttl, "atualizador", f=forcar)
        except Exception:  # noqa: BLE001 — uma etapa não derruba as outras
            logger.exception("Etapa %s falhou", e.nome)
            status = "falhou"
        linha = {"etapa": e.nome, "titulo": e.titulo, "status": status, "segundos": round(time.time() - t0)}
        if e.nome == "atualizacoes":
            try:
                import json
                from services import pncp_atualizacoes
                rel = json.loads(b.db.get_meta(pncp_atualizacoes.META_RESULTADO, "") or "{}")
                linha["resumo"] = pncp_atualizacoes.resumo(rel)
            except Exception:  # noqa: BLE001
                pass
        if e.nome in ("vencedores", "portais"):
            try:
                linha["detalhe"] = _detalhe_coleta()
            except Exception:  # noqa: BLE001
                pass
        logger.info("=== %s: %s em %ss", e.titulo, ROTULO.get(status, status), linha["segundos"])
        out.append(linha)
    return out


def _resumo_detalhe(d: dict) -> list[str]:
    linhas = []
    for k, v in (d or {}).items():
        if isinstance(v, dict):
            bur = v.get("buracos") or {}
            if v.get("erro"):
                linhas.append(f"      {k}: ERRO {str(v['erro'])[:150]}")
            elif v.get("completo") is False or v.get("incompletos"):
                linhas.append(f"      {k}: incompleto {str(v.get('detalhe') or v.get('incompletos') or '')[:150]}")
            elif v.get("aguardando"):
                # 19/11/2026: mês que a fonte ainda não publicou não é falha
                linhas.append(f"      {k}: aguardando a fonte publicar {', '.join(v['aguardando'])}")
            elif bur.get("relidos") or bur.get("pendentes"):
                txt = f"      {k}: ok"
                if bur.get("relidos"):
                    txt += f" · buraco relido {', '.join(bur['relidos'])}"
                if bur.get("pendentes"):
                    txt += f" · ainda pendente {', '.join(bur['pendentes'])}"
                linhas.append(txt)
            else:
                n = v.get("gravados", v.get("contratos_gravados", ""))
                linhas.append(f"      {k}: ok{f' · {n} gravados' if n != '' else ''}")
    return linhas


def relatorio(linhas: list[dict], inicio: datetime, fim: datetime) -> str:
    txt = [f"Atualização das fontes externas — {inicio:%d/%m/%Y %H:%M} a {fim:%H:%M} "
           f"({(fim - inicio).total_seconds() / 60:.0f} min)", "=" * 78]
    for l in linhas:
        txt.append(f"{l['titulo']}: {ROTULO.get(l['status'], l['status'])} ({l['segundos'] // 60} min {l['segundos'] % 60} s)")
        if l.get("resumo"):
            txt.append(f"      {l['resumo']}")
        txt += _resumo_detalhe(l.get("detalhe"))
    ruins = [l for l in linhas if l["status"] in ("falhou", "ocupada", "espera")]
    txt += ["", "RESUMO: " + ("tudo certo." if not ruins else
                              f"{len(ruins)} etapa(s) para olhar: " + ", ".join(l['etapa'] for l in ruins)
                              + ". O que ficou incompleto é retomado na próxima execução.")]
    return "\n".join(txt)


def gravar_relatorio(raiz: Path, texto: str, inicio: datetime) -> Path:
    pasta = raiz / "logs"
    pasta.mkdir(exist_ok=True)
    p = pasta / f"atualizacao_{inicio:%Y%m%d_%H%M}.txt"
    p.write_text(texto, encoding="utf-8")
    return p
