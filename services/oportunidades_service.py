"""
Oportunidades — disputas ABERTAS em âmbito nacional.

A diferença para o cruzamento
-----------------------------
`pncp_service` responde "quem me sucedeu nos meus clientes": parte dos nossos
contratos e só olha o CNPJ de cada órgão que já é nosso. Isso deixa de fora
justamente a venda nova — um pregão de RITUXIMABE do Ministério da Saúde não
aparece porque o contrato que temos está numa filial de CNPJ diferente.

Aqui a lógica é invertida: parte do **princípio ativo** e varre o país inteiro,
filtrando por `status=recebendo_proposta`. Não exige contrato prévio em lugar
nenhum — o que importa é que a disputa esteja aberta e seja de algo que
sabemos fornecer.

Por que tabela separada
-----------------------
`pncp_cruzamentos` carrega a regra de sucessão (data de referência, contrato
nosso, apresentação casada) e alimenta o olho. Enfiar aqui achados sem contrato
correspondente quebraria esse cálculo. As duas convivem sem se tocar.
"""
from __future__ import annotations

import logging
import re
import threading
from datetime import date, timedelta
from typing import Callable

import pandas as pd

from .pncp_service import (
    PNCP_DISPONIVEL, _norm, _so_digitos, _data_iso, link_por_controle,
    pa_ignorado, verificar_saude_busca, _RE_PALAVRA, _RE_PALAVRA_HIFEN,
    grupos_de_termos, escopo_sql, registrar_norm_escopo,
)

logger = logging.getLogger("oncoprod.oportunidades")

SEARCH_URL = "https://pncp.gov.br/api/search/"
#: Filtro da própria busca do PNCP: só o que ainda recebe proposta.
STATUS_ABERTO_API = "recebendo_proposta"

#: Chave em app_meta do interruptor do D1 (portão C4, 04/09/2026): "0"
#: desliga a admissão por OBJETO na conferência — o comportamento volta ao
#: da Onda 2.6 (item não casa ⇒ descarta). Ligado por padrão até a primeira
#: varredura do vocabulário inteiro medir a razão objeto/total (~11% de
#: referência). Sem valor gravado = ligado.
META_ACEITA_OBJETO = "pncp_conferencia_aceita_objeto"


def _aceita_objeto_por_padrao(db=None) -> bool:
    """Lê o interruptor do D1 (C4). Ligado quando sem valor, ou valor "1"."""
    try:
        if db is None:
            return True
        v = str(db.get_meta(META_ACEITA_OBJETO, "") or "").strip()
        if not v:
            return True
        return v not in ("0", "false", "False", "nao", "não")
    except Exception:
        return True


def _cliente(db=None):
    if not PNCP_DISPONIVEL:
        raise RuntimeError("Cliente PNCP indisponível.")
    if db is not None:
        # Com banco, injeta o provider de cache de itens (T2.1) — o
        # confirmar_moleculas_nos_itens baixa itens por edital.
        from .pncp_service import _cliente_com_cache
        return _cliente_com_cache(db)
    from pncp_api import PNCPClient          # type: ignore
    return PNCPClient()


class BuscaAbertosFalhou(RuntimeError):
    """A busca de editais em aberto NÃO conseguiu olhar (rede/HTTP).

    CRIADO em 13/11/2026: antes um HTTP != 200 ou uma exceção davam `break` e
    devolviam o que tinha (normalmente nada) — "não consegui olhar" virava
    "não há disputa aberta" para aquela molécula, sem log no caso do HTTP e
    sem contar falha no cliente (a válvula de degradação nunca disparava).
    """


def _contar(client, ok: bool) -> None:
    """Alimenta o contador de degradação do PNCPClient (se o cliente tiver)."""
    try:
        (client._registrar_sucesso if ok else client._registrar_falha)()
    except AttributeError:
        pass


def buscar_abertos(client, keyword: str, ufs: list[str] | None = None,
                   tam_pagina: int = 500, max_paginas: int = 4,
                   truncados: list | None = None) -> list[dict]:
    """Editais recebendo proposta para uma palavra-chave, em todo o país.

    O parâmetro `status` não existe no cliente compartilhado; chamamos a busca
    aqui para não alterar a ferramenta de prospecção.

    13/11/2026: `tam_pagina` 50 -> 500 (o mesmo da Prospecção, validado ao
    vivo em 28/08: a /api/search/ aceita 1000). Com 50×4 a busca parava em
    200 editais por molécula EM SILÊNCIO. O teto agora é avisado em
    `truncados` (lista do chamador) e no log. Falha de rede/HTTP levanta
    `BuscaAbertosFalhou` — nunca vira "nada aberto".
    """
    achados: list[dict] = []
    for pagina in range(1, max_paginas + 1):
        params = {
            "q": keyword,
            "tipos_documento": "edital",
            "status": STATUS_ABERTO_API,
            "ordenacao": "-data",
            "pagina": pagina,
            "tam_pagina": tam_pagina,
        }
        if ufs:
            # Lista → parâmetro repetido (`ufs=SP&ufs=RJ`). String única
            # separada por vírgula devolve 0 na API (medido em 03/09/2026).
            params["ufs"] = list(ufs)
        try:
            resp = client.session.get(SEARCH_URL, params=params, timeout=client.timeout)
        except Exception as e:
            _contar(client, False)
            raise BuscaAbertosFalhou(
                f"PNCP não respondeu ({keyword}, página {pagina}): {e}") from e
        if resp.status_code == 204:          # "sem conteúdo" = nada aberto
            _contar(client, True)
            break
        if resp.status_code != 200:
            _contar(client, False)
            raise BuscaAbertosFalhou(
                f"PNCP devolveu HTTP {resp.status_code} ({keyword}, página {pagina})")
        try:
            payload = resp.json()
        except ValueError as e:
            _contar(client, False)
            raise BuscaAbertosFalhou(f"Resposta ilegível do PNCP ({keyword})") from e
        _contar(client, True)
        itens = (payload or {}).get("items") or []
        if not itens:
            break
        achados.extend(itens)
        if len(itens) < tam_pagina:
            break
        if pagina == max_paginas:
            total = int((payload or {}).get("total") or 0)
            if total > len(achados):
                logger.warning("Oportunidades: busca de %s TRUNCADA — %s de %s editais.",
                               keyword, len(achados), total)
                if truncados is not None:
                    truncados.append(keyword)
    return achados


#: Origens possíveis dos alvos, na ordem em que fazem sentido comercialmente.
FONTE_PRIORITARIOS = "prioritarios"   # o catálogo do que a empresa trabalha
FONTE_CARTEIRA = "carteira"           # o que já fornecemos
FONTE_REME = "reme"                   # o que o SUS lista


