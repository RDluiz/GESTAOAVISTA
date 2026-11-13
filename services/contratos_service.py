"""
Servico de contratos - importacao, painel gerencial e relatorios de saldo.
"""
import logging
import re
import threading
import warnings
from datetime import datetime, timedelta
try:
    from tkinter import filedialog as _filedialog
except ImportError:
    _filedialog = None  # ambiente sem GUI (web/tests)

import pandas as pd

try:
    from database import DatabaseManager
except ModuleNotFoundError:
    import os, sys
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from database import DatabaseManager

from config import CAMINHOS, MAPA_CONSULTORES
from . import utils


def _reconstruir_seguro_desktop(db) -> None:
    """Cruzamento/preços/rateio após importar contratos, fora da UI.

    No desktop não existe `app.trava_rotina`; o equivalente para não concorrer
    com outra escrita no SQLite é o `_write_lock` do DatabaseManager — o mesmo
    lock usado por `inserir_contratos`. Falha só loga: a importação já
    commitou e o cruzamento fica desatualizado.
    """
    try:
        from services.dados_publicos import cruzamento, repositorio
        with db._write_lock:
            cruzamento.reconstruir(db)
            repositorio.reconstruir_precos(db)
            repositorio.recalcular_rateio(db)
            repositorio.recalcular_pago_calc(db)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception(
            "Cruzamento/rateio não reconstruído após importar contratos.")


