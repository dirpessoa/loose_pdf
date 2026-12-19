"""Onde o programa guarda os seus arquivos (registros de erro), conforme o jeito em que foi instalado.

- Instalado pelo instalar.bat ou pelo pacote ZIP: na pasta do programa (logs\\), como sempre foi.
- Instalado pela Microsoft Store (pacote MSIX): a pasta do programa é só de leitura, então os registros
  vão para %LOCALAPPDATA%\\LoosePDF\\logs (o Windows guarda essa pasta junto com o aplicativo e a apaga
  quando ele é desinstalado).
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from leitor import IDENTIFICADOR

PASTA_PROGRAMA = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def pacote_msix() -> bool:
    """O programa está rodando instalado como pacote do Windows (Microsoft Store / MSIX)?"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        tamanho = wintypes.UINT(0)
        # Sem pacote, a função responde APPMODEL_ERROR_NO_PACKAGE (15700); com pacote, pede um
        # espaço maior para o nome (ERROR_INSUFFICIENT_BUFFER, 122).
        resultado = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(tamanho), None)
        return resultado != 15700
    except (AttributeError, OSError):  # Windows antigo, sem a função: não é pacote
        return False


def pasta_de_dados() -> Path:
    """%LOCALAPPDATA%\\LoosePDF: memórias do OCR e da busca, voz, registros (no pacote da loja)."""
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / IDENTIFICADOR


def pasta_de_logs() -> Path:
    return (pasta_de_dados() if pacote_msix() else PASTA_PROGRAMA) / "logs"
