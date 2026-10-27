"""Diz se as telas precisam ser compiladas de novo (usado por iniciar_rapido.bat).

Saída 0 = build em dia; 1 = precisa rodar `npm run build`.
Compara a data do dist/index.html com a do arquivo mais novo do código das
telas (src/, index.html, package.json, configs do Vite/Tailwind/PostCSS).
Assim o computador só compila quando o código mudou (ex.: depois de colar
uma cópia limpa nova) — compilar leva 1-2 min em máquina simples.
"""
import sys
from pathlib import Path

FRONT = Path(__file__).resolve().parent / "frontend"
build = FRONT / "dist" / "index.html"
if not build.is_file():
    print("Telas ainda nao compiladas.")
    sys.exit(1)

fontes = [p for p in (FRONT / "src").rglob("*") if p.is_file()]
fontes += [FRONT / n for n in ("index.html", "package.json", "vite.config.js",
                               "tailwind.config.js", "postcss.config.js")]
mais_novo = max((p.stat().st_mtime for p in fontes if p.is_file()), default=0)
if mais_novo > build.stat().st_mtime:
    print("O codigo das telas mudou desde a ultima compilacao.")
    sys.exit(1)
sys.exit(0)
