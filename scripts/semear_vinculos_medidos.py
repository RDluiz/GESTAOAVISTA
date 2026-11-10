"""Semeia a fila de aprovação com o que a medição de 09/09/2026 encontrou.

Fonte: docs/_medicao_vinculo_bruto.psv (60 requisições ao PNCP, 0 erros —
ver docs/historico/MEDICAO_VINCULO_ORGAO.md). Grava SUGESTÕES, nunca aprovações:
quem decide é o humano, na tela de vínculos.

Idempotente: `registrar` não sobrescreve chave existente, então rodar duas
vezes não duplica nem ressuscita o que já foi rejeitado.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database
from services.orgao_vinculos import (PISO_DA_SUGESTAO, cnpj_e_identidade_segura,
                                     esfera_do_alvo, esferas_conflitam, garantir_tabela,
                                     idf_do_vocabulario, pontuar, registrar,
                                     uasg_canonica)

BRUTO = Path(__file__).resolve().parent.parent / "docs" / "_medicao_vinculo_bruto.psv"

#: Em quantas UFs cada publicador candidato aparece. MEDIDO no PNCP em
#: 09/09/2026 (uma consulta q=<cnpj> por tipo de documento, contando as UFs dos
#: registros cujo `orgao_cnpj` bate exatamente).
#:
#: É esta tabela que aplica a regra do Luiz: quem publica em mais de uma UF não
#: pode ser vinculado pelo CNPJ, porque um CNPJ só é usado por unidades que
#: COMPRAM SEPARADO — a EBSERH usa UM CNPJ em 25 UFs. Para esses, a identidade
#: vira a UASG, que aponta para uma unidade só.
#: (UFs, unidades) por publicador. Os DOIS eixos: um CNPJ é identidade estreita
#: só quando é de uma UF E de poucas unidades. O ESTADO DO CEARÁ tem 1 UF e 252
#: unidades — Polícia Militar, Bombeiros, Perícia Forense — e por isso o vínculo
#: da Secretaria da Saúde com ele tem que ser pela UNIDADE, não pelo CNPJ.
PERFIL_DO_PUBLICADOR = {
    "00394429000100": (18, 26),   # COMANDO DA AERONÁUTICA
    "00394452000103": (24, 70),   # COMANDO DO EXÉRCITO
    "00394502000144": (18, 20),   # COMANDO DA MARINHA
    "15126437000305": (25, 31),   # EBSERH  ← o caso que o Luiz apontou
    "07954480000179": (1, 252),   # ESTADO DO CEARÁ — o estado inteiro
    "07954605000160": (1, 41),    # MUNICÍPIO DE FORTALEZA — a prefeitura inteira
    "46634291000170": (1, 36),    # MUNICÍPIO DE ITAPETININGA
    "07673114000141": (1, 34),    # MUNICÍPIO DE VARJOTA
    "13864377000130": (1, 6), "08106510000150": (1, 4),
    "08761140000194": (1, 3), "08078412000156": (1, 2),
    "08241754000145": (1, 1), "08715618000140": (1, 1),
    "38111778000140": (1, 1), "45132495000140": (1, 1),
}

#: Esfera de cada publicador, lida do `esfera_nome` da /api/search/ em
#: 10/09/2026. "Não se aplica" (EBSERH, empresa pública) vira '' e NÃO veta —
#: forma jurídica não é esfera.
ESFERA_DO_PUBLICADOR = {
    "00394429000100": "Federal", "00394452000103": "Federal",
    "00394502000144": "Federal", "15126437000305": "Não se aplica",
    "07954480000179": "Estadual", "08241754000145": "Estadual",
    "08761140000194": "Estadual", "38111778000140": "Estadual",
    "07673114000141": "Municipal", "07954605000160": "Municipal",
    "08078412000156": "Municipal", "08106510000150": "Municipal",
    "08715618000140": "Municipal", "13864377000130": "Municipal",
    "45132495000140": "Municipal", "46634291000170": "Municipal",
}


def main() -> int:
    db = database.DatabaseManager()
    garantir_tabela(db)
    conn = db.get_connection()
    try:
        alvos = {r[0]: (r[1] or "", r[2] or "") for r in conn.execute(
            "SELECT cnpj_orgao, MIN(orgao_contrato), MIN(uf_cliente) "
            "FROM pncp_cruzamentos GROUP BY cnpj_orgao")}
    finally:
        conn.close()

    idf = idf_do_vocabulario(db)
    esferas_alvo: dict[str, str] = {}
    novos = ignorados = largos = vetados = 0
    for linha in BRUTO.read_text(encoding="utf-8").splitlines()[1:]:
        p = linha.split("|")
        if len(p) < 10:
            continue
        alvo, cand_cnpj, cand_nome = p[0], p[3], p[4]
        achados, n_mol, uasgs, prova = int(p[6]), int(p[7]), p[8], p[9]
        nome_alvo, uf_alvo = alvos.get(alvo, ("", p[1]))
        cand = {"cnpj": cand_cnpj, "orgao_nome": cand_nome, "unidade_nome": "",
                "uf": p[1], "uasgs": [u for u in uasgs.split("+") if u]}
        esf_alvo = esferas_alvo.setdefault(alvo, esfera_do_alvo(db, alvo))
        esf_cand = ESFERA_DO_PUBLICADOR.get(cand_cnpj, "")
        if esferas_conflitam(esf_alvo, esf_cand):
            vetados += 1
            continue
        peso, sinais = pontuar(nome_alvo, alvo, uf_alvo, cand, idf)
        if peso < PISO_DA_SUGESTAO:
            ignorados += 1
            continue
        ev = {"orgao_nome": cand_nome, "uf": p[1], "municipio": p[5],
              "achados": achados, "moleculas_com_achado": n_mol,
              "uasgs": cand["uasgs"],
              "uasgs_canonicas": [u for u in cand["uasgs"] if uasg_canonica(u)],
              "numero_controle": prova, "fonte": "medicao_09_09_2026"}
        n_ufs, n_unid = PERFIL_DO_PUBLICADOR.get(cand_cnpj, (99, 999))
        ev["ufs_do_publicador_n"] = n_ufs
        ev["unidades_do_publicador"] = n_unid
        ev["esfera"] = esf_cand
        ev["esfera_alvo"] = esf_alvo
        canonicas = [u for u in cand["uasgs"] if uasg_canonica(u)]
        if cnpj_e_identidade_segura(["X"] * n_ufs, n_unid):
            # Estreito nos dois eixos: o CNPJ serve de identidade.
            if registrar(db, alvo, "cnpj", cand_cnpj, score=peso, uf=uf_alvo,
                         uf_candidato=p[1], ufs_do_publicador=["X"],
                         unidades_do_publicador=n_unid,
                         esfera_alvo=esf_alvo, esfera_candidato=esf_cand,
                         sinais="+".join(sinais), evidencia=ev):
                novos += 1
        elif canonicas:
            # Largo por algum eixo: vincula UNIDADE por UNIDADE.
            ev = dict(ev, motivo_uasg=(f"publicador em {n_ufs} UFs" if n_ufs > 1
                                       else f"publicador com {n_unid} unidades"))
            for u in canonicas:
                if registrar(db, alvo, "uasg", u, ancora_cnpj=cand_cnpj,
                             score=peso, uf=uf_alvo, uf_candidato=p[1],
                             esfera_alvo=esf_alvo, esfera_candidato=esf_cand,
                             sinais="+".join(sinais + ["identidade=uasg"]),
                             evidencia=dict(ev, uasg=u)):
                    novos += 1
        else:
            largos += 1
    print(f"sugestões novas: {novos} | vetadas por esfera: {vetados} | "
          f"abaixo do piso {PISO_DA_SUGESTAO}: {ignorados} | sem UASG canônica: {largos}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
