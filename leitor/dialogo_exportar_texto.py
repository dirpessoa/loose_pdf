"""Exportar o texto em Markdown: o diálogo das opções e o trabalho em segundo plano.

O trabalho roda numa cópia do documento, numa linha de execução separada: com as
imagens descritas pelo OCR, pode levar alguns segundos por imagem, e a janela não trava.
"""
from __future__ import annotations

import logging
from typing import Optional

import pymupdf
from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from leitor import exportar
from leitor.intervalos import IntervaloInvalido, ler_intervalos
from leitor.marcadores import Marcador
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)


def _explicacao(texto: str) -> QLabel:
    rotulo = QLabel(texto)
    rotulo.setWordWrap(True)
    rotulo.setStyleSheet("color: #555; margin-left: 22px;")
    return rotulo


class DialogoExportarTexto(QDialog):
    """Quais páginas exportar, se as imagens entram descritas e de onde vêm os títulos."""

    def __init__(self, parent: QWidget, total: int, atual: int, marcadores: int, ocr_disponivel: bool,
                 opcoes: Optional[exportar.OpcoesTexto] = None, ia_disponivel: Optional[bool] = None) -> None:
        super().__init__(parent)
        self.total, self.atual = total, atual
        self.tem_marcadores = marcadores > 0
        opcoes = opcoes or exportar.OpcoesTexto(descrever_imagens=True, ler_escaneadas=True, titulos_automaticos=True)
        self.setWindowTitle(tr("Exportar o texto (Markdown)"))
        self.setMinimumWidth(500)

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

        conteudo = QGroupBox(tr("Imagens e páginas escaneadas"))
        coluna_conteudo = QVBoxLayout(conteudo)
        self.descrever = QCheckBox(tr("Descrever as imagens com o OCR inteligente"))
        self.descrever.setChecked(opcoes.descrever_imagens)
        coluna_conteudo.addWidget(self.descrever)
        coluna_conteudo.addWidget(_explicacao(
            tr("Cada imagem (print de tela, diagrama, foto) entra no lugar dela, com o texto que aparece nela, o tipo de imagem e o que está em destaque (molduras e marcas coloridas). Leva alguns segundos por imagem; o que já foi lido fica guardado. Ícones, logotipos repetidos e fundos ficam de fora.")))
        self.escaneadas = QCheckBox(tr("Ler com o OCR as páginas escaneadas que ainda não foram lidas"))
        self.escaneadas.setChecked(opcoes.ler_escaneadas)
        coluna_conteudo.addWidget(self.escaneadas)
        if not ocr_disponivel:
            for caixa in (self.descrever, self.escaneadas):
                caixa.setChecked(False)
                caixa.setEnabled(False)
            coluna_conteudo.addWidget(_explicacao(
                tr("O OCR ainda não está instalado neste computador (rode o instalar.bat de novo).")))

        # fórmulas: só com o modelo de IA no computador (baixar_ia.bat)
        from leitor.ocr import ia

        configurada = bool(ia.ARQUIVOS)
        if ia_disponivel is None:
            ia_disponivel = ocr_disponivel and ia.baixado()
        self.formulas = QCheckBox(tr("Transcrever as fórmulas matemáticas (LaTeX, lidas pela IA)"))
        self.formulas.setChecked(opcoes.transcrever_formulas and ia_disponivel)
        self.formulas.setEnabled(ia_disponivel)
        self.formulas.setVisible(configurada)
        coluna_conteudo.addWidget(self.formulas)
        explicacao_formulas = _explicacao(
            tr("Imagens de fórmulas (e símbolos como P<sub>corr</sub> numa tabela) viram LaTeX, que o Obsidian, o NotebookLM, o Word e a maioria dos editores entendem: $$ ... $$ sozinhas, $ ... $ no meio do texto. A IA leva alguns segundos por fórmula; o que já foi lido fica guardado. Confira as fórmulas importantes: a IA pode errar um detalhe.") if ia_disponivel else
            tr("Para transcrever fórmulas, baixe o modelo de IA: na pasta do programa, dê dois cliques em baixar_ia.bat."))
        explicacao_formulas.setVisible(configurada)
        coluna_conteudo.addWidget(explicacao_formulas)

        titulos = QGroupBox(tr("Títulos"))
        coluna_titulos = QVBoxLayout(titulos)
        if self.tem_marcadores:
            self.titulos = QCheckBox(tr("Usar os marcadores ({marcadores}) como títulos").format(marcadores=marcadores))
            self.titulos.setChecked(opcoes.usar_marcadores)
            explicacao = (tr("Cada nível de marcador vira um nível de título: nível 1 = ##, nível 2 = ###, e assim por diante (o # fica para o nome do documento)."))
        else:
            self.titulos = QCheckBox(tr("Reconhecer os títulos do documento e usar como títulos"))
            self.titulos.setChecked(opcoes.titulos_automaticos)
            explicacao = (tr("O documento não tem marcadores: os títulos são reconhecidos como no índice automático (sumário impresso, letra maior, negrito, numeração), cada um no seu nível. O documento não muda."))
        coluna_titulos.addWidget(self.titulos)
        coluna_titulos.addWidget(_explicacao(explicacao))

        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Escolher onde salvar..."))
        botoes.accepted.connect(self._conferir)
        botoes.rejected.connect(self.reject)
        coluna = QVBoxLayout(self)
        coluna.addLayout(grade)
        coluna.addWidget(conteudo)
        coluna.addWidget(titulos)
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

    def opcoes(self) -> exportar.OpcoesTexto:
        marcado = self.titulos.isChecked()
        return exportar.OpcoesTexto(
            descrever_imagens=self.descrever.isChecked(),
            ler_escaneadas=self.escaneadas.isChecked(),
            transcrever_formulas=self.formulas.isChecked() and self.formulas.isEnabled(),
            usar_marcadores=marcado if self.tem_marcadores else True,
            titulos_automaticos=marcado if not self.tem_marcadores else False,
        )

    def escolha(self) -> tuple[list[int], exportar.OpcoesTexto] | None:
        """(páginas, opções) ou None, se cancelou."""
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        return self._paginas, self.opcoes()


