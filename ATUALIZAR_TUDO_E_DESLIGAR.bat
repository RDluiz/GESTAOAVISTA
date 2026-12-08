@echo off
chcp 65001 >nul
title GESTAO A VISTA - Atualizar tudo e DESLIGAR o PC no fim
cd /d "%~dp0"
REM 08/12/2026 (Fase 4A-3): roda no Python do .venv da raiz, nunca no Python
REM compartilhado da maquina (outros programas exigem outras versoes).
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERRO] Python do sistema nao encontrado em .venv. Rode web\install.bat uma vez.
    pause
    exit /b 1
)
REM ====================================================
REM  Mesmo que ATUALIZAR_TUDO.bat, mas desliga o computador
REM  quando terminar (aviso de 2 minutos antes de desligar).
REM  Para CANCELAR o desligamento nesses 2 minutos:
REM    Win+R  ->  shutdown /a  ->  Enter
REM  Salve e feche seus arquivos antes de deixar rodando.
REM ====================================================
echo.
echo  Atualizando todas as fontes externas. O PC sera DESLIGADO no fim.
echo  Para cancelar o desligamento depois do aviso: Win+R, digite  shutdown /a
echo.
"%PY%" scripts\atualizar_tudo.py --desligar %*
