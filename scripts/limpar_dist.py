"""Apaga os arquivos órfãos de web/frontend/dist/assets.

Cada `vite build` gera nomes novos (com hash) e os antigos FICAM. Em 11/09/2026
havia 730 arquivos no disco para 77 realmente usados — 653 órfãos, ~15 MB.

Isso NÃO deixa o sistema mais lento: o navegador só pede o que o index.html
referencia. É higiene de disco (e faz qualquer varredura da pasta demorar).

O script só apaga o que NÃO é alcançável a partir do index.html — ele segue a
cadeia de imports dos chunks, igual ao navegador. Simulação por padrão.

Uso:
    python scripts/limpar_dist.py            # só lista
    python scripts/limpar_dist.py --aplicar  # apaga
"""
import argparse
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DIST = RAIZ / "web" / "frontend" / "dist"
REF_NO_CHUNK = re.compile(r'"\./([A-Za-z0-9_.\-]+\.(?:js|css))"')
REF_NO_HTML = re.compile(r'assets/([A-Za-z0-9_.\-]+\.(?:js|css))')


def alcancaveis(dist: Path) -> set:
    """Tudo que o navegador pode pedir, seguindo a cadeia a partir do index."""
    assets = dist / "assets"
    html = (dist / "index.html").read_text(encoding="utf-8")
    vivos = set(REF_NO_HTML.findall(html))
    fila = list(vivos)
    while fila:
        arq = assets / fila.pop()
        if not arq.exists() or arq.suffix != ".js":
            continue
        for nome in REF_NO_CHUNK.findall(arq.read_text(encoding="utf-8", errors="ignore")):
            if nome not in vivos:
                vivos.add(nome)
                fila.append(nome)
    return vivos


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true")
    ap.add_argument("--dist", default=str(DIST))
    args = ap.parse_args()
    dist = Path(args.dist)
    assets = dist / "assets"
    if not (dist / "index.html").exists():
        print(f"index.html não encontrado em {dist}")
        return 1

    vivos = alcancaveis(dist)
    if not vivos:
        print("ABORTADO: nenhum arquivo alcançável — index.html suspeito, não apago nada.")
        return 1

    no_disco = {p.name: p for p in assets.iterdir() if p.is_file()}
    faltando = sorted(v for v in vivos if v not in no_disco)
    if faltando:
        print(f"ABORTADO: o build referencia arquivo que não existe ({faltando[:3]}). "
              f"Reconstrua antes de limpar.")
        return 1

    orfaos = {n: p for n, p in no_disco.items() if n not in vivos}
    bytes_ = sum(p.stat().st_size for p in orfaos.values())
    print(f"no disco : {len(no_disco)}")
    print(f"em uso   : {len(vivos)}")
    print(f"ÓRFÃOS   : {len(orfaos)}  ({bytes_/1048576:.1f} MB)")

    if not args.aplicar:
        print("\n(simulação — rode com --aplicar para apagar)")
        return 0
    for p in orfaos.values():
        p.unlink()
    print(f"\n{len(orfaos)} arquivo(s) apagado(s), {bytes_/1048576:.1f} MB liberados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
