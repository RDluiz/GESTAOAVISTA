"""Tarefa C4 (10/11/2026): documentação das 6 rotas administrativas em `docs/RODAR.md`."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

ROTAS_ADMIN = (
    "/api/config/otimizar_banco",
    "/api/vendas/reindexar_fts",
    "/api/vendas/reagregar",
    "/api/kpi/religar",
    "/api/capag/status",
    "/api/capag/atualizar",
)


def test_rodar_md_documenta_as_6_rotas_administrativas():
    rodar = (RAIZ / "docs" / "RODAR.md").read_text(encoding="utf-8")
    for rota in ROTAS_ADMIN:
        assert rota in rodar, f"Rota administrativa {rota} não documentada em docs/RODAR.md"
        assert f"http://localhost:8000{rota}" in rodar, (
            f"Falta exemplo curl com http://localhost:8000{rota} em docs/RODAR.md"
        )
