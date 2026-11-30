"""Sergipe — ComprasNet.SE (services/dados_publicos/se_compras.py).

HTML montado com a marcação REAL da tela medida em 03/11/2026 (atasrp.aspx,
ata SES-96/2026). Nenhum teste acessa a rede.
"""
from datetime import date

import pytest

from services.dados_publicos import licitacoes as L
from services.dados_publicos import se_compras as S
from services.dados_publicos.comum import ErroFonte

P = "ctl00$phContent$ucConsulta$"


def _form(extra=""):
    return f"""<form method="post" action="./atasrp.aspx" id="form1">
<input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="VS{extra}" />
<input type="hidden" name="__EVENTVALIDATION" id="__EVENTVALIDATION" value="EV{extra}" />
<select name="{P}cmbAno"><option value="0">Todos</option><option selected="selected" value="2026">2026</option><option value="2025">2025</option></select>
<select name="{P}cmbOrgao"><option value="">-- SELECIONE --</option><option value="187">FES - FUNDO ESTADUAL DE SAÚDE</option>
<option value="52">SES - SECRETARIA DE ESTADO DA SAÚDE</option><option value="60">FSPH - FUNDAÇÃO DE SAÚDE PARREIRAS HORTA</option>
<option value="61">FUNESA - FUNDAÇÃO ESTADUAL DE SAÚDE</option></select>
<select name="{P}cmbSituacao"><option value="">Todas</option><option value="1">Vigentes</option></select>
<input name="{P}txtFiltro" type="text" value="" />
<input type="submit" name="{P}btnPesq" value="Pesquisar" />
"""


def _linha(ctl, ata, objeto):
    return f"""<tr> <td> <a id="phContent_ucConsulta_Grid_lnk3_4" href="javascript:__doPostBack('{P}Grid${ctl}$lnk3','')">
<div class="mb-1"> <b style="font-size: 120%;">{ata}</b> </div> <div class="fw-light"> {objeto} </div>
<div> Pregão EletrônicoPE0149/2026 </div> <div> Gestor: <b>FULANA</b> - <b>014.***.925-**</b> </div>
<div> Vigência <b>09/Jul de 2026</b> até <b>08/Jul de 2027</b> <i><span class="text-green">vence em 247 dias</span></i> </div>
<div> Valor total: <span serigyitem="valorEstimado" class="bold">R$ 310.350,00</span> | Situação: <span serigyitem="faseLicitacao" class="bold">Vigente</span> </div> </a>
<a id="ctl00_phContent_ucConsulta_Grid_{ctl}_cmdPesq" href="javascript:__doPostBack('{P}Grid${ctl}$cmdPesq','')"> detalhes</a>
<input name="{P}Grid${ctl}$txtTitulo" type="hidden" value="{ata}"> </td> </tr>"""


def _lista(linhas, total, paginas=(1,)):
    pag = "".join(f"""<a id="x" class="navbutton" href="javascript:__doPostBack('{P}lstPaginacao1$ctl{n-1:02d}$lblPag','')">{n}</a>"""
                  for n in paginas)
    return (_form() + "<table id=\"phContent_ucConsulta_Grid\"><tbody>" + "".join(linhas) + "</tbody></table>"
            + f" Exibindo resultados de 1 à 20 de um total de <b>{total}</b> registr(s) " + pag + "</form>")


DETALHE_96 = """<div id="div_info" class="modal-body"> <h4 class="bold">SES-96/2026 <span class="text-lowercase" style="font-size: 80%;">- Vigente</span></h4>
<p><b>Órgão responsável:</b> SES - SECRETARIA DE ESTADO DA SAÚDE</p>
<p><b>Objeto:</b> REGISTRO DE PREÇOS PARA AQUISIÇÃO DE MEDICAMENTOS JUDICIALIZADOS - PARTE 4</p>
<p><b>Pregão Eletrônico:</b> PE0149/2026</p> <p> Vigência de <b>09/Jul de 2026</b> até <b>08/Jul de 2027</b> </p>
<div style="padding: 2px 0px;"> Valor total: <span serigyitem="valorEstimado" class="bold">R$ 310.350,00</span> | Situação: <span serigyitem="faseLicitacao" class="bold">Vigente</span> </div>
<hr> <h4>Fornecedores</h4> <div id="phContent_ucConsulta_ucAtasRPDetalhes_div_cadastroforn">
<div style="padding: 4px 0;"> <span class="bold" style="font-size: 115%;">EXCLUSIVE PRODUTOS HOSPITALARES</span> <span style="font-size: 95%;">33.891.594/0001-27</span> </div>
<div style="padding-left: 20px;"> <table class="table table-condensed" serigyitem="vencedoresLicitacaoTabela"> <thead> <tr><th>Ordem</th> <th>Descrição</th> <th>Qtde</th> <th>Valor total</th> </tr></thead> <tbody>
<tr> <td>2</td> <td> FLUVOXAMINA - CONCENTRAÇAO DOSAGEM 100MG,FORMA FARMACEUTICA EM COMPRIMIDOS,VIA DE ADMINISTRAÇAO ORAL.. <div> </div> </td> <td>4000 COMPRIMIDO REVESTIDO </td> <td class="text-right">R$ 19.920,00</td> </tr>
<tr> <td>3</td> <td> GABAPENTINA - CONCENTRACAO/DOSAGEM 300 MG,FORMA FARMACEUTICA CAPSULA,VIA DEADMINISTRACAO ORAL <div> </div> </td> <td>4000 CAPSULA </td> <td class="text-right">R$ 2.000,00</td> </tr>
</tbody></table> </div> <div style="font-size: 110%; padding-bottom: 20px;"> R$ 21.920,00 </div>
<div style="padding: 4px 0;"> <span class="bold" style="font-size: 115%;">JAMED COMERCIO E SERVICOS LTDA</span> <span style="font-size: 95%;">17.927.869/0001-89</span> </div>
<div style="padding-left: 20px;"> <table class="table table-condensed" serigyitem="vencedoresLicitacaoTabela"> <tbody>
<tr> <td>21</td> <td> LIDOCAINA, CLORIDRATO - CLORIDRATO DE LIDOCAÍNA 2% GEL <div> </div> </td> <td>5000 TUBO </td> <td class="text-right">-</td> </tr>
</tbody></table> </div> </div> </div>"""


