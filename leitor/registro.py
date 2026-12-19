"""Registro de erros em arquivo (logs/loose_pdf.log), para investigar problemas depois."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

PASTA_PROJETO = Path(__file__).resolve().parent.parent
PASTA_LOGS = PASTA_PROJETO / "logs"
ARQUIVO_LOG = PASTA_LOGS / "loose_pdf.log"


def configurar() -> None:
    """Grava avisos e erros em logs/loose_pdf.log (no máximo 3 arquivos de 1 MB)."""
    try:
        PASTA_LOGS.mkdir(exist_ok=True)
        manipulador = RotatingFileHandler(
            ARQUIVO_LOG, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
        )
    except OSError:
        # Pasta sem permissão de escrita: segue sem arquivo de log.
        manipulador = logging.NullHandler()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[manipulador],
    )
