@echo off
title GESTAO A VISTA - MONITOR LOOP
cd /d "%~dp0"
color 0E

echo.
echo  =============================================
echo    MONITOR LOOP - Mantendo o sistema vivo
echo  =============================================
echo.
echo  Pressione CTRL+C a qualquer momento para parar.
echo.
echo  =============================================
echo.

REM ─── Configuracoes ──────────────────────────────────────────────
set BACKEND_PORT=8000
set FRONTEND_PORT=5174
set HEALTH_URL=http://localhost:%BACKEND_PORT%/api/health
set CHECK_INTERVAL=30

REM ─── Iniciar tudo na primeira execucao ──────────────────────────
echo  [BOOT] Iniciando servicos...
call :start_backend
call :start_frontend
REM ngrok desativado (decisao de 10/08/2026) - acesso externo fora do escopo

REM ─── Loop de monitoramento ──────────────────────────────────────
:Loop
echo.
echo  [%date% %time%] Verificando servicos...
echo.

REM 1) Backend
python -c "import urllib.request; urllib.request.urlopen('%HEALTH_URL%')" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo    [OK] Backend   (http://localhost:%BACKEND_PORT%)
) else (
    echo    [MORTO] Backend - reiniciando...
    call :start_backend
)

REM 2) Frontend
python -c "import urllib.request; urllib.request.urlopen('http://localhost:%FRONTEND_PORT%')" >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo    [OK] Frontend  (http://localhost:%FRONTEND_PORT%)
) else (
    echo    [MORTO] Frontend - reiniciando...
    call :start_frontend
)

REM 3) Ngrok - desativado (decisao de 10/08/2026)

echo.
echo  Aguardando %CHECK_INTERVAL% segundos ate o proximo check...
echo  ------------------------------------------------
ping -n %CHECK_INTERVAL% 127.0.0.1 >nul

goto Loop

REM ═══════════════════════════════════════════════════════════════
REM  SUB-ROTINAS DE INICIO
REM ═══════════════════════════════════════════════════════════════

:start_backend
    REM Se ja existir processo python com uvicorn, nao abre outro
    tasklist /FI "WINDOWTITLE eq GESTAO BACKEND*" 2>nul | findstr /i python >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        echo    [INFO] Backend ja esta em processo (janela GESTAO BACKEND)
    ) else (
        start "GESTAO-BACKEND" cmd /k "title GESTAO BACKEND && cd /d "%~dp0backend" && echo  Backend rodando em http://localhost:%BACKEND_PORT% && python -m uvicorn app.main:app --reload --port %BACKEND_PORT%"
        REM Aguarda alguns segundos para inicializar
        ping -n 7 127.0.0.1 >nul
    )
    goto :eof

:start_frontend
    tasklist /FI "WINDOWTITLE eq GESTAO FRONTEND*" 2>nul | findstr /i node >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        echo    [INFO] Frontend ja esta em processo (janela GESTAO FRONTEND)
    ) else (
        start "GESTAO-FRONTEND" cmd /k "title GESTAO FRONTEND && cd /d "%~dp0frontend" && npm run dev"
        ping -n 13 127.0.0.1 >nul
    )
    goto :eof

:start_ngrok
    REM DESATIVADO (decisao de 10/08/2026): o tunel ngrok expunha a UI e a
    REM API na internet. Acesso externo, quando houver, via VPN ou servidor
    REM com HTTPS + WAF.
    goto :eof
