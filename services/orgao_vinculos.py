"""
orgao_vinculos.py — quem compra de nós não é quem publica no PNCP.

MEDIDO em 09/09/2026 (docs/historico/MEDICAO_VINCULO_ORGAO.md): a Secretaria da Saúde do
Ceará PUBLICA como `unidade_codigo=240001` do órgão ESTADO DO CEARÁ
(`orgao_cnpj=07954480000179`) e FATURA para nós como `07954571000104`. O
pós-filtro `OrgIdentifier.matches` (COMPRAS/monitor_pncp/pncp_api.py:307)
compara esses dois CNPJs, não casa, e o alvo é gravado como SEM_REGISTRO —
indistinguível de "não existe". 96 dos 146 órgãos (66%) estavam nessa situação,
cobrindo 425 de 727 alvos; UFs inteiras com 0% de achado (CE 0/60, RJ 1/101).

O CONSERTO NÃO AFROUXA O FILTRO. `matches` continua exigindo igualdade exata.
O que muda é que um alvo deixa de ter UMA identidade e passa a ter uma LISTA de
identidades aprovadas por um humano. Assim o falso positivo é zero por
construção: o risco todo se concentra no momento da aprovação, onde alguém está
olhando.

DUAS TRAVAS, ambas medidas — são chaves que PARECEM globais e não são:

1. RAIZ DE CNPJ (8 dígitos). Das 1030 raízes da base, 81 têm matriz+filial e só
   5 são GENÉRICAS (cobrem mais de uma UF): EBSERH (38 CNPJs / 24 UFs),
   Aeronáutica, Marinha, DELOG/Defesa e Grupo Conceição. Nessas, raiz sozinha
   uniria o Hospital Naval de Natal ao do Rio. Além disso a raiz NÃO é o
   conserto principal: no Ceará (07954571 → 07954480) e no Exército
   (10295746 → 00394452) as raízes são diferentes.

2. UASG (`unidade_codigo`). Vem preenchida em 897/897 achados, mas das 87
   distintas só 31 são canônicas (6 dígitos). 15 são código local que a própria
   unidade digitou ('0', '1', '01', '0001', '000000001'...) e QUATRO já apontam
   para mais de um CNPJ: '1' = São José do Rio Preto E Terra Roxa; '01' =
   Campina Grande E Instituto de Proteção à Infância do RN.
   → Só a UASG CANÔNICA é âncora nacional. Código local não vira identidade
     nenhuma: nesses casos o vínculo é gravado pelo CNPJ do publicador, que é
     exato e não colide.
"""
from __future__ import annotations

from services.ddl_unico import uma_vez_por_banco
import json
import logging
import math
import re
import sqlite3
import unicodedata
from datetime import datetime

logger = logging.getLogger(__name__)

#: Raízes de CNPJ que cobrem mais de uma UF na nossa base — raiz sozinha nunca
#: basta nelas (auditado em 09/09/2026 sobre `contratos`).
RAIZES_GENERICAS = frozenset({"15126437", "00394429", "00394502", "00394544", "92787118"})

#: TRAVA 3 — REGRA DO LUIZ (09/09/2026): órgão só se vincula a órgão da MESMA UF,
#: e mesmo dentro da UF há órgãos cujas unidades COMPRAM SEPARADO (a EBSERH é o
#: caso dele). Isso não é preferência: é o que impede o vínculo de arrastar
#: compra de outro estado para dentro do alvo.
#:
#: MEDIDO no PNCP no mesmo dia, contando as UFs de UM ÚNICO CNPJ publicador:
#:   00394452000103 COMANDO DO EXÉRCITO ....... 20 UFs, 70 unidades distintas
#:   15126437000305 EBSERH .................... 20 UFs, 31 unidades distintas
#:   00394429000100 COMANDO DA AERONÁUTICA .... 18 UFs, 26 unidades distintas
#:   07954480000179 ESTADO DO CEARÁ ........... 1 UF (CE), 124 unidades
#: Aprovar o CNPJ do Exército para o alvo do RN traria Minas (39 registros),
#: Paraíba (30) e Rio (25) para dentro de Natal. Para esses órgãos o CNPJ é uma
#: identidade GRANDE DEMAIS — a identidade certa é a UASG canônica, que aponta
#: para UMA unidade. O CNPJ só serve quando o publicador é de uma UF só, como o
#: ESTADO DO CEARÁ.
LIMITE_UFS_PARA_CNPJ = 1

#: SEGUNDO EIXO, achado em 09/09/2026 quando o Luiz observou que a Fundação
#: Estadual de Saúde não compra nem publica — ela ASSINA o contrato conosco.
#: Medimos então quem de fato publica, e o CNPJ do publicador se mostrou largo
#: por um eixo que a contagem de UFs não enxerga: o número de UNIDADES.
#:
#: MEDIDO (unidades distintas por CNPJ publicador, amostra de até 400 registros):
#:      1 SESAP-RN · 1 FUNDO MUN. SAÚDE PB · 1 FUND. PARAIBANA · 1 LIMEIRA
#:      2 SERRA CAIADA · 3 SEC. ADM. PB · 4 CRUZETA · 6 PMSP
#:   ── vão de 6 para 34, sem nada no meio ──
#:     34 VARJOTA · 36 ITAPETININGA · 41 FORTALEZA · 252 ESTADO DO CEARÁ
#:
#: O ESTADO DO CEARÁ publica para SEGURANÇA PÚBLICA, POLÍCIA MILITAR, CORPO DE
#: BOMBEIROS, PERÍCIA FORENSE e o Gabinete. Vincular a Secretaria da Saúde ao
#: CNPJ dele traria a segurança pública inteira para dentro de um alvo de
#: medicamento — o mesmo erro da EBSERH, só que dentro de uma UF.
LIMITE_UNIDADES_PARA_CNPJ = 6


def cnpj_e_identidade_segura(ufs_do_publicador, unidades: int | None = None) -> bool:
    """O CNPJ do publicador serve como identidade, ou é largo demais?

    Precisa ser estreito nos DOIS eixos:
      - UMA UF (senão junta unidades que compram separado — EBSERH, comandos
        militares: um CNPJ em 24-25 estados);
      - POUCAS UNIDADES (senão junta secretarias que não têm relação — o
        ESTADO DO CEARÁ tem 252, incluindo Polícia Militar e Bombeiros).

    Falha em qualquer um dos dois → a identidade tem que ser a UASG, que aponta
    para UMA unidade. Sem medição devolvemos False: não ter medido não é o mesmo
    que estar tudo bem.
    """
    ufs = {str(u).upper().strip() for u in (ufs_do_publicador or []) if str(u).strip()}
    if not (0 < len(ufs) <= LIMITE_UFS_PARA_CNPJ):
        return False
    if unidades is None:
        return False
    return 0 < int(unidades) <= LIMITE_UNIDADES_PARA_CNPJ

#: Só conectivos. NÃO ponha aqui palavras como ESTADO, SAUDE ou MUNICIPIO:
#: elas carregam informação, e removê-las fazia "SECR DE SAUDE DO ESTADO DO
#: CEARA" e "ESTADO DO CEARA" colapsarem em {CEARA} × {CEARA} = Jaccard 1,00,
#: um casamento perfeito construído sobre uma palavra só.
STOP_ORGAO = frozenset({"DE", "DA", "DO", "DAS", "DOS", "E", "A", "O", "EM", "NO", "NA"})

