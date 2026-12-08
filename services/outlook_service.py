"""
Servico de Outlook - auditoria e processamento de e-mails via win32com.
NOTA WEB: substituir por Microsoft Graph API na versao web.
"""
import gc
import re
import os
import logging
import warnings
import tempfile
from datetime import datetime, timedelta
from functools import wraps

import pandas as pd

try:
    from database import DatabaseManager
except ModuleNotFoundError:
    import sys
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from database import DatabaseManager

from config import (
    CONFIG,
    CAMINHOS,
    AUDITORIA_DIAS,
    EMAIL_ALVO, NOME_PASTA_OUTLOOK, TEXTO_ANEXO, NOME_ABA_ORIGEM,
    PASTAS_AUDITORIA, ASSUNTOS_IGNORAR, DOMINIOS_BLOQUEIO,
    EMAIL_COBRANCA,
)
from . import utils

# 07/12/2026 (Fase 4A-2): o e-mail da conta (EMAIL_ALVO) saiu do padrão do
# código; o real fica só no config.json local. Vazio, o `endswith("")` das
# buscas da conta abaixo casava com QUALQUER pasta do Outlook, e a importação
# seguiria na primeira conta, em silêncio. Agora para e avisa.
SEM_CONTA_OUTLOOK = ("E-mail da conta do Outlook não configurado: preencha \"Email Alvo\" em "
                     "Configurações → Configuração de Email / Outlook.")


