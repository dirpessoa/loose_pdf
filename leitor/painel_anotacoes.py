"""Aba "Anotações" do painel da esquerda: todos os destaques, notas e caixas de texto.

Um clique leva até a anotação; dois cliques numa nota ou caixa de texto abrem o
texto para editar. "Exportar" grava tudo num arquivo de texto (Markdown), bom
para estudar e resumir.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QMessageBox,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from leitor.documento import CORES_MARCACAO, Documento, ErroDocumento, gravar_com_seguranca
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

PAPEL = Qt.ItemDataRole.UserRole


def texto_em_markdown(nome_documento: str, anotacoes: list[dict]) -> str:
    """As anotações como texto (Markdown): um título por página e uma linha por anotação."""
    linhas = [tr("# Anotações: {nome}").format(nome=nome_documento), "", tr("Exportado em {v:%d/%m/%Y %H:%M}.").format(v=datetime.now()), ""]
    pagina_atual = None
    for a in anotacoes:
        if a["pagina"] != pagina_atual:
            pagina_atual = a["pagina"]
            if linhas[-1] != "":
                linhas.append("")
            linhas += [tr("## Página {v}").format(v=pagina_atual + 1), ""]
        nome = a["nome"] + (f" ({a['cor']})" if a["cor"] else "")
        texto = a["texto"] or tr("(sem texto)")
        if a["tipo"] in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
            texto = f"“{texto}”"
        linhas.append(f"- **{nome}:** {texto}")
    if not anotacoes:
        linhas.append(tr("Este documento não tem anotações."))
    return "\n".join(linhas).rstrip() + "\n"


def _amostra(cor: str) -> QIcon:
    if cor not in CORES_MARCACAO:
        return QIcon()
    pix = QPixmap(12, 12)
    pix.fill(QColor.fromRgbF(*CORES_MARCACAO[cor][0]))
    return QIcon(pix)


class PainelAnotacoes(QWidget):
    irPara = Signal(int, object)  # página, retângulo sem rotação
    pedirEditar = Signal(int, int)  # página, xref
    pedirExcluir = Signal(int, int)  # página, xref
    aviso = Signal(str)

    def __init__(self, documento: Documento) -> None:
        super().__init__()
        self.documento = documento
        self._sujo = True  # recarrega só quando a aba aparece (documentos grandes)

        barra = QToolBar()
        barra.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.a_exportar = QAction(tr("Exportar..."), self)
        self.a_exportar.setToolTip(tr("Gravar todas as anotações num arquivo de texto (Markdown)"))
        self.a_exportar.triggered.connect(self.exportar)
        self.a_excluir = QAction(tr("Excluir"), self)
        self.a_excluir.setToolTip(tr("Excluir a anotação escolhida (Delete). Ctrl+Z desfaz."))
        self.a_excluir.triggered.connect(self.excluir)
        barra.addAction(self.a_exportar)
        barra.addAction(self.a_excluir)

        self.arvore = QTreeWidget()
        self.arvore.setHeaderHidden(True)
        self.arvore.setRootIsDecorated(True)
        self.arvore.setUniformRowHeights(False)
        self.arvore.setWordWrap(True)
        self.arvore.itemClicked.connect(self._ir)
        self.arvore.itemActivated.connect(self._ir)
        self.arvore.itemDoubleClicked.connect(self._editar)
        self.arvore.currentItemChanged.connect(lambda *_: self._atualizar_acoes())
        self.vazio = QLabel(tr("Nenhuma anotação ainda.\n\nUse Destacar, Nota ou Texto na barra de cima."))
        self.vazio.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.vazio.setWordWrap(True)
        self.resumo = QLabel()
        self.resumo.setContentsMargins(6, 2, 6, 2)

        coluna = QVBoxLayout(self)
        coluna.setContentsMargins(0, 0, 0, 0)
        coluna.setSpacing(2)
        coluna.addWidget(barra)
        coluna.addWidget(self.resumo)
        coluna.addWidget(self.arvore, 1)
        coluna.addWidget(self.vazio, 1)
        self._mostrar([])

    # ------------------------------------------------------------ conteúdo
    def marcar_sujo(self) -> None:
        self._sujo = True
        if self.isVisible():
            self.recarregar()

    def showEvent(self, evento) -> None:
        super().showEvent(evento)
        if self._sujo:
            self.recarregar()

    def recarregar(self) -> None:
        self._sujo = False
        try:
            anotacoes = self.documento.resumo_anotacoes() if self.documento.aberto else []
        except Exception:  # noqa: BLE001 - a lista não pode derrubar o programa
            log.exception("Falha ao listar as anotações")
            anotacoes = []
        self._mostrar(anotacoes)

    def _mostrar(self, anotacoes: list[dict]) -> None:
        atual = self._escolhida()
        self.arvore.clear()
        por_pagina: dict[int, QTreeWidgetItem] = {}
        reescolher = None
        for a in anotacoes:
            grupo = por_pagina.get(a["pagina"])
            if grupo is None:
                grupo = QTreeWidgetItem([tr("Página {v}").format(v=a['pagina'] + 1)])
                grupo.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.arvore.addTopLevelItem(grupo)
                por_pagina[a["pagina"]] = grupo
            nome = a["nome"] + (f" {a['cor']}" if a["cor"] else "")
            texto = a["texto"] or tr("(sem texto)")
            item = QTreeWidgetItem([f"{nome}: {texto[:140]}{'…' if len(texto) > 140 else ''}"])
            item.setToolTip(0, tr("{nome} (página {v})\n\n{v2}").format(nome=nome, v=a['pagina'] + 1, v2=texto[:1000]))
            item.setIcon(0, _amostra(a["cor"]))
            item.setData(0, PAPEL, a)
            grupo.addChild(item)
            if atual and (a["pagina"], a["xref"]) == (atual["pagina"], atual["xref"]):
                reescolher = item
        self.arvore.expandAll()
        if reescolher is not None:
            self.arvore.setCurrentItem(reescolher)
        tem = bool(anotacoes)
        self.arvore.setVisible(tem)
        self.vazio.setVisible(not tem)
        self.resumo.setText(tr("{v} anotação(ões) em {v2} página(s)").format(v=len(anotacoes), v2=len(por_pagina)) if tem else "")
        self.resumo.setVisible(tem)
        self._anotacoes = anotacoes
        self._atualizar_acoes()

    def _escolhida(self) -> Optional[dict]:
        item = self.arvore.currentItem() if hasattr(self, "arvore") else None
        return item.data(0, PAPEL) if item is not None else None

    def _atualizar_acoes(self) -> None:
        self.a_excluir.setEnabled(self._escolhida() is not None)
        self.a_exportar.setEnabled(self.documento.aberto)

    # ---------------------------------------------------------------- ações
    def _ir(self, item: QTreeWidgetItem, _coluna: int = 0) -> None:
        dados = item.data(0, PAPEL)
        if dados:
            self.irPara.emit(dados["pagina"], dados["rect"])

    def _editar(self, item: QTreeWidgetItem, _coluna: int = 0) -> None:
        dados = item.data(0, PAPEL)
        if dados and dados["tipo"] in ("Text", "FreeText"):
            self.pedirEditar.emit(dados["pagina"], dados["xref"])

    def excluir(self) -> None:
        dados = self._escolhida()
        if dados:
            self.pedirExcluir.emit(dados["pagina"], dados["xref"])

    def keyPressEvent(self, evento) -> None:
        if evento.key() == Qt.Key.Key_Delete:
            self.excluir()
            return
        super().keyPressEvent(evento)

    def exportar(self) -> None:
        if not self.documento.aberto:
            return
        self.recarregar()
        base = self.documento.caminho or Path(self.documento.nome)
        sugestao = base.with_name(tr("{nome} - anotações.md").format(nome=Path(self.documento.nome).stem))
        caminho, _ = QFileDialog.getSaveFileName(
            self, tr("Exportar anotações"), str(sugestao), tr("Texto Markdown (*.md);;Texto (*.txt)")
        )
        if not caminho:
            return
        destino = Path(caminho)
        if destino.suffix.lower() not in (".md", ".txt"):
            destino = destino.with_name(destino.name + ".md")
        texto = texto_em_markdown(self.documento.nome, self._anotacoes)
        try:
            gravar_com_seguranca(texto.encode("utf-8"), destino)
        except ErroDocumento as erro:
            QMessageBox.warning(self, tr("Exportar anotações"), str(erro))
            return
        self.aviso.emit(tr("Anotações exportadas: {destino}").format(destino=destino))