#: Termos genéricos demais para servirem de palavra-chave.
#
# `molecula_base` remove o sal, e em alguns medicamentos o sal É o princípio:
# "CARBONATO DE CÁLCIO" vira "CÁLCIO", "GLICONATO DE POTÁSSIO" vira "POTÁSSIO".
# Buscar por esses termos traz qualquer edital de saúde do país — foram eles
# que produziram as maiores listas de ruído (CALCIO: 221 achados, nenhum útil).
GENERICOS = {
    "CALCIO", "POTASSIO", "SODIO", "MAGNESIO", "ZINCO", "FERRO", "GLICOSE",
    "AGUA", "AGUA PARA INJETAVEIS", "BICARBONATO", "CLORETO", "FOSFATO",
    "SULFATO", "OXIGENIO", "AR COMPRIMIDO", "SORO", "ALCOOL", "IODO",
}


def moleculas_alvo(db, apenas_vigentes: bool = False, limite: int = 2000,
                   fonte: str = "auto", ufs: list[str] | None = None) -> list[str]:
    """Princípios ativos a vigiar.

    Com a lista de produtos prioritários importada, ela manda — é o catálogo do
    que a empresa realmente trabalha, e inclui o que ainda não vendemos em
    lugar nenhum. Sem ela, cai para a carteira de contratos mais a REME, que
    era o comportamento anterior.
    """
    conn = db.get_connection()
    try:
        prioritarios: set[str] = set()
        if fonte in ("auto", FONTE_PRIORITARIOS):
            try:
                prioritarios = {_norm(r[0]) for r in conn.execute(
                    "SELECT DISTINCT molecula FROM produtos_prioritarios "
                    "WHERE monitorar = 1 AND molecula <> ''")}
            except Exception:
                prioritarios = set()
        if prioritarios and fonte in ("auto", FONTE_PRIORITARIOS):
            return _filtrar(prioritarios)[:limite]

        # Cada fonte isolada. Antes, qualquer valor diferente de 'prioritarios'
        # caía no MESMO conjunto (contratos + REME juntos), então escolher
        # "nossos contratos" trazia a REME junto — o número na tela não batia
        # com o que ia ser varrido. O Luiz pediu as fontes separadas em
        # 11/09/2026, como já eram na Prospecção.
        base: set[str] = set()
        if fonte in ("auto", FONTE_CARTEIRA):
            where = "TRIM(COALESCE(principio_ativo,'')) <> ''"
            params: list = []
            if apenas_vigentes:
                # CORRIGIDO em 07/12/2026 (Fase 2B): era DATE('now','-24 months'),
                # que é UTC: das 21h à meia-noite o corte já andava um dia. A data
                # vem de fora (o `hoje` LOCAL), como no resto deste arquivo.
                where += " AND DATE(COALESCE(vigencia,'')) >= DATE(?, '-24 months')"
                params.append(date.today().isoformat())
            if ufs:
                marcas = ",".join("?" * len(ufs))
                where += f" AND UPPER(COALESCE(uf_cliente,'')) IN ({marcas})"
                params += [_norm(u) for u in ufs]
            base |= {_norm(r[0]) for r in conn.execute(
                f"SELECT DISTINCT principio_ativo FROM contratos WHERE {where}", params)}
        if fonte in ("auto", FONTE_REME):
            try:
                base |= {_norm(r[0]) for r in conn.execute(
                    "SELECT DISTINCT dcb_base FROM reme_itens WHERE dcb_base <> ''")}
            except Exception:
                pass
        if fonte == FONTE_PRIORITARIOS:
            base = prioritarios
    finally:
        conn.close()
    return _filtrar(base)[:limite]


def contagens_por_fonte(db, ufs: list[str] | None = None) -> dict:
    """Quantas moléculas cada fonte ofereceria — a tela mostra antes de varrer.

    Espelha `prospeccao_service.contagens_por_fonte`: o usuário precisa saber o
    tamanho da varredura ANTES de disparar, porque cada molécula é uma consulta
    ao PNCP.
    """
    saida = {}
    for f in (FONTE_CARTEIRA, FONTE_PRIORITARIOS, FONTE_REME):
        try:
            saida[f] = len(moleculas_alvo(db, fonte=f, ufs=ufs, limite=100000))
        except Exception as e:
            logger.warning("Contagem da fonte '%s' indisponível: %s", f, e)
            saida[f] = 0
    return saida


def _filtrar(moleculas) -> list[str]:
    """Descarta o que não serve como palavra-chave.

    Três motivos: curto demais, genérico demais (o sal virou o princípio), ou
    não é medicamento — "MAT MED" é material médico, que não trabalhamos.
    """
    return sorted({m for m in moleculas
                   if len(m) >= 5 and m not in GENERICOS and not pa_ignorado(m)})


def fonte_dos_alvos(db) -> dict:
    """De onde sairão os alvos e quantos são — para a tela explicar."""
    conn = db.get_connection()
    try:
        try:
            n = conn.execute(
                "SELECT COUNT(DISTINCT molecula) FROM produtos_prioritarios "
                "WHERE monitorar = 1 AND molecula <> ''").fetchone()[0] or 0
        except Exception:
            n = 0
    finally:
        conn.close()
    if n:
        return {"fonte": FONTE_PRIORITARIOS, "moleculas": n,
                "descricao": "lista de produtos prioritários"}
    return {"fonte": FONTE_CARTEIRA, "moleculas": len(moleculas_alvo(db)),
            "descricao": "carteira de contratos + REME"}


def _contexto_comercial(db) -> tuple[set, set]:
    """(CNPJs onde já somos fornecedores, pares CNPJ+molécula que já fornecemos)."""
    conn = db.get_connection()
    try:
        df = pd.read_sql_query("""
            SELECT DISTINCT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') AS c,
                   UPPER(TRIM(principio_ativo)) AS pa
            FROM contratos WHERE TRIM(COALESCE(cnpj,'')) <> ''
        """, conn)
    except Exception:
        return set(), set()
    finally:
        conn.close()
    if df.empty:
        return set(), set()
    clientes = set(df["c"])
    pares = {(c, _norm(p)) for c, p in zip(df["c"], df["pa"])}
    return clientes, pares


