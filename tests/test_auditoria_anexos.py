"""Auditoria: anexo ilegível vira aviso ⚠ e a leitura segue (Fase 2B, 07/12/2026).

Antes, `ler_conteudo_anexo` devolvia "" para PDF/DOCX corrompido e o laço dos
anexos tinha `except Exception: pass`: o anexo sumia sem rastro e o empenho
dele não era procurado. Mesmo padrão da Fase 2 (planilha de reservas não lida).
"""
import logging

import pytest

from services import outlook_service as O


class _Anexo:
    """Anexo do Outlook falso: só o que a auditoria usa."""
    def __init__(self, nome, conteudo: bytes):
        self.FileName = nome
        self.Size = len(conteudo)
        self._conteudo = conteudo

    def SaveAsFile(self, caminho):
        with open(caminho, "wb") as f:
            f.write(self._conteudo)


def _docx(texto, pasta):
    from docx import Document
    doc = Document()
    doc.add_paragraph(texto)
    caminho = pasta / "modelo.docx"
    doc.save(caminho)
    return caminho.read_bytes()


def _achar(texto):
    return "2026NE001234" if "2026NE001234" in texto else None


def test_anexo_corrompido_vira_aviso_e_os_demais_sao_lidos(tmp_path, caplog):
    temp = tmp_path / "temp"
    temp.mkdir()
    anexos = [_Anexo("empenho.pdf", b"%PDF-1.4 corrompido no meio"),
              _Anexo("contrato.docx", b"PK\x03\x04 nao e docx"),
              _Anexo("nota.docx", _docx("Segue a NE 2026NE001234 para reserva", tmp_path))]
    status, avisos = [], []
    with caplog.at_level(logging.WARNING):
        achado = O.procurar_ne_nos_anexos(
            anexos, str(temp), O.OutlookService(None, None).ler_conteudo_anexo, _achar,
            status.append, "07/12/2026 | Empenho da semana", avisos)

    assert achado == ("2026NE001234", "Anexo (nota.docx)")
    assert [a.split(": anexo não lido")[0] for a in avisos] == [
        "07/12/2026 | Empenho da semana | empenho.pdf",
        "07/12/2026 | Empenho da semana | contrato.docx"]
    assert status == [f"⚠ {a}" for a in avisos]
    assert "empenho.pdf" in caplog.text and "contrato.docx" in caplog.text
    assert list(temp.iterdir()) == []  # nenhum anexo fica na pasta temporária


def test_anexo_que_nem_salva_vira_aviso(tmp_path):
    class _Travado(_Anexo):
        def SaveAsFile(self, caminho):
            raise OSError("anexo bloqueado pelo Outlook")
    status, avisos = [], []
    achado = O.procurar_ne_nos_anexos(
        [_Travado("empenho.pdf", b"x"), _Anexo("planilha.xlsx", b"x")], str(tmp_path),
        O.OutlookService(None, None).ler_conteudo_anexo, _achar, status.append, "07/12/2026 | X", avisos)
    assert achado == (None, None)
    assert len(avisos) == 1 and "anexo bloqueado pelo Outlook" in avisos[0]


def test_ler_conteudo_anexo_nao_engole_o_erro(tmp_path):
    ruim = tmp_path / "x.pdf"
    ruim.write_bytes(b"%PDF-1.4 corrompido")
    with pytest.raises(Exception):
        O.OutlookService(None, None).ler_conteudo_anexo(str(ruim))
