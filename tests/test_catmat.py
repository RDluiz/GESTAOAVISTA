"""
T3.1 da Onda 3 — carga do catálogo CATMAT (docs/PROMPT_DEV_PNCP_ONDA3.md).

SEM REDE. Toda resposta vem de `tests/fixtures/catmat/`, servida por uma
sessão falsa que reconstrói o envelope real da API — `resultado` +
`totalRegistros` + `totalPaginas` + `paginasRestantes` — e obedece
`pagina`/`tamanhoPagina` como o servidor obedece. Foi assim que o contrato
foi validado ao vivo em 02/09/2026; o que a sessão falsa imita é aquele
contrato, não um contrato imaginado.

O QUE ESTA SUÍTE EXISTE PARA PROVAR
-----------------------------------
Não é "a carga insere linha" — isso qualquer INSERT faz. É a **segunda
carga**, sobre catálogo já populado, que é onde a T2.5.2 quebrou (R11): ela
entregou só o caminho do fluxo novo, deixou as 403 linhas do acervo sem
marca, e a recoleta encontraria zero. O defeito não apareceu na cópia
porque lá o backfill tinha sido feito à mão, fora do código.

Por isso os quatro casos do meio deste arquivo carregam DUAS vezes e
perguntam, em cada um, *o que aconteceu com a linha antiga*:

  1. linha alterada à mão → a segunda carga sobrescreve (a API ganha, R1);
  2. item some do payload, carga ÍNTEGRA → marca `ausente_em`, NÃO apaga;
  3. item some do payload, carga PARCIAL → **não marca nada** — a carga não
     olhou a classe inteira e portanto não tem opinião (silêncio da fonte);
  4. item reaparece → `ausente_em` volta a NULL.

O caso 3 é o que quase nunca se escreve, e é exatamente o dia 366 com outra
roupa.
"""
import json
from pathlib import Path

import pytest

from services import catmat_service as cat

_FIX = Path(__file__).parent / "fixtures" / "catmat"


def _carregar_fixture(nome: str) -> list:
    return json.loads((_FIX / nome).read_text(encoding="utf-8"))


class _RespostaFalsa:
    def __init__(self, corpo, status=200):
        self._corpo = corpo
        self.status_code = status

    def json(self):
        return self._corpo


