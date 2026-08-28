@echo off
title GESTAO A VISTA - Rede Local
cd /d "%~dp0"
color 0A

echo.
echo  =============================================
echo     GESTAO A VISTA - Iniciando (Rede Local)
echo  =============================================
echo.

REM ============================================
REM  [1/4] Pre-requisitos
REM ============================================
echo  [1/4] Verificando requisitos...
echo.

where python >nul 2>&1
if errorlevel 1 goto sem_python
echo    - Python: OK

where node >nul 2>&1
if errorlevel 1 goto sem_node
echo    - Node.js: OK

REM ============================================
REM  Descobrir IP da rede local (primeiro IPv4)
REM ============================================
set "LAN_IP="
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do call :setip "%%a"
if not defined LAN_IP set "LAN_IP=localhost"

REM ============================================
REM  [2/4] Dependencias do Backend
REM ============================================
echo.
echo  [2/4] Verificando dependencias do Backend...
python -c "import fastapi, uvicorn, sqlalchemy" >nul 2>&1
if not errorlevel 1 goto backend_deps_ok
echo  [INFO] Instalando dependencias Python...
cd /d "%~dp0backend"
if exist "requirements.txt" pip install -r requirements.txt
if not exist "requirements.txt" pip install fastapi uvicorn "python-jose[cryptography]" "passlib[bcrypt]" python-multipart sqlalchemy
cd /d "%~dp0"
:backend_deps_ok
echo    - Backend: OK

REM ============================================
REM  [3/4] Dependencias do Frontend
REM ============================================
echo.
echo  [3/4] Verificando dependencias do Frontend...
if exist "frontend\node_modules" goto frontend_deps_ok
echo  [INFO] Instalando dependencias Node.js...
cd frontend
call npm install
cd ..
if not exist "frontend\node_modules" goto erro_node_install
:frontend_deps_ok
echo    - Frontend: OK

REM ============================================
REM  [4/4] Iniciar servicos
REM ============================================
echo.
echo  =============================================
echo   [4/4] Iniciando servicos...
echo  =============================================
echo.

REM --- Backend (porta 8000, toda a rede) ---
python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" >nul 2>&1
if not errorlevel 1 goto backend_ok
echo  [INICIANDO] Backend...
start "GESTAO-BACKEND" cmd /k "cd /d "%~dp0backend" && title GESTAO BACKEND && echo Backend em http://localhost:8000 && python -m uvicorn app.main:app --reload --port 8000 --host 0.0.0.0"
echo  [AGUARDANDO] Backend iniciar (6 segundos)...
ping -n 7 127.0.0.1 >nul
goto frontend_start
:backend_ok
echo  [OK] Backend ja esta rodando em http://localhost:8000

:frontend_start
REM --- Frontend (porta 5174, toda a rede) ---
python -c "import urllib.request; urllib.request.urlopen('http://localhost:5174')" >nul 2>&1
if not errorlevel 1 goto frontend_ok
echo  [INICIANDO] Frontend...
start "GESTAO-FRONTEND" cmd /k "cd /d "%~dp0frontend" && title GESTAO FRONTEND && npm run dev -- --host"
echo  [AGUARDANDO] Frontend iniciar (12 segundos)...
ping -n 13 127.0.0.1 >nul
goto resumo
:frontend_ok
echo  [OK] Frontend ja esta rodando em http://localhost:5174

REM ============================================
REM  RESUMO FINAL
REM ============================================
:resumo
echo.
echo  =============================================
echo   SISTEMA INICIADO (somente rede local)
echo.
echo   NESTE COMPUTADOR:
echo    - Frontend: http://localhost:5174
echo    - Backend:  http://localhost:8000
echo.
echo   OUTROS APARELHOS NA MESMA REDE (Wi-Fi/cabo):
echo    - Frontend: http://%LAN_IP%:5174
echo.
echo   DICA: se outro aparelho nao abrir, libere as portas
echo   5174 e 8000 no Firewall do Windows (rede Privada).
echo.
echo   LOGIN: use seu usuario e senha cadastrados. Se voce
echo   nunca logou, veja o console do backend no 1o boot: se
echo   nao existir nenhum admin ativo, um e criado com senha
echo   aleatoria impressa uma unica vez ali.
echo  =============================================
echo.

start http://localhost:5174

echo.
echo  Pressione qualquer tecla para fechar esta janela...
echo  (Backend e Frontend continuam abertos em segundo plano)
echo.
pause
goto :eof

REM ============================================
REM  Sub-rotina: guarda o primeiro IPv4 encontrado
REM ============================================
:setip
if defined LAN_IP goto :eof
set "LAN_IP=%~1"
set "LAN_IP=%LAN_IP: =%"
goto :eof

REM ============================================
REM  Tratamento de erros
REM ============================================
:sem_python
echo  [ERRO] Python nao encontrado!
pause
goto :eof

:sem_node
echo  [ERRO] Node.js nao encontrado!
pause
goto :eof

:erro_node_install
echo  [ERRO] Falha ao instalar dependencias Node.js!
pause
goto :eof
