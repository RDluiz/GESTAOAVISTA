"""Tira nome de empresa de dentro de um nome de princípio ativo.

POR QUE EXISTE (09/11/2026)
---------------------------
O produto prioritário 598 (OJJAARA, momelotinibe) entrou do LICITASYS em
29/07/2026 com o laboratório colado no princípio ativo:
"GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE MOMELOTINIBE MONOIDRATADO".
O catálogo da aba Mercado transforma cada palavra de 6+ letras em termo de
busca, e daí nasceram as "moléculas" BRASIL, GLAXOSMITHKLINE e DICLORIDRATO.
BRASIL casou com "Consórcio ... do Brasil Central", "Policlínica Estadual
Brasil", "Fundo Municipal de Saúde de Novo Brasil", "CS Brasil Frotas" —
460 compras / R$ 92,8 mi em 7 UFs — e, como `eh_medicamento` considera
medicamento toda compra com molécula, repasse de contrato de gestão e
aluguel de carro entraram no "mercado de medicamentos".

Função pura, sem dependência de módulo desligável: é usada na importação
dos produtos prioritários (núcleo) e no catálogo da aba Mercado.
NÃO mexe em `molecula_norm` (a régua das medições do PNCP).
"""
from __future__ import annotations

import re
import unicodedata

#: Palavras de razão social que nunca fazem parte do nome de um princípio
#: ativo. Comparação por palavra inteira, depois de normalizar.
PALAVRAS_RAZAO_SOCIAL = frozenset("""
LTDA LTD EIRELI EPP SA S/A S.A. S.A INC GMBH AG BV
BRASIL BRAZIL DO DA DE
INDUSTRIA INDUSTRIAS COMERCIO COMERCIAL
FARMACEUTICA FARMACEUTICAS FARMACEUTICO FARMACEUTICOS
LABORATORIO LABORATORIOS QUIMICA QUIMICOS
IMPORTACAO EXPORTACAO DISTRIBUIDORA
""".split())

#: Só estas tiram a palavra em QUALQUER posição. As preposições e
#: palavras comuns acima só saem junto com o nome do laboratório.
_SEMPRE = frozenset({"LTDA", "LTD", "EIRELI", "EPP", "S/A", "S.A.", "S.A", "GMBH", "BRASIL", "BRAZIL"})


def _norm(s) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    t = "".join(c for c in nfkd if not unicodedata.combining(c)).upper()
    return re.sub(r"\s+", " ", t).strip()


def tirar_razao_social(nome, laboratorio="") -> str:
    """'GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE MOMELOTINIBE', lab
    'GLAXOSMITHKLINE BRASIL LTDA' -> 'DICLORIDRATO DE MOMELOTINIBE'.

    1. Remove o nome do laboratório quando ele aparece INTEIRO no texto
       (com e sem a parte de razão social: 'GLAXOSMITHKLINE BRASIL LTDA' e
       'GLAXOSMITHKLINE').
    2. Remove LTDA/EIRELI/S.A./BRASIL soltos.
    Nome sem lixo volta igual (só normalizado em espaços). Nunca devolve
    vazio se havia algo: nesse caso devolve o original.
    """
    original = str(nome or "").strip()
    if not original:
        return original
    n = " " + _norm(original) + " "
    lab = _norm(laboratorio)
    if lab:
        nucleo = " ".join(p for p in lab.split() if p not in PALAVRAS_RAZAO_SOCIAL)
        for alvo in (lab, nucleo):
            if alvo and len(alvo) >= 4:
                n = n.replace(" " + alvo + " ", " ")
    palavras = [p for p in n.split() if p not in _SEMPRE]
    limpo = " ".join(palavras)
    return limpo if limpo else _norm(original)


def tem_razao_social(nome, laboratorio="") -> bool:
    """O texto traz nome de empresa? (para avisar na importação)"""
    return _norm(tirar_razao_social(nome, laboratorio)) != _norm(nome)
