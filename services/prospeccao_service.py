"""
Prospecção — quem compra a molécula, nas UFs escolhidas.

O buraco que isto preenche
--------------------------
As duas varreduras que já existiam partem de premissas que escondem mercado:

    pncp_service      parte dos NOSSOS contratos. Só olha CNPJ onde já vendemos,
                      e só aceita achado POSTERIOR ao nosso contrato. Um edital
                      de rituximabe da EBSERH São Luís (CNPJ .../0003-05) não
                      aparece para quem tem contrato na EBSERH MA (.../0004-96):
                      filial diferente, e publicado antes.

    oportunidades     parte da molécula e varre o país, mas filtra
                      `status=recebendo_proposta`. Disputa encerrada some.

Aqui não há nenhuma das duas restrições. Parte do princípio ativo, limita por
UF, e traz tudo — edital, ata, contrato e empenho — de qualquer órgão, cliente
nosso ou não. A pergunta é simplesmente "quem está comprando isto aqui".

Por que tabela separada
-----------------------
`pncp_cruzamentos` carrega a regra de sucessão e alimenta o olho da aba
Contratos. Um achado sem contrato correspondente e sem data de referência
quebraria esse cálculo. As três tabelas convivem sem se tocar.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import date, timedelta

import pandas as pd

from .pncp_service import (
    PNCP_DISPONIVEL, _norm, _so_digitos, _data_iso, _formatar_cnpj,
    escopo_sql, registrar_norm_escopo,
    classificar_fornecedor, tokens_nossos, raizes_nossas, link_por_controle,
    pa_ignorado, vocab_ignorado, grupos_de_termos, grupos_de_uma_molecula,
    bate_algum_grupo,
    verificar_saude_busca,
)

logger = logging.getLogger("oncoprod.prospeccao")

#: Categorias trazidas por padrão. Diferente das outras varreduras, aqui o
#  empenho importa tanto quanto o edital: ele prova compra consumada.
CATEGORIAS_PADRAO = ("Edital", "Ata", "Contrato", "Empenho")

#: Teto de alvos por consulta — cada molécula é uma requisição por tipo.
MAX_COMBINACOES = 60

#: De onde tirar as moléculas quando o usuário não digita nenhuma.
FONTE_DIGITADA = "digitada"
FONTE_CONTRATOS = "contratos"     # o que já vendemos
FONTE_PRIORITARIOS = "prioritarios"  # o catálogo LICITASYS
FONTE_REME = "reme"               # o que o SUS lista
FONTES = (FONTE_DIGITADA, FONTE_CONTRATOS, FONTE_PRIORITARIOS, FONTE_REME)

#: Entradas da REME que NÃO valem como alvo de varredura (09/09/2026).
#: São "medicamentos de verdade" (decisão 31/08: não saem do catálogo), mas a
#: PALAVRA SOLTA casa meio mundo na busca do PNCP — AGUA, ZINCO, OLEO MINERAL
#: trazem dezenas de editais irrelevantes e geram descarte. Medido no log da
#: Prospecção: ~50% dos descartes vêm destas. Exclusão SÓ como alvo da fonte
#: REME — nunca DELETE, nunca mudança de régua, catálogo intocado.
REME_NAO_ALVO = frozenset({
    "AGUA PARA INJETAVEIS", "ZINCO", "HIDROXIDO DE ALUMINIO", "OLEO MINERAL",
    "DIMETILA", "SOLUCAO RINGER + LACTATO", "GLICOSE", "CARVAO VEGETAL ATIVADO",
    "SAIS PARA REIDRATACAO ORAL", "ALCOOL ETILICO", "IODOPOVIDONA",
    "AGUA OXIGENADA", "ALCOOL GEL", "SORO FISIOLOGICO", "SABONETE",
    "XAMPU", "CREME HIDRATANTE", "PROTETOR SOLAR", "LUBRIFICANTE",
    "GEL LUBRIFICANTE", "ESCOVA", "COPO", "FRALDA",
})


def _reme_nao_alvo(m: str) -> bool:
    """A molécula normalizada é uma entrada REME que não serve como alvo?"""
    return m in REME_NAO_ALVO


def moleculas_de(db, fonte: str, ufs: list[str] | None = None,
                 limite: int = MAX_COMBINACOES) -> list[str]:
    """Lista de moléculas a varrer, conforme a origem escolhida.

    Permite perguntar "o que está aberto agora de TUDO que eu trabalho" sem
    digitar molécula por molécula. Quando há UF selecionada, a fonte
    `contratos` se restringe ao que vendemos naquelas UFs — procurar em PB o
    que só fornecemos no RS gasta requisição à toa.
    """
    conn = db.get_connection()
    try:
        if fonte == FONTE_PRIORITARIOS:
            sql = ("SELECT DISTINCT molecula FROM produtos_prioritarios "
                   "WHERE monitorar = 1 AND TRIM(COALESCE(molecula,'')) <> ''")
            bruto = {r[0] for r in conn.execute(sql)}
        elif fonte == FONTE_REME:
            bruto = {r[0] for r in conn.execute(
                "SELECT DISTINCT dcb_base FROM reme_itens "
                "WHERE TRIM(COALESCE(dcb_base,'')) <> ''")}
        elif fonte == FONTE_CONTRATOS:
            sql = ("SELECT DISTINCT principio_ativo FROM contratos "
                   "WHERE TRIM(COALESCE(principio_ativo,'')) <> ''")
            params: list = []
            if ufs:
                sql += (" AND UPPER(TRIM(COALESCE(uf_cliente,''))) IN "
                        f"({','.join('?' * len(ufs))})")
                params = [_norm(u) for u in ufs]
            bruto = {r[0] for r in conn.execute(sql, params)}
        else:
            return []
    except Exception as e:
        logger.warning("Fonte de moléculas '%s' indisponível: %s", fonte, e)
        return []
    finally:
        conn.close()

    # Mesmo descarte das outras varreduras: material médico e termos curtos
    # demais não servem como palavra-chave. Vocabulário excluído (D3) idem.
    limpo = {m for m in (_norm(x) for x in bruto)
             if len(m) >= 5 and not pa_ignorado(m) and not vocab_ignorado(m)}
    # Fonte REME (09/09/2026): a REME lista o que o SUS compra, incluindo
    # itens que são MEDICAMENTOS de verdade mas cuja PALAVRA SOLTA casa meio
    # mundo na busca do PNCP (AGUA, ZINCO, OLEO MINERAL, HIDROXIDO DE
    # ALUMINIO...) — cada um vira um alvo que traz dezenas de editais
    # irrelevantes e gera descarte. Medido no log da Prospecção: ~50% dos
    # descartes são dessas entradas. A decisão de 31/08 (não excluir do
    # catálogo) fica intacta — a exclusão é SÓ como alvo de varredura REME,
    # nunca um DELETE nem uma mudança de régua.
    if fonte == FONTE_REME:
        limpo = {m for m in limpo if not _reme_nao_alvo(m)}
    return sorted(limpo)[:int(limite)]


def contar_moleculas(db, ufs: list[str] | None = None) -> dict:
    """Quantas moléculas cada fonte ofereceria — a tela mostra antes de varrer."""
    return {f: len(moleculas_de(db, f, ufs, limite=100000))
            for f in (FONTE_CONTRATOS, FONTE_PRIORITARIOS, FONTE_REME)}


def _cliente(db=None):
    if not PNCP_DISPONIVEL:
        raise RuntimeError("Cliente PNCP indisponível.")
    if db is not None:
        # Com banco, injeta o provider de cache de itens (T2.1) — a
        # prospecção baixa itens no confirmar_moleculas_nos_itens e no
        # buscar_item_origem.
        from .pncp_service import _cliente_com_cache
        return _cliente_com_cache(db)
    from pncp_api import PNCPClient          # type: ignore
    return PNCPClient()


#: Timeout curto para lookups feitos NA HORA, com o usuário esperando na tela
#  (ex.: `buscar_item_origem`). O timeout padrão do PNCPClient (30s) é
#  pensado para a varredura em segundo plano, que já roda em thread própria —
#  usado aqui, uma chamada com até 3 requisições em sequência (itens,
#  resultado, cabeçalho da compra) podia levar minutos e travar a tela sem
#  nunca dar erro nem terminar.
_TIMEOUT_INTERATIVO = 8


def _cliente_rapido(db=None):
    if not PNCP_DISPONIVEL:
        raise RuntimeError("Cliente PNCP indisponível.")
    if db is not None:
        # Com banco, injeta o provider de cache de itens (T2.1) — o
        # buscar_item_origem baixa itens sob demanda.
        from .pncp_service import _cliente_com_cache
        return _cliente_com_cache(db)
    from pncp_api import PNCPClient          # type: ignore
    return PNCPClient(timeout=_TIMEOUT_INTERATIVO)


# ═════════════════════════════════════════════════════════════════════════════
# Contexto comercial
# ═════════════════════════════════════════════════════════════════════════════

def _carteira(db) -> tuple[set, set]:
    """(CNPJs onde já vendemos algo, pares CNPJ+molécula que já fornecemos).

    É o que permite marcar cada achado como carteira ou mercado novo sem
    esconder nada: o usuário pediu para ver todos e filtrar na tela.
    """
    conn = db.get_connection()
    try:
        df = pd.read_sql_query("""
            SELECT DISTINCT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') AS c,
                   UPPER(TRIM(principio_ativo)) AS pa
            FROM contratos WHERE TRIM(COALESCE(cnpj,'')) <> ''
        """, conn)
    except Exception as e:
        logger.warning("Carteira indisponível: %s", e)
        return set(), set()
    finally:
        conn.close()
    if df.empty:
        return set(), set()
    return set(df["c"]), {(c, _norm(p)) for c, p in zip(df["c"], df["pa"])}


# ═════════════════════════════════════════════════════════════════════════════
# Varredura
# ═════════════════════════════════════════════════════════════════════════════

def _linha(item: dict, molecula: str, clientes: set, pares: set,
           tokens, raizes) -> dict:
    """Um achado do PNCP virando linha de prospecção."""
    from pncp_api import categoria_do_item     # type: ignore

    controle = str(item.get("numero_controle_pncp") or "")
    cnpj = _so_digitos(item.get("orgao_cnpj"))
    tipo = categoria_do_item(item)

    # `enrich_with_vencedor` grava em `_vencedor_nome` / `_vencedor_ni`, e não
    # nos nomes que a busca devolve. Ler os campos errados fazia a coluna
    # Fornecedor vir vazia até em empenho, que sempre tem fornecedor.
    fornecedor = str(item.get("_vencedor_nome")
                     or item.get("nome_razao_social_fornecedor")
                     or item.get("fornecedor") or "").strip()
    cnpj_forn = (item.get("_vencedor_ni") or item.get("ni_fornecedor")
                 or item.get("cnpj_fornecedor") or "")

    return {
        "numero_controle": controle,
        "principio_ativo": molecula,
        "tipo": tipo,
        "titulo": str(item.get("title") or "")[:300],
        "objeto": str(item.get("description") or "")[:1000],
        "descricao_item": str(item.get("_descricao_item") or "")[:500],
        # De onde veio a confirmação: o modo TEXTO/AMPLO não passa pela
        # conferência; "item" e "objeto" só aparecem nas rodadas que
        # confirmam (D1, 04/09/2026).
        "confirmado_por": "",
        "cnpj_orgao": cnpj,
        "orgao": str(item.get("orgao_nome") or ""),
        "unidade": str(item.get("unidade_nome") or ""),
        "uasg": _so_digitos(item.get("unidade_codigo")),
        "uf": _norm(item.get("uf")),
        "municipio": str(item.get("municipio_nome") or ""),
        "modalidade": str(item.get("modalidade_licitacao_nome") or ""),
        "situacao": str(item.get("situacao_nome") or ""),
        "fornecedor": fornecedor,
        "cnpj_fornecedor": _formatar_cnpj(cnpj_forn) if cnpj_forn else "",
        # Só classifica quando há fornecedor: edital sem vencedor não tem dono.
        "status": (classificar_fornecedor(fornecedor, tokens, cnpj_forn, raizes)
                   if (fornecedor or cnpj_forn) else ""),
        # `_quantidade`/`_preco_unitario` NUNCA são escritos por ninguém (eram
        # leitores mortos desde sempre): a busca do PNCP não traz número de
        # item. Quem preenche quantidade e preço é a conferência, DEPOIS desta
        # função, em `oportunidades_service._completar_numeros_do_item` — e ela
        # escreve nos campos finais, não nestes. Mantidos porque o homologado
        # (`_qtd_homologada` etc.) é real e vem de `enrich_with_vencedor`.
        "quantidade": float(item.get("_qtd_homologada") or item.get("_quantidade") or 0),
        "preco_unitario": float(item.get("_preco_homologado")
                                or item.get("_preco_unitario") or 0),
        # Homologado vale mais que estimado: é o preço que o concorrente
        # praticou de verdade, que é a informação de mercado que interessa.
        "valor_total": float(item.get("_valor_homologado")
                             or item.get("valor_global") or 0),
        "data_publicacao": _data_iso(item.get("data_publicacao_pncp")),
        # Fim/início de vigência: SÓ o que vem do detalhe do Contrato/Empenho
        # já baixado em `enrich_with_vencedor` (`_vigencia_fim`/`_vigencia_
        # inicio`, lidos de `dataVigenciaInicio`/`dataVigenciaFim` do PNCP).
        #
        # CORRIGIDO: antes, para Edital/Ata, isto caía para o campo cru
        # `data_fim_vigencia`/`data_inicio_vigencia` da busca — só que nesse
        # campo, para um EDITAL, o PNCP guarda a janela de recebimento de
        # PROPOSTA, não vigência nenhuma (é o mesmo campo que
        # `encerramento_proposta` usa, corretamente, logo abaixo). Um edital
        # não tem vigência própria — quem tem é a Ata ou o Contrato que ele
        # gera. Mostrar aquele campo como "VIGENCIA" saía errado (ex.: um
        # edital com proposta de um dia só aparecia com "vigência" de um dia).
        # Editais/Atas ficam sem essas duas colunas até haver uma fonte
        # confirmada de vigência de Ata.
        "fim_vigencia": _data_iso(item.get("_vigencia_fim")),
        "inicio_vigencia": _data_iso(item.get("_vigencia_inicio")),
        "encerramento_proposta": (_data_iso(item.get("data_fim_vigencia"))
                                  if tipo == "Edital" else ""),
        "link": link_por_controle(controle, tipo),
        "ja_cliente": 1 if cnpj in clientes else 0,
        "ja_fornecemos": 1 if (cnpj, molecula) in pares else 0,
        # numeroControlePncpCompra: liga um Empenho/Contrato ao edital/compra
        # que o originou. Só vem preenchido quando `incluir_vencedor=True`
        # baixou o detalhe do item (ver enrich_with_vencedor em pncp_api.py).
        # É o que permite agrupar "CONTRATO + seus EMPENHOS" depois.
        "contratacao_origem": str(item.get("_contratacao_origem") or ""),
    }


#: Extrai (cnpj, sequencial, ano) de um nº de controle PNCP — o dígito entre
#  os dois traços indica o tipo de documento (1=compra, 2=ata/contrato/
#  empenho...) e não importa aqui, por isso o \d+ solto.
_RE_CONTROLE = re.compile(r"^(\d{14})-\d+-(\d+)/(\d{4})")


def buscar_item_origem(molecula: str, numero_controle: str,
                       db=None) -> dict | None:
    """Busca ao vivo, no PNCP, o item de uma compra que NÃO está entre os
    achados já varridos.

    Isso acontece com frequência: o objeto do edital costuma ser genérico
    ("Registro de Preço para aquisição de MEDICAMENTOS"), sem citar a
    molécula, então a busca por palavra-chave nunca traz esse documento como
    resultado próprio — mesmo quando ele é a origem de um Empenho que SIM foi
    encontrado (o Empenho carrega o princípio ativo no seu próprio texto).
    Sem isso, o relatório "por contrato" mostrava CONTRATO "não encontrado" e
    quantidade empenhada zerada para o caso mais comum.

    Usa os MESMOS dois endpoints que já alimentam o restante da varredura
    (`listar_itens` e `listar_resultados_item`), só que aqui chamados sob
    demanda, por CNPJ/ano/sequencial já conhecidos — extraídos do próprio nº
    de controle — em vez de por resultado de busca.
    """
    if not PNCP_DISPONIVEL:
        return None
    m = _RE_CONTROLE.match(str(numero_controle or "").strip())
    if not m:
        return None
    cnpj, sequencial, ano = m.group(1), m.group(2), m.group(3)

    # `grupos_de_uma_molecula`: aqui a molécula chega UMA (vinda do
    # vocabulário) — a vírgula é parte do nome ("VACINA DENGUE 1, 2, 3 E 4"),
    # não separador de lista. `grupos_de_termos` (vírgula = OU) é para o
    # texto livre do filtro da tela.
    grupos = grupos_de_uma_molecula(molecula)
    if not grupos:
        return None

    try:
        with _cliente_rapido(db) as client:
            produtos = client.listar_itens(cnpj, ano, sequencial)
            if not produtos:
                return None
            item = next(
                (p for p in produtos
                 if bate_algum_grupo(str(p.get("descricao") or ""), grupos)),
                None)
            if not item:
                return None

            quantidade = float(item.get("quantidade") or 0)
            preco_unitario = float(item.get("valorUnitarioEstimado") or 0)
            valor_total = float(item.get("valorTotal") or (quantidade * preco_unitario))
            fornecedor = ""

            resultados = client.listar_resultados_item(
                cnpj, ano, sequencial, item.get("numeroItem"))
            if resultados:
                venc = resultados[0]
                quantidade = float(venc.get("quantidadeHomologada") or quantidade)
                preco_unitario = float(venc.get("valorUnitarioHomologado") or preco_unitario)
                valor_total = float(venc.get("valorTotalHomologado") or valor_total)
                fornecedor = str(venc.get("nomeRazaoSocialFornecedor") or "")

            # `listar_itens`/`listar_resultados_item` só falam do ITEM. Órgão,
            # unidade, UF, modalidade e data de publicação vêm de um terceiro
            # endpoint — o "Consultar Compra" — que devolve o cabeçalho do
            # edital em si. Sem isso essas colunas ficavam em branco no
            # relatório e precisavam ser preenchidas na mão.
            orgao = unidade = uasg = uf = municipio = modalidade = situacao = ""
            data_publicacao = encerramento_proposta = ""
            compra = client.detalhar_compra(cnpj, ano, sequencial)
            if compra:
                orgao_entidade = compra.get("orgaoEntidade") or {}
                unidade_orgao = compra.get("unidadeOrgao") or {}
                orgao = str(orgao_entidade.get("razaoSocial") or "")
                unidade = str(unidade_orgao.get("nomeUnidade") or "")
                uasg = str(unidade_orgao.get("codigoUnidade") or "")
                uf = _norm(unidade_orgao.get("ufSigla"))
                municipio = str(unidade_orgao.get("municipioNome") or "")
                modalidade = str(compra.get("modalidadeNome") or "")
                situacao = str(compra.get("situacaoCompraNome") or "")
                data_publicacao = _data_iso(compra.get("dataPublicacaoPncp"))
                encerramento_proposta = _data_iso(compra.get("dataEncerramentoProposta"))
    except Exception as e:
        logger.warning("Busca ao vivo do item de origem falhou (%s): %s", numero_controle, e)
        return None

    estagio = estagio_da_linha("Edital", encerramento_proposta, "", fornecedor)

    return {
        "numero_controle": numero_controle,
        "tipo": "Edital",
        "principio_ativo": molecula,
        "descricao_item": str(item.get("descricao") or "")[:500],
        "objeto": str(item.get("descricao") or "")[:500],
        "cnpj_orgao": cnpj,
        "orgao": orgao, "unidade": unidade, "uasg": uasg, "uf": uf,
        "municipio": municipio, "modalidade": modalidade, "situacao": situacao,
        "fornecedor": fornecedor, "cnpj_fornecedor": "",
        "quantidade": quantidade,
        "preco_unitario": preco_unitario,
        "valor_total": valor_total,
        "data_publicacao": data_publicacao, "fim_vigencia": "",
        "encerramento_proposta": encerramento_proposta,
        "link": link_por_controle(numero_controle, "Edital"),
        "ja_cliente": 0, "ja_fornecemos": 0,
        "estagio": estagio,
    }


def _contar(client, ok: bool) -> None:
    """Alimenta o contador de degradação do PNCPClient (se o cliente tiver)."""
    try:
        (client._registrar_sucesso if ok else client._registrar_falha)()
    except AttributeError:
        pass


def buscar_em_aberto(client, molecula: str, ufs: list[str] | None,
                     tam_pagina: int = 500, max_paginas: int = 4) -> tuple[list[dict], bool]:
    """Só o que ainda recebe proposta, filtrado pelo próprio PNCP.

    Atalho deliberado: varrer 400 moléculas com o filtro completo levaria
    minutos e traria anos de histórico para depois descartar quase tudo. O
    parâmetro `status` faz o portal devolver apenas a disputa viva, o que
    torna viável perguntar "o que está aberto de TUDO que eu trabalho".

    `tam_pagina=500` (validado ao vivo em 2026-08-28: HTTP 200 com 1000
    itens na /api/search/): com as 4 páginas o teto vai de 200 para 2.000
    resultados por molécula — antes 50×4 truncava em 200 em silêncio.

    Devolve (achados, truncado): `truncado=True` quando o teto de páginas
    foi atingido e ainda havia mais — a tela avisa em vez de fingir que
    acabou.
    """
    achados: list[dict] = []
    truncado = False
    for pagina in range(1, max_paginas + 1):
        params = {
            "q": molecula, "tipos_documento": "edital",
            "status": "recebendo_proposta", "ordenacao": "-data",
            "pagina": pagina, "tam_pagina": tam_pagina,
        }
        if ufs:
            # Lista → parâmetro repetido (`ufs=SP&ufs=RJ`). String única
            # separada por vírgula devolve 0 na API (medido em 03/09/2026).
            params["ufs"] = list(ufs)
        # CORRIGIDO em 13/11/2026: HTTP != 200 ou exceção davam `break` e a
        # molécula saía com "0 abertos" — sem log no caso do HTTP. Agora
        # levanta: o `varrer` aborta com o motivo na tela (mesma regra do
        # CONSERTO 1 da busca completa — falha não vira "nada encontrado").
        try:
            resp = client.session.get("https://pncp.gov.br/api/search/",
                                      params=params, timeout=client.timeout)
        except Exception as e:
            _contar(client, False)
            raise RuntimeError(f"PNCP não respondeu (página {pagina}): {e}") from e
        if resp.status_code == 204:          # "sem conteúdo" = nada aberto
            _contar(client, True)
            break
        if resp.status_code != 200:
            _contar(client, False)
            raise RuntimeError(f"PNCP devolveu HTTP {resp.status_code} (página {pagina})")
        try:
            payload = resp.json() or {}
        except ValueError as e:
            _contar(client, False)
            raise RuntimeError("resposta ilegível do PNCP") from e
        _contar(client, True)
        itens = payload.get("items") or []
        if not itens:
            break
        for it in itens:
            it.setdefault("_tipo_documento", "edital")
        achados.extend(itens)
        total = int(payload.get("total") or 0)
        if len(itens) < tam_pagina:
            break
        if pagina == max_paginas:
            # Atingiu o teto com página cheia — provavelmente há mais.
            truncado = bool(total > len(achados))
            if truncado:
                logger.warning(
                    "Busca de abertos truncada (%s): %s de %s resultados baixados.",
                    molecula, len(achados), total)
    return achados, truncado


def buscar(client, molecula: str, ufs: list[str] | None, categorias, dias: int,
           incluir_vencedor: bool = True, estrito: bool = False):
    """Achados do PNCP para uma molécula, nas UFs e no período pedidos.

    Sem `identifiers`: é justamente o ponto desta aba — não limitar a CNPJ
    nenhum. A UF entra como filtro da própria API, então marcar cinco estados
    continua sendo uma requisição por tipo de documento.

    NÃO engole falha (conserto 02/09/2026, Onda 2.6): `except: return []`
    destruía a distinção entre "a API falhou" e "não tem nada" na camada mais
    baixa — nenhuma válvula acima (sonda, canário) consegue recuperá-la.
    Exceção propaga; quem decide o que fazer é o `varrer`.
    """
    from pncp_api import SearchConfig, MatchMode      # type: ignore

    hoje = date.today()
    cfg = SearchConfig.from_defaults()
    cfg.keywords = [molecula]
    cfg.identifiers = []
    cfg.ufs = list(ufs or [])
    cfg.date_start = (hoje - timedelta(days=int(dias))).strftime("%Y-%m-%d")
    cfg.date_end = hoje.strftime("%Y-%m-%d")
    cfg.categorias = tuple(categorias)
    cfg.tipos_documento = SearchConfig.tipos_para_categorias(categorias)
    # O vencedor é o que responde "quem está fornecendo lá". O próprio `search`
    # cuida de carregar os itens antes, quando o documento é edital ou ata.
    cfg.incluir_vencedor = bool(incluir_vencedor)
    cfg.match_mode = MatchMode.ITENS if estrito else MatchMode.AMPLO
    return client.search(cfg) or []


def varrer(db, moleculas: list[str] | None = None, ufs: list[str] | None = None,
           categorias=CATEGORIAS_PADRAO, dias: int = 730,
           incluir_vencedor: bool = True, estrito: bool = False,
           fonte: str = FONTE_DIGITADA, apenas_abertos: bool = False,
           limite_moleculas: int | None = None, progresso=None,
           cancelado=None,
           com_historico: set[str] | None = None,
           abortar_apos: int = 2,
           reverificar_canario_a_cada: int = 10) -> dict:
    """Varre o PNCP por molécula dentro das UFs escolhidas e grava os achados.

    `fonte` diz de onde vêm as moléculas quando o usuário não digita nenhuma:
    da carteira de contratos, da lista de prioritários ou da REME. É o que
    permite perguntar "o que está aberto de tudo que eu trabalho".

    `apenas_abertos` troca a busca completa pelo filtro `recebendo_proposta` do
    próprio portal — muito mais rápido, e o único caminho viável quando a lista
    de moléculas tem centenas de itens. Nesse modo `dias` e `categorias` são
    IGNORADOS (buscar_em_aberto só usa `status=recebendo_proposta` e
    `tipos_documento="edital"`); a tela desabilita o seletor de período (U1).

    `limite_moleculas`: None/0 = SEM TETO, varre a lista inteira da origem
    (decisão do Luiz, 01/10/2026 — antes o teto de 400 deixava ~204 moléculas,
    R$ 12,3 bi em contratos, sempre de fora). Com um número, corta em ordem
    ALFABÉTICA e o corte é reportado no resultado.

    `estrito` liga a conferência item a item: mais lento, mas descarta o edital
    que a busca trouxe por relevância difusa sem citar a molécula em item algum.

    `cancelado` é uma função sem argumentos consultada ENTRE moléculas. Parar
    no meio é cooperativo de propósito: matar a thread deixaria requisição pela
    metade e perderia o que já foi encontrado. Aqui o que já veio é gravado.

    FUROS 1 e 2 (02/09/2026, Onda 2.6) — segurança de RODADA LONGA:
      · `reverificar_canario_a_cada`: numa rodada longa (reconstrução, horas),
        o canário do início (ok=True cacheado 30 min — B5) cegaria contra um
        host que caiu no meio. A cada N moléculas o canário é re-verificado
        SEM cache (`verificar_saude_busca(db, sem_cache=True)`); se falhar,
        a rodada ABORTA.
      · `com_historico`/`abortar_apos`: critério de aborto calibrado com o
        próprio acervo. `com_historico` é o conjunto de moléculas que TÊM
        achado histórico em pncp_prospeccao (a sonda); uma delas que volta
        VAZIA é sinal forte de API devolvendo zero espúrio. Se
        `abortar_apos` (default 2) dessas voltarem vazias SEGUIDAS, a rodada
        ABORTA ruidosamente — em vez de "K zeros consecutivos" (a maior
        sequência natural de moléculas sem achado é 69, K pequeno daria falso
        alarme).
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

    ufs = [_norm(u) for u in (ufs or []) if _norm(u)]

    alvos = [m for m in (_norm(x) for x in (moleculas or [])) if m and not pa_ignorado(m)]
    if not alvos and fonte != FONTE_DIGITADA:
        # A origem vem INTEIRA; o corte (se houver) é feito abaixo, onde é
        # contado e reportado. ATÉ 01/10/2026 o limite era passado para
        # `moleculas_de`, que já devolvia a lista cortada — `pedidas` saía igual
        # ao limite e o aviso de "Concluída PARCIALMENTE" NUNCA disparava em
        # produção: o conserto de 10/09 só funcionava no teste (que mockava).
        alvos = moleculas_de(db, fonte, ufs, limite=10**9)
    #: Quantas moléculas a origem tinha ANTES do corte. Sem este número não há
    #: como dizer ao usuário que a varredura não cobriu o que ele pediu.
    pedidas = len(alvos)
    cortadas: list[str] = []
    if alvos and not (moleculas or []):
        # A lista veio da ORIGEM (contratos/prioritários/REME): o limite
        # protege custo/duração da varredura. Lista DIGITADA (ou colada no
        # campo de princípio ativo) varre TUDO o que veio.
        #
        # O CORTE É ALFABÉTICO e NÃO é rodízio: as mesmas moléculas do começo
        # do alfabeto são varridas toda vez, e a cauda nunca chega a ser vista.
        # Medido em 10/09/2026 com o limite de 400: contratos 604 (204 fora),
        # REME 611 (211 fora), prioritários 469 (69 fora).
        #
        # Cortar não é o defeito — o defeito era cortar EM SILÊNCIO e ainda
        # dizer "Concluída". É a mesma família do `silencio_da_fonte`: o
        # usuário lê "terminou" e conclui que não há nada lá fora. Agora o
        # corte volta no resultado e a tela precisa mostrá-lo.
        teto = int(limite_moleculas) if limite_moleculas and int(limite_moleculas) > 0 else pedidas
        if pedidas > teto:
            cortadas = alvos[teto:]
            logger.warning(
                "PROSPECÇÃO: lista da origem '%s' tem %s moléculas e o limite é %s "
                "— %s NÃO serão varridas (corte alfabético, da %r em diante).",
                fonte, pedidas, teto, len(cortadas), cortadas[0])
        alvos = alvos[:teto]
    if not alvos:
        return {"ok": False, "achados": 0,
                "erro": ("Informe um princípio ativo ou escolha uma origem "
                         "que tenha moléculas cadastradas.")}
    clientes, pares = _carteira(db)
    tokens, raizes = tokens_nossos(db), raizes_nossas(db)
    linhas: dict[tuple, dict] = {}

    interrompido = False
    truncado_geral = False
    # No modo "somente em aberto" a busca usa o filtro do portal e NÃO passa
    # pelo MatchMode.ITENS. Sem a conferência abaixo, a tela herdaria o mesmo
    # ruído de relevância que já havia sido eliminado das Oportunidades: 99%
    # dos achados sem citar o princípio ativo. Por isso ela é ligada sempre
    # que o atalho é usado, e não fica escondida numa caixa opcional.
    confere_depois = bool(apenas_abertos)

    # FURO 2 (caminho padrão): sem `com_historico`, o varrer DERIVA a sonda
    # do próprio banco (moléculas com linha em pncp_prospeccao). Se dependesse
    # de quem chama lembrar de passar, o aborto viraria válvula morta — pior
    # que nenhuma, porque dá confiança falsa.
    #
    # CORRIGIDO em 16/11/2026 (alarme falso relatado pelo Luiz: "ABORTADA —
    # varreu 31 de 469 ... ANIDULAFUNGINA"):
    #  · no modo "somente em aberto" a sonda NÃO vale: vazio é a resposta
    #    normal ali (a ANIDULAFUNGINA tinha 33 achados antigos no CE e nenhum
    #    edital recebendo proposta). Falha real do PNCP nesse modo já aborta
    #    por exceção em `buscar_em_aberto` (13/11/2026).
    #  · no modo completo, o histórico vale só no ESCOPO da busca — UFs
    #    marcadas e janela de `dias`. Achado na PB não diz nada sobre o CE.
    if apenas_abertos:
        historico = set()
    elif com_historico is None:
        historico = _moleculas_com_historico(db, ufs=ufs, dias=dias)
    else:
        historico = set(com_historico)
    vazias_seguidas_historico = 0
    abortado = False
    motivo_aborto = ""
    intervalo_canario = max(1, int(reverificar_canario_a_cada or 10))
    #: Quantas moléculas foram de fato consultadas até o fim (13/11/2026). Sem
    #: este número um aborto na 1ª molécula de 189 aparecia na tela igual a
    #: uma varredura completa.
    feitas = 0
    parou_em = ""

    with _cliente(db) as client:
        for i, mol in enumerate(alvos, start=1):
            if parar():
                interrompido = True
                if progresso:
                    progresso(f"Cancelado em {i - 1}/{len(alvos)}", i - 1, len(alvos))
                break
            # API degradada (timeouts/erros em série): avisa e aborta em vez
            # de continuar queimando ~30s por chamada contra um PNCP
            # instável. O contador zera sozinho quando a API volta (cada
            # sucesso zera) — rodar de novo quando estabilizar retoma.
            if client.degradado:
                abortado = True
                motivo_aborto = (
                    f"{client.falhas_consecutivas} falhas de rede consecutivas "
                    f"(timeouts/erros) — a API do PNCP está instável. "
                    f"ABORTADO para não gravar resultado parcial enganoso. "
                    f"Tente de novo em alguns minutos.")
                # 18/11/2026: o erro é registrado uma vez só, no fim (saía duplicado no log)
                if progresso:
                    progresso(f"ABORTADO: {motivo_aborto}", i, len(alvos))
                break
            # FURO 1: rodada longa re-verifica o canário sem cache a cada N
            # moléculas — o ok=True cacheado (30 min) não pode cegar a
            # operação contra um host que caiu no meio.
            if i > 1 and (i - 1) % intervalo_canario == 0:
                saude = verificar_saude_busca(db, sem_cache=True)
                if not saude.get("ok"):
                    abortado = True
                    motivo_aborto = (f"Canário re-verificado na molécula {i} "
                                     f"({mol}) falhou: {saude.get('erro', '')}")
                    if progresso:
                        progresso(f"ABORTADO: {motivo_aborto}", i, len(alvos))
                    break
            if progresso:
                progresso(f"Buscando {mol}", i, len(alvos))
            try:
                if apenas_abertos:
                    achados, truncado_mol = buscar_em_aberto(client, mol, ufs)
                    if truncado_mol:
                        truncado_geral = True
                else:
                    achados = buscar(client, mol, ufs, categorias, dias,
                                     incluir_vencedor=incluir_vencedor,
                                     estrito=estrito)
            except Exception as e:
                # CONSERTO 1 (02/09/2026): falha de rede na busca NÃO vira
                # "0 achados". A API pode estar caindo (ConnectionError,
                # HTTP 500 em série) — reportar erro e abortar a rodada,
                # nunca gravar "nada encontrado" por cima de uma falha.
                abortado = True
                motivo_aborto = (f"Falha na busca de {mol}: {e}")
                if progresso:
                    progresso(f"ABORTADO: {motivo_aborto}", i, len(alvos))
                break
            # FURO 2: canário por molécula — a sonda é o próprio acervo. Uma
            # molécula COM achado histórico que volta VAZIA é sinal de API
            # devolvendo zero espúrio; `abortar_apos` seguidas aborta a rodada.
            if not achados and mol in historico:
                vazias_seguidas_historico += 1
                if vazias_seguidas_historico >= int(abortar_apos or 2):
                    abortado = True
                    motivo_aborto = (f"{vazias_seguidas_historico} moléculas com "
                                     f"histórico voltaram vazias seguidas (última: {mol}) — "
                                     f"provável API devolvendo zero espúrio. ABORTADO.")
                    if progresso:
                        progresso(f"ABORTADO: {motivo_aborto}", i, len(alvos))
                    break
            else:
                vazias_seguidas_historico = 0
            for it in achados:
                controle = str(it.get("numero_controle_pncp") or "")
                if not controle:
                    continue
                linha = _linha(it, mol, clientes, pares, tokens, raizes)
                # Chave por (documento, molécula, órgão): o mesmo edital pode
                # trazer duas moléculas nossas, e as duas interessam.
                linhas[(controle, mol, linha["cnpj_orgao"])] = linha
            feitas = i

        if abortado or interrompido:
            parou_em = alvos[feitas] if feitas < len(alvos) else ""
        brutos = len(linhas)
        descartes: list = []
        if confere_depois and linhas:
            if progresso:
                progresso("Conferindo itens dos editais…", len(alvos), len(alvos))
            from .oportunidades_service import (
                confirmar_moleculas_nos_itens, _aceita_objeto_por_padrao)
            linhas = confirmar_moleculas_nos_itens(
                client, linhas,
                # A chave aqui é (edital, molécula, órgão).
                edital_de=lambda k: k[0], molecula_de=lambda k: k[1],
                progresso=progresso, descartes=descartes,
                # Interruptor do D1 (portão C4): ligado por padrão, desligado
                # via app_meta `pncp_conferencia_aceita_objeto` = "0".
                db_aceita_objeto=(lambda: _aceita_objeto_por_padrao(db)))

    # Grava mesmo interrompido: o que já foi baixado custou requisição e é
    # informação boa. Perder isso puniria quem cancelou. (Num aborto por
    # canário/API caída o acumulado é de moléculas que ACHARAM de verdade —
    # as que voltaram vazias não geraram linha — então gravar é seguro.)
    r = _persistir(db, list(linhas.values()))
    if confere_depois:
        r["brutos"] = brutos
        r["descartados"] = brutos - len(linhas)
        # Rastro (critério 6): cada par descartado com controle + molécula +
        # motivo — "descartou 1 de 1" sem o quê foi o que escondeu o D1.
        r["descartados_detalhe"] = descartes
    r["moleculas"] = len(alvos)
    r["moleculas_varridas"] = feitas
    r["parou_em"] = parou_em
    # O corte da LISTA é diferente do `truncado` (que é o teto de páginas de
    # UMA molécula). Os dois precisam existir separados: um diz "não vi tudo
    # desta molécula", o outro diz "não olhei estas moléculas".
    r["moleculas_pedidas"] = pedidas
    r["moleculas_cortadas"] = len(cortadas)
    r["lista_truncada"] = bool(cortadas)
    r["primeira_cortada"] = cortadas[0] if cortadas else ""
    r["exemplos_cortados"] = cortadas[:8]
    r["ufs"] = ufs
    r["fonte"] = fonte
    r["apenas_abertos"] = bool(apenas_abertos)
    r["cancelado"] = interrompido
    r["truncado"] = truncado_geral
    if abortado:
        # Aborto ruidoso (FUROS 1/2): o chamador precisa saber que a rodada
        # NÃO completou — e por quê — em vez de um "ok" com 0 achados.
        r["abortado"] = True
        r["motivo_aborto"] = motivo_aborto
        logger.error("PROSPECÇÃO ABORTADA: %s", motivo_aborto)
    return r


