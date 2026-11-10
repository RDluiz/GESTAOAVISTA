"""
A cegueira do MIN_TOKEN — o que a régua da §2.5 não consegue distinguir.

POR QUE ESTE SCRIPT EXISTE (varredura de 03/09/2026)
----------------------------------------------------
A régua da §2.5 casa moléculas assim: remove sal dos dois lados, descarta
todo token com menos de 6 caracteres (`MIN_TOKEN`) e exige que a base
restante apareça como sequência contígua. O corte de 6 caracteres foi
deliberado e está comentado no `medir_recall_25.py`: sem ele, "AGUA",
"VIRUS" e "MEDICAMENTO" casariam meio mundo.

O que ninguém tinha medido é o que esse corte DESTRÓI junto. Ele apaga
exatamente os tokens que separam produtos de uma mesma família:

    FATOR IX DE COAGULACAO   ·  FATOR VIII DE COAGULACAO  ·  FATOR XIII ...
    ALFA-AGALSIDASE          ·  BETA-AGALSIDASE
    ALFAINTERFERONA 2A       ·  ALFAINTERFERONA 2B        ·  ALFAINTERFERONA B
    BETAINTERFERONA 1A       ·  BETAINTERFERONA 1B
    VACINA BCG               ·  HPV - VACINA              ·  VAQTA - VACINA
    VACINA MENINGOCOCICA ACWY (CONJUGADA)  ·  ... MENINGOCOCICA C (CONJUGADA)
    IMUNOGLOBULINA ANTI-RHO (D)            ·  IMUNOGLOBULINA G
    SULFADIAZINA             ·  SULFADIAZINA DE PRATA
    INSULINA HUMANA          ·  INSULINA HUMANA NPH
    COMPLEMENTO ... MAIOR DE 1 ANO         ·  ... MENOR DE 1 ANO

Depois da normalização, cada linha dessas vira UMA base só. Para a régua,
dois fatores de coagulação diferentes são o mesmo produto; três vacinas sem
parentesco nenhum são o mesmo produto; um antibiótico oral e um curativo de
prata são o mesmo produto.

POR QUE ISSO IMPORTA AGORA
--------------------------
A Onda 3 terminou recomendando **implementar a §2.5 em produção** — é o
maior ganho de recall conhecido (8.022 linhas NOVA, 505 RELACIONADA), custa
zero requisição de API e está parado desde 01/09/2026. A recomendação
continua de pé. Mas implementar a régua como ela está, sem tratar estas
famílias, produz casamento NOVA no produto errado — e as famílias afetadas
são hemoderivados, interferonas, imunoglobulinas e vacinas, que é
justamente a faixa de maior valor por unidade.

Um falso NOVA aqui não é um número levemente inflado: é um alerta dizendo
"apareceu edital do seu FATOR VIII" quando o edital é de FATOR IX.

O QUE ESTE SCRIPT NÃO FAZ
-------------------------
Não muda a régua. Mudar o casamento tornaria os números incomparáveis com
tudo o que a §2.5 já publicou (R4). Ele MEDE a exposição e lista os casos,
para que a onda de implementação comece com a lista na mão e decida o que
fazer — provavelmente uma regra específica para discriminador curto, e não
baixar o MIN_TOKEN (o que traria de volta o problema que ele resolve).

USO (rede desligada, só leitura):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t3.db"
    python scripts/medicoes/auditar_min_token.py "C:\\Users\\PICHAU\\t3.db"
"""
import os
import sys

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