#: Abreviações da nossa base de contratos, que o PNCP escreve por extenso.
ABREVIACOES = {
    "SECR": "SECRETARIA", "SEC": "SECRETARIA", "SECRET": "SECRETARIA",
    "MUNIC": "MUNICIPIO", "MUN": "MUNICIPIO", "HOSP": "HOSPITAL",
    "EST": "ESTADO", "ESTDE": "ESTADO", "FUND": "FUNDACAO", "INST": "INSTITUTO",
    "SERV": "SERVICOS", "GDENORTE": "GRANDE NORTE", "SAU": "SAUDE",
}

#: SUBSTITUÍDO em 10/09/2026 por peso medido (`idf_do_vocabulario`). A lista à
#: mão era a versão pobre do ajuste por frequência: alguém tinha que lembrar de
#: cada palavra, e ela não sabia QUANTO cada uma pesa. Mantida só como semente
#: de diagnóstico; nenhuma decisão depende dela.
TOKENS_GENERICOS = frozenset({
    "SECRETARIA", "SAUDE", "ESTADO", "MUNICIPIO", "MUNICIPAL", "ESTADUAL",
    "FUNDO", "FUNDACAO", "HOSPITAL", "GERAL", "COMANDO", "PUBLICA", "SERVICOS",
    "GESTAO", "ADMINISTRACAO", "CENTRAL", "INSTITUTO", "EMPRESA", "BRASILEIRA",
})

#: O nome do órgão NUNCA decide sozinho, e isto é medido, não cautela genérica:
#: 204 pares em que o CNPJ do alvo e o do publicador são O MESMO (logo, a mesma
#: entidade por definição) foram pontuados pelo nome, e **29% ficariam abaixo de
#: 0,50**. O motivo está visível na amostra — `contratos.orgao` vem truncado e
#: com abreviação colada:
#:     "INSTPROTASSISTINFANCIA RIO GDENORT" × "INSTITUTO DE PROTECAO E ASSIST..."
#:     "HOSPDAS CLIN FAC DE MED DA U"       × "HOSPITAL DAS CLINICAS DA FACUL..."
#:     "PREFEITURA MUNICIPAL DE ARARAQ"     × "MUNICIPIO DE ARARAQUARA"
#: Palavra sem espaço não vira token, e nenhum esquema de peso conserta isso.
#: Por isso o nome ENTRA como sinal e RANQUEIA a fila — quem veta é a estrutura
#: (UF, esfera, o par órgão×unidade).
LIMIAR_NOME_SOZINHO = 0.45

#: Peso mínimo para um candidato virar SUGESTÃO na tela.
#:
#: Medido em 10/09/2026 contra o vocabulário real (1.232 nomes): os candidatos
#: que o Luiz reprovou somam exatamente 1,5 — `uf` (0,5) + `uasg_canonica` (1,0),
#: ou seja, "está na mesma UF e tem um código de unidade bem-formado". Isso não
#: é evidência de nada: descreve metade do PNCP.
#:
#:   COMANDO DO EXERCITO × COMANDO DA MARINHA .......... 1,5  reprovado
#:   HOSP NAVAL DE NATAL × COMANDO DO EXERCITO ......... 1,5  reprovado
#:   HOSP GERAL FORTALEZA × ESTADO DO CEARÁ ............ 1,5  reprovado
#:   SESA-CE × ESTADO DO CEARÁ ......................... 4,5  tem que ficar
#:
#: O piso em 2,0 exige ao menos UMA evidência de identidade — nome que se
#: sustenta (2,0/3,0) ou raiz de CNPJ não-genérica (2,0). O CUSTO é conhecido e
#: aceito: `contratos.orgao` vem truncado ("HOSPDAS CLIN FAC DE MED DA U"), e
#: onde o nome não é legível o candidato certo também não alcança o piso. Esses
#: casos ficam para o cadastro manual e para a listagem de descartados no log —
#: preferimos perder recall a devolver a fila que o Luiz reprovou.
PISO_DA_SUGESTAO = 2.0

TIPOS_IDENTIDADE = ("cnpj", "uasg", "nome")
STATUS = ("sugerido", "aprovado", "rejeitado")