def _completar_numeros_do_item(linha: dict, item: dict) -> None:
    """Leva quantidade e preço do ITEM casado para a linha já montada.

    POR QUE ESCREVE NOS CAMPOS FINAIS (06/10/2026)
    ----------------------------------------------
    A conferência roda DEPOIS do construtor da linha (`prospeccao_service.
    _linha`), que já fechou `quantidade`/`preco_unitario`/`valor_total` a
    partir da BUSCA — e a busca do PNCP não devolve número de item nenhum.
    Escrever nos `_`-prefixados que o construtor lê (`_quantidade`,
    `_preco_unitario`) não teria efeito: quando chegamos aqui, ele já passou.

    O defeito que isto corrige: a conferência baixava o item COM quantidade e
    preço, usava só a descrição para confirmar a molécula e descartava os
    números. Medido em 06/10/2026: das 22.336 linhas com `confirmado_por=
    'item'`, ZERO tinham quantidade ou valor — enquanto o item do PNCP trazia
    9.720 unidades a R$ 324,62 (PONATINIBE/CE). Família `silencio_da_fonte`:
    o dado foi visto e jogado fora, e o 0 passou por "o órgão não informou".

    DUAS TRAVAS
    -----------
    · só preenche campo ZERADO — valor HOMOLOGADO (preço que o concorrente
      praticou de verdade) nunca é sobrescrito por estimativa de edital;
    · só mexe em chave que a linha JÁ TEM — Prospecção e Oportunidades têm
      formatos diferentes (`_COLS`), e inventar chave aqui sujaria o INSERT.
    Campo ausente ou não-numérico no item fica como está. Nada é calculado:
    `valorTotal` vazio NÃO vira quantidade × unitário — isso seria estimativa
    nossa passando por dado do edital.
    """
    for destino, origem in (("quantidade", "quantidade"),
                            ("preco_unitario", "valorUnitarioEstimado"),
                            ("valor_total", "valorTotal"),
                            ("valor_estimado", "valorTotal")):
        if destino not in linha:
            continue
        try:
            if float(linha.get(destino) or 0) > 0:
                continue
            valor = float(item.get(origem) or 0)
        except (TypeError, ValueError):
            continue
        if valor > 0:
            linha[destino] = valor


