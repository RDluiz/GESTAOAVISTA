"""Endpoints de Configurações do sistema."""
import json
import logging
import os
import pathlib
import sqlite3
import sys
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Optional, List
from app.deps import get_current_user, require_admin, get_backend, get_user_setor
from app.erro_seguro import erro_interno, mensagem_erro_segura
from app.config import BASE_DIR, WEB_DB_PATH

router = APIRouter(prefix="/api/config", tags=["config"])
logger = logging.getLogger("oncoprod.config")

# Caminho absoluto do config.json — sobe 4 níveis a partir deste arquivo
_CONFIG_PATH = pathlib.Path(__file__).resolve().parents[4] / "config.json"

# 07/12/2026 (Fase 4A-2): sem e-mail nem domínio da empresa nos padrões;
# os reais ficam só no config.json local (fora do git). Sem eles, a tela
# mostra os campos em branco.
_DEFAULTS = {
    "email": {
        "alvo":            "",
        "pasta_outlook":   "Relatorios",
        "texto_anexo":     "RESERVA",
        "aba_origem":      "RELATORIO RESERVAS",
        "email_cobranca":  "",
        "intro_cobranca":  "Prezado(a),\n\nGostaríamos de informar que constam em aberto os seguintes títulos referentes ao seu fornecimento:",
        "rodape_cobranca": "Solicitamos a regularização dos valores acima o quanto antes, a fim de evitar eventuais restrições.\n\nEm caso de dúvidas, estamos à disposição.\n\nAtenciosamente,",
    },
    "auditoria": {"dias": 15},
}


def _ler_config() -> dict:
    """Lê config.json do disco a cada chamada (nunca usa cache)."""
    try:
        if _CONFIG_PATH.exists():
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Erro ao ler config.json: {e}")
    return {}


def _salvar_config(cfg: dict) -> bool:
    try:
        with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=4, ensure_ascii=False)
        return True
    except Exception as e:
        logger.error(f"Erro ao salvar config.json: {e}")
        return False


def _merge_dict_profundo(destino: dict, origem: dict) -> None:
    """Mescla `origem` em `destino` recursivamente: dict entra em dict (uma
    chave editada não apaga as irmãs que não vieram no payload); qualquer
    outro tipo (str, int, bool, list) sobrescreve direto."""
    for chave, valor in (origem or {}).items():
        if isinstance(valor, dict) and isinstance(destino.get(chave), dict):
            _merge_dict_profundo(destino[chave], valor)
        else:
            destino[chave] = valor


def _get(cfg: dict, *keys, default=None):
    """Lê valor aninhado ou retorna default."""
    obj = cfg
    for k in keys:
        if isinstance(obj, dict):
            obj = obj.get(k)
        else:
            return default
        if obj is None:
            return default
    return obj if obj is not None else default


def _get_config_module():
    """Carrega o módulo config/settings.py do projeto raiz (usado apenas para MAPA_CONSULTORES)."""
    try:
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))
        from config import settings as cfg
        return cfg
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao carregar módulo de configuração: {mensagem_erro_segura(e)}")


class ConfigUpdate(BaseModel):
    email_alvo: Optional[str] = None
    pasta_outlook: Optional[str] = None
    texto_anexo: Optional[str] = None
    aba_origem: Optional[str] = None
    email_cobranca: Optional[str] = None
    intro_cobranca: Optional[str] = None
    rodape_cobranca: Optional[str] = None
    auditoria_dias: Optional[int] = None
    # Auditoria — palavras-chave (separadas por ;)
    pastas_auditoria: Optional[str] = None
    ignorar_assuntos: Optional[str] = None
    bloquear_dominios: Optional[str] = None
    termos_busca_auditoria: Optional[str] = None
    # Notificação Extrajudicial — dict livre {razao_social, cnpj, endereco,
    # cidade_origem, uf_origem, prazo_dias_uteis, textos: {...}}. Fica como
    # dict (não campos individuais) porque `textos` sozinho já tem ~15
    # chaves — ver services/notificacao_service.py e config/settings.py
    # (get_config_notificante) para a lista completa e os defaults.
    notificante: Optional[dict] = None