def so_digitos(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def normalizar(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9 ]", " ", s.upper()).strip()


#: Esfera: o veto mais barato que existe, e o que mata "fundação municipal ×
#: secretaria estadual" — o caso que o Luiz reprovou em 10/09/2026.
#:
#: Está PRONTO nas duas pontas e nunca foi usado:
#:   - nosso lado: `contratos.esfera` — ESTADUAL 15.550 · FEDERAL 8.534 ·
#:     MUNICIPAL 7.849 · PRIVADO 109 · AUTARQUIA 17 · INSTITUIÇÃO 16;
#:   - lado do PNCP: `esfera_nome` no payload da `/api/search/`. MEDIDO em
#:     10/09/2026: 50 de 50 registros preenchidos, valores "Estadual",
#:     "Municipal", "Federal".
#: Custo: ZERO requisição a mais, zero dependência de cadastro externo.
_ESFERA = {"F": "F", "E": "E", "M": "M",
           "FEDERAL": "F", "ESTADUAL": "E", "DISTRITAL": "E", "MUNICIPAL": "M"}


def esfera_norm(valor) -> str:
    """'Estadual' → 'E'. Devolve '' para o que não é esfera.

    AUTARQUIA, INSTITUIÇÃO e PRIVADO aparecem em `contratos.esfera` mas são
    forma jurídica, não esfera — viram '' e NÃO vetam nada. Vetar com base em
    dado que não é esfera seria trocar um erro por outro.
    """
    return _ESFERA.get(normalizar(valor), "")


def esferas_conflitam(a, b) -> bool:
    """Só conflita quando as DUAS são conhecidas e diferentes."""
    ea, eb = esfera_norm(a), esfera_norm(b)
    return bool(ea and eb and ea != eb)


def uasg_canonica(valor) -> bool:
    """UASG do SIAFI: exatamente 6 dígitos e sem zero à esquerda.

    Tudo que não passa aqui é código local da unidade e NÃO é chave nacional —
    ver a trava 2 no topo do módulo.
    """
    return bool(re.fullmatch(r"[1-9]\d{5}", str(valor or "").strip()))


def tokens_orgao(nome) -> set[str]:
    saida = set()
    for t in normalizar(nome).split():
        t = ABREVIACOES.get(t, t)
        for parte in t.split():
            if len(parte) > 2 and parte not in STOP_ORGAO:
                saida.add(parte)
    return saida


def idf_do_vocabulario(db) -> dict:
    """Quanto cada palavra pesa, medido na nossa própria base.

    "Documento" = um NOME DE ÓRGÃO DISTINTO, nunca uma linha de contrato: a
    SESA-CE tem 340 contratos e sozinha entortaria o vocabulário inteiro.
    Fonte: `contratos.orgao` + `pncp_cruzamentos.orgao_pncp` (1.232 nomes,
    1.248 tokens, medido em 10/09/2026).

    Medido no mesmo dia, o que a lista à mão não sabia dizer:
        MUNICIPIO 49,4% dos nomes (idf 0,71) · SAUDE 17,5% (1,75)
        ESTADO 8,2% (2,50) · SECRETARIA 5,8% (2,84) · COMANDO 1,4% (4,28)
        CEARA 0,4% (5,51) · MARINHA 0,5% (5,32) · EXERCITO 0,2% (6,02)

    Repare em COMANDO: 4,28 é ALTO. Qualquer corte absoluto de "palavra rara"
    o aceitaria como prova, e Marinha × Exército passaria de novo — foi o que o
    Luiz reprovou. O que separa os dois não é o corte, é a comparação: o peso do
    que DIFERE (EXERCITO 6,02 vs MARINHA 5,32) é maior que o do que coincide.
    """
    conn = db.get_connection()
    try:
        nomes = {r[0] for r in conn.execute(
            "SELECT DISTINCT orgao FROM contratos WHERE TRIM(COALESCE(orgao,'')) <> ''")}
        try:
            nomes |= {r[0] for r in conn.execute(
                "SELECT DISTINCT orgao_pncp FROM pncp_cruzamentos "
                "WHERE TRIM(COALESCE(orgao_pncp,'')) <> ''")}
        except sqlite3.OperationalError:
            pass
    finally:
        conn.close()
    freq: dict[str, int] = {}
    for nome in nomes:
        for t in tokens_orgao(nome):
            freq[t] = freq.get(t, 0) + 1
    total = max(len(nomes), 1)
    # Teto para palavra raríssima: sem ele um erro de digitação (token único no
    # corpus) vira a evidência mais forte da comparação.
    teto = math.log(total) if total > 1 else 1.0
    return {"n": total, "freq": freq, "teto": teto}


def _peso(t: str, idf: dict | None) -> float:
    if not idf:
        return 1.0
    d = idf["freq"].get(t, 0)
    return idf["teto"] if d <= 0 else min(math.log(idf["n"] / d), idf["teto"])


#: Um token casa outro se for prefixo dele, a partir de 5 letras. MEDIDO em
#: 10/09/2026: `contratos.orgao` vem TRUNCADO, e o corte cai no meio da palavra —
#: "HOSPITAL GERAL DE FORTALEZ" (a unidade, no PNCP) contra "HOSP GERAL DE
#: FORTALEZA" (o nosso contrato). Como token, `FORTALEZ` e `FORTALEZA` são
#: palavras diferentes, e um vínculo CERTO que o Luiz tinha aprovado não
#: alcançava o piso.
#:
#: Efeito medido, e é limpo — os cinco pares que ele reprovou NÃO se movem:
#:   EXERCITO×MARINHA 0,27→0,27 · AERONÁUTICA×MARINHA 0,28→0,28
#:   HOSP NAVAL×EXÉRCITO 0,00→0,00 · JOÃO PESSOA×SEC.ADMIN 0,12→0,12
#: e os truncados voltam:
#:   HOSP GERAL FORTALEZA × HOSPITAL GERAL FORTALEZ ... 0,35 → 1,00
#:   PREFEITURA MUN. ARARAQ × MUNICIPIO DE ARARAQUARA . 0,00 → 0,49
#: Nos 204 pares de verdade (mesmo CNPJ dos dois lados), os que ficavam abaixo
#: de 0,45 caem de 55 para 42.
#:
#: 5 letras é o piso para não casar "SAO"/"SAUDE" ou "INST"/"INSTITUTO" — colar
#: por 3 letras juntaria coisas sem relação. Nomes TOTALMENTE colados
#: ("INSTPROTASSISTINFANCIA") continuam sem solução por token: 0,00 antes e
#: depois. Esses ficam para o cadastro manual.
PREFIXO_MINIMO = 5


def _mesmo_token(t: str, u: str) -> bool:
    if t == u:
        return True
    if len(t) < PREFIXO_MINIMO or len(u) < PREFIXO_MINIMO:
        return False
    return t.startswith(u) or u.startswith(t)


def semelhanca_nome(a, b, idf: dict | None = None) -> float:
    """Quanto o que COINCIDE pesa em relação a tudo que está em jogo.

    Jaccard ponderado pelo peso de cada palavra. O resultado responde à pergunta
    certa: *a evidência a favor é maior que a evidência contra?* Acima de 0,50 o
    que os dois nomes têm em comum vale mais do que aquilo em que diferem.

    Medido em 10/09/2026 (`idf` da nossa base):
        COMANDO DO EXERCITO   × COMANDO DA MARINHA .......... 0,27  ← reprovado
        COMANDO DA AERONAUTICA× COMANDO DA MARINHA .......... 0,28  ← reprovado
        FUNDO MUNICIPAL SAUDE × SECRETARIA ESTADO SAUDE ..... 0,14  ← reprovado
        HOSP NAVAL DE NATAL   × COMANDO DO EXERCITO ......... 0,00  ← reprovado
        SECR SAUDE ESTADO CEARÁ × ESTADO DO CEARÁ ........... 0,64  ← tem que ficar
        HOSP GERAL FORTALEZA  × HOSPITAL GERAL FORTALEZA .... 1,00  ← tem que ficar

    Sem `idf` cai para Jaccard simples — degrada, não quebra.
    """
    A, B = tokens_orgao(a), tokens_orgao(b)
    if not (A and B):
        return 0.0
    casados_a = {t for t in A if any(_mesmo_token(t, u) for u in B)}
    casados_b = {u for u in B if any(_mesmo_token(t, u) for t in A)}
    favor = sum(_peso(t, idf) for t in casados_a)
    contra = sum(_peso(t, idf) for t in (A - casados_a) | (B - casados_b))
    total = favor + contra
    return favor / total if total else 0.0


# ── Esquema ──────────────────────────────────────────────────────────────────

# 10/11/2026: uma vez por banco em cada processo (services/ddl_unico.py).
@uma_vez_por_banco
def garantir_tabela(db) -> None:
    """Cria a tabela se não existir. Idempotente, chamada no começo de tudo."""
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS orgao_vinculos (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                cnpj_alvo    TEXT NOT NULL,          -- CNPJ do NOSSO contrato (dígitos)
                uf           TEXT NOT NULL DEFAULT '', -- UF do alvo: vínculo NUNCA cruza UF
                tipo         TEXT NOT NULL,          -- cnpj | uasg | nome
                ancora_cnpj  TEXT NOT NULL DEFAULT '', -- tipo uasg: o CNPJ que dá sentido ao código
                valor        TEXT NOT NULL,          -- dígitos, ou nome normalizado
                status       TEXT NOT NULL DEFAULT 'sugerido',
                origem       TEXT NOT NULL DEFAULT 'sugerido',  -- manual|sugerido|expansao_uasg
                score        REAL DEFAULT 0,
                sinais       TEXT DEFAULT '',
                evidencia    TEXT DEFAULT '',        -- json {numero_controle, nome, uf, achados}
                criado_em    TIMESTAMP,
                decidido_em  TIMESTAMP,
                ativo        INTEGER NOT NULL DEFAULT 1
            )
        """)
        # Uma identidade só pode existir uma vez por alvo. A rejeição também
        # ocupa a chave — é assim que ela impede a re-sugestão eterna.
        # A chave inclui a âncora: o código 240001 do ESTADO DO CEARÁ e o 240001
        # da Comissão Demarcadora do Pará são unidades diferentes (ver B1 em
        # docs/PLANO_VINCULO_ORGAO_V2.md).
        # `CREATE UNIQUE INDEX IF NOT EXISTS` NÃO recria um índice que já existe
        # com outra definição: o índice antigo, sem `ancora_cnpj`, sobrevivia e
        # rejeitava a mesma unidade sob órgãos diferentes — exatamente o que o B1
        # precisa permitir. Derrubar e refazer é a única forma.
        antigo = cur.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name=?",
            ("idx_orgao_vinculos_chave",)).fetchone()
        if antigo and "ancora_cnpj" not in (antigo[0] or ""):
            cur.execute("DROP INDEX idx_orgao_vinculos_chave")
        cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_orgao_vinculos_chave
                       ON orgao_vinculos(cnpj_alvo, tipo, valor, ancora_cnpj)""")
        cur.execute("""CREATE INDEX IF NOT EXISTS idx_orgao_vinculos_status
                       ON orgao_vinculos(status, ativo)""")
        # Migração para bancos criados antes da trava 3 (regra da mesma UF).
        for coluna, ddl in (
            ("uf", "ALTER TABLE orgao_vinculos ADD COLUMN uf TEXT NOT NULL DEFAULT ''"),
            ("ancora_cnpj",
             "ALTER TABLE orgao_vinculos ADD COLUMN ancora_cnpj TEXT NOT NULL DEFAULT ''"),
        ):
            try:
                cur.execute(f"SELECT {coluna} FROM orgao_vinculos LIMIT 1")
            except sqlite3.OperationalError:
                cur.execute(ddl)
        conn.commit()
    finally:
        conn.close()


