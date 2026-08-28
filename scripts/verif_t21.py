"""
Verificação R11 da T2.1 — cache persistente de itens, contra CÓPIA do banco.

USO (rede ligada), com caminho ABSOLUTO no formato do Windows:
    cp dados.db C:\\Users\\PICHAU\\t21.db
    python verif_t21.py C:\\Users\\PICHAU\\t21.db

Roda a varredura com limite=30 DUAS vezes sobre a cópia:
  1ª popula o cache de itens; 2ª deve REUSAR (economizar requisições).
Imprime, por rodada: requisições de itens, cache hits (economizadas),
documentos imutáveis vs edital_aberto, linhas gravadas; 3 chaves de cache de
exemplo; e um resumo OK/FALHOU.

GUARDAS (V1 — o incidente de 31/07/2026):
  · O caminho TEM que ser absoluto no formato do Windows (C:\\...). /tmp não
    é absoluto no Windows e o DatabaseManager descartaria o argumento.
  · Sobrescreve ONCOPROD_DB com o caminho da cópia ANTES de qualquer import
    de database/config — o _resolve_db_path só recarrega o .env quando a
    variável NÃO existe; com ela definida, todo ramo aterrissa na cópia.
  · Guarda dura: depois de instanciar, lê de volta o db.db_path RESOLVIDO,
    imprime como PRIMEIRA linha da saída e aborta (sys.exit(2)) se não for
    exatamente o da cópia.

NUNCA toca dados.db. Não altera arquivo do projeto além deste script.
"""
import os
import sys

# A raiz do projeto precisa estar no sys.path: rodando de dentro de scripts/,
# o Python não acha o `database` da raiz (mesmo padrão do tests/conftest.py).
_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python verif_t21.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)

# V1 (guarda 2): SOBRESCREVE o ONCOPROD_DB com a cópia, ANTES de qualquer
# import de database/config. Com a variável definida, _resolve_db_path não
# recarrega o .env e todo ramo aterrissa na cópia.
os.environ["ONCOPROD_DB"] = CAMINHO

import database  # noqa: E402  (após setar a env)
from services import pncp_service as svc  # noqa: E402

# V1 (guarda 3): confere o caminho REALMENTE resolvido e aborta se não for a
# cópia. Esta linha é a PRIMEIRA da saída — é o que se confere antes de
# olhar qualquer número.
db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'. Abortando.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}")


def _estados_cache():
    conn = db.get_connection()
    try:
        linhas = conn.execute(
            "SELECT encerramento_proposta FROM pncp_itens_cache").fetchall()
    finally:
        conn.close()
    imutaveis = sum(1 for (enc,) in linhas if not svc.proposta_aberta(enc))
    abertos = len(linhas) - imutaveis
    return imutaveis, abertos


def _rodada(alvos, rotulo):
    r = svc.varrer(db, alvos, dias=365, categorias=("Edital",),
                   incluir_vencedor=False)
    # A métrica vem do contador interno que varrer cria por execução (V2) —
    # V3 separa imutável × aberto no resultado.
    imutaveis, abertos = _estados_cache()
    print(f"[{rotulo}] alvos={r.get('alvos')} achados={r.get('achados')} "
          f"req_itens={r.get('itens_requisicoes')} "
          f"hits={r.get('itens_economizadas')} "
          f"rede_imutaveis={r.get('itens_rede_imutaveis')} "
          f"imutaveis={imutaveis} abertos={abertos} "
          f"gravadas={r.get('gravados')}")
    return r


def main():
    alvos = svc.listar_alvos_hibrido(db, escopo="recentes", limite=30,
                                     fatia_valor=10)
    print(f"alvos na seleção: {len(alvos)}")

    r1 = _rodada(alvos, "rodada 1 (popula cache)")
    r2 = _rodada(alvos, "rodada 2 (deve reusar)")

    conn = db.get_connection()
    try:
        chaves = [c[0] for c in conn.execute(
            "SELECT chave FROM pncp_itens_cache LIMIT 3")]
    finally:
        conn.close()
    print("chaves de cache (exemplo):")
    for c in chaves:
        print(f"  {c}")

    # V3 (critério): ZERO chamada à REDE na 2ª rodada para documentos
    # IMUTÁVEIS (rede_imutaveis == 0). Edital aberto PODE revalidar — não
    # pode mascarar o resultado. `rede_imutaveis` conta só o que baixou da
    # rede (o `req_itens` conta também os hits de cache).
    ok = (r2.get("itens_rede_imutaveis", -1) == 0
          and r2.get("itens_economizadas", 0) > 0)
    print("RESUMO:", "OK" if ok else "FALHOU",
          f"(rede_imutaveis 2ª={r2.get('itens_rede_imutaveis')}, "
          f"hits 2ª={r2.get('itens_economizadas')}, "
          f"req_total 1ª={r1.get('itens_requisicoes')}, "
          f"req_total 2ª={r2.get('itens_requisicoes')})")


if __name__ == "__main__":
    main()
