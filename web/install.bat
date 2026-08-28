@echo off
title GESTAO A VISTA Web — Instalacao
cd /d "%~dp0"

echo ====================================================
echo  Instalando dependencias (apenas na 1a vez)
echo ====================================================
echo.

echo [1/2] Instalando pacotes Python...
pip install fastapi uvicorn "python-jose[cryptography]" "passlib[bcrypt]" python-multipart

echo.
echo [2/2] Instalando pacotes Node.js...
cd frontend
npm install
cd ..

echo.
echo ====================================================
echo  Instalacao concluida! Execute start_web.bat
echo ====================================================
pause
