"""
Portão C5 (04/09/2026): a busca REAL do critério 1.

Roda a varredura de prospecção SACITUZUMABE GOVITECANA / UF CE / "somente em
aberto" contra a API do PNCP, e lista as linhas gravadas com o edital
07620396000119-1-000015/2026 e o `confirmado_por` de cada uma.

POR QUE EXISTE: o critério 1 da onda começou com uma busca real que devolveu
zero na tela do Luiz. O `test_aceita_por_objeto_item_mudo` usa fixture; só a
busca ao vivo contra o PNCP fecha o critério de verdade. Esta máquina de dev
NÃO tem rede para a API (ver memória docker-wsl-quebrado) — rodar na máquina
do Luiz e colar a saída no relatório.

USO (na máquina com rede, raiz do projeto):
    python scripts/portao_c5_busca_real.py

Só LÊ o banco depois da varredura; a varredura em si usa o fluxo real do
backend (varrer com apenas_abertos=True). Sem `dados.db` com as linhas novas
gravadas, o script diz que não achou a linha e sai com código 2.
"""
import os
import sys

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

CAMINHO = os.environ.get("ONCOPROD_DB") or os.path.join(_RAIZ, "dados.db")
CONTROLE_ALVO = "07620396000119-1-000015/2026"
MOLECULA = "SACITUZUMABE GOVITECANA"

import sqlite3   # noqa: E402


def main():
    # 1) Varredura real (rede). Reusa o serviço de prospecção do backend.
    from services import prospeccao_service as prosp

    print("== 1) VARREndo SACITUZUMABE GOVITECANA / CE / somente em aberto ==",
          flush=True)
    print("(isso faz requisições reais ao PNCP; pode levar ~1 min)", flush=True)
    r = prosp.varrer(
        None,  # db — veja nota abaixo
    )
    print("retorno da varredura:", {k: v for k, v in r.items()
                                    if k != "descartados_detalhe"}, flush=True)
    dd = r.get("descartados_detalhe") or []
    for d in dd[:20]:
        print("  descartado:", d, flush=True)

    # 2) Confere no banco a linha do edital testemunha.
    conn = sqlite3.connect(CAMINHO)
    conn.row_factory = sqlite3.Row
    linhas = conn.execute(
        "SELECT numero_controle, principio_ativo, confirmado_por, "
        "       descricao_item, titulo, objeto, data_varredura "
        "FROM pncp_prospeccao WHERE numero_controle=?",
        (CONTROLE_ALVO,)).fetchall()
    conn.close()

    print("\n== 2) linha do edital testemunha no banco ==", flush=True)
    if not linhas:
        print(f"NÃO achei {CONTROLE_ALVO} em pncp_prospeccao.", flush=True)
        print("Se a varredura acima rodou com um db diferente (None abre o", flush=True)
        print("dados.db do cwd), aponte ONCOPROD_DB para o banco certo.", flush=True)
        return 2

    for l in linhas:
        print(f"  controle     : {l['numero_controle']}", flush=True)
        print(f"  molécula     : {l['principio_ativo']}", flush=True)
        print(f"  confirmado_por: {l['confirmado_por']!r}", flush=True)
        print(f"  descricao_item: {l['descricao_item']!r}", flush=True)
        print(f"  título       : {l['titulo'][:120]}", flush=True)
        print(f"  objeto       : {l['objeto'][:160]}", flush=True)
        print(f"  varredura    : {l['data_varredura']}", flush=True)

    # 3) Verdicto do critério 1.
    ok = any(l["confirmado_por"] == "objeto"
             and l["descricao_item"] == ""
             for l in linhas)
    print("\n== VEREDITO ==", flush=True)
    if ok:
        print("CRITÉRIO 1 OK: edital aparece com confirmado_por=objeto e", flush=True)
        print("descricao_item vazio (a molécula está só no objeto).", flush=True)
        return 0
    print("CRITÉRIO 1 NÃO confirmado — a linha existe mas o confirmado_por", flush=True)
    print("não é 'objeto'. Investigar antes de considerar a onda fechada.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
