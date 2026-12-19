@echo off
rem Abre o Loose PDF - Compilador (junta os PDFs de cada subpasta num arquivo .md).
set "PYW=%~dp0python\pythonw.exe"
if not exist "%PYW%" set "PYW=%LOCALAPPDATA%\LoosePDF\venv\Scripts\pythonw.exe"
if not exist "%PYW%" (
    echo O Loose PDF ainda nao foi instalado. Rode o arquivo instalar.bat desta pasta.
    pause
    exit /b 1
)
cd /d "%~dp0"
start "" "%PYW%" -B "%~dp0compilar.pyw"
