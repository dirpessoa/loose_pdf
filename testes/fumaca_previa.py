"""Teste de fumaça da visualização de impressão: abre um PDF, abre a visualização (Arquivo >
Visualizar impressão), confere as páginas e os botões em português, e imprime de dentro dela
(num PDF, no lugar da impressora).

Uso: python testes/fumaca_previa.py [pasta de saída]
"""
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
saida = Path(sys.argv[1] if len(sys.argv) > 1 else "saida_previa").resolve()
shutil.rmtree(saida, ignore_errors=True)
saida.mkdir(parents=True)
for nome in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
    os.environ[nome] = str(saida / nome.lower())
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtPrintSupport import QPrinter, QPrintPreviewWidget  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from docs_exemplo import criar_livro  # noqa: E402


def principal() -> None:
    app = QApplication.instance() or QApplication([])
    from leitor.janela import Janela

    arquivo = criar_livro(saida / "livro.pdf")
    janela = Janela()
    janela.resize(1300, 900)
    janela.show()
    app.processEvents()
    janela.abrir(arquivo)
    for _ in range(10):
        app.processEvents()
    assert janela.a_visualizar_impressao.isEnabled()
    assert janela.a_visualizar_impressao.shortcut().toString() == "Ctrl+Shift+P"
    total = janela.documento.num_paginas
    visto = {}

    def olhar():
        dialogo = janela._dialogo_previa
        previa = dialogo.findChild(QPrintPreviewWidget)
        visto["paginas"] = previa.pageCount()
        visto["textos"] = {a.text() for a in dialogo.findChildren(QAction)}
        dialogo.grab().save(str(saida / "previa.png"))
        impressora = QPrinter(QPrinter.PrinterMode.HighResolution)
        impressora.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        impressora.setOutputFileName(str(saida / "impresso.pdf"))
        janela._pintar_impressao(impressora)  # o que o botão Imprimir da visualização faz
        dialogo.close()

    QTimer.singleShot(800, olhar)
    janela.visualizar_impressao()
    assert visto["paginas"] == total, visto
    assert {"Imprimir...", "Retrato (em pé)", "Paisagem (deitada)", "Configurar a página (papel e margens)..."} <= visto["textos"]
    assert janela._dialogo_previa is None
    impresso = pymupdf.open(saida / "impresso.pdf")
    assert impresso.page_count == total
    print(f"visualização: {total} página(s), impressão de dentro dela: ok")
    print("OK, sem erros.")


if __name__ == "__main__":
    principal()
