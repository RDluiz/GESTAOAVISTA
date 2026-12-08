@echo off
title GESTAO A VISTA Web — Instalacao
cd /d "%~dp0"

echo ====================================================
echo  Instalando dependencias (apenas na 1a vez)
echo ====================================================
echo.

echo [1/2] Instalando pacotes Python (versoes testadas do requirements-lock.txt)...
REM 07/12/2026 (Fase 4): as versoes EXATAS do lock, as mesmas que o atualizador
REM automatico instala. Antes: so 6 pacotes, sem versao (a mais nova do dia).
REM 08/12/2026 (Fase 4A-3): os pacotes vao para o .venv da raiz - o Python do
REM sistema -, nunca para o Python compartilhado da maquina. Sem .venv, cria.
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo Criando o Python do sistema em .venv - so desta vez...
    python -m venv "%~dp0..\.venv"
)
if not exist "%PY%" (
    echo [ERRO] Nao foi possivel criar o .venv. Instale o Python 3.13 e rode de novo.
    pause
    exit /b 1
)
"%PY%" -m pip install -r ..\requirements-lock.txt
if errorlevel 1 (
    echo [ERRO] A instalacao dos pacotes Python falhou.
    pause
    exit /b 1
)

echo.
echo [2/2] Instalando pacotes Node.js...
cd frontend
npm install
cd ..

echo.
echo ====================================================
echo  Instalacao concluida! Execute iniciar_rapido.bat (uso diario) ou start_dev.bat (para programar)
echo ====================================================
pause
