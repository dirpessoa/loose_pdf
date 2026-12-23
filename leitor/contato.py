"""Relatar um problema ou sugerir melhoria (Ajuda > Relatar um problema, e o botão no Compilador).

O programa não envia nada e não abre links: mostra o e-mail de suporte e o endereço dos relatos no GitHub
para copiar, e monta as informações técnicas (versão, Windows, últimas linhas do registro) para a pessoa
conferir e colar na mensagem dela."""
from __future__ import annotations

import os
import platform
from pathlib import Path

from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from leitor import EMAIL_SUPORTE, NOME, RELATOS, __version__
from leitor.idioma import tr

LINHAS_DO_REGISTRO = 40


def _sem_nome_de_usuario(texto: str) -> str:
    """Troca a pasta do usuário (C:\\Users\\fulano) por "~": o nome da pessoa não vai junto."""
    casa = os.path.expanduser("~")
    if casa and casa not in ("~", os.sep):
        texto = texto.replace(casa, "~")
        if os.sep == "\\":
            texto = texto.replace(casa.replace("\\", "/"), "~")
    return texto


def ultimas_linhas(arquivo: Path, quantas: int = LINHAS_DO_REGISTRO) -> list[str]:
    try:
        with open(arquivo, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-quantas:]
    except OSError:
        return []


def informacoes_tecnicas(arquivo_log: Path | None = None) -> str:
    """O texto para colar num relato de erro: nada é enviado, a pessoa vê tudo antes de copiar."""
    from leitor import idioma
    from leitor.locais import pacote_msix

    if arquivo_log is None:
        from leitor.registro import ARQUIVO_LOG as arquivo_log
    try:
        from PySide6 import __version__ as versao_qt
    except ImportError:  # pragma: no cover
        versao_qt = "?"
    try:
        import pymupdf
        versao_pdf = pymupdf.VersionBind
    except Exception:  # noqa: BLE001 - só informativo
        versao_pdf = "?"
    linhas = [
        f"{NOME} {__version__}",
        f"Windows: {platform.platform()}",
        tr("Instalado pela Microsoft Store: {resposta}").format(resposta=tr("sim") if pacote_msix() else tr("não")),
        tr("Idioma: {idioma}").format(idioma=idioma.atual()),
        f"Python {platform.python_version()} | PySide6 {versao_qt} | PyMuPDF {versao_pdf}",
    ]
    registro = ultimas_linhas(Path(arquivo_log))
    if registro:
        linhas += ["", tr("Últimas linhas do registro:")] + registro
    return _sem_nome_de_usuario("\n".join(linhas))


def _linha_para_copiar(texto: str, rotulo_botao: str) -> tuple[QHBoxLayout, QLineEdit]:
    campo = QLineEdit(texto)
    campo.setReadOnly(True)
    botao = QPushButton(rotulo_botao)
    botao.clicked.connect(lambda: QGuiApplication.clipboard().setText(texto))
    linha = QHBoxLayout()
    linha.addWidget(campo, 1)
    linha.addWidget(botao)
    return linha, campo


class DialogoContato(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Relatar um problema ou sugerir melhoria"))
        self.resize(680, 600)
        coluna = QVBoxLayout(self)

        def paragrafo(texto: str) -> None:
            rotulo = QLabel(texto)
            rotulo.setWordWrap(True)
            coluna.addWidget(rotulo)

        paragrafo(tr("Encontrou um erro ou tem uma ideia para melhorar o {NOME}? Escreva para o e-mail abaixo. "
                     "O programa não envia nada sozinho: você manda a mensagem do seu e-mail.").format(NOME=NOME))
        linha, self.campo_email = _linha_para_copiar(EMAIL_SUPORTE, tr("Copiar o e-mail"))
        coluna.addLayout(linha)
        coluna.addSpacing(8)
        paragrafo(tr("Quem tem conta no GitHub também pode abrir um relato em:"))
        linha, self.campo_relatos = _linha_para_copiar(RELATOS, tr("Copiar o endereço"))
        coluna.addLayout(linha)
        coluna.addSpacing(8)
        paragrafo(tr("Num relato de erro, diga o que você fez e o que aconteceu, e cole as informações abaixo "
                     "(versão, Windows e as últimas linhas do registro). Confira antes de mandar: elas podem "
                     "ter nomes de arquivos."))
        self.info = informacoes_tecnicas()
        caixa = QPlainTextEdit(self.info)
        caixa.setReadOnly(True)
        caixa.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        coluna.addWidget(caixa, 1)

        botoes = QHBoxLayout()
        copiar = QPushButton(tr("Copiar as informações técnicas"))
        copiar.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.info))
        fechar = QPushButton(tr("Fechar"))
        fechar.setDefault(True)
        fechar.clicked.connect(self.accept)
        botoes.addWidget(copiar)
        botoes.addStretch()
        botoes.addWidget(fechar)
        coluna.addLayout(botoes)
