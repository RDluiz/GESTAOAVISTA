"""
Script de extração do relatório Mapa de Vendas (Onco+) no MobileLink.
Pode ser executado standalone ou chamado pela aplicação ao clicar em Importar Vendas.
"""
import re
import os
import logging
from typing import Optional, Tuple
from pathlib import Path
from datetime import datetime, timedelta
from playwright.sync_api import Playwright, sync_playwright, expect


def _caminho_pasta_default():
    """Retorna o caminho padrão da pasta Onco+ (mesmo diretório do projeto)."""
    return str(Path(__file__).resolve().parent / "Onco+")

_CRED_TARGET = "ONCOPROD_MOBILELINK"

def _ler_credenciais_windows() -> Tuple[Optional[str], Optional[str]]:
    try:
        import win32cred
        data = win32cred.CredRead(_CRED_TARGET, win32cred.CRED_TYPE_GENERIC, 0)
        user = (data or {}).get("UserName") or ""
        blob = (data or {}).get("CredentialBlob") or b""
        pwd = ""
        if isinstance(blob, (bytes, bytearray)):
            try:
                pwd = blob.decode("utf-16-le")
            except Exception:
                try:
                    pwd = blob.decode("utf-8")
                except Exception:
                    pwd = ""
        return (user.strip() or None, pwd.strip() or None)
    except Exception:
        return (None, None)

def salvar_credenciais_windows(usuario: str, senha: str) -> bool:
    try:
        import win32cred
        user = str(usuario or "").strip()
        pwd = str(senha or "").strip()
        if not user or not pwd:
            return False
        cred = {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": _CRED_TARGET,
            "UserName": user,
            "CredentialBlob": pwd.encode("utf-16-le"),
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
        }
        win32cred.CredWrite(cred, 0)
        return True
    except Exception:
        return False

def _obter_credenciais(usuario: Optional[str] = None, senha: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    user = (usuario or os.environ.get("MOBILELINK_USER") or "").strip()
    pwd = (senha or os.environ.get("MOBILELINK_PASS") or "").strip()
    if not user or not pwd:
        w_user, w_pwd = _ler_credenciais_windows()
        if w_user and w_pwd:
            return w_user, w_pwd
        return None, None
    return user, pwd


def run(playwright: Playwright, caminho_pasta: str = None, usuario: Optional[str] = None, senha: Optional[str] = None) -> tuple:
    """
    Executa login no MobileLink, navega até Mapa de Vendas, baixa o relatório
    e salva na pasta informada.
    Retorna (True, mensagem_sucesso) ou (False, mensagem_erro).
    """
    # --- 1. LÓGICA DE DATAS ---
    hoje = datetime.now()
    data_inicio = hoje.replace(day=1)
    data_fim = hoje - timedelta(days=1)
    data_inicio_str = data_inicio.strftime("%d/%m/%Y")
    data_fim_str = data_fim.strftime("%d/%m/%Y")

    if caminho_pasta is None:
        caminho_pasta = _caminho_pasta_default()

    browser = context = page = None
    try:
        user, pwd = _obter_credenciais(usuario, senha)
        if not user or not pwd:
            return False, "Credenciais não informadas. Defina MOBILELINK_USER e MOBILELINK_PASS nas variáveis de ambiente."

        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        # --- 2. LOGIN E ACESSO ---
        page.goto("https://mobilelink.gruposc.com.br/mobile-link/#/login")

        page.get_by_role("textbox", name="Usuário").click()
        page.get_by_role("textbox", name="Usuário").fill(user)
        page.get_by_role("textbox", name="Usuário").press("Tab")

        page.get_by_role("textbox", name="Senha").click()
        page.get_by_role("textbox", name="Senha").fill(pwd)
        page.get_by_role("button", name="ENTRAR").click()

        try:
            page.get_by_role("button", name="Encerrar sessão aberta").click(timeout=3000)
        except Exception:
            pass

        # --- 3. NAVEGAÇÃO ATÉ O RELATÓRIO ---
        page.get_by_role("img").nth(2).click()
        page.get_by_role("tab", name=" Dados Operacionais").click()
        page.locator("div:nth-child(4) > .card-submenu > .row > .img-fluid").click()

        # --- 4. PREENCHIMENTO DOS FILTROS ---
        painel_relatorio = page.get_by_role("tabpanel", name=re.compile(r"Mapa de Vendas", re.IGNORECASE))

        def esperar_carregamento(limite_ms: int = 60000) -> None:
            """18/11/2026: o site cobre a tela com um "carregando" (div.ui-blockui)
            que intercepta o clique — em 18/11 09:30 o clique esperou 30 s e falhou.
            Espera o bloqueio sumir antes de mexer nos campos."""
            try:
                page.locator(".ui-blockui").first.wait_for(state="hidden", timeout=limite_ms)
            except Exception:  # noqa: BLE001 — sem bloqueio na tela, segue
                pass

        def preencher_data(campo, valor: str) -> None:
            expect(campo).to_be_visible()
            esperar_carregamento()
            campo.click()
            campo.press("Control+A")
            campo.type(valor, delay=50)
            campo.press("Enter")
            expect(campo).to_have_value(valor)

        campo_data_inicio = painel_relatorio.locator("#dataInicio")
        preencher_data(campo_data_inicio, data_inicio_str)

        try:
            campo_data_fim = painel_relatorio.locator("#dataFim")
            preencher_data(campo_data_fim, data_fim_str)
        except Exception:
            pass

        painel_relatorio.locator("ii-campo-select-tipo-cliente label").filter(has_text="Selecione").click()
        painel_relatorio.get_by_text("Cliente Público").click()
        page.get_by_role("button", name="PESQUISAR").click()
        page.get_by_role("tab", name="Listagem").click()

        # --- 5. DOWNLOAD E SALVAMENTO ---
        with page.expect_download() as download_info:
            page.get_by_role("tabpanel", name="Listagem").get_by_role("button").click()

        download = download_info.value
        nome_arquivo = f"relatorio_{data_inicio.strftime('%Y%m%d')}_a_{data_fim.strftime('%Y%m%d')}.xlsx"
        caminho_completo = os.path.join(caminho_pasta, nome_arquivo)

        os.makedirs(caminho_pasta, exist_ok=True)
        download.save_as(caminho_completo)

        page.close()
        context.close()
        browser.close()

        return True, f"Relatório Onco+ salvo em: {caminho_completo}"

    except Exception as e:
        err_msg = str(e)
        logging.getLogger(__name__).error(f"Falha ao executar MobileLink: {err_msg}", exc_info=True)
        for obj in (page, context, browser):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass
        return False, err_msg


def executar_extracao_mobilelink(caminho_pasta_onco: str = None, usuario: Optional[str] = None, senha: Optional[str] = None) -> tuple:
    """
    Executa a extração do relatório Onco+ (MobileLink) e salva na pasta informada.
    Se caminho_pasta_onco for None, usa a pasta Onco+ no diretório do projeto.
    Retorna (True, mensagem) em sucesso ou (False, mensagem_erro) em falha.
    """
    caminho = caminho_pasta_onco if caminho_pasta_onco else _caminho_pasta_default()
    with sync_playwright() as playwright:
        return run(playwright, caminho, usuario=usuario, senha=senha)


if __name__ == "__main__":
    ok, msg = executar_extracao_mobilelink()
    if ok:
        print("Sucesso:", msg)
    else:
        print("Erro:", msg)