def confirmar_moleculas_nos_itens(client, candidatos: dict, edital_de, molecula_de,
                                  progresso=None, max_workers: int = 8,
                                  descartes: list | None = None,
                                  db_aceita_objeto: Callable | None = None) -> dict:
    """Mantém só os achados cuja molécula aparece nos ITENS do edital.

    A busca do PNCP é por relevância difusa: procurando ABATACEPTE ela devolve
    "aquisição de medicamentos diversos" e até credenciamento de serviços. Numa
    medição sobre 12.326 achados, **99% não citavam o princípio ativo** no
    título nem no objeto.

    A lista de itens é o que resolve — e é ela que a busca indexa, então o
    medicamento costuma estar lá mesmo quando o objeto é genérico. Baixamos os
    itens **uma vez por edital** (1.838 requisições para aqueles 12.326 pares),
    e conferimos todas as moléculas candidatas daquele edital de uma vez.

    REGRA DE CONFIRMAÇÃO (04/09/2026, três defeitos corrigidos juntos):
      · D1 — item mudo: 3 dos 5.393 editais com itens no cache não citam a
        molécula em item NENHUM (o caso BARRO/CE tem um único item "LOTE ÚNICO
        - MEDICAMENTO"; a molécula está só no objeto). Aceitar também quando a
        molécula casa no `objeto`/`titulo` da própria linha (que o chamador já
        tem — custa zero requisição). Cada linha confirmada grava
        `confirmado_por`: "item", "objeto" ou "sem_leitura".
      · D2 — grafia: `GOVITECANA` não é substring de `GOVITECAN`. A régua
        tolera prefixo (menor com ≥ 8 caracteres; ver `bate_grupo_tolerante`
        em pncp_service.py — mesma função que o cliente do MatchMode.ITENS usa
        desde a correção do D4).
      · D3 — combinação `;`/`+`: o `molecula.split()` anterior separava só por
        espaço e `BUDESONIDA;FUMARATO...` virava o token impossível
        `BUDESONIDA;FUMARATO` — 12% do vocabulário (57 das 473 moléculas
        prioritárias) devolvia zero por construção. Agora a molécula passa por
        `grupos_de_uma_molecula` (";" e "+" E; a vírgula é PARTE do nome — o
        vocabulário tem "VACINA DENGUE 1, 2, 3 E 4", que não pode virar
        grupo-OU). É irmã de `grupos_de_termos` (vírgula = OU), usada onde o
        texto é livre.

    `edital_de` e `molecula_de` extraem essas duas informações da chave do
    dicionário. Existem porque a Prospecção usa uma chave de três partes
    (edital, molécula, órgão) e o resto da lógica é idêntico — duplicar isto
    seria pedir para as duas telas divergirem com o tempo.

    `descartes` (rastro do critério 6): lista opcional do chamador onde cada
    par descartado entra como dict {numero_controle, principio_ativo, motivo}.
    A tela passa a dizer O QUE foi descartado e por quê — "descartou 1 de 1"
    sem detalhe foi o que deixou este defeito meses invisível.

    PORTÃO C4 (04/09/2026): a admissão por OBJETO (D1) é a única mudança
    desta onda que ainda não tem medição larga (o cache não guarda o objeto).
    Ela roda atrás de `CONFERENCIA_ACEITA_OBJETO` (app_meta, ligado por
    padrão): se a primeira varredura do vocabulário inteiro passar muito de
    ~11% de linhas `confirmado_por='objeto'`, desliga-se a chave e o D1 sai
    de cena SEM reverter a onda. Desligada, o comportamento volta ao da
    Onda 2.6: item não casa ⇒ descarta (o objeto/título não é consultado).
    """
    from concurrent.futures import ThreadPoolExecutor

    from .pncp_service import grupos_de_uma_molecula, bate_grupo_tolerante
    from .item_nao_medicamento import item_nao_e_medicamento

    # Interruptor do D1 (portão C4): lido uma vez por chamada (não por
    # tarefa). `db_aceita_objeto` é um callable sem argumentos; quem chama
    # sem banco passa `_aceita_objeto_por_padrao` com o db. O padrão é
    # LIGADO (sem callable = ligado).
    aceita_objeto = True
    if db_aceita_objeto is not None:
        try:
            aceita_objeto = db_aceita_objeto()
        except Exception:
            aceita_objeto = True

    # Um edital pode ter sido devolvido por várias moléculas; agrupa para não
    # baixar os mesmos itens repetidas vezes.
    por_edital: dict[str, list[tuple]] = {}
    for chave, linha in candidatos.items():
        por_edital.setdefault(edital_de(chave), []).append(
            (molecula_de(chave), linha, chave))

    total = len(por_edital)
    feitos = [0]
    trava = threading.Lock()

    def _tarefa(par):
        controle, pares = par
        cnpj, ano, seq = _partes_do_controle(controle)
        falhou_rede = False
        itens: list = []
        if cnpj and ano and seq:
            try:
                itens = client.listar_itens(cnpj, ano, seq) or []
            except Exception:
                # Falha de rede ao listar os itens NÃO é "o edital não tem o
                # item" — é "não consegui ver". Descartar aqui repetiria o
                # falso-negativo do `except: return []` (Onda 2.6): o achado
                # legítimo sumiria por uma conexão que caiu. Quem decide é o
                # chamador (ver abaixo).
                falhou_rede = True
                itens = []
        # P1 (04/09/2026 — desempenho): cada texto é normalizado e
        # TOKENIZADO uma única vez, antes do laço de moléculas — a régua
        # antiga re-normalizava e re-tokenizava a mesma descrição a cada par
        # (28x mais lenta, medida; ver scripts/benchmark_conferencia.py).
        # Cada entrada é (texto_norm, palavras, palavras_h) — as duas visões
        # que `bate_grupo_tolerante` usa; `_tokenizar` vem de pncp_service.
        def _preparar(texto_norm: str):
            return (texto_norm,
                    _RE_PALAVRA.findall(texto_norm),
                    _RE_PALAVRA_HIFEN.findall(texto_norm))

        # 09/12/2026: item que NÃO é medicamento (antibiograma, reagente, exame,
        # veterinário, serviço) não confirma molécula — o pregão 4814/2026 da
        # EBSERH-CE (materiais de laboratório) entrava por "Antibiograma
        # princípio ativo: ciprofloxacino". Texto vazio mantém o ÍNDICE
        # alinhado com `itens` (usado em `_completar_numeros_do_item`) e nunca
        # casa (`_casa` exige texto). Régua única: item_nao_medicamento.py.
        descricoes = [
            _preparar("" if item_nao_e_medicamento(
                i.get("descricao"), i.get("materialOuServico") or "M")
                else _norm(i.get("descricao")))
            for i in itens]
        # O objeto/título já estão na mão, na própria linha (D1). O título
        # entra com peso menor que o objeto — é só um resumo do objeto.
        corpos = [_preparar(_norm(linha.get("objeto"))) for _, linha, _ in pares]
        titulos = [_preparar(_norm(linha.get("titulo"))) for _, linha, _ in pares]

        def _casa(tt, grupos) -> bool:
            """Texto já normalizado + palavras pré-tokenizadas (P1)."""
            texto, palavras, palavras_h = tt
            return bool(texto) and bate_grupo_tolerante(
                texto, grupos, palavras=palavras, palavras_h=palavras_h,
                ja_normalizado=True)

        # Oito threads incrementando o mesmo contador perdem atualizações sem
        # a trava, e a barra de progresso trava num número menor que o real.
        with trava:
            feitos[0] += 1
            atual = feitos[0]
        if progresso and atual % 25 == 0:
            progresso(f"Conferindo itens ({atual}/{total})", atual, total)

        confirmados = []
        # P2 (04/09/2026): `enumerate` traz o índice de graça — o
        # `pares.index((molecula, linha, chave))` anterior era O(n²) com
        # comparação de dict inteiro por passo, no ramo mais comum.
        for idx, (molecula, linha, chave) in enumerate(pares):
            grupos = grupos_de_uma_molecula(molecula)
            if not grupos:
                linha["descricao_item"] = ""
                linha["confirmado_por"] = "sem_leitura"
                confirmados.append((chave, linha))
                continue
            # O ÍNDICE (e não só o texto) porque é por ele que se volta ao
            # dict do item para pegar quantidade e preço — ver
            # `_completar_numeros_do_item`.
            i_achou = next((k for k, tt in enumerate(descricoes)
                            if _casa(tt, grupos)), None)
            if i_achou is not None:
                linha["descricao_item"] = descricoes[i_achou][0][:300]
                linha["confirmado_por"] = "item"
                _completar_numeros_do_item(linha, itens[i_achou])
                confirmados.append((chave, linha))
            elif itens and not falhou_rede:
                # Listou e o item NÃO está entre os itens legíveis. Com o D1
                # ligado, cai para o objeto/título — o edital pode ser da
                # família dos 3 que não citam a molécula em item nenhum (o
                # Trodelvy de BARRO/CE). Desligado (C4), descarta como a
                # Onda 2.6 fazia.
                if aceita_objeto:
                    if _casa(corpos[idx], grupos):
                        linha["descricao_item"] = ""
                        linha["confirmado_por"] = "objeto"
                        confirmados.append((chave, linha))
                        continue
                    if _casa(titulos[idx], grupos):
                        linha["descricao_item"] = ""
                        linha["confirmado_por"] = "objeto"
                        confirmados.append((chave, linha))
                        continue
                # Nem item nem objeto/título: não é o medicamento (a busca é
                # difusa). Pode descartar.
                if descartes is not None:
                    descartes.append({
                        "numero_controle": linha.get("numero_controle", controle),
                        "principio_ativo": molecula,
                        # 19/11/2026: o texto dizia "item sem leitura" — mas aqui os
                        # itens FORAM lidos; nenhum cita a molécula (o Luiz leu como erro).
                        "motivo": "os itens do edital foram lidos e nenhum cita a "
                                  "molécula; objeto/título também não",
                    })
            elif falhou_rede:
                # Não conseguiu nem listar: mantém o par SEM confirmação em
                # vez de descartar — o achado veio da busca e custou
                # requisição; jogá-lo fora por uma falha de rede é o erro que
                # o conserto 1 da Onda 2.6 eliminou.
                linha["descricao_item"] = ""
                linha["confirmado_por"] = "sem_leitura"
                confirmados.append((chave, linha))
            else:
                # listar_itens devolveu [] sem exceção (lista vazia legítima
                # ou edital sem itens publicados). Com o D1 ligado, o
                # objeto/título decide; desligado (C4), descarta como hoje.
                if aceita_objeto:
                    if _casa(corpos[idx], grupos):
                        linha["descricao_item"] = ""
                        linha["confirmado_por"] = "objeto"
                        confirmados.append((chave, linha))
                        continue
                    if _casa(titulos[idx], grupos):
                        linha["descricao_item"] = ""
                        linha["confirmado_por"] = "objeto"
                        confirmados.append((chave, linha))
                        continue
                if descartes is not None:
                    descartes.append({
                        "numero_controle": linha.get("numero_controle", controle),
                        "principio_ativo": molecula,
                        "motivo": "sem itens legíveis e objeto/título não cita "
                                  "a molécula",
                    })
        return confirmados

    saida: dict = {}
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        for lote in pool.map(_tarefa, list(por_edital.items())):
            for chave, linha in lote:
                saida[chave] = linha
    return saida