@router.get("/")
def get_config(
    current_user: dict = Depends(require_admin),
):
    """Retorna a configuração atual do sistema — lê config.json do disco."""
    raw = _ler_config()
    d   = _DEFAULTS
    cfg_mod = _get_config_module()
    return {
        "email": {
            "alvo":            _get(raw, "email", "alvo",            default=d["email"]["alvo"]),
            "pasta_outlook":   _get(raw, "email", "pasta_outlook",   default=d["email"]["pasta_outlook"]),
            "texto_anexo":     _get(raw, "email", "texto_anexo",     default=d["email"]["texto_anexo"]),
            "aba_origem":      _get(raw, "email", "aba_origem",      default=d["email"]["aba_origem"]),
            "email_cobranca":  _get(raw, "email", "email_cobranca",  default=d["email"]["email_cobranca"]),
            "intro_cobranca":  _get(raw, "email", "intro_cobranca",  default=d["email"]["intro_cobranca"]),
            "rodape_cobranca": _get(raw, "email", "rodape_cobranca", default=d["email"]["rodape_cobranca"]),
        },
        "auditoria": {
            "dias": _get(raw, "auditoria", "dias", default=d["auditoria"]["dias"]),
        },
        "pastas_auditoria": _get(raw, "pastas", "auditoria", default=[]),
        "ignorar_assuntos": _get(raw, "pastas", "ignorar_assuntos", default=[
            "AGENDAMENTO", "PROGRAMACAO", "COTACAO", "ORCAMENTO",
            "PEDIDO DE COMPRA", "SOLICITACAO DE CERTIDOES", "ESPELHO"
        ]),
        "bloquear_dominios": _get(raw, "pastas", "bloquear_dominios", default=[]),
        "termos_busca_auditoria": _get(raw, "auditoria", "termos_busca", default=["NE", "EMPENHO", "NED", "AFM", "OF"]),
        "consultores": cfg_mod.MAPA_CONSULTORES,
        # Lido via get_config_notificante() (não via _DEFAULTS local) porque
        # já traz os ~15 textos legais padrão prontos — duplicar esses
        # blocos de texto aqui também seria só mais um lugar pra ficar
        # desatualizado. Já relê o disco fresco por dentro.
        "notificante": cfg_mod.get_config_notificante(),
    }


@router.post("/")
def update_config(
    body: ConfigUpdate,
    current_user: dict = Depends(require_admin),
):
    """Atualiza configurações e persiste no config.json — lê e escreve do disco."""
    config_obj = _ler_config()

    # Garante seções
    config_obj.setdefault("email", {})
    config_obj.setdefault("auditoria", {})
    config_obj.setdefault("pastas", {})

    # Atualiza apenas os campos enviados
    if body.email_alvo      is not None: config_obj["email"]["alvo"]            = body.email_alvo
    if body.pasta_outlook   is not None: config_obj["email"]["pasta_outlook"]   = body.pasta_outlook
    if body.texto_anexo     is not None: config_obj["email"]["texto_anexo"]     = body.texto_anexo
    if body.aba_origem      is not None: config_obj["email"]["aba_origem"]      = body.aba_origem
    if body.email_cobranca  is not None: config_obj["email"]["email_cobranca"]  = body.email_cobranca
    if body.intro_cobranca  is not None: config_obj["email"]["intro_cobranca"]  = body.intro_cobranca
    if body.rodape_cobranca is not None: config_obj["email"]["rodape_cobranca"] = body.rodape_cobranca
    if body.auditoria_dias  is not None: config_obj["auditoria"]["dias"]        = max(1, min(365, body.auditoria_dias))

    # Palavras-chave da auditoria (string separada por ; → lista)
    if body.pastas_auditoria is not None:
        config_obj["pastas"]["auditoria"] = [p.strip() for p in body.pastas_auditoria.split(";") if p.strip()]
    if body.ignorar_assuntos is not None:
        config_obj["pastas"]["ignorar_assuntos"] = [p.strip() for p in body.ignorar_assuntos.split(";") if p.strip()]
    if body.bloquear_dominios is not None:
        config_obj["pastas"]["bloquear_dominios"] = [p.strip() for p in body.bloquear_dominios.split(";") if p.strip()]
    if body.termos_busca_auditoria is not None:
        config_obj["auditoria"]["termos_busca"] = [t.strip() for t in body.termos_busca_auditoria.split(";") if t.strip()]

    # Notificação Extrajudicial — merge PROFUNDO (não raso): o payload só
    # traz o que a aba ativa editou (ex.: só "suspensao.textos.credora"), e
    # um merge raso apagaria tudo que não veio junto (os outros 14 textos do
    # modelo de Inadimplemento, os dados do signatário da Suspensão etc.).
    if body.notificante is not None:
        config_obj.setdefault("notificante", {})
        _merge_dict_profundo(config_obj["notificante"], body.notificante)

    if not _salvar_config(config_obj):
        raise HTTPException(status_code=500, detail="Erro ao salvar configuração")

    return {"ok": True, "mensagem": "Configurações salvas com sucesso."}


