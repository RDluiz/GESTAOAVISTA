"""
T2.6.0 da Onda 2.6 — a PERGUNTA BLOQUEANTE (docs/historico/PROMPT_DEV_PNCP_REVARREDURA.md §4).

Prova, SEM rede, o que o `_persistir` faz com a linha antiga de um par quando
a revarredura (agora com a paginação corrigida da Onda 2.5) muda o resultado:

  1. par em `SEM_REGISTRO` → varredura devolve 1 achado → **1 linha só** no
     final, com o achado, e nenhum `SEM_REGISTRO` órfão;
  2. par com achado → varredura devolve o **mesmo** achado → 1 linha,
     `primeira_vez_em` e `visto` **preservados** (R12);
  3. par com achado → varredura não devolve nada → **depende da janela** que
     a varredura cobriu (regra de 02/09/2026):
     - achado publicado no dia `inicio` ou antes (borda INCLUSIVE do início —
       a busca de amanhã não o olha mais) → ele **PERMANECE** e a sentinela
       SEM_REGISTRO não o substitui;
     - achado publicado DENTRO da janela (estritamente depois do início) →
       caducou de verdade: é removido e o par vira a sentinela (comportamento
       histórico preservado).

Se qualquer caso se comportar diferente do descrito, a revarredura em massa
fica BLOQUEADA — é bug, e consertá-lo passa a ser a tarefa.

O exercício é por `_persistir`, não por `varrer` com cliente falso: o que a
T2.6.0 precisa provar é o comportamento do `INSERT ... ON CONFLICT` (linha
~2018) e do `DELETE` por par (linha ~2052) diante de cada transição — a
varredura em si já tem cobertura própria na suíte.
"""
from datetime import date, timedelta

from services import pncp_service as svc

# CNPJ e molécula fixos do par sob prova.
_CNPJ = "00394429000100"
_PA = "MESALAZINA"

# Chave única do registro: (cnpj_orgao, principio_ativo, numero_controle, numero_item).
_CTRL = "00394429000100-1-002142/2026"


def _dias_atras(n: int) -> str:
    """Data ISO de hoje − n dias — janela é relativa ao dia em que o teste roda."""
    return (date.today() - timedelta(days=n)).isoformat()


def _linha_achado(**extra):
    """Uma linha de achado como `_linha_cruzamento` produz para um item.

    `data_publicacao` default: 30 dias atrás (dentro da janela de 365 da
    varredura). Os testes de janela passam a própria data.
    """
    linha = {
        "cnpj_orgao": _CNPJ,
        "principio_ativo": _PA,
        "numero_controle": _CTRL,
        "numero_item": "4",
        "numero_controle_pncp": "",  # T2.6.0b: a ponte para o cache
        "orgao_contrato": "X",
        "uf_cliente": "PB",
        "contratos_nossos": "",
        "tipo": "Edital",
        "modalidade": "",
        "orgao_pncp": "",
        "unidade": "",
        "uasg": "",
        "uf_pncp": "",
        "municipio": "",
        "objeto": "",
        "descricao_item": "MESALAZINA 400MG",
        "fornecedor": "FARMASA",
        "cnpj_fornecedor": "99999999000199",
        "status": svc.STATUS_CONCORRENTE,
        "qtd_solicitada": 100.0,
        "qtd_homologada": 0.0,
        "preco_unitario": 0.0,
        "preco_homologado": 0.0,
        "valor_homologado": 0.0,
        "valor_estimado": 0.0,
        "situacao": "",
        "data_publicacao": _dias_atras(30),
        "fim_vigencia": "",
        "link": "",
        "data_referencia": "",
        "vigencia_nossa": "",
        "posterior": 0,
        "numero_item": "4",
        "dose_mg": 400.0,
        "forma": "COMPRIMIDO",
        "prolongada": 0,
        "contratacao_origem": "",
        "abertura_proposta": "",
        "encerramento_proposta": "",
    }
    linha.update(extra)
    return linha