def _confirmar_nos_itens(client, candidatos: dict, progresso=None,
                         max_workers: int = 8, db=None,
                         descartes: list | None = None) -> dict:
    """Atalho para as chaves (edital, molécula) usadas nesta tela.

    `descartes` PRECISA ser repassado. Ele foi acrescentado em
    `confirmar_moleculas_nos_itens` (rastro do critério 6) e no chamador em
    `varrer`, mas não neste atalho do meio: a varredura de Oportunidades
    quebrava com TypeError assim que "conferir itens" estava ligado — e só
    nesse caminho, então os testes que não ligavam a conferência passavam.
    """
    return confirmar_moleculas_nos_itens(
        client, candidatos, edital_de=lambda k: k[0], molecula_de=lambda k: k[1],
        progresso=progresso, max_workers=max_workers, descartes=descartes,
        db_aceita_objeto=(lambda: _aceita_objeto_por_padrao(db)) if db else None)


def _partes_do_controle(controle: str):
    """'08778268000160-1-000322/2026' → (cnpj, ano, sequencial sem zeros)."""
    import re
    m = re.match(r"^(\d{14})-\d+-(\d+)/(\d{4})", str(controle or "").strip())
    if not m:
        return "", "", ""
    return m.group(1), m.group(3), (m.group(2).lstrip("0") or "0")


_COLS = ["numero_controle", "principio_ativo", "titulo", "objeto", "cnpj_orgao",
         "orgao", "unidade", "uasg", "uf", "municipio", "modalidade", "situacao",
         "abertura_proposta", "encerramento_proposta", "data_publicacao",
         "valor_estimado", "link", "ja_cliente", "ja_fornecemos", "descricao_item",
         "confirmado_por"]


def varrer(db, moleculas: list[str] | None = None, ufs: list[str] | None = None,
           apenas_vigentes: bool = False, limite_moleculas: int = 400,
           confirmar_itens: bool = True, progresso=None, cancelado=None,
           fonte: str = "auto") -> dict:
    """Varre o país por disputas abertas das moléculas informadas.

    Duas fases. A primeira faz uma requisição por molécula, com o filtro
    `status=recebendo_proposta` aplicado pelo próprio PNCP. A segunda abre os
    itens de cada edital encontrado e **confirma** que a molécula está lá —
    sem isso, 99% do que a busca devolve é ruído de relevância.

    `confirmar_itens=False` pula a conferência: mais rápido, muito mais sujo.

    `cancelado` é consultada entre moléculas. O que já veio é gravado — parar
    não deve custar as requisições que já foram pagas.
    """
    parar = cancelado if callable(cancelado) else (lambda: False)
    if not PNCP_DISPONIVEL:
        return {"ok": False, "erro": "Cliente PNCP indisponível.", "achados": 0}

    # Canário de contrato (T1.2): mudança silenciosa de estrutura na
    # /api/search/ não pode devolver "0 achados" — falha ruidoso.
    saude = verificar_saude_busca(db)
    if not saude.get("ok"):
        return {"ok": False, "erro": f"Canário do contrato PNCP falhou: {saude.get('erro', '')}",
                "achados": 0, "canario": saude}

    # Moléculas vindas da tela chegam como o usuário digitou; normaliza para
    # que a conferência nos itens compare maçã com maçã.
    digitadas = bool(moleculas)
    # `fonte` decide de onde saem as moléculas quando nenhuma foi digitada —
    # e respeita as UFs escolhidas (pedido do Luiz, 11/09/2026: varrer só o que
    # temos contrato NAS MINHAS UFs). Digitar molécula continua tendo
    # precedência sobre a fonte.
    alvos = [_norm(m) for m in
             (moleculas or moleculas_alvo(db, apenas_vigentes, fonte=fonte, ufs=ufs))
             if m]
    pedidas = len(alvos)
    cortadas: list[str] = []
    if not digitadas and pedidas > int(limite_moleculas or 0) > 0:
        # Mesmo defeito da Prospecção (10/09/2026): a lista sai ORDENADA, o
        # corte é alfabético e não é rodízio — some sempre o mesmo fim do
        # catálogo. Cortar tudo bem; cortar em silêncio, não.
        cortadas = alvos[int(limite_moleculas):]
        logger.warning(
            "OPORTUNIDADES: catálogo tem %s moléculas e o limite é %s — %s NÃO serão "
            "consultadas (corte alfabético, da %r em diante).",
            pedidas, limite_moleculas, len(cortadas), cortadas[0])
        alvos = alvos[:int(limite_moleculas)]
    elif digitadas:
        # Quem digitou N substâncias pediu as N.
        pass
    if not alvos:
        return {"ok": True, "achados": 0, "moleculas": 0, "novas": 0}

    clientes, pares = _contexto_comercial(db)
    hoje = date.today().isoformat()
    linhas: dict[tuple, dict] = {}
    brutos = 0
    interrompido = False
    falhas_busca: list[str] = []
    truncados: list[str] = []

    with _cliente(db) as client:
        for i, m in enumerate(alvos, start=1):
            if parar():
                interrompido = True
                if progresso:
                    progresso(f"Cancelado em {i - 1}/{len(alvos)}", i - 1, len(alvos))
                break
            # API degradada (timeouts/erros em série): aborta com aviso em vez
            # de queimar ~30s por chamada contra um PNCP instável (03/09/2026).
            if client.degradado:
                interrompido = True
                if progresso:
                    progresso(
                        f"{client.falhas_consecutivas} falhas de rede consecutivas — "
                        f"API do PNCP instável. ABORTADO; tente de novo em alguns minutos.",
                        i - 1, len(alvos))
                break
            if progresso:
                progresso(f"Buscando {m}", i, len(alvos))
            try:
                encontrados = buscar_abertos(client, m, ufs, truncados=truncados)
            except BuscaAbertosFalhou as e:
                # Não olhou ≠ não existe: registra e segue; a rodada sai como
                # INCOMPLETA (a tela avisa e a rotina diária tenta de novo).
                logger.warning("Oportunidades: %s", e)
                falhas_busca.append(f"{m}: {e}")
                continue
            for it in encontrados:
                controle = str(it.get("numero_controle_pncp") or "")
                if not controle:
                    continue
                fim = _data_iso(it.get("data_fim_vigencia"))
                # A API já filtra por status, mas conferimos a data: um edital
                # com prazo vencido não é oportunidade.
                if fim and fim < hoje:
                    continue
                cnpj = _so_digitos(it.get("orgao_cnpj"))
                linhas[(controle, m)] = {
                    "numero_controle": controle,
                    "principio_ativo": m,
                    "titulo": str(it.get("title") or "")[:300],
                    "objeto": str(it.get("description") or "")[:1000],
                    "cnpj_orgao": cnpj,
                    "orgao": str(it.get("orgao_nome") or ""),
                    "unidade": str(it.get("unidade_nome") or ""),
                    "uasg": _so_digitos(it.get("unidade_codigo")),
                    "uf": _norm(it.get("uf")),
                    "municipio": str(it.get("municipio_nome") or ""),
                    "modalidade": str(it.get("modalidade_licitacao_nome") or ""),
                    "situacao": str(it.get("situacao_nome") or ""),
                    "abertura_proposta": _data_iso(it.get("data_inicio_vigencia")),
                    "encerramento_proposta": fim,
                    "data_publicacao": _data_iso(it.get("data_publicacao_pncp")),
                    "valor_estimado": float(it.get("valor_global") or 0),
                    "link": link_por_controle(controle, "Edital"),
                    "ja_cliente": 1 if cnpj in clientes else 0,
                    "ja_fornecemos": 1 if (cnpj, m) in pares else 0,
                    "descricao_item": "",
                    "confirmado_por": "",
                }

        brutos = len(linhas)
        descartes: list = []
        if confirmar_itens and linhas and not interrompido:
            if progresso:
                progresso("Conferindo itens dos editais…", len(alvos), len(alvos))
            # Rastro (critério 6): `descartes` entra como lista do chamador —
            # cada par descartado sai com controle + molécula + motivo.
            linhas = _confirmar_nos_itens(client, linhas, progresso,
                                          descartes=descartes, db=db)

    # Se a rodada NÃO completou, a limpeza do que venceu fica para a próxima.
    # Um acervo esvaziado por uma rodada que abortou é indistinguível de "não
    # há oportunidade nenhuma" — e foi assim que a aba amanheceu zerada em
    # 10/09/2026. Apagar exige ter olhado.
    r = _persistir(db, list(linhas.values()), len(alvos),
                   limpar_vencidas=not interrompido)
    r["brutos"] = brutos
    r["moleculas_pedidas"] = pedidas
    r["moleculas_cortadas"] = len(cortadas)
    r["lista_truncada"] = bool(cortadas)
    r["primeira_cortada"] = cortadas[0] if cortadas else ""
    r["exemplos_cortados"] = cortadas[:8]
    r["descartados"] = brutos - len(linhas)
    r["descartados_detalhe"] = descartes
    r["cancelado"] = interrompido
    r["falhas_busca"] = len(falhas_busca)
    r["falhas_busca_exemplos"] = falhas_busca[:8]
    r["moleculas_truncadas"] = truncados[:20]
    return r