_COLS = ["numero_controle", "principio_ativo", "tipo", "titulo", "objeto",
         "descricao_item", "cnpj_orgao", "orgao", "unidade", "uasg", "uf",
         "municipio", "modalidade", "situacao", "fornecedor", "cnpj_fornecedor",
         "status", "quantidade", "preco_unitario", "valor_total",
         "data_publicacao", "inicio_vigencia", "fim_vigencia",
         "encerramento_proposta", "link",
         "ja_cliente", "ja_fornecemos", "contratacao_origem", "confirmado_por"]


def _moleculas_com_historico(db, ufs: list[str] | None = None,
                             dias: int | None = None) -> set[str]:
    """Moléculas com linha em pncp_prospeccao — a sonda do FURO 2.

    Derivada do próprio banco (não de quem chama lembrar de passar): é o que
    distingue "molécula que naturalmente não tem nada" de "API devolvendo
    zero espúrio".

    16/11/2026: o silêncio só é informativo dentro do escopo que a fonte
    olhou (ver `silencio_da_fonte`). Com `ufs`, conta só linha dessas UFs; com
    `dias`, só o que foi publicado dentro da janela da busca. Linha sem UF ou
    sem data entra (não dá para dizer que está fora do escopo).
    """
    sql = "SELECT DISTINCT principio_ativo FROM pncp_prospeccao WHERE 1=1"
    params: list = []
    ufs = [_norm(u) for u in (ufs or []) if _norm(u)]
    if ufs:
        sql += (" AND (TRIM(COALESCE(uf,'')) = '' OR UPPER(TRIM(uf)) IN "
                f"({','.join('?' * len(ufs))}))")
        params += ufs
    if dias:
        inicio = (date.today() - timedelta(days=int(dias))).isoformat()
        sql += " AND (TRIM(COALESCE(data_publicacao,'')) = '' OR data_publicacao > ?)"
        params.append(inicio)
    conn = db.get_connection()
    try:
        return {r[0] for r in conn.execute(sql, params)}
    finally:
        conn.close()


