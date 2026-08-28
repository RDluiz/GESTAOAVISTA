"""
Serviço de cálculos estatísticos e cruzamento de dados para o sistema GESTÃO A VISTA.
"""
import re
import pandas as pd
from typing import Any, Dict, List, Optional

try:
    from logger_service import logger
except ImportError:
    logger = None


class StatisticsEngine:
    """Serviço responsável por cálculos matemáticos e cruzamento de dados."""

    def __init__(self):
        self.logger = logger

    def chave_agressiva_vectorized(self, series: pd.Series) -> pd.Series:
        """Limpa e padroniza números de contrato/empenho para join (vetorizado)."""
        if series is None or len(series) == 0:
            return pd.Series(dtype=str)
        s = series.astype(str).str.upper().str.strip()
        s = s.str.replace(r'[^A-Z0-9]', '', regex=True)
        s = s.str.replace(r'^0+', '', regex=True)
        return s

    def extrair_chave_prod(self, s: Any) -> str:
        """Extrai prefixo e primeira dosagem numérica de um produto."""
        if pd.isna(s) or str(s).strip() == "":
            return ""
        s_clean = str(s).upper().strip()
        parts = s_clean.split()
        first_word = parts[0] if parts else ""
        nums = re.findall(r'\d+', s_clean)
        first_num = nums[0] if nums else ""
        return f"{first_word}_{first_num}"

    def calcular_pareto(self, df: pd.DataFrame, col_valor: str = "valor_total", col_grupo: str = "produto") -> pd.DataFrame:
        """Calcula a representatividade acumulada (Pareto 80/20)."""
        if df.empty:
            return pd.DataFrame()
        if col_valor not in df.columns or col_grupo not in df.columns:
            return pd.DataFrame()
        grouped = df.groupby(col_grupo)[col_valor].sum().reset_index()
        grouped = grouped.sort_values(by=col_valor, ascending=False)
        total = grouped[col_valor].sum()
        if total == 0:
            return grouped
        grouped['%'] = (grouped[col_valor] / total) * 100
        grouped['%_ACUM'] = grouped['%'].cumsum()
        grouped['PARETO'] = grouped['%_ACUM'] <= 80.01
        return grouped

    def preparar_dados_tendencia(self, df: pd.DataFrame, col_data: str = "data_emissao", col_valor: str = "valor_total") -> pd.DataFrame:
        """Agrega valores por mês para análise de tendência temporal."""
        if df.empty:
            return pd.DataFrame()
        try:
            df_temp = df.copy()
            df_temp[col_data] = pd.to_datetime(df_temp[col_data], errors='coerce')
            df_temp = df_temp.dropna(subset=[col_data])
            if df_temp.empty:
                return pd.DataFrame()
            trend = df_temp.resample('ME', on=col_data)[col_valor].sum().reset_index()
            trend[col_data] = trend[col_data].dt.strftime('%m/%Y')
            return trend
        except Exception as e:
            if self.logger:
                self.logger.error(f"Erro ao preparar dados de tendência: {e}")
            return pd.DataFrame()
