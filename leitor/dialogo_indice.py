"""Índice automático na janela: procura em segundo plano e mostra o resultado para conferir.

O usuário vê a árvore proposta, pode desmarcar itens, mudar nomes, clicar para
ver onde cada um fica e escolher entre o sumário do documento e os títulos
reconhecidos (quando há os dois). Só depois de confirmar é que os marcadores
são gravados (e dá para desfazer).
"""
from __future__ import annotations

import logging
from typing import Optional

import pymupdf
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
)

from leitor import marcadores as mod
from leitor.indice_automatico import Cancelado, Proposta, gerar
from leitor.marcadores import Marcador
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)
PAPEL = Qt.ItemDataRole.UserRole


class TrabalhoIndice(QThread):
    """Procura o sumário e os títulos numa cópia do documento, sem travar a janela."""

    progresso = Signal(int, int)

    def __init__(self, dados: bytes, parent=None):
        super().__init__(parent)
        self._dados = dados
        self._cancelado = False
        self.propostas: list[Proposta] = []
        self.avisos: list[str] = []
        self.erro: Optional[str] = None

    def cancelar(self) -> None:
        self._cancelado = True

    def run(self) -> None:
        try:
            doc = pymupdf.open(stream=self._dados, filetype="pdf")
        except Exception as erro:  # noqa: BLE001
            self.erro = tr("Não foi possível ler o documento:\n{erro}").format(erro=erro)
            return
        self._dados = b""
        try:
            self.propostas, self.avisos = gerar(
                doc, progresso=lambda feitas, total: self.progresso.emit(feitas, total),
                cancelado=lambda: self._cancelado,
            )
        except Cancelado:
            pass
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha no índice automático")
            self.erro = tr("Não foi possível criar o índice:\n{erro}").format(erro=erro)
        finally:
            doc.close()


class DialogoIndice(QDialog):
    """Mostra a proposta de índice para conferir antes de gravar."""

    irPara = Signal(int, object)

    def __init__(self, propostas: list[Proposta], avisos: list[str], existentes: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Índice automático"))
        self.resize(560, 640)
        self.propostas = propostas
        self._avisos_gerais = avisos

        coluna = QVBoxLayout(self)
        self.escolha = QComboBox()
        for p in propostas:
            nome = tr("Sumário do próprio documento") if p.metodo == "sumario" else tr("Títulos reconhecidos no texto")
            self.escolha.addItem(tr("{nome} ({v} itens)").format(nome=nome, v=len(p.marcadores)))
        linha = QHBoxLayout()
        linha.addWidget(QLabel(tr("Usar:")))
        linha.addWidget(self.escolha, 1)
        coluna.addLayout(linha)
        if len(propostas) < 2:
            self.escolha.setEnabled(False)

        self.descricao = QLabel()
        self.descricao.setWordWrap(True)
        coluna.addWidget(self.descricao)
        self.avisos = QLabel()
        self.avisos.setWordWrap(True)
        self.avisos.setStyleSheet("color: #8a4b00;")
        coluna.addWidget(self.avisos)

        dica = QLabel(tr("Confira: clique num item para ver onde ele fica. Desmarque o que não quiser e dê dois cliques num nome para mudá-lo."))
        dica.setWordWrap(True)
        coluna.addWidget(dica)
        self.arvore = QTreeWidget()
        self.arvore.setHeaderHidden(True)
        self.arvore.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.arvore.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                    | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.arvore.itemClicked.connect(self._clicou)
        coluna.addWidget(self.arvore, 1)

        botoes_marcar = QHBoxLayout()
        todos = QPushButton(tr("Marcar todos"))
        nenhum = QPushButton(tr("Desmarcar todos"))
        todos.clicked.connect(lambda: self._marcar_todos(True))
        nenhum.clicked.connect(lambda: self._marcar_todos(False))
        botoes_marcar.addWidget(todos)
        botoes_marcar.addWidget(nenhum)
        botoes_marcar.addStretch()
        coluna.addLayout(botoes_marcar)

        self.substituir = QRadioButton(tr("Trocar os {existentes} marcadores que o documento já tem").format(existentes=existentes))
        self.acrescentar = QRadioButton(tr("Manter os atuais e pôr estes no fim"))
        self.substituir.setChecked(True)
        if existentes:
            coluna.addWidget(self.substituir)
            coluna.addWidget(self.acrescentar)

        caixa = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        caixa.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Criar marcadores"))
        caixa.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancelar"))
        caixa.accepted.connect(self.accept)
        caixa.rejected.connect(self.reject)
        coluna.addWidget(caixa)

        self.escolha.currentIndexChanged.connect(self._mostrar)
        self._mostrar(0)

    def _mostrar(self, indice: int) -> None:
        proposta = self.propostas[indice]
        self.descricao.setText(proposta.descricao)
        avisos = self._avisos_gerais + proposta.avisos
        self.avisos.setText("\n".join(avisos))
        self.avisos.setVisible(bool(avisos))
        self.arvore.clear()
        pais: list[QTreeWidgetItem] = []
        for m in proposta.marcadores:
            item = QTreeWidgetItem([m.titulo])
            item.setData(0, PAPEL, m)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEditable)
            item.setCheckState(0, Qt.CheckState.Checked)
            item.setToolTip(0, tr("{titulo}\nPágina {v}").format(titulo=m.titulo, v=m.pagina + 1))
            while len(pais) >= m.nivel:
                pais.pop()
            if pais:
                pais[-1].addChild(item)
            else:
                self.arvore.addTopLevelItem(item)
            pais.append(item)
        self.arvore.expandAll()

    def _marcar_todos(self, marcado: bool) -> None:
        estado = Qt.CheckState.Checked if marcado else Qt.CheckState.Unchecked
        iterador = QTreeWidgetItemIterator(self.arvore)
        while iterador.value():
            iterador.value().setCheckState(0, estado)
            iterador += 1

    def _clicou(self, item: QTreeWidgetItem, _coluna: int) -> None:
        m: Marcador = item.data(0, PAPEL)
        if m.tem_destino:
            self.irPara.emit(m.pagina, m.ponto)

    def resultado(self) -> list[Marcador]:
        """Os itens marcados, com os nomes editados (os filhos dos desmarcados sobem de nível)."""
        lista: list[Marcador] = []
        desmarcados = []

        def visitar(item: QTreeWidgetItem, nivel: int) -> None:
            m: Marcador = item.data(0, PAPEL)
            titulo = " ".join(item.text(0).split()) or m.titulo
            if item.checkState(0) != Qt.CheckState.Checked:
                desmarcados.append(len(lista))
            lista.append(Marcador(titulo, nivel, m.pagina, m.ponto))
            for k in range(item.childCount()):
                visitar(item.child(k), nivel + 1)

        for k in range(self.arvore.topLevelItemCount()):
            visitar(self.arvore.topLevelItem(k), 1)
        return mod.remover(lista, desmarcados)

    @property
    def trocar(self) -> bool:
        return self.substituir.isChecked()