#: CHAMADA EM UM ÚNICO LUGAR, e a proteção está lá, não aqui:
#: `scripts/revarrer_prospeccao.py:202` só chama isto **depois** de
#: `if r.get("achados", 0) > 0` — ou seja, a limpeza só acontece quando a
#: molécula DE FATO achou alguma coisa naquela rodada. É o que impede a
#: armadilha central deste projeto: uma molécula que volta vazia por
#: instabilidade da API (existe `abortar_apos` justamente por isso) teria o
#: histórico apagado como se tivesse sumido da fonte — "não vi" virando "não
#: existe", com DELETE (ver `silencio_da_fonte`).
#:
#: Quem for ligar isto em OUTRO lugar precisa repetir a mesma guarda. O teste
#: `test_limpar_orfas_so_roda_apos_achado` existe para cobrar isso.
#:
#: Tamanho do que ela limpa, medido em 11/09/2026: das 620 linhas da
#: prospecção, todas frescas (varridas nas últimas 24h) e só 29 com publicação
#: fora da janela de 730 dias.
def limpar_orfas_molecula(db, molecula: str, dias: int = 730,
                          desde: str | None = None) -> int:
    """Remove as linhas órfãs de UMA molécula — as que a varredura atual não
    trouxe de volta — respeitando a JANELA que ela cobriu (mesma regra do
    `_persistir` do pncp_service, Onda 2.6, caso 3).

    A busca olha [hoje−`dias`, hoje]. Linha com `data_publicacao` FORA dessa
    janela (publicada antes de `inicio`, ou sem data) não foi olhada — "não
    voltou" não prova que caducou: ela PERMANECE. Só o que está dentro da
    janela (estrito na esquerda, como no `_persistir`) e não voltou é órfão
    de verdade e pode ser removido.

    `desde`: marco da rodada (data_varredura a partir da qual a linha foi
    gravada/atualizada nesta varredura). Linhas com data_varredura >= `desde`
    voltaram agora — nunca são apagadas. Devolve quantas removeu.
    """
    hoje = date.today()
    inicio = (hoje - timedelta(days=int(dias))).isoformat()
    fim = hoje.isoformat()
    conn = db.get_connection()
    try:
        if desde:
            cur = conn.execute(
                "DELETE FROM pncp_prospeccao WHERE principio_ativo=? "
                "AND data_varredura < ? "
                "AND data_publicacao > ? AND data_publicacao <= ?",
                (molecula, desde, inicio, fim))
        else:
            cur = conn.execute(
                "DELETE FROM pncp_prospeccao WHERE principio_ativo=? "
                "AND data_publicacao > ? AND data_publicacao <= ?",
                (molecula, inicio, fim))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def _persistir(db, linhas: list[dict]) -> dict:
    """Grava preservando `primeira_vez_em` e o que já foi lido."""
    if not linhas:
        return {"ok": True, "achados": 0, "novos": 0, "orgaos": 0}

    conn = db.get_connection()
    try:
        cur = conn.cursor()
        conhecidos = {(r[0], r[1], r[2]) for r in cur.execute(
            "SELECT numero_controle, principio_ativo, cnpj_orgao FROM pncp_prospeccao")}
        novos = sum(1 for l in linhas
                    if (l["numero_controle"], l["principio_ativo"], l["cnpj_orgao"])
                    not in conhecidos)

        # O ON CONFLICT atualiza TAMBÉM o `confirmado_por` (via excluded., já
        # que não é chave): a conferência de hoje pode dizer "item" onde
        # ontem o modo amplo deixou "".
        marcas = ", ".join("?" * len(_COLS))
        atualiza = ", ".join(f"{c}=excluded.{c}" for c in _COLS
                             if c not in ("numero_controle", "principio_ativo", "cnpj_orgao"))
        cur.executemany(
            f"INSERT INTO pncp_prospeccao ({', '.join(_COLS)}, primeira_vez_em) "
            f"VALUES ({marcas}, CURRENT_TIMESTAMP) "
            f"ON CONFLICT(numero_controle, principio_ativo, cnpj_orgao) DO UPDATE SET "
            f"{atualiza}, data_varredura=CURRENT_TIMESTAMP",
            [[l[c] for c in _COLS] for l in linhas],
        )
        conn.commit()
        orgaos = cur.execute("SELECT COUNT(DISTINCT cnpj_orgao) FROM pncp_prospeccao").fetchone()[0]
    finally:
        conn.close()

    return {"ok": True, "achados": len(linhas), "novos": novos, "orgaos": orgaos or 0}