def _linha_sem_registro():
    """Uma linha-sentinela como o `_persistir` grava para par varrido e vazio."""
    return {
        "cnpj_orgao": _CNPJ,
        "principio_ativo": _PA,
        "orgao": "X",
        "uf_cliente": "PB",
        "data_referencia": "",
        "vigencia_nossa": "",
    }


def _estado_do_par(db):
    """Todas as linhas do par sob prova, na ordem de inserção (id)."""
    conn = db.get_connection()
    try:
        return conn.execute(
            "SELECT numero_controle, numero_item, status, visto, "
            "       primeira_vez_em, data_varredura "
            "FROM pncp_cruzamentos "
            "WHERE cnpj_orgao=? AND principio_ativo=? ORDER BY id",
            (_CNPJ, _PA),
        ).fetchall()
    finally:
        conn.close()


def _contar_linhas(db):
    conn = db.get_connection()
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM pncp_cruzamentos "
            "WHERE cnpj_orgao=? AND principio_ativo=?",
            (_CNPJ, _PA),
        ).fetchone()[0]
    finally:
        conn.close()


def test_caso1_sem_registro_vira_achado_uma_linha_so(db_vazio):
    """Caso 1: par `SEM_REGISTRO` → revarredura acha 1 item.

    O medo da T2.6.0: a linha-sentinela antiga ficaria ÓRFÃ ao lado do achado
    novo, e a revarredura dos 1.008 `SEM_REGISTRO` duplicaria registros. O
    comportamento exigido: **1 linha só**, com o achado, e nenhum
    `SEM_REGISTRO` sobrando.
    """
    svc._persistir(db_vazio, [], [_linha_sem_registro()])
    assert _contar_linhas(db_vazio) == 1
    assert _estado_do_par(db_vazio)[0][2] == svc.STATUS_SEM_REGISTRO  # 1ª rodada

    # Revarredura com paginação corrigida: agora acha 1 item (CONCORRENTE).
    res = svc._persistir(db_vazio, [_linha_achado()], [])
    assert res == {"gravados": 1, "novidades": 1}

    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1, \
        "SEM_REGISTRO antigo + achado novo têm que acabar em UMA linha — sem órfã"
    assert linhas[0][0] == _CTRL, "a linha que fica é a do achado, não a sentinela"
    assert linhas[0][2] == svc.STATUS_CONCORRENTE
    assert linhas[0][1] == "4"
    # A nova entrou com visto=0 — é a NOVIDADE que o monitor tem que reportar.
    assert linhas[0][3] == 0, "par já varrido antes → novidade entra com visto=0"


def test_caso2_mesmo_achado_preserva_primeira_vez_e_visto(db_vazio):
    """Caso 2: par com achado → revarredura devolve o MESMO item.

    R12: `visto` e `primeira_vez_em` são intocáveis. Se a revarredura em massa
    fizer achado antigo voltar como "novo" (visto=0, primeira_vez_em=hoje), o
    Luiz receberia uma enxurrada de alerta falso e teria que reconferir os
    779 achados na mão — a onda estaria REPROVADA.
    """
    svc._persistir(db_vazio, [_linha_achado()], [])
    assert _contar_linhas(db_vazio) == 1
    antes = _estado_do_par(db_vazio)[0]
    assert antes[2] == svc.STATUS_CONCORRENTE
    assert antes[3] == 1, "primeira varredura do par entra com visto=1 (linha de base)"
    primeira_vez_antes = antes[4]

    # O Luiz já leu o achado.
    conn = db_vazio.get_connection()
    try:
        conn.execute("UPDATE pncp_cruzamentos SET visto=1 WHERE cnpj_orgao=? "
                     "AND principio_ativo=?", (_CNPJ, _PA))
        conn.commit()
    finally:
        conn.close()

    # Revarredura devolve o MESMO item, nada mudou no PNCP.
    res = svc._persistir(db_vazio, [_linha_achado()], [])
    assert res == {"gravados": 1, "novidades": 0}, \
        "mesmo achado de volta NÃO é novidade"

    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1
    assert linhas[0][2] == svc.STATUS_CONCORRENTE
    assert linhas[0][3] == 1, "visto NÃO pode ser resetado pela revarredura (R12)"
    assert linhas[0][4] == primeira_vez_antes, \
        "primeira_vez_em NÃO pode ser resetado pela revarredura (R12)"