# ── Leitura ──────────────────────────────────────────────────────────────────

def identidades(db, cnpj_alvo: str, status: str = "aprovado") -> list[dict]:
    """Identidades de um alvo, no status pedido. Nunca inclui o CNPJ próprio."""
    cnpj_alvo = so_digitos(cnpj_alvo)
    if not cnpj_alvo:
        return []
    conn = db.get_connection()
    try:
        conn.row_factory = sqlite3.Row
        linhas = conn.execute(
            "SELECT * FROM orgao_vinculos WHERE cnpj_alvo=? AND status=? AND ativo=1",
            (cnpj_alvo, status)).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [dict(l) for l in linhas]


def termos_de_busca(db, cnpj_alvo: str) -> list[str]:
    """CNPJs a CONSULTAR no PNCP para este alvo — o dele primeiro.

    Identidade de unidade NÃO entra aqui, e este é o conserto do B1: o código de
    unidade não é chave nacional (240001 é a SECRETARIA DA SAUDE dentro do ESTADO
    DO CEARÁ *e* a 1ª Comissão Demarcadora de Limites do Pará no cadastro federal).
    `OrgIdentifier.matches` com `kind="uasg"` compara só `unidade_codigo`, então
    usá-la como identificador traria a unidade errada de outro órgão.

    Por isso um vínculo de unidade CONSULTA pelo CNPJ âncora — que traz demais — e
    o recorte fino é feito depois, em `filtro_de_identidades`, comparando o PAR.
    Mesmo número de requisições; a precisão sai do pós-filtro.
    """
    cnpj_alvo = so_digitos(cnpj_alvo)
    saida = [cnpj_alvo] if cnpj_alvo else []
    for ident in identidades(db, cnpj_alvo):
        if ident["tipo"] == "cnpj":
            termo = so_digitos(ident.get("valor"))
        elif ident["tipo"] == "uasg":
            termo = so_digitos(ident.get("ancora_cnpj"))
            if not termo:
                logger.warning("Vínculo de unidade sem CNPJ âncora ignorado: %r "
                               "(alvo %s) — ver B1 no plano V2.",
                               ident.get("valor"), cnpj_alvo)
                continue
        else:
            termo = str(ident.get("valor") or "").strip()
        if termo and termo not in saida:
            saida.append(termo)
    return saida


def filtro_de_identidades(db, cnpj_alvo: str) -> dict:
    """O que é aceitável para este alvo, do lado do publicador.

    Devolve {"cnpjs": {...}, "pares": {(cnpj, codigo), ...}}:
      - `cnpjs` — publicadores aceitos por inteiro (identidade de CNPJ aprovada);
      - `pares` — unidade a unidade, para publicador largo demais para valer inteiro.

    Um registro do PNCP passa se o CNPJ estiver em `cnpjs` OU se o par
    (orgao_cnpj, unidade_codigo) estiver em `pares`. O CNPJ próprio do alvo é
    tratado à parte pelo chamador (é o comportamento histórico, não é vínculo).
    """
    cnpjs, pares = set(), set()
    for ident in identidades(db, so_digitos(cnpj_alvo)):
        if ident["tipo"] == "cnpj":
            cnpjs.add(so_digitos(ident.get("valor")))
        elif ident["tipo"] == "uasg":
            ancora = so_digitos(ident.get("ancora_cnpj"))
            codigo = str(ident.get("valor") or "").strip()
            if ancora and codigo:
                pares.add((ancora, codigo))
    return {"cnpjs": {c for c in cnpjs if c}, "pares": pares}


def sugestoes_pendentes(db, limite: int = 200) -> list[dict]:
    conn = db.get_connection()
    try:
        conn.row_factory = sqlite3.Row
        # O piso é aplicado na LEITURA, não só na gravação: as regras evoluem, e
        # sugestão gravada sob regra velha não pode continuar pedindo um clique.
        # (Para essas linhas o peso não muda — os componentes que somavam 1,5,
        # `uf` e `uasg_canonica`, continuam valendo o mesmo.)
        #
        # EXCEÇÃO: 'irmao' e 'expansao_uasg' não são julgados pelo piso. A
        # evidência deles não é o nome — é estrutural: "outro CNPJ do MESMO
        # comprador já tem este vínculo", ou "este código já foi aprovado e
        # apareceu sob outro CNPJ". Aplicar um limiar de semelhança de nome a
        # isso seria medir com a régua errada.
        linhas = conn.execute("""
            SELECT v.*,
                   COALESCE(
                     (SELECT MIN(orgao_contrato) FROM pncp_cruzamentos c
                       WHERE c.cnpj_orgao = v.cnpj_alvo),
                     (SELECT MIN(orgao) FROM contratos t
                       WHERE REPLACE(REPLACE(REPLACE(t.cnpj,'.',''),'/',''),'-','')
                             = v.cnpj_alvo)
                   ) AS orgao_alvo
            FROM orgao_vinculos v
            WHERE v.status='sugerido' AND v.ativo=1
              AND (COALESCE(v.score, 0) >= ? OR v.origem IN ('irmao', 'expansao_uasg'))
            ORDER BY v.score DESC, v.id
            LIMIT ?""", (PISO_DA_SUGESTAO, int(limite))).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    saida = []
    for l in linhas:
        d = dict(l)
        # Linhas anteriores ao B1: vínculo de unidade sem CNPJ âncora. Não dá
        # para honrar (o código sozinho não identifica unidade nenhuma), então
        # não são oferecidas para aprovação — aprovar o que não se pode aplicar
        # é pior do que não mostrar.
        if d.get("tipo") == "uasg" and not so_digitos(d.get("ancora_cnpj")):
            logger.warning("Sugestão %s ignorada: unidade %r sem CNPJ âncora (pré-B1).",
                           d.get("id"), d.get("valor"))
            continue
        try:
            d["evidencia"] = json.loads(d.get("evidencia") or "{}")
        except Exception:
            d["evidencia"] = {}
        saida.append(d)
    return saida


# ── Escrita ──────────────────────────────────────────────────────────────────

