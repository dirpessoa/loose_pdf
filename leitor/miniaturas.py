"""Coluna de miniaturas: navegar, escolher páginas e reorganizar arrastando."""

from __future__ import annotations

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QStyle,
    QStyledItemDelegate,
)
from leitor.idioma import tr  # noqa: E402

PAPEL_IMAGEM = Qt.ItemDataRole.UserRole + 1  # onde fica o desenho da miniatura


class DelegadoMiniatura(QStyledItemDelegate):
    """Desenha cada miniatura centralizada, com fundo azul-claro quando escolhida."""

    def paint(self, pintor: QPainter, opcao, indice) -> None:
        pintor.save()
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        caixa = QRectF(opcao.rect).adjusted(3, 2, -3, -2)
        pintor.setPen(Qt.PenStyle.NoPen)
        if opcao.state & QStyle.StateFlag.State_Selected:
            pintor.setBrush(QColor("#bcd6fb"))
            pintor.drawRoundedRect(caixa, 6, 6)
        elif opcao.state & QStyle.StateFlag.State_MouseOver:
            pintor.setBrush(QColor("#e2e6ec"))
            pintor.drawRoundedRect(caixa, 6, 6)
        pixmap = indice.data(PAPEL_IMAGEM)
        if isinstance(pixmap, QPixmap):
            x = opcao.rect.x() + (opcao.rect.width() - LARGURA) / 2
            y = opcao.rect.y() + (opcao.rect.height() - (ALTURA + LEGENDA)) / 2
            pintor.drawPixmap(QPointF(x, y), pixmap)
        pintor.restore()

    def sizeHint(self, opcao, indice) -> QSize:
        return QSize(LARGURA + 16, ALTURA + LEGENDA + 10)

from leitor.documento import Documento
from leitor.visualizador import pixmap_para_qimage

LARGURA = 120  # caixa da miniatura, em pixels lógicos
ALTURA = 160
LEGENDA = 20
POR_VEZ = 4  # miniaturas desenhadas por rodada, para a janela não travar


class Miniaturas(QListWidget):
    paginaEscolhida = Signal(int)
    pedirReordenar = Signal(object)  # nova ordem, com os índices antigos
    pedirGirar = Signal(object, int)
    pedirExcluir = Signal(object)
    pedirExtrair = Signal(object)
    pedirMover = Signal(object, int)  # páginas, destino (antes de)
    pedirInserir = Signal(int)  # inserir outro PDF antes desta posição

    def __init__(self, documento: Documento, parent=None) -> None:
        super().__init__(parent)
        self.documento = documento
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setFlow(QListView.Flow.TopToBottom)
        self.setItemDelegate(DelegadoMiniatura(self))
        self.setMouseTracking(True)
        self.setSpacing(4)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(LARGURA + 44)
        self.setStyleSheet("QListWidget { background: #f3f4f6; border: none; }")
        self.setMaximumWidth(LARGURA + 60)
        self.setToolTip(tr("Clique para ir à página. Arraste para mudar a ordem.\nCtrl ou Shift + clique escolhem várias. Botão direito: mais opções."))

        self.itemClicked.connect(lambda item: self.paginaEscolhida.emit(self.row(item)))
        self.model().rowsMoved.connect(self._ao_mover)
        self._timer = QTimer(self, interval=0)
        self._timer.timeout.connect(self._desenhar_algumas)
        self._pendentes: set[int] = set()
        self._ordem_agendada = False
        self._proporcoes: list[float] = []

    # ------------------------------------------------------------ montagem
    def recarregar(self, selecionar: list[int] | None = None) -> None:
        n = self.documento.num_paginas
        self._proporcoes = []
        for i in range(n):
            r = self.documento.pagina(i).rect
            self._proporcoes.append(r.width / r.height if r.height else 0.7)
        self.blockSignals(True)
        if self.count() != n:
            self.clear()
            for i in range(n):
                item = QListWidgetItem()
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsDragEnabled)
                self.addItem(item)
        for i in range(n):
            item = self.item(i)
            item.setData(Qt.ItemDataRole.UserRole, i)
            item.setData(PAPEL_IMAGEM, self._icone(i, None))
            item.setToolTip(tr("Página {v}").format(v=i + 1))
        self.clearSelection()
        for i in selecionar or []:
            if 0 <= i < n:
                self.item(i).setSelected(True)
        self.blockSignals(False)
        self._pendentes = set(range(n))
        if n:
            self._timer.start()

    def sincronizar(self, indice: int) -> None:
        """Marca a página atual do visualizador (sem atrapalhar uma seleção múltipla)."""
        if not (0 <= indice < self.count()):
            return
        item = self.item(indice)
        if len(self.selectedItems()) <= 1:
            self.blockSignals(True)
            self.setCurrentItem(item)
            self.blockSignals(False)
        self.scrollToItem(item, QAbstractItemView.ScrollHint.EnsureVisible)

    def indices_selecionados(self) -> list[int]:
        return sorted(self.row(item) for item in self.selectedItems())

    def originais_selecionados(self) -> list[int]:
        """Índices que as páginas escolhidas tinham antes de uma arrastada."""
        return sorted(item.data(Qt.ItemDataRole.UserRole) for item in self.selectedItems())

    # ------------------------------------------------------------- desenho
    def _icone(self, indice: int, imagem: QImage | None) -> QPixmap:
        dpr = self.devicePixelRatioF()
        pixmap = QPixmap(round(LARGURA * dpr), round((ALTURA + LEGENDA) * dpr))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        proporcao = self._proporcoes[indice] if indice < len(self._proporcoes) else 0.7
        if proporcao >= LARGURA / ALTURA:
            largura, altura = LARGURA - 2, (LARGURA - 2) / proporcao
        else:
            largura, altura = (ALTURA - 2) * proporcao, ALTURA - 2
        caixa = QRectF((LARGURA - largura) / 2, (ALTURA - altura) / 2, largura, altura)
        pintor = QPainter(pixmap)
        pintor.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if imagem is not None:
            pintor.drawImage(caixa, imagem)
        else:
            pintor.fillRect(caixa, Qt.GlobalColor.white)
        pintor.setPen(QPen(QColor(0, 0, 0, 90)))
        pintor.drawRect(caixa)
        pintor.setPen(QColor(60, 60, 60))
        fonte = QFont(pintor.font())
        fonte.setPointSizeF(9)
        pintor.setFont(fonte)
        pintor.drawText(QRectF(0, ALTURA, LARGURA, LEGENDA), Qt.AlignmentFlag.AlignCenter, str(indice + 1))
        pintor.end()
        return pixmap

    def _desenhar_algumas(self) -> None:
        if not self._pendentes or not self.documento.aberto:
            self._timer.stop()
            return
        visiveis = self._visiveis()
        fila = [i for i in visiveis if i in self._pendentes]
        fila += sorted(self._pendentes - set(fila))
        dpr = self.devicePixelRatioF()
        for indice in fila[:POR_VEZ]:
            self._pendentes.discard(indice)
            if indice >= self.count() or indice >= self.documento.num_paginas:
                continue
            pagina = self.documento.pagina(indice)
            escala = min(LARGURA / pagina.rect.width, ALTURA / pagina.rect.height) * dpr
            pix = pagina.get_pixmap(matrix=pymupdf.Matrix(escala, escala), alpha=False)
            imagem = pixmap_para_qimage(pix)
            self.item(indice).setData(PAPEL_IMAGEM, self._icone(indice, imagem))

    def _visiveis(self) -> list[int]:
        if not self.count():
            return []
        topo = self.indexAt(self.viewport().rect().topLeft())
        base = self.indexAt(self.viewport().rect().bottomLeft())
        primeiro = topo.row() if topo.isValid() else 0
        ultimo = base.row() if base.isValid() else min(self.count() - 1, primeiro + 8)
        return list(range(max(0, primeiro - 1), min(self.count(), ultimo + 2)))

    # ------------------------------------------------------- reorganizar
    def _ao_mover(self, *args) -> None:
        # Uma mesma arrastada pode gerar vários avisos; junta tudo num só.
        if not self._ordem_agendada:
            self._ordem_agendada = True
            QTimer.singleShot(0, self._emitir_ordem)

    def _emitir_ordem(self) -> None:
        self._ordem_agendada = False
        ordem = [self.item(r).data(Qt.ItemDataRole.UserRole) for r in range(self.count())]
        if ordem != list(range(len(ordem))):
            self.pedirReordenar.emit(ordem)

    def keyPressEvent(self, evento) -> None:
        if evento.key() == Qt.Key.Key_Delete and self.selectedItems():
            self.pedirExcluir.emit(self.indices_selecionados())
            return
        super().keyPressEvent(evento)

    def contextMenuEvent(self, evento) -> None:
        item = self.itemAt(evento.pos())
        if item is None:
            return
        if not item.isSelected():
            self.clearSelection()
            item.setSelected(True)
        paginas = self.indices_selecionados()
        n = len(paginas)
        rotulo = tr("página") if n == 1 else tr("{n} páginas").format(n=n)
        menu = QMenu(self)
        menu.addAction(tr("Girar {rotulo} à esquerda").format(rotulo=rotulo), lambda: self.pedirGirar.emit(paginas, -90))
        menu.addAction(tr("Girar {rotulo} à direita").format(rotulo=rotulo), lambda: self.pedirGirar.emit(paginas, 90))
        menu.addSeparator()
        menu.addAction(tr("Mover para o início"), lambda: self.pedirMover.emit(paginas, 0))
        menu.addAction(tr("Mover para o fim"), lambda: self.pedirMover.emit(paginas, self.count()))
        menu.addSeparator()
        menu.addAction(tr("Extrair {rotulo} para um PDF novo...").format(rotulo=rotulo), lambda: self.pedirExtrair.emit(paginas))
        menu.addAction(tr("Inserir outro PDF antes..."), lambda: self.pedirInserir.emit(paginas[0]))
        menu.addAction(tr("Inserir outro PDF depois..."), lambda: self.pedirInserir.emit(paginas[-1] + 1))
        menu.addSeparator()
        menu.addAction(tr("Excluir {rotulo}").format(rotulo=rotulo), lambda: self.pedirExcluir.emit(paginas))
        menu.exec(evento.globalPos())
