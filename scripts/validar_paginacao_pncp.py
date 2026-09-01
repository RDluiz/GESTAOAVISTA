"""
Validação ao vivo da paginação do PNCP — Onda 2.5, seção 4 do prompt.

Três perguntas sobre os endpoints `/orgaos/{cnpj}/compras/{ano}/{seq}/itens`
e `/atas` (chave truncada conhecida 05461142000170 / 2026 / 52):

  1. `pagina=2` devolve itens? (a paginação existe e nós não usávamos?)
  2. `tamanhoPagina` aceita mais de 100 (200, 500, 1000)?
  3. A resposta traz total de registros/páginas ou só a lista?

DESCARTÁVEL (R1): este script não faz parte do sistema; o resultado vai
para o PR e para o comentário datado no pncp_api.py.

USO (COM rede):
    python scripts/validar_paginacao_pncp.py
"""
import json
import sys

import requests

# Chave truncada conhecida (medir_itens_truncados.py): 05461142000170-2026-52
CNPJ = "05461142000170"
ANO = 2026
SEQ = 52
BASE = "https://pncp.gov.br/api/pncp/v1/orgaos"

TAMANHOS = (100, 200, 500, 1000)


def _forma(corpo, n):
    """Resumo do que a resposta contém (estrutura, não dados)."""
    if isinstance(corpo, dict):
        chaves = sorted(corpo.keys())
        totais = {k: corpo[k] for k in ("totalRegistros", "totalPaginas",
                                        "total", "totalElements")
                  if k in corpo}
        data = corpo.get("data")
        return (f"dict chaves={chaves} totais={totais} "
                f"data={type(data).__name__} len={len(data) if isinstance(data, list) else '?'}")
    if isinstance(corpo, list):
        return f"list len={len(corpo)}"
    return f"{type(corpo).__name__}"


def _probe(rota: str, pagina: int, tamanho: int) -> None:
    url = f"{BASE}/{CNPJ}/compras/{ANO}/{SEQ}/{rota}"
    try:
        resp = requests.get(url, params={"pagina": pagina,
                                         "tamanhoPagina": tamanho},
                            timeout=30)
    except requests.RequestException as e:
        print(f"  ERRO rede {rota} p{pagina} t{tamanho}: {e}")
        return
    n = len(resp.content)
    try:
        corpo = resp.json()
        resumo = _forma(corpo, n)
    except ValueError:
        corpo = None
        resumo = "(corpo não-JSON)"
    print(f"  {rota} pagina={pagina:>3} tamanho={tamanho:>4} "
          f"-> HTTP {resp.status_code} ({n}b) {resumo}")
    return corpo


def main() -> None:
    print("=" * 78)
    print(f"VALIDACAO AO VIVO DA PAGINACAO  ({CNPJ}/{ANO}/{SEQ})  — {__import__('datetime').date.today()}")
    print("=" * 78)

    for rota in ("itens", "atas"):
        print(f"\n--- /{rota} ---")

        # Pergunta 1: a página 2 existe?
        c1 = _probe(rota, 1, 100)
        c2 = _probe(rota, 2, 100)
        p1 = "SIM" if (isinstance(c2, list) and c2) or (
            isinstance(c2, dict) and isinstance(c2.get("data"), list)
            and c2.get("data")) else "NAO"
        print(f"  >>> pergunta 1 (pagina=2 traz itens?): {p1}")

        # Pergunta 2: tamanhoPagina > 100?
        for tam in TAMANHOS:
            _probe(rota, 1, tam)

        # Pergunta 3: totais na resposta?
        corpo = c1
        if isinstance(corpo, dict):
            totais = {k: corpo[k] for k in ("totalRegistros", "totalPaginas",
                                            "total", "totalElements") if k in corpo}
            print(f"  >>> pergunta 3 (totais na resposta): {totais or 'NAO ha campo de total'}")
        else:
            print("  >>> pergunta 3 (totais na resposta): NAO (resposta e lista pura)")

    print("\nSe um bloco acima mostrar HTTP 400/500, salvar o corpo para o PR:")
    for rota in ("itens", "atas"):
        try:
            r = requests.get(f"{BASE}/{CNPJ}/compras/{ANO}/{SEQ}/{rota}",
                             params={"pagina": 1, "tamanhoPagina": 500},
                             timeout=30)
            if r.status_code != 200:
                print(f"  {rota} t=500 -> HTTP {r.status_code}: {r.text[:200]}")
        except requests.RequestException as e:
            print(f"  {rota} erro: {e}")


if __name__ == "__main__":
    sys.exit(main())
