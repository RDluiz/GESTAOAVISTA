@echo off
chcp 65001 >nul
title Emagrecer banco do RESERVA_WEB
echo Feche o sistema (janela do backend e do agendador) antes de continuar.
pause
cd /d "%~dp0"
python scripts\emagrecer_banco.py
echo.
pause