def registrar(db, cnpj_alvo: str, tipo: str, valor: str, *, status: str = "sugerido",
              origem: str = "sugerido", score: float = 0.0, sinais: str = "",
              evidencia: dict | None = None, uf: str = "",
              uf_candidato: str = "", ufs_do_publicador=None,
              unidades_do_publicador: int | None = None,
              ancora_cnpj: str = "", esfera_alvo: str = "",
              esfera_candidato: str = "") -> bool:
    """Grava uma identidade. Devolve True se inseriu.

    Nunca sobrescreve uma decisão humana: se a chave já existe com status
    'aprovado' ou 'rejeitado', a chamada é ignorada. É o que impede a descoberta
    semanal de ressuscitar o que o Luiz já recusou.

    TRAVA 3 (regra do Luiz): recusa em dois casos, antes de qualquer score.
      a) UF diferente — órgão só se vincula a órgão da mesma UF;
      b) identidade de CNPJ cujo publicador aparece em mais de uma UF — é larga
         demais e juntaria unidades que compram separado (EBSERH: 20 UFs e 31
         unidades num CNPJ só). Nesses casos a identidade tem que ser a UASG.
    """
    cnpj_alvo, tipo = so_digitos(cnpj_alvo), str(tipo).lower()
    valor = so_digitos(valor) if tipo in ("cnpj", "uasg") else normalizar(valor)
    if not (cnpj_alvo and valor) or tipo not in TIPOS_IDENTIDADE or status not in STATUS:
        return False
    if tipo == "cnpj" and valor == cnpj_alvo:
        return False                      # a identidade própria não se grava
    ancora_cnpj = so_digitos(ancora_cnpj)
    if tipo == "uasg" and len(ancora_cnpj) != 14:
        # B1: código de unidade sozinho não identifica nada. Sem o CNPJ do
        # publicador, 240001 pode ser a Secretaria da Saúde do Ceará ou a 1ª
        # Comissão Demarcadora de Limites do Pará.
        logger.info("Vínculo de unidade recusado: código %r sem CNPJ âncora.", valor)
        return False
    uf = (uf or "").upper().strip()
    uf_candidato = (uf_candidato or "").upper().strip()
    if uf and uf_candidato and uf != uf_candidato:
        logger.info("Vínculo recusado: %s (%s) e %s (%s) são de UFs diferentes.",
                    cnpj_alvo, uf, valor, uf_candidato)
        return False
    if esferas_conflitam(esfera_alvo, esfera_candidato):
        logger.info("Vínculo recusado: %s é %s e %s é %s — esferas diferentes.",
                    cnpj_alvo, esfera_alvo, valor, esfera_candidato)
        return False
    if tipo == "cnpj" and ufs_do_publicador is not None \
            and not cnpj_e_identidade_segura(ufs_do_publicador, unidades_do_publicador):
        logger.info("Vínculo por CNPJ recusado: %s publica em %s UF(s) e %s unidade(s) — "
                    "identidade larga demais, use a UASG.", valor,
                    len(set(ufs_do_publicador or [])), unidades_do_publicador)
        return False
    garantir_tabela(db)
    agora = datetime.now().isoformat(timespec="seconds")
    conn = db.get_connection()
    try:
        cur = conn.cursor()
        ja = cur.execute("SELECT status FROM orgao_vinculos WHERE cnpj_alvo=? AND tipo=? "
                         "AND valor=? AND ancora_cnpj=?",
                         (cnpj_alvo, tipo, valor, ancora_cnpj)).fetchone()
        if ja:
            return False
        cur.execute("""INSERT INTO orgao_vinculos
            (cnpj_alvo,uf,tipo,valor,ancora_cnpj,status,origem,score,sinais,evidencia,
             criado_em,decidido_em,ativo)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)""",
            (cnpj_alvo, uf, tipo, valor, ancora_cnpj, status, origem, float(score), sinais,
             json.dumps(evidencia or {}, ensure_ascii=False), agora,
             agora if status != "sugerido" else None))
        conn.commit()
        return True
    finally:
        conn.close()


def decidir(db, vinculo_id: int, aprovado: bool) -> dict:
    """Aprova ou rejeita uma sugestão. A rejeição é GRAVADA, nunca apagada.

    Aprovar propaga o vínculo para os outros CNPJs do MESMO comprador na mesma
    UF (ver `irmaos`): a SESA-CE tem 5 inscrições e o FUNDO ESTADUAL DE SAUDE
    está unificado a ela à mão. Pedir a mesma decisão quatro vezes deixaria três
    alvos cegos até alguém lembrar.

    Devolve {ok, status, propagados}. `propagados` é o que a tela precisa
    mostrar — entrar sozinho é a regra, entrar em silêncio não é.
    """
    conn = db.get_connection()
    try:
        conn.row_factory = sqlite3.Row
        linha = conn.execute("SELECT * FROM orgao_vinculos WHERE id=?",
                             (int(vinculo_id),)).fetchone()
        if not linha:
            return {"ok": False, "status": "", "propagados": []}
        cur = conn.cursor()
        cur.execute("UPDATE orgao_vinculos SET status=?, decidido_em=? WHERE id=?",
                    ("aprovado" if aprovado else "rejeitado",
                     datetime.now().isoformat(timespec="seconds"), int(vinculo_id)))
        conn.commit()
        vinculo = dict(linha)
    finally:
        conn.close()

    propagados = []
    if aprovado:
        try:
            vinculo["evidencia"] = json.loads(vinculo.get("evidencia") or "{}")
        except Exception:
            vinculo["evidencia"] = {}
        try:
            propagados = propagar_para_irmaos(db, vinculo)
        except Exception as e:
            # Propagação é conveniência: a decisão principal já está gravada e
            # não pode ser desfeita por uma falha aqui.
            logger.warning("Propagação do vínculo %s falhou: %s", vinculo_id, e)
    return {"ok": True, "status": "aprovado" if aprovado else "rejeitado",
            "propagados": propagados}


# ── Expansão automática pela UASG canônica ───────────────────────────────────

