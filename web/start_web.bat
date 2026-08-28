@echo off
title GESTAO A VISTA Web
cd /d "%~dp0"

echo ====================================================
echo  GESTÃO A VISTA Web — Iniciando servicos
echo ====================================================
echo.

REM 1) Backend FastAPI
echo [1/2] Iniciando backend (FastAPI porta 8000)...
start "GESTAO A VISTA Backend" cmd /k "cd /d "%~dp0backend" && python -m uvicorn app.main:app --reload --port 8000"

timeout /t 3 /nobreak >nul

REM 2) Frontend React
echo [2/2] Iniciando frontend (React porta 5173)...
start "GESTAO A VISTA Frontend" cmd /k "cd /d "%~dp0frontend" && npm run dev"

timeout /t 4 /nobreak >nul

echo.
echo ====================================================
echo  Acesse: http://localhost:5174
echo  (API Docs desabilitados por padrao; ative com
echo   ENABLE_DOCS=1 no .env e autentique como admin)
echo ====================================================
echo.
start http://localhost:5174
