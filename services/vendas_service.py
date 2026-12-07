"""
Servico de vendas - importacao, filtragem, relatorios e dashboards.
"""
import gc
import re
import os
import warnings
import logging
warnings.simplefilter("ignore", FutureWarning)
warnings.simplefilter("ignore", DeprecationWarning)
from datetime import datetime, timedelta

import pandas as pd

try:
    from database import DatabaseManager
except ModuleNotFoundError:
    import sys
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    from database import DatabaseManager

from config import CAMINHOS, MAPA_CONSULTORES
from . import utils
from .fuso import serie_utc_para_brasilia

logger = logging.getLogger(__name__)


class VendasService:
    """Servico de vendas. Dependencias: db, parser (opcional), stats (opcional)."""

    def __init__(self, db, parser=None, stats=None):
        self.db = db
        self.parser = parser
        self.stats = stats

    def carregar_vendas(self, filtros=None):
        """Carrega vendas do banco de dados com filtros opcionais."""
        return self.db.carregar_vendas(filtros)

    def obter_ultima_compra_por_contrato(self, df_contratos, data_min=None):
        """
        Para cada contrato, obtém qtd e data da última compra (venda) - para cálculo de PREV. COMPRA.
        Otimizado: agrega vendas em bulk e faz merge, sem loop por contrato.

        data_min: data mínima (string YYYY-MM-DD ou datetime) para filtrar vendas.
                  Se None, carrega todas (padrão legado).
        """
        if df_contratos.empty or "contrato" not in df_contratos.columns:
            df_contratos = df_contratos.copy()
            df_contratos["_qtd_ultima_compra"] = pd.NA
            df_contratos["_data_ultima_compra"] = pd.NaT
            return df_contratos
        df_vendas = self.db.carregar_vendas()
        if data_min:
            df_vendas = df_vendas[pd.to_datetime(df_vendas["data_emissao"], errors="coerce") >= pd.to_datetime(data_min)]
        if df_vendas.empty:
            df_contratos = df_contratos.copy()
            df_contratos["_qtd_ultima_compra"] = pd.NA
            df_contratos["_data_ultima_compra"] = pd.NaT
            return df_contratos
        df = df_contratos.copy()
        df_v = df_vendas.copy()
        df_v["quantidade"] = pd.to_numeric(df_v["quantidade"], errors='coerce').fillna(0)
        df_v["data_emissao"] = pd.to_datetime(df_v["data_emissao"], errors='coerce')
        def norm_ct(s):
            if pd.isna(s): return ""
            return str(s).upper().strip().replace("CONTRATO", "").replace("CT", "").strip()
        df["_key_ct"] = df["contrato"].apply(norm_ct)
        df["_uf"] = df["uf_cliente"].astype(str).str.strip().str.upper()
        df_v["_key_ct"] = df_v["contrato"].apply(norm_ct)
        df_v["_uf"] = df_v["uf"].astype(str).str.strip().str.upper()
        df_v["_cli_upper"] = df_v["cliente"].astype(str).str.strip().str.upper()
        # Agrega vendas: última data por (key_ct, uf, cliente) e soma qtd nessa data
        idx_ult = df_v.groupby(["_key_ct", "_uf", "_cli_upper"])["data_emissao"].idxmax()
        ult_vendas = df_v.loc[idx_ult, ["_key_ct", "_uf", "_cli_upper", "data_emissao"]].copy()
        ult_vendas = ult_vendas.rename(columns={"data_emissao": "_data_max"})
        # Para cada grupo (key, uf, cliente), soma qtd de todas as linhas com essa data
        df_v_merged = df_v.merge(ult_vendas, on=["_key_ct", "_uf", "_cli_upper"])
        df_v_merged = df_v_merged[df_v_merged["data_emissao"] == df_v_merged["_data_max"]]
        agg = df_v_merged.groupby(["_key_ct", "_uf", "_cli_upper"]).agg(
            _qtd_ultima_compra=("quantidade", "sum"),
            _data_ultima_compra=("data_emissao", "first")
        ).reset_index()
        # Carrega unificações uma vez
        df_unif = self.db.listar_clientes_unificados()
        unif_map = {}  # (uf, orgao_upper) -> set(cliente_upper)
        if not df_unif.empty:
            for _, r in df_unif.iterrows():
                u = str(r["uf"] or "").strip().upper()
                a = str(r["cliente_a"] or "").strip().upper()
                b = str(r["cliente_b"] or "").strip().upper()
                for org in (a, b):
                    if org:
                        k = (u, org)
                        if k not in unif_map:
                            unif_map[k] = {a, b}
                        else:
                            unif_map[k].update({a, b})
        def clientes_ok(orgao, uf, cli_upper):
            if not orgao or not cli_upper:
                return False
            o = str(orgao).strip().upper()
            u = str(uf).strip().upper()
            equiv = unif_map.get((u, o), {o})
            return cli_upper in equiv or (o in cli_upper or cli_upper in o)
        # Agrupa 'agg' por (_key_ct, _uf) para acesso O(1) rápido
        agg_groups = {}
        for r in agg.to_dict('records'):
            k = (r["_key_ct"], r["_uf"])
            if k not in agg_groups:
                agg_groups[k] = []
            agg_groups[k].append(r)

        # Merge: para cada contrato, busca em agg_groups onde key+uf batem e cliente é equivalente
        qtd_list = []
        data_list = []
        for idx, row in df.iterrows():
            key = row["_key_ct"]
            uf = row["_uf"]
            orgao = str(row.get("orgao", "") or "").strip()
            
            candidatos = agg_groups.get((key, uf), [])
            if not candidatos:
                qtd_list.append(pd.NA)
                data_list.append(pd.NaT)
                continue
                
            ok_candidatos = []
            for c in candidatos:
                if clientes_ok(orgao, uf, c["_cli_upper"]):
                    ok_candidatos.append(c)
                    
            if not ok_candidatos and orgao:
                orgao_up = orgao.upper()
                for c in candidatos:
                    if orgao_up in c["_cli_upper"]:
                        ok_candidatos.append(c)
                        
            if not ok_candidatos:
                qtd_list.append(pd.NA)
                data_list.append(pd.NaT)
                continue
                
            best = max(ok_candidatos, key=lambda c: c["_data_ultima_compra"])
            qtd_list.append(best["_qtd_ultima_compra"])
            data_list.append(best["_data_ultima_compra"])
            
        df["_qtd_ultima_compra"] = qtd_list
        df["_data_ultima_compra"] = data_list
        df.drop(columns=["_key_ct", "_uf"], errors="ignore", inplace=True)
        return df

    def calcular_cmm_mat_contratos(self, df_contratos, data_min=None, df_vendas=None):
        """Calcula consumo médio mensal (Moving Annual Total) para contratos.

        data_min: data mínima (string YYYY-MM-DD) para filtrar vendas históricas.
                  Se None, carrega todas (padrão legado).
        df_vendas: DataFrame de vendas pré-carregado (evita recarregar do banco).
                   Se None, carrega automaticamente.
        """
        if df_contratos is None or df_contratos.empty:
            df = (df_contratos.copy() if df_contratos is not None else pd.DataFrame())
            df["_cons_mes_mat"] = 0.0
            df["_tem_venda_item"] = False
            return df
        obrig = {"contrato", "descricao", "laboratorio", "orgao", "uf_cliente"}
        if not obrig.issubset(set(df_contratos.columns)):
            df = df_contratos.copy()
            df["_cons_mes_mat"] = 0.0
            df["_tem_venda_item"] = False
            return df
        if df_vendas is not None:
            df_vendas = df_vendas.copy()
        else:
            df_vendas = self.db.carregar_vendas()
        if df_vendas is None or df_vendas.empty:
            df = df_contratos.copy()
            df["_cons_mes_mat"] = 0.0
            df["_tem_venda_item"] = False
            return df
        if data_min:
            df_vendas = df_vendas[pd.to_datetime(df_vendas["data_emissao"], errors="coerce") >= pd.to_datetime(data_min)]
        if df_vendas.empty:
            df = df_contratos.copy()
            df["_cons_mes_mat"] = 0.0
            df["_tem_venda_item"] = False
            return df
        df = df_contratos.copy()
        dv = df_vendas.copy()
        dv["quantidade"] = pd.to_numeric(dv.get("quantidade"), errors="coerce").fillna(0.0)
        dv["data_emissao"] = pd.to_datetime(dv.get("data_emissao"), errors="coerce")
        dv = dv.dropna(subset=["data_emissao"])
        dv = dv[dv["quantidade"] > 0]  # exclui devoluções (consistente com web)
        def norm_ct(s):
            if pd.isna(s):
                return ""
            return str(s).upper().strip().replace("CONTRATO", "").replace("CT", "").strip()

        # Chave "nome + dosagem" (mesma técnica do modo Consolidado do CMM) usada
        # para CASAR produto entre contrato e venda (01/07/2026). Antes o join
        # usava o texto cru (.str.upper().str.strip()), então uma venda com
        # contrato preenchido corretamente mas com grafia levemente diferente do
        # produto (ex.: "REVOLADE 50 MG C/ 14 COMPR. REV." na venda vs "REVOLADE
        # 50 MG C  14 COMPR. REV." no contrato) NUNCA batia com nenhum contrato —
        # a venda ficava com CMM=0 pra aquele contrato mesmo tendo o número do
        # contrato certinho. A chave nome+dosagem ignora essa pontuação.
        def _chave_nome_dosagem(s, max_tokens=3):
            if pd.isna(s) or not str(s).strip():
                return ""
            t = re.sub(r"[^\w\s]", " ", str(s).upper())
            t = re.sub(r"\s+", " ", t).strip()
            tokens = t.split()
            merged = []
            i = 0
            unidades = re.compile(r"^(MG|ML|MCG|G|UI|IU|MEQ|MMOL)$")
            sufixo_unidade = re.compile(r"(MG|ML|MCG|G|UI|IU)$", re.I)
            while i < len(tokens) and len(merged) < max_tokens:
                tok = tokens[i]
                if re.match(r"^\d+$", tok):
                    nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                    if unidades.match(nxt):
                        merged.append(tok + nxt); i += 2
                    elif re.match(r"^\d", nxt) and sufixo_unidade.search(nxt):
                        merged.append(tok + nxt); i += 2
                    else:
                        break
                elif re.match(r"^\d", tok):
                    if sufixo_unidade.search(tok):
                        merged.append(tok); i += 1
                    else:
                        break
                else:
                    merged.append(tok); i += 1
            return " ".join(merged)

        df["_key_ct"] = df["contrato"].apply(norm_ct)
        df["_uf"] = df["uf_cliente"].astype(str).str.strip().str.upper()
        df["_orgao_upper"] = df["orgao"].astype(str).str.strip().str.upper()
        df["_prod_upper"] = df["descricao"].astype(str).str.strip().str.upper().apply(_chave_nome_dosagem)
        df["_lab_upper"] = df["laboratorio"].astype(str).str.strip().str.upper()
        dv["_key_ct"] = dv.get("contrato").apply(norm_ct)
        dv["_uf"] = dv.get("uf").astype(str).str.strip().str.upper()
        dv["_cli_upper"] = dv.get("cliente").astype(str).str.strip().str.upper()
        dv["_prod_upper"] = dv.get("produto").astype(str).str.strip().str.upper().apply(_chave_nome_dosagem)
        dv["_lab_upper"] = dv.get("laboratorio").astype(str).str.strip().str.upper()
        hoje = pd.Timestamp.now()
        dv = dv[dv["data_emissao"] <= hoje]

        unif_map = self.db.carregar_mapa_equiv_clientes()

        # ── Vendas SEM contrato preenchido (01/07/2026) ─────────────────────
        # Alguns arquivos de origem (ex.: relatórios de período simples) não
        # trazem contrato/empenho/observação alguma — não é falha de extração,
        # o dado não veio na planilha. Toda compra pública, porém, ocorre por
        # ALGUM contrato/ata vigente; a pedido do usuário, em vez de descartar
        # essas vendas do CMM por contrato (o que subestima o consumo real),
        # elas são atribuídas aos contratos vigentes do mesmo UF+cliente
        # (equivalente)+produto+laboratório: se há 1 só candidato, vai inteira
        # para ele; se há mais de um (ambíguo — não dá pra saber qual contrato
        # específico foi usado), a quantidade é DIVIDIDA igualmente entre eles,
        # de forma que a soma total continue batendo com a venda real.
        dv_sem_ct = dv[dv["_key_ct"] == ""].copy()
        dv = dv[dv["_key_ct"] != ""]

        if not dv_sem_ct.empty:
            # _chave_nome_dosagem já definida acima (usada também no _prod_upper
            # de df/dv) -- aqui é reaplicada sobre o texto cru (descricao/produto,
            # não o _prod_upper já normalizado) só por clareza/robustez.
            df_prod_norm = df["descricao"].apply(_chave_nome_dosagem)
            dv_sem_ct_prod_norm = dv_sem_ct["produto"].apply(_chave_nome_dosagem)

            # Candidatos elegíveis para receber a venda ambígua (01/07/2026):
            # restringe a contratos com SALDO > 0 (ainda têm o que entregar).
            # Antes, TODOS os contratos históricos do mesmo UF+cliente+produto+lab
            # entravam como candidato -- inclusive contratos de anos atrás já
            # zerados/encerrados -- diluindo a quantidade entre dezenas de
            # contratos "mortos" e, pior, fazendo vários contratos ativos
            # diferentes mostrarem o MESMO CMM (porque a fração de um contrato
            # zerado não reflete consumo real dele, e sim ruído). Um contrato
            # com saldo=0 não pode ter recebido mais entrega -- não é candidato
            # plausível pra uma venda nova sem contrato identificado. Se NENHUM
            # candidato do grupo tiver saldo>0 (ex.: todos encerrados), usa-se
            # todos mesmo assim -- para não perder a venda (soma continua batendo).
            candidatos_por_grupo = {}
            candidatos_por_grupo_todos = {}
            df_dedup = df[["_key_ct", "_uf", "_orgao_upper", "_prod_upper", "_lab_upper"]].copy()
            df_dedup["_prod_norm"] = df_prod_norm
            if "saldo" in df.columns:
                df_dedup["_saldo_num"] = pd.to_numeric(df["saldo"], errors="coerce").fillna(0.0)
            else:
                df_dedup["_saldo_num"] = 0.0
            for _, r in df_dedup.drop_duplicates().iterrows():
                equivalentes = {r["_orgao_upper"]} | unif_map.get((r["_uf"], r["_orgao_upper"]), set())
                candidato = (r["_key_ct"], r["_orgao_upper"], r["_prod_upper"])
                for cli_eq in equivalentes:
                    chave_grupo = (r["_uf"], str(cli_eq).strip().upper(), r["_prod_norm"], r["_lab_upper"])
                    candidatos_por_grupo_todos.setdefault(chave_grupo, []).append(candidato)
                    if r["_saldo_num"] > 0:
                        candidatos_por_grupo.setdefault(chave_grupo, []).append(candidato)
            # Fallback: grupos sem NENHUM candidato de saldo>0 usam a lista completa
            for chave_grupo, candidatos in candidatos_por_grupo_todos.items():
                candidatos_por_grupo.setdefault(chave_grupo, candidatos)

            dv_sem_ct = dv_sem_ct.copy()
            dv_sem_ct["_prod_norm"] = dv_sem_ct_prod_norm

            # Match por QUANTIDADE EXATA contra empenhos da Reserva (01/07/2026):
            # antes de ratear entre TODOS os candidatos, verifica se a Reserva
            # (cache_reservas) tem um empenho pendente com a MESMA quantidade
            # exata em APENAS UM dos contratos candidatos -- nesse caso, a venda
            # não é realmente ambígua (é o mesmo empenho, só que a nota fiscal
            # não trouxe o número do contrato); a quantidade INTEIRA vai pra esse
            # contrato, sem ratear. Se 0 ou 2+ contratos batem a mesma
            # quantidade, mantém o rateio proporcional (comportamento anterior).
            qtd_unica_por_grupo = {}
            try:
                dr = self.db.carregar_dataframe("cache_reservas")
            except Exception:
                dr = None
            if dr is not None and not dr.empty and {"CONTRATO", "UF CONTRATO", "CLIENTE CONTRATO",
                                                      "PRODUTO", "INDUSTRIA", "QTD"}.issubset(dr.columns):
                dr = dr.copy()
                dr["_key_ct"] = dr["CONTRATO"].apply(norm_ct)
                dr["_uf"] = dr["UF CONTRATO"].astype(str).str.strip().str.upper()
                dr["_orgao_upper"] = dr["CLIENTE CONTRATO"].astype(str).str.strip().str.upper()
                dr["_prod_norm"] = dr["PRODUTO"].astype(str).str.strip().str.upper().apply(_chave_nome_dosagem)
                dr["_lab_upper"] = dr["INDUSTRIA"].astype(str).str.strip().str.upper()
                dr["_qtd"] = pd.to_numeric(dr["QTD"], errors="coerce")
                dr = dr.dropna(subset=["_qtd"])
                dr = dr[dr["_qtd"] > 0]
                for (uf, cli, prod, lab, qtd), grp in dr.groupby(
                    ["_uf", "_orgao_upper", "_prod_norm", "_lab_upper", "_qtd"]
                ):
                    contratos_dessa_qtd = set(grp["_key_ct"]) - {""}
                    if contratos_dessa_qtd:
                        qtd_unica_por_grupo.setdefault((uf, cli, prod, lab), {})[qtd] = contratos_dessa_qtd

            # Agrupa vendas ambíguas em "lotes" (mesma UF+cliente+produto+lab
            # +data de emissão) (01/07/2026): uma entrega real costuma vir
            # fracionada em várias linhas de NF (ex.: 560 unidades em 6 linhas
            # de 20/118/110/112/105/95) -- comparar linha a linha contra a
            # quantidade do empenho da Reserva nunca bateria. Soma-se a
            # quantidade do lote inteiro antes de comparar.
            dv_sem_ct["_lote"] = list(zip(
                dv_sem_ct["_uf"], dv_sem_ct["_cli_upper"], dv_sem_ct["_prod_norm"],
                dv_sem_ct["_lab_upper"], dv_sem_ct["data_emissao"],
            ))
            soma_lote = dv_sem_ct.groupby("_lote")["quantidade"].transform("sum")

            linhas_expandidas = []
            for idx, row in dv_sem_ct.iterrows():
                chave_grupo = (row["_uf"], row["_cli_upper"], row["_prod_norm"], row["_lab_upper"])
                candidatos = candidatos_por_grupo.get(chave_grupo)
                if not candidatos:
                    continue

                # Tenta match exato por quantidade (do LOTE, não da linha
                # isolada) antes do rateio proporcional.
                mapa_qtd = qtd_unica_por_grupo.get(chave_grupo, {})
                contratos_batendo_qtd = mapa_qtd.get(soma_lote.loc[idx])
                candidatos_validos_todos = candidatos_por_grupo_todos.get(chave_grupo, [])
                if contratos_batendo_qtd:
                    candidatos_match = [
                        c for c in candidatos_validos_todos if c[0] in contratos_batendo_qtd
                    ]
                    if len(candidatos_match) == 1:
                        key_ct, orgao_upper, prod_upper = candidatos_match[0]
                        nova = row.copy()
                        nova["_key_ct"] = key_ct
                        nova["_cli_upper"] = orgao_upper
                        nova["_prod_upper"] = prod_upper
                        linhas_expandidas.append(nova)
                        continue

                n = len(candidatos)
                qtd_dividida = row["quantidade"] / n
                for key_ct, orgao_upper, prod_upper in candidatos:
                    nova = row.copy()
                    nova["quantidade"] = qtd_dividida
                    nova["_key_ct"] = key_ct
                    nova["_cli_upper"] = orgao_upper
                    nova["_prod_upper"] = prod_upper
                    linhas_expandidas.append(nova)
            if linhas_expandidas:
                dv_expandida = pd.DataFrame(linhas_expandidas).drop(columns=["_prod_norm"], errors="ignore")
                dv = pd.concat([dv, dv_expandida], ignore_index=True)

        chaves = ["_key_ct", "_uf", "_cli_upper", "_prod_upper", "_lab_upper"]
        max_dates = dv.groupby(chaves, as_index=False)["data_emissao"].max().rename(columns={"data_emissao": "_max_date"})
        dv_m = dv.merge(max_dates, on=chaves, how="inner")
        dv_m["_data_inicio"] = dv_m["_max_date"] - pd.Timedelta(days=365)
        mask = (dv_m["data_emissao"] >= dv_m["_data_inicio"]) & (dv_m["data_emissao"] <= dv_m["_max_date"])
        dv_mat = dv_m[mask]
        # ── Gap-aware CMM ────────────────────────────────────────────────────────
        # Critério único (desktop e web):
        #   gap ≤ 365 dias → MAT/12  (total janela 12m ÷ 12)
        #   gap > 365 dias → MÉDIA ATIVA (total histórico ÷ meses com entrega)
        # Em compras públicas o consumo é irregular (um empenho/entrega cobre vários
        # meses), então MAT/12 suaviza o lote. Para contratos parados (> 1 ano sem
        # compra), a média ativa reflete o consumo real do período ativo.
        consumo = dv_mat.groupby(chaves, as_index=False)["quantidade"].sum().rename(columns={"quantidade": "_qtd_mat"})
        consumo = consumo.merge(max_dates[chaves + ["_max_date"]], on=chaves, how="left")
        gap_dias = (pd.Timestamp.now() - consumo["_max_date"]).dt.days.fillna(999)
        mask_gap = gap_dias > 365

        # Métricas all-time para o gap-aware
        dv["_mes"] = dv["data_emissao"].dt.to_period("M")
        dv_all_agg = dv.groupby(chaves, as_index=False).agg(
            _total_all=("quantidade", "sum"),
            _n_meses=("_mes", "nunique"),
        )
        consumo = consumo.merge(dv_all_agg[chaves + ["_total_all", "_n_meses"]], on=chaves, how="left")
        consumo["_n_meses"] = consumo["_n_meses"].clip(lower=1)

        consumo["_cons_mes_mat"] = (
            consumo["_total_all"] / consumo["_n_meses"]
        ).where(mask_gap, consumo["_qtd_mat"] / 12.0)

        consumo["_cmm_metodo"] = pd.Series("MÉDIA ATIVA", index=consumo.index).where(mask_gap, "MAT/12")
        consumo["_cmm_meses"] = consumo["_n_meses"].fillna(0).astype(int)
        consumo["_cmm_total"] = consumo["_total_all"].where(mask_gap, consumo["_qtd_mat"].fillna(0))
        consumo["_cmm_data_max"] = consumo["_max_date"].dt.strftime("%Y-%m-%d")
        consumo["_cmm_data_max"] = consumo["_cmm_data_max"].where(consumo["_cmm_data_max"].notna(), None)
        consumo.drop(columns=["_qtd_mat", "_total_all", "_n_meses", "_max_date"], inplace=True, errors="ignore")
        # unif_map já carregado acima (usado também na redistribuição de vendas sem contrato)
        # Converte para upper/longo (formato esperado pelo código abaixo)
        df["_cli_equiv"] = df.apply(
            lambda r: list(unif_map.get((r["_uf"], r["_orgao_upper"]), {r["_orgao_upper"]})),
            axis=1
        )
        df = df.reset_index(drop=False).rename(columns={"index": "_row_id"})
        df_exp = df.explode("_cli_equiv").rename(columns={"_cli_equiv": "_cli_upper"})
        df_exp["_cli_upper"] = df_exp["_cli_upper"].astype(str).str.strip().str.upper()
        df_exp = df_exp.merge(max_dates[chaves + ["_max_date"]], on=chaves, how="left")
        has_any_match = df_exp["_max_date"].notna().groupby(df_exp["_row_id"]).any()
        META_COLS = ["_cons_mes_mat", "_cmm_meses", "_cmm_total", "_cmm_data_max", "_cmm_metodo"]
        cols_disponiveis = [c for c in chaves + META_COLS if c in consumo.columns]
        df_exp = df_exp.merge(consumo[cols_disponiveis], on=chaves, how="left")
        cmm = df_exp.groupby("_row_id")["_cons_mes_mat"].max().fillna(0.0)
        df["_cons_mes_mat"] = df["_row_id"].map(cmm).astype(float)
        df["_tem_venda_item"] = df["_row_id"].map(has_any_match).fillna(False).astype(bool)

        # Propaga metadados do CMM via first() por row_id
        for meta_c in ["_cmm_meses", "_cmm_total", "_cmm_metodo"]:
            if meta_c in df_exp.columns:
                val = df_exp.groupby("_row_id")[meta_c].first()
                df[meta_c] = df["_row_id"].map(val)
        if "_cmm_data_max" in df_exp.columns:
            df["_cmm_data_max"] = df["_row_id"].map(
                df_exp.groupby("_row_id")["_cmm_data_max"].first()
            )

        # ─── FALLBACK: preenche linhas que ficaram com CMM=0 (matching estrito falhou) ───
        # Roda SEMPRE por linha (não só quando todo o conjunto é zero). Usa uma chave mais
        # frouxa, porém ainda POR PRODUTO (contrato+UF+produto), ignorando cliente e
        # laboratório — que são as causas mais comuns de não-casamento (grafia/unificação).
        # Manter o produto na chave evita somar volumes de produtos diferentes do mesmo
        # contrato (o que inflaria o CMM). Mesmo critério de divisão do principal (/12).
        mask_zero_main = df["_cons_mes_mat"].isna() | (df["_cons_mes_mat"] <= 0.0)
        if mask_zero_main.any():
            chaves_fb = ["_key_ct", "_uf", "_prod_upper"]
            max_dates_s = dv.groupby(chaves_fb, as_index=False)["data_emissao"].max().rename(columns={"data_emissao": "_max_date"})
            dv_s = dv.merge(max_dates_s, on=chaves_fb, how="inner")
            dv_s["_data_inicio"] = dv_s["_max_date"] - pd.Timedelta(days=365)
            mask_s = (dv_s["data_emissao"] >= dv_s["_data_inicio"]) & (dv_s["data_emissao"] <= dv_s["_max_date"])
            dv_s = dv_s[mask_s]
            if not dv_s.empty:
                consumo_s = dv_s.groupby(chaves_fb, as_index=False)["quantidade"].sum().rename(columns={"quantidade": "_qtd_mat"})
                # Gap-aware no fallback também
                consumo_s = consumo_s.merge(max_dates_s[chaves_fb + ["_max_date"]], on=chaves_fb, how="left")
                gap_s = (pd.Timestamp.now() - consumo_s["_max_date"]).dt.days.fillna(999)
                mask_gap_s = gap_s > 365
                dv["_mes"] = dv["data_emissao"].dt.to_period("M")
                dv_all_s = dv.groupby(chaves_fb, as_index=False).agg(
                    _total_all=("quantidade", "sum"),
                    _n_meses=("_mes", "nunique"),
                )
                consumo_s = consumo_s.merge(dv_all_s[chaves_fb + ["_total_all", "_n_meses"]], on=chaves_fb, how="left")
                consumo_s["_n_meses"] = consumo_s["_n_meses"].clip(lower=1)
                consumo_s["_cons_mes_mat"] = (
                    consumo_s["_total_all"] / consumo_s["_n_meses"]
                ).where(mask_gap_s, consumo_s["_qtd_mat"] / 12.0)
                consumo_s.drop(columns=["_qtd_mat", "_total_all", "_n_meses", "_max_date"], inplace=True, errors="ignore")
                df_fb = df.merge(
                    consumo_s[chaves_fb + ["_cons_mes_mat"]],
                    on=chaves_fb, how="left", suffixes=("", "_fb"),
                )
                fb_col = "_cons_mes_mat_fb" if "_cons_mes_mat_fb" in df_fb.columns else "_cons_mes_mat"
                fb_vals = pd.to_numeric(df_fb[fb_col], errors="coerce").fillna(0.0).values
                apply_mask = mask_zero_main.values & (fb_vals > 0)
                if apply_mask.any():
                    df.loc[df.index[apply_mask], "_cons_mes_mat"] = fb_vals[apply_mask]
                    df.loc[df.index[apply_mask], "_tem_venda_item"] = True

        df.drop(columns=["_row_id", "_cli_equiv", "_key_ct", "_uf", "_orgao_upper", "_prod_upper", "_lab_upper"], errors="ignore", inplace=True)
        return df
        
    def calcular_cmm_historico_web(self, df_contratos: pd.DataFrame, df_vendas: pd.DataFrame = None) -> pd.DataFrame:
        """CMM histórico por cliente+produto — usado pelo endpoint web.

        Chave de matching: (UF, cliente_norm[:40], drug_key)
        onde drug_key = primeiros 2 tokens significativos do produto
        (nome + dosagem, ex: "REVOLADE 50MG", "JAKAVI 15MG").

        Isso resolve dois problemas:
        1. Variações de grafia entre contratos e vendas (ex: "50 MG C/" vs "50 MG C")
        2. Múltiplos contratos do mesmo produto/cliente → mesmo CMM histórico

        CMM = total_qty_entregue / nº_meses_distintos_com_entrega
        → gaps entre contratos (período no concorrente) são naturalmente ignorados.

        Colunas adicionadas:
            _cons_mes_mat, _cmm_meses, _cmm_total, _cmm_data_max, _tem_venda_item
        """
        import re as _re

        df = df_contratos.copy()
        df["_cons_mes_mat"]   = 0.0
        df["_cmm_meses"]      = 0
        df["_cmm_total"]      = 0.0
        df["_cmm_data_max"]   = None
        df["_tem_venda_item"] = False

        if df.empty:
            return df

        if df_vendas is None:
            df_vendas = self.db.carregar_vendas()
        if df_vendas is None or df_vendas.empty:
            return df

        def _drug_key(s, max_tokens=3):
            """Extrai chave nome+dosagem do produto para matching cross-contrato.

            Regras (em ordem):
            - Número puro + unidade (50 MG) → dosagem: une como 50MG
            - Número puro + token que começa com dígito e termina em unidade (0 05MG)
              → decimal após remoção de vírgula: une como 005MG
            - Número puro sem unidade (63, 60, 28) → contagem de comprimidos → PARA
            - Token começando com dígito + sufixo de unidade (20MG, 150MG) → dosagem
            - Token começando com dígito sem unidade (63CPR) → código de pack → PARA
            - Máximo 3 tokens: captura nome + sub-tipo (LAR, NEORAL) + dosagem

            Exemplos:
              'REVOLADE 50 MG C/ 14 COMPR.' → 'REVOLADE 50MG C'
              'REVOLADE 50 MG C  14 COMPR.' → 'REVOLADE 50MG C'  (idem ← match ✓)
              'SANDOSTATIN LAR 20MG ...'    → 'SANDOSTATIN LAR 20MG'
              'SANDOSTATIN LAR 30MG ...'    → 'SANDOSTATIN LAR 30MG'  (separado ✓)
              'KISQALI 200MG 63CPR REV'     → 'KISQALI 200MG'          (para no CPR)
              'KISQALI 200 MG 63 COMP REC'  → 'KISQALI 200MG'          (para no 63)
              'SANDOSTATIN 0,05MG ...'      → 'SANDOSTATIN 005MG'
            """
            if pd.isna(s) or not str(s).strip():
                return ""
            t = _re.sub(r"[^\w\s]", " ", str(s).upper())
            t = _re.sub(r"\s+", " ", t).strip()
            tokens = t.split()
            merged = []
            i = 0
            UNITS = _re.compile(r"^(MG|ML|MCG|G|UI|IU|MEQ|MMOL)$")
            UNIT_SUFFIX = _re.compile(r"(MG|ML|MCG|G|UI|IU)$", _re.I)
            while i < len(tokens) and len(merged) < max_tokens:
                tok = tokens[i]
                if _re.match(r"^\d+$", tok):       # número puro
                    nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
                    if UNITS.match(nxt):
                        merged.append(tok + nxt)   # 50 + MG → 50MG
                        i += 2
                    elif _re.match(r"^\d", nxt) and UNIT_SUFFIX.search(nxt):
                        merged.append(tok + nxt)   # 0 + 05MG → 005MG (decimal)
                        i += 2
                    else:
                        break                      # 63, 28, 60 = pack → para
                elif _re.match(r"^\d", tok):       # começa com dígito: 20MG, 63CPR
                    if UNIT_SUFFIX.search(tok):
                        merged.append(tok)         # 20MG → dosagem ✓
                        i += 1
                    else:
                        break                      # 63CPR → para
                else:
                    merged.append(tok)
                    i += 1
            return " ".join(merged)

        def _norm_cli(s):
            """Normaliza cliente: upper, sem pontuação, primeiros 40 chars."""
            if pd.isna(s):
                return ""
            return _re.sub(r"[^\w\s]", "", str(s).upper().strip())[:40]

        dv = df_vendas.copy()
        dv["quantidade"]   = pd.to_numeric(dv.get("quantidade"), errors="coerce").fillna(0)
        dv["data_emissao"] = pd.to_datetime(dv.get("data_emissao"), errors="coerce")
        dv = dv.dropna(subset=["data_emissao"])
        dv = dv[dv["quantidade"] > 0]   # exclui devoluções
        dv["_uf"]   = dv["uf"].astype(str).str.strip().str.upper()
        dv["_cli"]  = dv["cliente"].apply(_norm_cli)
        dv["_key"]  = dv["produto"].apply(_drug_key)
        dv["_mes"]  = dv["data_emissao"].dt.to_period("M")

        # ── Expande vendas com clientes unificados ────────────────────────────
        # Carrega todas as equivalências de uma vez e, para cada venda cujo cliente
        # tem um equivalente cadastrado, adiciona uma linha extra com o nome alternativo.
        # Isso garante que contratos de "SECR DE SAUDE" encontrem vendas de "FUNDO
        # ESTADUAL" (e vice-versa) no nível 1 (UF + cliente + drug_key).
        try:
            equiv_map = self.db.carregar_mapa_equiv_clientes(norm_fn=_norm_cli)
            if equiv_map:
                # Para cada linha de venda que tem equivalentes, duplica com o nome alternativo
                extras = []
                for _, row_dv in dv.iterrows():
                    alts = equiv_map.get((row_dv["_uf"], row_dv["_cli"]), set())
                    for alt_cli in alts:
                        new_row = row_dv.copy()
                        new_row["_cli"] = alt_cli
                        extras.append(new_row)
                if extras:
                    dv = pd.concat([dv, pd.DataFrame(extras)], ignore_index=True)
        except Exception:
            pass  # sem equivalências ou DB indisponível → segue sem expansão

        # ── Nível 1: UF + cliente + drug_key ─────────────────────────────────
        hist1 = (
            dv.groupby(["_uf", "_cli", "_key"])
            .agg(_total=("quantidade", "sum"), _meses=("_mes", "nunique"), _dt=("data_emissao", "max"))
            .reset_index()
        )
        # Gap-aware: MAT/12 se gap ≤ 365, MÉDIA ATIVA se gap > 365
        hist1_gap = (pd.Timestamp.now() - hist1["_dt"]).dt.days.fillna(999)
        mask_gap1 = hist1_gap > 365
        # Soma na janela de 12 meses antes da última compra
        h1_dt = hist1[["_uf", "_cli", "_key", "_dt"]].copy()
        h1_12m = dv.merge(h1_dt, on=["_uf", "_cli", "_key"], how="inner")
        h1_12m = h1_12m[
            (h1_12m["data_emissao"] >= h1_12m["_dt"] - pd.Timedelta(days=365))
            & (h1_12m["data_emissao"] <= h1_12m["_dt"])
        ]
        mat1 = h1_12m.groupby(["_uf", "_cli", "_key"])["quantidade"].sum().reset_index().rename(columns={"quantidade": "_total_12m"})
        hist1 = hist1.merge(mat1, on=["_uf", "_cli", "_key"], how="left").fillna({"_total_12m": 0.0})

        hist1["_cmm"] = (hist1["_total"] / hist1["_meses"].clip(lower=1)).where(
            mask_gap1, hist1["_total_12m"] / 12.0
        )
        hist1["_cmm_metodo"] = pd.Series("MÉDIA ATIVA", index=hist1.index).where(mask_gap1, "MAT/12")

        # ── Nível 2 (fallback): UF + drug_key (ignora nome do cliente) ───────
        hist2 = (
            dv.groupby(["_uf", "_key"])
            .agg(_total=("quantidade", "sum"), _meses=("_mes", "nunique"), _dt=("data_emissao", "max"))
            .reset_index()
        )
        hist2_gap = (pd.Timestamp.now() - hist2["_dt"]).dt.days.fillna(999)
        mask_gap2 = hist2_gap > 365
        h2_dt = hist2[["_uf", "_key", "_dt"]].copy()
        h2_12m = dv.merge(h2_dt, on=["_uf", "_key"], how="inner")
        h2_12m = h2_12m[
            (h2_12m["data_emissao"] >= h2_12m["_dt"] - pd.Timedelta(days=365))
            & (h2_12m["data_emissao"] <= h2_12m["_dt"])
        ]
        mat2 = h2_12m.groupby(["_uf", "_key"])["quantidade"].sum().reset_index().rename(columns={"quantidade": "_total_12m"})
        hist2 = hist2.merge(mat2, on=["_uf", "_key"], how="left").fillna({"_total_12m": 0.0})

        hist2["_cmm"] = (hist2["_total"] / hist2["_meses"].clip(lower=1)).where(
            mask_gap2, hist2["_total_12m"] / 12.0
        )
        hist2["_cmm_metodo"] = pd.Series("MÉDIA ATIVA", index=hist2.index).where(mask_gap2, "MAT/12")

        # Prepara chaves nos contratos
        df["_uf"]  = df["uf_cliente"].astype(str).str.strip().str.upper()
        df["_cli"] = df["orgao"].apply(_norm_cli)
        df["_key"] = df["descricao"].apply(_drug_key)

        # Merge nível 1
        df = df.merge(
            hist1[["_uf", "_cli", "_key", "_total", "_meses", "_dt", "_cmm", "_cmm_metodo"]],
            on=["_uf", "_cli", "_key"], how="left"
        )
        # Merge nível 2 para fallback
        df = df.merge(
            hist2[["_uf", "_key", "_total", "_meses", "_dt", "_cmm", "_cmm_metodo"]],
            on=["_uf", "_key"], how="left", suffixes=("", "_fb")
        )

        # Escolhe melhor resultado: nível 1 preferido, nível 2 se nível 1 vazio
        has1 = df["_cmm"].notna()
        has2 = df["_cmm_fb"].notna()

        df["_cons_mes_mat"]   = df["_cmm"].where(has1, df["_cmm_fb"].where(has2, 0.0)).fillna(0.0)
        df["_cmm_meses"]      = df["_meses"].where(has1, df["_meses_fb"].where(has2, 0)).fillna(0).astype(int)
        df["_cmm_total"]      = df["_total"].where(has1, df["_total_fb"].where(has2, 0.0)).fillna(0.0)
        df["_cmm_metodo"]     = df["_cmm_metodo"].where(has1, df["_cmm_metodo_fb"].where(has2, None))
        df["_tem_venda_item"] = has1 | has2

        dt_col = df["_dt"].where(has1, df["_dt_fb"].where(has2, pd.NaT))
        df["_cmm_data_max"] = pd.to_datetime(dt_col, errors="coerce").dt.strftime("%Y-%m-%d")
        df["_cmm_data_max"] = df["_cmm_data_max"].where(df["_cmm_data_max"].notna(), None)

        df.drop(columns=["_uf", "_cli", "_key",
                          "_total", "_meses", "_dt", "_cmm",
                          "_total_fb", "_meses_fb", "_dt_fb", "_cmm_fb",
                          "_cmm_metodo_fb", "_total_12m"],
                errors="ignore", inplace=True)
        return df

    def buscar_vendas_por_termo(self, termo, contrato=None):
        """Busca vendas em todo o banco por um termo específico."""
        return self.db.buscar_vendas_por_termo(termo, contrato)

    def reprocessar_empenhos_observacoes(self, apenas_pendentes=False):
        """
        Re-extrai EMPENHO, MODALIDADE e CONTRATO de "observacoes" (OBS DA NOTA)
        para as vendas já importadas, usando a extração compartilhada em
        services.utils.extrair_dados_obs — a mesma aplicada nas importações
        novas. Corrige tanto registros nunca extraídos quanto registros
        extraídos por versões antigas da regra (ex.: CONTRATO que "vazou"
        para dentro do endereço de entrega quando a OBS não tinha o
        separador " - " antes do próximo rótulo).

        apenas_pendentes: se True, mantém o comportamento antigo (só processa
                          onde empenho está vazio). Se False (padrão), roda em
                          TODAS as vendas com observacoes preenchida e só
                          grava quando o valor extraído realmente muda —
                          então é seguro rodar quantas vezes quiser.
        """
        conn = self.db.get_connection()
        cursor = conn.cursor()

        query = "SELECT id, empenho, modalidade, contrato, observacoes FROM vendas WHERE observacoes IS NOT NULL AND observacoes != ''"
        if apenas_pendentes:
            query += " AND (empenho IS NULL OR empenho = '')"
        cursor.execute(query)
        rows = cursor.fetchall()

        if not rows:
            return {"ok": True, "verificados": 0, "atualizados": 0, "mensagem": "Nenhum registro com observações para processar."}

        atualizados = 0
        for row_id, emp_atual, mod_atual, ct_atual, obs in rows:
            emp_novo, mod_novo, ct_novo = utils.extrair_dados_obs(obs)

            emp_atual = (emp_atual or "").strip()
            mod_atual = (mod_atual or "").strip()
            ct_atual  = (ct_atual or "").strip()

            if emp_novo != emp_atual or mod_novo != mod_atual or ct_novo != ct_atual:
                cursor.execute(
                    "UPDATE vendas SET empenho = ?, modalidade = ?, contrato = ? WHERE id = ?",
                    (emp_novo or None, mod_novo or None, ct_novo or None, row_id)
                )
                atualizados += 1

        conn.commit()

        # A cache em memória de carregar_vendas() (database.py) só se invalida
        # sozinha quando COUNT(*)/MAX(rowid) mudam — como aqui fazemos apenas
        # UPDATE (sem inserir/remover linhas), essa assinatura não muda e a
        # cache ficaria servindo empenho/contrato antigos. Força a invalidação.
        if atualizados:
            self.db._vendas_cache_df = None
            self.db._vendas_cache_sig = None

        return {
            "ok": True,
            "verificados": len(rows),
            "atualizados": atualizados,
            "mensagem": f"{atualizados} de {len(rows)} vendas corrigidas com a extração atualizada de EMPENHO/MODALIDADE/CONTRATO.",
        }

    def importar_arquivos_vendas(self, callback_status=None, forcar_reimportar=False):
        """
        Lê arquivos da pasta Onco+, normaliza colunas e salva no banco.
        Implementa lógica de Importação Segura (Deduplicação via Hash).

        forcar_reimportar: se True, ignora o histórico e reprocessa todos os arquivos
                           (usado quando o usuário apaga os dados de venda manualmente).
        Retorna (sucesso: bool, mensagem: str)
        """
        base = CAMINHOS["BASE"]
        pasta = base / "Onco+"
        if not pasta.exists() or not pasta.is_dir():
            return False, "Pasta 'Onco+' não encontrada."
            
        arquivos_processados = 0
        arquivos_ignorados = 0
        total_registros = 0
        erros = []
        
        # Carrega hashes existentes para deduplicação em memória (Importação Segura)
        try:
            hashes_existentes = self.db.get_all_hashes()
        except Exception as e:
            logging.warning(f"Falha ao carregar hashes: {e}. Usando deduplicação parcial.")
            hashes_existentes = set()
            
        lista_arquivos = [f for f in os.listdir(str(pasta)) if os.path.isfile(os.path.join(str(pasta), f)) and not f.startswith('~$')]
        
        # --- ESTRATÉGIA DE PRIORIDADE DO ADM VENDAS ---
        # Separa arquivos em Prioritários (ADM) e Comuns (Outros)
        arquivos_adm = []
        arquivos_comuns = []
        
        for f in lista_arquivos:
            if "ADM VENDAS" in f.upper():
                arquivos_adm.append(f)
            else:
                arquivos_comuns.append(f)
                
        # Ordena a lista final para processar ADM primeiro
        lista_processamento = arquivos_adm + arquivos_comuns
        nfs_prioritarias = set()
        
        total_arquivos = len(lista_processamento)
        
        for i, entry in enumerate(lista_processamento):
            if callback_status:
                callback_status(f"Processando {i+1}/{total_arquivos}: {entry}...")
                
            is_adm = entry in arquivos_adm

            # ── Pula arquivos já importados (a menos que seja reimportação forçada) ──
            if not forcar_reimportar and self.db.arquivo_ja_importado(entry):
                arquivos_ignorados += 1
                if callback_status:
                    callback_status(f"⏭ Já importado anteriormente: {entry}")
                continue

            fpath = pasta / entry
            fp = str(fpath)

            try:
                # Se fp for csv, detectar separador e encoding
                if fp.lower().endswith(".csv"):
                    sep, enc = utils.detectar_separador(fp)
                    # dayfirst=True para formato brasileiro dd/mm/aaaa
                    dft = pd.read_csv(fp, sep=sep, encoding=enc, dtype=str, dayfirst=True, parse_dates=False)
                elif fp.lower().endswith((".xlsx", ".xls")):
                    try:
                        # Tenta ler com o motor padrão
                        dft = pd.read_excel(fp, dtype=str)
                    except Exception:
                        try:
                            # Tenta com motor openpyxl explícito
                            dft = pd.read_excel(fp, sheet_name=0, dtype=str, engine='openpyxl')
                        except Exception:
                            # Tenta com motor xlrd para arquivos antigos
                            dft = pd.read_excel(fp, sheet_name=0, dtype=str, engine='xlrd')
                else:
                    arquivos_ignorados += 1
                    continue
                
                if dft.empty:
                    arquivos_ignorados += 1
                    continue

                # A planilha de CONTRATOS mora na mesma pasta Onco+ e tem
                # colunas parecidas o suficiente para passar por venda — foi
                # assim que 40.099 linhas de contrato entraram na tabela
                # `vendas` (cliente "ND", numero_nf recebendo FATURADO, datas
                # de 2016). Ver utils.parece_planilha_de_contratos.
                if utils.parece_planilha_de_contratos(dft):
                    arquivos_ignorados += 1
                    msg = (f"Ignorado (é planilha de CONTRATOS, não de vendas): {entry}. "
                           f"Use a importação de contratos para este arquivo.")
                    logging.warning(msg)
                    if callback_status:
                        callback_status(msg)
                    continue

                # Mapeamento das colunas — fonte única em
                # services/utils.PISTAS_COLUNAS_VENDAS, compartilhada com a
                # importação manual da web (web/backend/app/routers/importar.py).
                #
                # ATENÇÃO (unificado em 04/08/2026): as duas listas eram
                # cópias independentes e divergiram. A da web ficou sem "NOME"
                # nas pistas de cliente, e o relatório ADM chama a coluna de
                # cliente assim — 24.890 vendas foram gravadas com CLIENTE="ND".
                # Como CLIENTE entra no hash, a mesma venda importada pelos dois
                # caminhos gerava hashes diferentes e duplicava. Não recrie
                # listas locais aqui.
                _cols = utils.detectar_colunas_vendas(dft)
                col_data = _cols["data"]

                # Data pelo parser robusto compartilhado (cobre DD/MM/AAAA,
                # ISO, serial do Excel e datetime nativo — e tem teste). A
                # versão anterior fazia três tentativas na mão, sendo a segunda
                # inútil porque operava sobre a coluna já sobrescrita por NaT.
                if col_data:
                    dft[col_data] = utils.parse_coluna_data_planilha(dft[col_data])
                col_prod = _cols["produto"]
                col_lab = _cols["laboratorio"]
                col_qtd = _cols["quantidade"]
                col_vlr = _cols["valor"]
                col_org = _cols["cliente"]
                col_uf = _cols["uf"]
                
                # Campos Extras para Identificação Única (Deduplicação)
                col_nf = _cols["nf"]
                col_serie = _cols["serie"]
                col_item_cod = _cols["item_cod"]
                
                # Campo de Observações (onde pode estar o Empenho)
                # O usuário disse "na última coluna tem várias informações".
                # Vamos tentar encontrar colunas comuns de observação ou pegar a última se ela for "estranha"
                col_obs = _cols["obs"]
                
                # Se não achou pelo nome, e o usuário disse que é a última coluna...
                # Vamos ser conservadores e não pegar a última cegamente, a menos que tenhamos certeza.
                # Mas vamos confiar na busca por nomes primeiro.
                
                # Verificação Crítica
                missing = []
                if not col_prod: missing.append("PRODUTO")
                if not col_lab: missing.append("LABORATORIO")
                if not col_qtd: missing.append("QTD")
                if not col_vlr: missing.append("VALOR")
                
                if missing:
                    erros.append(f"{entry}: Colunas não encontradas: {', '.join(missing)}. Colunas no arquivo: {list(dft.columns)}")
                    arquivos_ignorados += 1
                    continue
                
                # Preparar DF para Banco
                df_banco = pd.DataFrame()
                df_banco["PRODUTO"] = dft[col_prod]
                df_banco["LABORATORIO"] = dft[col_lab]
                
                # Tratamento numérico robusto antes de salvar (vetorizado quando parser disponível)
                if self.parser:
                    df_banco["QUANTIDADE"] = self.parser.to_float_qtd_vectorized(dft[col_qtd])
                    df_banco["VALOR_TOTAL"] = self.parser.to_float_vectorized(dft[col_vlr])
                    df_banco["UF"] = self.parser.normalizar_uf_vectorized(dft[col_uf]) if col_uf else "ND"
                else:
                    df_banco["QUANTIDADE"] = dft[col_qtd].apply(lambda x: utils.to_float_qtd(x))
                    df_banco["VALOR_TOTAL"] = dft[col_vlr].apply(lambda x: utils.to_float(x))
                    df_banco["UF"] = dft[col_uf].apply(utils.normalizar_uf) if col_uf else "ND"
                df_banco["CLIENTE"] = dft[col_org] if col_org else "ND"
                
                # A data já foi convertida para datetime ali em cima com dayfirst=True
                # Agora só formatamos para string ISO (YYYY-MM-DD) para salvar no banco
                df_banco["DATA_EMISSAO"] = dft[col_data].dt.strftime('%Y-%m-%d') if col_data else None
                
                df_banco["ARQUIVO_ORIGEM"] = entry
                
                df_banco["NUMERO_NF"] = dft[col_nf] if col_nf else ""
                df_banco["SERIE_NF"] = dft[col_serie] if col_serie else ""
                df_banco["OBSERVACOES"] = dft[col_obs] if col_obs else ""
                
                # Extração de Empenho, Modalidade e Contrato das Observações
                def extrair_dados_obs(row):
                    obs = str(row["OBSERVACOES"]) if "OBSERVACOES" in row and pd.notna(row["OBSERVACOES"]) else ""
                    emp = ""
                    mod = ""
                    contrato = ""
                    
                    if obs:
                        obs_upper = obs.upper()
                        
                        # 1. EMPENHO
                        # Prioridade para o padrão explícito 20XXNE... que é muito forte
                        match_ne = re.search(r'(20\d{2}NE\d+)', obs_upper)
                        if match_ne:
                            emp = match_ne.group(1)
                        else:
                            # Tenta capturar "EMPENHO: XXXXX" até o próximo hífen ou fim
                            # Ex: EMPENHO: 2023NE6219 -
                            match_emp = re.search(r'EMPENHO:\s*(.*?)(?:\s+-\s+|$)', obs_upper)
                            if match_emp:
                                emp = match_emp.group(1).strip()
                        
                        # 2. MODALIDADE
                        # Ex: MODALIDADE: PREGÃO ELETRÔNICO -
                        match_mod = re.search(r'MODALIDADE:\s*(.*?)(?:\s+-\s+|$)', obs_upper)
                        if match_mod:
                            mod = match_mod.group(1).strip()

                        # 3. CONTRATO
                        # Ex: CONTRATO: 30/2023 -
                        match_cont = re.search(r'CONTRATO:\s*(.*?)(?:\s+-\s+|$)', obs_upper)
                        if match_cont:
                            contrato = match_cont.group(1).strip()
                            
                    return pd.Series([emp, mod, contrato])

                if not df_banco.empty:
                    if self.parser:
                        df_banco[["EMPENHO", "MODALIDADE", "CONTRATO"]] = self.parser.extrair_dados_obs_vectorized(df_banco["OBSERVACOES"])
                    else:
                        df_banco[["EMPENHO", "MODALIDADE", "CONTRATO"]] = df_banco.apply(extrair_dados_obs, axis=1)
                else:
                    df_banco["EMPENHO"] = ""
                    df_banco["MODALIDADE"] = ""
                    df_banco["CONTRATO"] = ""

                # Hash de deduplicação. Calculado sobre `df_banco` — as colunas
                # já normalizadas — e não sobre `dft`, a planilha crua: é o que
                # faz esta importação e a da tela chegarem ao mesmo hash para a
                # mesma venda. Ver `CAMPOS_HASH_VENDA` em services/utils.py.
                from services.utils import hash_venda as _hash_venda
                df_banco["HASH_REGISTRO"] = (
                    _hash_venda(df_banco) if not df_banco.empty else pd.Series(dtype=str))


                # --- LÓGICA DE PRIORIDADE E UNICIDADE ---
                if is_adm:
                    # Se for ADM, ele é a verdade absoluta.
                    # Coleta todas as NFs deste arquivo
                    nfs_deste_arquivo = df_banco["NUMERO_NF"].dropna().unique().tolist()
                    nfs_deste_arquivo = [str(nf).strip() for nf in nfs_deste_arquivo if str(nf).strip()]
                    
                    if nfs_deste_arquivo:
                        # Adiciona ao set de NFs prioritárias
                        nfs_prioritarias.update(nfs_deste_arquivo)

                    # Substitui em uma transacao unica: evita perder vendas antigas se a insercao ADM falhar.
                    sucesso, msg = self.db.substituir_vendas_por_nfs(df_banco, nfs_deste_arquivo)
                    if sucesso:
                        arquivos_processados += 1
                        total_registros += len(df_banco)
                        hashes_existentes.update(df_banco["HASH_REGISTRO"].tolist())
                        self.db.salvar_arquivo_importado(entry, len(df_banco))
                        if logger:
                            logger.info(f"Importado ADM: {entry} (+{len(df_banco)} registros)")
                    else:
                        erros.append(f"{entry} (ADM): Erro ao inserir: {msg}")
                
                else:
                    # Se for arquivo COMUM (Diário/Outros)
                    # 1. Filtra fora NFs que já estão no set de prioritárias (vindas do ADM processado antes)
                    # Isso impede que o diário sobrescreva ou duplique uma NF que o ADM já trouxe completa
                    if nfs_prioritarias:
                        df_banco = df_banco[~df_banco["NUMERO_NF"].astype(str).isin(nfs_prioritarias)]
                    
                    if df_banco.empty:
                        arquivos_ignorados += 1
                        continue

                    # 2. Aplica deduplicação normal por Hash (para não duplicar entre diários ou reimportações)
                    df_banco = df_banco[~df_banco["HASH_REGISTRO"].isin(hashes_existentes)]
                    
                    if df_banco.empty:
                        arquivos_ignorados += 1
                        continue

                    hashes_existentes.update(df_banco["HASH_REGISTRO"].tolist())
                    sucesso, msg = self.db.inserir_vendas(df_banco)
                    if sucesso:
                        arquivos_processados += 1
                        total_registros += len(df_banco)
                        self.db.salvar_arquivo_importado(entry, len(df_banco))
                        if logger:
                            logger.info(f"Importado: {entry} (+{len(df_banco)} registros)")
                    else:
                        erros.append(f"{entry}: Erro ao inserir: {msg}")
                    
            except Exception as e:
                erros.append(f"{entry}: Erro de leitura: {str(e)}")
                arquivos_ignorados += 1
                
        resumo = f"Arquivos com novidades: {arquivos_processados}\nSem novidades/Ignorados: {arquivos_ignorados}\nNovos Registros: {total_registros}"
        if erros:
            resumo += "\n\nErros Detalhados:\n" + "\n".join(erros[:10]) # Limita a 10 erros para não explodir a msg
            
        return True, resumo

    def to_float(self, v):
        return utils.to_float(v)

    def to_float_qtd(self, v):
        return utils.to_float_qtd(v)

    def formatar_data_iso(self, valor):
        return utils.formatar_data_iso(valor)

    def normalizar_nome_produto(self, s):
        return utils.normalizar_nome_produto(s)

    def salvar_ajuste_estoque(self, produto, laboratorio, cliente, quantidade):
        """Salva ajuste manual e força recálculo."""
        return self.db.salvar_ajuste_estoque(produto, laboratorio, cliente, quantidade)

    def carregar_ajustes_estoque(self):
        """Carrega tabela de ajustes manuais."""
        return self.db.carregar_ajustes_estoque()

    def salvar_pacientes_vendas(self, produto, laboratorio, cliente, uf, qtd_pacientes):
        """Salva Nº Pacientes para produto/lab/cliente/uf."""
        return self.db.salvar_pacientes_vendas(produto, laboratorio, cliente, uf, qtd_pacientes)

    def carregar_pacientes_vendas(self):
        """Carrega Nº Pacientes por produto/lab/cliente/uf."""
        return self.db.carregar_pacientes_vendas()

    def filtrar_agrupar_vendas(self, df, df_full, mapa_consultores):
        if df is None or df.empty:
            return pd.DataFrame(), pd.DataFrame(), {}, pd.DataFrame(), {}
            
        # Colunas padronizadas do Banco de Dados
        col_prod = "produto"
        col_lab = "laboratorio"
        col_qtd = "quantidade"
        col_vlr = "valor_total"
        col_org = "cliente"
        col_uf = "uf"
        
        # Como o banco já retorna filtrado, não precisamos reaplicar filtros básicos aqui.
        # Mas por segurança, garantimos tipos numéricos
        df[col_qtd] = pd.to_numeric(df[col_qtd], errors='coerce').fillna(0.0)
        df[col_vlr] = pd.to_numeric(df[col_vlr], errors='coerce').fillna(0.0)
        
        # Se df_full não for fornecido (None), usa o df normal
        if df_full is None: df_full = df.copy()
        
        # Garante tipos no df_full também
        df_full[col_qtd] = pd.to_numeric(df_full[col_qtd], errors='coerce').fillna(0.0)
        df_full[col_vlr] = pd.to_numeric(df_full[col_vlr], errors='coerce').fillna(0.0)

        # Agregações (Baseadas no DF FILTRADO)
        # IMPORTANTE: Agrupar também por CLIENTE para visão detalhada
        prod_df = df.groupby([col_prod, col_lab, col_org, col_uf], as_index=False).agg({col_qtd: "sum", col_vlr: "sum"})
        prod_df.rename(columns={col_prod: "PRODUTO", col_lab: "LABORATÓRIO", col_org: "CLIENTE", col_uf: "UF", col_qtd: "QTD", col_vlr: "VALOR"}, inplace=True)
        # Normaliza chaves para merges consistentes (evita falha por diferença de espaços)
        for c in ["PRODUTO", "LABORATÓRIO", "CLIENTE"]:
            prod_df[c] = prod_df[c].astype(str).str.strip()

        # --- NOVAS COLUNAS: CONSUMO, ESTOQUE, PREVISÃO (Baseadas no DF FULL - Histórico Real) ---
        try:
            # Garante data em ambos
            col_data = "data_emissao"
            if col_data in df.columns: df[col_data] = pd.to_datetime(df[col_data], errors='coerce')
            if col_data in df_full.columns:
                df_full[col_data] = pd.to_datetime(df_full[col_data], errors='coerce')
                df_full = df_full.dropna(subset=[col_data])

            # 1. Consumo Médio Mês (MAT - Moving Annual Total)
            # Para cada produto: usa os 12 meses anteriores à ÚLTIMA COMPRA.
            # Se não teve compra nos últimos 12 meses, considera os 12 meses anteriores a essa última compra.
            agora = datetime.now()
            df_full_valid = df_full[df_full[col_data] <= agora].copy()
            if df_full_valid.empty:
                df_full_valid = df_full.copy()

            # Data da última compra por produto/lab/cliente
            max_dates = df_full_valid.groupby([col_prod, col_lab, col_org])[col_data].max().reset_index()
            max_dates = max_dates.rename(columns={col_data: "_max_date"})

            # Para cada produto: janela MAT = 12 meses terminando na última compra
            df_merged = df_full_valid.merge(max_dates, on=[col_prod, col_lab, col_org])
            df_merged["_data_inicio"] = df_merged["_max_date"] - pd.Timedelta(days=365)
            mask = (df_merged[col_data] >= df_merged["_data_inicio"]) & (df_merged[col_data] <= df_merged["_max_date"])
            df_mat_per_prod = df_merged[mask]

            if not df_mat_per_prod.empty:
                consumo_anual = df_mat_per_prod.groupby([col_prod, col_lab, col_org])[col_qtd].sum().reset_index()
                consumo_anual["CONSUMO/MÊS"] = consumo_anual[col_qtd] / 12.0
                consumo_anual.rename(columns={col_qtd: "TOTAL 12 MESES"}, inplace=True)

                consumo_anual.rename(columns={col_prod: "PRODUTO", col_lab: "LABORATÓRIO", col_org: "CLIENTE"}, inplace=True)
                for c in ["PRODUTO", "LABORATÓRIO", "CLIENTE"]:
                    consumo_anual[c] = consumo_anual[c].astype(str).str.strip()
                prod_df = pd.merge(prod_df, consumo_anual, on=["PRODUTO", "LABORATÓRIO", "CLIENTE"], how="left")
                prod_df["CONSUMO/MÊS"] = prod_df["CONSUMO/MÊS"].fillna(0.0)
                prod_df["TOTAL 12 MESES"] = prod_df["TOTAL 12 MESES"].fillna(0).astype(int)
            else:
                prod_df["CONSUMO/MÊS"] = 0.0
                prod_df["TOTAL 12 MESES"] = 0

            # 2. Última Compra (Data e Quantidade da última transação GERAL - USANDO DF FULL)
            # Simplificação: Em vez de agrupar por mês, vamos pegar a ÚLTIMA data real de compra
            # Isso evita que o sistema "invente" uma data ou pegue o mês fechado se a compra foi no meio.
            
            # Filtra apenas datas até HOJE (evita datas futuras incorretas)
            # Como corrigimos a importação, as datas futuras devem ter desaparecido, mas mantemos o filtro por segurança.
            df_full_valid = df_full[df_full[col_data] <= agora].copy()
            if df_full_valid.empty: df_full_valid = df_full.copy() # Fallback se tudo for futuro (improvável)
            
            # CORREÇÃO: Somar quantidades se houver múltiplas notas na mesma data (mesmo Empenho/Pedido)
            # IMPORTANTE: Considerar também o CLIENTE, pois diferentes clientes podem comprar no mesmo dia
            # Agora estamos agrupando por CLIENTE, então a data máxima é específica dele.
            
            # 1. Encontra a data máxima de venda para cada Produto/Laboratório/Cliente
            max_dates = df_full_valid.groupby([col_prod, col_lab, col_org])[col_data].max().reset_index()
            
            # 2. Filtra o df original mantendo apenas as linhas dessa data máxima para cada produto/cliente
            last_recs = pd.merge(df_full_valid, max_dates, on=[col_prod, col_lab, col_org, col_data])
            
            # 3. Soma as quantidades dessas linhas (agrupa todas as NFs deste cliente nesta data)
            last_purchases = last_recs.groupby([col_prod, col_lab, col_org, col_data])[col_qtd].sum().reset_index()
            
            # Renomeia colunas para o merge
            last_purchases = last_purchases.rename(
                columns={col_prod: "PRODUTO", col_lab: "LABORATÓRIO", col_org: "CLIENTE", col_data: "_last_date", col_qtd: "_last_qty"}
            )
            # Normaliza chaves para merge consistente (evita falha por diferença de espaços)
            for c in ["PRODUTO", "LABORATÓRIO", "CLIENTE"]:
                if c in last_purchases.columns:
                    last_purchases[c] = last_purchases[c].astype(str).str.strip()

            # Merge com prod_df
            # Usamos left merge para manter todos os produtos filtrados, trazendo dados de última compra se existirem
            prod_df = pd.merge(prod_df, last_purchases, on=["PRODUTO", "LABORATÓRIO", "CLIENTE"], how="left")
            
            # --- AJUSTES MANUAIS DE ESTOQUE ---
            try:
                # Carrega ajustes do banco
                df_ajustes = self.carregar_ajustes_estoque()
                
                if not df_ajustes.empty:
                    # Renomeia para merge
                    df_ajustes = df_ajustes.rename(columns={
                        "produto": "PRODUTO", 
                        "laboratorio": "LABORATÓRIO",
                        "cliente": "CLIENTE",
                        "quantidade_real": "_adj_qty",
                        "data_ajuste": "_adj_date"
                    })
                    
                    # Merge com prod_df
                    prod_df = pd.merge(prod_df, df_ajustes, on=["PRODUTO", "LABORATÓRIO", "CLIENTE"], how="left")
                else:
                    prod_df["_adj_qty"] = None
                    prod_df["_adj_date"] = None
            except Exception:
                prod_df["_adj_qty"] = None
                prod_df["_adj_date"] = None

            # --- Nº PACIENTES (manual, persistente por produto/lab/cliente/uf) ---
            try:
                df_pac = self.carregar_pacientes_vendas()
                if not df_pac.empty:
                    df_pac = df_pac.rename(columns={"produto": "PRODUTO", "laboratorio": "LABORATÓRIO", "cliente": "CLIENTE", "uf": "UF", "qtd_pacientes": "Nº PACIENTES"})
                    prod_df = pd.merge(prod_df, df_pac[["PRODUTO", "LABORATÓRIO", "CLIENTE", "UF", "Nº PACIENTES"]], on=["PRODUTO", "LABORATÓRIO", "CLIENTE", "UF"], how="left")
                if "Nº PACIENTES" not in prod_df.columns:
                    prod_df["Nº PACIENTES"] = 0
                prod_df["Nº PACIENTES"] = prod_df["Nº PACIENTES"].fillna(0).astype(int)
            except Exception:
                prod_df["Nº PACIENTES"] = 0

            # 3. Estoque Estimado
            prod_df = escolher_base_estoque(prod_df)
            
            # Calcula dias passados desde a DATA BASE (Compra ou Ajuste) até HOJE
            prod_df["_days_passed"] = (agora - prod_df["_base_date"]).dt.days
            
            # Se a compra foi hoje ou no futuro (erro de data), dias = 0
            prod_df["_days_passed"] = prod_df["_days_passed"].clip(lower=0)
            
            # Meses passados (fracionados)
            prod_df["_months_passed"] = prod_df["_days_passed"] / 30.44 # Média de dias no mês
            
            # Estoque Estimado = Qtd Base - (Consumo Médio * Meses Passados)
            prod_df["_estoque_calc"] = prod_df["_base_qty"] - (prod_df["CONSUMO/MÊS"] * prod_df["_months_passed"])
            
            # Não deixa negativo
            prod_df["ESTOQUE EST."] = prod_df["_estoque_calc"].fillna(0).clip(lower=0).astype(int)
            
            # 4. Mês Possível de Compra
            previsao = pd.Series("-", index=prod_df.index, dtype=object)
            mask_comprar = prod_df["ESTOQUE EST."].le(0)
            previsao.loc[mask_comprar] = "COMPRAR"
            mask_ok = (~mask_comprar) & prod_df["_base_date"].notna() & (prod_df["CONSUMO/MÊS"] > 0)
            dias_restante = (prod_df.loc[mask_ok, "ESTOQUE EST."] / prod_df.loc[mask_ok, "CONSUMO/MÊS"] * 30).fillna(0).astype(int)
            data_fim = pd.to_datetime(agora) + pd.to_timedelta(dias_restante, unit="D")
            previsao.loc[mask_ok] = data_fim.dt.strftime("%m/%Y")
            prod_df["PREVISÃO COMPRA"] = previsao
            
            # --- NOVA COLUNA: DATA ÚLTIMA COMPRA E QTD ---
            prod_df["QTD ÚLT. COMPRA"] = prod_df["_last_qty"].apply(lambda x: f"{x:,.0f}".replace(",", ".") if pd.notna(x) else "-")
            prod_df["ÚLT. COMPRA"] = prod_df["_last_date"].dt.strftime("%d/%m/%Y").fillna("-")

            # Formatação Final
            prod_df["CONSUMO/MÊS"] = prod_df["CONSUMO/MÊS"].apply(lambda x: f"{x:,.1f}".replace(",", "X").replace(".", ",").replace("X", "."))
            prod_df["ESTOQUE EST."] = prod_df["ESTOQUE EST."].apply(lambda x: f"{x:,.0f}".replace(",", "."))
            if "TOTAL 12 MESES" in prod_df.columns:
                prod_df["TOTAL 12 MESES"] = prod_df["TOTAL 12 MESES"].apply(lambda x: f"{x:,.0f}".replace(",", "."))
            
            # Limpeza
            cols_drop = ["_last_date", "_last_qty", "_days_passed", "_months_passed", "_estoque_calc", "_ano_mes", "_adj_qty", "_adj_date", "_base_qty", "_base_date"]
            prod_df.drop(columns=[c for c in cols_drop if c in prod_df.columns], inplace=True)
            if "_ano_mes" in df_full.columns: df_full.drop(columns=["_ano_mes"], inplace=True)
            
            # REORDENAÇÃO DE COLUNAS (Cliente/UF após Última Compra, Nº Pacientes manual)
            cols_order = [
                "PRODUTO", "LABORATÓRIO", "QTD", "VALOR",
                "CONSUMO/MÊS", "TOTAL 12 MESES",
                "QTD ÚLT. COMPRA", "ÚLT. COMPRA",
                "CLIENTE", "UF", "Nº PACIENTES", "ESTOQUE EST.", "PREVISÃO COMPRA"
            ]
            # Adiciona colunas extras que possam existir (ex: PARETO, _is_manual) no final
            existing_cols = list(prod_df.columns)
            final_cols = []
            for c in cols_order:
                if c in existing_cols:
                    final_cols.append(c)
                    existing_cols.remove(c)
            final_cols.extend(existing_cols) # Adiciona o resto (_is_manual, PARETO, etc)
            
            prod_df = prod_df[final_cols]
                
        except Exception as e:
            (logger.error if logger else logging.getLogger(__name__).error)(f"Erro ao calcular colunas extras: {e}", exc_info=True)
            # Garante colunas vazias em caso de erro
            for c in ["CONSUMO/MÊS", "TOTAL 12 MESES", "ESTOQUE EST.", "PREVISÃO COMPRA", "QTD ÚLT. COMPRA", "ÚLT. COMPRA", "Nº PACIENTES"]:
                if c not in prod_df.columns: prod_df[c] = "-" if c != "Nº PACIENTES" else 0
        
        # --- LABORATÓRIOS: Adiciona Data Última Compra (USANDO FULL) ---
        lab_df = df.groupby([col_lab], as_index=False).agg({col_qtd: "sum", col_vlr: "sum"})
        try:
            # Filtra apenas datas até HOJE (evita datas futuras incorretas)
            df_full_valid_lab = df_full[df_full[col_data] <= agora].copy()
            if df_full_valid_lab.empty: df_full_valid_lab = df_full.copy()

            # Pega o último registro válido
            last_recs_lab = df_full_valid_lab.sort_values(col_data).groupby([col_lab]).tail(1)
            last_recs_lab = last_recs_lab[[col_lab, col_data, col_qtd]].rename(columns={col_data: "ÚLT. COMPRA", col_qtd: "QTD ÚLT. COMPRA"})
            
            lab_df = pd.merge(lab_df, last_recs_lab, on=col_lab, how="left")
            lab_df["ÚLT. COMPRA"] = pd.to_datetime(lab_df["ÚLT. COMPRA"]).dt.strftime("%d/%m/%Y").fillna("-")
            lab_df["QTD ÚLT. COMPRA"] = lab_df["QTD ÚLT. COMPRA"].apply(lambda x: f"{x:,.0f}".replace(",", ".") if pd.notna(x) else "-")
        except Exception:
            lab_df["ÚLT. COMPRA"] = "-"
            lab_df["QTD ÚLT. COMPRA"] = "-"
        
        lab_df.rename(columns={col_lab: "LABORATÓRIO", col_qtd: "QTD", col_vlr: "VALOR"}, inplace=True)
        
        # --- CLIENTES: Adiciona Data Última Compra (USANDO FULL) ---
        org_df = df.groupby([col_org, col_uf], as_index=False).agg({col_vlr: "sum", col_qtd: "count"})
        try:
            # Pega o último registro para obter a data e a qtd (somando qtd se houver duplicatas no mesmo dia/cliente - improvavel mas seguro)
            # Simplificação: pega o último registro sorted
            last_recs_org = df_full.sort_values(col_data).groupby([col_org, col_uf]).tail(1)
            # Para clientes a QTD total pode não fazer sentido se for mix de produtos, mas vamos mostrar a QTD da última nota
            last_recs_org = last_recs_org[[col_org, col_uf, col_data, col_qtd]].rename(columns={col_data: "ÚLT. COMPRA", col_qtd: "QTD ÚLT. COMPRA"})
            
            org_df = pd.merge(org_df, last_recs_org, on=[col_org, col_uf], how="left")
            org_df["ÚLT. COMPRA"] = pd.to_datetime(org_df["ÚLT. COMPRA"]).dt.strftime("%d/%m/%Y").fillna("-")
            org_df["QTD ÚLT. COMPRA"] = org_df["QTD ÚLT. COMPRA"].apply(lambda x: f"{x:,.0f}".replace(",", ".") if pd.notna(x) else "-")
        except Exception:
            org_df["ÚLT. COMPRA"] = "-"
            org_df["QTD ÚLT. COMPRA"] = "-"
        
        org_df.rename(columns={col_org: "ORGÃO", col_uf: "UF", col_vlr: "VALOR", col_qtd: "COUNT"}, inplace=True)
            
        uf_tot = df.groupby([col_uf])[col_vlr].sum().to_dict()
        
        # Totais por Consultor
        consultor_tot = {}
        for c_nome, c_ufs in mapa_consultores.items():
            soma = sum(uf_tot.get(u, 0.0) for u in c_ufs)
            if soma > 0:
                consultor_tot[c_nome] = soma

        prod_df = prod_df.sort_values("VALOR", ascending=False)
        lab_df = lab_df.sort_values("VALOR", ascending=False)
        org_df = org_df.sort_values("VALOR", ascending=False)

        # Regra de Pareto (80% acumulativo)
        def aplicar_pareto(df_sorted, col_valor="VALOR"):
            if df_sorted.empty:
                df_sorted["PARETO"] = False
                return df_sorted
            total = df_sorted[col_valor].sum()
            if total == 0:
                df_sorted["PARETO"] = False
                return df_sorted
            df_sorted["_CUMSUM"] = df_sorted[col_valor].cumsum()
            df_sorted["PARETO"] = (df_sorted["_CUMSUM"] / total) <= 0.8
            return df_sorted.drop(columns=["_CUMSUM"])

        prod_df = aplicar_pareto(prod_df)
        lab_df = aplicar_pareto(lab_df)
        org_df = aplicar_pareto(org_df)

        # Preserva valor numérico para relatórios (previsão de compras)
        if not prod_df.empty and "VALOR" in prod_df.columns:
            prod_df["_VALOR_NUM"] = pd.to_numeric(prod_df["VALOR"], errors='coerce').fillna(0.0)
        # Aplica a máscara R$
        for d in [prod_df, lab_df, org_df]:
            if not d.empty and "VALOR" in d.columns:
                d["VALOR"] = d["VALOR"].apply(utils.formatar_real)

        return prod_df, lab_df, uf_tot, org_df, consultor_tot

    def gerar_relatorio_previsao_compras(self, df_prod, mes_ano, filtro_uf="", filtro_cliente="", filtro_lab="", df_vendas_raw=None):
        """
        Gera relatório de previsão de compras para um mês, sempre por PRODUTO.
        mes_ano: "MM/YYYY" (ex: "03/2026")
        filtro_uf, filtro_cliente, filtro_lab: filtros opcionais (contains, case insensitive)
        df_vendas_raw: DataFrame de vendas brutas (produto, laboratorio, cliente, uf, data_emissao, quantidade, valor_total)
                      para calcular média das últimas 3 compras como previsão do mês.
        Retorna: DataFrame por PRODUTO (com LABORATÓRIO, CLIENTE, UF, QTD PREVISÃO, VALOR PREVISÃO), total valor e total qtd.
        """
        if df_prod is None or df_prod.empty: return pd.DataFrame(), 0.0, 0.0
        df = df_prod.copy()
        if "PREVISÃO COMPRA" not in df.columns: return pd.DataFrame(), 0.0, 0.0
        mask = (df["PREVISÃO COMPRA"].astype(str).str.strip() == str(mes_ano).strip()) | (df["PREVISÃO COMPRA"].astype(str).str.upper() == "COMPRAR")
        df_filt = df[mask]
        if df_filt.empty: return pd.DataFrame(), 0.0, 0.0

        # Aplica filtros UF, Cliente, Laboratório (suporta ";" para múltiplos valores)
        uf = str(filtro_uf or "").strip().upper()
        cli = str(filtro_cliente or "").strip().upper()
        lab = str(filtro_lab or "").strip().upper()
        if uf and "UF" in df_filt.columns:
            ufs = [x.strip() for x in uf.split(";") if x.strip()]
            mask_uf = df_filt["UF"].astype(str).str.upper()
            df_filt = df_filt[mask_uf.str.contains("|".join(ufs), na=False)] if ufs else df_filt
        if cli and "CLIENTE" in df_filt.columns:
            df_filt = df_filt[df_filt["CLIENTE"].astype(str).str.upper().str.contains(cli, na=False)]
        if lab and "LABORATÓRIO" in df_filt.columns:
            df_filt = df_filt[df_filt["LABORATÓRIO"].astype(str).str.upper().str.contains(lab, na=False)]
        if df_filt.empty: return pd.DataFrame(), 0.0, 0.0

        cols_saida = ["PRODUTO", "LABORATÓRIO", "CLIENTE", "UF", "CONSUMO/MÊS", "TOTAL 12 MESES", "ESTOQUE EST."]
        for c in cols_saida:
            if c not in df_filt.columns:
                df_filt[c] = ""

        # ── Média das últimas 3 compras (otimizado: vetorizado, sem loop O(n²)) ──
        col_val = "_VALOR_NUM" if "_VALOR_NUM" in df_filt.columns else "VALOR"
        if col_val == "VALOR":
            def _parse(s):
                try:
                    s = str(s).replace("R$", "").replace(" ", "").strip()
                    if "," in s and "." in s: s = s.replace(".", "").replace(",", ".")
                    elif "," in s: s = s.replace(".", "").replace(",", ".")
                    return float(s) if s else 0.0
                except (ValueError, TypeError):
                    return 0.0
            df_filt["_VALOR_NUM"] = df_filt["VALOR"].apply(_parse)
        col_qtd = "QTD" if "QTD" in df_filt.columns else None
        if col_qtd:
            df_filt["_QTD_NUM"] = pd.to_numeric(df_filt[col_qtd].astype(str).str.replace(".", "").str.replace(",", "."), errors='coerce').fillna(0)

        req_cols = ["produto", "laboratorio", "cliente", "uf", "quantidade", "valor_total", "data_emissao"]
        tem_vendas = df_vendas_raw is not None and not df_vendas_raw.empty and all(c in df_vendas_raw.columns for c in req_cols)

        if tem_vendas:
            # Pré-processa vendas uma ÚNICA vez (fora do loop)
            df_v = df_vendas_raw.copy()
            col_prod_v, col_lab_v, col_cli_v, col_uf_v = "produto", "laboratorio", "cliente", "uf"
            col_q_v, col_v_v = "quantidade", "valor_total"
            df_v["data_emissao"] = pd.to_datetime(df_v["data_emissao"], errors="coerce")
            df_v = df_v.dropna(subset=["data_emissao"])
            # Cria chave normalizada de agrupamento
            for c, target in [(col_prod_v, "produto"), (col_lab_v, "laboratorio"),
                              (col_cli_v, "cliente"), (col_uf_v, "uf")]:
                df_v[f"_key_{target}"] = df_v[c].astype(str).str.strip().str.upper()
            # Agrupa por data de compra (dia) + chaves
            compras_dia = (
                df_v.groupby(["_key_produto", "_key_laboratorio", "_key_cliente", "_key_uf", df_v["data_emissao"].dt.date])
                .agg({col_q_v: "sum", col_v_v: "sum"})
                .reset_index()
                .sort_values(["data_emissao"], ascending=False)
            )
            # Para cada grupo, pega as 3 datas mais recentes e calcula a média
            media_ultimas_3 = (
                compras_dia.groupby(["_key_produto", "_key_laboratorio", "_key_cliente", "_key_uf"])
                .head(3)
                .groupby(["_key_produto", "_key_laboratorio", "_key_cliente", "_key_uf"])
                .agg({col_q_v: "mean", col_v_v: "mean"})
                .reset_index()
                .rename(columns={col_q_v: "_MEDIA_QTD", col_v_v: "_MEDIA_VAL"})
            )
        else:
            media_ultimas_3 = pd.DataFrame()

        # Cria keys normalizadas no df_filt para merge
        df_filt["_key_produto"] = df_filt["PRODUTO"].astype(str).str.strip().str.upper()
        df_filt["_key_laboratorio"] = df_filt["LABORATÓRIO"].astype(str).str.strip().str.upper()
        df_filt["_key_cliente"] = df_filt["CLIENTE"].astype(str).str.strip().str.upper()
        df_filt["_key_uf"] = df_filt["UF"].astype(str).str.strip().str.upper()

        # Mantém todas as colunas (incluindo _key_*) para o merge funcionar corretamente
        KEY_COLS = ["_key_produto", "_key_laboratorio", "_key_cliente", "_key_uf"]
        resumo = df_filt[cols_saida + KEY_COLS].copy()

        if not media_ultimas_3.empty:
            resumo = resumo.merge(
                media_ultimas_3,
                on=KEY_COLS,
                how="left",
            )
            # Fallback para QTD/VALOR do próprio df_filt quando não há histórico
            qtd_fallback = df_filt["_QTD_NUM"].values if col_qtd else 0
            val_fallback  = df_filt["_VALOR_NUM"].values
            resumo["QTD PREVISÃO"]   = resumo["_MEDIA_QTD"].fillna(pd.Series(qtd_fallback, index=resumo.index))
            resumo["VALOR PREVISÃO"] = resumo["_MEDIA_VAL"].fillna(pd.Series(val_fallback,  index=resumo.index))
            resumo.drop(columns=["_MEDIA_QTD", "_MEDIA_VAL"], inplace=True, errors="ignore")
        else:
            resumo["QTD PREVISÃO"]   = df_filt["_QTD_NUM"].values if col_qtd else 0
            resumo["VALOR PREVISÃO"] = df_filt["_VALOR_NUM"].values

        # Remove colunas temporárias
        resumo.drop(columns=KEY_COLS, inplace=True, errors="ignore")
        df_filt.drop(columns=KEY_COLS, inplace=True, errors="ignore")

        resumo = resumo.sort_values(["PRODUTO", "LABORATÓRIO", "CLIENTE"], na_position="last")
        total_valor = resumo["VALOR PREVISÃO"].sum()
        total_qtd   = resumo["QTD PREVISÃO"].sum()
        return resumo, total_valor, total_qtd

    def gerar_relatorio_crescimento(self, df, agrupamento="UF", ano_base=None, ano_comparacao=None, mes_limite_ytd=None):
        """
        Gera relatório de crescimento (YTD, Trimestral, Mensal)
        Agrupado por: agrupamento (UF, LABORATORIO, CLIENTE)
        Parametros opcionais de ano e mês limite para YTD.
        """
        if df is None or df.empty: return pd.DataFrame()
        
        # Garante datetime
        df['DT_OBJ'] = pd.to_datetime(df['data_emissao'], errors='coerce')
        df = df.dropna(subset=['DT_OBJ'])
        
        # Cria colunas de tempo
        df['ANO'] = df['DT_OBJ'].dt.year
        df['MES'] = df['DT_OBJ'].dt.month
        df['TRIMESTRE'] = df['DT_OBJ'].dt.quarter
        
        # Define Ano Atual e Anterior (Baseado no input ou máximo encontrado)
        if ano_base is None:
            ano_atual = int(df['ANO'].max())
        else:
            ano_atual = int(ano_base)
            
        if ano_comparacao is None:
            ano_anterior = ano_atual - 1
        else:
            ano_anterior = int(ano_comparacao)
            
        # Define Mês Limite para YTD
        if mes_limite_ytd is None:
            # Se estamos olhando para o ano corrente, usa o mês atual
            # Se estamos olhando para um ano passado, usa 12 (ano completo)
            hoje = datetime.now()
            if ano_atual == hoje.year:
                mes_limite = hoje.month
            else:
                mes_limite = 12
        else:
            mes_limite = int(mes_limite_ytd)
        
        # Filtra apenas os dois anos relevantes
        df_rel = df[df['ANO'].isin([ano_atual, ano_anterior])].copy()
        
        if df_rel.empty:
            return pd.DataFrame() # Sem dados para os anos selecionados
        
        # Agrupa
        if agrupamento == "LABORATORIO": cols_group = ['laboratorio']
        elif agrupamento == "CLIENTE": cols_group = ['cliente']
        elif agrupamento == "PRODUTO": cols_group = ['produto']
        else: cols_group = ['uf'] # Default
        
        # Remove nulos nas chaves
        for c in cols_group:
            df_rel[c] = df_rel[c].fillna("ND").astype(str)
            
        # --- CÁLCULO YTD (Year To Date) ---
        # YTD considera até o mês limite definido
        
        # Vendas Ano Atual Total (Ano completo disponível na base, sem filtro de mês)
        vendas_atual = df_rel[df_rel['ANO'] == ano_atual].groupby(cols_group)['valor_total'].sum().rename(f'Vendas {ano_atual}')
        
        # Vendas Ano Anterior Total
        vendas_anterior = df_rel[df_rel['ANO'] == ano_anterior].groupby(cols_group)['valor_total'].sum().rename(f'Vendas {ano_anterior}')
        
        # Vendas YTD Atual (Jan até Mês Limite)
        mask_ytd_atual = (df_rel['ANO'] == ano_atual) & (df_rel['MES'] <= mes_limite)
        vendas_ytd_atual = df_rel[mask_ytd_atual].groupby(cols_group)['valor_total'].sum().rename(f'YTD {ano_atual} (Até Mês {mes_limite})')
        
        # Vendas YTD Anterior (Jan até Mês Limite)
        mask_ytd_ant = (df_rel['ANO'] == ano_anterior) & (df_rel['MES'] <= mes_limite)
        vendas_ytd_ant = df_rel[mask_ytd_ant].groupby(cols_group)['valor_total'].sum().rename(f'YTD {ano_anterior} (Até Mês {mes_limite})')
        
        # Monta DataFrame Base
        resumo = pd.concat([vendas_atual, vendas_anterior, vendas_ytd_atual, vendas_ytd_ant], axis=1).fillna(0)
        
        # Crescimento YTD %
        def calc_cresc(atual, anterior):
            if anterior == 0: return 0.0 if atual == 0 else 100.0
            return ((atual - anterior) / anterior) * 100.0
            
        col_cresc_ytd = 'Cresc. YTD %'
        resumo[col_cresc_ytd] = resumo.apply(lambda row: calc_cresc(row[f'YTD {ano_atual} (Até Mês {mes_limite})'], row[f'YTD {ano_anterior} (Até Mês {mes_limite})']), axis=1)
        
        # --- CÁLCULO TRIMESTRAL (Comparando Trimestre Atual vs Mesmo Trimestre Ano Anterior) ---
        # Define o trimestre com base no mês limite (para fazer sentido com o YTD selecionado ou data atual)
        # Se o mês limite for 12, pega o último trimestre (4). Se for mês atual, pega o trimestre atual.
        trim_atual = (mes_limite - 1) // 3 + 1
        
        mask_tri_atual = (df_rel['ANO'] == ano_atual) & (df_rel['TRIMESTRE'] == trim_atual)
        vendas_tri_atual = df_rel[mask_tri_atual].groupby(cols_group)['valor_total'].sum().rename(f'Trim {trim_atual}/{ano_atual}')
        
        mask_tri_ant = (df_rel['ANO'] == ano_anterior) & (df_rel['TRIMESTRE'] == trim_atual)
        vendas_tri_ant = df_rel[mask_tri_ant].groupby(cols_group)['valor_total'].sum().rename(f'Trim {trim_atual}/{ano_anterior}')
        
        resumo = pd.concat([resumo, vendas_tri_atual, vendas_tri_ant], axis=1).fillna(0)
        col_tri_cresc = f'Cresc. Trim {trim_atual} %'
        resumo[col_tri_cresc] = resumo.apply(lambda row: calc_cresc(row[f'Trim {trim_atual}/{ano_atual}'], row[f'Trim {trim_atual}/{ano_anterior}']), axis=1)
        
        # --- CÁLCULO MENSAL (Jan vs Jan, Fev vs Fev...) ---
        # Para não ficar gigante, vamos fazer dos meses que já ocorreram neste ano
        meses_para_mostrar = range(1, mes_limite + 1)
        
        dfs_mensais = []
        for m in meses_para_mostrar:
            nome_mes = datetime(2000, m, 1).strftime('%b').upper()
            
            # Venda Mes Atual
            mask_m_atual = (df_rel['ANO'] == ano_atual) & (df_rel['MES'] == m)
            v_m_atual = df_rel[mask_m_atual].groupby(cols_group)['valor_total'].sum().rename(f'{nome_mes}/{ano_atual}')
            
            # Venda Mes Anterior
            mask_m_ant = (df_rel['ANO'] == ano_anterior) & (df_rel['MES'] == m)
            v_m_ant = df_rel[mask_m_ant].groupby(cols_group)['valor_total'].sum().rename(f'{nome_mes}/{ano_anterior}')
            
            dfs_mensais.extend([v_m_atual, v_m_ant])
            
        if dfs_mensais:
            df_meses = pd.concat(dfs_mensais, axis=1).fillna(0)
            resumo = pd.concat([resumo, df_meses], axis=1).fillna(0)
            
            # Calcula crescimentos mensais
            for m in meses_para_mostrar:
                nome_mes = datetime(2000, m, 1).strftime('%b').upper()
                col_atual = f'{nome_mes}/{ano_atual}'
                col_ant = f'{nome_mes}/{ano_anterior}'
                col_cresc = f'Cresc. {nome_mes} %'
                resumo[col_cresc] = resumo.apply(lambda row: calc_cresc(row[col_atual], row[col_ant]), axis=1)

        # Formatação Final
        resumo = resumo.reset_index()
        
        # Formata Colunas Monetárias
        cols_monetarias = [c for c in resumo.columns if "Vendas" in c or "YTD" in c or "Trim" in c or "/" in c]
        cols_monetarias = [c for c in cols_monetarias if "%" not in c] # Exclui colunas de %
        
        for c in cols_monetarias:
            # Não use formatar_real aqui para manter float no Excel
            pass 
            
        # Renomeia colunas de indice
        mapa_nomes = {'uf': 'UF', 'laboratorio': 'LABORATÓRIO', 'cliente': 'CLIENTE', 'produto': 'PRODUTO'}
        resumo.rename(columns=mapa_nomes, inplace=True)
        
        return resumo

    def gerar_dashboard_comparativo(
        self,
        df,
        ano_base=None,
        ano_comparacao=None,
        mes_limite=None,
        comparar_mes_a_mes=False,
    ):
        """Dashboard comparativo: Top %, Top Δ R$, participação e Pareto no ano corrente da análise.

        comparar_mes_a_mes=False: YTD até mes_lim (Jan…mes_lim em cada ano).
        comparar_mes_a_mes=True: apenas o mês mes_lim em cada ano (ex.: março vs março).
        """
        if df is None or df.empty:
            return {}
        min_fat_comp = 1000.0
        df = df.copy()
        df["DT_OBJ"] = pd.to_datetime(df["data_emissao"], errors="coerce")
        df = df.dropna(subset=["DT_OBJ"])
        df["ANO"] = df["DT_OBJ"].dt.year
        df["MES"] = df["DT_OBJ"].dt.month
        anos_disp = sorted(df["ANO"].dropna().unique().astype(int).tolist(), reverse=True)
        if not anos_disp:
            return {}
        ano1 = int(ano_base) if ano_base else anos_disp[0]
        ano2 = int(ano_comparacao) if ano_comparacao else (anos_disp[1] if len(anos_disp) > 1 else anos_disp[0])
        ano_atual = datetime.now().year
        mes_atual = datetime.now().month
        if mes_limite is not None:
            try:
                mes_lim = max(1, min(12, int(mes_limite)))
            except (TypeError, ValueError):
                mes_lim = mes_atual if ano1 >= ano_atual else 12
        elif ano1 < ano_atual:
            mes_lim = 12
        else:
            mes_lim = mes_atual
        df_rel = df[df["ANO"].isin([ano1, ano2])].copy()
        if df_rel.empty:
            return {}

        meses_nomes = ("", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
        if comparar_mes_a_mes:
            d1 = df_rel[(df_rel["ANO"] == ano1) & (df_rel["MES"] == mes_lim)]
            d2 = df_rel[(df_rel["ANO"] == ano2) & (df_rel["MES"] == mes_lim)]
            periodo_label = f"Mês {meses_nomes[mes_lim]}/{ano1} vs {meses_nomes[mes_lim]}/{ano2}"
        else:
            d1 = df_rel[(df_rel["ANO"] == ano1) & (df_rel["MES"] <= mes_lim)]
            d2 = df_rel[(df_rel["ANO"] == ano2) & (df_rel["MES"] <= mes_lim)]
            periodo_label = f"YTD Jan–{meses_nomes[mes_lim]} {ano1} vs Jan–{meses_nomes[mes_lim]} {ano2}"

        def calc_cresc(a, ant):
            try:
                a, ant = float(a), float(ant)
            except (TypeError, ValueError):
                return float("nan")
            if ant <= 0:
                if ant == 0:
                    return 100.0 if a > 0 else 0.0
                return float("nan")
            return ((a - ant) / ant) * 100.0

        def _top_cresc_queda(cols_group, top_n=10):
            vendas_a1 = d1.groupby(cols_group)["valor_total"].sum()
            vendas_a2 = d2.groupby(cols_group)["valor_total"].sum()
            juntos = pd.concat([vendas_a1.rename(f"V{ano1}"), vendas_a2.rename(f"V{ano2}")], axis=1).fillna(0)
            juntos["Cresc%"] = juntos.apply(lambda r: calc_cresc(r[f"V{ano1}"], r[f"V{ano2}"]), axis=1)
            juntos["Var. R$"] = juntos[f"V{ano1}"] - juntos[f"V{ano2}"]
            juntos = juntos.reset_index()
            juntos = juntos.rename(columns={f"V{ano1}": f"Valor {ano1}", f"V{ano2}": f"Valor {ano2}"})
            juntos = juntos[(juntos[f"Valor {ano1}"] > 0) | (juntos[f"Valor {ano2}"] > 0)]
            juntos = juntos[pd.notna(juntos["Cresc%"])]
            base_ok = juntos[juntos[f"Valor {ano2}"] >= min_fat_comp]
            rank_df = base_ok if not base_ok.empty else juntos
            cresc = rank_df.nlargest(top_n, "Cresc%")
            queda = rank_df.nsmallest(top_n, "Cresc%")
            return cresc, queda

        def _top_delta_rs(cols_group, top_n=10):
            vendas_a1 = d1.groupby(cols_group)["valor_total"].sum()
            vendas_a2 = d2.groupby(cols_group)["valor_total"].sum()
            juntos = pd.concat([vendas_a1.rename(f"V{ano1}"), vendas_a2.rename(f"V{ano2}")], axis=1).fillna(0)
            juntos["Var. R$"] = juntos[f"V{ano1}"] - juntos[f"V{ano2}"]
            juntos["Cresc%"] = juntos.apply(lambda r: calc_cresc(r[f"V{ano1}"], r[f"V{ano2}"]), axis=1)
            juntos = juntos.reset_index()
            juntos = juntos.rename(columns={f"V{ano1}": f"Valor {ano1}", f"V{ano2}": f"Valor {ano2}"})
            juntos = juntos[(juntos[f"Valor {ano1}"] > 0) | (juntos[f"Valor {ano2}"] > 0)]
            ganho = juntos.nlargest(top_n, "Var. R$")
            perda = juntos.nsmallest(top_n, "Var. R$")
            return ganho, perda

        lab_cresc, lab_queda = _top_cresc_queda(["laboratorio"])
        lab_cresc = lab_cresc.rename(columns={"laboratorio": "Laboratório"})
        lab_queda = lab_queda.rename(columns={"laboratorio": "Laboratório"})
        pc, pq = _top_cresc_queda(["produto", "laboratorio"])
        pc["Produto"] = pc["produto"].astype(str) + " (" + pc["laboratorio"].astype(str) + ")"
        cols_p = ["Produto", f"Valor {ano1}", f"Valor {ano2}", "Var. R$", "Cresc%"]
        prod_cresc = pc[cols_p]
        pq["Produto"] = pq["produto"].astype(str) + " (" + pq["laboratorio"].astype(str) + ")"
        prod_queda = pq[cols_p]
        cli_cresc, cli_queda = _top_cresc_queda(["cliente"])
        cli_cresc = cli_cresc.rename(columns={"cliente": "Cliente"})
        cli_queda = cli_queda.rename(columns={"cliente": "Cliente"})
        cols_c = ["Cliente", f"Valor {ano1}", f"Valor {ano2}", "Var. R$", "Cresc%"]
        cli_cresc = cli_cresc[cols_c]
        cli_queda = cli_queda[cols_c]
        cols_l = ["Laboratório", f"Valor {ano1}", f"Valor {ano2}", "Var. R$", "Cresc%"]
        lab_cresc = lab_cresc[cols_l]
        lab_queda = lab_queda[cols_l]

        lg, lp = _top_delta_rs(["laboratorio"])
        lg = lg.rename(columns={"laboratorio": "Laboratório"})
        lp = lp.rename(columns={"laboratorio": "Laboratório"})
        lab_ganho_rs = lg[cols_l]
        lab_perda_rs = lp[cols_l]
        pg, pp = _top_delta_rs(["produto", "laboratorio"])
        pg["Produto"] = pg["produto"].astype(str) + " (" + pg["laboratorio"].astype(str) + ")"
        pp["Produto"] = pp["produto"].astype(str) + " (" + pp["laboratorio"].astype(str) + ")"
        prod_ganho_rs = pg[cols_p]
        prod_perda_rs = pp[cols_p]
        cg, cp = _top_delta_rs(["cliente"])
        cg = cg.rename(columns={"cliente": "Cliente"})
        cp = cp.rename(columns={"cliente": "Cliente"})
        cli_ganho_rs = cg[cols_c]
        cli_perda_rs = cp[cols_c]

        v1 = d1.groupby("laboratorio")["valor_total"].sum()
        v2 = d2.groupby("laboratorio")["valor_total"].sum()
        lab_full = pd.concat([v1.rename(f"Valor {ano1}"), v2.rename(f"Valor {ano2}")], axis=1).fillna(0)
        lab_full["Cresc%"] = lab_full.apply(lambda r: calc_cresc(r[f"Valor {ano1}"], r[f"Valor {ano2}"]), axis=1)
        lab_full["Var. R$"] = lab_full[f"Valor {ano1}"] - lab_full[f"Valor {ano2}"]
        lab_full = lab_full.reset_index().rename(columns={"laboratorio": "Laboratório"})

        def _pareto_simple(key_col, dim_name):
            if d1.empty:
                return pd.DataFrame()
            g = d1.groupby(key_col)["valor_total"].sum().sort_values(ascending=False)
            t = float(g.sum())
            if t <= 0:
                return pd.DataFrame()
            out = g.reset_index()
            out.columns = [dim_name, f"Valor {ano1}"]
            out["Part.%"] = out[f"Valor {ano1}"] / t * 100.0
            out["Acum.%"] = out[f"Valor {ano1}"].cumsum() / t * 100.0
            return out

        pareto_lab = _pareto_simple("laboratorio", "Laboratório")
        pr = (
            d1.groupby(["produto", "laboratorio"])["valor_total"]
            .sum()
            .sort_values(ascending=False)
            .reset_index()
        )
        if not pr.empty:
            total_p = float(pr["valor_total"].sum())
            if total_p > 0:
                pr["Produto"] = pr["produto"].astype(str) + " (" + pr["laboratorio"].astype(str) + ")"
                pr = pr.rename(columns={"valor_total": f"Valor {ano1}"})
                pr["Part.%"] = pr[f"Valor {ano1}"] / total_p * 100.0
                pr["Acum.%"] = pr[f"Valor {ano1}"].cumsum() / total_p * 100.0
                pareto_prod = pr[["Produto", f"Valor {ano1}", "Part.%", "Acum.%"]]
            else:
                pareto_prod = pd.DataFrame()
        else:
            pareto_prod = pd.DataFrame()

        brl = f"{min_fat_comp:,.0f}".replace(",", ".")
        nota = (
            f"* Top 10 por %: prioriza faturamento ≥ R$ {brl} em {ano2} (ano base da comparação); "
            "valores com ano anterior nulo/negativo não entram no ranking de variação percentual. "
            f"* Participação e Pareto referem-se ao faturamento de {ano1} ({periodo_label})."
        )
        return {
            "ano1": ano1,
            "ano2": ano2,
            "mes_limite": mes_lim,
            "comparar_mes_a_mes": comparar_mes_a_mes,
            "periodo_label": periodo_label,
            "nota_ranking": nota,
            "laboratorios": lab_full,
            "top10_prod_cresc": prod_cresc,
            "top10_prod_queda": prod_queda,
            "top10_lab_cresc": lab_cresc,
            "top10_lab_queda": lab_queda,
            "top10_cli_cresc": cli_cresc,
            "top10_cli_queda": cli_queda,
            "top10_prod_ganho_rs": prod_ganho_rs,
            "top10_prod_perda_rs": prod_perda_rs,
            "top10_lab_ganho_rs": lab_ganho_rs,
            "top10_lab_perda_rs": lab_perda_rs,
            "top10_cli_ganho_rs": cli_ganho_rs,
            "top10_cli_perda_rs": cli_perda_rs,
            "pareto_laboratorios": pareto_lab,
            "pareto_produtos": pareto_prod,
        }

    def exportar_dashboard_vendas_excel(self, dados: dict, caminho: str) -> tuple:
        """Exporta o payload do dashboard para .xlsx (várias abas)."""
        if not dados:
            return False, "Sem dados."
        try:
            resumo = pd.DataFrame(
                [
                    {
                        "periodo": dados.get("periodo_label", ""),
                        "ano_base": dados.get("ano1"),
                        "ano_comparacao": dados.get("ano2"),
                        "mes_limite": dados.get("mes_limite"),
                        "somente_mes": dados.get("comparar_mes_a_mes"),
                    }
                ]
            )
            abas = [
                ("Resumo", resumo),
                ("Laboratorios", dados.get("laboratorios")),
                ("Pareto_Labs", dados.get("pareto_laboratorios")),
                ("Pareto_Prods", dados.get("pareto_produtos")),
                ("Top_Prod_Cresc", dados.get("top10_prod_cresc")),
                ("Top_Prod_Queda", dados.get("top10_prod_queda")),
                ("Top_Prod_GanhoRS", dados.get("top10_prod_ganho_rs")),
                ("Top_Prod_PerdRS", dados.get("top10_prod_perda_rs")),
                ("Top_Lab_Cresc", dados.get("top10_lab_cresc")),
                ("Top_Lab_Queda", dados.get("top10_lab_queda")),
                ("Top_Lab_GanhoRS", dados.get("top10_lab_ganho_rs")),
                ("Top_Lab_PerdRS", dados.get("top10_lab_perda_rs")),
                ("Top_Cli_Cresc", dados.get("top10_cli_cresc")),
                ("Top_Cli_Queda", dados.get("top10_cli_queda")),
                ("Top_Cli_GanhoRS", dados.get("top10_cli_ganho_rs")),
                ("Top_Cli_PerdRS", dados.get("top10_cli_perda_rs")),
            ]
            with pd.ExcelWriter(caminho, engine="openpyxl") as writer:
                for nome, df in abas:
                    if df is None or (isinstance(df, pd.DataFrame) and df.empty):
                        continue
                    sheet = nome[:31]
                    df.to_excel(writer, sheet_name=sheet, index=False)
            return True, caminho
        except Exception as e:
            (logger.error if logger else logging.error)(f"exportar_dashboard_vendas_excel: {e}", exc_info=True)
            return False, str(e)

    def exportar_dashboard_vendas_pdf(self, dados: dict, caminho: str) -> tuple:
        """Exporta resumo do dashboard em PDF (paisagem, tabelas principais)."""
        if not dados:
            return False, "Sem dados."
        try:
            from reportlab.lib import colors as rl_colors
            from reportlab.lib.pagesizes import landscape, A4
            from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
            from reportlab.lib.units import cm
            from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        except ImportError:
            return False, "Instale reportlab."

        from xml.sax.saxutils import escape as _xml_esc

        def _tbl(df, max_rows=28):
            """Tabela com quebra de linha na 1ª coluna (Paragraph) e larguras assimétricas."""
            if df is None or df.empty:
                return None
            d = df.head(max_rows).copy()
            hdr = [str(c) for c in d.columns]
            ncols = len(hdr)
            page_w, _page_h = landscape(A4)
            margin_lr = 2 * (1 * cm)
            usable_pt = max(page_w - margin_lr, 200)

            if ncols > 1:
                w0 = min(usable_pt * 0.44, 14.2 * cm)
                w_rest = (usable_pt - w0) / (ncols - 1)
                tw = [w0] + [w_rest] * (ncols - 1)
            else:
                tw = [usable_pt]

            _base = getSampleStyleSheet()["Normal"]
            hdr_style = ParagraphStyle(
                name="pdf_hdr_dash",
                parent=_base,
                fontName="Helvetica-Bold",
                fontSize=7,
                leading=9,
                textColor=rl_colors.whitesmoke,
                alignment=0,
            )
            txt_style = ParagraphStyle(
                name="pdf_txt_dash",
                parent=_base,
                fontName="Helvetica",
                fontSize=6.5,
                leading=8,
                textColor=rl_colors.black,
                alignment=0,
            )
            num_style = ParagraphStyle(
                name="pdf_num_dash",
                parent=_base,
                fontName="Helvetica",
                fontSize=7,
                leading=9,
                textColor=rl_colors.black,
                alignment=2,
            )

            def _P(txt, style):
                t = "" if txt is None or (isinstance(txt, float) and pd.isna(txt)) else str(txt).replace("\n", " ").replace("\r", " ")
                return Paragraph(_xml_esc(t), style)

            def _Pnum(x):
                if pd.isna(x):
                    return Paragraph("", num_style)
                if isinstance(x, (float, int)) and not isinstance(x, bool):
                    s = f"{float(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                else:
                    s = str(x)
                return Paragraph(_xml_esc(s), num_style)

            header_row = [_P(c, hdr_style) for c in hdr]
            data = [header_row]
            for _, row in d.iterrows():
                vals = row.tolist()
                line = [_P(vals[0], txt_style)]
                for j in range(1, len(vals)):
                    line.append(_Pnum(vals[j]))
                data.append(line)

            t = Table(data, colWidths=tw, repeatRows=1)
            t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#2563EB")),
                        ("GRID", (0, 0), (-1, -1), 0.2, rl_colors.HexColor("#CCCCCC")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl_colors.white, rl_colors.HexColor("#F3F4F6")]),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            return t

        doc = SimpleDocTemplate(
            caminho,
            pagesize=landscape(A4),
            rightMargin=1 * cm,
            leftMargin=1 * cm,
            topMargin=1 * cm,
            bottomMargin=1 * cm,
        )
        st = getSampleStyleSheet()
        story = [
            Paragraph("Dashboard de Vendas — GESTÃO A VISTA", st["Title"]),
            Paragraph(str(dados.get("periodo_label", "")), st["Normal"]),
            Spacer(1, 0.4 * cm),
        ]
        blocos = [
            ("Laboratórios (completo)", dados.get("laboratorios")),
            ("Pareto — Laboratórios", dados.get("pareto_laboratorios")),
            ("Pareto — Produtos", dados.get("pareto_produtos")),
            ("Top produtos — maior %", dados.get("top10_prod_cresc")),
            ("Top produtos — ganho R$", dados.get("top10_prod_ganho_rs")),
            ("Top laboratórios — ganho R$", dados.get("top10_lab_ganho_rs")),
            ("Top clientes — ganho R$", dados.get("top10_cli_ganho_rs")),
        ]
        first_blk = True
        for titulo, df in blocos:
            tb = _tbl(df)
            if tb is None:
                continue
            if not first_blk:
                story.append(PageBreak())
            first_blk = False
            story.append(Paragraph(titulo, st["Heading2"]))
            story.append(Spacer(1, 0.2 * cm))
            story.append(tb)
        try:
            doc.build(story)
            return True, caminho
        except Exception as e:
            (logger.error if logger else logging.error)(f"exportar_dashboard_vendas_pdf: {e}", exc_info=True)
            return False, str(e)