# ---------------------------------------------------------------------------
# POST /api/config/otimizar_banco — VACUUM + ANALYZE
# ---------------------------------------------------------------------------
@router.post("/otimizar_banco")
def otimizar_banco(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Executa VACUUM + ANALYZE — reorganiza o SQLite e otimiza queries."""
    try:
        resultado = backend.db.otimizar_banco()
        return resultado
    except Exception as e:
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# POST /api/config/zerar_banco — Zona de Risco: reset total do banco de dados
# ---------------------------------------------------------------------------

_FRASE_CONFIRMACAO_ZERAR = "ZERAR"


class ZerarBancoRequest(BaseModel):
    confirmacao: str
    preservar_manuais: bool = False


@router.post("/zerar_banco")
def zerar_banco(
    body: ZerarBancoRequest,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Reset TOTAL do banco de dados (vendas, contratos, reservas, títulos,
    inadimplência e histórico de arquivos importados) para permitir uma
    reimportação completa do zero e verificar se tudo bate certo.

    Se preservar_manuais=True, NÃO apaga os dados preenchidos manualmente por
    usuários — nº de pacientes, estoque manual/secretaria/calculado,
    prioridade/oportunidade (contratos_info_extra), ajustes de estoque
    (ajustes_estoque) e unificações manuais de clientes (clientes_unificados).

    Ação destrutiva e IRREVERSÍVEL. Exige que o admin envie a frase de
    confirmação exata ("ZERAR") — validada aqui no servidor, não confiando
    apenas na confirmação do frontend.

    Não afeta usuários/login nem as configurações em config.json.
    """
    if str(body.confirmacao or "").strip().upper() != _FRASE_CONFIRMACAO_ZERAR:
        raise HTTPException(
            status_code=400,
            detail=f'Confirmação incorreta. Digite exatamente "{_FRASE_CONFIRMACAO_ZERAR}" para confirmar.',
        )
    try:
        sucesso, resultado = backend.db.zerar_banco_completo(preservar_manuais=body.preservar_manuais)

        # Invalida caches em memória que podem sobreviver ao reset do SQLite.
        #
        # Cada um é independente e vive num módulo diferente; se um falhar, os
        # outros ainda precisam ser limpos — daí o try por item. Sem isso a
        # tela continua mostrando os dados antigos até reiniciar o servidor.
        for limpar in (
            ("app.routers.cmm", "invalidar_cache_vendas"),
            ("app.routers.contratos", "invalidar_cache_contratos"),
            ("services.pncp_service", "invalidar_cache_flags"),
        ):
            try:
                modulo = __import__(limpar[0], fromlist=[limpar[1]])
                getattr(modulo, limpar[1])()
            except Exception:
                logger.warning("Não consegui invalidar %s.%s", *limpar)

        if not sucesso:
            logger.error(f"Zerar banco concluído com erros: {resultado}")
            raise HTTPException(status_code=500, detail=f"Erro parcial ao zerar o banco: {resultado}")

        total = len(resultado.get("tabelas_limpas", []))
        preservadas = resultado.get("tabelas_preservadas", [])
        msg = f"Banco de dados zerado com sucesso ({total} tabelas limpas)."
        if preservadas:
            msg += f" Preservados os dados manuais de: {', '.join(preservadas)}."
        msg += " Pronto para reimportação completa."
        return {
            "ok": True,
            "mensagem": msg,
            "detalhes": resultado,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao zerar banco de dados")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# GET /api/config/consultores — lista todos os consultores
# ---------------------------------------------------------------------------


@router.get("/consultores")
def listar_consultores(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Retorna a lista completa de consultores (nome, ufs, clientes, ativo)."""
    try:
        consultores = backend.db.listar_consultores()
        return consultores
    except Exception as e:
        logger.exception("Erro ao listar consultores")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# GET /api/config/consultores/mapa — retorna apenas o mapa UFs (compatibilidade)
# ---------------------------------------------------------------------------


@router.get("/consultores/mapa")
def listar_consultores_mapa(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna o mapa de consultores no formato {nome: [UFs]} (compatibilidade com frontend).

    Inclui TODOS os consultores, mesmo os que não têm UFs (apenas clientes).

    Isolamento (10/08/2026): antes QUALQUER usuário via as UFs de todos os
    consultores (vazava a geografia da equipe). Agora o consultor só recebe o
    próprio mapa; admin/supervisor recebem completo.
    """
    try:
        consultores = backend.db.listar_consultores()
        resultado = {}
        for c in consultores:
            if get_user_setor(current_user) and c["nome"] != get_user_setor(current_user):
                continue
            resultado[c["nome"]] = c["ufs"]
        return resultado
    except Exception as e:
        logger.exception("Erro ao listar mapa de consultores")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# POST /api/config/consultores — criar novo consultor
# ---------------------------------------------------------------------------


class CriarConsultorRequest(BaseModel):
    nome: str
    ufs: list[str] = []
    clientes: list[str] = []


@router.post("/consultores", status_code=201)
def criar_consultor(
    body: CriarConsultorRequest,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Cria um novo consultor com UFs e/ou clientes específicos."""
    nome = body.nome.upper().strip()
    if not nome:
        raise HTTPException(status_code=400, detail="Nome do consultor é obrigatório")

    ufs = [u.upper().strip() for u in body.ufs if u.strip()]
    clientes = [c.upper().strip() for c in body.clientes if c.strip()]

    resultado = backend.db.criar_consultor(nome, ufs=ufs, clientes=clientes)
    if not resultado.get("ok"):
        raise HTTPException(status_code=409, detail=resultado.get("mensagem", "Erro ao criar consultor"))

    # Invalida cache
    try:
        from app.mapa import invalidar_cache_consultores
        invalidar_cache_consultores()
    except Exception as e:
        logger.warning("Cache não invalidado (%s) — a tela pode mostrar dado velho.", e)

    return resultado


# ---------------------------------------------------------------------------
# PUT /api/config/consultores/{nome} — atualizar consultor
# ---------------------------------------------------------------------------


class AtualizarConsultorRequest(BaseModel):
    ufs: list[str] | None = None
    clientes: list[str] | None = None


@router.put("/consultores/{nome}")
def atualizar_consultor(
    nome: str,
    body: AtualizarConsultorRequest,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Atualiza UFs e/ou clientes de um consultor existente."""
    nome_up = nome.upper().strip()

    ufs = None
    if body.ufs is not None:
        ufs = [u.upper().strip() for u in body.ufs if u.strip()]
    clientes = None
    if body.clientes is not None:
        clientes = [c.upper().strip() for c in body.clientes if c.strip()]

    resultado = backend.db.atualizar_consultor(nome_up, ufs=ufs, clientes=clientes)
    if not resultado.get("ok"):
        raise HTTPException(status_code=404, detail=resultado.get("mensagem", "Erro ao atualizar consultor"))

    # Invalida cache
    try:
        from app.mapa import invalidar_cache_consultores
        invalidar_cache_consultores()
    except Exception as e:
        logger.warning("Cache não invalidado (%s) — a tela pode mostrar dado velho.", e)

    return resultado


# ---------------------------------------------------------------------------
# DELETE /api/config/consultores/{nome} — excluir consultor
# ---------------------------------------------------------------------------


@router.delete("/consultores/{nome}")
def excluir_consultor(
    nome: str,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Exclui um consultor da tabela consultores."""
    nome_up = nome.upper().strip()

    resultado = backend.db.excluir_consultor(nome_up)
    if not resultado.get("ok"):
        raise HTTPException(status_code=404, detail=resultado.get("mensagem", "Erro ao excluir consultor"))

    # Invalida cache
    try:
        from app.mapa import invalidar_cache_consultores
        invalidar_cache_consultores()
    except Exception as e:
        logger.warning("Cache não invalidado (%s) — a tela pode mostrar dado velho.", e)

    return resultado


# ---------------------------------------------------------------------------
# GET /api/config/clientes-disponiveis — lista de clientes/órgãos para autocomplete
# ---------------------------------------------------------------------------


@router.get("/clientes-disponiveis")
def clientes_disponiveis(
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """Retorna lista de todos os clientes/órgãos disponíveis nos dados (para autocomplete)."""
    try:
        return {"clientes": backend.db.clientes_disponiveis()}
    except Exception as e:
        logger.exception("Erro ao listar clientes disponíveis")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))


# ---------------------------------------------------------------------------
# POST /api/config/consultores/rename — renomeia consultor com propagação
# ---------------------------------------------------------------------------


class RenameConsultorRequest(BaseModel):
    nome_antigo: str
    nome_novo: str


@router.post("/consultores/rename")
def renomear_consultor(
    body: RenameConsultorRequest,
    current_user: dict = Depends(require_admin),
    backend=Depends(get_backend),
):
    """
    Renomeia um consultor em todos os locais do sistema:
    - config.json (fonte da verdade para o desktop)
    - Tabela consultores em dados.db
    - Registros em titulos.consultor
    - Registros em inadimplencia.consultor
    - Usuários web (users.setor) em web_users.db
    """
    antigo = body.nome_antigo.upper().strip()
    novo = body.nome_novo.upper().strip()

    if not antigo or not novo:
        raise HTTPException(status_code=400, detail="nome_antigo e nome_novo são obrigatórios")
    if antigo == novo:
        raise HTTPException(status_code=400, detail="Os nomes são iguais")

    # 1. Validar no config.json
    try:
        cfg = _ler_config()
        consultores = cfg.get("consultores", {})
        if antigo not in consultores:
            raise HTTPException(status_code=404, detail=f"Consultor '{antigo}' não encontrado")
        if novo in consultores:
            raise HTTPException(status_code=409, detail=f"Já existe um consultor com nome '{novo}'")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao ler config.json: {mensagem_erro_segura(e)}")

    estatisticas = {}

    try:
        # 2. Atualizar dados.db — titulos.consultor
        db = backend.db
        conn = db.get_connection()
        try:
            cur = conn.execute("UPDATE titulos SET consultor = ? WHERE consultor = ?", (novo, antigo))
            estatisticas["titulos_atualizados"] = cur.rowcount

            cur = conn.execute("UPDATE inadimplencia SET consultor = ? WHERE consultor = ?", (novo, antigo))
            estatisticas["inadimplencia_atualizados"] = cur.rowcount

            # 3. Atualizar tabela consultores
            cur = conn.execute(
                "UPDATE consultores SET nome = ?, updated_at = CURRENT_TIMESTAMP WHERE nome = ?",
                (novo, antigo)
            )
            estatisticas["consultores_tabela"] = cur.rowcount
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail=f"Erro ao atualizar dados.db: {mensagem_erro_segura(e)}")
        finally:
            conn.close()

        # 4. Atualizar web_users.db — users.setor
        try:
            web_conn = sqlite3.connect(str(WEB_DB_PATH))
            try:
                cur = web_conn.execute("UPDATE users SET setor = ? WHERE setor = ?", (novo, antigo))
                estatisticas["usuarios_web_atualizados"] = cur.rowcount
                web_conn.commit()
            except Exception as e:
                web_conn.rollback()
                logger.warning(f"Erro ao atualizar web_users.db: {e}")
                estatisticas["usuarios_web_atualizados"] = 0
                estatisticas["usuarios_web_erro"] = erro_interno(e)
            finally:
                web_conn.close()
        except Exception as e:
            logger.warning(f"Erro ao conectar em web_users.db: {e}")
            estatisticas["usuarios_web_atualizados"] = 0
            estatisticas["usuarios_web_erro"] = erro_interno(e)

        # 5. Atualizar config.json — trocar a chave
        ufs = consultores.pop(antigo)
        consultores[novo] = ufs
        cfg["consultores"] = consultores
        if not _salvar_config(cfg):
            raise HTTPException(status_code=500, detail="Erro ao salvar config.json")

        # 6. Invalidar cache do mapa.py
        try:
            from app.mapa import invalidar_cache_consultores
            invalidar_cache_consultores()
        except Exception as e:
            logger.warning(f"Erro ao invalidar cache do mapa: {e}")

        return {
            "ok": True,
            "mensagem": f"Consultor renomeado de '{antigo}' para '{novo}' com sucesso.",
            "estatisticas": estatisticas,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Erro ao renomear consultor")
        raise HTTPException(status_code=500, detail=mensagem_erro_segura(e))
