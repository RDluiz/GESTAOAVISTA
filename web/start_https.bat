@echo off
title GESTAO A VISTA Web (HTTPS)
cd /d "%~dp0"

echo ====================================================
echo  GESTÃO A VISTA Web - HTTPS (LAN)
echo ====================================================
echo.

REM ====================================================
REM  HTTPS local opcional (pilar 12 - TLS).
REM  Sem acesso externo, o HTTPS só faz sentido na LAN
REM  corporativa. Gere os certificados com mkcert
REM  (https://github.com/FiloSottile/mkcert) e instale a
REM  CA raiz nas máquinas dos usuários:
REM
REM    mkcert -install
REM    mkcert -cert-file ..\cert.pem -key-file ..\key.pem localhost 192.168.x.x
REM
REM  Coloque cert.pem e key.pem na raiz do projeto
REM  (RESERVA_WEB\). Este script detecta e usa.
REM  Sem os arquivos, sobe em HTTP normal.
REM ====================================================

if exist "..\cert.pem" if exist "..\key.pem" (
    echo  [HTTPS] Certificados encontrados - backend com TLS
    start "GESTAO A VISTA Backend" cmd /k "cd /d "%~dp0backend" && python -m uvicorn app.main:app --reload --port 8000 --ssl-keyfile ..\key.pem --ssl-certfile ..\cert.pem"
) else (
    echo  [HTTP] Certificados nao encontrados (..\cert.pem / ..\key.pem)
    echo  Subindo sem TLS. Consulte web\start_https.bat ou docs\SEGURANCA.md.
    start "GESTAO A VISTA Backend" cmd /k "cd /d "%~dp0backend" && python -m uvicorn app.main:app --reload --port 8000"
)

timeout /t 3 /nobreak >nul

start "GESTAO A VISTA Frontend" cmd /k "cd /d "%~dp0frontend" && npm run dev"

timeout /t 4 /nobreak >nul

echo.
echo ====================================================
echo  Acesse: http://localhost:5174
echo  (O Vite faz proxy /api - se o backend estiver em
echo   HTTPS, ajuste o target em vite.config.js)
echo ====================================================
echo.
start http://localhost:5174
