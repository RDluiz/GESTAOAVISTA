"""
Reconstrução da prospecção (T2.6.3 — Onda 2.6, nova 1ª prioridade).

POR QUE: `pncp_prospeccao` foi construída lendo listas de itens truncadas
(pré-Onda 2.5). Ela não tem achado errado (a truncagem gerava falso
NEGATIVO), tem achado FALTANDO. Medido: 3.326 linhas, 242 moléculas, 26 UFs
e ZERO com `visto=1` — reconstruir NÃO custa trabalho humano nenhum (a
premissa contrária nunca tinha sido medida). A prospecção alcança 374/440
contratações com >100 itens (85%, fora da carteira) que a revarredura de
cruzamentos não alcança.

USO (Windows), sempre sobre uma CÓPIA:
    python scripts/copiar_banco.py C:\\Users\\PICHAU\\onda26_prosp.db
    python scripts/revarrer_prospeccao.py C:\\Users\\PICHAU\\onda26_prosp.db ^
        --fonte contratos --ufs SP,RJ,RS,DF,PE,MG,BA,PB --dias 730 --limite 20

SEGURANÇA (furos fechados em 02/09/2026, Onda 2.6):
  · FURO 1 — canário re-verificado a cada N moléculas SEM cache (o ok=True
    cacheado 30 min cegaria uma rodada longa contra um host que caiu no
    meio). Se falhar, a rodada ABORTA.
  · FURO 2 — canário por molécula: a sonda é o próprio acervo. Molécula COM
    achado histórico que volta VAZIA (2 seguidas, `abortar_apos`) aborta a
    rodada ruidosamente — em vez de "K zeros" (a maior sequência natural de
    moléculas sem achado é 69).
  · FURO 3 — NUNCA apaga antes de ter o resultado. A reposição é POR
    MOLÉCULA: varre primeiro (upsert), e SÓ se a busca da molécula devolveu
    algo remove as linhas antigas dela que não voltaram (órfãos) — e só as
    com `data_publicacao` DENTRO da janela varrida (`dias`, estrito na
    esquerda, mesma regra do `_persistir` do caso 3). Fora da janela ou sem
    data permanece. Molécula que volta vazia não tem linha tocada. Não
    existe mais `--zerar`.

`--limite` corta em nº de moléculas (alfabético, U4) para rodar em lotes ao
longo de dias (R15, como o recoletar_truncados.py). Retomada: re-rodar com o
mesmo `--limite` maior — o upsert é idempotente e as já varridas não são
apagadas à toa (só as que voltaram a achar).

A prospecção NÃO tem varredura automática (só manual via aba) — rodar este
script não conflita com thread de fundo, mas NÃO use a aba Prospecção
simultaneamente. O `varrer` usa o cache de itens compartilhado já recoletado
(Onda 2.5) — os itens pós-item-100 voltam a aparecer — e o provider (T2.6.0b)
preenche a ponte numero_controle_pncp.

Medição: o script imprime ANTES (linhas/moléculas/UFs/visto), o snapshot de
histórico (a sonda), roda o lote por molécula, e DEPOIS. Se a rodada for
abortada, o erro sai ruidoso e a tabela permanece como estava para as
moléculas não concluídas.
"""
import os
import sys
from datetime import datetime

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

_ABORTAR_APOS = 2   # vazias-com-histórico seguidas que abortam a rodada


def acumular_vazia_com_historico(mol, tem_historico, seguidas, limite):
    """CONSERTO 3 — a decisão de aborto do modo 1x1, como função pura.

    O `varrer` é chamado UMA molécula por vez (granularidade do FURO 3), então
    o contador de vazias-com-histórico dentro dele nunca chega a 2 — a válvula
    ficava desarmada. O script acumula AQUI, entre as chamadas.

    Devolve (novas_seguidas, abortou, motivo). Molécula com histórico que
    volta vazia incrementa; `limite` seguidas → aborta. Sem histórico (ou
    achado, tratado pelo chamador zerando) não incrementa.
    """
    if tem_historico:
        novas = seguidas + 1
        if novas >= limite:
            return novas, True, (f"{novas} moléculas com histórico voltaram "
                                 f"vazias seguidas (última: {mol}) — provável "
                                 f"API devolvendo zero espúrio.")
        return novas, False, ""
    return seguidas, False, ""


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if len(argv) < 2:
        print("uso: python scripts/revarrer_prospeccao.py C:\\caminho\\absoluto\\da\\copia.db"
              " [--fonte contratos|prioritarios|reme] [--ufs SP,RJ] [--dias N]"
              " [--limite N] [--producao]")
        return 2

    CAMINHO = os.path.abspath(os.path.expanduser(argv[1]))
    if not os.path.isabs(CAMINHO):
        print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
        return 2
    if not os.path.exists(CAMINHO):
        print(f"RECUSADO: {CAMINHO} nao existe.")
        return 2

    fonte = "contratos"
    ufs = None
    dias = 730
    limite = None
    producao = False
    i = 2
    while i < len(argv):
        if argv[i] == "--fonte" and i + 1 < len(argv):
            fonte = argv[i + 1]
            i += 2
        elif argv[i] == "--ufs" and i + 1 < len(argv):
            ufs = [u.strip().upper() for u in argv[i + 1].split(",") if u.strip()]
            i += 2
        elif argv[i] == "--dias" and i + 1 < len(argv):
            dias = int(argv[i + 1])
            i += 2
        elif argv[i] == "--limite" and i + 1 < len(argv):
            limite = int(argv[i + 1])
            i += 2
        elif argv[i] == "--producao":
            producao = True
            i += 1
        else:
            print(f"argumento desconhecido: {argv[i]}")
            return 2

    if os.path.basename(CAMINHO) in ("dados.db", "dados.db-wal", "dados.db-shm") \
            and not producao:
        print("RECUSADO: rode sobre uma CÓPIA (scripts/copiar_banco.py). Para o "
              "banco de produção, use --producao (decisão explícita).")
        return 2

    os.environ["ONCOPROD_DB"] = CAMINHO

    import database                                          # noqa: E402
    from services import prospeccao_service as prosp          # noqa: E402

    db = database.DatabaseManager(CAMINHO)
    return _executar(db, fonte, ufs, dias, limite)


