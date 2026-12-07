"""
Endpoints de importação via upload de arquivo.
Recebem um arquivo Excel/CSV, processam e inserem no banco.
"""
import os
import tempfile
import hashlib
import logging
from contextlib import nullcontext

from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile, File, HTTPException, Query
import pandas as pd

from app.deps import get_current_user, require_admin, get_backend
from app.erro_seguro import mensagem_erro_segura
from app.routers.meta import set_import_date
from app.routers.vendas import pos_importacao_vendas
from services import utils as svc_utils

router = APIRouter(prefix="/api/importar", tags=["importar"])
logger = logging.getLogger("oncoprod.importar")


def _reconstruir_cobertura_seguro(db, origem: str = "importacao") -> bool:
    """Reconstrói cruzamento/preços/rateio em segundo plano.

    A importação já foi commitada quando esta função roda. Qualquer falha é
    logada e o cruzamento fica marcado como desatualizado pela impressão
    digital de contratos; nunca desfaz a importação.
    """
    try:
        from app import trava_rotina
        from services.dados_publicos import cruzamento, repositorio

        nome = "reconstruir_cobertura"
        if not trava_rotina.reivindicar(db, nome, 900, origem=origem):
            logger.info("Reconstrução do cruzamento: outra rotina está rodando; pulada.")
            return False
        try:
            lock = getattr(db, "_write_lock", None)
            with (lock or nullcontext()):
                cruzamento.reconstruir(db)
                repositorio.reconstruir_precos(db)
                repositorio.recalcular_rateio(db)
                repositorio.recalcular_pago_calc(db)
        finally:
            trava_rotina.liberar(db, nome)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Cruzamento/rateio não reconstruído; importação segue válida.")
        return False


# ---------------------------------------------------------------------------
# CONTRATOS
# ---------------------------------------------------------------------------