# ═════════════════════════════════════════════════════════════════════════════
# Estágio da compra
# ═════════════════════════════════════════════════════════════════════════════
#
# Uma compra pública anda em etapas: sai o edital, encerra o prazo, homologa,
# vira ata, vira contrato e por fim é empenhada. O PNCP publica cada etapa como
# um documento diferente, e o mesmo processo aparece várias vezes na busca.
#
# Saber a etapa muda a ação: edital com proposta aberta dá para disputar hoje;
# empenho já saiu, só resta observar quem levou. Por isso o estágio é calculado
# na LEITURA, e não gravado: um edital aberto hoje está encerrado semana que vem
# e o valor gravado envelheceria em silêncio.

#: Ordem de avanço. Número maior = processo mais adiantado.
ORDEM_ESTAGIO = {
    "Proposta aberta": 1,
    "Prazo encerrado": 2,
    "Homologado": 3,
    "Ata vigente": 4,
    "Ata vencida": 5,
    "Contrato vigente": 6,
    "Contrato encerrado": 7,
    "Empenhado": 8,
}


def estagio_da_linha(tipo: str, encerramento: str, fim_vigencia: str,
                     fornecedor: str, hoje: str | None = None) -> str:
    """Em que ponto do processo este documento está, hoje."""
    hoje = hoje or date.today().isoformat()
    tipo = (tipo or "").strip()

    if tipo == "Empenho":
        return "Empenhado"

    if tipo == "Contrato":
        if fim_vigencia and fim_vigencia < hoje:
            return "Contrato encerrado"
        return "Contrato vigente"

    if tipo == "Ata":
        if fim_vigencia and fim_vigencia < hoje:
            return "Ata vencida"
        return "Ata vigente"

    # Edital: o prazo manda; depois dele, quem manda é ter ou não vencedor.
    if encerramento and encerramento >= hoje:
        return "Proposta aberta"
    if fornecedor:
        return "Homologado"
    return "Prazo encerrado"


def _anexar_estagio(df: pd.DataFrame, hoje: str | None = None) -> pd.DataFrame:
    """Acrescenta `estagio` e `estagio_ordem` ao resultado de uma leitura."""
    if df.empty:
        for c in ("estagio", "estagio_ordem"):
            df[c] = pd.Series(dtype="object" if c == "estagio" else "int64")
        return df
    dia = hoje or date.today().isoformat()
    df["estagio"] = [
        estagio_da_linha(t, e, v, f, dia)
        for t, e, v, f in zip(df.get("tipo", ""), df.get("encerramento_proposta", ""),
                              df.get("fim_vigencia", ""), df.get("fornecedor", ""))
    ]
    df["estagio_ordem"] = df["estagio"].map(ORDEM_ESTAGIO).fillna(0).astype(int)
    return df


def _anexar_capag(db, df: pd.DataFrame) -> pd.DataFrame:
    """Acrescenta `capag_nota`/`capag_tipo` — a nota de risco fiscal do
    comprador (Tesouro Nacional), lida do cache local (ver
    `services/capag_service.py`). Nunca faz chamada de rede aqui: se a
    planilha ainda não foi importada, ou o município/órgão não bateu, as
    colunas saem vazias — não é erro, é resposta válida.
    """
    if df.empty:
        df["capag_nota"], df["capag_tipo"] = "", ""
        return df
    try:
        from . import capag_service
        mapa_mun, mapa_uf = capag_service.carregar_mapas(db)
    except Exception as e:
        logging.getLogger("oncoprod.prospeccao").warning("CAPAG indisponível (%s)", e)
        df["capag_nota"], df["capag_tipo"] = "", ""
        return df
    if not mapa_mun and not mapa_uf:
        df["capag_nota"], df["capag_tipo"] = "", ""
        return df
    info = [capag_service.nota_para(mapa_mun, mapa_uf, o, u, m)
            for o, u, m in zip(df["orgao"], df["uf"], df["municipio"])]
    df["capag_nota"] = [i["capag_nota"] for i in info]
    df["capag_tipo"] = [i["capag_tipo"] for i in info]
    return df


# ═════════════════════════════════════════════════════════════════════════════
# Leitura
# ═════════════════════════════════════════════════════════════════════════════

def _sql_estagio(hoje: str) -> str:
    """Expressão SQL do estágio — tradução LITERAL de `estagio_da_linha`.

    A régua que roda em Python na leitura (data de hoje) precisa ser a MESMA
    que roda no SQL quando o estágio é filtro de servidor (D3d, 08/09/2026) —
    duas réguas divergindo é o erro clássico da casa. `hoje` é SEMPRE um
    parâmetro recebido (nunca DATE('now')): o mesmo valor usado por
    `_anexar_estagio` na mesma requisição, para não haver bug de virada de
    meia-noite entre o COUNT e a listagem.

    Atenção à semântica do Python original: string vazia é FALSY, então
    fim_vigencia='' -> 'Contrato vigente'/'Ata vigente' (não 'encerrado') —
    o `COALESCE(...,'') <> ''` existe exatamente para reproduzir isso.
    """
    return """CASE
        WHEN TRIM(COALESCE(tipo,'')) = 'Empenho' THEN 'Empenhado'
        WHEN TRIM(COALESCE(tipo,'')) = 'Contrato' THEN
          CASE WHEN COALESCE(fim_vigencia,'') <> '' AND fim_vigencia < ?
               THEN 'Contrato encerrado' ELSE 'Contrato vigente' END
        WHEN TRIM(COALESCE(tipo,'')) = 'Ata' THEN
          CASE WHEN COALESCE(fim_vigencia,'') <> '' AND fim_vigencia < ?
               THEN 'Ata vencida' ELSE 'Ata vigente' END
        WHEN COALESCE(encerramento_proposta,'') <> ''
             AND encerramento_proposta >= ? THEN 'Proposta aberta'
        WHEN COALESCE(fornecedor,'') <> '' THEN 'Homologado'
        ELSE 'Prazo encerrado' END"""


def _where_prospeccao(principio_ativo=None, uf=None, ufs=None, tipo=None,
                      apenas_novos=False, excluir_carteira=False,
                      ufs_permitidas=None, estagio=None, hoje=None, esferas=None,
                      clientes_permitidos=None):
    """Monta (where_list, params) COMUM à listagem, ao resumo e ao `contar`.

    `principio_ativo` usa `grupos_de_termos` (","=moléculas/OU, ";"ou"+"=
    combinação/E). Manter em UM lugar para a contagem dos cartões nunca
    divergir da listagem (Defeito 3, 08/09/2026).

    `estagio` (D3d) filtra pela MESMA régua do Python via `_sql_estagio` —
    `hoje` precisa ser passado junto (quem chamar com estagio passa hoje).
    """
    where, params = ["1=1"], []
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
    if ufs:
        where.append(f"uf IN ({','.join('?' * len(ufs))})")
        params += [_norm(u) for u in ufs]
    elif uf:
        where.append("uf = ?")
        params.append(_norm(uf))
    if tipo:
        where.append("tipo = ?")
        params.append(tipo)
    if apenas_novos:
        where.append("visto = 0")
    if excluir_carteira:
        where.append("ja_fornecemos = 0")
    # Regra única de escopo (CORRIGIDO em 04/12/2026): `if ufs_permitidas:`
    # deixava o consultor sem UF ([]) ver o país inteiro. Quem executa precisa
    # de `registrar_norm_escopo(conn)` (o cliente casa pelo nome normalizado).
    frag_esc, p_esc = escopo_sql(ufs_permitidas, clientes_permitidos,
                                 col_uf="uf", col_cliente="orgao")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc
    if estagio:
        hoje = hoje or date.today().isoformat()
        # O CASE de `_sql_estagio` tem 3 placeholders (fim_vigencia < ?, < ?,
        # encerramento >= ?) — todos recebem `hoje`; o ? final é o `= ?` do
        # estágio pedido. A ordem dos params precisa espelhar a do texto SQL.
        where.append(f"({_sql_estagio(hoje)}) = ?")
        params += [hoje, hoje, hoje]
        params.append(estagio)
    # Esfera do órgão publicador (Município/Estado/União) — 30/10/2026.
    if esferas:
        from services import esfera_orgao
        frag_esf, p_esf = esfera_orgao.filtro_sql("cnpj_orgao", esferas)
        if frag_esf:
            where.append(frag_esf)
            params += p_esf
    return where, params


