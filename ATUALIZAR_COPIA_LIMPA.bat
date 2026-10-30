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
python scripts\atualizar_copia_limpa.py "%DEST%"
echo.
pause
