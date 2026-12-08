@echo off
chcp 65001 >nul
REM Padrao: pasta irma RESERVA_WEB_LIMPO, ao lado desta (sem caminho fixo).
for %%I in ("%~dp0..\RESERVA_WEB_LIMPO") do set "PADRAO=%%~fI"
echo Atualiza a copia limpa do RESERVA_WEB.
echo Feche o sistema NA COPIA (se estiver aberto). O original pode ficar rodando.
echo.
set "DEST="
set /p "DEST=Pasta da copia [Enter = %PADRAO%]: "
if "%DEST%"=="" set "DEST=%PADRAO%"
cd /d "%~dp0"
REM 08/12/2026 (Fase 4A-3): roda no Python do .venv da raiz, nunca no Python
REM compartilhado da maquina (outros programas exigem outras versoes).
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERRO] Python do sistema nao encontrado em .venv. Rode web\install.bat uma vez.
    pause
    exit /b 1
)
"%PY%" scripts\atualizar_copia_limpa.py "%DEST%"
echo.
pause
