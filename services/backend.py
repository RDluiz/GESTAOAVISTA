"""
Orquestrador principal do sistema GESTÃO A VISTA.
Cria e conecta os servicos especializados, expondo a mesma interface de antes
para que views/main_window.py nao precise de alteracoes.

Estrutura de dependencias:
  DatabaseManager
       |
   VendasService(db)
       |
   ContratosService(db, vendas)
       |
   OutlookService(db, contratos)
   RelatorioService(db, contratos)
       |
   BackendLogica  <-- orchestrador (este arquivo)
"""
import gc
import os
import logging
import sys

import pandas as pd

try:
    from database import DatabaseManager
except ModuleNotFoundError:
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from database import DatabaseManager

try:
    from parsers_service import DataParser
except ImportError:
    DataParser = None
try:
    from statistics_service import StatisticsEngine
except ImportError:
    StatisticsEngine = None
try:
    from logger_service import logger
except ImportError:
    logger = None

from config import (
    CONFIG, CAMINHOS, MAPA_CONSULTORES,
    EMAIL_ALVO, NOME_PASTA_OUTLOOK, TEXTO_ANEXO, NOME_ABA_ORIGEM,
    PASTAS_AUDITORIA, ASSUNTOS_IGNORAR, DOMINIOS_BLOQUEIO,
)
from . import utils

