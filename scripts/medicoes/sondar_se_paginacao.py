"""Por que o ComprasNet.SE parou na página 1? — SÓ LEITURA (19/11/2026).

Log de 19/11: "SES 2025: sem link para a página 2 (20 de 247)" e "FUNESA/FSPH:
a tela não informou o total de atas". Este script repete os mesmos passos do
leitor (services/dados_publicos/se_compras.py) e SALVA o HTML de cada passo em
logs\\sondagem_se\\ para o Claude ler. Não grava nada no banco. ~1 min.

USO: python scripts\\medicoes\\sondar_se_paginacao.py
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
PASTA = RAIZ / "logs" / "sondagem_se"


def salvar(nome: str, html: str) -> None:
    (PASTA / nome).write_text(html, encoding="utf-8")
    print(f"   salvo {nome} ({len(html)} caracteres)")


def main() -> int:
    from services.dados_publicos import se_compras as S
    from services.dados_publicos.comum import nova_sessao
    PASTA.mkdir(parents=True, exist_ok=True)
    s = nova_sessao()
    for sigla, ano in (("SES", 2026), ("FUNESA", 2026), ("FSPH", 2025)):
        print(f"\n== {sigla} {ano}")
        r = s.get(S.URL, timeout=S.TIMEOUT)
        salvar(f"{sigla}_{ano}_0_inicial.html", r.text)
        c = S.campos(r.text)
        cod, nome = S._orgao(c, sigla)
        print(f"   órgão no combo: {cod} {nome}")
        if not cod:
            continue
        d = S._base(c)
        d.update({f"{S.P}cmbAno": str(ano), f"{S.P}cmbOrgao": cod, f"{S.P}cmbSituacao": "",
                  f"{S.P}txtFiltro": S.FILTRO, "__EVENTTARGET": "",
                  f"{S.P}btnPesq": c.campos.get(f"{S.P}btnPesq", "Pesquisar")})
        lista = S._post(s, d)
        salvar(f"{sigla}_{ano}_1_lista.html", lista)
        print(f"   total declarado: {S.total_declarado(lista)} · atas na página: {len(S.atas_da_pagina(lista))}")
        print(f"   link p/ página 2 na LISTA: {S.alvo_da_pagina(lista, 2)}")
        atas = S.atas_da_pagina(lista)
        if not atas:
            continue
        d2 = S._base(S.campos(lista))
        d2["__EVENTTARGET"] = atas[0]["alvo"]
        det = S._post(s, d2)
        salvar(f"{sigla}_{ano}_2_detalhe.html", det)
        print(f"   link p/ página 2 no DETALHE: {S.alvo_da_pagina(det, 2)}")
    print(f"\nPronto. Arquivos em {PASTA} — é só avisar o Claude.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
