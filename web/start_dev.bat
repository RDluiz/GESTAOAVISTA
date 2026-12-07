@echo off
REM ============================================================
REM  start_dev.bat - DESENVOLVIMENTO. NAO USAR EM PRODUCAO.
REM ============================================================
REM  Igual ao start_local.bat (API e Vite so em 127.0.0.1), mas com o
REM  --reload do uvicorn: a API reinicia sozinha a cada .py gravado.
REM  Em 05/12/2026 isso derrubou uma varredura do PNCP no meio.
REM  Uso do dia a dia: iniciar_rapido.bat (ou start_local.bat).
REM  Criado em 07/12/2026 (Fase 3, item 8).
echo.
echo  ***********************************************************
echo   MODO DESENVOLVIMENTO (--reload) - NAO USAR EM PRODUCAO
echo  ***********************************************************
echo.
call "%~dp0start_local.bat" dev
