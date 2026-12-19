"""Abre o Loose PDF - Compilador (junta os PDFs de cada subpasta num .md) sem janela preta.

Rode com o pythonw.exe do programa:
    pythonw.exe -B compilar.pyw
"""
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
if str(PASTA) not in sys.path:
    sys.path.insert(0, str(PASTA))
sys.dont_write_bytecode = True  # o Google Drive não precisa sincronizar arquivos .pyc

from leitor import idioma  # noqa: E402

idioma.iniciar()  # antes de carregar a janela: os textos dela saem no idioma escolhido

from leitor.app_compilador import main  # noqa: E402

sys.exit(main())
