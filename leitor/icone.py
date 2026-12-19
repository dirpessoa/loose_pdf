"""Ícone do programa: a mão "hang loose" (imagens em leitor/recursos, de 16 a 256 pixels).

Desenho próprio, gerado por empacotar/desenhar_icone.py (versão 0.11; o ícone anterior foi trocado).

Se as imagens faltarem (por exemplo, a pasta ainda sincronizando), usa um ícone desenhado por código.
O mesmo desenho, em formato do Windows (.ico), fica em loose_pdf.ico, para os atalhos."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

PASTA_RECURSOS = Path(__file__).resolve().parent / "recursos"
TAMANHOS = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def desenhar(tamanho: int) -> QPixmap:
    pixmap = QPixmap(tamanho, tamanho)
    pixmap.fill(Qt.GlobalColor.transparent)
    s = tamanho / 64.0
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    # folha com canto dobrado
    folha = QPainterPath()
    folha.moveTo(12 * s, 4 * s)
    folha.lineTo(40 * s, 4 * s)
    folha.lineTo(52 * s, 16 * s)
    folha.lineTo(52 * s, 60 * s)
    folha.lineTo(12 * s, 60 * s)
    folha.closeSubpath()
    p.setPen(QPen(QColor("#5f6b7a"), max(1.0, 2 * s)))
    p.setBrush(QColor("#ffffff"))
    p.drawPath(folha)
    dobra = QPainterPath()
    dobra.moveTo(40 * s, 4 * s)
    dobra.lineTo(40 * s, 16 * s)
    dobra.lineTo(52 * s, 16 * s)
    p.setBrush(QColor("#dfe4ea"))
    p.drawPath(dobra)

    # linhas de texto, uma delas destacada
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ffd43b"))
    p.drawRect(QRectF(17 * s, 25 * s, 26 * s, 6 * s))
    p.setBrush(QColor("#8a96a6"))
    for y in (20, 27, 34, 41):
        p.drawRect(QRectF(18 * s, y * s, (24 if y != 41 else 14) * s, 2.2 * s))

    # lupa
    caneta = QPen(QColor("#1c64d1"), max(1.5, 4.5 * s))
    caneta.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(caneta)
    p.setBrush(QColor(28, 100, 209, 40))
    p.drawEllipse(QPointF(40 * s, 44 * s), 9 * s, 9 * s)
    p.drawLine(QPointF(46.5 * s, 50.5 * s), QPointF(56 * s, 60 * s))
    p.end()
    return pixmap


def icone() -> QIcon:
    ic = QIcon()
    for tamanho in TAMANHOS:
        imagem = QPixmap(str(PASTA_RECURSOS / f"icone_{tamanho}.png"))
        if not imagem.isNull():
            ic.addPixmap(imagem)
    if ic.isNull():
        for tamanho in (16, 24, 32, 48, 64, 128, 256):
            ic.addPixmap(desenhar(tamanho))
    return ic
