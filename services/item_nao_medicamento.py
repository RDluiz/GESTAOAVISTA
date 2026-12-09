"""Régua única: este ITEM do PNCP não é medicamento? (09/12/2026)

POR QUE EXISTE
--------------
O pregão 4814/2026 da EBSERH-CE (materiais de laboratório) aparecia em
Oportunidades porque o item "Antibiograma princípio ativo: ciprofloxacino,
dosagem: 5" cita a molécula. A conferência de itens de Oportunidades e
Prospecção (`confirmar_moleculas_nos_itens`) e a de Cruzamentos
(`enrich_with_itens`, em COMPRAS/monitor_pncp/pncp_api.py) só olhavam se o NOME
da molécula estava no texto. Só a busca por órgão excluía disco de antibiograma,
reagente e exame — a regra vivia presa lá. Medição em 09/12/2026 no `dados.db`:
~130 linhas de antibiograma/reagente/veterinário e ~820 de exame ("DOSAGEM DE
FIBRINOGENIO") por tela. Agora as três telas chamam ESTA função.

REGRA (qualquer uma basta para o item NÃO ser medicamento):
  1. serviço (`materialOuServico` começa com "S");
  2. exclusão FORTE (veterinário, químico com CAS, antibiograma, reagente...);
  3. marcador de EXAME (`molecula_norm.marcador_diagnostico`) SEM marcador
     farmacêutico (dose com unidade ou forma) — "DOSAGEM DE CARBAMAZEPINA" sai,
     "CARBAMAZEPINA 200 MG COMPRIMIDO" fica.

O que NÃO entra de propósito: a lista de "material médico" (seringa, frasco,
bolsa). "AFLIBERCEPTE seringa preenchida" e "frasco-ampola" são medicamento;
essa lista só serve de desempate na busca por órgão, nunca para excluir aqui.

Não altera `molecula_norm` (régua de normalização): só a consome.
"""
from __future__ import annotations

import re

#: Exclusão FORTE — ganha de qualquer sinal, inclusive do descritor CATMAT:
#: uso veterinário, produto químico com nº CAS (inseticida/saneante usa
#: "Concentração"), descritor de MATERIAL ("material: polipropileno"),
#: disco de antibiograma e reagente (usam "princípio ativo"/"dosagem").
#: Movida de busca_por_orgao.py em 09/12/2026 (texto idêntico).
RE_EXCLUI_FORTE = re.compile(
    r"\b(USO VETERINARIO|VETERINARI[OA]|REFERENCIA QUIMICA|CAS \d|MATERIAL ?:|"
    r"ANTIBIOGRAMA|REAGENTES?|DIAGNOSTICO|SOLUCAO PADRAO|PADRAO ANALITICO|INSETICIDA|HERBICIDA|LARVICIDA|"
    r"RATICIDA|AGROTOXICO|SANEANTE|DESINFETANTE|DETERGENTE)\b")


def item_nao_e_medicamento(descricao, material_ou_servico: str = "M") -> bool:
    """True quando o item é serviço, material de laboratório, reagente, exame
    ou produto veterinário/químico — e por isso NÃO pode confirmar molécula."""
    if str(material_ou_servico or "M").strip().upper().startswith("S"):
        return True
    # Import atrasado: pncp_service importa o resto do projeto (evita ciclo).
    from .pncp_service import _norm
    from . import molecula_norm as mn

    texto = _norm(descricao)
    if not texto:
        return False
    if RE_EXCLUI_FORTE.search(texto):
        return True
    return bool(mn.marcador_diagnostico(texto) and not mn.marcador_farmaceutico(texto))