class TrabalhoExportarTexto(QThread):
    """Monta o Markdown numa cópia do documento, sem travar a janela."""

    progresso = Signal(int, int)
    etapa = Signal(str)  # o que está fazendo dentro da página ("fórmula 3 de 12 da página 10")

    def __init__(self, dados: bytes, nome: str, paginas: list[int], marcadores: list[Marcador],
                 opcoes: exportar.OpcoesTexto, usar_placa: bool = False, parent=None):
        super().__init__(parent)
        self._dados = dados
        self.nome = nome
        self.paginas = list(paginas)
        self.marcadores = list(marcadores)
        self.opcoes = opcoes
        self.usar_placa = usar_placa
        self._cancelado = False
        self.texto: Optional[str] = None
        self.erro: Optional[str] = None
        self.avisos: list[str] = []
        self.resumo = exportar.ResumoTexto()

    def cancelar(self) -> None:
        self._cancelado = True

    def foi_cancelado(self) -> bool:
        return self._cancelado

    def _motor_ocr(self):
        if not (self.opcoes.descrever_imagens or self.opcoes.ler_escaneadas):
            return None
        try:
            from leitor.ocr import servico

            return servico.motor(self.usar_placa)
        except ImportError:
            self.avisos.append(tr("Os componentes do OCR não estão instalados: as imagens e as páginas escaneadas ficaram sem leitura (rode o instalar.bat de novo)."))
        except Exception as erro:  # noqa: BLE001 - sem o OCR, exporta o resto
            log.exception("O OCR não pôde ser carregado para a exportação")
            self.avisos.append(tr("O OCR não pôde ser carregado ({erro}): as imagens e as páginas escaneadas ficaram sem leitura.").format(erro=erro))
        return None

    def _motor_ia(self):
        if not self.opcoes.transcrever_formulas:
            return None
        try:
            from leitor.ocr import servico

            self.etapa.emit("carregando a IA (alguns segundos na primeira vez)")
            return servico.motor_ia()
        except Exception as erro:  # noqa: BLE001 - sem a IA, exporta o resto (as fórmulas ficam como imagens)
            log.exception("A IA não pôde ser carregada para a exportação")
            self.avisos.append(tr("A IA não pôde ser carregada ({erro}): as fórmulas não foram transcritas.").format(erro=erro))
        return None

    def run(self) -> None:
        try:
            doc = pymupdf.open(stream=self._dados, filetype="pdf")
        except Exception as erro:  # noqa: BLE001
            self.erro = tr("Não foi possível ler o documento:\n{erro}").format(erro=erro)
            return
        self._dados = b""
        try:
            motor = self._motor_ocr()
            motor_ia = self._motor_ia()
            self.texto = exportar.markdown(
                doc, self.nome, self.paginas, self.marcadores,
                progresso=lambda feitas, total: self.progresso.emit(feitas, total),
                cancelado=self.foi_cancelado, opcoes=self.opcoes, ocr=motor, resumo=self.resumo,
                ia=motor_ia, etapa=self.etapa.emit,
            )
            if self.resumo.formulas_incompletas:
                n = self.resumo.formulas_incompletas
                self.avisos.append(
                    (tr("1 fórmula ficou marcada") if n == 1 else tr("{n} fórmulas ficaram marcadas").format(n=n)) +
                    tr(" como “talvez incompleta”: a IA não terminou direito. Confira essas no PDF."))
        except exportar.ExportacaoCancelada:
            self._cancelado = True
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha ao exportar o texto")
            self.erro = tr("Não consegui exportar o texto:\n{erro}").format(erro=erro)
        finally:
            doc.close()
            if self.opcoes.descrever_imagens or self.opcoes.ler_escaneadas:
                try:
                    from leitor.ocr.cache import CacheOCR

                    CacheOCR().podar()
                except Exception:  # noqa: BLE001
                    log.exception("Falha ao organizar a memória do OCR")


def resumo_em_texto(resumo: exportar.ResumoTexto, opcoes: exportar.OpcoesTexto) -> str:
    """Uma frase curta com o que entrou no arquivo (para a barra de status)."""
    partes = []
    if opcoes.descrever_imagens:
        n = resumo.imagens_descritas
        partes.append(tr("nenhuma imagem descrita") if n == 0 else (tr("1 imagem descrita") if n == 1 else tr("{n} imagens descritas").format(n=n)))
    if opcoes.transcrever_formulas:
        n = resumo.formulas
        partes.append(tr("nenhuma fórmula transcrita") if n == 0 else (tr("1 fórmula transcrita") if n == 1 else
                                                                     tr("{n} fórmulas transcritas").format(n=n)))
    lidas = resumo.paginas_ocr + resumo.paginas_ia
    if lidas:
        partes.append(tr("1 página escaneada lida") if lidas == 1 else tr("{lidas} páginas escaneadas lidas").format(lidas=lidas))
    if resumo.titulos:
        origem = tr(" reconhecidos") if resumo.titulos_automaticos else ""
        partes.append(tr("1 título") + origem if resumo.titulos == 1 else tr("{n} títulos").format(n=resumo.titulos) + origem)
    if resumo.paginas_sem_texto:
        n = resumo.paginas_sem_texto
        partes.append(tr("1 página ficou sem texto") if n == 1 else tr("{n} páginas ficaram sem texto").format(n=n))
    return ", ".join(partes)
