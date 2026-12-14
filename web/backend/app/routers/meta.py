"""
Endpoints de metadados de importação.
GET /api/meta/importacoes — retorna datas da última importação de cada módulo.
"""
from datetime import datetime
from fastapi import APIRouter, Depends
from app.deps import get_current_user, get_backend, require_admin

router = APIRouter(prefix="/api/meta", tags=["meta"])

# Chaves usadas em app_meta para cada módulo
CHAVES = {
    "vendas":            "vendas_ultima_importacao",
    "contratos":         "contratos_ultima_importacao",
    "reservas":          "reservas_ultima_importacao",
    "titulos_csv":       "titulos_ultima_importacao_csv",
    "titulos_outlook":   "titulos_ultima_importacao_outlook",
}


def set_import_date(backend, chave: str) -> str:
    """Salva o datetime atual em app_meta e retorna a string ISO gravada."""
    agora = datetime.now().isoformat(timespec="minutes")
    try:
        backend.db.set_meta(chave, agora)
    except Exception:
        pass
    return agora


def fmt_date(iso_str: str | None) -> str | None:
    """Converte ISO para 'DD/MM/YY HH:MM' ou None."""
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%d/%m/%y %H:%M")
    except Exception:
        return iso_str[:16] if iso_str else None


@router.get("/importacoes")
def get_importacoes(
    current_user: dict = Depends(get_current_user),
    backend=Depends(get_backend),
):
    """Retorna a data da última importação de cada módulo."""
    result = {}
    for modulo, chave in CHAVES.items():
        raw = backend.db.get_meta(chave)
        result[modulo] = fmt_date(raw)
    return result


@router.get("/atualizacao")
def get_atualizacao(current_user: dict = Depends(require_admin)):
    """Há versão nova do sistema no GitHub esperando a próxima abertura? (10/12/2026)
    Só o admin (é quem fecha e abre o sistema). Devolve só o número de alterações,
    nunca nomes de arquivo. Ver app/verificador_codigo.py."""
    from app.verificador_codigo import ler_disponivel
    return ler_disponivel()
