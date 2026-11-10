"""
Medição da não-regressão da conferência nos itens (04/09/2026, critério 5).

Replay OFFLINE (sem rede) sobre o `pncp_itens_cache` do dados.db — os 5.393
editais com itens — comparando a conferência ANTIGA com a NOVA para o
vocabulário atual:

    HOJE = regra antiga (`molecula.split()` + `all(t in d)`), só itens
    NOVO = regra nova (`grupos_de_uma_molecula` + `bate_grupo_tolerante`)
           — a função do caminho (b), a mesma que a conferência usa

Critério 5 do prompt: o total de confirmados NÃO pode cair. A admissão por
OBJETO (D1) não pode ser medida aqui — o cache guarda só os itens, não o
objeto do edital; quem tem o objeto é a varredura real (e a tela expõe o
`confirmado_por=objeto` por linha). Este replay mede o piso da não-regressão
sobre ITENS e quantifica o ganho da régua (D2 grafia + D3 combinação).

Uso: python scripts/medicoes/medir_conferencia_onda.py   (só LÊ o banco)
"""
import json
import os
import sqlite3
import sys

# ADICIONADO em 10/11/2026 (Tarefa C1): sobe dois níveis a partir de scripts/medicoes/
_RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

from services.pncp_service import (      # noqa: E402
    _norm, grupos_de_uma_molecula, bate_grupo_tolerante, pa_ignorado,
    vocab_ignorado, _RE_PALAVRA, _RE_PALAVRA_HIFEN,
)

CAMINHO = os.environ.get("ONCOPROD_DB") or os.path.join(_RAIZ, "dados.db")


def _dizer(msg):
    print(msg, flush=True)


def _vocabulario(conn):
    """Moléculas monitoráveis: prioritárias (monitorar=1), senão carteira+REME."""
    prio = {r[0] for r in conn.execute(
        "SELECT DISTINCT molecula FROM produtos_prioritarios "
        "WHERE monitorar = 1 AND TRIM(COALESCE(molecula,'')) <> ''")}
    if not prio:
        prio = {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(principio_ativo)) FROM contratos "
            "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''")}
        prio |= {r[0] for r in conn.execute(
            "SELECT DISTINCT UPPER(TRIM(COALESCE(dcb_base, dcb))) FROM reme_itens "
            "WHERE TRIM(COALESCE(dcb_base, dcb, '')) <> ''")}
    return {m for m in (_norm(x) for x in prio)
            if len(m) >= 5 and not pa_ignorado(m) and not vocab_ignorado(m)}


def _regra_antiga(molecula: str, descricoes: list) -> bool:
    """A conferência como era antes da onda: split + substring exata.
    `descricoes` são as tuplas pré-tokenizadas (texto, palavras,
    palavras_h) — a régua antiga só usa o texto."""
    alvo = molecula.split()
    return any(alvo and all(t in (d[0] if isinstance(d, tuple) else d)
                            for t in alvo) for d in descricoes)


def main():
    conn = sqlite3.connect(CAMINHO)
    conn.row_factory = sqlite3.Row
    try:
        linhas = conn.execute(
            "SELECT chave, itens, COALESCE(numero_controle_pncp,'') AS controle "
            "FROM pncp_itens_cache").fetchall()
    except sqlite3.OperationalError as e:
        _dizer(f"FALHA ao ler pncp_itens_cache: {e}")
        return 2
    vocabulario = sorted(_vocabulario(conn))
    conn.close()
    _dizer(f"vocabulário monitorável: {len(vocabulario)} moléculas")
    _dizer(f"linhas no cache de itens: {len(linhas)}")

    editais = []
    for r in linhas:
        try:
            itens = json.loads(r["itens"])
        except (TypeError, ValueError):
            continue
        descricoes = [_norm(i.get("descricao")) for i in (itens or [])]
        if descricoes:
            # P1 (04/09/2026): pré-tokeniza uma vez por texto — o replay
            # mede a régua COMO A PRODUÇÃO RODA (palavras prontas).
            prep = [(d, _RE_PALAVRA.findall(d), _RE_PALAVRA_HIFEN.findall(d))
                    for d in descricoes]
            editais.append((r["chave"], r["controle"], prep))
    _dizer(f"editais com itens legíveis: {len(editais)}")

    grupos_por_mol = {m: grupos_de_uma_molecula(m) for m in vocabulario}

    hoje = novo = 0
    ganho_lista = []
    n = len(editais) * len(vocabulario)
    i = 0
    for chave, controle, descricoes in editais:
        # Junta os textos para um pré-filtro barato por substring (ver abaixo):
        # custa uma alocação por edital, mas evita re-tokenizar quando nem a
        # base da molécula aparece.
        blob = "\n".join(d for d, _, _ in descricoes) if descricoes else ""
        for m in vocabulario:
            i += 1
            if i % 250000 == 0:
                _dizer(f"  … {i}/{n} pares ({i / n:.0%})")
            grupos = grupos_por_mol[m]
            if not grupos:
                continue
            base = grupos[0][0]
            # Pré-filtro: a régua (antiga e nova) exige o PRIMEIRO token do
            # grupo como substring. Se nem ele está no edital, nenhuma das
            # duas pode casar — pula o par sem re-tokenizar nem chamar a
            # régua. Acelera o replay (que mede a MESMA semântica) sem tocar
            # em `pncp_service` — a régua de produção é a que o P1 mediu.
            if not base or base not in blob:
                continue
            casa_antiga = _regra_antiga(m, descricoes)
            casa_nova = any(
                bate_grupo_tolerante(d, grupos, palavras=p, palavras_h=h,
                                   ja_normalizado=True)
                for d, p, h in descricoes)
            if casa_antiga:
                hoje += 1
            if casa_nova:
                novo += 1
                if not casa_antiga:
                    ganho_lista.append((controle or chave, m))
    del linhas

    _dizer("")
    _dizer(f"HOJE (regra antiga, só itens): {hoje} pares confirmados")
    _dizer(f"NOVO (regra nova, só itens):  {novo} pares confirmados")
    delta = novo - hoje
    _dizer(f"  -> ganho de {delta} pares "
           f"({delta / max(hoje, 1):.1%}) — D2 grafia + D3 combinação")
    _dizer("")
    if delta < 0:
        _dizer("FALHA: o total de confirmados caiu. Revisar antes de subir.")
        return 1
    _dizer(f"pares que a régua nova admitiu e a antiga não: {len(ganho_lista)}")
    for c, m in sorted(ganho_lista)[:30]:
        _dizer(f"    {c} · {m}")
    if len(ganho_lista) > 30:
        _dizer(f"    … mais {len(ganho_lista) - 30}")
    _dizer("")
    _dizer("Admissão por OBJETO (D1): não mensurável no replay — o cache não")
    _dizer("guarda o objeto do edital. Decidida na varredura real (a tela")
    _dizer("expõe confirmado_por=objeto por linha); o critério de ~11% é")
    _dizer("verificado lá, no caso BARRO/CE que motivou a onda.")
    _dizer("")
    _dizer(f"OK: não-regressão confirmada sobre o acervo ({novo} >= {hoje}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
