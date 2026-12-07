"""Gera o requirements-lock.txt: as versões EXATAS, instaladas nesta máquina,
de tudo o que web/backend/requirements.txt e requirements-dev.txt puxam — o
fecho das dependências, com as transitivas e os extras (uvicorn[standard]).

Criado em 07/12/2026 (Fase 4, Parte A). O atualizador automático
(scripts/atualizar_codigo.py) e o web/install.bat instalam por este lock, nunca
pelas faixas do requirements.txt. O lock anterior (11/08/2026) era um
`pip freeze | findstr` de OUTRO ambiente (Linux): listava python-jose e passlib
(trocados por PyJWT e bcrypt em 30/10/2026), bcrypt 3.2 (o requirements pede
>=4) e versões que nunca rodaram aqui. Por isso o lock sai do ambiente onde a
suíte passou, calculado — não de uma lista escrita à mão.

Uso, na máquina onde `python -m pytest` e `python audit_gate.py` passaram:
    python scripts/gerar_lock.py
Grava o requirements-lock.txt (LF) e mostra o que mudou. Pacote pedido e não
instalado, ou instalado numa versão fora da faixa, para tudo sem gravar.
"""
from __future__ import annotations

import platform
import sys
from datetime import date
from importlib import metadata
from pathlib import Path

try:
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
except ImportError:  # pragma: no cover — o pip sempre traz uma cópia
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name

RAIZ = Path(__file__).resolve().parent.parent
FONTES = ("web/backend/requirements.txt", "requirements-dev.txt")
LOCK = RAIZ / "requirements-lock.txt"


class ErroLock(Exception):
    """O ambiente instalado não bate com o que os requirements pedem."""


def ler_requisitos(caminho: Path) -> list[Requirement]:
    reqs = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.split("#", 1)[0].strip()
        if linha and not linha.startswith("-"):
            reqs.append(Requirement(linha))
    return reqs


def fecho(pedidos: list[Requirement]) -> dict[str, tuple[str, str]]:
    """{nome canônico: (nome, versão instalada)} de tudo o que os pedidos puxam."""
    achados: dict[str, tuple[str, str]] = {}
    extras_vistos: dict[str, set[str]] = {}
    pilha = [(r, "requirements") for r in pedidos
             if r.marker is None or r.marker.evaluate({"extra": ""})]
    while pilha:
        req, quem = pilha.pop()
        try:
            dist = metadata.distribution(req.name)
        except metadata.PackageNotFoundError:
            raise ErroLock(f"{req} (pedido por {quem}) não está instalado") from None
        if not req.specifier.contains(dist.version, prereleases=True):
            raise ErroLock(f"{dist.metadata['Name']} {dist.version} instalado, mas {quem} pede {req}")
        nome = canonicalize_name(req.name)
        novos = set(req.extras) - extras_vistos.get(nome, set())
        if nome in achados and not novos:
            continue
        ativos = novos if nome in achados else {""} | novos
        achados[nome] = (dist.metadata["Name"], dist.version)
        extras_vistos.setdefault(nome, set()).update(novos)
        for texto in dist.requires or []:
            sub = Requirement(texto)
            if sub.marker is not None:
                if not any(sub.marker.evaluate({"extra": e}) for e in ativos):
                    continue
                sub.marker = None
            elif "" not in ativos:
                continue  # dependência sem extra já entrou na 1ª passagem
            pilha.append((sub, f"{dist.metadata['Name']}"))
    return achados


def montar(achados: dict[str, tuple[str, str]]) -> str:
    cabecalho = (
        "# requirements-lock.txt — versões EXATAS que se instalam (gerado por\n"
        "# scripts/gerar_lock.py; não edite à mão).\n"
        "#\n"
        f"# Gerado em {date.today():%d/%m/%Y} com Python {platform.python_version()} "
        f"({sys.platform}), na máquina onde a suíte\n"
        "# e o audit_gate passaram: o fecho de web/backend/requirements.txt e\n"
        "# requirements-dev.txt, com as dependências transitivas e os extras.\n"
        "#\n"
        "# Quem instala por aqui: scripts/atualizar_codigo.py (quando este arquivo\n"
        "# ou o requirements.txt do backend chegam mudados do GitHub) e\n"
        "# web/install.bat. Para mudar uma versão: instale-a, rode `python -m\n"
        "# pytest` e `python audit_gate.py` e, limpos, `python scripts/gerar_lock.py`.\n"
    )
    linhas = [f"{n}=={v}" for _, (n, v) in sorted(achados.items())]
    return cabecalho + "\n" + "\n".join(linhas) + "\n"


def _pins(texto: str) -> dict[str, tuple[str, str]]:
    pins = {}
    for linha in texto.splitlines():
        linha = linha.split("#", 1)[0].strip()
        if "==" in linha:
            n, v = linha.split("==", 1)
            pins[canonicalize_name(n)] = (n.strip(), v.strip())
    return pins


def diferenca(antigo: str, novo: str) -> list[str]:
    a, b = _pins(antigo), _pins(novo)
    saida = []
    for k in sorted(set(a) | set(b)):
        if k not in b:
            saida.append(f"- {a[k][0]}=={a[k][1]}  (sai)")
        elif k not in a:
            saida.append(f"+ {b[k][0]}=={b[k][1]}  (entra)")
        elif a[k][1] != b[k][1]:
            saida.append(f"~ {b[k][0]}: {a[k][1]} -> {b[k][1]}")
    return saida


def main() -> int:
    pedidos = [r for f in FONTES for r in ler_requisitos(RAIZ / f)]
    try:
        achados = fecho(pedidos)
    except ErroLock as e:
        print(f"[lock] NADA gravado: {e}")
        return 1
    novo = montar(achados)
    antigo = LOCK.read_text(encoding="utf-8") if LOCK.exists() else ""
    LOCK.write_bytes(novo.encode("utf-8"))
    mudou = diferenca(antigo, novo)
    print(f"[lock] {len(achados)} pacotes em {LOCK.name}; {len(mudou)} diferenças:")
    for linha in mudou:
        print("  " + linha)
    return 0


if __name__ == "__main__":
    sys.exit(main())
