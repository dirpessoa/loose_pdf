@echo off
rem Gera logs\diagnostico.txt com o motivo de o programa nao abrir.
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
if not exist logs mkdir logs
set "PY=%~dp0python\python.exe"
if not exist "%PY%" set "PY=%LOCALAPPDATA%\LoosePDF\venv\Scripts\python.exe"
echo Testando o Loose PDF. Se uma janela abrir, ela fecha sozinha.
(
  echo === pasta: %CD%
  echo === python do ambiente: %PY%
  if exist "%~dp0pacote.txt" type "%~dp0pacote.txt"
  if not exist "%~dp0pacote.txt" type "%LOCALAPPDATA%\LoosePDF\venv\pyvenv.cfg"
  echo === 1. Python
  "%PY%" -c "import sys; print(sys.version); print('executavel:', sys.executable); print('base:', sys.base_prefix)"
  echo === 2. PySide6
  "%PY%" -X faulthandler -c "import PySide6; print('PySide6', PySide6.__version__, PySide6.__file__)"
  echo === 3. QtCore
  "%PY%" -X faulthandler -c "from PySide6 import QtCore; print('QtCore OK', QtCore.qVersion())"
  echo === 4. QtWidgets
  "%PY%" -X faulthandler -c "from PySide6 import QtWidgets; print('QtWidgets OK')"
  echo === 5. PyMuPDF
  "%PY%" -X faulthandler -c "import pymupdf; print('PyMuPDF OK', pymupdf.VersionBind)"
  echo === 6. Programa
  "%PY%" -X faulthandler -B -m leitor --diagnostico
  echo === codigo de saida: %ERRORLEVEL%
  echo === 7. OCR
  "%PY%" -B -m leitor.ocr.verificar
  echo === codigo de saida do OCR: %ERRORLEVEL%
  echo === 8. Busca inteligente
  "%PY%" -B -m leitor.busca.verificar
  echo === codigo de saida da busca: %ERRORLEVEL%
  echo === 9. PDFs: leitor padrao e icone
  reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice" /v ProgId
  reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoiceLatest" /v ProgId
  reg query "HKCU\Software\Classes\LoosePDF.PDF\DefaultIcon"
  reg query "HKCU\Software\Classes\.pdf"
  dir "%LOCALAPPDATA%\LoosePDF\loose_pdf.ico"
  echo === fim
) > logs\diagnostico.txt 2>&1
type logs\diagnostico.txt
echo.
echo O resultado ficou em logs\diagnostico.txt. Pode fechar esta janela.
pause
