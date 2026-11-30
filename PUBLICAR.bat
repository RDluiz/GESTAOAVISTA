@echo off
chcp 65001 >nul
title Publicar no GitHub
cd /d "%~dp0"
REM ============================================================
REM  PUBLICAR (30/11/2026): envia para o GitHub o que JA ESTA
REM  COMMITADO. Nao commita nada sozinho.
REM  As outras maquinas seguem a branch main e pegam a versao
REM  nova sozinhas ao abrir o sistema (scripts\atualizar_codigo.py).
REM ============================================================
for /f %%B in ('git rev-parse --abbrev-ref HEAD') do set "BRANCH=%%B"
echo Branch atual: %BRANCH%
git status --short --untracked-files=no | findstr . >nul && (
    echo.
    echo ATENCAO: ha alteracoes NAO commitadas - elas NAO vao para o GitHub:
    git status --short --untracked-files=no
)
echo.
echo Enviando a main...
git push origin main
if errorlevel 1 (
    echo.
    echo ERRO ao enviar a main. Confira a internet e o login do GitHub.
    pause
    exit /b 1
)
if /i not "%BRANCH%"=="main" (
    echo.
    echo Enviando tambem a %BRANCH% como copia de seguranca...
    git push origin %BRANCH%
    echo.
    echo LEMBRETE: o trabalho da %BRANCH% so chega nas outras maquinas
    echo depois de juntado na main.
)
echo.
echo Pronto. As outras maquinas pegam a versao nova ao abrir o sistema.
pause
