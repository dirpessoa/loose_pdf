"""Loose PDF - Compilador: a janela que junta os PDFs de cada subpasta num .md (um por subpasta), ou faz
um .md para cada PDF.

Abre pelo atalho "Loose PDF - Compilador" (compilar.pyw). Usa o mesmo OCR, a mesma IA e a mesma
memória do Loose PDF: o que um já leu, o outro não lê de novo. A lógica fica em leitor/compilador.py.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from leitor import IDENTIFICADOR, NOME, __version__, compilador, registro
from leitor.idioma import tr  # noqa: E402
from leitor import idioma

log = logging.getLogger("leitor.compilador")

TITULO = tr("{NOME} - Compilador").format(NOME=NOME)
COLUNA_NOME, COLUNA_ARQUIVO, COLUNA_PDFS, COLUNA_SITUACAO = range(4)


def mostrar_caminho(relativo: str) -> str:
    """Um caminho da anotação ("ADM 1/Cadastros.md") como o Windows mostra ("ADM 1\\Cadastros.md")."""
    return relativo.replace("/", os.sep)


def _explicacao(texto: str) -> QLabel:
    rotulo = QLabel(texto)
    rotulo.setWordWrap(True)
    rotulo.setStyleSheet("color: #555; margin-left: 22px;")
    return rotulo


class TrabalhoCompilar(QThread):
    """Monta os .md que precisam, um por vez, sem travar a janela: converte os PDFs marcados e usa as
    conversões guardadas para os outros."""

    grupoComecou = Signal(str)  # chave do .md
    grupoTerminou = Signal(str, object)  # chave, ResultadoGrupo (ou None se deu erro, ou "cancelado")
    andamento = Signal(int, int, str)  # PDFs convertidos (no total), total a converter, o que está fazendo
    registro = Signal(str)

    def __init__(self, situacoes, marcados: set[str], origem: Path, destino: Path, opcoes, usar_placa: bool,
                 parent=None) -> None:
        super().__init__(parent)
        self.situacoes = list(situacoes)
        self.marcados = set(marcados)
        self.origem = Path(origem)
        self.destino = Path(destino)
        self.opcoes = opcoes
        self.usar_placa = usar_placa
        self._cancelado = False
        self.cancelou = False
        self.feitos = 0
        self.convertidos = 0
        self.com_problemas = 0
        self.registro_travado = False

    def cancelar(self) -> None:
        self._cancelado = True

    def foi_cancelado(self) -> bool:
        return self._cancelado

    def _motores(self):
        ocr = ia = None
        if self.opcoes.descrever_imagens or self.opcoes.ler_escaneadas:
            try:
                from leitor.ocr import servico

                ocr = servico.motor(self.usar_placa)
            except Exception as erro:  # noqa: BLE001 - sem o OCR, compila o resto
                log.exception("OCR indisponível no compilador")
                self.registro.emit(tr("⚠ O OCR não pôde ser carregado ({erro}): imagens e páginas escaneadas ficam sem leitura.").format(erro=erro))
        if self.opcoes.transcrever_formulas:
            try:
                from leitor.ocr import servico

                self.registro.emit(tr("Carregando a IA das fórmulas..."))
                ia = servico.motor_ia()
            except Exception as erro:  # noqa: BLE001
                log.exception("IA indisponível no compilador")
                self.registro.emit(tr("⚠ A IA não pôde ser carregada ({erro}): as fórmulas não serão transcritas.").format(erro=erro))
        return ocr, ia

    def run(self) -> None:
        from leitor.ocr import ia as mod_ia

        anotacao = compilador.Anotacao(self.destino)
        historico = compilador.Registro(self.destino, anotacao)
        modelo_ia = mod_ia.impressao_modelo() if self.opcoes.transcrever_formulas else ""
        limite = self.opcoes.limites()
        a_fazer = [s for s in self.situacoes
                   if compilador.precisa_montar(s, self.marcados, anotacao, self.origem, limite)]
        total = sum(1 for s in a_fazer for i in s.itens if i.rel in self.marcados)
        ocr = ia = None
        if total:
            ocr, ia = self._motores()
        antes = 0
        for s in a_fazer:
            if self._cancelado:
                break
            chave = s.grupo.chave
            mostrado = mostrar_caminho(chave)
            n_converter = sum(1 for i in s.itens if i.rel in self.marcados)
            self.grupoComecou.emit(chave)
            self.registro.emit(tr("▶ {mostrado}: {n_converter} PDF(s) a converter, {n} na pasta").format(mostrado=mostrado, n_converter=n_converter, n=len(s.itens)))
            inicio = time.monotonic()
            base = antes
            convertendo = [i for i in s.itens if i.rel in self.marcados]

            def progresso(pdf, total_grupo, pagina, paginas, base=base, convertendo=convertendo, mostrado=mostrado):
                nome = convertendo[pdf].nome if pdf < len(convertendo) else ""
                onde = tr(" - página {v} de {paginas}").format(v=min(pagina + 1, paginas), paginas=paginas) if paginas else ""
                texto = tr("{mostrado}: {nome} ({i} de {total_grupo}){onde}").format(mostrado=mostrado, nome=nome, i=pdf + 1, total_grupo=total_grupo, onde=onde) if nome else ""
                self.andamento.emit(base + pdf, total, texto)

            def etapa(texto, mostrado=mostrado):
                self.andamento.emit(-1, total, f"{mostrado}: {texto}")

            try:
                resultado = compilador.compilar_grupo(
                    s, self.origem, self.destino, self.opcoes, anotacao, self.marcados, ocr=ocr, ia=ia,
                    modelo_ia=modelo_ia, registro=historico, progresso=progresso, etapa=etapa,
                    cancelado=self.foi_cancelado,
                )
            except compilador.CompilacaoCancelada:
                self.cancelou = True
                self.grupoTerminou.emit(chave, "cancelado")
                break
            except Exception as erro:  # noqa: BLE001 - um grupo com erro não impede os outros
                log.exception("Falha ao compilar %s", chave)
                self.registro.emit(tr("✖ {mostrado}: não consegui compilar ({erro})").format(mostrado=mostrado, erro=erro))
                self.com_problemas += 1
                self.grupoTerminou.emit(chave, None)
                antes += n_converter
                continue
            # a cada .md: se a compilação parar no meio, o que ficou pronto vale
            if not historico.gravar():
                self.registro_travado = True
            anotacao.gravar()
            antes += n_converter
            self.andamento.emit(antes, total, "")
            minutos = (time.monotonic() - inicio) / 60
            self.convertidos += resultado.convertidos
            if resultado.arquivos:
                self.feitos += 1
                partes = tr(" em {v} partes").format(v=len(resultado.arquivos)) if len(resultado.arquivos) > 1 else ""
                self.registro.emit(tr("✔ {mostrado}: {convertidos} convertido(s), {pdfs} PDF(s) no .md, {palavras} palavras{partes} "
                                      "({minutos} min)").format(
                    mostrado=mostrado, convertidos=resultado.convertidos, pdfs=resultado.pdfs_ok,
                    palavras=idioma.milhar(resultado.palavras), partes=partes, minutos=idioma.decimal(f"{minutos:.1f}")))
            for problema in resultado.problemas:
                self.registro.emit(f"   ⚠ {problema}")
            for aviso in resultado.avisos:
                self.registro.emit(f"   ⚠ {aviso}")
            if resultado.problemas or not resultado.arquivos:
                self.com_problemas += 1
            self.grupoTerminou.emit(chave, resultado)
        if self._cancelado:
            self.cancelou = True
        anotacao.podar(self.origem)
        if not historico.gravar():
            self.registro_travado = True
        anotacao.gravar()
        try:
            from leitor.ocr.cache import CacheOCR

            CacheOCR().podar()
        except Exception:  # noqa: BLE001
            log.exception("Falha ao organizar a memória do OCR")


class JanelaCompilador(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(TITULO)
        self._tamanho_inicial()
        self.config = QSettings(IDENTIFICADOR, IDENTIFICADOR)
        self.grupos: list[compilador.Grupo] = []
        self.situacoes: list[compilador.SituacaoGrupo] = []
        self.itens_grupo: dict[str, QTreeWidgetItem] = {}
        self.trabalho: Optional[TrabalhoCompilar] = None

        central = QWidget()
        coluna = QVBoxLayout(central)
        apresentacao = QLabel(
            tr("Converte os PDFs da pasta em arquivos Markdown (.md): um por subpasta (no nível que você escolher, com os PDFs das pastas de dentro) ou um para cada PDF. Bom para o NotebookLM: cada .md vira uma fonte."))
        apresentacao.setWordWrap(True)
        coluna.addWidget(apresentacao)

        pastas = QGridLayout()
        self.origem = QLineEdit(self.config.value("compilador/origem", "", type=str))
        self.destino = QLineEdit(self.config.value("compilador/destino", "", type=str))
        for linha, (rotulo, campo, funcao) in enumerate((
            (tr("Pasta com as subpastas de PDFs:"), self.origem, self._escolher_origem),
            (tr("Pasta onde gravar os .md:"), self.destino, self._escolher_destino),
        )):
            botao = QPushButton(tr("Escolher..."))
            botao.clicked.connect(funcao)
            pastas.addWidget(QLabel(rotulo), linha, 0)
            pastas.addWidget(campo, linha, 1)
            pastas.addWidget(botao, linha, 2)
        self.modo = QComboBox()
        self.modo.addItem(tr("Um .md por subpasta (junta os PDFs de cada pasta)"))
        self.modo.addItem(tr("Um .md para cada PDF"))
        self.modo.setCurrentIndex(1 if self.config.value("compilador/por_arquivo", False, type=bool) else 0)
        self.explica_modo = QLabel()
        self.explica_modo.setWordWrap(True)
        self.explica_modo.setStyleSheet("color: #555;")
        linha_modo = QHBoxLayout()
        linha_modo.addWidget(self.modo)
        linha_modo.addWidget(self.explica_modo, 1)
        pastas.addWidget(QLabel(tr("Como gerar os .md:")), 2, 0)
        pastas.addLayout(linha_modo, 2, 1, 1, 2)

        self.niveis = QSpinBox()
        self.niveis.setRange(1, compilador.NIVEIS_MAXIMOS)
        self.niveis.setValue(self.config.value("compilador/niveis", 1, type=int))
        self.niveis.setToolTip(tr("Em que nível de subpastas cada pasta vira um .md"))
        self.explica_niveis = QLabel()
        self.explica_niveis.setWordWrap(True)
        self.explica_niveis.setStyleSheet("color: #555;")
        linha_niveis = QHBoxLayout()
        linha_niveis.addWidget(self.niveis)
        linha_niveis.addWidget(self.explica_niveis, 1)
        self.rotulo_niveis = QLabel(tr("Um .md por subpasta do nível:"))
        pastas.addWidget(self.rotulo_niveis, 3, 0)
        pastas.addLayout(linha_niveis, 3, 1, 1, 2)

        self.separar = QSpinBox()
        self.separar.setRange(0, self._maximo_separar())
        self.separar.setSpecialValueText(tr("não"))
        self.separar.setValue(min(self.config.value("compilador/separar", 0, type=int), self._maximo_separar()))
        self.separar.setToolTip(tr("Gravar os .md em pastas, com os nomes das subpastas até este nível"))
        self.explica_separar = QLabel()
        self.explica_separar.setWordWrap(True)
        self.explica_separar.setStyleSheet("color: #555;")
        linha_separar = QHBoxLayout()
        linha_separar.addWidget(self.separar)
        linha_separar.addWidget(self.explica_separar, 1)
        pastas.addWidget(QLabel(tr("Separar em pastas pelo nível:")), 4, 0)
        pastas.addLayout(linha_separar, 4, 1, 1, 2)
        coluna.addLayout(pastas)
        self._explicar_niveis()

        def nivel_mudou(_n: int) -> None:
            # não dá para separar abaixo do nível dos .md (o valor se ajusta sozinho)
            self.separar.setMaximum(self._maximo_separar())
            self._explicar_niveis()
            self.atualizar_lista()

        self.niveis.valueChanged.connect(nivel_mudou)
        self.modo.currentIndexChanged.connect(nivel_mudou)
        self.separar.valueChanged.connect(lambda _n: (self._explicar_niveis(), self.atualizar_lista()))
        self.origem.editingFinished.connect(self.atualizar_lista)
        self.destino.editingFinished.connect(self.atualizar_lista)

        opcoes = QGroupBox(tr("O que entra em cada .md"))
        caixa = QVBoxLayout(opcoes)
        self.descrever = QCheckBox(tr("Descrever as imagens com o OCR inteligente"))
        self.escaneadas = QCheckBox(tr("Ler com o OCR as páginas escaneadas"))
        self.formulas = QCheckBox(tr("Transcrever as fórmulas matemáticas (LaTeX, lidas pela IA; mais lento)"))
        self.titulos = QCheckBox(tr("PDFs sem marcadores: reconhecer os títulos"))
        for chave, caixa_marcar, padrao in (
            ("descrever_imagens", self.descrever, True), ("ler_escaneadas", self.escaneadas, True),
            ("transcrever_formulas", self.formulas, False), ("titulos_automaticos", self.titulos, True),
        ):
            caixa_marcar.setChecked(self.config.value(f"compilador/{chave}", padrao, type=bool))
            caixa.addWidget(caixa_marcar)
        caixa.addWidget(_explicacao(
            tr("Os marcadores de cada PDF viram títulos. O que o OCR e a IA já leram (aqui ou no Loose PDF) fica guardado e não é lido de novo.")))

        # o limite de tamanho de cada .md
        linha_limite = QHBoxLayout()
        self.dividir_palavras = QCheckBox(tr("Dividir o .md quando passar de"))
        self.dividir_palavras.setChecked(self.config.value("compilador/dividir_palavras", True, type=bool))
        self.limite_palavras = QSpinBox()
        self.limite_palavras.setRange(1000, 10_000_000)
        self.limite_palavras.setSingleStep(10_000)
        self.limite_palavras.setGroupSeparatorShown(True)
        self.limite_palavras.setValue(self.config.value("compilador/limite_palavras", compilador.LIMITE_PALAVRAS,
                                                        type=int))
        self.dividir_mb = QCheckBox(tr("ou de"))
        self.dividir_mb.setChecked(self.config.value("compilador/dividir_mb", False, type=bool))
        self.limite_mb = QDoubleSpinBox()
        self.limite_mb.setRange(0.1, 2000.0)
        self.limite_mb.setDecimals(1)
        self.limite_mb.setSingleStep(1.0)
        self.limite_mb.setValue(self.config.value("compilador/limite_mb", 100.0, type=float))
        linha_limite.addWidget(self.dividir_palavras)
        linha_limite.addWidget(self.limite_palavras)
        linha_limite.addWidget(QLabel(tr("palavras")))
        linha_limite.addSpacing(8)
        linha_limite.addWidget(self.dividir_mb)
        linha_limite.addWidget(self.limite_mb)
        linha_limite.addWidget(QLabel(tr("MB")))
        linha_limite.addStretch()
        caixa.addLayout(linha_limite)
        caixa.addWidget(_explicacao(
            tr("O .md que passar de um dos limites é dividido no número de partes necessário para cada uma ficar abaixo do limite, de tamanhos parecidos (\"Nome_parte1.md\", \"Nome_parte2.md\"...). Cada parte diz de qual ela continua e em qual o conteúdo continua. O NotebookLM aceita cerca de 500 mil palavras por fonte.")))
        for widget in (self.dividir_palavras, self.dividir_mb):
            widget.toggled.connect(lambda _l: self._limites_mudaram())
        self.limite_palavras.valueChanged.connect(lambda _v: self._limites_mudaram())
        self.limite_mb.valueChanged.connect(lambda _v: self._limites_mudaram())
        self._limites_mudaram()
        coluna.addWidget(opcoes)
        self._conferir_recursos()
        for caixa_marcar in (self.descrever, self.escaneadas, self.formulas, self.titulos):
            caixa_marcar.toggled.connect(lambda _ligado: self.atualizar_lista())  # outra opção: converte de novo

        acoes = QHBoxLayout()
        self.botao_verificar = QPushButton(tr("Verificar alterações"))
        self.botao_verificar.setToolTip(tr("Compara a pasta com o que já foi compilado (não converte nada)"))
        self.botao_verificar.clicked.connect(lambda: self.atualizar_lista(anunciar=True))
        self.botao_alteradas = QPushButton(tr("Marcar as alteradas"))
        self.botao_alteradas.clicked.connect(lambda: self._marcar("alteradas"))
        self.botao_tudo = QPushButton(tr("Marcar tudo"))
        self.botao_tudo.setToolTip(tr("Converte de novo todos os PDFs (demorado)"))
        self.botao_tudo.clicked.connect(lambda: self._marcar("tudo"))
        self.botao_nada = QPushButton(tr("Desmarcar tudo"))
        self.botao_nada.clicked.connect(lambda: self._marcar("nada"))
        self.so_alteradas = QCheckBox(tr("Mostrar só o que mudou"))
        self.so_alteradas.setChecked(self.config.value("compilador/so_alteradas", False, type=bool))
        self.so_alteradas.toggled.connect(lambda _l: self._filtrar())
        self.botao_relatorio = QPushButton(tr("Salvar relatório..."))
        self.botao_relatorio.setToolTip(tr("Grava a verificação num .csv (abre no Excel)"))
        self.botao_relatorio.clicked.connect(self._salvar_relatorio)
        for widget in (self.botao_verificar, self.botao_alteradas, self.botao_tudo, self.botao_nada):
            acoes.addWidget(widget)
        acoes.addWidget(self.so_alteradas)
        acoes.addStretch()
        acoes.addWidget(self.botao_relatorio)
        coluna.addLayout(acoes)

        self.lista = QTreeWidget()
        self.lista.setHeaderLabels([tr("Pasta / PDF"), tr("Arquivo .md"), tr("PDFs"), tr("Situação")])
        self.lista.setRootIsDecorated(True)
        self.lista.itemChanged.connect(self._item_mudou)
        self.lista.header().setSectionResizeMode(COLUNA_NOME, QHeaderView.ResizeMode.Stretch)
        self.lista.header().setSectionResizeMode(COLUNA_ARQUIVO, QHeaderView.ResizeMode.ResizeToContents)
        self.lista.header().setSectionResizeMode(COLUNA_PDFS, QHeaderView.ResizeMode.ResizeToContents)
        self.lista.header().setSectionResizeMode(COLUNA_SITUACAO, QHeaderView.ResizeMode.Interactive)
        self.lista.header().resizeSection(COLUNA_SITUACAO, 380)
        self.lista.setMinimumHeight(320)
        coluna.addWidget(self.lista, 1)  # fica com toda a altura que sobra
        coluna.addWidget(_explicacao(
            tr("Marque o que converter. Já vêm marcados os PDFs que mudaram desde a última compilação (novos, com revisão nova, modificados ou apagados da pasta). Cada .md é gravado por cima do anterior; os PDFs sem mudança entram com a conversão guardada, sem converter de novo. O que foi compilado e quando fica em \"Registro do Compilador.csv\", na pasta dos .md.")))


        self.andamento = QProgressBar()
        self.andamento.setFormat(tr("%v de %m PDFs"))
        self.detalhe = QLabel(" ")
        self.detalhe.setStyleSheet("color: #444;")
        coluna.addWidget(self.andamento)
        coluna.addWidget(self.detalhe)
        self.registro = QPlainTextEdit()
        self.registro.setReadOnly(True)
        self.registro.setMaximumBlockCount(5000)
        self.registro.setFixedHeight(110)  # o espaço vai para a lista; o registro rola
        self.registro.setPlaceholderText(tr("O andamento da compilação aparece aqui."))
        coluna.addWidget(self.registro)

        botoes = QHBoxLayout()
        self.botao_abrir = QPushButton(tr("Abrir a pasta dos .md"))
        self.botao_abrir.clicked.connect(self._abrir_destino)
        self.botao_compilar = QPushButton(tr("Compilar"))
        self.botao_compilar.setDefault(True)
        self.botao_compilar.clicked.connect(self.compilar)
        self.botao_cancelar = QPushButton(tr("Cancelar"))
        self.botao_cancelar.setEnabled(False)
        self.botao_cancelar.clicked.connect(self.cancelar)
        self.botao_guia = QPushButton(tr("Guia (F1)"))
        self.botao_guia.setToolTip(tr("Como usar o Compilador, passo a passo"))
        self.botao_guia.clicked.connect(self._guia)
        QShortcut(QKeySequence(Qt.Key.Key_F1), self, activated=self._guia)
        self.botao_contato = QPushButton(tr("Relatar um problema"))
        self.botao_contato.setToolTip(tr("Relatar um problema ou sugerir melhoria"))
        self.botao_contato.clicked.connect(self._contato)
        self.botao_sobre = QPushButton(tr("Sobre"))
        self.botao_sobre.clicked.connect(self._sobre)
        botoes.addWidget(self.botao_abrir)
        botoes.addWidget(self.botao_guia)
        botoes.addWidget(self.botao_contato)
        botoes.addWidget(self.botao_sobre)
        botoes.addStretch()
        botoes.addWidget(self.botao_cancelar)
        botoes.addWidget(self.botao_compilar)
        coluna.addLayout(botoes)
        self.setCentralWidget(central)
        geometria = self.config.value("compilador/geometria")
        if geometria is not None:
            self.restoreGeometry(geometria)
        QTimer.singleShot(0, self.atualizar_lista)
        if not self.config.value("compilador/guia_visto", False, type=bool):
            # na primeira abertura, o guia aparece sozinho (depois, só pelo botão ou pelo F1)
            self.config.setValue("compilador/guia_visto", True)
            QTimer.singleShot(300, self._guia)

    def _tamanho_inicial(self) -> None:
        """Grande o bastante para a lista de PDFs (até 1400 x 1000), sem passar da tela."""
        tela = QApplication.primaryScreen()
        largura, altura = 1400, 1000
        if tela is not None:
            area = tela.availableGeometry()
            largura, altura = min(largura, int(area.width() * 0.92)), min(altura, int(area.height() * 0.92))
        self.resize(largura, altura)

    @property
    def por_arquivo(self) -> bool:
        return self.modo.currentIndex() == 1

    def _maximo_separar(self) -> int:
        return compilador.NIVEIS_MAXIMOS if self.por_arquivo else self.niveis.value()

    # ------------------------------------------------------------------- recursos
    def _conferir_recursos(self) -> None:
        from leitor.ocr import ia, servico

        ocr = servico.componentes_instalados()
        for caixa in (self.descrever, self.escaneadas):
            caixa.setEnabled(ocr)
            if not ocr:
                caixa.setChecked(False)
                caixa.setToolTip(tr("O OCR ainda não está instalado (rode o instalar.bat de novo)."))
        configurada = bool(ia.ARQUIVOS)
        disponivel = configurada and ocr and ia.baixado()
        self.formulas.setVisible(configurada)
        self.formulas.setEnabled(disponivel)
        if not disponivel:
            self.formulas.setChecked(False)
            self.formulas.setToolTip(tr("Baixe o modelo de IA: na pasta do programa, dê dois cliques em baixar_ia.bat."))

    def _explicar_niveis(self) -> None:
        exemplos = {
            1: tr("cada subpasta da pasta escolhida vira um .md, com os PDFs dela e das pastas de dentro (ex.: ADM 1 → ADM 1.md)."),
            2: tr("cada subpasta das subpastas vira um .md (ex.: ADM 1 › Cadastros → Cadastros.md). PDFs soltos direto em ADM 1 vão para ADM 1.md."),
        }
        self.rotulo_niveis.setVisible(not self.por_arquivo)
        self.niveis.setVisible(not self.por_arquivo)
        self.explica_niveis.setVisible(not self.por_arquivo)
        self.explica_modo.setText(
            tr("cada PDF da pasta escolhida e das subpastas vira um .md com o nome dele (ex.: IT-001 REV 3.pdf → IT-001 REV 3.md).")
            if self.por_arquivo else "")
        n = self.niveis.value()
        self.explica_niveis.setText(exemplos.get(n, tr("cada pasta no {n}º nível de subpastas vira um .md, com o nome dela. PDFs soltos nos níveis acima vão para o .md da pasta onde estão.").format(n=n)))
        k = self.separar.value()
        if k == 0:
            texto = tr("todos os .md direto na pasta de destino.")
        elif k == 1:
            texto = (tr("os .md ficam numa pasta para cada subpasta da pasta escolhida (ex.: tudo o que vem de ADM 1 fica em Destino › ADM 1). Bom para fazer um caderno do NotebookLM por pasta."))
        else:
            texto = (tr("os .md ficam em pastas que repetem as subpastas até o {k}º nível (ex.: Destino › ADM 1 › Cadastros). Bom para fazer um caderno do NotebookLM por pasta.").format(k=k))
        self.explica_separar.setText(texto)

    def _limites_mudaram(self) -> None:
        self.limite_palavras.setEnabled(self.dividir_palavras.isChecked() and self.trabalho is None)
        self.limite_mb.setEnabled(self.dividir_mb.isChecked() and self.trabalho is None)
        if self.situacoes:
            self._resumir_grupos()  # o .md precisa ser gravado de novo (sem converter)
            self._filtrar()

    def opcoes(self) -> compilador.OpcoesCompilacao:
        return compilador.OpcoesCompilacao(
            limite_palavras=self.limite_palavras.value() if self.dividir_palavras.isChecked() else 0,
            limite_mb=self.limite_mb.value() if self.dividir_mb.isChecked() else 0.0,
            niveis=self.niveis.value(),
            separar=self.separar.value(),
            por_arquivo=self.por_arquivo,
            descrever_imagens=self.descrever.isChecked(),
            ler_escaneadas=self.escaneadas.isChecked(),
            transcrever_formulas=self.formulas.isChecked() and self.formulas.isEnabled(),
            titulos_automaticos=self.titulos.isChecked(),
        )

    # ------------------------------------------------------------------- pastas
    def _escolher_origem(self) -> None:
        pasta = QFileDialog.getExistingDirectory(self, tr("Pasta com as subpastas de PDFs"), self.origem.text())
        if pasta:
            self.origem.setText(os.path.normpath(pasta))
            self.atualizar_lista()

    def _escolher_destino(self) -> None:
        pasta = QFileDialog.getExistingDirectory(self, tr("Pasta onde gravar os .md"), self.destino.text() or self.origem.text())
        if pasta:
            self.destino.setText(os.path.normpath(pasta))
            self.atualizar_lista()

    def _guia(self) -> None:
        from leitor.ajuda import DialogoGuia, html_do_guia_do_compilador

        # sem travar a janela: dá para ler o guia e mexer no Compilador ao mesmo tempo
        if getattr(self, "_janela_guia", None) is None:
            self._janela_guia = DialogoGuia(self, tr("Guia do Compilador"), html_do_guia_do_compilador())
        self._janela_guia.show()
        self._janela_guia.raise_()
        self._janela_guia.activateWindow()

    def _contato(self) -> None:
        from leitor.contato import DialogoContato

        DialogoContato(self).exec()

    def _sobre(self) -> None:
        from leitor.sobre import DialogoSobre

        DialogoSobre(self, tr("{NOME} - Compilador").format(NOME=NOME)).exec()

    def _abrir_destino(self) -> None:
        pasta = self.destino.text().strip()
        if pasta and Path(pasta).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(pasta))

    def atualizar_lista(self, anunciar: bool = False) -> None:
        """Verifica o que mudou desde a última compilação e mostra cada .md com os PDFs dele. A seleção
        volta ao padrão: os PDFs que mudaram."""
        if self.trabalho is not None:
            return
        self.lista.clear()
        self.itens_grupo = {}
        self.grupos, self.situacoes = [], []
        origem = self.origem.text().strip()
        destino = self.destino.text().strip()
        self.botao_abrir.setEnabled(bool(destino) and Path(destino).is_dir())
        self._contar()
        if not origem:
            self.detalhe.setText(tr("Escolha a pasta com as subpastas de PDFs."))
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.grupos = compilador.listar_grupos(Path(origem), Path(destino) if destino else None,
                                                   niveis=self.niveis.value(), separar=self.separar.value(),
                                                   por_arquivo=self.por_arquivo)
            opcoes = self.opcoes()
            from leitor.ocr import ia

            modelo = ia.impressao_modelo() if opcoes.transcrever_formulas else ""
            tem_destino = bool(destino) and Path(destino).is_dir()
            anotacao = compilador.Anotacao(Path(destino)) if tem_destino else None
            if anotacao is not None and anotacao.antiga is not None:
                historico = compilador.Registro(Path(destino), anotacao)
                aproveitados = compilador.importar_antigos(anotacao, self.grupos, Path(origem), opcoes, modelo,
                                                          registro=historico)
                if aproveitados:
                    historico.gravar()
                    anotacao.gravar()
                    self.registro.appendPlainText(
                        tr("{aproveitados} PDF(s) dos .md compilados pela versão anterior foram registrados (sem converter de novo).").format(aproveitados=aproveitados))
            if anotacao is None:
                # sem pasta de destino ainda: tudo é novo
                anotacao = compilador.Anotacao(Path(destino) if destino else Path(origem) / "__sem_destino__")
            self.situacoes = compilador.verificar(self.grupos, Path(origem), Path(destino or origem), opcoes,
                                                  modelo, anotacao)
            self._anotacao = anotacao
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha ao verificar a pasta")
            self.detalhe.setText(tr("Não consegui ler a pasta: {erro}").format(erro=erro))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self._montar_lista()
        if not self.grupos:
            self.detalhe.setText(tr("Nenhum PDF encontrado nessa pasta nem nas subpastas."))
        if anunciar:
            self._anunciar_verificacao()

    def _montar_lista(self) -> None:
        cinza = self.palette().color(self.palette().ColorRole.PlaceholderText)
        destaque = {compilador.NOVA: "#1a7f37", compilador.REVISADA: "#0b5cad", compilador.MODIFICADA: "#9a6700",
                    compilador.CONVERTER: "#9a6700", compilador.MOVIDA: "#6f42c1", compilador.REMOVIDA: "#b42318"}
        self.lista.blockSignals(True)
        for s in self.situacoes:
            g = s.grupo
            arquivo = mostrar_caminho(g.arquivo_md)
            anotacao = getattr(self, "_anotacao", None)
            partes = len(anotacao.arquivos(g.chave)) if anotacao is not None else 0
            if partes > 1:  # hoje está dividido em partes
                arquivo = (f"{mostrar_caminho(compilador.nome_da_parte(g.chave, 1, partes))} ... "
                           f"{compilador.nome_da_parte('', partes, partes)}")
            pai = QTreeWidgetItem([g.rotulo.replace("/", " › "), arquivo, str(len(g.pdfs)), ""])
            pai.setData(COLUNA_NOME, Qt.ItemDataRole.UserRole, g.chave)
            pai.setTextAlignment(COLUNA_PDFS, Qt.AlignmentFlag.AlignRight)
            pai.setFlags(pai.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            fonte = pai.font(COLUNA_NOME)
            fonte.setBold(True)
            pai.setFont(COLUNA_NOME, fonte)
            for item in s.todos:
                filho = QTreeWidgetItem([mostrar_caminho(item.mostrado), "", "", item.situacao()])
                filho.setData(COLUNA_NOME, Qt.ItemDataRole.UserRole, item.rel)
                filho.setFlags(filho.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                filho.setCheckState(COLUNA_NOME, Qt.CheckState.Checked if item.marcar_por_padrao
                                    else Qt.CheckState.Unchecked)
                filho.setToolTip(COLUNA_SITUACAO, item.situacao())
                cor = destaque.get(item.estado)
                if cor:
                    filho.setForeground(COLUNA_SITUACAO, QColor(cor))
                else:
                    filho.setForeground(COLUNA_SITUACAO, cinza)
                if item.estado == compilador.REMOVIDA:
                    fonte = filho.font(COLUNA_NOME)
                    fonte.setItalic(True)
                    filho.setFont(COLUNA_NOME, fonte)
                    filho.setForeground(COLUNA_NOME, cinza)
                pai.addChild(filho)
            self.lista.addTopLevelItem(pai)
            self.itens_grupo[g.chave] = pai
            pai.setExpanded(bool(s.alterados))
        self.lista.blockSignals(False)
        self._resumir_grupos()
        self._filtrar()
        self._contar()

    def _resumir_grupos(self) -> None:
        """A coluna "Situação" de cada .md: o que muda nele com a seleção atual."""
        anotacao = getattr(self, "_anotacao", None)
        origem = Path(self.origem.text().strip())
        marcados = self.marcados()
        self.lista.blockSignals(True)
        for s in self.situacoes:
            pai = self.itens_grupo.get(s.grupo.chave)
            if pai is None:
                continue
            converter = sum(1 for i in s.itens if i.rel in marcados)
            retirar = sum(1 for i in s.removidos if i.rel in marcados)
            existe = anotacao is not None and anotacao.md_existe(s.grupo.chave)
            partes = []
            if converter:
                partes.append(tr("converter {n}").format(n=converter))
            if retirar:
                partes.append(tr("retirar {n}").format(n=retirar))
            if partes:
                texto = (tr("atualizar o .md: ") if existe else tr("criar o .md: ")) + ", ".join(partes)
            elif anotacao is not None and compilador.precisa_montar(s, marcados, anotacao, origem,
                                                                   self.opcoes().limites()):
                texto = tr("gravar o .md de novo (sem converter)")
            elif s.alterados:
                texto = tr("{v} alteração(ões) não marcada(s)").format(v=len(s.alterados))
            elif existe:
                texto = tr("em dia")
            else:
                texto = tr("nada a gravar")
            pai.setText(COLUNA_SITUACAO, texto)
        self.lista.blockSignals(False)

    def marcados(self) -> set[str]:
        saida = set()
        for i in range(self.lista.topLevelItemCount()):
            pai = self.lista.topLevelItem(i)
            for j in range(pai.childCount()):
                filho = pai.child(j)
                if filho.checkState(COLUNA_NOME) == Qt.CheckState.Checked:
                    saida.add(filho.data(COLUNA_NOME, Qt.ItemDataRole.UserRole))
        return saida

    def _marcar(self, quais: str) -> None:
        por_rel = {i.rel: i for s in self.situacoes for i in s.todos}
        self.lista.blockSignals(True)
        for i in range(self.lista.topLevelItemCount()):
            pai = self.lista.topLevelItem(i)
            for j in range(pai.childCount()):
                filho = pai.child(j)
                item = por_rel.get(filho.data(COLUNA_NOME, Qt.ItemDataRole.UserRole))
                marcar = quais == "tudo" or (quais == "alteradas" and item is not None and item.marcar_por_padrao)
                filho.setCheckState(COLUNA_NOME, Qt.CheckState.Checked if marcar else Qt.CheckState.Unchecked)
        self.lista.blockSignals(False)
        self.lista.viewport().update()
        self._resumir_grupos()
        self._contar()

    def _item_mudou(self, _item, coluna: int) -> None:
        if coluna == COLUNA_NOME:
            QTimer.singleShot(0, self._depois_de_marcar)  # o Qt ainda vai ajustar o .md (marcado em parte)

    def _depois_de_marcar(self) -> None:
        self._resumir_grupos()
        self._contar()

    def _filtrar(self) -> None:
        so = self.so_alteradas.isChecked()
        por_rel = {i.rel: i for s in self.situacoes for i in s.todos}
        for i in range(self.lista.topLevelItemCount()):
            pai = self.lista.topLevelItem(i)
            visiveis = 0
            for j in range(pai.childCount()):
                filho = pai.child(j)
                item = por_rel.get(filho.data(COLUNA_NOME, Qt.ItemDataRole.UserRole))
                esconder = so and item is not None and not item.mudou
                filho.setHidden(esconder)
                visiveis += not esconder
            situacao = pai.text(COLUNA_SITUACAO)
            pai.setHidden(so and not visiveis and situacao in (tr("em dia"), tr("nada a gravar")))

    def _contar(self) -> None:
        """O resumo embaixo da lista e o botão Compilar."""
        if not self.situacoes:
            self.botao_compilar.setText(tr("Compilar"))
            return
        contagem: dict[str, int] = {}
        for s in self.situacoes:
            for item in s.alterados:
                contagem[item.estado] = contagem.get(item.estado, 0) + 1
        nomes = [(compilador.NOVA, tr("nova(s)")), (compilador.REVISADA, tr("revisada(s)")),
                 (compilador.MODIFICADA, tr("modificada(s)")), (compilador.CONVERTER, tr("a converter de novo")),
                 (compilador.MOVIDA, tr("mudada(s) de lugar")), (compilador.REMOVIDA, tr("apagada(s) da pasta"))]
        mudancas = ", ".join(f"{contagem[e]} {texto}" for e, texto in nomes if contagem.get(e))
        total = sum(len(s.grupo.pdfs) for s in self.situacoes)
        marcados = self.marcados()
        a_converter = sum(1 for s in self.situacoes for i in s.itens if i.rel in marcados)
        texto = tr("{total} PDF(s) em {n} .md. ").format(total=total, n=len(self.situacoes))
        texto += tr("Desde a última compilação: {mudancas}.").format(mudancas=mudancas) if mudancas else tr("Nada mudou desde a última compilação.")
        texto += tr(" Marcados para converter: {a_converter}.").format(a_converter=a_converter)
        self.detalhe.setText(texto)
        self.botao_compilar.setText(tr("Compilar ({a_converter} PDF{v})").format(a_converter=a_converter, v='s' if a_converter != 1 else '')
                                    if a_converter else tr("Compilar"))

    def _anunciar_verificacao(self) -> None:
        alterados = [(s, i) for s in self.situacoes for i in s.alterados]
        self.registro.appendPlainText(tr("— Verificação de {v} —").format(v=time.strftime('%d/%m/%Y %H:%M')))
        if not alterados:
            self.registro.appendPlainText(tr("Nada mudou desde a última compilação."))
            return
        for s, item in alterados[:200]:
            self.registro.appendPlainText(f"• {mostrar_caminho(item.rel)}: {item.situacao()}")
        if len(alterados) > 200:
            self.registro.appendPlainText(tr("... e mais {v} (use Salvar relatório).").format(v=len(alterados) - 200))

    def _salvar_relatorio(self) -> None:
        if not self.situacoes:
            QMessageBox.information(self, TITULO, tr("Escolha a pasta com as subpastas de PDFs primeiro."))
            return
        pasta = self.destino.text().strip() or self.origem.text().strip()
        sugestao = str(Path(pasta) / tr("Verificação do Compilador {v}.csv").format(v=time.strftime('%Y-%m-%d %H%M')))
        arquivo, _filtro = QFileDialog.getSaveFileName(self, tr("Salvar o relatório da verificação"), sugestao,
                                                       tr("Planilha CSV (*.csv)"))
        if not arquivo:
            return
        try:
            compilador.relatorio(self.situacoes, Path(arquivo))
        except OSError as erro:
            QMessageBox.warning(self, TITULO, tr("Não consegui gravar o relatório (aberto no Excel?):\n{erro}").format(erro=erro))
            return
        self.registro.appendPlainText(tr("Relatório gravado: {arquivo}").format(arquivo=arquivo))

    # ------------------------------------------------------------------- compilar
    def _gravar_escolhas(self) -> None:
        self.config.setValue("compilador/origem", self.origem.text().strip())
        self.config.setValue("compilador/destino", self.destino.text().strip())
        self.config.setValue("compilador/niveis", self.niveis.value())
        self.config.setValue("compilador/separar", self.separar.value())
        self.config.setValue("compilador/por_arquivo", self.por_arquivo)
        self.config.setValue("compilador/geometria", self.saveGeometry())
        self.config.setValue("compilador/so_alteradas", self.so_alteradas.isChecked())
        self.config.setValue("compilador/dividir_palavras", self.dividir_palavras.isChecked())
        self.config.setValue("compilador/limite_palavras", self.limite_palavras.value())
        self.config.setValue("compilador/dividir_mb", self.dividir_mb.isChecked())
        self.config.setValue("compilador/limite_mb", self.limite_mb.value())
        for chave, caixa in (("descrever_imagens", self.descrever), ("ler_escaneadas", self.escaneadas),
                             ("transcrever_formulas", self.formulas), ("titulos_automaticos", self.titulos)):
            if caixa.isEnabled():
                self.config.setValue(f"compilador/{chave}", caixa.isChecked())

    def compilar(self) -> None:
        origem, destino = self.origem.text().strip(), self.destino.text().strip()
        if not origem or not Path(origem).is_dir():
            QMessageBox.warning(self, TITULO, tr("Escolha a pasta com as subpastas de PDFs."))
            return
        if not destino:
            QMessageBox.warning(self, TITULO, tr("Escolha a pasta onde gravar os arquivos .md."))
            return
        try:
            Path(destino).mkdir(parents=True, exist_ok=True)
        except OSError as erro:
            QMessageBox.warning(self, TITULO, tr("Não consegui criar a pasta de destino:\n{erro}").format(erro=erro))
            return
        if Path(origem).resolve() == Path(destino).resolve():
            resposta = QMessageBox.question(
                self, TITULO, tr("A pasta de destino é a mesma das subpastas: os .md vão ficar junto delas. Continuar?"))
            if resposta != QMessageBox.StandardButton.Yes:
                return
        if not self.situacoes:
            self.atualizar_lista()
        if not self.grupos:
            QMessageBox.information(self, TITULO, tr("Nenhum PDF encontrado nessa pasta nem nas subpastas."))
            return
        marcados = self.marcados()
        anotacao = compilador.Anotacao(Path(destino))
        opcoes = self.opcoes()
        a_fazer = [s for s in self.situacoes
                   if compilador.precisa_montar(s, marcados, anotacao, Path(origem), opcoes.limites())]
        if not a_fazer:
            QMessageBox.information(self, TITULO, tr("Nada a compilar: nenhum PDF marcado e os .md estão em dia."))
            self._oferecer_limpeza(Path(destino))
            return
        a_converter = sum(1 for s in a_fazer for i in s.itens if i.rel in marcados)
        self._gravar_escolhas()
        usar_placa = self.config.value("ocr/usar_placa", True, type=bool)
        self.trabalho = TrabalhoCompilar(self.situacoes, marcados, Path(origem), Path(destino), opcoes,
                                         usar_placa, self)
        self.trabalho.grupoComecou.connect(lambda chave: self._situacao(chave, tr("compilando...")))
        self.trabalho.grupoTerminou.connect(self._grupo_terminou)
        self.trabalho.andamento.connect(self._andamento)
        self.trabalho.registro.connect(self.registro.appendPlainText)
        self.trabalho.finished.connect(self._terminou)
        self.andamento.setRange(0, max(1, a_converter))
        self.andamento.setValue(0)
        self.registro.appendPlainText(tr("— {v}: {v2} .md a gravar, {a_converter} PDF(s) a converter —").format(v=time.strftime('%d/%m/%Y %H:%M'), v2=len(a_fazer), a_converter=a_converter))
        self._trancar(True)
        self._inicio = time.monotonic()
        self.trabalho.start()

    def cancelar(self) -> None:
        if self.trabalho is not None:
            self.trabalho.cancelar()
            self.botao_cancelar.setEnabled(False)
            self.detalhe.setText(tr("Cancelando (termina o PDF da vez)..."))

    def _trancar(self, rodando: bool) -> None:
        for widget in (self.origem, self.destino, self.modo, self.niveis, self.separar, self.descrever, self.escaneadas, self.formulas,
                       self.titulos, self.botao_compilar, self.botao_verificar, self.botao_alteradas, self.botao_tudo,
                       self.botao_nada, self.lista, self.dividir_palavras, self.dividir_mb):
            widget.setEnabled(not rodando)
        self.limite_palavras.setEnabled(not rodando and self.dividir_palavras.isChecked())
        self.limite_mb.setEnabled(not rodando and self.dividir_mb.isChecked())
        self.botao_cancelar.setEnabled(rodando)
        if not rodando:
            self._conferir_recursos()  # volta a desligar o que não está disponível

    def _situacao(self, chave: str, texto: str) -> None:
        item = self.itens_grupo.get(chave)
        if item is not None:
            self.lista.blockSignals(True)
            item.setText(COLUNA_SITUACAO, texto)
            self.lista.blockSignals(False)
            self.lista.scrollToItem(item)

    def _grupo_terminou(self, chave: str, resultado) -> None:
        if resultado == "cancelado":
            self._situacao(chave, tr("cancelado"))
        elif resultado is None:
            self._situacao(chave, tr("erro"))
        elif resultado.pulado:
            self._situacao(chave, tr("em dia"))
        elif not resultado.arquivos:
            self._situacao(chave, tr("nada gravado"))
        else:
            texto = "gravado" if len(resultado.arquivos) == 1 else tr("gravado ({v} partes)").format(v=len(resultado.arquivos))
            if resultado.problemas:
                texto += tr(", {v} PDF(s) com problema").format(v=len(resultado.problemas))
            self._situacao(chave, texto)

    def _andamento(self, feitos: int, total: int, texto: str) -> None:
        if feitos >= 0:
            self.andamento.setValue(feitos)
        if texto:
            self.detalhe.setText(texto)

    def _terminou(self) -> None:
        trabalho, self.trabalho = self.trabalho, None
        self._trancar(False)
        if not trabalho.cancelou:
            self.andamento.setValue(self.andamento.maximum())
        minutos = (time.monotonic() - getattr(self, "_inicio", time.monotonic())) / 60
        if trabalho.cancelou:
            resumo = tr("Compilação cancelada. Os .md já prontos ficaram gravados.")
        else:
            partes = [tr("{feitos} .md gravado(s)").format(feitos=trabalho.feitos), tr("{convertidos} PDF(s) convertido(s)").format(convertidos=trabalho.convertidos)]
            if trabalho.com_problemas:
                partes.append(tr("{com_problemas} com aviso (veja acima)").format(com_problemas=trabalho.com_problemas))
            resumo = tr("Pronto: ") + ", ".join(partes) + tr(" em {minutos:.1f} min.").format(minutos=minutos)
        self.registro.appendPlainText(resumo)
        self.detalhe.setText(resumo)
        if trabalho.registro_travado:
            self.registro.appendPlainText(
                tr("⚠ Não consegui escrever no \"{NOME_REGISTRO}\" (aberto no Excel?). As linhas ficaram guardadas e entram na próxima compilação.").format(NOME_REGISTRO=compilador.NOME_REGISTRO))
        self.botao_abrir.setEnabled(Path(self.destino.text().strip()).is_dir())
        if not trabalho.cancelou:
            self._oferecer_limpeza(trabalho.destino)
        trabalho.deleteLater()
        self.atualizar_lista()  # a situação nova de cada PDF

    def _oferecer_limpeza(self, destino: Path) -> None:
        """Os .md de uma compilação anterior que não fazem mais parte desta (ex.: depois de mudar o nível das
        subpastas) iriam junto para o NotebookLM, repetindo o conteúdo: oferece apagar. Só os que o
        Compilador criou (estão na anotação da pasta de destino)."""
        anotacao = compilador.Anotacao(destino)
        sobras = anotacao.sobras(self.grupos, destino)
        if not sobras:
            return
        arquivos = [mostrar_caminho(a) for lista in sobras.values() for a in lista]
        exemplos = "\n".join(f"• {a}" for a in arquivos[:8]) + ("\n• ..." if len(arquivos) > 8 else "")
        resposta = QMessageBox.question(
            self, TITULO,
            tr("Na pasta de destino há {v} arquivo(s) .md de uma compilação anterior que não fazem parte desta (por exemplo, de antes de mudar o nível ou a separação em pastas):\n\n{exemplos}\n\nSe ficarem, o conteúdo deles vai repetido para o NotebookLM. Apagar esses arquivos?").format(v=len(arquivos), exemplos=exemplos))
        if resposta != QMessageBox.StandardButton.Yes:
            self.registro.appendPlainText(tr("Ficaram {v} .md de uma compilação anterior na pasta de destino.").format(v=len(arquivos)))
            return
        historico = compilador.Registro(destino, anotacao)
        apagados, falhas = compilador.apagar_sobras(destino, sobras, anotacao, historico)
        historico.gravar()
        anotacao.gravar()
        for arquivo in falhas:
            self.registro.appendPlainText(tr("   ⚠ Não consegui apagar {v} (aberto em outro programa?).").format(v=mostrar_caminho(arquivo)))
        self.registro.appendPlainText(tr("{apagados} .md de uma compilação anterior apagado(s).").format(apagados=apagados))

    def closeEvent(self, evento) -> None:
        if self.trabalho is not None:
            resposta = QMessageBox.question(self, TITULO, tr("A compilação está em andamento. Cancelar e fechar?"))
            if resposta != QMessageBox.StandardButton.Yes:
                evento.ignore()
                return
            self.trabalho.cancelar()
            self.trabalho.wait(60000)
        self._gravar_escolhas()
        evento.accept()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    registro.configurar()
    log.info("Iniciando o compilador %s (Python %s)", __version__, sys.version.split()[0])
    from leitor import app as app_principal

    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{IDENTIFICADOR}.Compilador")
        except Exception:  # noqa: BLE001
            pass
    app_principal._preparar_qt()
    app = QApplication(argv)
    app.setApplicationName(TITULO)
    app.setOrganizationName(IDENTIFICADOR)
    from leitor import idioma

    idioma.instalar_traducao_do_qt(app, idioma.atual())  # botões padrão do Qt (Sim/Não...) em português
    from leitor.icone import icone

    app.setWindowIcon(icone())
    janela = JanelaCompilador()
    janela.show()
    if "--diagnostico" in argv:
        print("COMPILADOR ABERTO OK", flush=True)
        QTimer.singleShot(2500, app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
