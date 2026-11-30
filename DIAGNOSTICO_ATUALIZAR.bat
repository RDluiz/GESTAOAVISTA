@echo off
chcp 65001 >nul
cd /d "%~dp0"
REM Diagnostico 25/11/2026: mesma partida do ATUALIZAR_TUDO, sem atualizar nada.
set SAIDA=logs\diagnostico_atualizar.txt
echo === %date% %time% > %SAIDA%
echo --- where python >> %SAIDA%
where python >> %SAIDA% 2>&1
echo --- python --version >> %SAIDA%
python --version >> %SAIDA% 2>&1
echo --- partida do atualizador (etapa inexistente: carrega tudo e sai) >> %SAIDA%
python scripts\atualizar_tudo.py --so diagnostico >> %SAIDA% 2>&1
echo --- codigo de saida: %errorlevel% >> %SAIDA%
type %SAIDA%
echo.
echo Pronto. Pode fechar esta janela.
pause
