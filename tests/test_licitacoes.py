"""Vencedores e preços (services/dados_publicos/licitacoes.py).

API de compras da PB simulada; nenhum teste acessa a rede nem o banco de
produção. Formatos das linhas medidos na API real em 03/11/2026.
"""
import json
from datetime import date

from services.dados_publicos import licitacoes as L
from services.dados_publicos.comum import CNPJ_ONCOPROD_RAIZ

HOJE = date(2026, 11, 3)
URL = "https://pncp.gov.br/app/editais/08778268000160/2025/1142"


class Resp:
    def __init__(self, status, corpo):
        self.status_code = status
        self._c = corpo
        self.text = json.dumps(corpo)

    def json(self):
        return self._c


class Sessao:
    """itens/contratações por ano; `falha` = conjunto de (caminho, ano) que dá HTTP 500."""
    def __init__(self, itens, contr, falha=()):
        self.itens, self.contr, self.falha, self.chamadas = itens, contr, set(falha), []

    pncp: dict = {}          # caminho depois de /api/pncp/v1 -> (status, corpo); ausente = 404

    def get(self, url, params=None, timeout=None):
        if "pncp.gov.br" in url:
            caminho = url.split("/api/pncp/v1")[1]
            self.chamadas.append(("pncp", caminho))
            st, corpo = self.pncp.get(caminho, (404, None))
            if st == 200 and isinstance(corpo, list) and params and int(params.get("pagina", 1)) > 1:
                corpo = []
            return Resp(st, corpo)
        caminho = url.split("/api/v1")[1]
        self.chamadas.append((caminho, params.get("ano")))
        if (caminho, params.get("ano")) in self.falha:
            return Resp(500, {"erro": "x"})
        fonte = self.itens if "itens" in caminho else self.contr
        d = fonte.get(params.get("ano"), [])
        if not d:
            return Resp(404, {"message": "Nenhum dado encontrado"})
        return Resp(200, {"dados": d, "paginacao": {"total": len(d), "total_paginas": 1}})


def _contr(proc="P1", data="2025-06-10", url=URL):
    return {"numeroProcesso": proc, "nomeOrgao": "SECRETARIA DE ESTADO DA SAUDE", "modalidade": "PREGAO",
            "dataAdjudicacao": data, "registroPreco": "S", "urlPncp": url}


def _item(desc, forn="11222333000144", nome="CONCORRENTE X", ano=2025, proc="P1", unit=10.0, pessoa="J"):
    return {"ano": ano, "nuProcesso": proc, "descricao": desc, "quantidade": 10, "unidadeMedida": "FRASCO",
            "valorUnitarioEstimado": unit * 1.1, "valorTotalEstimado": unit * 1.1 * 10,
            "valorUnitarioHomologado": unit, "tipoPessoa": pessoa,
            "cpfCnpjFornecedor": forn, "razaoSocialFornecedor": nome}


def _carteira(db, *pas, uf="PB"):
    conn = db.get_connection()
    with conn:
        for i, pa in enumerate(pas):
            conn.execute("INSERT INTO contratos (contrato, cnpj, orgao, uf_cliente, principio_ativo, vigencia) "
                         "VALUES (?,?,?,?,?,?)", (f"C{i}", "08778268000160", "SES", uf, pa, "2027-01-01"))
    conn.close()


def test_controle_pncp_no_formato_do_sistema():
    assert L.controle_pncp(URL) == "08778268000160-1-001142/2025"
    assert L.controle_pncp("") == ""


