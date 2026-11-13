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

    def get(self, url, params=None, timeout=None):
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
            "valorUnitarioEstimado": unit * 1.1, "valorUnitarioHomologado": unit, "tipoPessoa": pessoa,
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
