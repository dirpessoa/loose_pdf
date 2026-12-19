@echo off
title Instalar o Loose PDF
if not exist "%~dp0instalar.ps1" goto naoextraido
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
echo.
pause
exit /b

:naoextraido
echo Extraia o ZIP inteiro antes de instalar:
echo clique com o botao direito no arquivo ZIP, escolha "Extrair tudo"
echo e rode o instalar.bat de dentro da pasta extraida.
echo.
pause
exit /b 1
