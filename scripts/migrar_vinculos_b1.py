"""Migra os vínculos existentes para o B1 (par órgão × unidade). Idempotente.

Contexto: em 09/09/2026 o Luiz decidiu 26 vínculos na tela — 16 aprovados, 10
rejeitados — e a varredura de 10/09 tirou o Ceará de ZERO para 49 achados. Aí o
B1 descobriu que código de unidade não é chave nacional, e passou a exigir o CNPJ
âncora. Sem esta migração, as decisões dele viram letra morta.

NADA é inventado: a âncora sai do `numero_controle` que já estava gravado na
evidência de cada linha (os 14 primeiros dígitos são o CNPJ do publicador).
NENHUMA decisão humana é alterada.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database
from services.orgao_vinculos import garantir_tabela, so_digitos


def main() -> int:
    db = database.DatabaseManager()
    garantir_tabela(db)          # já derruba e refaz o índice único
    conn = db.get_connection()
    cur = conn.cursor()

    linhas = cur.execute(
        "SELECT id, tipo, valor, evidencia FROM orgao_vinculos "
        "WHERE tipo='uasg' AND TRIM(COALESCE(ancora_cnpj,'')) = ''").fetchall()
    preenchidos, sem_evidencia = 0, []
    for vid, _tipo, valor, ev in linhas:
        try:
            dados = json.loads(ev or "{}")
        except Exception:
            dados = {}
        ancora = so_digitos(dados.get("cnpj_publicador")
                            or str(dados.get("numero_controle") or "")[:14])
        if len(ancora) != 14:
            sem_evidencia.append((vid, valor))
            continue
        cur.execute("UPDATE orgao_vinculos SET ancora_cnpj=? WHERE id=?", (ancora, vid))
        preenchidos += 1

    # A máquina aprovou sozinha, com o código antigo, uma identidade de CNPJ
    # INTEIRO para o ESTADO DO CEARÁ — o órgão que publica para 252 unidades,
    # Polícia Militar e Bombeiros incluídas. É precisamente o que o B1 existe
    # para impedir, e não foi decisão de ninguém. Volta a ser sugestão; o que o
    # Luiz de fato aprovou (as unidades 240001 e 943001) continua valendo e é
    # mais preciso.
    demovidos = cur.execute(
        "UPDATE orgao_vinculos SET status='sugerido', decidido_em=NULL "
        "WHERE origem='expansao_uasg' AND status='aprovado'").rowcount

    conn.commit()
    conn.close()
    print(f"âncoras preenchidas: {preenchidos}")
    print(f"auto-aprovações da máquina rebaixadas a sugestão: {demovidos}")
    if sem_evidencia:
        print(f"SEM evidência para recuperar a âncora ({len(sem_evidencia)}): {sem_evidencia}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
