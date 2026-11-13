"""Grava pequenas respostas REAIS das fontes de "Vencedores e preços" para os testes.

Rodar no Windows (a máquina que alcança os sites do governo), na pasta do projeto:

    python scripts/gravar_amostras_reais.py

Grava em tests/fixtures/reais/ (poucos KB cada). Depois, `pytest tests/test_amostras_reais.py`
confere que os leitores do sistema entendem o formato ATUAL das fontes — se o
governo mudar um campo, o teste quebra antes de a tela mostrar dado errado.
Só leitura; não toca no banco.
"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from services.dados_publicos.comum import nova_sessao  # noqa: E402

DESTINO = RAIZ / "tests" / "fixtures" / "reais"


def gravar(nome: str, conteudo) -> None:
    DESTINO.mkdir(parents=True, exist_ok=True)
    caminho = DESTINO / nome
    if isinstance(conteudo, (bytes, bytearray)):
        caminho.write_bytes(conteudo)
    else:
        caminho.write_text(json.dumps(conteudo, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"ok  {caminho.relative_to(RAIZ)}  ({caminho.stat().st_size // 1024} KB)")


def main() -> int:
    s = nova_sessao()
    s.headers.update({"Accept": "application/json"})
    hoje = date.today()
    falhas = 0

    def tentar(nome, func):
        nonlocal falhas
        try:
            func()
        except Exception as e:  # noqa: BLE001
            falhas += 1
            print(f"FALHOU  {nome}: {type(e).__name__}: {e}")

    def comprasgov_itens():
        ini = (hoje - timedelta(days=30)).isoformat()
        r = s.get("https://dadosabertos.compras.gov.br/modulo-contratacoes/2_consultarItensContratacoes_PNCP_14133",
                  params={"orgaoEntidadeCnpj": "08241754000145", "dataInclusaoPncpInicial": ini,
                          "dataInclusaoPncpFinal": hoje.isoformat(), "codigoClasse": "6505",
                          "tamanhoPagina": 10, "pagina": 1}, timeout=120)
        r.raise_for_status()
        gravar("comprasgov_itens.json", r.json())

    def comprasgov_resultados():
        r = s.get("https://dadosabertos.compras.gov.br/modulo-contratacoes/3_consultarResultadoItensContratacoes_PNCP_14133",
                  params={"orgaoEntidadeCnpj": "08241754000145", "dataResultadoPncpInicial": f"{hoje.year}-01-01",
                          "dataResultadoPncpFinal": hoje.isoformat(), "tamanhoPagina": 10, "pagina": 1}, timeout=120)
        r.raise_for_status()
        gravar("comprasgov_resultados.json", r.json())

    def pesquisa_preco():
        r = s.get("https://dadosabertos.compras.gov.br/modulo-pesquisa-preco/1_consultarMaterial",
                  params={"tipo": "codigoPdm", "codigo": "18503", "esfera": "E", "pagina": 1, "tamanhoPagina": 10},
                  timeout=120)
        r.raise_for_status()
        gravar("pesquisa_preco_trastuzumabe.json", r.json())

    def pb_itens():
        r = s.get("https://api.dados.pb.gov.br/api/v1/compras/itens_contratacoes",
                  params={"ano": hoje.year, "per_page": 5, "page": 1}, timeout=120)
        r.raise_for_status()
        gravar("pb_itens_contratacoes.json", r.json())

    def rs_licitacon():
        r = s.get("https://dados.tce.rs.gov.br/dados/licitacon/licitacao/orgao/88004.csv.zip", timeout=300)
        r.raise_for_status()
        # Guarda só o CABEÇALHO + 30 linhas de cada CSV (o pacote inteiro tem 4,4 MB).
        z = zipfile.ZipFile(io.BytesIO(r.content))
        saida = io.BytesIO()
        with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as novo:
            for n in ("item.csv", "item_prop.csv", "licitacao.csv", "pessoas.csv"):
                linhas = z.read(n).decode("utf-8-sig").splitlines()
                novo.writestr(n, "\n".join(linhas[:1] + [l for l in linhas[1:] if ",2025," in l or ",2026," in l][:30]))
        gravar("rs_licitacon_amostra.zip", saida.getvalue())

    for nome, f in [("Compras.gov.br itens", comprasgov_itens), ("Compras.gov.br resultados", comprasgov_resultados),
                    ("Pesquisa de preço", pesquisa_preco), ("PB itens", pb_itens), ("RS LicitaCon", rs_licitacon)]:
        tentar(nome, f)
    print("concluído" + (f" com {falhas} falha(s)" if falhas else ""))
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
