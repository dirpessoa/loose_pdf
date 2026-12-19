"""Janelas das funções de segurança: senha, cópia limpa e tarjar tudo que for igual."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from leitor.seguranca import PADROES, OpcoesLimpeza
from leitor.idioma import tr  # noqa: E402

SENHA_MINIMA = 6


def forca_da_senha(senha: str) -> tuple[str, bool]:
    """Comentário curto sobre a senha e se ela pode ser usada."""
    if len(senha) < SENHA_MINIMA:
        return tr("Use pelo menos {SENHA_MINIMA} caracteres.").format(SENHA_MINIMA=SENHA_MINIMA), False
    tipos = sum(bool(f(senha)) for f in (
        lambda s: any(c.islower() for c in s), lambda s: any(c.isupper() for c in s),
        lambda s: any(c.isdigit() for c in s), lambda s: any(not c.isalnum() for c in s),
    ))
    if len(senha) >= 12 and tipos >= 3:
        return tr("Senha forte."), True
    if len(senha) >= 10 and tipos >= 2:
        return tr("Senha boa."), True
    return tr("Senha fraca: use 10 ou mais caracteres, misturando letras, números e símbolos."), True


class DialogoSenha(QDialog):
    """Pede a senha nova duas vezes (para não errar a digitação)."""

    def __init__(self, parent: QWidget, nome_arquivo: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Salvar com senha"))
        self.setMinimumWidth(440)
        explicacao = QLabel(
            tr("O arquivo “{nome_arquivo}” será salvo protegido: para abrir, vai pedir a senha. A proteção é AES-256, a mais forte do formato PDF.\n\nGuarde a senha num lugar seguro: sem ela, não há como abrir o arquivo.").format(nome_arquivo=nome_arquivo)
        )
        explicacao.setWordWrap(True)
        self.senha = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.confirmar = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.mostrar = QCheckBox(tr("Mostrar a senha"))
        self.mostrar.toggled.connect(self._mostrar)
        self.aviso = QLabel()
        self.aviso.setWordWrap(True)
        formulario = QFormLayout()
        formulario.addRow(tr("Senha:"), self.senha)
        formulario.addRow(tr("Repita a senha:"), self.confirmar)
        formulario.addRow("", self.mostrar)
        self.botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Salvar com senha..."))
        self.botoes.accepted.connect(self.accept)
        self.botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addWidget(explicacao)
        coluna.addLayout(formulario)
        coluna.addWidget(self.aviso)
        coluna.addWidget(self.botoes)
        self.senha.textChanged.connect(self._conferir)
        self.confirmar.textChanged.connect(self._conferir)
        self._conferir()

    def _mostrar(self, ligado: bool) -> None:
        modo = QLineEdit.EchoMode.Normal if ligado else QLineEdit.EchoMode.Password
        self.senha.setEchoMode(modo)
        self.confirmar.setEchoMode(modo)

    def _conferir(self) -> None:
        texto, pode = forca_da_senha(self.senha.text())
        iguais = self.senha.text() == self.confirmar.text()
        if pode and not iguais:
            texto, pode = tr("As duas senhas não estão iguais."), False
        self.aviso.setText(texto)
        self.botoes.button(QDialogButtonBox.StandardButton.Ok).setEnabled(pode and iguais)

    def valor(self) -> Optional[str]:
        return self.senha.text() if self.exec() == QDialog.DialogCode.Accepted else None


class DialogoLimpeza(QDialog):
    """Escolhe o que tirar da cópia que vai ser enviada."""

    def __init__(self, parent: QWidget, iniciais: OpcoesLimpeza, anotacoes: int, tarjas_pendentes: int) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Limpar antes de enviar"))
        self.setMinimumWidth(500)
        explicacao = QLabel(
            tr("Faz uma cópia limpa do documento, para enviar a outras pessoas. O documento aberto não muda.\n\nTirar da cópia:")
        )
        explicacao.setWordWrap(True)
        self.opcoes = {
            "informacoes": QCheckBox(tr("Informações do arquivo (autor, título, programa usado, datas)")),
            "programas": QCheckBox(tr("Programas embutidos (JavaScript) e ações que rodam sozinhas")),
            "anexos": QCheckBox(tr("Arquivos anexados")),
            "miniaturas": QCheckBox(tr("Miniaturas das páginas guardadas no arquivo")),
            "links_externos": QCheckBox(tr("Links para fora do documento (sites e outros arquivos)")),
            "anotacoes": QCheckBox(tr("Todas as anotações ({anotacoes}): destaques, notas, caixas de texto").format(anotacoes=anotacoes)),
            "texto_invisivel": QCheckBox(tr("Texto invisível (atenção: tira também o texto do OCR que deixa o PDF pesquisável)")),
        }
        coluna = QVBoxLayout(self)
        coluna.addWidget(explicacao)
        for chave, caixa in self.opcoes.items():
            caixa.setChecked(bool(getattr(iniciais, chave)))
            coluna.addWidget(caixa)
        if tarjas_pendentes:
            alerta = QLabel(
                tr("⚠ Há {tarjas_pendentes} tarja(s) marcada(s) e ainda não aplicada(s): o texto debaixo delas continuaria no arquivo. Aplique as tarjas antes (menu Segurança > Aplicar as tarjas) ou marque “Todas as anotações” para tirá-las.").format(tarjas_pendentes=tarjas_pendentes)
            )
            alerta.setWordWrap(True)
            alerta.setStyleSheet("color: #a33;")
            coluna.addWidget(alerta)
        sempre = QLabel(tr("Sempre: o arquivo é regravado do zero, sem versões antigas guardadas dentro dele."))
        sempre.setWordWrap(True)
        sempre.setStyleSheet("color: palette(mid);")
        coluna.addWidget(sempre)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Salvar cópia limpa..."))
        botoes.accepted.connect(self.accept)
        botoes.rejected.connect(self.reject)
        coluna.addWidget(botoes)

    def escolhidas(self) -> OpcoesLimpeza:
        return OpcoesLimpeza(**{chave: caixa.isChecked() for chave, caixa in self.opcoes.items()})


class DialogoTarjarIguais(QDialog):
    """Texto (ou tipo de dado, como CPF) para tarjar em todo o documento."""

    def __init__(self, parent: QWidget, texto_inicial: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Tarjar tudo que for igual"))
        self.setMinimumWidth(440)
        explicacao = QLabel(
            tr("Marca uma tarja em cada lugar do documento onde aparece o texto (ou o tipo de dado). As tarjas só apagam o conteúdo quando forem aplicadas.")
        )
        explicacao.setWordWrap(True)
        self.op_texto = QRadioButton(tr("Este texto:"))
        self.op_tipo = QRadioButton(tr("Este tipo de dado:"))
        grupo = QButtonGroup(self)
        grupo.addButton(self.op_texto)
        grupo.addButton(self.op_tipo)
        self.texto = QLineEdit(texto_inicial)
        self.tipo = QComboBox()
        self.tipo.addItems(list(PADROES))
        self.texto.textEdited.connect(lambda: self.op_texto.setChecked(True))
        self.tipo.activated.connect(lambda: self.op_tipo.setChecked(True))
        (self.op_texto if texto_inicial else self.op_tipo).setChecked(True)
        formulario = QFormLayout()
        formulario.addRow(self.op_texto, self.texto)
        formulario.addRow(self.op_tipo, self.tipo)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Procurar"))
        botoes.accepted.connect(self.accept)
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addWidget(explicacao)
        coluna.addLayout(formulario)
        coluna.addWidget(botoes)
        coluna.setAlignment(Qt.AlignmentFlag.AlignTop)

    def escolha(self) -> Optional[tuple[str, bool, str]]:
        """(texto ou expressão, é expressão?, descrição) ou None."""
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        if self.op_tipo.isChecked():
            nome = self.tipo.currentText()
            return PADROES[nome], True, nome
        texto = self.texto.text().strip()
        return (texto, False, f"“{texto}”") if texto else None
