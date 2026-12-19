@echo off
title Desinstalar o Loose PDF
rem Sai da pasta do programa: no pacote, o desinstalador apaga esta pasta (e este arquivo).
rem Tudo numa linha so: o Windows ja leu o resto do arquivo antes de ele ser apagado.
cd /d "%TEMP%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0desinstalar.ps1" & echo. & pause & exit /b
