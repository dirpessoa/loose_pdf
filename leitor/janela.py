"""Janela principal: menus, barra de ferramentas, busca e ligação entre as partes."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from contextlib import contextmanager
from pathlib import Path

import pymupdf
from PySide6.QtCore import QByteArray, QEvent, QSettings, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDockWidget,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from leitor import IDENTIFICADOR, NOME
from leitor import idioma
from leitor.aba import Aba
from leitor.dialogos import FILTRO_PDF, DialogoSeparar, DialogoUnir, pedir_senha, pedir_texto_nota
from leitor.documento import Documento, ErroDocumento, SenhaNecessaria
from leitor.icone import icone
from leitor.intervalos import descrever
from leitor.ocr import servico as servico_ocr
from leitor.ocr.cache import CacheOCR
from leitor.painel_busca import PainelBusca
from leitor.painel_diferencas import PainelDiferencas
from leitor.painel_ocr import DialogoConverterIA, DialogoPesquisavel, PainelOCR, TrabalhoIA, TrabalhoOCR
from leitor.visualizador import Ferramenta, Visualizador
from leitor.voz import BarraLeitura, MotorVoz
from leitor.registro import ARQUIVO_LOG
from leitor.idioma import tr  # noqa: E402

log = logging.getLogger(__name__)

VERSAO_ESTADO = 3  # muda quando entram painéis novos (a arrumação salva antes deles é ajustada)
MAX_POSICOES = 300  # arquivos de que o programa lembra a página em que você parou
SEM_SENHA = object()  # para salvar_como(): salvar sem senha

MAX_RECENTES = 8
ZOOMS = [tr("Ajustar à largura"), "50%", "75%", "100%", "125%", "150%", "200%", "300%"]


@contextmanager
def cursor_espera():
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def _tamanho(quantos: int) -> str:
    """Tamanho de arquivo para pessoas: 17,4 MB."""
    for unidade, base in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if quantos >= base:
            return f"{idioma.decimal(f'{quantos / base:.1f}')} {unidade}"
    return tr("{quantos} bytes").format(quantos=quantos)


def _chave_posicao(caminho: str | Path) -> str:
    """Chave da posição salva de um arquivo: um resumo do caminho (o caminho em si não fica gravado)."""
    texto = os.path.normcase(os.path.abspath(str(caminho)))
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:24]


def _lista_de_paginas(indices: list[int]) -> str:
    """[0] -> "página 1"; [0, 1, 4] -> "páginas 1, 2 e 5"."""
    numeros = [str(i + 1) for i in indices]
    if len(numeros) == 1:
        return tr("página {v}").format(v=numeros[0])
    return tr("páginas {v} e {v2}").format(v=', '.join(numeros[:-1]), v2=numeros[-1])


class BarraBusca(QWidget):
    """Faixa de busca que aparece com Ctrl+F."""

    proximo = Signal(str)
    anterior = Signal(str)
    fechada = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.campo = QLineEdit(placeholderText=tr("Buscar no documento (Enter = próximo, Shift+Enter = anterior)"))
        self.campo.setClearButtonEnabled(True)
        self.resultado = QLabel()
        botao_anterior = QPushButton(tr("Anterior"))
        botao_proximo = QPushButton(tr("Próximo"))
        botao_fechar = QToolButton(text="✕", toolTip=tr("Fechar a busca (Esc)"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(QLabel(tr("Buscar:")))
        layout.addWidget(self.campo, 1)
        layout.addWidget(botao_anterior)
        layout.addWidget(botao_proximo)
        layout.addWidget(self.resultado)
        layout.addWidget(botao_fechar)
        self.campo.returnPressed.connect(self._enter)
        botao_proximo.clicked.connect(lambda: self.proximo.emit(self.campo.text()))
        botao_anterior.clicked.connect(lambda: self.anterior.emit(self.campo.text()))
        botao_fechar.clicked.connect(self.fechar)
        # Esc é tratado pela janela (um atalho só, para não haver conflito).

    def _enter(self) -> None:
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.anterior.emit(self.campo.text())
        else:
            self.proximo.emit(self.campo.text())

    def abrir(self) -> None:
        self.show()
        self.campo.setFocus()
        self.campo.selectAll()

    def fechar(self) -> None:
        self.hide()
        self.fechada.emit()


class BarraAviso(QWidget):
    """Faixa amarela acima das páginas: o PDF traz algo arriscado (programas, anexos...)."""

    def __init__(self, janela: "Janela") -> None:
        super().__init__()
        self.setObjectName("barraAviso")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("#barraAviso { background: #fff4ce; border-bottom: 1px solid #e0c97b; }"
                           "#barraAviso QLabel { color: #3d3000; }")
        self.texto = QLabel()
        self.texto.setWordWrap(True)
        self.texto.setTextFormat(Qt.TextFormat.PlainText)
        detalhes = QPushButton(tr("Detalhes"))
        detalhes.clicked.connect(janela.mostrar_analise)
        limpar = QPushButton(tr("Limpar antes de enviar..."))
        limpar.clicked.connect(janela.limpar_antes_de_enviar)
        fechar = QToolButton(text="✕", autoRaise=True)
        fechar.setToolTip(tr("Fechar o aviso"))
        fechar.clicked.connect(janela._fechar_aviso)
        linha = QHBoxLayout(self)
        linha.setContentsMargins(10, 6, 6, 6)
        linha.addWidget(self.texto, 1)
        linha.addWidget(detalhes)
        linha.addWidget(limpar)
        linha.addWidget(fechar)
        self.hide()

    def mostrar(self, analise) -> None:
        self.texto.setText(
            tr("⚠ Este PDF traz: ") + "; ".join(analise.descricoes()) + tr(".\nO {NOME} não executa nem abre nada disso. Cuidado ao abrir este arquivo em outros programas.").format(NOME=NOME)
        )
        self.show()


class TrabalhoAnalise(QThread):
    """Procura o que o PDF traz de arriscado sem travar a tela (abre o arquivo de novo, só para ler)."""

    pronto = Signal(object, object)  # ficha do documento, análise

    def __init__(self, caminho: Path, senha: str | None, ficha: object) -> None:
        super().__init__()
        self.caminho, self.senha, self.ficha = caminho, senha, ficha

    def run(self) -> None:
        from leitor import seguranca

        try:
            doc = pymupdf.open(self.caminho)
            if doc.needs_pass and not doc.authenticate(self.senha or ""):
                return
            analise = seguranca.analisar(doc)
            doc.close()
        except Exception:  # noqa: BLE001 - sem análise, sem aviso (o arquivo já abriu normalmente)
            log.exception("Falha ao analisar o PDF")
            return
        self.pronto.emit(self.ficha, analise)


class TelaInicial(QWidget):
    """Aparece quando nenhum documento está aberto."""

    def __init__(self, janela: "Janela") -> None:
        super().__init__()
        titulo = QLabel(NOME)
        titulo.setStyleSheet("font-size: 26px; font-weight: 600;")
        dica = QLabel(tr("Abra um PDF ou arraste um arquivo para esta janela."))
        dica.setStyleSheet("color: #555; font-size: 14px;")
        # Boas-vindas: só na primeira vez que o programa abre (depois a tela fica só com o essencial).
        texto_boas_vindas = QLabel(tr("Bem-vindo! O {NOME} lê, anota, preenche e organiza PDFs sem internet: nenhum "
                                     "arquivo sai do seu computador.\nSe é a primeira vez, comece pelo guia rápido "
                                     "(também em Ajuda > Guia rápido, ou F1).").format(NOME=NOME))
        texto_boas_vindas.setWordWrap(True)
        texto_boas_vindas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        texto_boas_vindas.setStyleSheet("color: #444; font-size: 13px; background: transparent; border: none;")
        # a moldura fica num quadro à parte: com o espaço interno no layout, a altura acompanha as linhas
        self.boas_vindas = QFrame()
        self.boas_vindas.setObjectName("boasVindas")
        self.boas_vindas.setStyleSheet("QFrame#boasVindas { background: #FFF4E8; border: 1px solid #F5C08A;"
                                       " border-radius: 6px; }")
        self.boas_vindas.setFixedWidth(540)
        dentro = QVBoxLayout(self.boas_vindas)
        dentro.setContentsMargins(12, 10, 12, 10)
        dentro.addWidget(texto_boas_vindas)
        primeira_vez = not bool(janela.config.value("geral/boas_vindas_vistas", False, type=bool))
        self.boas_vindas.setVisible(primeira_vez)
        if primeira_vez:
            janela.config.setValue("geral/boas_vindas_vistas", True)
        botao_abrir = QPushButton(tr("Abrir PDF..."))
        botao_unir = QPushButton(tr("Unir PDFs..."))
        botao_guia = QPushButton(tr("Guia rápido"))
        for b in (botao_abrir, botao_unir, botao_guia):
            b.setMinimumHeight(34)
            b.setMinimumWidth(150)
        botao_abrir.clicked.connect(lambda: janela.abrir())
        botao_unir.clicked.connect(janela.unir)
        botao_guia.clicked.connect(janela._mostrar_guia)
        self.recentes = QListWidget()
        self.recentes.setMaximumWidth(520)
        self.recentes.setMaximumHeight(200)
        self.recentes.itemClicked.connect(lambda item: janela.abrir(item.data(Qt.ItemDataRole.UserRole)))
        self.rotulo_recentes = QLabel(tr("Abertos recentemente:"))

        botoes = QHBoxLayout()
        botoes.addStretch()
        botoes.addWidget(botao_abrir)
        botoes.addWidget(botao_unir)
        botoes.addWidget(botao_guia)
        botoes.addStretch()
        coluna = QVBoxLayout(self)
        coluna.addStretch(2)
        for w in (titulo, dica):
            coluna.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        coluna.addSpacing(12)
        coluna.addWidget(self.boas_vindas, 0, Qt.AlignmentFlag.AlignHCenter)
        coluna.addSpacing(16)
        coluna.addLayout(botoes)
        coluna.addSpacing(24)
        coluna.addWidget(self.rotulo_recentes, 0, Qt.AlignmentFlag.AlignHCenter)
        coluna.addWidget(self.recentes, 0, Qt.AlignmentFlag.AlignHCenter)
        coluna.addStretch(3)

    def mostrar_recentes(self, caminhos: list[str]) -> None:
        self.recentes.clear()
        for c in caminhos:
            self.recentes.addItem(f"{Path(c).name}   —   {Path(c).parent}")
            self.recentes.item(self.recentes.count() - 1).setData(Qt.ItemDataRole.UserRole, c)
        visivel = bool(caminhos)
        self.recentes.setVisible(visivel)
        self.rotulo_recentes.setVisible(visivel)


class Janela(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowIcon(icone())
        self.config = QSettings(IDENTIFICADOR, IDENTIFICADOR)
        self._busca_termo = ""
        self._busca_resultados: list = []
        self._busca_atual: int | None = None
        self._analises: set = set()  # análises de segurança rodando (guardadas aqui até terminarem)

        # abas: cada documento aberto tem o seu visualizador, miniaturas, marcadores e anotações
        self.barra_abas = QTabBar()
        self.barra_abas.setDocumentMode(True)
        self.barra_abas.setTabsClosable(True)
        self.barra_abas.setMovable(True)
        self.barra_abas.setExpanding(False)
        self.barra_abas.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.barra_abas.setUsesScrollButtons(True)
        self.barra_abas.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.barra_abas.hide()
        self.pilha_visualizadores = QStackedWidget()
        self.pilha_miniaturas = QStackedWidget()
        self.pilha_marcadores = QStackedWidget()
        self.pilha_anotacoes = QStackedWidget()
        self._aba_atual: Aba | None = None
        primeira = self._nova_aba()
        self._aba_atual = primeira
        self.barra_busca = BarraBusca()
        self.barra_busca.hide()
        self.barra_leitura = BarraLeitura()
        self.motor_voz = MotorVoz(self)
        self._leitura = None  # frases sendo lidas em voz alta (leitor.leitura.Leitura)
        self._leitura_aba: Aba | None = None
        self._leitura_xrefs: list[int] = []
        self._vozes: list[tuple[str, str]] = []
        self.tela_inicial = TelaInicial(self)

        # painel lateral, como no Foxit: miniaturas das páginas, marcadores e anotações, em abas
        self.lateral = QTabWidget()
        self.lateral.setDocumentMode(True)
        self.lateral.addTab(self.pilha_miniaturas, tr("Páginas"))
        self.lateral.addTab(self.pilha_marcadores, tr("Marcadores"))
        self.lateral.addTab(self.pilha_anotacoes, tr("Anotações"))
        self._larguras_lateral = {0: primeira.miniaturas.minimumWidth() + 16, 1: 300, 2: 300}
        self._aba_lateral = 0
        self.divisor = QSplitter(Qt.Orientation.Horizontal)
        self.divisor.addWidget(self.lateral)
        self.divisor.addWidget(self.pilha_visualizadores)
        self.divisor.setStretchFactor(1, 1)
        self.divisor.setCollapsible(1, False)
        area_documento = QWidget()
        coluna = QVBoxLayout(area_documento)
        coluna.setContentsMargins(0, 0, 0, 0)
        coluna.setSpacing(0)
        self.barra_aviso = BarraAviso(self)
        coluna.addWidget(self.barra_abas)
        coluna.addWidget(self.barra_aviso)
        coluna.addWidget(self.barra_busca)
        coluna.addWidget(self.barra_leitura)
        coluna.addWidget(self.divisor, 1)
        self.pilha = QStackedWidget()
        self.pilha.addWidget(self.tela_inicial)
        self.pilha.addWidget(area_documento)
        self.setCentralWidget(self.pilha)

        # OCR: painel lateral e leitura em segundo plano
        self.painel_ocr = PainelOCR(self.documento, self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.painel_ocr)
        self.painel_ocr.hide()
        self._trabalho: TrabalhoOCR | TrabalhoIA | None = None
        self._trabalho_aba: Aba | None = None  # a aba do documento que o OCR está lendo
        self._trabalho_tipo = ""
        self._trabalho_xrefs: dict[int, int] = {}
        self._trabalho_resultados: dict[int, object] = {}

        # Busca inteligente: painel lateral, junto (em abas) com o do OCR
        self.painel_busca = PainelBusca(self.documento, self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.painel_busca)
        self.tabifyDockWidget(self.painel_ocr, self.painel_busca)
        self.painel_busca.hide()

        # Comparar versões: painel das diferenças, também junto (em abas) com os outros
        self.painel_diferencas = PainelDiferencas(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.painel_diferencas)
        self.tabifyDockWidget(self.painel_busca, self.painel_diferencas)
        self.painel_diferencas.hide()
        self._comparacao_trabalho = None
        self._comparacao_pedido: tuple = ()
        self._timer_comparacao = QTimer(self, singleShot=True, interval=700)
        self._timer_comparacao.timeout.connect(self._atualizar_comparacao)

        self._criar_acoes()
        self._criar_menus()
        self._criar_barra()
        self._conectar()
        self._ligar_aba(primeira)
        self._mudar_para(primeira)
        self.setAcceptDrops(True)
        self.resize(1200, 850)
        geometria = self.config.value("janela/geometria")
        if isinstance(geometria, QByteArray):
            self.restoreGeometry(geometria)
        estado = self.config.value("janela/estado")
        if isinstance(estado, QByteArray):
            self.restoreState(estado)
            if self.config.value("janela/versao_estado", 0, type=int) < VERSAO_ESTADO:
                # arrumação salva antes de existirem os painéis novos: põe os painéis da direita em abas
                self.tabifyDockWidget(self.painel_ocr, self.painel_busca)
                self.tabifyDockWidget(self.painel_busca, self.painel_diferencas)
                self.painel_busca.hide()
                self.painel_diferencas.hide()
        divisor = self.config.value("janela/divisor")
        if isinstance(divisor, QByteArray):
            self.divisor.restoreState(divisor)
        else:  # primeira vez: miniaturas estreitas, o resto para as páginas
            self.divisor.setSizes([self._larguras_lateral[0], 1000])
        self._atualizar_recentes()
        self.atualizar_interface()

    # ============================================================ abas
    @property
    def aba(self) -> Aba:
        """A aba que está na tela."""
        return self._aba_atual

    @property
    def documento(self) -> Documento:
        return self._aba_atual.documento

    @property
    def visualizador(self) -> Visualizador:
        return self._aba_atual.visualizador

    @property
    def miniaturas(self):
        return self._aba_atual.miniaturas

    @property
    def painel_marcadores(self):
        return self._aba_atual.painel_marcadores

    @property
    def painel_anotacoes(self):
        return self._aba_atual.painel_anotacoes

    def abas(self) -> list[Aba]:
        """As abas, na ordem em que aparecem."""
        return [self.barra_abas.tabData(i) for i in range(self.barra_abas.count())]

    def _nova_aba(self) -> Aba:
        """Cria a aba e põe as partes dela na tela (ainda sem ligar os sinais)."""
        aba = Aba()
        self.pilha_visualizadores.addWidget(aba.visualizador)
        self.pilha_miniaturas.addWidget(aba.miniaturas)
        self.pilha_marcadores.addWidget(aba.painel_marcadores)
        self.pilha_anotacoes.addWidget(aba.painel_anotacoes)
        self.barra_abas.blockSignals(True)
        indice = self.barra_abas.addTab(aba.titulo())
        self.barra_abas.setTabData(indice, aba)
        self.barra_abas.blockSignals(False)
        return aba

    def _criar_aba(self) -> Aba:
        aba = self._nova_aba()
        self._ligar_aba(aba)
        return aba

    def _ligar_aba(self, aba: Aba) -> None:
        """Liga os sinais das partes da aba à janela e aplica as preferências (modo noturno, marcação)."""
        from leitor.documento import ESTILOS_MARCACAO

        v, m = aba.visualizador, aba.miniaturas

        def atual() -> bool:
            return aba is self._aba_atual

        v.paginaAtualMudou.connect(lambda indice: atual() and self._ao_mudar_pagina(indice))
        v.zoomMudou.connect(lambda zoom: atual() and self._ao_mudar_zoom(zoom))
        v.pedirDestaque.connect(self._destacar)
        v.pedirNota.connect(self._nova_nota)
        v.pedirCaixaTexto.connect(self._nova_caixa_texto)
        v.pedirTarja.connect(self._tarjar)
        v.pedirEditarNota.connect(self._editar_nota)
        v.pedirCampo.connect(lambda indice, xref, valor: self._preencher_campo(aba, indice, xref, valor))
        v.definir_mostrar_campos(self.a_campos.isChecked())
        v.pedirExcluirAnotacao.connect(self._excluir_anotacao)
        v.pedirCopiar.connect(self._copiar)
        v.selecaoMudou.connect(lambda tem: atual() and self.a_copiar.setEnabled(tem))
        v.pedirLerArea.connect(self.ocr_ler_area)
        v.pedirLerFormula.connect(self.ocr_ler_formula)
        from leitor.ocr import ia as _ia_modelo

        v.ler_formulas = bool(_ia_modelo.ARQUIVOS)
        v.pedirLerPagina.connect(lambda indice: self.ocr_ler_paginas([indice]))
        v.pedirMarcador.connect(self._marcador_da_pagina)
        v.pedirExcluirSumario.connect(self.excluir_sumario)
        v.linkExterno.connect(self._link_externo)
        v.historicoMudou.connect(lambda tem: atual() and self._ao_mudar_historico(tem))
        v.pedirLerEmVozAlta.connect(lambda indice, y, linhas: self.ler_em_voz_alta(indice, y, linhas))
        v.addAction(self.a_copiar)
        v.definir_noturno(self.a_noturno.isChecked())
        v.nome_marcacao = ESTILOS_MARCACAO[self._estilo_marcacao]
        m.paginaEscolhida.connect(lambda indice: v.ir_para_pagina(indice))
        m.pedirReordenar.connect(self._reordenar)
        m.pedirGirar.connect(lambda paginas, graus: self.girar(graus, paginas))
        m.pedirExcluir.connect(lambda paginas: self.excluir(paginas))
        m.pedirExtrair.connect(lambda paginas: self.extrair(paginas))
        m.pedirMover.connect(self._mover)
        m.pedirInserir.connect(lambda posicao: self.inserir(posicao))
        pm = aba.painel_marcadores
        pm.posicao_atual = v.posicao_no_topo
        pm.titulo_sugerido = self._titulo_sugerido
        pm.irPara.connect(lambda pagina, ponto: v.ir_para_destino(pagina, ponto))
        pm.pedirAlteracao.connect(self._alterar_marcadores)
        pm.pedirGerar.connect(self.gerar_indice)
        pm.pedirSumario.connect(self.inserir_sumario)
        pm.pedirExcluirSumario.connect(self.excluir_sumario)
        pm.aviso.connect(lambda texto: self._status(texto, 6000))
        pa = aba.painel_anotacoes
        pa.irPara.connect(self._ir_para_anotacao)
        pa.pedirEditar.connect(self._editar_nota)
        pa.pedirExcluir.connect(self._excluir_anotacao)
        pa.aviso.connect(lambda texto: self._status(texto, 8000))

    def _ferramenta_escolhida(self) -> Ferramenta:
        for acao, ferramenta in self._ferramentas:
            if acao.isChecked():
                return ferramenta
        return Ferramenta.SELECIONAR

    def _mudar_para(self, aba: Aba) -> None:
        """Mostra a aba: as partes dela vão para a tela e os painéis da direita passam a mostrá-la."""
        anterior = self._aba_atual
        if anterior is not None and anterior in self.abas():
            anterior.visualizador.terminar_edicao()
        indice = self.abas().index(aba)
        if self.barra_abas.currentIndex() != indice:
            self.barra_abas.blockSignals(True)
            self.barra_abas.setCurrentIndex(indice)
            self.barra_abas.blockSignals(False)
        if anterior is not aba and anterior is not None and anterior in self.abas():
            anterior.visualizador.definir_busca([], None)  # os destaques da busca ficam só na aba em que ela foi feita
            anterior.visualizador.limpar_selecao()
        self._aba_atual = aba
        self.pilha_visualizadores.setCurrentWidget(aba.visualizador)
        self.pilha_miniaturas.setCurrentWidget(aba.miniaturas)
        self.pilha_marcadores.setCurrentWidget(aba.painel_marcadores)
        self.pilha_anotacoes.setCurrentWidget(aba.painel_anotacoes)
        aba.visualizador.definir_ferramenta(self._ferramenta_escolhida())
        self.painel_ocr.trocar(aba.documento, aba.ocr_paginas, aba.ocr_areas, aba.ocr_ia)
        self.painel_busca.trocar_documento(aba.documento)
        if aba.mostrar_aviso and aba.analise is not None:
            self.barra_aviso.mostrar(aba.analise)
        else:
            self.barra_aviso.hide()
        indice_pilha = 1 if aba.documento.aberto else 0
        if self.pilha.currentIndex() != indice_pilha:
            self.pilha.setCurrentIndex(indice_pilha)
        if self._busca_termo:
            self._refazer_busca()
        self._ao_trocar_de_aba()
        self.atualizar_interface()
        self._ao_mudar_zoom(aba.visualizador.zoom_efetivo())
        if aba.documento.aberto and self.painel_ocr.isVisible():
            self.painel_ocr.mostrar(aba.visualizador.pagina_atual)

    def _ao_trocar_de_aba(self) -> None:
        """O que acompanha a aba da tela: o painel de diferenças (e a leitura em voz alta)."""
        aba = self.aba
        if self._leitura is not None and self._leitura_aba is not aba:
            self.parar_leitura()
        self.painel_diferencas.mostrar(aba.comparacao, aba.documento.nome)
        if self._comparacao_trabalho is not None and self._comparacao_pedido[0] is aba:
            self.painel_diferencas.iniciar_progresso("Comparando...")
        else:
            self.painel_diferencas.terminar_progresso()
        if aba.comparacao is not None and aba.comparacao.versao != aba.documento.versao_paginas:
            self._timer_comparacao.start()

    def _ao_clicar_aba(self, indice: int) -> None:
        aba = self.barra_abas.tabData(indice) if indice >= 0 else None
        if aba is not None and aba is not self._aba_atual:
            self._mudar_para(aba)
            aba.visualizador.setFocus()

    def _remover_aba(self, aba: Aba) -> None:
        for pilha, w in zip((self.pilha_visualizadores, self.pilha_miniaturas, self.pilha_marcadores,
                             self.pilha_anotacoes), aba.widgets):
            pilha.removeWidget(w)
        self.barra_abas.blockSignals(True)
        self.barra_abas.removeTab(self.abas().index(aba))
        self.barra_abas.blockSignals(False)
        aba.descartar()

    def _aba_do_arquivo(self, caminho: Path) -> Aba | None:
        return next((a for a in self.abas() if a.mesmo_arquivo(caminho)), None)

    def _aba_para_abrir(self) -> Aba:
        """A aba vazia (se a atual não tem documento) ou uma aba nova."""
        if not self.documento.aberto:
            return self._aba_atual
        return self._criar_aba()

    def _desistir_da_aba(self, aba: Aba, anterior: Aba) -> None:
        """A abertura falhou: tira a aba nova (se foi criada) e volta para a anterior."""
        if aba is not anterior:
            self._remover_aba(aba)
            self._mudar_para(anterior)

    def _atualizar_titulo_aba(self, aba: Aba) -> None:
        if aba not in self.abas():
            return
        indice = self.abas().index(aba)
        self.barra_abas.setTabText(indice, aba.titulo())
        self.barra_abas.setTabToolTip(indice, aba.dica())

    def proxima_aba(self, passo: int = 1) -> None:
        n = self.barra_abas.count()
        if n > 1 and self.documento.aberto:
            self._ao_clicar_aba((self.barra_abas.currentIndex() + passo) % n)

    def _fechar_aba_pelo_indice(self, indice: int) -> None:
        aba = self.barra_abas.tabData(indice)
        if aba is not None:
            self._fechar_aba(aba)

    def _menu_da_aba(self, ponto) -> None:
        indice = self.barra_abas.tabAt(ponto)
        if indice < 0:
            return
        aba = self.barra_abas.tabData(indice)
        menu = QMenu(self)
        menu.addAction(tr("Fechar esta aba"), lambda: self._fechar_aba(aba))
        outras = menu.addAction(tr("Fechar as outras abas"), lambda: self._fechar_outras(aba))
        outras.setEnabled(self.barra_abas.count() > 1)
        if aba is not self.aba and aba.documento.aberto and self.documento.aberto:
            menu.addSeparator()
            menu.addAction(tr("Comparar “{nome}” com este documento").format(nome=self.documento.nome),
                           lambda: self.comparar_versoes(aba))
        if aba.documento.caminho is not None:
            menu.addSeparator()
            menu.addAction(tr("Copiar o caminho do arquivo"), lambda: self._copiar(str(aba.documento.caminho)))
        menu.exec(self.barra_abas.mapToGlobal(ponto))

    def _fechar_outras(self, manter: Aba) -> None:
        for aba in [a for a in self.abas() if a is not manter]:
            if not self._fechar_aba(aba):
                return
        self._mudar_para(manter)

    def eventFilter(self, objeto, evento) -> bool:
        # clique com o botão do meio numa aba fecha a aba (como nos navegadores)
        if (objeto is self.barra_abas and evento.type() == QEvent.Type.MouseButtonRelease
                and evento.button() == Qt.MouseButton.MiddleButton):
            indice = self.barra_abas.tabAt(evento.position().toPoint())
            if indice >= 0:
                self._fechar_aba_pelo_indice(indice)
                return True
        return super().eventFilter(objeto, evento)

    # ============================================================ ações
    def _acao(self, texto, funcao=None, atalho=None, dica=None, marcavel=False) -> QAction:
        acao = QAction(texto, self)
        if atalho:
            if isinstance(atalho, (list, tuple)):
                acao.setShortcuts([QKeySequence(a) for a in atalho])
            else:
                acao.setShortcut(QKeySequence(atalho))
        if dica:
            acao.setToolTip(dica)
            acao.setStatusTip(dica)
        acao.setCheckable(marcavel)
        # um campo de formulário sendo digitado vale antes de qualquer comando (salvar, imprimir...)
        acao.triggered.connect(self._terminar_edicao_campo)
        if funcao:
            acao.triggered.connect(funcao)
        return acao

    def _terminar_edicao_campo(self, *_args) -> None:
        aba = getattr(self, "_aba_atual", None)
        if aba is not None and aba in self.abas():
            aba.visualizador.terminar_edicao()

    def _criar_acoes(self) -> None:
        K = QKeySequence.StandardKey
        self.a_abrir = self._acao(tr("&Abrir..."), lambda: self.abrir(), K.Open, tr("Abrir um PDF (Ctrl+O)"))
        self.a_unir = self._acao(tr("&Unir PDFs..."), self.unir, None, tr("Juntar vários PDFs num documento novo"))
        self.a_salvar = self._acao(tr("&Salvar"), self.salvar, K.Save, tr("Salvar (Ctrl+S)"))
        self.a_salvar_como = self._acao(tr("Salvar &como..."), lambda: self.salvar_como(), tr("Ctrl+Shift+S"))
        self.a_imprimir = self._acao(tr("&Imprimir..."), self.imprimir, K.Print, tr("Imprimir (Ctrl+P)"))
        self.a_visualizar_impressao = self._acao(
            tr("&Visualizar impressão..."), self.visualizar_impressao, tr("Ctrl+Shift+P"),
            tr("Ver como as páginas vão sair no papel antes de imprimir (Ctrl+Shift+P)"),
        )
        self.a_diminuir = self._acao(
            tr("&Diminuir o tamanho..."), self.diminuir_tamanho, None,
            tr("Salvar uma cópia menor (imagens recomprimidas, fontes reduzidas)"),
        )
        self.a_exportar_imagens = self._acao(
            tr("Páginas como &imagem (PNG ou JPG)..."), self.exportar_imagens, None, tr("Cada página vira uma imagem"),
        )
        self.a_comparar = self._acao(
            tr("Co&mparar com outra versão..."), lambda: self.comparar_versoes(), None,
            tr("Ver o que mudou no texto entre este documento e outra versão dele"),
        )
        self.a_diferencas_painel = self.painel_diferencas.toggleViewAction()
        self.a_diferencas_painel.setText(tr("Painel de &diferenças (comparação)"))
        self.a_exportar_texto = self._acao(
            tr("&Texto (Markdown)..."), self.exportar_texto, None,
            tr("O texto do documento num arquivo Markdown, com os marcadores como títulos e as imagens descritas pelo OCR inteligente"),
        )
        self.a_tarjar_iguais = self._acao(
            tr("Tarjar tudo que for &igual..."), self.tarjar_iguais, None,
            tr("Marcar tarjas em todo lugar onde aparece um texto ou um tipo de dado (CPF, e-mail...)"),
        )
        self.a_aplicar_tarjas = self._acao(
            tr("&Aplicar as tarjas..."), self.aplicar_tarjas, None,
            tr("Apagar de verdade o que está debaixo das tarjas marcadas"),
        )
        self.a_salvar_senha = self._acao(
            tr("Salvar com &senha..."), self.salvar_com_senha, None, tr("Salvar o PDF protegido por senha (AES-256)"),
        )
        self.a_tirar_senha = self._acao(
            tr("Tirar a s&enha..."), self.tirar_senha, None, tr("Salvar uma cópia do PDF sem a senha"),
        )
        self.a_limpar = self._acao(
            tr("&Limpar antes de enviar..."), self.limpar_antes_de_enviar, None,
            tr("Salvar uma cópia sem informações escondidas, programas, anexos e (se quiser) sem anotações"),
        )
        self.a_analise = self._acao(
            tr("&O que este PDF traz..."), self.mostrar_analise, None,
            tr("Ver se o arquivo traz programas embutidos, anexos, ações automáticas e outros riscos"),
        )
        self.a_fechar = self._acao(tr("&Fechar documento"), self.fechar_documento, tr("Ctrl+W"))
        self.a_sair = self._acao(tr("Sai&r"), self.close, tr("Ctrl+Q"))
        self.a_desfazer = self._acao(tr("&Desfazer"), self.desfazer, K.Undo, tr("Desfazer (Ctrl+Z)"))
        self.a_refazer = self._acao(tr("&Refazer"), self.refazer, [tr("Ctrl+Y"), tr("Ctrl+Shift+Z")], tr("Refazer (Ctrl+Y)"))
        self.a_copiar = self._acao(tr("&Copiar texto selecionado"), lambda: self.visualizador.copiar_selecao(), K.Copy)
        self.a_copiar.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.a_buscar = self._acao(tr("&Buscar..."), self.barra_busca.abrir, K.Find, tr("Buscar no texto (Ctrl+F)"))
        self.a_busca_inteligente = self._acao(
            tr("Busca &inteligente..."), self.abrir_busca_inteligente, tr("Ctrl+Shift+F"),
            tr("Acha também variações, sinônimos e trechos sobre o mesmo assunto (Ctrl+Shift+F)"),
        )
        self.a_busca_inteligente.setIconText(tr("Busca inteligente"))
        self.a_busca_memoria = self._acao(tr("Apagar a memória da &busca..."), self.busca_limpar_memoria)
        self.a_busca_painel = self.painel_busca.toggleViewAction()
        self.a_busca_painel.setText(tr("Painel de &busca inteligente"))
        self.a_girar_esq = self._acao(tr("Girar à &esquerda"), lambda: self.girar(-90), tr("Ctrl+Shift+L"),
                                      tr("Girar as páginas escolhidas para a esquerda"))
        self.a_girar_dir = self._acao(tr("Girar à &direita"), lambda: self.girar(90), tr("Ctrl+Shift+R"),
                                      tr("Girar as páginas escolhidas para a direita"))
        self.a_excluir = self._acao(tr("E&xcluir páginas"), lambda: self.excluir(), None,
                                    tr("Excluir as páginas escolhidas (tecla Delete nas miniaturas)"))
        self.a_extrair = self._acao(tr("E&xtrair páginas para um PDF novo..."), lambda: self.extrair())
        self.a_inserir = self._acao(tr("&Inserir outro PDF depois da página atual..."), lambda: self.inserir())
        self.a_inserir_fim = self._acao(tr("Inserir outro PDF no &fim..."),
                                        lambda: self.inserir(self.documento.num_paginas))
        self.a_separar = self._acao(tr("&Separar em vários PDFs..."), self.separar)
        self.a_mais = self._acao(tr("&Aumentar zoom"), lambda: self.visualizador.aumentar_zoom(), [K.ZoomIn, tr("Ctrl+=")])
        self.a_menos = self._acao(tr("&Diminuir zoom"), lambda: self.visualizador.diminuir_zoom(), K.ZoomOut)
        self.a_largura = self._acao(tr("Ajustar à &largura"),
                                    lambda: self.visualizador.definir_zoom(1, ajustar_a_largura=True), tr("Ctrl+0"))
        self.a_real = self._acao(tr("&Tamanho real (100%)"), lambda: self.visualizador.definir_zoom(1.0), tr("Ctrl+1"))
        self.a_miniaturas = self._acao(tr("Painel &lateral (miniaturas e marcadores)"), self._alternar_miniaturas,
                                       "F4", marcavel=True)
        self.a_miniaturas.setChecked(self.config.value("janela/miniaturas", True, type=bool))
        self.lateral.setVisible(self.a_miniaturas.isChecked())
        self.a_marcadores = self._acao(tr("&Marcadores"), self.mostrar_marcadores, "F5",
                                       tr("Mostrar os marcadores (o índice do documento)"))
        self.a_novo_marcador = self._acao(
            tr("&Novo marcador..."), self.novo_marcador, tr("Ctrl+B"),
            tr("Marcar o ponto que está no alto da tela (o nome sugerido é o texto escolhido ou a linha do topo)"),
        )
        self.a_gerar_indice = self._acao(
            tr("&Gerar índice automaticamente..."), self.gerar_indice,
            dica=tr("Criar os marcadores a partir do sumário ou dos títulos do documento"),
        )
        self.a_inserir_sumario = self._acao(
            tr("Inserir página de &sumário..."), self.inserir_sumario,
            dica=tr("Pôr no PDF uma página de sumário, com links, feita a partir dos marcadores"),
        )
        self.a_excluir_sumario = self._acao(
            tr("E&xcluir página de sumário..."), self.excluir_sumario,
            dica=tr("Tirar do PDF a página de sumário feita pelo programa (e o marcador dela)"),
        )
        self.a_voltar = self._acao(
            tr("&Voltar ao ponto anterior"), lambda: self.visualizador.voltar(), tr("Alt+Left"),
            tr("Volta para onde você estava antes de seguir um link ou um marcador (Alt+←)"),
        )
        self.a_voltar.setEnabled(False)
        self.a_noturno = self._acao(
            tr("Modo &noturno"), self._alternar_noturno, tr("Ctrl+Shift+N"),
            tr("Páginas com fundo escuro e letra clara, para ler à noite (só na tela)"), marcavel=True,
        )
        self.a_tela_cheia = self._acao(
            tr("&Tela cheia"), self._alternar_tela_cheia, "F11", tr("Só a página na tela (F11; Esc sai)"), marcavel=True,
        )
        self.a_noturno.setChecked(self.config.value("exibir/noturno", False, type=bool))
        self.a_proxima_aba = self._acao(
            tr("&Próxima aba"), lambda: self.proxima_aba(+1), [tr("Ctrl+Tab"), tr("Ctrl+PgDown")],
            tr("Mostrar o próximo documento aberto (Ctrl+Tab)"),
        )
        self.a_aba_anterior = self._acao(
            tr("A&ba anterior"), lambda: self.proxima_aba(-1), [tr("Ctrl+Shift+Tab"), tr("Ctrl+PgUp")],
            tr("Mostrar o documento aberto anterior (Ctrl+Shift+Tab)"),
        )
        for acao in (self.a_proxima_aba, self.a_aba_anterior):
            self.addAction(acao)  # funcionam mesmo com o menu escondido (tela cheia)
        self.a_ler_voz = self._acao(
            tr("Ler em &voz alta"), self.ler_ou_pausar, "F9",
            tr("Ler o texto em voz alta a partir do alto da tela (ou só o texto escolhido). F9 pausa e continua"),
        )
        self.a_parar_voz = self._acao(tr("&Parar a leitura em voz alta"), self.parar_leitura, tr("Shift+F9"))
        from leitor import voz

        if not voz.disponivel():
            for acao in (self.a_ler_voz, self.a_parar_voz):
                acao.setToolTip(tr("A leitura em voz alta usa as vozes do Windows e só funciona no Windows."))
                acao.setStatusTip(acao.toolTip())
        self.a_guia = self._acao(tr("&Guia rápido"), self._mostrar_guia, "F1")
        self.a_atalhos = self._acao(tr("&Atalhos do teclado"), self._mostrar_atalhos)
        self.a_contato = self._acao(tr("&Relatar um problema ou sugerir melhoria..."), self._contato)
        self.a_sobre = self._acao(tr("&Sobre o {NOME}").format(NOME=NOME), self._sobre)

        self.a_ocr_pagina = self._acao(
            tr("Ler texto desta &página"), lambda: self.ocr_ler_paginas([self.visualizador.pagina_atual]),
            tr("Ctrl+Shift+O"), tr("Reconhecer o texto da página atual (OCR)"),
        )
        self.a_ocr_pagina.setIconText(tr("Ler página"))
        self.a_ocr_todas = self._acao(
            tr("Ler texto de &todas as páginas"), lambda: self.ocr_ler_paginas(list(range(self.documento.num_paginas))),
            None, tr("Reconhecer o texto de todas as páginas (OCR)"),
        )
        self.a_ocr_pesquisavel = self._acao(
            tr("Tornar &pesquisável..."), self.ocr_tornar_pesquisavel, None,
            tr("Põe o texto lido pelo OCR no PDF, invisível, para buscar, selecionar e copiar"),
        )
        self.a_ocr_ia = self._acao(
            tr("Converter com &IA (páginas difíceis)..."), self.ocr_converter_ia, None,
            tr("A IA olha a página e escreve o conteúdo organizado (títulos, listas, tabelas). Mais lenta que o OCR comum: para tabelas complicadas, formulários e várias colunas"),
        )
        from leitor.ocr import ia as _ia

        self.a_ocr_ia.setVisible(bool(_ia.ARQUIVOS))  # só aparece quando o modelo está configurado
        self.a_ocr_limpar = self._acao(tr("Apagar a &memória do OCR..."), self.ocr_limpar_memoria)
        self.a_ocr_placa = self._acao(
            tr("Usar a placa de &vídeo"),
            dica=tr("Lê mais rápido usando a placa de vídeo. Se ela der problema, o OCR volta sozinho para o processador."),
            marcavel=True,
        )
        self.a_ocr_placa.setChecked(self.config.value("ocr/usar_placa", True, type=bool))
        if not servico_ocr.placa_instalada():
            self.a_ocr_placa.setChecked(False)  # só na tela; a configuração gravada não muda
            self.a_ocr_placa.setEnabled(False)
            dica = tr("Para usar a placa de vídeo, rode o instalar.bat de novo (versão 0.3 ou mais nova, só no Windows).")
            self.a_ocr_placa.setToolTip(dica)
            self.a_ocr_placa.setStatusTip(dica)
        self.a_ocr_placa.toggled.connect(self._ocr_trocar_placa)
        self.a_ocr_painel = self.painel_ocr.toggleViewAction()
        self.a_ocr_painel.setText(tr("Painel de &texto reconhecido"))
        self.a_ocr_painel.setShortcut(QKeySequence("F6"))

        self.grupo_ferramentas = QActionGroup(self)
        self.a_selecionar = self._acao(tr("Selecionar"), dica=tr("Selecionar e copiar texto"), marcavel=True)
        self.a_destacar = self._acao(
            tr("Destacar"), dica=tr("Arraste sobre o texto para marcar (a setinha escolhe destacar, sublinhar ou tachar e a cor)"), marcavel=True,
        )
        self.a_nota = self._acao(tr("Nota"), dica=tr("Clique na página para pôr uma nota"), marcavel=True)
        self.a_campos = self._acao(
            tr("&Mostrar os campos em azul"), self._alternar_campos, None,
            tr("Fundo azul claro nos campos que dá para preencher"), marcavel=True,
        )
        self.a_campos.setChecked(self.config.value("formulario/mostrar_campos", True, type=bool))
        self.a_proximo_campo = self._acao(
            tr("Ir para o &próximo campo vazio"), self.proximo_campo_vazio, tr("Ctrl+Shift+E"),
            tr("Vai até o próximo campo ainda sem resposta (Ctrl+Shift+E)"),
        )
        self.a_limpar_formulario = self._acao(
            tr("&Limpar o formulário..."), self.limpar_formulario, None, tr("Apagar todas as respostas dos campos"),
        )
        self.a_fixar_formulario = self._acao(
            tr("&Fixar as respostas..."), self.fixar_formulario, None,
            tr("Os campos viram parte da página: as respostas ficam como estão e ninguém mais muda"),
        )
        self.a_lista_anotacoes = self._acao(
            tr("&Lista de anotações"), self.mostrar_anotacoes, "F7",
            tr("Todos os destaques, notas e caixas de texto do documento, para ir até cada um ou exportar (F7)"),
        )
        self.a_texto = self._acao(
            tr("Texto"), dica=tr("Caixa de texto: clique na página (ou arraste para escolher a largura) e escreva"),
            marcavel=True,
        )
        self.a_ocr_area = self._acao(
            tr("Ler área"), dica=tr("Arraste um retângulo sobre a página para ler o texto dele (OCR)"), marcavel=True
        )
        self.a_ocr_formula = self._acao(
            tr("Ler &fórmula (IA)"),
            dica=tr("Arraste um retângulo sobre uma fórmula (ou clique numa imagem de fórmula): a IA escreve o LaTeX, para copiar no Word, no Obsidian, no NotebookLM..."),
            marcavel=True,
        )
        from leitor.ocr import ia as _ia_formula

        self.a_ocr_formula.setVisible(bool(_ia_formula.ARQUIVOS))  # só com o modelo de IA configurado
        self.a_tarjar = self._acao(
            tr("&Tarjar (marcar o que esconder)"),
            dica=tr("Arraste sobre o texto (com Shift, uma área livre) para marcar uma tarja; depois, aplique as tarjas"),
            marcavel=True,
        )
        self._ferramentas = [
            (self.a_selecionar, Ferramenta.SELECIONAR),
            (self.a_destacar, Ferramenta.DESTACAR),
            (self.a_nota, Ferramenta.NOTA),
            (self.a_texto, Ferramenta.TEXTO),
            (self.a_ocr_area, Ferramenta.LER_AREA),
            (self.a_ocr_formula, Ferramenta.LER_FORMULA),
            (self.a_tarjar, Ferramenta.TARJA),
        ]
        for acao, ferramenta in self._ferramentas:
            self.grupo_ferramentas.addAction(acao)
            acao.toggled.connect(lambda ligado, f=ferramenta: ligado and self.visualizador.definir_ferramenta(f))
        self.a_selecionar.setChecked(True)
        self._criar_marcacoes()

        self.menu_recentes_acoes: list[QAction] = []
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self._esc)

    def _criar_marcacoes(self) -> None:
        """Estilo (destacar, sublinhar, tachar) e cor das marcações: setinha do botão Destacar."""
        from leitor.documento import CORES_MARCACAO, ESTILOS_MARCACAO

        self.menu_marcacao = QMenu(tr("Marcação"), self)
        grupo_estilo = QActionGroup(self)
        self.acoes_estilo: dict[str, QAction] = {}
        nomes = {"destacar": tr("Destacar (marca-texto)"), "sublinhar": tr("Sublinhar"), "tachar": tr("Tachar")}
        for estilo in ESTILOS_MARCACAO:
            acao = self.menu_marcacao.addAction(nomes[estilo])
            acao.setCheckable(True)
            grupo_estilo.addAction(acao)
            acao.triggered.connect(lambda _=False, e=estilo: self._escolher_marcacao(estilo=e))
            self.acoes_estilo[estilo] = acao
        self.menu_marcacao.addSeparator()
        grupo_cor = QActionGroup(self)
        self.acoes_cor: dict[str, QAction] = {}
        for cor, (clara, _escura) in CORES_MARCACAO.items():
            amostra = QPixmap(14, 14)
            amostra.fill(QColor.fromRgbF(*clara))
            acao = self.menu_marcacao.addAction(QIcon(amostra), tr(cor.capitalize()))
            acao.setCheckable(True)
            grupo_cor.addAction(acao)
            acao.triggered.connect(lambda _=False, c=cor: self._escolher_marcacao(cor=c))
            self.acoes_cor[cor] = acao
        self.a_destacar.setMenu(self.menu_marcacao)
        estilo = self.config.value("anotar/estilo", "destacar")
        cor = self.config.value("anotar/cor", "amarelo")
        self._estilo_marcacao = estilo if estilo in ESTILOS_MARCACAO else "destacar"
        self._cor_marcacao = cor if cor in CORES_MARCACAO else "amarelo"
        self._mostrar_marcacao()

    def _escolher_marcacao(self, estilo: str | None = None, cor: str | None = None) -> None:
        if estilo:
            self._estilo_marcacao = estilo
            self.config.setValue("anotar/estilo", estilo)
        if cor:
            self._cor_marcacao = cor
            self.config.setValue("anotar/cor", cor)
        self._mostrar_marcacao()
        self.a_destacar.setChecked(True)  # escolher a marcação já liga a ferramenta

    def _mostrar_marcacao(self) -> None:
        from leitor.documento import ESTILOS_MARCACAO

        nome = ESTILOS_MARCACAO[self._estilo_marcacao]
        self.a_destacar.setText(nome)
        self.acoes_estilo[self._estilo_marcacao].setChecked(True)
        self.acoes_cor[self._cor_marcacao].setChecked(True)
        for aba in self.abas():
            aba.visualizador.nome_marcacao = nome

    def _criar_menus(self) -> None:
        barra = self.menuBar()
        arquivo = barra.addMenu(tr("&Arquivo"))
        arquivo.addActions([self.a_abrir])
        self.menu_recentes = arquivo.addMenu(tr("Abrir &recente"))
        arquivo.addActions([self.a_unir])
        arquivo.addSeparator()
        arquivo.addActions([self.a_salvar, self.a_salvar_como, self.a_salvar_senha])
        arquivo.addSeparator()
        exportar = arquivo.addMenu(tr("&Exportar"))
        exportar.addActions([self.a_exportar_imagens, self.a_exportar_texto])
        arquivo.addAction(self.a_diminuir)
        arquivo.addSeparator()
        arquivo.addAction(self.a_comparar)
        arquivo.addSeparator()
        arquivo.addAction(self.a_visualizar_impressao)
        arquivo.addAction(self.a_imprimir)
        arquivo.addSeparator()
        arquivo.addActions([self.a_fechar, self.a_sair])

        editar = barra.addMenu(tr("&Editar"))
        editar.addActions([self.a_desfazer, self.a_refazer])
        editar.addSeparator()
        editar.addActions([self.a_copiar, self.a_buscar, self.a_busca_inteligente])
        editar.addSeparator()
        editar.addAction(self.a_busca_memoria)

        paginas = barra.addMenu(tr("&Páginas"))
        paginas.addActions([self.a_girar_esq, self.a_girar_dir])
        paginas.addSeparator()
        paginas.addActions([self.a_inserir, self.a_inserir_fim, self.a_extrair, self.a_separar])
        paginas.addSeparator()
        paginas.addAction(self.a_excluir)

        anotar = barra.addMenu(tr("A&notações"))
        anotar.addAction(self.a_selecionar)
        anotar.addSeparator()
        for estilo, acao in self.acoes_estilo.items():
            atalho = anotar.addAction(acao.text().replace(tr(" (marca-texto)"), ""))
            atalho.triggered.connect(lambda _=False, e=estilo: self._escolher_marcacao(estilo=e))
        cores = anotar.addMenu(tr("&Cor da marcação"))
        cores.addActions(list(self.acoes_cor.values()))
        anotar.addSeparator()
        anotar.addActions([self.a_nota, self.a_texto])
        anotar.addSeparator()
        anotar.addAction(self.a_lista_anotacoes)

        formulario = barra.addMenu(tr("&Formulário"))
        formulario.addAction(self.a_proximo_campo)
        formulario.addSeparator()
        formulario.addActions([self.a_limpar_formulario, self.a_fixar_formulario])
        formulario.addSeparator()
        formulario.addAction(self.a_campos)

        marcadores = barra.addMenu(tr("&Marcadores"))
        marcadores.addActions([self.a_novo_marcador, self.a_gerar_indice])
        marcadores.addSeparator()
        marcadores.addActions([self.a_inserir_sumario, self.a_excluir_sumario])
        marcadores.addSeparator()
        marcadores.addAction(self.a_marcadores)

        seguranca = barra.addMenu(tr("&Segurança"))
        seguranca.addActions([self.a_tarjar, self.a_tarjar_iguais, self.a_aplicar_tarjas])
        seguranca.addSeparator()
        seguranca.addActions([self.a_salvar_senha, self.a_tirar_senha])
        seguranca.addSeparator()
        seguranca.addActions([self.a_limpar, self.a_analise])

        ocr = barra.addMenu(tr("&OCR"))
        ocr.addActions([self.a_ocr_pagina, self.a_ocr_todas, self.a_ocr_area])
        ocr.addSeparator()
        ocr.addActions([self.a_ocr_ia, self.a_ocr_formula])
        ocr.addSeparator()
        ocr.addAction(self.a_ocr_pesquisavel)
        ocr.addSeparator()
        ocr.addActions([self.a_ocr_painel, self.a_ocr_placa, self.a_ocr_limpar])

        exibir = barra.addMenu(tr("E&xibir"))
        exibir.addActions([self.a_mais, self.a_menos, self.a_largura, self.a_real])
        exibir.addSeparator()
        exibir.addAction(self.a_voltar)
        exibir.addSeparator()
        exibir.addActions([self.a_noturno, self.a_tela_cheia])
        exibir.addSeparator()
        exibir.addActions([self.a_ler_voz, self.a_parar_voz])
        exibir.addSeparator()
        exibir.addActions([self.a_proxima_aba, self.a_aba_anterior])
        exibir.addSeparator()
        exibir.addActions([self.a_miniaturas, self.a_marcadores, self.a_lista_anotacoes, self.a_ocr_painel,
                           self.a_busca_painel, self.a_diferencas_painel])

        ajuda = barra.addMenu(tr("Aj&uda"))
        ajuda.addAction(self.a_guia)
        ajuda.addAction(self.a_atalhos)
        ajuda.addMenu(self._menu_idioma())
        ajuda.addSeparator()
        ajuda.addAction(self.a_contato)
        ajuda.addAction(self.a_sobre)

    def _menu_idioma(self) -> QMenu:
        """Ajuda > Idioma / Language: o nome fica nas duas línguas, para quem não entende a da tela achar."""
        from PySide6.QtGui import QActionGroup

        from leitor import idioma

        menu = QMenu("Idioma / Language", self)
        grupo = QActionGroup(menu)
        grupo.setExclusive(True)
        escolha = idioma.escolhido(self.config)
        opcoes = [("auto", tr("Automático (o idioma do Windows)")), ("pt", "Português"), ("en", "English")]
        self.acoes_idioma = {}
        for valor, texto in opcoes:
            acao = menu.addAction(texto)
            acao.setCheckable(True)
            acao.setChecked(valor == escolha)
            grupo.addAction(acao)
            acao.triggered.connect(lambda _marcado=False, v=valor: self._trocar_idioma(v))
            self.acoes_idioma[valor] = acao
        return menu

    def _trocar_idioma(self, valor: str) -> None:
        from leitor import idioma

        idioma.gravar_escolha(valor, self.config)
        novo = idioma.idioma_do_sistema() if valor == "auto" else valor
        if novo == idioma.atual():
            return
        QMessageBox.information(
            self, NOME,
            "O idioma muda quando o programa for aberto de novo.\n\n"
            "The language changes the next time the program is opened.")

    def _criar_barra(self) -> None:
        barra = QToolBar(tr("Ferramentas"))
        barra.setObjectName("barraPrincipal")
        barra.setMovable(False)
        barra.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(barra)
        barra.addAction(self.a_abrir)
        barra.addAction(self.a_salvar)
        barra.addSeparator()
        barra.addAction(self.a_desfazer)
        barra.addAction(self.a_refazer)
        barra.addSeparator()

        barra.addWidget(QLabel(tr(" Página ")))
        self.campo_pagina = QSpinBox(minimum=1, maximum=1)
        self.campo_pagina.setKeyboardTracking(False)
        self.campo_pagina.setMinimumWidth(64)
        barra.addWidget(self.campo_pagina)
        self.rotulo_total = QLabel(tr(" de 0 "))
        barra.addWidget(self.rotulo_total)
        barra.addSeparator()

        self.botao_menos = barra.addAction("−", lambda: self.visualizador.diminuir_zoom())
        self.botao_menos.setToolTip(tr("Diminuir zoom (Ctrl −)"))
        self.campo_zoom = QComboBox()
        self.campo_zoom.setEditable(True)
        self.campo_zoom.addItems(ZOOMS)
        self.campo_zoom.setMinimumWidth(150)
        self.campo_zoom.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        barra.addWidget(self.campo_zoom)
        self.botao_mais = barra.addAction("+", lambda: self.visualizador.aumentar_zoom())
        self.botao_mais.setToolTip(tr("Aumentar zoom (Ctrl +)"))
        barra.addSeparator()

        barra.addAction(self.a_selecionar)
        barra.addAction(self.a_destacar)
        barra.addAction(self.a_nota)
        barra.addAction(self.a_texto)
        barra.addSeparator()
        barra.addAction(self.a_ocr_pagina)
        barra.addAction(self.a_ocr_area)
        barra.addSeparator()
        self.botao_girar_esq = barra.addAction(tr("Girar ↺"), lambda: self.girar(-90))
        self.botao_girar_esq.setToolTip(tr("Girar para a esquerda (Ctrl+Shift+L)"))
        self.botao_girar_dir = barra.addAction(tr("Girar ↻"), lambda: self.girar(90))
        self.botao_girar_dir.setToolTip(tr("Girar para a direita (Ctrl+Shift+R)"))
        barra.addSeparator()
        barra.addAction(self.a_buscar)
        barra.addAction(self.a_busca_inteligente)

    def _conectar(self) -> None:
        self.barra_abas.currentChanged.connect(self._ao_clicar_aba)
        self.barra_abas.tabCloseRequested.connect(self._fechar_aba_pelo_indice)
        self.barra_abas.customContextMenuRequested.connect(self._menu_da_aba)
        self.barra_abas.installEventFilter(self)
        self.painel_ocr.pedirCancelar.connect(self.ocr_cancelar)
        self.motor_voz.comecou.connect(self._voz_comecou)
        self.motor_voz.acabou.connect(self._voz_acabou)
        self.motor_voz.falhou.connect(self._voz_falhou)
        self.motor_voz.vozesProntas.connect(self._voz_vozes)
        self.barra_leitura.pedirPausar.connect(self.ler_ou_pausar)
        self.barra_leitura.pedirParar.connect(self.parar_leitura)
        self.barra_leitura.mudouVelocidade.connect(self._voz_velocidade)
        self.barra_leitura.mudouVoz.connect(self._voz_trocar)
        self.painel_ocr.pedirCopiar.connect(self._copiar)
        self.painel_ocr.visibilityChanged.connect(
            lambda visivel: visivel and self.documento.aberto and self.painel_ocr.mostrar(self.visualizador.pagina_atual)
        )
        self.campo_pagina.valueChanged.connect(lambda n: self.visualizador.ir_para_pagina(n - 1))
        self.campo_zoom.activated.connect(self._zoom_escolhido)
        self.campo_zoom.lineEdit().returnPressed.connect(self._zoom_digitado)
        self.barra_busca.proximo.connect(lambda termo: self._buscar(termo, +1))
        self.barra_busca.anterior.connect(lambda termo: self._buscar(termo, -1))
        self.barra_busca.fechada.connect(self._limpar_busca)
        self.painel_busca.mostrarResultado.connect(self._mostrar_busca_inteligente)
        pd = self.painel_diferencas
        pd.irPara.connect(self._ir_para_diferenca)
        pd.pedirComparar.connect(lambda: self.comparar_versoes())
        pd.pedirVerNoOutro.connect(self.ver_no_outro)
        pd.pedirExportar.connect(self.exportar_comparacao)
        pd.pedirFechar.connect(self.fechar_comparacao)
        pd.pedirCancelar.connect(self._parar_comparacao)
        self.lateral.currentChanged.connect(self._ao_trocar_aba_lateral)
        self.painel_busca.limparDestaques.connect(lambda: self.visualizador.definir_busca([], None))

    # ================================================ estado da interface
    def atualizar_interface(self) -> None:
        aberto = self.documento.aberto
        self.pilha.setCurrentIndex(1 if aberto else 0)
        for acao in (
            self.a_salvar, self.a_salvar_como, self.a_fechar, self.a_buscar, self.a_busca_inteligente, self.a_girar_esq,
            self.a_girar_dir, self.a_excluir, self.a_extrair, self.a_inserir, self.a_inserir_fim,
            self.a_separar, self.a_mais, self.a_menos, self.a_largura, self.a_real,
            self.botao_menos, self.botao_mais, self.botao_girar_esq, self.botao_girar_dir,
            self.a_selecionar, self.a_destacar, self.a_nota, self.a_ocr_area, self.a_ocr_formula,
            self.a_ocr_pagina, self.a_ocr_todas, self.a_ocr_pesquisavel, self.a_ocr_ia,
            self.a_novo_marcador, self.a_gerar_indice, self.a_inserir_sumario, self.a_excluir_sumario,
            self.a_imprimir, self.a_visualizar_impressao, self.a_tarjar, self.a_tarjar_iguais, self.a_aplicar_tarjas, self.a_salvar_senha,
            self.a_limpar, self.a_analise, self.a_diminuir, self.a_exportar_imagens, self.a_exportar_texto,
            self.a_comparar,
        ):
            acao.setEnabled(aberto)
        self.a_tirar_senha.setEnabled(aberto and self.documento.tem_senha)
        tem_formulario = aberto and self.documento.tem_formulario
        for acao in (self.a_proximo_campo, self.a_limpar_formulario, self.a_fixar_formulario):
            acao.setEnabled(tem_formulario)
        from leitor import voz

        self.a_ler_voz.setEnabled(aberto and voz.disponivel())
        self.a_parar_voz.setEnabled(self._leitura is not None)
        self.a_voltar.setEnabled(aberto and self.visualizador.pode_voltar)
        self.campo_pagina.setEnabled(aberto)
        self.campo_zoom.setEnabled(aberto)
        self.a_copiar.setEnabled(aberto and self.visualizador.tem_selecao())
        self.a_desfazer.setEnabled(self.documento.pode_desfazer)
        self.a_refazer.setEnabled(self.documento.pode_refazer)
        self.a_desfazer.setText(
            tr("Desfazer: {descricao_desfazer}").format(descricao_desfazer=self.documento.descricao_desfazer) if self.documento.pode_desfazer else tr("Desfazer")
        )
        self.a_refazer.setText(
            tr("Refazer: {descricao_refazer}").format(descricao_refazer=self.documento.descricao_refazer) if self.documento.pode_refazer else tr("Refazer")
        )
        self.a_desfazer.setIconText(tr("Desfazer"))
        self.a_refazer.setIconText(tr("Refazer"))
        n = self.documento.num_paginas
        self.campo_pagina.blockSignals(True)
        self.campo_pagina.setMaximum(max(1, n))
        self.campo_pagina.setValue(self.visualizador.pagina_atual + 1 if n else 1)
        self.campo_pagina.blockSignals(False)
        self.rotulo_total.setText(tr(" de {n} ").format(n=n))
        if aberto:
            self.setWindowTitle(f"{self.documento.nome}[*] — {NOME}")
        else:
            self.setWindowTitle(NOME)
        self.setWindowModified(self.documento.modificado)
        self.barra_abas.setVisible(aberto and not self.a_tela_cheia.isChecked())
        self._atualizar_titulo_aba(self.aba)
        self.a_proxima_aba.setEnabled(aberto and self.barra_abas.count() > 1)
        self.a_aba_anterior.setEnabled(aberto and self.barra_abas.count() > 1)

    def _apos_mudanca(self, pagina: int | None = None, selecionar: list[int] | None = None,
                      manter_posicao: bool = True) -> None:
        indice_pilha = 1 if self.documento.aberto else 0
        if self.pilha.currentIndex() != indice_pilha:
            self.pilha.setCurrentIndex(indice_pilha)
            # Termina de posicionar a área do documento antes de calcular o zoom.
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        self.visualizador.recarregar(pagina=pagina, manter_posicao=manter_posicao)
        self.miniaturas.recarregar(selecionar)
        if not selecionar:
            self.miniaturas.sincronizar(self.visualizador.pagina_atual)
        if self._busca_termo:
            self._refazer_busca()
        self.painel_busca.documento_mudou()
        self.painel_marcadores.recarregar()
        self.painel_anotacoes.marcar_sujo()
        if self.aba.comparacao is not None:
            self._timer_comparacao.start()
        if self._leitura is not None and self._leitura_aba is self.aba and self._xrefs() != self._leitura_xrefs:
            self.parar_leitura()
            self._status(tr("A leitura em voz alta parou porque as páginas mudaram."), 6000)
        if self.documento.aberto and self.painel_ocr.isVisible():
            self.painel_ocr.mostrar(self.visualizador.pagina_atual)
        self.atualizar_interface()

    def _ao_mudar_pagina(self, indice: int) -> None:
        self.campo_pagina.blockSignals(True)
        self.campo_pagina.setValue(indice + 1)
        self.campo_pagina.blockSignals(False)
        self.miniaturas.sincronizar(indice)
        if self.painel_ocr.isVisible():
            self.painel_ocr.mostrar(indice)

    def _ao_mudar_zoom(self, zoom: float) -> None:
        self.campo_zoom.blockSignals(True)
        if self.visualizador.ajustar_a_largura:
            self.campo_zoom.setCurrentIndex(0)
        else:
            self.campo_zoom.setEditText(f"{round(zoom * 100)}%")
        self.campo_zoom.blockSignals(False)

    def _zoom_escolhido(self, indice: int) -> None:
        if indice == 0:
            self.visualizador.definir_zoom(1, ajustar_a_largura=True)
        else:
            self.visualizador.definir_zoom(int(ZOOMS[indice].rstrip("%")) / 100)
        self.visualizador.setFocus()

    def _zoom_digitado(self) -> None:
        texto = self.campo_zoom.currentText().replace("%", "").replace(",", ".").strip()
        try:
            self.visualizador.definir_zoom(float(texto) / 100)
        except ValueError:
            self._ao_mudar_zoom(self.visualizador.zoom)
        self.visualizador.setFocus()

    def _alternar_miniaturas(self, ligado: bool) -> None:
        self.lateral.setVisible(ligado)

    def _ao_trocar_aba_lateral(self, aba: int) -> None:
        """Miniaturas pedem um painel estreito; marcadores, um mais largo (cada aba lembra a sua)."""
        tamanhos = self.divisor.sizes()
        anterior, self._aba_lateral = self._aba_lateral, aba
        if len(tamanhos) != 2 or sum(tamanhos) <= 0:
            return
        if tamanhos[0] > 0:
            self._larguras_lateral[anterior] = tamanhos[0]
        largura = self._larguras_lateral.get(aba, tamanhos[0])
        self.divisor.setSizes([largura, max(200, sum(tamanhos) - largura)])

    def _esc(self) -> None:
        if self.a_tela_cheia.isChecked():
            self.a_tela_cheia.trigger()  # sai da tela cheia
        elif self._leitura is not None:
            self.parar_leitura()
        elif self.barra_busca.isVisible():
            self.barra_busca.fechar()
        elif self.visualizador.tem_selecao():
            self.visualizador.limpar_selecao()
        else:
            self.a_selecionar.setChecked(True)

    # ====================================================== utilidades
    def _erro(self, texto: str) -> None:
        QMessageBox.warning(self, NOME, texto)

    def _status(self, texto: str, ms: int = 5000) -> None:
        self.statusBar().showMessage(texto, ms)

    def _pasta(self) -> Path:
        pasta = self.config.value("ultima_pasta", "")
        if pasta and Path(pasta).is_dir():
            return Path(pasta)
        if self.documento.caminho:
            return self.documento.caminho.parent
        return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))

    def _lembrar_pasta(self, pasta: Path) -> None:
        self.config.setValue("ultima_pasta", str(pasta))

    def _paginas_alvo(self) -> list[int]:
        escolhidas = self.miniaturas.indices_selecionados()
        return escolhidas or [self.visualizador.pagina_atual]

    def _tentar(self, funcao, *args):
        """Roda uma operação do documento; mostra o erro, se houver. Devolve (ok, resultado)."""
        try:
            with cursor_espera():
                return True, funcao(*args)
        except ErroDocumento as erro:
            self._erro(str(erro))
            return False, None

    # =========================================================== arquivos
    def _confirmar_descarte(self) -> bool:
        if not self.documento.modificado:
            return True
        resposta = QMessageBox.question(
            self,
            NOME,
            tr("Salvar as alterações em “{nome}”?").format(nome=self.documento.nome),
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        if resposta == QMessageBox.StandardButton.Save:
            return self.salvar()
        return resposta == QMessageBox.StandardButton.Discard

    def abrir(self, caminho: str | Path | None = None) -> None:
        """Abre o PDF numa aba nova (ou na aba vazia). Se ele já está aberto, mostra a aba dele."""
        if caminho is None:
            caminhos, _ = QFileDialog.getOpenFileNames(self, tr("Abrir PDF"), str(self._pasta()), FILTRO_PDF)
            for um in caminhos:
                self.abrir(um)
            return
        caminho = Path(caminho)
        ja_aberta = self._aba_do_arquivo(caminho)
        if ja_aberta is not None:
            self._mudar_para(ja_aberta)
            self._status(tr("Este arquivo já está aberto: {name}").format(name=caminho.name), 6000)
            return
        anterior = self.aba
        aba = self._aba_para_abrir()
        senha, tentativa = None, 0
        while True:
            try:
                with cursor_espera():
                    aba.documento.abrir(caminho, senha)
                break
            except SenhaNecessaria:
                tentativa += 1
                senha = pedir_senha(self, caminho.name, tentativa)
                if senha is None:
                    self._desistir_da_aba(aba, anterior)
                    return
            except ErroDocumento as erro:
                self._desistir_da_aba(aba, anterior)
                self._erro(str(erro))
                self._remover_recente(str(caminho))
                return
        aba.limpar_estado()
        self._mudar_para(aba)
        self._lembrar_pasta(caminho.parent)
        self._adicionar_recente(str(caminho))
        self._limpar_busca(fechar_barra=True)
        self._apos_mudanca(pagina=0, manter_posicao=False)
        self.visualizador.setFocus()
        if self._restaurar_posicao():
            self._status(tr("Aberto na página {v}, onde você parou: {caminho}").format(v=self.visualizador.pagina_atual + 1, caminho=caminho), 8000)
        else:
            self._status(tr("Aberto: {caminho}").format(caminho=caminho))
        self._analisar_ao_abrir(caminho)
        self._avisar_formulario()
        # PDF que pede para abrir mostrando os marcadores (comum quando tem índice)
        try:
            pede_marcadores = self.documento.doc.pagemode == "UseOutlines"
        except Exception:  # noqa: BLE001
            pede_marcadores = False
        if pede_marcadores and self.painel_marcadores.tem_marcadores and self.lateral.isVisible():
            self.lateral.setCurrentWidget(self.pilha_marcadores)

    def unir(self, arquivos: list[str] | None = None) -> None:
        dialogo = DialogoUnir(self, self._pasta(), arquivos)
        if not dialogo.exec():
            return
        lista = dialogo.arquivos()
        anterior = self.aba
        aba = self._aba_para_abrir()
        ok, _ = self._tentar(aba.documento.novo_unindo, lista)
        if not ok:
            self._desistir_da_aba(aba, anterior)
            return
        aba.limpar_estado()
        self._mudar_para(aba)
        if ok:
            self._lembrar_pasta(Path(lista[0]).parent)
            self._limpar_busca(fechar_barra=True)
            self._apos_mudanca(pagina=0, manter_posicao=False)
            self._status(tr("Documento novo com {num_paginas} páginas. Use Salvar para guardar.").format(num_paginas=self.documento.num_paginas), 8000)

    def salvar(self) -> bool:
        if not self.documento.aberto:
            return False
        if self.documento.caminho is None:
            return self.salvar_como()
        if not self._conferir_tarjas():
            return False
        antes = self._xrefs()
        ok, destino = self._tentar(self.documento.salvar)
        if ok:
            self.painel_ocr.remapear(antes, self._xrefs())
            self._status(tr("Salvo: {destino}").format(destino=destino))
            self.atualizar_interface()
        return ok

    def _xrefs(self) -> list[int]:
        return [self.documento.xref_pagina(i) for i in range(self.documento.num_paginas)]

    def salvar_como(self, titulo: str = tr("Salvar como"), sugestao: Path | None = None,
                    senha: object = None) -> bool:
        """Salva em outro arquivo. `senha`: None mantém a senha atual; MANTER_SENHA também;
        texto troca a senha; SEM_SENHA tira."""
        from leitor.documento import MANTER_SENHA

        if not self.documento.aberto:
            return False
        if not self._conferir_tarjas():
            return False
        sugestao = sugestao or self.documento.caminho or (self._pasta() / self.documento.nome)
        caminho, _ = QFileDialog.getSaveFileName(self, titulo, str(sugestao), FILTRO_PDF)
        if not caminho:
            return False
        destino = Path(caminho)
        if destino.suffix.lower() != ".pdf":
            destino = destino.with_name(destino.name + ".pdf")
        antes = self._xrefs()
        if senha is None:
            senha = MANTER_SENHA
        elif senha is SEM_SENHA:
            senha = None
        ok, _ = self._tentar(self.documento.salvar, destino, senha)
        if ok:
            self.painel_ocr.remapear(antes, self._xrefs())
            self._lembrar_pasta(destino.parent)
            self._adicionar_recente(str(destino))
            self._status(tr("Salvo: {destino}").format(destino=destino))
            self.atualizar_interface()
        return ok

    def fechar_documento(self) -> None:
        """Fecha o documento da aba atual (e a aba, se houver outras)."""
        self._fechar_aba(self.aba)

    def _fechar_aba(self, aba: Aba) -> bool:
        """Fecha o documento da aba (perguntando se há mudanças não salvas). False se desistiu."""
        if aba is not self.aba and aba.documento.modificado:
            self._mudar_para(aba)  # mostra qual é o documento antes de perguntar
        if aba is self.aba and not self._confirmar_descarte():
            return False
        self._guardar_posicao(aba)
        if self._trabalho is not None and self._trabalho_aba is aba:
            self._parar_ocr()
        self._ao_fechar_aba(aba)
        if self.barra_abas.count() > 1:
            if aba is self.aba:
                indice = self.abas().index(aba)
                vizinha = self.abas()[indice + 1] if indice + 1 < self.barra_abas.count() else self.abas()[indice - 1]
                self._remover_aba(aba)
                self._mudar_para(vizinha)
            else:
                self._remover_aba(aba)
                self.atualizar_interface()
            return True
        # a última aba fica, vazia (volta a tela inicial)
        self.barra_aviso.hide()
        aba.documento.fechar()
        aba.limpar_estado()
        self.painel_ocr.limpar()
        self._limpar_busca(fechar_barra=True)
        self._apos_mudanca(pagina=0, manter_posicao=False)
        return True

    def _ao_fechar_aba(self, aba: Aba) -> None:
        """Antes de fechar o documento da aba: para o que é dele (comparação, leitura em voz alta)."""
        if self._comparacao_trabalho is not None and self._comparacao_pedido[0] is aba:
            self._parar_comparacao()
        if self._leitura is not None and self._leitura_aba is aba:
            self.parar_leitura()
        aba.visualizador.definir_realces("comparacao", [])
        for outra in self.abas():
            if outra.comparacao is not None and outra.comparacao.aba_outra is aba:
                outra.comparacao.aba_outra = None
        if aba is self.aba:
            self.painel_diferencas.mostrar(None, "")

    # ======================================================== segurança
    def _analisar_ao_abrir(self, caminho: Path) -> None:
        """Olha o arquivo em segundo plano; se ele trouxer algo arriscado, mostra a faixa amarela."""
        self.barra_aviso.hide()
        aba = self.aba
        aba.ficha_analise = object()
        trabalho = TrabalhoAnalise(caminho, aba.documento._senha, aba.ficha_analise)
        trabalho.pronto.connect(self._ao_terminar_analise)
        self._analises.add(trabalho)  # fica guardada até terminar

        def terminou() -> None:
            self._analises.discard(trabalho)
            trabalho.deleteLater()

        trabalho.finished.connect(terminou)
        trabalho.start()

    def _ao_terminar_analise(self, ficha: object, analise) -> None:
        aba = next((a for a in self.abas() if a.ficha_analise is ficha), None)
        if aba is None or not aba.documento.aberto:
            return  # resposta de um arquivo que já foi fechado
        aba.analise = analise
        aba.mostrar_aviso = analise.tem_risco
        if analise.tem_risco and aba is self.aba:
            self.barra_aviso.mostrar(analise)

    def _fechar_aviso(self) -> None:
        self.aba.mostrar_aviso = False
        self.barra_aviso.hide()

    def mostrar_analise(self) -> None:
        if not self.documento.aberto:
            return
        with cursor_espera():
            analise = self.documento.analise_de_seguranca()
        if analise.tem_risco:
            itens = "\n".join(f"• {d}" for d in analise.descricoes())
            texto = (tr("Este PDF traz:\n\n{itens}\n\nO {NOME} não executa programas, não abre anexos nem segue links para fora do documento. Mas outros programas de PDF podem fazer isso: antes de enviar o arquivo, use Segurança > Limpar antes de enviar.").format(itens=itens, NOME=NOME))
        else:
            texto = (tr("Não achei nada arriscado neste PDF: nenhum programa embutido, ação automática, anexo ou formulário que mande dados para fora."))
        if not analise.completa:
            texto += tr("\n\n(O arquivo é muito grande: olhei só uma parte dele.)")
        caixa = QMessageBox(QMessageBox.Icon.Warning if analise.tem_risco else QMessageBox.Icon.Information,
                            tr("O que este PDF traz"), texto, QMessageBox.StandardButton.Close, self)
        caixa.setTextFormat(Qt.TextFormat.PlainText)
        caixa.exec()

    def _conferir_tarjas(self) -> bool:
        """Antes de salvar: tarjas marcadas e não aplicadas só cobrem o texto (ele continua no arquivo)."""
        pendentes = self.documento.tarjas_pendentes() if self.documento.aberto else 0
        if not pendentes:
            return True
        caixa = QMessageBox(self)
        caixa.setIcon(QMessageBox.Icon.Warning)
        caixa.setWindowTitle(tr("Tarjas ainda não aplicadas"))
        caixa.setText(tr("Há {pendentes} tarja(s) marcada(s) e ainda não aplicada(s).\n\nSe salvar assim, o que está debaixo delas continua no arquivo (só fica coberto, e dá para ler tirando a tarja em outro programa).").format(pendentes=pendentes))
        aplicar = caixa.addButton(tr("Aplicar as tarjas e salvar"), QMessageBox.ButtonRole.AcceptRole)
        assim = caixa.addButton(tr("Salvar assim"), QMessageBox.ButtonRole.DestructiveRole)
        caixa.addButton(tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        caixa.setDefaultButton(aplicar)
        caixa.exec()
        if caixa.clickedButton() is aplicar:
            ok, _ = self._tentar(self.documento.aplicar_tarjas)
            self._apos_mudanca()
            return ok
        return caixa.clickedButton() is assim

    def _tarjar(self, indice: int, retangulos: list) -> None:
        ok, _ = self._tentar(self.documento.tarjar, [(indice, retangulos)])
        if ok:
            self._apos_mudanca()
            self._status(tr("Tarja marcada (ainda não aplicada). Para apagar de verdade: Segurança > Aplicar as tarjas."),
                         8000)

    def tarjar_iguais(self) -> None:
        if not self.documento.aberto:
            return
        from leitor import seguranca
        from leitor.dialogos_seguranca import DialogoTarjarIguais

        inicial = self.visualizador.texto_selecionado().strip()[:80]
        escolha = DialogoTarjarIguais(self, inicial).escolha()
        if escolha is None:
            return
        padrao, expressao, descricao = escolha
        with cursor_espera():
            achados = seguranca.procurar(self.documento.doc, padrao, expressao)
        if not achados:
            QMessageBox.information(self, tr("Tarjar tudo que for igual"), tr("Não achei {descricao} no documento.").format(descricao=descricao))
            return
        paginas = sorted({i for i, _ in achados})
        resposta = QMessageBox.question(
            self, tr("Tarjar tudo que for igual"),
            tr("Achei {descricao} {v} vez(es), em {v2} página(s).\n\nMarcar uma tarja em cada um? (Elas só apagam o conteúdo quando forem aplicadas.)").format(descricao=descricao, v=len(achados), v2=len(paginas)),
        )
        if resposta != QMessageBox.StandardButton.Yes:
            return
        ok, quantas = self._tentar(self.documento.tarjar, achados)
        if ok:
            self._apos_mudanca(pagina=paginas[0], manter_posicao=False)
            self._status(tr("{quantas} tarja(s) marcada(s). Confira e use Segurança > Aplicar as tarjas.").format(quantas=quantas), 8000)

    def aplicar_tarjas(self) -> None:
        if not self.documento.aberto:
            return
        pendentes = self.documento.tarjas_pendentes()
        if not pendentes:
            QMessageBox.information(
                self, tr("Aplicar as tarjas"),
                tr("Não há tarjas marcadas. Use Segurança > Tarjar e arraste sobre o que quer esconder."),
            )
            return
        resposta = QMessageBox.question(
            self, tr("Aplicar as tarjas"),
            tr("Aplicar {pendentes} tarja(s)?\n\nO texto, o pedaço das imagens e os desenhos debaixo delas serão apagados de verdade (desenhos tocados pela tarja saem inteiros). Até salvar, Ctrl+Z desfaz; depois de salvo, não há como recuperar.").format(pendentes=pendentes),
        )
        if resposta != QMessageBox.StandardButton.Yes:
            return
        ok, aplicadas = self._tentar(self.documento.aplicar_tarjas)
        if ok:
            self._apos_mudanca()
            self._status(tr("{aplicadas} tarja(s) aplicada(s). Salve para gravar. Ctrl+Z desfaz até salvar.").format(aplicadas=aplicadas), 8000)

    def salvar_com_senha(self) -> None:
        if not self.documento.aberto:
            return
        from leitor.dialogos_seguranca import DialogoSenha

        senha = DialogoSenha(self, self.documento.nome).valor()
        if senha is None:
            return
        base = self.documento.caminho or (self._pasta() / self.documento.nome)
        sugestao = base.with_name(tr("{stem} (com senha).pdf").format(stem=Path(self.documento.nome).stem))
        if self.salvar_como(tr("Salvar com senha"), sugestao, senha):
            self._status(tr("Salvo com senha. Para abrir, o arquivo vai pedir a senha."), 8000)

    def tirar_senha(self) -> None:
        if not (self.documento.aberto and self.documento.tem_senha):
            return
        resposta = QMessageBox.question(
            self, tr("Tirar a senha"),
            tr("Salvar uma cópia deste PDF sem a senha? Qualquer pessoa com o arquivo poderá abri-lo."),
        )
        if resposta != QMessageBox.StandardButton.Yes:
            return
        base = self.documento.caminho or (self._pasta() / self.documento.nome)
        sugestao = base.with_name(tr("{stem} (sem senha).pdf").format(stem=Path(self.documento.nome).stem))
        if self.salvar_como(tr("Salvar sem senha"), sugestao, SEM_SENHA):
            self._status(tr("Salvo sem senha."), 6000)

    def limpar_antes_de_enviar(self) -> None:
        if not self.documento.aberto:
            return
        from leitor.dialogos_seguranca import DialogoLimpeza
        from leitor.seguranca import OpcoesLimpeza

        try:
            iniciais = OpcoesLimpeza(**json.loads(self.config.value("limpeza/opcoes", "") or "{}"))
        except (TypeError, ValueError):
            iniciais = OpcoesLimpeza()
        dialogo = DialogoLimpeza(self, iniciais, len(self.documento.resumo_anotacoes()),
                                 self.documento.tarjas_pendentes())
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return
        opcoes = dialogo.escolhidas()
        self.config.setValue("limpeza/opcoes", json.dumps(opcoes.__dict__))
        base = self.documento.caminho or (self._pasta() / self.documento.nome)
        sugestao = base.with_name(f"{Path(self.documento.nome).stem} (limpo).pdf")
        caminho, _ = QFileDialog.getSaveFileName(self, tr("Salvar cópia limpa"), str(sugestao), FILTRO_PDF)
        if not caminho:
            return
        destino = Path(caminho)
        if destino.suffix.lower() != ".pdf":
            destino = destino.with_name(destino.name + ".pdf")
        if self.documento.caminho is not None and destino.resolve() == Path(self.documento.caminho).resolve():
            self._erro(tr("Escolha outro nome: a cópia limpa não pode ficar no lugar do documento aberto."))
            return
        from leitor.documento import gravar_com_seguranca

        with cursor_espera():
            ok, resultado = self._tentar(self.documento.copia_limpa, opcoes)
            if ok:
                ok, _ = self._tentar(gravar_com_seguranca, resultado[0], destino)
        if not ok:
            return
        feito = "\n".join(f"• {f}" for f in resultado[1])
        caixa = QMessageBox(QMessageBox.Icon.Information, tr("Limpar antes de enviar"),
                            tr("Cópia limpa salva em:\n{destino}\n\n{feito}").format(destino=destino, feito=feito), QMessageBox.StandardButton.NoButton, self)
        caixa.setTextFormat(Qt.TextFormat.PlainText)
        abrir = caixa.addButton(tr("Abrir a cópia"), QMessageBox.ButtonRole.ActionRole)
        caixa.addButton(tr("Fechar"), QMessageBox.ButtonRole.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is abrir:
            self.abrir(destino)

    # ================================================ cópia menor e exportar
    def _caminho_novo(self, titulo: str, sufixo: str, filtro: str = FILTRO_PDF, extensao: str = ".pdf") -> Path | None:
        """Pergunta onde salvar um arquivo derivado do documento (que não pode ser o próprio documento)."""
        base = self.documento.caminho or (self._pasta() / self.documento.nome)
        sugestao = base.with_name(f"{Path(self.documento.nome).stem}{sufixo}")
        caminho, _ = QFileDialog.getSaveFileName(self, titulo, str(sugestao), filtro)
        if not caminho:
            return None
        destino = Path(caminho)
        if destino.suffix.lower() not in (extensao, ".txt" if extensao == ".md" else extensao):
            destino = destino.with_name(destino.name + extensao)
        if self.documento.caminho is not None and destino.resolve() == Path(self.documento.caminho).resolve():
            self._erro(tr("Escolha outro nome: o arquivo novo não pode ficar no lugar do documento aberto."))
            return None
        return destino

    def diminuir_tamanho(self) -> None:
        if not self.documento.aberto:
            return
        from leitor.dialogos import DialogoDiminuir
        from leitor.documento import gravar_com_seguranca

        nivel = DialogoDiminuir(self).nivel()
        if nivel is None:
            return
        destino = self._caminho_novo(tr("Salvar cópia menor"), tr(" (menor).pdf"))
        if destino is None:
            return
        ok, resultado = self._tentar(self.documento.copia_menor, nivel)
        if not ok:
            return
        dados, antes, depois = resultado
        if depois >= antes * 0.97:
            QMessageBox.information(
                self, tr("Diminuir o tamanho"),
                tr("Não deu para diminuir: o arquivo já está compacto ({v}). Nada foi salvo.").format(v=_tamanho(antes)),
            )
            return
        ok, _ = self._tentar(gravar_com_seguranca, dados, destino)
        if not ok:
            return
        caixa = QMessageBox(QMessageBox.Icon.Information, tr("Diminuir o tamanho"),
                            tr("Cópia menor salva em:\n{destino}\n\n{v} → {v2} ({v3}% menor).").format(destino=destino, v=_tamanho(antes), v2=_tamanho(depois), v3=round(100 * (1 - depois / antes))),
                            QMessageBox.StandardButton.NoButton, self)
        caixa.setTextFormat(Qt.TextFormat.PlainText)
        abrir = caixa.addButton(tr("Abrir a cópia"), QMessageBox.ButtonRole.ActionRole)
        caixa.addButton(tr("Fechar"), QMessageBox.ButtonRole.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is abrir:
            self.abrir(destino)

    def _progresso(self, titulo: str, total: int):
        """Janela de progresso com Cancelar: devolve (atualizar, cancelado, fechar)."""
        espera = QProgressDialog(titulo, tr("Cancelar"), 0, total, self)
        espera.setWindowTitle(titulo)
        espera.setWindowModality(Qt.WindowModality.WindowModal)
        espera.setMinimumDuration(400)
        pedido: list[bool] = []
        espera.canceled.connect(lambda: pedido.append(True))

        def atualizar(feitas: int, _total: int) -> None:
            espera.setValue(feitas)
            QApplication.processEvents()

        def fechar() -> None:
            espera.canceled.disconnect()
            espera.close()

        return atualizar, lambda: bool(pedido), fechar

    def exportar_imagens(self) -> None:
        if not self.documento.aberto:
            return
        from leitor import exportar
        from leitor.dialogos import DialogoExportar

        escolha = DialogoExportar(self, self.documento.num_paginas, self.visualizador.pagina_atual, True).escolha()
        if escolha is None:
            return
        paginas, formato, dpi = escolha
        inicial = self.documento.caminho.parent if self.documento.caminho else self._pasta()
        pasta = QFileDialog.getExistingDirectory(self, tr("Pasta para as imagens"), str(inicial))
        if not pasta:
            return
        atualizar, cancelado, fechar = self._progresso(tr("Exportando páginas"), len(paginas))
        try:
            feitos = exportar.imagens(self.documento.doc, paginas, Path(pasta), Path(self.documento.nome).stem,
                                      formato, dpi, atualizar, cancelado)
        except exportar.ExportacaoCancelada:
            self._status(tr("Exportação cancelada."))
            return
        except Exception as erro:  # noqa: BLE001 - erro do arquivo ou da biblioteca de PDF
            log.exception("Falha ao exportar as páginas")
            self._erro(tr("Não consegui exportar as páginas:\n{erro}").format(erro=erro))
            return
        finally:
            fechar()
        self._status(tr("{v} imagem(ns) salva(s) em {pasta}").format(v=len(feitos), pasta=pasta), 8000)

    def exportar_texto(self) -> None:
        """O texto em Markdown: marcadores (ou títulos reconhecidos) como títulos e, se pedido,
        as imagens descritas pelo OCR inteligente e as páginas escaneadas lidas pelo OCR."""
        if not self.documento.aberto:
            return
        from leitor import exportar
        from leitor.dialogo_exportar_texto import DialogoExportarTexto, TrabalhoExportarTexto, resumo_em_texto
        from leitor.documento import gravar_com_seguranca

        marcadores = self.documento.marcadores()
        com_destino = sum(1 for m in marcadores if m.tem_destino)
        anteriores = exportar.OpcoesTexto(
            descrever_imagens=self.config.value("exportar/descrever_imagens", True, type=bool),
            ler_escaneadas=self.config.value("exportar/ler_escaneadas", True, type=bool),
            usar_marcadores=self.config.value("exportar/usar_marcadores", True, type=bool),
            titulos_automaticos=self.config.value("exportar/titulos_automaticos", True, type=bool),
            transcrever_formulas=self.config.value("exportar/transcrever_formulas", True, type=bool),
        )
        dialogo = DialogoExportarTexto(self, self.documento.num_paginas, self.visualizador.pagina_atual, com_destino,
                                       servico_ocr.componentes_instalados(), anteriores)
        escolha = dialogo.escolha()
        if escolha is None:
            return
        paginas, opcoes = escolha
        self.config.setValue("exportar/descrever_imagens", opcoes.descrever_imagens)
        self.config.setValue("exportar/ler_escaneadas", opcoes.ler_escaneadas)
        if dialogo.formulas.isEnabled():
            self.config.setValue("exportar/transcrever_formulas", opcoes.transcrever_formulas)
        if com_destino:
            self.config.setValue("exportar/usar_marcadores", opcoes.usar_marcadores)
        else:
            self.config.setValue("exportar/titulos_automaticos", opcoes.titulos_automaticos)
        if (opcoes.descrever_imagens or opcoes.ler_escaneadas or opcoes.transcrever_formulas) \
                and self._trabalho is not None:
            self._erro(tr("O OCR está lendo outras páginas agora. Espere terminar (ou cancele no painel de texto reconhecido) e exporte de novo."))
            return
        destino = self._caminho_novo(tr("Exportar o texto"), tr(" - texto.md"), tr("Texto Markdown (*.md);;Texto (*.txt)"),
                                     tr(".md"))
        if destino is None:
            return
        try:
            with cursor_espera():
                dados = self.documento.copia_para_busca()
        except ErroDocumento as erro:
            self._erro(str(erro))
            return
        usar_placa = self.a_ocr_placa.isEnabled() and self.a_ocr_placa.isChecked()
        trabalho = TrabalhoExportarTexto(dados, self.documento.nome, paginas, marcadores, opcoes, usar_placa, self)
        espera = QProgressDialog(tr("Exportando o texto..."), tr("Cancelar"), 0, len(paginas), self)
        espera.setWindowTitle(tr("Exportar o texto"))
        espera.setWindowModality(Qt.WindowModality.WindowModal)
        espera.setMinimumDuration(400)
        espera.canceled.connect(trabalho.cancelar)

        posicao = {"feitas": 0, "total": len(paginas)}

        def avancar(feitas: int, total: int) -> None:
            posicao.update(feitas=feitas, total=total)
            espera.setValue(feitas)
            espera.setLabelText(tr("Exportando o texto (página {v} de {total})...").format(v=min(feitas + 1, total), total=total))

        def detalhar(texto: str) -> None:
            feitas, total = posicao["feitas"], posicao["total"]
            espera.setLabelText(tr("Exportando o texto (página {v} de {total})...\n{texto}").format(v=min(feitas + 1, total), total=total, texto=texto))

        trabalho.progresso.connect(avancar)
        trabalho.etapa.connect(detalhar)
        trabalho.start()
        while not trabalho.wait(30):
            QApplication.processEvents()
        espera.canceled.disconnect()  # fechar a janelinha também avisaria "cancelado"
        espera.close()
        if trabalho.foi_cancelado():
            self._status(tr("Exportação cancelada. O que o OCR já leu fica guardado para a próxima vez."), 6000)
            return
        if trabalho.erro or trabalho.texto is None:
            self._erro(trabalho.erro or tr("Não consegui exportar o texto."))
            return
        ok, _ = self._tentar(gravar_com_seguranca, trabalho.texto.encode("utf-8"), destino)
        if not ok:
            return
        detalhes = resumo_em_texto(trabalho.resumo, opcoes)
        self._status(tr("Texto exportado: {destino}").format(destino=destino) + (f" ({detalhes})" if detalhes else ""), 12000)
        if trabalho.avisos:
            QMessageBox.information(self, tr("Exportar o texto"), "\n\n".join(trabalho.avisos))

    # ================================================ ler em voz alta
    def ler_ou_pausar(self) -> None:
        """F9: começa a ler; lendo, pausa; pausado, continua."""
        if self._leitura is None:
            self.ler_em_voz_alta()
        elif self.motor_voz.lendo:
            self.motor_voz.parar()
            frase = self._leitura.frase(self.motor_voz.atual or 0)
            onde = tr(" na página {v}").format(v=frase.pagina + 1) if frase else ""
            self.barra_leitura.mostrar_estado(f"Pausado{onde}. F9 continua.", True)
        else:
            self._falar(self.motor_voz.atual or 0)

    def ler_em_voz_alta(self, indice: int | None = None, y: float = 0.0, linhas=None) -> None:
        """Lê da página `indice` (a partir da altura `y`) até o fim, ou só as `linhas` escolhidas.
        Sem argumentos: o texto escolhido ou, sem escolha, a partir do alto da tela."""
        from leitor import voz
        from leitor.leitura import Leitura

        if not self.documento.aberto:
            return
        if not voz.disponivel():
            self._erro(tr("A leitura em voz alta usa as vozes do próprio Windows e só funciona no Windows."))
            return
        self.parar_leitura()
        if indice is None:
            selecao = self.visualizador.pagina_selecionada()
            if selecao is not None:
                indice, linhas = selecao, self.visualizador.retangulos_selecao(selecao)
            else:
                indice, ponto = self.visualizador.posicao_no_topo()
                y = float(ponto.y) if ponto is not None else 0.0
        leitura = Leitura(self.documento.doc, indice, y, linhas)
        if leitura.frase(0) is None:
            QMessageBox.information(
                self, tr("Ler em voz alta"),
                tr("Não achei texto para ler a partir daqui.\n\nPáginas escaneadas precisam do OCR antes (OCR > Tornar pesquisável)."),
            )
            return
        self._leitura = leitura
        self._leitura_aba = self.aba
        self._leitura_xrefs = self._xrefs()
        self.barra_leitura.definir_velocidade(self.config.value("voz/taxa", 0, type=int))
        self.barra_leitura.show()
        if not self._vozes:
            self.barra_leitura.definir_vozes([], "")
            self.motor_voz.listar_vozes()
        self._falar(0)
        self.atualizar_interface()

    def _texto_da_frase(self, n: int) -> str | None:
        frase = self._leitura.frase(n) if self._leitura is not None else None
        return frase.texto if frase is not None else None

    def _falar(self, inicio: int) -> None:
        from leitor.voz import voz_preferida

        nome = voz_preferida(self._vozes, self.config.value("voz/nome", "", type=str)) if self._vozes else \
            self.config.value("voz/nome", "", type=str)
        self.barra_leitura.mostrar_estado("Preparando a voz...", False)
        self.motor_voz.falar(self._texto_da_frase, inicio, self.config.value("voz/taxa", 0, type=int), nome)

    def _voz_comecou(self, n: int) -> None:
        from PySide6.QtGui import QColor as Cor

        frase = self._leitura.frase(n) if self._leitura is not None else None
        aba = self._leitura_aba
        if frase is None or aba is None:
            return
        cor = Cor(70, 150, 255, 70)
        aba.visualizador.definir_realces("leitura", [(p, r, cor, False) for p, r in frase.marcas])
        if aba is self.aba and frase.marcas:
            aba.visualizador.garantir_visivel(*frase.marcas[0])
        pulo = ""
        if self._leitura.sem_texto:
            pulo = tr(" (pulei {v} página(s) sem texto)").format(v=len(self._leitura.sem_texto))
        self.barra_leitura.mostrar_estado(tr("Lendo a página {v}{pulo}").format(v=frase.pagina + 1, pulo=pulo), False)

    def _voz_acabou(self) -> None:
        self._encerrar_leitura()
        self._status(tr("Leitura em voz alta terminada."), 5000)

    def _voz_falhou(self, texto: str) -> None:
        self._encerrar_leitura()
        self._erro(texto)

    def _voz_vozes(self, vozes: list) -> None:
        from leitor.voz import voz_preferida

        self._vozes = list(vozes)
        self.barra_leitura.definir_vozes(self._vozes, voz_preferida(self._vozes, self.config.value(
            "voz/nome", "", type=str)))

    def _voz_velocidade(self, taxa: int) -> None:
        self.config.setValue("voz/taxa", int(taxa))
        if self.motor_voz.lendo:
            self._falar(self.motor_voz.atual or 0)  # recomeça a frase atual na velocidade nova

    def _voz_trocar(self, nome: str) -> None:
        self.config.setValue("voz/nome", nome)
        if self.motor_voz.lendo:
            self._falar(self.motor_voz.atual or 0)

    def parar_leitura(self) -> None:
        if self._leitura is None:
            return
        self.motor_voz.parar()
        self._encerrar_leitura()

    def _encerrar_leitura(self) -> None:
        if self._leitura_aba is not None and self._leitura_aba in self.abas():
            self._leitura_aba.visualizador.definir_realces("leitura", [])
        self._leitura = None
        self._leitura_aba = None
        self.barra_leitura.hide()
        self.atualizar_interface()

    # ================================================ comparar versões
    def comparar_versoes(self, outra: Aba | None = None) -> None:
        """Compara o documento da tela com outra versão (aberta em outra aba ou num arquivo)."""
        if not self.documento.aberto:
            return
        aba = self.aba
        senha = None
        aba_outra = None
        if outra is None:
            outras = [a for a in self.abas() if a is not aba and a.documento.aberto]
            if outras:
                opcoes = [tr("{nome} (aberto em outra aba)").format(nome=a.documento.nome) for a in outras]
                opcoes.append(tr("Outro arquivo no computador..."))
                escolha, ok = QInputDialog.getItem(self, tr("Comparar com outra versão"),
                                                   tr("Comparar “{nome}” com:").format(nome=aba.documento.nome), opcoes, 0, False)
                if not ok:
                    return
                if escolha != opcoes[-1]:
                    outra = outras[opcoes.index(escolha)]
        if outra is not None:
            try:
                fonte = outra.documento.copia_para_busca()
            except ErroDocumento as erro:
                self._erro(str(erro))
                return
            nome, caminho, aba_outra = outra.documento.nome, outra.documento.caminho, outra
        else:
            arquivo, _ = QFileDialog.getOpenFileName(self, tr("Comparar com outra versão"), str(self._pasta()),
                                                     FILTRO_PDF)
            if not arquivo:
                return
            caminho = Path(arquivo)
            nome = caminho.name
            if aba.mesmo_arquivo(caminho):
                if not aba.documento.modificado:
                    QMessageBox.information(
                        self, tr("Comparar com outra versão"),
                        tr("Este é o próprio arquivo aberto, sem mudanças: não há o que comparar.\n\nEscolha a outra versão do documento (por exemplo, a de antes)."),
                    )
                    return
                nome = tr("{name} (versão salva)").format(name=caminho.name)  # compara as mudanças ainda não salvas com o arquivo
                senha = aba.documento._senha
                fonte = caminho
            else:
                ja_aberta = self._aba_do_arquivo(caminho)
                if ja_aberta is not None:
                    self.comparar_versoes(ja_aberta)
                    return
                senha = self._senha_do_arquivo(caminho)
                if senha is False:
                    return
                fonte = caminho
            self._lembrar_pasta(caminho.parent)
        try:
            dados = aba.documento.copia_para_busca()
        except ErroDocumento as erro:
            self._erro(str(erro))
            return
        self._iniciar_comparacao(aba, dados, fonte, senha, nome, caminho, aba_outra)

    def _senha_do_arquivo(self, caminho: Path):
        """A senha do PDF (None se não tem senha; False se não abriu ou a pessoa desistiu)."""
        try:
            teste = pymupdf.open(caminho)
        except Exception as erro:  # noqa: BLE001
            self._erro(tr("Não consegui abrir “{name}”:\n{erro}").format(name=caminho.name, erro=erro))
            return False
        try:
            if not teste.needs_pass:
                return None
            tentativa = 0
            while True:
                tentativa += 1
                senha = pedir_senha(self, caminho.name, tentativa)
                if senha is None:
                    return False
                if teste.authenticate(senha):
                    return senha
        finally:
            teste.close()

    def _iniciar_comparacao(self, aba: Aba, dados: bytes, fonte, senha, nome: str, caminho, aba_outra,
                            atualizar: bool = False) -> None:
        from leitor.painel_diferencas import TrabalhoComparar

        self._parar_comparacao()
        trabalho = TrabalhoComparar(dados, fonte, senha, self)
        self._comparacao_trabalho = trabalho
        self._comparacao_pedido = (aba, nome, caminho, aba_outra, atualizar, aba.documento.versao_paginas)
        trabalho.progresso.connect(self._comparacao_progresso)
        trabalho.pronto.connect(self._comparacao_pronta)
        trabalho.falhou.connect(self._comparacao_falhou)
        trabalho.finished.connect(self._comparacao_terminou)
        if aba is self.aba:
            if not atualizar:
                self.painel_diferencas.show()
                self.painel_diferencas.raise_()
            self.painel_diferencas.iniciar_progresso(
                tr("Atualizando a comparação...") if atualizar else tr("Lendo os documentos..."))
        trabalho.start()

    def _parar_comparacao(self) -> None:
        trabalho = self._comparacao_trabalho
        if trabalho is None:
            return
        self._comparacao_trabalho = None
        trabalho.cancelar()
        with cursor_espera():
            trabalho.wait(15000)
        self.painel_diferencas.terminar_progresso()

    def _comparacao_progresso(self, feitas: int, total: int, texto: str) -> None:
        if self.sender() is self._comparacao_trabalho and self._comparacao_pedido[0] is self.aba:
            self.painel_diferencas.atualizar_progresso(feitas, total, texto)

    def _comparacao_falhou(self, texto: str) -> None:
        if self.sender() is not self._comparacao_trabalho:
            return
        if self._comparacao_pedido[4]:  # era só uma atualização: não incomoda com janela
            self._status(texto.replace("\n", " "), 8000)
        else:
            self._erro(texto)

    def _comparacao_terminou(self) -> None:
        trabalho = self.sender()
        if trabalho is self._comparacao_trabalho:
            self._comparacao_trabalho = None
            self.painel_diferencas.terminar_progresso()
        if trabalho is not None:
            trabalho.deleteLater()

    def _comparacao_pronta(self, dados) -> None:
        from leitor.comparar import Comparacao

        if self.sender() is not self._comparacao_trabalho:
            return
        aba, nome, caminho, aba_outra, atualizar, versao = self._comparacao_pedido
        if aba not in self.abas() or not aba.documento.aberto:
            return
        resultado, palavras_aqui, palavras_outro = dados
        anterior = aba.comparacao
        comparacao = Comparacao(nome, caminho, resultado, palavras_aqui, palavras_outro, versao)
        comparacao.aba_outra = aba_outra
        if atualizar and anterior is not None and anterior.atual is not None:
            comparacao.atual = min(anterior.atual, len(resultado.diferencas) - 1) if resultado.diferencas else None
        aba.comparacao = comparacao
        self._realces_comparacao(aba)
        if aba is not self.aba:
            return
        self.painel_diferencas.mostrar(comparacao, aba.documento.nome)
        if atualizar:
            return
        total = len(resultado.diferencas)
        if total:
            self._ir_para_diferenca(0)
            self._status(tr("{total} diferença(s) com “{nome}”. Clique numa delas no painel para ver onde fica.").format(total=total, nome=nome), 8000)
        elif not (resultado.palavras_aqui or resultado.palavras_outro):
            self._erro(tr("Os dois documentos não têm texto (são escaneados?).\n\nUse OCR > Tornar pesquisável nos dois e compare de novo."))
        else:
            self._status(tr("Nenhuma diferença no texto em relação a “{nome}”.").format(nome=nome), 8000)

    def _atualizar_comparacao(self) -> None:
        """O documento mudou depois da comparação: refaz em segundo plano (o outro arquivo já foi lido)."""
        aba = self.aba
        comparacao = aba.comparacao
        if comparacao is None or not aba.documento.aberto or comparacao.versao == aba.documento.versao_paginas:
            return
        try:
            dados = aba.documento.copia_para_busca()
        except ErroDocumento:
            return
        self._iniciar_comparacao(aba, dados, (comparacao.palavras_outro, comparacao.resultado.sem_texto_outro),
                                 None, comparacao.nome_outro, comparacao.caminho_outro, comparacao.aba_outra,
                                 atualizar=True)

    def _realces_comparacao(self, aba: Aba) -> None:
        from leitor.painel_diferencas import cor_do_realce

        comparacao = aba.comparacao
        lista = []
        if comparacao is not None:
            for n, d in enumerate(comparacao.resultado.diferencas):
                atual = n == comparacao.atual
                for pagina, retangulo in d.marcas:
                    lista.append((pagina, retangulo, cor_do_realce(d.tipo, atual), atual))
        aba.visualizador.definir_realces("comparacao", lista)

    def _ir_para_diferenca(self, n: int) -> None:
        aba = self.aba
        comparacao = aba.comparacao
        if comparacao is None or not 0 <= n < len(comparacao.resultado.diferencas):
            return
        comparacao.atual = n
        self._realces_comparacao(aba)
        self.painel_diferencas.marcar_atual(n)
        diferenca = comparacao.resultado.diferencas[n]
        if diferenca.marcas:
            pagina, retangulo = diferenca.marcas[0]
            if 0 <= pagina < aba.documento.num_paginas:
                aba.visualizador.mostrar_retangulo(pagina, retangulo)

    def ver_no_outro(self, n: int) -> None:
        """Mostra o outro documento numa aba, no mesmo trecho, com as diferenças marcadas nele também."""
        origem = self.aba
        comparacao = origem.comparacao
        if comparacao is None:
            return
        if comparacao.caminho_outro is not None and origem.mesmo_arquivo(comparacao.caminho_outro):
            self._status(tr("O outro é a versão salva deste mesmo arquivo: ela não pode ser aberta ao mesmo tempo."),
                         8000)
            return
        destino = comparacao.aba_outra if comparacao.aba_outra in self.abas() else None
        if destino is None:
            if comparacao.caminho_outro is None:
                self._erro(tr("O outro documento não está mais aberto e não foi salvo num arquivo."))
                return
            self.abrir(comparacao.caminho_outro)
            destino = self._aba_do_arquivo(comparacao.caminho_outro)
            if destino is None:
                return  # não abriu (senha, erro)
        else:
            self._mudar_para(destino)
        inversa = comparacao.invertida(origem.documento.nome, origem.documento.caminho,
                                       destino.documento.versao_paginas)
        inversa.aba_outra = origem
        destino.comparacao = inversa
        comparacao.aba_outra = destino
        self.painel_diferencas.show()
        self.painel_diferencas.mostrar(inversa, destino.documento.nome)
        self._ir_para_diferenca(n)

    def exportar_comparacao(self) -> None:
        from leitor import comparar
        from leitor.documento import gravar_com_seguranca

        comparacao = self.aba.comparacao
        if comparacao is None:
            return
        destino = self._caminho_novo(tr("Salvar a lista de diferenças"), tr(" - diferenças.md"),
                                     tr("Texto Markdown (*.md);;Texto (*.txt)"), tr(".md"))
        if destino is None:
            return
        texto = comparar.relatorio(comparacao.resultado, self.documento.nome, comparacao.nome_outro)
        ok, _ = self._tentar(gravar_com_seguranca, texto.encode("utf-8"), destino)
        if ok:
            self._status(tr("Lista de diferenças salva: {destino}").format(destino=destino), 8000)

    def fechar_comparacao(self) -> None:
        aba = self.aba
        if self._comparacao_trabalho is not None and self._comparacao_pedido[0] is aba:
            self._parar_comparacao()
        aba.comparacao = None
        aba.visualizador.definir_realces("comparacao", [])
        self.painel_diferencas.mostrar(None, "")

    # ------------------------------------------------- onde você parou
    def _posicoes(self) -> dict:
        try:
            dados = json.loads(self.config.value("posicoes", "") or "{}")
        except (TypeError, ValueError):
            dados = {}
        return dados if isinstance(dados, dict) else {}

    def _guardar_posicao(self, aba: Aba | None = None) -> None:
        """Lembra a página e o zoom do documento (para reabrir no mesmo lugar)."""
        aba = aba or self.aba
        documento, visualizador = aba.documento, aba.visualizador
        if not documento.aberto or documento.caminho is None:
            return
        try:
            indice, ponto = visualizador.posicao_no_topo()
            dados = self._posicoes()
            dados[_chave_posicao(documento.caminho)] = {
                "p": int(indice), "x": round(float(ponto.x), 1), "y": round(float(ponto.y), 1),
                "z": round(float(visualizador.zoom), 4), "l": bool(visualizador.ajustar_a_largura),
                "t": int(time.time()),
            }
            if len(dados) > MAX_POSICOES:  # esquece os arquivos abertos há mais tempo
                recentes = sorted(dados.items(), key=lambda par: -int(par[1].get("t", 0)))[:MAX_POSICOES]
                dados = dict(recentes)
            self.config.setValue("posicoes", json.dumps(dados))
        except Exception:  # noqa: BLE001 - lembrar a posição é conforto, não pode atrapalhar
            log.exception("Falha ao guardar a posição do documento")

    def _restaurar_posicao(self) -> bool:
        """Volta à página e ao zoom em que o documento estava. True se mudou de lugar."""
        if not self.documento.aberto or self.documento.caminho is None:
            return False
        dados = self._posicoes().get(_chave_posicao(self.documento.caminho))
        if not isinstance(dados, dict):
            return False
        try:
            pagina = int(dados.get("p", 0))
            ponto = pymupdf.Point(float(dados.get("x", 0)), float(dados.get("y", 0)))
            if not 0 <= pagina < self.documento.num_paginas:
                return False
            if dados.get("l"):
                self.visualizador.definir_zoom(1, ajustar_a_largura=True)
            else:
                self.visualizador.definir_zoom(float(dados.get("z", self.visualizador.zoom)))
            self.visualizador.ir_para_ponto(pagina, ponto)
        except (TypeError, ValueError):
            return False
        return pagina > 0 or ponto.y > 1

    # ------------------------------------------------- exibição e impressão
    def _alternar_noturno(self, ligado: bool) -> None:
        for aba in self.abas():
            aba.visualizador.definir_noturno(ligado)
        self.config.setValue("exibir/noturno", bool(ligado))

    def _alternar_tela_cheia(self, ligado: bool) -> None:
        if self.a_tela_cheia.isChecked() != bool(ligado):
            self.a_tela_cheia.setChecked(bool(ligado))
        barras = [b for b in self.findChildren(QToolBar) if b.parent() is self]
        paineis = [d for d in self.findChildren(QDockWidget) if d.parent() is self]
        if ligado:
            self._antes_da_tela_cheia = {
                "estado": self.windowState(),
                "visiveis": [w for w in [self.menuBar(), self.statusBar(), self.lateral, self.barra_abas,
                                         *barras, *paineis] if w.isVisible()],
            }
            for w in self._antes_da_tela_cheia["visiveis"]:
                w.hide()
            self.showFullScreen()
            self.visualizador.setFocus()
            self.visualizador.mostrar_aviso(tr("Tela cheia: tecle Esc ou F11 para sair"))
        else:
            antes = getattr(self, "_antes_da_tela_cheia", None)
            if antes is None:
                return
            self._antes_da_tela_cheia = None
            self.visualizador.esconder_aviso()
            for w in antes["visiveis"]:
                w.show()
            self.setWindowState(antes["estado"] & ~Qt.WindowState.WindowFullScreen)
            if not (antes["estado"] & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen)):
                self.showNormal()

    def imprimir(self) -> None:
        if not self.documento.aberto:
            return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        total = self.documento.num_paginas
        impressora = QPrinter(QPrinter.PrinterMode.HighResolution)
        impressora.setDocName(self.documento.nome)
        dialogo = QPrintDialog(impressora, self)
        dialogo.setWindowTitle(tr("Imprimir"))
        dialogo.setMinMax(1, total)
        dialogo.setOption(QPrintDialog.PrintDialogOption.PrintPageRange, True)
        dialogo.setOption(QPrintDialog.PrintDialogOption.PrintCurrentPage, True)
        dialogo.setOption(QPrintDialog.PrintDialogOption.PrintSelection, False)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return
        self._mandar_para_impressora(impressora)

    def _mandar_para_impressora(self, impressora) -> None:
        """Imprime as páginas que a caixa de impressão escolheu, com a barra de andamento."""
        from leitor import impressao

        paginas = impressao.paginas_escolhidas(impressora, self.documento.num_paginas,
                                               self.visualizador.pagina_atual)
        espera = QProgressDialog(tr("Imprimindo..."), tr("Cancelar"), 0, len(paginas), self)
        espera.setWindowTitle(tr("Imprimir"))
        espera.setWindowModality(Qt.WindowModality.WindowModal)
        espera.setMinimumDuration(500)
        cancelado: list[bool] = []
        espera.canceled.connect(lambda: cancelado.append(True))

        def progresso(feitas: int, _total: int) -> None:
            espera.setValue(feitas)
            QApplication.processEvents()

        try:
            feitas = impressao.imprimir(self.documento.doc, impressora, paginas, progresso, lambda: bool(cancelado))
        except impressao.ImpressaoCancelada:
            self._status(tr("Impressão cancelada."))
            return
        except Exception as erro:  # noqa: BLE001 - mostra o problema em vez de fechar o programa
            log.exception("Falha ao imprimir")
            self._erro(tr("Não consegui imprimir:\n{erro}").format(erro=erro))
            return
        finally:
            espera.canceled.disconnect()
            espera.close()
        self._status(tr("{feitas} página(s) enviada(s) para a impressora.").format(feitas=feitas), 6000)

    # nomes em português para os botões da janela de visualização (o Qt traz em inglês)
    _TEXTOS_PREVIA = {
        "Next page": tr("Próxima página"), "Previous page": tr("Página anterior"), "First page": tr("Primeira página"),
        "Last page": tr("Última página"), "Fit width": tr("Ajustar à largura"), "Fit page": tr("Página inteira"),
        "Zoom in": tr("Aumentar"), "Zoom out": tr("Diminuir"), "Portrait": tr("Retrato (em pé)"),
        "Landscape": tr("Paisagem (deitada)"), "Show single page": tr("Uma página por vez"),
        "Show facing pages": tr("Duas páginas lado a lado"), "Show overview of all pages": tr("Todas as páginas"),
        "Print": tr("Imprimir..."), "Page setup": tr("Configurar a página (papel e margens)..."),
    }

    def visualizar_impressao(self) -> None:
        """Mostra as páginas como vão sair no papel. Dali dá para mudar o papel, a posição (retrato ou
        paisagem) e as margens, e imprimir (o botão de impressora abre a caixa "Imprimir")."""
        if not self.documento.aberto:
            return
        from PySide6.QtGui import QAction
        from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog

        impressora = QPrinter(QPrinter.PrinterMode.HighResolution)
        impressora.setDocName(self.documento.nome)
        dialogo = QPrintPreviewDialog(impressora, self)
        dialogo.setWindowTitle(tr("Visualizar impressão - {nome}").format(nome=self.documento.nome))
        for acao in dialogo.findChildren(QAction):
            texto = self._TEXTOS_PREVIA.get(acao.text())
            if texto:
                acao.setText(texto)
                acao.setToolTip(texto)
        dialogo.paintRequested.connect(self._pintar_impressao)
        dialogo.resize(max(900, self.width() * 3 // 4), max(700, self.height() * 9 // 10))
        self._dialogo_previa = dialogo  # os testes olham
        try:
            dialogo.exec()
        finally:
            self._dialogo_previa = None

    def _pintar_impressao(self, impressora) -> None:
        """Chamado pela visualização: para desenhar a prévia na tela, ou para imprimir de verdade (botão
        Imprimir dentro dela)."""
        from leitor import impressao

        if not impressao.e_previa(impressora):
            self._mandar_para_impressora(impressora)
            return
        paginas = impressao.paginas_escolhidas(impressora, self.documento.num_paginas,
                                               self.visualizador.pagina_atual)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            impressao.imprimir(self.documento.doc, impressora, paginas,
                               dpi_maximo=impressao.dpi_da_previa(self.documento.doc, paginas))
        except Exception as erro:  # noqa: BLE001
            log.exception("Falha na visualização de impressão")
            self._erro(tr("Não consegui mostrar a visualização de impressão:\n{erro}").format(erro=erro))
        finally:
            QApplication.restoreOverrideCursor()

    # -------------------------------------------------------- recentes
    def _recentes(self) -> list[str]:
        valor = self.config.value("recentes", [])
        if isinstance(valor, str):
            valor = [valor]
        return [c for c in (valor or []) if isinstance(c, str)]

    def _adicionar_recente(self, caminho: str) -> None:
        lista = [c for c in self._recentes() if c != caminho]
        lista.insert(0, caminho)
        self.config.setValue("recentes", lista[:MAX_RECENTES])
        self._atualizar_recentes()

    def _remover_recente(self, caminho: str) -> None:
        self.config.setValue("recentes", [c for c in self._recentes() if c != caminho])
        self._atualizar_recentes()

    def _atualizar_recentes(self) -> None:
        lista = self._recentes()
        self.menu_recentes.clear()
        nomes = [Path(c).name.lower() for c in lista]
        for caminho in lista:
            texto = Path(caminho).name
            if nomes.count(texto.lower()) > 1:  # dois "relatorio.pdf": mostra também a pasta de cada um
                texto = f"{texto}   ({Path(caminho).parent.name or Path(caminho).parent})"
            self.menu_recentes.addAction(texto.replace("&", "&&"), lambda c=caminho: self.abrir(c)).setToolTip(caminho)
        self.menu_recentes.setToolTipsVisible(True)
        self.menu_recentes.setEnabled(bool(lista))
        self.tela_inicial.mostrar_recentes(lista)

    # ================================================== páginas
    def girar(self, graus: int, paginas: list[int] | None = None) -> None:
        paginas = paginas or self._paginas_alvo()
        ok, _ = self._tentar(self.documento.girar, paginas, graus)
        if ok:
            self._apos_mudanca(selecionar=paginas if len(paginas) > 1 else None)

    def excluir(self, paginas: list[int] | None = None) -> None:
        paginas = paginas or self._paginas_alvo()
        ok, _ = self._tentar(self.documento.excluir, paginas)
        if ok:
            self._apos_mudanca(pagina=min(paginas[0], self.documento.num_paginas - 1))
            texto = tr("Página excluída") if len(paginas) == 1 else tr("{v} páginas excluídas").format(v=len(paginas))
            self._status(tr("{texto}. Ctrl+Z desfaz.").format(texto=texto))

    def _reordenar(self, ordem: list[int]) -> None:
        movidas = sorted(ordem.index(i) for i in self.miniaturas.originais_selecionados())
        ok, _ = self._tentar(self.documento.reordenar, ordem)
        self._apos_mudanca(selecionar=movidas if ok else None, pagina=movidas[0] if (ok and movidas) else None)

    def _mover(self, paginas: list[int], destino: int) -> None:
        ok, novas = self._tentar(self.documento.mover, paginas, destino)
        if ok:
            self._apos_mudanca(pagina=novas[0], selecionar=novas)

    def extrair(self, paginas: list[int] | None = None) -> None:
        paginas = paginas or self._paginas_alvo()
        base = Path(self.documento.nome).stem
        sugestao = self._pasta() / tr("{base} - páginas {paginas}.pdf").format(base=base, paginas=descrever(paginas))
        caminho, _ = QFileDialog.getSaveFileName(self, tr("Extrair páginas"), str(sugestao), FILTRO_PDF)
        if not caminho:
            return
        destino = Path(caminho)
        if destino.suffix.lower() != ".pdf":
            destino = destino.with_name(destino.name + ".pdf")
        ok, _ = self._tentar(self.documento.extrair, paginas, destino)
        if ok:
            self._lembrar_pasta(destino.parent)
            self._status(tr("Páginas {v} gravadas em {destino}").format(v=descrever(paginas), destino=destino), 8000)

    def inserir(self, posicao: int | None = None) -> None:
        if posicao is None:
            posicao = self.visualizador.pagina_atual + 1
        arquivos, _ = QFileDialog.getOpenFileNames(self, tr("Inserir PDF"), str(self._pasta()), FILTRO_PDF)
        if not arquivos:
            return
        primeira = posicao
        for arquivo in arquivos:
            ok, resultado = self._tentar(self.documento.inserir_pdf, arquivo, posicao)
            if not ok:
                break
            posicao = resultado[0] + resultado[1]
        self._lembrar_pasta(Path(arquivos[0]).parent)
        self._apos_mudanca(pagina=min(primeira, self.documento.num_paginas - 1))
        self._status(tr("PDF inserido. Ctrl+Z desfaz."))

    def separar(self) -> None:
        pasta = self.documento.caminho.parent if self.documento.caminho else self._pasta()
        dialogo = DialogoSeparar(self, self.documento, pasta)
        if not dialogo.exec():
            return
        ok, arquivos = self._tentar(
            self.documento.separar, dialogo.grupos, dialogo.pasta_escolhida, dialogo.nome_escolhido
        )
        if not ok:
            return
        caixa = QMessageBox(self)
        caixa.setWindowTitle(NOME)
        caixa.setText(tr("Pronto: {v} arquivo(s) criados em\n{pasta_escolhida}").format(v=len(arquivos), pasta_escolhida=dialogo.pasta_escolhida))
        abrir_pasta = caixa.addButton(tr("Abrir a pasta"), QMessageBox.ButtonRole.ActionRole)
        caixa.addButton("OK", QMessageBox.ButtonRole.AcceptRole)
        caixa.exec()
        if caixa.clickedButton() is abrir_pasta:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(dialogo.pasta_escolhida)))

    def desfazer(self) -> None:
        ok, descricao = self._tentar(self.documento.desfazer)
        if ok and descricao:
            self._apos_mudanca()
            self._status(tr("Desfeito: {descricao}").format(descricao=descricao))

    def refazer(self) -> None:
        ok, descricao = self._tentar(self.documento.refazer)
        if ok and descricao:
            self._apos_mudanca()
            self._status(tr("Refeito: {descricao}").format(descricao=descricao))

    # ================================================ anotações
    def _destacar(self, indice: int, retangulos: list) -> None:
        ok, _ = self._tentar(self.documento.marcar, indice, retangulos, self._estilo_marcacao, self._cor_marcacao)
        if ok:
            self._apos_mudanca()

    def _nova_caixa_texto(self, indice: int, retangulo) -> None:
        texto = pedir_texto_nota(self, tr("Caixa de texto"), rotulo=tr("Texto da caixa:"))
        if texto is None or not texto.strip():
            return
        ok, _ = self._tentar(self.documento.adicionar_caixa_texto, indice, retangulo, texto)
        if ok:
            self._apos_mudanca()
            self._status(tr("Caixa de texto criada. Dois cliques nela para mudar o texto."))

    def _nova_nota(self, indice: int, ponto) -> None:
        texto = pedir_texto_nota(self, tr("Nova nota"))
        if texto is None:
            return
        ok, _ = self._tentar(self.documento.adicionar_nota, indice, ponto, texto)
        if ok:
            self._apos_mudanca()

    def _editar_nota(self, indice: int, xref: int) -> None:
        anotacao = next((a for a in self.visualizador.anotacoes(indice) if a["xref"] == xref), None)
        atual = anotacao["texto"] if anotacao else ""
        caixa = bool(anotacao) and anotacao["tipo"] == "FreeText"
        texto = pedir_texto_nota(self, tr("Editar caixa de texto") if caixa else tr("Editar nota"), atual,
                                 rotulo=tr("Texto da caixa:") if caixa else tr("Texto da nota:"))
        if texto is None or texto == atual or (caixa and not texto.strip()):
            return
        ok, _ = self._tentar(self.documento.editar_nota, indice, xref, texto)
        if ok:
            self._apos_mudanca()

    def _excluir_anotacao(self, indice: int, xref: int) -> None:
        ok, _ = self._tentar(self.documento.excluir_anotacao, indice, xref)
        if ok:
            self._apos_mudanca()
            self._status(tr("Anotação excluída. Ctrl+Z desfaz."))

    # ===================================================== formulário
    def _preencher_campo(self, aba: Aba, indice: int, xref: int, valor) -> None:
        """Põe o valor no campo (o pedido vem da página: um clique ou o texto digitado)."""
        if aba not in self.abas() or not aba.documento.aberto:
            return
        ok, mudou = self._tentar(aba.documento.preencher_campo, indice, xref, valor)
        if not ok or not mudou:
            return
        if aba is self.aba:
            self._apos_mudanca()
        else:  # a aba saiu da tela enquanto o campo era digitado
            aba.visualizador.recarregar()
            self._atualizar_titulo_aba(aba)

    def _avisar_formulario(self) -> None:
        from leitor import formulario

        if not self.documento.aberto:
            return
        if self.documento.tem_formulario:
            texto = tr("Este PDF é um formulário: clique num campo para preencher. Tab passa para o próximo.")
            self.visualizador.mostrar_aviso(texto, 5000)
            self._status(texto, 10000)
        elif formulario.tem_xfa(self.documento.doc):
            texto = (tr("Este PDF é um formulário dinâmico (XFA). O Loose PDF não preenche esse tipo: use o Adobe Reader para ele."))
            self.visualizador.mostrar_aviso(texto, 7000)
            self._status(texto, 15000)

    def _alternar_campos(self, ligado: bool) -> None:
        for aba in self.abas():
            aba.visualizador.definir_mostrar_campos(ligado)
        self.config.setValue("formulario/mostrar_campos", bool(ligado))

    def proximo_campo_vazio(self) -> None:
        if not self.documento.aberto:
            return
        self._escolher_ferramenta_selecionar()
        if not self.visualizador.primeiro_campo_vazio():
            self._status(tr("Todos os campos já têm resposta."), 6000)

    def _escolher_ferramenta_selecionar(self) -> None:
        """Os campos só respondem ao clique com a ferramenta Selecionar."""
        if self._ferramenta_escolhida() != Ferramenta.SELECIONAR:
            self.a_selecionar.trigger()

    def limpar_formulario(self) -> None:
        if not self.documento.tem_formulario:
            return
        resposta = QMessageBox.question(
            self, NOME, tr("Apagar as respostas de todos os campos do formulário?\n\nOs campos bloqueados pelo próprio PDF ficam como estão. Ctrl+Z desfaz."),
        )
        if resposta != QMessageBox.StandardButton.Yes:
            return
        ok, total = self._tentar(self.documento.limpar_formulario)
        if ok:
            self._apos_mudanca()
            self._status(tr("Formulário limpo ({total} campo(s) tinham resposta). Ctrl+Z desfaz.").format(total=total), 8000)

    def fixar_formulario(self) -> None:
        if not self.documento.tem_formulario:
            return
        resposta = QMessageBox.question(
            self, NOME,
            tr("Fixar as respostas?\n\nOs campos viram parte da página: o que está escrito fica como está e ninguém mais consegue mudar, nem você, depois de salvar. Bom para mandar o formulário pronto.\n\nDica: use “Salvar como” depois, para guardar a cópia fixada com outro nome e manter o original preenchível. Ctrl+Z desfaz enquanto o arquivo não for salvo."),
        )
        if resposta != QMessageBox.StandardButton.Yes:
            return
        ok, total = self._tentar(self.documento.fixar_formulario)
        if ok:
            self._apos_mudanca()
            self._status(tr("{total} campo(s) fixados na página. Ctrl+Z desfaz.").format(total=total), 8000)

    def _copiar(self, texto: str) -> None:
        QApplication.clipboard().setText(texto)
        self._status(tr("Texto copiado."))

    # ===================================================== busca
    def _buscar(self, termo: str, passo: int) -> None:
        termo = termo.strip()
        if not termo or not self.documento.aberto:
            return
        if termo != self._busca_termo:
            self._busca_termo = termo
            with cursor_espera():
                self._busca_resultados = self.documento.buscar(termo)
            self._busca_atual = None
        if not self._busca_resultados:
            self.barra_busca.resultado.setText(tr("Nada encontrado"))
            self.visualizador.definir_busca([], None)
            return
        n = len(self._busca_resultados)
        if self._busca_atual is None:
            pagina = self.visualizador.pagina_atual
            depois = [i for i, (p, _) in enumerate(self._busca_resultados) if p >= pagina]
            self._busca_atual = depois[0] if (depois and passo > 0) else (0 if passo > 0 else n - 1)
        else:
            self._busca_atual = (self._busca_atual + passo) % n
        self._mostrar_resultado()

    def _mostrar_resultado(self) -> None:
        n = len(self._busca_resultados)
        indice, retangulo = self._busca_resultados[self._busca_atual]
        self.visualizador.definir_busca(self._busca_resultados, self._busca_atual)
        self.visualizador.mostrar_retangulo(indice, retangulo)
        self.barra_busca.resultado.setText(tr("{v} de {n}").format(v=self._busca_atual + 1, n=n))

    def _refazer_busca(self) -> None:
        self._busca_resultados = self.documento.buscar(self._busca_termo) if self.documento.aberto else []
        if not self._busca_resultados:
            self._busca_atual = None
            self.barra_busca.resultado.setText(tr("Nada encontrado"))
            self.visualizador.definir_busca([], None)
            return
        self._busca_atual = min(self._busca_atual or 0, len(self._busca_resultados) - 1)
        self.visualizador.definir_busca(self._busca_resultados, self._busca_atual)
        self.barra_busca.resultado.setText(tr("{v} de {v2}").format(v=self._busca_atual + 1, v2=len(self._busca_resultados)))

    def _limpar_busca(self, fechar_barra: bool = False) -> None:
        self._busca_termo = ""
        self._busca_resultados = []
        self._busca_atual = None
        self.barra_busca.resultado.setText("")
        self.visualizador.definir_busca([], None)
        if fechar_barra and self.barra_busca.isVisible():
            self.barra_busca.hide()

    # ===================================================== marcadores
    def mostrar_anotacoes(self) -> None:
        if not self.lateral.isVisible():
            self.a_miniaturas.setChecked(True)
        self.lateral.setCurrentWidget(self.pilha_anotacoes)
        self.painel_anotacoes.arvore.setFocus()

    def _ir_para_anotacao(self, indice: int, retangulo) -> None:
        self.visualizador.lembrar_posicao()
        self.visualizador.mostrar_retangulo(indice, retangulo)

    def mostrar_marcadores(self) -> None:
        if not self.lateral.isVisible():
            self.a_miniaturas.setChecked(True)
        self.lateral.setCurrentWidget(self.pilha_marcadores)
        self.painel_marcadores.arvore.setFocus()

    def novo_marcador(self) -> None:
        if not self.documento.aberto:
            return
        self.mostrar_marcadores()
        self.painel_marcadores.novo()

    def _ao_mudar_historico(self, tem: bool) -> None:
        self.a_voltar.setEnabled(tem)
        if tem:
            self._status(tr("Para voltar ao ponto anterior: Alt+← (ou o botão voltar do mouse)."), 5000)

    def _marcador_da_pagina(self, pagina: int, ponto, sugestao: str) -> None:
        """Marcador pedido no menu do botão direito (com o texto selecionado ou no ponto clicado)."""
        if not self.documento.aberto:
            return
        self.mostrar_marcadores()
        self.painel_marcadores.novo(destino=(pagina, ponto), sugestao=sugestao or None)

    def _titulo_sugerido(self, pagina: int, ponto) -> str:
        """Nome sugerido para um marcador: o texto escolhido ou a primeira linha a partir do alto da tela."""
        if self.visualizador.tem_selecao():
            texto = " ".join(self.visualizador.texto_selecionado().split())
            if texto:
                return texto[:120]
        try:
            giro = self.documento.pagina(pagina).rotation_matrix
            topo = (ponto * giro).y if ponto is not None else 0.0
            linhas: dict[tuple[int, int], list] = {}
            for palavra in self.documento.palavras(pagina):
                caixa = pymupdf.Rect(palavra[:4]) * giro
                linhas.setdefault((palavra[5], palavra[6]), []).append((caixa, palavra[4]))
            candidatas = []
            for palavras in linhas.values():
                y0 = min(c.y0 for c, _ in palavras)
                if y0 >= topo - 3:
                    texto = " ".join(t for _, t in sorted(palavras, key=lambda p: p[0].x0))
                    if sum(ch.isalpha() for ch in texto) >= 2:
                        candidatas.append((y0, texto))
            if candidatas:
                return " ".join(min(candidatas)[1].split())[:120]
        except Exception:  # noqa: BLE001 - só uma sugestão
            pass
        return tr("Página {v}").format(v=pagina + 1)

    def _alterar_marcadores(self, lista, descricao: str, selecionar: int) -> None:
        ok, _ = self._tentar(self.documento.definir_marcadores, lista, descricao)
        self.painel_marcadores.recarregar(selecionar if ok and selecionar >= 0 else None)
        if ok:
            self.atualizar_interface()
            self._status(tr("{descricao}. Para voltar atrás: Ctrl+Z.").format(descricao=descricao), 4000)

    def gerar_indice(self) -> None:
        """Procura o sumário e os títulos em segundo plano e mostra o resultado para conferir."""
        from leitor.dialogo_indice import DialogoIndice, TrabalhoIndice

        if not self.documento.aberto:
            return
        try:
            dados = self.documento.copia_para_busca()
        except ErroDocumento as erro:
            self._erro(str(erro))
            return
        trabalho = TrabalhoIndice(dados, self)
        espera = QProgressDialog(tr("Procurando o sumário e os títulos do documento..."), tr("Cancelar"), 0,
                                 self.documento.num_paginas, self)
        espera.setWindowTitle(tr("Índice automático"))
        espera.setWindowModality(Qt.WindowModality.WindowModal)
        espera.setMinimumDuration(400)
        cancelado = []
        espera.canceled.connect(lambda: (cancelado.append(True), trabalho.cancelar()))
        trabalho.progresso.connect(lambda feitas, _total: espera.setValue(feitas))
        trabalho.start()
        while not trabalho.wait(30):
            QApplication.processEvents()
        espera.canceled.disconnect()  # fechar a janelinha também avisaria "cancelado"
        espera.close()
        if cancelado:
            return
        if trabalho.erro:
            self._erro(trabalho.erro)
            return
        if not trabalho.propostas:
            texto = (tr("Não achei um sumário nem títulos com cara de título (letra maior, negrito ou numeração).\n\nVocê pode criar os marcadores à mão: deixe o ponto no alto da tela e tecle Ctrl+B."))
            if trabalho.avisos:
                texto += "\n\n" + "\n".join(trabalho.avisos)
            QMessageBox.information(self, tr("Índice automático"), texto)
            return
        atuais = self.documento.marcadores()
        dialogo = DialogoIndice(trabalho.propostas, trabalho.avisos, len(atuais), self)
        dialogo.irPara.connect(lambda pagina, ponto: self.visualizador.ir_para_ponto(pagina, ponto))
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return
        escolhidos = dialogo.resultado()
        if not escolhidos:
            return
        nova = escolhidos if (dialogo.trocar or not atuais) else atuais + escolhidos
        self.mostrar_marcadores()
        self._alterar_marcadores(nova, tr("Índice automático"), 0)

    def inserir_sumario(self) -> None:
        if not self.documento.aberto:
            return
        if not any(m.tem_destino for m in self.documento.marcadores()):
            resposta = QMessageBox.question(
                self, tr("Inserir sumário"),
                tr("O sumário é feito a partir dos marcadores, e este documento ainda não tem.\n\nGerar o índice automaticamente agora?"),
            )
            if resposta == QMessageBox.StandardButton.Yes:
                self.gerar_indice()
            return
        antigas = self.documento.paginas_de_sumario()
        trocar = False
        if antigas:
            caixa = QMessageBox(self)
            caixa.setIcon(QMessageBox.Icon.Question)
            caixa.setWindowTitle(tr("Inserir sumário"))
            caixa.setText(tr("Este documento já tem página de sumário ({v}).\n\nTrocar pelo sumário novo, feito com os marcadores de agora?").format(v=_lista_de_paginas(antigas)))
            botao_trocar = caixa.addButton(tr("Trocar"), QMessageBox.ButtonRole.AcceptRole)
            botao_manter = caixa.addButton(tr("Manter os dois"), QMessageBox.ButtonRole.ActionRole)
            caixa.addButton(tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
            caixa.setDefaultButton(botao_trocar)
            caixa.exec()
            if caixa.clickedButton() is botao_trocar:
                trocar = True
            elif caixa.clickedButton() is not botao_manter:
                return
        if trocar:
            posicao = antigas[0]  # o novo fica no lugar do antigo
            onde = posicao
        else:
            atual = self.visualizador.pagina_atual
            opcoes = [tr("No começo do documento"), tr("Depois da primeira página (capa)"),
                      tr("Antes da página atual ({v})").format(v=atual + 1)]
            escolha, ok = QInputDialog.getItem(self, tr("Inserir sumário"), tr("Onde pôr a página de sumário?"),
                                               opcoes, 0, False)
            if not ok:
                return
            posicao = {opcoes[0]: 0, opcoes[1]: min(1, self.documento.num_paginas), opcoes[2]: atual}[escolha]
            onde = posicao
        ok, quantas = self._tentar(self.documento.inserir_sumario, posicao, tr("Sumário"), trocar)
        if ok:
            self._apos_mudanca(pagina=onde, manter_posicao=False)
            feito = "trocado" if trocar else "inserido"
            self._status(tr("Sumário {feito} na página {v} ({quantas} página(s)). Cada linha é um link para o trecho. Para voltar atrás: Ctrl+Z.").format(feito=feito, v=onde + 1, quantas=quantas), 8000)

    def excluir_sumario(self) -> None:
        if not self.documento.aberto:
            return
        paginas = self.documento.paginas_de_sumario()
        if not paginas:
            QMessageBox.information(
                self, tr("Excluir sumário"),
                tr("Este documento não tem página de sumário feita pelo programa.\n\nUm sumário que já veio no PDF pode ser excluído como qualquer página: escolha a página nas miniaturas e tecle Delete (ou use Páginas > Excluir páginas)."),
            )
            return
        resposta = QMessageBox.question(
            self, tr("Excluir sumário"),
            tr("Excluir a página de sumário ({v})?\n\nO marcador do sumário sai junto. Para voltar atrás: Ctrl+Z.").format(v=_lista_de_paginas(paginas)),
        )
        if resposta != QMessageBox.StandardButton.Yes:
            return
        ok, quantas = self._tentar(self.documento.excluir_sumario)
        if ok:
            self._apos_mudanca(pagina=paginas[0], manter_posicao=False)  # a página que veio depois do sumário
            self._status(tr("Sumário excluído ({quantas} página(s)). Para voltar atrás: Ctrl+Z.").format(quantas=quantas), 6000)

    def _link_externo(self, link) -> None:
        """Links para fora do documento não são abertos: mostra o endereço, que dá para copiar."""
        caixa = QMessageBox(self)
        caixa.setIcon(QMessageBox.Icon.Information)
        caixa.setWindowTitle(tr("Link para fora do documento"))
        caixa.setTextFormat(Qt.TextFormat.PlainText)  # o endereço vem do PDF: nada de formatação
        endereco = link.endereco or tr("(sem endereço)")
        # espaços invisíveis depois das barras, para endereços longos quebrarem a linha
        quebravel = "".join(c + "\u200b" if c in "/?&=" else c for c in endereco[:600])
        if link.tipo == "site":
            texto = (tr("Este link leva para um endereço da internet:\n\n{quebravel}\n\nPor segurança, o {NOME} não abre links para fora do documento. Se você confia no endereço, copie e abra no navegador.").format(quebravel=quebravel, NOME=NOME))
        else:
            texto = (tr("Este link tenta abrir outro arquivo ou programa:\n\n{quebravel}\n\nPor segurança, o {NOME} não abre arquivos nem programas a partir de links.").format(quebravel=quebravel, NOME=NOME))
        caixa.setText(texto)
        copiar = caixa.addButton(tr("Copiar endereço"), QMessageBox.ButtonRole.ActionRole)
        caixa.addButton(tr("Fechar"), QMessageBox.ButtonRole.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is copiar and link.endereco:
            self._copiar(link.endereco)

    # ============================================ busca inteligente
    def abrir_busca_inteligente(self) -> None:
        texto = self.visualizador.texto_selecionado().strip() if self.visualizador.tem_selecao() else ""
        if not texto or len(texto) > 200:
            texto = self.barra_busca.campo.text().strip() if self.barra_busca.isVisible() else ""
        self.painel_busca.focar(" ".join(texto.split()))

    def _mostrar_busca_inteligente(self, destaques, atual: int, pagina: int, retangulo) -> None:
        # a busca comum (Ctrl+F) deixa de valer: os destaques agora são os da busca inteligente
        self._busca_termo = ""
        self._busca_resultados = []
        self._busca_atual = None
        self.barra_busca.resultado.setText("")
        self.visualizador.definir_busca(destaques, atual)
        self.visualizador.mostrar_retangulo(pagina, retangulo)

    def busca_limpar_memoria(self) -> None:
        from leitor.busca import servico as servico_busca

        tamanho = servico_busca.tamanho_memoria()
        resposta = QMessageBox.question(
            self,
            NOME,
            tr("Apagar a memória da busca inteligente?\n\nEla ocupa {v:.1f} MB e guarda os cálculos da busca por significado dos documentos já abertos. Se for apagada, a próxima busca em cada documento demora mais.").format(v=tamanho / 1048576),
        )
        if resposta == QMessageBox.StandardButton.Yes:
            apagados = servico_busca.limpar_memoria()
            self._status(tr("Memória da busca apagada ({apagados} arquivo(s)).").format(apagados=apagados), 6000)

    # ======================================================== OCR
    def _iniciar_ocr(self, tipo: str, paginas: list[int], area=None) -> bool:
        """Começa uma leitura em segundo plano. Só uma leitura por vez."""
        if not self.documento.aberto or not paginas:
            return False
        if self._trabalho is not None:
            self._status(tr("Aguarde: o OCR ainda está lendo (ou clique em Cancelar no painel)."), 6000)
            self.painel_ocr.show()
            return False
        try:
            with cursor_espera():
                dados, lista = self.documento.copia_para_ocr(paginas)
        except ErroDocumento as erro:
            self._erro(str(erro))
            return False
        if tipo == "ia":
            trabalho = TrabalhoIA(dados, lista, self)
        else:
            usar_placa = self.a_ocr_placa.isEnabled() and self.a_ocr_placa.isChecked()
            trabalho = TrabalhoOCR(dados, lista, area, self, usar_placa=usar_placa)
        trabalho.paginaPronta.connect(self._ocr_pagina_pronta)
        trabalho.progresso.connect(self.painel_ocr.atualizar_progresso)
        trabalho.falhou.connect(self._erro)
        trabalho.finished.connect(self._ocr_terminou)
        self._trabalho = trabalho
        self._trabalho_aba = self.aba
        self._trabalho_tipo = tipo
        self._trabalho_xrefs = {i: self.documento.xref_pagina(i) for i in lista}
        self._trabalho_resultados = {}
        self.painel_ocr.show()
        self.painel_ocr.raise_()
        self.painel_ocr.iniciar_progresso("Preparando a IA..." if tipo == "ia" else "Preparando o OCR...")
        trabalho.start()
        return True

    def ocr_ler_paginas(self, paginas: list[int]) -> None:
        self._iniciar_ocr("ler", paginas)

    def ocr_ler_area(self, indice: int, area) -> None:
        self._iniciar_ocr("area", [indice], area)

    def ocr_ler_formula(self, indice: int, area) -> None:
        """A IA lê a fórmula da área e mostra o LaTeX (com a imagem, para comparar)."""
        if not self.documento.aberto:
            return
        from leitor.dialogo_formula import DialogoFormula, TrabalhoFormula, imagem_da_area
        from leitor.ocr import docling, formulas, ia

        if not ia.baixado():
            QMessageBox.information(
                self, tr("Ler fórmula"),
                tr("O modelo de IA ainda não está neste computador.\n\nNa pasta do programa, dê dois cliques em baixar_ia.bat. Ele baixa o modelo uma vez só e confere cada arquivo.\n\nDepois, é só usar esta opção de novo."),
            )
            return
        if not servico_ocr.componentes_instalados():
            self._erro(tr("A leitura com IA precisa de componentes que ainda não estão instalados.\n\nFeche o programa e rode o instalar.bat de novo: ele instala só o que falta."))
            return
        if self._trabalho is not None and self._trabalho_tipo == "ia":
            self._erro(tr("A IA está convertendo páginas agora. Espere terminar (ou cancele no painel de texto reconhecido) e leia a fórmula de novo."))
            return
        area = pymupdf.Rect(area)
        try:
            pagina = self.documento.pagina(indice)
            folha = docling.folha_da_formula(pagina, area)
            imagem = imagem_da_area(pagina, area)
        except Exception as erro:  # noqa: BLE001
            self._erro(tr("Não consegui recortar a fórmula:\n{erro}").format(erro=erro))
            return
        chave = ia.chave_formula(folha.impressao)
        memoria = ia.CacheIA()
        resultado = memoria.ler(chave)
        if resultado is None:
            trabalho = TrabalhoFormula(folha.pagina.parent.tobytes(), folha.dividir, folha.simbolo, self)
            espera = QProgressDialog(tr("A IA está lendo a fórmula..."), tr("Cancelar"), 0, 0, self)
            espera.setWindowTitle(tr("Ler fórmula"))
            espera.setWindowModality(Qt.WindowModality.WindowModal)
            espera.setMinimumDuration(300)
            espera.canceled.connect(trabalho.cancelar)
            trabalho.progresso.connect(espera.setLabelText)
            trabalho.start()
            while not trabalho.wait(30):
                QApplication.processEvents()
            espera.canceled.disconnect()
            espera.close()
            if trabalho.foi_cancelado():
                return
            if trabalho.erro or trabalho.resultado is None:
                self._erro(tr("A IA não conseguiu ler a fórmula:\n{v}").format(v=trabalho.erro or tr("sem resultado")))
                return
            resultado = trabalho.resultado
            memoria.gravar(chave, resultado)
        formula = formulas.ler_resultado(resultado.doctags, simbolo=folha.simbolo)
        DialogoFormula(self, imagem, formula, bruto=resultado.doctags, segundos=resultado.segundos,
                       da_memoria=resultado.da_memoria).exec()

    def ocr_tornar_pesquisavel(self) -> None:
        if not self.documento.aberto:
            return
        dialogo = DialogoPesquisavel(
            self, self.documento, self.visualizador.pagina_atual, self.miniaturas.indices_selecionados()
        )
        if dialogo.exec():
            self._iniciar_ocr("pesquisavel", dialogo.paginas)

    def ocr_converter_ia(self) -> None:
        """Converte páginas difíceis com a IA (Granite-Docling), se o modelo já foi baixado."""
        if not self.documento.aberto:
            return
        from leitor.ocr import ia

        if not ia.baixado():
            QMessageBox.information(
                self, tr("Converter com IA"),
                tr("O modelo de IA ainda não está neste computador.\n\nNa pasta do programa, dê dois cliques em baixar_ia.bat. Ele baixa cerca de 350 MB, uma vez só, e confere cada arquivo.\n\nDepois, é só usar esta opção de novo."),
            )
            return
        if not servico_ocr.componentes_instalados():
            self._erro(tr("A conversão com IA precisa de componentes que ainda não estão instalados.\n\nFeche o programa e rode o instalar.bat de novo: ele instala só o que falta."))
            return
        dialogo = DialogoConverterIA(
            self, self.documento, self.visualizador.pagina_atual, self.miniaturas.indices_selecionados()
        )
        if dialogo.exec():
            self._iniciar_ocr("ia", dialogo.paginas)

    def ocr_cancelar(self) -> None:
        if self._trabalho is not None:
            self._trabalho.cancelar()
            self.painel_ocr.estado.setText(tr("Cancelando..."))
            self.painel_ocr.botao_cancelar.setEnabled(False)

    def _parar_ocr(self) -> None:
        """Cancela a leitura em andamento e espera ela parar (antes de trocar de documento)."""
        trabalho = self._trabalho
        if trabalho is None:
            return
        trabalho.cancelar()
        with cursor_espera():
            # a IA só confere o pedido de cancelar entre um pedaço e outro do trabalho: pode demorar mais
            trabalho.wait(60000 if self._trabalho_tipo == "ia" else 15000)
        self._trabalho = None
        self._trabalho_aba = None
        self.painel_ocr.terminar_progresso()

    def _indice_atual_do_xref(self, xref: int, aba: Aba | None = None) -> int | None:
        documento = (aba or self.aba).documento
        for i in range(documento.num_paginas):
            if documento.xref_pagina(i) == xref:
                return i
        return None

    def _ocr_pagina_pronta(self, indice: int, resultado) -> None:
        if self.sender() is not self._trabalho:
            return  # resultado de uma leitura antiga, já cancelada
        xref = self._trabalho_xrefs.get(indice)
        aba = self._trabalho_aba
        if xref is None or aba is None:
            return
        self._trabalho_resultados[xref] = resultado
        # guarda na memória da aba do documento lido (o painel usa a mesma, se for a aba da tela)
        if self._trabalho_tipo == "ia":
            aba.ocr_ia[xref] = resultado
        else:
            (aba.ocr_areas if resultado.area else aba.ocr_paginas)[xref] = resultado
        if aba is not self.aba:
            return  # o documento lido não está na tela: o texto aparece quando a aba dele for escolhida
        atual = self._indice_atual_do_xref(xref)
        if atual is None:
            return
        if self._trabalho_tipo == "area" or len(self._trabalho_xrefs) == 1 or atual == self.visualizador.pagina_atual:
            self.painel_ocr.mostrar(atual, preferir_area=self._trabalho_tipo == "area",
                                    preferir_ia=self._trabalho_tipo == "ia")

    def _ocr_terminou(self) -> None:
        trabalho = self.sender()
        if trabalho is not self._trabalho:
            if trabalho is not None:
                trabalho.deleteLater()
            return
        aba = self._trabalho_aba
        self._trabalho = None
        self._trabalho_aba = None
        self.painel_ocr.terminar_progresso()
        tipo = self._trabalho_tipo
        resultados = dict(self._trabalho_resultados)
        trabalho.deleteLater()
        if trabalho.erro or aba is None or aba not in self.abas():
            return
        if trabalho.foi_cancelado():
            if tipo == "ia":
                if len(resultados) == 1:
                    feitas = tr(" A página já convertida fica no painel.")
                else:
                    feitas = tr(" As {v} páginas já convertidas ficam no painel.").format(v=len(resultados)) if resultados else ""
                self._status(tr("Conversão com IA cancelada.{feitas}").format(feitas=feitas), 8000)
                return
            extra = tr(" Nada foi alterado no PDF.") if tipo == "pesquisavel" else ""
            self._status(tr("Leitura cancelada.{extra}").format(extra=extra), 6000)
            return
        if trabalho.erros_paginas:
            self._avisar_paginas_com_erro(trabalho.erros_paginas, tipo, len(trabalho.paginas))
            if not resultados:
                return
        if tipo == "pesquisavel":
            self._aplicar_camada(resultados, aba)
        elif tipo == "ia":
            incompletas = sorted(r.indice + 1 for r in resultados.values() if r.avisos)
            if len(resultados) == 1:
                texto = tr("Página convertida com IA. Veja o painel de texto reconhecido.")
            else:
                texto = tr("{v} páginas convertidas com IA. Veja o painel de texto reconhecido.").format(v=len(resultados))
            if len(incompletas) == 1:
                texto += tr(" Atenção: a página {v} pode estar incompleta.").format(v=incompletas[0])
            elif incompletas:
                texto += tr(" Atenção: as páginas {v} podem estar incompletas.").format(v=', '.join(map(str, incompletas)))
            self._status(texto, 10000)
        elif tipo == "area":
            r = next(iter(resultados.values()), None)
            linhas = len(r.linhas) if r else 0
            self._status(tr("Área lida: {linhas} linha(s) de texto.").format(linhas=linhas), 6000)
        else:
            onde = f" ({trabalho.dispositivo})" if trabalho.dispositivo else ""
            self._status(tr("Texto lido: {v} página(s){onde}. Veja o painel de texto reconhecido.").format(v=len(resultados), onde=onde), 6000)
            if aba is self.aba:
                self.painel_busca.documento_mudou()  # o texto lido passa a entrar na busca inteligente
        if trabalho.aviso_dispositivo:
            self._status(trabalho.aviso_dispositivo, 15000)

    def _avisar_paginas_com_erro(self, erros: list[tuple[int, str]], tipo: str, total: int) -> None:
        paginas = ", ".join(str(i + 1) for i, _ in erros[:20]) + (" ..." if len(erros) > 20 else "")
        exemplo = erros[0][1]
        resto = ""
        if total > len(erros):
            if tipo == "pesquisavel":
                resto = tr(" As outras páginas vão ficar pesquisáveis normalmente.")
            else:
                resto = tr(" As outras páginas foram lidas normalmente.")
        QMessageBox.warning(
            self,
            NOME,
            tr("Não consegui ler {v} {paginas}.{resto}\n\nErro: {exemplo}\n\nOs detalhes ficam em {arquivo}.").format(arquivo=ARQUIVO_LOG, v=tr("a página") if len(erros) == 1 else tr("as páginas"), paginas=paginas, resto=resto, exemplo=exemplo),
        )

    def _aplicar_camada(self, resultados: dict, aba: Aba | None = None) -> None:
        """Põe no PDF a camada de texto das páginas lidas (procura cada página pelo xref)."""
        aba = aba or self.aba
        por_indice = {}
        for xref, resultado in resultados.items():
            indice = self._indice_atual_do_xref(xref, aba)
            if indice is not None and resultado.linhas:
                por_indice[indice] = resultado
        if not por_indice:
            self._status(tr("O OCR não achou texto nas páginas escolhidas. Nada foi alterado."), 8000)
            return
        ok, palavras = self._tentar(aba.documento.tornar_pesquisavel, por_indice)
        if ok:
            if aba is self.aba:
                self._apos_mudanca()
            else:
                self._recarregar_aba(aba)
            n = len(por_indice)
            texto = tr("1 página agora é pesquisável") if n == 1 else tr("{n} páginas agora são pesquisáveis").format(n=n)
            onde = "" if aba is self.aba else f"{aba.documento.nome}: "
            self._status(tr("{onde}{texto} ({palavras} palavras). Salve para guardar (Ctrl+S); Ctrl+Z desfaz.").format(onde=onde, texto=texto, palavras=palavras), 10000)

    def _recarregar_aba(self, aba: Aba) -> None:
        """Atualiza as partes de uma aba que não está na tela (o documento dela mudou)."""
        aba.visualizador.recarregar()
        aba.miniaturas.recarregar()
        aba.painel_marcadores.recarregar()
        aba.painel_anotacoes.marcar_sujo()
        self._atualizar_titulo_aba(aba)

    def _ocr_trocar_placa(self, ligado: bool) -> None:
        self.config.setValue("ocr/usar_placa", bool(ligado))
        if ligado:
            self._status(tr("O OCR vai usar a placa de vídeo (a partir da próxima leitura)."), 6000)
        else:
            self._status(tr("O OCR vai usar só o processador (a partir da próxima leitura)."), 6000)

    def ocr_limpar_memoria(self) -> None:
        cache = CacheOCR()
        tamanho = cache.tamanho()
        resposta = QMessageBox.question(
            self,
            NOME,
            tr("Apagar a memória do OCR?\n\nEla guarda o texto já reconhecido ({v:.1f} MB), para não ler as mesmas páginas de novo. Fica só neste computador, em:\n{pasta}").format(v=tamanho / 1_048_576, pasta=cache.pasta),
        )
        if resposta == QMessageBox.StandardButton.Yes:
            apagados = cache.limpar()
            self._status(tr("Memória do OCR apagada ({apagados} página(s)).").format(apagados=apagados))

    # ===================================================== janela
    def receber_arquivos(self, arquivos: list[str]) -> None:
        """PDFs pedidos de fora (duplo clique num PDF, "Abrir com"): cada um abre numa aba desta janela."""
        log.info("Pedido para abrir %d arquivo(s) nesta janela", len(arquivos))
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        # depois de voltar ao laço de eventos: o pedido pode chegar com uma caixa de mensagem aberta
        QTimer.singleShot(0, lambda: [self.abrir(arquivo) for arquivo in arquivos])

    def dragEnterEvent(self, evento) -> None:
        if any(u.toLocalFile().lower().endswith(".pdf") for u in evento.mimeData().urls()):
            evento.acceptProposedAction()

    def dropEvent(self, evento) -> None:
        arquivos = [u.toLocalFile() for u in evento.mimeData().urls() if u.toLocalFile().lower().endswith(".pdf")]
        if not arquivos:
            return
        evento.acceptProposedAction()
        # Espera o arrasto terminar antes de abrir janelas de diálogo.
        QTimer.singleShot(0, lambda: self._soltar_arquivos(arquivos))

    def _soltar_arquivos(self, arquivos: list[str]) -> None:
        if len(arquivos) > 1:
            caixa = QMessageBox(self)
            caixa.setWindowTitle(NOME)
            caixa.setText(tr("O que fazer com estes {v} PDFs?").format(v=len(arquivos)))
            b_abas = caixa.addButton(tr("Abrir cada um numa aba"), QMessageBox.ButtonRole.AcceptRole)
            b_unir = caixa.addButton(tr("Unir num PDF só..."), QMessageBox.ButtonRole.ActionRole)
            caixa.addButton(tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
            caixa.exec()
            if caixa.clickedButton() is b_abas:
                for arquivo in arquivos:
                    self.abrir(arquivo)
            elif caixa.clickedButton() is b_unir:
                self.unir(arquivos)
            return
        if not self.documento.aberto:
            self.abrir(arquivos[0])
            return
        caixa = QMessageBox(self)
        caixa.setWindowTitle(NOME)
        caixa.setText(tr("O que fazer com “{name}”?").format(name=Path(arquivos[0]).name))
        b_abrir = caixa.addButton(tr("Abrir numa aba nova"), QMessageBox.ButtonRole.AcceptRole)
        b_inserir = caixa.addButton(tr("Inserir no fim deste documento"), QMessageBox.ButtonRole.ActionRole)
        caixa.addButton(tr("Cancelar"), QMessageBox.ButtonRole.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is b_abrir:
            self.abrir(arquivos[0])
        elif caixa.clickedButton() is b_inserir:
            ok, resultado = self._tentar(self.documento.inserir_pdf, arquivos[0], None)
            if ok:
                self._apos_mudanca(pagina=resultado[0])

    def closeEvent(self, evento) -> None:
        self._terminar_edicao_campo()
        for aba in self.abas():
            if aba.documento.modificado:
                self._mudar_para(aba)  # mostra o documento sobre o qual vai perguntar
                if not self._confirmar_descarte():
                    evento.ignore()
                    return
        for aba in self.abas():
            self._guardar_posicao(aba)
        if self.a_tela_cheia.isChecked():
            self._alternar_tela_cheia(False)  # a arrumação da janela é salva como era antes da tela cheia
        self._parar_ocr()
        self._parar_comparacao()
        self.parar_leitura()
        self.motor_voz.encerrar()
        self.painel_busca.encerrar()
        self.config.setValue("janela/geometria", self.saveGeometry())
        self.config.setValue("janela/estado", self.saveState())
        self.config.setValue("janela/versao_estado", VERSAO_ESTADO)
        self.config.setValue("janela/divisor", self.divisor.saveState())
        self.config.setValue("janela/miniaturas", self.a_miniaturas.isChecked())
        evento.accept()

    def _mostrar_guia(self) -> None:
        from leitor.ajuda import DialogoGuia

        DialogoGuia(self).exec()

    def _mostrar_atalhos(self) -> None:
        QMessageBox.information(
            self,
            tr("Atalhos do teclado"),
            tr("F1  guia rápido\n\nCtrl+O  abrir (cada documento abre numa aba)\nCtrl+S  salvar\nCtrl+Shift+S  salvar como\nCtrl+W  fechar o documento (a aba)\nCtrl+Tab / Ctrl+Shift+Tab  próxima aba / aba anterior\nClique com o botão do meio numa aba  fechar a aba\n\nCtrl+Z  desfazer\nCtrl+Y  refazer\nCtrl+C  copiar o texto selecionado\nCtrl+F  buscar\nCtrl+Shift+F  busca inteligente (variações, sinônimos e assunto)\nEnter / Shift+Enter  próximo / anterior na busca\nEsc  fechar a busca ou limpar a seleção\n\nCtrl + roda do mouse  zoom\nCtrl+0  ajustar à largura\nCtrl+1  tamanho real\nHome / End  primeira / última página\nF4  mostrar ou esconder o painel lateral\nF5  marcadores\nCtrl+B  novo marcador no ponto que está no alto da tela\nAlt+←  voltar ao ponto anterior (depois de seguir um link ou marcador)\nCtrl+P  imprimir\nCtrl+Shift+P  visualizar a impressão\nCtrl+Shift+N  modo noturno\nF11  tela cheia (Esc sai)\nF9  ler em voz alta / pausar / continuar\nShift+F9 ou Esc  parar a leitura\nF7  lista de anotações\n\nFormulários: clique num campo para preencher\nTab / Shift+Tab  próximo / anterior campo de texto\nEnter  confirma o campo (Ctrl+Enter nos de várias linhas)\nEsc  desiste do que digitou no campo\nCtrl+Shift+E  ir para o próximo campo vazio\n\nCtrl+Shift+L / Ctrl+Shift+R  girar à esquerda / direita\nDelete (nas miniaturas)  excluir as páginas escolhidas\n\nCtrl+Shift+O  ler o texto da página (OCR)\nF6  mostrar ou esconder o painel de texto reconhecido"),
        )

    def _contato(self) -> None:
        from leitor.contato import DialogoContato

        DialogoContato(self).exec()

    def _sobre(self) -> None:
        from leitor.sobre import DialogoSobre

        DialogoSobre(self).exec()