class _SessaoFalsa:
    """Serve os payloads paginados como o servidor real serve.

    Regras copiadas do contrato validado em 02/09/2026:
      · envelope é dict com resultado/totalRegistros/totalPaginas/paginasRestantes;
      · `tamanhoPagina` acima de 500 devolve HTTP 400;
      · página além do fim devolve **HTTP 200 com resultado vazio** e
        `paginasRestantes = 0` — nunca 400.
    """

    def __init__(self, itens, pdms, buraco=None):
        self.itens = itens
        self.pdms = pdms
        #: Página que volta VAZIA no meio da coleção, com a API ainda
        #: declarando páginas restantes. É a anomalia, não o fim.
        self.buraco = buraco
        self.chamadas = []
        self.headers = {}

    def get(self, url, params=None, timeout=None):
        params = params or {}
        self.chamadas.append(dict(params))
        tamanho = int(params.get("tamanhoPagina") or 10)
        if tamanho > 500 or tamanho < 10:
            return _RespostaFalsa({"message": "tamanhoPagina inválido"}, 400)
        base = self.itens if cat.EP_ITEM in url else self.pdms
        if params.get("statusItem") == "true":
            base = [x for x in base if x.get("statusItem")]
        if params.get("statusPdm") == "true":
            base = [x for x in base if x.get("statusPdm")]
        pagina = int(params.get("pagina") or 1)
        ini = (pagina - 1) * tamanho
        fatia = base[ini:ini + tamanho]
        total = len(base)
        total_paginas = max(1, -(-total // tamanho))
        restantes = max(0, total_paginas - pagina)
        if self.buraco is not None and pagina == self.buraco:
            fatia, restantes = [], max(1, restantes)
        return _RespostaFalsa({
            "resultado": fatia,
            "totalRegistros": total,
            "totalPaginas": total_paginas,
            "paginasRestantes": restantes,
        })


@pytest.fixture
def db(db_vazio, monkeypatch):
    """Banco temporário com o kill-switch da carga LIGADO."""
    monkeypatch.setenv(cat.ENV_CATMAT_ATIVO, "1")
    return db_vazio


@pytest.fixture
def itens():
    return _carregar_fixture("itens_6505.json")


@pytest.fixture
def pdms():
    return _carregar_fixture("pdm_6505.json")


def _linhas(db, tabela):
    conn = db.get_connection()
    try:
        cur = conn.execute(f"SELECT * FROM {tabela}")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        conn.close()


# ── Kill-switch (R6) ─────────────────────────────────────────────────────

def test_sem_kill_switch_a_carga_recusa(db_vazio, monkeypatch, itens, pdms):
    monkeypatch.delenv(cat.ENV_CATMAT_ATIVO, raising=False)
    r = cat.carregar_catmat(db_vazio, sessao=_SessaoFalsa(itens, pdms))
    assert r["ok"] is False and "kill-switch" in r["motivo"]
    assert _linhas(db_vazio, "catmat_itens") == []


# ── Paginação (R8) ───────────────────────────────────────────────────────

def test_carga_percorre_todas_as_paginas(db, itens, pdms):
    """Payload maior que uma página: nada pode ficar para trás."""
    muitos = []
    for i in range(1200):
        it = dict(itens[0])
        it["codigoItem"] = 100000 + i
        muitos.append(it)
    sessao = _SessaoFalsa(muitos, pdms)
    r = cat.carregar_catmat(db, sessao=sessao)
    assert r["ok"] is True
    assert r["itens"]["total"] == 1200
    paginas_item = [c["pagina"] for c in sessao.chamadas
                    if "statusPdm" not in c and c.get("tamanhoPagina") == 500]
    assert paginas_item[:3] == [1, 2, 3]


def test_pagina_cheia_nunca_e_tratada_como_fim(db, itens, pdms):
    """A guarda da Onda 2.5, no segundo lugar onde o bug podia nascer.

    Coleção com EXATAMENTE o tamanho da página: mesmo com o total dizendo
    que acabou, uma última página cheia é sinalizada como possivelmente
    truncada — e carga possivelmente truncada não marca ausência.
    """
    exatos = []
    for i in range(500):
        it = dict(itens[0])
        it["codigoItem"] = 200000 + i
        exatos.append(it)
    r = cat.carregar_catmat(db, sessao=_SessaoFalsa(exatos, pdms))
    assert r["truncado_itens"] is True
    assert r["integra_itens"] is False
    assert r["ausentes_itens"] == 0


def test_fim_de_colecao_e_200_vazio_e_nao_400(db, itens, pdms):
    """Nesta API o fim vem como 200 + lista vazia (oposto do /atas)."""
    sessao = _SessaoFalsa(itens, pdms)
    r = cat.carregar_catmat(db, sessao=sessao)
    assert r["ok"] is True
    assert r["truncado_itens"] is False
    assert r["itens"]["total"] == len(itens)


def test_pagina_vazia_com_paginas_restantes_e_anomalia(db, itens, pdms):
    """Vazio com `paginasRestantes > 0` não é fim: é buraco. Trunca.

    Sem esta distinção, um soluço da API no meio da coleção viraria uma
    "carga íntegra" com metade dos itens — e a íntegra é justamente a que
    tem licença para marcar ausência. Seria o dia 366 de novo, agora
    disparado por um 200 vazio.
    """
    muitos = []
    for i in range(1200):
        it = dict(itens[0])
        it["codigoItem"] = 300000 + i
        muitos.append(it)
    r = cat.carregar_catmat(db, sessao=_SessaoFalsa(muitos, pdms, buraco=2))
    assert r["truncado_itens"] is True
    assert r["integra_itens"] is False
    assert r["ausentes_itens"] == 0
    assert r["itens"]["total"] == 500      # só a primeira página entrou


# ── R11: a SEGUNDA carga, sobre catálogo já populado ─────────────────────

def test_recarga_identica_nao_duplica(db, itens, pdms):
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    primeira = len(_linhas(db, "catmat_itens"))
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    assert len(_linhas(db, "catmat_itens")) == primeira == len(itens)


def test_linha_alterada_a_mao_e_sobrescrita_pela_segunda_carga(db, itens, pdms):
    """Caso 1 da R11: a API ganha (R1) — inclusive sobre edição manual."""
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    conn = db.get_connection()
    conn.execute("UPDATE catmat_itens SET descricao_item = 'EDITADO A MAO' "
                 "WHERE codigo_item = ?", (itens[0]["codigoItem"],))
    conn.commit()
    conn.close()

    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    linha = [l for l in _linhas(db, "catmat_itens")
             if l["codigo_item"] == itens[0]["codigoItem"]][0]
    assert linha["descricao_item"] == itens[0]["descricaoItem"]
    assert linha["ausente_em"] is None


def test_item_sumido_em_carga_integra_e_marcado_ausente_e_nao_apagado(
        db, itens, pdms):
    """Caso 2 da R11. MARCA, nunca DELETE — a linha continua no banco."""
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    sumido = itens[-1]["codigoItem"]

    r = cat.carregar_catmat(db, sessao=_SessaoFalsa(itens[:-1], pdms))
    assert r["integra_itens"] is True
    assert r["ausentes_itens"] == 1

    linhas = _linhas(db, "catmat_itens")
    assert len(linhas) == len(itens), "a linha antiga foi APAGADA — proibido"
    alvo = [l for l in linhas if l["codigo_item"] == sumido][0]
    assert alvo["ausente_em"] is not None
    outros = [l for l in linhas if l["codigo_item"] != sumido]
    assert all(l["ausente_em"] is None for l in outros)


def test_item_sumido_em_carga_PARCIAL_nao_marca_nada(db, itens, pdms):
    """Caso 3 da R11 — o teste que a doutrina exige e que ninguém escreve.

    A carga limitada a 1 página não varreu a classe inteira. Ela não tem
    opinião sobre o item que não viu, e portanto NÃO o marca. Se este teste
    virar vermelho, a carga voltou a tratar "não vi" como "não existe".
    """
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    sumido = itens[-1]["codigoItem"]

    r = cat.carregar_catmat(db, limite=1, sessao=_SessaoFalsa(itens[:-1], pdms))
    assert r["escopo_completo"] is False
    assert r["ausentes_itens"] == 0

    alvo = [l for l in _linhas(db, "catmat_itens")
            if l["codigo_item"] == sumido][0]
    assert alvo["ausente_em"] is None


def test_carga_somente_ativos_tambem_e_parcial(db, itens, pdms):
    """O filtro de status é a outra forma de olhar só um pedaço da classe.

    Com `statusItem=true` o servidor devolve 6.736 dos 12.372 (medido em
    02/09/2026). Se essa carga marcasse ausência, ela apagaria do mapa os
    ~5,6 mil itens inativos — que existem, e que ela simplesmente não pediu.
    """
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    inativo = [i["codigoItem"] for i in itens if not i["statusItem"]][0]

    r = cat.carregar_catmat(db, somente_ativos=True,
                            sessao=_SessaoFalsa(itens, pdms))
    assert r["ausentes_itens"] == 0
    alvo = [l for l in _linhas(db, "catmat_itens")
            if l["codigo_item"] == inativo][0]
    assert alvo["ausente_em"] is None


def test_item_que_reaparece_deixa_de_estar_ausente(db, itens, pdms):
    """Caso 4 da R11: a marca é reversível, porque a ausência pode ser erro."""
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens[:-1], pdms))
    sumido = itens[-1]["codigoItem"]
    assert [l for l in _linhas(db, "catmat_itens")
            if l["codigo_item"] == sumido][0]["ausente_em"] is not None

    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    assert [l for l in _linhas(db, "catmat_itens")
            if l["codigo_item"] == sumido][0]["ausente_em"] is None


