"""
Medição T2.5 (01/09/2026) — teto de 100 itens por contratação.

O DEFEITO: `PNCPClient._listar_itens_http` (e `listar_atas`) pedem
    params={"pagina": 1, "tamanhoPagina": 100}
e NUNCA paginam. Toda contratação com mais de 100 itens é truncada em
silêncio — sem erro, sem log, sem flag. O canário da §2.7 não pega este
caso: ele verifica que a BUSCA devolve resultado, não que a LISTA DE ITENS
está completa.

A ASSINATURA da truncagem é estatística: numa distribuição natural de
tamanhos de lista não existe teto exato. Se muitas contratações têm
EXATAMENTE 100 itens e nenhuma tem 101, o 100 não é dado — é o limite do
parâmetro.

AGRAVANTE: as truncadas com `encerramento_proposta` vazio são tratadas
como IMUTÁVEIS pelo TTL do provider (`_provedor_itens`) e nunca revalidam,
então a truncagem fica congelada no cache para sempre.

USO (rede desligada):
    python scripts/copiar_banco.py "C:\\Users\\PICHAU\\t25.db"
    python scripts/medicoes/medir_itens_truncados.py "C:\\Users\\PICHAU\\t25.db"

Guardas V1: copia antes de importar; confere o caminho. Só LÊ o banco.
"""
import os
import sys
import json
import sqlite3
import collections

if len(sys.argv) != 2:
    print("uso: python medir_itens_truncados.py C:\\caminho\\absoluto\\da\\copia.db")
    sys.exit(2)

CAMINHO = os.path.abspath(os.path.expanduser(sys.argv[1]))
if not os.path.isabs(CAMINHO):
    print("RECUSADO: caminho precisa ser absoluto (Windows: C:\\...).")
    sys.exit(2)
if not os.path.exists(CAMINHO):
    print(f"RECUSADO: {CAMINHO} nao existe. Rode scripts/copiar_banco.py antes.")
    sys.exit(2)

# O teto que o codigo pede hoje. Se a correcao subir o parametro, mude aqui
# junto — a medicao tem que acompanhar o valor real do pedido.
# 01/09/2026 (T2.5.1): o laço de paginação passou a pedir tamanhoPagina=500
# (antes 100, sem laço — o bug desta medição). "Exatamente 100" deixou de ser
# assinatura de truncagem; o teto real agora é 500.
TETO_PEDIDO = 500

con = sqlite3.connect(CAMINHO)
cur = con.cursor()

cur.execute("SELECT chave, itens, encerramento_proposta FROM pncp_itens_cache")
linhas = cur.fetchall()

dist = collections.Counter()
truncadas = []
total_itens = 0
ilegiveis = 0

for chave, blob, encerramento in linhas:
    try:
        n = len(json.loads(blob) or [])
    except (TypeError, ValueError):
        ilegiveis += 1
        continue
    dist[n] += 1
    total_itens += n
    if n == TETO_PEDIDO:
        truncadas.append((chave, encerramento))

n_total = len(linhas)
n_trunc = len(truncadas)
maior = max(dist) if dist else 0
acima_do_teto = sum(v for k, v in dist.items() if k > TETO_PEDIDO)
orgaos = {c.split("-")[0] for c, _ in truncadas}
congeladas = sum(1 for _, e in truncadas if not e)

print("=" * 68)
print(f"MEDICAO DE TRUNCAGEM DE ITENS  (teto pedido pelo codigo: {TETO_PEDIDO})")
print("=" * 68)
print(f"contratacoes no cache .................. {n_total}")
print(f"blobs ilegiveis ........................ {ilegiveis}")
print(f"maior lista observada .................. {maior}")
print(f"listas ACIMA do teto ................... {acima_do_teto}   <- se 0, o teto e real")
print(f"listas EXATAMENTE no teto .............. {n_trunc}"
      f"  ({(100.0*n_trunc/n_total if n_total else 0):.1f}%)")
print(f"orgaos distintos afetados .............. {len(orgaos)}")
print(f"itens no corpus ........................ {total_itens}")
print(f"itens vindos de lista truncada ......... {TETO_PEDIDO*n_trunc}"
      f"  ({(100.0*TETO_PEDIDO*n_trunc/total_itens if total_itens else 0):.1f}% do corpus)")
print(f"truncadas tratadas como IMUTAVEIS ...... {congeladas}"
      f"   <- congeladas no cache, nunca revalidam")
print()
print("distribuicao dos 12 tamanhos mais comuns:")
for tam, qtd in dist.most_common(12):
    marca = "  <== TETO" if tam == TETO_PEDIDO else ""
    print(f"   {tam:>5} itens : {qtd:>5} contratacoes{marca}")
print()
print("amostra de chaves truncadas (para conferir manualmente no portal):")
for chave, _ in truncadas[:10]:
    print(f"   {chave}")

print()
if acima_do_teto == 0 and n_trunc > 0:
    print("VEREDITO: TRUNCAGEM CONFIRMADA — nenhuma lista passa do teto e "
          f"{n_trunc} param exatamente nele.")
    print("          Distribuicao natural nao tem teto exato.")
    sys.exit(1)
elif acima_do_teto > 0:
    print("VEREDITO: SEM TRUNCAGEM — existem listas acima do teto pedido, "
          "logo a paginacao esta funcionando.")
    sys.exit(0)
else:
    print("VEREDITO: INCONCLUSIVO — nenhuma lista no teto. Corpus pequeno "
          "demais ou ja corrigido.")
    sys.exit(0)