def test_le_a_grade_e_o_detalhe_com_a_marcacao_real():
    atas = S.atas_da_pagina(_lista([_linha("ctl06", "SES-96/2026", "MEDICAMENTOS JUDICIALIZADOS")], 1))
    assert atas == [{"alvo": f"{P}Grid$ctl06$cmdPesq", "ata": "SES-96/2026", "objeto": "MEDICAMENTOS JUDICIALIZADOS",
                     "modalidade_numero": "Pregão EletrônicoPE0149/2026", "vigencia_ini": "2026-07-09",
                     "vigencia_fim": "2027-07-08"}]
    d = S.detalhe(_form() + DETALHE_96)
    assert d["orgao"].startswith("SES - ") and d["modalidade"] == "Pregão Eletrônico" and d["numero_licitacao"] == "PE0149/2026"
    assert d["vigencia_ini"] == "2026-07-09"
    assert [(i["ordem"], i["fornecedor_cnpj"], i["quantidade"], i["unidade_medida"], i["valor_total"]) for i in d["itens"]] == [
        (2, "33891594000127", 4000.0, "COMPRIMIDO REVESTIDO", 19920.0),
        (3, "33891594000127", 4000.0, "CAPSULA", 2000.0),
        (21, "17927869000189", 5000.0, "TUBO", 0.0),
    ]
    it = S.item_se({**d["itens"][0], "ata": "SES-96/2026", "orgao": d["orgao"], "data": "2026-07-09", "ano_item": 2026})
    assert it["valor_unit_homologado"] == pytest.approx(4.98) and it["fornecedor_raiz"] == "33891594"


class Resp:
    def __init__(self, texto, status=200):
        self.text, self.status_code = texto, status


class Sessao:
    """Simula a tela: GET -> form; POST busca -> página 1; POST cmdPesq -> detalhe; POST lblPag -> página 2."""
    def __init__(self, paginas, detalhes, falhar_detalhe=None):
        self.paginas, self.detalhes, self.falhar = paginas, detalhes, falhar_detalhe
        self.headers, self.posts = {}, []

    def get(self, url, timeout=None):
        return Resp(_form() + "</form>")

    def post(self, url, data=None, timeout=None):
        self.posts.append(dict(data))
        alvo = data.get("__EVENTTARGET", "")
        if not alvo:
            assert data[f"{P}cmbOrgao"] and data[f"{P}txtFiltro"] == "MEDICAMENTO"
            if data[f"{P}cmbOrgao"] != "52":
                return Resp(_lista([], 0))
            return Resp(self.paginas[1])
        if alvo.endswith("lblPag"):
            return Resp(self.paginas[int(alvo.split("$ctl")[-1][:2]) + 1])
        ctl = alvo.split("$Grid$")[1].split("$")[0]
        if ctl == self.falhar:
            return Resp("erro", 500)
        return Resp(self.paginas[1] + self.detalhes[ctl])


def _det(ata, desc, cnpj="33.891.594/0001-27"):
    return DETALHE_96.replace("SES-96/2026", ata).split("<tr> <td>3</td>")[0].replace(
        "FLUVOXAMINA - CONCENTRAÇAO DOSAGEM 100MG,FORMA FARMACEUTICA EM COMPRIMIDOS,VIA DE ADMINISTRAÇAO ORAL..", desc
    ).replace("33.891.594/0001-27", cnpj) + "</tbody></table></div></div></div>"


