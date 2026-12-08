@echo off
chcp 65001 >nul
title GESTAO A VISTA - Atualizar todas as fontes externas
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
REM  Atualiza PNCP, vencedores e precos (27 UFs), contratos
REM  federais, RN, RS, portais estaduais, TCEs, plano de
REM  compras, CAPAG e prospeccao. Backup antes.
REM  Pode rodar com o sistema aberto ou fechado.
REM  Opcoes: --forcar  --so pncp,vencedores  --hibernar  --desligar
REM  Exemplo: ATUALIZAR_TUDO.bat --hibernar
REM ====================================================
"%PY%" scripts\atualizar_tudo.py %*
echo.
echo Relatorio em logs\atualizacao_*.txt
if "%1"=="" pause