def test_grava_so_medicamento_com_cnpj14_e_relacao(db_vazio):
    _carteira(db_vazio, "BEVACIZUMABE", "TRASTUZUMABE")
    s = Sessao({2025: [
        _item("BEVACIZUMABE 25 MG/ML SOLUCAO INJETAVEL", forn="4307650000100", nome="ONCOPROD"),  # sem o zero da frente
        _item("BEVACIZUMABE 25 MG/ML SOLUCAO INJETAVEL", proc="P9"),  # processo sem contratação
        _item("PAPEL A4 RESMA 500 FOLHAS"),
    ]}, {2025: [_contr()]})
    res = L.atualizar(db_vazio, "PB", sessao=s, hoje=HOJE)
    assert res["gravados"] == 2 and res["descartados"]["nao_medicamento"] == 1
    out = L.listar(db_vazio, {"uf": "PB"})
    rel = {(r["fornecedor_raiz"], r["processo"]): r["relacao"] for r in out["linhas"]}
    assert rel[(CNPJ_ONCOPROD_RAIZ, "P1")] == "nosso"
    assert rel[("11222333", "P9")] == "concorrente_com_contrato_nosso"
    nosso = next(r for r in out["linhas"] if r["relacao"] == "nosso")
    assert nosso["fornecedor_cnpj"] == "04307650000100"
    assert nosso["numero_controle_pncp"] == "08778268000160-1-001142/2025"
    assert nosso["orgao"].startswith("SECRETARIA")


def test_pessoa_fisica_nao_guarda_cpf(db_vazio):
    _carteira(db_vazio, "DIPIRONA")
    s = Sessao({2025: [_item("DIPIRONA 500 MG COMPRIMIDO", forn="***.111.***-**", nome="FULANO", pessoa="F")]},
               {2025: [_contr()]})
    L.atualizar(db_vazio, "PB", sessao=s, hoje=HOJE)
    r = L.listar(db_vazio, {"uf": "PB"})["linhas"][0]
    assert r["fornecedor_cnpj"] == "" and r["fornecedor_raiz"] == ""


def test_nada_antes_de_2025(db_vazio):
    _carteira(db_vazio, "BEVACIZUMABE")
    s = Sessao({2025: [_item("BEVACIZUMABE 25 MG/ML", proc="P0")]}, {2024: [_contr("P0", data="2024-11-30")]})
    res = L.atualizar(db_vazio, "PB", sessao=s, hoje=HOJE)
    assert res["gravados"] == 0 and res["descartados"]["fora_do_periodo"] == 1
    assert not any(c == "/compras/itens_contratacoes" and a < 2025 for c, a in s.chamadas)


def test_silencio_da_fonte_nao_vira_zero_nem_apaga(db_vazio):
    _carteira(db_vazio, "BEVACIZUMABE")
    ok = Sessao({2025: [_item("BEVACIZUMABE 25 MG/ML")]}, {2025: [_contr()]})
    L.atualizar(db_vazio, "PB", sessao=ok, hoje=HOJE)
    assert db_vazio.get_meta(L.META.format(uf="PB"), "") == HOJE.isoformat()
    falha = Sessao({}, {2025: [_contr()]}, falha={("/compras/itens_contratacoes", 2025)})
    res = L.atualizar(db_vazio, "PB", sessao=falha, hoje=date(2026, 11, 4))
    assert res["completo"] is False
    sit = next(x for x in L.situacao(db_vazio) if x["uf"] == "PB")
    assert sit["incompleto"] is True and sit["itens"] == 1          # o que já havia continua
    assert db_vazio.get_meta(L.META.format(uf="PB"), "") == HOJE.isoformat()  # não marca como atualizado


def test_vencedor_anexado_ao_plano_sem_derrubar(db_vazio):
    _carteira(db_vazio, "BEVACIZUMABE")
    s = Sessao({2025: [_item("BEVACIZUMABE 25 MG/ML", unit=900.0)]}, {2025: [_contr()]})
    L.atualizar(db_vazio, "PB", sessao=s, hoje=HOJE)
    linhas = [{"uf": "PB", "molecula_chave": "BEVACIZUMABE"}, {"uf": "CE", "molecula_chave": "BEVACIZUMABE"}]
    out = L.anexar_vencedores(db_vazio, linhas)
    assert out[0]["vencedor_ref"]["preco"] == 900.0 and out[0]["vencedor_ref"]["nosso"] is False
    assert "vencedor_ref" not in out[1]


