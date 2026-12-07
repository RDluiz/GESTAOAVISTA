@echo off
title GESTAO A VISTA Web — Instalacao
cd /d "%~dp0"

echo ====================================================
echo  Instalando dependencias (apenas na 1a vez)
echo ====================================================
echo.

echo [1/2] Instalando pacotes Python (versoes testadas do requirements-lock.txt)...
REM 07/12/2026 (Fase 4): as versoes EXATAS do lock, as mesmas que o atualizador
REM automatico instala. Antes: so 6 pacotes, sem versao (a mais nova do dia).
python -m pip install -r ..\requirements-lock.txt

echo.
echo [2/2] Instalando pacotes Node.js...
cd frontend
npm install
cd ..

echo.
echo ====================================================
echo  Instalacao concluida! Execute iniciar_rapido.bat (uso diario) ou start_dev.bat (para programar)
echo ====================================================
pause