def escolher_base_estoque(prod_df):
    """Base do ESTOQUE EST.: a última compra ou o ajuste manual, o mais recente.

    CORRIGIDO em 07/12/2026 (Fase 2B): `data_ajuste` nasce do DEFAULT
    CURRENT_TIMESTAMP do SQLite (UTC) e era comparada crua com a data da última
    compra (dia local): um ajuste às 22:30 de Brasília contava como do dia
    seguinte, passava na frente da compra desse dia e encurtava a conta dos
    dias. Agora vai para America/Sao_Paulo (services/fuso.py) ANTES da
    comparação. O gravado no banco não muda.
    """
    prod_df["_last_date"] = pd.to_datetime(prod_df["_last_date"], errors='coerce')
    prod_df["_adj_date"] = serie_utc_para_brasilia(
        pd.to_datetime(prod_df["_adj_date"], errors='coerce'))
    is_manual = prod_df["_adj_date"].notna() & (prod_df["_last_date"].isna() | (prod_df["_adj_date"] >= prod_df["_last_date"]))
    prod_df["_base_qty"] = prod_df["_last_qty"].where(~is_manual, prod_df["_adj_qty"])
    prod_df["_base_date"] = prod_df["_last_date"].where(~is_manual, prod_df["_adj_date"])
    prod_df["_is_manual"] = is_manual
    return prod_df
