"""Lista de consultores não pode ser montada do MAPA_CONSULTORES do módulo
no topo do arquivo (01/10/2026).

`utils/consultores.js` exporta `let MAPA_CONSULTORES = {}` e o preenche depois
da chamada à API; reatribuir um `let` de módulo não re-renderiza. Uma constante
de topo (`const X = Object.keys(MAPA_CONSULTORES)`) é avaliada no import e fica
VAZIA — num F5 direto na página o seletor mostra só "Todos". O certo é ler
`MAPA`/`CONSULTORES` de `useConsultor()`.
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "web" / "frontend" / "src"
PADRAO = re.compile(r"^(export\s+)?(const|let|var)\s+\w+\s*=.*MAPA_CONSULTORES")


def test_nenhuma_constante_de_topo_le_mapa_consultores():
    ofensores = []
    for p in list(SRC.rglob("*.jsx")) + list(SRC.rglob("*.js")):
        if p.name == "consultores.js":
            continue
        for i, linha in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if PADRAO.match(linha):  # sem indentação = topo do módulo
                ofensores.append(f"{p.relative_to(SRC)}:{i}: {linha.strip()}")
    assert not ofensores, "Use useConsultor() em vez de:\n" + "\n".join(ofensores)
