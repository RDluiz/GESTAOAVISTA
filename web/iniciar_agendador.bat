@echo off
title GESTAO A VISTA - Agendador de rotinas
cd /d "%~dp0backend"
REM 08/12/2026 (Fase 4A-3): roda no Python do .venv da raiz, nunca no Python
REM compartilhado da maquina (outros programas exigem outras versoes).
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERRO] Python do sistema nao encontrado em .venv. Rode o install.bat desta pasta uma vez.
    pause
    exit /b 1
)
REM ====================================================
REM  Agendador das rotinas diarias (PNCP, Oportunidades,
REM  CAPAG, backup, manutencao do banco).
REM  Deixe esta janela aberta, como a do backend.
REM  Ligue AGENDADOR_EXTERNO=1 no .env da raiz para a API
REM  parar de disparar as rotinas no boot.
REM  Hora das rotinas: HORA_ROTINAS no .env (padrao 6).
REM  Ver docs/PLANO_ESCALA_100.md (etapa 2).
REM ====================================================
"%PY%" agendador.py
pause
