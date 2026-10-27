@echo off
chcp 65001 >nul
set "PADRAO=C:\Users\PICHAU\PROJETO APP\RESERVA_WEB_LIMPO"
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