class ContratosService:
    """Servico de contratos. Dependencias: db, vendas_service."""

    def __init__(self, db, vendas_service):
        self.db = db
        self._vendas = vendas_service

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

    def formatar_todas_colunas_data(self, df, excluir_colunas=None):
        """Normaliza colunas de data para DD/MM/YYYY (padrão brasileiro).
        Exclui DATA_REF_OUTLOOK para não quebrar a lógica de RESERVA ATUAL (maior_data)."""
        if df.empty:
            return df
        excluir = set((excluir_colunas or [])) | {"DATA_REF_OUTLOOK", "DATA_REF"}
        keywords = ["DATA", "DT", "EMISSAO", "EMISSÃO", "VALIDADE", "VIGENCIA", "VIGÊNCIA", "CADASTRO", "NASCIMENTO", "LANÇAMENTO", "LANCAMENTO"]
        for col in df.columns:
            if str(col).upper() in excluir:
                continue
            c_upper = str(col).upper()
            if any(k in c_upper for k in keywords):
                try:
                    df[col] = df[col].apply(utils.formatar_data_robusta)
                except Exception as e:
                    logger = logging.getLogger(__name__)
                    logger.warning(f"Falha ao formatar data na coluna '{col}': {e}")
        return df

    def formatar_real(self, valor):
        return utils.formatar_real(valor)

    def _corrigir_cad_empenho_contextual(self, df):
        """Corrige CAD EMPENHO e DATA PEDIDO quando invertidos (MM/DD vs DD/MM).
        Usa referência cruzada: CAD EMPENHO deve estar no mesmo mês que DATA PEDIDO (ou próximo)."""
        if df.empty:
            return df
        df = df.copy()
        
        # Otimização extrema: Pré-converte as colunas inteiras de forma vetorizada no início
        # para evitar 65.000 chamadas lentas de pd.to_datetime em loop de apply!
        dt_cache = {}
        for col in ["CAD EMPENHO", "DATA PEDIDO", "ULT DIA RESERVA - HISTÓRICO"]:
            if col in df.columns:
                dt_cache[col] = pd.to_datetime(df[col], errors="coerce", dayfirst=True)

        for col_alvo, col_ref in [("CAD EMPENHO", "DATA PEDIDO"), ("DATA PEDIDO", "CAD EMPENHO")]:
            if col_alvo not in df.columns or col_ref not in df.columns:
                continue
                
            dt_alvo_series = dt_cache[col_alvo]
            dt_ref_series = dt_cache[col_ref]
            
            def _corrigir(row, alvo=col_alvo, ref=col_ref):
                idx = row.name
                val = str(row.get(alvo, "")).strip()
                ref_val = str(row.get(ref, "")).strip()
                if not val or val == "nan":
                    return val
                m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", val)
                if not m:
                    return val
                a, b, ano = int(m.group(1)), int(m.group(2)), m.group(3)
                if a > 12 or b > 12:
                    return val
                
                # Usa os datetimes pré-calculados do cache indexado
                dt_val = dt_alvo_series.loc[idx]
                if pd.isna(dt_val):
                    return val
                
                # Cria o timestamp swapped hiper-rápido sem passar por pd.to_datetime lento
                try:
                    dt_swapped = pd.Timestamp(int(ano), a, b)
                except Exception:
                    dt_swapped = pd.NaT
                    
                hoje = pd.Timestamp(datetime.now().date())

                if not ref_val or ref_val == "nan":
                    if pd.notna(dt_swapped) and (dt_val > (hoje + pd.Timedelta(days=7))) and (dt_swapped <= (hoje + pd.Timedelta(days=7))):
                        return f"{b:02d}/{a:02d}/{ano}"
                    return val

                dt_ref = dt_ref_series.loc[idx]
                if pd.isna(dt_ref):
                    if pd.notna(dt_swapped) and (dt_val > (hoje + pd.Timedelta(days=7))) and (dt_swapped <= (hoje + pd.Timedelta(days=7))):
                        return f"{b:02d}/{a:02d}/{ano}"
                    return val

                if dt_val.month == dt_ref.month:
                    return val
                if pd.notna(dt_swapped) and dt_swapped.month == dt_ref.month:
                    return f"{b:02d}/{a:02d}/{ano}"

                if pd.notna(dt_swapped):
                    diff_val = abs((dt_val - dt_ref).days)
                    diff_swap = abs((dt_swapped - dt_ref).days)
                    if diff_swap < diff_val:
                        return f"{b:02d}/{a:02d}/{ano}"
                return val
                
            df[col_alvo] = df.apply(_corrigir, axis=1)

        # Atualiza o cache após as correções para o próximo filtro de data futura
        for col in ["CAD EMPENHO", "DATA PEDIDO"]:
            if col in df.columns:
                dt_cache[col] = pd.to_datetime(df[col], errors="coerce", dayfirst=True)

        hoje = pd.Timestamp(datetime.now().date())

        def _swap_if_future(row, col):
            idx = row.name
            s = str(row.get(col, "")).strip()
            if not s or s == "nan":
                return s
            m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
            if not m:
                return s
            a, b, ano = int(m.group(1)), int(m.group(2)), m.group(3)
            if a > 12 or b > 12:
                return s
            
            dt_val = dt_cache[col].loc[idx]
            if pd.isna(dt_val):
                return s
            try:
                dt_swapped = pd.Timestamp(int(ano), a, b)
            except Exception:
                dt_swapped = pd.NaT
                
            if pd.isna(dt_swapped):
                return s
            if (dt_val > (hoje + pd.Timedelta(days=7))) and (dt_swapped <= (hoje + pd.Timedelta(days=7))):
                return f"{b:02d}/{a:02d}/{ano}"
            return s

        for col in ["CAD EMPENHO", "DATA PEDIDO", "ULT DIA RESERVA - HISTÓRICO"]:
            if col in df.columns:
                try:
                    df[col] = df.apply(lambda r: _swap_if_future(r, col), axis=1)
                except Exception:
                    pass
        return df

    def calcular_resumo_financeiro(self, df):
        if df.empty or "VALOR TOTAL" not in df.columns or "UF" not in df.columns: return {}
        def limpar_moeda(v):
            if isinstance(v, (int, float)): return float(v)
            s = str(v).strip()
            if not s or s.lower() == 'nan': return 0.0
            try:
                s = s.replace("R$", "").replace(" ", "").replace("\xa0", "").strip()
                if "," in s: s = s.replace(".", "").replace(",", ".")
                return float(s)
            except (ValueError, TypeError):
                return 0.0
        df_calc = df.copy()
        df_calc["VALOR_NUM"] = df_calc["VALOR TOTAL"].apply(limpar_moeda)
        df_calc = df_calc[~df_calc["UF"].isin(["", "ND", "nan", "None"])]
        if df_calc.empty: return {}
        resumo_uf = df_calc.groupby("UF")["VALOR_NUM"].sum().to_dict()
        resumo_uf["TOTAL"] = df_calc["VALOR_NUM"].sum()
        return resumo_uf

    def detectar_separador(self, caminho):
        return utils.detectar_separador(caminho)

    def importar_arquivo_contratos(self, callback_status=None, parent=None):
        """
        Lê arquivo de contratos e salva no banco.
        Antes de importar, pergunta o ano mínimo desejado.
        Retorna (sucesso, mensagem).
        """
        if _filedialog is None:
            return False, "Seleção de arquivo não disponível neste ambiente."
        caminho = _filedialog.askopenfilename(
            title="Selecione a Planilha de Contratos",
            filetypes=[("Excel Files", "*.xlsx;*.xls")]
        )
        if not caminho: return False, "Nenhum arquivo selecionado."

        # Pergunta o ano mínimo
        try:
            import tkinter.simpledialog
            ano_minimo = tkinter.simpledialog.askinteger(
                "Ano base",
                "Importar contratos a partir de qual ano?\nAnteriores a este ano serão ignorados.",
                parent=parent,
                initialvalue=2020,
                minvalue=2000,
                maxvalue=2030,
            )
            # Se o usuário cancelar, não importa
            if ano_minimo is None:
                return False, "Importação cancelada pelo usuário."
        except Exception:
            ano_minimo = None

        try:
            if callback_status: callback_status("Lendo arquivo de contratos...")

            # Detecta engine
            try: df = pd.read_excel(caminho, dtype=str)
            except Exception: df = pd.read_excel(caminho, dtype=str, engine='openpyxl')

            # Normaliza colunas (remove espaços extras e upper)
            df.columns = df.columns.str.strip().str.upper()

            # Remove linhas vazias
            df = df.dropna(how='all')

            if callback_status: callback_status("Salvando no banco de dados...")

            # Chama o método do banco para substituir a tabela
            sucesso, msg = self.db.inserir_contratos(df, ano_minimo=ano_minimo)

            # Contratos novos mudam o cruzamento/preços/rateio. Roda fora da
            # thread da UI, com o lock de escrita do banco; falhar não invalida
            # a importação, e o Mercado avisa que o cruzamento ficou velho.
            if sucesso:
                threading.Thread(target=_reconstruir_seguro_desktop,
                                 args=(self.db,), daemon=True).start()
            return sucesso, msg

        except Exception as e:
            return False, f"Erro ao importar contratos: {e}"

    def carregar_painel_contratos(self):
        """
        Gera o DataFrame para o Painel Gerencial de Contratos.
        Cruza Contratos (Banco) com Vendas (Banco) e Info Extra (Banco).
        """
        # 1. Carrega Contratos Base (com Info Extra já inclusa no LEFT JOIN)
        df_contratos = self.db.carregar_contratos_gerencial()
        if df_contratos.empty: return pd.DataFrame()
        
        # 2. Carrega Vendas para cálculos (filtradas para últimos 2 anos por performance)
        from datetime import datetime as _dt
        data_min_padrao = _dt.now().replace(year=_dt.now().year - 2).strftime("%Y-%m-%d")
        df_vendas = self.db.carregar_vendas({"data_inicio": data_min_padrao})
        
        # Normaliza colunas de join
        # Contrato no banco de contratos está na coluna 'contrato'
        # Contrato nas vendas está na coluna 'contrato' (extraído da obs)
        
        # Garante tipos numéricos
        df_contratos["qtd_contratada"] = pd.to_numeric(df_contratos["qtd_contratada"], errors='coerce').fillna(0)
        df_contratos["saldo"] = pd.to_numeric(df_contratos["saldo"], errors='coerce').fillna(0)
        df_contratos["estoque_manual"] = pd.to_numeric(df_contratos["estoque_manual"], errors='coerce') # Pode ser NaN
        
        if not df_vendas.empty:
            df_vendas["quantidade"] = pd.to_numeric(df_vendas["quantidade"], errors='coerce').fillna(0)
            df_vendas["data_emissao"] = pd.to_datetime(df_vendas["data_emissao"], errors='coerce')
            
            # Liga cada venda ao contrato certo. O número sozinho NÃO serve:
            # a numeração é por órgão, então "01/2023" existe em São Paulo, em
            # Recife e em dois consórcios ao mesmo tempo — 46% das linhas de
            # contrato caem num número compartilhado. Cruzar só por número
            # jogava a venda de um órgão no contrato de outro.
            #
            # A cascata usa número+UF+cliente, recua para número+UF e por fim
            # número puro, e só aceita o nível quando a chave aponta para um
            # único órgão. Sem desempate, a venda fica de fora: consumo médio
            # ausente é menos danoso que consumo médio de outro cliente.
            from services.utils import chave_contrato_cascata, chave_contrato_canonica

            df_contratos["_key_contrato"] = chave_contrato_canonica(df_contratos)
            df_vendas["_key_contrato"] = chave_contrato_cascata(
                df_vendas, df_contratos,
                col_num="contrato", col_uf="uf", col_cliente="cliente")
            
            # 3. Agrega Vendas por Contrato
            # Consumo Médio = Total Vendido neste Contrato / Meses decorridos (ou 12 se > 1 ano?)
            # O usuário pediu "consumo médio mês por contrato".
            # Vamos calcular: Total Vendido / (Meses entre a primeira e a última venda deste contrato, ou 1 se for no mesmo mês)
            # Ou melhor: Total Vendido / Meses desde o início do contrato?
            # Vamos usar: Média mensal das vendas existentes.
            
            # Agrupa vendas por contrato e mês
            df_vendas["_mes_ano"] = df_vendas["data_emissao"].dt.to_period('M')
            
            vendas_agrupadas = df_vendas[df_vendas["_key_contrato"] != ""].groupby(["_key_contrato"]).agg({
                "quantidade": "sum",
                "data_emissao": ["min", "max", "count"], # count é numero de vendas
                "_mes_ano": "nunique", # numero de meses com vendas
                "empenho": "last", # ultimo empenho (se ordenado) - mas groupby não garante ordem
                "id": "max" # para pegar o ultimo registro inserido
            }).reset_index()
            
            # Flatten colunas
            vendas_agrupadas.columns = ["_key_contrato", "qtd_total_vendida", "data_min", "data_max", "num_vendas", "num_meses_ativos", "ultimo_empenho_fake", "id_max"]
            
            # Para pegar o ÚLTIMO EMPENHO real, precisamos filtrar o ID máximo
            # Cria df auxiliar com id e empenho/data
            df_last_sales = df_vendas.loc[df_vendas.groupby("_key_contrato")["data_emissao"].idxmax()]
            df_last_sales = df_last_sales[["_key_contrato", "empenho", "data_emissao"]].rename(columns={"empenho": "ULTIMO_EMPENHO", "data_emissao": "DATA_ULT_EMPENHO"})
            
            # Merge das agregações
            df_contratos = pd.merge(df_contratos, vendas_agrupadas, on="_key_contrato", how="left")
            df_contratos = pd.merge(df_contratos, df_last_sales, on="_key_contrato", how="left")
            
            # Cálculo do Consumo Médio
            # Se tiver vigencia, poderia usar. Mas vamos usar o histórico de vendas.
            # Se vendeu em 3 meses distintos, divide total por 3? Ou divide por (Data Hoje - Data Inicio Contrato)?
            # Vamos usar: Total Vendido / Num Meses Ativos (meses que teve venda). É uma média de "quando vende, vende quanto".
            # Ou Total Vendido / (Meses entre Hoje e Data Minima de Venda).
            # Vamos pelo mais simples e robusto: Total Vendido / Num Meses Ativos (evita distorção se ficar meses sem pedir)
            
            df_contratos["qtd_total_vendida"] = df_contratos["qtd_total_vendida"].fillna(0)
            df_contratos["num_meses_ativos"] = df_contratos["num_meses_ativos"].fillna(1) # evita div zero
            
            # Ajuste: Se num_meses_ativos for 0, põe 1
            df_contratos.loc[df_contratos["num_meses_ativos"] == 0, "num_meses_ativos"] = 1
            
            df_contratos["CONS. MÉDIO"] = df_contratos["qtd_total_vendida"] / df_contratos["num_meses_ativos"]
            
        else:
            # Sem vendas
            df_contratos["CONS. MÉDIO"] = 0
            df_contratos["ULTIMO_EMPENHO"] = "-"
            df_contratos["DATA_ULT_EMPENHO"] = None
            
        # 4. Estoque Estimado
        # Lógica: Se tiver estoque manual, usa ele. Se não, tenta calcular (Saldo? Não, Saldo é do contrato)
        # O usuário pediu "Estoque Estimado (com a mesma opção de edição)".
        # Na aba produtos, o estoque estimado é calculado (Ultima Compra - Consumo).
        # Aqui, para contrato, "Estoque" geralmente é o SALDO DO CONTRATO.
        # Mas o usuário pediu "Saldo" E "Estoque Estimado".
        # Talvez Estoque Estimado seja o estoque FÍSICO reservado para este contrato?
        # Se for editável, vamos priorizar o valor manual.
        # Se não tiver manual, mostramos 0 ou o Saldo? Vamos mostrar 0 e deixar editar.
        
        df_contratos["ESTOQUE EST."] = df_contratos["estoque_manual"].fillna(0)
        
        # 5. Formatação Final para Exibição
        # Colunas Desejadas: CONTRATO | CLIENTE | PRODUTO | SALDO (QTD) | SALDO (R$) | ÚLT. EMPENHO | DATA ÚLT. EMP | CONS. MÉDIO | ESTOQUE EST. | PACIENTES
        
        # Mapeamento
        df_final = pd.DataFrame()
        df_final["CONTRATO"] = df_contratos["contrato"]
        df_final["CLIENTE"] = df_contratos["orgao"] # ÓRGÃO
        df_final["PRODUTO"] = df_contratos["descricao"] # DESCRIÇÃO
        df_final["SALDO (QTD)"] = df_contratos["saldo"]
        
        # Saldo R$ (Qtd * Valor Unitário)
        df_contratos["valor_unt"] = pd.to_numeric(df_contratos["valor_unt"], errors='coerce').fillna(0)
        df_final["SALDO (R$)"] = df_contratos["saldo"] * df_contratos["valor_unt"]
        
        df_final["ÚLT. EMPENHO"] = df_contratos["ULTIMO_EMPENHO"].fillna("-")
        df_final["DATA ÚLT. EMP"] = pd.to_datetime(df_contratos["DATA_ULT_EMPENHO"]).dt.strftime("%d/%m/%Y").fillna("-")
        
        df_final["CONS. MÉDIO"] = df_contratos["CONS. MÉDIO"].apply(lambda x: f"{x:,.1f}".replace(",", "X").replace(".", ",").replace("X", "."))
        df_final["ESTOQUE EST."] = df_contratos["ESTOQUE EST."].apply(lambda x: f"{x:,.0f}".replace(",", "."))
        
        df_final["PACIENTES"] = df_contratos["qtd_pacientes"].fillna(0).astype(int)
        
        # Colunas Ocultas para Edição
        df_final["_estoque_manual_val"] = df_contratos["estoque_manual"] # valor raw
        
        return df_final

    def _mapa_consultores(self) -> dict:
        """{NOME: [UFs]} dos consultores ATIVOS da tabela `consultores`;
        cai no config.json só se o banco não responder."""
        try:
            lst = self.db.listar_consultores()
            if lst:
                return {c["nome"].upper(): [u.upper() for u in c.get("ufs") or []]
                        for c in lst if c.get("ativo", True)}
        except Exception:
            pass
        return {k.upper(): v for k, v in (MAPA_CONSULTORES or {}).items()}

    def gerar_relatorio_saldo_contrato_por_produto(self, df_contratos=None, filtro_uf="", filtro_lab=""):
        """
        Gera relatório de saldo de contrato por PRODUTO.
        Exige filtro_uf (UF ou Consultor) e filtro_lab (Laboratório).
        Considera sempre o contrato mais recente (por vigência) para cálculo de saldo e taxa de conversão.
        Performance não é incluída.
        Retorna: DataFrame com PRODUTO, LABORATÓRIO, SALDO, TAXA DE CONVERSÃO.
        """
        if not filtro_uf or not filtro_lab:
            return pd.DataFrame()
        if df_contratos is None or df_contratos.empty:
            df_contratos = self.db.carregar_contratos_gerencial(data_min="2000-01-01")
        if df_contratos.empty:
            return pd.DataFrame()
        df = df_contratos.copy()
        if "laboratorio" not in df.columns or "descricao" not in df.columns:
            return pd.DataFrame()
        # Filtro por laboratório (obrigatório)
        lab = str(filtro_lab).strip().upper()
        df = df[df["laboratorio"].astype(str).str.upper().str.contains(lab, na=False)]
        if df.empty:
            return pd.DataFrame()
        # Filtro por UF ou Consultor (obrigatório)
        uf = str(filtro_uf).strip().upper()
        if uf and "uf_cliente" in df.columns:
            # Mapa vivo da tabela `consultores` (06/10/2026, PLANO_ESCALA_100
            # 5.7). Antes vinha do config.json congelado no import: consultor
            # criado ou editado em Configurações não era reconhecido aqui.
            mapa = self._mapa_consultores()
            if uf in mapa:
                ufs = mapa[uf]
                df = df[df["uf_cliente"].astype(str).str.upper().str.strip().isin(ufs)]
            else:
                df = df[df["uf_cliente"].astype(str).str.upper().str.contains(uf, na=False)]
        if df.empty:
            return pd.DataFrame()
        df["saldo"] = pd.to_numeric(df["saldo"], errors="coerce").fillna(0)
        df["vigencia"] = pd.to_datetime(df["vigencia"], errors="coerce", dayfirst=True)
        df = df.dropna(subset=["vigencia"])
        if df.empty:
            return pd.DataFrame()
        # Para cada produto (descricao), pega o contrato mais recente (max vigência)
        max_vig = df.groupby("descricao")["vigencia"].transform("max")
        df_recente = df[df["vigencia"] == max_vig].copy()
        # Agrupa por produto: soma saldo, pega primeira taxa_conversao
        agg_dict = {"saldo": "sum", "laboratorio": "first"}
        if "taxa_conversao" in df_recente.columns:
            agg_dict["taxa_conversao"] = "first"
        resumo = df_recente.groupby("descricao", as_index=False).agg(agg_dict)
        rename_map = {"descricao": "PRODUTO", "laboratorio": "LABORATÓRIO", "saldo": "SALDO"}
        if "taxa_conversao" in resumo.columns:
            rename_map["taxa_conversao"] = "TAXA DE CONVERSÃO"
        resumo = resumo.rename(columns=rename_map)
        resumo = resumo.sort_values("SALDO", ascending=False)
        cols_ordem = ["PRODUTO", "LABORATÓRIO", "SALDO"]
        if "TAXA DE CONVERSÃO" in resumo.columns:
            cols_ordem.append("TAXA DE CONVERSÃO")
        resumo = resumo[[c for c in cols_ordem if c in resumo.columns]]
        return resumo

    def carregar_contratos(self, caminho):
        if not os.path.exists(caminho): return None, "Arquivo não encontrado"
        try:
            if caminho.endswith('.csv'):
                sep, enc = utils.detectar_separador(caminho)
                df = pd.read_csv(caminho, sep=sep, encoding=enc, dtype=str)
            else:
                df = pd.read_excel(caminho, dtype=str)
            df.columns = df.columns.str.strip().str.upper()
            df = df.dropna(how='all', axis=1)
            
            # Salva apenas no banco (cache_contratos)
            self.db.salvar_dataframe(df, "cache_contratos")
            
            return df, None
        except Exception as e: return None, str(e)

    #: Nomes normalizados → nomes que o relatorio_service procura.
    _RENAME_CONTRATOS = {
        'contrato':        'CONTRATO',
        'vigencia':        'VIGENCIA',
        'descricao':       'DESCRIÇÃO',
        'principio_ativo': 'PRINCIPIO',
        'laboratorio':     'LABORATÓRIO',
        'saldo':           'SALDO',
        'orgao':           'ÓRGÃO',
        'uf_cliente':      'UFCLIENTE',
        'faturado':        'FATURADO',
        'qtd_contratada':  'QTD',
        'vl_total':        'VL TOTAL',
    }

    def carregar_base(self, tipo="reserva"):
        """Carrega reservas ou contratos do banco.

        Para CONTRATOS a fonte é a tabela `contratos` — a mesma que a tela de
        Contratos usa. Antes vinha de `cache_contratos`, que guarda a planilha
        crua, sem o corte por ano aplicado na importação. Resultado: o
        relatório somava contratos de 2017 a 2019 que a tela não mostrava, e os
        dois números nunca fechavam.

        `cache_contratos` fica como plano B, para o caso de a tabela
        normalizada estar vazia num banco recém-restaurado.
        """
        if tipo == "contrato":
            df = self.db.carregar_contratos_gerencial()
            if not df.empty:
                return df.rename(columns={k: v for k, v in self._RENAME_CONTRATOS.items()
                                          if k in df.columns})
            return self.db.carregar_dataframe("cache_contratos")

        return self.db.carregar_dataframe("cache_reservas")
    
    def apagar_banco_reserva(self):
        """Limpa o cache de reservas no banco de dados."""
        conn = None
        try:
            conn = self.db.get_connection()
            conn.execute("DROP TABLE IF EXISTS cache_reservas")
            conn.commit()
            return True, "Banco de reservas apagado!"
        except Exception as e:
            return False, str(e)
        finally:
            if conn:
                conn.close()