@echo off
title Gerar o pacote do Loose PDF
rem Monta o ZIP para compartilhar o Loose PDF (veja empacotar\gerar_pacote.ps1).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0empacotar\gerar_pacote.ps1"
echo.
pause
