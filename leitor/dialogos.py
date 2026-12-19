"""Janelas de diálogo: separar, unir, senha e texto de nota."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from leitor.documento import Documento
from leitor.intervalos import IntervaloInvalido, grupos_a_cada, ler_intervalos
from leitor.idioma import tr  # noqa: E402

FILTRO_PDF = tr("Arquivos PDF (*.pdf);;Todos os arquivos (*)")


def pedir_senha(parent: QWidget, nome: str, tentativa: int) -> str | None:
    aviso = tr("Senha errada. Tente de novo:\n\n") if tentativa > 1 else ""
    texto, ok = QInputDialog.getText(
        parent, tr("PDF protegido"), tr("{aviso}{nome} pede senha para abrir:").format(aviso=aviso, nome=nome), QLineEdit.EchoMode.Password
    )
    return texto if ok else None


def pedir_texto_nota(
    parent: QWidget, titulo: str, inicial: str = "", rotulo: str = tr("Texto da nota:")
) -> str | None:
    texto, ok = QInputDialog.getMultiLineText(parent, titulo, rotulo, inicial)
    return texto if ok else None


class DialogoSeparar(QDialog):
    """Escolhe como dividir o documento em vários arquivos."""

    def __init__(self, parent: QWidget, documento: Documento, pasta_inicial: Path) -> None:
        super().__init__(parent)
        self.documento = documento
        self.total = documento.num_paginas
        self.grupos: list[list[int]] = []
        self.setWindowTitle(tr("Separar em vários PDFs"))
        self.setMinimumWidth(460)

        self.op_cada_pagina = QRadioButton(tr("Uma página por arquivo"))
        self.op_a_cada = QRadioButton(tr("A cada"))
        self.op_intervalos = QRadioButton(tr("Por intervalos:"))
        self.grupo_opcoes = QButtonGroup(self)
        for botao in (self.op_cada_pagina, self.op_a_cada, self.op_intervalos):
            self.grupo_opcoes.addButton(botao)
        self.op_a_cada.setChecked(True)

        self.n_paginas = QSpinBox(minimum=1, maximum=max(1, self.total), value=min(10, max(1, self.total)))
        self.intervalos = QLineEdit(placeholderText="Ex.: 1-3, 4-10, 11-")
        self.pasta = QLineEdit(str(pasta_inicial))
        botao_pasta = QPushButton(tr("Escolher..."))
        botao_pasta.clicked.connect(self._escolher_pasta)
        base = Path(documento.nome).stem
        self.nome_base = QLineEdit(base)
        self.resumo = QLabel()
        self.resumo.setWordWrap(True)

        grade = QGridLayout()
        grade.addWidget(self.op_cada_pagina, 0, 0, 1, 3)
        linha_a_cada = QHBoxLayout()
        linha_a_cada.addWidget(self.op_a_cada)
        linha_a_cada.addWidget(self.n_paginas)
        linha_a_cada.addWidget(QLabel(tr("páginas")))
        linha_a_cada.addStretch()
        grade.addLayout(linha_a_cada, 1, 0, 1, 3)
        grade.addWidget(self.op_intervalos, 2, 0)
        grade.addWidget(self.intervalos, 2, 1, 1, 2)
        grade.addWidget(QLabel(tr("Pasta:")), 3, 0)
        grade.addWidget(self.pasta, 3, 1)
        grade.addWidget(botao_pasta, 3, 2)
        grade.addWidget(QLabel(tr("Nome dos arquivos:")), 4, 0)
        grade.addWidget(self.nome_base, 4, 1, 1, 2)

        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Separar"))
        botoes.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancelar"))
        botoes.accepted.connect(self._confirmar)
        botoes.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("O documento tem {total} páginas.").format(total=self.total)))
        layout.addLayout(grade)
        layout.addWidget(self.resumo)
        layout.addWidget(botoes)

        for sinal in (
            self.grupo_opcoes.buttonClicked,
            self.n_paginas.valueChanged,
            self.intervalos.textChanged,
            self.nome_base.textChanged,
        ):
            sinal.connect(self._atualizar_resumo)
        self.intervalos.textEdited.connect(lambda _: self.op_intervalos.setChecked(True))
        self._atualizar_resumo()

    def _escolher_pasta(self) -> None:
        pasta = QFileDialog.getExistingDirectory(self, tr("Pasta para os arquivos"), self.pasta.text())
        if pasta:
            self.pasta.setText(pasta)

    def _calcular(self) -> list[list[int]]:
        if self.op_cada_pagina.isChecked():
            return grupos_a_cada(self.total, 1)
        if self.op_a_cada.isChecked():
            return grupos_a_cada(self.total, self.n_paginas.value())
        return ler_intervalos(self.intervalos.text(), self.total)

    def _atualizar_resumo(self, *_) -> None:
        try:
            grupos = self._calcular()
        except IntervaloInvalido as erro:
            self.resumo.setText(tr("<span style='color:#b00020'>{erro}</span>").format(erro=erro))
            return
        nome = self.nome_base.text().strip() or tr("parte")
        self.resumo.setText(
            tr("Vai criar {v} arquivo(s): “{nome} - parte 01.pdf”, “{nome} - parte 02.pdf”...").format(v=len(grupos), nome=nome)
            if len(grupos) > 1
            else tr("Vai criar 1 arquivo: “{nome} - parte 01.pdf”.").format(nome=nome)
        )

    def _confirmar(self) -> None:
        try:
            self.grupos = self._calcular()
        except IntervaloInvalido as erro:
            QMessageBox.warning(self, tr("Separar"), str(erro))
            return
        pasta = Path(self.pasta.text().strip())
        if not pasta.is_dir():
            QMessageBox.warning(self, tr("Separar"), tr("Essa pasta não existe. Escolha outra."))
            return
        nome = self.nome_base.text().strip()
        if not nome or any(c in nome for c in '\\/:*?"<>|'):
            QMessageBox.warning(self, tr("Separar"), tr("Escreva um nome sem os caracteres \\ / : * ? \" < > |"))
            return
        existentes = [p for p in Documento.nomes_da_separacao(len(self.grupos), pasta, nome) if p.exists()]
        if existentes:
            resposta = QMessageBox.question(
                self,
                tr("Separar"),
                tr("{v} arquivo(s) com esses nomes já existem nessa pasta.\nSubstituir?").format(v=len(existentes)),
            )
            if resposta != QMessageBox.StandardButton.Yes:
                return
        self.pasta_escolhida = pasta
        self.nome_escolhido = nome
        self.accept()


class DialogoUnir(QDialog):
    """Lista de PDFs para juntar num só, na ordem escolhida."""

    def __init__(self, parent: QWidget, pasta_inicial: Path, arquivos: list[str] | None = None) -> None:
        super().__init__(parent)
        self.pasta_inicial = pasta_inicial
        self.setWindowTitle(tr("Unir PDFs"))
        self.setMinimumSize(520, 360)

        self.lista = QListWidget()
        self.lista.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.lista.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for arquivo in arquivos or []:
            self._adicionar_item(arquivo)

        botoes_lado = QVBoxLayout()
        for rotulo, acao in (
            (tr("Adicionar..."), self._adicionar),
            (tr("Remover"), self._remover),
            (tr("Subir"), lambda: self._mover(-1)),
            (tr("Descer"), lambda: self._mover(1)),
        ):
            botao = QPushButton(rotulo)
            botao.clicked.connect(acao)
            botoes_lado.addWidget(botao)
        botoes_lado.addStretch()

        meio = QHBoxLayout()
        meio.addWidget(self.lista)
        meio.addLayout(botoes_lado)

        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Unir"))
        botoes.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancelar"))
        botoes.accepted.connect(self._confirmar)
        botoes.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Os arquivos serão unidos nesta ordem (arraste para mudar):")))
        layout.addLayout(meio)
        layout.addWidget(botoes)

    def _adicionar_item(self, caminho: str) -> None:
        self.lista.addItem(Path(caminho).name)
        item = self.lista.item(self.lista.count() - 1)
        item.setData(Qt.ItemDataRole.UserRole, caminho)
        item.setToolTip(caminho)

    def _adicionar(self) -> None:
        arquivos, _ = QFileDialog.getOpenFileNames(self, tr("Escolher PDFs"), str(self.pasta_inicial), FILTRO_PDF)
        for arquivo in arquivos:
            self._adicionar_item(arquivo)

    def _remover(self) -> None:
        for item in self.lista.selectedItems():
            self.lista.takeItem(self.lista.row(item))

    def _mover(self, passo: int) -> None:
        linha = self.lista.currentRow()
        destino = linha + passo
        if linha < 0 or not (0 <= destino < self.lista.count()):
            return
        item = self.lista.takeItem(linha)
        self.lista.insertItem(destino, item)
        self.lista.setCurrentRow(destino)

    def arquivos(self) -> list[str]:
        return [self.lista.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lista.count())]

    def _confirmar(self) -> None:
        if self.lista.count() < 2:
            QMessageBox.information(self, tr("Unir PDFs"), tr("Escolha pelo menos dois arquivos."))
            return
        self.accept()


class DialogoDiminuir(QDialog):
    """Escolhe o quanto diminuir (a qualidade das imagens)."""

    def __init__(self, parent: QWidget) -> None:
        from leitor.exportar import NIVEIS

        super().__init__(parent)
        self.setWindowTitle(tr("Diminuir o tamanho"))
        self.setMinimumWidth(460)
        explicacao = QLabel(
            tr("Faz uma cópia menor do documento: recomprime as imagens, deixa só as letras usadas de cada fonte e regrava o arquivo do zero. O documento aberto não muda.")
        )
        explicacao.setWordWrap(True)
        coluna = QVBoxLayout(self)
        coluna.addWidget(explicacao)
        self.grupo = QButtonGroup(self)
        self.opcoes: dict[str, QRadioButton] = {}
        for nivel, (_dpi, _qualidade, descricao) in NIVEIS.items():
            botao = QRadioButton(descricao)
            self.grupo.addButton(botao)
            self.opcoes[nivel] = botao
            coluna.addWidget(botao)
        self.opcoes["equilibrado"].setChecked(True)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Salvar cópia menor..."))
        botoes.accepted.connect(self.accept)
        botoes.rejected.connect(self.reject)
        coluna.addWidget(botoes)

    def nivel(self) -> str | None:
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        return next(n for n, b in self.opcoes.items() if b.isChecked())


class DialogoExportar(QDialog):
    """Quais páginas exportar e, para imagens, o formato e a resolução."""

    def __init__(self, parent: QWidget, total: int, atual: int, imagens: bool) -> None:
        super().__init__(parent)
        self.total, self.atual = total, atual
        self.setWindowTitle(tr("Exportar páginas como imagem") if imagens else tr("Exportar o texto"))
        self.setMinimumWidth(420)
        self.op_todas = QRadioButton(tr("Todas as páginas ({total})").format(total=total))
        self.op_atual = QRadioButton(tr("Só a página atual ({v})").format(v=atual + 1))
        self.op_intervalo = QRadioButton(tr("Páginas:"))
        grupo = QButtonGroup(self)
        for botao in (self.op_todas, self.op_atual, self.op_intervalo):
            grupo.addButton(botao)
        self.op_todas.setChecked(True)
        self.intervalo = QLineEdit(placeholderText="Ex.: 1-3, 5, 8-")
        self.intervalo.textEdited.connect(lambda: self.op_intervalo.setChecked(True))
        grade = QGridLayout()
        grade.addWidget(self.op_todas, 0, 0, 1, 2)
        grade.addWidget(self.op_atual, 1, 0, 1, 2)
        grade.addWidget(self.op_intervalo, 2, 0)
        grade.addWidget(self.intervalo, 2, 1)
        self.formato = self.resolucao = None
        if imagens:
            from PySide6.QtWidgets import QComboBox

            self.formato = QComboBox()
            self.formato.addItems([tr("PNG (sem perda, maior)"), tr("JPG (menor)")])
            self.resolucao = QComboBox()
            self.resolucao.addItems([tr("96 dpi (tela)"), tr("150 dpi (bom para ler)"), tr("200 dpi"), tr("300 dpi (impressão)")])
            self.resolucao.setCurrentIndex(1)
            grade.addWidget(QLabel(tr("Formato:")), 3, 0)
            grade.addWidget(self.formato, 3, 1)
            grade.addWidget(QLabel(tr("Resolução:")), 4, 0)
            grade.addWidget(self.resolucao, 4, 1)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Escolher onde salvar..."))
        botoes.accepted.connect(self._conferir)
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addLayout(grade)
        coluna.addWidget(botoes)
        self._paginas: list[int] = []

    def _conferir(self) -> None:
        if self.op_atual.isChecked():
            self._paginas = [self.atual]
        elif self.op_intervalo.isChecked():
            try:
                grupos = ler_intervalos(self.intervalo.text(), self.total)
            except IntervaloInvalido as erro:
                QMessageBox.warning(self, self.windowTitle(), str(erro))
                return
            self._paginas = sorted({i for g in grupos for i in g})
        else:
            self._paginas = list(range(self.total))
        self.accept()

    def escolha(self) -> tuple[list[int], str, int] | None:
        """(páginas, formato "png"/"jpg", dpi) ou None."""
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        formato = "jpg" if self.formato is not None and self.formato.currentIndex() == 1 else "png"
        dpi = [96, 150, 200, 300][self.resolucao.currentIndex()] if self.resolucao is not None else 150
        return self._paginas, formato, dpi
