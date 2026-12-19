"""Abre o Loose PDF sem janela preta (usado pelos atalhos e pelo "Abrir com" do Windows).

Rode com o pythonw.exe do ambiente do programa:
    pythonw.exe -B abrir.pyw [arquivo.pdf ...]
Se o programa já estiver aberto, os arquivos abrem em abas novas na janela que já está aberta.
"""
import runpy
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
if str(PASTA) not in sys.path:
    sys.path.insert(0, str(PASTA))
sys.dont_write_bytecode = True  # o Google Drive não precisa sincronizar arquivos .pyc
runpy.run_module("leitor", run_name="__main__", alter_sys=True)