def test_coletado_em_e_o_primeiro_contato_nao_o_ultimo(db, itens, pdms):
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    antes = {l["codigo_item"]: l["coletado_em"]
             for l in _linhas(db, "catmat_itens")}
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    depois = {l["codigo_item"]: l["coletado_em"]
              for l in _linhas(db, "catmat_itens")}
    assert antes == depois


def test_fonte_muda_nao_esvazia_o_catalogo(db, itens, pdms):
    """A falha mais cara possível: a fonte cala e nós concluímos que sumiu.

    Rede fora, host fora do ar, classe errada — de qualquer um deles sai uma
    coleta vazia. Se a carga tratasse isso como "carga íntegra que não viu
    nada", marcaria as 12 mil linhas como ausentes de uma vez. É a mesma
    família do canário cacheado do minuto 31: fonte muda lida como fonte
    vazia.
    """
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    antes = _linhas(db, "catmat_itens")

    r = cat.carregar_catmat(db, sessao=_SessaoFalsa([], []))
    assert r["ok"] is False

    depois = _linhas(db, "catmat_itens")
    assert len(depois) == len(antes)
    assert all(l["ausente_em"] is None for l in depois)


def test_limite_zero_e_recusado_e_nao_vira_carga_completa(db, itens, pdms):
    """`--limite 0` pedia "não baixe nada" e virava carga INTEIRA.

    O bug: `limite or CATMAT_MAX_PAGINAS` — zero é falsy, então caía no
    default. Pior que baixar demais: a carga completa vinha com
    `escopo_completo=True` e portanto com LICENÇA PARA MARCAR AUSÊNCIA, a
    partir de um comando que pedia o contrário. Achado na varredura de
    03/09/2026.
    """
    r = cat.carregar_catmat(db, limite=0, sessao=_SessaoFalsa(itens, pdms))
    assert r["ok"] is False
    assert "limite" in r["motivo"]
    assert _linhas(db, "catmat_itens") == []