def _persistir(db, linhas: list[dict], qtd_moleculas: int,
               hoje: str | None = None, limpar_vencidas: bool = True) -> dict:
    """Grava preservando `primeira_vez_em` e o que já foi lido.

    `hoje` é a data de NEGÓCIO no fuso do host (America/Sao_Paulo), injetável
    para teste. Proibido DATE('now') aqui (Frente 2, 08/09/2026): o SQLite
    resolve em UTC e, entre 21h e 00h BRT, DATE('now') já é AMANHÃ — o DELETE
    abaixo apagaria o que encerra HOJE, o mais acionável da aba.
    """
    hoje = hoje or date.today().isoformat()
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        conhecidos = {(r[0], r[1]) for r in cur.execute(
            "SELECT numero_controle, principio_ativo FROM pncp_oportunidades")}

        # Remove o que fechou o prazo HÁ MAIS DE DOIS DIAS — deixa a tela só
        # com o acionável, com uma margem deliberada (Frente 2): um edital que
        # encerrou ONTEM ainda tem valor de referência de preço e de
        # concorrente; apagá-lo no minuto seguinte ao prazo não tem ganho e
        # tem risco. O limite é o `hoje` LOCAL menos 2 dias, nunca DATE('now').
        margem = (date.fromisoformat(hoje) - timedelta(days=2)).isoformat()
        if limpar_vencidas:
            cur.execute("DELETE FROM pncp_oportunidades "
                        "WHERE encerramento_proposta <> '' AND encerramento_proposta < ?",
                        (margem,))
        else:
            logger.warning("OPORTUNIDADES: rodada incompleta — a limpeza do que venceu "
                           "NÃO foi feita. O acervo antigo fica de pé até uma rodada "
                           "completa acontecer.")

        novas = sum(1 for l in linhas
                    if (l["numero_controle"], l["principio_ativo"]) not in conhecidos)
        if linhas:
            marcas = ", ".join("?" * len(_COLS))
            atualiza = ", ".join(f"{c}=excluded.{c}" for c in _COLS
                                 if c not in ("numero_controle", "principio_ativo"))
            cur.executemany(
                f"INSERT INTO pncp_oportunidades ({', '.join(_COLS)}) VALUES ({marcas}) "
                f"ON CONFLICT(numero_controle, principio_ativo) DO UPDATE SET "
                f"{atualiza}, data_varredura=CURRENT_TIMESTAMP",
                [[l[c] for c in _COLS] for l in linhas])
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "achados": len(linhas), "novas": novas,
            "moleculas": qtd_moleculas}


# ── Leitura ─────────────────────────────────────────────────────────────────

#: Campos de filtro aceitos por `carregar`/`resumo`/`contar` da aba
#  Oportunidades. Manter em UM lugar para a contagem dos cartões nunca divergir
#  da listagem (Defeito 3, 08/09/2026).
_FILTROS = ("uf", "principio_ativo", "apenas_clientes", "dias_max",
            "ufs_permitidas")


def _ufs_do_filtro(uf) -> list[str]:
    """Aceita 'CE', 'CE;BA;PE', 'CE, BA' ou uma lista — devolve UFs normalizadas.

    A tela mandava UMA UF por vez, num campo de texto. O Luiz pediu em
    11/09/2026 para escolher várias de uma vez, como já era na Prospecção:
    o setor dele é um bloco de estados, e filtrar um por um não responde
    "o que está aberto no MEU setor".

    Separadores aceitos: ';' (o que o frontend manda), ',' e espaço.
    """
    if uf is None or uf == "":
        return []
    bruto = uf if isinstance(uf, (list, tuple, set)) else re.split(r"[;,\s]+", str(uf))
    vistas, saida = set(), []
    for u in bruto:
        n = _norm(u)
        if n and n not in vistas:
            vistas.add(n)
            saida.append(n)
    return saida