def expandir_por_uasg(db, linhas: list[dict]) -> list[dict]:
    """Mesmo código de unidade aparecendo sob um CNPJ NOVO: SUGERE, não aprova.

    A regra que o Luiz pediu era "mesma UASG = mesma unidade, para sempre,
    ainda que o CNPJ mude". Ela valia enquanto eu acreditava que o código de 6
    dígitos fosse chave nacional. **Não é** (B1, medido em 10/09/2026): o mesmo
    240001 é a SECRETARIA DA SAUDE do Ceará e a 1ª Comissão Demarcadora de
    Limites do Pará. Então "o código já aprovado apareceu sob outro CNPJ" tem
    DUAS leituras possíveis — o órgão trocou de inscrição, ou é outra unidade
    com o mesmo número — e não dá para escolher sozinho.

    Por isso vira sugestão de um clique, com a evidência. A regra do Luiz
    sobrevive na parte que é verificável: o par (órgão, código) identifica a
    unidade para sempre, independente do NOME que ela use.

    Na prática isto quase nunca dispara hoje: a consulta vai pelo CNPJ âncora,
    então um CNPJ novo simplesmente não é consultado — o alvo volta a ficar em
    silêncio e a descoberta semanal o repropõe. Fica como rede de segurança
    para dado que chegue por outro caminho.
    """
    expandidos: list[dict] = []
    aprovadas: dict[str, set[str]] = {}
    for l in linhas or []:
        alvo = so_digitos(l.get("cnpj_orgao"))
        uasg = str(l.get("uasg") or "").strip()
        publicador = so_digitos(l.get("numero_controle"))[:14]
        if not (alvo and publicador) or not uasg_canonica(uasg):
            continue
        if alvo not in aprovadas:
            # B1: o par, nunca o código solto.
            aprovadas[alvo] = {(so_digitos(i.get("ancora_cnpj")), str(i["valor"]))
                               for i in identidades(db, alvo) if i["tipo"] == "uasg"}
        codigos = {c for _, c in aprovadas[alvo]}
        ja_conhecido = (publicador, uasg) in aprovadas[alvo]
        if uasg not in codigos or ja_conhecido or publicador == alvo:
            continue
        if registrar(db, alvo, "cnpj", publicador, status="sugerido",
                     origem="expansao_uasg", score=1.0,
                     sinais=f"mesmo_codigo_unidade={uasg}+cnpj_novo",
                     evidencia={"uasg": uasg, "orgao_pncp": l.get("orgao_pncp", ""),
                                "numero_controle": l.get("numero_controle", "")}):
            expandidos.append({"cnpj_alvo": alvo, "cnpj_novo": publicador, "uasg": uasg,
                               "orgao_pncp": l.get("orgao_pncp", "")})
            logger.warning("Código de unidade %s apareceu sob CNPJ novo %s para o alvo %s "
                           "(%s) — SUGERIDO, não aprovado (ver B1 do plano V2).",
                           uasg, publicador, alvo, l.get("orgao_pncp", ""))
    return expandidos


def expansoes_automaticas(db, limite: int = 100) -> list[dict]:
    """Os vínculos que entraram sozinhos: expansão por UASG canônica e
    propagação para os outros CNPJs do mesmo comprador. A tela mostra os dois."""
    conn = db.get_connection()
    try:
        conn.row_factory = sqlite3.Row
        linhas = conn.execute(
            """SELECT * FROM orgao_vinculos
               WHERE origem IN ('expansao_uasg','propagado') AND ativo=1
               ORDER BY criado_em DESC LIMIT ?""", (int(limite),)).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [dict(l) for l in linhas]


# ── Descoberta (SUGERE; quem aprova é o humano) ───────────────────────────────

def orgaos_cegos(db, limite: int = 20) -> list[dict]:
    """Órgãos com alvos e NENHUM achado real — o sinal que hoje é descartado.

    O SEM_REGISTRO persistente é exatamente o gatilho: em vez de tratar o
    silêncio como resposta, ele vira a fila de trabalho da descoberta.
    """
    conn = db.get_connection()
    try:
        conn.row_factory = sqlite3.Row
        linhas = conn.execute("""
            SELECT cnpj_orgao, MIN(orgao_contrato) AS orgao, MIN(uf_cliente) AS uf,
                   COUNT(DISTINCT principio_ativo) AS alvos,
                   SUM(CASE WHEN numero_controle <> '' THEN 1 ELSE 0 END) AS achados
            FROM pncp_cruzamentos
            GROUP BY cnpj_orgao HAVING achados = 0
            ORDER BY alvos DESC LIMIT ?""", (int(limite),)).fetchall()
    finally:
        conn.close()
    return [dict(l) for l in linhas]


def esfera_do_alvo(db, cnpj: str) -> str:
    """A esfera do nosso cliente, como está em `contratos.esfera`.

    Pega a mais frequente: o mesmo CNPJ pode ter linhas com o campo em branco.
    """
    conn = db.get_connection()
    try:
        linhas = conn.execute("""
            SELECT esfera, COUNT(*) n FROM contratos
            WHERE REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') = ?
              AND TRIM(COALESCE(esfera,'')) <> ''
            GROUP BY esfera ORDER BY n DESC LIMIT 1""", (so_digitos(cnpj),)).fetchall()
    except Exception as e:
        logger.warning("Esfera do alvo %s indisponível: %s", cnpj, e)
        return ""
    finally:
        conn.close()
    return str(linhas[0][0]) if linhas else ""


def _moleculas_do_orgao(db, cnpj: str, quantas: int = 3) -> list[str]:
    """As moléculas de maior valor contratado — a descoberta não precisa de todas."""
    conn = db.get_connection()
    try:
        linhas = conn.execute("""
            SELECT UPPER(TRIM(principio_ativo)) pa, SUM(COALESCE(vl_total,0)) v
            FROM contratos
            WHERE REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') = ?
              AND TRIM(COALESCE(principio_ativo,'')) <> ''
            GROUP BY pa ORDER BY v DESC LIMIT ?""", (so_digitos(cnpj), int(quantas))).fetchall()
    finally:
        conn.close()
    return [normalizar(l[0]) for l in linhas if l[0]]


def pontuar(alvo_nome: str, alvo_cnpj: str, alvo_uf: str, cand: dict,
            idf: dict | None = None) -> tuple[float, list[str]]:
    """Sinais de parentesco entre o nosso órgão e um publicador candidato.

    O peso é do NOME e da raiz não-genérica. "o publicador também é nosso
    cliente" NÃO entra: qualquer cliente nosso que publique naquela UF casaria
    esse sinal — foi o erro do primeiro score, que dava 10/10 falsamente
    (ver docs/historico/MEDICAO_VINCULO_ORGAO.md).
    """
    sinais: list[str] = []
    peso = 0.0
    cc = so_digitos(cand.get("cnpj"))
    if cc[:8] and cc[:8] == so_digitos(alvo_cnpj)[:8]:
        if cc[:8] in RAIZES_GENERICAS:
            sinais.append("raiz_generica")     # marca, mas não pontua sozinha
        else:
            sinais.append("raiz"); peso += 2.0
    # O nome da UNIDADE conta tanto quanto o do órgão: foi ele que entregou o
    # caso do Ceará ("SECRETARIA DA SAUDE" dentro de "ESTADO DO CEARA"), e
    # `OrgIdentifier.matches` nunca olha para ele quando o identificador é CNPJ.
    sem = max(semelhanca_nome(alvo_nome, cand.get("orgao_nome"), idf),
              semelhanca_nome(alvo_nome, cand.get("unidade_nome"), idf))
    if sem >= LIMIAR_NOME_SOZINHO:
        # O que coincide pesa mais do que o que difere.
        sinais.append(f"nome={sem:.2f}"); peso += 3.0 if sem >= 0.60 else 2.0
    elif sem > 0:
        # Coincidiu em alguma coisa, mas o que difere pesa mais. É o caso de
        # COMANDO DO EXERCITO × COMANDO DA MARINHA (0,27): não é evidência.
        sinais.append(f"nome_fraco={sem:.2f}")
    if str(cand.get("uf") or "").upper() == str(alvo_uf or "").upper():
        sinais.append("uf"); peso += 0.5
    if any(uasg_canonica(u) for u in cand.get("uasgs") or []):
        sinais.append("uasg_canonica"); peso += 1.0
    return peso, sinais


