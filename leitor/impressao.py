"""Impressão: cada página é desenhada na resolução da impressora e ajustada ao papel.

Páginas deitadas em papel em pé (e o contrário) são giradas para aproveitar o
papel, como fazem os outros leitores. As anotações saem impressas; o modo
noturno, não (ele é só da tela).

A visualização de impressão usa o mesmo desenho, numa resolução menor (a prévia
guarda todas as páginas na memória); a impressão de verdade, feita a partir
dela, sai na resolução da impressora.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

import pymupdf
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPaintEngine, QPainter, QTransform
from PySide6.QtPrintSupport import QPrinter

from leitor.visualizador import pixmap_para_qimage
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

DPI_MAXIMO = 300  # acima disso a página fica pesada e o papel não mostra diferença
DPI_PREVIA = 120  # na tela da visualização, já dá para ler
MEMORIA_PREVIA = 400 * 1024 * 1024  # bytes para todas as páginas da prévia (documentos grandes: menos nítido)


class ImpressaoCancelada(Exception):
    pass


def _imagem_da_pagina(pagina: pymupdf.Page, dpi: float) -> QImage:
    escala = dpi / 72.0
    pix = pagina.get_pixmap(matrix=pymupdf.Matrix(escala, escala), alpha=False, annots=True)
    return pixmap_para_qimage(pix)


def paginas_escolhidas(impressora: QPrinter, total: int, atual: int) -> list[int]:
    """As páginas (0 = primeira) que a caixa de impressão escolheu: todas, a atual ou um intervalo."""
    intervalo = impressora.printRange()
    if intervalo == QPrinter.PrintRange.CurrentPage:
        return [min(max(0, atual), total - 1)] if total else []
    if intervalo == QPrinter.PrintRange.PageRange:
        paginas: list[int] = []
        for faixa in impressora.pageRanges().toRangeList():
            paginas.extend(range(max(1, faixa.from_) - 1, min(total, faixa.to)))
        if not paginas:
            paginas = list(range(max(1, impressora.fromPage()) - 1, min(total, impressora.toPage())))
        return paginas
    return list(range(total))


def e_previa(impressora: QPrinter) -> bool:
    """True quando o desenho é para a visualização de impressão (não para o papel)."""
    motor = impressora.paintEngine()
    return motor is not None and motor.type() == QPaintEngine.Type.Picture


def dpi_da_previa(doc: pymupdf.Document, paginas: list[int]) -> float:
    """A resolução da prévia: DPI_PREVIA, ou menos se as páginas todas não couberem em MEMORIA_PREVIA."""
    if not paginas:
        return DPI_PREVIA
    area = sum(doc[i].rect.width * doc[i].rect.height for i in paginas) / (72.0 * 72.0)  # polegadas²
    dpi = (MEMORIA_PREVIA / (3 * max(area, 1.0))) ** 0.5
    return max(50.0, min(DPI_PREVIA, dpi))


def imprimir(
    doc: pymupdf.Document,
    impressora: QPrinter,
    paginas: list[int],
    progresso: Optional[Callable[[int, int], None]] = None,
    cancelado: Optional[Callable[[], bool]] = None,
    dpi_maximo: float = DPI_MAXIMO,
) -> int:
    """Manda as páginas (0 = primeira) para a impressora (ou para a prévia). Devolve quantas foram."""
    if not paginas:
        return 0
    pintor = QPainter()
    if not pintor.begin(impressora):
        raise RuntimeError(tr("Não consegui começar a impressão (a impressora está disponível?)."))
    feitas = 0
    try:
        previa = e_previa(impressora)
        dpi = min(dpi_maximo, max(50 if previa else 72, impressora.resolution()))
        area = QRectF(impressora.pageLayout().paintRectPixels(impressora.resolution()))
        area.moveTo(0, 0)  # o pintor já começa na margem
        for k, indice in enumerate(paginas):
            if cancelado and cancelado():
                if not previa:
                    impressora.abort()
                raise ImpressaoCancelada()
            if k > 0:
                impressora.newPage()
            imagem = _imagem_da_pagina(doc[indice], dpi)
            if previa:
                imagem = imagem.convertToFormat(QImage.Format.Format_RGB888)  # 3 bytes por ponto, não 4
            if (imagem.width() > imagem.height()) != (area.width() > area.height()):
                imagem = imagem.transformed(QTransform().rotate(90))
            escala = min(area.width() / imagem.width(), area.height() / imagem.height())
            largura, altura = imagem.width() * escala, imagem.height() * escala
            alvo = QRectF(area.x() + (area.width() - largura) / 2, area.y() + (area.height() - altura) / 2,
                          largura, altura)
            pintor.drawImage(alvo, imagem)
            feitas += 1
            if progresso:
                progresso(k + 1, len(paginas))
    finally:
        pintor.end()
    return feitas
