@echo off
rem Abre o Loose PDF. Pode receber um PDF: abrir.bat "C:\pasta\arquivo.pdf"
rem Instalado pelo pacote, usa o Python que vem nele; senao, o do ambiente em LOCALAPPDATA.
set "PYW=%~dp0python\pythonw.exe"
if not exist "%PYW%" set "PYW=%LOCALAPPDATA%\LoosePDF\venv\Scripts\pythonw.exe"
if not exist "%PYW%" (
    echo O Loose PDF ainda nao foi instalado. Rode o arquivo instalar.bat desta pasta.
    pause
    exit /b 1
)
cd /d "%~dp0"
rem -B: nao grava arquivos .pyc na pasta - o Google Drive nao precisa sincroniza-los
start "" "%PYW%" -B -m leitor %*