# ── 18/11/2026: a API da PB EMBARALHA item e resultado ───────────────────
# Medido no pregão 047/2026 da SEAD-PB (PNCP 08761140000194-1-000113/2026):
# cada linha junta descrição + estimado de um item (itens 1..12, em ordem) com
# quantidade + fornecedor + homologado de OUTRO item (os 12 resultados, fora de
# ordem). Ex.: MEPOLIZUMABE (item 8, sem resultado) aparecia vencido pela
# Cristália a R$ 41,30 — que é a SOMATROPINA 4 UI (item 16). ~30% das linhas da
# PB tinham preço absurdo. Casar pela quantidade também erra (guselcumabe 30 un ×
# vedolizumabe 30 un). Regra: o par item × vencedor vem do PNCP; fora do PNCP,
# só o processo cujas linhas se confirmam sozinhas.

PROC_101 = "19.000.000101.2025"
URL_101 = "https://pncp.gov.br/app/editais/08761140000194/2026/113"
CAM_101 = "/orgaos/08761140000194/compras/2026/113"


def _pb(desc, qtd, un, est, tot, hom, cnpj, nome, pessoa="PJ"):
    return {"ano": 2026, "descricao": desc, "quantidade": qtd, "unidadeMedida": un, "valorUnitarioEstimado": est,
            "valorTotalEstimado": tot, "valorUnitarioHomologado": hom, "tipoPessoa": pessoa,
            "cpfCnpjFornecedor": cnpj, "razaoSocialFornecedor": nome, "nuProcesso": PROC_101}


#: as 12 linhas CRUAS que a API da PB devolveu em 18/11/2026 (sondar_pb_item_preco.py)
PB_101 = [
    _pb("GUSELCUMABE 100 mg/1 ml, solução injetável, seringa preenchida.", 4200, "Un", 14785.5, 443565.0, 510.0,
        "56994502002698", "NOVARTIS BIOCIÊNCIAS S.A.", "PF"),
    _pb("IMUNOGLOBULINA HUMANA 5G, solução injetável.", 10, "frasco-amp", 1924.363, 2771082.72, 1871.36,
        "33009945000204", "PRODUTOS ROCHE QUIMICOS E FARMACEUTICOS S.A"),
    _pb("INEBILIZUMABE 10 mg/ml, solução injetável, frasco ampola 10 ml.", 8, "frasco-amp", 112448.5, 1349382.0,
        2658.56, "07484373000124", "UNI HOSPITALAR LTDA"),
    _pb("INSULINA DEGLUDECA 100 U/ML + LIRAGLUTIDA 3,6 MG/ML.", 1800, "caneta", 219.44, 82290.0, 53.5,
        "16699864000264", "SANTE MEDICA HOSPITALAR LTDA"),
    _pb("MEPOLIZUMABE 100 MG/ML solução injetável - caneta auto injetora (1 ml).", 10000, "Un", 2025.83, 91162.35,
        41.3, "44734671002286", "CRISTÁLIA PRODUTOS QUÍMICOS FARMACÊUTICOS LTDA"),
    _pb("OCTREOTIDA 0,1 mg/mL (ampola 1 mL).", 1440, "Amp", 53.507, 96312.6, 1548.0,
        "44734671002286", "CRISTÁLIA PRODUTOS QUÍMICOS FARMACÊUTICOS LTDA"),
]


def _pi(n, desc, qtd, est, tem):
    return {"numeroItem": n, "descricao": desc, "quantidade": qtd, "unidadeMedida": "Unidade",
            "valorUnitarioEstimado": est, "temResultado": tem}


def _pr(ni, nome, unit, qtd):
    return {"niFornecedor": ni, "nomeRazaoSocialFornecedor": nome, "tipoPessoa": "PJ",
            "valorUnitarioHomologado": unit, "quantidadeHomologada": qtd}


