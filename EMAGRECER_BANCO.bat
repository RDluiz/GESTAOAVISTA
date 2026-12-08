@echo off
chcp 65001 >nul
title Emagrecer banco do RESERVA_WEB
echo Feche o sistema (janela do backend e do agendador) antes de continuar.
pause
cd /d "%~dp0"
REM 08/12/2026 (Fase 4A-3): roda no Python do .venv da raiz, nunca no Python
REM compartilhado da maquina (outros programas exigem outras versoes).
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERRO] Python do sistema nao encontrado em .venv. Rode web\install.bat uma vez.
    pause
    exit /b 1
)
"%PY%" scripts\emagrecer_banco.py
echo.
pause