def _estado(db) -> dict:
    conn = db.get_connection()
    try:
        return {
            "linhas": conn.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0],
            "moleculas": conn.execute(
                "SELECT COUNT(DISTINCT principio_ativo) FROM pncp_prospeccao").fetchone()[0],
            "ufs": conn.execute(
                "SELECT COUNT(DISTINCT uf) FROM pncp_prospeccao").fetchone()[0],
            "visto1": conn.execute(
                "SELECT COUNT(*) FROM pncp_prospeccao WHERE visto=1").fetchone()[0],
        }
    finally:
        conn.close()


def _executar(db, fonte, ufs, dias, limite):
    from services import prospeccao_service as prosp          # noqa: E402
    import database                                          # noqa: E402

    antes = _estado(db)
    print("=" * 72)
    print(f"REVARREDURA DA PROSPECÇÃO — {os.environ.get('ONCOPROD_DB', '?')}")
    print(f"fonte={fonte} ufs={ufs or 'todas'} dias={dias} limite={limite or 'todos'}")
    print(f"ANTES: {antes['linhas']} linhas | {antes['moleculas']} moléculas | "
          f"{antes['ufs']} UFs | {antes['visto1']} visto=1")

    mols = prosp.moleculas_de(db, fonte, ufs=ufs, limite=limite or 10_000)
    print(f"moléculas no lote: {len(mols)}")
    if not mols:
        print("Nenhuma molécula — abortando.")
        return 2

    # CONSERTO 3 (02/09/2026): a sonda do aborto sobe DE ESCOPO. O `varrer` é
    # chamado UMA molécula por vez (granularidade do FURO 3), então o contador
    # interno nunca chega a 2 — a válvula ficava desarmada. O script acumula
    # AQUI, entre as chamadas.
    historico = prosp._moleculas_com_historico(db)   # a sonda (antes de escrever)
    vazias_seguidas = 0
    inicio = datetime.now()
    marco = inicio.strftime("%Y-%m-%d %H:%M:%S")
    abortado = False
    motivo = ""
    total_novos = 0
    total_removidas = 0
    for pos, mol in enumerate(mols, start=1):
        print(f"  [{pos}/{len(mols)}] {mol} ...", end=" ", flush=True)
        # Varrer UMA molécula. `com_historico=set()` + `abortar_apos` alto
        # desligam a sonda INTERNA do varrer — quem acumula e decide é este
        # laço (a re-verificação do canário, FURO 1, segue dentro do varrer).
        r = prosp.varrer(db, moleculas=[mol], ufs=ufs, dias=dias, fonte=fonte,
                         com_historico=set(), abortar_apos=999,
                         reverificar_canario_a_cada=10)
        if r.get("abortado"):
            print(f"ABORTADO: {r.get('motivo_aborto', '')}")
            abortado = True
            motivo = r.get("motivo_aborto", "")
            break
        if r.get("achados", 0) > 0:
            # FURO 3 + regra da janela: a molécula ACHOU — pode remover as
            # linhas antigas DELA que não voltaram E cuja data_publicacao está
            # DENTRO da janela varrida (dias). Fora da janela ou sem data
            # permanece (a busca não olhou lá). Nunca antes do resultado;
            # `marco` protege as linhas que acabaram de voltar.
            removidas = prosp.limpar_orfas_molecula(
                db, mol, dias=dias, desde=marco)
            total_removidas += removidas
            vazias_seguidas = 0
            print(f"{r['achados']} achados ({r.get('novos', 0)} novos, "
                  f"{removidas} órfãs dentro da janela removidas)")
        else:
            # Mensagem HONESTA: se tem histórico, é sinal fraco de zero espúrio
            # (acumula até abortar); se não tem, é normal.
            novas, abortou, motivo_ab = acumular_vazia_com_historico(
                mol, mol in historico, vazias_seguidas, _ABORTAR_APOS)
            vazias_seguidas = novas
            if mol in historico:
                print(f"0 achados COM HISTÓRICO ({vazias_seguidas} seguida(s) — "
                      f"aborta em {_ABORTAR_APOS}) — não toca em nada")
            else:
                print("0 achados (sem histórico — deixado como estava)")
            if abortou:
                abortado = True
                motivo = motivo_ab
                print(f"ABORTADO: {motivo}")
                break
        total_novos += r.get("novos", 0)

    depois = _estado(db)
    print("-" * 72)
    print(f"DEPOIS: {depois['linhas']} linhas | {depois['moleculas']} moléculas | "
          f"{depois['ufs']} UFs | {depois['visto1']} visto=1")
    print(f"novos no total: {total_novos} | órfãs removidas (dentro da janela): "
          f"{total_removidas}")
    if abortado:
        print(f"RODADA ABORTADA ({motivo}) — as moléculas não concluídas ficaram "
              "intactas. Rode de novo quando a API estabilizar (upsert idempotente).")
        return 3
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
