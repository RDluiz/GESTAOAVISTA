@echo off
REM Modo rapido SEM as rotinas diarias (PNCP, Oportunidades, CAPAG,
REM backup, KPI). Para computador que so consulta: a abertura fica leve
REM e ele nao refaz varreduras que o computador principal ja faz.
set "AGENDADOR_EXTERNO=1"
call "%~dp0iniciar_rapido.bat"