def test_caso3_achado_fora_da_janela_permanece(db_vazio):
    """Caso 3 (fora da janela): achado publicado há 400 dias + varredura de
    365 dias que volta vazia → o achado PERMANECE, sentinela não o substitui.

    A regra (02/09/2026): a busca olha [hoje−dias, hoje]. Uma linha publicada
    antes de `inicio` não foi olhada — "não voltou" não prova que caducou.
    Apagá-la repetiria o defeito da truncagem ("não vi" = "não existe"), e em
    produção atingiria os 107 achados reais anteriores à janela (o mais antigo
    de 2024-08-22) — 41 de CONCORRENTE irrecuperáveis. `visto` (R12) e
    `primeira_vez_em` têm que sair intocados.
    """
    svc._persistir(db_vazio, [_linha_achado(data_publicacao=_dias_atras(400))], [])
    assert _contar_linhas(db_vazio) == 1
    antes = _estado_do_par(db_vazio)[0]
    assert antes[2] == svc.STATUS_CONCORRENTE and antes[3] == 1

    # Revarredura (365 dias) volta vazia.
    svc._persistir(db_vazio, [], [_linha_sem_registro()], dias=365)
    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1, "a linha protegida permanece — sem sentinela ao lado"
    assert linhas[0][0] == _CTRL, "continua sendo o achado, não a sentinela"
    assert linhas[0][1] == "4"
    assert linhas[0][2] == svc.STATUS_CONCORRENTE, "o status do achado não muda"
    assert linhas[0][3] == antes[3], "visto NÃO pode ser resetado (R12)"
    assert linhas[0][4] == antes[4], "primeira_vez_em NÃO pode ser resetado (R12)"


def test_caso3_achado_na_borda_do_inicio_permanece(db_vazio):
    """Caso 3 (borda INCLUSIVE do início): achado publicado exatamente no dia
    `inicio` da janela + varredura que volta vazia → PERMANECE.

    A busca pede `dataInclusao` de `inicio` INCLUSIVE, mas uma linha com
    data = inicio já saiu da janela na rodada seguinte — a busca de hoje a
    olhou, a de amanhã não. Medido na cópia real (02/09): 2 linhas com data
    exata 2025-09-02 entram nos 107 do Luiz. Protegê-las exige comparação
    ESTRITA (data > inicio), não `>=`.
    """
    hoje = date.today()
    inicio = (hoje - timedelta(days=365)).isoformat()
    svc._persistir(
        db_vazio, [_linha_achado(data_publicacao=inicio)], [])
    assert _contar_linhas(db_vazio) == 1

    # A "revarredura" roda no dia seguinte: linha com data = inicio de ontem.
    svc._persistir(db_vazio, [], [_linha_sem_registro()], dias=365)
    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1, "linha na borda do início permanece"
    assert linhas[0][0] == _CTRL
    assert linhas[0][2] == svc.STATUS_CONCORRENTE
    assert linhas[0][3] == 1 and linhas[0][4] is not None, \
        "visto/primeira_vez_em intocados"


def test_caso3_achado_dentro_da_janela_caduca(db_vazio):
    """Caso 3 (dentro da janela): achado publicado há 30 dias + varredura de
    365 dias que volta vazia → o achado é REMOVIDO (comportamento histórico
    preservado) e o par vira a sentinela SEM_REGISTRO.
    """
    svc._persistir(db_vazio, [_linha_achado(data_publicacao=_dias_atras(30))], [])
    assert _contar_linhas(db_vazio) == 1

    svc._persistir(db_vazio, [], [_linha_sem_registro()], dias=365)
    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1, "sentinela no lugar do achado — 1 linha"
    assert linhas[0][0] == "", "a sentinela não carrega numero_controle"
    assert linhas[0][2] == svc.STATUS_SEM_REGISTRO, \
        "dentro da janela e não voltou → caducou, vira SEM_REGISTRO"