#: Teto por bloco de IN(...). O SQLite tem limite de variáveis por consulta
#: (999 nas versões antigas); a REME sozinha já tem 620 moléculas, então o IN
#: é quebrado em blocos unidos por OR em vez de estourar em produção.
_MAX_POR_BLOCO = 400


def _clausula_em_blocos(coluna: str, valores: list[str]) -> tuple[str, list]:
    """`coluna IN (...) OR coluna IN (...)` — seguro para listas grandes."""
    partes, params = [], []
    for i in range(0, len(valores), _MAX_POR_BLOCO):
        bloco = valores[i:i + _MAX_POR_BLOCO]
        partes.append(f"{coluna} IN ({','.join('?' * len(bloco))})")
        params += bloco
    return "(" + " OR ".join(partes) + ")", params


def _where_oportunidades(uf=None, principio_ativo=None, apenas_clientes=False,
                         dias_max=None, ufs_permitidas=None,
                         hoje: str | None = None,
                         moleculas_da_fonte=None, esferas=None,
                         clientes_permitidos=None):
    """Monta (where_list, params) COMUM à listagem e ao resumo.

    `principio_ativo` usa `grupos_de_termos` (","=moléculas/OU, ";"ou"+"=
    combinação/E) — idêntico ao da Prospecção. Antes era um único "contém";
    com 2+ moléculas o filtro não casava e a tela exibia a base inteira
    (Defeito 4, 08/09/2026).

    `hoje` (Frente 2, 08/09/2026) é a data de NEGÓCIO local, injetável para
    teste — o SQLite DATE('now') resolve em UTC e, entre 21h e 00h BRT, já é
    amanhã: um edital que encerra HOJE seria escondido da listagem.
    """
    hoje = hoje or date.today().isoformat()
    where = ["(encerramento_proposta = '' OR encerramento_proposta >= ?)"]
    params: list = [hoje]
    ufs_pedidas = _ufs_do_filtro(uf)
    if ufs_pedidas:
        marcas = ",".join("?" * len(ufs_pedidas))
        where.append(f"uf IN ({marcas})")
        params += ufs_pedidas
    if principio_ativo:
        grupos = grupos_de_termos(principio_ativo)
        if grupos:
            ou_partes = []
            for grupo in grupos:
                e_partes = []
                for t in grupo:
                    e_partes.append("UPPER(principio_ativo) LIKE ?")
                    params.append(f"%{t}%")
                ou_partes.append("(" + " AND ".join(e_partes) + ")")
            where.append("(" + " OR ".join(ou_partes) + ")")
    if apenas_clientes:
        where.append("ja_cliente = 1")
    if dias_max:
        where.append("encerramento_proposta <= date(?, ?)")
        params += [hoje, f"+{int(dias_max)} days"]
    # Regra única de escopo (CORRIGIDO em 04/12/2026): `if ufs_permitidas:`
    # deixava o consultor sem UF ([]) ver o país inteiro. Quem executa precisa
    # de `registrar_norm_escopo(conn)` (o cliente casa pelo nome normalizado).
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf", col_cliente="orgao")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc
    # Filtro de ORIGEM na LISTAGEM (pedido do Luiz, 11/09/2026: "o filtro para
    # ver os lançamentos pode seguir também"). Restringe as disputas às
    # moléculas daquela origem — "o que está aberto, das moléculas que eu já
    # vendo no meu setor". Lista vazia é DIFERENTE de None: None = sem filtro;
    # vazia = a origem não tem molécula nenhuma, então nada casa (dizer o
    # contrário mostraria a base inteira como se fosse o recorte pedido).
    if moleculas_da_fonte is not None:
        if not moleculas_da_fonte:
            where.append("1 = 0")
        else:
            clausula, p = _clausula_em_blocos(
                "UPPER(TRIM(principio_ativo))", [_norm(m) for m in moleculas_da_fonte])
            where.append(clausula)
            params += p
    # Esfera do órgão publicador (Município/Estado/União) — 30/10/2026.
    if esferas:
        from services import esfera_orgao
        frag_esf, p_esf = esfera_orgao.filtro_sql("cnpj_orgao", esferas)
        if frag_esf:
            where.append(frag_esf)
            params += p_esf
    return where, params


def moleculas_da_fonte(db, fonte: str | None, ufs=None) -> list[str] | None:
    """Moléculas da origem escolhida, para filtrar a LISTAGEM.

    `None` (ou 'auto'/'') = sem filtro de origem: a listagem mostra tudo. Só
    uma origem explícita recorta — senão o usuário perderia a visão geral sem
    perceber.
    """
    if not fonte or fonte == "auto":
        return None
    try:
        return moleculas_alvo(db, fonte=fonte, ufs=ufs, limite=100000)
    except Exception as e:
        logger.warning("Origem '%s' indisponível para a listagem: %s", fonte, e)
        return None


def contar(db, uf=None, principio_ativo=None, apenas_clientes=False,
           dias_max=None, ufs_permitidas=None, hoje: str | None = None,
           fonte: str | None = None, esferas=None, clientes_permitidos=None) -> int:
    """Total REAL de linhas que os filtros alcançam (sem LIMIT).

    A listagem corta no `limite`; o total que a API reporta não pode ser
    `len(df)` quando houve corte (Defeito 1, 08/09/2026).
    """
    where, params = _where_oportunidades(
        uf=uf, principio_ativo=principio_ativo, apenas_clientes=apenas_clientes,
        dias_max=dias_max, ufs_permitidas=ufs_permitidas, hoje=hoje,
        moleculas_da_fonte=moleculas_da_fonte(db, fonte, _ufs_do_filtro(uf) or None),
        esferas=esferas, clientes_permitidos=clientes_permitidos)
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        r = conn.execute(
            f"SELECT COUNT(*) FROM pncp_oportunidades "
            f"WHERE {' AND '.join(where)}", params).fetchone()
        return int(r[0]) if r else 0
    finally:
        conn.close()


