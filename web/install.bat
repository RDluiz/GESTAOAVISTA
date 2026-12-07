@echo off
title GESTAO A VISTA Web — Instalacao
cd /d "%~dp0"

echo ====================================================
echo  Instalando dependencias (apenas na 1a vez)
echo ====================================================
echo.

echo [1/2] Instalando pacotes Python...
pip install fastapi uvicorn PyJWT bcrypt truststore python-multipart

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