def _perfil_do_publicador(client, cnpj: str) -> tuple[list[str], int]:
    """Quão LARGA é a identidade desse CNPJ: em quantas UFs e quantas unidades.

    Uma requisição, e ela decide se o vínculo pode ser pelo CNPJ ou tem que ser
    pela UASG. Os dois eixos importam e são independentes:
      COMANDO DO EXÉRCITO ... 24 UFs, 70 unidades  → largo pelas UFs
      ESTADO DO CEARÁ ....... 1 UF, 252 unidades   → largo pelas unidades
      SESAP-RN .............. 1 UF, 1 unidade      → estreito, CNPJ serve

    A amostra (200 registros) subestima quem é grande, o que é o erro seguro:
    quem parece largo, é.
    """
    alvo = so_digitos(cnpj)
    payload = client.search_page(q=alvo, tipo_documento="contrato",
                                 pagina=1, tam_pagina=200)
    ufs, unidades = set(), set()
    for it in (payload.get("items") or []):
        if so_digitos(it.get("orgao_cnpj")) != alvo:
            continue                     # a busca do PNCP é fuzzy
        if it.get("uf"):
            ufs.add(str(it["uf"]).upper().strip())
        if it.get("unidade_codigo"):
            unidades.add(str(it["unidade_codigo"]).strip())
    return sorted(ufs), len(unidades)


def descobrir(db, *, limite_orgaos: int = 20, moleculas_por_orgao: int = 3,
              dias: int = 365, progresso=None) -> dict:
    """Segunda passada nos órgãos cegos: busca SEM o CNPJ, só molécula + UF.

    Custo MEDIDO em 09/09/2026: 60 requisições para 10 órgãos × 3 moléculas
    (2 tipos de documento por par), 0 erros. Não roda na varredura diária —
    é semanal, e só onde o silêncio é persistente.

    Grava SUGESTÕES. Não aprova nada, não altera `pncp_cruzamentos`, não mexe
    na varredura. Devolve o resumo do que sugeriu.
    """
    from datetime import date, timedelta
    from COMPRAS.monitor_pncp.pncp_api import PNCPClient, SearchConfig

    garantir_tabela(db)
    hoje = date.today()
    inicio = (hoje - timedelta(days=int(dias))).isoformat()
    alvos = orgaos_cegos(db, limite=limite_orgaos)
    idf = idf_do_vocabulario(db)     # uma vez por rodada, não por candidato
    sugeridos, requisicoes, descartados, erros = 0, 0, 0, []

    with PNCPClient() as client:
        for i, alvo in enumerate(alvos, start=1):
            cnpj, nome, uf = so_digitos(alvo["cnpj_orgao"]), alvo["orgao"] or "", alvo["uf"] or ""
            if progresso:
                progresso(f"{nome[:40]} ({uf})", i, len(alvos))
            esfera_alvo = esfera_do_alvo(db, cnpj)
            cands: dict[str, dict] = {}
            for mol in _moleculas_do_orgao(db, cnpj, moleculas_por_orgao):
                cfg = SearchConfig(
                    keywords=[mol],
                    identifiers=[],            # <- o ponto de toda a manobra
                    date_start=inicio, date_end=hoje.isoformat(),
                    tipos_documento=("edital", "contrato"),
                    ufs=[uf] if uf else [],
                    max_records=1_000, max_workers=2,
                )
                try:
                    brutos = client.search(cfg)
                    requisicoes += 2
                except Exception as e:
                    erros.append(f"{nome}/{mol}: {e}")
                    continue
                for it in brutos:
                    cc = so_digitos(it.get("orgao_cnpj"))
                    if not cc or cc == cnpj:
                        continue
                    c = cands.setdefault(cc, {"cnpj": cc, "orgao_nome": it.get("orgao_nome") or "",
                                              "unidade_nome": it.get("unidade_nome") or "",
                                              "uf": it.get("uf") or "", "uasgs": set(),
                                              "achados": 0, "moleculas": set(),
                                              "numero_controle": "",
                                              "esfera": it.get("esfera_nome") or ""})
                    c["achados"] += 1
                    c["moleculas"].add(mol)
                    if it.get("unidade_codigo"):
                        c["uasgs"].add(str(it["unidade_codigo"]).strip())
                    if not c["numero_controle"]:
                        c["numero_controle"] = it.get("numero_controle_pncp") or ""
                    if not c["unidade_nome"]:
                        c["unidade_nome"] = it.get("unidade_nome") or ""
                    if not c["esfera"]:
                        c["esfera"] = it.get("esfera_nome") or ""

            for c in sorted(cands.values(), key=lambda x: -x["achados"])[:6]:
                c["uasgs"] = sorted(c["uasgs"])
                peso, sinais = pontuar(nome, cnpj, uf, c, idf)
                if peso < PISO_DA_SUGESTAO:
                    # "mesma UF + código bem-formado" descreve metade do PNCP.
                    # Sem evidência de identidade, não vale o clique do humano.
                    descartados += 1
                    logger.info("Candidato descartado (peso %.1f < %.1f): %s × %s [%s]",
                                peso, PISO_DA_SUGESTAO, nome[:30],
                                c.get("orgao_nome", "")[:30], "+".join(sinais))
                    continue
                if esferas_conflitam(esfera_alvo, c.get("esfera")):
                    # Fundação municipal não compra pela secretaria estadual.
                    # Veto antes do score, sem consultar nome nenhum.
                    continue

                # TRAVA 3: o CNPJ do publicador é identidade estreita o bastante?
                # Uma requisição a mais por candidato, e ela decide se o vínculo
                # pode ser pelo CNPJ ou tem que ser pela UASG.
                try:
                    ufs_pub, unid_pub = _perfil_do_publicador(client, c["cnpj"])
                    requisicoes += 1
                except Exception as e:
                    erros.append(f"perfil {c['cnpj']}: {e}")
                    continue
                canonicas = [u for u in c["uasgs"] if uasg_canonica(u)]
                ev = {"orgao_nome": c["orgao_nome"], "unidade_nome": c["unidade_nome"],
                      "uf": c["uf"], "achados": c["achados"],
                      "moleculas": sorted(c["moleculas"]), "uasgs": c["uasgs"],
                      "numero_controle": c["numero_controle"],
                      "uasgs_canonicas": canonicas,
                      "ufs_do_publicador": sorted(ufs_pub),
                      "unidades_do_publicador": unid_pub,
                      "esfera": c.get("esfera", ""), "esfera_alvo": esfera_alvo,
                      "cnpj_publicador": c["cnpj"]}

                if cnpj_e_identidade_segura(ufs_pub, unid_pub):
                    # Publicador de uma UF só (ESTADO DO CEARÁ): o CNPJ serve.
                    if registrar(db, cnpj, "cnpj", c["cnpj"], score=peso,
                                 sinais="+".join(sinais), evidencia=ev,
                                 uf=uf, uf_candidato=c["uf"], ufs_do_publicador=ufs_pub,
                                 unidades_do_publicador=unid_pub,
                                 esfera_alvo=esfera_alvo, esfera_candidato=c.get("esfera")):
                        sugeridos += 1
                else:
                    # Publicador nacional (Exército: 20 UFs / 70 unidades; EBSERH:
                    # 20 UFs / 31 unidades). Vincular pelo CNPJ traria compra de
                    # outro estado. Sugere-se UNIDADE por UNIDADE, e só as que
                    # apareceram na UF do alvo.
                    motivo = (f"publicador em {len(set(ufs_pub))} UFs"
                              if len(set(ufs_pub)) > LIMITE_UFS_PARA_CNPJ
                              else f"publicador com {unid_pub} unidades")
                    ev = dict(ev, motivo_uasg=motivo)
                    for u in canonicas:
                        if registrar(db, cnpj, "uasg", u, ancora_cnpj=c["cnpj"], score=peso,
                                     esfera_alvo=esfera_alvo, esfera_candidato=c.get("esfera"),
                                     sinais="+".join(sinais + ["identidade=uasg"]),
                                     evidencia=dict(ev, uasg=u),
                                     uf=uf, uf_candidato=c["uf"]):
                            sugeridos += 1
    return {"orgaos": len(alvos), "sugeridos": sugeridos,
            "descartados_por_peso": descartados,
            "requisicoes": requisicoes, "erros": erros}


