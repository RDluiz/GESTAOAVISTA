"""
Servico de relatorio final - cruzamento de reservas com contratos.
"""
import re
import logging
from datetime import datetime, timedelta

import pandas as pd

try:
    from database import DatabaseManager
except ModuleNotFoundError:
    import os, sys
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from database import DatabaseManager

from . import utils


class RelatorioService:
    """Servico de relatorio final. Dependencias: db, contratos_service."""

    def __init__(self, db, contratos_service):
        self.db = db
        self._contratos = contratos_service

    def processar_relatorio_final(self, df_res_override=None, df_con_override=None, usar_cache=True):
        """Processa o relatório final. Se usar_cache=True, tenta cache primeiro.

        O cache é invalidado automaticamente se as datas de importação de
        reservas, contratos ou vendas mudarem.
        """
        # ── Tenta cache se ativado ──────────────────────────────────
        if usar_cache and df_res_override is None and df_con_override is None:
            try:
                # Verifica se hash das importações mudou
                meta_res = self.db.get_meta("reservas_ultima_importacao", "")
                meta_con = self.db.get_meta("contratos_ultima_importacao", "")
                meta_vendas = self.db.get_meta("vendas_ultima_importacao", "")
                sig_atual = f"R:{meta_res}|C:{meta_con}|V:{meta_vendas}"
                sig_anterior = self.db.get_meta("relatorio_cache_sig", "")

                if sig_atual == sig_anterior:
                    df_cache = self.db.carregar_dataframe("cache_relatorio_final")
                    # Conferência de tamanho (01/10/2026): o cache chegou a ficar
                    # com todas as linhas em dobro (gravação concorrente — ver
                    # database.salvar_dataframe). Se o número de linhas não bate
                    # com o que foi gravado, é cache corrompido: reprocessa.
                    linhas_gravadas = self.db.get_meta("relatorio_cache_linhas", "")
                    if not df_cache.empty and linhas_gravadas != str(len(df_cache)):
                        logging.getLogger(__name__).warning(
                            "Relatório: cache com %s linhas, gravado com %r — "
                            "descartado e reprocessado.", len(df_cache), linhas_gravadas)
                        df_cache = df_cache.iloc[0:0]
                    if not df_cache.empty:
                        logging.getLogger(__name__).info(f"Relatório: cache hit ({len(df_cache)} linhas)")
                        return df_cache, None
            except Exception:
                pass
            logging.getLogger(__name__).info("Relatório: cache miss — processando...")

        if df_res_override is not None and not df_res_override.empty:
            df_res = df_res_override.copy()
        else:
            df_res = self._contratos.carregar_base("reserva")

        if df_con_override is not None and not df_con_override.empty:
            df_con = df_con_override.copy()
        else:
            df_con = self._contratos.carregar_base("contrato")

        if df_res.empty: return None, "Base de RESERVAS vazia!"
        if df_con.empty: return None, "Base de CONTRATOS vazia!"

        col_r_contrato = utils.encontrar_coluna(df_res, ["CONTRATO"]) or "CONTRATO"
        col_r_prod = utils.encontrar_coluna(df_res, ["PRODUTO", "Q - PRODUTO"]) 
        col_r_emp = utils.encontrar_coluna(df_res, ["EMPENHO", "C - EMPENHO"]) 
        col_r_pv = utils.encontrar_coluna(df_res, ["PEDIDO DE VENDA", "B - PEDIDO"]) 
        col_r_dt_lanc = utils.encontrar_coluna(df_res, ["DATA LANÇAMENTO NE", "DATA LANÇAMENTO", "LANÇAMENTO", "F - DATA"])
        col_r_qtd = utils.encontrar_coluna(df_res, ["QTDE EMPENHO", "QTD", "S - QTD"])
        col_r_orgao = utils.encontrar_coluna(df_res, ["CLIENTE CONTRATO", "J - CLIENTE", "CLIENTE"])
        col_r_uf = utils.encontrar_coluna(df_res, ["UF CONTRATO", "K - UF"])
        col_r_lab = utils.encontrar_coluna(df_res, ["INDUSTRIA", "R - INDUSTRIA"])
        col_r_data_ref = "DATA_REF_OUTLOOK"
        col_r_val = utils.encontrar_coluna(df_res, ["VALOR TOTAL", "VLR TOTAL", "TOTAL"])
        col_r_status = utils.encontrar_coluna(df_res, ["STATUS FINANCEIRO", "STATUS FIN", "SITUAÇÃO"])
        col_r_ped_compra = utils.encontrar_coluna(df_res, ["PEDIDO COMPRA", "PEDIDO DE COMPRA", "Nº PEDIDO"])
        col_r_status_ped = utils.encontrar_coluna(df_res, ["STATUS PEDIDO DE COMPRA", "STATUS PEDIDO", "AD STATUS PEDIDO DE COMPRA"])
        col_r_dt_ped = utils.encontrar_coluna(df_res, ["DATA PEDIDO", "DT PEDIDO", "DATA DO PEDIDO"])
        col_r_atual = utils.encontrar_coluna(df_res, ["RESERVA ATUAL", "ATUAL"])
        col_r_obs = utils.encontrar_coluna(df_res, ["OBSERVAÇÃO", "OBS", "OBSERVACAO", "NOTAS"])

        col_c_contrato = utils.encontrar_coluna(df_con, ["Nº CONTRATO", "CONTRATO", "A - CONTRATO"]) 
        col_c_vigencia = utils.encontrar_coluna(df_con, ["DT VIGENCIA", "DATA VIGENCIA", "DT. VIGENCIA", "DT. VIGÊNCIA", "VIGENCIA", "VIGÊNCIA", "DATA FIM", "VALIDADE"])
        col_c_desc = utils.encontrar_coluna(df_con, ["DESCRIÇÃO", "O - DESCRIÇÃO", "PRODUTO"]) 
        col_c_princ = utils.encontrar_coluna(df_con, ["PRINCIPIO", "P - PRINCIPIO"])
        col_c_lab = utils.encontrar_coluna(df_con, ["LABORATÓRIO", "R - LABORATÓRIO"])
        col_c_qtd = utils.encontrar_coluna(df_con, ["QTDE CONTRATO", "S - QTD", "QTD"])
        col_c_fat = utils.encontrar_coluna(df_con, ["FATURADO", "W - FATURADO"])
        col_c_saldo = utils.encontrar_coluna(df_con, ["SALDO", "X - SALDO"])
        col_c_orgao = utils.encontrar_coluna(df_con, ["ÓRGÃO", "D - ÓRGÃO", "ORGAO"])
        col_c_uf = utils.encontrar_coluna(df_con, ["UFCLIENTE", "E - UFCLIENTE", "UF"])

        if not col_r_contrato or not col_c_contrato: return None, "ERRO: Coluna CONTRATO não identificada."
            
        c_res = utils.chave_agressiva_vectorized(df_res[col_r_contrato])
        c_con = utils.chave_agressiva_vectorized(df_con[col_c_contrato])
        
        u_res = df_res[col_r_uf].apply(utils.normalizar_uf) if col_r_uf else pd.Series(["ND"] * len(df_res))
        u_con = df_con[col_c_uf].apply(utils.normalizar_uf) if col_c_uf else pd.Series(["ND"] * len(df_con))
        
        df_res['KEY_JOIN'] = c_res + "_" + u_res
        df_con['KEY_JOIN'] = c_con + "_" + u_con

        # Tenta melhorar a chave de junção incluindo o PRODUTO se disponível em ambos
        # Isso reduz a chance de 1 Reserva cruzar com 3 Contratos do mesmo número mas produtos diferentes
        
        # 1. Tenta extrair código/primeira palavra do produto para refinar o match
        def extrair_chave_prod_vec(s):
            """Versão vetorizada de extrair_chave_prod — SEM apply."""
            if s is None or len(s) == 0:
                return pd.Series([""] * len(s))
            s_clean = s.astype(str).str.upper().str.strip()
            first_word = s_clean.str.split().str[0].fillna("")
            # Extrai primeiro numero encontrado para diferenciar dosagens (ex: 10MG vs 20MG)
            first_num = s_clean.str.extract(r'(\d+)', expand=False).fillna("")
            return first_word + "_" + first_num

        if col_r_prod and col_c_desc:
            p_res = extrair_chave_prod_vec(df_res[col_r_prod])
            p_con = extrair_chave_prod_vec(df_con[col_c_desc])
            
            # Cria chave composta com Produto
            df_res['KEY_JOIN_FULL'] = df_res['KEY_JOIN'] + "_" + p_res
            df_con['KEY_JOIN_FULL'] = df_con['KEY_JOIN'] + "_" + p_con
            
            # ORDENAÇÃO INTELIGENTE DO CONTRATO
            # Para garantir que, ao remover duplicatas, fiquemos com o melhor contrato (mais recente/saldo positivo)
            cols_sort_real = []
            cols_ascending = []
            
            # Prepara colunas temporárias para ordenação robusta
            try:
                if col_c_vigencia:
                    # Converte para data real (suporta DD/MM/YYYY ou ISO)
                    df_con["_TMP_VIG"] = pd.to_datetime(df_con[col_c_vigencia], errors='coerce', dayfirst=True)
                    cols_sort_real.append("_TMP_VIG")
                    cols_ascending.append(False) # Mais recente primeiro

                if col_c_saldo:
                    # Converte para número real
                    def clean_num(x):
                        try: return float(str(x).replace("R$", "").replace(".", "").replace(",", ".").strip())
                        except Exception: return 0.0
                    df_con["_TMP_SALDO"] = df_con[col_c_saldo].apply(clean_num)
                    cols_sort_real.append("_TMP_SALDO")
                    cols_ascending.append(False) # Maior saldo primeiro
                
                if cols_sort_real:
                    df_con.sort_values(by=cols_sort_real, ascending=cols_ascending, inplace=True)
                    # Remove temporárias
                    df_con.drop(columns=cols_sort_real, inplace=True)
            except Exception: pass

            # DEDUPLICAÇÃO DE CONTRATOS PARA CHAVE COMPLETA
            # Evita explosão cartesiana (Muitos Duplicados) se houver múltiplos contratos com mesma chave+produto
            df_con_full_uniq = df_con.drop_duplicates(subset=['KEY_JOIN_FULL'])
            
            # Tenta merge com chave completa (mais preciso) e contratos únicos
            df_merged_full = pd.merge(df_res, df_con_full_uniq, on='KEY_JOIN_FULL', how='inner', suffixes=('_RES', '_CON'))
            
            # Identifica quais reservas NÃO foram casadas com a chave completa
            res_indices_matched = df_merged_full.index # Atenção: índice do merge não é o da reserva original
            # Melhor usar uma coluna de ID temporário
            df_res['_TEMP_ID'] = df_res.index
            
            # --- CORREÇÃO DE ERRO KEYERROR '_TEMP_ID' ---
            # Após o merge, se houver colunas com mesmo nome, o pandas adiciona sufixos.
            # O ID original da reserva estará em '_TEMP_ID' (se único) ou '_TEMP_ID_RES' (se colidiu).
            # Como a coluna _TEMP_ID só existe em df_res, ela deve aparecer como _TEMP_ID no merge se não houver colisão,
            # mas como usamos suffixes=('_RES', '_CON'), precisamos garantir.
            
            col_id_res = '_TEMP_ID'
            if '_TEMP_ID_RES' in df_merged_full.columns:
                col_id_res = '_TEMP_ID_RES'
            elif '_TEMP_ID' not in df_merged_full.columns:
                # Caso extremo: o merge não trouxe a coluna (inner join vazio?)
                # Se vazio, matched_ids deve ser vazio.
                pass

            if col_id_res in df_merged_full.columns:
                matched_ids = set(df_merged_full[col_id_res])
            else:
                matched_ids = set()
            
            df_res_unmatched = df_res[~df_res['_TEMP_ID'].isin(matched_ids)]
            
            # Para os não casados, faz o merge "genérico" (só Contrato + UF)
            # --- MELHORIA: TENTATIVA DE MATCH "CONTÉM" ANTES DO GENÉRICO ---
            if not df_res_unmatched.empty:
                # Remove colunas extras antes do merge genérico para evitar colisão
                cols_to_drop = ['KEY_JOIN_FULL', '_TEMP_ID']
                df_con_clean = df_con.drop(columns=cols_to_drop, errors='ignore')
                df_res_unmatched_clean = df_res_unmatched.drop(columns=['KEY_JOIN_FULL', 'KEY_JOIN_FULL_RES', 'KEY_JOIN_FULL_CON'], errors='ignore')
                
                # Vamos tentar um merge "SOFT" sem deduplicar o contrato, mas filtrando depois
                # Isso permite achar "TACROLIMO" quando a reserva é "PROGRAF" se houver algum link textual
                # Ou pelo menos permite escolher o item diferente de "MESALAZINA" se o contrato tiver "MESALAZINA" e "TACROLIMO"
                
                # Estratégia: Merge "Muitos para Muitos" no KEY_JOIN, depois filtra quem tem match textual
                # Para não explodir a memória, fazemos isso apenas para os contratos relevantes
                
                relevant_keys = df_res_unmatched_clean['KEY_JOIN'].unique()
                df_con_candidates = df_con_clean[df_con_clean['KEY_JOIN'].isin(relevant_keys)].copy()
                
                if not df_con_candidates.empty:
                    # Merge sem dedup
                    df_merged_soft = pd.merge(df_res_unmatched_clean, df_con_candidates, on='KEY_JOIN', how='left', suffixes=('_RES', '_CON'))
                    
                    # Se tivermos colunas para comparar
                    if col_r_prod and col_c_desc:
                        # Identifica as colunas corretas pós-merge
                        prod_res_col = col_r_prod + "_RES" if col_r_prod + "_RES" in df_merged_soft.columns else col_r_prod
                        desc_con_col = col_c_desc + "_CON" if col_c_desc + "_CON" in df_merged_soft.columns else col_c_desc
                        princ_con_col = col_c_princ + "_CON" if col_c_princ + "_CON" in df_merged_soft.columns else col_c_princ
                        saldo_con_col = col_c_saldo + "_CON" if col_c_saldo + "_CON" in df_merged_soft.columns else col_c_saldo

                        # Extrai combinações únicas para cálculo hiper-rápido de score (redução de 95%+ na complexidade)
                        unique_cols = [prod_res_col, desc_con_col]
                        if princ_con_col in df_merged_soft.columns: unique_cols.append(princ_con_col)
                        if saldo_con_col in df_merged_soft.columns: unique_cols.append(saldo_con_col)
                        
                        df_unique = df_merged_soft[unique_cols].drop_duplicates().copy()

                        # Score VETORIZADO — SEM apply (10-100x mais rápido)
                        _p_res = df_unique[prod_res_col].astype(str).str.upper().str.strip()
                        _p_con = df_unique[desc_con_col].astype(str).str.upper().str.strip()
                        _princ = df_unique[princ_con_col].astype(str).str.upper().str.strip() if princ_con_col in df_unique.columns else pd.Series([""] * len(df_unique))

                        # Para cada linha: conta palavras do produto que aparecem na descrição (vetorizado)
                        def _count_matches(words_series, target_series):
                            words_list = words_series.str.findall(r'\b\w{3,}\b').tolist()
                            target_list = target_series.tolist()
                            scores = [sum(1 for w in ws if w in t) if ws and t else 0 for ws, t in zip(words_list, target_list)]
                            return pd.Series(scores, index=words_series.index)

                        desc_matches = _count_matches(_p_res, _p_con)
                        princ_matches = _count_matches(_p_res, _princ)

                        df_unique["_MATCH_SCORE"] = desc_matches * 10 + princ_matches * 10

                        # Bônus saldo positivo
                        if saldo_con_col in df_unique.columns:
                            _saldo = df_unique[saldo_con_col].astype(str).str.replace("R$", "", regex=False).str.strip()
                            _saldo = _saldo.str.replace(".", "", regex=False).str.replace(",", ".", regex=False).str.replace("-", "", regex=False)
                            _saldo_num = pd.to_numeric(_saldo, errors="coerce").fillna(0)
                            df_unique["_MATCH_SCORE"] += (_saldo_num > 0).astype(int)

                        # Faz o merge dos scores de volta e ordena
                        df_merged_soft = pd.merge(df_merged_soft, df_unique, on=unique_cols, how='left')
                        df_merged_soft.sort_values(by=["_MATCH_SCORE", col_c_vigencia if col_c_vigencia else "KEY_JOIN"], ascending=[False, False], inplace=True)
                        
                        # Aqui garantimos que para cada reserva original, pegamos apenas O MELHOR contrato candidato
                        col_id_soft = '_TEMP_ID'
                        if '_TEMP_ID_RES' in df_merged_soft.columns: col_id_soft = '_TEMP_ID_RES'
                        
                        if col_id_soft in df_merged_soft.columns:
                            df_merged_partial = df_merged_soft.drop_duplicates(subset=[col_id_soft]).copy()
                            df_merged_partial.drop(columns=["_MATCH_SCORE"], inplace=True)
                        else:
                            # Fallback se algo der errado com IDs
                            df_con_uniq = df_con_clean.drop_duplicates(subset=['KEY_JOIN'])
                            df_merged_partial = pd.merge(df_res_unmatched_clean, df_con_uniq, on='KEY_JOIN', how='left', suffixes=('_RES', '_CON'))
                    else:
                         # Sem colunas de produto, fallback padrão
                         df_con_uniq = df_con_clean.drop_duplicates(subset=['KEY_JOIN'])
                         df_merged_partial = pd.merge(df_res_unmatched_clean, df_con_uniq, on='KEY_JOIN', how='left', suffixes=('_RES', '_CON'))
                else:
                    # Nenhum contrato candidato achado (estranho, mas possível)
                    df_merged_partial = df_res_unmatched_clean # Sem dados de contrato
                
                # Concatena os dois resultados
                df_merged = pd.concat([df_merged_full, df_merged_partial], ignore_index=True)
            else:
                df_merged = df_merged_full
        else:
            # Fallback para o método antigo se não tiver colunas de produto
            df_res['_TEMP_ID'] = df_res.index # Garante que a coluna exista para limpeza final
            df_con_uniq = df_con.drop_duplicates(subset=['KEY_JOIN'])
            df_merged = pd.merge(df_res, df_con_uniq, on='KEY_JOIN', how='left', suffixes=('_RES', '_CON'))
        
        # Limpeza final de duplicatas exatas geradas pelo processo
        # Se houver linhas onde TODAS as colunas relevantes são iguais, remove.
        # Mas cuidado para não remover empenhos diferentes.
        # O ideal é garantir que cada linha de Reserva original apareça apenas UMA vez no final.
        
        # Identifica a coluna correta de ID após concatenação
        final_col_id = '_TEMP_ID'
        if '_TEMP_ID_RES' in df_merged.columns: final_col_id = '_TEMP_ID_RES'
        
        if final_col_id in df_merged.columns:
            df_merged = df_merged.drop_duplicates(subset=[final_col_id], keep='first')
            df_merged.drop(columns=[final_col_id, '_TEMP_ID', '_TEMP_ID_RES'], errors='ignore', inplace=True)
        
        # Pós-processamento para refinar o match (se necessário, filtrar por produto depois)
        # Por enquanto, vamos manter tudo para garantir que apareça na tela.

        df_final = pd.DataFrame()

        def get_hibrido(col_pref, col_fallback):
            # Tenta pegar a série preferencial (Contrato)
            s_pref = None
            if col_pref and col_pref in df_merged.columns: s_pref = df_merged[col_pref]
            elif col_pref and f"{col_pref}_CON" in df_merged.columns: s_pref = df_merged[f"{col_pref}_CON"]
            
            # Tenta pegar a série de fallback (Reserva)
            s_back = None
            if col_fallback and col_fallback in df_merged.columns: s_back = df_merged[col_fallback]
            elif col_fallback and f"{col_fallback}_RES" in df_merged.columns: s_back = df_merged[f"{col_fallback}_RES"]
            
            # Lógica de combinação inteligente linha a linha
            if s_pref is not None and s_back is not None:
                # Onde pref for nulo ou vazio, usa back
                s_pref = s_pref.fillna("").replace("", pd.NA)
                s_back = s_back.fillna("").replace("", pd.NA)
                
                # combine_first: prefere s_pref, preenche buracos com s_back
                return s_pref.combine_first(s_back).fillna("")
                
            elif s_pref is not None:
                return s_pref.fillna("")
            elif s_back is not None:
                return s_back.fillna("")
            else:
                return pd.Series([""] * len(df_merged))

        df_final["VIGÊNCIA DO CONTRATO"] = get_hibrido(col_c_vigencia, None)
        df_final["PRODUTO"] = get_hibrido(None, col_r_prod) 
        df_final["PRINC. ATIVO"] = get_hibrido(col_c_princ, None)
        df_final["LABORATÓRIO"] = get_hibrido(col_c_lab, col_r_lab)
        df_final["QTDE CONTRATO"] = get_hibrido(col_c_qtd, None)
        df_final["FATURADO CONTRATO"] = get_hibrido(col_c_fat, None)
        df_final["SALDO CONTRATO"] = get_hibrido(col_c_saldo, None)
        df_final["ORGÃO"] = get_hibrido(col_c_orgao, col_r_orgao)
        df_final["UF"] = get_hibrido(col_c_uf, col_r_uf)
        df_final["Nº CONTRATO"] = get_hibrido(col_c_contrato, col_r_contrato)
        df_final["PEDIDO DE VENDA RESERVA"] = get_hibrido(None, col_r_pv)
        df_final["EMPENHO"] = get_hibrido(None, col_r_emp)
        df_final["STATUS FINANCEIRO"] = get_hibrido(None, col_r_status)
        df_final["PEDIDO COMPRA"] = get_hibrido(None, col_r_ped_compra)
        df_final["STATUS PEDIDO COMPRA"] = get_hibrido(None, col_r_status_ped)
        df_final["DATA PEDIDO"] = get_hibrido(None, col_r_dt_ped)
        df_final["CAD EMPENHO"] = get_hibrido(None, col_r_dt_lanc)
        df_final["QTDE EMPENHO"] = get_hibrido(None, col_r_qtd)
        df_final["ULT DIA RESERVA - HISTÓRICO"] = get_hibrido(None, col_r_data_ref)
        df_final["VALOR TOTAL"] = get_hibrido(None, col_r_val)
        df_final["RESERVA ATUAL"] = get_hibrido(None, col_r_atual)
        df_final["OBSERVAÇÃO"] = get_hibrido(None, col_r_obs)

        for col in ["VIGÊNCIA DO CONTRATO", "CAD EMPENHO", "ULT DIA RESERVA - HISTÓRICO", "DATA PEDIDO"]:
            if col in df_final.columns:
                df_final[col] = df_final[col].apply(utils.formatar_data_robusta)
        
        # Correção contextual: se CAD EMPENHO está invertido (MM/DD) em relação a DATA PEDIDO, corrige
        df_final = self._contratos._corrigir_cad_empenho_contextual(df_final)
        
        # DIAS EM RESERVA: data chegada (CAD EMPENHO) até data saída ou hoje
        # Se continua em reserva (RESERVA ATUAL=SIM): usa HOJE como fim → conta até hoje
        # Se saiu (RESERVA ATUAL=NÃO): usa ULT DIA RESERVA (última vez que apareceu na planilha)
        try:
            dt_inicio = pd.to_datetime(df_final["CAD EMPENHO"], errors='coerce', dayfirst=True)
            dt_ult = pd.to_datetime(df_final["ULT DIA RESERVA - HISTÓRICO"], errors='coerce', dayfirst=True)
            hoje = pd.Timestamp(datetime.now().date())
            res_sim = (df_final["RESERVA ATUAL"].astype(str).str.strip().str.upper() == "SIM")
            dt_fim = dt_ult.copy()
            dt_fim.loc[res_sim] = hoje  # continua em reserva → conta até hoje
            df_final["DIAS EM RESERVA - HISTÓRICO"] = (dt_fim - dt_inicio).dt.days.fillna(0).clip(lower=0).astype(int)
        except Exception as e:
            logging.getLogger(__name__).warning(f"Falha ao calcular DIAS EM RESERVA: {e}")
            df_final["DIAS EM RESERVA - HISTÓRICO"] = 0
        
        cols_moeda = ["VALOR TOTAL", "VALOR"]
        for col in cols_moeda:
            if col in df_final.columns:
                df_final[col] = df_final[col].apply(utils.formatar_real)

        df_final = self._marcar_tem_venda(df_final)

        # ── Salva cache se for um processamento completo (não override) ──
        if usar_cache and df_res_override is None and df_con_override is None:
            try:
                meta_res = self.db.get_meta("reservas_ultima_importacao", "")
                meta_con = self.db.get_meta("contratos_ultima_importacao", "")
                meta_vendas = self.db.get_meta("vendas_ultima_importacao", "")
                sig = f"R:{meta_res}|C:{meta_con}|V:{meta_vendas}"
                ok_salvo, _msg = self.db.salvar_dataframe(df_final, "cache_relatorio_final")
                if ok_salvo:
                    self.db.set_meta("relatorio_cache_linhas", str(len(df_final)))
                    self.db.set_meta("relatorio_cache_sig", sig)
                logging.getLogger(__name__).info(f"Relatório: cache salvo ({len(df_final)} linhas)")
            except Exception as e:
                logging.getLogger(__name__).warning(f"Falha ao salvar cache do relatório: {e}")

        return df_final.fillna(""), None

    def _marcar_tem_venda(self, df_final):
        """
        Marca cada linha do relatório com "TEM VENDA" = SIM/NÃO cruzando o
        EMPENHO da reserva com as vendas já importadas (Onco+ e ADM Vendas).

        OTIMIZAÇÃO: usa SQL direto para buscar empenhos distintos em vez de
        carregar o DataFrame completo de vendas (114MB) em memória.
        """
        df_final["TEM VENDA"] = "NÃO"
        try:
            conn = self.db.get_read_connection()
            # Busca apenas empenhos distintos — muito mais rápido que carregar 114MB
            set_emp_ne = set()
            set_emp_raw = set()

            try:
                rows = conn.execute(
                    "SELECT DISTINCT empenho FROM vendas WHERE empenho IS NOT NULL AND TRIM(empenho) != ''"
                ).fetchall()
                empenhos_brutos = [r[0] for r in rows if r[0]]
                if empenhos_brutos:
                    v_emp_ne = utils.normalizar_empenho_ne_vectorized(pd.Series(empenhos_brutos))
                    v_emp_raw = utils.normalizar_alfanum_vectorized(pd.Series(empenhos_brutos))
                    set_emp_ne = set(v_emp_ne[v_emp_ne != ""])
                    set_emp_raw = set(v_emp_raw[v_emp_raw != ""])
            except Exception:
                pass

            # Também busca em observacoes (fallback para vendas com extração falha)
            try:
                rows_obs = conn.execute(
                    "SELECT DISTINCT observacoes FROM vendas WHERE observacoes IS NOT NULL AND TRIM(observacoes) != ''"
                ).fetchall()
                obs_list = [r[0] for r in rows_obs if r[0]]
                if obs_list:
                    _obs_extraido = utils.extrair_dados_obs_vectorized(pd.Series(obs_list))
                    emp_obs = _obs_extraido["EMPENHO"]
                    if not emp_obs.empty:
                        v_emp_ne_obs = utils.normalizar_empenho_ne_vectorized(emp_obs)
                        v_emp_raw_obs = utils.normalizar_alfanum_vectorized(emp_obs)
                        set_emp_ne |= set(v_emp_ne_obs[v_emp_ne_obs != ""])
                        set_emp_raw |= set(v_emp_raw_obs[v_emp_raw_obs != ""])
            except Exception:
                pass

            r_emp_ne  = utils.normalizar_empenho_ne_vectorized(df_final.get("EMPENHO", pd.Series([""] * len(df_final))).fillna(""))
            r_emp_raw = utils.normalizar_alfanum_vectorized(df_final.get("EMPENHO", pd.Series([""] * len(df_final))).fillna(""))

            match_emp_ne  = (r_emp_ne != "") & r_emp_ne.isin(set_emp_ne)
            match_emp_raw = (r_emp_raw != "") & r_emp_raw.isin(set_emp_raw)

            tem_venda = match_emp_ne | match_emp_raw
            df_final["TEM VENDA"] = tem_venda.map({True: "SIM", False: "NÃO"})
        except Exception:
            logging.getLogger(__name__).warning("Falha ao carregar vendas para cruzamento TEM VENDA", exc_info=True)
        return df_final

