"""
Interface de email para o sistema GESTÃO A VISTA.

DESKTOP (atual): OutlookAdapter usa win32com para ler e-mails locais do Outlook.
WEB (futuro):    GraphApiAdapter usara Microsoft Graph API — funciona em qualquer
                 plataforma (Linux, Docker, Azure) sem dependencia de Windows.

Como trocar na versao web:
    1. Implementar GraphApiAdapter herdando de EmailAdapterInterface
    2. Em outlook_service.py, substituir OutlookAdapter por GraphApiAdapter
    3. Configurar CLIENT_ID, CLIENT_SECRET, TENANT_ID no .env
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Iterator


class EmailMessage:
    """Representacao unificada de uma mensagem de e-mail."""

    def __init__(
        self,
        subject: str = "",
        sender: str = "",
        received_time=None,
        body: str = "",
        attachments: list | None = None,
        entry_id: str = "",
        store_id: str = "",
    ):
        self.subject = subject
        self.sender = sender
        self.received_time = received_time
        self.body = body
        self.attachments = attachments or []  # lista de (nome, bytes)
        self.entry_id = entry_id
        self.store_id = store_id


class EmailAdapterInterface(ABC):
    """Interface que desacopla o sistema de qualquer provedor de e-mail."""

    @abstractmethod
    def iter_messages(
        self,
        folders: list[str],
        since=None,
        subject_filter: str | None = None,
    ) -> Iterator[EmailMessage]:
        """Itera sobre mensagens nas pastas especificadas."""
        ...

    @abstractmethod
    def download_attachment(self, message: EmailMessage, attachment_name: str, dest_path: str) -> bool:
        """Baixa um anexo para dest_path. Retorna True se OK."""
        ...

    @abstractmethod
    def open_message(self, entry_id: str, store_id: str = "") -> bool:
        """Abre a mensagem no cliente de e-mail. Retorna True se OK."""
        ...


class OutlookAdapter(EmailAdapterInterface):
    """
    Implementacao para Outlook local via win32com (Windows only).
    Usado na versao desktop atual.
    """

    def __init__(self):
        self._app = None
        self._com_inicializado = False

    def _get_app(self):
        if self._app is None:
            try:
                import win32com.client
                import pythoncom
                pythoncom.CoInitialize()
                # Marca que ESTE adapter inicializou o apartment COM, para
                # poder soltá-lo em fechar(). Sem esse par, cada adapter criado
                # deixa o refcount do COM incrementado para sempre e o objeto
                # Outlook.Application nunca é liberado.
                self._com_inicializado = True
                self._app = win32com.client.Dispatch("Outlook.Application")
            except Exception as e:
                # Se o Dispatch falhou DEPOIS do CoInitialize, desfaz — senão
                # sobra um apartment inicializado sem ninguém para fechá-lo.
                self.fechar()
                raise RuntimeError(f"Nao foi possivel conectar ao Outlook: {e}") from e
        return self._app

    def fechar(self):
        """Solta o objeto Outlook e o apartment COM. Idempotente.

        Chamado por `__exit__` e por `__del__`. Se o adapter for usado num
        processo de longa duração (a API web), sem isso os handles COM
        acumulam a cada instância.
        """
        self._app = None
        if self._com_inicializado:
            self._com_inicializado = False
            try:
                import pythoncom
                pythoncom.CoUninitialize()
            except Exception:
                pass

    # Permite `with OutlookAdapter() as a:` — forma recomendada de uso.
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fechar()
        return False

    def __del__(self):
        # Rede de segurança para quem não usa `with`. Não substitui o
        # fechamento explícito: a hora do __del__ depende do GC.
        try:
            self.fechar()
        except Exception:
            pass

    def iter_messages(self, folders, since=None, subject_filter=None):
        import win32com.client
        app = self._get_app()
        namespace = app.GetNamespace("MAPI")
        inbox = namespace.GetDefaultFolder(6)  # 6 = olFolderInbox

        for folder_name in folders:
            try:
                folder = inbox.Parent.Folders[folder_name]
            except Exception:
                try:
                    folder = inbox
                except Exception:
                    continue

            items = folder.Items
            items.Sort("[ReceivedTime]", True)

            for item in items:
                try:
                    if since and item.ReceivedTime < since:
                        break
                    if subject_filter and subject_filter.upper() not in str(item.Subject).upper():
                        continue
                    attachments = []
                    for att in item.Attachments:
                        attachments.append((att.FileName, None))  # bytes carregados sob demanda
                    yield EmailMessage(
                        subject=str(item.Subject or ""),
                        sender=str(getattr(item, "SenderEmailAddress", "")),
                        received_time=item.ReceivedTime,
                        body=str(item.Body or ""),
                        attachments=attachments,
                        entry_id=str(item.EntryID),
                        store_id=str(item.Parent.Store.StoreID) if hasattr(item.Parent, "Store") else "",
                    )
                except Exception:
                    continue

    def download_attachment(self, message, attachment_name, dest_path):
        try:
            app = self._get_app()
            ns = app.GetNamespace("MAPI")
            item = ns.GetItemFromID(message.entry_id, message.store_id or None)
            for att in item.Attachments:
                if att.FileName == attachment_name:
                    att.SaveAsFile(dest_path)
                    return True
            return False
        except Exception:
            return False

    def open_message(self, entry_id, store_id=""):
        try:
            app = self._get_app()
            ns = app.GetNamespace("MAPI")
            item = ns.GetItemFromID(entry_id, store_id or None)
            item.Display(False)
            return True
        except Exception:
            return False


class GraphApiAdapter(EmailAdapterInterface):
    """
    Implementacao para Microsoft Graph API (versao web / cross-platform).
    Requer: pip install msal requests
    Variaveis de ambiente: GRAPH_CLIENT_ID, GRAPH_CLIENT_SECRET, GRAPH_TENANT_ID, GRAPH_USER_EMAIL
    """

    def __init__(self):
        self._token = None

    def _get_token(self):
        if self._token:
            return self._token
        import os
        try:
            import msal
        except ImportError:
            raise RuntimeError("msal nao instalado. Execute: pip install msal")
        client_id = os.environ["GRAPH_CLIENT_ID"]
        client_secret = os.environ["GRAPH_CLIENT_SECRET"]
        tenant_id = os.environ["GRAPH_TENANT_ID"]
        authority = f"https://login.microsoftonline.com/{tenant_id}"
        app = msal.ConfidentialClientApplication(client_id, client_secret, authority)
        result = app.acquire_token_for_client(["https://graph.microsoft.com/.default"])
        if "access_token" not in result:
            raise RuntimeError(f"Falha ao obter token Graph: {result.get('error_description')}")
        self._token = result["access_token"]
        return self._token

    def iter_messages(self, folders, since=None, subject_filter=None):
        # TODO: implementar com requests para https://graph.microsoft.com/v1.0/users/{user}/mailFolders
        raise NotImplementedError("GraphApiAdapter.iter_messages: implementar na versao web")

    def download_attachment(self, message, attachment_name, dest_path):
        raise NotImplementedError("GraphApiAdapter.download_attachment: implementar na versao web")

    def open_message(self, entry_id, store_id=""):
        raise NotImplementedError("GraphApiAdapter.open_message: nao aplicavel na versao web")
