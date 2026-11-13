"""RS — LicitaCon do TCE-RS (services/dados_publicos/rs_licitacon.py).

Cabeçalhos e valores REAIS do pacote da SES-RS (órgão 88004) lidos em
08/11/2026; o pacote de teste é montado em memória. Sem rede.
"""
import io
import zipfile
from datetime import date

import pytest

from services.dados_publicos import licitacoes as L
from services.dados_publicos import rs_licitacon as R
from services.dados_publicos.comum import ErroFonte

CAB_ITEM = ("CD_ORGAO,NR_LICITACAO,ANO_LICITACAO,CD_TIPO_MODALIDADE,NR_LOTE,NR_ITEM,NR_ITEM_ORIGINAL,DS_ITEM,QT_ITENS,"
            "SG_UNIDADE_MEDIDA,VL_UNITARIO_ESTIMADO,VL_TOTAL_ESTIMADO,DT_REF_VALOR_ESTIMADO,PC_BDI_ESTIMADO,"
            "PC_ENCARGOS_SOCIAIS_ESTIMADO,CD_FONTE_REFERENCIA,DS_FONTE_REFERENCIA,TP_RESULTADO_ITEM,VL_UNITARIO_HOMOLOGADO,"
            "VL_TOTAL_HOMOLOGADO,PC_BDI_HOMOLOGADO,PC_ENCARGOS_SOCIAIS_HOMOLOGADO,TP_ORCAMENTO,CD_TIPO_FAMILIA,"
            "CD_TIPO_SUBFAMILIA,TP_DOCUMENTO,NR_DOCUMENTO,TP_DOCUMENTO,NR_DOCUMENTO,TP_BENEFICIO_MICRO_EPP,PC_TX_ESTIMADA,"
            "PC_TX_HOMOLOGADA,BL_COVID19")
CAB_PROP = ("CD_ORGAO,NR_LICITACAO,ANO_LICITACAO,CD_TIPO_MODALIDADE,TP_DOCUMENTO,NR_DOCUMENTO,NR_LOTE,NR_ITEM,PC_BDI,"
            "PC_DESCONTO,PC_ENCARGOS_SOCIAIS,VL_UNITARIO,VL_TOTAL_ITEM,VL_NOTA_TECNICA,DT_HOMOLOGACAO,"
            "TP_RESULTADO_PROPOSTA,PC_TX,TP_RESULTADO_HABILITACAO")
CAB_LIC = ("CD_ORGAO,NM_ORGAO,NR_LICITACAO,ANO_LICITACAO,CD_TIPO_MODALIDADE,NR_COMISSAO,ANO_COMISSAO,TP_COMISSAO,"
           "NR_PROCESSO,ANO_PROCESSO,TP_OBJETO,CD_TIPO_FASE_ATUAL,TP_LICITACAO,DS_OBJETO,DT_ABERTURA,DT_HOMOLOGACAO,"
           "DT_ADJUDICACAO")
CAB_PES = ("CD_ORGAO,TP_DOCUMENTO,NR_DOCUMENTO,TP_PESSOA,NM_PESSOA,DS_OBJETO_SOCIAL,NR_INSCRICAO_ESTADUAL,"
           "NR_INSCRICAO_MUNICIPAL,CD_TIPO_CONSELHO_PROFISSIONAL,NR_CONSELHO_PROFISSIONAL,SG_UF_CONSELHO_PROFISSIONAL,"
           "DS_EMAIL,DS_PAGINA_INTERNET,SG_UF,CD_MUNICIPIO_IBGE,LOGRADOURO,NR_ENDERECO,COMPLEMENTO,BAIRRO,CEP,TELEFONE")


def _item(lic, ano, mod, lote, item, desc, qt, un, est, hom, tot):
    c = [""] * 33
    c[0:12] = ["88004", lic, ano, mod, lote, item, item, desc, qt, un, est, ""]
    c[18], c[19], c[32] = hom, tot, "N"
    return ",".join(c)


def _pacote(itens, props, lics, pessoas):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("item.csv", "﻿" + CAB_ITEM + "\r\n" + "\r\n".join(itens) + "\r\n")
        z.writestr("item_prop.csv", "﻿" + CAB_PROP + "\r\n" + "\r\n".join(props) + "\r\n")
        z.writestr("licitacao.csv", "﻿" + CAB_LIC + "\r\n" + "\r\n".join(lics) + "\r\n")
        z.writestr("pessoas.csv", "﻿" + CAB_PES + "\r\n" + "\r\n".join(pessoas) + "\r\n")
    return b.getvalue()


LIC336 = ('88004,SES - SECRETARIA DA SAÚDE DO RS,336,2025,PCE,809,2023,C,25200000596905,2025,COM,ADH,MPR,'
          '"AQUISIÇÃO DE BENS DA(S) FAMÍLIA(S):0880-MEDICAMENTOS DE USO HUMANO ",2025-06-16,2025-06-26,2025-06-23')