# ── Irmãos: o mesmo comprador sob mais de um CNPJ ────────────────────────────

def irmaos(db, cnpj_alvo: str) -> list[dict]:
    """Outros CNPJs que são O MESMO COMPRADOR que `cnpj_alvo`, na MESMA UF.

    Duas fontes, e só isso — nada é inferido:

    1. **`clientes_unificados`**, que o Luiz preenche à mão. É lá que está
       "FUNDO ESTADUAL DE SAUDE" ≡ "SECR DE SAUDE DO ESTADO DO CEARA" no CE.
       A chave é (UF, nome), então a tradução é
       CNPJ → (UF, nome) → nome equivalente → CNPJ do equivalente.

    2. **Mesma raiz de CNPJ na mesma UF**, quando a raiz NÃO é genérica —
       são matriz e filiais da mesma secretaria. A SESA-CE aparece na base sob
       `/0001-04`, `/0013-48`, `/0014-29`, `/0022-39` e `/0038-04`: cinco
       inscrições, um comprador. As 5 raízes de `RAIZES_GENERICAS` ficam de
       fora justamente porque lá filial ≠ comprador (EBSERH e os comandos
       militares — cada unidade compra por si).

    A UF entra nas duas fontes como condição, nunca como palpite: vínculo não
    cruza UF (trava 3).
    """
    cnpj_alvo = so_digitos(cnpj_alvo)
    if not cnpj_alvo:
        return []
    conn = db.get_connection()
    try:
        conn.row_factory = sqlite3.Row
        linhas = conn.execute("""
            SELECT DISTINCT REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','') AS d,
                   orgao, UPPER(TRIM(COALESCE(uf_cliente,''))) AS uf
            FROM contratos WHERE TRIM(COALESCE(cnpj,'')) <> ''
        """).fetchall()
        try:
            equiv = db.carregar_mapa_equiv_clientes(conn=conn, norm_fn=normalizar) or {}
        except Exception as e:
            logger.warning("Equivalências de clientes indisponíveis: %s", e)
            equiv = {}
    finally:
        conn.close()

    base = [dict(l) for l in linhas if len(str(l["d"] or "")) == 14]
    eu = next((b for b in base if b["d"] == cnpj_alvo), None)
    if not eu:
        return []
    minha_uf, meu_nome = eu["uf"], normalizar(eu["orgao"])
    nomes_equivalentes = {n for n in equiv.get((minha_uf, meu_nome), set())}

    saida, vistos = [], {cnpj_alvo}
    for b in base:
        if b["d"] in vistos or b["uf"] != minha_uf:
            continue
        nome_b = normalizar(b["orgao"])
        if nome_b in nomes_equivalentes:
            motivo = "unificação de clientes"
        elif b["d"][:8] == cnpj_alvo[:8] and cnpj_alvo[:8] not in RAIZES_GENERICAS:
            motivo = "mesma raiz de CNPJ na mesma UF"
        else:
            continue
        vistos.add(b["d"])
        saida.append({"cnpj": b["d"], "orgao": b["orgao"], "uf": b["uf"], "motivo": motivo})
    return saida


def propagar_para_irmaos(db, vinculo: dict) -> list[dict]:
    """Um vínculo aprovado vale para todos os CNPJs do mesmo comprador.

    Aprovar "SESA-CE publica como ESTADO DO CEARÁ" e depois ter que aprovar a
    mesma coisa para `/0014-29`, `/0038-04` e para o FUNDO ESTADUAL DE SAUDE
    seria pedir quatro vezes a mesma decisão — e deixar três alvos cegos até
    alguém lembrar.

    Mesma regra que a expansão por UASG: entra sozinho, mas fica marcado
    (`origem='propagado'`) e aparece na tela. Entrar sozinho é a regra; entrar
    em silêncio, não.
    """
    propagados: list[dict] = []
    # UASG nomeia UMA unidade. Propagá-la para um "irmão" achado por raiz de
    # CNPJ seria contradizer o motivo de usar UASG: irmãos de mesma raiz são,
    # por construção, unidades DIFERENTES — o COMANDO DO EXÉRCITO tem duas
    # inscrições no RN, e a UASG 160345 é de uma delas só. Identidade de
    # unidade só se propaga quando um humano declarou, na unificação de
    # clientes, que os dois são o mesmo comprador.
    so_unificacao = vinculo["tipo"] == "uasg"
    for irmao in irmaos(db, vinculo["cnpj_alvo"]):
        if so_unificacao and irmao["motivo"] != "unificação de clientes":
            # Não dá para decidir isto sozinho. As 5 inscrições da SESA-CE são a
            # MESMA secretaria (mesma unidade publicadora); as 2 do COMANDO DO
            # EXÉRCITO no RN são unidades DIFERENTES. Mesma forma, respostas
            # opostas — então vira SUGESTÃO, com um clique, em vez de entrar
            # sozinha ou sumir em silêncio.
            if registrar(db, irmao["cnpj"], vinculo["tipo"], vinculo["valor"],
                         ancora_cnpj=vinculo.get("ancora_cnpj", ""),
                         status="sugerido", origem="irmao",
                         score=float(vinculo.get("score") or 0),
                         sinais=f"{vinculo.get('sinais','')}+irmao_por_raiz",
                         evidencia=dict(vinculo.get("evidencia") or {},
                                        proposto_de=vinculo["cnpj_alvo"],
                                        motivo_irmao=irmao["motivo"],
                                        aviso="mesma raiz de CNPJ — confirme se é a "
                                              "mesma unidade ou outra que compra separado"),
                         uf=irmao["uf"], uf_candidato=irmao["uf"]):
                logger.info("Vínculo por UASG %s SUGERIDO (não propagado) para %s.",
                            vinculo["valor"], irmao["cnpj"])
            continue
        ev = dict(vinculo.get("evidencia") or {},
                  propagado_de=vinculo["cnpj_alvo"], motivo_irmao=irmao["motivo"])
        if registrar(db, irmao["cnpj"], vinculo["tipo"], vinculo["valor"],
                     ancora_cnpj=vinculo.get("ancora_cnpj", ""),
                     status="aprovado", origem="propagado",
                     score=float(vinculo.get("score") or 0),
                     sinais=f"{vinculo.get('sinais','')}+propagado({irmao['motivo']})",
                     evidencia=ev, uf=irmao["uf"], uf_candidato=irmao["uf"]):
            propagados.append({"cnpj_alvo": irmao["cnpj"], "orgao": irmao["orgao"],
                               "identidade": f"{vinculo['tipo']} {vinculo['valor']}",
                               "motivo": irmao["motivo"]})
            logger.info("Vínculo propagado para %s (%s): %s %s",
                        irmao["cnpj"], irmao["motivo"], vinculo["tipo"], vinculo["valor"])
    return propagados