#: o PNCP oficial do mesmo pregão (recorte)
PNCP_101 = {
    f"{CAM_101}/itens": (200, [
        _pi(1, "GUSELCUMABE 100 mg/1 ml, solução injetável, seringa preenchida.", 30, 0, False),
        _pi(2, "IMUNOGLOBULINA HUMANA 5G, solução injetável.", 1440, 1924.363, True),
        _pi(8, "MEPOLIZUMABE 100 MG/ML solução injetável - caneta auto injetora (1 ml)", 45, 0, False),
        _pi(11, "OCTREOTIDA 0,1 mg/mL (ampola 1 mL).", 1800, 53.507, True),
        _pi(16, "SOMATROPINA, SOMATOTROFINA HUMANA RECOMBINANTE, 4 UI, PÓ LIÓFILO PARA SOLUÇÃO INJETÁVEL",
            10000, 61.695, True),
        _pi(20, "VEDOLIZUMABE, 300 MG,PÓ LIOFILIZADO PARA SOLUÇÃO INJETÁVEL", 30, 17006.9, True),
    ]),
    f"{CAM_101}/itens/2/resultados": (200, [_pr("44734671002286", "CRISTÁLIA PRODUTOS QUÍMICOS FARMACÊUTICOS LTDA",
                                                 1548.0, 1440)]),
    f"{CAM_101}/itens/11/resultados": (200, [_pr("16699864000264", "SANTE MEDICA HOSPITALAR LTDA", 53.5, 1800)]),
    f"{CAM_101}/itens/16/resultados": (200, [_pr("44734671002286", "CRISTÁLIA PRODUTOS QUÍMICOS FARMACÊUTICOS LTDA",
                                                  41.3, 10000)]),
    f"{CAM_101}/itens/20/resultados": (200, [_pr("12420164000580", "CM HOSPITALAR S.A.", 15914.18, 30)]),
}


def _s101(pncp=None, itens=None):
    s = Sessao({2026: itens if itens is not None else list(PB_101)},
               {2026: [_contr(PROC_101, data="2026-09-04", url=URL_101)]})
    s.pncp = PNCP_101 if pncp is None else pncp
    return s


def _linhas_pb(db):
    conn = db.get_connection()
    try:
        return conn.execute("SELECT descricao, fornecedor_nome, valor_unit_homologado, quantidade, "
                            "valor_unit_estimado FROM dp_licitacao_itens WHERE fonte='pb_compras' "
                            "ORDER BY descricao").fetchall()
    finally:
        conn.close()


def test_pb_embaralhada_usa_o_par_oficial_do_pncp(db_vazio):
    _carteira(db_vazio, "SOMATROPINA")          # "4 UI" não é dose em mg: só entra pela carteira
    res = L.atualizar(db_vazio, "PB", sessao=_s101(), hoje=date(2026, 11, 18))
    assert res["completo"] is True
    linhas = _linhas_pb(db_vazio)
    venc = {(d.split()[0], f.split()[0], h, q) for d, f, h, q, _e in linhas}
    assert ("SOMATROPINA,", "CRISTÁLIA", 41.3, 10000) in venc
    assert ("IMUNOGLOBULINA", "CRISTÁLIA", 1548.0, 1440) in venc
    assert ("OCTREOTIDA", "SANTE", 53.5, 1800) in venc
    assert ("VEDOLIZUMABE,", "CM", 15914.18, 30) in venc
    # o que era falso some: Cristália não vende mepolizumabe; guselcumabe não teve resultado
    assert not [l for l in linhas if l[0].startswith(("MEPOLIZUMABE", "GUSELCUMABE"))]
    assert all(e > 0 for *_x, e in linhas)                         # estimado do PRÓPRIO item


def test_pb_embaralhada_fora_do_pncp_nao_grava_par_nenhum(db_vazio):
    res = L.atualizar(db_vazio, "PB", sessao=_s101(pncp={}), hoje=date(2026, 11, 18))
    assert res["completo"] is True and _linhas_pb(db_vazio) == []


