@echo off
title GESTAO A VISTA - Inicio Rapido
cd /d "%~dp0"

color 0A

echo.
echo  =============================================
echo     GESTAO A VISTA - Iniciando Sistema Web
echo  =============================================
echo.

REM ============================================
REM  Verificar pre-requisitos
REM ============================================
echo  [1/5] Verificando requisitos...
echo.

where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo  [ERRO] Python nao encontrado!
    pause
    exit /b 1
)
echo    - Python: OK

where node >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo  [ERRO] Node.js nao encontrado!
    pause
    exit /b 1
)
echo    - Node.js: OK

ngrok version >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo    - ngrok: NAO ENCONTRADO (acesso externo desativado)
    set NGROK_AVAILABLE=0
) else (
    echo    - ngrok: OK
    set NGROK_AVAILABLE=1
)

REM ============================================
REM  Verificar dependencias do backend
REM ============================================
echo.
echo  [2/5] Verificando dependencias do Backend...
python -c "import fastapi, uvicorn, sqlalchemy" 2>nul
if %ERRORLEVEL% neq 0 (
    echo  [INFO] Instalando dependencias Python...
    pip install -r "backend\requirements.txt"
    if %ERRORLEVEL% neq 0 (
        echo  [ERRO] Falha ao instalar dependencias Python!
        pause
        exit /b 1
    )
)
echo    - Backend: OK

REM ============================================
REM  Verificar dependencias do frontend
REM ============================================
echo.
echo  [3/5] Verificando dependencias do Frontend...
if not exist "frontend\node_modules" (
    echo  [INFO] Instalando dependencias Node.js...
    cd frontend
    npm install
    cd ..
    if not exist "frontend\node_modules" (
        echo  [ERRO] Falha ao instalar dependencias Node.js!
        pause
        exit /b 1
    )
)
echo    - Frontend: OK

REM ============================================
REM  1) BACKEND - FastAPI na porta 8000
REM ============================================
echo.
echo  =============================================
echo   [4/5] Iniciando BACKEND (FastAPI - porta 8000)
echo  =============================================
echo.

python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" >nul 2>&1
if %ERRORLEVEL% equ 0 (
    echo  [OK] Backend ja esta rodando em http://localhost:8000
) else (
    start "GESTAO-BACKEND" cmd /k "cd /d "%~dp0backend" && title GESTAO BACKEND && echo  Backend rodando em http://localhost:8000 && python -m uvicorn app.main:app --reload --port 8000"
    echo  [AGUARDANDO] 6 segundos...
    ping -n 7 127.0.0.1 >nul

    python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" >nul 2>&1
    if %ERRORLEVEL% equ 0 (
        echo  [OK] Backend rodando!
    ) else (
        echo  [AVISO] Backend pode ainda estar iniciando...
    )
)

REM ============================================
REM  2) FRONTEND - Vite na porta 5174
REM ============================================
echo.
echo  =============================================
echo   [5/5] Iniciando FRONTEND (Vite - porta 5174)
echo  =============================================
echo.

python -c "import urllib.request; urllib.request.urlopen('http://localhost:5174')" >nul 2>&1
if %ERRORLEVEL% equ 0 (
    echo  [OK] Frontend ja esta rodando em http://localhost:5174
) else (
    start "GESTAO-FRONTEND" cmd /k "cd /d "%~dp0frontend" && title GESTAO FRONTEND && npm run dev"
    echo  [AGUARDANDO] 12 segundos...
    ping -n 13 127.0.0.1 >nul

    python -c "import urllib.request; urllib.request.urlopen('http://localhost:5174')" >nul 2>&1
    if %ERRORLEVEL% equ 0 (
        echo  [OK] Frontend rodando!
    ) else (
        echo  [AVISO] Frontend pode ainda estar iniciando...
    )
)

REM ============================================
REM  NGROK - DESATIVADO (decisao de 10/08/2026)
REM ============================================
REM O acesso externo por ngrok foi desativado por seguranca:
REM o tunel expunha a UI e a API inteira na internet, e o token
REM chegou a ser considerado comprometido.
REM
REM Se um dia houver acesso externo oficial, ele deve passar por
REM VPN corporativa ou servidor com HTTPS + WAF - nao por ngrok.
REM Para subir o ngrok manualmente (uso pontual), rode:
REM   ngrok http 5174 --host-header=localhost:5174

REM ============================================
REM  RESUMO FINAL
REM ============================================
echo.
echo  =============================================
echo   SISTEMA INICIADO COM SUCESSO!
echo.
echo   LOCAL:
echo    - Frontend: http://localhost:5174
echo    - Backend:  http://localhost:8000
echo.
echo   ACESSO EXTERNO: desativado (ngrok fora)
echo  =============================================
echo.

start http://localhost:5174

echo.
echo  Pressione qualquer tecla para fechar...
echo  (Backend e Frontend continuam abertos)
echo.
pause