def contar_esferas(db, uf=None, principio_ativo=None, apenas_clientes=False,
                   dias_max=None, ufs_permitidas=None, hoje: str | None = None,
                   fonte: str | None = None, clientes_permitidos=None) -> dict:
    """Linhas por esfera (M/E/F/X) com os MESMOS filtros da listagem, menos o
    de esfera — o número ao lado de cada caixa da tela (30/10/2026)."""
    from services import esfera_orgao
    where, params = _where_oportunidades(
        uf=uf, principio_ativo=principio_ativo, apenas_clientes=apenas_clientes,
        dias_max=dias_max, ufs_permitidas=ufs_permitidas, hoje=hoje,
        moleculas_da_fonte=moleculas_da_fonte(db, fonte, _ufs_do_filtro(uf) or None),
        clientes_permitidos=clientes_permitidos)
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        return esfera_orgao.contar(conn, "pncp_oportunidades", "cnpj_orgao",
                                   " AND ".join(where), params)
    finally:
        conn.close()


def carregar(db, uf: str | None = None, principio_ativo: str | None = None,
             apenas_clientes: bool = False, dias_max: int | None = None,
             ufs_permitidas: list[str] | None = None, fonte: str | None = None,
             limite: int = 2000, hoje: str | None = None,
             esferas: list[str] | None = None,
             clientes_permitidos: list[str] | None = None
             ) -> tuple[pd.DataFrame, int]:
    """Disputas abertas, das mais urgentes para as mais distantes.

    Devolve (df, total_real): `total_real` é o COUNT(*) com os MESMOS filtros,
    sem o LIMIT — a API precisa dele para nunca mentir sobre o total quando a
    listagem é cortada.

    Ordenação por URGÊNCIA (Defeito 2, 08/09/2026): antes era
    `ja_fornecemos DESC, ja_cliente DESC` ANTES do LIMIT — o corte caía 100%
    em cima dos clientes atuais e a aba, que existe para mostrar o mercado
    novo, entregava 0 linhas de `ja_fornecemos=0 AND ja_cliente=0` (medido:
    0 de 3.991). Hoje o prazo decide quem sobrevive; `ja_fornecemos`/
    `ja_cliente` seguem como colunas e filtro, nunca critério implícito.

    `hoje` (Frente 2, 08/09/2026): data de negócio LOCAL injetável — o
    DATE('now') do SQLite é UTC e esconderia o que encerra hoje à noite.
    """
    where, params = _where_oportunidades(
        uf=uf, principio_ativo=principio_ativo, apenas_clientes=apenas_clientes,
        dias_max=dias_max, ufs_permitidas=ufs_permitidas, hoje=hoje,
        moleculas_da_fonte=moleculas_da_fonte(db, fonte, _ufs_do_filtro(uf) or None),
        esferas=esferas, clientes_permitidos=clientes_permitidos)
    clausula = " AND ".join(where)

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.execute(f"SELECT COUNT(*) FROM pncp_oportunidades "
                           f"WHERE {clausula}", params)
        total_real = int(cur.fetchone()[0])
        params_lim = params + [int(limite)]
        df = pd.read_sql_query(f"""
            SELECT * FROM pncp_oportunidades WHERE {clausula}
            ORDER BY (encerramento_proposta = '') ASC,
                     encerramento_proposta ASC
            LIMIT ?
        """, conn, params=params_lim)
    except Exception:
        return pd.DataFrame(), 0
    finally:
        conn.close()
    return df, total_real


def resumo(db, uf: str | None = None, principio_ativo: str | None = None,
           apenas_clientes: bool = False, dias_max: int | None = None,
           ufs_permitidas: list[str] | None = None, fonte: str | None = None,
           hoje: str | None = None, esferas: list[str] | None = None,
           clientes_permitidos: list[str] | None = None) -> dict:
    """Cartões da aba — sobre o MESMO recorte da listagem (Defeito 3).

    `resumo()` aceita os mesmos filtros de `carregar()` e usa o mesmo
    `_where_oportunidades`, para o cartão nunca mais anunciar um número e a
    tabela mostrar outro.

    `hoje` (Frente 2): data de negócio LOCAL injetável — o cartão "Encerra em
    7 dias" também não pode usar DATE('now') (UTC).
    """
    hoje = hoje or date.today().isoformat()
    where, params = _where_oportunidades(
        uf=uf, principio_ativo=principio_ativo, apenas_clientes=apenas_clientes,
        dias_max=dias_max, ufs_permitidas=ufs_permitidas, hoje=hoje,
        moleculas_da_fonte=moleculas_da_fonte(db, fonte, _ufs_do_filtro(uf) or None),
        esferas=esferas, clientes_permitidos=clientes_permitidos)
    clausula = " AND ".join(where)

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.execute(f"""
            SELECT COUNT(*), SUM(ja_cliente), SUM(ja_fornecemos),
                   SUM(CASE WHEN encerramento_proposta <> ''
                             AND encerramento_proposta <= date(?, '+7 days')
                        THEN 1 ELSE 0 END),
                   SUM(CASE WHEN visto = 0 THEN 1 ELSE 0 END),
                   COALESCE(MAX(data_varredura),'')
            FROM pncp_oportunidades WHERE {clausula}
        """, [hoje] + params)
        total, clientes, fornecemos, urgentes, novas, atualizado = cur.fetchone()
    except Exception as e:
        return {"erro": str(e), "total": 0, "clientes": 0, "fornecemos": 0,
                "urgentes": 0, "novas": 0}
    finally:
        conn.close()

    return {"total": total or 0, "clientes": clientes or 0,
            "fornecemos": fornecemos or 0, "urgentes": urgentes or 0,
            "novas": novas or 0, "atualizado_em": atualizado or "",
            "disponivel": PNCP_DISPONIVEL}


def marcar_lidas(db, ids: list | None = None,
                 ufs_permitidas: list[str] | None = None,
                 clientes_permitidos: list[str] | None = None) -> int:
    """Marca oportunidades como lidas. Com ufs_permitidas, só marca as das
    UFs permitidas (isolamento por setor — o id de outra UF é ignorado).
    Regra única de escopo (04/12/2026): [] restringe aos clientes do
    consultor — antes `if ufs_permitidas:` liberava marcar qualquer uma."""
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.cursor()
        restricao_uf = ""
        params: list = []
        frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                     col_uf="uf", col_cliente="orgao")
        if frag_esc:
            restricao_uf = f" AND {frag_esc}"
            params.extend(p_esc)
        if ids:
            marcas = ",".join("?" * len(ids))
            params = [int(i) for i in ids] + params
            cur.execute(
                f"UPDATE pncp_oportunidades SET visto=1 "
                f"WHERE id IN ({marcas}){restricao_uf}",
                params)
        else:
            cur.execute(
                f"UPDATE pncp_oportunidades SET visto=1 WHERE visto=0{restricao_uf}",
                params)
        conn.commit()
        return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    finally:
        conn.close()