def contar(db, principio_ativo=None, uf=None, ufs=None, tipo=None,
           apenas_novos=False, excluir_carteira=False,
           ufs_permitidas=None, estagio=None, hoje=None, esferas=None,
           clientes_permitidos=None) -> int:
    """Total REAL de linhas que os filtros alcançam (sem LIMIT)."""
    where, params = _where_prospeccao(
        principio_ativo=principio_ativo, uf=uf, ufs=ufs, tipo=tipo,
        apenas_novos=apenas_novos, excluir_carteira=excluir_carteira,
        ufs_permitidas=ufs_permitidas, estagio=estagio, hoje=hoje,
        esferas=esferas, clientes_permitidos=clientes_permitidos)
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        r = conn.execute(f"SELECT COUNT(*) FROM pncp_prospeccao "
                         f"WHERE {' AND '.join(where)}", params).fetchone()
        return int(r[0]) if r else 0
    finally:
        conn.close()


def contar_esferas(db, principio_ativo=None, uf=None, ufs=None, tipo=None,
                   apenas_novos=False, excluir_carteira=False,
                   ufs_permitidas=None, estagio=None, hoje=None,
                   clientes_permitidos=None) -> dict:
    """Linhas por esfera (M/E/F/X) com os MESMOS filtros da listagem, menos o
    de esfera — o número ao lado de cada caixa da tela (30/10/2026)."""
    from services import esfera_orgao
    where, params = _where_prospeccao(
        principio_ativo=principio_ativo, uf=uf, ufs=ufs, tipo=tipo,
        apenas_novos=apenas_novos, excluir_carteira=excluir_carteira,
        ufs_permitidas=ufs_permitidas, estagio=estagio, hoje=hoje,
        clientes_permitidos=clientes_permitidos)
    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        return esfera_orgao.contar(conn, "pncp_prospeccao", "cnpj_orgao",
                                   " AND ".join(where), params)
    finally:
        conn.close()


def carregar(db, principio_ativo: str | None = None, uf: str | None = None,
             ufs: list[str] | None = None,
             tipo: str | None = None, apenas_novos: bool = False,
             excluir_carteira: bool = False,
             ufs_permitidas: list[str] | None = None,
             limite: int = 5000, anexar_capag: bool = False,
             estagio: str | None = None, hoje: str | None = None,
             esferas: list[str] | None = None,
             clientes_permitidos: list[str] | None = None
             ) -> tuple[pd.DataFrame, int]:
    """Achados de prospecção, do mais recente para o mais antigo.

    Devolve (df, total_real): `total_real` é o COUNT(*) com os MESMOS filtros,
    sem o LIMIT — a API precisa dele para nunca mentir sobre o total quando a
    listagem é cortada (Defeito 1, 08/09/2026).

    `uf` é o filtro de uma UF só (compatibilidade); `ufs` é a lista de UFs
    marcadas na tela — o mesmo recorte que a varredura usa, mas aplicado
    também na LEITURA. Sem isso, marcar duas ou mais UFs só restringia o que
    a próxima varredura buscava no PNCP; a tabela continuava mostrando achados
    de UFs não marcadas, que é o oposto do que a marcação promete.
    `ufs_permitidas` é outra coisa: o teto de UFs que o usuário PODE ver, por
    setor — `ufs` nunca pode escapar dele.

    `anexar_capag=False` por padrão: `resumo()` chama `carregar()` só para
    contar por estágio e não usa a nota — pedir a tabela CAPAG ali seria
    trabalho parado. Quem mostra a nota na tela (a listagem "Documento a
    documento" e `por_orgao()`) pede explicitamente.

    `estagio` (D3d) filtra no servidor pela mesma régua do Python; `hoje`
    precisa acompanhar (padrão: data de hoje). O `df` retornado já vem sem o
    estágio filtrado (as linhas são só as do estágio pedido).
    """
    where, params = _where_prospeccao(
        principio_ativo=principio_ativo, uf=uf, ufs=ufs, tipo=tipo,
        apenas_novos=apenas_novos, excluir_carteira=excluir_carteira,
        ufs_permitidas=ufs_permitidas, estagio=estagio, hoje=hoje,
        esferas=esferas, clientes_permitidos=clientes_permitidos)
    clausula = " AND ".join(where)
    dia = (hoje or date.today().isoformat())

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        cur = conn.execute(f"SELECT COUNT(*) FROM pncp_prospeccao "
                           f"WHERE {clausula}", params)
        total_real = int(cur.fetchone()[0])
        params_lim = params + [int(limite)]
        df = pd.read_sql_query(f"""
            SELECT * FROM pncp_prospeccao
            WHERE {clausula}
            ORDER BY data_publicacao DESC, valor_total DESC
            LIMIT ?
        """, conn, params=params_lim)
    finally:
        conn.close()
    df = _anexar_estagio(df, hoje=dia)
    if anexar_capag:
        df = _anexar_capag(db, df)
    return df, total_real


def resumo(db, principio_ativo: str | None = None, uf: str | None = None,
           ufs: list[str] | None = None, tipo: str | None = None,
           apenas_novos: bool = False, excluir_carteira: bool = False,
           ufs_permitidas: list[str] | None = None,
           estagio: str | None = None, hoje: str | None = None,
           esferas: list[str] | None = None,
           clientes_permitidos: list[str] | None = None) -> dict:
    """Cartões da aba — sobre o MESMO recorte da listagem (Defeito 3).

    `resumo()` aceita os mesmos filtros de `carregar()` e usa o mesmo
    `_where_prospeccao`, para o cartão nunca mais anunciar um número e a
    tabela mostrar outro. O `por_estagio` é calculado sobre o recorte filtrado
    (D3d): agora via GROUP BY no SQL — não carrega mais 17.737 linhas em
    pandas só para contar.
    """
    where, params = _where_prospeccao(
        principio_ativo=principio_ativo, uf=uf, ufs=ufs, tipo=tipo,
        apenas_novos=apenas_novos, excluir_carteira=excluir_carteira,
        ufs_permitidas=ufs_permitidas, estagio=estagio, hoje=hoje,
        esferas=esferas, clientes_permitidos=clientes_permitidos)
    clausula = " AND ".join(where)
    dia = (hoje or date.today().isoformat())

    conn = db.get_connection()
    registrar_norm_escopo(conn)
    try:
        # O `por_estagio` SEM o filtro de estágio (para os chips continuarem
        # mostrando a contagem de TODOS os estágios do recorte quando um está
        # ativo — senão o chip ativo vira o único com número).
        where_sem_estagio, params_sem = _where_prospeccao(
            principio_ativo=principio_ativo, uf=uf, ufs=ufs, tipo=tipo,
            apenas_novos=apenas_novos, excluir_carteira=excluir_carteira,
            ufs_permitidas=ufs_permitidas, estagio=None, hoje=dia,
            esferas=esferas, clientes_permitidos=clientes_permitidos)
        clausula_sem = " AND ".join(where_sem_estagio)
        # O SELECT do CASE tem 3 placeholders (`hoje`) mesmo sem o filtro de
        # estágio ativo. No texto SQL eles vêm ANTES dos `?` do WHERE — a
        # ordem dos binds espelha o texto: primeiro os 3 `hoje`, depois os
        # filtros.
        cur = conn.execute(
            f"SELECT {_sql_estagio(dia)} AS estagio, COUNT(*) "
            f"FROM pncp_prospeccao WHERE {clausula_sem} GROUP BY 1",
            [dia, dia, dia] + params_sem)
        por_estagio = {r[0]: int(r[1]) for r in cur.fetchall()}

        r = conn.execute(f"""
            SELECT COUNT(*),
                   COUNT(DISTINCT cnpj_orgao),
                   COUNT(DISTINCT principio_ativo),
                   SUM(CASE WHEN ja_cliente = 0 THEN 1 ELSE 0 END),
                   SUM(CASE WHEN ja_fornecemos = 0 THEN 1 ELSE 0 END),
                   SUM(CASE WHEN visto = 0 THEN 1 ELSE 0 END),
                   MAX(data_varredura)
            FROM pncp_prospeccao WHERE {clausula}
        """, params).fetchone()
    except Exception as e:
        return {"erro": str(e), "achados": 0, "orgaos": 0}
    finally:
        conn.close()

    return {
        "achados": r[0] or 0,
        "orgaos": r[1] or 0,
        "moleculas": r[2] or 0,
        "orgaos_fora_da_carteira": r[3] or 0,
        "molecula_nova_no_orgao": r[4] or 0,
        "nao_lidos": r[5] or 0,
        "ultima_varredura": r[6] or "",
        "por_estagio": por_estagio,
        "proposta_aberta": por_estagio.get("Proposta aberta", 0),
        "empenhado": por_estagio.get("Empenhado", 0),
    }


