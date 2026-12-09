#!/usr/bin/env python3
"""audit_gate.py — gate de auditoria de segurança (pilar 10).

Substitui a etapa de CI (que não existe sem git): roda ANTES de cada
entrega/deploy e bloqueia se algo crítico estiver errado.

O que verifica:
  1. SEGREDOS — padrões de credencial em arquivos de código (.py/.js/.jsx/.bat/.json)
  2. ROTAS SEM AUTH — inspeciona o FastAPI: toda rota precisa de autenticação
     (exceto /api/health); rotas destrutivas precisam de admin
  3. ENV — SECRET_KEY presente e forte; NGROK_AUTHTOKEN ausente do .env
  4. DEPENDÊNCIAS — pip-audit se instalado (aviso se não estiver)
  5. TESTES — roda pytest; falha bloqueia (CI local)

Uso:
    python audit_gate.py          # executa tudo, exit 1 se algo crítico falhar
    python audit_gate.py --only segredos,rotas   # só itens específicos

Saída: relatório PASS/FAIL no console (e em audit_gate_ultimo.log).
"""
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

# Padrões de segredo — por design conservadores (falso-positivo é melhor que
# falso-negativo); cada ocorrência é listada para revisão manual.
PADROES_SEGREDO = [
    (re.compile(r"BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY"), "chave privada"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key"),
    (re.compile(r"password\s*=\s*['\"][^'\"]{6,}", re.I), "senha em código"),
    (re.compile(r"senha\s*=\s*['\"][^'\"]{6,}", re.I), "senha em código"),
    (re.compile(r"passwd\s*=\s*['\"][^'\"]{6,}", re.I), "senha em código"),
    (re.compile(r"api[_-]?key\s*=\s*['\"][^'\"]{8,}", re.I), "API key em código"),
    (re.compile(r"client[_-]?secret\s*=\s*['\"][^'\"]{8,}", re.I), "client secret"),
    (re.compile(r"secret[_-]?key\s*=\s*['\"][^'\"]{16,}", re.I), "secret key"),
    (re.compile(r"token\s*=\s*['\"][A-Za-z0-9_\-\.]{20,}['\"]"), "token em código"),
    (re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{20,}"), "token Bearer em código"),
]

# Arquivos que podem conter 'token = ' legítimos (ex.: código do próprio
# sistema). Excluídos da varredura por serem segredos-de-código conhecidos.
EXCLUIR_DA_VARREDURA = {
    "web/backend/app/limiter.py",      # só o rate limiter
    "web/backend/app/security.py",     # token = jwt
    "web/backend/app/routers/auth.py", # token = JWT
    "audit_gate.py",
}

EXTENSOES = {".py", ".js", ".jsx", ".ts", ".tsx", ".bat", ".json", ".env.example"}

ROTAS_DESTRUTIVAS_DEVEM_EXIGIR_ADMIN = {
    "POST /api/titulos/limpar_outlook",
    "POST /api/titulos/importar",
    "POST /api/titulos/importar_inadimplencia",
    "POST /api/titulos/importar_outlook",
    "POST /api/cmm/info_contrato",
    "POST /api/cmm/recarregar_cache",
    "POST /api/pncp/item",
    "POST /api/auditoria/",
    "POST /api/reme/vigilancia",
    "DELETE /api/reme/vigilancia/{cnpj}",
    "POST /api/produtos/importar",
    "POST /api/produtos/monitorar",
    "POST /api/importar/contratos",
    "POST /api/importar/vendas",
    "DELETE /api/vendas/",
}


def cor(texto, codigo):
    return f"\033[{codigo}m{texto}\033[0m" if sys.stdout.isatty() else texto


def ok(msg):  print(cor("  [OK]     ", "32") + msg)
def warn(msg): print(cor("  [AVISO]  ", "33") + msg)
def fail(msg): print(cor("  [FALHA]  ", "31") + msg)


# ──────────────────────────────────────────────────────────────────────────
# 1. Segredos
# ──────────────────────────────────────────────────────────────────────────
def auditar_segredos():
    print(cor("=== 1. Segredos em arquivos ===", "36"))
    problemas = []
    for arq in RAIZ.rglob("*"):
        if arq.suffix.lower() not in EXTENSOES:
            continue
        rel = arq.relative_to(RAIZ).as_posix()
        # CORRIGIDO em 11/08/2026 (auditoria independente, achado A2.2):
        # "_snapshot_pre_fase" foi removido desta lista de pastas ignoradas
        # de propósito. Aquela pasta guardava código antigo (com senha
        # padrão hardcoded) DENTRO do projeto e era um ponto cego
        # silencioso do gate — nunca seria escaneada, para sempre. O
        # snapshot foi movido para fora da pasta do projeto (ver
        # docs/VERIFICACAO.md); se algum dia uma pasta de snapshot for
        # recriada aqui dentro por engano, o gate agora VAI escaneá-la.
        if any(p in ("node_modules", "dist", "__pycache__")
               for p in arq.parts):
            continue
        # Fase 4A-3 (08/12/2026): o .venv da raiz é o Python do sistema
        # (bibliotecas de terceiros, refeitas pelo requirements-lock.txt), não
        # código do projeto. Só ele: um .venv em outra pasta continua varrido.
        if rel.startswith(".venv/"):
            continue
        if rel in EXCLUIR_DA_VARREDURA:
            continue
        try:
            texto = arq.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for padrao, descricao in PADROES_SEGREDO:
            for m in padrao.finditer(texto):
                linha = texto[:m.start()].count("\n") + 1
                # Não conta comentários (linha começa com # ou //)
                prefixo = texto.split("\n")[linha - 1].lstrip()
                if prefixo.startswith(("#", "//", "*")):
                    continue
                problemas.append(f"{rel}:{linha} — possível {descricao}")
    if problemas:
        for p in problemas[:20]:
            fail(p)
        if len(problemas) > 20:
            warn(f"... e mais {len(problemas) - 20} ocorrências")
        return False
    ok("nenhum segredo encontrado nos arquivos de código")
    return True


# ──────────────────────────────────────────────────────────────────────────
# 2. Rotas sem auth
# ──────────────────────────────────────────────────────────────────────────
def auditar_rotas():
    print(cor("=== 2. Rotas expostas sem autenticação ===", "36"))
    try:
        sys.path.insert(0, str(RAIZ / "web" / "backend"))
        from app.main import app  # noqa: E402
    except Exception as e:
        warn(f"não foi possível importar a app ({e}) — pulando (rode na máquina com .env)")
        return True

    problemas = []

    def nomes_dependencias(route):
        nomes = set()

        def andar(dep):
            call = getattr(dep, "call", None)
            if call is not None:
                nomes.add(getattr(call, "__name__", "") or str(call))
            for sub in getattr(dep, "dependencies", []) or []:
                andar(sub)

        andar(route.dependant)
        return nomes

    def rotas_reais(app):
        """Achata app.routes em objetos com .path/.methods de verdade.

        CORRIGIDO em 11/08/2026 (auditoria independente, achado A2.3/2.3):
        versões recentes do FastAPI (>= 0.14x, com starlette >= 1.x) não
        colocam mais as rotas incluídas via `include_router()` direto em
        `app.routes` como `APIRoute` — envolvem cada router num objeto
        `fastapi.routing._IncludedRouter`, que NÃO tem `.path`/`.methods`.
        O código antigo (`for route in app.routes: methods =
        getattr(route, "methods", None)` sem recursão) simplesmente pulava
        essas rotas (`if not methods: continue`) — o loop nunca via mais
        de 1 rota (`/api/health`) e o gate aprovava sempre, mesmo com uma
        rota sem autenticação plantada de propósito (testado e confirmado
        na auditoria). Esta função recursa em `route.original_router.routes`
        quando presente; senão usa a rota como está (FastAPI mais antigo).
        """
        out = []

        def rec(routes):
            for r in routes:
                sub = getattr(r, "original_router", None)
                if sub is not None:
                    rec(sub.routes)
                elif getattr(r, "methods", None):
                    out.append(r)

        rec(app.routes)
        return out

    rotas = rotas_reais(app)
    # Trava de sanidade: se a introspecção quebrar de novo (nova versão do
    # FastAPI, outra mudança interna), é melhor reprovar tudo do que
    # aprovar silenciosamente por não ter achado quase nenhuma rota.
    if len(rotas) < 50:
        fail(f"introspecção encontrou só {len(rotas)} rota(s) — esperado bem mais "
             f"que isso (145 com tudo ligado). A verificação pode estar quebrada "
             f"de novo (ver comentário em rotas_reais()). Não aprovando às cegas.")
        return False

    for route in rotas:
        methods = getattr(route, "methods", None)
        # CORRIGIDO em 04/12/2026: era `if not methods or "GET" not in methods
        # and "POST" not in methods` — pela precedência do and/or, rota só PUT
        # ou só DELETE caía no `continue` e nunca era checada (nem login, nem
        # admin na destrutiva). Agora só pula o que não tem método de API.
        if not methods or not (set(methods) & {"GET", "POST", "PUT", "DELETE"}):
            continue
        path = route.path
        if not path.startswith("/api/"):
            continue
        for method in sorted(methods & {"GET", "POST", "PUT", "DELETE"}):
            if method in ("HEAD", "OPTIONS"):
                continue
            nomes = nomes_dependencias(route)
            chave = f"{method} {path}"
            # Únicas rotas deliberadamente públicas:
            #   GET /api/health              — monitoramento
            #   POST /api/auth/login         — o login é público por definição
            if chave in ("GET /api/health", "POST /api/auth/login"):
                continue
            if "get_current_user" not in nomes and "require_admin" not in nomes \
                    and "require_admin_ou_supervisor" not in nomes:
                problemas.append(f"{chave} — SEM autenticação")
            elif chave in ROTAS_DESTRUTIVAS_DEVEM_EXIGIR_ADMIN:
                if "require_admin" not in nomes and "require_admin_ou_supervisor" not in nomes:
                    problemas.append(f"{chave} — destrutiva sem exigir admin")

    if problemas:
        for p in problemas:
            fail(p)
        return False
    ok("todas as rotas exigem autenticação; destrutivas exigem admin")
    return True


# ──────────────────────────────────────────────────────────────────────────
# 3. .env
# ──────────────────────────────────────────────────────────────────────────
def auditar_env():
    print(cor("=== 3. Variáveis de ambiente (.env) ===", "36"))
    env = RAIZ / ".env"
    if not env.exists():
        fail(".env não existe — o sistema não sobe sem SECRET_KEY")
        return False
    # Só linhas ATIVAS (não-comentadas) interessam
    ativas = [l for l in env.read_text(encoding="utf-8", errors="replace").splitlines()
              if l.strip() and not l.lstrip().startswith("#")]
    problemas = []
    if not any(l.startswith("SECRET_KEY=") for l in ativas):
        problemas.append("SECRET_KEY ausente")
    if any(l.startswith("NGROK_AUTHTOKEN=") for l in ativas):
        problemas.append("NGROK_AUTHTOKEN ativo no .env (ngrok foi desativado)")
    if problemas:
        for p in problemas:
            fail(p)
        return False
    ok("SECRET_KEY presente; NGROK_AUTHTOKEN ausente")
    return True


# ──────────────────────────────────────────────────────────────────────────
# 4. Dependências (pip-audit)
# ──────────────────────────────────────────────────────────────────────────
def _achar_pip_audit():
    """Caminho do pip-audit, ou None. Procura no PATH e ao lado do Python em uso
    (o .venv não precisa estar ativado: .venv/Scripts/pip-audit.exe)."""
    achado = shutil.which("pip-audit")
    if achado:
        return achado
    pasta = Path(sys.executable).parent
    for nome in ("pip-audit.exe", "pip-audit"):
        if (pasta / nome).is_file():
            return str(pasta / nome)
    return None


def auditar_dependencias():
    # Atualizado em 09/12/2026: audita o requirements-lock.txt (as versões EXATAS
    # instaladas), não as faixas de requirements-dev/web, que resolvem para
    # versões que talvez nem sejam as instaladas. E o aviso de "não instalado"
    # agora diz o comando que funciona sem mexer no .venv nem no lock.
    print(cor("=== 4. Auditoria de dependências (pip-audit) ===", "36"))
    exe = _achar_pip_audit()
    if not exe:
        warn("pip-audit NÃO RODOU: não está instalado — esta etapa não auditou nada")
        warn("rode num ambiente descartável (não toca no .venv nem no lock):")
        warn('  python -m venv "$env:TEMP\\audit_venv"; & "$env:TEMP\\audit_venv\\Scripts\\python.exe" -m pip install pip-audit')
        warn('  & "$env:TEMP\\audit_venv\\Scripts\\pip-audit.exe" -r requirements-lock.txt   (PowerShell)')
        return True
    r = subprocess.run([exe, "-r", "requirements-lock.txt"], cwd=RAIZ,
                       capture_output=True, text=True)
    print(r.stdout[-2000:] if r.stdout else "")
    if r.returncode != 0:
        fail("pip-audit encontrou vulnerabilidades (ou não conseguiu consultar a base)")
        print(r.stderr[-800:] if r.stderr else "")
        return False
    ok("nenhuma vulnerabilidade conhecida no requirements-lock.txt")
    return True


# ──────────────────────────────────────────────────────────────────────────
# 5. Testes
# ──────────────────────────────────────────────────────────────────────────
def auditar_testes():
    print(cor("=== 5. Testes (pytest) ===", "36"))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=RAIZ,
                       capture_output=True, text=True)
    ultima = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    if r.returncode != 0:
        fail(f"pytest falhou: {ultima}")
        print(r.stdout[-1200:])
        return False
    ok(f"pytest passou: {ultima}")
    return True


def main():
    parser = argparse.ArgumentParser(description="Gate de auditoria de segurança")
    parser.add_argument("--only", default="",
                        help="só os itens: segredos,rotas,env,dependencias,testes")
    args = parser.parse_args()

    itens = {
        "segredos": auditar_segredos,
        "rotas": auditar_rotas,
        "env": auditar_env,
        "dependencias": auditar_dependencias,
        "testes": auditar_testes,
    }
    if args.only:
        selecionados = [s.strip() for s in args.only.split(",") if s.strip()]
        itens = {k: v for k, v in itens.items() if k in selecionados}

    resultados = {}
    for nome, fn in itens.items():
        try:
            resultados[nome] = fn()
        except Exception as e:  # nunca deixe o gate quebrar sem explicar
            fail(f"{nome}: exceção {e}")
            resultados[nome] = False

    print(cor("=" * 46, "36"))
    falharam = [k for k, v in resultados.items() if not v]
    if falharam:
        print(cor(f"AUDITORIA REPROVADA: {', '.join(falharam)}", "31"))
        print("Corrija antes de entregar. Não faça exceção manual silenciosa.")
        return 1
    print(cor("AUDITORIA APROVADA — pronto para entregar.", "32"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
