"""
notificacao_service.py — Notificação Extrajudicial de inadimplência.

Duas responsabilidades:
  1) resolver_processo(): cruza um título em aberto (cliente + empenho) com
     `vendas` e depois `contratos` para tentar achar o nº de processo
     administrativo, o CNPJ e o nome oficial do órgão — dados que a base de
     inadimplência não tem, mas que aparecem no modelo de notificação.
  2) gerar_docx(): monta o arquivo .docx da notificação a partir dos dados já
     resolvidos/revisados pelo usuário na tela.

O texto legal (fundamentação, jurisprudência) é fixo — reproduz fielmente o
modelo fornecido pela OncoProd. Só os dados variáveis (cliente, títulos,
valores, datas, prazo) são parametrizados.
"""
import io
import unicodedata
from datetime import datetime, date

import pandas as pd

MESES_PT = [
    "", "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]

UF_NOME = {
    "AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas",
    "BA": "Bahia", "CE": "Ceará", "DF": "Distrito Federal", "ES": "Espírito Santo",
    "GO": "Goiás", "MA": "Maranhão", "MT": "Mato Grosso", "MS": "Mato Grosso do Sul",
    "MG": "Minas Gerais", "PA": "Pará", "PB": "Paraíba", "PR": "Paraná",
    "PE": "Pernambuco", "PI": "Piauí", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte",
    "RS": "Rio Grande do Sul", "RO": "Rondônia", "RR": "Roraima", "SC": "Santa Catarina",
    "SP": "São Paulo", "SE": "Sergipe", "TO": "Tocantins",
}


def _norm(s) -> str:
    """Sem acento, minúsculo, sem espaço nas pontas — para comparar nomes de
    cliente/órgão vindos de fontes diferentes (inadimplência, vendas, contratos)."""
    return (
        unicodedata.normalize("NFD", str(s or ""))
        .encode("ascii", "ignore").decode("ascii")
        .lower().strip()
    )


def uf_nome_extenso(uf: str) -> str:
    return UF_NOME.get(str(uf or "").strip().upper(), str(uf or "").strip())


def data_extenso(d) -> str:
    """'04 de setembro de 2026'. Aceita date/datetime ou string DD/MM/AAAA."""
    if isinstance(d, str):
        try:
            d = datetime.strptime(d.strip(), "%d/%m/%Y").date()
        except Exception:
            try:
                d = datetime.strptime(d.strip()[:10], "%Y-%m-%d").date()
            except Exception:
                return d
    if isinstance(d, datetime):
        d = d.date()
    if not isinstance(d, date):
        return str(d)
    return f"{d.day:02d} de {MESES_PT[d.month]} de {d.year}"


def fmt_brl(valor) -> str:
    try:
        v = float(valor or 0)
    except Exception:
        v = 0.0
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def valor_extenso(valor) -> str:
    """'três mil, duzentos e trinta e quatro reais e cinquenta e seis centavos'."""
    try:
        v = float(valor or 0)
    except Exception:
        v = 0.0
    try:
        from num2words import num2words
        return num2words(v, lang="pt_BR", to="currency")
    except Exception:
        return ""


def _romano(n: int) -> str:
    algarismos = [
        (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
        (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
        (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
    ]
    resultado = ""
    for valor, simbolo in algarismos:
        while n >= valor:
            resultado += simbolo
            n -= valor
    return resultado


# ---------------------------------------------------------------------------
# Resolução de processo/CNPJ/órgão via vendas → contratos
# ---------------------------------------------------------------------------
def resolver_processo(db, cliente: str, empenho: str, ufs_permitidas: list = None,
                      clientes_permitidos: list = None) -> dict:
    """Tenta localizar o nº de processo administrativo, CNPJ e nome oficial
    do órgão por trás de um título, cruzando:

      1) inadimplência.empenho + cliente  →  vendas.empenho + vendas.cliente
         (o nome do cliente desempata quando o mesmo empenho aparece em
         vendas de clientes diferentes — raro, mas acontece).
      2) vendas.contrato  →  contratos.contrato, priorizando a linha cujo
         `orgao` bate com o cliente (números de contrato SE REPETEM entre
         órgãos diferentes; sem esse desempate o processo pode vir trocado).

    Quando não encontra (ou o empenho está vazio), devolve os campos vazios
    — a tela deixa claro que é preciso preencher/conferir manualmente.
    """
    vazio = {"processo": "", "cnpj": "", "orgao": "", "contrato": "", "confiavel": False}
    empenho = str(empenho or "").strip()
    if not empenho or empenho.lower() in ("nan", "none"):
        return vazio

    cliente_norm = _norm(cliente)
    conn = db.get_connection()
    try:
        df_v = pd.read_sql_query(
            "SELECT contrato, cliente, uf FROM vendas WHERE TRIM(empenho) = ?",
            conn, params=[empenho],
        )
        if df_v.empty:
            return vazio

        # Regra única de escopo (CORRIGIDO em 04/12/2026): era `if ufs_permitidas:`
        # — com a lista vazia do consultor sem UF, resolvia processo/CNPJ/órgão
        # de cliente de qualquer UF. Agora: UF do setor OU cliente do consultor.
        if ufs_permitidas is not None:
            permitidas_up = {u.upper().strip() for u in ufs_permitidas}
            proprios = {_norm(c) for c in (clientes_permitidos or []) if _norm(c)}
            manter = df_v["uf"].astype(str).str.upper().str.strip().isin(permitidas_up)
            if proprios:
                manter |= df_v["cliente"].map(_norm).isin(proprios)
            df_v = df_v[manter]
            if df_v.empty:
                return vazio

        df_v["cliente_norm"] = df_v["cliente"].map(_norm)
        candidatos = df_v.loc[df_v["cliente_norm"] == cliente_norm, "contrato"].dropna().unique().tolist()
        match_exato_venda = bool(candidatos)
        if not candidatos:
            candidatos = df_v["contrato"].dropna().unique().tolist()
        candidatos = [c for c in candidatos if str(c).strip()]
        if not candidatos:
            return vazio

        placeholders = ",".join("?" * len(candidatos))
        df_c = pd.read_sql_query(
            f"SELECT contrato, cnpj, orgao, processo FROM contratos WHERE contrato IN ({placeholders})",
            conn, params=candidatos,
        )
        if df_c.empty:
            return vazio

        df_c["orgao_norm"] = df_c["orgao"].map(_norm)
        exato = df_c[df_c["orgao_norm"] == cliente_norm]
        if not exato.empty:
            alvo = exato.iloc[0]
            confiavel = match_exato_venda
        else:
            alvo = df_c.iloc[0]
            confiavel = False

        return {
            "processo": str(alvo.get("processo") or "").strip(),
            "cnpj": str(alvo.get("cnpj") or "").strip(),
            "orgao": str(alvo.get("orgao") or "").strip(),
            "contrato": str(alvo.get("contrato") or "").strip(),
            "confiavel": bool(confiavel and str(alvo.get("processo") or "").strip()),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Textos do template — vêm de config.get_config_notificante()["textos"],
# editável pela tela de Configurações. `_TEXTOS_FALLBACK` só é usado se, por
# algum motivo, `dados["textos"]` não trouxer uma chave esperada (config.json
# corrompido, chave removida manualmente etc.) — mantém o serviço funcional
# mesmo com config incompleta.
# ---------------------------------------------------------------------------
class _SafeDict(dict):
    """dict que não estoura KeyError em str.format_map — placeholder digitado
    errado no template vira o próprio `{token}` no texto final, visível e
    fácil de notar, em vez de derrubar a geração do documento inteiro."""
    def __missing__(self, key):
        return "{" + key + "}"


def _fmt(texto: str, **kwargs) -> str:
    if not texto:
        return ""
    try:
        return texto.format_map(_SafeDict(**kwargs))
    except Exception:
        return texto


def _montar_itens(dados: dict) -> list:
    """Monta a lista de "considerandos" (i, ii, iii...) conforme as opções.

    Cada item é um dict: {"texto": str, "citacoes": [str, ...] (opcional)}.
    Um marcador especial {"__tabela__": True} indica onde a tabela de
    títulos deve ser inserida no meio do texto (replica o layout do modelo).

    Os textos em si vêm de `dados["textos"]` (editável em Configurações →
    Template Notificação); esta função só decide QUAIS itens entram e em
    que ordem, conforme as opções marcadas pelo usuário.
    """
    textos = dados.get("textos") or {}
    valor_total = dados.get("valor_total")

    itens = []
    anterior = dados.get("notificacao_anterior")

    if anterior:
        itens.append({"texto": _fmt(
            textos.get("item_anterior_1", ""),
            data_anterior=data_extenso(anterior.get("data")),
            valor_anterior_fmt=fmt_brl(anterior.get("valor")),
            valor_anterior_extenso=valor_extenso(anterior.get("valor")),
        )})
        itens.append({"texto": textos.get("item_anterior_2", "")})
    else:
        itens.append({"texto": _fmt(
            textos.get("item_credora", ""),
            valor_total_fmt=fmt_brl(valor_total),
            valor_total_extenso=valor_extenso(valor_total),
        )})

    itens.append({"__tabela__": True})

    itens.append({"texto": textos.get("item_mora", "")})

    if dados.get("incluir_mapa_risco"):
        itens.append({"texto": textos.get("item_mapa_risco", "")})

    itens.append({"texto": textos.get("item_equilibrio", "")})
    itens.append({"texto": textos.get("item_lei_14133", "")})
    itens.append({"texto": textos.get("item_lei_8666", "")})

    if textos.get("item_enunciado6_citacao", "").strip():
        itens.append({
            "texto": textos.get("item_enunciado6_intro", ""),
            "citacoes": [textos["item_enunciado6_citacao"]],
        })

    juris_bruto = textos.get("item_jurisprudencia", "")
    citacoes_juris = [c.strip() for c in juris_bruto.split("\n---\n") if c.strip()]
    if citacoes_juris:
        itens.append({
            "texto": textos.get("item_jurisprudencia_intro", ""),
            "citacoes": citacoes_juris,
        })

    itens.append({"texto": textos.get("item_conclusao", "")})

    prazo = int(dados.get("prazo_dias_uteis") or 5)
    try:
        from num2words import num2words
        prazo_extenso = num2words(prazo, lang="pt_BR")
    except Exception:
        prazo_extenso = str(prazo)
    itens.append({"texto": _fmt(
        textos.get("item_prazo", ""),
        prazo_extenso=prazo_extenso, prazo_dias=prazo,
    )})

    itens.append({"texto": textos.get("item_desconsiderar", "")})

    # Remove itens sem texto (campo apagado deliberadamente na Configuração —
    # melhor pular o número do que gerar um "(vii) " vazio no documento).
    return [i for i in itens if i.get("__tabela__") or str(i.get("texto", "")).strip()]


# ---------------------------------------------------------------------------
# Geração do .docx
# ---------------------------------------------------------------------------
def _shade_cell(cell, hex_color: str):
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    cell._tc.get_or_add_tcPr().append(shd)


def gerar_docx(dados: dict) -> bytes:
    """Monta o .docx da Notificação Extrajudicial.

    `dados` esperado:
      cliente, uf, titulos: [{titulo, emissao, vencimento, valor, empenho,
        dias_atraso, processo}], valor_total, notificante {razao_social,
        cnpj, endereco, cidade_origem, uf_origem}, notificacao_anterior
        {data, valor} | None, prazo_dias_uteis, incluir_mapa_risco,
        anexo_contrato_social (bool).
    """
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    notificante = dados.get("notificante") or {}
    cliente = str(dados.get("cliente") or "").strip()
    uf = str(dados.get("uf") or "").strip().upper()
    titulos = dados.get("titulos") or []
    hoje = datetime.today()

    doc = Document()
    estilo = doc.styles["Normal"]
    estilo.font.name = "Calibri"
    estilo.font.size = Pt(11)
    for secao in doc.sections:
        secao.left_margin = Cm(2.5)
        secao.right_margin = Cm(2.5)

    def paragrafo(texto="", *, negrito=False, italico=False, centralizado=False,
                  direita=False, tamanho=11, recuo_cm=None, espaco_depois=8):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(espaco_depois)
        if centralizado:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif direita:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if recuo_cm:
            p.paragraph_format.left_indent = Cm(recuo_cm)
        if texto:
            r = p.add_run(texto)
            r.bold = negrito
            r.italic = italico
            r.font.size = Pt(tamanho)
        return p

    # Cabeçalho: empresa + data
    cab = doc.add_paragraph()
    cab.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = cab.add_run("ONCOPROD")
    r.bold = True
    r.font.size = Pt(16)
    r.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)

    paragrafo(
        f"De {notificante.get('cidade_origem', 'São Paulo')} para {uf_nome_extenso(uf)}, "
        f"{data_extenso(hoje)}",
        direita=True,
    )
    paragrafo()
    paragrafo("NOTIFICAÇÃO EXTRAJUDICIAL", negrito=True, centralizado=True, tamanho=13)
    paragrafo()

    paragrafo("NOTIFICADA:", negrito=True)
    paragrafo(cliente or "[cliente]", negrito=True)
    paragrafo()

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(8)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    r = p.add_run("NOTIFICANTE: ")
    r.bold = True
    r.underline = True
    r = p.add_run(f"{notificante.get('razao_social', 'OncoProd')}, ")
    r.bold = True
    r = p.add_run(
        f"pessoa jurídica de direito privado, inscrita no CNPJ sob o nº "
        f"{notificante.get('cnpj', '')}, com sede em "
        f"{notificante.get('cidade_origem', 'São Paulo')}/{notificante.get('uf_origem', 'SP')}, "
        f"na {notificante.get('endereco', '')}."
    )
    paragrafo()

    lista_nf = ", ".join(str(t.get("titulo", "")).strip() for t in titulos if str(t.get("titulo", "")).strip())
    paragrafo(f"Ref.: Inadimplemento NF nº {lista_nf}.", negrito=True)
    paragrafo()
    paragrafo("Prezado(s) Senhor(es),", negrito=True)
    paragrafo()
    paragrafo("Considerando, que:")
    paragrafo()

    itens = _montar_itens(dados)
    numero = 0
    for item in itens:
        if item.get("__tabela__"):
            _inserir_tabela_titulos(doc, titulos)
            paragrafo()
            continue
        numero += 1
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.left_indent = Cm(0.6)
        p.paragraph_format.first_line_indent = Cm(-0.6)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        r = p.add_run(f"({_romano(numero)}) ")
        r.bold = True
        p.add_run(item.get("texto", ""))
        for citacao in item.get("citacoes", []):
            cp = doc.add_paragraph()
            cp.paragraph_format.left_indent = Cm(2.5)
            cp.paragraph_format.space_after = Pt(10)
            cp.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            cr = cp.add_run(citacao)
            cr.italic = True
            cr.font.size = Pt(10)

    paragrafo()
    paragrafo("Acompanham esta notificação, os seguintes documentos:")
    if dados.get("anexo_contrato_social", True):
        paragrafo("✓ Contrato Social da Notificante — doc. 01")
    if dados.get("notificacao_anterior"):
        data_ant = data_extenso(dados["notificacao_anterior"].get("data"))
        paragrafo(f"✓ Notificação Extrajudicial ({data_ant}) — doc. 02")
    if dados.get("incluir_mapa_risco"):
        paragrafo("✓ Mapa de Risco da Inadimplência — doc. 03")
    paragrafo()
    paragrafo("Sem mais,")
    paragrafo()
    paragrafo(notificante.get("razao_social", ""), negrito=True)
    paragrafo("(assinatura digital)")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _inserir_tabela_titulos(doc, titulos: list):
    from docx.shared import Pt

    colunas = ["NF", "Emissão", "Vencimento", "Valor Total", "Empenho", "Dias em Atraso", "Processo"]
    tabela = doc.add_table(rows=1, cols=len(colunas))
    tabela.style = "Table Grid"
    hdr = tabela.rows[0].cells
    for i, nome in enumerate(colunas):
        hdr[i].text = nome
        _shade_cell(hdr[i], "1E3A5F")
        for p in hdr[i].paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9)
                r.font.color.rgb = None
                from docx.shared import RGBColor
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    total = 0.0
    for t in titulos:
        row = tabela.add_row().cells
        valor = t.get("valor", 0)
        try:
            total += float(valor or 0)
        except Exception:
            pass
        processo = str(t.get("processo", "")).strip() or "[processo não localizado]"
        row[0].text = str(t.get("titulo", ""))
        row[1].text = str(t.get("emissao", ""))
        row[2].text = str(t.get("vencimento", ""))
        row[3].text = fmt_brl(valor)
        row[4].text = str(t.get("empenho", ""))
        row[5].text = str(t.get("dias_atraso", ""))
        row[6].text = processo
        for cell in row:
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(9)

    linha_total = tabela.add_row().cells
    linha_total[2].text = "TOTAL"
    linha_total[3].text = fmt_brl(total)
    for c in (linha_total[2], linha_total[3]):
        for p in c.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9)


def numero_extenso(n) -> str:
    """Número inteiro por extenso, ex.: 72 → 'setenta e dois' (sem moeda)."""
    try:
        from num2words import num2words
        return num2words(int(n), lang="pt_BR")
    except Exception:
        return str(n)


def _razao_social_curta(razao_social: str) -> str:
    """'ONCO PROD ... LTDA. (OncoProd)' → 'OncoProd'. Sem parênteses, usa a
    razão social inteira mesmo."""
    import re as _re
    m = _re.search(r"\(([^)]+)\)\s*$", str(razao_social or ""))
    return m.group(1).strip() if m else str(razao_social or "").strip()


# ---------------------------------------------------------------------------
# Ofício de Suspensão de Fornecimento — 2º modelo de notificação. Mais
# direto que a Notificação de Inadimplemento: mesma base legal, mas com
# prazo em horas e a lista de empenhos cujo fornecimento fica retido até o
# pagamento. Timbrado (cabeçalho/rodapé) repetido em toda página, como no
# modelo original.
# ---------------------------------------------------------------------------
def gerar_docx_suspensao(dados: dict) -> bytes:
    """Monta o .docx do Ofício de Suspensão de Fornecimento.

    `dados` esperado:
      cliente, uf, titulos: [{titulo, emissao, vencimento, valor, empenho,
        contrato, dias_atraso}], produtos_retidos: [{empenho, contrato,
        produto, qtd, valor_unit, valor_total}], valor_total, notificante
        {razao_social, cnpj, endereco, cidade_origem, uf_origem}, suspensao
        {textos, telefone, email, signatario_nome, signatario_cargo,
        signatario_rg, signatario_cpf, dias_14133, dias_8666, prazo_horas}.
    """
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    notificante = dados.get("notificante") or {}
    susp = dados.get("suspensao") or {}
    textos = susp.get("textos") or {}
    cliente = str(dados.get("cliente") or "").strip()
    titulos = dados.get("titulos") or []
    produtos = dados.get("produtos_retidos") or []
    hoje = datetime.today()

    razao_social = notificante.get("razao_social", "OncoProd")
    cnpj = notificante.get("cnpj", "")
    endereco = notificante.get("endereco", "")
    cidade_origem = notificante.get("cidade_origem", "São Paulo")
    uf_origem = notificante.get("uf_origem", "SP")

    ctx_empresa = dict(
        razao_social=razao_social, razao_social_curta=_razao_social_curta(razao_social),
        cnpj=cnpj, endereco=endereco, cidade_origem=cidade_origem, uf_origem=uf_origem,
    )

    doc = Document()
    estilo = doc.styles["Normal"]
    estilo.font.name = "Calibri"
    estilo.font.size = Pt(11)
    for secao in doc.sections:
        secao.left_margin = Cm(2.2)
        secao.right_margin = Cm(2.2)

    def _bloco_timbrado(container):
        p = container.paragraphs[0] if container.paragraphs else container.add_paragraph()
        p.text = ""
        linhas = [
            (razao_social, True),
            (endereco + f", {cidade_origem}/{uf_origem}" if endereco else "", False),
            (f"CNPJ: {cnpj}", False),
            (f"Escritório Central em {cidade_origem} — Licitações:", False),
            (f"Telefone: {susp.get('telefone', '')}", False),
            # sem e-mail configurado (padrão vazio desde 07/12/2026), sem a linha
            (f"E-mail: {susp['email']}" if susp.get("email") else "", False),
        ]
        primeiro = True
        for texto, negrito in linhas:
            if not texto:
                continue
            alvo = p if primeiro else container.add_paragraph()
            primeiro = False
            r = alvo.add_run(texto)
            r.bold = negrito
            r.font.size = Pt(7.5)
            r.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    doc.sections[0].header.is_linked_to_previous = False
    doc.sections[0].footer.is_linked_to_previous = False
    _bloco_timbrado(doc.sections[0].header)
    _bloco_timbrado(doc.sections[0].footer)

    def paragrafo(texto="", *, negrito=False, centralizado=False, tamanho=11, espaco_depois=8):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(espaco_depois)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER if centralizado else WD_ALIGN_PARAGRAPH.JUSTIFY
        if texto:
            r = p.add_run(texto)
            r.bold = negrito
            r.font.size = Pt(tamanho)
        return p

    paragrafo("NOTIFICAÇÃO EXTRAJUDICIAL", negrito=True, centralizado=True, tamanho=13)
    paragrafo()
    paragrafo("AO", negrito=True)
    paragrafo(cliente or "[cliente]", negrito=True)
    paragrafo()

    paragrafo(_fmt(textos.get("intro", ""), **ctx_empresa))
    paragrafo()
    paragrafo(_fmt(
        textos.get("credora", ""),
        valor_total_fmt=fmt_brl(dados.get("valor_total")),
        valor_total_extenso=valor_extenso(dados.get("valor_total")),
    ))

    _inserir_tabela_debito_suspensao(doc, titulos)
    paragrafo()

    paragrafo(_fmt(
        textos.get("solicitacao", ""),
        **ctx_empresa,
        valor_total_fmt=fmt_brl(dados.get("valor_total")),
        valor_total_extenso=valor_extenso(dados.get("valor_total")),
    ))
    paragrafo()

    dias_14133 = int(susp.get("dias_14133") or 60)
    dias_8666 = int(susp.get("dias_8666") or 90)
    prazo_horas = int(susp.get("prazo_horas") or 72)
    paragrafo(_fmt(
        textos.get("prazo_suspensao", ""),
        dias_14133=dias_14133, dias_14133_extenso=numero_extenso(dias_14133),
        dias_8666=dias_8666, dias_8666_extenso=numero_extenso(dias_8666),
        prazo_horas=prazo_horas, prazo_horas_extenso=numero_extenso(prazo_horas),
    ))

    _inserir_tabela_produtos_retidos(doc, produtos)
    paragrafo()

    paragrafo(textos.get("encerramento", ""))
    paragrafo()
    paragrafo(f"{cidade_origem}, {data_extenso(hoje)}.")
    paragrafo()

    nome = str(susp.get("signatario_nome", "")).strip()
    if nome:
        paragrafo(nome, negrito=True, espaco_depois=2)
        cargo = str(susp.get("signatario_cargo", "")).strip()
        if cargo:
            paragrafo(cargo, espaco_depois=2)
        rg = str(susp.get("signatario_rg", "")).strip()
        cpf = str(susp.get("signatario_cpf", "")).strip()
        if rg or cpf:
            partes = []
            if rg:
                partes.append(f"RG {rg}")
            if cpf:
                partes.append(f"CPF {cpf}")
            paragrafo(" / ".join(partes))
    else:
        paragrafo("(assinatura digital)")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _inserir_tabela_debito_suspensao(doc, titulos: list):
    from docx.shared import Pt

    colunas = ["NF", "Emissão", "Vencimento", "Valor Total", "Empenho", "Contrato", "Dias em Atraso", "Perda"]
    tabela = doc.add_table(rows=1, cols=len(colunas))
    tabela.style = "Table Grid"
    hdr = tabela.rows[0].cells
    for i, nome in enumerate(colunas):
        hdr[i].text = nome
        _shade_cell(hdr[i], "1E3A5F")
        for p in hdr[i].paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(8)
                from docx.shared import RGBColor
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    total = 0.0
    for t in titulos:
        row = tabela.add_row().cells
        valor = t.get("valor", 0)
        try:
            total += float(valor or 0)
        except Exception:
            pass
        contrato = str(t.get("contrato", "")).strip() or "[contrato não localizado]"
        row[0].text = str(t.get("titulo", ""))
        row[1].text = str(t.get("emissao", ""))
        row[2].text = str(t.get("vencimento", ""))
        row[3].text = fmt_brl(valor)
        row[4].text = str(t.get("empenho", ""))
        row[5].text = contrato
        row[6].text = str(t.get("dias_atraso", ""))
        row[7].text = fmt_brl(valor)  # "Perda" no modelo repete o valor da linha
        for cell in row:
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(8)

    linha_total = tabela.add_row().cells
    linha_total[2].text = "TOTAL"
    linha_total[3].text = fmt_brl(total)
    for c in (linha_total[2], linha_total[3]):
        for p in c.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(8)


def _inserir_tabela_produtos_retidos(doc, produtos: list):
    from docx.shared import Pt, RGBColor

    colunas = ["Empenho", "Contrato", "Produto", "Qtd", "Valor Unit.", "Valor Total"]
    tabela = doc.add_table(rows=1, cols=len(colunas))
    tabela.style = "Table Grid"
    hdr = tabela.rows[0].cells
    for i, nome in enumerate(colunas):
        hdr[i].text = nome
        _shade_cell(hdr[i], "1E3A5F")
        for p in hdr[i].paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9)
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    for prod in produtos:
        row = tabela.add_row().cells
        row[0].text = str(prod.get("empenho", ""))
        row[1].text = str(prod.get("contrato", ""))
        row[2].text = str(prod.get("produto", ""))
        row[3].text = str(prod.get("qtd", ""))
        row[4].text = fmt_brl(prod.get("valor_unit", 0))
        row[5].text = fmt_brl(prod.get("valor_total", 0))
        for cell in row:
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(9)