def por_orgao(db, principio_ativo: str, ufs_permitidas: list[str] | None = None,
              ufs: list[str] | None = None, limite: int = 500,
              estagio: str | None = None, esferas: list[str] | None = None,
              hoje: str | None = None,
              clientes_permitidos: list[str] | None = None) -> tuple[pd.DataFrame, int]:
    """Um resumo por órgão: é a leitura que responde 'quem compra isto'.

    O estágio mostrado é o do documento MAIS ADIANTADO daquele órgão — se já
    existe empenho, saber que também existiu um edital não muda nada.

    Devolve (df, total_real): o total de ÓRGÃOS que o filtro alcança (sem o
    corte do `limite`) — mesmo contrato das outras listagens (Frente 1,
    08/09/2026).

    `estagio` significa "órgãos cujo documento REPRESENTATIVO está em E" — o
    filtro é aplicado DEPOIS da agregação, sobre a coluna `estagio` da linha
    do órgão. Filtrar ANTES ("órgãos que têm algum documento em E") mudaria
    qual documento representa o órgão e faria a coluna ESTAGIO da tabela
    mostrar um valor diferente do chip clicado — o defeito que esta frente
    fecha. Por isso a primeira semântica, nunca a segunda.
    """
    df, total_docs = carregar(db, principio_ativo=principio_ativo, ufs=ufs,
                              ufs_permitidas=ufs_permitidas, limite=20000,
                              esferas=esferas,
                              anexar_capag=True, hoje=hoje,
                              clientes_permitidos=clientes_permitidos)
    # Endurecimento (F1-BUG, baixa prioridade): a agregação roda sobre até
    # 20.000 documentos; se a molécula passar disso, estaríamos agregando dado
    # truncado sem sinalizar. Inalcançável hoje (17.737 linhas na base toda),
    # mas é a regra 1 violada por dentro — avisa em vez de calar.
    if total_docs > 20000:
        logger.warning("por_orgao(%s): %s documentos excedem o teto interno de "
                       "20000 — agregação sobre recorte truncado.",
                       principio_ativo, total_docs)
    if df.empty:
        return df, 0

    # Ordena pelo estágio mais adiantado e, dentro dele, pelo mais recente: o
    # `first` de cada agregação passa a ser sempre o documento que representa
    # aquele órgão hoje — e é o link dele que a linha deve abrir no PNCP.
    df = df.sort_values(["estagio_ordem", "data_publicacao"], ascending=[False, False])
    g = df.groupby("cnpj_orgao", as_index=False).agg(
        orgao=("orgao", "first"), uf=("uf", "first"), municipio=("municipio", "first"),
        achados=("id", "count"),
        ultima_compra=("data_publicacao", "max"),
        valor_total=("valor_total", "sum"),
        ja_cliente=("ja_cliente", "max"), ja_fornecemos=("ja_fornecemos", "max"),
        estagio=("estagio", "first"), estagio_ordem=("estagio_ordem", "first"),
        # Link e número do documento que define o estágio mostrado.
        link=("link", "first"), numero_controle=("numero_controle", "first"),
        tipo_principal=("tipo", "first"),
        tipos=("tipo", lambda s: ", ".join(sorted({x for x in s if x}))),
        fornecedores=("fornecedor", lambda s: ", ".join(sorted({x for x in s if x})[:4])),
        proposta_aberta=("estagio", lambda s: int((s == "Proposta aberta").any()),),
        # Mesmo valor em todo documento do órgão (depende só de orgao/uf/
        # municipio) — "first" só reaproveita o que `carregar()` já calculou,
        # sem consultar a tabela CAPAG de novo.
        capag_nota=("capag_nota", "first"), capag_tipo=("capag_tipo", "first"),
    )
    ordenado = g.sort_values(["proposta_aberta", "ultima_compra", "valor_total"],
                             ascending=[False, False, False])
    if estagio:
        # PÓS-agregação: o estágio do documento representativo do órgão.
        ordenado = ordenado[ordenado["estagio"] == estagio]
    # F1-BUG (08/09/2026): o total é contado sobre EXATAMENTE o recorte das
    # linhas devolvidas — filtro de estágio INCLUÍDO. Contar antes fazia o
    # router avisar truncagem falsa ("Mostrando 0 de 364") para estágio sem
    # nenhum órgão. `truncado` só é verdade quando o LIMITE corta linha que
    # existe; zero linhas nunca é truncagem.
    total_real = int(len(ordenado))
    return (ordenado.head(int(limite)).reset_index(drop=True), total_real)


def limpar(db, principio_ativo: str | None = None, uf: str | None = None,
           ufs_permitidas: list[str] | None = None) -> dict:
    """Apaga achados de prospecção — tudo, ou só um recorte.

    Apagar aqui é barato e sem consequência: a tabela é resultado de busca,
    não cadastro. Nada além desta aba a lê, então o olho da aba Contratos, as
    oportunidades e o PCA seguem intactos.

    Os filtros existem para o caso comum de refazer uma busca: limpar só
    RITUXIMABE em PB evita jogar fora o que foi levantado das outras moléculas.
    `ufs_permitidas` garante que um consultor não apague achado de outro setor.

    CORRIGIDO em 04/12/2026: era `if ufs_permitidas:` — com a lista vazia do
    consultor sem UF ([]) o recorte sumia e o DELETE virava `WHERE 1=1`,
    apagando a prospecção do país inteiro. Agora qualquer lista (inclusive
    vazia) restringe; sem UF, nada é apagado. A rota também passou a ser só
    de admin/supervisor (None = sem recorte de UF).
    """
    where, params = ["1=1"], []
    if principio_ativo:
        where.append("UPPER(principio_ativo) LIKE ?")
        params.append(f"%{_norm(principio_ativo)}%")
    if uf:
        where.append("uf = ?")
        params.append(_norm(uf))
    frag_esc, p_esc = escopo_sql(ufs_permitidas, col_uf="uf", col_cliente="orgao")
    if frag_esc:
        where.append(frag_esc)
        params += p_esc

    conn = db.get_connection()
    try:
        cur = conn.cursor()
        antes = cur.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0]
        cur.execute(f"DELETE FROM pncp_prospeccao WHERE {' AND '.join(where)}", params)
        removidos = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        conn.commit()
        restantes = cur.execute("SELECT COUNT(*) FROM pncp_prospeccao").fetchone()[0]
    except Exception as e:
        logger.exception("Falha ao limpar a prospecção")
        return {"ok": False, "erro": str(e), "removidos": 0}
    finally:
        conn.close()

    logger.info("Prospecção limpa: %s de %s removidos.", removidos, antes)
    return {"ok": True, "removidos": removidos, "restantes": restantes}


def marcar_lidos(db, ids: list | None = None,
                 ufs_permitidas: list[str] | None = None,
                 clientes_permitidos: list[str] | None = None) -> int:
    """Marca achados como lidos. Com ufs_permitidas, só marca os das UFs
    permitidas (isolamento por setor — o id de outra UF é ignorado).
    Regra única de escopo (04/12/2026): [] restringe aos clientes do
    consultor — antes `if ufs_permitidas:` liberava marcar qualquer achado."""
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
                f"UPDATE pncp_prospeccao SET visto=1 "
                f"WHERE id IN ({marcas}){restricao_uf}",
                params)
        else:
            cur.execute(
                f"UPDATE pncp_prospeccao SET visto=1 WHERE visto=0{restricao_uf}",
                params)
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


# ── prospecção nacional pelo agendador (18/11/2026) ──────────────────────

#: Decisão do Luiz (18/11/2026): a busca cobre as 27 UFs sozinha; cada
#: consultor VÊ a sua região (as rotas filtram por `get_user_ufs`). O botão
#: manual continua varrendo a região de quem clicou.
META_CURSOR_NACIONAL = "prospeccao_nacional_cursor"


def por_rodada_nacional() -> int:
    """Moléculas por rodada. 0 (padrão) = desligada: ligar só depois de medir
    uma rodada (scripts/medicoes/medir_prospeccao_nacional.py)."""
    try:
        return max(0, int(os.environ.get("PROSPECCAO_NACIONAL_POR_RODADA", "0")))
    except ValueError:
        return 0


def rodada_nacional(db, progresso=None, cancelado=None) -> dict | None:
    """Varre as próximas N moléculas (contratos + prioritários, em rodízio) em
    TODO o Brasil (ufs=None). O cursor só avança se a rodada terminou ok — o
    que falhou é refeito na próxima. None = desligada ou sem moléculas."""
    n = por_rodada_nacional()
    if n <= 0:
        return None
    alvos = sorted({m for f in (FONTE_CONTRATOS, FONTE_PRIORITARIOS)
                    for m in (moleculas_de(db, f, None, limite=10**9) or []) if m})
    if not alvos:
        return None
    try:
        ini = int(db.get_meta(META_CURSOR_NACIONAL, "0") or 0) % len(alvos)
    except ValueError:
        ini = 0
    lote = [alvos[(ini + k) % len(alvos)] for k in range(min(n, len(alvos)))]
    r = varrer(db, moleculas=lote, ufs=None, progresso=progresso, cancelado=cancelado)
    if r.get("ok") and not r.get("abortado") and not r.get("interrompido"):
        db.set_meta(META_CURSOR_NACIONAL, str((ini + len(lote)) % len(alvos)))
    r["lote"] = lote
    return r