if len(sys.argv) != 2:
    print("uso: python scripts/medicoes/auditar_min_token.py C:\\caminho\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
os.environ["ONCOPROD_DB"] = CAMINHO

import database                                   # noqa: E402
from services import molecula_norm as mn          # noqa: E402

db = database.DatabaseManager(CAMINHO)
if os.path.abspath(db.db_path) != os.path.abspath(CAMINHO):
    print(f"FATAL: banco resolvido '{db.db_path}' != cópia '{CAMINHO}'.")
    sys.exit(2)
print(f"BANCO RESOLVIDO: {db.db_path}\n")


def _vocabulario():
    conn = db.get_connection()
    try:
        todas = set()
        for sql in (
            "SELECT DISTINCT UPPER(TRIM(principio_ativo)) FROM contratos "
            "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''",
            "SELECT DISTINCT UPPER(TRIM(COALESCE(dcb_base, dcb))) "
            "FROM reme_itens WHERE TRIM(COALESCE(dcb_base, dcb, '')) <> ''",
            "SELECT DISTINCT UPPER(TRIM(COALESCE(principio_ativo, molecula, "
            "nome))) FROM produtos_prioritarios WHERE "
            "TRIM(COALESCE(principio_ativo, molecula, nome, '')) <> ''",
        ):
            todas |= {r[0] for r in conn.execute(sql)}
    finally:
        conn.close()
    return {m for m in todas if not mn.eh_excluido(m)}


def main():
    vocab = _vocabulario()
    print(f"vocabulário curado (pós-exclusão D3): {len(vocab)} entradas\n")

    vazias, por_base = [], {}
    for v in sorted(vocab):
        base = tuple(mn.base_lista(mn.norm(v)))
        if base:
            por_base.setdefault(base, []).append(v)
        else:
            vazias.append(v)

    print("=" * 74)
    print("1. BASE VAZIA — entradas que NUNCA casam com nada")
    print("=" * 74)
    print("A base some inteira porque todo token ou é sal, ou é curto demais.")
    print(f"{len(vazias)} entradas ({100*len(vazias)/max(len(vocab),1):.1f}%):\n")
    for v in vazias:
        marca = "  (termo genérico: correto, exige a forma salina completa)" \
            if mn.norm(v) in mn.GENERICOS else \
            "  <- ABREVIAÇÃO? candidata a VOCABULARIO_EXCLUIDOS"
        print(f"   · {v:36}{marca}")

    colisoes = {b: vs for b, vs in por_base.items() if len(vs) > 1}
    perigosas = {b: vs for b, vs in colisoes.items()
                 if len({mn.discriminadores_curtos(v) for v in vs}) > 1}
    entradas = sum(len(vs) for vs in perigosas.values())

    print()
    print("=" * 74)
    print("2. BASES INDISTINGUÍVEIS — o coração do problema")
    print("=" * 74)
    print(f"bases ocupadas por mais de uma entrada ......... {len(colisoes)}")
    print(f"  dessas, as que diferem SÓ por token curto .... {len(perigosas)}")
    print(f"  entradas envolvidas .......................... {entradas}  "
          f"({100*entradas/max(len(vocab),1):.1f}% do vocabulário)\n")
    print("Para a régua da §2.5, cada grupo abaixo é UM produto só:\n")
    for base, vs in sorted(perigosas.items()):
        print(f"  base [{' '.join(base)[:44]}]")
        for v in sorted(vs):
            d = sorted(mn.discriminadores_curtos(v))
            print(f"      {v[:64]:66} {('descartado: ' + ','.join(d)) if d else '(nenhum)'}")
        print()

    print("=" * 74)
    print("COMO LER ISTO")
    print("=" * 74)
    print("Cerca de metade dos grupos é o MESMO princípio ativo escrito de")
    print("duas formas (AMOXICILINA x AMOXICILINA TRI-HIDRATADA) — colapsar")
    print("ali é o comportamento desejado, é para isso que a régua existe.")
    print()
    print("A outra metade é confusão de PRODUTO: fatores de coagulação,")
    print("interferonas, imunoglobulinas, vacinas, e SULFADIAZINA contra")
    print("SULFADIAZINA DE PRATA. Nessas, um casamento NOVA aponta para o")
    print("produto errado — e são justamente as de maior valor por unidade.")
    print()
    print("A separação automática entre os dois casos NÃO está resolvida, e")
    print("resolvê-la é trabalho da onda que implementar a §2.5. Baixar o")
    print("MIN_TOKEN não serve: traria de volta o casamento de AGUA e VIRUS")
    print("que ele existe para impedir. O caminho provável é uma regra")
    print("específica de discriminador curto — sufixo alfanumérico (2A, 1B,")
    print("IX, VIII), prefixo grego (ALFA, BETA) e par MAIOR/MENOR — exigindo")
    print("igualdade quando os dois lados a tiverem.")


if __name__ == "__main__":
    main()