LIC_2024 = '88004,SES - SECRETARIA DA SAÚDE DO RS,10,2024,PRE,1,2023,C,1,2024,COM,ADH,MPR,"MEDICAMENTOS",2024-03-01,2024-03-20,2024-03-19'
PACOTE = _pacote(
    [_item("336", "2025", "PCE", "1", "1", "ATOMOXETINA 40MG", "4550.00", "CAP", "3.2599", "2.119", "9641.45"),
     _item("336", "2025", "PCE", "3", "1", "DIENOGESTE 2 MG.", "2800.00", "COM", "9.4115", "0.65", "1820.00"),
     _item("336", "2025", "PCE", "4", "1", '"Prestar serviços, na modalidade Global.  "', "1.00", "UN", "10", "", ""),
     _item("10", "2024", "PRE", "1", "1", "DIPIRONA 500MG", "100.00", "COM", "1", "0.1", "10")],
    ["88004,336,2025,PCE,J,05782733000149,1,1,,,,2.119,9641.45,,,,,",
     "88004,336,2025,PCE,J,11222333000144,3,1,,,,0.60,840.00,,,,,",          # cota: dois vencedores
     "88004,336,2025,PCE,J,44555666000177,3,1,,,,0.70,980.00,,,,,",
     "88004,10,2024,PRE,J,05782733000149,1,1,,,,0.1,10,,,,,"],
    [LIC336, LIC_2024],
    ["88004,J,05782733000149,J,CIAMED DISTRIBUIDORA DE MEDICAMENTOS LTDA,,,,,,,,,RS,4306809,RUA,560,,,,",
     "88004,J,11222333000144,J,COTA UM LTDA,,,,,,,,,RS,,,,,,,",
     "88004,J,44555666000177,J,COTA DOIS LTDA,,,,,,,,,RS,,,,,,,"])


def test_le_o_pacote_real_vencedor_preco_e_data():
    itens = R.ler_pacote(PACOTE)
    atom = next(i for i in itens if i["descricao"].startswith("ATOMOXETINA"))
    assert atom["fornecedor_cnpj"] == "05782733000149"
    assert atom["fornecedor_nome"] == "CIAMED DISTRIBUIDORA DE MEDICAMENTOS LTDA"
    assert atom["valor_unit_homologado"] == 2.119 and atom["quantidade"] == 4550.0 and atom["unidade_medida"] == "CAP"
    assert atom["data"] == "2025-06-26" and atom["orgao"].startswith("SES - SECRETARIA DA SAÚDE")
    # cota com dois vencedores vira duas linhas; serviço sem homologado e 2024 ficam fora
    assert sorted(i["fornecedor_nome"] for i in itens if i["descricao"].startswith("DIENOGESTE")) == ["COTA DOIS LTDA", "COTA UM LTDA"]
    assert not any("Prestar" in i["descricao"] or "DIPIRONA" in i["descricao"] for i in itens)


def test_pacote_sem_arquivo_esperado_e_erro():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("item.csv", CAB_ITEM)
    with pytest.raises(ErroFonte):
        R.ler_pacote(b.getvalue())
    with pytest.raises(ErroFonte):
        R.ler_pacote(b"nao e zip")


class Resp:
    def __init__(self, status, conteudo=b"", etag=""):
        self.status_code, self.content, self.headers = status, conteudo, {"ETag": etag}


class Sessao:
    def __init__(self, respostas):
        self.respostas, self.pedidos = list(respostas), []

    def get(self, url, headers=None, timeout=None):
        self.pedidos.append(dict(headers or {}))
        return self.respostas.pop(0)


def test_atualizar_rs_grava_e_nao_baixa_de_novo_se_nao_mudou(db_vazio):
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO contratos (contrato, uf_cliente, principio_ativo) VALUES ('C1','RS','ATOMOXETINA')")
    conn.close()
    s = Sessao([Resp(200, PACOTE, '"abc"')])
    res = L.atualizar(db_vazio, "RS", sessao=s, hoje=date(2026, 11, 8))
    assert res["completo"] is True and res["gravados"] >= 1
    linhas = L.listar(db_vazio, {"uf": "RS"})["linhas"]
    atom = next(r for r in linhas if r["descricao"].startswith("ATOMOXETINA"))
    assert atom["relacao"] == "concorrente_com_contrato_nosso" and atom["fornecedor_raiz"] == "05782733"
    assert db_vazio.get_meta(R.META.format(orgao="88004"), "") == '"abc"'

    s2 = Sessao([Resp(304)])
    res2 = L.atualizar(db_vazio, "RS", sessao=s2, hoje=date(2026, 11, 9))
    assert res2.get("sem_mudanca") is True
    assert s2.pedidos[0]["If-None-Match"] == '"abc"'
    assert L.listar(db_vazio, {"uf": "RS"})["total"] == len(linhas)          # nada apagado


def test_falha_nao_avanca_etag_nem_apaga(db_vazio):
    s = Sessao([Resp(200, PACOTE, '"v1"')])
    L.atualizar(db_vazio, "RS", sessao=s, hoje=date(2026, 11, 8))
    n = L.listar(db_vazio, {"uf": "RS", "so_carteira": False})["total"]
    res = L.atualizar(db_vazio, "RS", sessao=Sessao([Resp(503)]), hoje=date(2026, 11, 9))
    assert res["completo"] is False
    assert db_vazio.get_meta(R.META.format(orgao="88004"), "") == '"v1"'
    assert L.listar(db_vazio, {"uf": "RS", "so_carteira": False})["total"] == n
    assert next(x for x in L.situacao(db_vazio) if x["uf"] == "RS")["incompleto"] is True