def test_somente_adicao_par_vazio_mantem_achado_e_sem_sentinela(db_vazio):
    """somente_adicao (revarredura em massa): par com achado que volta VAZIO
    → o achado PERMANECE E o par NÃO ganha sentinela SEM_REGISTRO.

    O canário cobre a API quebrada, não um zero espúrio num par isolado (HTTP
    200 com lista vazia por instabilidade é indistinguível de "não tem nada").
    No fluxo diário isso se autocorrige no dia seguinte; na revarredura única
    não há dia seguinte — e a revarredura roda com o DELETE desligado (a
    expiração segue no fluxo diário, onde é segura).
    """
    # Par com achado DENTRO da janela (data=30 dias atrás).
    svc._persistir(db_vazio, [_linha_achado(data_publicacao=_dias_atras(30))], [])
    assert _contar_linhas(db_vazio) == 1
    antes = _estado_do_par(db_vazio)[0]

    # Revarredura em massa: volta VAZIO, somente_adicao=True.
    res = svc._persistir(db_vazio, [], [_linha_sem_registro()],
                         dias=365, somente_adicao=True)
    assert res == {"gravados": 0, "novidades": 0}

    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1, "achado permanece, sem sentinela ao lado"
    assert linhas[0][0] == _CTRL, "continua sendo o achado"
    assert linhas[0][2] == svc.STATUS_CONCORRENTE, "status do achado intacto"
    assert linhas[0][3] == antes[3], "visto preservado (R12)"
    assert linhas[0][4] == antes[4], "primeira_vez_em preservado (R12)"
    # Nenhuma sentinela nova: numero_controle='' com SEM_REGISTRO.
    assert linhas[0][1] == "4", "numero_item do achado preservado"


def test_somente_adicao_sentinela_so_permanece_se_vazio(db_vazio):
    """somente_adicao + par SÓ com a sentinela + varredura volta VAZIA → a
    sentinela PERMANECE (o par não fica com zero linhas) e nada é inserido.

    O furo (02/09): a sentinela era apagada incondicionalmente antes da
    checagem do modo, e a inserção da nova era pulada — o par regrediria de
    "verificado, nada encontrado" para "nunca verificado" (a distinção que a
    §2.9 existe para preservar). Em produção, os 1.008 SEM_REGISTRO são pares
    só-sentinela — sumiriam todos numa revarredura em massa.
    """
    # 1ª varredura: par varrido e vazio → sentinela.
    svc._persistir(db_vazio, [], [_linha_sem_registro()])
    assert _contar_linhas(db_vazio) == 1
    assert _estado_do_par(db_vazio)[0][2] == svc.STATUS_SEM_REGISTRO

    # Revarredura em massa: volta VAZIO, somente_adicao=True.
    res = svc._persistir(db_vazio, [], [_linha_sem_registro()],
                         dias=365, somente_adicao=True)
    assert res == {"gravados": 0, "novidades": 0}

    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1, "o par NÃO pode ficar sem nenhuma linha"
    assert linhas[0][0] == "", "a sentinela permanece"
    assert linhas[0][2] == svc.STATUS_SEM_REGISTRO


def test_somente_adicao_sentinela_substituida_por_achado(db_vazio):
    """somente_adicao + par SÓ com a sentinela + varredura ACHA 1 item → 1
    linha só no final, o achado, sem sentinela órfã ao lado."""
    # 1ª varredura: par varrido e vazio → sentinela.
    svc._persistir(db_vazio, [], [_linha_sem_registro()])
    assert _contar_linhas(db_vazio) == 1

    # Revarredura em massa: acha 1 item, somente_adicao=True.
    res = svc._persistir(db_vazio, [_linha_achado()], [],
                         dias=365, somente_adicao=True)
    assert res == {"gravados": 1, "novidades": 1}

    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1, "sentinela substituída pelo achado — sem órfã"
    assert linhas[0][0] == _CTRL, "a linha que fica é o achado"
    assert linhas[0][2] == svc.STATUS_CONCORRENTE
    assert linhas[0][3] == 0, "novidade entrou com visto=0"