@router.post("/contratos")
async def importar_contratos(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    ano_minimo: int | None = Query(None, description="Ano mínimo dos contratos (ex: 2020). Contratos anteriores serão ignorados."),
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Recebe planilha Excel de contratos, normaliza colunas e substitui
    a tabela de contratos no banco (igual ao botão 'Importar Contratos' do desktop).
    Apenas administradores podem importar.
    """
    if not file.filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Apenas arquivos .xlsx ou .xls são aceitos.")

    conteudo = await file.read()

    # Salva em temp para o pandas ler
    suffix = ".xlsx" if file.filename.lower().endswith(".xlsx") else ".xls"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(conteudo)
        tmp_path = tmp.name

    try:
        try:
            df = pd.read_excel(tmp_path, dtype=str)
        except Exception:
            df = pd.read_excel(tmp_path, dtype=str, engine="openpyxl")

        df.columns = df.columns.str.strip().str.upper()
        df = df.dropna(how="all")

        if df.empty:
            raise HTTPException(status_code=400, detail="Arquivo vazio ou sem dados reconhecíveis.")

        sucesso, msg = backend.contratos.db.inserir_contratos(df, ano_minimo=ano_minimo)
        if not sucesso:
            raise HTTPException(status_code=500, detail=msg)

        # Também persiste o df raw em cache_contratos para que o relatorio_service
        # possa fazer o cruzamento com os nomes de colunas originais do Excel
        try:
            backend.db.salvar_dataframe(df, "cache_contratos")
        except Exception as e_cache:
            logger.warning(f"Falha ao salvar cache_contratos: {e_cache}")

        # Invalida o cache in-memory do endpoint de contratos
        # Importante: executa DEPOIS do insert, para não expor dados vazios
        from app.routers.contratos import invalidar_cache_contratos
        invalidar_cache_contratos()

        set_import_date(backend, "contratos_ultima_importacao")
        # Contratos novos mudam o cruzamento com o PCA, os preços de
        # referência e o rateio. Roda DEPOIS da resposta e do commit; falha
        # não desfaz a importação (o meta fica desatualizado e a tela avisa).
        background.add_task(_reconstruir_cobertura_seguro, backend.db, "importacao")
        return {
            "ok": True,
            "mensagem": msg,
            "registros": len(df),
            "arquivo": file.filename,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao importar contratos")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# VENDAS
# ---------------------------------------------------------------------------

#: A geração do hash vive em services/utils (`hash_venda`) para que esta rota e
#  a importação pela pasta Onco+ produzam o MESMO hash para a mesma venda.
#  Havia três implementações divergentes antes disso.


class FalhaGravacaoVendas(Exception):
    """`inserir_vendas` devolveu (False, erro): nada foi gravado."""


def _processar_arquivo_vendas(caminho: str, nome_arquivo: str, backend) -> dict:
    """
    Processa um único arquivo de vendas (Excel ou CSV).
    Detecta colunas automaticamente (mesma lógica do desktop).
    Retorna dict com contagens.
    """
    fp = caminho
    nome = nome_arquivo

    if fp.lower().endswith(".csv"):
        sep, enc = svc_utils.detectar_separador(fp)
        dft = pd.read_csv(fp, sep=sep, encoding=enc, dtype=str, dayfirst=True, parse_dates=False)
    elif fp.lower().endswith((".xlsx", ".xls")):
        try:
            dft = pd.read_excel(fp, dtype=str)
        except Exception:
            try:
                dft = pd.read_excel(fp, dtype=str, engine="openpyxl")
            except Exception:
                dft = pd.read_excel(fp, dtype=str, engine="xlrd")
    else:
        raise ValueError("Formato não suportado. Use .xlsx, .xls ou .csv")

    if dft.empty:
        return {"registros": 0, "ignorados": 0, "aviso": "Arquivo sem dados"}

    # Recusa planilha de CONTRATOS enviada por engano na tela de vendas.
    #
    # Ela passa na checagem de colunas obrigatórias (tem DESCRIÇÃO, LABORATÓRIO,
    # QTD e VALOR UNT) e era gravada como venda: 40.099 linhas de contrato
    # foram para a tabela `vendas` em 04/08/2026, com cliente "ND" e numero_nf
    # recebendo o valor da coluna FATURADO. Melhor recusar com mensagem clara
    # do que aceitar e poluir a base.
    if svc_utils.parece_planilha_de_contratos(dft):
        raise ValueError(
            "Este arquivo parece ser a planilha de CONTRATOS, não de vendas "
            "(tem vigência/saldo e não tem coluna de nota fiscal). "
            "Use a importação de contratos.")

    # Detecção de colunas — usa as MESMAS pistas do caminho do desktop.
    #
    # ATENÇÃO (corrigido em 04/08/2026): este arquivo mantinha a sua própria
    # cópia das listas de pistas, e ela havia divergido da do desktop. Faltava
    # "NOME" nas pistas de cliente, e o relatório ADM VENDAS chama a coluna de
    # cliente exatamente assim — resultado: 24.890 vendas gravadas com
    # CLIENTE = "ND". Como CLIENTE entra no hash de deduplicação, a mesma venda
    # importada aqui e pelo desktop gerava hashes diferentes e entrava duas
    # vezes. Era a duplicação que ninguém conseguia explicar.
    #
    # Agora a fonte é única: services/utils.PISTAS_COLUNAS_VENDAS.
    cols = svc_utils.detectar_colunas_vendas(dft)
    col_data = cols["data"]
    col_prod = cols["produto"]
    col_lab = cols["laboratorio"]
    col_qtd = cols["quantidade"]
    col_vlr = cols["valor"]
    col_org = cols["cliente"]
    col_uf = cols["uf"]
    col_nf = cols["nf"]
    col_serie = cols["serie"]
    col_obs = cols["obs"]

    ausentes = [n for n, c in [("PRODUTO", col_prod), ("LABORATORIO", col_lab),
                                ("QTD", col_qtd), ("VALOR", col_vlr)] if not c]
    if ausentes:
        raise ValueError(f"Colunas obrigatórias não encontradas: {', '.join(ausentes)}. "
                         f"Colunas no arquivo: {list(dft.columns)}")

    # Data: parser robusto compartilhado.
    #
    # ATENÇÃO (corrigido em 04/08/2026): o código anterior era
    #     dft[col] = dft[col].astype(str).str.strip()
    #     dft[col] = pd.to_datetime(dft[col], format="%d/%m/%Y", errors="coerce")
    #     if dft[col].isna().all():
    #         dft[col] = pd.to_datetime(dft[col], errors="coerce")
    # O segundo to_datetime lia a coluna JÁ sobrescrita por NaT — os valores
    # originais tinham sido destruídos na linha anterior, então o fallback não
    # tinha como funcionar. No relatório ADM, cuja data vem como datetime e
    # virava a string "2024-01-02 00:00:00", o formato "%d/%m/%Y" rejeitava
    # tudo e DATA_EMISSAO ficava nula em 100% das linhas. O relatório do
    # MobileLink, que traz "01/07/2026", passava — daí o sintoma parecer
    # aleatório: dependia de qual planilha era importada.
    if col_data:
        dft[col_data] = svc_utils.parse_coluna_data_planilha(dft[col_data])

    # Montar DataFrame normalizado
    df_banco = pd.DataFrame()
    df_banco["PRODUTO"] = dft[col_prod]
    df_banco["LABORATORIO"] = dft[col_lab]
    df_banco["QUANTIDADE"] = dft[col_qtd].apply(svc_utils.to_float_qtd)
    df_banco["VALOR_TOTAL"] = dft[col_vlr].apply(svc_utils.to_float)
    df_banco["UF"] = dft[col_uf].apply(svc_utils.normalizar_uf) if col_uf else "ND"
    df_banco["CLIENTE"] = dft[col_org] if col_org else "ND"
    df_banco["DATA_EMISSAO"] = (
        dft[col_data].dt.strftime("%Y-%m-%d") if col_data else None
    )
    df_banco["ARQUIVO_ORIGEM"] = nome
    df_banco["NUMERO_NF"] = dft[col_nf] if col_nf else ""
    df_banco["SERIE_NF"] = dft[col_serie] if col_serie else ""
    df_banco["OBSERVACOES"] = dft[col_obs] if col_obs else ""
    df_banco["EMPENHO"] = ""
    df_banco["MODALIDADE"] = ""
    df_banco["CONTRATO"] = ""

    # Extrair empenho/contrato das observações
    import re
    if col_obs:
        for idx, row in dft.iterrows():
            obs = str(row.get(col_obs, "")) if col_obs in dft.columns else ""
            emp = re.search(r"(?:EMP|EMPENHO)[:\s#]*([A-Z0-9/_\-]+)", obs.upper())
            ct = re.search(r"(?:CT|CONTRATO)[:\s#]*([A-Z0-9/_\-]+)", obs.upper())
            if emp:
                df_banco.at[idx, "EMPENHO"] = emp.group(1).strip()
            if ct:
                df_banco.at[idx, "CONTRATO"] = ct.group(1).strip()

    # Hash para deduplicação
    df_banco["HASH_REGISTRO"] = svc_utils.hash_venda(df_banco)
    df_banco = df_banco.dropna(subset=["PRODUTO", "LABORATORIO"])
    df_banco = df_banco[df_banco["QUANTIDADE"] > 0]

    antes = len(df_banco)
    # CORRIGIDO em 07/12/2026 (item 6 dos riscos): o retorno era ignorado. Com
    # o banco travado ou o disco cheio, `inserir_vendas` devolvia (False, erro),
    # a rota respondia "ok" e ainda marcava a data da importação — a tela dizia
    # "importado hoje" sem nenhuma venda nova gravada.
    ok, msg = backend.db.inserir_vendas(df_banco)
    if not ok:
        raise FalhaGravacaoVendas(msg)
    return {"registros": antes, "arquivo": nome}


@router.post("/vendas")
async def importar_vendas(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Recebe planilha Excel/CSV de vendas, detecta colunas automaticamente
    e insere no banco com deduplicação por hash (igual ao desktop).
    Apenas administradores podem importar.
    """
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in (".xlsx", ".xls", ".csv"):
        raise HTTPException(status_code=400, detail="Apenas .xlsx, .xls ou .csv são aceitos.")

    conteudo = await file.read()

    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(conteudo)
        tmp_path = tmp.name

    try:
        result = _processar_arquivo_vendas(tmp_path, file.filename, backend)
        # Passo único de toda importação de vendas (07/12/2026): marca a data,
        # limpa os caches e REAGREGA o resumo — antes o upload manual não
        # reagregava e o Dashboard Comparativo ficava com os totais velhos.
        pos = pos_importacao_vendas(backend)
        return {"ok": True, **result, "agregado": (pos.get("agregado") or {}).get("total")}
    except FalhaGravacaoVendas as e:
        logger.error("Vendas NÃO gravadas (%s): %s", file.filename, e)
        raise HTTPException(status_code=500, detail=(
            "As vendas NÃO foram gravadas no banco, e a data da última importação "
            "não mudou. Tente de novo em alguns minutos; se repetir, avise o administrador."))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=mensagem_erro_segura(e))
    except Exception as e:
        logger.exception("Erro ao importar vendas")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass
