@echo off
chcp 65001 >nul
title GESTAO A VISTA - modo rapido
REM ============================================================
REM  MODO RAPIDO: telas compiladas + backend sem --reload.
REM  Uma janela so, porta 8000, sem Node rodando.
REM  Para PROGRAMAR continue usando start_dev.bat (modo dev).
REM  Para computador que so CONSULTA use iniciar_rapido_consulta.bat
REM  (mesma coisa, mas sem as rotinas diarias de PNCP/CAPAG/etc.).
REM ============================================================
cd /d "%~dp0"
REM 08/12/2026 (Fase 4A-3): roda no Python do .venv da raiz, nunca no Python
REM compartilhado da maquina (outros programas exigem outras versoes).
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERRO] Python do sistema nao encontrado em .venv. Rode o install.bat desta pasta uma vez.
    pause
    exit /b 1
)

REM Atualizacao automatica do CODIGO pelo GitHub (30/11/2026).
REM So age na branch main sem codigo alterado (maquina que so recebe).
REM Sem internet ou com erro, avisa e abre a versao que ja esta aqui.
"%PY%" ..\scripts\atualizar_codigo.py

"%PY%" precisa_build.py --deps
if errorlevel 1 (
    echo.
    echo Instalando bibliotecas novas das telas - so desta vez...
    pushd frontend
    call npm install
    popd
)

"%PY%" precisa_build.py
if errorlevel 1 (
    echo.
    echo Compilando as telas - leva 1 a 2 minutos, so desta vez...
    pushd frontend
    if not exist node_modules call npm install
    call npm run build
    if errorlevel 1 (
        popd
        echo.
        echo ERRO ao compilar as telas. Use start_local.bat enquanto isso.
        pause
        exit /b 1
    )
    popd
)

set "SERVIR_TELAS=1"
echo.
echo Sistema em http://localhost:8000   (feche esta janela para desligar)
if "%AGENDADOR_EXTERNO%"=="1" echo Modo CONSULTA: rotinas diarias desligadas neste computador.
echo.
REM Abre o navegador quando a API responder.
start "" /b "%PY%" abrir_navegador.py
cd backend
"%PY%" -m uvicorn app.main:app --port 8000 --no-proxy-headers
REM --no-proxy-headers: o IP do cliente vem so da conexao; o X-Forwarded-For
REM nunca e lido (PROXY_CONFIAVEL no .env, 07/12/2026).
pause
