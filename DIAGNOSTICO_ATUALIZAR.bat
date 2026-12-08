@echo off
chcp 65001 >nul
cd /d "%~dp0"
REM Diagnostico 25/11/2026: mesma partida do ATUALIZAR_TUDO, sem atualizar nada.
set SAIDA=logs\diagnostico_atualizar.txt
REM 08/12/2026 (Fase 4A-3): o sistema roda no Python do .venv da raiz.
set "PY=%~dp0.venv\Scripts\python.exe"
echo === %date% %time% > %SAIDA%
echo --- python do sistema: %PY% >> %SAIDA%
if not exist "%PY%" echo [ERRO] .venv nao encontrado: rode web\install.bat >> %SAIDA%
echo --- python --version >> %SAIDA%
"%PY%" --version >> %SAIDA% 2>&1
echo --- partida do atualizador (etapa inexistente: carrega tudo e sai) >> %SAIDA%
"%PY%" scripts\atualizar_tudo.py --so diagnostico >> %SAIDA% 2>&1
echo --- codigo de saida: %errorlevel% >> %SAIDA%
type %SAIDA%
echo.
echo Pronto. Pode fechar esta janela.
pause