def test_somente_adicao_nao_bloqueia_fluxo_diario_normal(db_vazio):
    """somente_adicao é do caminho da REVARREDURA — o fluxo diário normal
    (default) segue REMOVENDO o caduco dentro da janela, como hoje."""
    # Achado dentro da janela (data=30 dias atrás) + varredura diária normal
    # (somente_adicao=False, default) que volta vazia → caduca.
    svc._persistir(db_vazio, [_linha_achado(data_publicacao=_dias_atras(30))], [])
    svc._persistir(db_vazio, [], [_linha_sem_registro()], dias=365)
    linhas = _estado_do_par(db_vazio)
    assert len(linhas) == 1
    assert linhas[0][0] == "", "viro a sentinela SEM_REGISTRO"
    assert linhas[0][2] == svc.STATUS_SEM_REGISTRO


# ═════════════════════════════════════════════════════════════════════════════
# T2.6.0b — a ponte pncp_itens_cache.numero_controle_pncp
# ═════════════════════════════════════════════════════════════════════════════

def _linha_cache(db, chave: str, itens: list, numero_controle: str = "") -> None:
    """Grava uma linha de cache direto (como `_gravar_cache_itens` faria)."""
    import json
    conn = db.get_connection()
    try:
        conn.execute(
            "INSERT INTO pncp_itens_cache (chave, itens, coletado_em, "
            "encerramento_proposta, numero_controle_pncp, suspeita_truncagem) "
            "VALUES (?,?,CURRENT_TIMESTAMP,?,?,0)",
            (chave, json.dumps(itens, ensure_ascii=False), "", numero_controle))
        conn.commit()
    finally:
        conn.close()


def test_ponte_persistir_grava_numero_controle_pncp(db_vazio):
    """T2.6.0b (fluxo novo): `_linha_cruzamento` devolve o numero_controle_pncp
    (do `reg`) e o `_persistir` o grava na linha de cruzamento — a ponte
    entre o cache e o achado existe (antes nascia vazia)."""
    svc._persistir(db_vazio, [_linha_achado(numero_controle_pncp=_CTRL)], [])
    conn = db_vazio.get_connection()
    try:
        linha = conn.execute(
            "SELECT numero_controle_pncp FROM pncp_cruzamentos "
            "WHERE numero_controle=?", (_CTRL,)).fetchone()
    finally:
        conn.close()
    assert linha and linha[0] == _CTRL


def test_ponte_backfill_leitura_cache(db_vazio, monkeypatch):
    """T2.6.0b (acervo): o provider faz backfill do numero_controle_pncp na
    LEITURA do cache — a linha antiga (gravada sem o campo) ganha o número
    sem precisar baixar da rede."""
    import json
    from pncp_api import PNCPClient
    import services.pncp_service as svc

    cnpj, ano, seq = "00394429000100", "2026", "2142"
    controle = "00394429000100-1-002142/2026"
    chave = f"{cnpj}-{ano}-{seq}"
    _linha_cache(db_vazio, chave, [{"descricao": "MESALAZINA 400MG"}],
                 numero_controle="")

    # Provider chamado com contexto (vem do listar_itens do _detalhar_itens).
    provider = svc._provedor_itens(db_vazio, PNCPClient.__new__(PNCPClient))
    itens = provider(cnpj, ano, seq,
                     contexto={"numero_controle_pncp": controle,
                               "data_fim_vigencia": ""})
    assert len(itens) == 1, "leu do cache, sem rede"

    conn = db_vazio.get_connection()
    try:
        numero = conn.execute(
            "SELECT numero_controle_pncp FROM pncp_itens_cache WHERE chave=?",
            (chave,)).fetchone()[0]
    finally:
        conn.close()
    assert numero == controle, "backfill na leitura preencheu a linha antiga"
