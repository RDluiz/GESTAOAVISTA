@echo off
chcp 65001 >nul
title GESTAO A VISTA - Atualizar todas as fontes externas
cd /d "%~dp0"
REM ====================================================
REM  Atualiza PNCP, vencedores e precos (27 UFs), contratos
REM  federais, RN, RS, portais estaduais, TCEs, plano de
REM  compras, CAPAG e prospeccao. Backup antes.
REM  Pode rodar com o sistema aberto ou fechado.
REM  Opcoes: --forcar  --so pncp,vencedores  --hibernar  --desligar
REM  Exemplo: ATUALIZAR_TUDO.bat --hibernar
REM ====================================================
python scripts\atualizar_tudo.py %*
echo.
echo Relatorio em logs\atualizacao_*.txt
if "%1"=="" pause
