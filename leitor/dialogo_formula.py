"""Ler uma fórmula com a IA: o trabalho em segundo plano e a janela com o resultado.

A pessoa arrasta um retângulo sobre a fórmula (ferramenta "Ler fórmula") ou clica com o botão direito
numa imagem de fórmula. A IA (leitor/ocr/docling.py) lê a imagem e escreve o LaTeX; a janela mostra a
imagem (para comparar), a fórmula em texto legível e o LaTeX, que dá para corrigir e copiar.
"""
from __future__ import annotations

import logging
from typing import Optional

import pymupdf
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QFont, QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from leitor.ocr import formulas
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)


class TrabalhoFormula(QThread):
    """Lê a fórmula de uma folha já recortada (veja docling.folha_da_formula), sem travar a janela."""

    progresso = Signal(str)

    def __init__(self, dados_da_folha: bytes, dividir: bool, simbolo: bool, parent=None) -> None:
        super().__init__(parent)
        self._dados = dados_da_folha
        self.dividir = dividir
        self.simbolo = simbolo
        self._cancelado = False
        self.resultado = None  # ResultadoIA
        self.erro: Optional[str] = None

    def cancelar(self) -> None:
        self._cancelado = True

    def foi_cancelado(self) -> bool:
        return self._cancelado

    def run(self) -> None:
        from leitor.ocr import docling, servico

        try:
            self.progresso.emit("Carregando a IA (alguns segundos na primeira vez)...")
            motor = servico.motor_ia()
            doc = pymupdf.open(stream=self._dados, filetype="pdf")  # uma cópia só desta linha de execução
            folha = docling.FolhaFormula(doc[0], self.dividir, "", self.simbolo)
            self.resultado = motor.ler_formula(
                folha, progresso=lambda texto, _n: self.progresso.emit(tr("A IA está {texto}").format(texto=texto)),
                cancelado=self.foi_cancelado,
            )
        except docling.ConversaoCancelada:
            self._cancelado = True
        except Exception as erro:  # noqa: BLE001
            log.exception("A IA não conseguiu ler a fórmula")
            self.erro = str(erro)


def _imagem_da_area(pagina: pymupdf.Page, area: pymupdf.Rect, largura_maxima: int = 640) -> QPixmap:
    """A área da página como aparece na tela (para comparar com o que a IA leu)."""
    na_tela = area * pagina.rotation_matrix if pagina.rotation else area
    escala = max(1.0, min(4.0, largura_maxima / max(1.0, na_tela.width)))
    pix = pagina.get_pixmap(matrix=pymupdf.Matrix(escala, escala), clip=na_tela, alpha=False, annots=False)
    imagem = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(imagem)


class DialogoFormula(QDialog):
    """O resultado: a imagem, a fórmula legível e o LaTeX (editável), com botões de copiar."""

    def __init__(self, parent: QWidget, imagem: QPixmap, formula: Optional[formulas.Formula],
                 bruto: str = "", segundos: float = 0.0, da_memoria: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Fórmula lida pela IA"))
        self.setMinimumWidth(560)
        coluna = QVBoxLayout(self)

        figura = QLabel()
        figura.setPixmap(imagem)
        figura.setStyleSheet("background: white; border: 1px solid #c8c8c8; padding: 6px;")
        coluna.addWidget(QLabel(tr("Na página:")))
        coluna.addWidget(figura)

        if formula is None:
            aviso = QLabel(tr("A IA não reconheceu uma fórmula nesta área. Tente um retângulo mais justo em volta dela (só a fórmula, sem o texto ao lado)."))
            aviso.setWordWrap(True)
            coluna.addWidget(aviso)
            if bruto.strip():
                detalhe = QPlainTextEdit(bruto)
                detalhe.setReadOnly(True)
                detalhe.setMaximumHeight(80)
                coluna.addWidget(QLabel(tr("O que a IA escreveu:")))
                coluna.addWidget(detalhe)
            self.legivel = None
            self.latex = None
        else:
            coluna.addWidget(QLabel(tr("Como texto (para ler e buscar):")))
            self.legivel = QLineEdit(formula.texto)
            self.legivel.setReadOnly(True)
            letra = self.legivel.font()
            letra.setPointSizeF(letra.pointSizeF() * 1.25)
            self.legivel.setFont(letra)
            coluna.addWidget(self.legivel)

            coluna.addWidget(QLabel(tr("LaTeX (o formato das fórmulas; dá para corrigir aqui antes de copiar):")))
            self.latex = QPlainTextEdit(formula.latex)
            self.latex.setFont(QFont("Consolas", 10))
            self.latex.setMaximumHeight(110)
            self.latex.textChanged.connect(self._latex_mudou)
            coluna.addWidget(self.latex)

            if not formula.completa:
                incompleta = QLabel(tr("⚠ A IA não terminou direito (pode faltar um pedaço no fim). Compare com a imagem."))
                incompleta.setWordWrap(True)
                incompleta.setStyleSheet("color: #9a5b00;")
                coluna.addWidget(incompleta)
            nota = QLabel(tr("A IA pode errar um detalhe (um índice, uma vírgula): compare com a imagem acima.")
                          + (tr(" Lida em {segundos:.0f} s.").format(segundos=segundos) if segundos and not da_memoria else "")
                          + (tr(" (Já tinha sido lida antes: veio da memória.)") if da_memoria else ""))
            nota.setWordWrap(True)
            nota.setStyleSheet("color: #666;")
            coluna.addWidget(nota)

            botoes_copiar = QHBoxLayout()
            for rotulo, funcao, dica in (
                (tr("Copiar LaTeX"), self.copiar_latex, tr("Para colar no Word (Inserir > Equação > LaTeX), no Overleaf...")),
                (tr("Copiar para Markdown"), self.copiar_markdown, tr("Com $$ em volta: Obsidian, NotebookLM, Typora...")),
                (tr("Copiar texto"), self.copiar_texto, tr("A versão legível, em texto comum")),
            ):
                botao = QPushButton(rotulo)
                botao.setToolTip(dica)
                botao.clicked.connect(funcao)
                botoes_copiar.addWidget(botao)
            botoes_copiar.addStretch()
            coluna.addLayout(botoes_copiar)

        self.copiado = QLabel("")
        self.copiado.setStyleSheet("color: #2a7a2a;")
        coluna.addWidget(self.copiado)
        fechar = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        fechar.button(QDialogButtonBox.StandardButton.Close).setText(tr("Fechar"))
        fechar.rejected.connect(self.reject)
        coluna.addWidget(fechar)

    def _latex_atual(self) -> str:
        return self.latex.toPlainText().strip() if self.latex is not None else ""

    def _latex_mudou(self) -> None:
        if self.legivel is not None:
            self.legivel.setText(formulas.para_texto(self._latex_atual()))

    def _copiar(self, texto: str, o_que: str) -> None:
        QGuiApplication.clipboard().setText(texto)
        self.copiado.setText(tr("{o_que} copiado.").format(o_que=o_que))

    def copiar_latex(self) -> None:
        self._copiar(self._latex_atual(), "LaTeX")

    def copiar_markdown(self) -> None:
        self._copiar(formulas.markdown(self._latex_atual()), "Markdown")

    def copiar_texto(self) -> None:
        self._copiar(formulas.para_texto(self._latex_atual()), tr("Texto"))


def imagem_da_area(pagina: pymupdf.Page, area: pymupdf.Rect) -> QPixmap:
    return _imagem_da_area(pagina, area)