def test_pb_processo_que_se_confirma_sozinho_entra_sem_pncp(db_vazio):
    um = [_pb("OCTREOTIDA 0,1 mg/mL (ampola 1 mL).", 1800, "Amp", 53.507, 96312.6, 53.5,
              "16699864000264", "SANTE MEDICA HOSPITALAR LTDA")]
    L.atualizar(db_vazio, "PB", sessao=_s101(pncp={}, itens=um), hoje=date(2026, 11, 18))
    assert [(l[1], l[2]) for l in _linhas_pb(db_vazio)] == [("SANTE MEDICA HOSPITALAR LTDA", 53.5)]


def test_pb_pncp_fora_do_ar_fica_incompleto_e_nao_apaga(db_vazio):
    L.atualizar(db_vazio, "PB", sessao=_s101(), hoje=date(2026, 11, 18))
    antes = _linhas_pb(db_vazio)
    fora = {f"{CAM_101}/itens": (503, None)}
    res = L.atualizar(db_vazio, "PB", sessao=_s101(pncp=fora), hoje=date(2026, 12, 30))
    assert res["completo"] is False and _linhas_pb(db_vazio) == antes


def test_pb_leitura_completa_tira_as_linhas_embaralhadas_antigas(db_vazio):
    conn = db_vazio.get_connection()
    L.garantir_tabela(db_vazio, forcar=True)
    with conn:
        conn.execute("INSERT INTO dp_licitacao_itens (uf, chave, fonte, descricao, fornecedor_nome, "
                     "valor_unit_homologado) VALUES ('PB','velha','pb_compras','MEPOLIZUMABE 100 MG/ML',"
                     "'CRISTÁLIA',41.3)")
    conn.close()
    L.atualizar(db_vazio, "PB", sessao=_s101(), hoje=date(2026, 11, 18))
    assert not [l for l in _linhas_pb(db_vazio) if l[0].startswith("MEPOLIZUMABE")]


def test_pb_processo_antigo_ja_conferido_nao_volta_ao_pncp(db_vazio):
    _carteira(db_vazio, "SOMATROPINA")
    L.atualizar(db_vazio, "PB", sessao=_s101(), hoje=date(2026, 11, 18))
    s = _s101()
    L.atualizar(db_vazio, "PB", sessao=s, hoje=date(2027, 6, 1))        # pregão de set/2026, já conferido
    assert not [c for c in s.chamadas if c[0] == "pncp"]
    assert any(l[0].startswith("SOMATROPINA") for l in _linhas_pb(db_vazio))


def test_cnpj_com_tipo_pessoa_trocado_na_fonte_continua_pj():
    it = L.item_pb(PB_101[0], None)
    assert it["fornecedor_cnpj"] == "56994502002698" and it["fornecedor_raiz"] == "56994502"


def test_pb_endereco_pncp_invalido_nao_trava_a_leitura(db_vazio):
    # 19/11/2026 (1ª carga real): uma contratação da PB aponta para
    # /orgaos/00000000001197/… e o PNCP responde HTTP 400 — o ano inteiro ficava incompleto.
    um = [_pb("OCTREOTIDA 0,1 mg/mL (ampola 1 mL).", 1800, "Amp", 53.507, 96312.6, 53.5,
              "16699864000264", "SANTE MEDICA HOSPITALAR LTDA")]
    s = _s101(pncp={f"{CAM_101}/itens": (400, {"message": "requisição inválida"})}, itens=um)
    res = L.atualizar(db_vazio, "PB", sessao=s, hoje=date(2026, 11, 18))
    assert res["completo"] is True and len(_linhas_pb(db_vazio)) == 1


def test_pb_processo_sem_medicamento_nao_vai_ao_pncp(db_vazio):
    papel = [_pb("PAPEL A4 RESMA 500 FOLHAS", 10, "Un", 20.0, 200.0, 19.0, "11222333000144", "PAPELARIA X")]
    s = _s101(itens=papel)
    L.atualizar(db_vazio, "PB", sessao=s, hoje=date(2026, 11, 18))
    assert not [c for c in s.chamadas if c[0] == "pncp"]
