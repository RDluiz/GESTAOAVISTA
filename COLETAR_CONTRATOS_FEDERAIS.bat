@echo off
chcp 65001 >nul
title Contratos federais - carga inicial
cd /d "%~dp0"
echo Carga dos contratos federais vigentes (Portal da Transparencia).
echo Pode demorar de 1 h a 1 h 30. Pode fechar e rodar de novo: continua de onde parou.
echo.
python scripts\coletar_transparencia.py
echo.
pause
