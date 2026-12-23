"""Tela "Sobre": versão, direitos autorais, licença (AGPL) e onde está o código-fonte.

A AGPL pede que o programa mostre, na própria tela, o aviso de direitos autorais, que ele vem sem
garantia, que pode ser passado adiante nos termos da licença e como ler a licença inteira. Esta tela
faz isso no Loose PDF e no Compilador. O endereço do código aparece como texto para copiar: o programa
não abre páginas da internet."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from leitor import ANO, AUTOR, CODIGO_FONTE, EMAIL_SUPORTE, LICENCA, NOME, __version__
from leitor.idioma import tr

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO_LICENCA = RAIZ / "LICENSE"
ARQUIVOS_TERCEIROS = (RAIZ / "LICENCAS.txt", RAIZ / "empacotar" / "LICENCAS.txt")


def _ler(caminho: Path) -> str | None:
    try:
        return caminho.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None


class DialogoTexto(QDialog):
    """Mostra um texto longo (a licença) só para leitura, com botão de copiar."""

    def __init__(self, titulo: str, texto: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(titulo)
        self.resize(720, 560)
        caixa = QPlainTextEdit(texto)
        caixa.setReadOnly(True)
        caixa.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        copiar = botoes.addButton(tr("Copiar"), QDialogButtonBox.ButtonRole.ActionRole)
        copiar.clicked.connect(lambda: QGuiApplication.clipboard().setText(texto))
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addWidget(caixa, 1)
        coluna.addWidget(botoes)


class DialogoSobre(QDialog):
    def __init__(self, parent: QWidget | None = None, programa: str | None = None):
        super().__init__(parent)
        titulo = programa or NOME
        self.setWindowTitle(tr("Sobre o {NOME}").format(NOME=titulo))

        cabecalho = QLabel(f"<h2 style='margin:0'>{titulo}</h2>"
                           + tr("versão {versao}").format(versao=__version__))
        descricao = QLabel(tr("Leitor e organizador de PDFs que funciona sem internet.\n"
                              "Nenhum arquivo sai do seu computador."))
        direitos = QLabel(tr("Copyright © {ANO} {AUTOR}.").format(ANO=ANO, AUTOR=AUTOR))
        licenca = QLabel(tr("Este programa é software livre: você pode redistribuí-lo e modificá-lo nos termos da "
                            "Licença Pública Geral Affero GNU (AGPL), versão 3 ou posterior, publicada pela Free "
                            "Software Foundation.\n\nEle é distribuído SEM NENHUMA GARANTIA, nem mesmo a garantia "
                            "implícita de servir para um uso específico. Veja a licença para os detalhes."))
        licenca.setWordWrap(True)
        codigo = QLabel(tr("Código-fonte (para copiar):") + f"<br><b>{CODIGO_FONTE}</b>")
        codigo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        codigo.setTextFormat(Qt.TextFormat.RichText)
        suporte = QLabel(tr("Erros e sugestões (e-mail):") + f"<br><b>{EMAIL_SUPORTE}</b>")
        suporte.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        suporte.setTextFormat(Qt.TextFormat.RichText)
        terceiros = QLabel(tr("Usa PyMuPDF e MuPDF (AGPL), Qt e PySide6 (LGPL), ONNX Runtime (MIT), modelos "
                              "PP-OCRv6 (Apache 2.0) e multilingual-e5-small (MIT), e o dicionário VERO "
                              "(LGPL/GPL). As licenças de cada um estão no arquivo LICENCAS.txt."))
        terceiros.setWordWrap(True)

        coluna = QVBoxLayout(self)
        # Tamanho fixo calculado pelo texto: os parágrafos quebram as linhas sem ficar cortados.
        coluna.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        for w in (cabecalho, descricao, direitos, licenca, codigo, suporte, terceiros):
            w.setWordWrap(True)
            w.setFixedWidth(560)
            coluna.addWidget(w)
            coluna.addSpacing(4)

        linha = QHBoxLayout()
        self.botao_licenca = QPushButton(tr("Ver a licença (AGPL)"))
        self.botao_licenca.clicked.connect(self.mostrar_licenca)
        self.botao_terceiros = QPushButton(tr("Licenças de terceiros"))
        self.botao_terceiros.clicked.connect(self.mostrar_terceiros)
        copiar = QPushButton(tr("Copiar o endereço"))
        copiar.clicked.connect(lambda: QGuiApplication.clipboard().setText(CODIGO_FONTE))
        fechar = QPushButton(tr("Fechar"))
        fechar.setDefault(True)
        fechar.clicked.connect(self.accept)
        for b in (self.botao_licenca, self.botao_terceiros, copiar):
            linha.addWidget(b)
        linha.addStretch()
        linha.addWidget(fechar)
        coluna.addLayout(linha)

    def mostrar_licenca(self) -> None:
        texto = _ler(ARQUIVO_LICENCA) or tr("O arquivo LICENSE não foi encontrado na pasta do programa.\n\n"
                                            "A licença é a GNU AGPL versão 3: {url}").format(
            url="https://www.gnu.org/licenses/agpl-3.0.html")
        DialogoTexto(tr("Licença ({LICENCA})").format(LICENCA=LICENCA), texto, self).exec()

    def mostrar_terceiros(self) -> None:
        texto = next((t for t in map(_ler, ARQUIVOS_TERCEIROS) if t), None)
        DialogoTexto(tr("Licenças de terceiros"), texto or tr("O arquivo LICENCAS.txt não foi encontrado."),
                     self).exec()
