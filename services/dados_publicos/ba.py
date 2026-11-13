"""Adaptador da Bahia — Portal de Dados Abertos (CKAN, dados.ba.gov.br).

Classe C pesada: o conjunto "empenhos" é UM zip ("Empenhos.zip", 341 MB) com
UM CSV de 2,27 GB com todos os anos e todo o Executivo, refeito todo dia.
Cada atualização baixa o zip para um arquivo temporário e lê o CSV linha a
linha, sem carregá-lo na memória; ficam só Saúde e os elementos de remédio.
Leva alguns minutos — por isso a Bahia só é lida quando o Luiz pede (e, no
automático, só depois de N dias parada).

O que este adaptador sabe (medido em 27/10/2026):
- Colunas: "Nº do Empenho"; "Objeto do PED" (a descrição: "TUBO PARA
  SEPARAÇÃO CONFORME AFM..."); "Data do Empenho" (dd/mm/aaaa hh:mm:ss);
  "Valor do Empenho" ("11486,37"); "Função" ("Saúde"); "Unidade Gestora";
  "Elemento da Despesa" (por NOME: "Material de Consumo"); "Credor";
  "CPF/CNPJ Credor" (formatado). Separador ';', tudo entre aspas.
- Não há pagamento neste arquivo.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import tempfile
import zipfile
from datetime import datetime

from .comum import (Compra, ErroFonte, TIMEOUT, ckan_recursos, conferir_versao, cnpj_ou_vazio, mes_de_um_ano, norm,
                    valor_br)

logger = logging.getLogger("oncoprod.dados_publicos.ba")

BASE = "https://dados.ba.gov.br"
CONJUNTO = "empenhos"
ELEMENTOS = {"MATERIAL DE CONSUMO": 30, "MATERIAL DE DISTRIBUICAO GRATUITA": 32,
             "SENTENCAS JUDICIAIS": 91, "DESPESAS DE EXERCICIOS ANTERIORES": 92}


def _s(v) -> str:
    return " ".join(str(v or "").split())


def _data(v) -> str:
    try:
        return datetime.strptime(_s(v)[:10], "%d/%m/%Y").date().isoformat()
    except ValueError:
        return ""


def compra_de(x: dict):
    if norm(x.get("Função")) != "SAUDE":
        return None
    el = ELEMENTOS.get(norm(x.get("Elemento da Despesa")))
    if el is None:
        return None
    v = valor_br(x.get("Valor do Empenho"))
    if not v:
        return None
    num = _s(x.get("Nº do Empenho"))
    ug = _s(x.get("Unidade Gestora"))
    nome = _s(x.get("Credor"))
    return Compra(
        uf="BA", fonte="ba_empenhos", chave=f"NE|{num}", tipo="anulacao" if v < 0 else "empenho",
        data=_data(x.get("Data do Empenho")), orgao=ug, unidade=_s(x.get("Unidade Orçamentária")),
        fornecedor_cnpj=cnpj_ou_vazio(x.get("CPF/CNPJ Credor"), nome), fornecedor_nome=nome,
        descricao=_s(x.get("Objeto do PED")), valor=abs(v), elemento=el, num_empenho=num,
        processo=_s(x.get("Nº do Processo SEI")) or num)


def ler_zip(caminho_ou_bytes, anos: set) -> dict:
    """{ano: [Compra]} dos anos pedidos, lendo o CSV do zip em fluxo."""
    fonte = io.BytesIO(caminho_ou_bytes) if isinstance(caminho_ou_bytes, (bytes, bytearray)) else caminho_ou_bytes
    por_ano = {a: [] for a in anos}
    with zipfile.ZipFile(fonte) as z:
        nome = next((n for n in z.namelist() if n.lower().endswith(".csv")), None)
        if not nome:
            raise ErroFonte("BA: zip sem CSV")
        with z.open(nome) as f:
            leitor = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", errors="replace", newline=""),
                                    delimiter=";", quotechar='"')
            for x in leitor:
                x = {(k or "").strip(): v for k, v in x.items()}
                c = compra_de(x)
                if c and c.data and int(c.data[:4]) in por_ano:
                    por_ano[int(c.data[:4])].append(c)
    return por_ano


def _baixar_para_arquivo(sessao, url: str) -> str:
    fd, caminho = tempfile.mkstemp(prefix="ba_empenhos_", suffix=".zip")
    try:
        r = sessao.get(url, timeout=max(TIMEOUT, 1800), stream=True)
        if r.status_code != 200:
            raise ErroFonte(f"BA: HTTP {r.status_code}")
        with os.fdopen(fd, "wb") as out:
            for parte in r.iter_content(1 << 20):
                out.write(parte)
        return caminho
    except ErroFonte:
        os.remove(caminho)
        raise
    except Exception as e:  # noqa: BLE001
        os.remove(caminho)
        raise ErroFonte(f"BA: {e}") from e


def carregar_tudo(sessao, anos: set) -> dict:
    rec = next((r for r in ckan_recursos(sessao, BASE, CONJUNTO, "BA") if _s(r.get("format")).upper() == "ZIP"), None)
    if not rec:
        raise ErroFonte("BA: Empenhos.zip não encontrado")
    conferir_versao(sessao, "BA", anos, "BA|zip", rec)       # 341 MB: só baixa se mudou
    caminho = _baixar_para_arquivo(sessao, rec["url"])
    try:
        return ler_zip(caminho, anos)
    except zipfile.BadZipFile as e:
        raise ErroFonte(f"BA: zip corrompido ({e})") from e
    finally:
        os.remove(caminho)


def coletar_mes(sessao, ano: int, mes: int):
    # O zip tem todos os anos: lido uma vez por coleta, para 2025 em diante.
    def carregar(sessao_, ano_):
        tudo = getattr(sessao_, "_ba_tudo", None)
        if tudo is None:
            from datetime import date
            tudo = carregar_tudo(sessao_, set(range(2025, date.today().year + 1)) | {ano_})
            try:
                setattr(sessao_, "_ba_tudo", tudo)
            except AttributeError:
                pass
        return tudo.get(ano_, []), []
    return mes_de_um_ano(sessao, "BA", "ba_empenhos", ano, mes, carregar)
