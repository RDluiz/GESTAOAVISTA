@echo off
chcp 65001 >nul
title Contratos federais - carga inicial
cd /d "%~dp0"
REM 08/12/2026 (Fase 4A-3): roda no Python do .venv da raiz, nunca no Python
REM compartilhado da maquina (outros programas exigem outras versoes).
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERRO] Python do sistema nao encontrado em .venv. Rode web\install.bat uma vez.
    pause
    exit /b 1
)
echo Carga dos contratos federais vigentes (Portal da Transparencia).
echo Pode demorar de 1 h a 1 h 30. Pode fechar e rodar de novo: continua de onde parou.
echo.
"%PY%" scripts\coletar_transparencia.py
echo.
pause
