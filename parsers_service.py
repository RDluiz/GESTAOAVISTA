"""
Serviço de parsing e normalização de dados para o sistema GESTÃO A VISTA.
Funções vetorizadas para melhor performance.

NOTA: A implementação real está em services/utils.py.
      DataParser aqui é um wrapper de conveniência que expõe as funções
      como métodos de instância para compatibilidade com código existente.
"""
from typing import List, Optional, Any

import pandas as pd

from services import utils as _utils

try:
    from logger_service import logger as _logger
except ImportError:
    _logger = None


class DataParser:
    """Serviço responsável por ler, normalizar e tratar dados de fontes externas.

    Delega para services.utils as funções compartilhadas — consulte
    aquele módulo para a implementação real.
    """

    def __init__(self):
        self.logger = _logger

    # ── Delegação direta para funções em services.utils ──

    def to_float_vectorized(self, series: pd.Series) -> pd.Series:
        return _utils.to_float_vectorized(series)

    def to_float_qtd_vectorized(self, series: pd.Series) -> pd.Series:
        return _utils.to_float_qtd_vectorized(series)

    def gerar_hash_vectorized(self, df, col_nf=None, col_item_cod=None,
                              col_serie=None, col_prod=None, col_data=None,
                              col_org=None, col_vlr=None):
        return _utils.gerar_hash_vectorized(
            df, col_nf=col_nf, col_item_cod=col_item_cod,
            col_serie=col_serie, col_prod=col_prod,
            col_data=col_data, col_org=col_org, col_vlr=col_vlr,
        )

    def encontrar_coluna(self, df: pd.DataFrame, pistas: List[str]) -> Optional[str]:
        return _utils.encontrar_coluna(df, pistas)

    def normalizar_uf(self, valor: Any) -> str:
        return _utils.normalizar_uf(valor)

    def normalizar_uf_vectorized(self, series: pd.Series) -> pd.Series:
        return _utils.normalizar_uf_vectorized(series)

    def detectar_separador(self, caminho):
        return _utils.detectar_separador(caminho)

    def extrair_dados_obs(self, obs: str):
        return _utils.extrair_dados_obs(obs)

    def extrair_dados_obs_vectorized(self, series: pd.Series) -> pd.DataFrame:
        return _utils.extrair_dados_obs_vectorized(series)

    def formatar_data_robusta(self, valor: Any) -> str:
        return _utils.formatar_data_robusta(valor)

    def formatar_real(self, valor: Any) -> str:
        return _utils.formatar_real(valor)
