"""Tarefa A3 (10/11/2026): ponte do cache antigo — `numero_controle_pncp` derivado da chave.

Prova:
1. Chave `'07954571000104-2026-244'` sem nº de controle recebe
   `'07954571000104-1-000244/2026'` (`derivadas == 1`);
2. Linha que já tem `numero_controle_pncp` fica intocada (`ja_tinham == 1`);
3. Chave fora do padrão (`'lixo'`) fica intocada (`chave_fora_do_padrao == 1`, Foco 3);
4. `aplicar=False` (default) não grava nada no banco e devolve o mesmo relatório.
"""
from services.pncp_service import preencher_numero_controle_do_cache


def _popular_cache(conn):
    conn.executemany(
        "INSERT INTO pncp_itens_cache (chave, itens, numero_controle_pncp) VALUES (?, ?, ?)",
        [
            ("07954571000104-2026-244", "[]", ""),
            ("05461142000170-2025-136", "[]", "05461142000170-1-000136/2025"),
            ("lixo", "[]", ""),
        ],
    )
    conn.commit()


def test_preencher_numero_controle_do_cache_dry_run_nao_grava(db_vazio):
    conn = db_vazio.get_connection()
    try:
        _popular_cache(conn)
        rel = preencher_numero_controle_do_cache(conn, aplicar=False)
        assert rel == {
            "lidas": 3,
            "derivadas": 1,
            "ja_tinham": 1,
            "chave_fora_do_padrao": 1,
        }
        linhas = dict(
            conn.execute(
                "SELECT chave, COALESCE(numero_controle_pncp, '') FROM pncp_itens_cache"
            ).fetchall()
        )
        assert linhas["07954571000104-2026-244"] == ""
        assert linhas["05461142000170-2025-136"] == "05461142000170-1-000136/2025"
        assert linhas["lixo"] == ""
    finally:
        conn.close()


def test_preencher_numero_controle_do_cache_aplica_so_onde_vazio_e_padrao(db_vazio):
    conn = db_vazio.get_connection()
    try:
        _popular_cache(conn)
        rel = preencher_numero_controle_do_cache(conn, aplicar=True)
        assert rel == {
            "lidas": 3,
            "derivadas": 1,
            "ja_tinham": 1,
            "chave_fora_do_padrao": 1,
        }
        linhas = dict(
            conn.execute(
                "SELECT chave, COALESCE(numero_controle_pncp, '') FROM pncp_itens_cache"
            ).fetchall()
        )
        assert linhas["07954571000104-2026-244"] == "07954571000104-1-000244/2026"
        assert linhas["05461142000170-2025-136"] == "05461142000170-1-000136/2025"
        assert linhas["lixo"] == ""
    finally:
        conn.close()