def test_lixo_de_catalogo_reconhece_o_nome_acentuado(db):
    """O catálogo real escreve `FITOTERÁPICO ( NÃO USAR)`, com acento.

    A comparação roda sobre o nome já normalizado (sem acento), então o
    padrão precisa ser "NAO USAR". Tinha um "NÃO USAR" acentuado na lista
    que nunca casaria — cobertura aparente que não existia.
    """
    assert cat.e_lixo_pdm("FITOTERÁPICO ( NÃO USAR)") is True
    assert cat.e_lixo_pdm("LUMIRACOXIBE -REGISTRO ANVISA CANCELADO POR PERIGO") is True
    assert cat.e_lixo_pdm("BEZAFIBRATO INATIVO TEM OUTRO") is True
    assert cat.e_lixo_pdm("METFORMINA CLORIDRATO") is False


# ── Leitura para a T3.2 ──────────────────────────────────────────────────

def test_nomes_pdm_ignora_ausentes_por_padrao(db, itens, pdms):
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    assert "AMPICILINA" in cat.nomes_pdm(db)

    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms[:-2]))
    nomes = cat.nomes_pdm(db)
    assert "DOXAZOSINA MESILATO" not in nomes
    assert "DOXAZOSINA MESILATO" in cat.nomes_pdm(db, incluir_ausentes=True)


def test_nomes_pdm_somente_ativos(db, itens, pdms):
    cat.carregar_catmat(db, sessao=_SessaoFalsa(itens, pdms))
    ativos = cat.nomes_pdm(db, somente_ativos=True)
    assert "BEZAFIBRATO INATIVO TEM OUTRO" not in ativos
    assert "BEZAFIBRATO INATIVO TEM OUTRO" in cat.nomes_pdm(db)


# ── A normalização compartilhada (R4) ────────────────────────────────────

def test_sal_depois_do_nome_casa_com_sal_antes(db):
    """O caso que motivou a R4: o CATMAT escreve o sal DEPOIS.

    Se este teste quebrar, a cobertura medida no Portão 1 vira ficção — os
    dois lados deixam de ser comparáveis.
    """
    from services import molecula_norm as mn
    for nosso, deles in (("MESILATO DE DOXAZOSINA", "DOXAZOSINA MESILATO"),
                         ("CLORIDRATO DE METFORMINA", "METFORMINA CLORIDRATO"),
                         ("SULFATO DE ATROPINA", "ATROPINA SULFATO"),
                         ("SUCCINATO DE METOPROLOL", "METOPROLOL SUCCINATO")):
        assert mn.base_lista(mn.norm(nosso)) == mn.base_lista(mn.norm(deles))