class BackendLogica:
    """
    Orquestrador de servicos. Cria servicos sob demanda (lazy initialization)
    para que a primeira requisicao seja mais rapida — só cria o que for usado.
    """

    def __init__(self):
        try:
            self.db = DatabaseManager()
        except Exception as e:
            (logger.error if logger else logging.error)(
                f"Falha ao conectar ao banco de dados: {e}"
            )
            raise RuntimeError(
                f"Nao foi possivel inicializar o banco de dados. "
                f"Verifique se o arquivo dados.db esta acessivel.\nDetalhe: {e}"
            ) from e

        self.parser = DataParser() if DataParser else None
        self.stats = StatisticsEngine() if StatisticsEngine else None

        # Servicos especializados — LAZY: só cria quando acessado
        self._vendas    = None
        self._contratos = None
        self._outlook   = None
        self._relatorio = None
        self._titulos   = None

    # ── Lazy properties ────────────────────────────────────────

    @property
    def vendas(self):
        if self._vendas is None:
            from .vendas_service import VendasService
            self._vendas = VendasService(self.db, self.parser, self.stats)
        return self._vendas

    @property
    def contratos(self):
        if self._contratos is None:
            self._vendas = self.vendas  # força criar antes (dependência)
            from .contratos_service import ContratosService
            self._contratos = ContratosService(self.db, self._vendas)
        return self._contratos

    @property
    def outlook(self):
        if self._outlook is None:
            self._contratos = self.contratos  # força criar antes (dependência)
            from .outlook_service import OutlookService
            self._outlook = OutlookService(self.db, self._contratos)
        return self._outlook

    @property
    def relatorio(self):
        if self._relatorio is None:
            self._contratos = self.contratos  # força criar antes (dependência)
            from .relatorio_service import RelatorioService
            self._relatorio = RelatorioService(self.db, self._contratos)
        return self._relatorio

    @property
    def titulos(self):
        if self._titulos is None:
            from .titulos_service import TitulosService
            self._titulos = TitulosService(self.db)
        return self._titulos

    # ------------------------------------------------------------------
    # DELEGADORES — matem a interface original de BackendLogica intacta
    # Qualquer chamada de main_window.py continua funcionando sem mudanca.
    # ------------------------------------------------------------------

    # ---- Vendas ----
    def carregar_vendas(self, filtros=None):
        return self.vendas.carregar_vendas(filtros)

    def obter_ultima_compra_por_contrato(self, df_contratos):
        return self.vendas.obter_ultima_compra_por_contrato(df_contratos)

    def calcular_cmm_mat_contratos(self, df_contratos, data_min=None, df_vendas=None):
        return self.vendas.calcular_cmm_mat_contratos(df_contratos, data_min=data_min, df_vendas=df_vendas)

    def buscar_vendas_por_termo(self, termo, contrato=None):
        return self.vendas.buscar_vendas_por_termo(termo, contrato)

    def importar_arquivos_vendas(self, callback_status=None, forcar_reimportar=False):
        return self.vendas.importar_arquivos_vendas(callback_status, forcar_reimportar)

    def salvar_ajuste_estoque(self, produto, laboratorio, cliente, quantidade):
        return self.vendas.salvar_ajuste_estoque(produto, laboratorio, cliente, quantidade)

    def carregar_ajustes_estoque(self):
        return self.vendas.carregar_ajustes_estoque()

    def salvar_pacientes_vendas(self, produto, laboratorio, cliente, uf, qtd_pacientes):
        return self.vendas.salvar_pacientes_vendas(produto, laboratorio, cliente, uf, qtd_pacientes)

    def carregar_pacientes_vendas(self):
        return self.vendas.carregar_pacientes_vendas()

    def filtrar_agrupar_vendas(self, df, df_full, mapa_consultores):
        return self.vendas.filtrar_agrupar_vendas(df, df_full, mapa_consultores)

    def gerar_relatorio_previsao_compras(self, df_prod, mes_ano, filtro_uf="", filtro_cliente="", filtro_lab="", df_vendas_raw=None):
        return self.vendas.gerar_relatorio_previsao_compras(df_prod, mes_ano, filtro_uf, filtro_cliente, filtro_lab, df_vendas_raw)

    def gerar_relatorio_crescimento(self, df, agrupamento="UF", ano_base=None, ano_comparacao=None, mes_limite_ytd=None):
        return self.vendas.gerar_relatorio_crescimento(df, agrupamento, ano_base, ano_comparacao, mes_limite_ytd)

    def gerar_dashboard_comparativo(self, *args, **kwargs):
        return self.vendas.gerar_dashboard_comparativo(*args, **kwargs)

    def exportar_dashboard_vendas_excel(self, dados, caminho):
        return self.vendas.exportar_dashboard_vendas_excel(dados, caminho)

    def exportar_dashboard_vendas_pdf(self, dados, caminho):
        return self.vendas.exportar_dashboard_vendas_pdf(dados, caminho)

    # ---- Contratos ----
    def importar_arquivo_contratos(self, callback_status=None):
        return self.contratos.importar_arquivo_contratos(callback_status)

    def carregar_painel_contratos(self):
        return self.contratos.carregar_painel_contratos()

    def gerar_relatorio_saldo_contrato_por_produto(self, df_contratos=None, filtro_uf="", filtro_lab=""):
        return self.contratos.gerar_relatorio_saldo_contrato_por_produto(df_contratos, filtro_uf, filtro_lab)

    def carregar_contratos(self, caminho):
        return self.contratos.carregar_contratos(caminho)

    def carregar_base(self, tipo="reserva"):
        return self.contratos.carregar_base(tipo)

    def apagar_banco_reserva(self):
        return self.contratos.apagar_banco_reserva()

    def calcular_resumo_financeiro(self, df):
        return self.contratos.calcular_resumo_financeiro(df)

    def formatar_todas_colunas_data(self, df, excluir_colunas=None):
        return self.contratos.formatar_todas_colunas_data(df, excluir_colunas)

    def _corrigir_cad_empenho_contextual(self, df):
        return self.contratos._corrigir_cad_empenho_contextual(df)

    # ---- Outlook / Auditoria ----
    def ler_conteudo_anexo(self, path):
        return self.outlook.ler_conteudo_anexo(path)

    def realizar_auditoria(self, callback_status, data_limite_input, df_sistema_atual=None):
        return self.outlook.realizar_auditoria(callback_status, data_limite_input, df_sistema_atual)

    def salvar_resultado_auditoria(self, df, data_auditoria=""):
        """Salva o resultado da auditoria no cache_auditoria como JSON."""
        import json
        from datetime import datetime
        if df is None or (hasattr(df, "empty") and df.empty):
            payload = {"data_auditoria": data_auditoria, "total": 0, "dados": []}
        else:
            payload = {
                "data_auditoria": data_auditoria,
                "total": len(df),
                "dados": df.to_dict(orient="records"),
            }
        payload["data_hora"] = datetime.now().strftime("%d/%m/%Y %H:%M")
        df_save = pd.DataFrame([{"json_payload": json.dumps(payload, ensure_ascii=False)}])
        return self.db.salvar_dataframe(df_save, "cache_auditoria")

    def carregar_resultado_auditoria(self):
        """Carrega o último resultado salvo da auditoria."""
        import json
        df = self.db.carregar_dataframe("cache_auditoria")
        if df.empty or "json_payload" not in df.columns:
            return {"total": 0, "dados": [], "data_auditoria": "", "data_hora": None}
        try:
            payload = json.loads(df.iloc[0]["json_payload"])
            return payload
        except Exception:
            return {"total": 0, "dados": [], "data_auditoria": "", "data_hora": None}

    def abrir_email_outlook(self, entry_id, store_id=None):
        return self.outlook.abrir_email_outlook(entry_id, store_id)

    def processar_outlook(self, callback_status, data_limite_str, substituir=False):
        return self.outlook.processar_outlook(callback_status, data_limite_str, substituir)

    # ---- Relatorio Final ----
    def processar_relatorio_final(self, df_res_override=None, df_con_override=None):
        return self.relatorio.processar_relatorio_final(df_res_override, df_con_override)

    # ---- Títulos em Aberto ----
    def importar_titulos_csv(self, caminho_csv: str, forcar: bool = False) -> dict:
        return self.titulos.importar_csv(caminho_csv, forcar=forcar)

    def carregar_titulos(self, status=None, cliente=None, nome=None, local=None):
        return self.titulos.carregar_titulos(status, cliente, nome, local)

    def resumo_titulos(self) -> dict:
        return self.titulos.resumo()

    def marcar_titulo_pago(self, ndoc: str) -> tuple:
        return self.titulos.marcar_pago_manual(ndoc)

    def preparar_email_cobranca(self, ndocs: list) -> dict:
        return self.titulos.preparar_email_cobranca(ndocs)

    def enviar_email_cobranca_outlook(self, ndocs: list, email_destino: str = "") -> tuple:
        """Abre rascunho de cobrança no Outlook com o template preenchido."""
        dados = self.titulos.preparar_email_cobranca(ndocs)
        if "erro" in dados:
            return False, dados["erro"]
        return self.outlook.compor_email_cobranca(
            assunto=dados["assunto"],
            corpo=dados["corpo"],
            email_destino=email_destino,
        )

    def carregar_inadimplencia(
        self,
        busca: str = None,
        ufs: list = None,
        consultor: str = None,
        cliente: str = None,
        mes_filtro: str = None,
        vencimento_filtro: str = None,
        tipo_filtro: str = None,
        tipo_exibicao: str = None,
        empenho_doc: str = None,
        data_dia: str = None,
        data_mes: str = None,
        data_ano: str = None,
        permitidas: list = None,
    ):
        return self.titulos.carregar_inadimplencia(
            busca=busca, ufs=ufs, consultor=consultor, cliente=cliente,
            mes_filtro=mes_filtro, vencimento_filtro=vencimento_filtro,
            tipo_filtro=tipo_filtro, tipo_exibicao=tipo_exibicao,
            empenho_doc=empenho_doc,
            data_dia=data_dia, data_mes=data_mes, data_ano=data_ano,
            permitidas=permitidas,
        )

    def listar_meses_inadimplencia(self) -> list:
        return self.titulos.listar_meses_inadimplencia()

    def listar_vencimentos_inadimplencia(self) -> list:
        return self.titulos.listar_vencimentos_inadimplencia()

    def listar_consultores_inadimplencia(self) -> list:
        return self.titulos.listar_consultores_inadimplencia()

    def carregar_painel_risco(
        self,
        busca: str = None,
        ufs: list = None,
        cliente: str = None,
        zona: str = None,
        permitidas: list = None,
    ):
        """Painel de risco 90 dias — contagem regressiva até o título virar
        perda, recalculada a partir do vencimento a cada consulta."""
        return self.titulos.carregar_painel_risco(
            busca=busca, ufs=ufs, cliente=cliente,
            zona=zona, permitidas=permitidas,
        )

    def preparar_email_cobranca_inad(self, rows: list) -> dict:
        return self.titulos.preparar_email_cobranca_inad(rows)

    def importar_inadimplencia(self, caminho: str) -> dict:
        """Importa planilha de inadimplência (substitui a base inteira),
        cruza com os títulos da base e marca PAGO/REABERTO os que saíram/
        voltaram da inadimplência."""
        return self.titulos.importar_inadimplencia(caminho)

    def carregar_observacao_inad(self, cod_sap: str, titulo: str) -> str:
        return self.titulos.carregar_observacao_inad(cod_sap, titulo)

    def salvar_observacao_inad(self, cod_sap: str, titulo: str, texto: str) -> dict:
        return self.titulos.salvar_observacao_inad(cod_sap, titulo, texto)

    def listar_todas_observacoes_inad(self, consultor: str = None, cliente: str = None) -> list:
        return self.titulos.listar_todas_observacoes_inad(consultor=consultor, cliente=cliente)

    def carregar_observacao_titulo(self, ndoc: str) -> str:
        return self.titulos.carregar_observacao_titulo(ndoc)

    def salvar_observacao_titulo(self, ndoc: str, texto: str) -> dict:
        return self.titulos.salvar_observacao_titulo(ndoc, texto)

    def listar_todas_observacoes_titulos(self, nome: str = None) -> list:
        return self.titulos.listar_todas_observacoes_titulos(nome=nome)

    def listar_ndocs_com_observacao(self) -> list:
        return self.titulos.listar_ndocs_com_observacao()

    def listar_chaves_com_observacao_inad(self) -> list:
        return self.titulos.listar_chaves_com_observacao_inad()

    def limpar_controle_titulos_outlook(self) -> tuple:
        """Remove a data de controle incremental para forçar reimportação completa."""
        return self.titulos.limpar_controle_outlook()

    def importar_titulos_outlook(self, callback_status=None, data_base_str: str = "") -> dict:
        """Busca titulos_vencidos.csv no Outlook e importa de forma incremental.

        data_base_str: piso absoluto de data (DD/MM/AAAA) — nunca busca emails
                       anteriores a esse piso, independentemente do modo incremental.
                       Se vazio, usa 90 dias antes de hoje.
        """
        from datetime import datetime, timedelta

        def _cb(msg):
            if callback_status:
                try:
                    callback_status(msg)
                except Exception:
                    pass

        # 1. Determina o piso absoluto (data_base)
        data_base = None
        if data_base_str:
            try:
                data_base = datetime.strptime(data_base_str.strip(), "%d/%m/%Y")
            except Exception:
                pass
        if data_base is None:
            data_base = datetime.now() - timedelta(days=90)

        # 2. Modo incremental: piso = max(data_base, ultima_importacao - 1 dia)
        META_KEY = "titulos_ultima_importacao_outlook"
        ultima_str = self.titulos.get_meta(META_KEY)
        data_limite = data_base  # começa no piso absoluto

        if ultima_str:
            try:
                dt = datetime.fromisoformat(ultima_str)
                data_incremental = dt - timedelta(days=1)
                # Usa o mais RECENTE entre o piso e o incremental
                if data_incremental > data_base:
                    data_limite = data_incremental
                _cb(f"Modo incremental: buscando emails desde {data_limite.strftime('%d/%m/%Y')}...")
            except Exception:
                _cb(f"Primeira importação — buscando desde {data_base.strftime('%d/%m/%Y')}...")
        else:
            _cb(f"Primeira importação — buscando desde {data_base.strftime('%d/%m/%Y')}...")

        lista_emails, erro = self.outlook.buscar_todos_titulos_csv_outlook(
            callback_status=callback_status,
            data_limite=data_limite,
        )

        if erro or not lista_emails:
            return {"erro": erro or "Nenhum email encontrado no período."}

        # Processa cada email em ordem cronológica (mais antigo → mais recente).
        # Cada rodada detecta títulos que sumiram desde a rodada anterior → PAGO.
        total_novos       = 0
        total_atualizados = 0
        total_reabertos   = 0
        total_pagos       = 0
        total_suspensas   = 0
        total_csv         = 0
        avisos            = []
        dt_mais_recente   = None
        import os as _os

        for i, (caminho, dt_email) in enumerate(lista_emails, 1):
            data_arq = dt_email.strftime("%Y-%m-%d") if dt_email else None
            data_br = dt_email.strftime('%d/%m/%Y') if dt_email else '?'
            _cb(f"Processando {i}/{len(lista_emails)}: {data_br}...")
            try:
                resultado = self.titulos.importar_csv(caminho, data_arquivo=data_arq)
            except Exception as e:
                resultado = {"erro": str(e)}
            finally:
                try:
                    _os.remove(caminho)
                except Exception:
                    pass

            if "erro" in resultado:
                # 07/12/2026 (item 6 dos riscos): o arquivo que não pôde ser
                # lido sumia em silêncio — o dia ficava sem baixa e ninguém
                # sabia. Agora vira aviso, na tela na hora e no resultado.
                aviso = f"{data_br}: arquivo não lido ({str(resultado['erro'])[:200]})"
                avisos.append(aviso)
                _cb(f"⚠ {aviso}")
                continue
            # 04/12/2026 (item 2 dos riscos): a trava da baixa explica em
            # `avisos` o que deixou de fazer (arquivo antigo ignorado, baixa
            # suspensa). Vai para a tela na hora e no resultado final.
            for aviso in resultado.get("avisos", []):
                aviso = f"{data_br}: {aviso}"
                avisos.append(aviso)
                _cb(f"⚠ {aviso}")
            if resultado.get("ignorado"):
                continue
            total_novos       += resultado.get("novos", 0)
            total_atualizados += resultado.get("atualizados", 0)
            total_reabertos   += resultado.get("reabertos", 0)
            total_pagos       += resultado.get("pagos", 0)
            total_suspensas   += resultado.get("baixas_suspensas", 0)
            total_csv          = resultado.get("total_csv", 0)
            dt_mais_recente    = dt_email

        if dt_mais_recente is None:
            return {"erro": " ".join(["Nenhum arquivo CSV processado com sucesso."] + avisos)}

        # Salva data do email mais recente para importação incremental futura
        try:
            self.titulos.set_meta(META_KEY, dt_mais_recente.isoformat())
        except Exception:
            pass

        # Re-aplica automaticamente o merge com a inadimplência já salva
        inad_vinculados = 0
        try:
            inad_res = self.titulos.reaplicar_merge_inadimplencia()
            inad_vinculados = inad_res.get("vinculados", 0)
        except Exception:
            pass

        return {
            "total_csv":          total_csv,
            "novos":              total_novos,
            "atualizados":        total_atualizados,
            "reabertos":          total_reabertos,
            "pagos":              total_pagos,
            "baixas_suspensas":   total_suspensas,
            "avisos":             avisos,
            "data":               dt_mais_recente.strftime("%Y-%m-%d"),
            "data_arquivo":       dt_mais_recente.strftime("%Y-%m-%d"),
            "emails_processados": len(lista_emails),
            "inad_vinculados":    inad_vinculados,
        }

    # ---- Utilitarios (backward compat) ----
    def to_float(self, v):
        return utils.to_float(v)

    def to_float_qtd(self, v):
        return utils.to_float_qtd(v)

    def formatar_data_iso(self, valor):
        return utils.formatar_data_iso(valor)

    def normalizar_nome_produto(self, s):
        return utils.normalizar_nome_produto(s)

    def limpar_dados_excel(self, df):
        return utils.limpar_dados_excel(df)

    def chave_agressiva_vectorized(self, series):
        return utils.chave_agressiva_vectorized(series)

    def chave_agressiva(self, valor):
        return utils.chave_agressiva(valor)

    def normalizar_uf(self, valor):
        return utils.normalizar_uf(valor)

    def formatar_data_robusta(self, valor):
        return utils.formatar_data_robusta(valor)

    def formatar_real(self, valor):
        return utils.formatar_real(valor)

    def detectar_separador(self, caminho):
        return utils.detectar_separador(caminho)

    def encontrar_coluna(self, df, pistas):
        return utils.encontrar_coluna(df, pistas)

    def gerar_chaves_comparacao(self, valor):
        return utils.gerar_chaves_comparacao(valor)

    def buscar_padrao_ne(self, texto):
        return utils.buscar_padrao_ne(texto)
