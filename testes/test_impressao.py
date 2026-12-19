"""Impressão: quais páginas imprimir, e a resolução da visualização de impressão."""
import os
import sys
from pathlib import Path

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QPageRanges  # noqa: E402
from PySide6.QtPrintSupport import QPrinter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from leitor import impressao  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_paginas_escolhidas(app):
    impressora = QPrinter()
    assert impressao.paginas_escolhidas(impressora, 5, 2) == [0, 1, 2, 3, 4]
    impressora.setPrintRange(QPrinter.PrintRange.CurrentPage)
    assert impressao.paginas_escolhidas(impressora, 5, 2) == [2]
    impressora.setPrintRange(QPrinter.PrintRange.PageRange)
    faixas = QPageRanges()
    faixas.addRange(2, 3)
    faixas.addPage(5)
    faixas.addRange(7, 9)  # além do fim: corta
    impressora.setPageRanges(faixas)
    assert impressao.paginas_escolhidas(impressora, 5, 0) == [1, 2, 4]


def test_resolucao_da_previa_cabe_na_memoria():
    doc = pymupdf.open()
    for _ in range(500):
        doc.new_page()  # A4 deitado/em pé tanto faz: a área é a mesma
    assert impressao.dpi_da_previa(doc, [0]) == impressao.DPI_PREVIA
    dpi = impressao.dpi_da_previa(doc, list(range(500)))
    assert 50 <= dpi < impressao.DPI_PREVIA
    area = 500 * doc[0].rect.width * doc[0].rect.height / 72 ** 2
    assert area * dpi ** 2 * 3 <= impressao.MEMORIA_PREVIA * 1.01


def test_previa_e_impressao_de_verdade(app, tmp_path):
    from PySide6.QtPrintSupport import QPrintPreviewWidget

    doc = pymupdf.open()
    for i in range(3):
        doc.new_page().insert_text((72, 72), f"Página {i + 1}")
    # a prévia (o motor de desenho dela é do tipo "Picture")
    impressora = QPrinter(QPrinter.PrinterMode.HighResolution)
    previa = QPrintPreviewWidget(impressora)
    vistas = []

    def pintar(p):
        vistas.append(impressao.e_previa(p))
        impressao.imprimir(doc, p, [0, 1, 2], dpi_maximo=impressao.dpi_da_previa(doc, [0, 1, 2]))

    previa.paintRequested.connect(pintar)
    previa.updatePreview()
    assert vistas == [True] and previa.pageCount() == 3
    # a impressão de verdade (num PDF): não é prévia, sai a 300 pontos por polegada
    papel = QPrinter(QPrinter.PrinterMode.HighResolution)
    papel.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    papel.setOutputFileName(str(tmp_path / "impresso.pdf"))
    assert not impressao.e_previa(papel)
    assert impressao.imprimir(doc, papel, [1]) == 1
    impresso = pymupdf.open(tmp_path / "impresso.pdf")
    assert impresso.page_count == 1 and impresso[0].get_images()[0][2] >= 2400