def test_coleta_percorre_paginas_e_confere_total():
    p1 = _lista([_linha("ctl02", "SES-1/2026", "MEDICAMENTOS"), _linha("ctl03", "SES-2/2026", "MEDICAMENTOS")], 3, (1, 2))
    p2 = _lista([_linha("ctl02", "SES-3/2026", "MEDICAMENTOS")], 3, (1, 2))
    s = Sessao({1: p1, 2: p2}, {"ctl02": _det("SES-1/2026", "FLUVOXAMINA 100MG COMPRIMIDO"),
                                "ctl03": _det("SES-2/2026", "GABAPENTINA 300 MG CAPSULA")})
    itens, rel = S.coletar_ano(s, 2026, "SES")
    assert rel == {"atas": 3, "total": 3}
    assert [i["ata"] for i in itens] == ["SES-1/2026", "SES-2/2026", "SES-1/2026"]  # p2/ctl02 reusa o fixture ctl02
    assert all(i["ano_item"] == 2026 for i in itens)


def test_pagina_sem_atas_antes_do_total_e_erro_nao_zero():
    p1 = _lista([_linha("ctl02", "SES-1/2026", "MEDICAMENTOS")], 5, (1,))
    s = Sessao({1: p1}, {"ctl02": _det("SES-1/2026", "FLUVOXAMINA 100MG COMPRIMIDO")})
    with pytest.raises(ErroFonte):
        S.coletar_ano(s, 2026, "SES")


def test_atualizar_se_grava_e_marca_incompleto_quando_detalhe_falha(db_vazio):
    conn = db_vazio.get_connection()
    with conn:
        conn.execute("INSERT INTO contratos (contrato, uf_cliente, principio_ativo) VALUES ('C1','SE','GABAPENTINA')")
    conn.close()
    p1 = _lista([_linha("ctl02", "SES-1/2026", "MEDICAMENTOS"), _linha("ctl03", "SES-2/2026", "MEDICAMENTOS")], 2)
    ok = Sessao({1: p1}, {"ctl02": _det("SES-1/2026", "GABAPENTINA 300 MG CAPSULA"),
                          "ctl03": _det("SES-2/2026", "PAPEL A4 RESMA", cnpj="11.222.333/0001-44")})
    res = L.atualizar(db_vazio, "SE", sessao=ok, hoje=date(2026, 11, 3))
    # 2025 e 2026 lidos (o fixture devolve as mesmas atas para os dois anos); papel não entra
    assert res["completo"] is True and res["descartados"]["nao_medicamento"] >= 1
    linhas = L.listar(db_vazio, {"uf": "SE"})["linhas"]
    assert {r["relacao"] for r in linhas} == {"concorrente_com_contrato_nosso"}
    assert {r["fornecedor_cnpj"] for r in linhas} == {"33891594000127"}

    ruim = Sessao({1: p1}, {"ctl02": _det("SES-1/2026", "GABAPENTINA 300 MG CAPSULA")}, falhar_detalhe="ctl03")
    res = L.atualizar(db_vazio, "SE", sessao=ruim, hoje=date(2026, 11, 4))
    assert res["completo"] is False
    assert next(x for x in L.situacao(db_vazio) if x["uf"] == "SE")["incompleto"] is True
    assert L.listar(db_vazio, {"uf": "SE"})["total"] == len(linhas)   # nada apagado


# ── 19/11/2026: páginas REAIS salvas por scripts/medicoes/sondar_se_paginacao.py ──
from pathlib import Path  # noqa: E402

REAL = Path(__file__).parent / "fixtures" / "se_real"


def test_link_da_pagina_com_aspas_escapadas_da_tela_real():
    # O site passou a escrever href="javascript:__doPostBack(&#39;…&#39;,&#39;&#39;)":
    # o leitor parava em "sem link para a página 2 (20 de 247)".
    html = (REAL / "SES_2026_1_lista.html").read_text(encoding="utf-8")
    assert S.total_declarado(html) == 138 and len(S.atas_da_pagina(html)) == 20
    assert S.alvo_da_pagina(html, 2) == f"{P}lstPaginacao1$ctl01$lblPag"


def test_orgao_sem_ata_no_ano_e_zero_quando_a_tela_confirma_o_filtro():
    # FUNESA 2026 / FSPH 2025: a tela volta com o filtro aplicado (órgão e ano
    # ecoados) e SEM grade nem "um total de" — é zero ata, não falha.
    html = (REAL / "FUNESA_2026_1_lista.html").read_text(encoding="utf-8")
    assert S.total_declarado(html) is None
    assert S.total_da_busca(html, "127", 2026) == 0
    # se a tela não ecoou o filtro pedido, não dá para afirmar zero
    assert S.total_da_busca(html, "52", 2026) is None
    assert S.total_da_busca(html, "127", 2025) is None
