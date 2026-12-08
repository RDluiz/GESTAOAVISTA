@echo off
title GESTAO A VISTA - Local (so este computador)
cd /d "%~dp0"

REM 07/12/2026 (Fase 3, item 8): API e Vite escutam SO em 127.0.0.1 e sem
REM --reload. Antes era --host 0.0.0.0 (toda a rede). Os consultores acessam
REM de fora pelo Cloudflare Tunnel + Access ou pelo Tailscale (tailscale serve),
REM que encaminham para 127.0.0.1 - NUNCA por porta aberta no roteador.
REM O --reload so vem pelo start_dev.bat (parametro dev), que NAO e para producao.
set "RELOAD="
if /i "%~1"=="dev" set "RELOAD=--reload"
color 0A

echo.
echo  =============================================
echo     GESTAO A VISTA - Iniciando (so este computador)
echo  =============================================
echo.

REM ============================================
REM  [1/4] Pre-requisitos
REM ============================================
echo  [1/4] Verificando requisitos...
echo.

REM 08/12/2026 (Fase 4A-3): o Python do sistema e o do .venv da raiz, nunca o
REM compartilhado da maquina (outros programas exigem outras versoes).
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" goto sem_python
echo    - Python do sistema: OK

where node >nul 2>&1
if errorlevel 1 goto sem_node
echo    - Node.js: OK

REM ============================================
REM  [2/4] Dependencias do Backend
REM ============================================
echo.
echo  [2/4] Verificando dependencias do Backend...
REM 08/12/2026 (Fase 4A-3): conferia tambem o sqlalchemy, que o sistema nao usa
REM e o lock nao traz - no .venv a conferencia falharia sempre - e instalava pelas
REM faixas do requirements.txt. Agora so as versoes do lock, no .venv.
"%PY%" -c "import fastapi, uvicorn" >nul 2>&1
if not errorlevel 1 goto backend_deps_ok
echo  [INFO] Instalando dependencias Python - versoes do requirements-lock.txt...
"%PY%" -m pip install -r "%~dp0..\requirements-lock.txt"
:backend_deps_ok
echo    - Backend: OK

REM ============================================
REM  [3/4] Dependencias do Frontend
REM ============================================
echo.
echo  [3/4] Verificando dependencias do Frontend...
if exist "frontend\node_modules" goto frontend_deps_ok
echo  [INFO] Instalando dependencias Node.js...
cd frontend
call npm install
cd ..
if not exist "frontend\node_modules" goto erro_node_install
:frontend_deps_ok
echo    - Frontend: OK

REM ============================================
REM  [4/4] Iniciar servicos
REM ============================================
echo.
echo  =============================================
echo   [4/4] Iniciando servicos...
echo  =============================================
echo.

REM --- Backend (porta 8000, so neste computador) ---
"%PY%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" >nul 2>&1
if not errorlevel 1 goto backend_ok
echo  [INICIANDO] Backend...
REM --no-proxy-headers: o uvicorn nao troca o IP da conexao pelo X-Forwarded-For
REM (PROXY_CONFIAVEL no .env, 07/12/2026).
start "GESTAO-BACKEND" cmd /k "cd /d "%~dp0backend" && title GESTAO BACKEND && echo Backend em http://localhost:8000 && "%PY%" -m uvicorn app.main:app %RELOAD% --port 8000 --host 127.0.0.1 --no-proxy-headers"
echo  [AGUARDANDO] Backend iniciar (6 segundos)...
ping -n 7 127.0.0.1 >nul
goto frontend_start
:backend_ok
echo  [OK] Backend ja esta rodando em http://localhost:8000

:frontend_start
REM --- Frontend (porta 5174, so neste computador) ---
"%PY%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5174')" >nul 2>&1
if not errorlevel 1 goto frontend_ok
echo  [INICIANDO] Frontend...
start "GESTAO-FRONTEND" cmd /k "cd /d "%~dp0frontend" && title GESTAO FRONTEND && npm run dev -- --host 127.0.0.1"
echo  [AGUARDANDO] Frontend iniciar (12 segundos)...
ping -n 13 127.0.0.1 >nul
goto resumo
:frontend_ok
echo  [OK] Frontend ja esta rodando em http://localhost:5174

REM ============================================
REM  RESUMO FINAL
REM ============================================
:resumo
echo.
echo  =============================================
echo   SISTEMA INICIADO (so neste computador)
echo.
echo   NESTE COMPUTADOR:
echo    - Frontend: http://localhost:5174
echo    - Backend:  http://localhost:8000
echo.
echo   ACESSO DE FORA DESTE COMPUTADOR: so pelo Cloudflare
echo   Tunnel + Access ou pelo Tailscale (tailscale serve).
echo   Nunca abra porta no roteador nem libere 5174/8000
echo   no Firewall do Windows.
echo.
echo   LOGIN: use seu usuario e senha cadastrados. Se voce
echo   nunca logou, veja o console do backend no 1o boot: se
echo   nao existir nenhum admin ativo, um e criado com senha
echo   aleatoria impressa uma unica vez ali.
echo  =============================================
echo.

REM O navegador abre em localhost, nao em 127.0.0.1: a origem da pagina muda
REM o CORS (CORS_ORIGINS libera http://localhost:5174; o ReservasPage.jsx chama
REM http://localhost:8000 direto) e o token e as preferencias salvos no navegador.
start http://localhost:5174

echo.
echo  Pressione qualquer tecla para fechar esta janela...
echo  (Backend e Frontend continuam abertos em segundo plano)
echo.
pause
goto :eof

REM ============================================
REM  Tratamento de erros
REM ============================================
:sem_python
echo  [ERRO] Python do sistema nao encontrado em .venv! Rode o install.bat desta pasta.
pause
goto :eof

:sem_node
echo  [ERRO] Node.js nao encontrado!
pause
goto :eof

:erro_node_install
echo  [ERRO] Falha ao instalar dependencias Node.js!
pause
goto :eof
