@echo off
title Gerar o pacote da Microsoft Store (LoosePDF)
rem Monta o .msix para a loja e instala uma copia de teste neste computador (veja empacotar\gerar_msix.ps1).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0empacotar\gerar_msix.ps1" -Testar
echo.
pause
