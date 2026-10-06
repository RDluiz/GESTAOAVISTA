@echo off
title GESTAO A VISTA - Agendador de rotinas
cd /d "%~dp0backend"
REM ====================================================
REM  Agendador das rotinas diarias (PNCP, Oportunidades,
REM  CAPAG, backup, manutencao do banco).
REM  Deixe esta janela aberta, como a do backend.
REM  Ligue AGENDADOR_EXTERNO=1 no .env da raiz para a API
REM  parar de disparar as rotinas no boot.
REM  Hora das rotinas: HORA_ROTINAS no .env (padrao 6).
REM  Ver docs/PLANO_ESCALA_100.md (etapa 2).
REM ====================================================
python agendador.py
pause