def com_apartment(func):
    """Garante CoInitialize/CoUninitialize emparelhados no método decorado.

    Toda chamada a `pythoncom.CoInitialize()` precisa de um `CoUninitialize()`
    correspondente na MESMA thread. As seis entradas de Outlook deste módulo
    chamavam só o CoInitialize — em cada auditoria, importação de títulos ou
    abertura de e-mail, o apartment COM ficava com o refcount incrementado
    para sempre. O objeto Outlook.Application não era liberado, e num processo
    de longa duração (a API web fica no ar por dias) isso acumulava handles e
    memória até o Outlook começar a recusar conexão.

    Como decorador em vez de try/finally inline: estes métodos têm de 4 a 10
    `return` cada, e cobrir todos exigiria reindentar corpos de 200+ linhas.
    O decorador pega todos os caminhos de saída, inclusive exceção.

    Falhas de CoInitialize continuam não-fatais (em processo já inicializado
    como MTA o SQLite retorna RPC_E_CHANGED_MODE — nesse caso NÃO se chama
    CoUninitialize, senão desbalanceia a contagem de quem inicializou antes).
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        inicializado = False
        pythoncom = None
        try:
            import pythoncom as _pc
            pythoncom = _pc
            pythoncom.CoInitialize()
            inicializado = True
        except Exception as e:
            logging.getLogger(__name__).debug(f"CoInitialize não aplicado em {func.__name__}: {e}")
        try:
            return func(*args, **kwargs)
        finally:
            if inicializado and pythoncom is not None:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
    return wrapper


logger = logging.getLogger(__name__)


def aviso_planilha_nao_lida(callback_status, dt, fname, motivo, lista: list) -> str:
    """Planilha de reservas do Outlook que não pôde ser lida vira aviso (⚠).

    07/12/2026 (item 6 dos riscos): antes, falha ao salvar o anexo, ao ler a
    planilha ou planilha sem a linha de cabeçalho com EMPENHO sumiam em silêncio
    (`continue` / `except: pass`) — a importação dizia "concluída" sem aquele dia.
    """
    return _registrar_aviso(callback_status, lista, "Reservas pelo Outlook",
                            f"{dt} | {fname}: planilha não lida ({str(motivo)[:200]})")


def _registrar_aviso(callback_status, lista: list, onde: str, aviso: str) -> str:
    """O aviso vai para a lista, para o log e para a tela (⚠ no andamento)."""
    lista.append(aviso)
    logger.warning("%s: %s", onde, aviso)
    if callback_status:
        try:
            callback_status(f"⚠ {aviso}")
        except Exception:
            pass
    return aviso


def aviso_anexo_nao_lido(callback_status, quando, fname, motivo, lista: list) -> str:
    """Anexo da auditoria que não pôde ser salvo ou lido vira aviso (⚠).

    07/12/2026 (Fase 2B): antes o erro sumia (`except Exception: pass`) — um PDF
    corrompido ou protegido não deixava rastro e o empenho dele não era procurado.
    """
    motivo = (str(motivo) or type(motivo).__name__)[:200]
    return _registrar_aviso(callback_status, lista, "Auditoria",
                            f"{quando} | {fname}: anexo não lido ({motivo})")


def procurar_ne_nos_anexos(anexos, temp_dir, ler, achar, callback_status, quando, avisos):
    """Procura o empenho nos anexos .pdf/.docx (até 2 MB) de um e-mail da auditoria.

    Devolve (empenho, origem) do primeiro anexo em que `achar` encontra, ou
    (None, None). Anexo que não salva ou não lê vira aviso ⚠ (tela + log) e a
    leitura segue nos demais. Saiu de dentro de `realizar_auditoria` em
    07/12/2026 (Fase 2B) para ter teste sem Outlook.
    """
    for att in anexos:
        if not att.FileName.lower().endswith(('.pdf', '.docx')) or att.Size > 2000000:
            continue
        fpath = os.path.join(temp_dir, att.FileName)
        try:
            att.SaveAsFile(fpath)
            cand = achar(ler(fpath))
            if cand:
                return cand, f"Anexo ({att.FileName})"
        except Exception as e:
            aviso_anexo_nao_lido(callback_status, quando, att.FileName, e, avisos)
        finally:
            if os.path.exists(fpath):
                os.remove(fpath)
    return None, None


class OutlookService:
    """Servico de Outlook. Dependencias: db, contratos_service."""

    def __init__(self, db, contratos_service):
        self.db = db
        self._contratos = contratos_service

    def encontrar_coluna(self, df, pistas):
        return utils.encontrar_coluna(df, pistas)

    def gerar_chaves_comparacao(self, valor):
        return utils.gerar_chaves_comparacao(valor)

    def buscar_padrao_ne(self, texto):
        return utils.buscar_padrao_ne(texto)

    def ler_conteudo_anexo(self, path):
        """Texto das 2 primeiras páginas do PDF ou dos 20 primeiros parágrafos do DOCX.

        CORRIGIDO em 07/12/2026 (Fase 2B): o erro de leitura (anexo corrompido,
        protegido por senha) era engolido e virava texto vazio — o anexo sumia
        sem rastro. Agora sobe; `procurar_ne_nos_anexos` o transforma em aviso ⚠
        e segue para o próximo anexo.
        """
        txt = ""
        if path.endswith('.pdf'):
            import pdfplumber
            with pdfplumber.open(path) as pdf:
                max_pages = min(len(pdf.pages), 2)
                for i in range(max_pages):
                    t = pdf.pages[i].extract_text()
                    if t: txt += t + "\n"
        elif path.endswith('.docx'):
            from docx import Document
            doc = Document(path)
            txt = "\n".join([p.text for p in doc.paragraphs[:20]])
        return txt

    @com_apartment
    def realizar_auditoria(self, callback_status, data_limite_input, df_sistema_atual=None):
        CAMINHOS["TEMP"].mkdir(parents=True, exist_ok=True)
        temp_dir = str(CAMINHOS["TEMP"])
        empenhos_no_sistema_strict = set()
        empenhos_no_sistema_loose = set()
        # Para cada chave "loose" (número sem ano confiável), guarda em quais
        # UFs ela aparece no sistema. Usado só quando o e-mail TAMBÉM não tem
        # ano — nesse caso o número sozinho não é garantia de nada (dois
        # estados/clientes bem podem emitir NE com o mesmo número final), então
        # exigimos que a UF do remetente do e-mail bata com a UF do sistema
        # antes de considerar "já cadastrado". Ver `_inferir_uf_dominio`.
        empenhos_no_sistema_loose_ufs = {}

        def _reg_loose_uf(chave, ufs):
            if not chave or not ufs:
                return
            alvo = empenhos_no_sistema_loose_ufs.setdefault(chave, set())
            for uf in ufs:
                uf = str(uf or "").strip().upper()
                if uf and uf not in ("NAN", "NONE"):
                    alvo.add(uf)

        _UFS_BR_VALIDAS = {
            "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT",
            "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO",
            "RR", "SC", "SP", "SE", "TO",
        }

        def _inferir_uf_dominio(sender_email):
            """Chuta a UF a partir do domínio do remetente (ex.:
            'cofin@saude.ce.gov.br' -> 'CE'). Site de governo estadual no
            Brasil quase sempre segue o padrão <algo>.<uf>.gov.br — então um
            domínio terminando em ".xx.gov.br" com xx sendo uma sigla de UF
            válida é um sinal bem confiável. E-mails genéricos (gmail.com,
            domínios federais tipo hubrasil.gov.br, etc.) não batem no padrão
            e retornam None — nesse caso a auditoria cai de volta na
            comparação global por número, como antes."""
            if not sender_email:
                return None
            m = re.search(r'\.([a-z]{2})\.gov\.br$', str(sender_email).strip().lower())
            if m:
                uf = m.group(1).upper()
                if uf in _UFS_BR_VALIDAS:
                    return uf
            return None

        # Lê termos configuráveis da auditoria (config.json > defaults)
        _termos_busca = CONFIG.get("auditoria", {}).get("termos_busca",
                            ["NE", "EMPENHO", "NED", "AFM", "OF"])

        def _escape_term(t):
            return re.escape(t)

        def _normalizar_termos_no_texto(texto, termos):
            for t in termos:
                if len(t) == 2:
                    p = re.escape(t[0]) + r'\s*\.?\s*' + re.escape(t[1]) + r'\s*\.?\s*'
                    texto = re.sub(rf'\b{p}\b', t, texto)
                    texto = re.sub(p, t, texto)
            return texto

        def _buscar_padrao_ne_config(texto, termos):
            if not texto: return None
            texto = str(texto).upper()
            texto = texto.replace(" ", " ")
            texto = _normalizar_termos_no_texto(texto, termos)
            texto = re.sub(r'\s+', ' ', texto).strip()
            termos_sem_of = [t for t in termos if t.upper() != "OF"]
            if termos_sem_of:
                termos_or = "|".join(_escape_term(t) for t in termos_sem_of)
                for t in termos_sem_of:
                    m = re.search(rf'\b(20\d{{2}})\s*{_escape_term(t)}\s*0*(\d+)\b', texto)
                    if m: return f"{m.group(1)}{t}{m.group(2)}"
                m = re.search(rf'(?:{termos_or})\s*[:\-\.]?\s*0*(\d+)\s*[\/\-]\s*(20\d{{2}})\b', texto)
                if m: return f"NE {m.group(1)}/{m.group(2)}"
                if "NE" in [t.upper() for t in termos_sem_of]:
                    m = re.search(r'\bNE\b.*?\b(\d+)\s*/\s*(20\d{2})\b', texto)
                    if m: return f"NE {m.group(1)}/{m.group(2)}"
                m = re.search(rf'(?:{termos_or})\s*[:\-\.]?\s*(\d{{4,}})\b', texto)
                if m:
                    num = m.group(1)
                    if not num.startswith("20") or len(num) > 4: return f"NE {num}"
            if "OF" in [t.upper() for t in termos]:
                m = re.search(r'OF[\s\./]*(\d+(?:/\d{4})?)', texto)
                if m: return f"OF {m.group(1)}"
            return None

        def _gerar_chaves_comparacao_config(valor, termos):
            if pd.isna(valor): return set()
            s_raw = str(valor).upper().strip()
            if not s_raw: return set()
            keys = set()
            match_ano = re.search(r'(\d+)[/\-](\d{4})', s_raw)
            if match_ano:
                keys.add(f"{match_ano.group(2)}{int(match_ano.group(1))}")
            s_full = re.sub(r'[^0-9]', '', s_raw).lstrip('0')
            if s_full: keys.add(s_full)
            termos_sem_of = [t for t in termos if t.upper() != "OF"]
            if termos_sem_of:
                termos_or = "|".join(_escape_term(t) for t in termos_sem_of)
                match = re.search(rf'(?:20\d{{2}})?(?:{termos_or})?[\s\-\.]*0*(\d+)', s_raw)
                if match:
                    serial = match.group(1).lstrip('0')
                    if serial: keys.add(serial)
            return keys

        def extrair_chave_strict_e_serial(valor, termos=None):
            if termos is None:
                termos = _termos_busca
            if valor is None:
                return None, None
            s = str(valor).upper()
            s = s.replace("\u00A0", " ")
            s = _normalizar_termos_no_texto(s, termos)
            s = re.sub(r'\s+', ' ', s).strip()

            # Gold pattern para cada termo (exceto OF)
            for t in termos:
                if t.upper() == "OF":
                    continue
                m = re.search(rf'\b(20\d{{2}})\s*{_escape_term(t)}\s*0*(\d+)\b', s)
                if m:
                    serial = str(int(m.group(2)))
                    return f"{m.group(1)}{serial}", serial

            # Combined: "EMPENHO: 12345/2025"
            termos_sem_of = [t for t in termos if t.upper() != "OF"]
            if termos_sem_of:
                termos_or = "|".join(_escape_term(t) for t in termos_sem_of)
                m = re.search(rf'(?:{termos_or})\s*[:\-\.]?\s*0*(\d+)\s*[\/\-]\s*(20\d{{2}})\b', s)
                if m:
                    serial = str(int(m.group(1)))
                    return f"{m.group(2)}{serial}", serial

            # Gen\u00E9rico: "12345/2025"
            m = re.search(r'\b0*(\d+)\s*[\/\-]\s*(20\d{2})\b', s)
            if m:
                serial = str(int(m.group(1)))
                return f"{m.group(2)}{serial}", serial

            return None, None
        
        if df_sistema_atual is not None and not df_sistema_atual.empty:
            df_base = df_sistema_atual.copy()
            fonte = "Tela"
        else:
            df_base = self._contratos.carregar_base("reserva")
            fonte = "Arquivo"
        
        col_emp = utils.encontrar_coluna(df_base, ["EMPENHO", "C - EMPENHO"])

        if col_emp:
            col_uf_contrato = utils.encontrar_coluna(df_base, ["UF CONTRATO"])
            col_uf_fat = utils.encontrar_coluna(df_base, ["UF FATURAMENTO"])
            cols_uf = [c for c in (col_uf_contrato, col_uf_fat) if c]

            tmp_base = df_base[[col_emp] + cols_uf].copy()
            tmp_base[col_emp] = tmp_base[col_emp].astype(str).str.strip()
            for val, grupo in tmp_base.groupby(col_emp):
                ufs_val = set()
                for c in cols_uf:
                    ufs_val.update(grupo[c].dropna().astype(str).str.strip().unique())
                strict_key, serial = extrair_chave_strict_e_serial(val)
                if strict_key:
                    empenhos_no_sistema_strict.add(strict_key)
                    # O serial isolado (sem ano) também entra no "loose": é o
                    # que permite casar um e-mail cujo assunto veio sem ano
                    # (ex.: "NE 019605") com um empenho do sistema que tem
                    # ano completo (ex.: "2026NE019605 OC 60874/2026"). A
                    # comparação por ano+série exata continua acontecendo lá
                    # na hora de checar — ver comentário perto de "ja_existe".
                    if serial:
                        empenhos_no_sistema_loose.add(serial)
                        _reg_loose_uf(serial, ufs_val)
                else:
                    variacoes = _gerar_chaves_comparacao_config(val, _termos_busca)
                    empenhos_no_sistema_loose.update(variacoes)
                    for chave in variacoes:
                        _reg_loose_uf(chave, ufs_val)
        else:
            return f"Erro: Coluna EMPENHO não achada na {fonte}."

        # --- TAMBÉM BUSCA EMPENHOS DAS VENDAS ---
        try:
            df_vendas = self._contratos._vendas.carregar_vendas()
            if df_vendas is not None and not df_vendas.empty:
                col_emp_vendas = utils.encontrar_coluna(df_vendas, ["EMPENHO", "empenho"])
                col_uf_vendas = utils.encontrar_coluna(df_vendas, ["UF", "uf"])
                if col_emp_vendas:
                    cols_v = [col_emp_vendas] + ([col_uf_vendas] if col_uf_vendas else [])
                    tmp_v = df_vendas[cols_v].copy()
                    tmp_v[col_emp_vendas] = tmp_v[col_emp_vendas].astype(str).str.strip()
                    tmp_v = tmp_v[~tmp_v[col_emp_vendas].isin(["", "nan", "None"])]
                    qtd_vendas = len(tmp_v)
                    for val, grupo in tmp_v.groupby(col_emp_vendas):
                        ufs_val = set()
                        if col_uf_vendas:
                            ufs_val.update(grupo[col_uf_vendas].dropna().astype(str).str.strip().unique())
                        strict_key, serial = extrair_chave_strict_e_serial(val)
                        if strict_key:
                            empenhos_no_sistema_strict.add(strict_key)
                            if serial:
                                empenhos_no_sistema_loose.add(serial)
                                _reg_loose_uf(serial, ufs_val)
                        else:
                            variacoes = _gerar_chaves_comparacao_config(val, _termos_busca)
                            empenhos_no_sistema_loose.update(variacoes)
                            for chave in variacoes:
                                _reg_loose_uf(chave, ufs_val)
                    callback_status(f"Vendas: {qtd_vendas} empenho(s) adicionado(s) à base de comparação.")
        except Exception as e:
            callback_status(f"Aviso: não foi possível carregar empenhos das vendas: {e}")

        # `data_limite_input` (DD/MM/AAAA) é o que o usuário escolheu no campo
        # "Data limite" da tela de Auditoria — ou o que o router calculou a
        # partir de `auditoria.dias` quando nada foi escolhido. Antes, esse
        # parâmetro chegava até aqui e era simplesmente ignorado: a janela de
        # varredura era sempre recalculada a partir de `CONFIG` (carregado
        # uma única vez no import do processo), então nem escolher uma data
        # manual mais antiga na tela nem editar "Dias para Auditoria" em
        # Configurações tinha qualquer efeito sem reiniciar o servidor — a
        # auditoria varria menos e-mails do que o usuário pedia, silenciosamente.
        dt_inicio = None
        if data_limite_input:
            try:
                dt_inicio = datetime.strptime(str(data_limite_input).strip(), "%d/%m/%Y")
            except Exception:
                dt_inicio = None
        if dt_inicio is None:
            try:
                from config import get_config_auditoria
                dias_cfg = int(get_config_auditoria().get("dias", 15))
            except Exception:
                dias_cfg = 15
            dias_cfg = max(1, min(365, dias_cfg))
            dt_inicio = datetime.now() - timedelta(days=dias_cfg)
        try:
            dt_inicio_cmp = dt_inicio.replace(tzinfo=None)
        except Exception:
            dt_inicio_cmp = dt_inicio
            
        filtro_outlook = f"[ReceivedTime] >= '{dt_inicio.strftime('%m/%d/%Y %I:%M %p')}'"
        callback_status(f"Base: {len(empenhos_no_sistema_strict)} chaves (strict) + {len(empenhos_no_sistema_loose)} chaves (loose) entre reservas e vendas. Lendo e-mails desde {dt_inicio.strftime('%d/%m/%Y')}...")

        try:
            import win32com.client
            outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
            conta = None
            inbox_default = None
            inbox_source = "indefinido"
            try:
                for acc in outlook.Session.Accounts:
                    try:
                        smtp = str(getattr(acc, "SmtpAddress", "")).lower()
                    except Exception:
                        smtp = ""
                    if smtp and smtp == EMAIL_ALVO.lower():
                        try:
                            store = acc.DeliveryStore
                            inbox_default = store.GetDefaultFolder(6)
                            conta = store.GetRootFolder()
                            inbox_source = "accounts.smtp"
                        except Exception:
                            conta = None
                        break
            except Exception:
                pass

            if inbox_default is None:
                try:
                    rec = outlook.CreateRecipient(EMAIL_ALVO)
                    if rec is not None and rec.Resolve():
                        inbox_default = outlook.GetSharedDefaultFolder(rec, 6)
                        inbox_source = "shared_default_folder"
                        try:
                            conta = inbox_default.Parent
                        except Exception:
                            pass
                except Exception:
                    pass

            if inbox_default is None:
                try:
                    inbox_default = outlook.GetDefaultFolder(6)
                    inbox_source = "default_folder"
                except Exception:
                    inbox_default = None

            if conta is None:
                try:
                    conta = inbox_default.Parent if inbox_default is not None else outlook.GetDefaultFolder(6).Parent
                except Exception:
                    conta = outlook.GetDefaultFolder(6).Parent

            try:
                inbox_path = getattr(inbox_default, "FolderPath", "")
            except Exception:
                inbox_path = ""
            (logger.info if logger else logging.info)(f"AUDITORIA: Inbox source={inbox_source} | EMAIL_ALVO={EMAIL_ALVO} | InboxPath={inbox_path}")
            
            empenhos_faltantes = [] 
            faltantes_seen = set()
            anexos_nao_lidos = []
            audit_stats = {
                "pastas_total": 0,
                "pastas_ok": 0,
                "emails_total": 0,
                "emails_lidos": 0,
                "emails_classe_43": 0,
                "emails_no_periodo": 0,
                "emails_com_ne": 0,
                "emails_ne_faltante": 0,
                "emails_uf_inferida": 0,
            }

            def _coerce_dt(value):
                if value is None:
                    return None
                if isinstance(value, datetime):
                    try:
                        return value.replace(tzinfo=None) if getattr(value, "tzinfo", None) is not None else value
                    except Exception:
                        return value
                try:
                    return datetime(value.year, value.month, value.day, value.hour, value.minute, value.second)
                except Exception:
                    pass
                try:
                    s = str(value)
                    try:
                        d = datetime.fromisoformat(s.replace("Z", ""))
                        return d.replace(tzinfo=None) if getattr(d, "tzinfo", None) is not None else d
                    except Exception:
                        pass
                    for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"):
                        try:
                            return datetime.strptime(s, fmt)
                        except Exception:
                            continue
                except Exception:
                    pass
                return None

            pastas_seen = set()
            for nome_p in PASTAS_AUDITORIA:
                nome_norm = str(nome_p).strip().lower()
                pasta_key = "__inbox__" if nome_norm in ("caixa de entrada", "inbox") else nome_norm
                if pasta_key in pastas_seen:
                    continue
                pastas_seen.add(pasta_key)
                audit_stats["pastas_total"] += 1
                pasta = None
                if pasta_key == "__inbox__" and inbox_default is not None:
                    pasta = inbox_default
                else:
                    try:
                        pasta = conta.Folders(nome_p)
                    except Exception:
                        continue
                audit_stats["pastas_ok"] += 1

                raw_items = pasta.Items
                try:
                    raw_items.Sort("[ReceivedTime]", True)
                except Exception:
                    pass

                try:
                    newest_dt = _coerce_dt(raw_items.Item(1).ReceivedTime if raw_items.Count else None)
                    if newest_dt is not None and newest_dt < dt_inicio_cmp:
                        continue
                except Exception:
                    pass

                usando_restrict = True
                items = None
                total = 0

                try:
                    newest_dt = _coerce_dt(raw_items.Item(1).ReceivedTime if raw_items.Count else None)
                except Exception:
                    newest_dt = None
                has_recent = True if newest_dt is None else (newest_dt >= dt_inicio_cmp)

                filtros_tentar = [
                    filtro_outlook,
                    f"[ReceivedTime] >= '{dt_inicio.strftime('%m/%d/%Y %H:%M')}'",
                    f"[ReceivedTime] >= '{dt_inicio.strftime('%d/%m/%Y %H:%M')}'",
                    f"[ReceivedTime] >= '{dt_inicio.strftime('%d/%m/%Y %I:%M %p')}'",
                ]
                for filtro in filtros_tentar:
                    try:
                        cand = raw_items.Restrict(filtro)
                        cand_count = cand.Count
                        if cand_count and int(cand_count) > 0:
                            items = cand
                            total = int(cand_count)
                            usando_restrict = True
                            break
                    except Exception:
                        continue

                if items is None:
                    if raw_items.Count and has_recent:
                        items = raw_items
                        usando_restrict = False
                        try:
                            total = int(items.Count)
                        except Exception:
                            total = 0
                    else:
                        items = raw_items.Restrict(filtro_outlook)
                        total = 0

                items.Sort("[ReceivedTime]", True)
                try:
                    total = int(items.Count) if usando_restrict else total
                except Exception:
                    total = 0
                scanned_pasta = 0
                
                for idx in range(1, total + 1):
                    i = idx - 1
                    if i % 20 == 0:
                        if usando_restrict:
                            callback_status(f"Auditando {pasta.Name}: {i}/{total}...")
                        else:
                            callback_status(f"Auditando {pasta.Name}: {i}...")
                        gc.collect()

                    try:
                        item = items.Item(idx)
                    except Exception:
                        continue
                    scanned_pasta += 1

                    try:
                        rt = _coerce_dt(item.ReceivedTime)
                        if rt is not None and rt < dt_inicio_cmp:
                            break
                    except Exception:
                        pass

                    audit_stats["emails_lidos"] += 1
                    if item.Class != 43: 
                        continue
                    audit_stats["emails_classe_43"] += 1

                    try:
                        audit_stats["emails_no_periodo"] += 1

                        subj = str(item.Subject) if item.Subject is not None else ""
                        try: sender = item.Sender.GetExchangeUser().PrimarySmtpAddress if item.SenderEmailType=="EX" else item.SenderEmailAddress
                        except Exception: sender = "Desconhecido"
                        
                        subj_up = subj.upper()
                        sender_low = str(sender).lower()
                        skip_subject = any(x in subj_up for x in ASSUNTOS_IGNORAR)
                        skip_domain = any(d in sender_low for d in DOMINIOS_BLOQUEIO)

                        if skip_domain:
                            continue
                        
                        ne_encontrada = _buscar_padrao_ne_config(subj, _termos_busca)
                        origem = "Assunto"
                        
                        if not ne_encontrada:
                            try:
                                body_preview = str(item.Body)[:3000]
                                cand = _buscar_padrao_ne_config(body_preview, _termos_busca)
                                if cand:
                                    ne_encontrada = cand
                                    origem = "Corpo do E-mail"
                            except Exception: pass

                        if not ne_encontrada and skip_subject:
                            continue

                        if not ne_encontrada and item.Attachments.Count > 0:
                            try:
                                quando = f"{item.ReceivedTime.strftime('%d/%m/%Y')} | {subj[:80]}"
                            except Exception:
                                quando = subj[:80]
                            cand, origem_anexo = procurar_ne_nos_anexos(
                                item.Attachments, temp_dir, self.ler_conteudo_anexo,
                                lambda txt: _buscar_padrao_ne_config(txt, _termos_busca),
                                callback_status, quando, anexos_nao_lidos)
                            if cand:
                                ne_encontrada, origem = cand, origem_anexo

                        if ne_encontrada:
                            audit_stats["emails_com_ne"] += 1
                            strict_key, serial = extrair_chave_strict_e_serial(ne_encontrada)
                            if strict_key:
                                # O e-mail trouxe ano+série com confiança (ex.:
                                # "2026NE002773") — só considera "já existe" se
                                # o sistema tiver EXATAMENTE esse ano+série.
                                # NÃO cai para comparação só pelo serial: dois
                                # empenhos de anos diferentes podem ter o mesmo
                                # número final por coincidência (numeração de
                                # NE costuma reiniciar por ano/UASG), e usar só
                                # o serial mascarava um empenho novo atrás de
                                # um antigo com o mesmo final (ex.: 2023NE2773
                                # x 2026NE002773 — bug real, cliente diferente,
                                # ano diferente, mesmo final "2773").
                                ja_existe = strict_key in empenhos_no_sistema_strict
                            else:
                                # E-mail sem ano reconhecível (ex.: assunto só
                                # "NE 019605") — não tem como exigir ano igual,
                                # então cai pra comparação solta por número.
                                # Mas número sozinho não é garantia: UFs/clientes
                                # diferentes podem emitir NE com o mesmo final.
                                # Se dá pra inferir a UF do remetente (domínios
                                # de governo estadual seguem o padrão
                                # algo.UF.gov.br), exige que a UF do sistema
                                # bata também — só nesse caso "já existe" fica
                                # confiável. Sem UF inferível (gmail.com etc.),
                                # cai pro comportamento antigo (só o número).
                                chaves_encontradas = _gerar_chaves_comparacao_config(ne_encontrada, _termos_busca)
                                uf_email = _inferir_uf_dominio(sender_low)
                                if uf_email:
                                    audit_stats["emails_uf_inferida"] += 1
                                    ja_existe = any(
                                        k in empenhos_no_sistema_loose
                                        and uf_email in empenhos_no_sistema_loose_ufs.get(k, set())
                                        for k in chaves_encontradas
                                    )
                                else:
                                    ja_existe = any(k in empenhos_no_sistema_loose for k in chaves_encontradas)

                            if not ja_existe:
                                if strict_key:
                                    chave_dedupe = strict_key
                                else:
                                    chaves_tmp = _gerar_chaves_comparacao_config(ne_encontrada, _termos_busca)
                                    chave_dedupe = sorted(chaves_tmp)[0] if chaves_tmp else str(ne_encontrada).upper().strip()

                                dedupe_key = (chave_dedupe, origem)
                                if dedupe_key in faltantes_seen:
                                    continue
                                faltantes_seen.add(dedupe_key)

                                audit_stats["emails_ne_faltante"] += 1
                                empenhos_faltantes.append({
                                    "DATA": item.ReceivedTime.strftime("%d/%m/%Y"),
                                    "REMETENTE": sender,
                                    "EMPENHO ACHADO": ne_encontrada,
                                    "ASSUNTO": subj,
                                    "ORIGEM": origem,
                                    "OUTLOOK_ENTRYID": getattr(item, "EntryID", ""),
                                    "OUTLOOK_STOREID": getattr(getattr(item, "Parent", None), "StoreID", ""),
                                    "OUTLOOK_FOLDER": getattr(getattr(item, "Parent", None), "FolderPath", ""),
                                })
                    except Exception: continue

                if usando_restrict:
                    audit_stats["emails_total"] += int(total) if total is not None else 0
                else:
                    audit_stats["emails_total"] += int(scanned_pasta)

            (logger.info if logger else logging.info)(
                "AUDITORIA: "
                + f"pastas={audit_stats['pastas_ok']}/{audit_stats['pastas_total']} | "
                + f"emails_total={audit_stats['emails_total']} | "
                + f"lidos={audit_stats['emails_lidos']} | "
                + f"class43={audit_stats['emails_classe_43']} | "
                + f"no_periodo={audit_stats['emails_no_periodo']} | "
                + f"com_ne={audit_stats['emails_com_ne']} | "
                + f"uf_inferida={audit_stats['emails_uf_inferida']} | "
                + f"faltantes={audit_stats['emails_ne_faltante']} | "
                + f"anexos_nao_lidos={len(anexos_nao_lidos)}"
            )
            if anexos_nao_lidos:
                callback_status(f"⚠ {len(anexos_nao_lidos)} anexo(s) não lido(s): o empenho "
                                "desses anexos não foi procurado (lista acima).")

            if not empenhos_faltantes: return pd.DataFrame()
            return pd.DataFrame(empenhos_faltantes)
        except Exception as e: return f"Erro Auditoria: {str(e)}"

    @com_apartment
    def compor_email_cobranca(self, assunto: str, corpo: str, email_destino: str = "") -> tuple:
        """
        Abre um novo rascunho de email no Outlook com o template de cobrança já preenchido.
        O usuário só precisa adicionar o destinatário (se não for informado) e enviar.
        """
        try:
            import win32com.client
            outlook = win32com.client.Dispatch("Outlook.Application")
        except Exception as e:
            return False, f"Não foi possível conectar ao Outlook: {e}"

        try:
            mail = outlook.CreateItem(0)  # 0 = olMailItem
            mail.Subject = assunto
            mail.Body = corpo
            if email_destino:
                mail.To = email_destino
        except Exception as e:
            return False, f"Erro ao criar item de email: {e}"

        # Lê email_cobranca DIRETO do config.json (evita cache do módulo)
        _email_cobr = ""
        try:
            import json as _json
            import pathlib as _pl
            _cfg_path = _pl.Path(__file__).resolve().parents[1] / "config.json"
            _cfg_json = _json.loads(_cfg_path.read_text(encoding="utf-8"))
            _email_cobr = (_cfg_json.get("email", {}).get("email_cobranca") or "").strip().lower()
        except Exception as _ex:
            logger.warning(f"Não leu config.json: {_ex}")
        if not _email_cobr:
            _email_cobr = EMAIL_COBRANCA.strip().lower()

        logger.info(f"email_cobranca alvo: '{_email_cobr}'")

        conta_definida = False
        if _email_cobr:
            # Percorre todas as contas e loga TUDO para diagnóstico
            try:
                for account in outlook.Session.Accounts:
                    info = {}
                    for attr in ("SmtpAddress", "DisplayName", "UserName", "AccountType"):
                        try:
                            info[attr] = str(getattr(account, attr, "") or "")
                        except Exception:
                            info[attr] = "ERR"
                    try:
                        eu = account.CurrentUser.AddressEntry.GetExchangeUser()
                        info["PrimarySmtpAddress"] = eu.PrimarySmtpAddress if eu else ""
                    except Exception:
                        info["PrimarySmtpAddress"] = ""
                    try:
                        info["DeliveryStore"] = str(account.DeliveryStore.DisplayName or "")
                    except Exception:
                        info["DeliveryStore"] = ""
                    logger.info(f"ACCOUNT: {info}")

                    candidatos = {v.strip().lower() for v in info.values() if v and v not in ("ERR",)}
                    if _email_cobr in candidatos:
                        mail.SendUsingAccount = account
                        mail.Save()   # força o account antes do Display
                        conta_definida = True
                        logger.info(f"Conta definida via SendUsingAccount: {info}")
                        break
            except Exception as ex:
                logger.warning(f"Erro ao percorrer contas: {ex}")

            # Fallback: cria o item via Drafts do Store correto
            if not conta_definida:
                try:
                    for store in outlook.Session.Stores:
                        sn = str(store.DisplayName or "").strip().lower()
                        logger.info(f"STORE: '{sn}'")
                        if _email_cobr in sn or sn == _email_cobr:
                            drafts = store.GetDefaultFolder(16)
                            mail2 = drafts.Items.Add()
                            mail2.Subject = assunto
                            mail2.Body = corpo
                            if email_destino:
                                mail2.To = email_destino
                            mail2.Display(False)
                            logger.info(f"Email criado via Store Drafts: '{sn}'")
                            return True, "Rascunho de cobrança aberto no Outlook."
                except Exception as ex:
                    logger.warning(f"Fallback Store falhou: {ex}")

                logger.warning(f"Conta '{_email_cobr}' não encontrada — usando padrão do Outlook.")

        # Abre o rascunho
        try:
            mail.Display(False)
        except Exception as e:
            err_str = str(e)
            if "caixa de diálogo" in err_str.lower() or "-2147467259" in err_str:
                return False, "O Outlook tem uma janela aberta. Feche-a e tente novamente."
            return False, f"Erro ao exibir rascunho: {e}"

        return True, "Rascunho de cobrança aberto no Outlook."

    @com_apartment
    def buscar_titulos_csv_outlook(self, callback_status=None, data_limite=None) -> tuple:
        """
        Busca o email mais recente com 'titulos_vencidos.csv' na pasta
        'Job Diário' da conta EMAIL_ALVO.

        - data_limite (datetime): se informado, só considera emails mais recentes
          (importação incremental). Se None, busca qualquer email.

        Retorna (caminho_temp: str, dt_email: datetime, None) em sucesso,
                (None, None, mensagem_erro: str) em falha.
        """
        def _cb(msg):
            logger.info(msg)
            if callback_status:
                try:
                    callback_status(msg)
                except Exception:
                    pass

        NOME_ARQUIVO  = "titulos_vencidos.csv"
        PASTA_ALVO    = "Job Diário"

        _cb("Conectando ao Outlook...")
        try:
            import win32com.client
            outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
        except Exception as e:
            return None, None, f"Não foi possível conectar ao Outlook: {e}"

        # 1. Localiza a conta EMAIL_ALVO (Configurações → Email Alvo)
        if not EMAIL_ALVO.strip():
            return None, None, SEM_CONTA_OUTLOOK
        _cb(f"Localizando conta {EMAIL_ALVO}...")
        conta = None
        for f in outlook.Folders:
            # Match exato para evitar pegar "Arquivo Morto Online - luiz.diniz@..."
            if str(f.Name).lower() == EMAIL_ALVO.lower():
                conta = f
                break
        if conta is None:
            # Fallback: endswith (ex: "Arquivo Morto Online - email@...")
            for f in outlook.Folders:
                if str(f.Name).lower().endswith(EMAIL_ALVO.lower()):
                    conta = f
                    break
        if conta is None:
            return None, None, f"Conta não encontrada no Outlook: {EMAIL_ALVO}"

        # 2. Localiza a pasta "Job Diário"
        _cb(f"Localizando pasta '{PASTA_ALVO}'...")
        pasta_job = None
        for sub in conta.Folders:
            if sub.Name.strip().lower() == PASTA_ALVO.strip().lower():
                pasta_job = sub
                break
        if pasta_job is None:
            for sub in conta.Folders:
                if "job" in sub.Name.lower() and "di" in sub.Name.lower():
                    pasta_job = sub
                    break
        if pasta_job is None:
            return None, None, (
                f"Pasta '{PASTA_ALVO}' não encontrada na conta {EMAIL_ALVO}.\n"
                "Verifique o nome da pasta no Outlook e tente novamente."
            )

        # 3. Filtra por data e HasAttachment para ser rápido
        mensagens = pasta_job.Items
        try:
            mensagens.Sort("[ReceivedTime]", True)  # mais recente primeiro
        except Exception:
            pass

        items_filtrados = None
        if data_limite:
            for fmt in (
                data_limite.strftime("%m/%d/%Y %I:%M %p"),
                data_limite.strftime("%m/%d/%Y %H:%M"),
            ):
                try:
                    filtro = f"[ReceivedTime] >= '{fmt}' AND [HasAttachment] = true"
                    cand = mensagens.Restrict(filtro)
                    if int(cand.Count) >= 0:
                        cand.Sort("[ReceivedTime]", True)
                        items_filtrados = cand
                        break
                except Exception:
                    continue

        if items_filtrados is None:
            items_filtrados = mensagens

        total_emails = 0
        try:
            total_emails = int(items_filtrados.Count)
        except Exception:
            pass

        if data_limite:
            _cb(f"Pasta '{PASTA_ALVO}': {total_emails} email(s) desde {data_limite.strftime('%d/%m/%Y')}...")
        else:
            _cb(f"Pasta '{PASTA_ALVO}': {total_emails} email(s) disponíveis (cache local do Outlook)...")

        # 4. Percorre emails buscando o MAIS RECENTE com o anexo certo
        # Obs: o Outlook em modo cache só expõe os emails sincronizados localmente.
        # Para títulos, basta o email mais recente — que sempre estará no cache.
        melhor_msg = None
        melhor_att = None
        melhor_dt  = None

        def _iter(col):
            try:
                it = col.GetFirst()
                while it:
                    yield it
                    it = col.GetNext()
            except Exception:
                try:
                    cnt = int(col.Count)
                    for i in range(1, cnt + 1):
                        try:
                            yield col.Item(i)
                        except Exception:
                            pass
                except Exception:
                    pass

        visto = 0
        for msg in _iter(items_filtrados):
            try:
                visto += 1
                if visto % 10 == 0:
                    _cb(f"Verificando email {visto}/{total_emails or '?'}...")
                if getattr(msg, "Class", None) != 43:
                    continue
                att_count = 0
                try:
                    att_count = int(msg.Attachments.Count)
                except Exception:
                    pass
                if not att_count:
                    continue
                for ai in range(1, att_count + 1):
                    try:
                        att = msg.Attachments.Item(ai)
                        if str(att.FileName).strip().lower() == NOME_ARQUIVO.lower():
                            rt = getattr(msg, "ReceivedTime", None)
                            if rt and (melhor_dt is None or rt > melhor_dt):
                                melhor_dt  = rt
                                melhor_msg = msg
                                melhor_att = att
                    except Exception:
                        continue
            except Exception:
                continue

        if melhor_att is None:
            if data_limite:
                detalhe = f"desde {data_limite.strftime('%d/%m/%Y')}"
            else:
                detalhe = "em toda a pasta"
            return None, None, (
                f"Nenhum email com '{NOME_ARQUIVO}' encontrado na pasta '{PASTA_ALVO}' {detalhe}.\n"
                "Use 'Importar CSV' para selecionar o arquivo manualmente."
            )

        # Valida que o email encontrado respeita a data_limite
        # (o fallback da iteração pode ter achado um email antigo se o Restrict falhou)
        if data_limite is not None and melhor_dt is not None:
            try:
                rt_cmp = melhor_dt.replace(tzinfo=None) if getattr(melhor_dt, "tzinfo", None) else melhor_dt
                dl_cmp = data_limite.replace(tzinfo=None) if getattr(data_limite, "tzinfo", None) else data_limite
                if rt_cmp < dl_cmp:
                    return None, None, (
                        f"Nenhum email com '{NOME_ARQUIVO}' encontrado após {data_limite.strftime('%d/%m/%Y')} "
                        f"na pasta '{PASTA_ALVO}'.\n"
                        f"Email mais recente disponível: {melhor_dt.strftime('%d/%m/%Y')} (anterior à Data Base).\n\n"
                        "Possíveis causas:\n"
                        "• A regra do Outlook ainda não moveu o email de hoje\n"
                        "• O Outlook não terminou de sincronizar\n"
                        "Aguarde alguns minutos e tente novamente."
                    )
            except Exception:
                pass

        # 5. Salva o anexo em temp
        try:
            dt_fmt = melhor_dt.strftime("%d/%m/%Y %H:%M") if melhor_dt else "data desconhecida"
            _cb(f"Arquivo encontrado (email de {dt_fmt}). Salvando...")
            CAMINHOS["TEMP"].mkdir(parents=True, exist_ok=True)
            caminho_temp = str(CAMINHOS["TEMP"] / NOME_ARQUIVO)
            melhor_att.SaveAsFile(caminho_temp)
            _cb("titulos_vencidos.csv salvo. Processando importação...")
            return caminho_temp, melhor_dt, None
        except Exception as e:
            return None, None, f"Erro ao salvar anexo: {e}"

    @com_apartment
    def buscar_todos_titulos_csv_outlook(self, callback_status=None, data_limite=None) -> tuple:
        """
        Coleta TODOS os emails com 'titulos_vencidos.csv' na pasta 'Job Diário'
        da conta EMAIL_ALVO a partir de data_limite, e retorna-os ordenados do
        mais antigo para o mais recente.

        Retorna (lista, None) onde lista = [(caminho_temp, dt_email), ...]
                ([], mensagem_erro) em caso de falha.
        """
        def _cb(msg):
            logger.info(msg)
            if callback_status:
                try:
                    callback_status(msg)
                except Exception:
                    pass

        NOME_ARQUIVO = "titulos_vencidos.csv"
        PASTA_ALVO   = "Job Diário"

        _cb("Conectando ao Outlook...")
        try:
            import win32com.client
            outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
        except Exception as e:
            return [], f"Não foi possível conectar ao Outlook: {e}"

        # Localiza conta (match exato primeiro, depois endswith)
        if not EMAIL_ALVO.strip():
            return [], SEM_CONTA_OUTLOOK
        conta = None
        for f in outlook.Folders:
            if str(f.Name).lower() == EMAIL_ALVO.lower():
                conta = f
                break
        if conta is None:
            for f in outlook.Folders:
                if str(f.Name).lower().endswith(EMAIL_ALVO.lower()):
                    conta = f
                    break
        if conta is None:
            return [], f"Conta não encontrada no Outlook: {EMAIL_ALVO}"

        # Localiza pasta Job Diário
        pasta_job = None
        for sub in conta.Folders:
            if sub.Name.strip().lower() == PASTA_ALVO.strip().lower():
                pasta_job = sub
                break
        if pasta_job is None:
            for sub in conta.Folders:
                if "job" in sub.Name.lower() and "di" in sub.Name.lower():
                    pasta_job = sub
                    break
        if pasta_job is None:
            return [], f"Pasta '{PASTA_ALVO}' não encontrada na conta {EMAIL_ALVO}."

        mensagens = pasta_job.Items
        try:
            mensagens.Sort("[ReceivedTime]", False)  # crescente — mais antigo primeiro
        except Exception:
            pass

        # Aplica filtro de data se disponível
        items_filtrados = mensagens
        if data_limite:
            for fmt in (
                data_limite.strftime("%m/%d/%Y %I:%M %p"),
                data_limite.strftime("%m/%d/%Y %H:%M"),
            ):
                try:
                    filtro = f"[ReceivedTime] >= '{fmt}' AND [HasAttachment] = true"
                    cand = mensagens.Restrict(filtro)
                    if int(cand.Count) >= 0:
                        cand.Sort("[ReceivedTime]", False)
                        items_filtrados = cand
                        break
                except Exception:
                    continue

        total_emails = 0
        try:
            total_emails = int(items_filtrados.Count)
        except Exception:
            pass

        _cb(f"Varrendo {total_emails} email(s) em '{PASTA_ALVO}'...")

        CAMINHOS["TEMP"].mkdir(parents=True, exist_ok=True)
        encontrados = []   # [(dt_python, caminho_temp)]
        visto = 0

        def _iter(col):
            try:
                it = col.GetFirst()
                while it:
                    yield it
                    it = col.GetNext()
            except Exception:
                try:
                    cnt = int(col.Count)
                    for i in range(1, cnt + 1):
                        try:
                            yield col.Item(i)
                        except Exception:
                            pass
                except Exception:
                    pass

        for msg in _iter(items_filtrados):
            try:
                visto += 1
                if visto % 20 == 0:
                    _cb(f"Varrendo... {visto}/{total_emails or '?'} ({len(encontrados)} com CSV)")
                if getattr(msg, "Class", None) != 43:
                    continue
                att_count = 0
                try:
                    att_count = int(msg.Attachments.Count)
                except Exception:
                    pass
                if not att_count:
                    continue
                for ai in range(1, att_count + 1):
                    try:
                        att = msg.Attachments.Item(ai)
                        if str(att.FileName).strip().lower() != NOME_ARQUIVO.lower():
                            continue
                        rt = getattr(msg, "ReceivedTime", None)
                        if rt is None:
                            break
                        # Converte para datetime Python
                        try:
                            dt_py = datetime(rt.year, rt.month, rt.day,
                                             rt.hour, rt.minute, rt.second)
                        except Exception:
                            break
                        # Verifica piso de data
                        if data_limite and dt_py < data_limite:
                            break
                        # Salva em temp com nome único por data
                        nome_temp = f"titulos_{dt_py.strftime('%Y%m%d_%H%M%S')}.csv"
                        caminho_temp = str(CAMINHOS["TEMP"] / nome_temp)
                        att.SaveAsFile(caminho_temp)
                        encontrados.append((dt_py, caminho_temp))
                        break
                    except Exception:
                        continue
            except Exception:
                continue

        if not encontrados:
            detalhe = f"desde {data_limite.strftime('%d/%m/%Y')}" if data_limite else "em toda a pasta"
            return [], (
                f"Nenhum email com '{NOME_ARQUIVO}' encontrado na pasta '{PASTA_ALVO}' {detalhe}.\n"
                "Verifique se o Outlook sincronizou os emails mais recentes."
            )

        # Garante ordem cronológica crescente (mais antigo → mais recente)
        encontrados.sort(key=lambda x: x[0])
        _cb(f"{len(encontrados)} arquivo(s) encontrado(s). Processando em ordem cronológica...")
        return [(cam, dt) for dt, cam in encontrados], None

    @com_apartment
    def abrir_email_outlook(self, entry_id, store_id=None):
        if not entry_id:
            return False, "E-mail não possui identificador do Outlook (EntryID)."
        try:
            import win32com.client
            ns = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
            try:
                if store_id:
                    item = ns.GetItemFromID(entry_id, store_id)
                else:
                    item = ns.GetItemFromID(entry_id)
            except Exception as e:
                return False, f"Não foi possível localizar o e-mail no Outlook: {e}"

            try:
                item.Display()
                return True, "E-mail aberto no Outlook."
            except Exception as e:
                return False, f"Falha ao abrir o e-mail no Outlook: {e}"
        except Exception as e:
            return False, f"Erro ao conectar no Outlook: {e}"


    @com_apartment
    def processar_outlook(self, callback_status, data_limite_str, substituir=False):
        warnings.simplefilter(action='ignore')
        CAMINHOS["TEMP"].mkdir(parents=True, exist_ok=True)
        if substituir: df_mestre = pd.DataFrame()
        else: df_mestre = self._contratos.carregar_base("reserva")
            
        try:
            dt_obj = datetime.strptime(data_limite_str, "%d/%m/%Y")
            dt_obj = datetime(dt_obj.year, dt_obj.month, dt_obj.day)
        except (ValueError, TypeError):
            return "Data inválida! Use DD/MM/AAAA"

        if not substituir and df_mestre is not None and not df_mestre.empty and "DATA_REF_OUTLOOK" in df_mestre.columns:
            try:
                last_dt = pd.to_datetime(df_mestre["DATA_REF_OUTLOOK"], errors="coerce", format="%Y-%m-%d").max()
                if pd.notna(last_dt):
                    last_dt_py = last_dt.to_pydatetime() if hasattr(last_dt, "to_pydatetime") else last_dt
                    dt_sugerida = datetime(last_dt_py.year, last_dt_py.month, last_dt_py.day) - timedelta(days=2)
                    dt_obj = dt_sugerida
            except Exception:
                pass
        
        try:
            hoje_dt = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            if dt_obj > hoje_dt:
                dt_obj = hoje_dt
        except Exception:
            pass

        data_corte = dt_obj.strftime("%Y-%m-%d")

        callback_status("Conectando Outlook...")
        try:
            import win32com.client
            outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
            if not EMAIL_ALVO.strip():
                return SEM_CONTA_OUTLOOK
            conta = next((f for f in outlook.Folders if f.Name.lower() == EMAIL_ALVO.lower()), None)
            if conta is None:
                conta = next((f for f in outlook.Folders if f.Name.lower().endswith(EMAIL_ALVO.lower())), None)
            if not conta: return f"E-mail não encontrado: {EMAIL_ALVO}"
            import unicodedata
            def _sem_acento(s):
                return "".join(c for c in unicodedata.normalize("NFD", str(s))
                               if unicodedata.category(c) != "Mn").lower().strip()
            pasta_alvo = None
            alvo_norm = _sem_acento(NOME_PASTA_OUTLOOK)
            try:
                pasta_alvo = conta.Folders[NOME_PASTA_OUTLOOK]
            except Exception:
                # busca tolerante a acentos/maiusculas (ex.: "Relatorios" x "Relatórios")
                for f in conta.Folders:
                    if alvo_norm in _sem_acento(f.Name):
                        pasta_alvo = f; break
            if not pasta_alvo:
                disponiveis = ", ".join(str(f.Name) for f in conta.Folders)
                return (f"Pasta não encontrada: {NOME_PASTA_OUTLOOK}.\n"
                        f"Pastas disponíveis na conta: {disponiveis}")

            mensagens = pasta_alvo.Items
            try:
                mensagens.Sort("[ReceivedTime]", True)
            except Exception:
                pass

            items = None
            try:
                filtros_tentar = [
                    f"[ReceivedTime] >= '{dt_obj.strftime('%m/%d/%Y %I:%M %p')}' AND [HasAttachment] = true",
                    f"[ReceivedTime] >= '{dt_obj.strftime('%m/%d/%Y %H:%M')}' AND [HasAttachment] = true",
                    f"[ReceivedTime] >= '{dt_obj.strftime('%d/%m/%Y %H:%M')}' AND [HasAttachment] = true",
                    f"[ReceivedTime] >= '{dt_obj.strftime('%d/%m/%Y %I:%M %p')}' AND [HasAttachment] = true",
                ]
                for filtro in filtros_tentar:
                    try:
                        cand = mensagens.Restrict(filtro)
                        cand.Sort("[ReceivedTime]", True)
                        c = int(cand.Count)
                        if c > 0:
                            items = cand
                            break
                    except Exception:
                        continue
            except Exception:
                items = None

            if items is None:
                items = mensagens
                try:
                    items.Sort("[ReceivedTime]", True)
                except Exception:
                    pass

            lista_dfs, count = [], 0
            nao_lidos = []  # 07/12/2026: planilhas que não deu para ler (viram ⚠)
            processed = 0
            newest_report_dt = None
            somente_mais_recente = False
            datas_processadas = set()  # 1 arquivo por data: e-mail mais novo vence

            def _iter_items(col):
                try:
                    it = col.GetFirst()
                    while it:
                        yield it
                        it = col.GetNext()
                except Exception:
                    try:
                        total = int(col.Count)
                    except Exception:
                        total = 0
                    for idx in range(1, total + 1):
                        try:
                            yield col.Item(idx)
                        except Exception:
                            continue

            for message in _iter_items(items):
                processed += 1
                if processed % 25 == 0:
                    callback_status(f"Lendo e-mails do Outlook... {processed}")
                    gc.collect()

                try:
                    if getattr(message, "Class", None) != 43:
                        continue
                except Exception:
                    pass

                try:
                    rt = getattr(message, "ReceivedTime", None)
                    if rt is None:
                        continue
                    rt_cmp = rt.replace(tzinfo=None) if getattr(rt, "tzinfo", None) is not None else rt
                    if rt_cmp < dt_obj:
                        break
                    try:
                        hoje_date = datetime.now().date()
                        rt_date = rt_cmp.date()
                        if rt_date > hoje_date:
                            rt_date = hoje_date
                        dt = rt_date.strftime("%Y-%m-%d")
                    except Exception:
                        dt = rt_cmp.strftime("%Y-%m-%d")
                except Exception:
                    continue

                if somente_mais_recente and newest_report_dt is not None and dt < newest_report_dt:
                    break

                try:
                    atts = message.Attachments
                    att_count = int(atts.Count)
                except Exception:
                    att_count = 0

                if att_count <= 0:
                    continue

                for aidx in range(1, att_count + 1):
                    try:
                        att = atts.Item(aidx)
                    except Exception:
                        continue

                    try:
                        fname = str(att.FileName or "")
                    except Exception:
                        fname = ""

                    if not fname:
                        continue
                    if TEXTO_ANEXO.lower() not in fname.lower():
                        continue
                    if not fname.lower().endswith(("xls", "xlsx")):
                        continue
                    if somente_mais_recente and newest_report_dt is not None and dt != newest_report_dt:
                        continue
                    if dt in datas_processadas:
                        # Ja importamos um arquivo (mais recente) para esta data: reenvio, ignora.
                        continue

                    callback_status(f"Lendo: {dt} | {fname}")
                    fpath = CAMINHOS["TEMP"] / fname
                    try:
                        att.SaveAsFile(str(fpath))
                    except Exception as e:
                        aviso_planilha_nao_lida(callback_status, dt, fname, f"anexo não salvo: {e}", nao_lidos)
                        continue

                    try:
                        try:
                            df_raw = pd.read_excel(fpath, sheet_name=NOME_ABA_ORIGEM, header=None, dtype=str)
                        except Exception:
                            # Fallback: procura em TODAS as abas por uma que contenha "EMPENHO"
                            df_raw = None
                            try:
                                xl = pd.ExcelFile(fpath)
                                for aba in xl.sheet_names:
                                    try:
                                        df_teste = pd.read_excel(fpath, sheet_name=aba, header=None, dtype=str, nrows=30)
                                        for i, row in df_teste.head(30).iterrows():
                                            if "EMPENHO" in [str(v).upper().strip() for v in row.values]:
                                                df_raw = pd.read_excel(fpath, sheet_name=aba, header=None, dtype=str)
                                                break
                                    except Exception:
                                        continue
                                    if df_raw is not None:
                                        break
                            except Exception:
                                pass
                            if df_raw is None:
                                df_raw = pd.read_excel(fpath, sheet_name=0, header=None, dtype=str)
                        idx = -1
                        for i, row in df_raw.head(30).iterrows():
                            vals = [str(v).upper().strip() for v in row.values]
                            if "EMPENHO" in vals:
                                idx = i
                                break
                        if idx != -1:
                            df_raw.columns = df_raw.iloc[idx]
                            df_t = df_raw.iloc[idx + 1 :].copy()
                            df_t.columns = df_t.columns.astype(str).str.upper().str.replace("\n", " ").str.strip()
                            if "EMPENHO" in df_t.columns:
                                df_t["DATA_REF_OUTLOOK"] = dt
                                df_t["RESERVA ATUAL"] = "SIM" if (pd.to_datetime(dt, errors='coerce') >= pd.Timestamp.now().normalize()) else "NÃO"
                                df_t = utils.limpar_dados_excel(df_t)
                                df_t = self._contratos.formatar_todas_colunas_data(df_t)
                                lista_dfs.append(df_t)
                                count += 1
                                datas_processadas.add(dt)
                                if somente_mais_recente and newest_report_dt is None:
                                    newest_report_dt = dt
                        else:
                            aviso_planilha_nao_lida(callback_status, dt, fname,
                                                    "sem a linha de cabeçalho com EMPENHO", nao_lidos)
                    except Exception as e:
                        aviso_planilha_nao_lida(callback_status, dt, fname, e, nao_lidos)
                    finally:
                        if fpath.exists():
                            try:
                                os.remove(fpath)
                            except Exception:
                                pass

            if nao_lidos:
                callback_status(f"⚠ {len(nao_lidos)} planilha(s) do Outlook não lida(s) — veja os avisos acima.")
            if not lista_dfs:
                if df_mestre is None or df_mestre.empty:
                    return pd.DataFrame()
                df_final = utils.recalcular_reservas(df_mestre)
            else:
                df_novo = pd.concat(lista_dfs, ignore_index=True)
                if substituir or df_mestre is None or df_mestre.empty:
                    df_final = utils.recalcular_reservas(df_novo)
                else:
                    # Reenvio do mesmo dia substitui a foto anterior daquela data
                    # (nao soma). Dentro da foto: duplicata = linha 100% igual em
                    # todas as colunas; mesmo empenho com item/qtd/status diferentes
                    # = linhas distintas, preservadas.
                    df_final = utils.integrar_lote_reservas(df_mestre, df_novo)

            # Salva apenas no banco (cache_reservas)
            self.db.salvar_dataframe(df_final, "cache_reservas")

            return df_final
        except Exception as e:
            return f"Erro no processamento Outlook: {e}"