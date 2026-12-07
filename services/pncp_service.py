"""
Cruzamento PNCP × Contratos.

O que este módulo resolve
-------------------------
A base de `contratos` sabe o que NÓS vendemos: para qual órgão (CNPJ), qual
princípio ativo, em qual contrato. O PNCP sabe o que o mercado inteiro está
comprando. Cruzando os dois, descobrimos quando um concorrente passou a
fornecer o mesmo princípio ativo para um cliente que era nosso — o caso
OMALIZUMABE (XOLAIR) na SES-PB.

A busca é sempre feita pelo **princípio ativo**, nunca pela marca: o
concorrente entrega outro laboratório, mas a molécula é a mesma.

Chave do cruzamento
-------------------
    (CNPJ do órgão, princípio ativo)

O CNPJ vem da própria tabela `contratos`, então o cruzamento só sinaliza
quando é literalmente o mesmo comprador — sem falso positivo de órgão vizinho.

Fluxo
-----
    listar_alvos()   →  o que monitorar (a partir de contratos)
    varrer()         →  consulta o PNCP e grava em `pncp_cruzamentos`
    carregar_flags() →  mapa {cnpj|principio_ativo: status} para a aba Contratos

O resultado fica em cache no banco: a aba Contratos lê instantaneamente, sem
esperar a API.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import re
import sys
import threading
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd

from .fuso import inicio_dos_ultimos_dias_utc, utc_para_brasilia
from .apresentacao import (analisar as analisar_apresentacao,
                           analisar_inequivoco as analisar_apresentacao_inequivoca,
                           casar as casar_apresentacao)

logger = logging.getLogger("oncoprod.pncp")

# ── Bootstrap: reaproveita o cliente já escrito em COMPRAS/monitor_pncp ──────
# O módulo não é copiado de propósito — a ferramenta Streamlit de prospecção
# continua funcionando isolada, e correções no cliente valem para as duas.
_RAIZ = Path(__file__).resolve().parent.parent
_MONITOR = _RAIZ / "COMPRAS" / "monitor_pncp"

_IMPORT_ERRO = ""
try:
    if str(_MONITOR) not in sys.path:
        sys.path.insert(0, str(_MONITOR))
    from concurrent.futures import ThreadPoolExecutor
    from pncp_api import (  # type: ignore
        ITENS_PAGE_SIZE,
        FalhaLeituraPNCP,
        MatchMode,
        OrgIdentifier,
        PNCPClient,
        SearchConfig,
        _num,
        categoria_do_item,
        format_cnpj,
        normalize,
        only_digits,
    )
    PNCP_DISPONIVEL = True
except Exception as e:  # pragma: no cover - ambiente sem a pasta COMPRAS
    PNCP_DISPONIVEL = False
    _IMPORT_ERRO = str(e)
    logger.warning("Cliente PNCP indisponível (%s). Aba PNCP ficará inativa.", e)


# ── Identidade da empresa ────────────────────────────────────────────────────
#: Um fornecedor vencedor é "nosso" quando o nome contém um destes termos.
#: (decisão do usuário: detecção por nome, sem cadastro de CNPJ)
#:
#: A comparação ignora espaços e pontuação, porque o PNCP não é consistente na
#: grafia: o mesmo fornecedor aparece como "ONCO PROD DISTRIBUIDORA DE PRODUTOS
#: HOSPITALARES" (separado) e como "ONCOPROD" (junto). Comparar texto cru
#: classificaria uma vitória nossa como concorrente.
NOSSOS_NOMES = ("ONCOPROD", "HOSPLOG", "ONCO PROD", "HOSP LOG")

#: Termos extras podem ser cadastrados sem mexer no código, gravando em
#: app_meta a chave `pncp_nossos_nomes` com os nomes separados por ";".
META_NOSSOS_NOMES = "pncp_nossos_nomes"

#: Raiz do CNPJ (8 primeiros dígitos) das NOSSAS empresas — lado fornecedor.
#
# O nome é frágil: alguns órgãos gravam o vencedor abreviado — "ONCO DF",
# "ONCO ES" — e aí nenhum termo da lista acima casa, o que pintava de vermelho
# uma vitória nossa. O CNPJ não tem esse problema: filial muda os 4 dígitos do
# meio, a raiz continua a mesma. Quando o CNPJ vem preenchido, ele decide.
#
# ATENÇÃO: isto vale só para reconhecer QUEM VENDEU. Do lado do CLIENTE a raiz
# NÃO agrupa nada: filiais de um mesmo órgão são hospitais diferentes, que
# licitam e compram separadamente (decisão de negócio, 30/07/2026). A EBSERH
# tem 38 CNPJs na base e cada um segue como cliente próprio. Vínculo entre
# clientes só existe cadastrado à mão em `clientes_unificados`.
NOSSAS_RAIZES = ("04307650",)

#: Raízes extras via app_meta, separadas por ";".
META_NOSSAS_RAIZES = "pncp_nossas_raizes"

#: "Princípios ativos" que não são medicamento e não devem virar busca.
#
# Na base de contratos, material médico entra com o princípio ativo preenchido
# como "MAT MED" — 166 contratos. Buscar isso no PNCP não faz sentido: não
# trabalhamos com material médico, e o termo é genérico o bastante para trazer
# meio edital de saúde do país. A comparação é por `_ident` (só letras e
# dígitos), então "MAT MED", "MAT. MED." e "MATMED" caem todos na mesma trava.
NAO_MEDICAMENTOS = ("MAT MED", "MATERIAL MEDICO", "MATERIAL HOSPITALAR",
                    "MAT HOSP", "CORRELATOS", "MATERIAIS")

#: Termos extras via app_meta, separados por ";".
META_NAO_MEDICAMENTOS = "pncp_nao_medicamentos"


def _nao_medicamentos(db=None) -> frozenset:
    """Conjunto de identificadores que não devem virar alvo de busca."""
    termos = list(NAO_MEDICAMENTOS)
    if db is not None:
        try:
            conn = db.get_connection()
            try:
                row = conn.execute(
                    "SELECT valor FROM app_meta WHERE chave=?", (META_NAO_MEDICAMENTOS,)
                ).fetchone()
            finally:
                conn.close()
            if row and row[0]:
                termos += re.split(r"[;,\n]+", str(row[0]))
        except Exception:
            pass
    return frozenset(t for t in (_ident(x) for x in termos) if t)


def pa_ignorado(principio_ativo, db=None, lista: frozenset | None = None) -> bool:
    """O princípio ativo é, na verdade, material — e não medicamento?"""
    ident = _ident(principio_ativo)
    if not ident:
        return True
    return ident in (lista if lista is not None else _nao_medicamentos(db))


#: Entradas do vocabulário curado que NÃO são princípio ativo (decisão
#: 31/08/2026, D3). "MEDICAMENTO n" e "NC" vêm de contratos.principio_ativo
#: (vendas REAIS — só o campo é inútil) e os demais são material/dispositivo.
#: Remoção por LISTA DE EXCLUSÃO, nunca DELETE nos dados. LITIO, MAGNESIO,
#: SODIO, BICARBONATO, AGUA PARA INJETAVEIS e RINGER+LACTATO NÃO estão aqui:
#: são medicamentos de verdade — o problema é a palavra solta, e o remédio é
#: regra de casamento (forma salina completa), que vai com a §2.5.
VOCABULARIO_EXCLUIDOS = (
    "MEDICAMENTO 1", "MEDICAMENTO 2", "MEDICAMENTO 3", "MEDICAMENTO 4",
    "MEDICAMENTO 5", "MEDICAMENTO 6", "MEDICAMENTO 7", "NC",
    "AGULHA PARA CANETA APLICADORA DE INSULINA",
    "CANETA PARA APLICACAO DE INSULINA",
    "GEL LUBRIFICANTE",
    "LANCETAS PARA PUNCAO DIGITAL",
    "PRESERVATIVO EXTERNO", "PRESERVATIVO INTERNO",
    "SERINGAS COM AGULHA ACOPLADA PARA APLICACAO DE INSULINA",
    "TIRAS REAGENTES DE MEDIDA DE GLICEMIA CAPILAR",
    # Limpeza de 09/09/2026 (achado da amostra T4.3): entradas com DOSE ou
    # FABRICANTE no nome — não são princípio ativo e geram ruído (CLOBAZAM
    # 20 MG casava com edital de 10 MG; o nome da GSK no princípio).
    "NAN",
    "CLOBAZAM 20 MG",
    "GLAXOSMITHKLINE BRASIL LTDA DICLORIDRATO DE MOMELOTINIBE",
    "PEGCETACOPLANA 54 MG/ML - 1080 MG",
    # Limpeza de 09/09/2026 (simulação da conferência sobre 820 mil itens):
    # entradas de CONTRATO com SAL ABREVIADO/TRUNCADO no nome — não servem
    # como princípio ativo de busca (o sal vira token obrigatório
    # irreconhecível: METFORMINA, CLORI DE exige 'CLORI' na descrição).
    # As versões bem formadas (CLORIDRATO DE METFORMINA etc.) continuam.
    "METFORMINA, CLORI DE",
    "MICONAZOL, NIT DE",
    "CLOR DE PAROXETINA",
    "PINAVÉRIO, BROM DE",
    "RASAGILINA, MESIL DE",
    "VONOPRAZANA, FUM DE",
    "NALOXONA, CLORI DE + OXICODONA",
    "FORMOTEROL, FUM DE + BUDESONID",
    "ANLODIPINO, BESIL DE + OLMESAR",
    "DICLORIDRATO DE MOMELOTINIBE M",
    "IRINOTECANO TRII, CLORIDRATO D",
)

#: Termos extras via app_meta, separados por ";".
META_VOCABULARIO_EXCLUIDOS = "pncp_vocabulario_excluidos"


def _vocabulario_excluidos(db=None) -> frozenset:
    """Conjunto de identificadores excluídos do vocabulário (D3)."""
    termos = list(VOCABULARIO_EXCLUIDOS)
    if db is not None:
        try:
            conn = db.get_connection()
            try:
                row = conn.execute(
                    "SELECT valor FROM app_meta WHERE chave=?",
                    (META_VOCABULARIO_EXCLUIDOS,)).fetchone()
            finally:
                conn.close()
            if row and row[0]:
                termos += re.split(r"[;,\n]+", str(row[0]))
        except Exception:
            pass
    return frozenset(t for t in (_ident(x) for x in termos) if t)


def vocab_ignorado(principio_ativo, db=None,
                   lista: frozenset | None = None) -> bool:
    """O princípio ativo é uma entrada excluída do vocabulário (D3)?"""
    ident = _ident(principio_ativo)
    if not ident:
        return False
    return ident in (lista if lista is not None else _vocabulario_excluidos(db))

STATUS_ABERTO = "ABERTO"               # 🔵 proposta em aberto — dá para disputar
STATUS_NOSSO = "NOSSO"                 # 🟢 o contrato novo ficou conosco
STATUS_CONCORRENTE = "CONCORRENTE"     # 🔴 o contrato novo ficou com outro
STATUS_INDEFINIDO = "INDEFINIDO"       # 🟡 achado sem fornecedor divulgado ainda
STATUS_SEM_VENCEDOR = "SEM_VENCEDOR"   # 🟠 proposta encerrada e item fracassado/deserto/anulado — ninguém venceu; relançamento provável
STATUS_SEM_REGISTRO = "SEM_REGISTRO"   # 🟡 varrido e nada encontrado
STATUS_SEM_ITENS = "SEM_ITENS"         # ⚪ achado sem itens legíveis no PNCP
#: Achado cuja lista de produtos não pôde ser lida: o documento existe, mas
#: não dá para confirmar (nem negar) a molécula. Diferente de SEM_REGISTRO
#: (o alvo não teve NADA encontrado). Não linka, não deduplica e não casa com
#: outras fontes — o filtro da tela o separa de achado real.

#: Ordem de relevância do olho. ABERTO vem primeiro porque é a única situação
#: em que ainda dá para agir — as outras são diagnóstico do que já aconteceu.
#: SEM_ITENS fica depois de SEM_REGISTRO: é um registro de varredura, não um
#: achado — o olho nunca deve trocar um dado real por ele.
#: ADICIONADO em 09/11/2026: SEM_VENCEDOR entra antes de INDEFINIDO — é um
#: desfecho conhecido (ninguém levou) e acionável (o órgão vai relançar),
#: enquanto INDEFINIDO é só "ainda não sabemos".
PESO_STATUS = {STATUS_ABERTO: 0, STATUS_CONCORRENTE: 1, STATUS_SEM_VENCEDOR: 2,
               STATUS_INDEFINIDO: 3, STATUS_NOSSO: 4, STATUS_SEM_REGISTRO: 5,
               STATUS_SEM_ITENS: 6}


def proposta_aberta(encerramento: str) -> bool:
    """A janela de propostas ainda não fechou?"""
    d = str(encerramento or "")[:10]
    return bool(d) and d >= date.today().isoformat()


def _norm(texto) -> str:
    """Maiúsculas, sem acento, sem espaço nas pontas."""
    if texto is None:
        return ""
    s = str(texto).strip()
    if not s or s.lower() in ("nan", "none", "nat"):
        return ""
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).upper()


# ── Escopo do usuário: a regra única (04/12/2026) ───────────────────────────
# CORRIGIDO em 04/12/2026: os serviços faziam `if ufs_permitidas:` — e a lista
# vazia ([]) de quem só tem clientes específicos (ex.: ROBERTA) é falsa em
# Python: o filtro sumia e o consultor via o país inteiro (no DELETE da
# prospecção, apagava o país inteiro). A regra é a mesma de
# app/filtros.py::aplicar_filtro_consultor:
#   None    → admin/supervisor: sem filtro;
#   [UFs]   → linhas dessas UFs OU dos clientes do próprio consultor;
#   []      → só os clientes do consultor do TOKEN — nunca "sem filtro";
#   sem UF e sem cliente → nada (o consultor não tem escopo: fail-closed).
# Prospecção, Oportunidades e PCA usam daqui, como já usavam `_norm`.

def registrar_norm_escopo(conn) -> None:
    """`norm_escopo(texto)` no SQL desta conexão — a régua de `_norm` (sem
    acento, maiúsculas, sem espaço nas pontas) que `escopo_sql` usa para casar
    o órgão/cliente da linha com os clientes do consultor."""
    conn.create_function("norm_escopo", 1, _norm, deterministic=True)


def escopo_sql(ufs_permitidas, clientes_permitidos=None, *, col_uf: str = "uf",
               col_cliente: str = "orgao", clientes_outros=None) -> tuple[str, list]:
    """Teto do que o usuário pode ver, como fragmento de WHERE + parâmetros.

    ("", []) = sem restrição. Com clientes, a conexão precisa de
    `registrar_norm_escopo(conn)` antes de executar. `clientes_outros`
    (opcional) tira do recorte por UF os clientes alocados a OUTRO consultor —
    a exclusividade de app/filtros.py; quem não passa fica só com UF/cliente."""
    if ufs_permitidas is None:
        return "", []
    partes, params = [], []
    ufs = [u for u in (_norm(x) for x in ufs_permitidas) if u]
    clientes = sorted({c for c in (_norm(x) for x in (clientes_permitidos or [])) if c})
    outros = sorted({c for c in (_norm(x) for x in (clientes_outros or [])) if c} - set(clientes))
    if ufs:
        frag = f"{col_uf} IN ({','.join('?' * len(ufs))})"
        params += ufs
        if outros:
            frag = (f"({frag} AND norm_escopo({col_cliente}) NOT IN "
                    f"({','.join('?' * len(outros))}))")
            params += outros
        partes.append(frag)
    if clientes:
        partes.append(f"norm_escopo({col_cliente}) IN ({','.join('?' * len(clientes))})")
        params += clientes
    if not partes:
        return "0", []
    return "(" + " OR ".join(partes) + ")", params


def escopo_df(df, ufs_permitidas, clientes_permitidos=None, *, col_uf: str = "uf",
              col_cliente: str = "orgao", clientes_outros=None):
    """O mesmo recorte de `escopo_sql`, sobre um DataFrame já lido."""
    if ufs_permitidas is None or df is None or df.empty:
        return df
    ufs = {u for u in (_norm(x) for x in ufs_permitidas) if u}
    clientes = {c for c in (_norm(x) for x in (clientes_permitidos or [])) if c}
    outros = {c for c in (_norm(x) for x in (clientes_outros or [])) if c} - clientes
    manter = pd.Series(False, index=df.index)
    if ufs and col_uf in df.columns:
        por_uf = df[col_uf].map(_norm).isin(ufs)
        if outros and col_cliente in df.columns:
            por_uf &= ~df[col_cliente].map(_norm).isin(outros)
        manter |= por_uf
    if clientes and col_cliente in df.columns:
        manter |= df[col_cliente].map(_norm).isin(clientes)
    return df[manter]


def _chave_escopo(ufs_permitidas, clientes_permitidos=None) -> tuple:
    """Chave dos caches por escopo. CORRIGIDO em 04/12/2026: era
    `tuple(sorted(ufs)) if ufs else None` — o [] do consultor só de clientes
    caía na chave do admin e recebia as flags do país inteiro."""
    if ufs_permitidas is None:
        return (None,)
    return (tuple(sorted(_norm(u) for u in ufs_permitidas)),
            tuple(sorted({_norm(c) for c in (clientes_permitidos or [])})))


#: Stopwords que NÃO podem virar token obrigatório num grupo de casamento
#  (09/09/2026): "DE" de "CLORIDRATO DE OLODATEROL" virava exigência e a
#  conferência descartava o item que o PNCP escreve sem o DE. Conectivos não
#  distinguem produto. Espelha molecula_norm.STOPWORDS_CURTAS (sem FN, que é
#  marca de formulação e fica).
_STOPW_GRUPOS = frozenset({
    "A", "AO", "AS", "COM", "DA", "DAS", "DE", "DO", "DOS", "E", "EM",
    "NA", "NO", "PARA", "POR", "O", "OS", "OU", "SEM", "SOB",
})

#: Radicais de sal/éster que NÃO podem virar token obrigatório num grupo de
#  casamento da conferência (09/09/2026): "ENOXAPARINA SODICA" exigia
#  "SODICA" na descrição, mas o PNCP escreve só "ENOXAPARINA 40 MG". O sal
#  nunca decide o produto (mesmo princípio da §2.5). Espelha
#  molecula_norm.SAL_RADICAIS (por radical, cobre SODICA/SODIO/POTASSICO).
_SAL_RADICAIS_GRUPOS = (
    "ACETAT", "CLORIDRAT", "SUCCINAT", "FUMARAT", "MALEAT", "CITRAT",
    "FOSFAT", "SULFAT", "MESILAT", "BESILAT", "TARTRAT", "BROMIDRAT",
    "SODIC", "SODIO", "POTASS", "CALCIC", "CALCIO", "MAGNESIC",
    "MAGNESIO", "HIDRATAD", "MONOIDRAT", "DIIDRAT", "BROMET", "CARBONAT",
    "CLORET",
)


def _e_sal_token(token: str) -> bool:
    """O token é palavra de sal/éster (por radical)?"""
    return any(token.startswith(r) for r in _SAL_RADICAIS_GRUPOS)


def _ident(texto) -> str:
    """Só letras e dígitos, maiúsculo e sem acento.

    'ONCO PROD DISTRIBUIDORA' e 'ONCOPROD-DISTRIBUIDORA' viram a mesma coisa,
    que é o que permite reconhecer a empresa apesar da grafia do PNCP.
    """
    return re.sub(r"[^A-Z0-9]", "", _norm(texto))


#: Convenção usada em Oportunidades e Prospecção: "," (ou quebra de linha)
#: separa moléculas DIFERENTES — um grupo por busca, ligados por OU. ";" ou
#: "+" junta ativos da MESMA combinação num só termo — "SACUBITRIL;
#: VALSARTANA" é 1 produto, todos os pedaços precisam aparecer juntos (E).
#:
#: ALTERAR ESTA FUNÇÃO INVALIDA AS MEDIÇÕES DA §2.5 — quem mudar re-mede no
#: mesmo commit (R4): os scripts `matcher_25.py`, `medir_ganho_25.py`,
#: `medir_recall_25.py`, `medir_catmat_pdm.py` e `corte_rotulagem_t40.py`
#: importam esta função de pncp_service; o número 8.022 NOVA / 505
#: RELACIONADA sai dela. Em 04/09/2026 a vírgula deixou de separar grupos por
#: algumas horas para resolver o DENGUE — e quebrou o filtro da tela
#: (PEMBROLIZUMABE, ELTROMBOPAGUE virou um grupo-AND). A correção certa é a
#: função irmã `grupos_de_uma_molecula`, para os pontos que recebem UMA
#: molécula do vocabulário; esta aqui não muda.
def grupos_de_termos(texto: str | None) -> list[list[str]]:
    """[[token, token, ...], ...] — cada lista interna é um E; a lista externa é um OU."""
    if not texto:
        return []
    grupos = []
    for bruto in re.split(r"[,\n]+", str(texto)):
        tokens = [t for t in re.split(r"[;+\s]+", _norm(bruto)) if t]
        if tokens:
            grupos.append(tokens)
    return grupos


#: UMA molécula vinda do vocabulário (não texto livre do usuário): a vírgula
#: é PARTE do nome — "VACINA DENGUE 1, 2, 3 E 4 (ATENUADA)" é 1 produto, não
#: uma lista. Quebrar por vírgula espedaçava esse nome em grupos-OU ("1" OU
#: "2" OU "3 E 4") e a conferência admitia QUALQUER edital com um "1" solto
#: (medido: 2.137 editais sem dengue para 144 legítimos — 93,7% de ruído).
#: Uso: a conferência nos itens (`confirmar_moleculas_nos_itens`),
#: `buscar_item_origem` e o `_keyword` do MatchMode.ITENS no cliente — os
#: pontos que recebem a molécula JÁ separada do resto do sistema.
def grupos_de_uma_molecula(texto: str | None) -> list[list[str]]:
    """Grupos de UMA molécula: nunca quebra por "," nem por quebra de linha;
    "," "(" ")" viram espaço; ";" e "+" seguem juntando os ativos (E).

    Remove dos tokens (09/09/2026):
      · STOPWORDS (DE/DA/DO/COM...) — o "DE" de "CLORIDRATO DE OLODATEROL"
        virava token OBRIGATÓRIO e a conferência descartava o item real que o
        PNCP escreve "OLODATEROL, CLORIDRATO 2,5MG" (sem o DE);
      · RADICAIS DE SAL (SODIC/CLORIDRAT/FOSFAT...) — "ENOXAPARINA SODICA"
        virava exigência de "SODICA" na descrição, mas o PNCP escreve só
        "ENOXAPARINA 40 MG" (sal omitido). O sal nunca decide o produto —
        mesmo princípio da §2.5. Medido no log da Prospecção: 448 descartes
        (13%) eram de moléculas com sal no nome, com o item legítimo no
        cache (ex.: ENOXAPARINA × "Enoxaparina 40mg/0,4ml", LEVOTIROXINA ×
        "Levotiroxina 100mcg", HEPARINA × "HEPARINA 5000UI").
    """
    if not texto:
        return []
    limpo = _norm(texto).replace(",", " ").replace("(", " ").replace(")", " ")
    grupos = []
    for bruto in re.split(r"\n+", limpo):
        tokens = [t for t in re.split(r"[;+\s]+", bruto)
                  if t and t not in _STOPW_GRUPOS and not _e_sal_token(t)]
        if tokens:
            grupos.append(tokens)
    return grupos


def bate_algum_grupo(valor: str, grupos: list[list[str]]) -> bool:
    """O valor contém TODOS os tokens de pelo menos um dos grupos?"""
    alvo = _norm(valor)
    return any(all(t in alvo for t in grupo) for grupo in grupos)


# ── Tolerância de grafia na conferência (04/09/2026) ─────────────────────────
#
# A conferência nos itens casava a molécula por SUBSTRING EXATA de cada token:
# o alvo `GOVITECANA` nunca casava com a descrição `SACITUZUMABE/GOVITECAN`
# (o PNCP corta o "a" final), e 1 em 43 descrições de sacituzumabe era perdida.
# Esta régua é a versão TOLERANTE A PREFIXO da mesma pergunta — usada SÓ onde
# o custo do falso negativo é maior que o do falso positivo (a conferência),
# NUNCA na régua da §2.5 (`matcher_25.py` — R4: mexer ali invalida as medições).

#: Menor dos dois tokens para o casamento por prefixo valer. 8 é o tamanho que
#: separa o ganho real (GOVITECAN~GOVITECANA, 10/9 chars) do acidente curto
#: (FATOR IX × FATOR VIII ficam intocados — ver `molecula_norm.MIN_TOKEN`).
PREFIXO_TOLERANCIA = 8

#: Pares de tokens que a tolerância NÃO pode fundir (auditoria de 04/09/2026
#: sobre as 1.257 entradas do vocabulário): `INFLUENZA~INFLUENZAE` é vacina
#: influenza × *Haemophilus influenzae*, e `CONJUGADO~CONJUGADOS` é estrogênio
#: conjugado × vacina conjugada. Todos os outros pares fundidos pela regra são
#: o mesmo produto escrito de duas formas e seguem fundidos.
PREFIXO_EXCETO = frozenset({"INFLUENZA~INFLUENZAE", "CONJUGADO~CONJUGADOS"})

#: Padrões de tokenização COMPILADOS (P1, 04/09/2026): a régua nova ficou 28x
#: mais lenta que a antiga porque `_token_no_texto` rodava `re.findall` com a
#: string do padrão POR TOKEN, POR MOLÉCULA, POR DESCRIÇÃO — recompilando a
#: regex e re-tokenizando o mesmo texto milhares de vezes. Compilados aqui e
#: pré-tokenizados por texto no chamador, o custo cai para ~5x a régua antiga
#: (o preço honesto da tolerância) SEM mudar um resultado (873 casamentos
#: idênticos no benchmark; ver scripts/benchmark_conferencia.py).
#: O segundo padrão (`palavras_h`, com hífen) é o do ramo do hífen — sem ele o
#: resultado muda em 3 dos 873 casamentos (testado na revisão).
_RE_PALAVRA = re.compile(r"[A-Z0-9]+")
_RE_PALAVRA_HIFEN = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")


def _tokenizar(texto: str) -> tuple[list, list]:
    """As duas visões de palavras de um texto já normalizado (P1): a lista
    simples (`[A-Z0-9]+`) e a que preserva hífens (`...-(?:-[A-Z0-9]+)*`).
    Calcular UMA vez por texto, fora do laço de moléculas."""
    return _RE_PALAVRA.findall(texto), _RE_PALAVRA_HIFEN.findall(texto)


def _token_prefixo_casa(a: str, b: str) -> bool:
    """Dois tokens casam por prefixo? Um é prefixo do outro e o menor tem ≥ 8
    caracteres, fora os pares da lista de exceção."""
    if a == b:
        return True
    menor, maior = (a, b) if len(a) < len(b) else (b, a)
    if len(menor) < PREFIXO_TOLERANCIA:
        return False
    if not maior.startswith(menor):
        return False
    return f"{menor}~{maior}" not in PREFIXO_EXCETO


def _token_no_texto(token: str, texto: str, palavras: list | None = None,
                    palavras_h: list | None = None) -> bool:
    """O token aparece no texto como substring OU como prefixo de um token do
    texto (com a tolerância de grafia acima). O texto já vem normalizado.

    O token PODE estar no texto como substring de um vizinho maior
    (`GOVITECAN` dentro de `GOVITECANA`, `INFLUENZA` dentro de `INFLUENZAE`)
    — é essa a tolerância. O texto NUNCA é quebrado em palavras aqui de
    propósito: casar `FUMARATO` em `FUMARATO DE FORMOTEROL` tem que
    continuar funcionando mesmo com o token colado em dose/parêntese.

    Exceções desta função: token de 1 caractere só casa como PALAVRA do
    texto — o "E" de "1, 2, 3 E 4" não pode casar com o E dentro de
    "DENGUE"; e o par de não-fusão (INFLUENZA~INFLUENZAE) vale nos dois
    caminhos (substring e prefixo).

    P1 (04/09/2026): `palavras`/`palavras_h` são as listas pré-tokenizadas
    por `_tokenizar(texto)` — passadas pelo chamador que já as calculou uma
    vez (a conferência). Sem elas (chamadas avulsas, testes), calcula aqui.
    """
    if palavras is None:
        palavras = _RE_PALAVRA.findall(texto)
    if "-" in token:
        # 19/11/2026: token com hífen CURTO ("ANTI-RHO", 7 letras sem hífen) não
        # casava nem com o próprio nome — o ramo do hífen abaixo exige ≥ 8 letras
        # e o do prefixo procura palavras que começam com "ANTI-", mas o texto é
        # quebrado em palavras SEM hífen. A Prospecção descartou IMUNOGLOBULINA
        # ANTI-RHO(D) num edital com "IMUNOGLOBULINA ANTI RHO (D), 300MCG".
        # Casa quando as partes vêm JUNTAS e NA ORDEM (hífen, espaço ou colado).
        partes = [x for x in token.split("-") if x]
        if not partes:
            # Traço SOLTO ("BEXSERO - VACINA", "HPV - VACINA"…, 13 nomes do
            # vocabulário) virava token "-" e nunca casava: a vacina era sempre
            # descartada. Pontuação não decide o produto.
            return True
        n = len(partes)
        if "".join(partes) in palavras or any(palavras[i:i + n] == partes
                                               for i in range(len(palavras) - n + 1)):
            return True
    if token in texto:
        # Token presente como substring. TOKEN DE 1 CARACTERE (o "1"/"E" de
        # "1, 2, 3 E 4"): casa só como PALAVRA do texto — um "1" dentro de
        # "200MCG" ou um E dentro de "DENGUE" é ruído (a fração de 1% que o
        # replay mediu quando o token solto casava por substring pura).
        if len(token) == 1:
            return any(v == token for v in palavras)
        # O vizinho que contém o token pode estar na exceção de não-fusão
        # (`INFLUENZA` é substring de `INFLUENZAE` — o par INFLUENZA~
        # INFLUENZAE bloqueia). O startswith(token[:5]) restringe a busca à
        # palavra que realmente contém o token.
        if "-" in token:
            # Hífen no token (`DI-HIDRATADO`, preservado pela função de
            # grupos que só quebra em ";" e "+"): o texto pode escrever junto
            # (`DIHIDRATADO`) — o sem-hífen dos dois lados é comparado.
            if palavras_h is None:
                palavras_h = _RE_PALAVRA_HIFEN.findall(texto)
            sem = token.replace("-", "")
            if len(sem) >= PREFIXO_TOLERANCIA and any(
                    v.replace("-", "") == sem for v in palavras_h):
                return True
        return any(_token_prefixo_casa(token, vizinho)
                   for vizinho in palavras
                   if vizinho.startswith(token[:5]))
    if len(token) < PREFIXO_TOLERANCIA:
        return False
    # Token fora do texto: pode ser PREFIXO de uma palavra do texto
    # (`GOVITECANA` no alvo × `GOVITECAN` na descrição).
    return any(_token_prefixo_casa(token, candidato)
               for candidato in palavras
               if candidato.startswith(token[:5]))


def bate_grupo_tolerante(valor: str, grupos: list[list[str]],
                         palavras: list | None = None,
                         palavras_h: list | None = None,
                         ja_normalizado: bool = False) -> bool:
    """O valor contém TODOS os tokens de pelo menos um dos grupos, com
    tolerância a prefixo (D2) — a régua da conferência nos itens.

    O grupo é a unidade de casamento (nada de grupo-OU solto por vírgula
    interna — "VACINA DENGUE 1, 2, 3 E 4" não pode admitir edital só com um
    "1"); dentro do grupo, cada token casa por substring ou por prefixo.
    É o que resolve o D3: `BUDESONIDA;FUMARATO DE FORMOTEROL DI-HIDRATADO`
    vira um grupo cujos tokens TODOS precisam aparecer — nunca o token único
    `BUDESONIDA;FUMARATO` que o `molecula.split()` produzia (combinação com
    conferência devolvia zero por construção).

    Exemplos de casamento novo (todos medidos no acervo):
      · `GOVITECANA` casa com `GOVITECAN` (prefixo, 9 chars);
      · `INFLUENZA` NÃO casa com `INFLUENZAE` (exceção explícita);
      · `FATOR IX` continua distinto de `FATOR VIII` (token curto < 8).

    P1 (04/09/2026 — desempenho, SEM mudança de semântica): o custo de 28x
    sobre a régua antiga vinha de re-normalizar e re-tokenizar o mesmo texto
    a cada par (descrição × molécula). Os parâmetros novos deixam o chamador
    que já normalizou e tokenizou passar o trabalho pronto:
      · `ja_normalizado=True`  → pula o `_norm(valor)` (o texto da conferência
        já saiu de `_norm`);
      · `palavras`/`palavras_h` → as listas de `_tokenizar(texto)`, calculadas
        UMA vez por texto, fora do laço de moléculas.
    Sem eles, a função calcula tudo e o resultado é o MESMO (873 casamentos
    idênticos no benchmark — ver scripts/benchmark_conferencia.py).
    """
    if ja_normalizado:
        alvo = valor
    else:
        alvo = _norm(valor)
    if not alvo or not grupos:
        return False
    if palavras is None:
        palavras, palavras_h = _tokenizar(alvo)
    for grupo in grupos:
        # O `_token_no_texto` cobre substring e prefixo com a exceção de
        # não-fusão aplicada — `INFLUENZA` é substring E prefixo de
        # `INFLUENZAE`, e os dois caminhos passam pela exceção.
        if all(_token_no_texto(t, alvo, palavras, palavras_h) for t in grupo):
            return True
    return False


def tokens_nossos(db=None) -> tuple[str, ...]:
    """Termos que identificam a nossa empresa, já normalizados."""
    termos = list(NOSSOS_NOMES)
    if db is not None:
        try:
            conn = db.get_connection()
            try:
                row = conn.execute(
                    "SELECT valor FROM app_meta WHERE chave=?", (META_NOSSOS_NOMES,)
                ).fetchone()
            finally:
                conn.close()
            if row and row[0]:
                termos += re.split(r"[;,\n]+", str(row[0]))
        except Exception:
            pass  # app_meta ausente: segue só com os termos embutidos
    return tuple(sorted({t for t in (_ident(x) for x in termos) if t}))


def raizes_nossas(db=None) -> tuple[str, ...]:
    """Raízes de CNPJ que são nossas, já reduzidas a 8 dígitos."""
    brutas = list(NOSSAS_RAIZES)
    if db is not None:
        try:
            conn = db.get_connection()
            try:
                row = conn.execute(
                    "SELECT valor FROM app_meta WHERE chave=?", (META_NOSSAS_RAIZES,)
                ).fetchone()
            finally:
                conn.close()
            if row and row[0]:
                brutas += re.split(r"[;,\n]+", str(row[0]))
        except Exception:
            pass  # app_meta ausente: segue só com as raízes embutidas
    return tuple(sorted({_so_digitos(r)[:8] for r in brutas if _so_digitos(r)}))


def classificar_fornecedor(nome: str, tokens: tuple[str, ...] | None = None,
                           cnpj: str | None = None,
                           raizes: tuple[str, ...] | None = None) -> str:
    """NOSSO, CONCORRENTE ou INDEFINIDO para o vencedor de um item.

    O CNPJ manda quando existe — é o único identificador estável. Só sem ele
    caímos no nome, que os órgãos escrevem de dezenas de formas.
    """
    raiz = _so_digitos(cnpj)[:8]
    if raiz:
        alvos_raiz = raizes if raizes is not None else raizes_nossas()
        if raiz in alvos_raiz:
            return STATUS_NOSSO

    n = _ident(nome)
    if not n:
        # Sem nome e sem CNPJ conhecido não dá para afirmar nada; com CNPJ de
        # terceiro, é concorrente mesmo sem saber quem.
        return STATUS_CONCORRENTE if raiz else STATUS_INDEFINIDO
    alvos = tokens if tokens is not None else tokens_nossos()
    return STATUS_NOSSO if any(t in n for t in alvos) else STATUS_CONCORRENTE


#: Situações do ITEM no PNCP em que ninguém venceu (`situacaoCompraItemNome`,
#: comparadas depois de `_norm`). Medido no dados.db em 09/11/2026: das 4.443
#: linhas INDEFINIDO com proposta encerrada, 1.136 Fracassado + 727 Deserto +
#: 96 Anulado/Revogado/Cancelado = 1.959 (44%) — não era "vencedor não
#: divulgado", era "ninguém venceu". "Homologado" sem resultado e
#: "Em andamento" continuam INDEFINIDO: ainda pode sair vencedor.
SITUACOES_SEM_VENCEDOR = frozenset({"FRACASSADO", "DESERTO", "ANULADO/REVOGADO/CANCELADO"})


def status_do_item(encerramento: str, fornecedor: str, cnpj_fornecedor: str,
                   situacao_item: str, tokens: tuple[str, ...] | None = None,
                   raizes: tuple[str, ...] | None = None) -> str:
    """Status de UM item do PNCP para o cruzamento (ADICIONADO em 09/11/2026).

    Ordem das regras, cada uma vencendo as seguintes:
      1. proposta ainda aberta → ABERTO (dá para disputar);
      2. fornecedor declarado (nome ou CNPJ) → NOSSO/CONCORRENTE pela
         `classificar_fornecedor` — manda mesmo que a situação diga
         "Fracassado" (lote parcial ou dado inconsistente da fonte);
      3. sem fornecedor e situação terminal → SEM_VENCEDOR;
      4. o resto → INDEFINIDO.
    """
    if proposta_aberta(encerramento):
        return STATUS_ABERTO
    tem_fornecedor = bool(str(fornecedor or "").strip()) or bool(_so_digitos(cnpj_fornecedor))
    if not tem_fornecedor and _norm(situacao_item) in SITUACOES_SEM_VENCEDOR:
        return STATUS_SEM_VENCEDOR
    return classificar_fornecedor(fornecedor, tokens, cnpj_fornecedor, raizes)


def backfill_situacao_item(conn, aplicar: bool = False) -> dict:
    """Preenche `situacao_item` nas linhas já gravadas e promove INDEFINIDO →
    SEM_VENCEDOR quando o cache de itens diz que ninguém venceu.
    ADICIONADO em 09/11/2026 (plano status-sem-vencedor, Tarefa 4).

    OFFLINE: lê só `pncp_itens_cache` (zero requisição ao PNCP). Regras:
      · `situacao_item` é gravado em TODA linha cujo item existe no cache;
      · `status` só muda quando a linha está INDEFINIDO — nunca rebaixa
        NOSSO/CONCORRENTE/ABERTO/SEM_ITENS/SEM_REGISTRO;
      · a decisão é a MESMA da varredura (`status_do_item`), não uma régua
        paralela;
      · nenhum DELETE; `visto`, `primeira_vez_em` e `data_varredura` ficam;
      · `aplicar=False` só relata (mesmo relatório do modo real).
    Devolve {linhas_lidas, com_item_no_cache, sem_item_no_cache,
    situacao_gravada, status_para_sem_vencedor, por_situacao}.
    """
    rel = {"linhas_lidas": 0, "com_item_no_cache": 0, "sem_item_no_cache": 0,
           "sem_item_por_status": {}, "situacao_gravada": 0,
           "status_para_sem_vencedor": 0, "por_situacao": {}}
    # Rodado antes do backend subir, o banco ainda não passou pelo ALTER do
    # DatabaseManager — mesma coluna, mesmo DEFAULT, só que daqui. Em
    # simulação NADA é gravado, nem esquema (revisão de 10/11/2026).
    cols = [r[1] for r in conn.execute("PRAGMA table_info(pncp_cruzamentos)")]
    tem_coluna = "situacao_item" in cols
    if not tem_coluna and aplicar:
        conn.execute("ALTER TABLE pncp_cruzamentos ADD COLUMN situacao_item TEXT DEFAULT ''")
        conn.commit()
        tem_coluna = True
    col_sit = "COALESCE(situacao_item,'')" if tem_coluna else "''"
    linhas = conn.execute(
        "SELECT id, numero_controle_pncp, numero_item, status, fornecedor, "
        f"cnpj_fornecedor, encerramento_proposta, {col_sit} "
        "FROM pncp_cruzamentos WHERE COALESCE(numero_controle_pncp,'') <> '' "
        "ORDER BY numero_controle_pncp").fetchall()
    # `pncp_itens_cache` não tem índice em numero_controle_pncp e o JSON vem
    # ANTES dela na linha: uma consulta por contratação varreria a tabela
    # (e seus blobs) milhares de vezes. Uma passada só monta ncp → rowid;
    # depois cada JSON é lido pelo rowid. Com duplicata fica a mais recente.
    rowid_por_ncp = {}
    for rid, ncp in conn.execute("SELECT rowid, numero_controle_pncp FROM pncp_itens_cache "
                                 "WHERE COALESCE(numero_controle_pncp,'') <> '' ORDER BY rowid"):
        rowid_por_ncp[ncp] = rid
    tokens, raizes = tokens_nossos(), raizes_nossas()
    pendentes, ncp_atual, itens_por_num = [], None, {}
    for (id_, ncp, num, status, forn, cnpj, encerr, sit_atual) in linhas:
        rel["linhas_lidas"] += 1
        if ncp != ncp_atual:
            ncp_atual, itens_por_num = ncp, {}
            rid = rowid_por_ncp.get(ncp)
            r = conn.execute("SELECT itens FROM pncp_itens_cache WHERE rowid=?",
                             (rid,)).fetchone() if rid is not None else None
            try:
                lista = json.loads(desempacotar_itens(r[0]) or "[]") if r else []
            except (TypeError, ValueError):
                lista = []
            if isinstance(lista, list):
                itens_por_num = {str(i.get("numeroItem")): i for i in lista if isinstance(i, dict)}
        item = itens_por_num.get(str(num))
        if item is None:
            rel["sem_item_no_cache"] += 1
            rel["sem_item_por_status"][status] = rel["sem_item_por_status"].get(status, 0) + 1
            continue
        rel["com_item_no_cache"] += 1
        sit = str(item.get("situacaoCompraItemNome") or "").strip()[:60]
        rel["por_situacao"][sit] = rel["por_situacao"].get(sit, 0) + 1
        novo_status = status
        if status == STATUS_INDEFINIDO:
            novo_status = status_do_item(encerr, forn, cnpj, sit, tokens, raizes)
            if novo_status != STATUS_SEM_VENCEDOR:
                novo_status = status  # só promove; nunca troca para outro
        if sit != sit_atual or novo_status != status:
            rel["situacao_gravada"] += int(sit != sit_atual)
            rel["status_para_sem_vencedor"] += int(novo_status != status)
            pendentes.append((sit, novo_status, id_))
    if aplicar and pendentes:
        for i in range(0, len(pendentes), 500):
            conn.executemany("UPDATE pncp_cruzamentos SET situacao_item=?, status=? WHERE id=?",
                             pendentes[i:i + 500])
            conn.commit()
    return rel


def chave_alvo(cnpj, principio_ativo) -> str:
    """Chave canônica usada no mapa de flags do frontend."""
    return f"{only_digits(cnpj) if PNCP_DISPONIVEL else _so_digitos(cnpj)}|{_norm(principio_ativo)}"


def _so_digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


# ═════════════════════════════════════════════════════════════════════════════
# 0. IDENTIFICAÇÃO DO CLIENTE — nome, CNPJ ou UASG
# ═════════════════════════════════════════════════════════════════════════════

def tipo_identificador(texto: str) -> str:
    """'cnpj', 'uasg' ou 'nome', pela mesma regra da ferramenta de prospecção.

    Só entra numérico se o texto inteiro for dígitos e pontuação de CNPJ —
    assim 'HOSPITAL 9 DE JULHO' continua sendo tratado como nome.
    """
    bruto = (texto or "").strip()
    if not bruto:
        return "nome"
    digitos = _so_digitos(bruto)
    numerico = bool(re.fullmatch(r"[0-9./\- ]+", bruto))
    if numerico and len(digitos) == 14:
        return "cnpj"
    if numerico and 4 <= len(digitos) <= 9:
        return "uasg"
    return "nome"


def _uasg_do_cache(db, uasg: str) -> list[str]:
    """CNPJs conhecidos para uma UASG, sem tocar na rede."""
    conn = db.get_connection()
    try:
        cnpjs = [r[0] for r in conn.execute(
            "SELECT DISTINCT cnpj FROM pncp_uasg WHERE uasg=? AND cnpj<>''", (uasg,)
        )]
        if not cnpjs:
            # A varredura também grava a UASG de cada achado — serve de cache.
            cnpjs = [r[0] for r in conn.execute(
                "SELECT DISTINCT cnpj_orgao FROM pncp_cruzamentos "
                "WHERE uasg=? AND cnpj_orgao<>''", (uasg,)
            )]
    finally:
        conn.close()
    return cnpjs


def _gravar_uasg(db, uasg: str, cnpj: str, orgao: str, unidade: str, uf: str) -> None:
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO pncp_uasg (uasg, cnpj, orgao, unidade, uf) VALUES (?,?,?,?,?) "
            "ON CONFLICT(uasg) DO UPDATE SET cnpj=excluded.cnpj, orgao=excluded.orgao, "
            "unidade=excluded.unidade, uf=excluded.uf, atualizado_em=CURRENT_TIMESTAMP",
            (uasg, cnpj, orgao, unidade, uf),
        )
        conn.commit()
    except Exception as e:
        logger.warning("Não foi possível gravar a UASG %s: %s", uasg, e)
    finally:
        conn.close()


def resolver_uasg(db, uasg: str) -> list[str]:
    """CNPJs do órgão de uma UASG.

    A UASG não existe na base de contratos — só no PNCP. Resolve primeiro pelo
    cache local e, se não conhecer, faz uma consulta pequena ao PNCP e guarda a
    tradução para as próximas vezes.
    """
    uasg = _so_digitos(uasg)
    if not uasg:
        return []

    cnpjs = _uasg_do_cache(db, uasg)
    if cnpjs or not PNCP_DISPONIVEL:
        return cnpjs

    try:
        with PNCPClient() as client:
            for tipo in ("contrato", "ata", "edital"):
                payload = client.search_page(q=uasg, tipo_documento=tipo, pagina=1, tam_pagina=50)
                for item in (payload.get("items") or []):
                    if only_digits(item.get("unidade_codigo")) != uasg:
                        continue          # a busca do PNCP é fuzzy
                    cnpj = only_digits(item.get("orgao_cnpj"))
                    if not cnpj:
                        continue
                    _gravar_uasg(db, uasg, cnpj,
                                 str(item.get("orgao_nome") or ""),
                                 str(item.get("unidade_nome") or ""),
                                 str(item.get("uf") or ""))
                    return [cnpj]
    except Exception as e:
        logger.warning("Falha ao resolver a UASG %s no PNCP: %s", uasg, e)
    return []


def _norm_cli(s) -> str:
    """Normalização de nome de cliente igual à do resto do sistema (CMM/vendas)."""
    return re.sub(r"[^\w\s]", "", _norm(s))[:40].strip()


def expandir_cnpjs_unificados(db, cnpjs) -> set:
    """Acrescenta os CNPJs dos clientes que foram unificados manualmente.

    A unificação em `clientes_unificados` é por (UF, nome) — ela diz que
    "FUNDO ESTADUAL DE SAUDE" e "SECR DE SAUDE DO ESTADO DO CEARA" no CE são o
    mesmo comprador. Como aqui trabalhamos com CNPJ, a tradução é:

        CNPJ → (UF, nome) → nome equivalente → CNPJ do equivalente

    A UF faz parte da chave de propósito: "FUNDO ESTADUAL DE SAUDE" existe em
    cinco estados com CNPJs diferentes, e só o do Ceará está unificado.
    """
    # `cnpjs` pode chegar como Series do pandas — testar com `or []` levantaria
    # ValueError ("truth value of a Series is ambiguous").
    if cnpjs is None:
        return set()
    base = {_so_digitos(c) for c in cnpjs if _so_digitos(c)}
    if not base:
        return base

    try:
        equiv = db.carregar_mapa_equiv_clientes(norm_fn=_norm_cli)
    except Exception as e:
        logger.warning("Equivalências de clientes indisponíveis: %s", e)
        return base
    if not equiv:
        return base

    conn = db.get_connection()
    try:
        mapa = pd.read_sql_query("""
            SELECT DISTINCT cnpj, orgao, UPPER(TRIM(COALESCE(uf_cliente,''))) AS uf
            FROM contratos WHERE TRIM(COALESCE(cnpj,'')) <> ''
        """, conn)
    finally:
        conn.close()
    if mapa.empty:
        return base

    # Sem underscore no início: itertuples renomeia esses nomes para posicionais.
    mapa["cnpj_d"] = mapa["cnpj"].map(_so_digitos)
    mapa["nome_n"] = mapa["orgao"].map(_norm_cli)

    # (uf, nome) dos CNPJs pedidos → nomes equivalentes → CNPJs desses nomes
    origem = mapa[mapa["cnpj_d"].isin(base)]
    alvos_nome = set()
    for uf_o, nome_o in zip(origem["uf"], origem["nome_n"]):
        alvos_nome |= {(uf_o, n) for n in equiv.get((uf_o, nome_o), set())}

    if not alvos_nome:
        return base

    achados = mapa[[(uf, n) in alvos_nome for uf, n in zip(mapa["uf"], mapa["nome_n"])]]
    return base | set(achados["cnpj_d"])


def _cnpjs_do_cliente(db, cliente: str) -> set:
    """CNPJs que um texto de cliente representa, já com os unificados juntos."""
    tipo = tipo_identificador(cliente)
    conn = db.get_connection()
    try:
        if tipo == "nome":
            df = pd.read_sql_query(
                "SELECT DISTINCT cnpj FROM contratos WHERE UPPER(orgao) LIKE ?",
                conn, params=[f"%{_norm(cliente)}%"])
            achados = {_so_digitos(c) for c in df["cnpj"]} if not df.empty else set()
            if not achados:   # o UPPER do SQLite não tira acento; tenta em Python
                todos = pd.read_sql_query(
                    "SELECT DISTINCT cnpj, orgao FROM contratos", conn)
                alvo = _norm(cliente)
                achados = {_so_digitos(r.cnpj) for r in todos.itertuples()
                           if alvo in _norm(r.orgao)}
        else:
            d = _so_digitos(cliente)
            df = pd.read_sql_query(
                "SELECT DISTINCT cnpj FROM contratos WHERE "
                "REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') LIKE ?",
                conn, params=[f"%{d}%"])
            achados = {_so_digitos(c) for c in df["cnpj"]} if not df.empty else set()
            if not achados:
                achados = {_so_digitos(c) for c in resolver_uasg(db, d)}
    finally:
        conn.close()
    return expandir_cnpjs_unificados(db, achados)


def _clausula_cliente(db, cliente: str) -> tuple[str, list]:
    """Fragmento SQL para filtrar achados por cliente, respeitando unificações."""
    cnpjs = _cnpjs_do_cliente(db, cliente)
    if cnpjs:
        marcas = ",".join("?" * len(cnpjs))
        return f"cnpj_orgao IN ({marcas})", list(cnpjs)
    # Nada casou na base de contratos: cai para a busca textual/UASG direta
    # sobre os próprios achados gravados.
    if tipo_identificador(cliente) == "nome":
        return "(UPPER(orgao_contrato) LIKE ? OR UPPER(orgao_pncp) LIKE ?)", [f"%{_norm(cliente)}%"] * 2
    d = _so_digitos(cliente)
    return "(cnpj_orgao LIKE ? OR uasg = ?)", [f"%{d}%", d]


def _filtrar_por_cliente(db, df: pd.DataFrame, cliente: str) -> pd.DataFrame:
    """Filtra alvos por nome do órgão, CNPJ (inteiro ou prefixo) ou UASG.

    A ordem importa. CNPJ e UASG se sobrepõem: '08.778.268' são 9 dígitos, o
    que caberia na faixa de UASG. Como o casamento por CNPJ é local e de graça,
    ele vem primeiro; a UASG, que pode custar uma chamada ao PNCP, só é tentada
    quando o CNPJ não encontra nada.
    """
    if df.empty:
        return df

    tipo = tipo_identificador(cliente)
    cnpjs = df["cnpj_orgao"].map(_so_digitos)

    if tipo == "nome":
        alvo = _norm(cliente)
        achou = df[df["orgao"].map(_norm).str.contains(alvo, regex=False, na=False)]
        # Também traz o par unificado do que casou pelo nome.
        expandidos = expandir_cnpjs_unificados(db, achou["cnpj_orgao"])
        return df[cnpjs.isin(expandidos)] if expandidos else achou

    digitos = _so_digitos(cliente)
    por_cnpj = df[cnpjs.str.contains(digitos, regex=False, na=False)]

    if not por_cnpj.empty or tipo == "cnpj":
        # Regra de clientes unificados: o CNPJ de um traz o do outro.
        expandidos = expandir_cnpjs_unificados(db, por_cnpj["cnpj_orgao"])
        return df[cnpjs.isin(expandidos)] if expandidos else por_cnpj

    resolvidos = expandir_cnpjs_unificados(db, resolver_uasg(db, digitos))
    return df[cnpjs.isin(resolvidos)] if resolvidos else df.iloc[0:0]


#: Palavras que não ajudam a decidir o fornecedor — ignoradas no filtro por
#: empresa (o usuário pode colar o nome inteiro com "DE/DA/DO" variando).
EMPRESA_STOPWORDS = frozenset(
    {"A", "E", "DE", "DA", "DO", "DAS", "DOS", "EM", "AS", "OS", "AO"})


def _filtrar_por_empresa(df: pd.DataFrame, empresa: str) -> pd.DataFrame:
    """Achados cujo fornecedor (vencedor) casa com o que foi digitado.

    O nome gravado é SUJO ("(DF)ONCO PROD DISTRIBUIDORA DE...", "24165 -
    ACACIA..."), então o casamento é por `_ident()` (letras/dígitos contínuos):
    "ONCOPROD" e "ONCO PROD" casam com o mesmo fornecedor. Entrada só numérica
    (>= 4 dígitos) casa por substring no CNPJ mascarado (limpo). Sem match,
    devolve vazio — nunca levanta.
    """
    bruto = (empresa or "").strip()
    if not bruto or df.empty:
        return df
    digitos = _so_digitos(bruto)
    if digitos and len(digitos) >= 4 and re.fullmatch(r"[0-9./\- ]+", bruto):
        cnpjs = df["cnpj_fornecedor"].map(_so_digitos)
        return df[cnpjs.str.contains(digitos, regex=False, na=False)]
    tokens = [t for t in re.split(r"[^A-Z0-9]+", _norm(bruto))
              if len(t) > 1 and t not in EMPRESA_STOPWORDS]
    if not tokens:
        return df.iloc[0:0]
    idents = df["fornecedor"].map(_ident)
    return df[[all(t in i for t in tokens) for i in idents]]


# ═════════════════════════════════════════════════════════════════════════════
# 1. ALVOS — o que monitorar, extraído da tabela de contratos
# ═════════════════════════════════════════════════════════════════════════════

#: Escopos de vigência aceitos por `listar_alvos`.
#: 'recentes' é o padrão porque o contrato que ACABOU de vencer é justamente o
#: mais interessante — é nele que o concorrente entra. Filtrar só por vigentes
#: esconderia o caso OMALIZUMABE/SES-PB, que venceu há poucos meses.
ESCOPOS = ("vigentes", "recentes", "todos")


def listar_alvos(
    db,
    uf: str | None = None,
    principio_ativo: str | None = None,
    cliente: str | None = None,
    escopo: str = "recentes",
    meses_retroativos: int = 12,
    limite: int = 500,
    ordem: str = "valor",
    hoje: str | None = None,
) -> pd.DataFrame:
    """Duplas (CNPJ do órgão × princípio ativo) presentes nos nossos contratos.

    Cada linha vira uma tarefa de busca no PNCP. Agrupar aqui evita repetir a
    mesma consulta para os 30 itens de um mesmo contrato.

    escopo:
        'vigentes'  contratos ainda em vigência
        'recentes'  vigentes + vencidos nos últimos `meses_retroativos` meses
        'todos'     tudo que já foi contratado

    ordem:
        'valor'    o que mais fatura primeiro (`vl_total DESC`). É o padrão
                   da busca manual da tela, e era o comportamento ÚNICO antes
                   do rodízio.
        'rodizio'  o que está há mais tempo sem ser varrido primeiro — alvo
                   NUNCA varrido na frente, desempate por `vl_total DESC`.
                   Usado pela varredura automática: com `limite=300`/dia e
                   4.793 alvos no escopo 'recentes', a carteira inteira é
                   coberta em ~16 dias, sem uma requisição a mais (a rodada
                   diária deixa de varrer sempre os mesmos 300).

    A data de varredura vem de `pncp_cursor_varredura` (ver `_registrar_varredura`),
    que `_persistir` alimenta a cada rodada. A tabela é própria de propósito:
    apagar os cruzamentos pela tela de manutenção não pode zerar o histórico
    do rodízio — senão os alvos mais valiosos seriam varridos de novo antes
    dos que nunca entraram.

    Retorna: cnpj_orgao, principio_ativo, orgao, uf_cliente, contratos,
             qtd_itens, vl_total, vigencia_max
    """
    where = ["TRIM(COALESCE(cnpj,'')) <> ''", "TRIM(COALESCE(principio_ativo,'')) <> ''"]
    params: list = []

    def _ph() -> str:
        """Próximo marcador nomeado — o SELECT usa `:hoje`, e o sqlite3 não
        aceita `?` e `:nome` na mesma consulta."""
        return f":p{len(params)}"

    # DATE('now') é PROIBIDO aqui — o SQLite resolve em UTC e, entre 21h e 00h
    # BRT, já é AMANHÃ. Medido em 10/09/2026: 31 alvos vencem hoje. Nessas três
    # horas eles virariam "vencidos", sumiriam do escopo 'vigentes' E — pior —
    # o `data_referencia` abaixo trocaria de `data_contrato` para `vigencia`,
    # mudando o MARCO que decide o que é "contrato novo". Mesmo defeito que a
    # Frente 2 já tinha corrigido em oportunidades_service (08/09/2026); este
    # ponto passou batido.
    hoje = hoje or date.today().isoformat()
    escopo = (escopo or "recentes").lower()
    if escopo == "vigentes":
        where.append(f"DATE(COALESCE(vigencia,'')) >= {_ph()}")
        params.append(hoje)
    elif escopo == "recentes":
        where.append(f"DATE(COALESCE(vigencia,'')) >= DATE({_ph()}, "
                     f"'-{int(meses_retroativos)} months')")
        params.append(hoje)
    if uf:
        where.append(f"UPPER(TRIM(COALESCE(uf_cliente,''))) = {_ph()}")
        params.append(_norm(uf))
    # `principio_ativo` e `cliente` são filtrados em Python, não em SQL: o UPPER
    # do SQLite não remove acentos, então 'ACIDO' nunca acharia 'ÁCIDO'.

    sql = f"""
        SELECT
            cnpj                                   AS cnpj_orgao,
            UPPER(TRIM(principio_ativo))           AS principio_ativo,
            MIN(orgao)                             AS orgao,
            MIN(uf_cliente)                        AS uf_cliente,
            GROUP_CONCAT(DISTINCT contrato)        AS contratos,
            COUNT(*)                               AS qtd_itens,
            SUM(COALESCE(vl_total, 0))             AS vl_total,
            MAX(COALESCE(vigencia, ''))            AS vigencia_max,
            MAX(COALESCE(data_contrato, ''))       AS data_contrato_max,
            CASE WHEN DATE(MAX(COALESCE(vigencia, ''))) >= :hoje
                 THEN 1 ELSE 0 END                 AS vigente,
            -- Marco da sucessão: se o contrato já venceu, o que interessa é
            -- quem ganhou DEPOIS do vencimento. Se ainda está vigente, não
            -- existe sucessor — então olhamos quem entrou desde que ele começou.
            -- A data vem de fora (`hoje`), nunca de DATE('now'): ver o
            -- comentário do fuso acima.
            -- DADO IMPOSSÍVEL DA ORIGEM: vigência ANTERIOR à assinatura.
            -- Medido em 11/09/2026: 60 contratos, e somando exatamente 1 ano à
            -- vigência 59 deles ficam coerentes — a planilha de origem perde a
            -- virada do ano quando o prazo atravessa dezembro (12 casos são de
            -- 2026, então ainda acontece). Não dá para consertar aqui: o campo
            -- é LIDO da planilha, não calculado.
            -- O que dá para impedir é o estrago: uma vigência assim faz o
            -- contrato parecer vencido há um ano, e o marco da sucessão passa a
            -- ser essa data falsa — escondendo um ano inteiro de sucessores.
            -- Nesses casos o marco cai para a data do contrato, que é confiável.
            CASE
                 WHEN TRIM(COALESCE(MAX(COALESCE(data_contrato,'')),'')) <> ''
                  AND TRIM(COALESCE(MAX(COALESCE(vigencia,'')),'')) <> ''
                  AND DATE(MAX(COALESCE(vigencia, ''))) < DATE(MAX(COALESCE(data_contrato, '')))
                 THEN SUBSTR(MAX(COALESCE(data_contrato, '')), 1, 10)
                 WHEN DATE(MAX(COALESCE(vigencia, ''))) >= :hoje
                 THEN SUBSTR(MAX(COALESCE(data_contrato, '')), 1, 10)
                 ELSE SUBSTR(MAX(COALESCE(vigencia, '')), 1, 10)
            END                                    AS data_referencia,
            -- Bandeira para a tela e para a auditoria: este alvo tem data
            -- impossível na origem e o marco foi remendado.
            CASE WHEN TRIM(COALESCE(MAX(COALESCE(data_contrato,'')),'')) <> ''
                  AND TRIM(COALESCE(MAX(COALESCE(vigencia,'')),'')) <> ''
                  AND DATE(MAX(COALESCE(vigencia, ''))) < DATE(MAX(COALESCE(data_contrato, '')))
                 THEN 1 ELSE 0 END                 AS data_suspeita
        FROM contratos
        WHERE {' AND '.join(where)}
        GROUP BY cnpj, UPPER(TRIM(principio_ativo))
        ORDER BY SUM(COALESCE(vl_total, 0)) DESC
    """

    conn = db.get_connection()
    try:
        # `:hoje` é nomeado e aparece duas vezes no SELECT; os `?` do WHERE são
        # posicionais. O sqlite3 não mistura os dois estilos, então o WHERE
        # também passa a ser nomeado.
        df = pd.read_sql_query(sql, conn, params={**{f"p{i}": v for i, v in enumerate(params)},
                                                  "hoje": hoje})
    finally:
        conn.close()

    if df.empty:
        return df

    df["contratos"] = df["contratos"].fillna("").astype(str)
    # Normaliza o princípio ativo de vez: o GROUP BY do SQLite separaria
    # 'ÁCIDO X' de 'ACIDO X', gerando duas buscas para a mesma molécula.
    df["principio_ativo"] = df["principio_ativo"].map(_norm)
    df = df[df["principio_ativo"] != ""]

    # Material médico não é medicamento: descartado antes de virar consulta.
    ignorados = _nao_medicamentos(db)
    df = df[~df["principio_ativo"].map(lambda p: pa_ignorado(p, lista=ignorados))]
    # Entradas excluídas do vocabulário (D3): "MEDICAMENTO n", NC, material.
    excluidos = _vocabulario_excluidos(db)
    df = df[~df["principio_ativo"].map(lambda p: vocab_ignorado(p, lista=excluidos))]

    if principio_ativo:
        grupos = grupos_de_termos(principio_ativo)
        if grupos:
            df = df[df["principio_ativo"].map(lambda p: bate_algum_grupo(p, grupos))]
    if cliente:
        df = _filtrar_por_cliente(db, df, cliente)

    if df.empty:
        return df

    # Funde variantes acentuadas da mesma molécula no mesmo órgão — 'ÁCIDO X' e
    # 'ACIDO X' viraram a mesma coisa no `_norm` acima e agora são duas linhas.
    #
    # Esse groupby custa caro: o lambda que junta os números de contrato roda em
    # Python puro, grupo a grupo, e sozinho respondia por 2,5 s dos 4,1 s da
    # função. Como o SQL já agrupou por (cnpj, principio_ativo), só sobra
    # duplicata quando havia acento divergente — o caso raro. Então só pagamos o
    # groupby se de fato houver o que fundir.
    chave = ["cnpj_orgao", "principio_ativo"]
    if df.duplicated(subset=chave).any():
        df = (df.sort_values("vl_total", ascending=False)
                .groupby(chave, as_index=False)
                .agg({"orgao": "first", "uf_cliente": "first",
                      "contratos": lambda s: ",".join(sorted({c for v in s for c in str(v).split(",") if c})),
                      "qtd_itens": "sum", "vl_total": "sum",
                      "vigencia_max": "max", "data_contrato_max": "max",
                      "vigente": "max", "data_referencia": "max",
                      "data_suspeita": "max"}))

    # Ordenação. 'valor' é o comportamento histórico; 'rodizio' escala a
    # varredura automática (ver docstring da função e T1.1 do plano).
    if str(ordem).lower() == "rodizio":
        cursor = _mapa_cursor(db, df["cnpj_orgao"], df["principio_ativo"])
        # Chave canônica do cursor é DÍGITO PURO: contratos.cnpj vem mascarado
        # ('00.136.858/0001-88') e `_registrar_varredura` grava dígito puro
        # (vindo de _so_digitos em varrer/_linha_cruzamento). Sem normalizar a
        # chave AQUI, a consulta nunca casaria e todo alvo pareceria
        # nunca-varrido — o rodízio morreria silenciosamente (bug B9).
        df["ultima_varredura"] = [
            cursor.get((_so_digitos(c), p), "") for c, p in
            zip(df["cnpj_orgao"], df["principio_ativo"])]
        # `.get(chave, "")`: sem linha no cursor = nunca varrido → "" ordena
        # por PRIMEIRO no ascending ("" < qualquer ISO real). na_position não
        # entra (None iria para o fim — o bug do B3).
        # Sem data = nunca varrido → vem primeiro ("" < qualquer ISO).
        df = (df.sort_values(["ultima_varredura", "vl_total"],
                             ascending=[True, False])
                .drop(columns=["ultima_varredura"]))
    else:
        df = df.sort_values("vl_total", ascending=False)
    return df.head(int(limite)).reset_index(drop=True)


def _mapa_cursor(db, cnpjs, pas) -> dict:
    """{(cnpj_orgao DÍGITO PURO, principio_ativo): última varredura ISO}.

    Chave em TUPLA — a mesma forma usada na consulta de `listar_alvos`
    (`cursor.get((_so_digitos(c), p))`). A chave é normalizada na leitura E na
    consulta (B9): a tabela `pncp_cursor_varredura` só guarda dígito puro,
    porque `_registrar_varredura` grava com `_so_digitos` — e `contratos.cnpj`
    (a origem dos alvos) é mascarado na produção. A ausência no banco =
    nunca varrido: a consulta usa `.get(chave, "")` e o rodízio põe esses na
    frente ("" < qualquer ISO; alvo nunca varrido NUNCA pode ordenar depois de
    um já varrido).
    """
    try:
        conn = db.get_connection()
        try:
            return {(_so_digitos(r[0]), r[1]): r[2] for r in conn.execute(
                "SELECT cnpj_orgao, principio_ativo, "
                "       COALESCE(ultima_varredura, '') "
                "FROM pncp_cursor_varredura")}
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Cursor de varredura indisponível (%s) — sem rodízio.", e)
        return {}


def _registrar_varredura(db, pares: Iterable[tuple[str, str]]) -> None:
    """Marca a data de varredura de cada alvo no cursor do rodízio.

    Chamado por `_persistir` ao fim da rodada. Falha aqui não derruba a
    gravação dos achados — o pior caso é o rodízio re-ordenar com base no
    histórico anterior, que é um atraso de um dia.

    A chave gravada é DÍGITO PURO (`_so_digitos`): `contratos.cnpj` (origem
    dos alvos) vem mascarado na produção, e `listar_alvos`/`_mapa_cursor`
    normalizam a chave na consulta. É a convenção canônica do cursor (B9).
    """
    pares = [(_so_digitos(p[0]), p[1]) for p in pares
             if p and _so_digitos(p[0]) and p[1]]
    if not pares:
        return
    try:
        conn = db.get_connection()
        try:
            conn.executemany(
                "INSERT INTO pncp_cursor_varredura (cnpj_orgao, principio_ativo, "
                "ultima_varredura) VALUES (?,?,CURRENT_TIMESTAMP) "
                "ON CONFLICT(cnpj_orgao, principio_ativo) "
                "DO UPDATE SET ultima_varredura=CURRENT_TIMESTAMP",
                pares)
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Cursor de varredura não atualizado: %s", e)


def listar_alvos_hibrido(
    db,
    limite: int = 300,
    fatia_valor: int = 100,
    uf: str | None = None,
    principio_ativo: str | None = None,
    cliente: str | None = None,
    escopo: str = "recentes",
    meses_retroativos: int = 12,
) -> pd.DataFrame:
    """Alvos da varredura AUTOMÁTICA: orçamento híbrido (A1).

    O rodízio puro fazia o alvo nº 1 da carteira ser varrido a cada
    ~16 dias — regressão para o STATUS_ABERTO, o único acionável, que tem
    prazo de proposta (uma disputa pode abrir e encerrar dentro da janela
    em que ninguém olhou). Aqui a fatia diária se divide:

        fatia_valor        (default 100) → `ordem="valor"`: os alvos que
                                            mais faturam, TODOS OS DIAS;
        limite - fatia_valor (default 200) → `ordem="rodizio"`: a cauda
                                            que a ordem por valor nunca
                                            alcançava.

    São DUAS chamadas a `listar_alvos` (uma por modo), com deduplicação
    entre elas — o mesmo alvo pode sair nas duas (nunca-varrido de alto
    valor); o lado de VALOR manda e o duplicado é removido do rodízio.

    Com limite=300 e fatia_valor=100: o top-100 volta a ser diário e a
    cauda de ~4.693 alvos fecha em ~24 dias (vs 16 do rodízio puro) —
    a troca é 8 dias a mais para a cauda em troca de vigilância diária
    do que fatura.
    """
    fatia_valor = max(int(fatia_valor or 0), 0)
    limite = max(int(limite or 0), 0)
    if limite == 0:
        return pd.DataFrame()

    cota_valor = min(fatia_valor, limite)
    valor = listar_alvos(db, uf=uf, principio_ativo=principio_ativo,
                         cliente=cliente, escopo=escopo,
                         meses_retroativos=meses_retroativos,
                         limite=cota_valor, ordem="valor")
    if fatia_valor >= limite:
        return valor

    # A1.1: o rodízio pode devolver alvos que já vieram na fatia de valor
    # (nunca-varrido de alto valor é escolhido pelos dois). Pedimos MARGEM
    # (3× a cota) e cortamos para o tamanho certo DEPOIS do dedup — senão o
    # overlap encolhe a rodada para menos que `limite`.
    # A1.2: `max(0, ...)` — com fatia_valor > limite o cálculo viraria
    # negativo e `head(-N)` do pandas devolve "tudo menos os últimos N".
    cota_rodizio = max(0, limite - cota_valor)
    rodizio = listar_alvos(db, uf=uf, principio_ativo=principio_ativo,
                           cliente=cliente, escopo=escopo,
                           meses_retroativos=meses_retroativos,
                           limite=cota_rodizio * 3, ordem="rodizio")
    if rodizio.empty:
        return valor
    # Deduplicação entre as fatias — chave canônica em dígito puro (B9).
    chaves_valor = {(_so_digitos(c), _norm(p))
                    for c, p in zip(valor["cnpj_orgao"], valor["principio_ativo"])}
    rodizio = rodizio[[(_so_digitos(c), _norm(p)) not in chaves_valor
                       for c, p in zip(rodizio["cnpj_orgao"], rodizio["principio_ativo"])]]
    rodizio = rodizio.head(cota_rodizio).reset_index(drop=True)
    return pd.concat([valor, rodizio], ignore_index=True)


def alvos_avulsos(db, cliente: str, principio_ativo: str,
                  limite: int = 200) -> pd.DataFrame:
    """Alvos para um princípio ativo que ainda NÃO fornecemos naquele órgão.

    A varredura normal parte dos nossos contratos, o que impede procurar
    produto novo em cliente existente — justamente a venda que se quer abrir.
    Aqui o alvo é sintetizado a partir do que o usuário digitou.

    Mesma convenção de `grupos_de_termos`: "," separa moléculas diferentes
    (um alvo por grupo, para o mesmo cliente); ";"/"+" junta os ativos de uma
    combinação num só termo de busca — "SACUBITRIL;VALSARTANA" vira 1 alvo
    ("SACUBITRIL VALSARTANA"), não dois.

    Sem contrato não há marco de sucessão, então `data_referencia` fica vazia e
    todo achado conta como atual (ver `_linha_cruzamento`).
    """
    grupos = grupos_de_termos(principio_ativo)
    if not grupos or not (cliente or "").strip():
        return pd.DataFrame()

    cnpjs = _cnpjs_do_cliente(db, cliente)
    if not cnpjs:
        return pd.DataFrame()

    # Nome e UF vêm dos contratos quando o órgão já é cliente; se for órgão
    # novo, ficam vazios e o registro ainda assim é gravado.
    conn = db.get_connection()
    try:
        info = pd.read_sql_query(
            "SELECT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') AS c, "
            "MIN(orgao) AS orgao, MIN(uf_cliente) AS uf FROM contratos GROUP BY c", conn)
    except Exception:
        info = pd.DataFrame(columns=["c", "orgao", "uf"])
    finally:
        conn.close()
    mapa = {r.c: (r.orgao, r.uf) for r in info.itertuples()} if not info.empty else {}

    termos = [" ".join(g) for g in grupos]
    linhas = []
    for cnpj in sorted(cnpjs)[:limite]:
        orgao, uf = mapa.get(cnpj, ("", ""))
        for pa in termos:
            linhas.append({
                "cnpj_orgao": cnpj, "principio_ativo": pa,
                "orgao": orgao or "", "uf_cliente": _norm(uf),
                "contratos": "", "qtd_itens": 0, "vl_total": 0.0,
                "vigencia_max": "", "data_contrato_max": "",
                "vigente": 0, "data_referencia": "",
            })
    return pd.DataFrame(linhas)


def alvos_por_pares(db, pares, limite: int = 1000) -> pd.DataFrame:
    """Alvos a partir de uma lista explícita de (CNPJ, princípio ativo).

    É o caminho do botão "Buscar no PNCP" da aba Contratos: em vez de descrever
    o que varrer por filtros, a tela manda exatamente as linhas que o usuário
    está vendo. Reaproveita `listar_alvos` para que o marco de sucessão e o
    agrupamento sejam calculados do mesmo jeito.
    """
    desejados = {
        (_so_digitos(p.get("cnpj")), _norm(p.get("principio_ativo")))
        for p in (pares or [])
        if _so_digitos(p.get("cnpj")) and _norm(p.get("principio_ativo"))
    }
    if not desejados:
        return pd.DataFrame()

    # escopo 'todos': o usuário escolheu estas linhas, não cabe filtrar por
    # vigência aqui — a tela dele já aplicou o filtro que ele quis.
    base = listar_alvos(db, escopo="todos", limite=1_000_000)
    if base.empty:
        return base

    chaves = list(zip(base["cnpj_orgao"].map(_so_digitos), base["principio_ativo"].map(_norm)))
    base = base[[k in desejados for k in chaves]]
    return base.head(int(limite)).reset_index(drop=True)


# ═════════════════════════════════════════════════════════════════════════════
# 2. VARREDURA — consulta o PNCP para cada alvo e persiste
# ═════════════════════════════════════════════════════════════════════════════

def _campo_data(origem, *nomes) -> str:
    """Primeira data encontrada entre vários nomes possíveis de campo."""
    if not isinstance(origem, dict):
        return ""
    for n in nomes:
        v = origem.get(n)
        if v:
            iso = _data_iso(v)
            if iso:
                return iso
    return ""


def _detalhar_compra(client, cnpj: str, ano, seq) -> dict:
    """Detalhe da contratação — traz a janela de propostas.

    Escrito aqui e não no cliente compartilhado para não alterar a ferramenta
    de prospecção, conforme combinado.
    """
    cnpj_limpo = _so_digitos(cnpj)
    if len(cnpj_limpo) != 14 or not ano or not seq:
        return {}
    url = f"{client.PNCP_BASE}/orgaos/{cnpj_limpo}/compras/{ano}/{seq}"
    try:
        resp = client.session.get(url, timeout=client.timeout)
        if resp.status_code != 200:
            return {}
        dados = resp.json()
        return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


def _detalhar_itens(client, contratacoes: list, keyword: str, incluir_vencedor: bool,
                    estrito: bool, max_workers: int = 6, db=None) -> dict:
    """Abre cada contratação e devolve os itens que são do princípio ativo.

    Existe porque `PNCPClient.enrich_with_vencedor` guarda **um** vencedor por
    licitação (para no primeiro item que responde) e só olha os 3 primeiros
    itens. Num edital de MESALAZINA da SES-PB isso perdia dois vencedores e o
    item nº 4, que era justamente o enema ganho pela ONCOPROD.

    `db` (T4.2, 08/09/2026): quando o kill-switch `pncp_matcher_25` está
    ligado, itens que o casamento estrito (substring) NÃO achou são
    reavaliados pela régua da §2.5 (`matcher_25.py`) — uma descrição
    "LEVOTIROXINA 100 MG COMP" casa com a molécula "LEVOTIROXINA SODICA" como
    'nova'. O item admitido por esse caminho ganha `_faixa` = 'nova' ou
    'relacionada', que `_linha_cruzamento` grava na coluna `faixa`. Sem db ou
    com o kill-switch desligado, o comportamento é byte a byte o de antes.

    Retorna {posição_na_lista: [item, ...]}, onde cada item já traz o seu
    próprio fornecedor, quantidade e preço homologado.

    CORRIGIDO em 05/12/2026 (item 9 dos riscos): o que o PNCP não deixou ler
    vai marcado, em vez de virar vazio:
      · itens da compra não lidos → `{pos: None}` (nos dois modos); a
        varredura mantém as linhas já conhecidas da compra;
      · vencedor não lido (ou não pedido: `incluir_vencedor=False`) → o
        item leva `vencedor_nao_lido=1`; `_persistir` mantém o vencedor já
        conhecido em vez de gravar fornecedor vazio por cima.
    Antes, as duas falhas viravam "sem itens"/"sem vencedor" e apagavam o
    que já estava conferido.
    """
    if not contratacoes:
        return {}

    alvo_tokens = normalize(keyword or "").split()
    # Pré-computa o lado da molécula da §2.5 UMA vez (fora do laço de
    # contratações) — custa caro por item se refeito a cada chamada.
    matcher_mol = None
    if db is not None and matcher_25_ativa(db):
        try:
            from services.matcher_25 import preparar_mol
            matcher_mol = preparar_mol(keyword or "")
        except Exception:
            matcher_mol = None

    def _tarefa(par):
        pos, c = par
        cnpj = c.get("orgao_cnpj", "")
        ano, seq = c.get("ano"), c.get("numero_sequencial")

        # Contrato e empenho têm um fornecedor só, no próprio detalhe —
        # não há lista de itens para percorrer.
        if categoria_do_item(c) in ("Contrato", "Empenho"):
            detalhe, nao_lido = {}, not incluir_vencedor
            if incluir_vencedor:
                try:
                    detalhe = client.detalhar_contrato(cnpj, ano, seq, levantar=True)
                except FalhaLeituraPNCP as e:
                    logger.warning("Detalhe do contrato não lido (%s): %s", cnpj, e)
                    nao_lido = True
            registro = {
                "numero_item": "", "descricao": "", "quantidade": 0.0,
                "preco_estimado": 0.0,
                "fornecedor": (detalhe or {}).get("nomeRazaoSocialFornecedor") or "",
                "cnpj_fornecedor": (detalhe or {}).get("niFornecedor") or "",
                "qtd_homologada": 0.0, "preco_homologado": 0.0, "situacao_item": "",
                "valor_homologado": _num((detalhe or {}).get("valorGlobal")
                                         or (detalhe or {}).get("valorInicial")),
                "contratacao_origem": (detalhe or {}).get("numeroControlePncpCompra") or "",
                "abertura_proposta": "", "encerramento_proposta": "",
            }
            if nao_lido:
                registro["vencedor_nao_lido"] = 1
            return pos, [registro]

        # T2.6.0b: passa o número de controle da contratação no contexto do
        # `listar_itens` — é o que preenche `pncp_itens_cache.numero_controle_pncp`
        # (a ponte entre o cache — chave cnpj-ano-seq — e o
        # `pncp_cruzamentos.numero_controle`). Antes, o chamador nunca passava
        # o contexto e a coluna nascia vazia (1.641/1.641 no banco real).
        contexto = {
            "data_fim_vigencia": c.get("data_fim_vigencia"),
            "numero_controle_pncp": (c.get("numero_controle_pncp")
                                     or c.get("numeroControlePNCP") or ""),
        }

        # Janela de propostas.

        # Janela de propostas.
        #
        # A busca do PNCP NÃO devolve `dataAberturaProposta`. Num edital, quem
        # carrega esse papel é o par `data_inicio_vigencia` / `data_fim_vigencia`
        # — conferido contra a API: o Edital nº 680/2026 do Ministério da Saúde
        # traz início 22/07 e fim 03/08, que é exatamente o prazo de propostas.
        #
        # A distinção por tipo é obrigatória: numa ATA ou CONTRATO esses mesmos
        # campos significam a vigência do instrumento, não prazo para disputar.
        # Sem separar, toda ata válida até 2027 ficaria azul.
        if categoria_do_item(c) == "Edital":
            abertura = _campo_data(c, "data_inicio_vigencia", "dataAberturaProposta")
            encerramento = _campo_data(c, "data_fim_vigencia", "dataEncerramentoProposta")
        else:
            abertura = encerramento = ""

        try:
            produtos = client.listar_itens(cnpj, ano, seq, contexto=contexto,
                                           levantar=True)
        except FalhaLeituraPNCP as e:
            # 05/12/2026 (item 9): não li ≠ não tem itens. Sem lista, não
            # dá para confirmar nem negar nada — a compra fica como estava.
            logger.warning("Itens não lidos (%s %s/%s): %s", cnpj, ano, seq, e)
            return pos, None
        except Exception:
            produtos = []

        casados = [p for p in produtos
                   if alvo_tokens and all(t in normalize(p.get("descricao")) for t in alvo_tokens)]

        # T4.2: itens que o estrito não casou, reavaliados pela §2.5 (kill-
        # switch). Um edital cujo item escreve "LEVOTIROXINA 100 MG COMP" não
        # casa por substring com "LEVOTIROXINA SODICA" — o matcher da §2.5
        # casa a base (sal removido dos dois lados) e admite como 'nova'.
        # `faixas_25`: {id(item): 'nova'|'relacionada'} — a faixa é anotada
        # no dict de saída; item do estrito fica com 'atual'.
        faixas_25: dict[int, str] = {}
        if not casados and produtos and matcher_mol is not None:
            from services.matcher_25 import preparar_desc, classificar
            for p in produtos:
                desc = normalize(p.get("descricao") or "")
                if not desc:
                    continue
                try:
                    r = classificar(matcher_mol, preparar_desc("", desc))
                except Exception:
                    continue
                if r in ("nova", "relacionada"):
                    faixas_25[id(p)] = r

            casados = [p for p in produtos if id(p) in faixas_25]

        if not casados:
            # A conferência item a item é SEMPRE feita (o filtro `casados`
            # acima roda nos dois modos). A ÚNICA diferença que `estrito`
            # decide é o destino da contratação cuja lista de itens veio
            # VAZIA (o PNCP respondeu, mas sem itens — 204 ou lista vazia):
            #   · estrito (precisao="itens") → descarta (return pos, []);
            #   · amplo → mantém como registro solto, com STATUS_SEM_ITENS
            #     (`sem_itens=1` marca o registro; `_linha_cruzamento` o grava
            #     com STATUS_SEM_ITENS, que a tela separa de achado real).
            # Lista que NÃO PÔDE ser lida já saiu acima como None (05/12/2026).
            if produtos:
                return pos, []
            if estrito:
                return pos, []
            return pos, [{
                "numero_item": "", "descricao": "", "quantidade": 0.0,
                "preco_estimado": 0.0, "fornecedor": "", "cnpj_fornecedor": "",
                "qtd_homologada": 0.0, "preco_homologado": 0.0, "situacao_item": "",
                "valor_homologado": 0.0, "contratacao_origem": "",
                "abertura_proposta": abertura, "encerramento_proposta": encerramento,
                "sem_itens": 1,
            }]

        saida = []
        for p in casados:                      # TODOS os itens, sem corte
            venc = {}
            vencedor_nao_lido = not incluir_vencedor
            if incluir_vencedor:
                try:
                    resultados = client.listar_resultados_item(
                        cnpj, ano, seq, p.get("numeroItem"), levantar=True)
                    if resultados:
                        venc = resultados[0]
                except FalhaLeituraPNCP as e:
                    logger.warning("Vencedor não lido (%s %s/%s item %s): %s",
                                   cnpj, ano, seq, p.get("numeroItem"), e)
                    vencedor_nao_lido = True
                except Exception:
                    venc = {}
            # T4.2: a faixa da §2.5 ('nova'/'relacionada') quando o item veio
            # do matcher; 'atual' quando veio do estrito (ou sem matcher).
            faixa = faixas_25.get(id(p), "atual")
            item = {
                "abertura_proposta": abertura,
                "encerramento_proposta": encerramento,
                "numero_item": str(p.get("numeroItem") or ""),
                "descricao": str(p.get("descricao") or "").strip(),
                "quantidade": _num(p.get("quantidade")),
                "preco_estimado": _num(p.get("valorUnitarioEstimado")),
                "fornecedor": venc.get("nomeRazaoSocialFornecedor") or "",
                "cnpj_fornecedor": venc.get("niFornecedor") or "",
                "qtd_homologada": _num(venc.get("quantidadeHomologada")),
                "preco_homologado": _num(venc.get("valorUnitarioHomologado")),
                "valor_homologado": _num(venc.get("valorTotalHomologado")),
                "contratacao_origem": "",
                # 09/11/2026: situação do item ("Fracassado", "Deserto",
                # "Em andamento"...) — decide SEM_VENCEDOR em `status_do_item`.
                "situacao_item": str(p.get("situacaoCompraItemNome") or "").strip(),
                "_faixa": faixa or "atual",
            }
            if vencedor_nao_lido:
                item["vencedor_nao_lido"] = 1
            saida.append(item)
        return pos, saida

    resultado: dict = {}
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        for pos, itens in pool.map(_tarefa, list(enumerate(contratacoes))):
            if itens is None:
                resultado[pos] = None      # itens não lidos (05/12/2026)
            elif itens:
                resultado[pos] = itens
    return resultado


# ── Canário de contrato ─────────────────────────────────────────────────────
#
# Toda a varredura lê `payload.get("items")` de um endpoint NÃO documentado.
# Se o PNCP renomear esse campo, a varredura passa a devolver zero para
# sempre, sem erro e sem log — o mesmo modo de falha do `data` vs
# `contratacoesPublicacao` que ficou meses invisível no Captur.
#
# O canário roda no início de cada varredura e faz a rodada FALHAR de forma
# ruidosa (log + estado gravado + badge na tela) em vez de devolver "0
# achados". Consulta canário validada ao vivo em 2026-08-28:
# q=medicamento, tipos_documento=edital → HTTP 200, total=240.305, campos
# items/total/numero_controle_pncp/data_publicacao_pncp/orgao_cnpj presentes.

#: Chave em app_meta com o último estado do canário (JSON).
META_CANARIO = "pncp_canario_estado"

# ── Cache persistente de itens (T2.1) ────────────────────────────────────────

#: TTL para edital com proposta em ABERTO. 6h de propósito: a lista de itens
#: de um edital aberto muda pouco, mas muda (aditamento, inclusão de item).
TTL_ITENS_ABERTO_HORAS = 6

#: Lista de itens devolvida VAZIA NÃO é imutável: listar_itens devolvendo []
#: é mais provavelmente falha transitória da API do que fato sobre o
#: documento — e depois da T1.5 a lista vazia decide STATUS_SEM_ITENS.
#: Cachear [] como imutável marcaria o edital como sem-itens para sempre.
TTL_ITENS_VAZIO_MINUTOS = 60

class _ContadorCacheItens:
    """Contador de requisições do cache de itens (T2.1), POR EXECUÇÃO.

    V2: nada de global de módulo — uma varredura automática concorrente
    corromperia o contador da manual. É passado como objeto de contexto da
    rodada (como o reporter já é). O incremento roda no ThreadPoolExecutor
    de _detalhar_itens (6 workers), então é protegido por lock — sem ele,
    incremento de dict perde atualização e o número que a T2.1 existe para
    provar some (o projeto já aprendeu isso em confirmar_moleculas_nos_itens).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requisicoes = 0          # consultas ao provider (cache + rede)
        self.economizadas = 0         # vieram do cache
        # V3: separado por estado — o critério de aceite é ZERO chamada à
        # REDE na 2ª rodada para IMUTÁVEIS (edital aberto pode revalidar e
        # não pode mascarar). `rede_imutaveis` conta só o que baixou da rede.
        self.rede_imutaveis = 0
        # T2.5.3: canário de completude — listas baixadas da REDE na rodada
        # e quantas vieram com tamanho exatamente igual ao `tamanhoPagina`
        # pedido (a assinatura do truncamento).
        self.listas_rede = 0
        self.listas_rede_no_teto = 0

    def registrar(self, economizou: bool, imutavel: bool) -> None:
        with self._lock:
            self.requisicoes += 1
            if economizou:
                self.economizadas += 1
            elif imutavel:
                self.rede_imutaveis += 1

    def registrar_rede(self, imutavel: bool, n_itens: int,
                       no_teto: bool) -> None:
        """Lista baixada da REDE (T2.5.3): alimenta o canário de completude.

        `no_teto` = tamanho exatamente igual ao `tamanhoPagina` pedido —
        nunca é prova de truncamento sozinho, mas a distribuição da rodada
        inteira decide (ver `verificar_completude_itens`).
        """
        with self._lock:
            self.requisicoes += 1
            if imutavel:
                self.rede_imutaveis += 1
            self.listas_rede += 1
            if no_teto:
                self.listas_rede_no_teto += 1


def chave_cache_itens(cnpj, ano, seq) -> str:
    """Chave canônica do cache de itens: '{cnpj dígito puro}-{ano}-{seq}'.

    ÚNICA forma de chave (B2/B9): é a assinatura de `listar_itens`, presente
    em TODOS os pontos de chamada. O nº de controle NÃO é usado como chave —
    não está disponível em todos os caminhos (buscar_item_origem, por ex.).

    `ano` e `seq` são normalizados como INTEIRO: '2026'/'000001' (extraídos
    do nº de controle, string) e 2026/1 (da busca, int) TÊM que gerar a
    mesma chave — a assimetria de formato entre caminhos é a família B2/B9.
    """
    try:
        ano_n = int(ano)
    except (TypeError, ValueError):
        ano_n = str(ano or "")
    try:
        seq_n = int(seq)
    except (TypeError, ValueError):
        seq_n = str(seq or "")
    return f"{_so_digitos(cnpj)}-{ano_n}-{seq_n}"


# ADICIONADO em 10/11/2026 (Tarefa A3): ponte do cache antigo de itens PNCP —
# deriva `numero_controle_pncp` a partir da `chave` ('{cnpj14}-{ano}-{seq}' ->
# '{cnpj14}-1-{seq:06d}/{ano}') nas linhas em que `numero_controle_pncp` está vazio.
_RE_CHAVE_CACHE_ITENS = re.compile(r"^(\d{14})-(\d{4})-(\d+)$")


def preencher_numero_controle_do_cache(conn, aplicar: bool = False) -> dict:
    """Deriva `numero_controle_pncp` para linhas antigas de `pncp_itens_cache`.

    Regra: chave `'{cnpj14}-{ano}-{seq}'` -> `'{cnpj14}-1-{int(seq):06d}/{ano}'`.
    Confirmada contra 20 linhas reais de `dados.db` que tinham ambos os campos
    preenchidos (100% de reprodução exata, ex.: `'05461142000170-2026-52'` ->
    `'05461142000170-1-000052/2026'`, `'05816630000152-2025-9031'` ->
    `'05816630000152-1-009031/2025'`).

    - Linhas que já têm `numero_controle_pncp` preenchido nunca são tocadas
      (`ja_tinham`).
    - Chaves fora do padrão `^(\\d{14})-(\\d{4})-(\\d+)$` nunca são tocadas
      (`chave_fora_do_padrao`, Foco 3).
    - Só grava no banco quando `aplicar=True`.
    """
    cur = conn.cursor()
    cur.execute(
        "SELECT rowid, COALESCE(chave, ''), COALESCE(numero_controle_pncp, '') "
        "FROM pncp_itens_cache"
    )
    lidas = 0
    derivadas = 0
    ja_tinham = 0
    chave_fora_do_padrao = 0
    lote = []

    for rowid, chave, ncp in cur.fetchall():
        lidas += 1
        if str(ncp or "").strip():
            ja_tinham += 1
            continue
        m = _RE_CHAVE_CACHE_ITENS.match(str(chave or "").strip())
        if not m:
            chave_fora_do_padrao += 1
            continue
        cnpj, ano, seq = m.group(1), m.group(2), int(m.group(3))
        ncp_derivado = f"{cnpj}-1-{seq:06d}/{ano}"
        derivadas += 1
        if aplicar:
            lote.append((ncp_derivado, rowid))
            if len(lote) >= 500:
                conn.executemany(
                    "UPDATE pncp_itens_cache SET numero_controle_pncp = ? "
                    "WHERE rowid = ? AND TRIM(COALESCE(numero_controle_pncp, '')) = ''",
                    lote,
                )
                lote.clear()

    if aplicar and lote:
        conn.executemany(
            "UPDATE pncp_itens_cache SET numero_controle_pncp = ? "
            "WHERE rowid = ? AND TRIM(COALESCE(numero_controle_pncp, '')) = ''",
            lote,
        )
    if aplicar:
        conn.commit()

    return {
        "lidas": lidas,
        "derivadas": derivadas,
        "ja_tinham": ja_tinham,
        "chave_fora_do_padrao": chave_fora_do_padrao,
    }


# ── cache de itens comprimido (10/11/2026) ─────────────────────────────────
# Medido: pncp_itens_cache = 538 MB, 46% do banco; o JSON repete o nome dos 15
# campos em cada um do ~1 milhão de itens, e zlib nível 6 leva uma amostra de
# 17,5 MB a 1,6 MB (9%). A coluna `itens` passa a guardar BLOB zlib; linha
# antiga em TEXTO continua legível (as duas formas convivem — o acervo é
# convertido por `comprimir_cache_itens`, via EMAGRECER_BANCO.bat).
# TODA leitura da coluna passa por `desempacotar_itens`: SQL com `json_each`
# ou `json_array_length` sobre `itens` NÃO enxerga linha comprimida.
import zlib as _zlib


def empacotar_itens(texto: str) -> bytes:
    """JSON (texto) → BLOB zlib, como fica gravado na coluna `itens`."""
    return _zlib.compress((texto or "").encode("utf-8"), 6)


def desempacotar_itens(valor) -> str:
    """Coluna `itens` → JSON em texto. Aceita BLOB (novo), texto (acervo
    antigo) e None. Nunca levanta: BLOB ilegível vira ''."""
    if valor is None:
        return ""
    if isinstance(valor, str):
        return valor
    try:
        return _zlib.decompress(bytes(valor)).decode("utf-8")
    except Exception:
        return ""


def comprimir_cache_itens(conn, aplicar: bool = False, lote: int = 300) -> dict:
    """Converte para BLOB zlib as linhas do cache ainda em texto.

    Conteúdo preservado byte a byte (inclusive o que não é JSON); só muda a
    forma de guardar. Idempotente. `aplicar=False` só conta. Depois de
    aplicar é preciso VACUUM para o arquivo diminuir (o .bat faz).
    Devolve {linhas, a_comprimir, comprimidas, itens_antes, itens_depois,
    bytes_antes, bytes_depois}.
    """
    def contar_itens():
        total = 0
        for (v,) in conn.execute("SELECT itens FROM pncp_itens_cache"):
            try:
                lista = json.loads(desempacotar_itens(v) or "null")
            except (TypeError, ValueError):
                continue
            total += len(lista) if isinstance(lista, list) else 0
        return total

    rel = {"linhas": 0, "a_comprimir": 0, "comprimidas": 0, "itens_antes": contar_itens(),
           "itens_depois": 0, "bytes_antes": 0, "bytes_depois": 0}
    rowids = []
    for rid, tipo, tam in conn.execute(
            "SELECT rowid, typeof(itens), COALESCE(length(itens),0) FROM pncp_itens_cache"):
        rel["linhas"] += 1
        rel["bytes_antes"] += tam
        if tipo == "text":
            rowids.append(rid)
        else:
            rel["bytes_depois"] += tam
    rel["a_comprimir"] = len(rowids)
    for i in range(0, len(rowids), lote):
        bloco = rowids[i:i + lote]
        novos = []
        for rid, texto in conn.execute(
                f"SELECT rowid, itens FROM pncp_itens_cache WHERE rowid IN ({','.join('?' * len(bloco))})",
                bloco):
            pacote = empacotar_itens(texto)
            rel["bytes_depois"] += len(pacote)
            novos.append((pacote, rid))
        if aplicar and novos:
            conn.executemany("UPDATE pncp_itens_cache SET itens=? WHERE rowid=?", novos)
            conn.commit()
            rel["comprimidas"] += len(novos)
    rel["itens_depois"] = contar_itens()
    return rel


def _ler_cache_itens(db, chave: str):
    """Linha do cache de itens, ou None. Nunca levanta."""
    try:
        conn = db.get_connection()
        try:
            linha = conn.execute(
                "SELECT itens, coletado_em, encerramento_proposta, "
                "COALESCE(suspeita_truncagem, 0), "
                "COALESCE(numero_controle_pncp, '') "
                "FROM pncp_itens_cache WHERE chave=?", (chave,)).fetchone()
            if not linha:
                return None
            # 10/11/2026: a coluna pode estar comprimida — quem chama recebe
            # sempre o JSON em texto, como antes.
            return {"itens": desempacotar_itens(linha[0]), "coletado_em": linha[1],
                    "encerramento_proposta": linha[2],
                    "suspeita_truncagem": bool(linha[3]),
                    "numero_controle_pncp": linha[4]}
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Cache de itens indisponível (%s) — segue sem cache.", e)
        return None


# Campos de cada item do PNCP que ficam no cache (varredura 30/10/2026,
# pacote 2). A API devolve ~36 campos por item e o cache guardava todos:
# pncp_itens_cache chegou a 989 MB (62% do banco). Só estes são lidos pelo
# código (medido por busca de cada nome no código inteiro) ou são úteis
# para mostrar o item; os demais (margem de preferência, NCM, patrimônio,
# benefício, imagem...) nunca são lidos. A ordem e a QUANTIDADE de itens não
# mudam — a marca de suspeita de truncagem conta itens, não campos.
# Precisa de um campo novo? Acrescente aqui; linhas antigas o ganham na
# próxima recoleta.
CAMPOS_ITEM_CACHE = (
    "numeroItem", "descricao", "materialOuServico", "quantidade",
    "unidadeMedida", "valorUnitarioEstimado", "valorTotal",
    "orcamentoSigiloso", "situacaoCompraItem", "situacaoCompraItemNome",
    "temResultado", "criterioJulgamentoNome", "catalogoCodigoItem",
    "informacaoComplementar", "dataAtualizacao",
)


def enxugar_itens(itens: list) -> list:
    """Cópia da lista com só os CAMPOS_ITEM_CACHE de cada item (os que vierem
    na resposta). Item que não é dict passa intacto."""
    if not isinstance(itens, list):
        return itens
    return [{k: it[k] for k in CAMPOS_ITEM_CACHE if k in it}
            if isinstance(it, dict) else it for it in itens]


def _gravar_cache_itens(db, chave: str, itens: list, encerramento: str = "",
                        numero_controle: str = "",
                        suspeita_truncagem: int = 0) -> None:
    """Grava/atualiza a linha do cache. Falha não derruba a varredura.

    `suspeita_truncagem` (T2.5.2): 1 quando a lista veio com o tamanho no
    teto do `tamanhoPagina` pedido (possível truncamento) — linha marcada
    deixa de ser imutável e revalida até ser recoletada com sucesso (0).
    Marcação, nunca DELETE (R6).
    """
    try:
        conn = db.get_connection()
        try:
            conn.execute(
                "INSERT INTO pncp_itens_cache (chave, itens, coletado_em, "
                "encerramento_proposta, numero_controle_pncp, "
                "suspeita_truncagem) "
                "VALUES (?,?,CURRENT_TIMESTAMP,?,?,?) "
                "ON CONFLICT(chave) DO UPDATE SET "
                "itens=excluded.itens, coletado_em=CURRENT_TIMESTAMP, "
                "encerramento_proposta=excluded.encerramento_proposta, "
                "numero_controle_pncp=excluded.numero_controle_pncp, "
                "suspeita_truncagem=excluded.suspeita_truncagem",
                (chave, empacotar_itens(json.dumps(enxugar_itens(itens), ensure_ascii=False,
                                                   separators=(",", ":"))),
                 str(encerramento or "")[:10], str(numero_controle or ""),
                 1 if suspeita_truncagem else 0))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Cache de itens não gravado (%s): %s", chave, e)


def _provedor_itens(db, cliente, contador: _ContadorCacheItens | None = None) -> Callable:
    """Provider de `listar_itens` com cache persistente (T2.1).

    O `PNCPClient` é injetado com este callable via `itens_provider` — um
    ponto de mudança cobre os QUATRO caminhos que baixam itens
    (enrich_with_itens, confirmar_moleculas_nos_itens, _detalhar_itens,
    buscar_item_origem). O cliente continua sem banco; ele só chama o
    callable. `cliente` é o próprio PNCPClient (para o fallback HTTP).

    `contador` (V2) é o objeto de contexto da rodada — passado pelo chamador
    (varrer), nunca global de módulo. Sem contador, o provider segue
    funcionando (só não mede).

    TTL avaliado NA LEITURA (não confia no estado gravado): o documento diz
    `encerramento_proposta` e a decisão imutável/aberto é derivada na hora
    por `proposta_aberta()` — um edital aberto hoje encerra amanhã e vira
    imutável sozinho. Lista vazia tem TTL curto (falha transitória).

    T2.5.2: linha marcada `suspeita_truncagem` (lista do tamanho exato do
    pedido — assinatura estatística de truncamento) PERDE a imutabilidade:
    revalida até ser recoletada com sucesso, quando a marca sai. A lista
    completa nunca pode ser "imutável" por engano.
    """
    def _prover(cnpj, ano, seq, contexto=None) -> list:
        chave = chave_cache_itens(cnpj, ano, seq)
        # Encerramento de proposta: do contexto da busca quando disponível,
        # senão da linha do cache (avaliado na leitura).
        encerramento = ""
        if isinstance(contexto, dict):
            encerramento = _data_iso(contexto.get("data_fim_vigencia"))
        imutavel = not proposta_aberta(encerramento)

        cache = _ler_cache_itens(db, chave)
        if cache:
            suspeita = cache.get("suspeita_truncagem")
            # T2.6.0b: backfill da ponte também na LEITURA do cache — o
            # contexto da varredura (numero_controle_pncp) chega agora, e a
            # linha antiga (gravada sem o campo) ganha o número sem precisar
            # baixar da rede. Só quando a linha ainda está vazia e o contexto
            # trouxe o número.
            numero_ctx = ""
            if isinstance(contexto, dict):
                numero_ctx = str(contexto.get("numero_controle_pncp") or "").strip()
            if numero_ctx and not cache.get("numero_controle_pncp"):
                try:
                    conn_b = db.get_connection()
                    try:
                        conn_b.execute(
                            "UPDATE pncp_itens_cache SET numero_controle_pncp=? "
                            "WHERE chave=? AND "
                            "TRIM(COALESCE(numero_controle_pncp,''))=''",
                            (numero_ctx, chave))
                        conn_b.commit()
                    finally:
                        conn_b.close()
                except Exception as e:
                    logger.warning("Backfill numero_controle_pncp falhou (%s): %s",
                                   chave, e)
            if imutavel and not suspeita and cache["itens"] != "[]":
                # Imutável (ata/contrato/edital encerrado) NUNCA revalida —
                # e lista vazia não é imutável (pode ser falha transitória).
                # Suspeita de truncagem (T2.5.2) também não é imutável.
                if contador:
                    contador.registrar(economizou=True, imutavel=True)
                try:
                    return json.loads(cache["itens"])
                except (TypeError, ValueError):
                    pass
            if not imutavel and not suspeita:
                # Edital aberto: revalida se o cache passou do TTL.
                # `coletado_em` vem do SQLite em UTC (CURRENT_TIMESTAMP) —
                # comparar com datetime.utcnow(), não com a hora local.
                try:
                    coletado = datetime.fromisoformat(str(cache["coletado_em"]))
                    fresco = (datetime.utcnow() - coletado) < timedelta(
                        hours=TTL_ITENS_ABERTO_HORAS)
                except (ValueError, TypeError):
                    fresco = False
                if fresco and cache["itens"] != "[]":
                    if contador:
                        contador.registrar(economizou=True, imutavel=False)
                    try:
                        return json.loads(cache["itens"])
                    except (TypeError, ValueError):
                        pass
                # Cache vazio ou velho: cai para a rede abaixo.
            # Imutável com itens "[]" gravado: cai para a rede (não confia).
            # Suspeita: cai para a rede (T2.5.2).

        # 05/12/2026 (item 9 dos riscos): a falha de rede sobe como
        # FalhaLeituraPNCP em vez de virar [] — a varredura dos Cruzamentos
        # (que pede `levantar=True`) separa "não li" de "não tem"; os outros
        # chamadores seguem recebendo [] pelo `listar_itens`. Falha não vai
        # para o cache; a requisição continua contada como antes.
        try:
            itens, truncado = cliente._listar_itens_http_com_flag(
                cnpj, ano, seq, levantar=True)
        except FalhaLeituraPNCP:
            if contador:
                contador.registrar_rede(imutavel=imutavel, n_itens=0, no_teto=False)
            raise
        if contador:
            # T2.5.3: alimenta o canário de completude — a lista no teto do
            # tamanho pedido é a assinatura de truncamento.
            contador.registrar_rede(
                imutavel=imutavel, n_itens=len(itens),
                no_teto=(len(itens) == ITENS_PAGE_SIZE))
        if itens:
            _gravar_cache_itens(
                db, chave, itens,
                encerramento=encerramento,
                numero_controle=((contexto or {}).get(
                    "numero_controle_pncp") or ""),
                # 1 quando a lista veio exatamente no tamanho pedido — pode
                # ser truncamento (T2.5.2). 0 quando menor (lista completa).
                suspeita_truncagem=1 if truncado or (
                    len(itens) == ITENS_PAGE_SIZE) else 0)
        return itens

    return _prover


def _cliente_com_cache(db, contador: _ContadorCacheItens | None = None):
    """PNCPClient com o provider de cache de itens (T2.1).

    `contador` é o objeto de contexto da rodada (V2) — varrer cria um e o
    injeta; sem ele, o cliente funciona sem medir.
    """
    from pncp_api import PNCPClient        # type: ignore
    cliente = PNCPClient()
    cliente._itens_provider = _provedor_itens(db, cliente, contador)
    return cliente


#: Flag padrão da recoleta de truncadas (T2.5.2). Vem de app_meta
#: (`pncp_recoleta_truncados_ativa` = "1") ou da variável de ambiente — a
#: rotina é um reparo de uma vez só e fica desligada até ser pedida.
RECOLETA_TRUNCADOS_ATIVA = False


def marcar_suspeitas_no_teto(db, teto: int) -> int:
    """Marca (R6, nunca DELETE) as linhas do cache com EXATAMENTE `teto`
    itens como suspeitas de truncagem. Idempotente: linha já marcada não é
    re-marcada (WHERE suspeita_truncagem = 0). Devolve quantas marcou.

    FIX T2.5.2: a implementação original só marca o que o provider baixa
    DAQUI PRA FRENTE — as linhas que JÁ estavam no cache (as 403 do teto
    antigo de 100, no banco real) ficaram de fora. Esta função é o reparo
    do passado: o script `recoletar_truncados.py` a chama via
    `--marcar-teto <N>` antes de recoletar.
    """
    conn = db.get_connection()
    try:
        # ALTERADO em 10/11/2026: a contagem era `json_each` em SQL, que não
        # lê a coluna comprimida. Conta em Python, mesma regra: EXATAMENTE
        # `teto` itens, só linha ainda não marcada.
        alvo = []
        for rid, valor in conn.execute(
                "SELECT rowid, itens FROM pncp_itens_cache "
                "WHERE COALESCE(suspeita_truncagem, 0) = 0"):
            try:
                lista = json.loads(desempacotar_itens(valor) or "null")
            except (TypeError, ValueError):
                continue
            if isinstance(lista, list) and len(lista) == int(teto):
                alvo.append((rid,))
        if alvo:
            conn.executemany(
                "UPDATE pncp_itens_cache SET suspeita_truncagem = 1 WHERE rowid = ?", alvo)
        conn.commit()
        return len(alvo)
    finally:
        conn.close()


def _recoleta_ativa(db) -> bool:
    """A recoleta está ligada? app_meta manda; envvar é o fallback."""
    try:
        meta = str(db.get_meta("pncp_recoleta_truncados_ativa", "") or "")
    except Exception:
        meta = ""
    if meta.strip():
        return meta.strip() in ("1", "true", "True", "sim")
    return bool(os.environ.get("RECOLETA_TRUNCADOS_ATIVA"))


#: Kill-switch do matcher da §2.5 (T4.2, 08/09/2026). A régua nova
#  (`matcher_25.py`) muda o que é considerado achado em todo o sistema — tem
#  de poder voltar atrás em um minuto, sem deploy. Padrão: app_meta manda
#  (`pncp_matcher_25` = "1" liga); ausente/vazio = DESLIGADO (comportamento
#  atual, byte a byte). Nasce desligado até o portão de ganho (T4.3) passar.
META_MATCHER_25 = "pncp_matcher_25"


def matcher_25_ativa(db) -> bool:
    """O matcher da §2.5 está ligado? Default DESLIGADO (kill-switch)."""
    try:
        v = str(db.get_meta(META_MATCHER_25, "") or "").strip()
    except Exception:
        return False
    if not v:
        return False
    return v in ("1", "true", "True", "sim", "SIM")


def _faixa_matcher_25(db, keyword: str, descricao: str) -> str:
    """Classifica (keyword × descricao) pela régua da §2.5, se ligada.

    Devolve 'nova' | 'relacionada' | ''. Vazio = não é caso da §2.5 (nem o
    estrito casou — o chamador decide). Import LOCAL para não criar ciclo:
    matcher_25 importa pncp_service no topo.
    """
    if not matcher_25_ativa(db):
        return ""
    if not descricao or not keyword:
        return ""
    try:
        from services.matcher_25 import preparar_mol, preparar_desc, classificar
        m = preparar_mol(keyword)
        d = preparar_desc("", descricao)
        r = classificar(m, d)
        if r in ("nova", "relacionada"):
            return r
    except Exception:
        logger.warning("matcher_25 falhou para %s", keyword, exc_info=True)
    return ""


def recoletar_itens_truncados(
    db,
    limite: int = 100,
    ativo: bool | None = None,
) -> dict:
    """Recoleta em lote as chaves marcadas `suspeita_truncagem` (T2.5.2).

    A correção do cliente (T2.5.1) não conserta o passado: as 403 listas
    truncadas com `encerramento_proposta` vazio seriam imutáveis para
    sempre. Esta rotina refaz o download COM paginação e regrava; a linha
    só é tratada como confiável depois disso.

    Por segurança (R7):
      · roda atrás de flag (`ativo=True` ou `_recoleta_ativa`); o default é
        NÃO recoletar;
      · `limite` configura o tamanho do lote (custo de API sob controle —
        403 de uma vez multiplicaria requisições e arriscaria 429/500);
      · aproveita a sessão com Retry/backoff do PNCPClient (nada de sessão
        nova); progresso lento e por lote;
      · cancelamento cooperativo: conferido ENTRE chaves (nunca no meio de
        uma requisição); o que já foi baixado fica gravado.

    `suspeita_truncagem` é MARCAÇÃO, nunca DELETE (R6): a linha antiga fica
    no banco e a auditoria do que foi invalidado é possível.

    Devolve {ok, marcadas, total, recoletadas, falhas, cancelado}. Nunca
    levanta. `marcadas` = quantas estavam marcadas no banco; `total` = o
    tamanho do lote processado (min(limite, marcadas)).
    """
    if not PNCP_DISPONIVEL:
        return {"ok": False, "erro": f"Cliente PNCP indisponível: {_IMPORT_ERRO}",
                "marcadas": 0, "total": 0, "recoletadas": 0, "falhas": 0,
                "cancelado": False}
    if ativo is None:
        ativo = _recoleta_ativa(db)
    if not ativo:
        return {"ok": False,
                "erro": "Recoleta desligada (flag RECOLETA_TRUNCADOS_ATIVA).",
                "marcadas": 0, "total": 0, "recoletadas": 0, "falhas": 0,
                "cancelado": False}
    limite = max(1, int(limite or 100))

    # O lote: só as marcadas (a auditoria fica no banco — R6).
    try:
        conn = db.get_connection()
        try:
            marcadas = conn.execute(
                "SELECT COUNT(*) FROM pncp_itens_cache "
                "WHERE suspeita_truncagem = 1").fetchone()[0]
            linhas = conn.execute(
                "SELECT chave, encerramento_proposta FROM pncp_itens_cache "
                "WHERE suspeita_truncagem = 1 ORDER BY coletado_em LIMIT ?",
                (limite,)).fetchall()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Recoleta: não conseguiu listar marcadas: %s", e)
        return {"ok": False, "erro": str(e), "marcadas": 0, "total": 0,
                "recoletadas": 0, "falhas": 0, "cancelado": False}

    total = len(linhas)
    if not total:
        return {"ok": True, "marcadas": marcadas, "total": 0,
                "recoletadas": 0, "falhas": 0, "cancelado": False}

    recoletadas = 0
    falhas = 0
    with PNCPClient() as cliente:
        for i, (chave, encerramento) in enumerate(linhas, start=1):
            cnpj, ano, seq = _partes_chave(chave)
            if not cnpj or not ano or not seq:
                logger.warning("Recoleta: chave malformada %s", chave)
                continue
            try:
                # `levantar=True` (05/12/2026): sem ele, a falha de rede
                # voltava [] e era gravada por cima da lista (tirando a marca
                # de suspeita) e contada como recoletada.
                itens, truncado = cliente._listar_itens_http_com_flag(
                    cnpj, ano, seq, levantar=True)
                if truncado:
                    logger.warning(
                        "Recoleta: %s AINDA truncada no teto (%s itens).",
                        chave, len(itens))
                _gravar_cache_itens(
                    db, chave, itens,
                    encerramento=str(encerramento or ""),
                    suspeita_truncagem=1 if truncado else 0)
                recoletadas += 1
            except Exception as e:
                logger.warning("Recoleta: %s falhou: %s", chave, e)
                falhas += 1
    return {"ok": True, "marcadas": marcadas, "total": total,
            "recoletadas": recoletadas, "falhas": falhas, "cancelado": False}


def _partes_chave(chave: str) -> tuple[str, str, str]:
    """'0145...-2026-52' → (cnpj, ano, seq). Sempre 3 partes; senão vazio."""
    partes = str(chave or "").split("-")
    if len(partes) == 3:
        return partes[0], partes[1], partes[2]
    return "", "", ""

#: Quanto tempo o estado fica em cache sem nova verificação (30 min). O canário
#: é um alarme de CONTRATO, não um monitor de disponibilidade — a varredura
#: diária já confere; a tela só precisa de algo recente, não contínuo.
CANARIO_CACHE_MINUTOS = 30


# ── Canário de completude (T2.5.3) ───────────────────────────────────────────
#
# O canário da §2.7 prova que a BUSCA devolve resultado; NÃO prova que a
# LISTA DE ITENS está completa. São dois contratos diferentes — e o não
# vigiado é o que quebrou (teto de 100, §2.10). Este vigia o segundo:
#
#   Por RODADA: se mais de 5% das listas de itens baixadas da REDE vierem
#   com tamanho exatamente igual ao `tamanhoPagina` pedido, é a assinatura
#   estatística do truncamento (distribuição natural não tem teto exato) —
#   `logger.error` explícito + estado gravado em app_meta + badge na tela.
#   Uma lista isolada no teto pode ser legítima; a RODADA inteira decide.
#
#   Falha transitória NÃO fica cacheada (mesma lição do bug B5): o estado
#   só é gravado com `ok=True` ou com a falha real; nada de "falhou" preso
#   por 30 minutos bloqueando as varreduras.
META_COMPLETUDE = "pncp_completude_estado"
COMPLETUDE_LIMITE_FRACAO = 0.05   # 5% das listas no teto = alerta (T2.5.3)


def verificar_completude_itens(db, contador: _ContadorCacheItens) -> dict:
    """Canário de completude (T2.5.3) — roda no fim de cada varredura.

    Avalia as listas baixadas da REDE na rodada (as do cache não contam: já
    vieram de outra rodada). Grava em app_meta (ao lado de `canario_estado`)
    e devolve o estado; `ok=False` quando mais de 5% vieram no teto.
    """
    estado = {
        "ok": True, "verificada_em": datetime.now().isoformat(timespec="seconds"),
        "listas": contador.listas_rede,
        "no_teto": contador.listas_rede_no_teto,
        "fracao_no_teto": 0.0, "erro": "",
    }
    if contador.listas_rede:
        fracao = contador.listas_rede_no_teto / contador.listas_rede
        estado["fracao_no_teto"] = round(fracao, 4)
        if fracao > COMPLETUDE_LIMITE_FRACAO:
            estado["ok"] = False
            estado["erro"] = (
                f"{contador.listas_rede_no_teto}/{contador.listas_rede} "
                f"listas no teto ({fracao:.1%}) — assinatura de truncamento "
                f"(T2.5.3).")
            logger.error("CANÁRIO DE COMPLETUDE FALHOU: %s", estado["erro"])
    try:
        db.set_meta(META_COMPLETUDE, json.dumps(estado, ensure_ascii=False))
    except Exception as e:
        logger.warning("Estado de completude não gravado em app_meta: %s", e)
    return estado


def completude_estado(db) -> dict:
    """Estado do canário de completude gravado em app_meta — leitura pura.

    Mesmo padrão de `canario_estado`: o endpoint de status é LEITURA e nunca
    dispara chamada de rede; só `varrer()` atualiza (via
    `verificar_completude_itens`).
    """
    try:
        linha = db.get_meta(META_COMPLETUDE, "")
    except Exception:
        return {}
    if not linha:
        return {}
    try:
        return json.loads(linha)
    except (TypeError, ValueError):
        return {}


def _canario_cached(db) -> dict:
    """Estado do canário em app_meta, se ainda recente.

    Só `ok=True` fica em cache pelo TTL cheio (B5): uma falha transitória
    (timeout, 502) não pode travar as varreduras por 30 minutos — na falha, a
    próxima chamada revalida. O custo é baixo: `verificar_saude_busca` roda
    uma vez por varredura, não num laço.
    """
    try:
        linha = db.get_meta(META_CANARIO, "")
    except Exception:
        return {}
    if not linha:
        return {}
    try:
        estado = json.loads(linha)
    except (TypeError, ValueError):
        return {}
    try:
        verificada = datetime.fromisoformat(str(estado.get("verificada_em") or ""))
    except ValueError:
        return {}
    if datetime.now() - verificada > timedelta(minutes=CANARIO_CACHE_MINUTOS):
        return {}
    if not estado.get("ok"):
        return {}
    return estado


def canario_estado(db) -> dict:
    """Estado do canário gravado em app_meta — leitura pura, SEM revalidar.

    É o que o endpoint de polling de status usa: status é LEITURA e nunca
    dispara chamada de rede. Só `varrer()` atualiza o canário (via
    `verificar_saude_busca`).
    """
    try:
        linha = db.get_meta(META_CANARIO, "")
    except Exception:
        return {}
    if not linha:
        return {}
    try:
        return json.loads(linha)
    except (TypeError, ValueError):
        return {}


def verificar_saude_busca(db, sem_cache: bool = False) -> dict:
    """Canário do contrato da /api/search/ — para o início de cada varredura.

    Devolve o estado e o grava em app_meta. Falhou → `logger.error` explícito
    com o payload truncado (a estrutura mudou e o cliente inteiro vai ler o
    campo errado). O chamador (varrer) NÃO deve prosseguir quando `ok=False`.

    `sem_cache=True` (FURO 1, 02/09/2026): IGNORA o cache de 30 min
    (CANARIO_CACHE_MINUTOS, correção do B5) e consulta a API de verdade. O
    cache serve para rodada CURTA (uma varredura diária confere no início);
    numa rodada LONGA (reconstrução da prospecção, horas) o ok=True guardado
    cegaria a operação inteira contra um host que caiu no meio — por isso a
    rodada longa re-verifica PERIODICAMENTE com `sem_cache=True`.
    """
    if not sem_cache:
        cache = _canario_cached(db)
        if cache:
            return cache

    if not PNCP_DISPONIVEL:
        return {"ok": False, "erro": "Cliente PNCP indisponível.",
                "verificada_em": datetime.now().isoformat(timespec="seconds")}

    try:
        with PNCPClient() as client:
            estado = client.verificar_saude_busca()
    except Exception as e:
        estado = {"ok": False, "erro": str(e),
                  "verificada_em": datetime.now().isoformat(timespec="seconds")}

    if not estado.get("ok"):
        logger.error(
            "CANÁRIO DO CONTRATO PNCP FALHOU: %s | total=%s | campos ausentes=%s | payload=%s",
            estado.get("erro", ""), estado.get("total", 0),
            estado.get("campos_ausentes", []), estado.get("payload_truncado", "")[:300])
    try:
        db.set_meta(META_CANARIO, json.dumps(estado, ensure_ascii=False))
    except Exception as e:
        logger.warning("Estado do canário não gravado em app_meta: %s", e)
    return estado


def _filtrar_por_vinculo(db, brutos: list[dict], cnpj_proprio: str,
                         uf_alvo: str) -> list[dict]:
    """Do que veio por VÍNCULO, fica só o que o humano de fato aprovou.

    Duas regras, nesta ordem:

    1. **O par (órgão, unidade).** Um vínculo de unidade não vale pelo código
       solto: `240001` é a SECRETARIA DA SAUDE dentro do ESTADO DO CEARÁ e é a
       1ª Comissão Demarcadora de Limites do Pará no cadastro federal (medido em
       10/09/2026 — B1 de docs/PLANO_VINCULO_ORGAO_V2.md). A consulta é feita
       pelo CNPJ âncora, que traz o órgão inteiro — 252 unidades no caso do
       Ceará, incluindo Polícia Militar e Bombeiros —, e é AQUI que o recorte
       fino acontece.

    2. **A UF.** Vínculo não cruza UF, nem aprovado à mão.

    O CNPJ PRÓPRIO do alvo é poupado — ele não é vínculo, é o comportamento
    histórico — **com uma exceção medida em 10/09/2026**: quando a raiz dele é
    uma das que publicam no país inteiro. A EBSERH usa UM CNPJ em 25 UFs e cada
    hospital compra separado (regra do Luiz). Auditoria do acervo naquele dia:
    298 achados (4% do total) vinham de UF diferente da do contrato, TODOS de
    3 alvos das raízes 15126437 (EBSERH) e 00394544 (Ministério da Saúde) — e
    não eram inofensivos: 106 apareciam como CONCORRENTE ("você perdeu"), 41
    como NOSSO e 9 como proposta ABERTA ("dá para disputar"), todos com base em
    licitação de outro estado.
    """
    proprio = _so_digitos(cnpj_proprio)
    try:
        from services.orgao_vinculos import filtro_de_identidades
        aceito = filtro_de_identidades(db, proprio)
    except Exception as e:
        logger.warning("Filtro de vínculos indisponível (%s); só o CNPJ próprio passa.", e)
        aceito = {"cnpjs": set(), "pares": set()}

    uf_alvo = _norm(uf_alvo)
    saida, fora_uf, fora_identidade = [], 0, 0
    try:
        from services.orgao_vinculos import RAIZES_GENERICAS
        proprio_e_nacional = proprio[:8] in RAIZES_GENERICAS
    except Exception:
        proprio_e_nacional = False

    for b in brutos:
        cnpj_pub = _so_digitos(b.get("orgao_cnpj"))
        if cnpj_pub == proprio and not proprio_e_nacional:
            saida.append(b)
            continue
        if cnpj_pub == proprio:
            # Raiz que publica no país inteiro: o CNPJ próprio também precisa
            # respeitar a UF, senão o alvo do DF recebe a compra do hospital
            # de Minas.
            #
            # UF VAZIA não é "outra UF" — é desconhecida, e desconhecido não
            # veta. Mesma disciplina do veto de esfera; sem isto, registro sem
            # o campo preenchido sumiria em silêncio, que é o defeito que esta
            # varredura toda existe para não repetir.
            uf_reg = _norm(b.get("uf"))
            if not uf_alvo or not uf_reg or uf_reg == uf_alvo:
                saida.append(b)
            else:
                fora_uf += 1
            continue
        unidade = str(b.get("unidade_codigo") or "").strip()
        if cnpj_pub not in aceito["cnpjs"] and (cnpj_pub, unidade) not in aceito["pares"]:
            fora_identidade += 1
            continue
        uf_reg = _norm(b.get("uf"))
        if uf_alvo and uf_reg and uf_reg != uf_alvo:
            fora_uf += 1
            continue
        saida.append(b)
    if fora_identidade or fora_uf:
        logger.info("Alvo %s (%s): descartados %s registro(s) fora das identidades "
                    "aprovadas e %s de outra UF.", proprio, uf_alvo,
                    fora_identidade, fora_uf)
    return saida


def _termos_do_alvo(db, cnpj: str) -> list[str]:
    """CNPJ do alvo + as identidades que o humano aprovou para ele.

    Degrada para o CNPJ sozinho (comportamento antigo) se o módulo de vínculos
    não estiver disponível — a varredura nunca pode parar por causa disso.
    """
    try:
        from services.orgao_vinculos import termos_de_busca
        termos = termos_de_busca(db, cnpj)
    except Exception as e:
        logger.warning("Vínculos de órgão indisponíveis (%s); usando só o CNPJ do alvo.", e)
        termos = []
    return termos or [_so_digitos(cnpj)]


def _linha_cruzamento(alvo: dict, reg: dict, item: dict,
                      tokens: tuple[str, ...] | None = None,
                      raizes: tuple[str, ...] | None = None) -> dict:
    """Junta um alvo nosso com UM ITEM de uma contratação achada no PNCP.

    A granularidade é o item, não a licitação: no mesmo edital, cada dosagem
    pode ter ido para um fornecedor diferente.

    T2.6.0b: devolve também `numero_controle_pncp` (do `reg`, que veio do
    item da busca) — a ponte para o cache de itens, que o `_persistir` grava.
    """
    fornecedor = str(item.get("fornecedor") or "").strip()
    # Registro solto ("sem itens legíveis" de `_detalhar_itens`): grava com
    # STATUS_SEM_ITENS, que a tela separa de achado real.
    sem_itens = bool(item.get("sem_itens"))
    publicacao = _data_iso(reg.get("Data Publicação"))
    apres = analisar_apresentacao(item.get("descricao"))
    referencia = str(alvo.get("data_referencia") or "")[:10]
    # Só conta como "contrato novo" o que foi publicado depois do nosso marco.
    # Sem marco (nenhum contrato nosso nesse par), todo achado é mercado atual.
    posterior = 1 if (not referencia or (publicacao and publicacao > referencia)) else 0
    linha = {
        "data_referencia": referencia,
        "vigencia_nossa": str(alvo.get("vigencia_max") or "")[:10],
        "posterior": posterior,
        "cnpj_orgao": _so_digitos(alvo.get("cnpj_orgao")),
        "principio_ativo": _norm(alvo.get("principio_ativo")),
        "orgao_contrato": str(alvo.get("orgao") or ""),
        "uf_cliente": _norm(alvo.get("uf_cliente")),
        "contratos_nossos": str(alvo.get("contratos") or ""),
        "numero_controle": str(reg.get("Nº Controle PNCP") or ""),
        "tipo": str(reg.get("Tipo") or ""),
        "numero_controle_pncp": str(reg.get("numero_controle_pncp")
                                    or reg.get("Nº Controle PNCP") or ""),
        "modalidade": str(reg.get("Modalidade") or ""),
        "orgao_pncp": str(reg.get("Órgão") or ""),
        "unidade": str(reg.get("Unidade") or ""),
        "uasg": _so_digitos(reg.get("UASG")),
        "uf_pncp": str(reg.get("UF") or ""),
        "municipio": str(reg.get("Município") or ""),
        "objeto": str(reg.get("Objeto") or "")[:1000],
        "descricao_item": str(item.get("descricao") or "")[:1000],
        # T4.2: faixa do matcher ('atual' | 'nova' | 'relacionada'). Vazio
        # para registros soltos (sem_itens) e caminhos antigos.
        "faixa": str(item.get("_faixa") or ""),
        "numero_item": str(item.get("numero_item") or ""),
        "dose_mg": float(apres.dose_mg) if apres.dose_mg is not None else None,
        "forma": apres.forma,
        "prolongada": 1 if apres.prolongada else 0,
        "fornecedor": fornecedor,
        "cnpj_fornecedor": _formatar_cnpj(item.get("cnpj_fornecedor")),
        "abertura_proposta": item.get("abertura_proposta") or "",
        "encerramento_proposta": item.get("encerramento_proposta") or "",
        # 09/11/2026: situação do item no PNCP, gravada para a tela e para
        # o backfill (scripts/backfill_situacao_item.py).
        "situacao_item": str(item.get("situacao_item") or "")[:60],
        # Proposta ainda aberta vence a classificação por fornecedor: mesmo que
        # alguém já tenha vencido outro lote, aqui ainda dá para disputar.
        # Sem itens legíveis não há o que classificar — é SEM_ITENS, não um
        # achado com vencedor desconhecido.
        # 09/11/2026: a decisão saiu para `status_do_item` (ganhou SEM_VENCEDOR).
        "status": (STATUS_SEM_ITENS if sem_itens
                   else status_do_item(item.get("encerramento_proposta"), fornecedor,
                                       item.get("cnpj_fornecedor"),
                                       item.get("situacao_item"), tokens, raizes)),
        "qtd_solicitada": float(item.get("quantidade") or 0),
        "qtd_homologada": float(item.get("qtd_homologada") or 0),
        "preco_unitario": float(item.get("preco_estimado") or 0),
        "preco_homologado": float(item.get("preco_homologado") or 0),
        "valor_homologado": float(item.get("valor_homologado") or 0),
        "valor_estimado": float(reg.get("Valor Estimado (R$)") or 0),
        "contratacao_origem": str(item.get("contratacao_origem") or ""),
        "situacao": str(reg.get("Situação") or ""),
        "data_publicacao": publicacao,
        "fim_vigencia": _data_iso(reg.get("Fim Vigência")),
        "link": str(reg.get("Link PNCP") or ""),
    }
    # 05/12/2026 (item 9): a marca segue até o `_persistir`, que mantém o
    # vencedor já gravado em vez do vazio desta linha.
    if item.get("vencedor_nao_lido"):
        linha["vencedor_nao_lido"] = 1
    return linha


#: Rota do portal por tipo de documento da API.
_ROTA_PORTAL = {"ata": "atas", "contrato": "contratos", "edital": "editais"}


def _link_portal(bruto: dict) -> str:
    """URL da página oficial do achado no portal do PNCP.

    Não dá para confiar no `item_url` que a API devolve: ele vem como
    `/app/compras/{cnpj}/{ano}/{seq}`, rota que o portal **não** tem — abre
    404. As rotas reais são /app/editais, /app/atas e /app/contratos, e é isso
    que montamos a partir dos componentes.
    """
    cnpj = _so_digitos(bruto.get("orgao_cnpj"))
    ano = str(bruto.get("ano") or "").strip()
    seq = str(bruto.get("numero_sequencial") or "").strip()
    if not (cnpj and ano and seq):
        return ""
    tipo = str(bruto.get("_tipo_documento") or "").lower()
    return f"https://pncp.gov.br/app/{_ROTA_PORTAL.get(tipo, 'editais')}/{cnpj}/{ano}/{seq}"


#: "08761140000194-1-000229/2026" → cnpj, sequencial, ano.
_RE_CONTROLE = re.compile(r"^(\d{14})-\d+-(\d+)/(\d{4})")


def link_por_controle(numero_controle: str, tipo: str) -> str:
    """Monta a URL do portal a partir do nº de controle PNCP.

    É a fonte mais confiável: o número de controle já carrega CNPJ, sequencial
    e ano. O sequencial vem com zeros à esquerda ('000229') e a URL usa o
    número puro ('229').
    """
    m = _RE_CONTROLE.match(str(numero_controle or "").strip())
    if not m:
        return ""
    cnpj, seq, ano = m.group(1), m.group(2).lstrip("0") or "0", m.group(3)
    rota = {"ata": "atas", "contrato": "contratos", "empenho": "contratos"}.get(
        _norm(tipo).lower(), "editais")
    return f"https://pncp.gov.br/app/{rota}/{cnpj}/{ano}/{seq}"


def corrigir_links(db) -> int:
    """Reconstrói os links que não apontam para uma rota válida do portal.

    Havia dois formatos errados gravados: `pncp.gov.br/compras/...` (rota que
    não existe — o portal usa /app/editais) e links sem o prefixo /app/.
    Reconstruir a partir do nº de controle resolve os dois de uma vez.

    Idempotente e barato: só toca nas linhas fora do padrão.
    """
    conn = db.get_connection()
    try:
        df = pd.read_sql_query("""
            SELECT id, numero_controle, tipo, COALESCE(link,'') AS link
            FROM pncp_cruzamentos
            WHERE numero_controle <> ''
              AND link NOT LIKE 'https://pncp.gov.br/app/editais/%'
              AND link NOT LIKE 'https://pncp.gov.br/app/atas/%'
              AND link NOT LIKE 'https://pncp.gov.br/app/contratos/%'
        """, conn)
        if df.empty:
            return 0

        novos = [(link_por_controle(nc, t), int(i))
                 for i, nc, t in zip(df["id"], df["numero_controle"], df["tipo"])]
        novos = [(l, i) for l, i in novos if l]
        if not novos:
            return 0

        cur = conn.cursor()
        cur.executemany("UPDATE pncp_cruzamentos SET link=? WHERE id=?", novos)
        conn.commit()
        return len(novos)
    except Exception as e:
        logger.warning("Não foi possível corrigir os links do PNCP: %s", e)
        return 0
    finally:
        conn.close()


def _formatar_cnpj(v) -> str:
    d = _so_digitos(v)
    return format_cnpj(d) if (PNCP_DISPONIVEL and len(d) == 14) else str(v or "")


def _data_iso(v) -> str:
    try:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return ""
        ts = pd.to_datetime(v, errors="coerce")
        return "" if pd.isna(ts) else ts.strftime("%Y-%m-%d")
    except Exception:
        return ""


def varrer(
    db,
    alvos: pd.DataFrame,
    dias: int = 365,
    categorias: tuple[str, ...] = ("Edital", "Ata", "Contrato", "Empenho"),
    incluir_vencedor: bool = True,
    precisao: str = "amplo",
    progresso=None,
    cancelado=None,
    somente_adicao: bool = False,
) -> dict:
    """Consulta o PNCP para cada alvo e grava os achados em `pncp_cruzamentos`.

    Um alvo por vez (não em lote): a busca do PNCP é *fuzzy* e o pós-filtro por
    CNPJ do `OrgIdentifier` só funciona quando sabemos qual órgão pedimos.

    `incluir_vencedor` custa 1-2 requisições por resultado, mas é justamente o
    fornecedor que responde a pergunta "quem está atuando no meu cliente".

    A conferência item a item é SEMPRE feita: `_detalhar_itens` abre a lista
    de produtos de cada resultado e exige o princípio ativo na descrição nos
    dois modos (a busca indexa os itens, então um edital de objeto genérico —
    "aquisição emergencial de medicamentos" — só é confirmado olhando a
    lista). O que `precisao` decide é só o destino da contratação cuja lista
    de itens veio VAZIA (o PNCP respondeu, sem itens):

        'amplo'  mantém a contratação como registro solto, com
                 STATUS_SEM_ITENS — a tela o separa de achado real.
        'itens'  descarta a contratação (return pos, []).

    CORRIGIDO em 05/12/2026 (item 9 dos riscos): a lista que NÃO PÔDE ser
    lida (rede, 5xx, 403, 429...) não cai em nenhum dos dois — antes caía, e
    as linhas já gravadas da compra eram apagadas. Agora a compra vai para
    `nao_lidas`, as linhas dela ficam como estão, o par não ganha sentinela
    SEM_REGISTRO e o par entra em `incompletos` (a tela avisa). Vencedor não lido
    mantém o já gravado (`_persistir`).

    `somente_adicao` (revarredura em massa da Onda 2.6): a varredura só
    ACRESCENTA — o DELETE por par e a sentinela SEM_REGISTRO ficam
    desligados (o zero espúrio de um par isolado não pode custar achado
    conferido). A expiração do caduco continua no fluxo diário normal, onde
    o zero se autocorrige no dia seguinte.
    """
    if not PNCP_DISPONIVEL:
        return {"ok": False, "erro": f"Cliente PNCP indisponível: {_IMPORT_ERRO}",
                "alvos": 0, "achados": 0, "concorrentes": 0}

    # Canário de contrato (T1.2): se a /api/search/ mudou de estrutura, a
    # varredura NÃO devolve "0 achados" em silêncio — falha ruidoso, com o
    # estado gravado em app_meta para a tela sinalizar.
    saude = verificar_saude_busca(db)
    if not saude.get("ok"):
        return {"ok": False, "erro": f"Canário do contrato PNCP falhou: {saude.get('erro', '')}",
                "alvos": 0, "achados": 0, "concorrentes": 0, "canario": saude}

    if alvos is None or alvos.empty:
        return {"ok": True, "alvos": 0, "achados": 0, "concorrentes": 0, "linhas": []}

    hoje = date.today()
    inicio = (hoje - timedelta(days=int(dias))).isoformat()

    tipos = SearchConfig.tipos_para_categorias(categorias)
    modo = MatchMode.ITENS if str(precisao).lower() == "itens" else MatchMode.AMPLO
    nossos = tokens_nossos(db)   # lido uma vez, não por linha
    nossas_raizes = raizes_nossas(db)
    linhas: list[dict] = []
    alvos_sem_registro: list[dict] = []
    # {(cnpj, princípio): {numero_controle}} — compras cuja lista de itens o
    # PNCP não deixou ler nesta rodada (05/12/2026, item 9).
    nao_lidas: dict[tuple, set] = {}
    erros: list[str] = []
    # Pares lidos só em parte (05/12/2026): não é erro de busca — o que não
    # respondeu ficou como estava. Lista inteira, sem corte: a tela conta.
    incompletos: list[str] = []
    total = len(alvos)
    # Cancelamento cooperativo: conferido entre alvos, nunca no meio de uma
    # requisição. O que já foi achado é gravado normalmente ao final.
    parar = cancelado if callable(cancelado) else (lambda: False)
    interrompido = False

    # Contador do cache de itens POR EXECUÇÃO (V2) — injetado no provider.
    contador_cache = _ContadorCacheItens()
    with _cliente_com_cache(db, contador_cache) as client:
        for i, (_, alvo) in enumerate(alvos.iterrows(), start=1):
            if parar():
                interrompido = True
                if progresso:
                    progresso(f"Cancelado em {i - 1}/{total}", i - 1, total)
                break
            cnpj = _so_digitos(alvo.get("cnpj_orgao"))
            pa = _norm(alvo.get("principio_ativo"))
            if not cnpj or not pa:
                continue

            if progresso:
                progresso(f"{pa} — {str(alvo.get('orgao') or '')[:40]}", i, total)

            if int(alvo.get("data_suspeita") or 0):
                # A planilha de origem trouxe vigência anterior à assinatura
                # (perde a virada do ano). O marco já caiu para a data do
                # contrato; aqui fica o rastro de QUAIS alvos estão nessa
                # situação, para dar para consertar a planilha.
                logger.warning(
                    "DATA IMPOSSÍVEL NA ORIGEM: %s / %s — vigência (%s) anterior à "
                    "assinatura. Marco remendado para %s. Conferir a planilha.",
                    str(alvo.get("orgao") or "")[:40], pa,
                    str(alvo.get("vigencia_max") or ""), str(alvo.get("data_referencia") or ""))

            # Um alvo não tem UMA identidade: tem a lista de identidades que um
            # humano aprovou para ele. Quem compra de nós não é quem publica no
            # PNCP — a SESA-CE fatura como 07954571000104 e publica como
            # unidade 240001 do ESTADO DO CEARÁ (07954480000179), e o pós-filtro
            # `OrgIdentifier.matches` comparava só os dois CNPJs e descartava
            # tudo. Ver services/orgao_vinculos.py e docs/historico/MEDICAO_VINCULO_ORGAO.md.
            #
            # O filtro estrito NÃO foi afrouxado: cada identidade continua sendo
            # comparada por igualdade exata. O que cresceu foi a lista.
            identificadores = []
            for termo in _termos_do_alvo(db, cnpj):
                cand = OrgIdentifier.parse(
                    format_cnpj(termo) if len(_so_digitos(termo)) == 14 else termo)
                ok, msg = cand.is_valid()
                if not ok:
                    erros.append(f"{termo}: {msg}")
                    continue
                identificadores.append(cand)
            if not identificadores:
                continue

            cfg = SearchConfig(
                keywords=[pa],
                identifiers=identificadores,
                date_start=inicio,
                date_end=hoje.isoformat(),
                tipos_documento=tipos,
                # O detalhamento por item é feito aqui, não pelo cliente: ele
                # guarda um único vencedor por licitação, e precisamos de todos.
                match_mode=MatchMode.AMPLO,
                categorias=tuple(categorias),
                incluir_vencedor=False,
                max_records=2_000,
                max_workers=6,
            )

            try:
                brutos = client.search(cfg)
                # TRAVA 3 (regra do Luiz, 09/09/2026): vínculo não cruza UF.
                # Filtra ANTES de detalhar os itens — `detalhes` é indexado pela
                # posição em `brutos`, então cortar depois desalinharia tudo.
                brutos = _filtrar_por_vinculo(db, brutos, cnpj,
                                              str(alvo.get("uf_cliente") or ""))
                # Uma entrada por contratação, com a lista de itens que casaram.
                detalhes = _detalhar_itens(
                    client, brutos, pa,
                    incluir_vencedor=bool(incluir_vencedor),
                    estrito=(modo is MatchMode.ITENS),
                    max_workers=6,
                    db=db,  # T4.2: kill-switch do matcher da §2.5
                )
            except Exception as e:
                logger.warning("Falha na busca PNCP (%s / %s): %s", cnpj, pa, e)
                erros.append(f"{pa} @ {cnpj}: {e}")
                continue

            achou = False
            compras_nao_lidas = vencedores_nao_lidos = 0
            for pos, bruto in enumerate(brutos):
                if pos in detalhes and detalhes[pos] is None:
                    # 05/12/2026 (item 9): lista de itens não lida. Não é "sem
                    # itens" nem "nada encontrado": as linhas já gravadas da
                    # compra ficam (`nao_lidas` → `_persistir`) e o par não
                    # ganha a sentinela SEM_REGISTRO.
                    controle = str(PNCPClient.parse_item(bruto).get("Nº Controle PNCP") or "")
                    if controle:
                        nao_lidas.setdefault((cnpj, pa), set()).add(controle)
                    compras_nao_lidas += 1
                    achou = True
                    continue
                itens_det = detalhes.get(pos)
                if not itens_det:
                    continue
                reg = PNCPClient.parse_item(bruto)
                # O link que a API devolve aponta para /compras/, rota que o
                # portal não tem (404). Reconstruímos a partir dos componentes.
                reg["Link PNCP"] = (
                    _link_portal(bruto)
                    or link_por_controle(reg.get("Nº Controle PNCP"), reg.get("Tipo"))
                    or reg.get("Link PNCP") or ""
                )
                for det in itens_det:
                    linhas.append(_linha_cruzamento(alvo.to_dict(), reg, det, nossos,
                                                    nossas_raizes))
                    achou = True
                    if incluir_vencedor and det.get("vencedor_nao_lido"):
                        vencedores_nao_lidos += 1

            if compras_nao_lidas or vencedores_nao_lidos:
                partes = []
                if compras_nao_lidas:
                    partes.append(f"itens de {compras_nao_lidas} compra(s)")
                if vencedores_nao_lidos:
                    partes.append(f"vencedor de {vencedores_nao_lidos} item(ns)")
                incompletos.append(f"{pa} @ {cnpj}: PNCP sem resposta para "
                                   f"{' e '.join(partes)} — mantido o que já estava gravado")

            if not achou:
                alvos_sem_registro.append({
                    "cnpj_orgao": cnpj, "principio_ativo": pa,
                    "orgao": alvo.get("orgao"), "uf_cliente": alvo.get("uf_cliente"),
                    "data_referencia": str(alvo.get("data_referencia") or "")[:10],
                    "vigencia_nossa": str(alvo.get("vigencia_max") or "")[:10],
                })

    # Regra da UASG canônica: mesma unidade = mesmo cliente, para sempre, ainda
    # que o órgão troque de CNPJ ou de nome. Entra sozinho, mas fica registrado
    # com origem='expansao_uasg' para que uma aprovação errada não se espalhe em
    # silêncio. Só UASG de 6 dígitos: '1' é São José do Rio Preto E Terra Roxa.
    try:
        from services.orgao_vinculos import expandir_por_uasg
        expansoes = expandir_por_uasg(db, linhas)
    except Exception as e:
        logger.warning("Expansão por UASG não executada: %s", e)
        expansoes = []

    persistencia = _persistir(db, linhas, alvos_sem_registro, dias=dias,
                              somente_adicao=somente_adicao, nao_lidas=nao_lidas)
    # O número de ACHADOS com concorrente e o número de LINHAS que pintam
    # VERMELHO na tela são coisas diferentes, e a tela dizia os dois lado a
    # lado sem avisar (relatado pelo Luiz em 11/09/2026: "diz que tem 294 com
    # concorrente, e nos KPIs diz que tem 3").
    #
    # A diferença tem três degraus, todos legítimos:
    #   1. ACHADO ≠ LINHA — um contrato (órgão × molécula) costuma render
    #      vários achados; medido no acervo, 592 achados viram 223 combinações.
    #   2. Achado ANTERIOR ao fim do nosso contrato é HISTÓRICO, não perda —
    #      no acervo, 1.899 dos 2.491 (76%) são desse tipo e nunca pintam.
    #   3. Na tela vale a APRESENTAÇÃO (dose/forma): sem casamento seguro o
    #      status cai para amarelo. No acervo isso leva 204 chaves agregadas
    #      vermelhas para 91 por apresentação.
    # Depois ainda entram o filtro de UF do usuário e os chips.
    #
    # Devolvendo o degrau 2 separado, a tela consegue dizer a verdade em vez
    # de dois números que não fecham.
    concorrentes = sum(1 for l in linhas if l["status"] == STATUS_CONCORRENTE)
    concorrentes_posteriores = sum(
        1 for l in linhas
        if l["status"] == STATUS_CONCORRENTE and int(l.get("posterior") or 0) == 1)
    alvos_com_concorrente = len({
        (l.get("cnpj_orgao"), l.get("principio_ativo")) for l in linhas
        if l["status"] == STATUS_CONCORRENTE and int(l.get("posterior") or 0) == 1})
    logger.info(
        "Varredura PNCP: %s requisições de itens, %s economizadas pelo cache (T2.1).",
        contador_cache.requisicoes, contador_cache.economizadas)

    # Canário de completude (T2.5.3): o de contrato (T1.2) prova que a BUSCA
    # devolve resultado; este prova que a LISTA DE ITENS não veio truncada.
    # Só roda quando houve lista baixada da rede — sem lista, não há o que
    # avaliar (e o estado anterior não é sobrescrito por "0 listas, ok").
    completude = {}
    if contador_cache.listas_rede:
        completude = verificar_completude_itens(db, contador_cache)

    return {
        "ok": True,
        "alvos": total,
        "achados": len(linhas),
        "gravados": persistencia["gravados"],
        "novidades": persistencia["novidades"],
        "concorrentes": concorrentes,
        # Só estes podem virar olho vermelho; o resto é histórico do órgão.
        "concorrentes_posteriores": concorrentes_posteriores,
        # Combinações órgão × molécula — a unidade que a TELA conta.
        "alvos_com_concorrente": alvos_com_concorrente,
        "nossos": sum(1 for l in linhas if l["status"] == STATUS_NOSSO),
        "sem_registro": len(alvos_sem_registro),
        "erros": erros[:20],
        "incompletos": incompletos,
        "cancelado": interrompido,
        # Métrica da T2.1: requisições de itens economizadas pelo cache.
        # `rede_imutaveis` (V3) conta só o que baixou da REDE para documento
        # imutável — o critério de aceite é zero na 2ª rodada.
        "itens_requisicoes": contador_cache.requisicoes,
        "itens_economizadas": contador_cache.economizadas,
        "itens_rede_imutaveis": contador_cache.rede_imutaveis,
        "completude": completude,
        # Vínculos que a regra da UASG canônica criou sozinha nesta rodada.
        # A tela precisa mostrar: entrar sozinho é a regra, entrar em silêncio não.
        "expansoes_uasg": expansoes,
    }


#: Campos do vencedor que a linha com `vencedor_nao_lido` mantém do que já
#: estava gravado, com o valor que vale quando a coluna está NULL
#: (05/12/2026, item 9 dos riscos).
_CAMPOS_VENCEDOR = (("fornecedor", "''"), ("cnpj_fornecedor", "''"),
                    ("qtd_homologada", "0"), ("preco_homologado", "0"),
                    ("valor_homologado", "0"), ("contratacao_origem", "''"))


def _manter_vencedor_gravado(db, cur, linhas: list[dict]) -> None:
    """Na linha cujo vencedor o PNCP não deixou ler (ou não foi pedido),
    devolve o vencedor que já estava gravado e refaz o status com ele e com
    o prazo e a situação do item, que acabaram de ser lidos. Sem linha
    gravada, a linha fica como veio.

    ADICIONADO em 05/12/2026 (item 9 dos riscos): antes o upsert gravava
    fornecedor vazio por cima do vencedor conferido. A linha é atualizada no
    lugar, para as contagens da varredura (feitas depois) baterem com o que
    foi gravado.
    """
    pendentes = [l for l in linhas if l.get("vencedor_nao_lido")]
    if not pendentes:
        return
    tokens, raizes = tokens_nossos(db), raizes_nossas(db)
    colunas = ", ".join(f"COALESCE({c},{vazio})" for c, vazio in _CAMPOS_VENCEDOR)
    for l in pendentes:
        cur.execute(
            f"SELECT {colunas} FROM pncp_cruzamentos WHERE cnpj_orgao=? "
            "AND principio_ativo=? AND numero_controle=? AND COALESCE(numero_item,'')=?",
            (l["cnpj_orgao"], l["principio_ativo"], l["numero_controle"],
             l["numero_item"]))
        gravado = cur.fetchone()
        if not gravado:
            continue
        l.update(zip((c for c, _ in _CAMPOS_VENCEDOR), gravado))
        l["status"] = status_do_item(l.get("encerramento_proposta"), l["fornecedor"],
                                     l["cnpj_fornecedor"], l.get("situacao_item"),
                                     tokens, raizes)


def _persistir(db, linhas: list[dict], sem_registro: list[dict],
               dias: int = 365, somente_adicao: bool = False,
               nao_lidas: dict[tuple, set] | None = None) -> dict:
    """Grava os achados preservando o histórico.

    T2.6.0b: cada linha de achado carrega `numero_controle_pncp` (a ponte
    para o cache de itens) — propagada de `_linha_cruzamento` → `varrer` →
    aqui, e gravada na linha nova/atualizada de `pncp_cruzamentos`. A coluna
    existe nos dois lados; era o chamador que nunca a preenchia.

    Antes isto apagava o alvo inteiro e reinseria, o que tornava impossível
    saber o que era novo — todo achado parecia recém-descoberto a cada
    varredura. Agora:

      · o que já existia é atualizado, mas `primeira_vez_em` é mantido;
      · o que sumiu do PNCP é removido — **só o que a varredura cobriu**:
        a busca olha a janela [hoje−`dias`, hoje] e uma linha com
        `data_publicacao` fora dela (ou sem data) não foi olhada, então "não
        voltou" não prova que caducou — ela é MANTIDA, e o par não ganha
        sentinela SEM_REGISTRO ao lado dela (02/09/2026, Onda 2.6). Apagá-la
        repetiria o defeito da truncagem com outra roupa: "não vi" (o dia
        366) vira "não existe" (lá era o item 101);
      · com `somente_adicao=True` (revarredura em massa da Onda 2.6) o
        DELETE por par fica DESLIGADO — a varredura só acrescenta. O canário
        cobre a API quebrada, mas não um zero espúrio num par isolado (HTTP
        200 com lista vazia por instabilidade é indistinguível de "não tem
        nada"); no fluxo diário isso se autocorrige no dia seguinte, numa
        revarredura única não há dia seguinte. A expiração continua no fluxo
        diário normal, onde é segura. A sentinela antiga ("","") só é
        apagada quando a rodada acha ao menos uma linha real para o par —
        um par varrido e vazio não pode regredir de "verificado, nada
        encontrado" para "nunca verificado";
      · o que aparece num alvo JÁ VARRIDO antes entra com `visto = 0` — é a
        novidade que o monitor reporta;
      · na primeira varredura de um alvo tudo entra com `visto = 1`, senão a
        linha de base viraria centenas de alertas falsos;
      · CORRIGIDO em 05/12/2026 (item 9 dos riscos): `nao_lidas`
        ({(cnpj, princípio): {numero_controle}}) são as compras cuja lista de
        itens o PNCP não deixou ler nesta rodada — as linhas delas ficam
        como estão, porque não voltar não prova nada; e a linha com
        `vencedor_nao_lido` mantém o vencedor já gravado
        (`_manter_vencedor_gravado`). Antes, a falha apagava as linhas da
        compra e gravava fornecedor vazio por cima do vencedor conferido.

    Devolve {gravados, novidades}.
    """
    if not linhas and not sem_registro:
        return {"gravados": 0, "novidades": 0}

    colunas = [
        "cnpj_orgao", "principio_ativo", "orgao_contrato", "uf_cliente",
        "contratos_nossos", "numero_controle", "tipo", "modalidade",
        "orgao_pncp", "unidade", "uasg", "uf_pncp", "municipio", "objeto",
        "descricao_item", "fornecedor", "cnpj_fornecedor", "status",
        "qtd_solicitada", "qtd_homologada", "preco_unitario",
        "preco_homologado", "valor_homologado", "valor_estimado",
        "situacao", "data_publicacao", "fim_vigencia", "link",
        "data_referencia", "vigencia_nossa", "posterior",
        "numero_item", "dose_mg", "forma", "prolongada", "contratacao_origem",
        "abertura_proposta", "encerramento_proposta",
        # T2.6.0b: a ponte para o cache de itens.
        "numero_controle_pncp",
        # T4.2: faixa do matcher da §2.5 ('atual' | 'nova' | 'relacionada').
        "faixa",
        # 09/11/2026: situação do item (SEM_VENCEDOR).
        "situacao_item",
    ]
    chave = ("cnpj_orgao", "principio_ativo", "numero_controle", "numero_item")
    colunas_ins = colunas + ["visto"]
    placeholders = ", ".join("?" * len(colunas_ins))
    # `primeira_vez_em` e `visto` ficam de fora do UPDATE de propósito: são a
    # memória de quando o achado surgiu e se já foi lido.
    #
    # A data é escrita explicitamente, e não deixada para o DEFAULT da coluna:
    # ela entrou por ALTER TABLE em bancos já existentes, onde não há default e
    # o valor ficaria NULL — foi assim que o filtro por período parou de achar.
    update_set = ", ".join(f"{c}=excluded.{c}" for c in colunas if c not in chave)
    sql = (
        f"INSERT INTO pncp_cruzamentos ({', '.join(colunas_ins)}, primeira_vez_em) "
        f"VALUES ({placeholders}, CURRENT_TIMESTAMP) "
        f"ON CONFLICT({', '.join(chave)}) DO UPDATE SET "
        f"{update_set}, data_varredura=CURRENT_TIMESTAMP"
    )

    alvos = {(l["cnpj_orgao"], l["principio_ativo"]) for l in linhas}
    alvos |= {(a["cnpj_orgao"], a["principio_ativo"]) for a in sem_registro}

    # A janela que a varredura EFETIVAMENTE cobriu (o `varrer` pede ao PNCP
    # exatamente [hoje-dias, hoje]). É ela que decide se a varredura atual tem
    # opinião sobre uma linha antiga do par.
    hoje = date.today()
    inicio = (hoje - timedelta(days=int(dias))).isoformat()
    fim = hoje.isoformat()

    conn = db.get_connection()
    try:
        cur = conn.cursor()

        # O que já conhecíamos de cada alvo, para separar novidade de repetição.
        # Guardamos também a `data_publicacao`: é ela que decide se a linha
        # pode sumir quando não volta (regra da janela, Onda 2.6).
        conhecidos: dict[tuple, dict[tuple, str]] = {}
        for cnpj, pa in alvos:
            cur.execute(
                "SELECT numero_controle, COALESCE(numero_item,''), "
                "       COALESCE(data_publicacao,'') "
                "FROM pncp_cruzamentos WHERE cnpj_orgao=? AND principio_ativo=?",
                (cnpj, pa),
            )
            conhecidos[(cnpj, pa)] = {(r[0], r[1]): r[2] for r in cur.fetchall()}

        _manter_vencedor_gravado(db, cur, linhas)

        atuais: dict[tuple, set] = {k: set() for k in alvos}
        for l in linhas:
            atuais[(l["cnpj_orgao"], l["principio_ativo"])].add(
                (l["numero_controle"], l["numero_item"]))
        for a in sem_registro:
            atuais[(a["cnpj_orgao"], a["principio_ativo"])].add(("", ""))

        # Some o que não veio mais na varredura — evita achado fantasma.
        # A regra (02/09/2026, Onda 2.6): "não veio" só apaga o que a janela
        # cobriu. A busca pede `dataInclusao` de `inicio` INCLUSIVE — uma
        # linha publicada em `inicio` ou antes já não é olhada na rodada
        # seguinte (saiu da janela), então ela é MANTIDA. Sem data também é
        # mantida — não dá para afirmar que foi olhada. A linha-sentinela
        # ("","") — marca "varrido e nada" da varredura ANTERIOR — segue a
        # regra própria logo abaixo.
        mantidos: dict[tuple, int] = {}
        for k, vistos_antes in conhecidos.items():
            atuais_k = atuais.get(k, set())
            nao_lidas_k = (nao_lidas or {}).get(k, set())
            for (nc, ni), data_pub in vistos_antes.items():
                if (nc, ni) in atuais_k:
                    continue
                if (nc, ni) == ("", ""):
                    # A sentinela só sai quando algo a SUBSTITUI. Em
                    # `somente_adicao`, sair sem substituta regrediria o par
                    # de "verificado, nada encontrado" para "nunca
                    # verificado" (a distinção que a §2.9 existe para
                    # preservar) — na revarredura em massa, os pares
                    # só-sentinela (1.008 no banco real) sumiriam da tabela.
                    # Fluxo diário (default): sai sempre, como antes.
                    substituida = any(ch != ("", "") for ch in atuais_k)
                    if not somente_adicao or substituida:
                        cur.execute(
                            "DELETE FROM pncp_cruzamentos WHERE cnpj_orgao=? AND principio_ativo=? "
                            "AND numero_controle=? AND COALESCE(numero_item,'')=?",
                            (k[0], k[1], nc, ni),
                        )
                    continue
                # 05/12/2026 (item 9): a lista de itens desta compra não pôde
                # ser lida nesta rodada — não voltar não prova nada.
                if nc in nao_lidas_k:
                    mantidos[k] = mantidos.get(k, 0) + 1
                    continue
                # `somente_adicao` (revarredura em massa): o DELETE por par
                # fica desligado — o que não voltou permanece como está.
                if somente_adicao:
                    mantidos[k] = mantidos.get(k, 0) + 1
                    continue
                # Coberto = estritamente depois do início da janela. `inicio`
                # inclusive NÃO está coberto (a busca o pede, mas a linha de
                # hoje com data=inicio não será devolvida amanhã — está fora).
                dentro_da_janela = bool(data_pub) and inicio < data_pub[:10] <= fim
                if dentro_da_janela:
                    cur.execute(
                        "DELETE FROM pncp_cruzamentos WHERE cnpj_orgao=? AND principio_ativo=? "
                        "AND numero_controle=? AND COALESCE(numero_item,'')=?",
                        (k[0], k[1], nc, ni),
                    )
                else:
                    mantidos[k] = mantidos.get(k, 0) + 1

        novidades = 0
        dados = []
        for l in linhas:
            k = (l["cnpj_orgao"], l["principio_ativo"])
            ja_varrido = bool(conhecidos.get(k))
            inedito = (l["numero_controle"], l["numero_item"]) not in conhecidos.get(k, set())
            # Novidade só existe quando o alvo já tinha sido varrido antes.
            e_novidade = ja_varrido and inedito
            if e_novidade:
                novidades += 1
            # `l.get` (não `l[c]`): a coluna `faixa` (T4.2) é nova — linhas de
            # outras origens ou de testes antigos podem não trazê-la; o default
            # '' (linha sem classificação) é o comportamento correto.
            dados.append([l.get(c, "") for c in colunas] + [0 if e_novidade else 1])
        if dados:
            cur.executemany(sql, dados)

        # Alvo varrido sem nenhum achado vira uma linha-sentinela: é o que
        # diferencia "ninguém está atuando" de "nunca foi verificado".
        # Exceções: (1) Onda 2.6 — se sobrou linha protegida (achado fora da
        # janela varrida), a varredura NÃO tem opinião sobre o par; inserir a
        # sentinela ao lado do achado criaria a contradição "tem achado E
        # nada foi encontrado" na mesma tela. (2) `somente_adicao` — um zero
        # espúrio não pode marcar o par como "revisto e nada"; a sentinela
        # nova é exatamente a afirmação que a revarredura única não tem
        # direito de fazer.
        for a in sem_registro:
            if somente_adicao:
                continue
            if mantidos.get((a["cnpj_orgao"], a["principio_ativo"])):
                continue
            cur.execute(
                "INSERT OR REPLACE INTO pncp_cruzamentos "
                "(cnpj_orgao, principio_ativo, orgao_contrato, uf_cliente, "
                " numero_controle, numero_item, status, data_referencia, "
                " vigencia_nossa, posterior, visto) "
                "VALUES (?,?,?,?,'','',?,?,?,0,1)",
                (a["cnpj_orgao"], a["principio_ativo"], str(a.get("orgao") or ""),
                 _norm(a.get("uf_cliente")), STATUS_SEM_REGISTRO,
                 a.get("data_referencia", ""), a.get("vigencia_nossa", "")),
            )
        conn.commit()
        invalidar_cache_flags()   # os olhos mudaram
        # Marca a varredura de cada alvo no cursor do rodízio (T1.1). Só
        # DEPOIS do commit — se a gravação dos achados falhar, o alvo não
        # conta como varrido e será reprocessado na próxima rodada.
        _registrar_varredura(db, alvos)
        return {"gravados": len(linhas), "novidades": novidades}
    finally:
        conn.close()


# ═════════════════════════════════════════════════════════════════════════════
# 3. LEITURA — o que a interface consome
# ═════════════════════════════════════════════════════════════════════════════

def carregar_cruzamentos(
    db,
    uf: str | None = None,
    status: str | None = None,
    principio_ativo: str | None = None,
    cliente: str | None = None,
    tipo: str | None = None,
    ufs_permitidas: list[str] | None = None,
    limite: int = 5000,
    empresa: str | None = None,
    faixa: str | None = None,
    esferas: list[str] | None = None,
    clientes_permitidos: list[str] | None = None,
) -> pd.DataFrame:
    """Achados gravados, prontos para a tabela da aba PNCP.

    `empresa` (nome ou CNPJ do fornecedor vencedor) filtra a LISTAGEM do que
    já foi coletado — não participa da varredura, que é por UF/princípio/
    cliente. O nome gravado é sujo, então o corte é feito em pandas via
    `_filtrar_por_empresa` (não por LIKE no SQL); a tabela é pequena
    (~4.3k linhas) e, sem `empresa`, o caminho atual fica inalterado.

    `faixa` (T4.2): filtra pela faixa do matcher da §2.5 ('atual' | 'nova' |
    'relacionada'). O valor especial 'vazia' traz as linhas sem classificação
    ('' — linha antiga ou registro solto). Sem `faixa`, traz tudo.
    """
    where = ["numero_controle <> ''"]
    params: list = []

    if tipo:
        where.append("UPPER(tipo) = ?")
        params.append(_norm(tipo))

    if uf:
        where.append("uf_cliente = ?")
        params.append(_norm(uf))
    if status:
        where.append("status = ?")
        params.append(_norm(status))
    if faixa:
        if faixa == "vazia":
            where.append("(faixa = '' OR faixa IS NULL)")
        else:
            where.append("faixa = ?")
            params.append(_norm(faixa))
    if principio_ativo:
        # Mesma convenção de `grupos_de_termos`: "," separa moléculas
        # diferentes (OU); ";"/"+" junta os ativos de uma combinação num só
        # termo (E) — "SACUBITRIL;VALSARTANA" busca o achado que tem os dois,
        # não apenas um ou outro.
        grupos = grupos_de_termos(principio_ativo)
        if grupos:
            ou_partes = []
            for grupo in grupos:
                e_partes = []
                for t in grupo:
                    e_partes.append("principio_ativo LIKE ?")
                    params.append(f"%{t}%")
                ou_partes.append("(" + " AND ".join(e_partes) + ")")
            where.append("(" + " OR ".join(ou_partes) + ")")
    if cliente:
        # Nome, CNPJ ou UASG — e traz junto o par de clientes unificados.
        frag, ps = _clausula_cliente(db, cliente)
        where.append(frag)
        params += ps
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf_cliente", col_cliente="orgao_contrato")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc

    # Esfera do órgão PUBLICADOR (Município/Estado/União) — 30/10/2026. O
    # CNPJ dele são os 14 primeiros dígitos do nº de controle do PNCP. A
    # contagem por esfera (número ao lado de cada caixa) usa o recorte SEM
    # este filtro — vai em df.attrs["contagem_esfera"].
    where_sem_esfera, params_sem_esfera = list(where), list(params)
    if esferas:
        from services import esfera_orgao
        frag_esf, p_esf = esfera_orgao.filtro_sql("substr(numero_controle, 1, 14)", esferas)
        if frag_esf:
            where.append(frag_esf)
            params += p_esf

    tem_empresa = bool((empresa or "").strip())
    # ADICIONADO em 10/11/2026: guarda where/params antes do LIMIT para contar
    # `total_sem_limite` e avisar quando o teto de 5.000 corta a listagem.
    clausula_where = " AND ".join(where)
    params_where = list(params)
    # Com `empresa`, o LIMIT sai do SQL: o filtro por fornecedor acontece em
    # pandas (nome sujo), depois do SELECT já ordenado; o limite é reaplicado
    # via head(). Sem `empresa`, o caminho continua byte a byte o de antes.
    sql = f"""
        SELECT * FROM pncp_cruzamentos
        WHERE {clausula_where}
        ORDER BY CASE status WHEN 'ABERTO' THEN 0 WHEN 'CONCORRENTE' THEN 1
                             WHEN 'INDEFINIDO' THEN 2 ELSE 3 END,
                 data_publicacao DESC
        {'' if tem_empresa else 'LIMIT ?'}
    """
    if not tem_empresa:
        params.append(int(limite))

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        if not tem_empresa:
            total_sem_limite = int(conn.execute(
                f"SELECT COUNT(*) FROM pncp_cruzamentos WHERE {clausula_where}",
                params_where,
            ).fetchone()[0] or 0)
        df = pd.read_sql_query(sql, conn, params=params)
        if tem_empresa:
            df = _filtrar_por_empresa(df, empresa)
            total_sem_limite = int(len(df))
            df = df.head(int(limite))
        df.attrs["total_sem_limite"] = total_sem_limite
        df.attrs["contagem_esfera"] = _contagem_esfera(
            conn, where_sem_esfera, params_sem_esfera, empresa if tem_empresa else None)
        return df
    finally:
        conn.close()


def _apresentacao_do_achado(r: dict):
    """Apresentação de um achado — do item, e do OBJETO quando o item é mudo.

    Medido em 11/09/2026: **1.203 dos 6.815 achados (17,7%) chegam sem
    `descricao_item`**, e entre os POSTERIORES — os que decidem a cor do olho —
    são **342 de 1.466 (23,3%)**. Sem descrição não há dose nem forma, logo não
    há casamento, logo o olho fica AMARELO ("nenhum item casou com esta
    apresentação") mesmo quando o achado diz, com todas as letras, quem levou.

    Foi o que o Luiz viu no contrato 12844-03-2026 da SESA-CE: três achados,
    todos CM HOSPITALAR, olho amarelo. Os três itens vinham vazios — mas o
    OBJETO dizia "PEMBROLIZUMABE, SOLUCAO INJETAVEL, FRASCO/AMPOLA 4ML,
    100MG/4ML", que é exatamente a nossa "KEYTRUDA 100MG 4ML SOL INJ X 4ML".
    Em 262 dos 342 o objeto declara dose ou volume.

    O objeto é o texto do EDITAL, não do item — então só vale quando declara
    **uma única dose**. Listando 150 mg e 200 mg não dá para saber qual item é
    qual, e `extrair_dose_mg` devolveria a maior, casando a linha errada.
    `analisar_inequivoco` recusa esses casos; `casar` ainda aplica a sua
    própria trava para o casamento inferido.
    """
    descricao = str(r.get("descricao_item") or "").strip()
    if descricao:
        return analisar_apresentacao(descricao)
    return analisar_apresentacao_inequivoca(r.get("objeto"))


def _resumo_item(r: dict) -> dict:
    """Campos de um item do PNCP para exibição no modal."""
    return {
        "descricao": (r.get("descricao_item") or "")[:300],
        # Item mudo: a apresentação saiu do OBJETO do edital, não do item.
        "apresentacao_do_objeto": bool(
            not str(r.get("descricao_item") or "").strip()
            and _apresentacao_do_achado(r).dose_mg is not None),
        "numero_item": r.get("numero_item") or "",
        "status": r.get("status") or "",
        "encerramento_proposta": r.get("encerramento_proposta") or "",
        "fornecedor": r.get("fornecedor") or "",
        "cnpj_fornecedor": r.get("cnpj_fornecedor") or "",
        "preco_homologado": float(r.get("preco_homologado") or 0),
        "qtd_homologada": float(r.get("qtd_homologada") or 0),
        "data_publicacao": r.get("data_publicacao") or "",
        "posterior": int(r.get("posterior") or 0),
        "tipo": r.get("tipo") or "",
        "modalidade": r.get("modalidade") or "",
        "link": r.get("link") or "",
        "numero_controle": r.get("numero_controle") or "",
        # Vencedores e preços (08/11/2026): compra vinda de outra fonte que não o PNCP.
        "fonte": r.get("fonte_externa") or "PNCP",
        "marca": r.get("marca") or "",
        "orgao": (r.get("orgao_pncp") or "")[:120],
    }


# Cache em processo das flags. A construção custa ~600 ms e o resultado só muda
# quando a tabela muda, então guardamos a versão dos dados (última varredura +
# nº de linhas) e reconstruímos apenas quando ela avança. Sem isto, `resumo` e
# `/flags` recalculavam tudo a cada abertura de tela.
_cache_flags: dict = {}
_lock_flags = threading.Lock()
#: 17/11/2026: um cálculo de flags por vez. Medido numa cópia do banco: 5-9 s
#: por montagem (16 mil selos), não os ~600 ms do comentário acima. Sem esta
#: trava, o aquecimento em segundo plano e a tela pediam a mesma coisa juntos
#: e cada um montava a sua.
_trava_calculo_flags = threading.RLock()


def _versao_dados(db) -> tuple:
    """Assinatura barata do estado da tabela — para saber se o cache venceu."""
    conn = db.get_connection()
    try:
        base = tuple(conn.execute(
            "SELECT COUNT(*), COALESCE(MAX(data_varredura),''), "
            "COALESCE(SUM(visto),0) FROM pncp_cruzamentos").fetchone())
    except Exception:
        base = (0, "", 0)
    finally:
        conn.close()
    # As flags também usam "Vencedores e preços" (dp_licitacao_itens).
    try:
        from services.dados_publicos import contratos_mercado
        return base + contratos_mercado.versao(db)
    except Exception:
        return base


def invalidar_cache_flags() -> None:
    with _lock_flags:
        _cache_flags.clear()
        _cache_flags_json.clear()
        _cache_flags_gzip.clear()


def carregar_flags_cache(db, ufs_permitidas: list[str] | None = None,
                         clientes_permitidos: list[str] | None = None) -> dict:
    """`carregar_flags` com memória entre requisições."""
    chave = _chave_escopo(ufs_permitidas, clientes_permitidos)
    versao = _versao_dados(db)
    with _lock_flags:
        guardado = _cache_flags.get(chave)
        if guardado and guardado[0] == versao:
            return guardado[1]
    with _trava_calculo_flags:
        with _lock_flags:   # quem esperou a trava pode achar pronto
            guardado = _cache_flags.get(chave)
            if guardado and guardado[0] == versao:
                return guardado[1]
        flags = carregar_flags(db, ufs_permitidas, clientes_permitidos)
        with _lock_flags:
            _cache_flags[chave] = (versao, flags)
    return flags


# ── olhos leves (10/11/2026, otimizado em 12/11/2026) ─────────────────────────
# Otimização para conexões remotas / Port Forwarding:
# O "olho" da listagem de contratos só precisa dos campos de status, datas e tooltip.
# Campos pesados (como `objeto` longo, `link`, `numero_controle`, `itens`, `historico`)
# são omitidos da listagem (reduzindo de 19 MB para 4.1 MB raw / ~500 KB gzipped) e
# devolvidos sob demanda pelo endpoint `/flags/detalhe` quando o usuário clica num contrato.
CAMPOS_LEVES_FLAG = (
    "status", "apresentacao_divergente", "fornecedor", "cnpj_fornecedor", "data_referencia",
    "descricao_item", "nivel_casamento", "encerramento_proposta",
    "aberto_inferido", "situacao_item", "achados", "ultimo_fornecedor",
    "ultimo_data", "ultimo_status", "ultimo_descricao", "ultimo_preco",
    "data_varredura",
)
_cache_flags_json: dict = {}
_cache_flags_gzip: dict = {}


def flags_leves(flags: dict) -> dict:
    """Cópia enxuta das flags para a listagem da tabela e chips.
    Omite campos pesados (objeto longo, link, itens, historico) que só o cartão detalhado usa."""
    saida = {}
    for chave, f in flags.items():
        leve = {}
        for k in CAMPOS_LEVES_FLAG:
            v = f.get(k)
            if v not in (None, "", False, 0, 0.0):
                leve[k] = v
        if f.get("status"):
            leve["status"] = f["status"]
        if f.get("fornecedor"):
            leve["fornecedor"] = f["fornecedor"]
        leve["chave"] = chave
        # 07/12/2026: `data_varredura` é CURRENT_TIMESTAMP (UTC); o cartão do
        # contrato mostra o dia, que das 21h à meia-noite de Brasília já seria
        # o seguinte. Só a cópia leve (a da tela) muda; as flags ficam em UTC.
        if leve.get("data_varredura"):
            leve["data_varredura"] = utc_para_brasilia(leve["data_varredura"])
        leve["itens_total"] = len(f.get("itens") or [])
        leve["historico_total"] = int(f.get("historico_total") or len(f.get("historico") or []))
        saida[chave] = leve
    return saida


def _json_padrao(o):
    """Tipos que o `json` não conhece: escalar do numpy/pandas vira nativo."""
    if hasattr(o, "item"):
        return o.item()
    return str(o)


def flags_leves_json(db, ufs_permitidas: list[str] | None = None,
                     clientes_permitidos: list[str] | None = None) -> bytes:
    """Corpo JSON `{"flags": {...leves...}}` já pronto, com memória entre
    requisições (mesma chave e mesma validade de `carregar_flags_cache`)."""
    chave = _chave_escopo(ufs_permitidas, clientes_permitidos)
    versao = _versao_dados(db)
    with _lock_flags:
        guardado = _cache_flags_json.get(chave)
        if guardado and guardado[0] == versao:
            return guardado[1]
    with _trava_calculo_flags:
        with _lock_flags:
            guardado = _cache_flags_json.get(chave)
            if guardado and guardado[0] == versao:
                return guardado[1]
        flags = carregar_flags_cache(db, ufs_permitidas, clientes_permitidos)
        corpo = json.dumps({"flags": flags_leves(flags)}, ensure_ascii=False, allow_nan=False,
                           separators=(",", ":"), default=_json_padrao).encode("utf-8")
        with _lock_flags:
            _cache_flags_json[chave] = (versao, corpo)
            _cache_flags_gzip.pop(chave, None)
    return corpo


def aquecer_flags(db, escopos: list) -> int:
    """Monta (ou confirma em memória) as flags leves de cada escopo de UF.

    CRIADO em 17/11/2026: a aba Contratos pagava 6-9 s na primeira abertura
    depois de cada reinício e a cada mudança nos dados do PNCP (log de rotas
    lentas: /api/pncp/flags, mediana 7,5 s). Chamado em segundo plano pela
    API (main.py) — quem abre a tela encontra pronto. `escopos`: lista de
    `ufs_permitidas` (None = admin/supervisor). Devolve quantos montou de fato."""
    montados = 0
    for ufs in escopos:
        chave = _chave_escopo(ufs)
        versao = _versao_dados(db)
        with _lock_flags:
            guardado = _cache_flags_json.get(chave)
        if guardado and guardado[0] == versao:
            continue
        flags_leves_json(db, ufs)
        montados += 1
    return montados


def flags_leves_gzip(db, ufs_permitidas: list[str] | None = None,
                     clientes_permitidos: list[str] | None = None) -> bytes:
    """Versão já comprimida em gzip das flags leves para transferência ultra-rápida."""
    chave = _chave_escopo(ufs_permitidas, clientes_permitidos)
    versao = _versao_dados(db)
    with _lock_flags:
        guardado = _cache_flags_gzip.get(chave)
        if guardado and guardado[0] == versao:
            return guardado[1]
    corpo = flags_leves_json(db, ufs_permitidas, clientes_permitidos)
    corpo_gz = gzip.compress(corpo, compresslevel=6)
    with _lock_flags:
        _cache_flags_gzip[chave] = (versao, corpo_gz)
    return corpo_gz


def detalhe_da_flag(db, ufs_permitidas: list[str] | None, chave: str,
                    clientes_permitidos: list[str] | None = None) -> dict:
    """As listas e dados completos de UMA flag — o que o cartão do contrato mostra.
    Sai do mesmo cache, já no escopo de UF de quem pede: chave de fora do
    escopo (ou inexistente) devolve listas vazias."""
    f = carregar_flags_cache(db, ufs_permitidas, clientes_permitidos).get(str(chave or ""))
    if not f:
        return {"itens": [], "historico": [], "historico_total": 0}
    historico = f.get("historico") or []
    return {
        **f,
        "itens": f.get("itens") or [],
        "historico": historico,
        "historico_total": int(f.get("historico_total") or len(historico)),
    }


# 09/11/2026: SEM_VENCEDOR antes de INDEFINIDO (ver PESO_STATUS).
_ORDEM_STATUS = {STATUS_ABERTO: 0, STATUS_CONCORRENTE: 1, STATUS_SEM_VENCEDOR: 2,
                 STATUS_INDEFINIDO: 3, STATUS_NOSSO: 4}


def _anexar_vencedores_e_precos(db, por_alvo: dict, nossos, ufs_permitidas) -> None:
    """Acrescenta a `por_alvo` as compras do mesmo cliente em dp_licitacao_itens.

    O marco de sucessão do alvo segue a regra da chave por apresentação:
    contrato vigente → desde o início; vencido → depois do fim. Nunca derruba
    as flags: qualquer erro deixa só o PNCP."""
    if nossos is None or nossos.empty:
        return
    try:
        from services.dados_publicos import contratos_mercado
        hoje = date.today().isoformat()
        agreg: dict[str, dict] = {}
        for linha in nossos.to_dict(orient="records"):
            cnpj = _so_digitos(linha["cnpj"])
            pa = _norm(linha["pa"])
            if len(cnpj) != 14 or not pa:
                continue
            a = agreg.setdefault(f"{cnpj}|{pa}", {"cnpj": cnpj, "pa": pa, "uf": linha.get("uf") or "",
                                                  "orgao": linha.get("orgao") or "", "vig": "", "ini": ""})
            a["vig"] = max(a["vig"], str(linha.get("vigencia") or "")[:10])
            a["ini"] = max(a["ini"], str(linha.get("data_contrato") or "")[:10])
        alvos = []
        for a in agreg.values():
            ref = a["ini"] if (a["vig"] and a["vig"] >= hoje) else a["vig"]
            alvos.append({**a, "data_referencia": ref, "vigencia_nossa": a["vig"]})
        novos = contratos_mercado.achados_para_alvos(db, alvos, ufs_permitidas, por_alvo)
        for k, lista in novos.items():
            junto = por_alvo.get(k, []) + lista
            junto.sort(key=lambda i: str(i.get("data_publicacao") or ""), reverse=True)
            junto.sort(key=lambda i: _ORDEM_STATUS.get(i.get("status"), 5))
            junto.sort(key=lambda i: -int(i.get("posterior") or 0))
            por_alvo[k] = junto
    except Exception:
        logger.exception("Vencedores e preços no olho dos contratos — seguindo só com o PNCP")


def carregar_flags(db, ufs_permitidas: list[str] | None = None,
                   clientes_permitidos: list[str] | None = None) -> dict:
    """Mapa por APRESENTAÇÃO, para o olho de cada linha de contrato.

    Duas chaves são devolvidas para o mesmo achado:

        "<cnpj>|<PRINCIPIO ATIVO>|<DESCRICAO DO NOSSO CONTRATO>"   preferida
        "<cnpj>|<PRINCIPIO ATIVO>"                                  agregada

    A chave por descrição existe porque um princípio ativo não tem um dono só.
    No edital da SES-PB, MESALAZINA 250 mg e 500 mg de uso retal foram para a
    CM Hospitalar, a de 500 mg com liberação prolongada foi para a JASMED e o
    enema de 1 g foi nosso. Um único status para "MESALAZINA" seria falso em
    três das quatro linhas.

    Todo o casamento (dose, forma, liberação) acontece aqui, no servidor. O
    frontend só monta a chave com a descrição que já tem na linha — nada de
    reimplementar o parser em JavaScript.

    Regras que valem para as duas chaves:
      · só achado POSTERIOR ao fim do nosso contrato define verde/vermelho;
      · sem casamento seguro de apresentação, o status é amarelo.
    """
    where, params = [], []
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf_cliente", col_cliente="orgao_contrato")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc
    clausula = f"WHERE {' AND '.join(where)}" if where else ""

    ordem = ("""
        ORDER BY
            COALESCE(posterior, 0) DESC,
            CASE status WHEN 'ABERTO' THEN 0 WHEN 'CONCORRENTE' THEN 1
                        WHEN 'INDEFINIDO' THEN 2 WHEN 'NOSSO' THEN 3 ELSE 4 END,
            data_publicacao DESC
    """)

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        achados = pd.read_sql_query(
            f"SELECT * FROM pncp_cruzamentos {clausula} {ordem}", conn, params=params)
        # Descrições dos nossos contratos, para casar apresentação a
        # apresentação — cada uma com a SUA vigência. O marco de sucessão é por
        # apresentação, não por princípio ativo: o MESACOL 250 mg venceu em
        # 2023 enquanto o enema PENTASA segue vigente até 2026. Usar a vigência
        # agregada faria o edital de fevereiro parecer anterior a um contrato
        # que, para aquela dosagem, já tinha acabado havia dois anos.
        nossos = pd.read_sql_query("""
            SELECT cnpj,
                   UPPER(TRIM(principio_ativo))      AS pa,
                   descricao,
                   MAX(COALESCE(vigencia, ''))       AS vigencia,
                   MAX(COALESCE(data_contrato, ''))  AS data_contrato,
                   MAX(UPPER(TRIM(COALESCE(uf_cliente, '')))) AS uf,
                   MAX(COALESCE(orgao, ''))          AS orgao
            FROM contratos
            WHERE TRIM(COALESCE(cnpj,'')) <> '' AND TRIM(COALESCE(descricao,'')) <> ''
            GROUP BY cnpj, UPPER(TRIM(principio_ativo)), descricao
        """, conn)
    finally:
        conn.close()

    # Uma conversão só para todo o DataFrame e agrupamento em Python puro.
    # Fazer `groupby().to_dict()` custava 9,7 s aqui: o `to_dict` do pandas tem
    # um custo fixo alto por chamada, e eram 6.198 chamadas — uma por alvo.
    achados = achados.where(pd.notna(achados), None)
    registros = achados.to_dict(orient="records")
    por_alvo: dict[str, list[dict]] = {}
    for r in registros:
        k = f"{r.get('cnpj_orgao') or ''}|{r.get('principio_ativo') or ''}"
        por_alvo.setdefault(k, []).append(r)

    # Vencedores e preços (decisão do Luiz, 08/11/2026): compras do MESMO
    # cliente vindas dos portais estaduais e do Compras.gov.br entram como
    # achados — o PNCP deixa amarelo mais da metade dos pares do Nordeste.
    # CORRIGIDO em 04/12/2026: `nossos` era o país inteiro e o mercado era
    # lido com `if ufs:` — para o consultor só de clientes ([]), as compras de
    # todas as UFs viravam flag. Agora os contratos entram já no escopo, e o
    # mercado é lido só nas UFs deles.
    ufs_mercado = ufs_permitidas
    if ufs_permitidas is not None:
        nossos = escopo_df(nossos, ufs_permitidas, clientes_permitidos,
                           col_uf="uf", col_cliente="orgao")
        ufs_mercado = sorted({_norm(u) for u in ufs_permitidas}
                             | {_norm(u) for u in nossos["uf"] if _norm(u)})
    _anexar_vencedores_e_precos(db, por_alvo, nossos, ufs_mercado)

    if not por_alvo:
        return {}

    # `_resumo_item` de cada alvo é o mesmo para todas as descrições daquele
    # alvo; calcular uma vez por alvo evita refazer até 30 dicionários por
    # linha de contrato.
    resumo_por_alvo: dict[str, list[dict]] = {}
    #: Apresentações dos itens do PNCP, analisadas uma vez por alvo.
    candidatos_por_alvo: dict[str, list] = {}

    #: Teto por seção. Antes era um teto único de 30 para tudo — e o histórico,
    #: que costuma ser mais volumoso, empurrava o sucessor para fora da lista.
    TETO_ITENS = 30

    def itens_resumidos(k: str, itens: list[dict]) -> list[dict]:
        """Itens POSTERIORES ao nosso contrato — o que responde 'quem sucedeu'."""
        if k not in resumo_por_alvo:
            resumo_por_alvo[k] = [_resumo_item(i) for i in itens
                                  if i.get("numero_controle")
                                  and int(i.get("posterior") or 0) == 1][:TETO_ITENS]
        return resumo_por_alvo[k]

    #: Histórico do órgão, calculado uma vez por alvo (mesma economia do acima).
    historico_por_alvo: dict[str, list[dict]] = {}
    total_hist_por_alvo: dict[str, int] = {}

    def historico_resumido(k: str, itens: list[dict]) -> list[dict]:
        """Achados ANTERIORES ao fim do nosso contrato.

        Não são sucessão — são o passado do órgão naquela molécula, e estavam
        INVISÍVEIS: 5.349 registros medidos em 11/09/2026, dos quais 2.649 com
        preço homologado. Para quem vende, é justamente o que responde "quem é
        o concorrente instalado aqui e por quanto ele entrou". O pembrolizumabe
        de 13/03 no Ceará é um desses.

        Vêm do mais novo para o mais antigo: o registro recente é o que pauta
        preço.
        """
        if k not in historico_por_alvo:
            anteriores = [i for i in itens
                          if i.get("numero_controle") and int(i.get("posterior") or 0) == 0]
            anteriores.sort(key=lambda i: str(i.get("data_publicacao") or ""), reverse=True)
            total_hist_por_alvo[k] = len(anteriores)
            historico_por_alvo[k] = [_resumo_item(i) for i in anteriores[:TETO_ITENS]]
        return historico_por_alvo[k]

    def montar(base: dict, itens: list[dict], casado: dict | None, nivel: str | None,
               referencia: str | None = None, chave_alvo: str = "") -> dict:
        """`referencia` sobrepõe o marco gravado, para a sucessão daquela
        apresentação específica."""
        def posterior_de(i: dict) -> int:
            if referencia is None:
                return int(i.get("posterior") or 0)
            pub = str(i.get("data_publicacao") or "")[:10]
            return 1 if (not referencia or (pub and pub > referencia)) else 0

        posteriores = [i for i in itens if posterior_de(i)]
        reais = [i for i in itens if i.get("numero_controle")]
        tem_achado = bool(reais)

        # Proposta aberta antes de tudo: é a única situação acionável, e perder
        # o prazo custa mais que um alarme impreciso. Se a apresentação casada
        # está aberta, é certeza; se não casou mas há disputa aberta do mesmo
        # princípio ativo no órgão, mostramos assim mesmo e o texto avisa que a
        # apresentação não foi confirmada.
        #: Acendeu sem casar a apresentação — o vencedor é do órgão, não
        #: necessariamente DESTA dose/forma. A tela precisa dizer isso.
        divergente = False

        aberto_casado = casado if (casado and proposta_aberta(
            casado.get("encerramento_proposta"))) else None
        aberto_alvo = next(
            (i for i in reais if proposta_aberta(i.get("encerramento_proposta"))), None)

        if aberto_casado or aberto_alvo:
            venc = aberto_casado or aberto_alvo
            status = STATUS_ABERTO
        elif casado is not None and posterior_de(casado):
            status = casado["status"]
            venc = casado
        else:
            # Sem apresentação casada — mas com contrato novo DECIDIDO no órgão.
            #
            # Regra do Luiz (11/09/2026): "marque que ficou com concorrente e
            # sinalize que pode ser outra apresentação, mas MARQUE. Provavelmente
            # o órgão mudou de apresentação, até por mudança na indústria, e será
            # essa a partir de agora — ou seja, atualizou para aquela apresentação
            # contratada mais recente."
            #
            # É a leitura comercial correta e ela troca um erro por outro, menor:
            # antes o item ficava AMARELO ("não sei") e sumia do radar mesmo com
            # um concorrente comprando ali. Agora ele acende com a ressalva
            # `apresentacao_divergente`, e a lista de itens fica à vista para
            # conferência.
            #
            # Escolhemos o achado posterior MAIS RECENTE com vencedor declarado,
            # exatamente pelo argumento dele: a apresentação nova é a que passa a
            # valer. Achado sem fornecedor não decide nada e não entra.
            #
            # Isto NÃO reabre o caso que motivou o casamento por apresentação (a
            # MESALAZINA da SES-PB, quatro doses e três vencedores): lá a
            # apresentação CASA, então este ramo nem é alcançado. Aqui só se
            # chega quando a alternativa era dizer "não sei".
            decididos = [i for i in posteriores
                         if i.get("numero_controle")
                         and str(i.get("fornecedor") or "").strip()
                         and i.get("status") in (STATUS_CONCORRENTE, STATUS_NOSSO)]
            # ADICIONADO em 09/11/2026 (ajustado 10/11 pela revisão): ninguém
            # venceu. Só quando TODO achado posterior real é SEM_VENCEDOR
            # (fracassado/deserto/anulado) o olho diz isso em vez de "não
            # sei". Qualquer outro posterior — INDEFINIDO ("Em andamento",
            # ainda pode sair vencedor), SEM_ITENS (não lemos o documento) ou
            # um vencedor só com CNPJ (fora de `decididos`, que exige nome) —
            # segura o olho no amarelo: pendente prevalece.
            post_reais = [i for i in posteriores if i.get("numero_controle")]
            if decididos:
                venc = max(decididos,
                           key=lambda i: str(i.get("data_publicacao") or ""))
                status = venc["status"]
                divergente = True
            elif post_reais and all(i.get("status") == STATUS_SEM_VENCEDOR
                                    for i in post_reais):
                venc = max(post_reais,
                           key=lambda i: str(i.get("data_publicacao") or ""))
                status = STATUS_SEM_VENCEDOR
                # Mesma ressalva do ramo `decididos`: o desfecho é do órgão
                # nesta molécula, em dose/forma diferente da nossa (regra do
                # Luiz de 11/09/2026 — marca, mas sinaliza "~").
                divergente = True
            elif not tem_achado:
                status = (STATUS_SEM_ITENS if aberto_alvo is None and
                          any(i.get("status") == STATUS_SEM_ITENS for i in itens)
                          else STATUS_SEM_REGISTRO)
                venc = {}
            else:
                status = STATUS_INDEFINIDO
                venc = {}

        # Último achado — o registro mais recente daquele princípio ativo neste
        # órgão, ainda que anterior ao marco de sucessão. Quando não há
        # contrato novo, é o que dá contexto: mostra quem levou da última vez,
        # em vez de deixar a tela num beco sem saída.
        ultimo = {}
        if not venc and reais:
            preferidos = [casado] if casado is not None else []
            candidatos = preferidos + sorted(
                reais, key=lambda i: str(i.get("data_publicacao") or ""), reverse=True)
            ultimo = candidatos[0] or {}

        return {
            "status": status,
            "nivel_casamento": nivel or "",
            "fornecedor": venc.get("fornecedor") or "",
            "cnpj_fornecedor": venc.get("cnpj_fornecedor") or "",
            "tipo": venc.get("tipo") or base.get("tipo") or "",
            "modalidade": venc.get("modalidade") or base.get("modalidade") or "",
            "preco_homologado": float(venc.get("preco_homologado") or 0),
            "valor_homologado": float(venc.get("valor_homologado") or 0),
            "qtd_homologada": float(venc.get("qtd_homologada") or 0),
            "descricao_item": (venc.get("descricao_item") or "")[:300],
            # O casamento saiu do OBJETO do edital porque o item veio mudo.
            # A tela precisa dizer isso: é uma afirmação mais fraca do que
            # casar item a item, mesmo quando o nível sai "exato".
            # Acendeu pelo contrato novo do ÓRGÃO, sem casar esta apresentação.
            "apresentacao_divergente": divergente,
            "casado_por_objeto": bool(
                venc and not str(venc.get("descricao_item") or "").strip()
                and _apresentacao_do_achado(venc).dose_mg is not None),
            "numero_item": venc.get("numero_item") or "",
            # De onde veio o vencedor: "PNCP" ou o portal/Compras.gov.br (08/11/2026).
            "fonte": (venc.get("fonte_externa") or "PNCP") if venc else "",
            "marca": venc.get("marca") or "",
            "data_publicacao": venc.get("data_publicacao") or base.get("data_publicacao") or "",
            "fim_vigencia": venc.get("fim_vigencia") or "",
            "data_referencia": referencia if referencia is not None else (base.get("data_referencia") or ""),
            "vigencia_nossa": base.get("vigencia_nossa") or "",
            "posterior": posterior_de(venc) if venc else 0,
            "objeto": (venc.get("objeto") or base.get("objeto") or "")[:300],
            "numero_controle": venc.get("numero_controle") or "",
            "link": venc.get("link") or "",
            "achados": len(reais),
            "achados_posteriores": len([i for i in posteriores if i.get("numero_controle")]),
            "abertura_proposta": venc.get("abertura_proposta") or "",
            "encerramento_proposta": venc.get("encerramento_proposta") or "",
            # 09/11/2026: situação do item no PNCP ("Deserto", "Fracassado"...).
            "situacao_item": venc.get("situacao_item") or "",
            # Sinaliza que o azul veio do princípio ativo, não da apresentação.
            "aberto_inferido": bool(aberto_alvo and not aberto_casado),
            "abertos_no_alvo": sum(
                1 for i in reais if proposta_aberta(i.get("encerramento_proposta"))),
            # Último registro conhecido, quando não há sucessor identificado.
            "ultimo_fornecedor": ultimo.get("fornecedor") or "",
            "ultimo_status": ultimo.get("status") or "",
            "ultimo_descricao": (ultimo.get("descricao_item") or "")[:200],
            "ultimo_data": ultimo.get("data_publicacao") or "",
            "ultimo_preco": float(ultimo.get("preco_homologado") or 0),
            "ultimo_tipo": ultimo.get("tipo") or "",
            "ultimo_modalidade": ultimo.get("modalidade") or "",
            "ultimo_link": ultimo.get("link") or "",
            "ultimo_numero_controle": ultimo.get("numero_controle") or "",
            "ultimo_fonte": (ultimo.get("fonte_externa") or "PNCP") if ultimo else "",
            "ultimo_marca": ultimo.get("marca") or "",
            "data_varredura": base.get("data_varredura") or "",
            # Itens POSTERIORES daquele princípio ativo naquele órgão — é o
            # que o modal mostra quando não conseguimos casar a apresentação.
            "itens": itens_resumidos(chave_alvo, itens),
            # Histórico do órgão: o que veio ANTES do fim do nosso contrato.
            # Não é sucessão, é referência de preço e de concorrente instalado.
            "historico": historico_resumido(chave_alvo, itens),
            "historico_total": total_hist_por_alvo.get(chave_alvo, 0),
        }

    flags: dict[str, dict] = {}

    # 1) Chave agregada — o achado dominante do princípio ativo.
    for k, itens in por_alvo.items():
        dominante = next((i for i in itens if int(i.get("posterior") or 0)), None)
        flags[k] = montar(itens[0], itens, dominante, None, chave_alvo=k)

    # 2) Chave por apresentação — uma por descrição nossa.
    if not nossos.empty:
        hoje = date.today().isoformat()
        # Também aqui: uma conversão só, e agrupamento em Python.
        for linha in nossos.to_dict(orient="records"):
            k = f"{_so_digitos(linha['cnpj'])}|{_norm(linha['pa'])}"
            itens = por_alvo.get(k)
            if not itens:
                continue
            if k not in candidatos_por_alvo:
                candidatos_por_alvo[k] = [_apresentacao_do_achado(i) for i in itens]

            descricao = linha["descricao"]
            vig = str(linha.get("vigencia") or "")[:10]
            ini = str(linha.get("data_contrato") or "")[:10]
            # Vigente → conta quem entrou desde o início; vencido → quem veio
            # depois do fim. Sempre da PRÓPRIA apresentação.
            referencia = ini if (vig and vig >= hoje) else vig

            idx, nivel = casar_apresentacao(
                analisar_apresentacao(descricao), candidatos_por_alvo[k])
            casado = itens[idx] if idx is not None else None
            flags[f"{k}|{_norm(descricao)}"] = montar(
                itens[0], itens, casado, nivel, referencia=referencia, chave_alvo=k)

    return flags


# ═════════════════════════════════════════════════════════════════════════════
# 5. MONITOR DE NOVIDADES
# ═════════════════════════════════════════════════════════════════════════════

def _filtro_setor(ufs_permitidas, clientes_permitidos=None):
    frag, params = escopo_sql(ufs_permitidas, clientes_permitidos,
                              col_uf="uf_cliente", col_cliente="orgao_contrato")
    return (f" AND {frag}", params) if frag else ("", [])


def contar_novidades(db, ufs_permitidas: list[str] | None = None,
                     clientes_permitidos: list[str] | None = None) -> int:
    """Quantos achados novos ainda não lidos — o número do sino."""
    extra, params = _filtro_setor(ufs_permitidas, clientes_permitidos)
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.execute(
            f"SELECT COUNT(*) FROM pncp_cruzamentos "
            f"WHERE visto = 0 AND numero_controle <> ''{extra}", params)
        return int(cur.fetchone()[0] or 0)
    except Exception:
        return 0
    finally:
        conn.close()


def _contagem_esfera(conn, where: list, params: list, empresa: str | None = None) -> dict:
    """Linhas de pncp_cruzamentos por esfera (M/E/F/X) no recorte dado.

    Com `empresa` o filtro de fornecedor é feito em pandas (nome sujo), então
    a contagem também: lê só as colunas necessárias, sem LIMIT."""
    from services import esfera_orgao
    col = "substr(numero_controle, 1, 14)"
    try:
        if not empresa:
            return esfera_orgao.contar(conn, "pncp_cruzamentos", col, " AND ".join(where), params)
        esfera_orgao.garantir_tabela(conn)
        base = pd.read_sql_query(
            f"SELECT *, {esfera_orgao._expr_esfera(col)} AS _esfera "
            f"FROM pncp_cruzamentos WHERE {' AND '.join(where)}", conn, params=params)
        base = _filtrar_por_empresa(base, empresa)
        out = {e: 0 for e in esfera_orgao.ESFERAS}
        for esf, n in base["_esfera"].value_counts().items():
            out[esf if esf in ("M", "E", "F") else "X"] += int(n)
        return out
    except Exception as e:
        logger.warning("Contagem por esfera indisponível: %s", e)
        return {}


def listar_novidades(db, ufs_permitidas: list[str] | None = None,
                     cliente: str | None = None, apenas_nao_lidas: bool = True,
                     dias: int = 30, limite: int = 500,
                     esferas: list[str] | None = None,
                     clientes_permitidos: list[str] | None = None,
                     agora=None) -> pd.DataFrame:
    """Achados que surgiram depois de o alvo já ter sido varrido antes.

    É a resposta a "ontem não estava, hoje está": um alvo varrido ontem sem
    ZANUBRUTINIBE e varrido hoje com ele produz exatamente uma linha aqui.
    """
    where = ["numero_controle <> ''"]
    params: list = []

    if apenas_nao_lidas:
        where.append("visto = 0")
    else:
        # CORRIGIDO em 07/12/2026: era DATE('now', '-N days'), que conta em
        # dias UTC — das 21h à meia-noite de Brasília a janela começava às 21h.
        # Agora a borda é 00:00 de Brasília de (hoje − N), convertida para UTC
        # como a coluna (`services/fuso.py::inicio_dos_ultimos_dias_utc`, que
        # documenta a regra). `agora` vem de fora só nos testes.
        where.append("primeira_vez_em >= ?")
        params.append(inicio_dos_ultimos_dias_utc(dias, agora))

    if cliente:
        frag, ps = _clausula_cliente(db, cliente)
        where.append(frag)
        params += ps

    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf_cliente", col_cliente="orgao_contrato")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc

    # Esfera do órgão PUBLICADOR (Município/Estado/União) — 30/10/2026. O
    # CNPJ dele são os 14 primeiros dígitos do nº de controle do PNCP. A
    # contagem por esfera (número ao lado de cada caixa) usa o recorte SEM
    # este filtro — vai em df.attrs["contagem_esfera"].
    where_sem_esfera, params_sem_esfera = list(where), list(params)
    if esferas:
        from services import esfera_orgao
        frag_esf, p_esf = esfera_orgao.filtro_sql("substr(numero_controle, 1, 14)", esferas)
        if frag_esf:
            where.append(frag_esf)
            params += p_esf

    params.append(int(limite))
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        df = pd.read_sql_query(f"""
            SELECT * FROM pncp_cruzamentos
            WHERE {' AND '.join(where)}
            ORDER BY primeira_vez_em DESC, data_publicacao DESC
            LIMIT ?
        """, conn, params=params)
        df.attrs["contagem_esfera"] = _contagem_esfera(conn, where_sem_esfera, params_sem_esfera)
        return df
    finally:
        conn.close()


def marcar_novidades_lidas(db, ids: list | None = None,
                           ufs_permitidas: list[str] | None = None,
                           clientes_permitidos: list[str] | None = None) -> int:
    """Marca novidades como lidas. Sem `ids`, marca todas as visíveis.

    CORRIGIDO em 04/12/2026: com `ids`, o UPDATE não olhava o escopo — um
    consultor marcava como lida a novidade de outro setor pelo id."""
    extra, params = _filtro_setor(ufs_permitidas, clientes_permitidos)
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.cursor()
        if ids:
            marcas = ",".join("?" * len(ids))
            cur.execute(f"UPDATE pncp_cruzamentos SET visto=1 WHERE id IN ({marcas}){extra}",
                        [int(i) for i in ids] + params)
        else:
            cur.execute(f"UPDATE pncp_cruzamentos SET visto=1 WHERE visto=0{extra}", params)
        conn.commit()
        invalidar_cache_flags()
        return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    finally:
        conn.close()


def monitor_por_orgao(db, ufs_permitidas: list[str] | None = None,
                      cliente: str | None = None, limite: int = 300,
                      clientes_permitidos: list[str] | None = None) -> list[dict]:
    """Um resumo por órgão: quantos itens monitorados e como estão.

    É a visão "o que estou vigiando neste CNPJ" — conta alvos por status e
    quantas novidades pendentes existem em cada um.
    """
    where = ["1=1"]
    params: list = []
    if cliente:
        frag, ps = _clausula_cliente(db, cliente)
        where.append(frag)
        params += ps
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf_cliente", col_cliente="orgao_contrato")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        df = pd.read_sql_query(f"""
            SELECT cnpj_orgao,
                   MIN(orgao_contrato)                                  AS orgao,
                   MIN(uf_cliente)                                      AS uf,
                   MAX(uasg)                                            AS uasg,
                   COUNT(DISTINCT principio_ativo)                      AS principios,
                   SUM(CASE WHEN numero_controle <> '' THEN 1 ELSE 0 END)     AS itens,
                   SUM(CASE WHEN status='CONCORRENTE' THEN 1 ELSE 0 END)      AS concorrente,
                   SUM(CASE WHEN status='NOSSO' THEN 1 ELSE 0 END)            AS nosso,
                   SUM(CASE WHEN visto=0 AND numero_controle <> '' THEN 1 ELSE 0 END) AS novidades,
                   MAX(data_varredura)                                  AS ultima_varredura
            FROM pncp_cruzamentos
            WHERE {' AND '.join(where)}
            GROUP BY cnpj_orgao
            ORDER BY novidades DESC, concorrente DESC, itens DESC
            LIMIT ?
        """, conn, params=params + [int(limite)])
    finally:
        conn.close()
    return [] if df.empty else df.fillna("").to_dict(orient="records")


# Duas naturezas bem diferentes de dado, e a distinção importa na hora de
# apagar:
#
#   CACHE      resultado de varredura. Some e volta rodando a busca de novo.
#   CONFIG     trabalho manual ou arquivo importado. Apagar significa
#              recadastrar CNPJs ou reimportar planilhas e PDFs.
#
# A tela separa os dois para que ninguém perca a lista de produtos achando que
# está só limpando resultado de busca.
TABELAS_CACHE = {
    "cruzamentos": "pncp_cruzamentos",
    "oportunidades": "pncp_oportunidades",
    "prospeccao": "pncp_prospeccao",
    "pca": "pncp_pca",
    "uasg": "pncp_uasg",
    # Cache de itens (T2.1). pncp_cursor_varredura fica DE FORA de propósito:
    # limpar o cache não pode zerar a cobertura do rodízio.
    "itens_cache": "pncp_itens_cache",
}
TABELAS_CONFIG = {
    "vigilancia": "pncp_vigilancia",
    "produtos": "produtos_prioritarios",
    "reme": "reme_itens",
}
TABELAS_LIMPAVEIS = {**TABELAS_CACHE, **TABELAS_CONFIG}


def contar_dados(db) -> dict:
    """Quantas linhas há em cada tabela — a tela mostra antes de apagar."""
    conn = db.get_connection()
    try:
        def _conta(sql, *p):
            try:
                return int(conn.execute(sql, p).fetchone()[0] or 0)
            except Exception:
                return 0

        por_tabela = {}
        for chave, tabela in TABELAS_LIMPAVEIS.items():
            por_tabela[chave] = _conta(f"SELECT COUNT(*) FROM {tabela}")

        return {
            "por_tabela": por_tabela,
            "cache": {k: v for k, v in por_tabela.items() if k in TABELAS_CACHE},
            "config": {k: v for k, v in por_tabela.items() if k in TABELAS_CONFIG},
            # Mantidos por compatibilidade com a versão anterior da tela.
            "cruzamentos": _conta(
                "SELECT COUNT(*) FROM pncp_cruzamentos WHERE numero_controle <> ''"),
            "alvos": _conta("SELECT COUNT(DISTINCT cnpj_orgao || '|' || principio_ativo) "
                            "FROM pncp_cruzamentos"),
            "uasg": por_tabela.get("uasg", 0),
            "ultima_varredura": (conn.execute(
                "SELECT MAX(data_varredura) FROM pncp_cruzamentos").fetchone() or [""])[0] or "",
        }
    finally:
        conn.close()


def limpar_dados(db, uf: str | None = None, incluir_uasg: bool = False,
                 alvos: list[str] | None = None) -> dict:
    """Apaga dados do PNCP, por tabela.

    `alvos` são chaves de `TABELAS_LIMPAVEIS`. Sem elas, mantém o
    comportamento antigo: cruzamentos (opcionalmente por UF) e, se pedido, o
    cache de UASG.

    O filtro por UF só se aplica aos cruzamentos — as demais tabelas não têm
    recorte de UF que faça sentido isolar.
    """
    if not alvos:
        alvos = ["cruzamentos"] + (["uasg"] if incluir_uasg and not uf else [])
    alvos = [a for a in alvos if a in TABELAS_LIMPAVEIS]
    if not alvos:
        return {"ok": False, "erro": "Nada a apagar.", "removidos": {}}

    removidos: dict[str, int] = {}
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        for chave in alvos:
            tabela = TABELAS_LIMPAVEIS[chave]
            try:
                if chave == "cruzamentos" and uf:
                    cur.execute(f"DELETE FROM {tabela} WHERE uf_cliente=?", (_norm(uf),))
                else:
                    cur.execute(f"DELETE FROM {tabela}")
                removidos[chave] = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
            except Exception as e:
                logger.warning("Não foi possível limpar %s: %s", tabela, e)
                removidos[chave] = 0
        conn.commit()
        invalidar_cache_flags()
    finally:
        conn.close()

    return {
        "ok": True,
        "removidos": removidos,
        "total": sum(removidos.values()),
        # Compatibilidade com a resposta anterior.
        "cruzamentos_removidos": removidos.get("cruzamentos", 0),
        "uasg_removidas": removidos.get("uasg", 0),
    }


def resumo(db, ufs_permitidas: list[str] | None = None,
           clientes_permitidos: list[str] | None = None) -> dict:
    """Contadores do cabeçalho da aba.

    Conta pelo status EFETIVO do olho (o de `carregar_flags`, já com a regra de
    sucessão), e não pelo status bruto das linhas — senão os cards diriam uma
    coisa e os olhos mostrariam outra.
    """
    # Conta em SQL, sobre o ALVO (cnpj × princípio ativo). Antes isto chamava
    # `carregar_flags` inteiro — 5 s para produzir quatro números, e a tela da
    # aba PNCP pagava esse custo a cada abertura.
    #
    # A contagem é por alvo e não por apresentação: o status do alvo é o mais
    # grave entre os achados posteriores ao nosso contrato, que é o mesmo
    # critério do olho quando a apresentação não casa.
    where, params = [], []
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf_cliente", col_cliente="orgao_contrato")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc
    clausula = f"WHERE {' AND '.join(where)}" if where else ""

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.execute(f"SELECT MAX(data_varredura) FROM pncp_cruzamentos {clausula}", params)
        ultima = cur.fetchone()[0] or ""
        # Quantos achados de cada tipo de documento — o empenho é o sinal mais
        # forte (dinheiro efetivamente comprometido) e merece contagem própria.
        sep = " AND " if clausula else " WHERE "
        por_tipo = dict(conn.execute(
            f"SELECT tipo, COUNT(*) FROM pncp_cruzamentos {clausula}{sep}"
            f"numero_controle <> '' GROUP BY tipo", params).fetchall())

        # Status de cada alvo = o mais grave entre os achados POSTERIORES ao
        # nosso contrato. MIN sobre a ordem de gravidade faz isso em SQL.
    finally:
        conn.close()

    # Os cards contam pelas MESMAS flags que pintam os olhos — contar por alvo
    # em SQL seria mais rápido, mas daria número diferente do que a tela mostra
    # (um alvo fica vermelho se qualquer apresentação perdeu; o olho só fica
    # vermelho na apresentação que perdeu). O cache resolve o custo.
    flags = carregar_flags_cache(db, ufs_permitidas)
    por_apresentacao = {k: v for k, v in flags.items() if k.count("|") >= 2}
    considerar = por_apresentacao or flags

    por_status: dict[str, int] = {}
    for f in considerar.values():
        por_status[f["status"]] = por_status.get(f["status"], 0) + 1
    alvos = len(considerar)

    return {
        "por_tipo": {k: v for k, v in por_tipo.items() if k},
        "empenhos": por_tipo.get("Empenho", 0),
        "aberto": por_status.get(STATUS_ABERTO, 0),
        "concorrente": por_status.get(STATUS_CONCORRENTE, 0),
        "nosso": por_status.get(STATUS_NOSSO, 0),
        "indefinido": por_status.get(STATUS_INDEFINIDO, 0),
        "sem_vencedor": por_status.get(STATUS_SEM_VENCEDOR, 0),  # 09/11/2026
        "sem_registro": por_status.get(STATUS_SEM_REGISTRO, 0),
        "sem_itens": por_status.get(STATUS_SEM_ITENS, 0),
        "alvos_monitorados": alvos,
        "ultima_varredura": ultima,
        "disponivel": PNCP_DISPONIVEL,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 4. BUSCA DE UM ITEM — o botão dentro do contrato
# ═════════════════════════════════════════════════════════════════════════════

def varrer_item(db, cnpj: str, principio_ativo: str, dias: int = 730,
                incluir_vencedor: bool = True, precisao: str = "amplo") -> dict:
    """Busca no PNCP um único (órgão × princípio ativo) e grava o resultado.

    É o caminho do botão "Buscar no PNCP" dentro de um contrato: um alvo só,
    então roda de forma síncrona e devolve o status já pronto para pintar o olho.

    A janela padrão é maior (2 anos) do que a da varredura em lote: aqui o custo
    é de uma consulta só, e vale a pena enxergar mais para trás.
    """
    if not PNCP_DISPONIVEL:
        return {"ok": False, "erro": f"Cliente PNCP indisponível: {_IMPORT_ERRO}"}

    cnpj_d = _so_digitos(cnpj)
    pa = _norm(principio_ativo)
    if not cnpj_d or not pa:
        return {"ok": False, "erro": "Informe o CNPJ do órgão e o princípio ativo."}

    # Marco de sucessão deste alvo (data de referência, contratos, vigência).
    #
    # O casamento do princípio ativo é feito em Python, não em SQL: o UPPER do
    # SQLite não remove acentos, então 'ÁCIDO URSODESOXICÓLICO' no banco nunca
    # bateria com o 'ACIDO URSODESOXICOLICO' normalizado — e o alvo apareceria
    # como "sem contrato nosso", perdendo o marco de sucessão.
    conn = db.get_connection()
    try:
        cand = pd.read_sql_query("""
            SELECT cnpj AS cnpj_orgao, principio_ativo, orgao, uf_cliente,
                   contrato, vl_total,
                   COALESCE(vigencia, '')      AS vigencia,
                   COALESCE(data_contrato, '') AS data_contrato
            FROM contratos
            WHERE REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') = ?
        """, conn, params=[cnpj_d])
    finally:
        conn.close()

    if not cand.empty:
        cand = cand[cand["principio_ativo"].map(_norm) == pa]

    if not cand.empty:
        vigencia_max = str(cand["vigencia"].max() or "")
        data_contrato_max = str(cand["data_contrato"].max() or "")
        # Vigente → o marco é o início do contrato (quem entrou desde então).
        # Vencido → o marco é o vencimento (quem nos sucedeu).
        vigente = vigencia_max[:10] >= date.today().isoformat()
        referencia = (data_contrato_max if vigente else vigencia_max)[:10]
        alvo = pd.DataFrame([{
            "cnpj_orgao": cand.iloc[0]["cnpj_orgao"],
            "principio_ativo": pa,
            "orgao": cand.iloc[0]["orgao"],
            "uf_cliente": cand.iloc[0]["uf_cliente"],
            "contratos": ",".join(sorted({str(c) for c in cand["contrato"] if c})),
            "vigencia_max": vigencia_max,
            "data_referencia": referencia,
        }])
    else:
        alvo = pd.DataFrame()

    if alvo.empty:
        # Sem contrato nosso para este par: ainda assim dá para consultar o PNCP,
        # só não existe marco de sucessão — tudo conta como posterior.
        alvo = pd.DataFrame([{
            "cnpj_orgao": cnpj, "principio_ativo": pa, "orgao": "", "uf_cliente": "",
            "contratos": "", "vigencia_max": "", "data_referencia": "",
        }])

    resultado = varrer(db, alvo, dias=dias, incluir_vencedor=incluir_vencedor,
                       precisao=precisao)
    chave = f"{cnpj_d}|{pa}"
    resultado["chave"] = chave
    resultado["flag"] = carregar_flags(db).get(chave)
    return resultado
