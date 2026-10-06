"""A aba Oportunidades não pode amanhecer zerada por uma rodada que não terminou.

Relatado pelo Luiz em 10/09/2026: "o sistema não tem salvo as buscas... em
oportunidades agora está zerado". `pncp_oportunidades` estava com 0 linhas
enquanto `pncp_prospeccao` mostrava 8 editais com proposta ainda ABERTA — as
duas abas discordando sobre o mesmo mundo.

Três defeitos, todos da família do `silencio_da_fonte`:
  1. o DELETE do que venceu rodava mesmo quando a rodada abortou;
  2. o dia era marcado ANTES de rodar, então uma rodada que falhava bloqueava
     qualquer nova tentativa até o dia seguinte;
  3. o corte da lista de moléculas (472 no catálogo, 400 no limite manual)
     era silencioso.
"""
from datetime import date, timedelta

import pytest

from services import oportunidades_service as ops


def _linha(controle, molecula, encerramento):
    base = {c: "" for c in ops._COLS}
    base.update({"numero_controle": controle, "principio_ativo": molecula,
                 "encerramento_proposta": encerramento})
    for numerico in ("quantidade", "preco_unitario", "valor_total"):
        if numerico in base:
            base[numerico] = 0
    return base


@pytest.fixture
def com_vencidas(db_vazio):
    ontem = (date.today() - timedelta(days=10)).isoformat()
    ops._persistir(db_vazio, [_linha("X-1", "PEMBROLIZUMABE", ontem)], 1)
    return db_vazio


def test_rodada_completa_limpa_o_que_venceu(com_vencidas):
    ops._persistir(com_vencidas, [], 1, limpar_vencidas=True)
    conn = com_vencidas.get_connection()
    n = conn.execute("SELECT COUNT(*) FROM pncp_oportunidades").fetchone()[0]
    conn.close()
    assert n == 0


def test_rodada_incompleta_PRESERVA_o_acervo(com_vencidas):
    """Apagar exige ter olhado. Acervo esvaziado por rodada que abortou é
    indistinguível de 'não há oportunidade nenhuma'."""
    ops._persistir(com_vencidas, [], 1, limpar_vencidas=False)
    conn = com_vencidas.get_connection()
    n = conn.execute("SELECT COUNT(*) FROM pncp_oportunidades").fetchone()[0]
    conn.close()
    assert n == 1


def test_o_dia_so_e_marcado_quando_a_rodada_completa():
    """Marcar antes de rodar fazia uma falha bloquear o dia inteiro."""
    from pathlib import Path
    router = (Path(__file__).resolve().parent.parent / "web" / "backend" / "app" /
              "routers" / "oportunidades.py").read_text(encoding="utf-8")
    assert "if marcar_dia and completou:" in router
    assert "o dia não foi marcado, o próximo boot tenta de novo" in router


def test_a_mensagem_final_distingue_os_tres_desfechos():
    from pathlib import Path
    router = (Path(__file__).resolve().parent.parent / "web" / "backend" / "app" /
              "routers" / "oportunidades.py").read_text(encoding="utf-8")
    assert "NÃO concluída — a varredura falhou." in router
    assert "a rodada foi" in router and "acervo anterior foi preservado" in router
    assert "ficaram de fora (limite da varredura)" in router


# ── Backup: parou em 11/08/2026 e ninguém soube ──────────────────────────────

def test_backup_diario_marca_o_dia_so_depois_do_sucesso():
    """Backup que falha e marca o dia como feito é pior que backup nenhum:
    mente no status.json. `Backups/status.json` mostrava
    ultimo_sucesso=2026-08-11 e ultima_falha=null — não falhou, deixou de ser
    chamado, porque dependia de um agendador externo do Windows."""
    from pathlib import Path
    mod = (Path(__file__).resolve().parent.parent / "web" / "backend" / "app" /
           "rotina_backup.py").read_text(encoding="utf-8")
    # a marca vem DEPOIS da execução, nunca antes
    assert mod.index("backup_auto.rodar") < mod.index("set_meta(META_BACKUP")
    assert "o dia NÃO foi marcado" in mod


def test_o_app_dispara_o_backup_no_boot():
    """Desde 06/10/2026 (PLANO_ESCALA_100, etapa 2) o boot chama
    `rotinas.iniciar_no_boot`, que inclui o backup na lista de rotinas — e o
    agendador separado usa a mesma lista. A guarda continua: o backup não
    pode voltar a depender de algo de fora do app."""
    from pathlib import Path
    app_dir = Path(__file__).resolve().parent.parent / "web" / "backend" / "app"
    main = (app_dir / "main.py").read_text(encoding="utf-8")
    rot = (app_dir / "rotinas.py").read_text(encoding="utf-8")
    assert "iniciar_no_boot" in main
    assert "executar_backup_diario" in rot
    assert '("backup", backup' in rot
